# -*- coding: utf-8 -*-
"""
Kronos K 线预测透镜（audit-only，不参与 score_v3 / Top10）。

使用本机 Kronos + kronos-mini，对 TopN 预测未来若干交易日方向。

运行：
  python feedback/kronos_forecast_lens.py
  python feedback/kronos_forecast_lens.py --max-symbols 5 --pred-len 5

输出：
  output/kronos_lens.json
  output/kronos_lens.md
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HOME = Path.home()
KRONOS_ROOT = Path(os.environ.get("KRONOS_ROOT", str(HOME / "Kronos")))
OUTPUT = ROOT / "output"
BARS = ROOT / "data" / "input_data.csv"
TOP10_CSV = OUTPUT / "signal_demo_top10.csv"
HOLDINGS = ROOT / "data" / "holdings.json"
OUT_JSON = OUTPUT / "kronos_lens.json"
OUT_MD = OUTPUT / "kronos_lens.md"
DEFAULT_MODEL = KRONOS_ROOT / "models" / "kronos-mini"
DEFAULT_TOKENIZER = KRONOS_ROOT / "tokenizers" / "tokenizer-base"


def _load_top(path: Path, n: int) -> pd.DataFrame:
    if not path.is_file():
        return pd.DataFrame()
    return pd.read_csv(path, encoding="utf-8-sig").head(n).copy()


def _bars_for(code: str, lookback: int) -> pd.DataFrame:
    if not BARS.is_file():
        return pd.DataFrame()
    df = pd.read_csv(BARS, parse_dates=["trade_date"])
    sub = df[df["ts_code"].astype(str).str.upper() == code.upper()].sort_values("trade_date")
    if sub.empty:
        return pd.DataFrame()
    sub = sub.tail(lookback).copy()
    sub["volume"] = pd.to_numeric(sub.get("vol", sub.get("volume")), errors="coerce")
    for c in ("open", "high", "low", "close", "amount", "volume"):
        sub[c] = pd.to_numeric(sub[c], errors="coerce")
    return sub.dropna(subset=["open", "high", "low", "close", "volume"])


def _predict_one(
    predictor: Any,
    code: str,
    name: str,
    *,
    lookback: int,
    pred_len: int,
) -> dict[str, Any]:
    sub = _bars_for(code, lookback)
    if len(sub) < 60:
        return {
            "ts_code": code,
            "name": name,
            "status": "skip",
            "message": f"bars<{60} ({len(sub)})",
        }
    x = sub[["open", "high", "low", "close", "volume", "amount"]].astype(float)
    if x["amount"].isna().all() or (x["amount"].fillna(0) == 0).all():
        x["amount"] = x["close"] * x["volume"]
    x_ts = pd.Series(pd.to_datetime(sub["trade_date"]).values)
    y_ts = pd.Series(pd.bdate_range(start=x_ts.iloc[-1] + pd.Timedelta(days=1), periods=pred_len))
    pred = predictor.predict(
        df=x,
        x_timestamp=x_ts,
        y_timestamp=y_ts,
        pred_len=pred_len,
        T=1.0,
        top_p=0.9,
        sample_count=1,
    )
    last = float(x["close"].iloc[-1])
    closes = [float(v) for v in pred["close"].tolist()]
    rets = [c / last - 1.0 for c in closes]
    fwd = float(pd.Series(rets).median()) if rets else 0.0
    end_ret = closes[-1] / last - 1.0 if closes else 0.0
    tag = "up" if fwd >= 0.02 else ("down" if fwd <= -0.02 else "flat")
    try:
        from kronos_journal import is_wild
    except Exception:
        is_wild = lambda *_a, **_k: abs(fwd) >= 0.15  # noqa: E731
    wild = bool(is_wild(fwd, closes, last))
    return {
        "ts_code": code,
        "name": name,
        "status": "ok",
        "last_close": round(last, 4),
        "pred_len": pred_len,
        "fwd_median_ret": round(fwd, 4),
        "fwd_end_ret": round(end_ret, 4),
        "direction": tag,
        "wild": wild,
        "usable_mag": not wild,
        "pred_closes": [round(c, 3) for c in closes],
    }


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
        out.append((str(h.get("ts_code", "")).upper(), str(h.get("name") or "").strip()))
    return out


def _asof_from_top(top: pd.DataFrame) -> str:
    if not top.empty and "trade_date" in top.columns:
        return str(top["trade_date"].iloc[0]).replace("-", "")[:8]
    return datetime.now().strftime("%Y%m%d")


def _phase(code: str) -> str:
    try:
        from phase_label import phase_zh

        return phase_zh(code)
    except Exception:
        return "未标注"


def _render_md(payload: dict[str, Any]) -> str:
    lines = [
        "# Kronos 预测透镜（audit-only）",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- 信号日：{payload.get('signal_date')}",
        f"- 模型：{payload.get('model_path')}",
        f"- 样本：{payload.get('n_ok', 0)}/{payload.get('n_total', 0)} 成功",
        "",
        "| 代码 | 名称 | 阶段 | 来源 | 方向 | 中位 | 狂野 |",
        "|------|------|------|------|------|------|------|",
    ]
    for r in payload.get("rows") or []:
        if r.get("status") != "ok":
            lines.append(
                f"| {r.get('ts_code')} | {r.get('name', '')} | {_phase(str(r.get('ts_code','')))} | "
                f"{r.get('source','')} | skip | — | {r.get('message', '')} |"
            )
            continue
        lines.append(
            f"| {r['ts_code']} | {r.get('name', '')} | {_phase(r['ts_code'])} | {r.get('source','')} | "
            f"{r['direction']} | {r['fwd_median_ret']:+.2%} | {'是' if r.get('wild') else '否'} |"
        )
    lines.extend(
        [
            "",
            "## 纪律",
            "- 不改 score_v3 / Top10；冲突时以生产主分为准。",
            "- 路径波动大：只读方向；中位 |收益|≥15% 或路径振幅≥40% 标狂野，不当目标价。",
            "- 持仓预测写入 kronos_journal，T+5 收盘结算后复盘对照。",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-symbols", type=int, default=10)
    ap.add_argument("--pred-len", type=int, default=5)
    ap.add_argument("--lookback", type=int, default=120)
    ap.add_argument("--model", default=str(DEFAULT_MODEL))
    ap.add_argument("--tokenizer", default=str(DEFAULT_TOKENIZER))
    ap.add_argument("--holdings-only", action="store_true", help="只补持仓，不重跑已有 Top10 快照")
    args = ap.parse_args()

    OUTPUT.mkdir(parents=True, exist_ok=True)
    top = _load_top(TOP10_CSV, args.max_symbols)
    sig = _asof_from_top(top)
    jobs: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    if not args.holdings_only:
        for _, r in top.iterrows():
            code = str(r.get("ts_code", "")).upper()
            if code and code not in seen:
                seen.add(code)
                jobs.append((code, str(r.get("name", "")), "top10"))
    for c, n in _holding_entries():
        if c not in seen:
            seen.add(c)
            jobs.append((c, n, "holding"))

    existing: dict[str, dict[str, Any]] = {}
    if OUT_JSON.is_file():
        try:
            old = json.loads(OUT_JSON.read_text(encoding="utf-8"))
            old_sig = str(old.get("signal_date") or "").replace("-", "")[:8]
            if old_sig == sig:
                for r in old.get("rows") or []:
                    code = str(r.get("ts_code") or "").upper()
                    if not code:
                        continue
                    existing[code] = r
                    r.setdefault("source", "top10")
                    if "wild" not in r:
                        try:
                            from kronos_journal import is_wild as _iw

                            r["wild"] = _iw(
                                r.get("fwd_median_ret"), r.get("pred_closes"), r.get("last_close")
                            )
                            r["usable_mag"] = not r["wild"]
                        except Exception:
                            r["wild"] = abs(float(r.get("fwd_median_ret") or 0)) >= 0.15
                jobs = [(c, n, s) for c, n, s in jobs if c not in existing]
        except (OSError, json.JSONDecodeError):
            existing = {}
    if args.holdings_only:
        jobs = [(c, n, s) for c, n, s in jobs if s == "holding"]

    if not jobs and not existing:
        payload = {
            "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "signal_date": sig,
            "status": "no_symbols",
            "audit_only": True,
            "primary_score": "score_v3",
            "rows": [],
        }
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        OUT_MD.write_text("# Kronos 透镜\n\n无标的，跳过。\n", encoding="utf-8")
        print("no symbols; wrote empty lens")
        return 0

    if not KRONOS_ROOT.is_dir():
        print(f"Kronos root missing: {KRONOS_ROOT}", file=sys.stderr)
        return 1

    sys.path.insert(0, str(KRONOS_ROOT))
    try:
        from model import Kronos, KronosPredictor, KronosTokenizer
    except Exception as exc:
        print(f"Kronos import failed: {exc}", file=sys.stderr)
        return 1

    rows: list[dict[str, Any]] = list(existing.values())
    if jobs:
        tokenizer = KronosTokenizer.from_pretrained(args.tokenizer)
        model = Kronos.from_pretrained(args.model)
        predictor = KronosPredictor(model, tokenizer, device="cpu", max_context=256)
        for code, name, source in jobs:
            try:
                rec = _predict_one(
                    predictor, code, name, lookback=args.lookback, pred_len=args.pred_len
                )
                rec["source"] = source
                rows.append(rec)
                print(f"  {code} {name} → {rec.get('direction', rec.get('status'))}")
            except Exception as exc:
                rows.append(
                    {"ts_code": code, "name": name, "source": source, "status": "error", "message": str(exc)}
                )
                print(f"  {code} error: {exc}")

    n_ok = sum(1 for x in rows if x.get("status") == "ok")
    payload = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "signal_date": sig,
        "audit_only": True,
        "primary_score": "score_v3",
        "model_path": args.model,
        "tokenizer_path": args.tokenizer,
        "pred_len": args.pred_len,
        "n_total": len(rows),
        "n_ok": n_ok,
        "rows": rows,
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(_render_md(payload), encoding="utf-8")
    try:
        from kronos_journal import emit_rows, settle_journal, write_scoreboard

        emit_rows(rows, asof=sig)
        bars = pd.read_csv(BARS, parse_dates=["trade_date"]) if BARS.is_file() else pd.DataFrame()
        settle_journal(bars)
        write_scoreboard()
    except Exception as exc:
        print(f"kronos journal skip: {exc}")
    print(f"wrote {OUT_MD} ({n_ok}/{len(rows)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
