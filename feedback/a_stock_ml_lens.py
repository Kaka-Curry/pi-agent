# -*- coding: utf-8 -*-
"""
a_stock_analysis 市场阶段透镜（audit-only，不参与 score_v3 / Top10）。

复用 ~/a_stock_analysis 的 market_phase_engine，对 Top10（及持仓）打阶段标签。

调用方：run_v2_signal_daily.command 步骤 [3f]；桌面「股票系统中心」。
用户指令：Phase 1 + Kronos/a_stock 透镜。

输出：output/a_stock_ml_lens.json|.md
读：signal_demo_top10.csv (ts_code, trade_date=YYYY-MM-DD)、input_data.csv OHLCV。
"""

from __future__ import annotations

import argparse
import json
import pickle
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HOME = Path.home()
ASTOCK_ROOT = Path(__import__("os").environ.get("ASTOCK_ROOT", str(HOME / "a_stock_analysis")))
OUTPUT = ROOT / "output"
BARS = ROOT / "data" / "input_data.csv"
TOP10_CSV = OUTPUT / "signal_demo_top10.csv"
HOLDINGS = ROOT / "data" / "holdings.json"
ALL_CSV = OUTPUT / "signal_demo_all.csv"
OUT_JSON = OUTPUT / "a_stock_ml_lens.json"
OUT_MD = OUTPUT / "a_stock_ml_lens.md"
XGB_PKL = ASTOCK_ROOT / "data" / "models" / "xgboost_model.pkl"

_PHASE_ZH = {
    "STARTUP": "启动期",
    "MAIN_RISE": "主升期",
    "ACCELERATION": "加速期",
    "DIVERGENCE": "分歧期",
    "DECLINE": "退潮期",
    "UNKNOWN": "未分类",
}


def _load_csv(path: Path) -> pd.DataFrame:
    if not path.is_file():
        return pd.DataFrame()
    try:
        return pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        return pd.read_csv(path)


def _holding_codes() -> list[str]:
    return [c for c, _ in _holding_entries()]


def _holding_entries() -> list[tuple[str, str]]:
    if not HOLDINGS.is_file():
        return []
    try:
        rows = json.loads(HOLDINGS.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, TypeError, ValueError):
        return []
    out: list[tuple[str, str]] = []
    for h in rows:
        if int(h.get("shares") or 0) <= 0 or not h.get("ts_code"):
            continue
        code = str(h.get("ts_code", "")).upper()
        name = str(h.get("name") or "").strip()
        out.append((code, name))
    return out


def _stock_name(code: str, raw: str = "") -> str:
    nm = (raw or "").strip()
    if nm:
        return nm
    try:
        from universe import STOCK_NAME_MAP

        return str(STOCK_NAME_MAP.get(code, "") or "")
    except Exception:
        return ""


def _iter_plan_opens(data: dict) -> list[dict]:
    rows: list[dict] = []
    raw = data.get("open")
    if isinstance(raw, list):
        rows.extend(x for x in raw if isinstance(x, dict))
    planned = data.get("planned")
    if isinstance(planned, dict):
        for book in planned.values():
            if isinstance(book, dict):
                for x in book.get("open") or []:
                    if isinstance(x, dict):
                        rows.append(x)
    return rows


def _plan_entries(paths: list[Path] | None = None) -> list[tuple[str, str, str]]:
    """周一计划 / 很好第三门周中计划的拟开，必须打阶段。"""
    files = paths or [
        OUTPUT / "monday_e_plan.json",
        OUTPUT / "prewave_now_plan.json",
    ]
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for path in files:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, TypeError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        src = "prewave" if "prewave" in path.name else "plan"
        for row in _iter_plan_opens(data):
            code = str(row.get("ts_code") or row.get("code") or "").upper()
            if not code or code in seen:
                continue
            seen.add(code)
            out.append((code, _stock_name(code, str(row.get("name") or "")), src))
    return out


def _scoreboard_entries(all_df: pd.DataFrame, max_n: int = 10) -> list[tuple[str, str, str]]:
    """v3 / ML / Final 三张 raw Top 的代码，给透镜打阶段。"""
    if all_df is None or all_df.empty or "ts_code" not in all_df.columns:
        return []
    d = all_df.copy()
    if "trade_date" in d.columns:
        d["_d"] = pd.to_datetime(d["trade_date"], errors="coerce")
        latest = d["_d"].max()
        if pd.notna(latest):
            d = d[d["_d"] == latest]
    out: list[tuple[str, str, str]] = []
    rank_cols = [
        ("score_v3", "v3"),
        ("ml_rank", "ml"),
    ]
    if "final_rank" in d.columns:
        rank_cols.append(("final_rank", "final"))
    elif "final_score" in d.columns:
        rank_cols.append(("final_score", "final"))
    for col, src in rank_cols:
        if col not in d.columns:
            continue
        for _, r in d.nlargest(max_n, col).iterrows():
            code = str(r.get("ts_code", "")).upper()
            if not code:
                continue
            out.append((code, _stock_name(code, str(r.get("name", ""))), src))
    return out


def _structure_metrics(daily: pd.DataFrame) -> dict[str, Any]:
    """均线结构核对，不经过引擎。不写回 score_v3。"""
    empty: dict[str, Any] = {
        "label": "无K线",
        "n_below": 0,
        "bias": None,
        "align": False,
        "last": None,
        "ma20": None,
        "s20": None,
        "ret_1d": None,
    }
    if daily is None or daily.empty or "close" not in daily.columns:
        return empty
    c = pd.to_numeric(daily["close"], errors="coerce").dropna()
    if len(c) < 20:
        empty["label"] = "样本不足"
        return empty
    last = float(c.iloc[-1])
    ma5 = float(c.tail(5).mean())
    ma10 = float(c.tail(10).mean())
    ma20 = float(c.tail(20).mean())
    ma20s = c.rolling(20).mean()
    s = ma20s.dropna()
    s20 = None
    if len(s) >= 11:
        a = float(s.tail(5).mean())
        b = float(s.tail(10).head(5).mean())
        if abs(b) > 1e-9:
            s20 = (a - b) / (abs(b) + 1e-9)
    n_below = 0
    for v in (c < ma20s).astype(int).iloc[::-1]:
        if int(v) == 1:
            n_below += 1
        else:
            break
    bias = (last - ma20) / (ma20 + 1e-9)
    align = ma5 > ma10 > ma20
    ret_1d = None
    if len(c) >= 2:
        prev = float(c.iloc[-2])
        if abs(prev) > 1e-9:
            ret_1d = last / prev - 1.0
    if n_below >= 3 or (last < ma20 * 0.985 and (s20 or 0) < 0 and n_below >= 1):
        label = "退潮"
    elif bias >= 0.12 and align:
        label = "加速"
    elif n_below == 1 and last < ma20:
        label = "刚破MA20"
    elif align and last >= ma20:
        label = "主升"
    else:
        label = "混杂"
    return {
        "label": label,
        "n_below": n_below,
        "bias": bias,
        "align": align,
        "last": last,
        "ma20": ma20,
        "s20": s20,
        "ret_1d": ret_1d,
    }


def _structure_label(daily: pd.DataFrame) -> str:
    return str(_structure_metrics(daily)["label"])


def refine_phase(
    *,
    engine_phase: str,
    structure: str,
    chase_allowed: bool,
) -> dict[str, Any]:
    """
    透镜侧精炼：刚破不得主升、高乖离改加速、未分类默认不追。
    不改 a_stock 引擎，不写回 score_v3。
    """
    ep = (engine_phase or "UNKNOWN").strip().upper() or "UNKNOWN"

    def _pack(phase: str, zh: str, chase: bool, overlay: str | None, reason: str) -> dict[str, Any]:
        return {
            "market_phase": phase,
            "phase_zh": zh,
            "chase_allowed": chase,
            "overlay": overlay,
            "reasons": [reason] if reason else [],
        }

    if structure == "退潮" and ep != "DECLINE":
        return _pack("DECLINE", "退潮期", False, "structure_decline", "结构退潮覆盖引擎")
    if structure == "刚破MA20":
        return _pack("DIVERGENCE", "刚破MA20", False, "break_ma20", "刚破MA20不得主升")
    if structure == "加速" and ep in {"MAIN_RISE", "UNKNOWN", "STARTUP", "ACCELERATION"}:
        return _pack("ACCELERATION", "加速期", False, "bias_accel", "乖离≥12%且多头：加速期禁追")
    if structure == "混杂" and ep == "MAIN_RISE":
        return _pack("UNKNOWN", "未分类", False, "mixed_demote", "结构混杂不得主升")
    if ep == "UNKNOWN":
        return _pack("UNKNOWN", "未分类", False, "unknown_no_chase", "未分类默认不追")

    zh = _PHASE_ZH.get(ep, "未分类")
    chase = bool(chase_allowed)
    if ep in {"ACCELERATION", "DIVERGENCE", "DECLINE"}:
        chase = False
    return {
        "market_phase": ep,
        "phase_zh": zh,
        "chase_allowed": chase,
        "overlay": None,
        "reasons": [],
    }


def _phase_verdict(engine_zh: str, structure: str) -> str:
    if engine_zh in {"刚破MA20", "分歧期"} and structure == "刚破MA20":
        return "对"
    if engine_zh == "加速期" and structure == "加速":
        return "对"
    if engine_zh == "退潮期" and structure == "退潮":
        return "对"
    if engine_zh == "退潮期" and structure == "刚破MA20":
        return "过严"
    if engine_zh == "主升期" and structure == "主升":
        return "偏对"
    if engine_zh == "主升期" and structure == "加速":
        return "过宽"
    if engine_zh == "主升期" and structure in {"刚破MA20", "退潮"}:
        return "错"
    if engine_zh == "未分类" and structure in {"混杂", "刚破MA20"}:
        return "残差"
    if engine_zh == "未分类":
        return f"漏分/{structure}"
    return f"{engine_zh}/{structure}"


def _bars_for(df_all: pd.DataFrame, code: str) -> pd.DataFrame:
    sub = df_all[df_all["ts_code"].astype(str).str.upper() == code.upper()].copy()
    if sub.empty:
        return sub
    sub = sub.sort_values("trade_date")
    if "volume" not in sub.columns and "vol" in sub.columns:
        sub["volume"] = sub["vol"]
    return sub


def _asof_daily(daily: pd.DataFrame, sig: str) -> pd.DataFrame:
    """与引擎 _trim 同一窗口：按 trade_date 排序并切到信号日。"""
    if daily is None or daily.empty:
        return daily if daily is not None else pd.DataFrame()
    if "trade_date" not in daily.columns:
        return daily
    d = daily.sort_values("trade_date")
    td = pd.to_datetime(d["trade_date"], errors="coerce")
    try:
        sig_ts = pd.Timestamp(datetime.strptime(str(sig).replace("-", "")[:8], "%Y%m%d"))
    except ValueError:
        return d
    return d.loc[td <= sig_ts].copy()


def _signal_yyyymmdd(top: pd.DataFrame, bars: pd.DataFrame) -> str:
    if not top.empty and "trade_date" in top.columns:
        return str(top["trade_date"].iloc[0]).replace("-", "")[:8]
    if not bars.empty:
        return pd.to_datetime(bars["trade_date"]).max().strftime("%Y%m%d")
    return datetime.now().strftime("%Y%m%d")


def _try_load_phase_engine():
    if not ASTOCK_ROOT.is_dir():
        return None
    sys.path.insert(0, str(ASTOCK_ROOT))
    try:
        from src.core.dashboard.market_phase_engine import (  # type: ignore
            PHASE_STRATEGY_ACTIONS,
            build_phase_pool_context,
            evaluate_market_phase,
            phase_display_label,
        )

        return (
            evaluate_market_phase,
            phase_display_label,
            PHASE_STRATEGY_ACTIONS,
            build_phase_pool_context,
        )
    except Exception as exc:
        print(f"phase engine import failed: {exc}")
        return None


def _pool_codes(top: pd.DataFrame, extra: list[str]) -> list[str]:
    codes: list[str] = []
    all_df = _load_csv(ALL_CSV)
    src = all_df if not all_df.empty else top
    if not src.empty and "ts_code" in src.columns:
        codes.extend(str(c).upper() for c in src["ts_code"].dropna().tolist())
    codes.extend(extra)
    out: list[str] = []
    seen: set[str] = set()
    for c in codes:
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out[:400]


def _daily_by(bars: pd.DataFrame) -> dict[str, pd.DataFrame]:
    if bars is None or bars.empty or "ts_code" not in bars.columns:
        return {}
    d = bars.copy()
    d["ts_code"] = d["ts_code"].astype(str).str.upper()
    if "volume" not in d.columns and "vol" in d.columns:
        d["volume"] = d["vol"]
    return {code: grp.copy() for code, grp in d.groupby("ts_code", sort=False)}


def _regime_tag(asof: str) -> str | None:
    try:
        from l1_market_timing import assess_market_timing

        snap = assess_market_timing(as_of=asof, skip_defcon=True)
        st = str(getattr(snap, "state", "") or "")
        pf = float(getattr(snap, "position_factor", 0.5) or 0.5)
        if st == "BULL":
            return "STRONG_UP" if pf >= 0.85 else "UP"
        if st == "BEAR":
            return "DOWN"
        if st == "CRASH":
            return "STRONG_DOWN"
        return None
    except Exception as exc:
        print(f"L1 regime skip: {exc}")
        return None


def _try_xgb_bundle() -> Any | None:
    if not XGB_PKL.is_file():
        return None
    try:
        with open(XGB_PKL, "rb") as f:
            return pickle.load(f)
    except Exception as exc:
        print(f"xgboost pickle skip: {exc}")
        return None


def _render_md(payload: dict[str, Any]) -> str:
    lines = [
        "# a_stock 市场阶段透镜（audit-only）",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- 信号日：{payload.get('signal_date')}",
        f"- 引擎：{payload.get('engine_status')}",
        f"- XGBoost：{payload.get('xgb_status')}",
        "",
        "| 代码 | 名称 | 阶段 | 引擎 | 结构 | 原判 | 裁决 | 追高 | 来源 |",
        "|------|------|------|------|------|------|------|------|------|",
    ]
    for r in payload.get("rows") or []:
        lines.append(
            f"| {r.get('ts_code')} | {r.get('name', '')} | {r.get('phase_zh', r.get('market_phase'))} | "
            f"{r.get('engine_phase_zh', '—')} | {r.get('structure', '—')} | "
            f"{r.get('engine_verdict', '—')} | {r.get('verdict', '—')} | "
            f"{'是' if r.get('chase_allowed') else '否'} | {r.get('source', '')} |"
        )
    overlay_n = sum(1 for r in (payload.get("rows") or []) if r.get("overlay"))
    lines.extend(
        [
            "",
            "## 纪律",
            "- 阶段/ML 仅作交叉验证，不改 score_v3。",
            "- 退潮/分歧/刚破MA20 持仓需对照持仓计划，勿自动清仓。"
            "复利仓卖因：连续两个（或以上）交易日收盘<MA20（一天只观察）/ 成本 −10% / 逻辑坏 / 灾难。",
            "- 未分类是残差桶（均线未多头且不够退潮），默认不追。",
            "- 发布阶段 = 引擎 + 结构覆盖：刚破不得主升、乖离≥12%改加速禁追。",
            f"- 本次覆盖 {overlay_n} 只；池级广度={'有' if payload.get('pool_ctx') else '无'}；"
            f"L1={payload.get('regime_tag') or '未用'}。",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-symbols", type=int, default=15)
    args = ap.parse_args()

    OUTPUT.mkdir(parents=True, exist_ok=True)
    top = _load_csv(TOP10_CSV)
    bars = pd.read_csv(BARS, parse_dates=["trade_date"]) if BARS.is_file() else pd.DataFrame()
    sig = _signal_yyyymmdd(top, bars)

    codes: list[tuple[str, str, str]] = []
    for _, r in top.head(args.max_symbols).iterrows():
        code = str(r.get("ts_code", "")).upper()
        codes.append((code, _stock_name(code, str(r.get("name", ""))), "top10"))
    held = _holding_entries()
    top_set = {c for c, _, _ in codes}
    for c, n in held:
        if c not in top_set:
            codes.append((c, _stock_name(c, n), "holding"))
    seen = {c for c, _, _ in codes}
    for c, n, src in _plan_entries():
        if c not in seen:
            seen.add(c)
            codes.append((c, n, src))
    for c, n, src in _scoreboard_entries(_load_csv(ALL_CSV)):
        if c not in seen:
            seen.add(c)
            codes.append((c, n, src))

    eng = _try_load_phase_engine()
    xgb = _try_xgb_bundle()
    rows: list[dict[str, Any]] = []

    if eng is None:
        payload = {
            "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "signal_date": sig,
            "engine_status": "unavailable",
            "xgb_status": "skipped",
            "audit_only": True,
            "primary_score": "score_v3",
            "rows": [],
            "message": f"cannot import market_phase_engine from {ASTOCK_ROOT}",
        }
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        OUT_MD.write_text(_render_md(payload), encoding="utf-8")
        print(payload["message"])
        return 0

    evaluate_market_phase, phase_display_label, PHASE_STRATEGY_ACTIONS, build_pool = eng

    extra_codes = [c for c, _, _ in codes]
    pool_list = _pool_codes(top, extra_codes)
    by_code = _daily_by(bars)
    try:
        pool_ctx = build_pool(pool_list, by_code, sig) if pool_list else {}
    except Exception as exc:
        print(f"pool_ctx skip: {exc}")
        pool_ctx = {}
    regime = _regime_tag(sig)

    for code, name, source in codes:
        if not code:
            continue
        daily = by_code.get(code)
        if daily is None:
            daily = _bars_for(bars, code)
        daily = _asof_daily(daily, sig)
        metrics = _structure_metrics(daily)
        structure = str(metrics["label"])
        try:
            res = evaluate_market_phase(
                daily,
                signal_date=sig,
                regime_tag=regime,
                pool_ctx=pool_ctx or None,
                sector_ctx=None,
            )
            engine_phase = res.market_phase
            engine_zh = phase_display_label(engine_phase, accel_is_main=res.accel_is_main)
            refined = refine_phase(
                engine_phase=engine_phase,
                structure=structure,
                chase_allowed=bool(res.chase_allowed),
            )
            phase = refined["market_phase"]
            zh = refined["phase_zh"]
            name = _stock_name(code, name)
            reasons = list(res.phase_reason)[:4]
            reasons.extend(refined.get("reasons") or [])
            row: dict[str, Any] = {
                "ts_code": code,
                "name": name,
                "source": source,
                "market_phase": phase,
                "phase_zh": zh,
                "engine_phase": engine_phase,
                "engine_phase_zh": engine_zh,
                "structure": structure,
                "verdict": _phase_verdict(zh, structure),
                "engine_verdict": _phase_verdict(engine_zh, structure),
                "overlay": refined.get("overlay"),
                "phase_confidence": round(float(res.phase_confidence), 3),
                "chase_allowed": bool(refined["chase_allowed"]),
                "action_guidance": PHASE_STRATEGY_ACTIONS.get(phase, res.action_guidance),
                "position_guidance": res.position_guidance,
                "strategy_action": PHASE_STRATEGY_ACTIONS.get(phase, ""),
                "reasons": reasons[:6],
            }
            overlay = refined.get("overlay")
            if overlay == "break_ma20":
                row["action_guidance"] = (
                    "刚破一日，禁止追高；复利仓须连续两个交易日收盘<MA20 才卖，勿自动清仓。"
                )
            elif overlay == "bias_accel":
                row["action_guidance"] = "加速期禁止追高；持有或等结构破坏再论卖因。"
            elif overlay in {"unknown_no_chase", "mixed_demote"}:
                row["action_guidance"] = "未分类默认不追；等待阶段明朗。"
            elif overlay == "structure_decline":
                row["action_guidance"] = "结构退潮禁止新开；已持仓对照卖因，勿仅因标签清仓。"
            if overlay:
                row["position_guidance"] = row["action_guidance"]
        except Exception as exc:
            row = {
                "ts_code": code,
                "name": _stock_name(code, name),
                "source": source,
                "market_phase": "ERROR",
                "phase_zh": "错误",
                "structure": structure,
                "verdict": "错误",
                "message": str(exc),
            }
        if xgb is not None:
            row["xgb_bundle_present"] = True
        rows.append(row)
        print(
            f"  {row.get('ts_code')} {row.get('name') or ''} → "
            f"{row.get('phase_zh', row.get('market_phase'))}"
            f"（引擎 {row.get('engine_phase_zh', '—')} · 结构 {row.get('structure', '—')} · {row.get('verdict', '—')}）"
        )

    payload = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "signal_date": sig,
        "engine_status": "ok",
        "xgb_status": "present_not_scored" if xgb is not None else "absent",
        "astock_root": str(ASTOCK_ROOT),
        "audit_only": True,
        "primary_score": "score_v3",
        "n_rows": len(rows),
        "regime_tag": regime,
        "pool_ctx": {
            k: pool_ctx.get(k)
            for k in (
                "breadth_5d_pos_ratio",
                "breadth_near_high_ratio",
                "pool_limit_up_hits",
            )
            if pool_ctx
        },
        "pool_n": len(pool_list),
        "rows": rows,
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(_render_md(payload), encoding="utf-8")
    try:
        from phase_label import _rows

        _rows.cache_clear()
    except Exception as exc:
        print(f"phase_label cache skip: {exc}")
    print(f"wrote {OUT_MD} ({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
