# -*- coding: utf-8 -*-
"""Grid search V3_W_LAUNCH / REVERSAL / VOLUME_RHYTHM / FACTOR on paper-AB style 5d/10d."""

from __future__ import annotations

import argparse
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring import (
    PRIMARY_ELIGIBLE_COL,
    blend_score_v3_components,
    score_panel_by_date,
)
from universe import CANDIDATE_TS_CODES
from volume_factors import compute_volume_rhythm_panel

INPUT_FACTORS = ROOT / "data" / "input_data_with_factors.csv"
INPUT_PRICES = ROOT / "data" / "input_data.csv"
OUTPUT_MD = ROOT / "output" / "v3_weight_tune_report.md"
TOP_N = 10


def _load_prices() -> pd.DataFrame:
    df = pd.read_csv(INPUT_PRICES)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df[df["ts_code"].isin(CANDIDATE_TS_CODES)].sort_values(["ts_code", "trade_date"])


def _forward_avg(prices: pd.DataFrame, reco_date: pd.Timestamp, codes: list[str], horizon: int) -> float:
    all_dates = sorted(prices["trade_date"].unique())
    if reco_date not in all_dates:
        return float("nan")
    i0 = all_dates.index(reco_date)
    if i0 + horizon >= len(all_dates):
        return float("nan")
    t1 = all_dates[i0 + horizon]
    p0 = prices[prices["trade_date"] == reco_date].set_index("ts_code")["close"]
    p1 = prices[prices["trade_date"] == t1].set_index("ts_code")["close"]
    rets = []
    for c in codes:
        if c in p0.index and c in p1.index and p0[c] > 0:
            rets.append(float(p1[c] / p0[c] - 1))
    return float(np.mean(rets)) if rets else float("nan")


def _weight_grid(step: float = 0.05):
    vals = [round(x, 2) for x in np.arange(0.10, 0.55 + 1e-9, step)]
    for wl, wr, wv in itertools.product(vals, repeat=3):
        wf = round(1.0 - wl - wr - wv, 2)
        if wf < 0.05 or wf > 0.35:
            continue
        if abs(wl + wr + wv + wf - 1.0) > 1e-6:
            continue
        yield wl, wr, wv, wf


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=30, help="recent trading days to evaluate")
    parser.add_argument("--step", type=float, default=0.05)
    parser.add_argument("--apply-best", action="store_true", help="write best weights to scoring_config.py")
    args = parser.parse_args()

    factors = pd.read_csv(INPUT_FACTORS)
    factors["trade_date"] = pd.to_datetime(factors["trade_date"])
    factors = factors[factors["ts_code"].isin(CANDIDATE_TS_CODES)]
    if "volume_rhythm_score" not in factors.columns:
        factors = compute_volume_rhythm_panel(factors)

    print("scoring panel ...")
    scored = score_panel_by_date(factors)
    prices = _load_prices()
    dates = sorted(scored["trade_date"].unique())[-args.days :]

    cache: dict[pd.Timestamp, pd.DataFrame] = {}
    for d in dates:
        day = scored[scored["trade_date"] == d].copy()
        elig = day[day[PRIMARY_ELIGIBLE_COL].astype(bool)].copy()
        if elig.empty:
            continue
        elig["score_v3_launch"] = pd.to_numeric(elig.get("score_v3_launch"), errors="coerce")
        elig["score_v3_reversal"] = pd.to_numeric(elig.get("score_v3_reversal"), errors="coerce")
        elig["score_v3_rhythm"] = pd.to_numeric(elig.get("score_v3_rhythm"), errors="coerce")
        if "score_v2_factor" in elig.columns:
            elig["_factor"] = pd.to_numeric(elig["score_v2_factor"], errors="coerce")
        else:
            elig["_factor"] = pd.to_numeric(elig["score_v2"], errors="coerce")
        cache[pd.Timestamp(d)] = elig

    eval_dates = [d for d in cache if _forward_avg(prices, d, list(cache[d]["ts_code"]), 5) == _forward_avg(prices, d, list(cache[d]["ts_code"]), 5)]
    eval_dates = []
    for d, elig in cache.items():
        probe = elig["ts_code"].head(TOP_N).tolist()
        if not np.isnan(_forward_avg(prices, d, probe, 5)):
            eval_dates.append(d)

    print(f"eval dates with 5d forward: {len(eval_dates)}")

    rows = []
    for wl, wr, wv, wf in _weight_grid(args.step):
        r5, r10, n = [], [], 0
        for d in eval_dates:
            elig = cache[d]
            score = blend_score_v3_components(
                elig,
                wl=wl,
                wr=wr,
                wv=wv,
                wf=wf,
                launch=elig["score_v3_launch"],
                reversal=elig["score_v3_reversal"],
                rhythm=elig["score_v3_rhythm"],
                factor=elig["_factor"],
            )
            pick = elig.assign(_score=score).nlargest(TOP_N, "_score")
            codes = pick["ts_code"].tolist()
            a5 = _forward_avg(prices, d, codes, 5)
            a10 = _forward_avg(prices, d, codes, 10)
            if not np.isnan(a5):
                r5.append(a5)
            if not np.isnan(a10):
                r10.append(a10)
            n += 1
        if not r5:
            continue
        avg5 = float(np.mean(r5))
        avg10 = float(np.mean(r10)) if r10 else float("nan")
        obj = avg5 + (0.5 * avg10 if not np.isnan(avg10) else 0.0)
        rows.append({
            "wl": wl, "wr": wr, "wv": wv, "wf": wf,
            "pick_avg_5d": avg5, "pick_avg_10d": avg10, "objective": obj, "n_days": len(r5),
        })

    if not rows:
        print("no valid grid results")
        return

    res = pd.DataFrame(rows).sort_values("objective", ascending=False)
    best = res.iloc[0]
    print("\nTop 5 weight combos:")
    print(res.head(5).to_string(index=False, float_format=lambda x: f"{x:.4f}"))

    lines = [
        "# V3 weight tune report",
        "",
        f"- eval days: {len(eval_dates)}",
        f"- grid step: {args.step}",
        "",
        "## Best",
        f"- V3_W_LAUNCH = {best['wl']:.2f}",
        f"- V3_W_REVERSAL = {best['wr']:.2f}",
        f"- V3_W_VOLUME_RHYTHM = {best['wv']:.2f}",
        f"- V3_W_FACTOR = {best['wf']:.2f}",
        f"- pick_avg_5d = {best['pick_avg_5d']:.4f}",
        f"- pick_avg_10d = {best['pick_avg_10d']:.4f}",
        "",
        "## Top 10",
        res.head(10).to_markdown(index=False, floatfmt=".4f"),
    ]
    OUTPUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nreport: {OUTPUT_MD}")

    if args.apply_best:
        cfg = ROOT / "scoring_config.py"
        t = cfg.read_text(encoding="utf-8")
        import re
        t = re.sub(r"V3_W_LAUNCH = [0-9.]+", f"V3_W_LAUNCH = {best['wl']:.2f}", t, count=1)
        t = re.sub(r"V3_W_REVERSAL = [0-9.]+", f"V3_W_REVERSAL = {best['wr']:.2f}", t, count=1)
        t = re.sub(r"V3_W_VOLUME_RHYTHM = [0-9.]+", f"V3_W_VOLUME_RHYTHM = {best['wv']:.2f}", t, count=1)
        t = re.sub(r"V3_W_FACTOR = [0-9.]+", f"V3_W_FACTOR = {best['wf']:.2f}", t, count=1)
        cfg.write_text(t, encoding="utf-8")
        print("applied best weights to scoring_config.py")


if __name__ == "__main__":
    main()
