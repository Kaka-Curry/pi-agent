#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量回填 technicals_YYYYMMDD.csv（优化：OHLC 只读一次）。

用法：
  python3 script_backfill_technicals.py --days 120
  python3 script_backfill_technicals.py --days 90 --limit 10

Called by: agent/shell before long-window stability validation.
Reads: data/input_data.csv (trade_date YYYY-MM-DD, ts_code, open/high/low/close/vol)
Writes: output/technicals/technicals_YYYYMMDD.csv
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
if str(WEB) not in sys.path:
    sys.path.insert(0, str(WEB))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tradingview_technicals import compute_technicals  # type: ignore
from technicals_recap import (  # noqa: E402
    TECH_OUTPUT_DIR,
    _extract_indicator_actions,
    get_name,
)

INPUT_CSV = ROOT / "data" / "input_data.csv"


def _missing_dates(n_days: int) -> list[str]:
    df = pd.read_csv(INPUT_CSV, usecols=["trade_date"])
    days = sorted(pd.to_datetime(df["trade_date"]).dropna().unique())
    window = days[-n_days:]
    have = set()
    for f in TECH_OUTPUT_DIR.glob("technicals_20*.csv"):
        if "validation" in f.name:
            continue
        have.add(pd.to_datetime(f.stem.replace("technicals_", "")[:8], format="%Y%m%d"))
    return [d.strftime("%Y-%m-%d") for d in window if d not in have]


def _record_from_report(as_of: str, code: str, report) -> dict:
    actions = _extract_indicator_actions(report)
    return {
        "trade_date": as_of,
        "ts_code": code,
        "name": get_name(code),
        "close": report.close,
        "overall_rating": report.overall.rating_zh,
        "overall_buy": report.overall.buy,
        "overall_neutral": report.overall.neutral,
        "overall_sell": report.overall.sell,
        "osc_rating": report.oscillators.rating_zh,
        "osc_buy": report.oscillators.buy,
        "osc_neutral": report.oscillators.neutral,
        "osc_sell": report.oscillators.sell,
        "ma_rating": report.moving_averages.rating_zh,
        "ma_buy": report.moving_averages.buy,
        "ma_neutral": report.moving_averages.neutral,
        "ma_sell": report.moving_averages.sell,
        "RSI": actions.get("相对强弱指数 RSI", ""),
        "KDJ_K": actions.get("随机指标 %K", ""),
        "KDJ_D": actions.get("随机指标 %D", ""),
        "CCI": actions.get("顺势指标 CCI", ""),
        "ADX": actions.get("平均趋向指标 ADX", ""),
        "MACD": actions.get("MACD Level", ""),
        "MACD_Trend": actions.get("MACD 柱趋势", ""),
        "AO": actions.get("动量震荡指标 AO", ""),
        "Momentum": actions.get("动量指标 Momentum", ""),
        "StochRSI": actions.get("随机 RSI", ""),
        "WilliamsR": actions.get("威廉指标 %R", ""),
        "UO": actions.get("终极震荡指标 UO", ""),
        "OBV": actions.get("OBV 量价信号", ""),
        "Aroon": actions.get("阿隆指标 Aroon", ""),
        "BullBear": actions.get("牛熊力度 Bull Bear", ""),
        "raw_values_json": json.dumps(report.raw_values, ensure_ascii=False),
        "pivot_r1": round(report.pivot_classic.get("R1", 0), 2),
        "pivot_s1": round(report.pivot_classic.get("S1", 0), 2),
    }


def backfill_one_day(as_of: str, by_code: dict[str, pd.DataFrame]) -> Path | None:
    as_ts = pd.to_datetime(as_of)
    records = []
    errors = 0
    for code, hist in by_code.items():
        sub = hist[hist["trade_date"] <= as_ts]
        if len(sub) < 60:
            errors += 1
            continue
        report = compute_technicals(sub, ts_code=code)
        if report is None:
            errors += 1
            continue
        records.append(_record_from_report(as_of, code, report))
    if not records:
        print(f"  SKIP empty {as_of}")
        return None
    out = TECH_OUTPUT_DIR / f"technicals_{as_of.replace('-', '')}.csv"
    TECH_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(records).to_csv(out, index=False, encoding="utf-8-sig")
    print(f"  OK {as_of} n={len(records)} skip={errors} -> {out.name}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=120, help="回看交易日窗口")
    ap.add_argument("--limit", type=int, default=0, help="最多回填几天（0=全部缺失）")
    args = ap.parse_args()

    miss = _missing_dates(args.days)
    if args.limit > 0:
        miss = miss[: args.limit]
    print(f"missing in last {args.days}d: {len(miss)}")
    if not miss:
        print("nothing to do")
        return

    t0 = time.time()
    print("loading OHLC once…")
    df = pd.read_csv(INPUT_CSV)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    for c in ("open", "high", "low", "close", "vol"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    by_code = {
        str(code): g.sort_values("trade_date").reset_index(drop=True)
        for code, g in df.groupby("ts_code")
    }
    print(f"codes={len(by_code)} load_s={time.time()-t0:.1f}")

    done = 0
    for i, as_of in enumerate(miss, 1):
        print(f"[{i}/{len(miss)}] {as_of}")
        backfill_one_day(as_of, by_code)
        done += 1
    print(f"done {done} days in {(time.time()-t0)/60:.1f} min")


if __name__ == "__main__":
    main()
