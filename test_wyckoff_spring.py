# -*- coding: utf-8 -*-
"""威科夫三指标：配方事先写死。不写 score_v3，不进 B。"""
from __future__ import annotations

import pandas as pd

from v3_lead_overlay import is_limit_up_ret
from wyckoff_spring import (
    BOX_LOOKBACK,
    BOX_WIDTH_MAX,
    BOX_WIDTH_MIN,
    RECOVER_N,
    SPRING_PEN_MAX,
    SPRING_PEN_MIN,
    SPRING_VOLR_MAX,
    detect_name,
    is_limit_down_ret,
)


def _box_days(n: int = BOX_LOOKBACK, vol: float = 1000.0) -> list[dict]:
    """60 日箱：高 12 / 低 10，宽度约 18%。"""
    start = pd.Timestamp("2024-01-02")
    rows = []
    for i in range(n):
        dt = start + pd.offsets.BDay(i)
        if i % 2 == 0:
            o, h, l, c = 11.5, 12.0, 11.3, 11.6
        else:
            o, h, l, c = 10.5, 10.7, 10.0, 10.4
        rows.append(
            {
                "trade_date": dt.normalize(),
                "ts_code": "000001.SZ",
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "vol": vol,
                "amount": vol * c,
            }
        )
    return rows


def _frame(extra: list[dict]) -> pd.DataFrame:
    rows = _box_days()
    last = pd.Timestamp(rows[-1]["trade_date"])
    for j, row in enumerate(extra, start=1):
        rec = dict(row)
        rec.setdefault("trade_date", (last + pd.offsets.BDay(j)).normalize())
        rec.setdefault("ts_code", "000001.SZ")
        rec.setdefault("amount", rec["vol"] * rec["close"])
        rows.append(rec)
    return pd.DataFrame(rows)


def test_spec_is_frozen():
    assert BOX_LOOKBACK == 60
    assert BOX_WIDTH_MIN == 0.12
    assert BOX_WIDTH_MAX == 0.40
    assert SPRING_PEN_MIN == 0.005
    assert SPRING_PEN_MAX == 0.08
    assert SPRING_VOLR_MAX == 1.0
    assert RECOVER_N == 3


def test_same_day_spring_confirms():
    df = _frame(
        [
            {
                "open": 10.3,
                "high": 10.5,
                "low": 9.70,
                "close": 10.20,
                "vol": 600.0,
            },
            {
                "open": 10.2,
                "high": 10.6,
                "low": 10.1,
                "close": 10.40,
                "vol": 900.0,
            },
        ]
    )
    hits = detect_name(df)
    assert len(hits) == 1
    hit = hits[0]
    assert hit["recover_days"] == 1
    assert hit["confirm_date"] == hit["break_date"]
    assert hit["entry_date"] > hit["confirm_date"]
    assert SPRING_PEN_MIN < hit["pen"] <= SPRING_PEN_MAX
    assert hit["volr_break"] < SPRING_VOLR_MAX
    assert BOX_WIDTH_MIN <= hit["box_width"] <= BOX_WIDTH_MAX


def test_limit_down_is_not_spring():
    df = _frame(
        [
            {
                "open": 10.4,
                "high": 10.4,
                "low": 9.36,
                "close": 9.36,
                "vol": 600.0,
            }
        ]
    )
    prev = float(df.iloc[-2]["close"])
    ret = float(df.iloc[-1]["close"]) / prev - 1.0
    assert is_limit_down_ret("000001.SZ", ret)
    assert detect_name(df) == []


def test_high_volume_breakdown_is_not_spring():
    df = _frame(
        [
            {
                "open": 10.3,
                "high": 10.5,
                "low": 9.70,
                "close": 10.20,
                "vol": 2000.0,
            }
        ]
    )
    assert detect_name(df) == []


def test_deep_break_is_not_spring():
    df = _frame(
        [
            {
                "open": 10.0,
                "high": 10.2,
                "low": 8.90,
                "close": 10.10,
                "vol": 600.0,
            }
        ]
    )
    assert detect_name(df) == []


def test_recover_on_day_3_confirms():
    df = _frame(
        [
            {
                "open": 10.2,
                "high": 10.3,
                "low": 9.70,
                "close": 9.85,
                "vol": 600.0,
            },
            {
                "open": 9.85,
                "high": 9.95,
                "low": 9.75,
                "close": 9.90,
                "vol": 700.0,
            },
            {
                "open": 9.90,
                "high": 10.40,
                "low": 9.88,
                "close": 10.25,
                "vol": 800.0,
            },
            {
                "open": 10.25,
                "high": 10.50,
                "low": 10.10,
                "close": 10.40,
                "vol": 900.0,
            },
        ]
    )
    hits = detect_name(df)
    assert len(hits) == 1
    assert hits[0]["recover_days"] == 3
    assert hits[0]["confirm_date"] > hits[0]["break_date"]


def test_no_recover_within_n_is_not_spring():
    extra = []
    for _ in range(RECOVER_N + 1):
        extra.append(
            {
                "open": 9.80,
                "high": 9.90,
                "low": 9.60,
                "close": 9.70,
                "vol": 600.0,
            }
        )
    df = _frame(extra)
    assert detect_name(df) == []


def test_narrow_range_is_not_a_box():
    start = pd.Timestamp("2024-01-02")
    rows = []
    for i in range(BOX_LOOKBACK + 1):
        dt = start + pd.offsets.BDay(i)
        rows.append(
            {
                "trade_date": dt.normalize(),
                "ts_code": "000001.SZ",
                "open": 11.0,
                "high": 11.05,
                "low": 10.95,
                "close": 11.0,
                "vol": 1000.0,
                "amount": 11000.0,
            }
        )
    rows[-1].update({"low": 10.80, "close": 11.0, "vol": 600.0})
    assert detect_name(pd.DataFrame(rows)) == []


def test_cyb_limit_down_threshold():
    assert is_limit_down_ret("300760.SZ", -0.195)
    assert not is_limit_down_ret("300760.SZ", -0.10)
    assert is_limit_up_ret("300760.SZ", 0.195)


def test_b_gate_rejects_weak_oos():
    from wyckoff_spring import b_gate

    weak = {"n_fwd5": 30, "fwd_5d": 0.004, "ex_5d": 0.001}
    strong_is = {"n_fwd5": 50, "fwd_5d": 0.02}
    inc = {"n_fwd5": 12, "fwd_5d": 0.02}
    gate = b_gate(strong_is, weak, inc)
    assert gate["pass"] is False
    assert gate["live_b"] is False
    assert any("对照 5d" in r for r in gate["reasons"])


# ── 切分自检：两窗统计不许在切分失效时仍被当成证据 ──────────────────
def _cal(n: int) -> list[str]:
    start = pd.Timestamp("2025-01-02")
    return [(start + pd.offsets.BDay(i)).date().isoformat() for i in range(n)]


def test_split_self_check_catches_identical_windows():
    from flag_needle_tracker import date_split, purge_is_overlap
    from wyckoff_spring import split_self_check

    cal = _cal(100)
    hits = [{"entry_date": d} for d in cal]
    same = {"n": len(hits)}
    # 切分失效的签名：两窗拿到同一批事件
    chk = split_self_check(cal, set(cal), set(cal), hits, same, same)
    assert chk["ok"] is False
    assert any("相交" in p for p in chk["problems"])
    assert any("切分未生效" in p for p in chk["problems"])
    assert chk["fail_closed"] is True


def test_split_self_check_passes_on_real_split():
    from flag_needle_tracker import date_split, purge_is_overlap
    from wyckoff_spring import IS_FRAC, split_self_check

    cal = _cal(100)
    is_dates, oos_dates = date_split(cal, IS_FRAC)
    is_dates = purge_is_overlap(is_dates, oos_dates, cal)
    purged = set(cal) - is_dates - oos_dates
    hits = [{"entry_date": d} for d in cal]
    is_s = {"n": sum(1 for h in hits if h["entry_date"] in is_dates)}
    oos_s = {"n": sum(1 for h in hits if h["entry_date"] in oos_dates)}
    chk = split_self_check(cal, is_dates, oos_dates, hits, is_s, oos_s)
    assert chk["ok"] is True, chk["problems"]
    assert chk["checks"]["oos_share"] == round(1.0 - IS_FRAC, 4)
    assert chk["checks"]["purged_events"] == len(purged)
    assert is_s["n"] + oos_s["n"] + len(purged) == len(hits)


def test_split_self_check_flags_event_outside_calendar():
    from flag_needle_tracker import date_split, purge_is_overlap
    from wyckoff_spring import IS_FRAC, split_self_check

    cal = _cal(100)
    is_dates, oos_dates = date_split(cal, IS_FRAC)
    is_dates = purge_is_overlap(is_dates, oos_dates, cal)
    hits = [{"entry_date": d} for d in cal] + [{"entry_date": "1999-01-01"}]
    is_s = {"n": sum(1 for h in hits if h["entry_date"] in is_dates)}
    oos_s = {"n": sum(1 for h in hits if h["entry_date"] in oos_dates)}
    chk = split_self_check(cal, is_dates, oos_dates, hits, is_s, oos_s)
    assert chk["ok"] is False
    assert any("不在日历内" in p for p in chk["problems"])
    assert chk["checks"]["uncovered_events"] == 1


def test_split_self_check_flags_reversed_ratio():
    from wyckoff_spring import split_self_check

    cal = _cal(100)
    dates = set(cal[:70]), set(cal[70:])
    hits = [{"entry_date": d} for d in cal]
    # 对照窗事件数反而更多 → 比例反了
    is_s = {"n": 20}
    oos_s = {"n": 80}
    chk = split_self_check(cal, dates[0], dates[1], hits, is_s, oos_s)
    assert chk["ok"] is False
    assert any("比例反了" in p for p in chk["problems"])


def test_entry_is_next_bar_after_confirm():
    df = _frame(
        [
            {
                "open": 10.3,
                "high": 10.5,
                "low": 9.70,
                "close": 10.20,
                "vol": 600.0,
            },
            {
                "open": 10.2,
                "high": 10.6,
                "low": 10.1,
                "close": 10.40,
                "vol": 900.0,
            },
            {
                "open": 10.4,
                "high": 10.8,
                "low": 10.3,
                "close": 10.70,
                "vol": 900.0,
            },
        ]
    )
    hit = detect_name(df)[0]
    dates = list(pd.to_datetime(df["trade_date"]))
    confirm_i = dates.index(pd.Timestamp(hit["confirm_date"]))
    entry_i = dates.index(pd.Timestamp(hit["entry_date"]))
    assert entry_i == confirm_i + 1
