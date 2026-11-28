# -*- coding: utf-8 -*-
"""V3 风控护栏：惯性封顶 + 暴跌冷却（score_v3 后处理层）。"""

from __future__ import annotations

import pandas as pd

from scoring_config import (
    V3_CRASH_RET1D_THRESHOLD,
    V3_CROWDING_CAP_VALUE,
    V3_CROWDING_REQUIRE_HIGH_POSITION,
    V3_CROWDING_SCORE_THRESHOLD,
    V3_USE_CROWDING_CAP,
    V3_USE_RISK_CONTROLS,
)

INERTIA_RET_N = 10
INERTIA_CUM_RET_MIN = 0.25
INERTIA_MAX_DRAWDOWN_MAX = 0.06
INERTIA_SCORE_CAP = 0.75
CRASH_RET1D_THRESHOLD = -0.07
CRASH_RET3D_THRESHOLD = -0.12
CRASH_COOLDOWN_DAYS = 2
CRASH_SCORE_CAP = 0.30


def attach_risk_flags(panel: pd.DataFrame) -> pd.DataFrame:
    need = {"ts_code", "trade_date", "close"}
    if not need.issubset(panel.columns):
        return panel.copy()
    out = panel.sort_values(["ts_code", "trade_date"]).copy()
    parts = []
    for _, g in out.groupby("ts_code", sort=False):
        g = g.sort_values("trade_date").copy()
        g["ret_n"] = g["close"].pct_change(INERTIA_RET_N)
        roll_max = g["close"].rolling(INERTIA_RET_N, min_periods=INERTIA_RET_N).max()
        g["max_dd_n"] = g["close"] / roll_max - 1.0
        g["inertia_overheat"] = (
            g["ret_n"].notna()
            & (g["ret_n"] >= INERTIA_CUM_RET_MIN)
            & g["max_dd_n"].notna()
            & (g["max_dd_n"] > -INERTIA_MAX_DRAWDOWN_MAX)
        )
        r1 = pd.to_numeric(g.get("ret_1d"), errors="coerce")
        r3 = g["close"].pct_change(3)
        crash_hit = (r1 <= CRASH_RET1D_THRESHOLD) | (r3 <= CRASH_RET3D_THRESHOLD)
        cooldown = crash_hit.fillna(False).copy()
        for i in range(len(g)):
            if bool(crash_hit.iloc[i]):
                for j in range(CRASH_COOLDOWN_DAYS + 1):
                    if i + j < len(g):
                        cooldown.iloc[i + j] = True
        g["crash_cooldown"] = cooldown
        parts.append(g)
    return pd.concat(parts, ignore_index=True)



def _high_position_pct(sub: pd.DataFrame) -> pd.Series:
    """价格高位 proxy：优先 ret_60d 横截面分位。"""
    if "ret_60d" in sub.columns:
        s = pd.to_numeric(sub["ret_60d"], errors="coerce")
        return s.rank(pct=True, method="average")
    if "bias_ma60" in sub.columns:
        s = pd.to_numeric(sub["bias_ma60"], errors="coerce")
        return s.rank(pct=True, method="average")
    return pd.Series(np.nan, index=sub.index, dtype=float)


def apply_crowding_cap(
    score: pd.Series,
    sub: pd.DataFrame,
    *,
    audit: bool = False,
    simulate: bool = False,
) -> pd.Series | tuple[pd.Series, pd.DataFrame]:
    """拥挤度 cap：默认关闭（V3_USE_CROWDING_CAP=False）。"""
    out = pd.to_numeric(score, errors="coerce").astype(float).copy()
    if not V3_USE_CROWDING_CAP and not simulate:
        if audit:
            audit_df = pd.DataFrame(
                {
                    "crowding_cap_applied": False,
                    "score_before_crowding_cap": out,
                    "score_after_crowding_cap": out,
                },
                index=sub.index,
            )
            return out, audit_df
        return out

    crowd = pd.to_numeric(sub.get("crowding_score"), errors="coerce")
    before = out.copy()
    applied = crowd >= float(V3_CROWDING_SCORE_THRESHOLD)
    if V3_CROWDING_REQUIRE_HIGH_POSITION:
        hi = _high_position_pct(sub) >= 0.70
        applied = applied & hi.fillna(False)
    if applied.any():
        out.loc[applied] = out.loc[applied].clip(upper=float(V3_CROWDING_CAP_VALUE))

    if audit:
        audit_df = pd.DataFrame(
            {
                "crowding_cap_applied": applied.fillna(False).astype(bool),
                "score_before_crowding_cap": before,
                "score_after_crowding_cap": out,
            },
            index=sub.index,
        )
        return out.clip(0.0, 1.0), audit_df
    return out.clip(0.0, 1.0)

def apply_risk_caps(score: pd.Series, sub: pd.DataFrame) -> pd.Series:
    out = pd.to_numeric(score, errors="coerce").astype(float).copy()
    if "inertia_overheat" in sub.columns:
        m = sub["inertia_overheat"].fillna(False)
        if m.any():
            out.loc[m] = out.loc[m].clip(upper=INERTIA_SCORE_CAP)
    if "crash_cooldown" in sub.columns:
        m = sub["crash_cooldown"].fillna(False)
        if m.any():
            out.loc[m] = out.loc[m].clip(upper=CRASH_SCORE_CAP)
    out = apply_crowding_cap(out, sub)
    if isinstance(out, tuple):
        out = out[0]
    return out.clip(0.0, 1.0)


def apply_v3_risk_pipeline(
    panel: pd.DataFrame,
    sub: pd.DataFrame,
    raw_score: pd.Series,
) -> pd.Series:
    if not V3_USE_RISK_CONTROLS:
        return pd.to_numeric(raw_score, errors="coerce").clip(0.0, 1.0)
    flags = attach_risk_flags(panel)
    flag_idx = flags.drop_duplicates(["ts_code", "trade_date"], keep="last").set_index(
        ["ts_code", "trade_date"]
    )
    sub_idx = sub.drop_duplicates(["ts_code", "trade_date"], keep="last").set_index(
        ["ts_code", "trade_date"]
    )
    flag_sub = flag_idx.reindex(sub_idx.index)
    merged = sub.copy()
    for col in ("inertia_overheat", "crash_cooldown"):
        if col in flag_sub.columns:
            # Map flag values back to merged via (ts_code, trade_date) key
            # (handles duplicate rows where sub has more rows than sub_idx)
            flag_map = flag_sub[col].to_dict()
            merged[col] = [
                flag_map.get((tc, td))
                for tc, td in zip(merged["ts_code"], merged["trade_date"])
            ]
    return apply_risk_caps(raw_score, merged)
