# -*- coding: utf-8 -*-
"""
反弹优先加权：科技/半导体/光模块在「板块整体反弹日」涨停（或第一波大涨）的标的，
视为资金第一时间偏好，给 score_v3 额外加分；重复上榜与连续涨停权重更高。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from scoring_config import (
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
    V3_REBOUND_BOOST_CAP,
    V3_REBOUND_BOOST_FIRST_WAVE,
    V3_REBOUND_BOOST_REPEAT,
    V3_REBOUND_BOOST_SINGLE,
    V3_REBOUND_BOOST_STREAK,
    V3_REBOUND_DAY_MEAN_PCT,
    V3_REBOUND_FIRST_WAVE_PCT,
    V3_REBOUND_LOOKBACK_SESSIONS,
    V3_REBOUND_PRIORITY_ENABLED,
)
from universe import STOCK_NAME_MAP, STOCK_THEME_TAGS

ROOT = Path(__file__).resolve().parent
OUTPUT_JSON = ROOT / "output" / "rebound_priority_boost.json"

_TECH_KEYS = (
    "光模块",
    "CPO",
    "光芯",
    "光纤",
    "光器件",
    "半导体",
    "存储",
    "PCB",
    "算力",
    "封测",
    "晶圆",
    "AI芯片",
    "铜箔",
    "设备",
    "主控",
    "模组",
    "NOR",
    "DRAM",
    "覆铜",
    "电子布",
    "检测",
    "测试",
    "激光",
    "硅光",
)


def _is_tech(ts_code: str) -> bool:
    tags = STOCK_THEME_TAGS.get(ts_code) or []
    blob = " ".join(tags) + " " + STOCK_NAME_MAP.get(ts_code, "")
    return any(k in blob for k in _TECH_KEYS)


def _limit_thr(ts_code: str) -> float:
    code = str(ts_code).split(".")[0]
    if code.startswith(("300", "301", "688")):
        return 0.195
    return 0.095


def _prep_panel(panel: pd.DataFrame) -> pd.DataFrame:
    df = panel.copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str).str.strip().str.upper()
    df = df.sort_values(["ts_code", "trade_date"])
    if "pct" not in df.columns:
        if "ret_1d" in df.columns:
            df["pct"] = pd.to_numeric(df["ret_1d"], errors="coerce")
        else:
            df["pct"] = df.groupby("ts_code")["close"].pct_change()
    else:
        p = pd.to_numeric(df["pct"], errors="coerce")
        df["pct"] = np.where(p.abs() > 1.5, p / 100.0, p)
    return df


def compute_rebound_priority_table(
    panel: pd.DataFrame,
    *,
    asof: pd.Timestamp | str | None = None,
    lookback: int | None = None,
) -> pd.DataFrame:
    """
    统计近 lookback 个交易日：反弹日涨停次数、连续反弹日涨停、第一波大涨次数 → 加分。
    """
    if not V3_REBOUND_PRIORITY_ENABLED:
        return pd.DataFrame()

    df = _prep_panel(panel)
    if asof is None:
        asof = df["trade_date"].max()
    else:
        asof = pd.Timestamp(asof)
    lb = int(lookback or V3_REBOUND_LOOKBACK_SESSIONS)

    tech_mask = df["ts_code"].map(_is_tech)
    tech = df.loc[tech_mask & (df["trade_date"] <= asof)].copy()
    if tech.empty:
        return pd.DataFrame()

    sessions = sorted(tech["trade_date"].unique())
    if not sessions:
        return pd.DataFrame()
    window = sessions[-lb:]
    tech = tech[tech["trade_date"].isin(window)]

    day_mean = tech.groupby("trade_date")["pct"].mean()
    rebound_days = sorted(day_mean[day_mean >= float(V3_REBOUND_DAY_MEAN_PCT)].index)
    if not rebound_days:
        return pd.DataFrame()

    lu_dates: dict[str, list[pd.Timestamp]] = {}
    wave_dates: dict[str, list[pd.Timestamp]] = {}

    for d in rebound_days:
        g = tech[tech["trade_date"] == d]
        for r in g.itertuples():
            code = r.ts_code
            pct = float(r.pct) if pd.notna(r.pct) else np.nan
            if np.isnan(pct):
                continue
            thr = _limit_thr(code)
            if pct >= thr * 0.98:
                lu_dates.setdefault(code, []).append(d)
            elif pct >= float(V3_REBOUND_FIRST_WAVE_PCT):
                wave_dates.setdefault(code, []).append(d)

    rows: list[dict[str, Any]] = []
    all_codes = set(lu_dates) | set(wave_dates)
    for code in sorted(all_codes):
        lus = sorted(lu_dates.get(code, []))
        waves = wave_dates.get(code, [])
        lu_count = len(lus)
        streak = 0
        cur = 0
        lu_set = set(lus)
        for d in rebound_days:
            if d in lu_set:
                cur += 1
                streak = max(streak, cur)
            else:
                cur = 0

        if streak >= 2:
            boost = float(V3_REBOUND_BOOST_STREAK)
            tier = "streak"
        elif lu_count >= 2:
            boost = float(V3_REBOUND_BOOST_REPEAT)
            tier = "repeat"
        elif lu_count == 1:
            boost = float(V3_REBOUND_BOOST_SINGLE)
            tier = "single"
        elif waves:
            boost = float(V3_REBOUND_BOOST_FIRST_WAVE)
            tier = "first_wave"
        else:
            continue

        boost = min(boost, float(V3_REBOUND_BOOST_CAP))
        rows.append(
            {
                "ts_code": code,
                "name": STOCK_NAME_MAP.get(code, code),
                "lu_count": lu_count,
                "streak": streak,
                "wave_count": len(waves),
                "rebound_days": len(rebound_days),
                "lu_dates": ",".join(d.strftime("%Y-%m-%d") for d in lus),
                "boost": boost,
                "tier": tier,
            }
        )

    out = pd.DataFrame(rows)
    if out.empty:
        return out
    return out.sort_values(["boost", "lu_count", "streak"], ascending=False).reset_index(
        drop=True
    )


def compute_rebound_priority_boosts(
    panel: pd.DataFrame,
    *,
    asof: pd.Timestamp | str | None = None,
) -> dict[str, dict[str, Any]]:
    """ts_code -> {boost, tier, lu_count, streak, ...}"""
    table = compute_rebound_priority_table(panel, asof=asof)
    if table.empty:
        return {}
    return {
        str(r.ts_code): {
            "boost": float(r.boost),
            "tier": str(r.tier),
            "lu_count": int(r.lu_count),
            "streak": int(r.streak),
            "wave_count": int(r.wave_count),
            "lu_dates": str(r.lu_dates),
            "name": str(r.name),
        }
        for r in table.itertuples(index=False)
    }


def attach_rebound_priority_boost(
    df: pd.DataFrame,
    boosts: dict[str, dict[str, Any]] | None = None,
    *,
    panel: pd.DataFrame | None = None,
    asof: pd.Timestamp | str | None = None,
    apply_to_primary: bool = True,
) -> pd.DataFrame:
    """
    将反弹优先加分附着到评分表；默认直接抬升 PRIMARY_SCORE_COL 并重算排名。
    """
    out = df.copy()
    out["rebound_priority_boost"] = 0.0
    out["rebound_priority_tier"] = ""
    out["rebound_lu_count"] = 0
    out["rebound_lu_streak"] = 0

    if not V3_REBOUND_PRIORITY_ENABLED:
        return out

    if boosts is None:
        if panel is None:
            return out
        boosts = compute_rebound_priority_boosts(panel, asof=asof)

    if not boosts:
        return out

    codes = out["ts_code"].astype(str).str.strip().str.upper()
    boost_s = codes.map(lambda c: float(boosts.get(c, {}).get("boost", 0.0)))
    tier_s = codes.map(lambda c: str(boosts.get(c, {}).get("tier", "") or ""))
    lu_s = codes.map(lambda c: int(boosts.get(c, {}).get("lu_count", 0) or 0))
    st_s = codes.map(lambda c: int(boosts.get(c, {}).get("streak", 0) or 0))

    out["rebound_priority_boost"] = boost_s.fillna(0.0).astype(float)
    out["rebound_priority_tier"] = tier_s.fillna("")
    out["rebound_lu_count"] = lu_s.fillna(0).astype(int)
    out["rebound_lu_streak"] = st_s.fillna(0).astype(int)

    if apply_to_primary and PRIMARY_SCORE_COL in out.columns:
        out["score_v3_pre_rebound"] = pd.to_numeric(out[PRIMARY_SCORE_COL], errors="coerce")
        elig = True
        if PRIMARY_ELIGIBLE_COL in out.columns:
            elig = out[PRIMARY_ELIGIBLE_COL].astype(bool)
        mask = elig & (out["rebound_priority_boost"] > 0)
        out.loc[mask, PRIMARY_SCORE_COL] = (
            out.loc[mask, "score_v3_pre_rebound"] + out.loc[mask, "rebound_priority_boost"]
        ).clip(0.0, 1.0)
        if PRIMARY_RANK_COL in out.columns:
            out[PRIMARY_RANK_COL] = out[PRIMARY_SCORE_COL].rank(
                ascending=False, method="average"
            )

    return out


def save_rebound_priority_report(
    boosts: dict[str, dict[str, Any]],
    *,
    asof: str | None = None,
    path: Path | None = None,
) -> Path:
    dest = path or OUTPUT_JSON
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "asof": asof,
        "enabled": bool(V3_REBOUND_PRIORITY_ENABLED),
        "lookback_sessions": int(V3_REBOUND_LOOKBACK_SESSIONS),
        "rebound_day_mean_pct": float(V3_REBOUND_DAY_MEAN_PCT),
        "boosts": {
            "single": float(V3_REBOUND_BOOST_SINGLE),
            "repeat": float(V3_REBOUND_BOOST_REPEAT),
            "streak": float(V3_REBOUND_BOOST_STREAK),
            "first_wave": float(V3_REBOUND_BOOST_FIRST_WAVE),
            "cap": float(V3_REBOUND_BOOST_CAP),
        },
        "names": boosts,
    }
    dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return dest
