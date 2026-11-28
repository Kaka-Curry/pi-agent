# -*- coding: utf-8 -*-
"""
fund_v3 生产链路：时点财务附着、短线过滤选股、仓位约束。

短线：score_v2 Top50 → 剔除 v3 底部 15% → 按技术取 Top10（可选 v3 tiebreak）
中期选股逻辑见 signal_midterm_fund_v3.py
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from fundamental_scoring_v3 import FUND_V3_TOTAL_MAX
from scoring_config import (
    FUND_V3_FILTER_BOTTOM_PCT,
    FUND_V3_HALF_WEIGHT,
    FUND_V3_LOW_PCTILE_FOR_HALF,
    FUND_V3_PREPOOL_N,
    FUND_V3_SHORT_TOP_N,
    FUND_V3_SOFT_TIEBREAK,
    FUND_V3_TIE_SCORE_EPS,
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_SCORE_COL,
)

ROOT = Path(__file__).resolve().parent
FUND_CACHE = ROOT / "output" / "fundamental_history_panel.csv"


@dataclass(frozen=True)
class ShortTermFundV3Config:
    prepool_n: int = FUND_V3_PREPOOL_N
    filter_bottom_pct: float = FUND_V3_FILTER_BOTTOM_PCT
    top_n: int = FUND_V3_SHORT_TOP_N
    tie_score_eps: float = FUND_V3_TIE_SCORE_EPS
    low_fund_pctile: float = FUND_V3_LOW_PCTILE_FOR_HALF
    low_fund_weight: float = FUND_V3_HALF_WEIGHT
    soft_tiebreak: bool = FUND_V3_SOFT_TIEBREAK


def ensure_fundamental_history(*, force: bool = False) -> pd.DataFrame:
    """加载或刷新 output/fundamental_history_panel.csv。"""
    from analyze_fund_v3_fusion_winrate import enrich_fundamental_features, fetch_fundamental_history

    if FUND_CACHE.exists() and not force:
        from analyze_fund_v3_fusion_winrate import _normalize_fund_history

        return enrich_fundamental_features(_normalize_fund_history(pd.read_csv(FUND_CACHE, encoding="utf-8-sig")))
    return enrich_fundamental_features(fetch_fundamental_history(force=force))


def attach_fund_v3_snapshot(
    df_snap: pd.DataFrame,
    trade_date: pd.Timestamp,
    *,
    hist: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """为最新截面附着 fundamental_score_v3 / fund_v3（0–125）。"""
    from analyze_fund_v3_fusion_winrate import (
        bottleneck_bonus_map,
        build_pit_fundamental_panel,
        score_fundamentals_cross_section,
    )

    out = df_snap.copy()
    if hist is None:
        hist = ensure_fundamental_history()
    pit = build_pit_fundamental_panel(hist, [pd.Timestamp(trade_date)])
    if pit.empty:
        out["fundamental_score_v3"] = np.nan
        out["fund_v3"] = np.nan
        return out

    scored = score_fundamentals_cross_section(pit, bottleneck_bonus_map())
    merge_cols = [
        "ts_code",
        "fundamental_score_v3",
        "fundamental_score_v3_base",
        "bottleneck_bonus",
    ]
    out = out.merge(scored[merge_cols], on="ts_code", how="left")
    out["fund_v3"] = pd.to_numeric(out["fundamental_score_v3"], errors="coerce")
    return out


def _sort_tech_with_tiebreak(pool: pd.DataFrame, cfg: ShortTermFundV3Config) -> pd.DataFrame:
    if cfg.soft_tiebreak and "fundamental_score_v3" in pool.columns:
        return pool.sort_values(
            [PRIMARY_SCORE_COL, "fundamental_score_v3"],
            ascending=[False, False],
        )
    return pool.sort_values(PRIMARY_SCORE_COL, ascending=False)


def select_short_term_topn(
    df_scored: pd.DataFrame,
    cfg: ShortTermFundV3Config | None = None,
) -> pd.DataFrame:
    """
    短线执行列表：技术 Top prepool → 剔除 v3 底部 x% → 技术 TopN + 仓位约束。

    返回列含 position_cap（full/half）、position_weight、position_weight_norm。
    """
    from trade_filters import SHORT_TRADE_ELIGIBLE_COL, apply_short_trade_pool

    cfg = cfg or ShortTermFundV3Config()
    elig = apply_short_trade_pool(df_scored, PRIMARY_ELIGIBLE_COL).copy()
    elig = elig.dropna(subset=[PRIMARY_SCORE_COL])
    if elig.empty:
        return elig

    if "fundamental_score_v3" in elig.columns:
        elig["fund_v3_pctile"] = elig["fundamental_score_v3"].rank(pct=True, method="average")
    else:
        elig["fund_v3_pctile"] = np.nan

    pool = elig.nlargest(min(cfg.prepool_n, len(elig)), PRIMARY_SCORE_COL)
    if pool.empty:
        return pool

    if "fundamental_score_v3" in pool.columns and pool["fundamental_score_v3"].notna().any():
        n = len(pool)
        k = int(np.floor(cfg.filter_bottom_pct * n))
        if k > 0 and n > k + cfg.top_n - 1:
            pool = (
                pool.sort_values("fundamental_score_v3", ascending=True)
                .iloc[k:]
                .copy()
            )

    filtered = _sort_tech_with_tiebreak(pool, cfg)
    top = filtered.head(cfg.top_n).copy()

    if "fund_v3_pctile" not in top.columns or top["fund_v3_pctile"].isna().all():
        top["position_cap"] = "full"
        top["position_weight"] = 1.0
    else:
        top = top.merge(
            elig[["ts_code", "fund_v3_pctile"]],
            on="ts_code",
            how="left",
            suffixes=("", "_elig"),
        )
        if "fund_v3_pctile_elig" in top.columns:
            top["fund_v3_pctile"] = top["fund_v3_pctile_elig"].fillna(top["fund_v3_pctile"])
            top = top.drop(columns=["fund_v3_pctile_elig"])
        top["position_cap"] = np.where(
            top["fund_v3_pctile"] <= cfg.low_fund_pctile,
            "half",
            "full",
        )
        top["position_weight"] = np.where(
            top["position_cap"] == "half",
            cfg.low_fund_weight,
            1.0,
        )
    wsum = float(top["position_weight"].sum())
    top["position_weight_norm"] = top["position_weight"] / wsum if wsum > 0 else 1.0 / max(len(top), 1)
    top["selection_mode"] = "tech_v3_filter"
    return top


def fund_v3_norm(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce") / FUND_V3_TOTAL_MAX
