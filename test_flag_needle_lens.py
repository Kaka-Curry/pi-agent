# -*- coding: utf-8 -*-
"""旗 × 针对照：确认规则、当日合成、历史 5d 分层。不写 score_v3。"""
from __future__ import annotations

import pandas as pd

from flag_needle_lens import (
    EXCLUDE_BY_FLAG,
    RECIPE_BY_FLAG,
    apply_recipe,
    attach_confirms,
    needle_dir,
    pack_flag_stats,
    summarize_latest,
)


def test_needle_dir_zh_and_en():
    assert needle_dir("buy") == 1
    assert needle_dir("买入") == 1
    assert needle_dir("sell") == -1
    assert needle_dir("卖出") == -1
    assert needle_dir("neutral") == 0
    assert needle_dir("中立") == 0
    assert needle_dir("") == 0


def test_exclude_rsi_not_sell_keeps_neutral():
    df = pd.DataFrame({"RSI": ["sell", "neutral", "buy"]})
    got = apply_recipe(df, "rsi_not_sell").tolist()
    assert got == [False, True, True]


def test_exclude_adx_not_sell_keeps_chop():
    df = pd.DataFrame({"ADX": ["sell", "neutral", "buy"]})
    got = apply_recipe(df, "adx_not_sell").tolist()
    assert got == [False, True, True]


def test_lead_exclude_is_not_and_buy():
    assert EXCLUDE_BY_FLAG["v3_lead_setup"]["recipe"] == "rsi_not_sell"
    assert EXCLUDE_BY_FLAG["v3_prewave_setup"]["recipe"] == "adx_not_sell"
    assert EXCLUDE_BY_FLAG["v3_prewave_hard"]["recipe"] == "adx_not_sell"
    df = pd.DataFrame(
        {
            "MACD_Trend": ["buy", "buy", "sell", "neutral"],
            "RSI": ["neutral", "sell", "buy", "buy"],
        }
    )
    got = apply_recipe(df, "macd_trend_buy_rsi_not_sell").tolist()
    assert got == [True, False, False, False]


def test_prewave_recipe_adx_and_macd_trend_buy():
    df = pd.DataFrame(
        {
            "ADX": ["buy", "buy", "sell"],
            "MACD_Trend": ["buy", "neutral", "buy"],
        }
    )
    got = apply_recipe(df, "adx_buy_macd_trend_buy").tolist()
    assert got == [True, False, False]


def test_washout_obv_buy():
    df = pd.DataFrame({"OBV": ["buy", "neutral", "sell"]})
    assert apply_recipe(df, "obv_buy").tolist() == [True, False, False]


def test_accel_contrary_momentum_or_ao():
    df = pd.DataFrame(
        {
            "Momentum": ["buy", "neutral", "sell"],
            "AO": ["neutral", "buy", "sell"],
        }
    )
    got = apply_recipe(df, "momentum_or_ao_buy").tolist()
    assert got == [True, True, False]


def test_chase_contrary_macd_trend_buy():
    df = pd.DataFrame({"MACD_Trend": ["buy", "neutral"]})
    assert apply_recipe(df, "macd_trend_buy").tolist() == [True, False]


def test_every_live_flag_has_recipe():
    for flag in (
        "v3_lead_setup",
        "v3_prewave_setup",
        "v3_prewave_hard",
        "v3_washout_setup",
        "v3_accel_setup",
        "v3_lead_chase",
    ):
        assert flag in RECIPE_BY_FLAG
        assert RECIPE_BY_FLAG[flag]["role"] in ("confirm", "contrary")


def test_attach_confirms_adds_bool_cols():
    df = pd.DataFrame(
        {
            "ts_code": ["A", "B"],
            "v3_lead_setup": [True, True],
            "MACD_Trend": ["buy", "sell"],
            "RSI": ["neutral", "buy"],
            "ADX": ["buy", "buy"],
            "OBV": ["buy", "buy"],
            "Momentum": ["sell", "sell"],
            "AO": ["sell", "sell"],
        }
    )
    out = attach_confirms(df)
    assert bool(out.loc[0, "needle_ok_v3_lead_setup"]) is True
    assert bool(out.loc[1, "needle_ok_v3_lead_setup"]) is False


def test_pack_flag_stats_splits_confirm_vs_rest():
    df = pd.DataFrame(
        {
            "v3_prewave_setup": [True, True, True, False],
            "needle_ok_v3_prewave_setup": [True, True, False, True],
            "fwd_5d": [0.10, 0.00, -0.08, 0.50],
            "ADX": ["buy", "buy", "sell", "buy"],
            "MACD_Trend": ["buy", "buy", "neutral", "buy"],
            "RSI": ["neutral", "neutral", "sell", "buy"],
            "OBV": ["neutral", "buy", "sell", "buy"],
            "Momentum": ["neutral", "neutral", "buy", "buy"],
        }
    )
    rec = pack_flag_stats(df, "v3_prewave_setup", fwd_col="fwd_5d")
    assert rec["n_flag"] == 3
    assert rec["n_needle_ok"] == 2
    assert rec["n_needle_off"] == 1
    assert abs(rec["mean_5d_flag"] - (0.10 + 0.00 - 0.08) / 3) < 1e-9
    assert abs(rec["mean_5d_needle_ok"] - 0.05) < 1e-9
    assert abs(rec["mean_5d_needle_off"] - (-0.08)) < 1e-9
    assert rec["role"] == "confirm"


def test_pack_require_fwd_drops_unexpired():
    df = pd.DataFrame(
        {
            "v3_washout_setup": [True, True, True],
            "needle_ok_v3_washout_setup": [True, False, True],
            "fwd_5d": [0.10, 0.02, float("nan")],
            "ADX": ["sell", "sell", "sell"],
            "MACD_Trend": ["sell", "sell", "sell"],
            "RSI": ["neutral", "neutral", "neutral"],
            "OBV": ["buy", "sell", "buy"],
            "Momentum": ["sell", "sell", "sell"],
        }
    )
    rec = pack_flag_stats(df, "v3_washout_setup", require_fwd=True)
    assert rec["n_flag"] == 2
    assert rec["n_needle_ok"] == 1
    assert abs(rec["mean_5d_flag"] - 0.06) < 1e-9


def test_summarize_latest_lists_names_and_skips_score():
    df = pd.DataFrame(
        {
            "ts_code": ["300308.SZ", "002384.SZ"],
            "name": ["中际旭创", "东山精密"],
            "v3_prewave_setup": [True, True],
            "v3_prewave_hard": [True, False],
            "v3_lead_setup": [False, False],
            "v3_washout_setup": [False, False],
            "v3_accel_setup": [False, False],
            "v3_lead_chase": [False, False],
            "ADX": ["buy", "neutral"],
            "MACD_Trend": ["buy", "buy"],
            "RSI": ["neutral", "sell"],
            "OBV": ["buy", "neutral"],
            "Momentum": ["neutral", "buy"],
            "AO": ["neutral", "buy"],
            "score_v3": [0.99, 0.98],
        }
    )
    out = attach_confirms(df)
    payload = summarize_latest(out)
    pre = payload["flags"]["v3_prewave_setup"]
    assert pre["n"] == 2
    assert pre["n_needle_ok"] == 1
    names = [r["name"] for r in pre["names"]]
    assert names == ["中际旭创", "东山精密"]
    assert "score_v3" not in payload
    assert payload["writes_main_chain"] is False
