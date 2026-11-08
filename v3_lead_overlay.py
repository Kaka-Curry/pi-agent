# -*- coding: utf-8 -*-
"""v3.6 缩量回踩 / 洗盘 / 涨停后；升势放量与主升浪前只打标不加分。外层权在 scoring_config。"""
from __future__ import annotations

import numpy as np
import pandas as pd

from scoring_config import (
    V3_RANK_COL,
    V3_SCORE_COL,
    V3_ACCEL_DD_MAX,
    V3_ACCEL_RET1_MIN,
    V3_ACCEL_RET20_MIN,
    V3_ACCEL_VOLR_MIN,
    V3_PREWAVE_BIAS_MAX,
    V3_PREWAVE_BIAS_MIN,
    V3_PREWAVE_DD10_MAX,
    V3_PREWAVE_DD10_MIN,
    V3_PREWAVE_DD60_MIN,
    V3_PREWAVE_RET1_MAX,
    V3_PREWAVE_RET1_MIN,
    V3_PREWAVE_RET20_MAX,
    V3_PREWAVE_RET20_MIN,
    V3_PREWAVE_VOLR_MAX,
    V3_PREWAVE_LG3_MIN,
    V3_PREWAVE_HARD_CONSEC,
    V3_LEAD_BIAS_MAX,
    V3_LEAD_BIAS_MIN,
    V3_LEAD_CHASE_PENALTY,
    V3_LEAD_DD_MAX,
    V3_LEAD_DD_MIN,
    V3_LEAD_OVERLAY_ENABLED,
    V3_LEAD_RET1_MAX,
    V3_LEAD_RET1_MIN,
    V3_LEAD_RET20_MIN,
    V3_LEAD_SETUP_BONUS,
    V3_LEAD_TODAY_LU_PENALTY,
    V3_LEAD_VOLR_MAX,
    V3_LEAD_WASHOUT_BONUS,
    V3_WASHOUT_RET1_MIN,
    V3_WASHOUT_RET20_MAX,
    V3_WASHOUT_RET5_MAX,
    V3_WASHOUT_REVERSAL_MIN,
)


def limit_threshold(ts_code: str) -> float:
    code = str(ts_code)
    if code.startswith(("300", "301", "688")):
        return 0.195
    return 0.095


def is_limit_up_ret(ts_code: str, ret: float | None) -> bool:
    if ret is None or pd.isna(ret):
        return False
    return float(ret) >= limit_threshold(ts_code)


def _prep_prices(prices: pd.DataFrame, as_of) -> pd.DataFrame:
    out = prices.copy()
    out["ts_code"] = out["ts_code"].astype(str)
    out["trade_date"] = pd.to_datetime(out["trade_date"])
    asof = pd.Timestamp(as_of).normalize()
    out = out.loc[out["trade_date"] <= asof].sort_values(["ts_code", "trade_date"])
    if "ret_1d" not in out.columns:
        out["ret_1d"] = out.groupby("ts_code")["close"].pct_change(1)
    out["high10"] = out.groupby("ts_code")["close"].transform(
        lambda s: s.rolling(10, min_periods=5).max()
    )
    hi = "high" if "high" in out.columns else "close"
    out["high60"] = out.groupby("ts_code")[hi].transform(
        lambda s: s.rolling(60, min_periods=30).max()
    )
    if "vol" in out.columns:
        vol20 = out.groupby("ts_code")["vol"].transform(
            lambda s: s.rolling(20, min_periods=10).mean()
        )
        out["volr"] = pd.to_numeric(out["vol"], errors="coerce") / (vol20 + 1e-8)
    else:
        out["volr"] = pd.NA
    out["yest_ret"] = out.groupby("ts_code")["ret_1d"].shift(1)
    if "ret_20d" not in out.columns:
        out["ret_20d"] = out.groupby("ts_code")["close"].pct_change(20)
    if "buy_lg_amount" in out.columns and "sell_lg_amount" in out.columns:
        lg = pd.to_numeric(out["buy_lg_amount"], errors="coerce") - pd.to_numeric(
            out["sell_lg_amount"], errors="coerce"
        )
        out["lg_net"] = lg
        out["lg3"] = out.groupby("ts_code")["lg_net"].transform(
            lambda s: s.rolling(3, min_periods=3).sum()
        )
        out["lg_consec"] = out.groupby("ts_code")["lg_net"].transform(_lg_streak)
    else:
        out["lg3"] = pd.NA
        out["lg_consec"] = pd.NA
    return out


def _lg_streak(s: pd.Series) -> pd.Series:
    pos = (pd.to_numeric(s, errors="coerce") > 0).to_numpy()
    out = np.zeros(len(s), dtype=int)
    n = 0
    for i, ok in enumerate(pos):
        n = n + 1 if ok else 0
        out[i] = n
    return pd.Series(out, index=s.index)


def compute_stage_flag_frame(merged: pd.DataFrame) -> pd.DataFrame:
    """Row-aligned stage flags. Does not touch v3.7 legacy score_v3 unless apply_to_score=True."""
    r1 = pd.to_numeric(merged.get("ret_1d"), errors="coerce")
    bias = pd.to_numeric(merged.get("bias_ma20"), errors="coerce")
    r20 = pd.to_numeric(merged.get("ret_20d"), errors="coerce")
    close = pd.to_numeric(merged.get("close"), errors="coerce")
    high10 = pd.to_numeric(merged.get("high10"), errors="coerce")
    high60 = pd.to_numeric(merged.get("high60"), errors="coerce")
    volr = pd.to_numeric(merged.get("volr"), errors="coerce")
    yest = pd.to_numeric(merged.get("yest_ret"), errors="coerce")
    dd = 1.0 - close / high10
    today_lu = pd.Series(
        [is_limit_up_ret(c, r) for c, r in zip(merged["ts_code"], r1)],
        index=merged.index,
    )
    yest_lu = pd.Series(
        [is_limit_up_ret(c, r) for c, r in zip(merged["ts_code"], yest)],
        index=merged.index,
    )
    lead = (
        (~today_lu)
        & r1.between(V3_LEAD_RET1_MIN, V3_LEAD_RET1_MAX)
        & dd.between(V3_LEAD_DD_MIN, V3_LEAD_DD_MAX)
        & bias.between(V3_LEAD_BIAS_MIN, V3_LEAD_BIAS_MAX)
        & (r20 > V3_LEAD_RET20_MIN)
        & (volr < V3_LEAD_VOLR_MAX)
    )
    chase = yest_lu & (r1 >= 0) & (~today_lu)
    accel = (
        (~today_lu)
        & (~chase)
        & (r20 > V3_ACCEL_RET20_MIN)
        & (volr >= V3_ACCEL_VOLR_MIN)
        & (dd <= V3_ACCEL_DD_MAX)
        & (r1 > V3_ACCEL_RET1_MIN)
    )
    r5 = (
        pd.to_numeric(merged["ret_5d"], errors="coerce")
        if "ret_5d" in merged.columns
        else pd.Series(pd.NA, index=merged.index, dtype="Float64")
    )
    rev = (
        pd.to_numeric(merged["score_v3_reversal"], errors="coerce")
        if "score_v3_reversal" in merged.columns
        else pd.Series(pd.NA, index=merged.index, dtype="Float64")
    )
    washed = (r20 <= V3_WASHOUT_RET20_MAX) | (r5 <= V3_WASHOUT_RET5_MAX)
    rev_ok = washed | rev.isna() | (rev >= V3_WASHOUT_REVERSAL_MIN)
    washout = (
        (~today_lu)
        & (~chase)
        & washed
        & rev_ok
        & r1.between(V3_WASHOUT_RET1_MIN, 0.02)
    )
    dd60 = 1.0 - close / high60
    lg3 = pd.to_numeric(merged.get("lg3"), errors="coerce")
    not_mid = (~chase) & (~lead.fillna(False)) & (~accel.fillna(False))
    quiet = (
        (~today_lu)
        & not_mid
        & r1.between(V3_PREWAVE_RET1_MIN, V3_PREWAVE_RET1_MAX)
        & r20.between(V3_PREWAVE_RET20_MIN, V3_PREWAVE_RET20_MAX, inclusive="left")
        & (dd60 >= V3_PREWAVE_DD60_MIN)
        & (volr < V3_PREWAVE_VOLR_MAX)
        & dd.between(V3_PREWAVE_DD10_MIN, V3_PREWAVE_DD10_MAX)
        & bias.between(V3_PREWAVE_BIAS_MIN, V3_PREWAVE_BIAS_MAX)
    )
    prewave = (
        (~today_lu)
        & not_mid
        & r20.between(V3_PREWAVE_RET20_MIN, V3_PREWAVE_RET20_MAX, inclusive="left")
        & (dd60 >= V3_PREWAVE_DD60_MIN)
        & (lg3 > V3_PREWAVE_LG3_MIN)
    )
    consec = pd.to_numeric(merged.get("lg_consec"), errors="coerce")
    hard = prewave & (consec >= V3_PREWAVE_HARD_CONSEC)
    return pd.DataFrame(
        {
            "v3_limit_up_today": today_lu.fillna(False).to_numpy(),
            "v3_limit_up_yest": yest_lu.fillna(False).to_numpy(),
            "v3_lead_setup": lead.fillna(False).to_numpy(),
            "v3_lead_chase": chase.fillna(False).to_numpy(),
            "v3_washout_setup": washout.fillna(False).to_numpy(),
            "v3_accel_setup": accel.fillna(False).to_numpy(),
            "v3_prewave_setup": prewave.fillna(False).to_numpy(),
            "v3_prewave_quiet": quiet.fillna(False).to_numpy(),
            "v3_prewave_hard": hard.fillna(False).to_numpy(),
            "lg3": lg3.to_numpy(),
            "lg_consec": consec.to_numpy(),
        },
        index=merged.index,
    )


def tag_lead_flags(df: pd.DataFrame, prices: pd.DataFrame, as_of) -> pd.DataFrame:
    out = df.copy()
    out["ts_code"] = out["ts_code"].astype(str)
    panel = _prep_prices(prices, as_of)
    asof = pd.Timestamp(as_of).normalize()
    snap = panel.loc[
        panel["trade_date"] == asof,
        ["ts_code", "high10", "high60", "volr", "yest_ret", "ret_20d", "close", "lg3", "lg_consec"],
    ]
    for col in ("close", "ret_20d"):
        if col in out.columns:
            snap = snap.drop(columns=[col], errors="ignore")
    # merge 会换成 0..n-1；旗和 adj 必须按行位置写回，不能按原 index 对齐
    merged = out.reset_index(drop=True).merge(snap, on="ts_code", how="left")
    flags = compute_stage_flag_frame(merged)
    today_lu = flags["v3_limit_up_today"].astype(bool)
    chase = flags["v3_lead_chase"].astype(bool)
    lead = flags["v3_lead_setup"].astype(bool)
    washout = flags["v3_washout_setup"].astype(bool)
    adj = pd.Series(0.0, index=merged.index)
    adj = adj.where(~today_lu, -float(V3_LEAD_TODAY_LU_PENALTY))
    adj = adj.mask(chase, -float(V3_LEAD_CHASE_PENALTY))
    if "rebound_priority_boost" in out.columns:
        rb = pd.to_numeric(merged["rebound_priority_boost"], errors="coerce").fillna(0.0)
        adj = adj.mask(chase | today_lu, adj - rb.clip(lower=0.0))
    adj = adj.mask(lead, adj + float(V3_LEAD_SETUP_BONUS))
    adj = adj.mask(washout, adj + float(V3_LEAD_WASHOUT_BONUS))
    for col in flags.columns:
        out[col] = flags[col].to_numpy()
    out["v3_lead_adj"] = adj.clip(-0.20, 0.20).to_numpy().astype(float)
    return out


def apply_lead_overlay(
    df: pd.DataFrame,
    prices: pd.DataFrame,
    as_of,
    *,
    rerank: bool = True,
    apply_to_score: bool = True,
) -> pd.DataFrame:
    if not V3_LEAD_OVERLAY_ENABLED:
        out = df.copy()
        out["v3_lead_adj"] = 0.0
        out["v3_lead_setup"] = False
        out["v3_lead_chase"] = False
        out["v3_washout_setup"] = False
        out["v3_accel_setup"] = False
        out["v3_prewave_setup"] = False
        out["v3_prewave_quiet"] = False
        out["v3_prewave_hard"] = False
        return out
    out = tag_lead_flags(df, prices, as_of)
    if not apply_to_score:
        return out
    if V3_SCORE_COL in out.columns:
        base = pd.to_numeric(out[V3_SCORE_COL], errors="coerce")
        out["score_v3_pre_lead"] = base
        out[V3_SCORE_COL] = (base + out["v3_lead_adj"]).clip(0.0, 1.0)
        if rerank:
            out[V3_RANK_COL] = out[V3_SCORE_COL].rank(
                ascending=False, method="first"
            )
    return out
