# -*- coding: utf-8 -*-
"""过夜稳健切片：不写 score_v3。"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from flag_needle_night import MAX_TICKS, is_kcb, should_stop


def test_is_kcb_only_star():
    assert is_kcb("688041.SH") is True
    assert is_kcb("688256.sh") is True
    assert is_kcb("300502.SZ") is False
    assert is_kcb("601869.SH") is False


def test_is_cyb_gem_and_chinext():
    from flag_needle_night import is_cyb

    assert is_cyb("300857.SZ") is True
    assert is_cyb("301377.SZ") is True
    assert is_cyb("688041.SH") is False
    assert is_cyb("601869.SH") is False


def test_is_main_excludes_star_and_gem():
    from flag_needle_night import is_main

    assert is_main("601869.SH") is True
    assert is_main("000001.SZ") is True
    assert is_main("688041.SH") is False
    assert is_main("300760.SZ") is False
    assert is_main("301377.SZ") is False


def test_and_masks_require_both():
    from flag_needle_train import joint_mask

    df = pd.DataFrame(
        {
            "OBV": ["buy", "buy", "sell"],
            "MACD": ["buy", "sell", "buy"],
            "bias_ma20": [-0.02, -0.02, -0.02],
            "ret_20d": [-0.20, -0.20, -0.20],
        }
    )
    a = joint_mask(df, "ex", ["OBV"], ["near_ma20"])
    b = joint_mask(df, "buy", ["MACD"], ["ret20_down"])
    assert (a & b).tolist() == [True, False, False]


def test_should_stop_at_morning_or_max_ticks():
    ok = {"ticks": 2, "queue_left": 3}
    assert should_stop(datetime(2026, 9, 9, 7, 0, 0), ok)[0] is True
    assert should_stop(datetime(2026, 9, 8, 23, 30, 0), ok)[0] is False
    full = {"ticks": MAX_TICKS, "queue_left": 2}
    assert should_stop(datetime(2026, 9, 8, 23, 30, 0), full)[0] is True
    empty = {"ticks": 3, "queue_left": 0}
    assert should_stop(datetime(2026, 9, 8, 23, 30, 0), empty)[0] is False


def test_pending_jobs_skip_done():
    from flag_needle_night import pending_jobs

    left = pending_jobs({"done": ["kcb_split", "live_native"]})
    assert "kcb_split" not in left
    assert "and_trim_tail" in left
