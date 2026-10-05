# -*- coding: utf-8 -*-
"""交易日历解析：节假日必须被认（G14 回归测试，全离线）。"""
from __future__ import annotations

import datetime as dt

import pytest

import trade_calendar as tc

# 2026-09-24 之后：9/25-9/27 中秋休市 → 下一交易日 20260928（周一）
CAL_SEP = [
    "20260921", "20260922", "20260923", "20260924",
    "20260928", "20260929", "20260930",
    "20261008", "20261009",
]


def test_next_trade_day_skips_holiday():
    assert tc.next_trade_day("20260924", cal=CAL_SEP) == "20260928"
    assert tc.next_trade_day("2026-09-24", cal=CAL_SEP) == "20260928"
    assert tc.next_trade_day(dt.date(2026, 9, 24), cal=CAL_SEP) == "20260928"


def test_next_trade_day_nth_skips_weekend_and_holiday():
    # 9/24 之后交易日依次 9/28(一) 9/29 9/30 10/8 10/9 —— 10/1-10/7 国庆休市
    assert tc.next_trade_day("20260924", 1, cal=CAL_SEP) == "20260928"
    assert tc.next_trade_day("20260924", 2, cal=CAL_SEP) == "20260929"
    assert tc.next_trade_day("20260924", 4, cal=CAL_SEP) == "20261008"
    assert tc.next_trade_day("20260924", 5, cal=CAL_SEP) == "20261009"


def test_next_trade_day_returns_none_when_window_exhausted():
    assert tc.next_trade_day("20261009", 1, cal=CAL_SEP) is None


def test_weekday_only_would_be_wrong():
    """锁定旧口径的错：只跳周末会把休市日 9/25 当成下一交易日。"""
    assert tc._weekday_skip("20260924").strftime("%Y%m%d") == "20260925"
    assert tc.next_trade_day("20260924", cal=CAL_SEP) != "20260925"


def test_source_is_calendar_when_calendar_available(monkeypatch):
    monkeypatch.setattr(tc, "next_trade_day", lambda asof, n=1: "20260928")
    day, src = tc.next_trade_day_with_source("20260924")
    assert (day, src) == ("20260928", "tushare_trade_cal")


def test_fallback_is_loud_and_keeps_reason(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("no network")

    monkeypatch.setattr(tc, "open_days", _boom)
    tc._CACHE.clear()
    day, src = tc.next_trade_day_with_source("20260924")
    assert day == "20260925"                       # 降级 = 旧口径
    assert src.startswith("weekday_fallback(")      # 但来源带原因，不静默
    assert "RuntimeError" in src
    tc._CACHE.clear()


def test_bad_date_raises():
    with pytest.raises(ValueError):
        tc.next_trade_day("2026-9-24x", cal=CAL_SEP)
