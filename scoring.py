# -*- coding: utf-8 -*-
"""横截面因子评分（v1 遗留 + v2 主评分）。"""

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


def _normalize_core_weights(raw: dict[str, float]) -> dict[str, float]:
    core = {
        "trend": float(raw.get("trend", V2_CORE_WEIGHT_DEFAULTS["trend"])),
        "vol": float(raw.get("vol", V2_CORE_WEIGHT_DEFAULTS["vol"])),
        "ram": float(raw.get("ram", V2_CORE_WEIGHT_DEFAULTS["ram"])),
    }
    s = sum(core.values())
    if s > 0 and abs(s - 1.0) > 1e-6:
        core = {k: v / s for k, v in core.items()}
    return core


def get_v2_core_weights() -> dict[str, float]:
    """主得分权重（趋势+波动+RAM），不含回踩。"""
    base = dict(V2_CORE_WEIGHT_DEFAULTS)
    if _SCORE_WEIGHTS_JSON.exists():
        try:
            data = json.loads(_SCORE_WEIGHTS_JSON.read_text(encoding="utf-8"))
            w = data.get("weights") or data
            for k in ("trend", "vol", "ram"):
                if k in w and w[k] is not None:
                    base[k] = float(w[k])
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as _e:
            _warn_weight_fallback("weights(trend/vol/ram) 主得分权重", _e)
    return _apply_weights_override(_normalize_core_weights(base))


def get_pullback_bonus_weight() -> float:
    """回踩附加分系数；JSON 用 pullback_bonus 键（勿复用 weights.pullback 主得分权重）。"""
    w = float(V2_PULLBACK_BONUS_WEIGHT)
    if _SCORE_WEIGHTS_JSON.exists() and not scoring_config.V2_PULLBACK_IN_CORE:
        try:
            data = json.loads(_SCORE_WEIGHTS_JSON.read_text(encoding="utf-8"))
            block = data.get("weights") or data
            if block.get("pullback_bonus") is not None:
                w = float(block["pullback_bonus"])
            elif data.get("pullback_bonus") is not None:
                w = float(data["pullback_bonus"])
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as _e:
            _warn_weight_fallback("pullback_bonus 回踩附加分系数", _e)
    return max(0.0, min(0.35, w))


def get_v2_weights_with_vol_boost(vol_boost_weight: float) -> dict[str, float]:
    """在 core 权重上挤出 vol_boost 份额。"""
    w = float(vol_boost_weight)
    w = max(0.0, min(0.35, w))
    base = get_v2_core_weights()
    scale = 1.0 - w
    out = {k: base[k] * scale for k in ("trend", "vol", "ram")}
    out["vol_boost"] = w
    return out


# ── 市场姿态自动检测 ──
_AUTO_STANCE: str | None = None  # None=neutral, "defensive"/"aggressive"


def auto_detect_stance(df: pd.DataFrame) -> str:
    """Detect market regime from cross-section data.

    Returns
    -------
    str
        "defensive" — broad weakness (>50% stocks down 5d, median < -1%)
        "aggressive" — broad strength (<40% down 5d, median > +1%)
        "neutral" — mixed conditions
    """
    import numpy as np
    ret_5d = pd.to_numeric(df.get("ret_5d", pd.Series(dtype=float)), errors="coerce")
    ret_20d = pd.to_numeric(df.get("ret_20d", pd.Series(dtype=float)), errors="coerce")

    if ret_5d.notna().sum() < 10:
        return "neutral"
    neg_5d_share = float((ret_5d < 0).mean())
    avg_ret_5d = float(ret_5d.mean())
    neg_20d_share = float((ret_20d < 0).mean()) if ret_20d.notna().sum() > 10 else 0.5

    # Defensive: broad short-term decline
    if neg_5d_share > 0.50 and avg_ret_5d < -0.01:
        return "defensive"
    # Aggressive: broad short-term strength
    if neg_5d_share < 0.40 and avg_ret_5d > 0.01:
        return "aggressive"
    # Fallback: check 20d for confirmation
    if neg_20d_share > 0.55:
        return "defensive"
    return "neutral"


def set_market_stance(df: pd.DataFrame | None = None) -> str:
    """Auto-detect stance from cross-section data and set the module-level override.

    Parameters
    ----------
    df : pd.DataFrame or None
        Cross-section data with 'ret_5d' column. If None, resets to neutral.

    Returns
    -------
    str
        The detected stance.
    """
    global _AUTO_STANCE
    if df is None:
        _AUTO_STANCE = None
        return "neutral"
    _AUTO_STANCE = auto_detect_stance(df)
    return _AUTO_STANCE


def get_v2_weights() -> dict[str, float]:
    """兼容：含 pullback 的四分项（V2_PULLBACK_IN_CORE=True 时用于主得分）。

    如果 _AUTO_STANCE 已设置，自动切换对应的 stance 权重。
    """
    from scoring_config import V2_WEIGHT_BY_STANCE, V2_WEIGHT_DEFAULTS

    global _AUTO_STANCE
    if _AUTO_STANCE is not None and _AUTO_STANCE in V2_WEIGHT_BY_STANCE:
        base = dict(V2_WEIGHT_BY_STANCE[_AUTO_STANCE])
    else:
        base = dict(V2_WEIGHT_DEFAULTS)
    if _SCORE_WEIGHTS_JSON.exists():
        try:
            data = json.loads(_SCORE_WEIGHTS_JSON.read_text(encoding="utf-8"))
            w = data.get("weights") or data
            for k in ("trend", "pullback", "vol", "ram"):
                if k in w and w[k] is not None:
                    base[k] = float(w[k])
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as _e:
            _warn_weight_fallback("weights(trend/pullback/vol/ram) 含回踩主得分权重", _e)
    s = sum(base.values())
    if s > 0 and abs(s - 1.0) > 1e-6:
        base = {k: v / s for k, v in base.items()}
    return _apply_weights_override(base)




def get_cta_blend_config() -> dict:
    """CTA 融合参数；可由 output/score_v2_weights.json 的 cta 段覆盖。"""
    cfg: dict = {
        "enabled": bool(CTA_BLEND_ENABLED),
        "blend_weight": float(CTA_BLEND_WEIGHT),
        "sharpe_min": CTA_SHARPE_MIN_FOR_RANK,
        "clip_lo": float(CTA_SHARPE_CLIP[0]),
        "clip_hi": float(CTA_SHARPE_CLIP[1]),
        "missing_norm": float(CTA_MISSING_NORM),
        "require_backtest": bool(CTA_REQUIRE_BACKTEST),
    }
    if _SCORE_WEIGHTS_JSON.exists():
        try:
            data = json.loads(_SCORE_WEIGHTS_JSON.read_text(encoding="utf-8"))
            cta = data.get("cta") or {}
            if "enabled" in cta:
                cfg["enabled"] = bool(cta["enabled"])
            if cta.get("blend_weight") is not None:
                cfg["blend_weight"] = float(cta["blend_weight"])
            if "sharpe_min" in cta:
                v = cta["sharpe_min"]
                cfg["sharpe_min"] = None if v is None else float(v)
            if cta.get("require_backtest") is not None:
                cfg["require_backtest"] = bool(cta["require_backtest"])
            if cta.get("missing_norm") is not None:
                cfg["missing_norm"] = float(cta["missing_norm"])
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as _e:
            _warn_weight_fallback("cta 融合参数段", _e)
    cfg["blend_weight"] = max(0.0, min(1.0, float(cfg["blend_weight"])))
    cfg["missing_norm"] = max(0.0, min(1.0, float(cfg["missing_norm"])))
    return cfg


def _cta_lookup_maps() -> tuple[dict[str, float], dict[str, str]]:
    from sync_cta_strategies import load_cta_lookup

    lookup = load_cta_lookup()
    sharpe: dict[str, float] = {}
    strat: dict[str, str] = {}
    for code, row in lookup.items():
        sh = row.get("sharpe_ratio")
        if sh is not None and not (isinstance(sh, float) and np.isnan(sh)):
            sharpe[code] = float(sh)
        bs = row.get("best_strategy")
        if bs is not None and str(bs).strip():
            strat[code] = str(bs).strip()
    return sharpe, strat


def resolve_experiment_mode(
    experiment_mode: str | None = None,
    *,
    experiment_ret20_blend: bool | None = None,
) -> str | None:
    """解析实验模式。环境变量 SCORE_V2_EXPERIMENT=ret20_blend|v2|v3|breakout|mix_ret20_30 等。"""
    env = os.environ.get("SCORE_V2_EXPERIMENT", "").strip().lower()
    mode = experiment_mode
    if experiment_ret20_blend is True and mode is None:
        mode = EXPERIMENT_MODE_RET20_BLEND
    elif experiment_ret20_blend is False:
        mode = None
    if mode is None and bool(V2_EXPERIMENTAL_RET20_BLEND_ENABLED):
        mode = EXPERIMENT_MODE_RET20_BLEND
    if env in ("1", "true", "yes", "ret20_blend", "ret20"):
        mode = EXPERIMENT_MODE_RET20_BLEND
    elif env in ("ret20_cond_decay", "cond_ret20_decay", "v2", "experiment_v2"):
        mode = EXPERIMENT_MODE_RET20_COND_DECAY
    elif env in (
        "launch_boost",
        "launch",
        "v3",
        "experiment_v3",
        "startup",
        "启动",
    ):
        mode = EXPERIMENT_MODE_LAUNCH_BOOST
    elif env in ("breakout", "breakout_10_vol", "experiment_breakout"):
        mode = EXPERIMENT_MODE_BREAKOUT
    elif env in (
        "cpo_product",
        "cpo_primary",
        "cpo_core_watch",
        "experiment_cpo_product",
    ):
        mode = EXPERIMENT_MODE_CPO_PRODUCT
    elif env in ("cpo_sector", "cpo", "experiment_cpo_sector"):
        mode = EXPERIMENT_MODE_CPO_SECTOR
    elif env in ("cpo_fwd3", "experiment_cpo_fwd3"):
        mode = EXPERIMENT_MODE_CPO_FWD3
    elif env in ("cpo_dual_lane", "dual_lane", "experiment_cpo_dual_lane"):
        mode = EXPERIMENT_MODE_CPO_DUAL_LANE
    elif env in ("cpo_enriched", "experiment_cpo_enriched"):
        mode = EXPERIMENT_MODE_CPO_ENRICHED
    elif env in (
        "mix_ret20_30",
        "mix_ret20",
        "ret20_30",
        "experiment_mix_ret20_30",
    ):
        mode = EXPERIMENT_MODE_MIX_RET20_30
    if mode is None:
        return None
    mode = str(mode).strip().lower()
    if mode in ("ret20", "ret20_blend"):
        return EXPERIMENT_MODE_RET20_BLEND
    if mode in ("ret20_cond_decay", "cond_ret20_decay", "v2", "experiment_v2"):
        return EXPERIMENT_MODE_RET20_COND_DECAY
    if mode in (
        "launch_boost",
        "launch",
        "v3",
        "experiment_v3",
        "startup",
        "启动",
    ):
        return EXPERIMENT_MODE_LAUNCH_BOOST
    if mode in ("breakout", "breakout_10_vol", "experiment_breakout"):
        return EXPERIMENT_MODE_BREAKOUT
    if mode in (
        "cpo_product",
        "cpo_primary",
        "cpo_core_watch",
        "experiment_cpo_product",
    ):
        return EXPERIMENT_MODE_CPO_PRODUCT
    if mode in ("cpo_sector", "cpo", "experiment_cpo_sector"):
        return EXPERIMENT_MODE_CPO_SECTOR
    if mode in ("cpo_fwd3", "experiment_cpo_fwd3"):
        return EXPERIMENT_MODE_CPO_FWD3
    if mode in ("cpo_dual_lane", "dual_lane", "experiment_cpo_dual_lane"):
        return EXPERIMENT_MODE_CPO_DUAL_LANE
    if mode in ("cpo_enriched", "experiment_cpo_enriched"):
        return EXPERIMENT_MODE_CPO_ENRICHED
    if mode in (
        "mix_ret20_30",
        "mix_ret20",
        "ret20_30",
        "experiment_mix_ret20_30",
    ):
        return EXPERIMENT_MODE_MIX_RET20_30
    return None


def get_v2_experiment_ret20_config(
    override_enabled: bool | None = None,
) -> dict[str, float | bool]:
    """兼容 v1：返回 ret20_blend 权重配置。"""
    mode = resolve_experiment_mode(
        EXPERIMENT_MODE_RET20_BLEND if override_enabled else None,
        experiment_ret20_blend=override_enabled,
    )
    enabled = mode == EXPERIMENT_MODE_RET20_BLEND
    w = float(V2_EXPERIMENTAL_RET20_BLEND_WEIGHT)
    w = max(0.0, min(1.0, w))
    return {"enabled": enabled, "momentum_weight": w, "factor_weight": 1.0 - w}


def apply_experimental_score_adjustments(
    out: pd.DataFrame,
    eligible: pd.Series,
    *,
    experiment_mode: str | None = None,
    experiment_ret20_blend: bool | None = None,
) -> pd.DataFrame:
    """CTA 融合前实验调分：ret20_blend / cond_decay / launch_boost / breakout / mix_ret20_30。"""
    mode = resolve_experiment_mode(
        experiment_mode, experiment_ret20_blend=experiment_ret20_blend
    )
    if mode is None or not eligible.any():
        return out

    out = out.copy()
    sub_idx = eligible[eligible].index
    sub = out.loc[sub_idx]
    factor = pd.to_numeric(sub["score_v2"], errors="coerce").astype(float)
    if mode in (
        EXPERIMENT_MODE_RET20_BLEND,
        EXPERIMENT_MODE_RET20_COND_DECAY,
        EXPERIMENT_MODE_LAUNCH_BOOST,
        EXPERIMENT_MODE_MIX_RET20_30,
    ) and "ret_20d" not in out.columns:
        return out

    r20 = pct_rank(pd.to_numeric(sub["ret_20d"], errors="coerce"))
    r60 = pd.to_numeric(sub["ret_60d"], errors="coerce")

    if mode == EXPERIMENT_MODE_RET20_BLEND:
        w_m = max(0.0, min(1.0, float(V2_EXPERIMENTAL_RET20_BLEND_WEIGHT)))
        w_f = 1.0 - w_m
        has = factor.notna() & r20.notna()
        if not has.any():
            return out
        score = factor.copy()
        score.loc[has] = w_f * factor.loc[has] + w_m * r20.loc[has]
        out.loc[sub_idx, "score_v2"] = score
        return out

    if mode == EXPERIMENT_MODE_RET20_COND_DECAY:
        w_m = max(0.0, min(1.0, float(V2_EXPERIMENTAL_V2_COND_RET20_WEIGHT)))
        w_f = 1.0 - w_m
        decay = max(0.0, float(V2_EXPERIMENTAL_V2_INERTIA_DECAY))
        high_q = float(V2_EXPERIMENTAL_V2_RET60_HIGH_Q)
        weak_q = float(V2_EXPERIMENTAL_V2_RET20_WEAK_Q)

        score = factor.copy()
        r60_rank = pct_rank(r60)
        inertia = (
            factor.notna()
            & r20.notna()
            & r60_rank.notna()
            & (r60_rank > high_q)
            & (r20 < weak_q)
        )
        if inertia.any():
            score.loc[inertia] = (score.loc[inertia] - decay).clip(0.0, 1.0)

        med60 = r60.median()
        low60 = r60.notna() & (r60 < med60)
        cond = low60 & score.notna() & r20.notna()
        if cond.any():
            score.loc[cond] = w_f * score.loc[cond] + w_m * r20.loc[cond]

        out.loc[sub_idx, "score_v2"] = score
        return out

    if mode == EXPERIMENT_MODE_LAUNCH_BOOST:
        w_m = max(0.0, min(1.0, float(V3_COND_RET20_WEIGHT)))
        w_f = 1.0 - w_m
        decay = max(0.0, float(V3_INERTIA_DECAY))
        high_q = float(V3_RET60_HIGH_Q)
        weak_q = float(V3_RET20_WEAK_Q)
        launch_w = max(0.0, float(V3_LAUNCH_WEIGHT))
        breakout_bonus = max(0.0, float(V3_BREAKOUT_BONUS))
        breakout_r20_max = float(V3_BREAKOUT_RET20_MAX)

        score = factor.copy()
        r60_rank = pct_rank(r60)
        inertia = (
            factor.notna()
            & r20.notna()
            & r60_rank.notna()
            & (r60_rank > high_q)
            & (r20 < weak_q)
        )
        if inertia.any():
            score.loc[inertia] = (score.loc[inertia] - decay).clip(0.0, 1.0)

        med60 = r60.median()
        low60 = r60.notna() & (r60 < med60)
        cond = low60 & score.notna() & r20.notna()
        if cond.any():
            score.loc[cond] = w_f * score.loc[cond] + w_m * r20.loc[cond]

        if "ret_10d" in sub.columns:
            r_short = pd.to_numeric(sub["ret_10d"], errors="coerce")
            launch_q = float(V3_LAUNCH_RET10_HIGH_Q)
            breakout_q = float(V3_BREAKOUT_RET10_HIGH_Q)
        else:
            r_short = pd.to_numeric(sub["ret_5d"], errors="coerce")
            launch_q = float(V3_LAUNCH_RET5_HIGH_Q)
            breakout_q = float(V3_BREAKOUT_RET5_HIGH_Q)
        r_short_rank = pct_rank(r_short)

        launch = (
            low60
            & score.notna()
            & r_short_rank.notna()
            & (r_short_rank > launch_q)
        )
        if launch.any():
            score.loc[launch] = (
                score.loc[launch] + launch_w * r_short_rank.loc[launch]
            ).clip(0.0, 1.0)

        breakout = (
            score.notna()
            & r_short_rank.notna()
            & r20.notna()
            & (r20 < breakout_r20_max)
            & (r_short_rank > breakout_q)
        )
        if breakout.any():
            score.loc[breakout] = (score.loc[breakout] + breakout_bonus).clip(
                0.0, 1.0
            )

        out.loc[sub_idx, "score_v2"] = score
        return out


    if mode == EXPERIMENT_MODE_CPO_FWD3:
        base = breakout_component_score(sub)
        r10 = pd.to_numeric(sub.get("ret_10d", sub["ret_5d"]), errors="coerce")
        accel = pd.to_numeric(sub["ret_5d"], errors="coerce") - 0.5 * r10
        boost = float(CPO_FWD3_W_ACCEL) * pct_rank(accel)
        if "vol_20d" in sub.columns:
            boost = boost + float(CPO_FWD3_W_VOL20) * pct_rank(
                pd.to_numeric(sub["vol_20d"], errors="coerce")
            )
        has = base.notna()
        if not has.any():
            return out
        score = (base.loc[has] + boost.loc[has]).clip(0.0, 1.0)
        merged = base.copy()
        merged.loc[has] = score
        out.loc[sub_idx, "score_v2"] = merged
        return out

    if mode == EXPERIMENT_MODE_CPO_DUAL_LANE:
        score = cpo_lane_component_score(sub)
        has = score.notna()
        if not has.any():
            return out
        out.loc[sub_idx, "score_v2"] = score
        return out

    if mode == EXPERIMENT_MODE_CPO_ENRICHED:
        score = cpo_enriched_component_score(sub)
        has = score.notna()
        if not has.any():
            return out
        out.loc[sub_idx, "score_v2"] = score
        return out

    if mode in (
        EXPERIMENT_MODE_BREAKOUT,
        EXPERIMENT_MODE_CPO_PRODUCT,
        EXPERIMENT_MODE_CPO_SECTOR,
    ):
        wf = float(BREAKOUT_W_FACTOR)
        ws = float(BREAKOUT_W_SHORT)
        wv = float(BREAKOUT_W_VOL)
        r_short = _experiment_short_momentum_rank(sub)
        if "vol_ratio_5_20" in sub.columns:
            volr = pct_rank(pd.to_numeric(sub["vol_ratio_5_20"], errors="coerce"))
        else:
            volr = r_short * 0.0
            wf, ws, wv = wf, ws + wv, 0.0
        has = factor.notna() & r_short.notna()
        if not has.any():
            return out
        score = (
            wf * factor.loc[has]
            + ws * r_short.loc[has]
            + wv * volr.loc[has]
        ).clip(0.0, 1.0)
        merged = factor.copy()
        merged.loc[has] = score
        out.loc[sub_idx, "score_v2"] = merged
        return out

    if mode == EXPERIMENT_MODE_MIX_RET20_30:
        wf = max(0.0, min(1.0, float(MIX_RET20_FACTOR_W)))
        wm = max(0.0, min(1.0, float(MIX_RET20_MOMENTUM_W)))
        if abs(wf + wm - 1.0) > 1e-6:
            s = wf + wm
            wf, wm = wf / s, wm / s
        has = factor.notna() & r20.notna()
        if not has.any():
            return out
        score = factor.copy()
        score.loc[has] = wf * factor.loc[has] + wm * r20.loc[has]
        out.loc[sub_idx, "score_v2"] = score
        return out

    return out


def apply_experimental_ret20_blend(
    out: pd.DataFrame,
    eligible: pd.Series,
    *,
    override_enabled: bool | None = None,
) -> pd.DataFrame:
    """兼容别名：仅 ret20_blend。"""
    return apply_experimental_score_adjustments(
        out,
        eligible,
        experiment_mode=EXPERIMENT_MODE_RET20_BLEND if override_enabled else None,
        experiment_ret20_blend=override_enabled,
    )


def apply_cta_blend(out: pd.DataFrame, eligible: pd.Series) -> pd.DataFrame:
    """在因子 score_v2 上融合 CTA Sharpe，并生成 score_eligible_rank。"""
    cfg = get_cta_blend_config()
    out = out.copy()
    out["score_eligible_rank"] = pd.Series(False, index=out.index, dtype=bool)
    out["score_v2_factor"] = pd.NA
    out["cta_sharpe"] = pd.NA
    out["cta_best_strategy"] = pd.NA
    out["score_cta_norm"] = pd.NA

    if not cfg["enabled"] or not eligible.any():
        out.loc[eligible, "score_eligible_rank"] = True
        out.loc[eligible, "score_v2_factor"] = out.loc[eligible, "score_v2"]
        return out

    sharpe_map, strat_map = _cta_lookup_maps()
    codes = out["ts_code"].astype(str).str.strip().str.upper()
    out["cta_sharpe"] = codes.map(sharpe_map)
    out["cta_best_strategy"] = codes.map(strat_map)

    sub_idx = eligible[eligible].index
    sub = out.loc[sub_idx].copy()
    sub["score_v2_factor"] = sub["score_v2"].astype(float)

    has_cta = sub["cta_sharpe"].notna()
    sub["score_cta_norm"] = float(cfg["missing_norm"])
    if has_cta.any():
        clipped = sub.loc[has_cta, "cta_sharpe"].astype(float).clip(
            cfg["clip_lo"], cfg["clip_hi"]
        )
        sub.loc[has_cta, "score_cta_norm"] = pct_rank(clipped)

    w = float(cfg["blend_weight"])
    sub["score_v2"] = (1.0 - w) * sub["score_v2_factor"] + w * sub["score_cta_norm"]
    sub["rank_today_v2"] = sub["score_v2"].rank(method="first", ascending=False)

    rank_ok = pd.Series(True, index=sub.index)
    smin = cfg["sharpe_min"]
    if smin is not None:
        thr = float(smin)
        if cfg["require_backtest"]:
            rank_ok = has_cta & (sub["cta_sharpe"].astype(float) >= thr)
        else:
            rank_ok = (~has_cta) | (sub["cta_sharpe"].astype(float) >= thr)

    sub["score_eligible_rank"] = _coerce_bool_column(rank_ok)

    merge_cols = [
        "score_v2_factor",
        "cta_sharpe",
        "cta_best_strategy",
        "score_cta_norm",
        "score_v2",
        "rank_today_v2",
        "score_eligible_rank",
    ]
    for col in merge_cols:
        out.loc[sub_idx, col] = sub[col].values

    return out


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
    for col in V3_SCORE_COLS:
        out[col] = np.nan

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
    score = raw.copy()
    if V3_CTA_BLEND_ENABLED and cfg["enabled"] and "score_cta_norm" in sub.columns:
        w = float(cfg["blend_weight"])
        cta = pd.to_numeric(sub["score_cta_norm"], errors="coerce").astype(float)
        has = score.notna() & cta.notna()
        if has.any():
            score.loc[has] = (
                (1.0 - w) * score.loc[has] + w * cta.loc[has]
            ).clip(0.0, 1.0)

    panel_cols = [c for c in ("ts_code", "trade_date", "close", "ret_1d") if c in out.columns]
    panel = out[panel_cols].copy() if panel_cols else sub
    score = apply_v3_risk_pipeline(panel, sub, score)

    out.loc[sub_idx, V3_SCORE_COL] = score
    out.loc[sub_idx, V3_RANK_COL] = score.rank(method="first", ascending=False)
    return out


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




def cpo_short_accel_rank(elig: pd.DataFrame) -> pd.Series:
    """5日动量减半个10日动量，刻画短期加速。"""
    r5 = pd.to_numeric(elig["ret_5d"], errors="coerce")
    if "ret_10d" in elig.columns:
        r10 = pd.to_numeric(elig["ret_10d"], errors="coerce")
    else:
        r10 = r5
    return pct_rank(r5 - 0.5 * r10)


def _enriched_pct_rank(elig: pd.DataFrame, col: str, *, min_valid_frac: float = 0.05) -> pd.Series | None:
    """列存在且有效值足够时才做分位，避免全 NaN 列污染 boost。"""
    if col not in elig.columns:
        return None
    s = pd.to_numeric(elig[col], errors="coerce")
    n = int(s.notna().sum())
    if n < max(3, int(len(elig) * min_valid_frac)):
        return None
    return pct_rank(s)


def cpo_enriched_component_score(elig: pd.DataFrame) -> pd.Series:
    """breakout 基底 + OBV/资金流/板块/分钟/北向/收盘位置（列存在且有效才加权）。"""
    base = breakout_component_score(elig)
    boost = pd.Series(0.0, index=elig.index, dtype=float)
    for col, w in (
        ("obv_slope_5d", CPO_ENRICHED_W_OBV),
        ("net_mf_amount", CPO_ENRICHED_W_MF),
        ("sector_ret_5d", CPO_ENRICHED_W_SECTOR),
        ("hk_ratio_chg", CPO_ENRICHED_W_HK),
        ("close_loc", CPO_ENRICHED_W_CLOSE_LOC),
    ):
        r = _enriched_pct_rank(elig, col)
        if r is not None:
            boost = boost + float(w) * r
    minute_rank = _enriched_pct_rank(elig, "minute_pm_vs_am")
    if minute_rank is None:
        minute_rank = _enriched_pct_rank(elig, "minute_mom_open30")
    if minute_rank is not None:
        boost = boost + float(CPO_ENRICHED_W_MINUTE) * minute_rank
    has = base.notna()
    if not has.any():
        return pd.Series(np.nan, index=elig.index, dtype=float)
    return (base.loc[has] + boost.loc[has]).clip(0.0, 1.0)


def cpo_lane_component_score(elig: pd.DataFrame) -> pd.Series:
    """分轨合成分：算力轨偏 breakout+ret5；光模块轨叠加 vol20 与短加速。"""
    from universe import cpo_compute_lane

    bo = breakout_component_score(elig)
    r5 = pct_rank(pd.to_numeric(elig["ret_5d"], errors="coerce"))
    accel = cpo_short_accel_rank(elig)
    is_compute = elig["ts_code"].astype(str).map(cpo_compute_lane)
    if "vol_20d" in elig.columns:
        v20 = pct_rank(pd.to_numeric(elig["vol_20d"], errors="coerce"))
    else:
        v20 = r5 * 0.0
    comp = (bo + 0.35 * r5).clip(0.0, 1.0)
    opt = (0.40 * bo + 0.35 * r5 + 0.15 * v20 + 0.10 * accel).clip(0.0, 1.0)
    score = pd.Series(np.nan, index=elig.index, dtype=float)
    score.loc[is_compute] = comp.loc[is_compute]
    score.loc[~is_compute] = opt.loc[~is_compute]
    return score


def top_n_cpo_dual_lane(
    df_scored: pd.DataFrame,
    *,
    n_compute: int | None = None,
    n_optical: int | None = None,
    eligible_col: str | None = None,
) -> pd.DataFrame:
    """CPO 双轨 Top5+5：算力轨 + 光模块轨（各轨内按 score_v2 排序）。"""
    from universe import cpo_compute_lane, cpo_sector_codes_set

    nc = int(CPO_DUAL_N_COMPUTE if n_compute is None else n_compute)
    no = int(CPO_DUAL_N_OPTICAL if n_optical is None else n_optical)
    elig_col = eligible_col or resolve_rank_eligible_col(df_scored)
    sector = cpo_sector_codes_set()
    pool = df_scored[
        df_scored["ts_code"].astype(str).str.strip().str.upper().isin(sector)
        & df_scored[elig_col].astype(bool)
    ].copy()
    comp = pool[pool["ts_code"].astype(str).map(cpo_compute_lane)]
    opt = pool[~pool["ts_code"].astype(str).map(cpo_compute_lane)]
    parts = []
    if not comp.empty and nc > 0:
        c = comp.sort_values(PRIMARY_SCORE_COL, ascending=False).head(nc).copy()
        c["list_channel"] = "cpo_compute"
        parts.append(c)
    if not opt.empty and no > 0:
        o = opt.sort_values(PRIMARY_SCORE_COL, ascending=False).head(no).copy()
        o["list_channel"] = "cpo_optical"
        parts.append(o)
    if not parts:
        return pool.head(0)
    out = pd.concat(parts, ignore_index=True)
    out["rank"] = np.arange(1, len(out) + 1)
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


def score_cpo_product_cross_section(
    df: pd.DataFrame,
    *,
    experiment_mode: str | None = None,
    **kwargs,
) -> pd.DataFrame:
    """CPO 产品轨横截面打分（breakout 公式，全池分位后板块内排序）。"""
    mode = experiment_mode or EXPERIMENT_MODE_CPO_PRODUCT
    return score_cross_section(df, experiment_mode=mode, **kwargs)


def build_cpo_product_list(
    df_scored: pd.DataFrame,
    *,
    n_core: int | None = None,
    n_watch: int | None = None,
) -> pd.DataFrame:
    """核心 Top10 + 观察 Top5（CPO 产品主榜）。"""
    return top_n_cpo_core_watch(df_scored, n_core=n_core, n_watch=n_watch)


def top_n_cpo_sector_breakout(
    df_scored: pd.DataFrame,
    n: int = 10,
    *,
    experiment_mode: str | None = None,
) -> pd.DataFrame:
    """兼容：取 CPO 产品榜核心池前 n（默认 10）。新代码请用 build_cpo_product_list。"""
    full = build_cpo_product_list(df_scored)
    core = full[full["list_channel"] == "cpo_core"]
    if core.empty:
        from universe import cpo_sector_codes_set

        sector = cpo_sector_codes_set()
        pool = df_scored[
            df_scored["ts_code"].astype(str).str.strip().str.upper().isin(sector)
        ]
        return top_n_eligible(pool, n)
    return core.head(n).reset_index(drop=True)


def top_n_cpo_core_watch(
    df_scored: pd.DataFrame,
    *,
    n_core: int | None = None,
    n_watch: int | None = None,
    eligible_col: str | None = None,
) -> pd.DataFrame:
    """核心 Top10 + 观察 Top5（板块内按 score_v2 顺延第 11–15 名）。"""
    from universe import cpo_sector_codes_set

    nc = int(CPO_CORE_N if n_core is None else n_core)
    nw = int(CPO_WATCH_N if n_watch is None else n_watch)
    elig_col = eligible_col or resolve_rank_eligible_col(df_scored)
    sector = cpo_sector_codes_set()
    pool = df_scored[
        df_scored["ts_code"].astype(str).str.strip().str.upper().isin(sector)
        & df_scored[elig_col].astype(bool)
    ].copy()
    ranked = pool.sort_values(PRIMARY_SCORE_COL, ascending=False).reset_index(drop=True)
    core = ranked.head(nc).copy()
    core["list_channel"] = "cpo_core"
    watch = ranked.iloc[nc : nc + nw].copy()
    watch["list_channel"] = "cpo_watch"
    parts = [p for p in (core, watch) if not p.empty]
    if not parts:
        return ranked.head(0)
    out = pd.concat(parts, ignore_index=True)
    out["rank"] = np.arange(1, len(out) + 1)
    return out


def top_n_dual_quality_breakout(
    df_quality: pd.DataFrame,
    df_breakout: pd.DataFrame,
    *,
    n_quality: int = 5,
    n_breakout: int = 5,
) -> pd.DataFrame:
    """双榜：质量轨 Top N + 突破轨 Top M（去重，突破不重复质量已选）。"""
    q = top_n_eligible(df_quality, n_quality).copy()
    q["list_channel"] = "quality"
    used = set(q["ts_code"].astype(str))
    elig_col = resolve_rank_eligible_col(df_breakout)
    pool = df_breakout[df_breakout[elig_col].astype(bool)].copy()
    pool = pool[~pool["ts_code"].astype(str).isin(used)]
    b = (
        pool.sort_values(PRIMARY_SCORE_COL, ascending=False)
        .head(n_breakout)
        .copy()
    )
    b["list_channel"] = "breakout"
    out = pd.concat([q, b], ignore_index=True)
    out["rank"] = np.arange(1, len(out) + 1)
    return out


def validate_score_v2(df: pd.DataFrame, *, label: str = "score_v2") -> None:
    if "score_v2" not in df.columns:
        print(f"[{label}] 无 score_v2 列，跳过校验")
        return

    print(f"\n--- v2 评分校验 ({label}) ---")
    if "trade_date" in df.columns and "score_eligible_new" in df.columns:
        counts = df.groupby("trade_date")["score_eligible_new"].sum()
        print(f"每日可评分数量: min={counts.min():.0f}, max={counts.max():.0f}, mean={counts.mean():.1f}")

    eligible = df[df["score_eligible_new"].astype(bool)]
    s = eligible["score_v2"].dropna()
    if len(s):
        print(f"score_v2 范围: [{s.min():.4f}, {s.max():.4f}]")
    if not scoring_config.V2_PULLBACK_IN_CORE:
        print(
            f"回踩模式: 附加分 weight={get_pullback_bonus_weight():.2f} "
            f"(主得分= trend+vol+ram)"
        )
        if "score_v2_core" in eligible.columns:
            sc = eligible["score_v2_core"].dropna()
            if len(sc):
                print(f"score_v2_core 范围: [{sc.min():.4f}, {sc.max():.4f}]")
    cfg = get_cta_blend_config()
    if cfg["enabled"] and "cta_sharpe" in df.columns:
        el = df[df["score_eligible_new"].astype(bool)] if "score_eligible_new" in df.columns else eligible
        n_cta = int(el["cta_sharpe"].notna().sum()) if len(el) else 0
        print(
            f"CTA 融合: weight={cfg['blend_weight']:.0%} sharpe_min={cfg['sharpe_min']} "
            f"| 有CTA {n_cta}/{len(el)}"
        )
        if "score_eligible_rank" in df.columns:
            print(f"可进Top10排序池: {int(df['score_eligible_rank'].sum())} 只")
        if "score_v2_factor" in eligible.columns:
            print(
                f"score_v2_factor 范围: [{eligible['score_v2_factor'].min():.4f}, {eligible['score_v2_factor'].max():.4f}]"
            )


    if "rank_today_v2" in eligible.columns and "trade_date" in df.columns:
        dt = eligible["trade_date"].iloc[0]
        g = eligible[eligible["trade_date"] == dt]
        ranks = g["rank_today_v2"].dropna().astype(int)
        if len(ranks):
            expected = set(range(1, len(ranks) + 1))
            if set(ranks) != expected:
                print(f"  警告 {dt}: rank_today_v2 非 1..N 连续唯一")

    pb = eligible["score_pullback_20"].dropna()
    if len(pb):
        n_unique = pb.nunique()
        mode = (V2_PULLBACK_SCORING_MODE or "discrete").strip().lower()
        if mode == "discrete":
            allowed = {0.0, 0.6, 1.0}
            bad = {round(float(x), 1) for x in pb.unique()} - allowed
            if bad:
                print(f"  警告 score_pullback_20 非预期档位: {bad}")
        elif n_unique < 5:
            print(f"  警告 score_pullback_20 连续分档过少 unique={n_unique}")

    ram = eligible["score_ram_60"].dropna()
    if len(ram) and (ram < 0).any():
        print(f"  警告 score_ram_60 存在负值 min={ram.min()}")
    print("--- 校验结束 ---\n")


def validate_score_v3(df: pd.DataFrame, *, label: str = "score_v3") -> None:
    if V3_SCORE_COL not in df.columns:
        print(f"[{label}] 无 {V3_SCORE_COL} 列，跳过校验")
        return

    print(f"\n--- v3 评分校验 ({label}) ---")
    eligible = df[df["score_eligible_new"].astype(bool)] if "score_eligible_new" in df.columns else df
    s = eligible[V3_SCORE_COL].dropna()
    if len(s):
        print(f"{V3_SCORE_COL} 范围: [{s.min():.4f}, {s.max():.4f}]")
    if "score_v3_base" in eligible.columns:
        sb = eligible["score_v3_base"].dropna()
        if len(sb):
            print(f"score_v3_base 范围: [{sb.min():.4f}, {sb.max():.4f}]")
    for col in ("score_v3_launch", "score_v3_reversal", "score_v3_rhythm", "score_v3_1d"):
        if col in eligible.columns:
            ssub = eligible[col].dropna()
            if len(ssub):
                print(f"{col} 范围: [{ssub.min():.4f}, {ssub.max():.4f}]")
    if V3_CTA_BLEND_ENABLED:
        cfg = get_cta_blend_config()
        if cfg["enabled"]:
            print(f"v3 CTA 融合: weight={cfg['blend_weight']:.0%} (与 v2 同口径)")
    if V3_RANK_COL in eligible.columns and "trade_date" in df.columns:
        dt = eligible["trade_date"].iloc[0]
        g = eligible[eligible["trade_date"] == dt]
        ranks = g[V3_RANK_COL].dropna().astype(int)
        if len(ranks):
            expected = set(range(1, len(ranks) + 1))
            if set(ranks) != expected:
                print(f"  警告 {dt}: {V3_RANK_COL} 非 1..N 连续唯一")
    print("--- v3 校验结束 ---\n")


def assert_v2_input_factors(df: pd.DataFrame) -> None:
    """确认因子表已包含 v2 所需原始字段。"""
    missing = [c for c in V2_REQUIRED_FACTORS if c not in df.columns]
    if missing:
        raise ValueError(
            "缺少 v2 因子列，请先运行 script_0a_calculate_factors.py: " + ", ".join(missing)
        )


def compare_topn_v1_v2(df_scored: pd.DataFrame, n: int = 10) -> dict:
    """信号层 v1/v2 TopN 重合（归档用，见 archive/v1/signal_v1_baseline.py）。"""
    top_v1 = top_n_eligible(df_scored, n, LEGACY_SCORE_COL, LEGACY_ELIGIBLE_COL)
    top_v2 = top_n_eligible(df_scored, n, PRIMARY_SCORE_COL, PRIMARY_ELIGIBLE_COL)
    codes_v1 = top_v1["ts_code"].tolist()
    codes_v2 = top_v2["ts_code"].tolist()
    s1, s2 = set(codes_v1), set(codes_v2)
    overlap = s1 & s2
    return {
        "n": n,
        "primary_score_col": PRIMARY_SCORE_COL,
        "v1_codes": codes_v1,
        "v2_codes": codes_v2,
        "overlap_codes": sorted(overlap),
        "overlap_count": len(overlap),
        "overlap_ratio": len(overlap) / n if n else 0.0,
        "v1_only": sorted(s1 - s2),
        "v2_only": sorted(s2 - s1),
    }


def format_compare_topn_summary(info: dict) -> str:
    lines = [
        f"主评分列: `{info['primary_score_col']}`",
        f"Top{info['n']} 重合: {info['overlap_count']}/{info['n']} ({info['overlap_ratio']:.0%})",
    ]
    if info.get("v1_only"):
        lines.append("仅 v1: " + ", ".join(info["v1_only"]))
    if info.get("v2_only"):
        lines.append("仅 v2: " + ", ".join(info["v2_only"]))
    return "\n".join(lines)



# ════════════════════════════════════════════════════════════
# score_v3 live 叠加已搬至 scoring_live.py（2026-09-13 结构拆分，数学未改）
# 此处 re-import 以保持 `from scoring import ...` 兼容
# ════════════════════════════════════════════════════════════
from scoring_live import (  # noqa: E402,F401
    _ema_macd,
    _macd_hist,
    _macd_trend_point,
    compute_macd_trend_scores,
    attach_macd_trend_blend,
    apply_live_primary_overlays,
)
