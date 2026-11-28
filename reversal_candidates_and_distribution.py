# -*- coding: utf-8 -*-
"""反转候选 / 高位派发嫌疑标签（audit-only，不参与 score_v3 生产排序）。"""

from __future__ import annotations

from typing import Any, Mapping

import numpy as np
import pandas as pd

from v3_action_guide import infer_price_position

REV_DIST_OUTPUT_COLS = (
    "rev_potential_score",
    "rev_potential_flag",
    "distribution_score",
    "distribution_flag",
)

DEFAULT_REV_CONFIG: dict[str, Any] = {
    "FACTOR_SLOW_MIN": 0.40,
    "PRICE_POS_LOW": 0.20,
    "PRICE_POS_HIGH": 0.60,
    "TREND_60_MID": 0.60,
    "REV_FLAG_THRESHOLD": 0.70,
    "SHORT_RET_PCT_MIN": 0.40,
    "ATTENTION_SWEET_LO": 0.35,
    "ATTENTION_SWEET_HI": 0.80,
    "CROWDING_MAX_FOR_REV": 0.75,
}

DEFAULT_DIST_CONFIG: dict[str, Any] = {
    "HIGH_POSITION_THRESHOLD": 0.70,
    "VALUATION_HIGH_PCT": 0.80,
    "VOL_RATIO_DIST_THRESHOLD": 1.20,
    "VOL_RATIO_MIN": 1.00,
    "DIST_FLAG_THRESHOLD": 0.70,
    "RET_5D_CRASH_FLOOR": -0.15,
    "ATTENTION_DIST_MIN": 0.55,
    "CROWDING_DIST_MIN": 0.65,
}

DEFAULT_TAG_CONFIG: dict[str, Any] = {
    "rev": DEFAULT_REV_CONFIG.copy(),
    "dist": DEFAULT_DIST_CONFIG.copy(),
}


def tag_config_from_scoring_config() -> dict[str, Any]:
    cfg = DEFAULT_TAG_CONFIG.copy()
    cfg["rev"] = DEFAULT_REV_CONFIG.copy()
    cfg["dist"] = DEFAULT_DIST_CONFIG.copy()
    try:
        from scoring_config import (
            DIST_FLAG_THRESHOLD,
            FACTOR_SLOW_MIN,
            HIGH_POSITION_THRESHOLD,
            PRICE_POS_HIGH,
            PRICE_POS_LOW,
            REV_FLAG_THRESHOLD,
            TREND_60_MID,
            VOL_RATIO_DIST_THRESHOLD,
        )

        cfg["rev"]["FACTOR_SLOW_MIN"] = float(FACTOR_SLOW_MIN)
        cfg["rev"]["PRICE_POS_LOW"] = float(PRICE_POS_LOW)
        cfg["rev"]["PRICE_POS_HIGH"] = float(PRICE_POS_HIGH)
        cfg["rev"]["TREND_60_MID"] = float(TREND_60_MID)
        cfg["rev"]["REV_FLAG_THRESHOLD"] = float(REV_FLAG_THRESHOLD)
        cfg["dist"]["HIGH_POSITION_THRESHOLD"] = float(HIGH_POSITION_THRESHOLD)
        cfg["dist"]["VOL_RATIO_DIST_THRESHOLD"] = float(VOL_RATIO_DIST_THRESHOLD)
        cfg["dist"]["DIST_FLAG_THRESHOLD"] = float(DIST_FLAG_THRESHOLD)
    except ImportError as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原 `except ImportError: pass` 静默。
        # 导入失败 → 用 DEFAULT_*_CONFIG 打标，而你在 scoring_config.py 里调过的
        # 8 个阈值**全部未生效**；反转/派发标记照常输出，看不出用的是默认阈值。
        print(
            f"[reversal] ⚠️ scoring_config 导入失败（{exc}）→ "
            f"反转/派发打标**用代码默认阈值**，你在 scoring_config.py 里调过的 "
            f"REV_FLAG_THRESHOLD / DIST_FLAG_THRESHOLD / FACTOR_SLOW_MIN / "
            f"PRICE_POS_LOW / PRICE_POS_HIGH / TREND_60_MID / "
            f"HIGH_POSITION_THRESHOLD / VOL_RATIO_DIST_THRESHOLD **全部未生效**"
        )
    return cfg


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None:
        return default
    try:
        # Series/ndarray 取标量，避免 FutureWarning: float(Series)
        if isinstance(val, pd.Series):
            if val.empty:
                return default
            val = val.iloc[0]
        elif isinstance(val, np.ndarray):
            if val.size == 0:
                return default
            val = val.reshape(-1)[0]
        x = float(val)
        if np.isnan(x):
            return default
        return x
    except (TypeError, ValueError):  # AUDIT-OK: _safe_float 类型转换助手：同上，default 由调用方显式指定
        return default


def _truthy(val: Any) -> bool | None:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    s = str(val).strip().lower()
    if s in {"true", "1", "yes", "y"}:
        return True
    if s in {"false", "0", "no", "n", ""}:
        return False
    return None


def _clip01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _price_zone_score(pp: float, lo: float, hi: float) -> float:
    if pp < lo * 0.5:
        return 0.0
    if pp < lo:
        return _clip01((pp - lo * 0.5) / (lo * 0.5))
    if pp <= hi:
        mid = (lo + hi) / 2.0
        span = max(hi - lo, 1e-6)
        return _clip01(1.0 - abs(pp - mid) / span)
    if pp <= hi + 0.25:
        return _clip01(1.0 - (pp - hi) / 0.25)
    return 0.0


def _passes_rev_safety_floor(row: Mapping[str, Any], rev_cfg: dict[str, Any]) -> bool:
    core = _truthy(row.get("serenity_core_eligible"))
    tier = str(row.get("serenity_tier") or "").strip().lower()
    serenity_ok = core is True or tier in {"core", "satellite"}

    slow = _safe_float(row.get("factor_slow"))
    if slow is None:
        slow = _safe_float(row.get("factor_slow_v2"))
    slow_ok = slow is not None and slow >= float(rev_cfg["FACTOR_SLOW_MIN"])
    if slow is None:
        fund = _safe_float(row.get("fundamental_score_v3")) or _safe_float(row.get("fundamental_score"))
        slow_ok = fund is not None and fund >= 40.0

    crowded = _truthy(row.get("crowding_flag"))
    if crowded is True:
        return False
    crowd_sc = _safe_float(row.get("crowding_score"))
    if crowd_sc is not None and crowd_sc >= float(rev_cfg.get("CROWDING_MAX_FOR_REV", 0.75)):
        return False

    if serenity_ok and slow_ok:
        return True
    if serenity_ok and slow is None:
        return True
    if slow_ok and tier in {"", "watch"} and core is not False:
        return slow_ok
    return False


def compute_rev_potential(
    row: Mapping[str, Any],
    config: dict[str, Any] | None = None,
    *,
    ret5_pct: float | None = None,
    ret10_pct: float | None = None,
) -> float:
    rev_cfg = (config or DEFAULT_TAG_CONFIG).get("rev", DEFAULT_REV_CONFIG)
    if isinstance(config, dict) and "FACTOR_SLOW_MIN" in config:
        rev_cfg = config

    if not _passes_rev_safety_floor(row, rev_cfg):
        return 0.0

    pp = _safe_float(row.get("price_position"))
    if pp is None:
        pp = infer_price_position(row)
    if pp is None:
        pp = 0.35

    lo = float(rev_cfg["PRICE_POS_LOW"])
    hi = float(rev_cfg["PRICE_POS_HIGH"])
    price_s = _price_zone_score(pp, lo, hi)

    trend60 = _safe_float(row.get("score_trend_60"))
    trend_mid = float(rev_cfg["TREND_60_MID"])
    if trend60 is not None:
        trend_s = _clip01(1.0 - max(0.0, trend60 - trend_mid) / max(1.0 - trend_mid, 1e-6))
        if trend60 > 0.75:
            trend_s *= 0.5
    else:
        ret60 = _safe_float(row.get("ret_60d"))
        trend_s = 0.6 if ret60 is not None and ret60 <= 0.15 else 0.4

    r5 = _safe_float(row.get("ret_5d"))
    r10 = _safe_float(row.get("ret_10d"))
    short_raw = 0.0
    if r5 is not None and r5 > 0:
        short_raw = max(short_raw, r5)
    if r10 is not None and r10 > 0:
        short_raw = max(short_raw, r10 * 0.8)
    short_pct = ret5_pct if ret5_pct is not None else ret10_pct
    if short_pct is not None:
        bounce_s = _clip01(short_pct) if short_raw > 0 else _clip01(short_pct * 0.5)
    else:
        bounce_s = _clip01(short_raw / 0.05) if short_raw > 0 else 0.0

    launch = _safe_float(row.get("score_v3_launch"))
    if launch is not None and launch >= 0.55:
        bounce_s = max(bounce_s, _clip01((launch - 0.45) / 0.35))

    rot_sc = _safe_float(row.get("rotation_score"))
    rot_flag = _truthy(row.get("high_low_rotation_flag"))
    if rot_flag is True:
        rotation_s = 1.0
    elif rot_sc is not None:
        rotation_s = _clip01((rot_sc - 0.45) / 0.35)
    else:
        rotation_s = 0.3

    attn = _safe_float(row.get("attention_score"))
    if attn is not None:
        lo_a = float(rev_cfg.get("ATTENTION_SWEET_LO", 0.35))
        hi_a = float(rev_cfg.get("ATTENTION_SWEET_HI", 0.80))
        if lo_a <= attn <= hi_a:
            attn_s = 1.0
        elif attn < lo_a:
            attn_s = _clip01(attn / lo_a)
        else:
            attn_s = _clip01(1.0 - (attn - hi_a) / max(1.0 - hi_a, 1e-6))
    else:
        attn_s = 0.5

    score = 0.28 * price_s + 0.22 * trend_s + 0.25 * bounce_s + 0.15 * rotation_s + 0.10 * attn_s
    if price_s <= 0.15:
        score *= 0.35
    return _clip01(score)


def compute_distribution_score(row: Mapping[str, Any], config: dict[str, Any] | None = None) -> float:
    dist_cfg = (config or DEFAULT_TAG_CONFIG).get("dist", DEFAULT_DIST_CONFIG)
    if isinstance(config, dict) and "HIGH_POSITION_THRESHOLD" in config:
        dist_cfg = config

    pp = _safe_float(row.get("price_position"))
    if pp is None:
        pp = infer_price_position(row)
    high_thr = float(dist_cfg["HIGH_POSITION_THRESHOLD"])
    if pp is None or pp < high_thr:
        for key in ("pe_percentile", "pe_pct", "valuation_pct", "ps_pct"):
            v = _safe_float(row.get(key))
            if v is not None and v >= float(dist_cfg.get("VALUATION_HIGH_PCT", 0.80)):
                pp = max(pp or 0.0, high_thr)
                break
    if pp is None or pp < high_thr:
        return 0.0

    high_s = _clip01((pp - high_thr) / max(1.0 - high_thr, 1e-6))

    r5 = _safe_float(row.get("ret_5d"))
    r10 = _safe_float(row.get("ret_10d"))
    crash_floor = float(dist_cfg.get("RET_5D_CRASH_FLOOR", -0.15))
    if r5 is not None and r5 < crash_floor:
        stall_s = 0.25
    elif r5 is not None and r5 <= 0:
        stall_s = 0.85
    elif r10 is not None and r10 <= 0.03:
        stall_s = 0.70
    else:
        stall_s = 0.35

    vol_ratio = _safe_float(row.get("vol_ratio_5_20"))
    vol_min = float(dist_cfg.get("VOL_RATIO_MIN", 1.0))
    vol_thr = float(dist_cfg["VOL_RATIO_DIST_THRESHOLD"])
    if vol_ratio is not None:
        if vol_ratio >= vol_thr:
            vol_s = 1.0
        elif vol_ratio >= vol_min:
            vol_s = _clip01((vol_ratio - vol_min) / max(vol_thr - vol_min, 1e-6))
        else:
            vol_s = 0.2
    else:
        vol_s = 0.3

    attn = _safe_float(row.get("attention_score"))
    attn_min = float(dist_cfg.get("ATTENTION_DIST_MIN", 0.55))
    attn_s = _clip01((attn - attn_min) / max(1.0 - attn_min, 1e-6)) if attn is not None else 0.4

    crowded = _truthy(row.get("crowding_flag"))
    crowd_sc = _safe_float(row.get("crowding_score"))
    crowd_min = float(dist_cfg.get("CROWDING_DIST_MIN", 0.65))
    if crowded is True:
        crowd_s = 1.0
    elif crowd_sc is not None:
        crowd_s = _clip01((crowd_sc - crowd_min) / max(1.0 - crowd_min, 1e-6))
    else:
        crowd_s = 0.3

    flow = _safe_float(row.get("institution_flow_proxy"))
    if flow is not None and flow < 0:
        flow_s = _clip01(-flow)
    elif flow is not None and flow < 0.2:
        flow_s = 0.6
    else:
        flow_s = 0.35

    score = 0.25 * high_s + 0.20 * stall_s + 0.22 * vol_s + 0.18 * crowd_s + 0.10 * attn_s + 0.05 * flow_s
    return _clip01(score)


def _attach_price_position(panel: pd.DataFrame) -> pd.DataFrame:
    if "price_position" in panel.columns and panel["price_position"].notna().any():
        return panel
    out = panel.copy()
    out["price_position"] = out.apply(lambda r: infer_price_position(r.to_dict()), axis=1)
    return out


def _cross_section_ret_pct(panel: pd.DataFrame, col: str) -> pd.Series:
    if col not in panel.columns:
        return pd.Series(np.nan, index=panel.index, dtype=float)

    def _rank(group: pd.DataFrame) -> pd.Series:
        s = pd.to_numeric(group[col], errors="coerce")
        if s.notna().sum() < 3:
            return pd.Series(np.nan, index=group.index, dtype=float)
        return s.rank(pct=True, method="average")

    return panel.groupby("trade_date", sort=False, group_keys=False).apply(_rank)


def tag_reversal_candidates_and_distribution(
    df: pd.DataFrame,
    config: dict | None = None,
) -> pd.DataFrame:
    if df.empty:
        out = df.copy()
        for col in REV_DIST_OUTPUT_COLS:
            if col not in out.columns:
                out[col] = pd.Series(dtype=float if "score" in col else bool)
        return out

    cfg = config or tag_config_from_scoring_config()
    rev_cfg = cfg.get("rev", DEFAULT_REV_CONFIG)
    dist_cfg = cfg.get("dist", DEFAULT_DIST_CONFIG)
    rev_thr = float(rev_cfg.get("REV_FLAG_THRESHOLD", 0.70))
    dist_thr = float(dist_cfg.get("DIST_FLAG_THRESHOLD", 0.70))

    out = _attach_price_position(df.copy())
    ret5_pct = _cross_section_ret_pct(out, "ret_5d")
    ret10_pct = _cross_section_ret_pct(out, "ret_10d")

    rev_scores: list[float] = []
    dist_scores: list[float] = []
    for i, row in out.iterrows():
        ctx = row.to_dict()
        r5p = _safe_float(ret5_pct.get(i))
        r10p = _safe_float(ret10_pct.get(i))
        rev_scores.append(compute_rev_potential(ctx, rev_cfg, ret5_pct=r5p, ret10_pct=r10p))
        dist_scores.append(compute_distribution_score(ctx, dist_cfg))

    if "rev_potential_score" not in out.columns:
        out["rev_potential_score"] = pd.Series(rev_scores, index=out.index, dtype=float)
    if "distribution_score" not in out.columns:
        out["distribution_score"] = pd.Series(dist_scores, index=out.index, dtype=float)
    if "rev_potential_flag" not in out.columns:
        out["rev_potential_flag"] = out["rev_potential_score"] >= rev_thr
    if "distribution_flag" not in out.columns:
        out["distribution_flag"] = out["distribution_score"] >= dist_thr

    return out
