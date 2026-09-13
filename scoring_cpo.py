# -*- coding: utf-8 -*-
"""CPO 板块 / 双轨 / 突破 专用横截面。"""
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
from scoring_panel import *  # noqa: F401,F403
from scoring_v1 import *  # noqa: F401,F403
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
