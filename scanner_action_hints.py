# -*- coding: utf-8 -*-
"""Merge scoring tags into scanner results and tiered pullback action hints (audit-only)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from scoring import assert_v2_input_factors, score_panel_by_date
from scoring_config import ENABLE_REV_AND_DIST_TAGS, FACTOR_SLOW_MIN
from universe import CANDIDATE_TS_CODES

ROOT = Path(__file__).resolve().parent
INPUT_FACTORS = ROOT / "data" / "input_data_with_factors.csv"

PULLBACK_SIGNAL_TYPES = (
    "主升浪回调MA20",
    "主升浪回调MA60",
    "强势股首次回调MA20",
)

OVERLAY_COLS = [
    "rev_potential_score",
    "rev_potential_flag",
    "distribution_score",
    "distribution_flag",
    "crowding_flag",
    "crowding_score",
    "serenity_tier",
    "serenity_core_eligible",
    "factor_slow",
    "score_trend_60",
    "ret_60d",
]

HINT_CAUTION = (
    "趋势高位回调 + 拥挤/派发特征，谨慎追高，优先考虑减仓/观望。"
)
HINT_FAVORABLE = (
    "结构/基本面良好，回调符合趋势中继特征，可视整体仓位考虑分批买入或加仓。"
)
HINT_NEUTRAL = "形态符合但标签中性，仅观察，暂不给出方向性建议。"

DEFAULT_CONFIG = {
    "FACTOR_SLOW_MIN": FACTOR_SLOW_MIN,
    "HIGH_RET_60_INERTIA_Q": 0.75,
    "HIGH_RET_60_INERTIA_MIN": 0.45,
}


def _safe_float(v: Any) -> float | None:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):  # AUDIT-OK: _safe_float 类型转换助手：返回 None，下游显式判空
        return None
    return None if np.isnan(x) else x


def _bool(v: Any) -> bool:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return False
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    return s in ("true", "1", "yes", "y")


def load_score_overlay(trade_date: pd.Timestamp) -> pd.DataFrame:
    """Scoring panel slice for one trade_date (includes rev/dist tags when enabled)."""
    if not INPUT_FACTORS.is_file():
        return pd.DataFrame()
    df = pd.read_csv(INPUT_FACTORS)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    if df.empty:
        return pd.DataFrame()
    assert_v2_input_factors(df)
    td = pd.to_datetime(trade_date)
    if td not in set(df["trade_date"]):
        td = df["trade_date"].max()
    panel = score_panel_by_date(df[df["trade_date"] == td])
    if panel.empty:
        return pd.DataFrame()
    cols = ["ts_code", "trade_date"] + [c for c in OVERLAY_COLS if c in panel.columns]
    out = panel[cols].copy()
    out = out.rename(columns={"ret_60d": "ret_60d_panel"})
    return out


def high_ret_60_inertia_flag(row: pd.Series, ret60_q75: float, config: dict) -> bool:
    ret60 = _safe_float(row.get("ret_60d_panel"))
    if ret60 is None:
        ret60 = _safe_float(row.get("ret_60d"))
    if ret60 is None:
        return False
    if ret60 >= float(config.get("HIGH_RET_60_INERTIA_MIN", 0.45)):
        return True
    if not np.isnan(ret60_q75):
        return ret60 >= ret60_q75
    return False


def serenity_factor_ok(row: pd.Series, config: dict) -> bool:
    tier = str(row.get("serenity_tier") or "").strip().lower()
    serenity_ok = _bool(row.get("serenity_core_eligible")) or tier in ("core", "satellite")
    slow = _safe_float(row.get("factor_slow"))
    slow_min = float(config.get("FACTOR_SLOW_MIN", FACTOR_SLOW_MIN))
    slow_ok = slow is not None and slow >= slow_min
    return serenity_ok and slow_ok


def compute_pullback_action_hint(row: pd.Series, config: dict | None = None) -> str:
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    stype = str(row.get("signal_type") or "")
    if stype not in PULLBACK_SIGNAL_TYPES:
        return ""

    dist = _bool(row.get("distribution_flag"))
    crowd = _bool(row.get("crowding_flag"))
    inertia = _bool(row.get("high_ret_60_inertia_flag"))

    if dist or (crowd and inertia):
        return HINT_CAUTION

    rev = _bool(row.get("rev_potential_flag"))
    if rev and serenity_factor_ok(row, cfg) and not crowd:
        return HINT_FAVORABLE

    return HINT_NEUTRAL


def enrich_scanner_with_tags(
    results: pd.DataFrame,
    trade_date: pd.Timestamp,
    *,
    config: dict | None = None,
) -> pd.DataFrame:
    """Attach rev/dist/crowding overlay and pullback action hints; does not alter scan logic."""
    if results.empty:
        return results

    out = results.copy()
    cfg = {**DEFAULT_CONFIG, **(config or {})}

    if not ENABLE_REV_AND_DIST_TAGS:
        for col in OVERLAY_COLS + ["high_ret_60_inertia_flag", "pullback_action_hint"]:
            if col not in out.columns:
                out[col] = np.nan if col.endswith("_score") else False if col.endswith("_flag") else ""
        out["pullback_action_hint"] = out.apply(
            lambda r: compute_pullback_action_hint(r, cfg), axis=1
        )
        return out

    overlay = load_score_overlay(trade_date)
    if overlay.empty:
        ret60_q75 = float(out["ret_60d"].quantile(cfg["HIGH_RET_60_INERTIA_Q"])) if "ret_60d" in out.columns else np.nan
    else:
        ret60_q75 = float(
            pd.to_numeric(overlay.get("ret_60d_panel"), errors="coerce").quantile(
                cfg["HIGH_RET_60_INERTIA_Q"]
            )
        )

    if overlay.empty:
        merged = out.copy()
        for col in OVERLAY_COLS:
            if col not in merged.columns:
                merged[col] = np.nan if col.endswith("_score") else False if col.endswith("_flag") else ""
    else:
        merged = out.merge(
            overlay.drop(columns=["trade_date"], errors="ignore"),
            on="ts_code",
            how="left",
            suffixes=("", "_overlay"),
        )

    merged["high_ret_60_inertia_flag"] = merged.apply(
        lambda r: high_ret_60_inertia_flag(r, ret60_q75, cfg), axis=1
    )
    merged["pullback_action_hint"] = merged.apply(
        lambda r: compute_pullback_action_hint(r, cfg), axis=1
    ).fillna("")
    return merged


def format_tag_badge(row: pd.Series) -> str:
    parts: list[str] = []
    if _bool(row.get("rev_potential_flag")):
        parts.append("rev")
    if _bool(row.get("distribution_flag")):
        parts.append("dist")
    if _bool(row.get("crowding_flag")):
        parts.append("crowd")
    return "/".join(parts) if parts else "—"
