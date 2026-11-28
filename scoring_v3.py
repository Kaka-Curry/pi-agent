# -*- coding: utf-8 -*-
"""score_v3 核心打分。"""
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
from v3_risk_controls import attach_risk_flags
from scoring_v38 import build_contrarian_score


_V3_WEIGHTS_OVERRIDE: dict[str, float] | None = None
_V3_WEIGHT_KEYS = ('launch', 'reversal', 'rhythm', 'factor')


def set_v3_weights_override(weights: dict[str, float] | None) -> None:
    """Set an explicit outer-weight override; ``None``/empty restores defaults."""
    global _V3_WEIGHTS_OVERRIDE
    if not weights:
        _V3_WEIGHTS_OVERRIDE = None
        return
    if not isinstance(weights, dict):
        raise TypeError('weights override must be a mapping or None')
    unknown = set(weights) - set(_V3_WEIGHT_KEYS)
    if unknown:
        raise ValueError(f'unknown v3 weight keys: {sorted(unknown)}')
    values: dict[str, float] = {}
    for key in _V3_WEIGHT_KEYS:
        if key not in weights:
            raise ValueError(f'missing v3 weight key: {key}')
        value = weights[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f'v3 weight {key} must be numeric')
        value = float(value)
        if not np.isfinite(value) or value < 0:
            raise ValueError(f'v3 weight {key} must be finite and non-negative')
        values[key] = value
    if sum(values.values()) <= 0:
        raise ValueError('v3 weight override must have a positive sum')
    _V3_WEIGHTS_OVERRIDE = values


def get_v3_weights_override() -> dict[str, float] | None:
    return dict(_V3_WEIGHTS_OVERRIDE) if _V3_WEIGHTS_OVERRIDE is not None else None


def _risk_flag_series(panel: pd.DataFrame, sub: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Map risk flags onto ``sub`` exactly as the production risk pipeline does."""
    flags = attach_risk_flags(panel)
    flag_idx = flags.drop_duplicates(['ts_code', 'trade_date'], keep='last').set_index(
        ['ts_code', 'trade_date']
    )
    sub_idx = sub.drop_duplicates(['ts_code', 'trade_date'], keep='last').set_index(
        ['ts_code', 'trade_date']
    )
    flag_sub = flag_idx.reindex(sub_idx.index)
    mapped: dict[str, list] = {}
    for col in ('inertia_overheat', 'crash_cooldown'):
        if col in flag_sub.columns:
            flag_map = flag_sub[col].to_dict()
            mapped[col] = [
                flag_map.get((tc, td))
                for tc, td in zip(sub['ts_code'], sub['trade_date'])
            ]
        else:
            mapped[col] = [False] * len(sub)
    inertia = pd.Series(mapped['inertia_overheat'], index=sub.index).fillna(False).astype(bool)
    crash = pd.Series(mapped['crash_cooldown'], index=sub.index).fillna(False).astype(bool)
    return inertia, crash
def _v3_ret5_rank(sub: pd.DataFrame) -> pd.Series:
    """5 日动量分位（次日口径下的短动量）。"""
    if "ret_5d" in sub.columns:
        raw = pd.to_numeric(sub["ret_5d"], errors="coerce")
    else:
        raw = _experiment_short_momentum_rank(sub)
    return pct_rank(raw)


def build_score_v3_1d(sub: pd.DataFrame) -> pd.Series:
    """次日口径对照分（paper AB experiment_v3_1d）。"""
    if "score_v2_factor" in sub.columns:
        factor = pd.to_numeric(sub["score_v2_factor"], errors="coerce").astype(float)
    elif "score_v2_core" in sub.columns:
        factor = pd.to_numeric(sub["score_v2_core"], errors="coerce").astype(float)
    else:
        factor = pd.to_numeric(sub["score_v2"], errors="coerce").astype(float)

    r5 = _v3_ret5_rank(sub)
    if "score_pullback_20" in sub.columns:
        pullback = pd.to_numeric(sub["score_pullback_20"], errors="coerce").astype(float)
    else:
        pullback = r5 * np.nan
    if "vol_ratio_5_20" in sub.columns:
        volr = pct_rank(pd.to_numeric(sub["vol_ratio_5_20"], errors="coerce"))
    else:
        volr = r5 * 0.0
    bias = pct_rank(pd.to_numeric(sub["bias_ma20"], errors="coerce")) if "bias_ma20" in sub.columns else r5 * 0.0

    wf, w5, wp, wv, wb = (
        float(V3_1D_W_FACTOR),
        float(V3_1D_W_RET5),
        float(V3_1D_W_PULLBACK),
        float(V3_1D_W_VOL_RATIO),
        float(V3_1D_W_BIAS),
    )
    ws = wf + w5 + wp + wv + wb
    if abs(ws - 1.0) > 1e-6 and ws > 0:
        wf, w5, wp, wv, wb = wf / ws, w5 / ws, wp / ws, wv / ws, wb / ws

    has = factor.notna() & r5.notna()
    score = pd.Series(np.nan, index=sub.index, dtype=float)
    if not has.any():
        return score

    base = pd.Series(np.nan, index=sub.index, dtype=float)
    base.loc[has] = (
        wf * factor.loc[has]
        + w5 * r5.loc[has]
        + wp * pullback.loc[has].fillna(0.0)
        + wv * volr.loc[has]
        + wb * bias.loc[has]
    )

    decay = max(0.0, float(V3_1D_INERTIA_DECAY))
    blend = max(0.0, min(1.0, float(V3_1D_LOW60_RET20_BLEND)))
    if decay > 0 or blend > 0:
        r20 = (
            pct_rank(pd.to_numeric(sub["ret_20d"], errors="coerce"))
            if "ret_20d" in sub.columns
            else r5 * np.nan
        )
        r60 = pd.to_numeric(sub["ret_60d"], errors="coerce")
        r60_rank = pct_rank(r60)
        high_q = float(V3_RET60_HIGH_Q)
        weak_q = float(V3_RET20_WEAK_Q)
        if decay > 0:
            inertia = (
                has
                & r20.notna()
                & r60_rank.notna()
                & (r60_rank > high_q)
                & (r20 < weak_q)
            )
            if inertia.any():
                base.loc[inertia] = (base.loc[inertia] - decay).clip(0.0, 1.0)
        if blend > 0:
            med60 = r60.median()
            low60 = has & r60.notna() & (r60 < med60) & r20.notna()
            if low60.any():
                base.loc[low60] = (1.0 - blend) * base.loc[low60] + blend * r20.loc[low60]

    score.loc[has] = base.loc[has].clip(0.0, 1.0)
    return score


def reversal_component_score(elig: pd.DataFrame) -> pd.Series:
    """低位反转轨：低 ret_60 + 高回踩 + 短端拐头 + 量比改善。"""
    r60 = pd.to_numeric(elig.get("ret_60d"), errors="coerce")
    low60 = 1.0 - pct_rank(r60)
    pullback = pd.to_numeric(elig.get("score_pullback_20"), errors="coerce")
    r5 = pct_rank(pd.to_numeric(elig.get("ret_5d"), errors="coerce"))
    if "ret_10d" in elig.columns:
        r10 = pct_rank(pd.to_numeric(elig["ret_10d"], errors="coerce"))
        short_turn = 0.6 * r5 + 0.4 * r10
    else:
        short_turn = r5
    if "vol_ratio_5_20" in elig.columns:
        volr = pct_rank(pd.to_numeric(elig["vol_ratio_5_20"], errors="coerce"))
    else:
        volr = short_turn * 0.0

    w_low, w_pb, w_st, w_v = 0.30, 0.30, 0.25, 0.15
    has = low60.notna() & pullback.notna() & short_turn.notna()
    score = pd.Series(np.nan, index=elig.index, dtype=float)
    if not has.any():
        return score
    score.loc[has] = (
        w_low * low60.loc[has]
        + w_pb * pullback.loc[has]
        + w_st * short_turn.loc[has]
        + w_v * volr.loc[has]
    ).clip(0.0, 1.0)
    return score


def _apply_v3_inertia_and_crash_penalties(
    sub: pd.DataFrame,
    base: pd.Series,
    has: pd.Series,
) -> pd.Series:
    out = base.copy()
    decay = max(0.0, float(V3_INERTIA_DECAY))
    if decay > 0 and "ret_20d" in sub.columns:
        r20 = pct_rank(pd.to_numeric(sub["ret_20d"], errors="coerce"))
        r60_rank = pct_rank(pd.to_numeric(sub["ret_60d"], errors="coerce"))
        high_q = float(V3_RET60_HIGH_Q)
        weak_q = float(V3_RET20_WEAK_Q)
        inertia = (
            has
            & r20.notna()
            & r60_rank.notna()
            & (r60_rank > high_q)
            & (r20 < weak_q)
        )
        if inertia.any():
            out.loc[inertia] = (out.loc[inertia] - decay).clip(0.0, 1.0)

    crash_thr = float(V3_CRASH_RET1D_THRESHOLD)
    crash_pen = max(0.0, float(V3_CRASH_RET1D_PENALTY))
    if crash_pen > 0 and "ret_1d" in sub.columns:
        r1 = pd.to_numeric(sub["ret_1d"], errors="coerce")
        crash = has & r1.notna() & (r1 <= crash_thr)
        if crash.any():
            out.loc[crash] = (out.loc[crash] - crash_pen).clip(0.0, 1.0)
    return out


def volume_rhythm_component_score(elig: pd.DataFrame) -> pd.Series:
    """5 日量价节奏：缩量回调 → 止跌 → 放量突破（见 volume_factors）。"""
    if "volume_rhythm_score" in elig.columns:
        raw = pd.to_numeric(elig["volume_rhythm_score"], errors="coerce")
        return raw.clip(0.0, 1.0)
    return pd.Series(np.nan, index=elig.index, dtype=float)


def _normalize_v3_weights(
    wl: float, wr: float, wv: float, wf: float
) -> tuple[float, float, float, float]:
    ws = wl + wr + wv + wf
    if ws <= 0:
        return 0.25, 0.25, 0.25, 0.25
    if abs(ws - 1.0) > 1e-6:
        wl, wr, wv, wf = wl / ws, wr / ws, wv / ws, wf / ws
    return wl, wr, wv, wf


def blend_score_v3_components(
    sub: pd.DataFrame,
    *,
    wl: float | None = None,
    wr: float | None = None,
    wv: float | None = None,
    wf: float | None = None,
    launch: pd.Series | None = None,
    reversal: pd.Series | None = None,
    rhythm: pd.Series | None = None,
    factor: pd.Series | None = None,
    reversal_regime: float | None = None,
    apply_linear_penalties: bool | None = None,
) -> pd.Series:
    """按给定权重合成 v3（供调参脚本复用）。"""
    if _V3_WEIGHTS_OVERRIDE is not None and all(
        value is None for value in (wl, wr, wv, wf)
    ):
        wl = _V3_WEIGHTS_OVERRIDE['launch']
        wr = _V3_WEIGHTS_OVERRIDE['reversal']
        wv = _V3_WEIGHTS_OVERRIDE['rhythm']
        wf = _V3_WEIGHTS_OVERRIDE['factor']
    wl = float(V3_W_LAUNCH if wl is None else wl)
    wr = float(V3_W_REVERSAL if wr is None else wr)
    wv = float(V3_W_VOLUME_RHYTHM if wv is None else wv)
    wf = float(V3_W_FACTOR if wf is None else wf)
    wl, wr, wv, wf = _normalize_v3_weights(wl, wr, wv, wf)

    if reversal_regime is None and V3_REVERSAL_REGIME_ENABLED:
        reversal_regime = reversal_regime_multiplier(sub)
    elif reversal_regime is None:
        reversal_regime = 1.0
    regime = float(max(0.0, min(1.0, reversal_regime)))
    wr_eff = wr * regime
    freed = wr - wr_eff
    if freed > 1e-9 and (wl + wv) > 0:
        wl = wl + freed * (wl / (wl + wv))
        wv = wv + freed * (wv / (wl + wv))
        wr = wr_eff
        wl, wr, wv, wf = _normalize_v3_weights(wl, wr, wv, wf)
    else:
        wr = wr_eff
        wl, wr, wv, wf = _normalize_v3_weights(wl, wr, wv, wf)

    if factor is None:
        if "score_v2_factor" in sub.columns:
            factor = pd.to_numeric(sub["score_v2_factor"], errors="coerce").astype(float)
        elif "score_v2_core" in sub.columns:
            factor = pd.to_numeric(sub["score_v2_core"], errors="coerce").astype(float)
        else:
            factor = pd.to_numeric(sub["score_v2"], errors="coerce").astype(float)
    if launch is None:
        launch = (
            pd.to_numeric(sub["score_v3_launch"], errors="coerce")
            if "score_v3_launch" in sub.columns
            else breakout_component_score(sub)
        )
    if reversal is None:
        reversal = (
            pd.to_numeric(sub["score_v3_reversal"], errors="coerce")
            if "score_v3_reversal" in sub.columns
            else reversal_component_score(sub)
        )
    if rhythm is None:
        rhythm = (
            pd.to_numeric(sub["score_v3_rhythm"], errors="coerce")
            if "score_v3_rhythm" in sub.columns
            else volume_rhythm_component_score(sub)
        )

    has = factor.notna() & launch.notna() & reversal.notna() & rhythm.notna()
    score = pd.Series(np.nan, index=sub.index, dtype=float)
    if not has.any():
        return score

    base = pd.Series(np.nan, index=sub.index, dtype=float)
    base.loc[has] = (
        wl * launch.loc[has]
        + wr * reversal.loc[has]
        + wv * rhythm.loc[has]
        + wf * factor.loc[has]
    )
    use_linear = V3_LINEAR_PENALTIES_ENABLED if apply_linear_penalties is None else apply_linear_penalties
    if use_linear:
        base = _apply_v3_inertia_and_crash_penalties(sub, base, has)
    score.loc[has] = base.loc[has].clip(0.0, 1.0)
    return score


def blend_score_v3_price_action(
    sub: pd.DataFrame,
    *,
    launch: pd.Series | None = None,
    reversal: pd.Series | None = None,
    rhythm: pd.Series | None = None,
    factor: pd.Series | None = None,
) -> pd.Series:
    """paper AB：price_action + rhythm + factor（0.45/0.35/0.15）。"""
    if launch is None:
        launch = breakout_component_score(sub)
    if reversal is None:
        reversal = reversal_component_score(sub)
    if rhythm is None:
        rhythm = volume_rhythm_component_score(sub)
    if factor is None:
        factor = pd.to_numeric(sub.get("score_v2_factor"), errors="coerce").astype(float)
    pa = ((pd.to_numeric(launch, errors="coerce") + pd.to_numeric(reversal, errors="coerce")) / 2.0).clip(0.0, 1.0)
    wl, wr, wv, wf = _normalize_v3_weights(V3_PA_W_PRICE_ACTION, 0.0, V3_PA_W_RHYTHM, V3_PA_W_FACTOR)
    has = pa.notna() & rhythm.notna() & factor.notna()
    score = pd.Series(np.nan, index=sub.index, dtype=float)
    if not has.any():
        return score
    score.loc[has] = (wl * pa.loc[has] + wv * rhythm.loc[has] + wf * factor.loc[has]).clip(0.0, 1.0)
    return apply_v3_factor_filter(sub, score, factor)


def build_score_v3(sub: pd.DataFrame) -> pd.Series:
    """生产主分：5～10 日启动/反转 + 量能节奏 + 轻量 factor。"""
    return blend_score_v3_components(sub)



def apply_score_v3_columns(out: pd.DataFrame, eligible: pd.Series) -> pd.DataFrame:
    """在 v2+CTA 完成后追加 score_v3 / rank_today_v3（不改动 score_v2）。"""
    out = out.copy()
    attr_bool_cols = {
        'score_v3_attr_filter_hit',
        'score_v3_attr_inertia_hit',
        'score_v3_attr_crash_hit',
        'score_v3_attr_crowding_hit',
    }
    for col in V3_SCORE_COLS:
        out[col] = (
            pd.Series(pd.NA, index=out.index, dtype='boolean')
            if col in attr_bool_cols else np.nan
        )

    if not eligible.any():
        return out

    sub_idx = eligible[eligible].index
    sub = out.loc[sub_idx].copy()
    launch = breakout_component_score(sub)
    reversal = reversal_component_score(sub)
    rhythm = volume_rhythm_component_score(sub)
    factor = pd.to_numeric(sub.get("score_v2_factor"), errors="coerce").astype(float)
    regime = reversal_regime_multiplier(sub) if V3_REVERSAL_REGIME_ENABLED else 1.0

    out.loc[sub_idx, "score_v3_launch"] = launch
    out.loc[sub_idx, "score_v3_reversal"] = reversal
    out.loc[sub_idx, "score_v3_rhythm"] = rhythm
    out.loc[sub_idx, "score_v3_regime_rev"] = regime
    out.loc[sub_idx, "score_v3_1d"] = build_score_v3_1d(sub)
    out.loc[sub_idx, "score_v3_8_contrarian"] = build_contrarian_score(
        launch, reversal, rhythm
    )

    base = blend_score_v3_components(
        sub,
        launch=launch,
        reversal=reversal,
        rhythm=rhythm,
        factor=factor,
        reversal_regime=regime,
    )
    out.loc[sub_idx, "score_v3_base"] = base

    old_base = blend_score_v3_components(
        sub,
        wl=V3_OLD_W_LAUNCH,
        wr=V3_OLD_W_REVERSAL,
        wv=V3_OLD_W_VOLUME_RHYTHM,
        wf=V3_OLD_W_FACTOR,
        launch=launch,
        reversal=reversal,
        rhythm=rhythm,
        factor=factor,
        reversal_regime=regime,
    )
    out.loc[sub_idx, "score_v3_old_weights"] = apply_v3_factor_filter(sub, old_base, factor)

    raw = apply_v3_factor_filter(sub, base, factor)
    pa = blend_score_v3_price_action(
        sub, launch=launch, reversal=reversal, rhythm=rhythm, factor=factor
    )
    out.loc[sub_idx, "score_v3_raw"] = raw
    out.loc[sub_idx, V3_PA_SCORE_COL] = pa

    cfg = get_cta_blend_config()
    score_pre_risk = raw.copy()
    if V3_CTA_BLEND_ENABLED and cfg["enabled"] and "score_cta_norm" in sub.columns:
        w = float(cfg["blend_weight"])
        cta = pd.to_numeric(sub["score_cta_norm"], errors="coerce").astype(float)
        has = score_pre_risk.notna() & cta.notna()
        if has.any():
            score_pre_risk.loc[has] = (
                (1.0 - w) * score_pre_risk.loc[has] + w * cta.loc[has]
            ).clip(0.0, 1.0)

    panel_cols = [c for c in ("ts_code", "trade_date", "close", "ret_1d") if c in out.columns]
    panel = out[panel_cols].copy() if panel_cols else sub
    score = apply_v3_risk_pipeline(panel, sub, score_pre_risk)

    filter_delta = raw - base
    cta_delta = score_pre_risk - raw
    risk_delta = score - score_pre_risk
    residual = score - (base + filter_delta + cta_delta + risk_delta)
    inertia_hit, crash_hit = _risk_flag_series(panel, sub)
    filter_hit = filter_delta < -1e-12
    crowding_hit = pd.Series(False, index=sub.index, dtype=bool)

    out.loc[sub_idx, "score_v3_attr_filter_delta"] = filter_delta
    out.loc[sub_idx, "score_v3_attr_filter_hit"] = filter_hit
    out.loc[sub_idx, "score_v3_attr_cta_delta"] = cta_delta
    out.loc[sub_idx, "score_v3_attr_risk_delta"] = risk_delta
    out.loc[sub_idx, "score_v3_attr_inertia_hit"] = inertia_hit
    out.loc[sub_idx, "score_v3_attr_crash_hit"] = crash_hit
    out.loc[sub_idx, "score_v3_attr_crowding_hit"] = crowding_hit
    out.loc[sub_idx, "score_v3_attr_residual"] = residual

    out.loc[sub_idx, V3_SCORE_COL] = score
    out.loc[sub_idx, V3_RANK_COL] = score.rank(method="first", ascending=False)
    return out
