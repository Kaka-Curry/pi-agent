# -*- coding: utf-8 -*-
"""Cheap paper_ab label fill: patch forward 1d/3d/5d/10d without rescoring.

Daily chain only appends the latest reco day, so horizons are NaN until later
closes exist. Full ``--refresh-returns`` rescored every arm (~10min) and was
taken off the daily path; labels then stayed empty. This module only reads
closes and writes pick/daily return columns.

Does not write score_v3.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from feedback.paper_ab_engine import (  # noqa: E402
    ARMS,
    DAILY_COLUMNS,
    DAILY_CSV,
    INPUT_FACTORS,
    PICK_COLUMNS,
    PICKS_CSV,
    TOP_N,
    _load_csv,
    _overlap_col,
    _pick_avg_10d_col,
    _pick_avg_1d_col,
    _pick_avg_5d_col,
    _pick_avg_col,
    _pick_hit_1d_col,
    _pick_hit_5d_col,
    _pick_hit_10d_col,
)

ARCHIVE_DATED = ROOT / "output" / "_archive" / "dated"


def _norm_ts(x) -> pd.Timestamp:
    return pd.Timestamp(x).normalize()


def _date_key(x) -> str:
    return _norm_ts(x).strftime("%Y-%m-%d")


def _load_prices() -> pd.DataFrame:
    if not INPUT_FACTORS.exists():
        return pd.DataFrame()
    df = pd.read_csv(INPUT_FACTORS, usecols=["trade_date", "ts_code", "close"])
    df["trade_date"] = pd.to_datetime(df["trade_date"], format="mixed").dt.normalize()
    df = df.drop_duplicates(["ts_code", "trade_date"], keep="last")
    return df.sort_values(["ts_code", "trade_date"])


def _forward_returns(
    prices: pd.DataFrame, reco_date: pd.Timestamp, codes: list[str]
) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {c: {} for c in codes}
    reco_date = _norm_ts(reco_date)
    all_dates = sorted({_norm_ts(d) for d in prices["trade_date"].unique()})
    if reco_date not in all_dates:
        return out
    i0 = all_dates.index(reco_date)

    def _ret(h: int) -> dict[str, float]:
        if i0 + h >= len(all_dates):
            return {}
        t1 = all_dates[i0 + h]
        p0 = (
            prices[prices["trade_date"] == reco_date]
            .drop_duplicates("ts_code", keep="last")
            .set_index("ts_code")["close"]
        )
        p1 = (
            prices[prices["trade_date"] == t1]
            .drop_duplicates("ts_code", keep="last")
            .set_index("ts_code")["close"]
        )
        res: dict[str, float] = {}
        for c in codes:
            if c in p0.index and c in p1.index:
                v0, v1 = float(p0[c]), float(p1[c])
                if v0 > 0:
                    res[c] = v1 / v0 - 1.0
        return res

    r1, r3, r5, r10 = _ret(1), _ret(3), _ret(5), _ret(10)
    for c in codes:
        out[c]["ret_1d"] = r1.get(c, np.nan)
        out[c]["ret_3d"] = r3.get(c, np.nan)
        out[c]["ret_5d"] = r5.get(c, np.nan)
        out[c]["ret_10d"] = r10.get(c, np.nan)
    return out


def _avg(codes: list[str], fwd: dict[str, dict[str, float]], key: str) -> float:
    vals = [fwd[c][key] for c in codes if c in fwd and pd.notna(fwd[c].get(key))]
    return float(np.mean(vals)) if vals else np.nan


def _hit(codes: list[str], fwd: dict[str, dict[str, float]], key: str) -> float:
    vals = [fwd[c][key] for c in codes if c in fwd and pd.notna(fwd[c].get(key))]
    return float(np.mean([v > 0 for v in vals])) if vals else np.nan


def _load_day_snapshot(reco: pd.Timestamp) -> pd.DataFrame:
    p = ARCHIVE_DATED / f"signal_demo_all_{pd.Timestamp(reco).strftime('%Y%m%d')}.csv"
    if not p.exists():
        return pd.DataFrame()
    df = pd.read_csv(p)
    if "ts_code" not in df.columns:
        return pd.DataFrame()
    df["ts_code"] = df["ts_code"].astype(str)
    return df


def _elig_codes(snap: pd.DataFrame, fallback: list[str]) -> list[str]:
    if snap.empty:
        return list(fallback)
    col = "score_eligible_rank" if "score_eligible_rank" in snap.columns else None
    if col is None:
        return snap["ts_code"].astype(str).tolist()
    return snap.loc[snap[col].astype(bool), "ts_code"].astype(str).tolist()


def _oracle_from_fwd(elig: list[str], fwd: dict[str, dict[str, float]]) -> set[str]:
    ranked = [
        (c, fwd[c]["ret_3d"])
        for c in elig
        if c in fwd and pd.notna(fwd[c].get("ret_3d"))
    ]
    ranked.sort(key=lambda x: -x[1])
    return {c for c, _ in ranked[:TOP_N]}


def fill_forward_labels() -> dict[str, int]:
    """Patch pick-level and daily forward returns. Returns fill counts."""
    prices = _load_prices()
    picks = _load_csv(PICKS_CSV, PICK_COLUMNS)
    daily = _load_csv(DAILY_CSV, DAILY_COLUMNS)
    if picks.empty or prices.empty:
        print("paper_ab_fill_labels: picks or prices empty, skip")
        return {"days": 0, "picks_filled_5d": 0, "daily_filled_5d": 0}

    picks = picks.copy()
    picks["_reco"] = pd.to_datetime(picks["reco_date"], format="mixed").dt.normalize()
    daily = daily.copy()
    daily["_reco"] = pd.to_datetime(daily["reco_date"], format="mixed").dt.normalize()
    daily_idx = {}
    for i, d in enumerate(daily["_reco"]):
        daily_idx[_date_key(d)] = daily.index[i]

    n_pick_5d = 0
    n_daily_5d = 0
    n_oracle = 0
    days = 0
    reco_ts = pd.Timestamp
    for reco, grp in picks.groupby("_reco", sort=True):
        days += 1
        reco_d = reco_ts(reco)
        snap = _load_day_snapshot(reco_d)
        pool = (
            snap["ts_code"].astype(str).tolist()
            if not snap.empty
            else prices.loc[prices["trade_date"] == reco_d, "ts_code"]
            .astype(str)
            .unique()
            .tolist()
        )
        pick_codes = [str(c) for c in grp["ts_code"].tolist()]
        fwd = _forward_returns(prices, reco_d, list(set(pick_codes) | set(pool)))
        oracle = _oracle_from_fwd(_elig_codes(snap, pool), fwd)
        ovals = [fwd[c]["ret_3d"] for c in oracle if c in fwd and pd.notna(fwd[c].get("ret_3d"))]
        pvals = [fwd[c]["ret_3d"] for c in pool if c in fwd and pd.notna(fwd[c].get("ret_3d"))]
        oavg = float(np.mean(ovals)) if ovals else np.nan
        pavg = float(np.mean(pvals)) if pvals else np.nan

        for idx, row in grp.iterrows():
            code = str(row["ts_code"])
            f = fwd.get(code, {})
            for col in ("ret_1d", "ret_3d", "ret_5d"):
                val = f.get(col, np.nan)
                picks.at[idx, col] = val
            if "is_oracle_top10_3d" in picks.columns:
                picks.at[idx, "is_oracle_top10_3d"] = bool(code in oracle)
            if pd.notna(f.get("ret_5d")):
                n_pick_5d += 1

        key = _date_key(reco)
        if key not in daily_idx:
            continue
        di = daily_idx[key]
        daily.at[di, "oracle_avg_3d"] = oavg
        daily.at[di, "pool_avg_3d"] = pavg
        if pd.notna(oavg):
            n_oracle += 1
        for arm in ARMS:
            acodes = [str(c) for c in grp.loc[grp["arm"] == arm, "ts_code"]]
            avg1, hit1 = _avg(acodes, fwd, "ret_1d"), _hit(acodes, fwd, "ret_1d")
            avg3, avg5 = _avg(acodes, fwd, "ret_3d"), _avg(acodes, fwd, "ret_5d")
            hit5 = _hit(acodes, fwd, "ret_5d")
            avg10, hit10 = _avg(acodes, fwd, "ret_10d"), _hit(acodes, fwd, "ret_10d")
            daily.at[di, _pick_avg_1d_col(arm)] = avg1
            daily.at[di, _pick_hit_1d_col(arm)] = hit1
            daily.at[di, _pick_avg_col(arm)] = avg3
            daily.at[di, _pick_avg_5d_col(arm)] = avg5
            daily.at[di, _pick_hit_5d_col(arm)] = hit5
            daily.at[di, _pick_avg_10d_col(arm)] = avg10
            daily.at[di, _pick_hit_10d_col(arm)] = hit10
            daily.at[di, _overlap_col(arm)] = len(set(acodes) & oracle)
            if arm == "baseline":
                daily.at[di, "n_miss_baseline"] = len(oracle - set(acodes))
            if arm == "baseline" and pd.notna(avg5):
                n_daily_5d += 1

    picks = picks.drop(columns=["_reco"])
    daily = daily.drop(columns=["_reco"])
    daily["reco_date"] = pd.to_datetime(daily["reco_date"], format="mixed").dt.strftime(
        "%Y-%m-%d"
    )
    picks.to_csv(PICKS_CSV, index=False, encoding="utf-8-sig")
    daily.to_csv(DAILY_CSV, index=False, encoding="utf-8-sig")
    print(
        f"paper_ab_fill_labels: days={days} pick_rows_with_5d={n_pick_5d} "
        f"daily_baseline_5d={n_daily_5d} oracle_3d={n_oracle}"
    )
    return {
        "days": days,
        "picks_filled_5d": n_pick_5d,
        "daily_filled_5d": n_daily_5d,
        "oracle_filled": n_oracle,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Fill paper_ab forward-return labels only")
    parser.parse_args()
    fill_forward_labels()


if __name__ == "__main__":
    main()
