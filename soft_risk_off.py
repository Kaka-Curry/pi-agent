# -*- coding: utf-8 -*-
"""
Soft risk-off：当日可算的选股闸门（live ≡ paper）。

不改 PRIMARY 权重；缩 TopN / 拦高 ret_60 惯性 / 弱市改 tech / 极端停新开。
滞后 paper 周标签不参与硬闸。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd

from scoring_config import (
    FUND_V3_FILTER_BOTTOM_PCT,
    FUND_V3_SHORT_TOP_N,
    SOFT_RISK_OFF_ALWAYS_BLOCK_INERTIA,
    SOFT_RISK_OFF_BLOCK_HIGH_RET60,
    SOFT_RISK_OFF_ENABLED,
    SOFT_RISK_OFF_FUND_BOTTOM_PCT_SOFT,
    SOFT_RISK_OFF_HANGOVER_DEFCON12_SESSIONS,
    SOFT_RISK_OFF_HANGOVER_DEFCON3_SESSIONS,
    SOFT_RISK_OFF_HANGOVER_DEFCON3_UP_MAX,
    SOFT_RISK_OFF_POOL_5D_MAX,
    SOFT_RISK_OFF_PREFER_TECH_WHEN_SOFT,
    SOFT_RISK_OFF_RET60_QUANTILE,
    SOFT_RISK_OFF_TOP_N_DEFCON3,
    SOFT_RISK_OFF_TOP_N_SOFT,
    SOFT_RISK_OFF_UP_RATIO_MAX,
    SOFT_RISK_OFF_USE_JUNJUN,
)


@dataclass
class SoftRiskOffDecision:
    trade_date: str
    enabled: bool
    severity: str  # ok | soft | defcon3 | defcon2 | defcon1
    top_n: int
    fund_filter_bottom_pct: float
    block_high_ret60_inertia: bool
    skip_new_entries: bool
    prefer_tech: bool = False  # True 时跳过 fund_v3，走 top_n_eligible
    crisis_level: str = "OK"
    macro_flag: str = ""
    up_ratio: float | None = None
    pool_ret_5d: float | None = None
    hangover: bool = False
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def active(self) -> bool:
        """是否处于弱市/危机闸门（不含常态 inertia）。"""
        return self.severity != "ok" or self.skip_new_entries


def _macro_flag_from_scored(df_scored: pd.DataFrame | None) -> str:
    if df_scored is None or "macro_regime_flag" not in df_scored.columns:
        return ""
    s = df_scored["macro_regime_flag"].dropna().astype(str)
    if s.empty:
        return ""
    mode = s.mode()
    return str(mode.iloc[0]) if len(mode) else str(s.iloc[0])


def _crisis_hangover(
    prices: pd.DataFrame,
    as_of: pd.Timestamp,
    *,
    today_up_ratio: float | None,
) -> tuple[bool, str]:
    """近窗是否处于危机 hangover。返回 (active, reason)。

    DEFCON1/2：近 N12 日一律 hangover。
    DEFCON3：近 N3 日且当日上涨家数 < UP_MAX（强反抽日不挂 soft）。
    """
    from market_crisis_alert import detect_market_crisis
    from defcon_cache import get_defcon

    n12 = int(SOFT_RISK_OFF_HANGOVER_DEFCON12_SESSIONS)
    n3 = int(SOFT_RISK_OFF_HANGOVER_DEFCON3_SESSIONS)
    up_max = float(SOFT_RISK_OFF_HANGOVER_DEFCON3_UP_MAX)
    lookback = max(n12, n3, 0)
    if lookback <= 0:
        return False, ""
    px = prices.copy()
    px["trade_date"] = pd.to_datetime(px["trade_date"])
    prior = sorted(d for d in px["trade_date"].unique() if d < as_of)[-lookback:]
    for i, d in enumerate(reversed(prior)):
        sessions_ago = i + 1  # 1 = 上一交易日
        snap = detect_market_crisis(px, as_of=d, compute_streak=False)
        if snap.level in ("DEFCON1", "DEFCON2") and sessions_ago <= n12:
            return True, f"hangover_{snap.level}_{sessions_ago}d"
        if snap.level == "DEFCON3" and sessions_ago <= n3:
            if today_up_ratio is not None and today_up_ratio >= up_max:
                continue  # 强反抽：不挂 DEFCON3 hangover
            return True, f"hangover_DEFCON3_{sessions_ago}d"
    return False, ""


def evaluate_soft_risk_off(
    prices: pd.DataFrame,
    as_of: pd.Timestamp | str,
    *,
    df_scored: pd.DataFrame | None = None,
    default_top_n: int = FUND_V3_SHORT_TOP_N,
    enabled: bool | None = None,
) -> SoftRiskOffDecision:
    """基于 DEFCON / hangover / 弱广度 / Junjun 给出当日选股约束。"""
    from market_crisis_alert import detect_market_crisis
    from defcon_cache import get_defcon

    use = SOFT_RISK_OFF_ENABLED if enabled is None else bool(enabled)
    as_of_ts = pd.to_datetime(as_of)
    date_s = as_of_ts.strftime("%Y-%m-%d")
    default_fund = float(FUND_V3_FILTER_BOTTOM_PCT)
    always_inertia = bool(SOFT_RISK_OFF_ALWAYS_BLOCK_INERTIA and SOFT_RISK_OFF_BLOCK_HIGH_RET60)

    if not use:
        return SoftRiskOffDecision(
            trade_date=date_s,
            enabled=False,
            severity="ok",
            top_n=int(default_top_n),
            fund_filter_bottom_pct=default_fund,
            block_high_ret60_inertia=always_inertia,
            skip_new_entries=False,
            prefer_tech=False,
            reasons=["soft_risk_off_disabled"],
        )

    crisis = get_defcon(prices, as_of=as_of_ts, compute_streak=False)
    macro = _macro_flag_from_scored(df_scored) if SOFT_RISK_OFF_USE_JUNJUN else ""
    up = crisis.up_ratio
    pool5 = crisis.pool_ret_5d
    hangover, hang_reason = _crisis_hangover(prices, as_of_ts, today_up_ratio=up)
    reasons: list[str] = []

    severity = "ok"
    top_n = int(default_top_n)
    fund_bottom = default_fund
    block_inertia = always_inertia
    skip_new = False
    prefer_tech = False

    if crisis.level == "DEFCON1":
        severity = "defcon1"
        top_n = 0
        skip_new = True
        fund_bottom = float(SOFT_RISK_OFF_FUND_BOTTOM_PCT_SOFT)
        block_inertia = bool(SOFT_RISK_OFF_BLOCK_HIGH_RET60)
        prefer_tech = bool(SOFT_RISK_OFF_PREFER_TECH_WHEN_SOFT)
        reasons.append(f"crisis={crisis.level}")
        reasons.extend(crisis.flags)
    elif crisis.level == "DEFCON2":
        severity = "defcon2"
        top_n = 0
        skip_new = True
        fund_bottom = float(SOFT_RISK_OFF_FUND_BOTTOM_PCT_SOFT)
        block_inertia = bool(SOFT_RISK_OFF_BLOCK_HIGH_RET60)
        prefer_tech = bool(SOFT_RISK_OFF_PREFER_TECH_WHEN_SOFT)
        reasons.append(f"crisis={crisis.level}")
        reasons.extend(crisis.flags)
    elif crisis.level == "DEFCON3":
        severity = "defcon3"
        top_n = int(SOFT_RISK_OFF_TOP_N_DEFCON3)
        fund_bottom = float(SOFT_RISK_OFF_FUND_BOTTOM_PCT_SOFT)
        block_inertia = bool(SOFT_RISK_OFF_BLOCK_HIGH_RET60)
        prefer_tech = bool(SOFT_RISK_OFF_PREFER_TECH_WHEN_SOFT)
        reasons.append(f"crisis={crisis.level}")
        reasons.extend(crisis.flags)
    else:
        soft = False
        if hangover:
            soft = True
            reasons.append(hang_reason or "crisis_hangover")
        if (
            up is not None
            and pool5 is not None
            and up < float(SOFT_RISK_OFF_UP_RATIO_MAX)
            and pool5 < float(SOFT_RISK_OFF_POOL_5D_MAX)
        ):
            soft = True
            reasons.append(f"weak_breadth up={up:.1%} pool5d={pool5:.1%}")
        if macro == "risk_off":
            soft = True
            reasons.append("junjun_macro=risk_off")
        if soft:
            severity = "soft"
            top_n = min(top_n, int(SOFT_RISK_OFF_TOP_N_SOFT))
            fund_bottom = float(SOFT_RISK_OFF_FUND_BOTTOM_PCT_SOFT)
            block_inertia = bool(SOFT_RISK_OFF_BLOCK_HIGH_RET60)
            prefer_tech = bool(SOFT_RISK_OFF_PREFER_TECH_WHEN_SOFT)

    if always_inertia and "inertia_always" not in reasons:
        reasons.append("inertia_always")

    return SoftRiskOffDecision(
        trade_date=date_s,
        enabled=True,
        severity=severity,
        top_n=max(0, int(top_n)),
        fund_filter_bottom_pct=float(fund_bottom),
        block_high_ret60_inertia=block_inertia,
        skip_new_entries=skip_new,
        prefer_tech=prefer_tech,
        crisis_level=crisis.level,
        macro_flag=macro,
        up_ratio=up,
        pool_ret_5d=pool5,
        hangover=hangover,
        reasons=reasons,
    )


def apply_high_ret60_inertia_block(
    df: pd.DataFrame,
    *,
    quantile: float | None = None,
) -> pd.DataFrame:
    """从候选池剔除 ret_60d ≥ 截面分位的惯性股（弱市误选主因之一）。"""
    if df is None or df.empty or "ret_60d" not in df.columns:
        return df
    q = float(SOFT_RISK_OFF_RET60_QUANTILE if quantile is None else quantile)
    r60 = pd.to_numeric(df["ret_60d"], errors="coerce")
    if r60.notna().sum() < 8:
        return df
    thr = float(r60.quantile(q))
    keep = r60.isna() | (r60 < thr)
    return df.loc[keep].copy()
