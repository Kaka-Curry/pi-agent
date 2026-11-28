# -*- coding: utf-8 -*-
"""
自有 ML 排序透镜（audit-only，不参与 score_v3 / Top10）。

读最新因子面板 + 已训练模型，对全池与生产 Top10 打分对照。

运行：
  python feedback/ml_rank_lens.py
  python feedback/ml_rank_lens.py --top-n 10

输出：
  output/ml_rank_lens.json
  output/ml_rank_lens.md
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from feedback.ml_rank_model import (  # noqa: E402
    MODEL_PATH,
    SCORE_ML_COL,
    SCORE_V3_ML_COL,
    V3_ML_W_ML,
    V3_ML_W_V3,
    attach_score_ml,
    feature_importance,
    load_bundle,
    load_factor_panel,
    mainline_emit,
    score_day_frame,
)

OUTPUT = ROOT / "output"
TOP10_CSV = OUTPUT / "signal_demo_top10.csv"
OUT_JSON = OUTPUT / "ml_rank_lens.json"
OUT_MD = OUTPUT / "ml_rank_lens.md"
HOLDINGS = ROOT / "data" / "holdings.json"
FUND_20D_BLOCK = -5.0e4  # 万元

# ── 写入者自证（FIX-C13-B）─────────────────────────────────────────────────
# 只**附加**字段：不改写出时机、不改写出内容语义、不进任何打分入参。
LENS_WRITER = "feedback/ml_rank_lens.py"   # 自证标识 = 仓库相对路径（稳定，不用 pid/主机名）
WRITER_HISTORY_MAX = 10                    # writers[] 追加式历史上限


def _load_prior() -> dict[str, Any]:
    """读回上一版产物，用于延续 writers 历史；读不动一律当空，绝不阻塞主链。"""
    if not OUT_JSON.is_file():
        return {}
    try:
        data = json.loads(OUT_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _provenance(*, source_asof: Any, prior: Any = None) -> dict[str, Any]:
    """写入者自证块（FIX-C13-B：让写入者自报身份 + 运行 id + 数据时点）。

    · `written_at` 带时区，是**写入时点**，不得用于新鲜度判定；
    · `source_asof` / `signal_date` 是**数据时点**，与写入时点严格分离；
    · `writers` 为追加式历史，按上限 10 条截断（同日多次写入可审计）。
    """
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    run_id = str(
        os.environ.get("LENS_WRITER_RUN_ID")
        or f"ml_rank_lens_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    )
    asof = str(source_asof or "")
    rec = {
        "written_by": LENS_WRITER,
        "written_at": now,
        "writer_run_id": run_id,
        "source_asof": asof,
    }
    hist = [r for r in (prior or []) if isinstance(r, dict)]
    if not hist or hist[-1].get("writer_run_id") != run_id:
        hist.append(rec)
    return {**rec, "signal_date": asof, "writers": hist[-WRITER_HISTORY_MAX:]}


def _attach_provenance(payload: dict[str, Any]) -> dict[str, Any]:
    """在 payload 组装完成后注入 `provenance`（所有写入点共用，保证不漏写）。"""
    prev = _load_prior().get("provenance")
    payload["provenance"] = _provenance(
        source_asof=payload.get("signal_date"),
        prior=prev.get("writers") if isinstance(prev, dict) else None,
    )
    return payload


def _holding_codes() -> list[str]:
    if not HOLDINGS.is_file():
        return []
    try:
        rows = json.loads(HOLDINGS.read_text(encoding="utf-8"))
        return [
            str(h.get("ts_code", "")).upper()
            for h in rows
            if int(h.get("shares") or 0) > 0 and h.get("ts_code")
        ]
    except (json.JSONDecodeError, OSError, TypeError, ValueError):
        return []


def _load_top(path: Path, n: int) -> pd.DataFrame:
    if not path.is_file():
        return pd.DataFrame()
    try:
        return pd.read_csv(path, encoding="utf-8-sig").head(n).copy()
    except Exception:
        return pd.read_csv(path).head(n).copy()


def _try_attach_v3(day: pd.DataFrame, prices: pd.DataFrame, asof: pd.Timestamp) -> pd.DataFrame:
    """可选附着 score_v3，便于对比；失败则仅用 score_ml。"""
    try:
        from live_primary_picks import prepare_scored_snapshot
        from scoring import score_cross_section, set_market_stance
        from universe import attach_stock_names
        from v3_stage import apply_v32_live_overlays

        snap = prepare_scored_snapshot(prices, asof, day)
        scored = attach_stock_names(score_cross_section(snap))
        scored = apply_v32_live_overlays(scored, prices, asof)
        return scored
    except Exception as exc:
        print(f"ml_rank_lens: score_v3 attach skipped: {exc}")
        out = day.copy()
        try:
            from universe import attach_stock_names

            out = attach_stock_names(out)
        except Exception:
            pass
        return out
    finally:
        try:
            from scoring import set_market_stance

            set_market_stance(None)
        except Exception:
            pass


def _mainline_aligned(scored: pd.DataFrame, top_n: int = 10) -> dict[str, Any]:
    """ML Top 的板块 5 日均是否强于全池中位。信息都在当日，无前视。"""
    ok, reason, top_m, pool = mainline_emit(scored, top_n=top_n)
    return {
        "emit_list": ok,
        "skip_reason": reason,
        "top_sector5": top_m,
        "pool_sector5": pool,
    }


def _attach_exec_flags(day: pd.DataFrame, prices: pd.DataFrame, asof: pd.Timestamp) -> pd.DataFrame:
    out = day.copy()
    hist = prices[prices["trade_date"] <= pd.Timestamp(asof)].copy()
    if hist.empty or "net_mf_amount" not in hist.columns:
        out["fund_block"] = False
        out["oqs_red"] = False
        return out
    hist["net_mf_amount"] = pd.to_numeric(hist["net_mf_amount"], errors="coerce")
    hist = hist.sort_values(["ts_code", "trade_date"])
    hist["mf_20d"] = hist.groupby("ts_code")["net_mf_amount"].transform(
        lambda s: s.rolling(20, min_periods=5).sum()
    )
    latest = hist[hist["trade_date"] == pd.Timestamp(asof)][["ts_code", "mf_20d"]]
    out = out.merge(latest, on="ts_code", how="left")
    ret5 = pd.to_numeric(out["ret_5d"], errors="coerce") if "ret_5d" in out.columns else pd.Series(np.nan, index=out.index)
    bias5 = pd.to_numeric(out["bias_ma5"], errors="coerce") if "bias_ma5" in out.columns else pd.Series(np.nan, index=out.index)
    vr = pd.to_numeric(out["vol_ratio_5_20"], errors="coerce") if "vol_ratio_5_20" in out.columns else pd.Series(np.nan, index=out.index)
    out["fund_block"] = pd.to_numeric(out.get("mf_20d"), errors="coerce") < FUND_20D_BLOCK
    out["oqs_red"] = (ret5 > 0.15) & (bias5 > 0.08) & (vr > 1.8)
    out["fund_block"] = out["fund_block"].fillna(False)
    out["oqs_red"] = out["oqs_red"].fillna(False)
    return out


def _fmt(v: Any) -> str:
    try:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return "—"
        return f"{float(v):.3f}"
    except (TypeError, ValueError):
        return "—"


def _render_md(payload: dict[str, Any]) -> str:
    lines = [
        "# 自有 ML 排序透镜（audit-only）",
        "",
        f"- 生成时间：{payload.get('generated_at')}",
        f"- 信号日：{payload.get('signal_date')}",
        f"- 模型状态：{payload.get('model_status')}",
        f"- backend：{payload.get('backend')}",
        f"- 训练区间：{payload.get('train_start')} → {payload.get('train_end')}",
        f"- OOS IC：{payload.get('oos_ic_mean')}",
        f"- 融合权重：{V3_ML_W_V3:.0%}×v3 + {V3_ML_W_ML:.0%}×ml（仅对照列）",
        f"- 审计名单：always 全池 ML Top（paper `experiment_ml_rank` 另走 eligible）",
        f"- 主线闸：{'开（对照臂 gated 有名单）' if payload.get('emit_list', True) else '关（对照臂空仓）'}"
        + (f"；{payload.get('skip_reason')}" if payload.get('skip_reason') else ""),
        "",
        "## ML Top10",
        "",
        "| 序 | 代码 | 名称 | score_ml | score_v3 | 在生产Top | 资金闸 | OQS红 |",
        "|----|------|------|----------|----------|-----------|--------|------|",
    ]
    for i, r in enumerate(payload.get("ml_top") or [], 1):
        sm = r.get("score_ml")
        sm_s = f"{sm:.3f}" if isinstance(sm, (int, float)) and sm is not None else "—"
        lines.append(
            f"| {i} | {r.get('ts_code')} | {r.get('name', '')} | "
            f"{sm_s} | {_fmt(r.get('score_v3'))} | {'Y' if r.get('in_prod_top') else ''} | "
            f"{'拦' if r.get('fund_block') else ''} | {'Y' if r.get('oqs_red') else ''} |"
        )
    lines += [
        "",
        "## 生产 Top10 的 ML 分",
        "",
        "| 序 | 代码 | 名称 | score_v3 | score_ml | ML序 |",
        "|----|------|------|----------|----------|------|",
    ]
    for i, r in enumerate(payload.get("prod_top") or [], 1):
        lines.append(
            f"| {i} | {r.get('ts_code')} | {r.get('name', '')} | "
            f"{_fmt(r.get('score_v3'))} | {_fmt(r.get('score_ml'))} | "
            f"{r.get('ml_rank', '—')} |"
        )
    holds = payload.get("holdings") or []
    if holds:
        lines += [
            "",
            "## 持仓 ML 分",
            "",
            "| 代码 | 名称 | score_ml | ML序 |",
            "|------|------|----------|------|",
        ]
        for r in holds:
            lines.append(
                f"| {r.get('ts_code')} | {r.get('name', '')} | "
                f"{_fmt(r.get('score_ml'))} | {r.get('ml_rank', '—')} |"
            )
    imp = payload.get("top_features") or []
    if imp:
        lines += ["", "## 特征重要性（Top）", ""]
        for item in imp:
            lines.append(f"- `{item['name']}`: {item['importance']:.4f}")
    lines += [
        "",
        "> 不写回 PRIMARY。paper_ab 臂：`experiment_ml_rank`（always）/ `experiment_ml_rank_gated` / `experiment_v3_ml`。",
        "",
    ]
    return "\n".join(lines)


def run(*, top_n: int = 10) -> dict[str, Any]:
    bundle = load_bundle()
    prices = load_factor_panel()
    top = _load_top(TOP10_CSV, top_n)
    generated = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    if prices.empty:
        payload = {
            "generated_at": generated,
            "model_status": "no_factor_panel",
            "ml_top": [],
            "prod_top": [],
            "holdings": [],
        }
        _attach_provenance(payload)
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        OUT_MD.write_text(_render_md(payload), encoding="utf-8")
        return payload

    asof = pd.to_datetime(prices["trade_date"]).max()
    if not top.empty and "trade_date" in top.columns:
        asof = pd.to_datetime(str(top["trade_date"].iloc[0]))

    day = prices[prices["trade_date"] == asof].copy()
    if bundle is None:
        payload = {
            "generated_at": generated,
            "signal_date": str(pd.Timestamp(asof).date()),
            "model_status": "missing_model",
            "model_path": str(MODEL_PATH),
            "hint": "先跑 python feedback/train_ml_rank_model.py",
            "ml_top": [],
            "prod_top": [],
            "holdings": [],
        }
        OUTPUT.mkdir(parents=True, exist_ok=True)
        _attach_provenance(payload)
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        OUT_MD.write_text(_render_md(payload), encoding="utf-8")
        return payload

    scored = _try_attach_v3(day, prices, asof)
    scored = attach_score_ml(scored, prices, asof, bundle=bundle)
    if SCORE_ML_COL not in scored.columns or scored[SCORE_ML_COL].isna().all():
        scored = score_day_frame(day, bundle)
        scored = attach_score_ml(scored, prices, asof, bundle=bundle)

    scored = scored.sort_values(SCORE_ML_COL, ascending=False).reset_index(drop=True)
    scored["ml_rank"] = range(1, len(scored) + 1)
    scored = _attach_exec_flags(scored, prices, asof)
    gate = _mainline_aligned(scored, top_n)
    prod_codes = set()
    if not top.empty and "ts_code" in top.columns:
        prod_codes = set(top["ts_code"].astype(str).str.upper())

    ml_top_rows = []
    for _, r in scored.head(top_n).iterrows():
        ml_top_rows.append(
            {
                "ts_code": str(r.get("ts_code")),
                "name": str(r.get("name") or ""),
                "score_ml": float(r.get(SCORE_ML_COL)) if pd.notna(r.get(SCORE_ML_COL)) else None,
                "score_v3": float(r["score_v3"])
                if "score_v3" in scored.columns and pd.notna(r.get("score_v3"))
                else None,
                "score_v3_ml": float(r[SCORE_V3_ML_COL])
                if SCORE_V3_ML_COL in scored.columns and pd.notna(r.get(SCORE_V3_ML_COL))
                else None,
                "in_prod_top": str(r.get("ts_code", "")).upper() in prod_codes,
                "fund_block": bool(r.get("fund_block")) if "fund_block" in scored.columns else False,
                "oqs_red": bool(r.get("oqs_red")) if "oqs_red" in scored.columns else False,
            }
        )

    ml_rank_map = {
        str(r.ts_code).upper(): int(r.ml_rank) for r in scored.itertuples(index=False)
    }
    ml_score_map = {
        str(c).upper(): float(s)
        for c, s in zip(scored["ts_code"], scored[SCORE_ML_COL])
        if pd.notna(s)
    }
    v3_map = {}
    if "score_v3" in scored.columns:
        v3_map = {
            str(c).upper(): float(s)
            for c, s in zip(scored["ts_code"], scored["score_v3"])
            if pd.notna(s)
        }

    prod_rows = []
    if not top.empty:
        for _, r in top.iterrows():
            code = str(r.get("ts_code", "")).upper()
            prod_rows.append(
                {
                    "ts_code": str(r.get("ts_code")),
                    "name": str(r.get("name") or ""),
                    "score_v3": v3_map.get(code),
                    "score_ml": ml_score_map.get(code),
                    "ml_rank": ml_rank_map.get(code),
                }
            )

    hold_rows = []
    for code in _holding_codes():
        sub = scored[scored["ts_code"].astype(str).str.upper() == code]
        name = str(sub.iloc[0]["name"]) if not sub.empty and "name" in sub.columns else ""
        hold_rows.append(
            {
                "ts_code": code,
                "name": name,
                "score_ml": ml_score_map.get(code),
                "ml_rank": ml_rank_map.get(code),
            }
        )

    overlap = len(prod_codes & {str(r["ts_code"]).upper() for r in ml_top_rows})
    imp = [{"name": n, "importance": v} for n, v in feature_importance(bundle, top_n=12)]
    metrics = bundle.metrics or {}
    payload = {
        "generated_at": generated,
        "signal_date": str(pd.Timestamp(asof).date()),
        "model_status": "ok",
        "backend": bundle.backend,
        "train_start": bundle.train_start,
        "train_end": bundle.train_end,
        "n_train_rows": bundle.n_train_rows,
        "oos_ic_mean": metrics.get("oos_ic_mean"),
        "oos_top10_avg_5d": metrics.get("oos_top10_avg_5d"),
        "oos_top10_hit_5d": metrics.get("oos_top10_hit_5d"),
        "model_path": str(MODEL_PATH),
        "overlap_prod_top10": overlap,
        "emit_list": gate["emit_list"],
        "skip_reason": gate["skip_reason"],
        "top_sector5": gate["top_sector5"],
        "pool_sector5": gate["pool_sector5"],
        "ml_top": ml_top_rows,
        "prod_top": prod_rows,
        "holdings": hold_rows,
        "top_features": imp,
        "note": "audit-only; paper arms experiment_ml_rank (always) / experiment_ml_rank_gated / experiment_v3_ml",
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    _attach_provenance(payload)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(_render_md(payload), encoding="utf-8")
    print(
        f"ml_rank_lens ok date={payload['signal_date']} "
        f"overlap_prod={overlap}/{top_n} emit={gate['emit_list']} backend={bundle.backend}"
    )
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="ML rank audit lens")
    parser.add_argument("--top-n", type=int, default=10)
    args = parser.parse_args()
    payload = run(top_n=args.top_n)
    if payload.get("model_status") == "missing_model":
        print("model missing — run feedback/train_ml_rank_model.py first")
        return 2
    if payload.get("model_status") != "ok":
        print(f"status={payload.get('model_status')}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
