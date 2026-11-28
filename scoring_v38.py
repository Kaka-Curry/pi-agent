# -*- coding: utf-8 -*-
"""v3.8 paper 候选分：反启动 + 反转 + 反节奏。

只用于 paper 对照，不进入 PRIMARY，不改变 score_v3。
公式：0.30 × (1 - launch) + 0.40 × reversal + 0.30 × (1 - rhythm)
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def build_contrarian_score(
    launch: pd.Series,
    reversal: pd.Series,
    rhythm: pd.Series,
) -> pd.Series:
    launch = pd.to_numeric(launch, errors="coerce").astype(float)
    reversal = pd.to_numeric(reversal, errors="coerce").astype(float)
    rhythm = pd.to_numeric(rhythm, errors="coerce").astype(float)
    has = launch.notna() & reversal.notna() & rhythm.notna()
    score = pd.Series(np.nan, index=launch.index, dtype=float)
    if has.any():
        score.loc[has] = (
            0.30 * (1.0 - launch.loc[has])
            + 0.40 * reversal.loc[has]
            + 0.30 * (1.0 - rhythm.loc[has])
        ).clip(0.0, 1.0)
    return score


def attach_contrarian_score(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    required = ("score_v3_launch", "score_v3_reversal", "score_v3_rhythm")
    if all(column in out.columns for column in required):
        out["score_v3_8_contrarian"] = build_contrarian_score(
            out["score_v3_launch"], out["score_v3_reversal"], out["score_v3_rhythm"]
        )
    else:
        out["score_v3_8_contrarian"] = np.nan
    return out
