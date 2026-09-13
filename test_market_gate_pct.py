# -*- coding: utf-8 -*-
"""market_gate 指数涨跌必须用收盘相对昨收，不能把 tushare 百分点当小数。"""
from __future__ import annotations

import pandas as pd

from market_gate import D1_DROP_PCT, _check_D1, _enrich_index


def _sse_like(rows: list[dict]) -> pd.DataFrame:
    return _enrich_index(pd.DataFrame(rows))


def test_tushare_quiet_down_day_is_not_d1():
    """2026-08-24 实盘：pct_chg=-0.5939 百分点，旧启发式会触发假 D1。"""
    df = _sse_like(
        [
            {
                "trade_date": 20260821,
                "close": 3905.2026,
                "pre_close": 3898.0,
                "pct_chg": 0.1845,
                "amount": 1.0,
            },
            {
                "trade_date": 20260824,
                "close": 3882.0079,
                "pre_close": 3905.2026,
                "pct_chg": -0.5939,
                "amount": 1.0,
            },
        ]
    )
    as_of = pd.Timestamp("2026-08-24")
    pct = float(df.iloc[-1]["pct_chg"])
    assert -0.007 < pct < -0.005, pct
    on, reason = _check_D1(df, pd.DataFrame(), as_of)
    assert not on, reason
    assert pct > -D1_DROP_PCT


def test_true_three_percent_drop_still_d1():
    df = _sse_like(
        [
            {
                "trade_date": 20260821,
                "close": 4000.0,
                "pre_close": 3990.0,
                "pct_chg": 0.25,
                "amount": 1.0,
            },
            {
                "trade_date": 20260824,
                "close": 3870.0,
                "pre_close": 4000.0,
                "pct_chg": -3.25,
                "amount": 1.0,
            },
        ]
    )
    on, reason = _check_D1(df, pd.DataFrame(), pd.Timestamp("2026-08-24"))
    assert on
    assert "D1:上证单日-3.3%" in reason or "D1:上证单日-3.2%" in reason


if __name__ == "__main__":
    test_tushare_quiet_down_day_is_not_d1()
    test_true_three_percent_drop_still_d1()
    print("ok")
