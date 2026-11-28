# -*- coding: utf-8 -*-
"""旗×针组合账本：追加去重、排除掩码、日期切分。不写 score_v3。"""
from __future__ import annotations

import pandas as pd

from flag_needle_tracker import (
    append_rows,
    combo_id,
    date_split,
    eval_combo,
    fill_fwd_5d,
    keep_mask,
    pick_winners,
    purge_is_overlap,
    search_flag,
)


def test_keep_mask_exclude_and_buy():
    df = pd.DataFrame(
        {
            "Momentum": ["sell", "neutral", "buy"],
            "OBV": ["buy", "sell", "buy"],
        }
    )
    assert keep_mask(df, ("Momentum",), "ex").tolist() == [False, True, True]
    assert keep_mask(df, ("Momentum",), "buy").tolist() == [False, False, True]
    assert keep_mask(df, ("Momentum", "OBV"), "ex").tolist() == [False, False, True]


def test_combo_id_stable():
    assert combo_id("ex", ("Momentum", "OBV")) == "ex:Momentum+OBV"


def test_date_split_holds_out_tail():
    days = [f"2026-06-{i:02d}" for i in range(1, 11)]
    is_d, oos_d = date_split(days, is_frac=0.70)
    assert max(is_d) < min(oos_d)
    assert len(is_d) + len(oos_d) == 10


def test_date_split_too_few_dates_empty_oos():
    days = [f"2026-06-{i:02d}" for i in range(1, 6)]
    is_d, oos_d = date_split(days, is_frac=0.70)
    assert oos_d == set()
    assert len(is_d) == 5


def test_purge_is_overlap_drops_straddle():
    calendar = [f"2026-06-{i:02d}" for i in range(1, 21)]
    is_d = {f"2026-06-{i:02d}" for i in range(1, 12)}
    oos_d = {f"2026-06-{i:02d}" for i in range(15, 21)}
    kept = purge_is_overlap(is_d, oos_d, calendar)
    assert "2026-06-10" not in kept
    assert "2026-06-01" in kept


def test_append_rows_dedupes_same_day_code():
    a = pd.DataFrame(
        {
            "trade_date": ["2026-09-07"],
            "ts_code": ["300308.SZ"],
            "name": ["中际"],
            "RSI": ["neutral"],
        }
    )
    b = pd.DataFrame(
        {
            "trade_date": ["2026-09-07"],
            "ts_code": ["300308.SZ"],
            "name": ["中际旭创"],
            "RSI": ["sell"],
        }
    )
    out = append_rows(a, b)
    assert len(out) == 1
    assert str(out.iloc[0]["RSI"]) == "sell"
    assert str(out.iloc[0]["name"]) == "中际旭创"


def test_eval_combo_gap_vs_baseline():
    fwd = pd.Series([0.10, 0.00, -0.04])
    mask = pd.Series([True, True, False])
    rec = eval_combo(fwd, mask, base_mean=0.02)
    assert rec["n"] == 2
    assert abs(rec["mean_5d"] - 0.05) < 1e-9
    assert abs(rec["gap"] - 0.03) < 1e-9


def test_fill_fwd_5d_nan_until_plus5():
    prices = pd.DataFrame(
        {
            "ts_code": ["AAA"] * 7,
            "trade_date": pd.date_range("2026-06-01", periods=7, freq="B"),
            "close": [10.0, 10.0, 10.0, 10.0, 10.0, 11.0, 11.0],
        }
    )
    ledger = pd.DataFrame(
        {
            "trade_date": ["2026-06-01", "2026-06-08"],
            "ts_code": ["AAA", "AAA"],
            "name": ["x", "x"],
        }
    )
    out = fill_fwd_5d(ledger, prices)
    d1 = out.loc[out["trade_date"] == "2026-06-01", "fwd_5d"].iloc[0]
    d2 = out.loc[out["trade_date"] == "2026-06-08", "fwd_5d"].iloc[0]
    assert abs(float(d1) - 0.10) < 1e-9
    assert pd.isna(d2)


def test_search_flag_returns_list():
    rows = []
    for i, d in enumerate(["2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04"]):
        rows.append(
            {
                "trade_date": d,
                "v3_lead_setup": True,
                "fwd_5d": 0.01 if i < 2 else 0.08,
                "Momentum": "buy" if i != 3 else "sell",
                "RSI": "neutral",
                "OBV": "buy",
                "ADX": "buy",
                "MACD_Trend": "neutral",
            }
        )
    df = pd.DataFrame(rows)
    is_d, oos_d = {"2026-06-01", "2026-06-02"}, {"2026-06-03", "2026-06-04"}
    found = search_flag(df, "v3_lead_setup", is_dates=is_d, oos_dates=oos_d)
    assert isinstance(found, list)


def test_pick_winners_ranks_by_is_gap():
    rows = [
        {"n_is": 50, "gap_is": 0.01, "n_oos": 40, "gap_oos": 0.90, "combo": "a"},
        {"n_is": 50, "gap_is": 0.20, "n_oos": 25, "gap_oos": 0.05, "combo": "b"},
        {"n_is": 50, "gap_is": 0.15, "n_oos": 5, "gap_oos": 0.80, "combo": "c"},
        {"n_is": 10, "gap_is": 0.99, "n_oos": 40, "gap_oos": 0.50, "combo": "d"},
    ]
    win = pick_winners(rows, k=3)
    assert [r["combo"] for r in win] == ["b", "c", "a"]
