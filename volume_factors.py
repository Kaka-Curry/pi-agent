# -*- coding: utf-8 -*-
"""日频量能节奏因子：缩量回调 + 止跌 + 放量突破（5 日窗口）。"""

from __future__ import annotations

import numpy as np
import pandas as pd

RHYTHM_W_PULLBACK = 0.28
RHYTHM_W_STABILIZE = 0.12
RHYTHM_W_PRIOR_UP = 0.10
RHYTHM_W_BREAKOUT_STRONG = 0.38
RHYTHM_W_BREAKOUT_MID = 0.22
RHYTHM_W_BREAKOUT_LIGHT = 0.10
RHYTHM_PENALTY_DUMP = 0.15

PULLBACK_RET_MAX = -0.025
PULLBACK_VOL_MAX = 0.75
STABILIZE_RET_MIN = -0.005
STABILIZE_VOL_MAX = 0.85
PRIOR_UP_CUM4_MIN = 0.02
BREAKOUT_STRONG_RET = 0.05
BREAKOUT_STRONG_VOL = 0.90
BREAKOUT_MID_RET = 0.02
BREAKOUT_MID_VOL = 0.80
BREAKOUT_LIGHT_RET = 0.01
BREAKOUT_LIGHT_VOL = 0.70
DUMP_RET_MAX = -0.03
DUMP_VOL_MIN = 1.05


def _rhythm_from_window(ret: np.ndarray, vol_ratio: np.ndarray) -> float:
    if len(ret) != 5 or len(vol_ratio) != 5:
        return float("nan")
    if np.any(np.isnan(ret)) or np.any(np.isnan(vol_ratio)):
        return float("nan")

    s = 0.0
    for j in range(3):
        if ret[j] < PULLBACK_RET_MAX and vol_ratio[j] < PULLBACK_VOL_MAX:
            s += RHYTHM_W_PULLBACK
            break

    if ret[-2] > STABILIZE_RET_MIN and vol_ratio[-2] < STABILIZE_VOL_MAX:
        s += RHYTHM_W_STABILIZE

    cum4 = float(np.prod(1.0 + ret[:-1]) - 1.0)
    if cum4 > PRIOR_UP_CUM4_MIN:
        s += RHYTHM_W_PRIOR_UP

    if ret[-1] > BREAKOUT_STRONG_RET and vol_ratio[-1] >= BREAKOUT_STRONG_VOL:
        s += RHYTHM_W_BREAKOUT_STRONG
    elif ret[-1] > BREAKOUT_MID_RET and vol_ratio[-1] >= BREAKOUT_MID_VOL:
        s += RHYTHM_W_BREAKOUT_MID
    elif ret[-1] > BREAKOUT_LIGHT_RET and vol_ratio[-1] >= BREAKOUT_LIGHT_VOL:
        s += RHYTHM_W_BREAKOUT_LIGHT

    if ret[-1] < DUMP_RET_MAX and vol_ratio[-1] > DUMP_VOL_MIN:
        s -= RHYTHM_PENALTY_DUMP

    return float(np.clip(s, 0.0, 1.0))


def compute_volume_rhythm_panel(df: pd.DataFrame) -> pd.DataFrame:
    """按 ts_code 写入 vol_day_ratio、volume_rhythm_score。"""
    out = df.sort_values(["ts_code", "trade_date"]).copy()
    if "vol" not in out.columns:
        out["vol_day_ratio"] = np.nan
        out["volume_rhythm_score"] = np.nan
        return out

    if "vol_ma20" not in out.columns:
        out["vol_ma20"] = out.groupby("ts_code")["vol"].transform(
            lambda s: s.rolling(20, min_periods=10).mean()
        )
    out["vol_day_ratio"] = out["vol"] / (pd.to_numeric(out["vol_ma20"], errors="coerce") + 1e-8)

    if "ret_1d" not in out.columns:
        out["ret_1d"] = out.groupby("ts_code")["close"].pct_change(1)

    rhythm_vals: list[float] = []
    for _, grp in out.groupby("ts_code", sort=False):
        g = grp.sort_values("trade_date")
        rets = pd.to_numeric(g["ret_1d"], errors="coerce").to_numpy(dtype=float)
        vols = pd.to_numeric(g["vol_day_ratio"], errors="coerce").to_numpy(dtype=float)
        for i in range(len(g)):
            if i < 4:
                rhythm_vals.append(float("nan"))
            else:
                rhythm_vals.append(
                    _rhythm_from_window(rets[i - 4 : i + 1], vols[i - 4 : i + 1])
                )
    out["volume_rhythm_score"] = rhythm_vals
    return out


def attach_volume_rhythm_snapshot(base_df: pd.DataFrame, snap_df: pd.DataFrame) -> pd.DataFrame:
    """用 base_df 历史为 snap_df 附加 vol_day_ratio / volume_rhythm_score（若缺列）。"""
    need = [c for c in ("vol_day_ratio", "volume_rhythm_score") if c not in snap_df.columns]
    if not need or base_df.empty or snap_df.empty:
        return snap_df

    enriched = compute_volume_rhythm_panel(base_df)
    cols = ["ts_code", "trade_date", "vol_day_ratio", "volume_rhythm_score"]
    merge = enriched[cols].drop_duplicates(subset=["ts_code", "trade_date"], keep="last")
    out = snap_df.merge(merge, on=["ts_code", "trade_date"], how="left", suffixes=("", "_rh"))
    for c in need:
        rh = f"{c}_rh"
        if rh in out.columns:
            out[c] = out[c].fillna(out[rh])
            out.drop(columns=[rh], inplace=True)
    return out
