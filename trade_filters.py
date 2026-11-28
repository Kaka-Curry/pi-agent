# -*- coding: utf-8 -*-
"""短线可交易性过滤：跌停、一字涨停等。"""

from __future__ import annotations

import numpy as np
import pandas as pd

from scoring_config import (
    LIMIT_DOWN_THRESHOLD_GROWTH,
    LIMIT_DOWN_THRESHOLD_MAIN,
    LIMIT_UP_THRESHOLD_GROWTH,
    LIMIT_UP_THRESHOLD_MAIN,
    SHORT_BLOCK_ONE_WORD_LIMIT_UP,
    SHORT_TRADE_FILTER_ENABLED,
)

SHORT_TRADE_ELIGIBLE_COL = "short_trade_eligible"
TRADE_BLOCK_REASON_COL = "trade_block_reason"


def _board_limits(ts_code: str) -> tuple[float, float]:
    num = str(ts_code).split(".")[0]
    if num.startswith(("688", "300", "301")):
        return LIMIT_DOWN_THRESHOLD_GROWTH, LIMIT_UP_THRESHOLD_GROWTH
    return LIMIT_DOWN_THRESHOLD_MAIN, LIMIT_UP_THRESHOLD_MAIN


def _limit_down_mask(df: pd.DataFrame) -> pd.Series:
    ret = pd.to_numeric(df.get("ret_1d"), errors="coerce")
    limits = df["ts_code"].map(lambda c: _board_limits(c)[0])
    return ret <= limits


def _safe_replace0(x):
    """Replace 0 with nan, works for both Series and scalar."""
    if isinstance(x, (int, float, np.floating)):
        return np.nan if x == 0 else x
    return x.replace(0, np.nan)


def _one_word_limit_up_mask(df: pd.DataFrame) -> pd.Series:
    if not SHORT_BLOCK_ONE_WORD_LIMIT_UP:
        return pd.Series(False, index=df.index)
    ret = pd.to_numeric(df.get("ret_1d"), errors="coerce")
    open_ = pd.to_numeric(df.get("open"), errors="coerce")
    prev = pd.to_numeric(df.get("prev_close"), errors="coerce")
    high = pd.to_numeric(df.get("high"), errors="coerce")
    close = pd.to_numeric(df.get("close"), errors="coerce")
    up_thr = df["ts_code"].map(lambda c: _board_limits(c)[1])
    open_gap = (open_ - prev) / _safe_replace0(prev)
    near_limit_open = open_gap >= (up_thr - 0.005)
    locked_high = (high - close).abs() / _safe_replace0(close) < 0.002
    return (ret >= up_thr) & near_limit_open & locked_high


def attach_prev_close_and_ret1d(df: pd.DataFrame, history: pd.DataFrame | None = None) -> pd.DataFrame:
    out = df.copy()
    if "ret_1d" in out.columns and out["ret_1d"].notna().any():
        if "prev_close" not in out.columns and history is not None:
            return _merge_prev_close(out, history)
        return out
    if history is None:
        return out
    return _merge_prev_close(out, history)


def _merge_prev_close(snap: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    out = snap.copy()
    work = history.sort_values(["ts_code", "trade_date"])
    latest_date = out["trade_date"].max()
    prev = work[work["trade_date"] < latest_date].groupby("ts_code", as_index=False).last()
    if prev.empty:
        return out
    prev = prev[["ts_code", "close"]].rename(columns={"close": "prev_close"})
    out = out.merge(prev, on="ts_code", how="left")
    if "ret_1d" not in out.columns or out["ret_1d"].isna().all():
        out["ret_1d"] = out["close"] / out["prev_close"].replace(0, np.nan) - 1.0
    return out


def mark_short_trade_eligibility(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if not SHORT_TRADE_FILTER_ENABLED:
        out[SHORT_TRADE_ELIGIBLE_COL] = True
        out[TRADE_BLOCK_REASON_COL] = ""
        return out

    limit_down = _limit_down_mask(out)
    one_word_up = _one_word_limit_up_mask(out)
    eligible = ~(limit_down | one_word_up)
    out[SHORT_TRADE_ELIGIBLE_COL] = eligible

    reasons = np.where(limit_down, "limit_down", "")
    reasons = np.where(one_word_up & ~limit_down, "one_word_limit_up", reasons)
    out[TRADE_BLOCK_REASON_COL] = reasons
    return out


def apply_short_trade_pool(df: pd.DataFrame, eligible_col: str) -> pd.DataFrame:
    if not SHORT_TRADE_FILTER_ENABLED or SHORT_TRADE_ELIGIBLE_COL not in df.columns:
        return df[df[eligible_col].astype(bool)]
    return df[df[eligible_col].astype(bool) & df[SHORT_TRADE_ELIGIBLE_COL].astype(bool)]
