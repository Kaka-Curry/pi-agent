# -*- coding: utf-8 -*-
"""旗×条件切片：事先写死的特点，不写 score_v3。"""
from __future__ import annotations

import pandas as pd

from flag_needle_conditions import (
    attach_location,
    condition_mask,
    search_flag_conditions,
)


def test_condition_mask_adx_and_early_hist():
    df = pd.DataFrame(
        {
            "ADX": ["neutral", "buy", "sell"],
            "MACD": ["sell", "buy", "sell"],
            "MACD_Trend": ["buy", "buy", "sell"],
            "OBV": ["buy", "buy", "sell"],
            "bias_ma20": [-0.02, 0.10, 0.00],
        }
    )
    assert condition_mask(df, "adx_chop").tolist() == [True, False, False]
    assert condition_mask(df, "adx_up").tolist() == [False, True, False]
    assert condition_mask(df, "hist_buy_macd_not_buy").tolist() == [True, False, False]
    assert condition_mask(df, "macd_obv_ex").tolist() == [False, True, False]
    assert condition_mask(df, "near_ma20").tolist() == [True, False, True]
    assert condition_mask(df, "above_ma20").tolist() == [False, True, True]


def test_missing_bias_column_is_all_false():
    df = pd.DataFrame({"ADX": ["neutral", "buy"]})
    assert condition_mask(df, "near_ma20").tolist() == [False, False]
    assert condition_mask(df, "ret20_down").tolist() == [False, False]


def test_attach_location_merges_bias():
    ledger = pd.DataFrame(
        {
            "trade_date": ["2026-06-01"],
            "ts_code": ["AAA.SZ"],
            "ADX": ["neutral"],
        }
    )
    prices = pd.DataFrame(
        {
            "trade_date": ["20260601"],
            "ts_code": ["aaa.sz"],
            "bias_ma20": [-0.03],
            "ret_20d": [0.05],
        }
    )
    out = attach_location(ledger, prices)
    assert abs(float(out.iloc[0]["bias_ma20"]) + 0.03) < 1e-9


def test_search_flag_conditions_ranks_by_is():
    rows = []
    for i, d in enumerate(pd.bdate_range("2026-01-02", periods=80)):
        early = i < 40
        rows.append(
            {
                "trade_date": d.strftime("%Y-%m-%d"),
                "v3_washout_setup": True,
                "fwd_5d": 0.08 if early else -0.02,
                "ADX": "neutral",
                "MACD": "sell" if early else "buy",
                "MACD_Trend": "buy" if early else "sell",
                "OBV": "buy",
                "Momentum": "neutral",
                "RSI": "neutral",
                "bias_ma20": -0.02,
                "ret_20d": -0.10,
            }
        )
    df = pd.DataFrame(rows)
    days = [r["trade_date"] for r in rows]
    is_d, oos_d = set(days[:56]), set(days[56:])
    found = search_flag_conditions(df, "v3_washout_setup", is_dates=is_d, oos_dates=oos_d)
    assert found
    assert found[0]["gap_is"] is not None
    gaps = [r["gap_is"] for r in found]
    assert gaps == sorted(gaps, reverse=True)
    assert found[0]["cond_id"] in ("hist_buy", "hist_buy_macd_not_buy")
