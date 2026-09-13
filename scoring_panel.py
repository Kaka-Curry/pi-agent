# -*- coding: utf-8 -*-
"""按日面板打分 / 快照 / top_n_eligible。"""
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
from scoring_v1 import *  # noqa: F401,F403
from scoring_v2build import *  # noqa: F401,F403
def _resolve_ts_window_params(
    vol_boost_mode: str | None,
    vol_boost_ts_window: int | None,
    vol_boost_ts_min_periods: int | None,
) -> tuple[int, int]:
    window = int(vol_boost_ts_window or V2_VOL_BOOST_TS_WINDOW)
    min_p = int(vol_boost_ts_min_periods or V2_VOL_BOOST_TS_MIN_PERIODS)
    if vol_boost_ts_window is not None:
        min_p = min(min_p, max(10, window // 2))
    return window, min_p


def _prepare_vol_boost_columns(
    df: pd.DataFrame,
    vol_boost_mode: str | None,
    *,
    vol_boost_ts_window: int | None = None,
    vol_boost_ts_min_periods: int | None = None,
) -> pd.DataFrame:
    if not vol_boost_mode:
        return df
    mode = str(vol_boost_mode).strip().lower()
    if mode not in ("accel", "ratio_ts", "ratio_bull_ts"):
        return df
    out = df.copy()
    if "vol_ratio_5_20" not in out.columns:
        return out
    out = out.sort_values(["ts_code", "trade_date"])
    if mode == "accel":
        out["vol_ratio_accel_5d"] = out.groupby("ts_code")["vol_ratio_5_20"].diff(5)
    if mode in ("ratio_ts", "ratio_bull_ts"):
        window, min_p = _resolve_ts_window_params(
            vol_boost_mode, vol_boost_ts_window, vol_boost_ts_min_periods
        )
        out["vol_ratio_ts_pct"] = out.groupby("ts_code", group_keys=False)["vol_ratio_5_20"].transform(
            lambda s: _rolling_self_pct_rank(s, window, min_p)
        )
    return out


def score_panel_by_date(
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
    work = _prepare_vol_boost_columns(
        df,
        vol_boost_mode,
        vol_boost_ts_window=vol_boost_ts_window,
        vol_boost_ts_min_periods=vol_boost_ts_min_periods,
    )
    if "volume_rhythm_score" not in work.columns:
        from volume_factors import compute_volume_rhythm_panel

        work = compute_volume_rhythm_panel(work)
    parts = []
    for trade_date, group in work.groupby("trade_date", sort=True):
        scored = score_cross_section(
            group,
            pullback_mode=pullback_mode,
            vol_boost_mode=vol_boost_mode,
            vol_boost_weight=vol_boost_weight,
            vol_boost_ts_window=vol_boost_ts_window,
            vol_boost_ts_min_periods=vol_boost_ts_min_periods,
            experiment_ret20_blend=experiment_ret20_blend,
            experiment_mode=experiment_mode,
        )
        scored["trade_date"] = trade_date
        parts.append(scored)
    parts = [p for p in parts if not p.empty]
    if not parts:
        return df.copy()
    out = pd.concat(parts, ignore_index=True, sort=False)
    from scoring_config import V3_FACTOR_SLOW_ENABLED

    if V3_FACTOR_SLOW_ENABLED:
        from v3_factor_slow import apply_factor_slow_audit_columns

        out = apply_factor_slow_audit_columns(out)

    from scoring_config import SERENITY_LAYER_ENABLED

    if SERENITY_LAYER_ENABLED:
        from serenity_layer import build_serenity_layer, serenity_config_from_scoring_config

        out = build_serenity_layer(out, serenity_config_from_scoring_config())

    # 福总 attention/crowding 层当前仅用于审计与实验，不参与当前生产打分
    from scoring_config import FUZONG_ATTENTION_LAYER_ENABLED

    if FUZONG_ATTENTION_LAYER_ENABLED:
        from fuzong_attention_layer import build_fuzong_attention_layer, fuzong_config_from_scoring_config

        out = build_fuzong_attention_layer(out, fuzong_config_from_scoring_config())


    from scoring_config import ENABLE_REV_AND_DIST_TAGS

    if ENABLE_REV_AND_DIST_TAGS:
        from reversal_candidates_and_distribution import (
            tag_config_from_scoring_config,
            tag_reversal_candidates_and_distribution,
        )

        out = tag_reversal_candidates_and_distribution(out, tag_config_from_scoring_config())

    # Junjun 宏观 regime 层：audit-first overlay，不改变 score_v3 / score_v3_raw
    from scoring_config import JUNJUN_MACRO_REGIME_ENABLED

    if JUNJUN_MACRO_REGIME_ENABLED:
        from junjun_macro_regime import (
            apply_reversal_macro_overlay,
            build_junjun_macro_regime,
            junjun_config_from_scoring_config,
        )

        out = build_junjun_macro_regime(out, config=junjun_config_from_scoring_config())
        out = apply_reversal_macro_overlay(out)

    return _finalize_score_dtypes(out)


def get_latest_snapshot(df: pd.DataFrame):
    from trade_filters import attach_prev_close_and_ret1d

    work = df.sort_values(["ts_code", "trade_date"])
    latest_date = work["trade_date"].max()
    snap = work.groupby("ts_code", as_index=False).last()
    snap["trade_date"] = pd.to_datetime(snap["trade_date"])
    snap = attach_prev_close_and_ret1d(snap, work)
    return pd.to_datetime(latest_date), snap


def top_n_eligible(
    df_scored: pd.DataFrame,
    n: int,
    score_col: str | None = None,
    eligible_col: str | None = None,
):
    score_col = score_col or PRIMARY_SCORE_COL
    if eligible_col is None:
        if score_col == PRIMARY_SCORE_COL:
            eligible_col = resolve_rank_eligible_col(df_scored)
        else:
            eligible_col = LEGACY_ELIGIBLE_COL
    from trade_filters import apply_short_trade_pool

    pool = apply_short_trade_pool(df_scored, eligible_col)
    return pool.sort_values(score_col, ascending=False).head(n)
