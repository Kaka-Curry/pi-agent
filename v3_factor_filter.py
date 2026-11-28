# -*- coding: utf-8 -*-
"""V3 factor 过滤层：慢变量否决/限高，而非与 launch 线性叠加。"""

from __future__ import annotations

import pandas as pd

from scoring_config import (
    V3_FACTOR_CORE_POOL_MIN_QUANTILE,
    V3_FACTOR_FILTER_ENABLED,
    V3_FACTOR_FILTER_SCORE_CAP,
    V3_FACTOR_MIN_QUANTILE,
)


def apply_v3_factor_filter(
    sub: pd.DataFrame,
    score: pd.Series,
    factor: pd.Series,
    *,
    min_quantile: float | None = None,
    score_cap: float | None = None,
    enabled: bool | None = None,
) -> pd.Series:
    use = V3_FACTOR_FILTER_ENABLED if enabled is None else enabled
    if not use:
        return score
    f = pd.to_numeric(factor, errors="coerce")
    s = pd.to_numeric(score, errors="coerce")
    has = f.notna() & s.notna()
    if not has.any():
        return score
    q = V3_FACTOR_MIN_QUANTILE if min_quantile is None else float(min_quantile)
    cap = V3_FACTOR_FILTER_SCORE_CAP if score_cap is None else float(score_cap)
    q_thr = float(f.loc[has].quantile(q))
    weak = has & (f <= q_thr)
    out = s.copy()
    if weak.any():
        out.loc[weak] = out.loc[weak].clip(upper=cap)
    return out.clip(0.0, 1.0)


def factor_core_pool_ok(factor: float, *, ref_quantile: float | None = None) -> bool:
    """factor 是否达到核心池最低慢变量门槛（需截面分位上下文）。"""
    if ref_quantile is None:
        return True
    return float(factor) >= float(ref_quantile)
