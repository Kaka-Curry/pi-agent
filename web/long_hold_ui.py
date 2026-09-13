# -*- coding: utf-8 -*-
"""核心观察窗 23 · 长期跟踪页（Streamlit）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "output"

import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL
from holdings_loader import load_holdings
from storage_watchlist import (
    CORE_WATCH23_DISCIPLINE,
    LONG_HOLD_CORE10,
    LONG_HOLD_CORE10_CODES,
    LONG_HOLD_EXTENSION3,
    LONG_HOLD_EXTENSION3_CODES,
    LONG_HOLD_EXTENSION_META,
    LONG_HOLD_META,
    LONG_HOLD_SATELLITE10,
    LONG_HOLD_SATELLITE10_CODES,
    LONG_HOLD_SATELLITE_META,
    OUT_CORE_WATCH23_MD,
    OUT_LONG_HOLD_CSV,
    OUT_LONG_HOLD_SATELLITE_CSV,
    write_core_watch23_snapshot,
    write_long_hold_core10_snapshot,
    write_long_hold_satellite10_snapshot,
)
from universe import attach_stock_names, format_theme_tags

SERENITY_PLAN = OUTPUT / "serenity_cpo_long_hold_plan.md"
LONG_HOLD_MD = OUTPUT / "long_hold_core10.md"

LONG_HOLD_RECAP_HEADING = "核心观察窗 23（CPO 光互连 · 80% 仓位 · 严格纪律）"


def _zone_status(close: float | None, low: float | None, high: float | None) -> str:
    if close is None or low is None or high is None:
        return "—"
    if close < low:
        return f"低于区 ({close:.1f} < {low:.0f})"
    if close > high:
        return f"高于区 ({close:.1f} > {high:.0f})"
    return "买点区间内"


def _action_hint(
    *,
    close: float | None,
    bias_ma20: float | None,
    list_status: str,
    in_holdings: bool,
    shares: int,
    min_lot: int,
    zone: str,
) -> str:
    if bias_ma20 is not None and bias_ma20 > 0.15:
        return "乖离过热 · 勿新开"
    if "等" in str(list_status):
        if "区间内" in zone:
            return "进入区间 · 可小批"
        return "等回踩至买点区"
    if in_holdings:
        if shares > 0 and shares < min_lot:
            return f"持仓 {shares} 股 · 不足最小 {min_lot}"
        return "已持仓 · 持有/结构止损"
    if "首建" in str(list_status):
        if "区间内" in zone or "低于区" in zone:
            return f"首建 · 委托 ≥{min_lot} 股"
        return "首建 · 等进入买点区"
    if "区间内" in zone:
        return "可执行 · 整手下单"
    return "观察"


def build_tracking_df(all_scores: pd.DataFrame) -> pd.DataFrame:
    """核心 10 + 当日评分 + 持仓 + 买点状态。"""
    holdings = {h["ts_code"]: h for h in load_holdings()}
    if not all_scores.empty:
        write_long_hold_core10_snapshot(all_scores)
    elif OUT_LONG_HOLD_CSV.exists():
        pd.read_csv(OUT_LONG_HOLD_CSV)

    snap = attach_stock_names(all_scores.copy()) if not all_scores.empty else pd.DataFrame()
    by_code = snap.set_index("ts_code", drop=False) if not snap.empty else None

    rows: list[dict[str, Any]] = []
    data_date = ""
    if not snap.empty and "trade_date" in snap.columns:
        data_date = str(snap["trade_date"].iloc[0])[:10]

    for code, name, role, note in LONG_HOLD_CORE10:
        meta = LONG_HOLD_META.get(code, {})
        board = "科创板" if code.startswith("688") else ("创业板" if code.startswith("300") else "主板")
        min_lot = 200 if board == "科创板" else 100
        h = holdings.get(code, {})
        shares = int(h.get("shares") or 0)
        in_hold = shares > 0

        close = bias = rank = score = pullback = ret60 = None
        if by_code is not None and code in by_code.index:
            r = by_code.loc[code]
            close = float(r["close"]) if pd.notna(r.get("close")) else None
            bias = float(r["bias_ma20"]) if pd.notna(r.get("bias_ma20")) else None
            rank = r.get(PRIMARY_RANK_COL) or r.get("rank_today_v2")
            score = float(r.get(PRIMARY_SCORE_COL) or r.get("score_v2")) if pd.notna(r.get(PRIMARY_SCORE_COL) or r.get("score_v2")) else None
            pullback = float(r["score_pullback_20"]) if pd.notna(r.get("score_pullback_20")) else None
            ret60 = float(r["ret_60d"]) if pd.notna(r.get("ret_60d")) else None

        lo = meta.get("buy_zone_low")
        hi = meta.get("buy_zone_high")
        zone = _zone_status(close, lo, hi)
        list_status = meta.get("list_status", "")
        action = _action_hint(
            close=close,
            bias_ma20=bias,
            list_status=list_status,
            in_holdings=in_hold,
            shares=shares,
            min_lot=min_lot,
            zone=zone,
        )

        rows.append(
            {
                "数据日": data_date,
                "代码": code,
                "名称": name,
                "层级": meta.get("layer") or role,
                "板块": board,
                "最小手": min_lot,
                "收盘": round(close, 2) if close is not None else None,
                "排名": int(rank) if rank is not None and pd.notna(rank) else None,
                "score_v3": round(score, 3) if score is not None else None,
                "乖离MA20%": round(bias * 100, 1) if bias is not None else None,
                "回踩分": round(pullback, 2) if pullback is not None else None,
                "60日%": round(ret60 * 100, 1) if ret60 is not None else None,
                "目标权重%": meta.get("target_weight_pct"),
                "名单状态": list_status,
                "买点区间": f"{lo}–{hi}" if lo and hi else "—",
                "区间状态": zone,
                "操作建议": action,
                "持仓股数": shares if in_hold else 0,
                "持有要点": note,
            }
        )
    return pd.DataFrame(rows)


def build_satellite_df(all_scores: pd.DataFrame) -> pd.DataFrame:
    if not all_scores.empty:
        write_long_hold_satellite10_snapshot(all_scores)
    snap = attach_stock_names(all_scores.copy()) if not all_scores.empty else pd.DataFrame()
    by_code = snap.set_index("ts_code", drop=False) if not snap.empty else None
    holdings = {h["ts_code"]: h for h in load_holdings()}
    rows = []
    for code, name, role, note in LONG_HOLD_SATELLITE10:
        meta = LONG_HOLD_SATELLITE_META.get(code, {})
        board = "科创板" if code.startswith("688") else ("创业板" if code.startswith("300") else "主板")
        min_lot = 200 if board == "科创板" else 100
        close = bias = rank = score = pullback = None
        if by_code is not None and code in by_code.index:
            r = by_code.loc[code]
            close = float(r["close"]) if pd.notna(r.get("close")) else None
            bias = float(r["bias_ma20"]) if pd.notna(r.get("bias_ma20")) else None
            rank = r.get(PRIMARY_RANK_COL) or r.get("rank_today_v2")
            score = float(r.get(PRIMARY_SCORE_COL) or r.get("score_v2")) if pd.notna(r.get(PRIMARY_SCORE_COL) or r.get("score_v2")) else None
            pullback = float(r["score_pullback_20"]) if pd.notna(r.get("score_pullback_20")) else None
        h = holdings.get(code, {})
        lo, hi = meta.get("buy_zone_low"), meta.get("buy_zone_high")
        zone = _zone_status(close, lo, hi)
        rows.append(
            {
                "代码": code,
                "名称": name,
                "层级": meta.get("layer") or role,
                "排名": int(rank) if rank is not None and pd.notna(rank) else None,
                "score_v3": round(score, 3) if score is not None else None,
                "收盘": round(close, 2) if close is not None else None,
                "乖离MA20%": round(bias * 100, 1) if bias is not None else None,
                "回踩分": round(pullback, 2) if pullback is not None else None,
                "目标权重%": meta.get("target_weight_pct"),
                "买点区间": f"{lo}–{hi}" if lo and hi else "—",
                "区间状态": zone,
                "名单状态": meta.get("list_status", ""),
                "持仓股数": int(h.get("shares") or 0),
                "说明": note,
            }
        )
    return pd.DataFrame(rows)


def build_extension_df(all_scores: pd.DataFrame) -> pd.DataFrame:
    if not all_scores.empty:
        write_core_watch23_snapshot(all_scores)
    snap = attach_stock_names(all_scores.copy()) if not all_scores.empty else pd.DataFrame()
    by_code = snap.set_index("ts_code", drop=False) if not snap.empty else None
    holdings = {h["ts_code"]: h for h in load_holdings()}
    rows = []
    for code, name, role, note in LONG_HOLD_EXTENSION3:
        meta = LONG_HOLD_EXTENSION_META.get(code, {})
        close = bias = rank = score = None
        if by_code is not None and code in by_code.index:
            r = by_code.loc[code]
            close = float(r["close"]) if pd.notna(r.get("close")) else None
            bias = float(r["bias_ma20"]) if pd.notna(r.get("bias_ma20")) else None
            rank = r.get(PRIMARY_RANK_COL) or r.get("rank_today_v2")
            score = float(r.get(PRIMARY_SCORE_COL) or r.get("score_v2")) if pd.notna(r.get(PRIMARY_SCORE_COL) or r.get("score_v2")) else None
        h = holdings.get(code, {})
        lo, hi = meta.get("buy_zone_low"), meta.get("buy_zone_high")
        rows.append(
            {
                "代码": code,
                "名称": name,
                "层级": meta.get("layer") or role,
                "排名": int(rank) if rank is not None and pd.notna(rank) else None,
                "score_v3": round(score, 3) if score is not None else None,
                "收盘": round(close, 2) if close is not None else None,
                "乖离MA20%": round(bias * 100, 1) if bias is not None else None,
                "目标权重%": meta.get("target_weight_pct"),
                "买点区间": f"{lo}–{hi}" if lo and hi else "—",
                "区间状态": _zone_status(close, lo, hi),
                "名单状态": meta.get("list_status", ""),
                "持仓股数": int(h.get("shares") or 0),
                "说明": note,
            }
        )
    return pd.DataFrame(rows)


def build_holdings_cross(all_scores: pd.DataFrame) -> pd.DataFrame:
    """持仓中与 CPO 核心/卫星相关的交叉视图。"""
    core_set = set(LONG_HOLD_CORE10_CODES)
    sat_set = set(LONG_HOLD_SATELLITE10_CODES)
    ext_set = set(LONG_HOLD_EXTENSION3_CODES)
    rows = []
    for h in load_holdings():
        code = h["ts_code"]
        if code in core_set:
            bucket = "核心10"
        elif code in sat_set:
            bucket = "卫星仓"
        elif code in ext_set:
            bucket = "延伸观察"
        elif "CPO" in (format_theme_tags(code) or "") or code.startswith("688"):
            bucket = "CPO相关·非名单"
        else:
            bucket = "其它持仓"
        rows.append(
            {
                "代码": code,
                "名称": h.get("name", ""),
                "分类": bucket,
                "股数": int(h.get("shares") or 0),
                "成本价": float(h.get("cost_price") or 0),
            }
        )
    return pd.DataFrame(rows)




def render_backtest_panel(data_as_of: str) -> None:
    """方案买入持有回测（随 input_data 最新收盘价更新）。"""
    try:
        _bt = __import__("long_hold_backtest", fromlist=["run_backtest"])
        run_backtest = _bt.run_backtest
    except ImportError:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "long_hold_backtest", Path(__file__).resolve().parent / "long_hold_backtest.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        run_backtest = mod.run_backtest

    st.markdown("#### 方案回测 · 买入持有")
    st.caption(
        "假设在指定日期后**首个交易日收盘**按方案整手买入、之后不调仓。"
        "估值价取 `input_data.csv` 最新收盘（与上方数据日同步）。**事后模拟，非收益承诺。**"
    )

    c1, c2, c3 = st.columns([1, 1, 2])
    with c1:
        entry = st.date_input("买入锚定日", value=pd.Timestamp("2026-01-01").date())
    with c2:
        mode_label = st.selectbox(
            "建仓口径",
            [
                "十只全建（方案股数）",
                "仅第 1 批",
                "44.5 万按目标权重",
            ],
            index=0,
        )
    mode_map = {
        "十只全建（方案股数）": "full",
        "仅第 1 批": "batch1",
        "44.5 万按目标权重": "capital",
    }
    mode = mode_map[mode_label]

    exit_str = None
    if data_as_of and data_as_of != "—":
        try:
            exit_str = str(pd.Timestamp(data_as_of).date())
        except Exception:
            exit_str = None

    result = run_backtest(
        entry_anchor=str(entry),
        exit_anchor=exit_str,
        mode=mode,
    )
    if result is None:
        st.warning("回测数据不足，请确认 `data/input_data.csv` 已下载对应股票行情。")
        return

    display_ret = result.total_return_pct if result.total_return_pct is not None else result.return_pct
    total_pnl = result.pnl
    if result.capital is not None:
        total_pnl = result.value + result.cash - result.capital

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("买入日", result.entry_date)
    m2.metric("估值日", result.exit_date)
    m3.metric("组合收益", f"{display_ret:+.1f}%", f"盈亏 {total_pnl:+,.0f} 元")
    if result.benchmark_return_pct is not None:
        excess = display_ret - result.benchmark_return_pct
        m4.metric("沪深300", f"{result.benchmark_return_pct:+.1f}%", f"超额 {excess:+.1f}%")
    else:
        m4.metric("投入成本", f"{result.cost:,.0f} 元")

    if result.capital is not None:
        st.caption(
            f"总资金 **{result.capital:,.0f}** 元 · 实际投入 **{result.cost:,.0f}** · "
            f"现金剩余 **{result.cash:,.0f}** · 持仓市值 **{result.value:,.0f}** · "
            f"持仓涨跌 **{result.return_pct:+.1f}%**"
        )
    else:
        st.caption(
            f"投入 **{result.cost:,.0f}** 元 → 市值 **{result.value:,.0f}** 元 · "
            f"持仓涨跌 **{result.return_pct:+.1f}%**"
        )

    st.dataframe(result.details, width="stretch", hide_index=True)


def render_long_hold_page(all_scores: pd.DataFrame, data_as_of: str) -> None:
    d = CORE_WATCH23_DISCIPLINE
    st.subheader("核心观察窗 23 · 持续跟踪")
    st.caption(
        f"**≤{d['portfolio_watch23_max_pct']}%** 仓位围绕本名单 · 现金/其它 ≥20% | "
        "核心≥12月 · 卫星≥3月 · 延伸≥60日 | "
        "乖离MA20>+15% 禁新开 | "
        "**688≥200股 · 300/002≥100股**"
    )

    df = build_tracking_df(all_scores)
    if df.empty:
        st.warning("尚无评分数据，请先在「一键分析」运行完整链路。")
        return

    as_of = df["数据日"].iloc[0] if "数据日" in df.columns and df["数据日"].iloc[0] else data_as_of
    c1, c2, c3, c4 = st.columns(4)
    held_core = int((df["持仓股数"] > 0).sum())
    wait_cnt = int(df["名单状态"].astype(str).str.contains("等").sum())
    hot_cnt = int((df["乖离MA20%"].fillna(0) > 15).sum())
    in_zone = int(df["区间状态"].astype(str).str.contains("区间内").sum())
    c1.metric("数据日", as_of or "—")
    c2.metric("已持仓（核心）", f"{held_core} / 10")
    c3.metric("买点区间内", in_zone)
    c4.metric("等回踩 / 过热", f"{wait_cnt} 等 · {hot_cnt} 过热")

    render_backtest_panel(as_of or data_as_of)

    st.markdown("#### 核心 10 跟踪表")
    show = df.drop(columns=["数据日", "持有要点"], errors="ignore")
    st.dataframe(show, width="stretch", hide_index=True)

    missing = df[(df["持仓股数"] == 0) & (~df["名单状态"].astype(str).str.contains("等"))]
    if not missing.empty:
        st.markdown("#### 尚未建仓（非「等回踩」）")
        st.dataframe(
            missing[["代码", "名称", "名单状态", "买点区间", "操作建议", "最小手"]],
            width="stretch",
            hide_index=True,
        )

    st.markdown("#### 卫星仓 10")
    st.dataframe(build_satellite_df(all_scores), width="stretch", hide_index=True)

    st.markdown("#### 延伸观察 3（东山 · 长飞 · 方邦）")
    st.dataframe(build_extension_df(all_scores), width="stretch", hide_index=True)

    st.markdown("#### 持仓交叉（核心 / 卫星 / 延伸 / 其它）")
    cross = build_holdings_cross(all_scores)
    if cross.empty:
        st.info("暂无持仓记录，可在「持仓盈亏」页编辑 `data/holdings.json`。")
    else:
        st.dataframe(cross, width="stretch", hide_index=True)

    col_a, col_b, col_c = st.columns(3)
    with col_a:
        if OUT_CORE_WATCH23_MD.exists():
            with st.expander("核心观察窗 23 · core_watch23.md", expanded=False):
                st.markdown(OUT_CORE_WATCH23_MD.read_text(encoding="utf-8"))
    with col_b:
        if LONG_HOLD_MD.exists():
            with st.expander("完整方案 · long_hold_core10.md", expanded=False):
                st.markdown(LONG_HOLD_MD.read_text(encoding="utf-8"))
    with col_c:
        if SERENITY_PLAN.exists():
            with st.expander("Serenity 方法论 · serenity_cpo_long_hold_plan.md", expanded=False):
                st.markdown(SERENITY_PLAN.read_text(encoding="utf-8"))

    caps = ["core_watch23_snapshot.csv"]
    if OUT_LONG_HOLD_CSV.exists():
        caps.append(OUT_LONG_HOLD_CSV.name)
    if OUT_LONG_HOLD_SATELLITE_CSV.exists():
        caps.append(OUT_LONG_HOLD_SATELLITE_CSV.name)
    if caps:
        st.caption(f"快照 CSV：{' · '.join(caps)} · 上次刷新随页面加载或 daily_core 写入")
