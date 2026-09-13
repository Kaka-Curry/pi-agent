# -*- coding: utf-8 -*-
"""Unit tests for cheap paper_ab forward-return fill. No production writes."""
from __future__ import annotations

import numpy as np
import pandas as pd

from feedback.paper_ab_fill_labels import _avg, _forward_returns, _hit


def _prices() -> pd.DataFrame:
    dates = pd.date_range("2026-08-24", periods=8, freq="B")
    rows = []
    close = {"AAA": 100.0, "BBB": 50.0}
    for i, d in enumerate(dates):
        rows.append({"trade_date": d, "ts_code": "AAA", "close": close["AAA"] * (1.01**i)})
        rows.append({"trade_date": d, "ts_code": "BBB", "close": close["BBB"] * (0.99**i)})
    return pd.DataFrame(rows)


def test_forward_returns_filled_when_horizon_exists() -> None:
    px = _prices()
    reco = pd.Timestamp("2026-08-24")
    fwd = _forward_returns(px, reco, ["AAA", "BBB"])
    assert abs(fwd["AAA"]["ret_1d"] - 0.01) < 1e-12
    assert abs(fwd["BBB"]["ret_1d"] - (-0.01)) < 1e-12
    assert abs(fwd["AAA"]["ret_5d"] - (1.01**5 - 1)) < 1e-12
    assert pd.isna(fwd["AAA"]["ret_10d"])


def test_forward_returns_nan_on_last_day() -> None:
    px = _prices()
    reco = pd.Timestamp("2026-09-02")
    fwd = _forward_returns(px, reco, ["AAA"])
    assert pd.isna(fwd["AAA"]["ret_1d"])
    assert pd.isna(fwd["AAA"]["ret_5d"])


def test_avg_and_hit() -> None:
    fwd = {
        "AAA": {"ret_5d": 0.02},
        "BBB": {"ret_5d": -0.01},
        "CCC": {"ret_5d": np.nan},
    }
    assert abs(_avg(["AAA", "BBB", "CCC"], fwd, "ret_5d") - 0.005) < 1e-12
    assert abs(_hit(["AAA", "BBB", "CCC"], fwd, "ret_5d") - 0.5) < 1e-12


if __name__ == "__main__":
    test_forward_returns_filled_when_horizon_exists()
    test_forward_returns_nan_on_last_day()
    test_avg_and_hit()
    print("ok")
