# -*- coding: utf-8 -*-
"""清仓后缩量回踩日历：已清票 lead 亮了就记账。不是买单。不写 score_v3。"""
from __future__ import annotations

from sold_pullback_calendar import (
    first_lead_after,
    merge_sold_events,
)


def test_drops_names_still_held():
    events = [
        {"ts_code": "688025.SH", "name": "杰普特", "last_held": "20260827", "account": "aggressive"},
        {"ts_code": "601869.SH", "name": "长飞光纤", "last_held": "20260827", "account": "aggressive"},
    ]
    extra = [{"ts_code": "688012.SH", "name": "中微公司", "last_held": "20260831", "account": "aggressive"}]
    got = merge_sold_events(events, extra, held={"601869.SH"})
    codes = {r["ts_code"] for r in got}
    assert "688025.SH" in codes
    assert "688012.SH" in codes
    assert "601869.SH" not in codes


def test_keeps_later_last_held_when_duplicate():
    events = [{"ts_code": "688025.SH", "name": "杰普特", "last_held": "20260819", "account": "aggressive"}]
    extra = [{"ts_code": "688025.SH", "name": "杰普特", "last_held": "20260827", "account": "aggressive"}]
    got = merge_sold_events(events, extra, held=set())
    assert len(got) == 1
    assert got[0]["last_held"] == "20260827"


def test_first_lead_ignores_sell_day_and_before():
    rows = [
        {"trade_date": "2026-08-27", "v3_lead_setup": True},
        {"trade_date": "2026-08-28", "v3_lead_setup": False},
        {"trade_date": "2026-09-01", "v3_lead_setup": True},
        {"trade_date": "2026-09-02", "v3_lead_setup": True},
    ]
    first, all_days = first_lead_after(rows, "20260827")
    assert first == "2026-09-01"
    assert all_days == ["2026-09-01", "2026-09-02"]


def test_first_lead_skips_chase():
    rows = [
        {"trade_date": "2026-08-28", "v3_lead_setup": True, "v3_lead_chase": True},
        {"trade_date": "2026-09-01", "v3_lead_setup": True, "v3_lead_chase": False},
    ]
    first, all_days = first_lead_after(rows, "20260827")
    assert first == "2026-09-01"
    assert all_days == ["2026-09-01"]


def test_first_lead_skips_limit_up():
    rows = [
        {
            "trade_date": "2026-08-28",
            "v3_lead_setup": True,
            "v3_limit_up_today": True,
        },
        {"trade_date": "2026-09-01", "v3_lead_setup": True, "v3_limit_up_today": False},
    ]
    first, all_days = first_lead_after(rows, "20260827")
    assert first == "2026-09-01"
    assert all_days == ["2026-09-01"]


def test_no_lead_yet_is_empty():
    rows = [
        {"trade_date": "2026-08-28", "v3_lead_setup": False},
        {"trade_date": "2026-09-10", "v3_lead_setup": False},
    ]
    first, all_days = first_lead_after(rows, "20260827")
    assert first is None
    assert all_days == []
