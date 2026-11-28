# -*- coding: utf-8 -*-
"""首页摘要：持仓问题 / 核心仓 / 该出 + 市场入场机会。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data_helpers import (
    data_as_of,
    dual_ranking_summary_from_csv,
    latest_scanner_csv,
    load_all_scores,
    load_dual_ranking_csv,
    load_position_plan_overview_line,
    load_top10,
)
from holdings_loader import load_holdings
from universe import STOCK_NAME_MAP
from v3_action_guide import classify_pool, PoolKind


def _headline(adv: dict, h: dict) -> str:
    sigs = adv.get("tech_signals") or []
    if sigs:
        return sigs[0]
    reasons = adv.get("reasons") or []
    for r in reasons:
        if "技术信号" in r:
            return r.replace("技术信号：", "")
    return str(adv.get("status") or "")


def _classify_bucket(h: dict, adv: dict) -> str:
    """exit | core | problem | watch — 以 V3 操作建议为主。"""
    st = str(adv.get("status") or "")
    role = str(adv.get("role") or "")
    act = str(adv.get("held_action") or "")
    v3 = str(adv.get("v3_action") or "")

    if st == "若走弱则退出" or "整笔卖出" in act or "清仓" in act:
        return "exit"
    if v3 in ("禁止新开/退出",) or act in ("减仓",):
        if role != "核心仓":
            return "exit"
    if role == "核心仓" or classify_pool(h["ts_code"]) == PoolKind.CORE:
        if v3 in ("可加满", "持有/小仓", "观察/小减"):
            return "core"
    pnl = h.get("pnl_pct")
    try:
        pnl_f = float(pnl) if pnl is not None else None
    except (TypeError, ValueError):
        pnl_f = None
    if v3 == "观察/小减" and role != "核心仓":
        return "problem"
    if pnl_f is not None and pnl_f <= -0.08:
        return "problem"
    if st in ("止盈减仓",) and role != "核心仓":
        return "problem"
    return "watch"


def _row(h: dict, adv: dict) -> dict[str, Any]:
    code = h["ts_code"]
    pnl = h.get("pnl_pct")
    return {
        "ts_code": code,
        "name": h.get("name") or STOCK_NAME_MAP.get(code, ""),
        "status": adv.get("status", ""),
        "role": adv.get("role", ""),
        "action": adv.get("held_action", ""),
        "pnl_pct": pnl,
        "headline": _headline(adv, h),
        "quadrant": h.get("quadrant", "—"),
    }


def _build_holdings_buckets() -> tuple[list[dict], list[dict], list[dict], list[dict], str]:
    import os

    os.chdir(ROOT)
    from generate_position_action_plan import (
        advise_one,
        attach_score_and_position,
        build_score_group_map,
        enrich_holding,
        load_ollama_json,
        load_quadrant_lookup,
        load_signal_all,
        load_watch_list,
        portfolio_overview,
        compute_holdings_pnl,
    )

    all_df = load_signal_all()
    quadrant_lookup = load_quadrant_lookup()
    ollama = load_ollama_json()
    watch_list = load_watch_list(ollama)
    sg_map = build_score_group_map(all_df)
    holdings = [
        attach_score_and_position(enrich_holding(h, all_df, quadrant_lookup), sg_map)
        for h in load_holdings()
        if int(h.get("shares") or 0) > 0
    ]
    advices = [advise_one(h, ollama, watch_list) for h in holdings]
    pnl = compute_holdings_pnl(holdings)
    overview = portfolio_overview(holdings, ollama, pnl=pnl)
    tone = overview.get("stance") or overview.get("tone") or load_position_plan_overview_line() or "—"

    exit_rows: list[dict] = []
    core_rows: list[dict] = []
    problem_rows: list[dict] = []
    watch_rows: list[dict] = []

    for h, adv in zip(holdings, advices):
        row = _row(h, adv)
        bucket = _classify_bucket(h, adv)
        if bucket == "exit":
            exit_rows.append(row)
        elif bucket == "core":
            core_rows.append(row)
        elif bucket == "problem":
            problem_rows.append(row)
        else:
            watch_rows.append(row)

    return exit_rows, core_rows, problem_rows, watch_rows, str(tone)


def _opp_from_scanner(df: pd.DataFrame, held: set[str], limit: int = 8) -> list[dict]:
    if df.empty:
        return []
    rows: list[dict] = []
    for _, r in df.iterrows():
        code = str(r.get("ts_code", "")).upper()
        if not code or code in held:
            continue
        rows.append(
            {
                "ts_code": code,
                "name": r.get("name") or STOCK_NAME_MAP.get(code, ""),
                "signal_type": r.get("signal_type", ""),
                "trigger": r.get("signal_detail", ""),
                "close": r.get("close"),
            }
        )
        if len(rows) >= limit:
            break
    return rows


def _opp_from_dual_ranking(held: set[str], limit: int = 6) -> list[dict]:
    dr = load_dual_ranking_csv()
    if dr.empty or "section" not in dr.columns:
        return []
    sub = dr[dr["section"] == "intersection"].copy()
    rows: list[dict] = []
    for _, r in sub.iterrows():
        code = str(r.get("ts_code", "")).upper()
        if not code or code in held:
            continue
        rows.append(
            {
                "ts_code": code,
                "name": r.get("name", ""),
                "signal_type": "主副榜强共识",
                "trigger": f"baseline #{r.get('baseline_rank')} · breakout #{r.get('breakout_rank')}",
                "close": None,
            }
        )
        if len(rows) >= limit:
            break
    return rows


def build_home_summary() -> dict[str, Any]:
    all_scores = load_all_scores()
    as_of = data_as_of(all_scores)
    held = {
        str(h["ts_code"]).upper()
        for h in load_holdings()
        if int(h.get("shares") or 0) > 0
    }

    exit_rows, core_rows, problem_rows, watch_rows, tone = _build_holdings_buckets()
    breakout = _opp_from_scanner(latest_scanner_csv("breakout"), held)
    pullback = _opp_from_scanner(latest_scanner_csv("pullback"), held)
    consensus = _opp_from_dual_ranking(held)

    dr = load_dual_ranking_csv()
    macro = dual_ranking_summary_from_csv(dr) if not dr.empty else {}

    return {
        "as_of": as_of,
        "portfolio_tone": tone,
        "macro": macro,
        "holdings": {
            "exit": exit_rows,
            "core": core_rows,
            "problem": problem_rows,
            "watch": watch_rows,
        },
        "opportunities": {
            "breakout": breakout,
            "pullback": pullback,
            "consensus": consensus,
        },
    }


def holdings_display_df(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    cols = ["ts_code", "name", "status", "role", "action", "headline"]
    if "pnl_pct" in df.columns:
        df["pnl_pct"] = df["pnl_pct"].map(
            lambda x: f"{float(x)*100:.1f}%" if pd.notna(x) and x is not None else "—"
        )
        cols.insert(3, "pnl_pct")
    out = df[[c for c in cols if c in df.columns]].rename(
        columns={
            "ts_code": "代码",
            "name": "名称",
            "pnl_pct": "盈亏",
            "status": "状态",
            "role": "角色",
            "action": "建议",
            "headline": "要点",
        }
    )
    return out


def opportunities_display_df(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    return df[[c for c in ["ts_code", "name", "signal_type", "trigger"] if c in df.columns]].rename(
        columns={
            "ts_code": "代码",
            "name": "名称",
            "signal_type": "触发类型",
            "trigger": "条件说明",
        }
    )
