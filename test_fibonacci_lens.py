# -*- coding: utf-8 -*-
"""斐波那契工具与透镜：回调位算术、区间标签、无 swing 时透镜留空。"""
import json
import math

import numpy as np
import pandas as pd

from fibonacci_lens import _score_one, _zone_note
from indicators.fibonacci_utils import (
    classify_fib_zone,
    compute_fib_extensions,
    compute_fib_retracements,
    detect_uptrend_swing,
    fib_retrace_position,
)


def test_retracement_prices():
    retr = compute_fib_retracements(100.0, 200.0)
    assert retr[0.5] == 150.0
    assert abs(retr[0.382] - 161.8) < 0.01
    assert abs(retr[0.618] - 138.2) < 0.01


def test_extension_1618():
    ext = compute_fib_extensions(100.0, 200.0)
    assert ext[1.0] == 200.0
    assert abs(ext[1.618] - 261.8) < 0.01


def test_retrace_position_and_zones():
    assert fib_retrace_position(200.0, 100.0, 200.0) == 0.0
    assert abs(fib_retrace_position(138.2, 100.0, 200.0) - 0.618) < 0.01
    assert classify_fib_zone(0.382) == "near_382"
    assert classify_fib_zone(0.50) == "near_5"
    assert classify_fib_zone(0.618) == "near_618"
    assert classify_fib_zone(0.80) == "below_618"


def test_detect_uptrend_swing():
    low = np.array([10.0, 9.0, 11.0, 12.0, 12.5, 13.0], dtype=float)
    high = np.array([11.0, 10.0, 12.0, 13.5, 14.0, 15.0], dtype=float)
    swing = detect_uptrend_swing(low, high, i=5, lookback=6, min_rise_pct=0.10)
    assert swing is not None
    assert swing[0] == 9.0
    assert swing[1] == 15.0


def test_no_swing_when_flat():
    x = np.ones(20) * 10.0
    assert detect_uptrend_swing(x, x, i=19, lookback=15, min_rise_pct=0.10) is None


def test_score_one_writes_zone():
    n = 30
    low = np.linspace(10.0, 9.0, n)
    low[5] = 8.0
    high = np.linspace(10.5, 20.0, n)
    close = high.copy()
    close[-1] = 8.0 + 0.382 * (20.0 - 8.0)
    grp = pd.DataFrame({"high": high, "low": low, "close": close})
    row = _score_one(grp, {"ts_code": "AAA", "name": "测", "account": "aggressive"})
    assert row["swing_low"] == 8.0
    assert row["fib_retrace_pct"] is not None
    assert math.isfinite(row["fib_retrace_pct"])
    assert row["note"]
    public = {
        "close",
        "swing_low",
        "swing_high",
        "fib_retrace_pct",
        "fib_zone",
        "note",
        "fib_382",
        "fib_50",
        "fib_618",
        "ext_1272",
        "ext_1618",
    }
    assert public <= set(row)
    for leak in ("fib_zone_label", "fib_target_1_272", "fib_retrace_0_382"):
        assert leak not in row
    json.dumps(row, allow_nan=False)


def test_zone_note_extension():
    note = _zone_note(-0.05, "above_236", 210.0, {1.272: 227.2, 1.618: 261.8})
    assert "高于摆动高点" in note
    assert "1.272" in note


def test_score_one_no_swing_is_json_safe():
    n = 30
    grp = pd.DataFrame(
        {
            "high": np.full(n, 10.0),
            "low": np.full(n, 10.0),
            "close": np.full(n, 10.0),
        }
    )
    row = _score_one(grp, {"ts_code": "BBB", "name": "平", "account": "stable"})
    assert row["swing_low"] is None
    assert row["fib_retrace_pct"] is None
    assert "无清晰上升 swing" in row["note"]
    json.dumps(row, allow_nan=False)


def test_score_one_nan_close_skips_swing():
    n = 20
    grp = pd.DataFrame(
        {
            "high": np.linspace(10.0, 20.0, n),
            "low": np.linspace(9.0, 19.0, n),
            "close": np.linspace(9.5, 19.5, n),
        }
    )
    grp.loc[n - 1, "close"] = np.nan
    row = _score_one(grp, {"ts_code": "CCC", "name": "空", "account": "aggressive"})
    assert row["close"] is None
    assert row["note"] == "收盘无效"
    json.dumps(row, allow_nan=False)


def test_zone_note_zero_extension_is_present():
    note = _zone_note(-0.1, "above_236", 1.0, {1.272: 0.0, 1.618: 1.0})
    assert "1.272≈0.00" in note


def test_score_one_inf_close_skips_swing():
    n = 20
    grp = pd.DataFrame(
        {
            "high": np.linspace(10.0, 20.0, n),
            "low": np.linspace(9.0, 19.0, n),
            "close": np.linspace(9.5, 19.5, n),
        }
    )
    grp.loc[n - 1, "close"] = np.inf
    row = _score_one(grp, {"ts_code": "DDD", "name": "无穷", "account": "aggressive"})
    assert row["close"] is None
    assert row["note"] == "收盘无效"
    json.dumps(row, allow_nan=False)


if __name__ == "__main__":
    test_retracement_prices()
    test_extension_1618()
    test_retrace_position_and_zones()
    test_detect_uptrend_swing()
    test_no_swing_when_flat()
    test_score_one_writes_zone()
    test_zone_note_extension()
    test_score_one_no_swing_is_json_safe()
    test_score_one_nan_close_skips_swing()
    test_zone_note_zero_extension_is_present()
    test_score_one_inf_close_skips_swing()
    print("ok")
