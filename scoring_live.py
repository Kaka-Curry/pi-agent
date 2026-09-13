# -*- coding: utf-8 -*-
"""score_v3 live 叠加：MACD 趋势 + 反弹加权 + 排名重算。

从 scoring.py 尾部整体搬出（2026-09-13 结构拆分，数学未改）。
依赖：numpy/pandas + scoring_config 的 PRIMARY_*_COL 常量 + rebound_priority_boost。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from scoring_config import (
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
)

# ════════════════════════════════════════════════════════════
# MACD_Trend 生产接入（from paper_ab_engine, 92% accuracy）
# ════════════════════════════════════════════════════════════

def _ema_macd(s: pd.Series, span: int) -> pd.Series:
    """EMA for MACD computation (min_periods=span for stability)."""
    return s.ewm(span=span, adjust=False, min_periods=span).mean()


def _macd_hist(close: pd.Series) -> pd.Series:
    """MACD histogram = (EMA12 - EMA26) - signal(EMA9 of MACD)."""
    ema_fast = _ema_macd(close, 12)
    ema_slow = _ema_macd(close, 26)
    macd = ema_fast - ema_slow
    sig = _ema_macd(macd, 9)
    return macd - sig


def _macd_trend_point(hist_val: float, hist_prev: float) -> float:
    """TV-style MACD柱趋势: 柱扩+>0→1.0; 柱缩+<0→0.0; else→0.5."""
    if hist_val > hist_prev and hist_val > 0:
        return 1.0
    if hist_val < hist_prev and hist_val < 0:
        return 0.0
    return 0.5


def compute_macd_trend_scores(prices: pd.DataFrame, as_of: pd.Timestamp) -> dict[str, float]:
    """Compute MACD_Trend point for each stock as of the given date.

    Parameters
    ----------
    prices : pd.DataFrame
        Full historical prices with columns [ts_code, trade_date, close].
    as_of : pd.Timestamp
        The scoring date (latest trade date).

    Returns
    -------
    dict[str, float]
        Mapping of ts_code -> MACD_Trend point (0.0/0.5/1.0).
        Only stocks with 35+ trading days of history are included.
    """
    hist = prices[prices["trade_date"] <= as_of]
    out: dict[str, float] = {}
    for code, grp in hist.groupby("ts_code"):
        g = grp.sort_values("trade_date")
        if len(g) < 35:
            continue
        h = _macd_hist(g["close"].astype(float))
        if len(h) < 2 or pd.isna(h.iloc[-1]) or pd.isna(h.iloc[-2]):
            continue
        out[str(code)] = _macd_trend_point(float(h.iloc[-1]), float(h.iloc[-2]))
    return out


def attach_macd_trend_blend(
    df: pd.DataFrame,
    macd_scores: dict[str, float],
    *,
    w_v3: float | None = None,
    w_macd: float | None = None,
    base_score_col: str | None = None,
) -> pd.DataFrame:
    """Blend MACD_Trend rank into v3 math score as post-processing.

    The blend is: score_v3_macd = w_v3 * base + w_macd * macd_trend_rank

    base 默认优先 ``score_v3_math``（若有），否则 PRIMARY（数学分尚未被覆盖时）。
    """
    out = df.copy()
    from scoring_config import V3_MACD_TREND_PRODUCTION_ENABLED
    if not V3_MACD_TREND_PRODUCTION_ENABLED:
        out["score_macd_trend"] = np.nan
        out["score_v3_macd"] = np.nan
        return out

    from scoring_config import V3_TV_MACD_W_V3, V3_TV_MACD_W_MACD
    w3 = w_v3 if w_v3 is not None else V3_TV_MACD_W_V3
    wm = w_macd if w_macd is not None else V3_TV_MACD_W_MACD

    if base_score_col and base_score_col in out.columns:
        base_col = base_score_col
    elif "score_v3_math" in out.columns:
        base_col = "score_v3_math"
    else:
        base_col = PRIMARY_SCORE_COL

    out["score_macd_trend"] = out["ts_code"].astype(str).map(macd_scores)
    elig = out[PRIMARY_ELIGIBLE_COL].astype(bool) & out["score_macd_trend"].notna()

    if not elig.any():
        out["score_v3_macd"] = pd.to_numeric(out[base_col], errors="coerce").where(elig, np.nan)
        return out

    macd_rank = out.loc[elig, "score_macd_trend"].rank(pct=True, method="average")
    out["score_v3_macd"] = np.nan
    out.loc[elig, "score_v3_macd"] = (
        w3 * pd.to_numeric(out.loc[elig, base_col], errors="coerce")
        + wm * macd_rank
    ).clip(0.0, 1.0)
    return out


def apply_live_primary_overlays(
    df: pd.DataFrame,
    prices: pd.DataFrame,
    as_of: pd.Timestamp | str,
    *,
    macd_scores: dict[str, float] | None = None,
    apply_macd: bool | None = None,
    apply_rebound: bool | None = None,
) -> pd.DataFrame:
    """
    score_v3.1 live 管线：数学 PRIMARY → MACD 混合 → 反弹加权 → 重算排名。

    列约定：
      score_v3_math / score_v3_raw_no_macd — 进入叠加前的数学分
      score_macd_trend / score_v3_macd      — MACD 点与混合分
      score_v3_pre_rebound                   — 反弹前（通常=macd 混合）
      score_v3 / rank_today_v3               — live PRIMARY（v3.1）
      score_v3_1                             — 与 live PRIMARY 同值的显式别名
    """
    from rebound_priority_boost import attach_rebound_priority_boost
    from scoring_config import (
        SCORE_PIPELINE_VERSION,
        V3_1_LIVE_OVERLAYS_ENABLED,
        V3_MACD_TREND_PRODUCTION_ENABLED,
        V3_REBOUND_PRIORITY_ENABLED,
    )

    out = df.copy()
    asof_ts = pd.Timestamp(as_of)
    out["score_pipeline_version"] = SCORE_PIPELINE_VERSION
    out["score_v3_math"] = pd.to_numeric(out[PRIMARY_SCORE_COL], errors="coerce")

    if not V3_1_LIVE_OVERLAYS_ENABLED:
        out["score_v3_1"] = out[PRIMARY_SCORE_COL]
        return out

    do_macd = V3_MACD_TREND_PRODUCTION_ENABLED if apply_macd is None else apply_macd
    do_rebound = V3_REBOUND_PRIORITY_ENABLED if apply_rebound is None else apply_rebound

    if do_macd:
        scores = macd_scores
        if scores is None:
            scores = compute_macd_trend_scores(prices, asof_ts)
        out = attach_macd_trend_blend(out, scores, base_score_col="score_v3_math")
        if "score_v3_macd" in out.columns and out["score_v3_macd"].notna().any():
            out["score_v3_raw_no_macd"] = out["score_v3_math"]
            out[PRIMARY_SCORE_COL] = out["score_v3_macd"].fillna(out["score_v3_math"])
            out[PRIMARY_RANK_COL] = out[PRIMARY_SCORE_COL].rank(
                ascending=False, method="average"
            )

    if do_rebound:
        out = attach_rebound_priority_boost(
            out, panel=prices, asof=asof_ts, apply_to_primary=True
        )

    out["score_v3_1"] = pd.to_numeric(out[PRIMARY_SCORE_COL], errors="coerce")
    return out
