# -*- coding: utf-8 -*-
"""V3 reversal regime：截面均值回归友好度 → reversal 权重乘子。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from scoring_config import V3_REVERSAL_REGIME_PARTIAL


def reversal_regime_multiplier(sub: pd.DataFrame) -> float:
    """0=趋势市弱化 reversal，0.5=过渡，1=均值回归友好。"""
    r60_raw = sub.get("ret_60d")
    r5_raw = sub.get("ret_5d")
    r20_raw = sub.get("ret_20d")
    if r60_raw is None or r5_raw is None:
        return float(V3_REVERSAL_REGIME_PARTIAL)
    r60 = pd.to_numeric(r60_raw, errors="coerce")
    r5 = pd.to_numeric(r5_raw, errors="coerce")
    if r60.notna().sum() < 20:
        return float(V3_REVERSAL_REGIME_PARTIAL)
    low60_share = float((r60 < r60.median()).mean())
    if r20_raw is not None:
        r20 = pd.to_numeric(r20_raw, errors="coerce")
        if r20.notna().sum() >= 20:
            short_bounce = float((r5 > r20).mean())
        else:
            short_bounce = float((r5 > 0).mean())
    else:
        short_bounce = float((r5 > 0).mean())
    if low60_share >= 0.45 and short_bounce >= 0.45:
        return 1.0
    if low60_share >= 0.35 and short_bounce >= 0.40:
        return float(V3_REVERSAL_REGIME_PARTIAL)
    return 0.0



def effective_reversal_regime_multiplier(
    original: float,
    macro_multiplier: float | None,
    *,
    use_macro: bool = True,
) -> float:
    """原始 reversal regime × 宏观 overlay；宏观缺失时回退 original。"""
    orig = float(max(0.0, min(1.0, original)))
    if not use_macro or macro_multiplier is None or (
        isinstance(macro_multiplier, float) and np.isnan(macro_multiplier)
    ):
        return orig
    macro = float(max(0.0, min(1.0, macro_multiplier)))
    return float(max(0.0, min(1.0, orig * macro)))
