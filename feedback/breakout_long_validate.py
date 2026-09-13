# -*- coding: utf-8 -*-
"""45 日扩展窗口验证。运行: python feedback/breakout_long_validate.py"""
from __future__ import annotations
import sys
from pathlib import Path
import pandas as pd
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scoring import EXPERIMENT_MODE_BREAKOUT, EXPERIMENT_MODE_LAUNCH_BOOST, score_cross_section, top_n_dual_quality_breakout, top_n_eligible
from universe import CANDIDATE_TS_CODES
INPUT_FACTORS = ROOT / "data" / "input_data_with_factors.csv"
OUT_MD = ROOT / "output" / "breakout_long_validate.md"
LONG_DAYS = 45
TOP_N = 10
VARIANTS = [("baseline", {}), ("v3 launch_boost", {"experiment_mode": EXPERIMENT_MODE_LAUNCH_BOOST}), ("breakout", {"experiment_mode": EXPERIMENT_MODE_BREAKOUT})]

def _load_prices():
    df = pd.read_csv(INPUT_FACTORS)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df.sort_values(["ts_code", "trade_date"])

def _fwd3(prices, dates, reco):
    if reco not in dates:
        return pd.Series(dtype=float)
    i0 = dates.index(reco)
    if i0 + 3 >= len(dates):
        return pd.Series(dtype=float)
    t1 = dates[i0 + 3]
    p0 = prices[prices["trade_date"] == reco].set_index("ts_code")["close"]
    p1 = prices[prices["trade_date"] == t1].set_index("ts_code")["close"]
    common = p0.index.intersection(p1.index)
    return (p1[common] / p0[common] - 1)

def _eval_top(codes, fwd3):
    f3 = fwd3.dropna()
    if len(f3) < 10:
        return None
    oracle = set(f3.nlargest(10).index)
    pick = fwd3.reindex(list(codes)).dropna()
    if pick.empty:
        return None
    return {"overlap": len(codes & oracle), "pick_avg": float(pick.mean()), "pool_avg": float(f3.mean())}

def main():
    prices = _load_prices()
    dates = sorted(prices["trade_date"].unique())
    test_dates = [d for d in dates[:-3][-LONG_DAYS:]]
    rows = []
    has_ret10 = "ret_10d" in prices.columns and prices["ret_10d"].notna().any()
    for reco in test_dates:
        day = prices[(prices["trade_date"] == reco) & (prices["ts_code"].isin(CANDIDATE_TS_CODES))]
        if len(day) < 50:
            continue
        fwd3 = _fwd3(prices, dates, reco)
        if fwd3.empty:
            continue
        scored_base = score_cross_section(day)
        scored_bo = score_cross_section(day, experiment_mode=EXPERIMENT_MODE_BREAKOUT)
        for label, kw in VARIANTS:
            sc = score_cross_section(day, **kw)
            top = top_n_eligible(sc, TOP_N)
            if top.empty:
                continue
            ev = _eval_top(set(top["ts_code"].astype(str)), fwd3)
            if ev:
                rows.append({"variant": label, **ev})
        dual = top_n_dual_quality_breakout(scored_base, scored_bo, n_quality=5, n_breakout=5)
        if not dual.empty:
            ev = _eval_top(set(dual["ts_code"].astype(str)), fwd3)
            if ev:
                rows.append({"variant": "dual 5+5", **ev})
    if not rows:
        OUT_MD.write_text("# breakout 长窗口\n\n_无样本_\n", encoding="utf-8")
        print(OUT_MD)
        return
    import numpy as np
    df = pd.DataFrame(rows)
    base = float(df[df["variant"] == "baseline"]["overlap"].mean())
    lines = ["# breakout 长窗口（45日）", "", f"ret_10d 在因子表: {'是' if has_ret10 else '否'}", "", "| 变体 | 重合/10 | vs baseline |", "|------|---------|-------------|"]
    for label, _ in VARIANTS + [("dual 5+5", {})]:
        sub = df[df["variant"] == label]
        if sub.empty:
            continue
        ov = float(sub["overlap"].mean())
        d = ov - base if label != "baseline" else 0
        lines.append(f"| {label} | {ov:.2f} | {d:+.2f} |")
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"报告: {OUT_MD}")

if __name__ == "__main__":
    main()
