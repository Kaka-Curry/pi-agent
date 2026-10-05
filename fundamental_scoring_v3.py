# -*- coding: utf-8 -*-
"""财务 v3 评分原型（正式接入前用于回测验证，非生产主链路）。"""

from __future__ import annotations

import numpy as np
import pandas as pd

FUND_V3_BASE_MAX = 105.0
FUND_V3_BOTTLENECK_MAX = 20.0
FUND_V3_TOTAL_MAX = FUND_V3_BASE_MAX + FUND_V3_BOTTLENECK_MAX


def _f(v) -> float | None:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):  # AUDIT-OK: _f 类型转换助手：返回 None，下游显式判空
        return None


def _tier_yoy_15(v) -> float:
    v = _f(v)
    if v is None:
        return 0.0
    if v > 80:
        return 15.0
    if v > 40:
        return 10.0
    if v > 20:
        return 5.0
    if v < 0:
        return -5.0
    return 0.0


def _scale_delta(delta: float | None, *, pos_cap: float = 15.0, neg_floor: float = -5.0) -> float:
    d = _f(delta)
    if d is None:
        return 0.0
    if d >= 10:
        return pos_cap
    if d >= 5:
        return pos_cap * 0.67
    if d >= 2:
        return pos_cap * 0.33
    if d <= -10:
        return neg_floor
    if d <= -5:
        return neg_floor * 0.5
    return 0.0


def _gross_abs_15(gm: float | None) -> float:
    gm = _f(gm)
    if gm is None:
        return 0.0
    if gm > 60:
        return 15.0
    if gm > 40:
        return 10.0
    if gm >= 20:
        return 5.0
    return 0.0


def _pct_score(val: float | None, pct: float | None, *, max_pts: float) -> float:
    if _f(val) is None or _f(pct) is None:
        return 0.0
    return max_pts * float(pct)


def _debt_safety_8(debt: float | None, debt_delta: float | None) -> float:
    d = _f(debt)
    if d is None:
        return 0.0
    pts = 0.0
    if 25 <= d <= 55:
        pts += 5.0
    elif d <= 65:
        pts += 2.0
    elif d > 75:
        pts -= 3.0
    dd = _f(debt_delta)
    if dd is not None:
        if dd <= -5:
            pts += 3.0
        elif dd <= -2:
            pts += 1.5
        elif dd >= 8:
            pts -= 2.0
    return float(np.clip(pts, -3.0, 8.0))


def _cashflow_12(row: dict) -> float:
    ocf = _f(row.get("ocf_to_profit"))
    fcff = _f(row.get("fcff"))
    pts = 0.0
    if ocf is not None:
        if ocf >= 1.0:
            pts += 5.0
        elif ocf >= 0.5:
            pts += 3.0
        elif ocf < 0 and _f(row.get("netprofit")) and row.get("netprofit") > 0:
            pts -= 4.0
    match_ratio = _f(row.get("ocf_match_ratio_3y"))
    if match_ratio is not None:
        pts += 4.0 * float(np.clip(match_ratio, 0.0, 1.0))
    if fcff is not None and fcff > 0:
        pts += 3.0
    elif fcff is not None and fcff < 0:
        pts -= 1.0
    return float(np.clip(pts, 0.0, 12.0))


def _rd_moat_10(row: dict) -> float:
    intensity = _f(row.get("rd_intensity"))
    intensity_pct = _f(row.get("rd_intensity_pct"))
    persist = _f(row.get("rd_intensity_persist"))
    pts = 0.0
    if intensity_pct is not None:
        pts += 5.0 * float(np.clip(intensity_pct, 0.0, 1.0))
    elif intensity is not None:
        if intensity >= 0.12:
            pts += 5.0
        elif intensity >= 0.08:
            pts += 3.0
        elif intensity >= 0.05:
            pts += 1.5
    if persist is not None:
        pts += 3.0 * float(np.clip(persist, 0.0, 1.0))
    rd_yoy = _f(row.get("rd_exp_yoy"))
    rev_yoy = _f(row.get("revenue_yoy"))
    if rd_yoy is not None and rev_yoy is not None and rd_yoy > rev_yoy and rd_yoy > 10:
        pts += 2.0
    return float(np.clip(pts, 0.0, 10.0))


def calc_fundamental_score_v3_base(row: dict) -> dict:
    gm_delta = _f(row.get("grossprofit_margin_delta"))
    rev_yoy = _f(row.get("revenue_yoy"))
    rev_accel = _f(row.get("revenue_yoy_accel"))
    roe = _f(row.get("roe"))
    roe_delta = _f(row.get("roe_delta"))
    npm = _f(row.get("netprofit_margin"))

    s_gm_abs = _gross_abs_15(row.get("grossprofit_margin"))
    s_gm_delta = _scale_delta(gm_delta, pos_cap=15.0)
    s_rev = _tier_yoy_15(rev_yoy)
    s_accel = _scale_delta(rev_accel, pos_cap=10.0, neg_floor=-3.0)
    s_roe_pct = _pct_score(roe, row.get("roe_pct"), max_pts=8.0)
    s_npm = 0.0
    if npm is not None:
        if npm > 20:
            s_npm = 7.0
        elif npm > 10:
            s_npm = 5.0
        elif npm > 5:
            s_npm = 3.0
        elif npm < 0:
            s_npm = -3.0
    s_roe_delta = _scale_delta(roe_delta, pos_cap=5.0, neg_floor=-3.0)
    s_debt = _debt_safety_8(row.get("debt_to_assets"), row.get("debt_to_assets_delta"))
    s_cf = _cashflow_12(row)
    s_rd = _rd_moat_10(row)

    base = s_gm_abs + s_gm_delta + s_rev + s_accel + s_roe_pct + s_npm + s_roe_delta + s_debt + s_cf + s_rd
    base = float(np.clip(base, 0.0, FUND_V3_BASE_MAX))

    return {
        "fund_v3_gross": s_gm_abs + s_gm_delta,
        "fund_v3_revenue": s_rev + s_accel,
        "fund_v3_quality": s_roe_pct + s_npm + s_roe_delta,
        "fund_v3_safety": s_debt,
        "fund_v3_cashflow": s_cf,
        "fund_v3_rd": s_rd,
        "fundamental_score_v3_base": base,
    }


def calc_fundamental_score_v3(row: dict, *, bottleneck_bonus: float = 0.0) -> float:
    parts = calc_fundamental_score_v3_base(row)
    bonus = float(np.clip(_f(bottleneck_bonus) or 0.0, 0.0, FUND_V3_BOTTLENECK_MAX))
    total = parts["fundamental_score_v3_base"] + bonus
    return round(float(np.clip(total, 0.0, FUND_V3_TOTAL_MAX)), 2)


def risk_entry_tag(ret_250d: float | None, *, hot_q: float = 0.80) -> str:
    r = _f(ret_250d)
    if r is None:
        return "unknown"
    if r >= hot_q:
        return "wait_pullback"
    if r <= 0.15:
        return "entry_ok"
    return "neutral"
