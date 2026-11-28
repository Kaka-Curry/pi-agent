# -*- coding: utf-8 -*-
"""v1 FROZEN 基线 + score_cross_section 入口。"""
from __future__ import annotations

from scoring_common import *  # noqa: F401,F403
from scoring_common import (  # noqa: F401
    _SCORE_WEIGHTS_JSON,
    _PULLBACK_BANDS,
    _apply_weights_override,
    _coerce_bool_column,
    _experiment_short_momentum_rank,
    _finalize_score_dtypes,
    _warn_weight_fallback,
    _rolling_self_pct_rank,
    resolve_rank_eligible_col
)
from scoring_v2build import *  # noqa: F401,F403
# ----- v1 FROZEN_BASELINE_DO_NOT_EDIT -----
# Main: v2 only. Signal v1: archive/v1/signal_v1_baseline.py
# Backtest v1/v2: compare_backtest_v1_v2.py

def score_cross_section_v1(df: pd.DataFrame) -> pd.DataFrame:
    out = mark_factor_eligibility(df)
    eligible = out["score_eligible"]
    n_eligible = int(eligible.sum())
    if n_eligible == 0:
        for col in RANK_COLS + ["score_volatility", "score_trend_vol", LEGACY_SCORE_COL, LEGACY_RANK_COL]:
            out[col] = pd.NA
        out["eligible_universe_size"] = 0
        for col in ["score_volatility", "score_trend_vol", LEGACY_SCORE_COL, LEGACY_RANK_COL]:
            out[col] = pd.to_numeric(out[col], errors="coerce")
        return out

    sub = out.loc[eligible].copy()
    for factor in POSITIVE_FACTORS:
        sub[f"{factor}_rank"] = pct_rank(sub[factor])
    for factor in NEGATIVE_FACTORS:
        sub[f"{factor}_rank"] = 1 - pct_rank(sub[factor])

    sub["score_volatility"] = sub[["vol_20d_rank", "vol_60d_rank"]].mean(axis=1)
    sub["score_trend_vol"] = sub[["ret_60d_rank", "vol_60d_rank"]].mean(axis=1)
    sub[LEGACY_SCORE_COL] = sub[RANK_COLS].mean(axis=1)
    sub[LEGACY_RANK_COL] = sub[LEGACY_SCORE_COL].rank(method="first", ascending=False)

    merge_cols = RANK_COLS + ["score_volatility", "score_trend_vol", LEGACY_SCORE_COL, LEGACY_RANK_COL]
    for col in merge_cols:
        out[col] = pd.NA
        out.loc[eligible, col] = sub[col]

    for col in ["score_volatility", "score_trend_vol", LEGACY_SCORE_COL, LEGACY_RANK_COL]:
        out[col] = pd.to_numeric(out[col], errors="coerce")

    out["eligible_universe_size"] = n_eligible
    return out


def score_cross_section(
    df: pd.DataFrame,
    *,
    pullback_mode: str | None = None,
    vol_boost_mode: str | None = None,
    vol_boost_weight: float | None = None,
    vol_boost_ts_window: int | None = None,
    vol_boost_ts_min_periods: int | None = None,
    experiment_ret20_blend: bool | None = None,
    experiment_mode: str | None = None,
) -> pd.DataFrame:
    """单日横截面：保留 v1 字段并追加 v2。"""
    return apply_score_v2_cross_section(
        score_cross_section_v1(df),
        pullback_mode=pullback_mode,
        vol_boost_mode=vol_boost_mode,
        vol_boost_weight=vol_boost_weight,
        vol_boost_ts_window=vol_boost_ts_window,
        vol_boost_ts_min_periods=vol_boost_ts_min_periods,
        experiment_ret20_blend=experiment_ret20_blend,
        experiment_mode=experiment_mode,
    )
