# -*- coding: utf-8 -*-
"""score_v2 构建与横截面应用（含 vol_boost 助手）。"""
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
from scoring_v2weights import *  # noqa: F401,F403
from scoring_v3 import *  # noqa: F401,F403
def _default_vol_boost_weight(vol_boost_mode: str) -> float:
    mode = str(vol_boost_mode).strip().lower()
    if mode == "accel":
        return V2_VOL_BOOST_WEIGHT_ACCEL
    if mode in ("ratio_ts", "ratio_bull_ts"):
        return V2_VOL_BOOST_WEIGHT_RATIO_TS
    return V2_VOL_BOOST_WEIGHT_RATIO


def _bull_day_mask(sub: pd.DataFrame) -> pd.Series:
    """阳线：daily_ret > 0（实验脚本会预先写入 daily_ret）。"""
    if "daily_ret" in sub.columns:
        return sub["daily_ret"].astype(float) > 0
    return pd.Series(False, index=sub.index)


def _vol_boost_series(sub: pd.DataFrame, vol_boost_mode: str | None) -> pd.Series | None:
    if not vol_boost_mode:
        return None
    mode = str(vol_boost_mode).strip().lower()
    if mode == "ratio":
        if "vol_ratio_5_20" not in sub.columns:
            return None
        return pct_rank(sub["vol_ratio_5_20"])
    if mode == "ratio_ts":
        if "vol_ratio_ts_pct" not in sub.columns:
            return None
        return sub["vol_ratio_ts_pct"].astype(float)
    if mode == "ratio_bull":
        if "vol_ratio_5_20" not in sub.columns:
            return None
        bull = _bull_day_mask(sub).astype(float)
        return pct_rank(sub["vol_ratio_5_20"].astype(float) * bull)
    if mode == "ratio_bull_ts":
        if "vol_ratio_ts_pct" not in sub.columns:
            return None
        bull = _bull_day_mask(sub).astype(float)
        return sub["vol_ratio_ts_pct"].astype(float) * bull
    if mode == "accel":
        if "vol_ratio_accel_5d" not in sub.columns:
            return None
        return pct_rank(sub["vol_ratio_accel_5d"])
    raise ValueError(f"unknown vol_boost_mode: {vol_boost_mode!r}")


def build_score_v2(
    sub: pd.DataFrame,
    *,
    pullback_mode: str | None = None,
    vol_boost_mode: str | None = None,
    vol_boost_weight: float | None = None,
) -> pd.DataFrame:
    """在 score_eligible_new 子集上计算 v2 分项与 score_v2。

    默认：score_v2_core = trend+vol+ram（+可选 vol_boost）；
    score_pullback_bonus = 回踩分；score_v2 = core + bonus_weight * 回踩（封顶 1）。
    V2_PULLBACK_IN_CORE=True 时恢复旧版四分项加权进主得分。
    """
    boost = _vol_boost_series(sub, vol_boost_mode)
    legacy_main = bool(scoring_config.V2_PULLBACK_IN_CORE)
    if boost is not None:
        if vol_boost_weight is None:
            vol_boost_weight = _default_vol_boost_weight(str(vol_boost_mode))
        vbw = max(0.0, min(0.35, float(vol_boost_weight)))
        scale = 1.0 - vbw
        if legacy_main:
            w_full = get_v2_weights()
            w = {k: w_full[k] * scale for k in ("trend", "pullback", "vol", "ram")}
            w["vol_boost"] = vbw
        else:
            w = get_v2_weights_with_vol_boost(vbw)
    elif legacy_main:
        w = get_v2_weights()
    else:
        w = get_v2_core_weights()

    out = sub.copy()
    pullback = calc_pullback_score(out["bias_ma20"], mode=pullback_mode)
    out["score_pullback_20"] = pullback
    out["score_pullback_bonus"] = pullback
    # trend = 40% ret_60d（维持方向感知）+ 60% bias_ma20（均线乖离正向信号）
    out["score_trend_60"] = (
        0.40 * pct_rank(out["ret_60d"])
        + 0.60 * pct_rank(out["bias_ma20"])
    )
    out["rank_vol_20"] = pct_rank(out["vol_20d"])
    out["rank_vol_60"] = pct_rank(out["vol_60d"])
    out["vol_rank_mix"] = (out["rank_vol_20"] + out["rank_vol_60"]) / 2
    out["vol_factor"] = calc_vol_factor(out["vol_rank_mix"])
    out["score_ram_60"] = pct_rank(out["ram_60"]).fillna(0.0)

    if boost is not None:
        out["score_vol_boost"] = boost
        core = (
            w["trend"] * out["score_trend_60"]
            + w["vol"] * out["vol_factor"]
            + w["ram"] * out["score_ram_60"]
            + w["vol_boost"] * out["score_vol_boost"]
        )
        if legacy_main:
            core = core + w["pullback"] * out["score_pullback_20"]
    else:
        out["score_vol_boost"] = np.nan
        if legacy_main:
            core = (
                w["trend"] * out["score_trend_60"]
                + w["pullback"] * out["score_pullback_20"]
                + w["vol"] * out["vol_factor"]
                + w["ram"] * out["score_ram_60"]
            )
        else:
            core = (
                w["trend"] * out["score_trend_60"]
                + w["vol"] * out["vol_factor"]
                + w["ram"] * out["score_ram_60"]
            )

    out["score_v2_core"] = core
    if legacy_main:
        out["score_v2"] = core
    else:
        bonus_w = get_pullback_bonus_weight()
        pb = pd.to_numeric(out["score_pullback_bonus"], errors="coerce")
        out["score_v2"] = (core + bonus_w * pb).clip(0.0, 1.0)

    out["rank_today_v2"] = out["score_v2"].rank(method="first", ascending=False)
    return out


def apply_score_v2_cross_section(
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
    out = mark_factor_eligibility_v2(df)
    eligible = out["score_eligible_new"]
    n_eligible = int(eligible.sum())

    for col in V2_SCORE_COLS:
        out[col] = pd.NA

    if n_eligible > 0:
        sub = build_score_v2(
            out.loc[eligible],
            pullback_mode=pullback_mode,
            vol_boost_mode=vol_boost_mode,
            vol_boost_weight=vol_boost_weight,
        )
        for col in V2_SCORE_COLS:
            if col in sub.columns:
                out.loc[eligible, col] = sub[col].values
        out = apply_experimental_score_adjustments(
            out,
            eligible,
            experiment_mode=experiment_mode,
            experiment_ret20_blend=experiment_ret20_blend,
        )
        out = apply_cta_blend(out, eligible)
        out = apply_score_v3_columns(out, eligible)
        out["eligible_universe_size_v2"] = n_eligible
        if "score_eligible_rank" in out.columns:
            out["eligible_universe_size_rank"] = int(out["score_eligible_rank"].sum())
    else:
        out["eligible_universe_size_v2"] = 0
        out["eligible_universe_size_rank"] = 0
        out["score_eligible_rank"] = pd.Series(False, index=out.index, dtype=bool)

    from trade_filters import mark_short_trade_eligibility

    out = mark_short_trade_eligibility(out)
    return _finalize_score_dtypes(out)
