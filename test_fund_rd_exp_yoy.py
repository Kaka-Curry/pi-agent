# -*- coding: utf-8 -*-
"""研发费用同比：缺季不要 pad 成 0%，也不要刷 FutureWarning。"""
from __future__ import annotations

import warnings

import pandas as pd

from analyze_fund_v3_fusion_winrate import enrich_fundamental_features


def _hist(rd_exp: list) -> pd.DataFrame:
    n = len(rd_exp)
    return pd.DataFrame(
        {
            "ts_code": ["000001.SZ"] * n,
            "end_date": pd.to_datetime(
                ["2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31"][:n]
            ),
            "rd_exp": rd_exp,
            "revenue_yoy": [10.0] * n,
            "grossprofit_margin": [40.0] * n,
            "roe": [12.0] * n,
            "debt_to_assets": [30.0] * n,
            "ocf_to_profit": [1.0] * n,
        }
    )


def test_rd_exp_yoy_consecutive_quarters():
    out = enrich_fundamental_features(_hist([100.0, 110.0, 121.0]))
    yoy = out["rd_exp_yoy"].tolist()
    assert pd.isna(yoy[0])
    assert abs(yoy[1] - 10.0) < 1e-9
    assert abs(yoy[2] - 10.0) < 1e-9


def test_rd_exp_yoy_interior_na_is_not_padded_to_zero():
    out = enrich_fundamental_features(_hist([100.0, None, 121.0, 133.1]))
    yoy = out["rd_exp_yoy"].tolist()
    assert pd.isna(yoy[0])
    assert pd.isna(yoy[1])
    assert pd.isna(yoy[2])
    assert abs(yoy[3] - 10.0) < 1e-9


def test_rd_exp_yoy_no_future_warning():
    hist = _hist([100.0, None, 121.0, 133.1])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        enrich_fundamental_features(hist)
    future = [w for w in caught if issubclass(w.category, FutureWarning)]
    assert future == [], [str(w.message) for w in future]
