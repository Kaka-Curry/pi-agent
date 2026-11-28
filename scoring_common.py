# -*- coding: utf-8 -*-
"""scoring 公共层：常量 + 全局状态 + 纯函数（pct_rank / mark_factor_eligibility 等）。

从 scoring.py 头部整体搬出（2026-09-13 结构拆分，数学未改）。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

import scoring_config

from v3_factor_filter import apply_v3_factor_filter
from v3_regime import reversal_regime_multiplier
from v3_risk_controls import apply_v3_risk_pipeline

from scoring_config import (
    CTA_BLEND_ENABLED,
    CTA_BLEND_WEIGHT,
    CTA_GATE_MODE,
    CTA_MISSING_NORM,
    CTA_REQUIRE_BACKTEST,
    CTA_SHARPE_CLIP,
    CTA_SHARPE_MIN_FOR_RANK,
    LEGACY_ELIGIBLE_COL,
    LEGACY_RANK_COL,
    LEGACY_SCORE_COL,
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
    V2_PULLBACK_BANDS,
    V2_PULLBACK_CONTINUOUS_FAR,
    V2_PULLBACK_CONTINUOUS_MID,
    V2_PULLBACK_CONTINUOUS_OUTER,
    V2_PULLBACK_HALF_WIDTH,
    V2_PULLBACK_SCORING_MODE,
    V2_VOL_BOOST_TS_MIN_PERIODS,
    V2_VOL_BOOST_TS_WINDOW,
    V2_VOL_BOOST_WEIGHT_ACCEL,
    V2_VOL_BOOST_WEIGHT_RATIO,
    V2_VOL_BOOST_WEIGHT_RATIO_TS,
    V2_VOL_PENALTY_QUANTILE_HI,
    V2_VOL_PENALTY_QUANTILE_MID,
    V2_WEIGHT_DEFAULTS,
    V2_EXPERIMENTAL_RET20_BLEND_ENABLED,
    V2_EXPERIMENTAL_RET20_BLEND_WEIGHT,
    V2_EXPERIMENTAL_V2_COND_RET20_WEIGHT,
    V2_EXPERIMENTAL_V2_RET60_HIGH_Q,
    V2_EXPERIMENTAL_V2_RET20_WEAK_Q,
    V2_EXPERIMENTAL_V2_INERTIA_DECAY,
    V2_CORE_WEIGHT_DEFAULTS,
    V2_PULLBACK_BONUS_WEIGHT,
    CPO_PRODUCT_CORE_N,
    CPO_PRODUCT_EXPERIMENT_MODE,
    CPO_PRODUCT_WATCH_N,
    V3_SCORE_COL,
    V3_RANK_COL,
    V3_W_FACTOR,
    V3_W_LAUNCH,
    V3_W_REVERSAL,
    V3_W_VOLUME_RHYTHM,
    V3_OLD_W_FACTOR,
    V3_OLD_W_LAUNCH,
    V3_OLD_W_REVERSAL,
    V3_OLD_W_VOLUME_RHYTHM,
    V3_W_RET10,
    V3_W_RET20,
    V3_INERTIA_DECAY,
    V3_RET60_HIGH_Q,
    V3_RET20_WEAK_Q,
    V3_LOW60_RET20_BLEND,
    V3_CRASH_RET1D_PENALTY,
    V3_CRASH_RET1D_THRESHOLD,
    V3_CTA_BLEND_ENABLED,
    V3_1D_W_FACTOR,
    V3_1D_W_RET5,
    V3_1D_W_PULLBACK,
    V3_1D_W_VOL_RATIO,
    V3_1D_W_BIAS,
    V3_1D_INERTIA_DECAY,
    V3_1D_LOW60_RET20_BLEND,
    V3_FACTOR_FILTER_ENABLED,
    V3_LINEAR_PENALTIES_ENABLED,
    V3_PA_SCORE_COL,
    V3_PA_W_FACTOR,
    V3_PA_W_PRICE_ACTION,
    V3_PA_W_RHYTHM,
    V3_REVERSAL_REGIME_ENABLED,
    V3_SCORE_RAW_COL,
    V3_USE_RISK_CONTROLS,
    V3_W_REVERSAL,
)

# 实验模式：None | ret20_blend | ret20_cond_decay | launch_boost | breakout | mix_ret20_30
EXPERIMENT_MODE_RET20_BLEND = "ret20_blend"
EXPERIMENT_MODE_RET20_COND_DECAY = "ret20_cond_decay"
EXPERIMENT_MODE_LAUNCH_BOOST = "launch_boost"
EXPERIMENT_MODE_BREAKOUT = "breakout"
EXPERIMENT_MODE_CPO_PRODUCT = CPO_PRODUCT_EXPERIMENT_MODE
EXPERIMENT_MODE_CPO_SECTOR = "cpo_sector"  # 兼容别名，公式同 cpo_product / breakout
EXPERIMENT_MODE_CPO_FWD3 = "cpo_fwd3"
EXPERIMENT_MODE_CPO_DUAL_LANE = "cpo_dual_lane"
EXPERIMENT_MODE_CPO_ENRICHED = "cpo_enriched"
EXPERIMENT_MODE_MIX_RET20_30 = "mix_ret20_30"

# 实验 v3（仅本模块；见 signal_demo_experiment_v3 / paper experiment_v3）
V3_COND_RET20_WEIGHT = 0.40
V3_RET60_HIGH_Q = 0.80
V3_RET20_WEAK_Q = 0.50
V3_INERTIA_DECAY = 0.12
V3_LAUNCH_RET10_HIGH_Q = 0.70
V3_LAUNCH_WEIGHT = 0.10
V3_BREAKOUT_RET20_MAX = 0.0
V3_BREAKOUT_RET10_HIGH_Q = 0.60
V3_BREAKOUT_BONUS = 0.08
V3_LAUNCH_RET5_HIGH_Q = 0.75
V3_BREAKOUT_RET5_HIGH_Q = 0.65

# 实验 breakout / mix_ret20_30（对齐 analyze_score_improvements 快测公式）
BREAKOUT_W_FACTOR = 0.55
BREAKOUT_W_SHORT = 0.30
BREAKOUT_W_VOL = 0.15
MIX_RET20_FACTOR_W = 0.70
MIX_RET20_MOMENTUM_W = 0.30

# CPO 板块 fwd3 实验：短加速 + 量能；双轨分榜见 top_n_cpo_dual_lane
CPO_FWD3_W_ACCEL = 0.12
CPO_FWD3_W_VOL20 = 0.08
CPO_DUAL_N_COMPUTE = 5
CPO_DUAL_N_OPTICAL = 5
CPO_CORE_N = CPO_PRODUCT_CORE_N
CPO_WATCH_N = CPO_PRODUCT_WATCH_N
CPO_ENRICHED_W_OBV = 0.06
CPO_ENRICHED_W_MF = 0.06
CPO_ENRICHED_W_SECTOR = 0.05
CPO_ENRICHED_W_MINUTE = 0.05
CPO_ENRICHED_W_HK = 0.04
CPO_ENRICHED_W_CLOSE_LOC = 0.04

_SCORE_WEIGHTS_JSON = Path(__file__).resolve().parent / "output" / "score_v2_weights.json"

# ── 权重冻结（回测前视防护，2026-09-05）──
# 背景：`score_v2_weights.json` 由 reco_memory 每日更新，而回测历史日时读的是
# 「今天」的文件 → 用未来权重跑历史（前视）。历史权重已不可重建（无按日备份），
# 但权重只有 defensive/neutral/aggressive 三档离散值，可穷举扫描其影响边界。
# 本开关让回测能**冻结**权重到某一档，从而量化该前视的量级。
# 默认 None = 完全沿用读文件行为，生产链路零影响。
_WEIGHTS_OVERRIDE: dict[str, float] | None = None


def set_weights_override(weights: dict[str, float] | None) -> None:
    """冻结 score_v2 权重（仅回测/扫描用）。传 None 恢复读文件。

    只覆盖已存在的键；未知键忽略。覆盖后重新归一化到和为 1。
    """
    global _WEIGHTS_OVERRIDE
    _WEIGHTS_OVERRIDE = {k: float(v) for k, v in weights.items()} if weights else None


def get_weights_override() -> dict[str, float] | None:
    """返回当前冻结的权重（None = 未冻结，走文件）。"""
    return dict(_WEIGHTS_OVERRIDE) if _WEIGHTS_OVERRIDE else None


def _apply_weights_override(base: dict[str, float]) -> dict[str, float]:
    """在已算好的权重上施加冻结值，并重新归一化。"""
    if not _WEIGHTS_OVERRIDE:
        return base
    out = dict(base)
    for k, v in _WEIGHTS_OVERRIDE.items():
        if k in out and v is not None:
            out[k] = float(v)
    s = sum(out.values())
    if s > 0 and abs(s - 1.0) > 1e-6:
        out = {k: v / s for k, v in out.items()}
    return out

# 权重/配置读取失败时是否已在本次进程告警过（避免每个标的刷一次屏）
_WEIGHT_FALLBACK_WARNED: set[str] = set()


def _warn_weight_fallback(section: str, exc: BaseException | None = None) -> None:
    """权重配置文件读取/解析失败 → 用代码默认值打分。

    2026-09-03 修正（第 6 波静默失效治理）：原实现 `except ...: pass`，
    文件损坏（半截写入 / JSON 语法错 / 类型不对）时会静默退回
    V2_WEIGHT_DEFAULTS，**score_v3 主分照常产出、报告格式完全正常**，
    但用的是你没调过的默认权重 —— 这是典型的「数字错了但没人发现」。
    现在每次退避都显式喊出来（同 section 只喊一次，避免刷屏）。
    """
    if section in _WEIGHT_FALLBACK_WARNED:
        return
    _WEIGHT_FALLBACK_WARNED.add(section)
    detail = f"（{type(exc).__name__}: {exc}）" if exc is not None else ""
    print(
        f"[scoring] ⚠️ 权重配置读取失败 → 本轮 score_v3 用**代码默认值**打分，"
        f"你在 {_SCORE_WEIGHTS_JSON.name} 里调过的参数**全部未生效** {detail}\n"
        f"         受影响段：{section} ｜ 文件：{_SCORE_WEIGHTS_JSON}"
    )


def _experiment_short_momentum_rank(sub: pd.DataFrame) -> pd.Series:
    """10 日动量分位；无 ret_10d 时用 ret_5d。"""
    if "ret_10d" in sub.columns:
        raw = pd.to_numeric(sub["ret_10d"], errors="coerce")
    else:
        raw = pd.to_numeric(sub["ret_5d"], errors="coerce")
    return pct_rank(raw)


def _coerce_bool_column(series: pd.Series) -> pd.Series:
    """bool 列：避免 fillna(False) 触发 pandas object downcast FutureWarning。"""
    if series.dtype == bool:
        return series
    return series.astype("boolean").fillna(False).astype(bool)


def _finalize_score_dtypes(df: pd.DataFrame) -> pd.DataFrame:
    """concat / 横截面后统一数值与 bool dtype。"""
    out = df
    for col in ["score_v2", "rank_today_v2", "score_vol_boost", "score_v3", "score_v3_base", "rank_today_v3"]:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce")
    if "score_eligible_rank" in out.columns:
        out["score_eligible_rank"] = _coerce_bool_column(out["score_eligible_rank"])
    return out


POSITIVE_FACTORS = ["ret_60d", "vol_20d", "vol_60d"]
NEGATIVE_FACTORS = ["bias_ma60"]
CORE_FACTORS = POSITIVE_FACTORS + NEGATIVE_FACTORS
RANK_COLS = [f"{f}_rank" for f in CORE_FACTORS]

V2_REQUIRED_FACTORS = ["ret_60d", "bias_ma20", "vol_20d", "vol_60d"]
V2_SCORE_COLS = [
    "score_pullback_20",
    "score_pullback_bonus",
    "score_v2_core",
    "score_trend_60",
    "rank_vol_20",
    "rank_vol_60",
    "vol_rank_mix",
    "vol_factor",
    "score_vol_boost",
    "score_ram_60",
    "score_v2_factor",
    "cta_sharpe",
    "cta_best_strategy",
    "score_cta_norm",
    "score_v2",
    "rank_today_v2",
    "score_eligible_rank",
]

V3_SCORE_COLS = [
    "score_v3_launch",
    "score_v3_reversal",
    "score_v3_rhythm",
    "score_v3_1d",
    "score_v3_8_contrarian",
    "score_v3_base",
    "score_v3_raw",
    "score_v3_regime_rev",
    "score_v3_price_action",
    "factor_slow",
    "score_v3_raw_old_filter",
    "score_v3_raw_slow_filter",
    "score_v3_raw_slow_filter_proposed",
    "factor_slow_v2",
    "score_v3_slow",
    "score_v3_slow_proposed",
    "score_v3_old_weights",
    "score_v3_attr_filter_delta",
    "score_v3_attr_filter_hit",
    "score_v3_attr_cta_delta",
    "score_v3_attr_risk_delta",
    "score_v3_attr_inertia_hit",
    "score_v3_attr_crash_hit",
    "score_v3_attr_crowding_hit",
    "score_v3_attr_residual",
    "score_v3",
    V3_RANK_COL,
]

MIN_TRADING_DAYS = 61

# 生产默认：±2% 对称回踩（见 scoring_config.V2_DEFAULT_PULLBACK_BANDS）
_PULLBACK_BANDS: list[tuple[tuple[float | None, float | None], float]] = V2_PULLBACK_BANDS


def calc_pullback_score_discrete(bias: pd.Series) -> pd.Series:
    """bias_ma20 -> 三档回踩分 0 / 0.6 / 1.0；NaN 保持 NaN。"""
    out = pd.Series(np.nan, index=bias.index, dtype=float)
    if bias.empty:
        return out
    b = bias.astype(float)
    for (lo, hi), score in _PULLBACK_BANDS:
        mask = b.notna() & (b >= lo) & (b < hi)
        out.loc[mask] = score
    out.loc[b.notna() & out.isna()] = 0.0
    return out


def calc_pullback_score_continuous(
    bias: pd.Series,
    *,
    half_width: float | None = None,
    outer: float | None = None,
    far: float | None = None,
    mid_score: float | None = None,
) -> pd.Series:
    """
    bias_ma20 -> [0,1] 连续回踩舒适度。
    |bias|≤h: 1.0；h~outer 线性降至 mid；outer~far 线性降至 0；|bias|>far: 0。
    """
    h = V2_PULLBACK_HALF_WIDTH if half_width is None else half_width
    o = V2_PULLBACK_CONTINUOUS_OUTER if outer is None else outer
    f = V2_PULLBACK_CONTINUOUS_FAR if far is None else far
    mid = V2_PULLBACK_CONTINUOUS_MID if mid_score is None else mid_score
    if o <= h or f <= o:
        raise ValueError(f"pullback continuous bands invalid: h={h}, outer={o}, far={f}")

    b = bias.astype(float)
    out = pd.Series(np.nan, index=bias.index, dtype=float)
    valid = b.notna()
    if not valid.any():
        return out

    abs_b = b.abs().to_numpy()
    mask = valid.to_numpy()
    ab = abs_b[mask]
    piece = np.where(
        ab <= h,
        1.0,
        np.where(
            ab <= o,
            1.0 - (1.0 - mid) * (ab - h) / (o - h),
            np.where(ab <= f, mid * (1.0 - (ab - o) / (f - o)), 0.0),
        ),
    )
    filled = np.full(len(b), np.nan, dtype=float)
    filled[mask] = piece
    out[:] = filled
    return out


def calc_pullback_score(bias: pd.Series, *, mode: str | None = None) -> pd.Series:
    """bias_ma20 -> 短期回踩舒适度 0~1；mode 默认读 scoring_config。"""
    m = (mode or V2_PULLBACK_SCORING_MODE or "discrete").strip().lower()
    if m == "continuous":
        return calc_pullback_score_continuous(bias)
    if m == "discrete":
        return calc_pullback_score_discrete(bias)
    raise ValueError(f"unknown pullback scoring mode: {mode!r}")


def calc_vol_factor(vol_rank_mix: pd.Series) -> pd.Series:
    """波动分位合成后的辅助分；极端高波动递减惩罚（阈值见 scoring_config）。"""
    v = vol_rank_mix.astype(float)
    q_mid, q_hi = V2_VOL_PENALTY_QUANTILE_MID, V2_VOL_PENALTY_QUANTILE_HI
    factor = np.where(v <= q_mid, v, np.where(v <= q_hi, v * 0.5, v * 0.2))
    return pd.Series(factor, index=vol_rank_mix.index, dtype=float)


def calc_ram_60(ret_60d: pd.Series, vol_60d: pd.Series) -> pd.Series:
    """60 日风险调整动量 ret_60d/vol_60d；非正收益或无效波动为 NaN。"""
    ram = ret_60d.astype(float) / vol_60d.astype(float)
    ram = ram.where(ret_60d > 0)
    ram = ram.where(vol_60d > 0)
    return ram


def pct_rank(series: pd.Series) -> pd.Series:
    """横截面百分位排名，越大越好。"""
    return series.rank(pct=True, method="average")


def mark_factor_eligibility(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["factors_valid_count"] = out[CORE_FACTORS].notna().sum(axis=1)
    out["score_eligible"] = out[CORE_FACTORS].notna().all(axis=1)
    return out


def mark_factor_eligibility_v2(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["factors_valid_count_new"] = out[V2_REQUIRED_FACTORS].notna().sum(axis=1)
    out["score_eligible_new"] = out[V2_REQUIRED_FACTORS].notna().all(axis=1)
    out["ram_60"] = calc_ram_60(out["ret_60d"], out["vol_60d"])
    return out



def breakout_component_score(elig: pd.DataFrame) -> pd.Series:
    """突破轨合成分（与 EXPERIMENT_MODE_BREAKOUT 一致，用于板块内对比）。"""
    wf = float(BREAKOUT_W_FACTOR)
    ws = float(BREAKOUT_W_SHORT)
    wv = float(BREAKOUT_W_VOL)
    factor = pd.to_numeric(elig["score_v2_factor"], errors="coerce")
    r_short = _experiment_short_momentum_rank(elig)
    if "vol_ratio_5_20" in elig.columns:
        volr = pct_rank(pd.to_numeric(elig["vol_ratio_5_20"], errors="coerce"))
    else:
        volr = r_short * 0.0
        wf, ws, wv = wf, ws + wv, 0.0
    has = factor.notna() & r_short.notna()
    score = pd.Series(np.nan, index=elig.index, dtype=float)
    score.loc[has] = (
        wf * factor.loc[has] + ws * r_short.loc[has] + wv * volr.loc[has]
    ).clip(0.0, 1.0)
    return score

def resolve_rank_eligible_col(df: pd.DataFrame) -> str:
    if "score_eligible_rank" in df.columns:
        col = df["score_eligible_rank"]
        if col.notna().any() and _coerce_bool_column(col).any():
            return "score_eligible_rank"
    return PRIMARY_ELIGIBLE_COL

def _rolling_self_pct_rank(series: pd.Series, window: int, min_periods: int) -> pd.Series:
    """当前值在自身过去 window 日窗口内的分位（含当日），范围约 [1/window, 1]。"""

    def _last_pct(win: pd.Series) -> float:
        if len(win) < min_periods:
            return np.nan
        v = win.iloc[-1]
        if pd.isna(v):
            return np.nan
        return float((win <= v).mean())

    return series.rolling(window, min_periods=min_periods).apply(_last_pct, raw=False)
