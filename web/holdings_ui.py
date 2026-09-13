# -*- coding: utf-8 -*-
"""持仓表格编辑与盈亏汇总（供 Streamlit）。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from holdings_loader import compute_total_capital, load_holdings, save_holdings_result
from universe import STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent.parent


def holdings_editor_df() -> pd.DataFrame:
    rows = load_holdings()
    data = []
    for h in rows:
        code = h["ts_code"]
        data.append(
            {
                "代码": code,
                "名称": h.get("name") or STOCK_NAME_MAP.get(code, ""),
                "成本价": float(h.get("cost_price") or 0),
                "股数": int(h.get("shares") or 0),
            }
        )
    return pd.DataFrame(data)


def editor_df_to_holdings(df: pd.DataFrame) -> list[dict]:
    total = 0.0
    raw = []
    for _, row in df.iterrows():
        cost = float(row.get("成本价") or 0)
        shares = int(row.get("股数") or 0)
        code = str(row.get("代码", "")).strip().upper()
        if not code or shares <= 0:
            continue
        total += cost * shares
        raw.append(
            {
                "ts_code": code,
                "name": str(row.get("名称") or STOCK_NAME_MAP.get(code, "")),
                "cost_price": cost,
                "shares": shares,
            }
        )
    out = []
    for h in raw:
        cost = h["cost_price"]
        shares = h["shares"]
        out.append(
            {
                **h,
                "position_pct": round(cost * shares / total * 100, 2) if total else 0.0,
                "last_price": None,
                "pnl_pct": None,
                "role": "unknown",
            }
        )
    return out


def enrich_for_pnl() -> tuple[list[dict], dict]:
    from generate_position_action_plan import (
        attach_score_and_position,
        build_score_group_map,
        compute_holdings_pnl,
        enrich_holding,
        load_quadrant_lookup,
        load_signal_all,
    )

    all_df = load_signal_all()
    quadrant_lookup = load_quadrant_lookup()
    sg_map = build_score_group_map(all_df)
    holdings = load_holdings()
    enriched = []
    for h in holdings:
        item = dict(h)
        if not item.get("name"):
            item["name"] = STOCK_NAME_MAP.get(item["ts_code"], "")
        item = enrich_holding(item, all_df, quadrant_lookup)
        item = attach_score_and_position(item, sg_map)
        if item.get("last_price") is None:
            item["last_price"] = item.get("close")
        cost = float(item.get("cost_price") or 0)
        last = item.get("last_price")
        if cost > 0 and last is not None:
            item["pnl_pct"] = (float(last) - cost) / cost
        enriched.append(item)
    pnl = compute_holdings_pnl(enriched)
    return enriched, pnl


def pnl_summary_df(pnl: dict) -> pd.DataFrame:
    # 加载专家面板数据（取最新 expert_panel_*.csv，避免硬编码过期日期）
    exp_df = pd.DataFrame()
    exp_cands = sorted((ROOT / "output").glob("expert_panel_*.csv"))
    exp_path = exp_cands[-1] if exp_cands else ROOT / "output" / "expert_panel_20260605.csv"
    if exp_path.exists():
        exp_df = pd.read_csv(exp_path)
    exp_lookup = {}
    if not exp_df.empty:
        for _, r in exp_df.iterrows():
            exp_lookup[str(r["ts_code"])] = {
                "consensus_stars": r.get("consensus_stars", ""),
                "final_verdict": r.get("final_verdict", ""),
                "consensus_weighted": r.get("consensus_weighted", 0),
            }

    rows = []
    for r in pnl.get("rows") or []:
        code = r["ts_code"]
        exp_info = exp_lookup.get(code, {})
        
        # 短线风险等级
        risk_icon = "🟢"
        try:
            from web.short_term_risk import compute_risk_for_ts_code
            ri = compute_risk_for_ts_code(code)
            if ri:
                risk_icon = ri.get("risk_icon", "🟢")
        except ImportError:
            pass
        
        rows.append(
            {
                "代码": code,
                "名称": r.get("name", ""),
                "成本价": r.get("cost_price"),
                "现价": r.get("last_price"),
                "股数": r.get("shares"),
                "浮动盈亏": r.get("pnl_amt"),
                "收益率": r.get("pnl_pct"),
                "🧠 专家": exp_info.get("consensus_stars", ""),
                "建议": exp_info.get("final_verdict", ""),
                "⚠️ 风险": risk_icon,
            }
        )
    return pd.DataFrame(rows)


def persist_holdings_editor(df: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    """保存表格持仓，返回 (active_rows, added_to_pool)。"""
    rows = editor_df_to_holdings(df)
    _, added_pool = save_holdings_result(rows)
    return rows, added_pool
