# -*- coding: utf-8 -*-
"""v2 权重 / 市场姿态 / 实验模式 / CTA 融合。"""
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
        "gate_mode": str(CTA_GATE_MODE or "enforce").strip().lower(),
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
            if cta.get("gate_mode"):
                cfg["gate_mode"] = str(cta["gate_mode"]).strip().lower()
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as _e:
            _warn_weight_fallback("cta 融合参数段", _e)
    if cfg["gate_mode"] not in ("enforce", "shadow", "off"):
        _warn_weight_fallback(
            "cta.gate_mode 取值", ValueError(f"未知模式 {cfg['gate_mode']!r}，回落 enforce")
        )
        cfg["gate_mode"] = "enforce"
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
    out["cta_shadow_pass"] = pd.NA
    out["score_v2_factor"] = pd.NA
    out["cta_sharpe"] = pd.NA
    out["cta_best_strategy"] = pd.NA
    out["score_cta_norm"] = pd.NA

    if not cfg["enabled"] or not eligible.any():
        # CTA 融合关闭时闸门不生效（沿用原行为：eligible 全部可参与排名）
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

    mode = cfg.get("gate_mode", "enforce")
    if mode == "enforce":
        sub["score_eligible_rank"] = _coerce_bool_column(rank_ok)
        sub["cta_shadow_pass"] = pd.NA
    else:
        # shadow / off（2026-09-13 Kaka 拍板）：CTA **不参与准入**。
        # 判定真值算出后写入 `cta_shadow_pass` 供日报观察。
        #
        # ⚠️ 关键实现选择：这里**不能**把 `score_eligible_rank` 置 False。
        # 该列被多处脚本**硬读**（tv_hot_lens / fibonacci_lens / strategy_c_guidance /
        # backtest_monday_top_weekly / paper_ab_engine / candidate_score_table /
        # monday_b_fill / ml_daily_score ...），置 False 会让它们**静默拿到空集**
        # —— 不报错、只是没有标的，正是本项目最忌讳的静默失效形态。
        # 因此让它反映「**实际生效的准入**」：闸门停用时 = eligible 全部通过；
        # CTA 自己的判定与真实通过数另存 `cta_shadow_pass`。
        sub["cta_shadow_pass"] = _coerce_bool_column(rank_ok)
        sub["score_eligible_rank"] = True

    merge_cols = [
        "score_v2_factor",
        "cta_sharpe",
        "cta_best_strategy",
        "score_cta_norm",
        "cta_shadow_pass",
        "score_v2",
        "rank_today_v2",
        "score_eligible_rank",
    ]
    for col in merge_cols:
        out.loc[sub_idx, col] = sub[col].values

    return out
