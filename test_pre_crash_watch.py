# -*- coding: utf-8 -*-
"""pre_crash_watch 阈值：8/18 类情景应亮黄灯，已崩/拥挤不足不亮。"""
from pre_crash_watch import detect_pre_crash_watch


def test_aug18_crowding_drop_fires():
    on, why = detect_pre_crash_watch(
        l1_drop=10.0, top10_median_ret_5d=0.20, l1_state="NEUTRAL"
    )
    assert on
    assert "PRE_CRASH_WATCH" in why


def test_drop_without_crowd_silent():
    on, why = detect_pre_crash_watch(
        l1_drop=10.0, top10_median_ret_5d=0.05, l1_state="NEUTRAL"
    )
    assert not on
    assert why == ""


def test_crowd_without_drop_silent():
    on, _ = detect_pre_crash_watch(
        l1_drop=3.0, top10_median_ret_5d=0.22, l1_state="BULL"
    )
    assert not on


def test_already_crash_no_pre_warn():
    on, _ = detect_pre_crash_watch(
        l1_drop=12.0, top10_median_ret_5d=0.25, l1_state="CRASH"
    )
    assert not on


if __name__ == "__main__":
    test_aug18_crowding_drop_fires()
    test_drop_without_crowd_silent()
    test_crowd_without_drop_silent()
    test_already_crash_no_pre_warn()
    import json
    import tempfile
    from pathlib import Path

    from long_portfolio_recap import fill_dates_in_window

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "h.json"
        p.write_text(
            json.dumps(
                {
                    "aggressive": {
                        "holdings": [
                            {"ts_code": "688025.SH", "filled_at": "2026-08-19 15:00"},
                            {"ts_code": "688167.SH", "filled_at": "2026-08-21 15:00"},
                        ]
                    },
                    "stable": {"holdings": []},
                }
            ),
            encoding="utf-8",
        )
        days = fill_dates_in_window(p, days=7)
        assert len(days) == 2, days
    print("ok")
