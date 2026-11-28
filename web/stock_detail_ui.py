# -*- coding: utf-8 -*-
"""单股页：TradingView 风格布局（K 线 + 指标侧栏 + AI 解读）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL, LEGACY_V2_RANK_COL, LEGACY_V2_SCORE_COL

INPUT_CSV = ROOT / "data" / "input_data.csv"

METRIC_FIELDS = [
    ("close", "收盘"),
    ("score_v4", "综合 v4"),
    ("rank_today_v4", "v4池内排名"),
    ("score_v3", "v3.7 legacy"),
    ("score_v3_base", "v3.7基底"),
    ("score_v2_factor", "因子分"),
    ("score_pullback_20", "回踩附加"),
    ("score_trend_60", "趋势60"),
    ("vol_factor", "波动因子"),
    ("ret_60d", "60日收益"),
    ("bias_ma20", "MA20乖离"),
]

from web.factor_effectiveness_ui import render_factor_effectiveness_analysis

FACTOR_TABLE_COLS = [
    ("score_v4", "综合 v4"),
    ("score_v2_factor", "因子分"),
    ("score_v2_core", "v2主得分"),
    ("rank_today_v4", "v4排名"),
    ("score_eligible_new", "可评分"),
    ("factors_valid_count_new", "有效因子数"),
    ("score_pullback_20", "回踩附加"),
    ("score_trend_60", "趋势60"),
    ("vol_factor", "波动"),
    ("score_ram_60", "RAM60"),
    ("ret_60d", "60日收益"),
    ("bias_ma20", "MA20乖离"),
    ("bias_ma60", "MA60乖离"),
    ("vol_20d", "20日波动"),
    ("cta_sharpe", "CTA Sharpe"),
    ("cta_best_strategy", "CTA策略"),
]


@st.cache_data(ttl=300)
def load_ohlc(ts_code: str, lookback_days: int = 120) -> pd.DataFrame:
    if not INPUT_CSV.exists():
        return pd.DataFrame()
    usecols = ["trade_date", "ts_code", "open", "high", "low", "close", "vol"]
    df = pd.read_csv(INPUT_CSV, usecols=usecols)
    df = df[df["ts_code"].astype(str) == ts_code].copy()
    if df.empty:
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values("trade_date").tail(lookback_days)
    for c in ("open", "high", "low", "close", "vol"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["close"])


def _fmt_num(v: Any, digits: int = 2) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        f = float(v)
        if digits == 0:
            return str(int(f))
        return f"{f:.{digits}f}"
    except (TypeError, ValueError):
        return str(v)


def _fmt_factor_cell(field: str, v: Any) -> str:
    """统一为字符串，避免 st.dataframe / PyArrow 混合类型列报错。"""
    if field == "score_eligible_new":
        if v is True or v == 1:
            return "是"
        if v is False or v == 0:
            return "否"
        return "—"
    if field == "cta_best_strategy":
        s = str(v).strip() if pd.notna(v) else ""
        return s or "—"
    if field in ("rank_today_v3", "rank_today_v2", "factors_valid_count_new"):
        return _fmt_num(v, digits=0)
    return _fmt_num(v)


def _fmt_indicator_value(v: float | str) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, (float, int)) and (pd.isna(v) if isinstance(v, float) else False):
        return "—"
    return _fmt_num(v)


# A 股习惯：买入红、卖出绿
TV_COLOR_BUY = "#ef5350"
TV_COLOR_SELL = "#26a69a"
TV_COLOR_NEUTRAL = "#bdbdbd"
TV_RATING_COLOR = {
    "strong_buy": TV_COLOR_BUY,
    "buy": TV_COLOR_BUY,
    "neutral": TV_COLOR_NEUTRAL,
    "sell": TV_COLOR_SELL,
    "strong_sell": TV_COLOR_SELL,
}


def _action_cell_style(action_zh: str) -> str:
    if action_zh == "买入":
        return f"color: {TV_COLOR_BUY}; font-weight: 600"
    if action_zh == "卖出":
        return f"color: {TV_COLOR_SELL}; font-weight: 600"
    if action_zh == "中立":
        return f"color: {TV_COLOR_NEUTRAL}"
    return ""


def _style_tv_action_df(df: pd.DataFrame):
    if df.empty or "动作" not in df.columns:
        return df

    def _map_cell(v: object) -> str:
        return _action_cell_style(str(v)) if isinstance(v, str) else ""

    return df.style.map(_map_cell, subset=["动作"])


def _tv_metric_block(label: str, value: int | float, *, color: str) -> str:
    return (
        f'<div style="text-align:center;padding:2px 0">'
        f'<div style="color:{color};font-size:0.72rem;line-height:1.2">{label}</div>'
        f'<div style="font-size:1.05rem;font-weight:600;line-height:1.3">{value}</div>'
        f"</div>"
    )


def _render_tv_summary_html(report) -> None:
    """带买卖颜色的 TV 汇总（A 股配色）。"""
    blocks = [
        (report.overall, "汇总"),
        (report.oscillators, "振荡指标"),
        (report.moving_averages, "移动平均线"),
    ]
    lines = [
        f"**数据截止**：{report.as_of} · **收盘**：{report.close:.2f}",
        "",
    ]
    for grp, title in blocks:
        rc = TV_RATING_COLOR.get(grp.rating_key, "#e0e0e0")
        lines.append(
            f"### {title}："
            f"<span style='color:{rc};font-weight:700'>{grp.rating_zh}</span>"
        )
        lines.append(
            f"- <span style='color:{TV_COLOR_BUY}'>买入 {grp.buy}</span> · "
            f"<span style='color:{TV_COLOR_NEUTRAL}'>中立 {grp.neutral}</span> · "
            f"<span style='color:{TV_COLOR_SELL}'>卖出 {grp.sell}</span>"
        )
        lines.append("")
    st.markdown("\n".join(lines), unsafe_allow_html=True)


def _watchlist_options(all_scores: pd.DataFrame) -> list[tuple[str, str]]:
    opts: list[tuple[str, str]] = []
    if all_scores.empty:
        return opts
    top = all_scores.copy()
    rank_col = "rank_today_v3" if "rank_today_v3" in top.columns else "rank_today_v2"
    if rank_col in top.columns:
        top = top.sort_values(rank_col, na_position="last")
    for _, r in top.head(12).iterrows():
        code = str(r["ts_code"])
        name = str(r.get("name", "") or code)
        opts.append((code, f"{code} {name}"))
    try:
        from holdings_loader import load_holdings

        for h in load_holdings():
            code = str(h.get("ts_code", ""))
            if not code or any(c == code for c, _ in opts):
                continue
            name = str(h.get("name", "") or code)
            opts.append((code, f"{code} {name} ·持仓"))
    except Exception:
        pass
    return opts


def render_candlestick_chart(ohlc: pd.DataFrame, ts_code: str, name: str) -> None:
    if ohlc.empty:
        st.info("暂无 K 线数据，请先运行行情下载（一键分析且勿勾选跳过下载）。")
        return

    try:
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots
    except ImportError:
        st.line_chart(ohlc.set_index("trade_date")[["close"]], height=360)
        st.caption("安装 `plotly` 后可显示 K 线：`.venv/bin/pip install -r requirements-web.txt`")
        return

    df = ohlc.copy()
    df["ma20"] = df["close"].rolling(20, min_periods=1).mean()
    df["ma60"] = df["close"].rolling(60, min_periods=1).mean()

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.72, 0.28],
    )
    fig.add_trace(
        go.Candlestick(
            x=df["trade_date"],
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            name="K线",
            increasing_line_color="#26a69a",
            decreasing_line_color="#ef5350",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=df["trade_date"],
            y=df["ma20"],
            name="MA20",
            line=dict(color="#f6c445", width=1),
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=df["trade_date"],
            y=df["ma60"],
            name="MA60",
            line=dict(color="#42a5f5", width=1),
        ),
        row=1,
        col=1,
    )
    colors = [
        "#26a69a" if c >= o else "#ef5350"
        for c, o in zip(df["close"], df["open"], strict=False)
    ]
    fig.add_trace(
        go.Bar(
            x=df["trade_date"],
            y=df["vol"],
            name="成交量",
            marker_color=colors,
            opacity=0.5,
        ),
        row=2,
        col=1,
    )
    title = f"{ts_code} {name}".strip()
    fig.update_layout(
        title=title,
        template="plotly_dark",
        height=480,
        margin=dict(l=8, r=8, t=40, b=8),
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", y=1.02, x=0),
        dragmode="zoom",
    )
    fig.update_xaxes(showgrid=True, gridwidth=0.5, gridcolor="#333")
    fig.update_yaxes(showgrid=True, gridwidth=0.5, gridcolor="#333")
    st.plotly_chart(fig, width="stretch", config={"scrollZoom": True})


def _format_metric_display(field: str, val: Any) -> str:
    if field in ("rank_today_v3", "rank_today_v2") and pd.notna(val):
        return f"#{int(val)}"
    if field in ("score_v3", "score_v3_base", "score_v2", "score_v2_core", "score_v2_factor", "score_pullback_20", "score_trend_60", "vol_factor"):
        return _fmt_num(val, 3)
    if field == "ret_60d" and pd.notna(val):
        try:
            return f"{float(val) * 100:.2f}%"
        except (TypeError, ValueError):
            return _fmt_num(val, 2)
    return _fmt_num(val, 2)


def _compact_metric_cell(label: str, display: str) -> str:
    return (
        '<div style="padding:6px 4px;min-width:0;overflow:hidden">'
        f'<div style="color:#888;font-size:0.72rem;line-height:1.25;'
        f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{label}</div>'
        f'<div style="font-size:0.92rem;font-weight:600;line-height:1.35;'
        f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{display}</div>'
        "</div>"
    )


def render_metric_header(row: pd.Series) -> None:
    """因子摘要：3×3 紧凑网格，避免 9 列 st.metric 字号过大挤爆布局。"""
    chunks = [METRIC_FIELDS[i : i + 3] for i in range(0, len(METRIC_FIELDS), 3)]
    for chunk in chunks:
        cols = st.columns(len(chunk), gap="small")
        for col, (field, label) in zip(cols, chunk, strict=False):
            display = _format_metric_display(field, row.get(field))
            col.markdown(_compact_metric_cell(label, display), unsafe_allow_html=True)


def _tv_chart_url(ts_code: str) -> str:
    code, suffix = ts_code.upper().split(".")
    if suffix == "SZ":
        return f"https://tw.tradingview.com/chart/?symbol=SZSE%3A{code}"
    if suffix == "SH":
        return f"https://tw.tradingview.com/chart/?symbol=SSE%3A{code}"
    if suffix == "BJ":
        return f"https://tw.tradingview.com/chart/?symbol=BSE%3A{code}"
    return f"https://tw.tradingview.com/chart/?symbol={ts_code}"


def _render_tv_indicator_tables(report, *, weight_map: dict[str, float] | None = None) -> None:
    def _rows_with_meta(rows):
        out = []
        for r in rows:
            row = {
                "名称": r.name,
                "数值": _fmt_indicator_value(r.value),
                "动作": r.action_zh,
            }
            if weight_map is not None:
                row["复盘权重"] = f"{weight_map.get(r.name, 1.0):.2f}"
            out.append(row)
        return pd.DataFrame(out, dtype=str)

    tab_o, tab_m, tab_p = st.tabs(["振荡指标明细", "移动平均线明细", "经典枢轴点"])
    with tab_o:
        st.dataframe(
            _style_tv_action_df(_rows_with_meta(report.oscillators.rows)),
            width="stretch",
            hide_index=True,
        )
    with tab_m:
        st.dataframe(
            _style_tv_action_df(_rows_with_meta(report.moving_averages.rows)),
            width="stretch",
            hide_index=True,
        )
    with tab_p:
        piv = report.pivot_classic
        st.dataframe(
            pd.DataFrame(
                [{"位": str(k), "价格": _fmt_num(v)} for k, v in piv.items()],
                dtype=str,
            ),
            width="stretch",
            hide_index=True,
        )
        st.caption("枢轴点基于前一交易日 H/L/C（经典法），与 TV 一致。")


def _render_tv_gauge(summary, *, key_prefix: str) -> None:
    rc = TV_RATING_COLOR.get(summary.rating_key, "#e0e0e0")
    st.markdown(
        f"#### {summary.label} · "
        f"<span style='color:{rc};font-weight:700'>{summary.rating_zh}</span>",
        unsafe_allow_html=True,
    )
    c1, c2, c3, c4 = st.columns(4)
    c1.markdown(_tv_metric_block("买入", summary.buy, color=TV_COLOR_BUY), unsafe_allow_html=True)
    c2.markdown(_tv_metric_block("中立", summary.neutral, color=TV_COLOR_NEUTRAL), unsafe_allow_html=True)
    c3.markdown(_tv_metric_block("卖出", summary.sell, color=TV_COLOR_SELL), unsafe_allow_html=True)
    total = max(summary.buy + summary.neutral + summary.sell, 1)
    c4.markdown(_tv_metric_block("指标数", total, color="#e0e0e0"), unsafe_allow_html=True)
    buy_pct = summary.buy / total
    sell_pct = summary.sell / total
    st.progress(buy_pct, text=f"买入占比 {buy_pct:.0%}")
    st.caption(
        f"<span style='color:{TV_COLOR_BUY}'>买入 {summary.buy}</span> · "
        f"<span style='color:{TV_COLOR_NEUTRAL}'>中立 {summary.neutral}</span> · "
        f"<span style='color:{TV_COLOR_SELL}'>卖出 {summary.sell}</span> · "
        "评级由加权票数汇总（买入红 / 卖出绿）",
        unsafe_allow_html=True,
    )


def render_technicals_panel(ts_code: str, ohlc: pd.DataFrame) -> None:
    from tradingview_technicals import compute_technicals
    from tv_indicator_review import (
        DEFAULT_FORWARD_DAYS,
        append_stock_query,
        query_count,
        run_indicator_review,
        stats_to_dataframe,
    )

    st.caption(
        "逻辑对齐 TradingView「技术指标」：振荡指标 + 移动平均线 → 买入/中立/卖出计数 → 汇总。"
        " 本机用日线 OHLC 计算，与 TV 实时盘口可能略有差异。"
    )
    st.link_button(
        "在 TradingView 打开该标的",
        _tv_chart_url(ts_code),
        help="对照 TV 官方指标页核对",
    )

    ohlc_long = load_ohlc(ts_code, 260)
    report = compute_technicals(ohlc_long, ts_code)
    if report is None:
        st.warning(
            "K 线不足 35 根或尚无行情。请在一键分析中下载数据；"
            f"若 {ts_code} 不在股票池，请先在持仓页保存以自动入池。"
        )
        return

    append_stock_query(ts_code, as_of=report.as_of)
    n_queries = query_count(ts_code)

    _render_tv_summary_html(report)
    col_o, col_m = st.columns(2)
    with col_o:
        _render_tv_gauge(report.oscillators, key_prefix="osc")
    with col_m:
        _render_tv_gauge(report.moving_averages, key_prefix="ma")

    st.markdown("#### 汇总（振荡 + 均线全部指标）")
    _render_tv_gauge(report.overall, key_prefix="all")

    _render_tv_indicator_tables(report)

    review_key = f"tv_review_{ts_code}"
    with st.expander("指标复盘（按该股历史胜率加权）", expanded=bool(st.session_state.get(review_key))):
        st.caption(
            f"已记录本股查询 {n_queries} 次（`data/tv_stock_query_log.jsonl`）。"
            " 复盘统计该股各指标「买入/卖出」信号在未来 N 日的命中率；"
            " 胜率高则提高投票权重，低则降低，并重算振荡/均线/汇总。"
        )
        fwd_days = st.selectbox(
            "前瞻验证天数",
            options=[3, 5, 10],
            index=1 if DEFAULT_FORWARD_DAYS == 5 else 0,
            key=f"tv_fwd_{ts_code}",
        )
        can_review = n_queries >= 1
        if not can_review:
            st.info("打开本页即会写入查询记录；刷新后即可复盘。")
        if st.button(
            "运行指标复盘",
            type="primary",
            disabled=not can_review,
            key=f"tv_review_btn_{ts_code}",
        ):
            with st.spinner("回测历史信号胜率…"):
                result = run_indicator_review(ohlc_long, ts_code, forward_days=int(fwd_days))
            if result is None:
                st.error("复盘失败：K 线不足。")
            else:
                st.session_state[review_key] = result

        result = st.session_state.get(review_key)
        if result is not None and getattr(result, "ts_code", "") == ts_code:
            wmap = {s.name: s.weight for s in result.stats}
            st.success(
                f"复盘完成：前瞻 {result.forward_days} 日 · "
                f"约 {result.sample_days} 个历史截面 · 权重区间 0.35–2.0"
            )
            st.markdown("#### 复盘后 · 振荡指标")
            _render_tv_gauge(result.report_weighted.oscillators, key_prefix="osc_r")
            st.markdown("#### 复盘后 · 移动平均线")
            _render_tv_gauge(result.report_weighted.moving_averages, key_prefix="ma_r")
            st.markdown("#### 复盘后 · 汇总")
            _render_tv_gauge(result.report_weighted.overall, key_prefix="all_r")
            _render_tv_summary_html(result.report_weighted)
            if result.stats:
                st.dataframe(stats_to_dataframe(result.stats), width="stretch", hide_index=True)
            _render_tv_indicator_tables(result.report_weighted, weight_map=wmap)
            st.session_state["tv_technicals_report"] = result.report_weighted
        else:
            st.session_state["tv_technicals_report"] = report


def render_factor_panel(row: pd.Series) -> None:
    tags = str(row.get("theme_tags", "") or "—")
    st.markdown(f"**主题标签**：{tags}")
    rows = []
    for field, label in FACTOR_TABLE_COLS:
        if field not in row.index:
            continue
        rows.append({"指标": label, "数值": _fmt_factor_cell(field, row[field])})
    if rows:
        st.markdown("**当日快照**")
        st.dataframe(pd.DataFrame(rows, dtype=str), width="stretch", hide_index=True)

    ts_code = str(row.get("ts_code", ""))
    name = str(row.get("name", "") or ts_code)
    if ts_code:
        st.divider()
        st.markdown("### 单股技术因子有效性分析")
        render_factor_effectiveness_analysis(ts_code, row, name)


def load_expert_data() -> pd.DataFrame:
    """加载 expert_panel CSV（取最新生成的文件；不存在则返回空）"""
    cands = sorted((ROOT / "output").glob("expert_panel_*.csv"))
    path = cands[-1] if cands else ROOT / "output" / "expert_panel_20260605.csv"
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    return df


@st.cache_data(ttl=60)
def load_expert_data_cached() -> pd.DataFrame:
    return load_expert_data()


def render_expert_panel(row: pd.Series) -> None:
    """展示当前股票的4位专家意见及短线风险提示"""
    ts_code = str(row.get("ts_code", ""))
    
    # 短线风险横幅（放在专家面板最上面）
    try:
        from web.short_term_risk import compute_risk_for_ts_code, render_risk_banner
        risk_info = compute_risk_for_ts_code(ts_code)
        render_risk_banner(risk_info)
    except ImportError:
        pass
    
    df_exp = load_expert_data_cached()
    if df_exp.empty:
        st.info("暂无专家团队分析数据。请先运行 `python expert_panel.py` 生成专家面板。")
        return

    exp_row = df_exp[df_exp["ts_code"].astype(str) == ts_code]
    if exp_row.empty:
        st.warning("该股不在专家面板覆盖范围内（可能无可评分数据）。")
        return

    r = exp_row.iloc[0]

    # 最终结论横幅
    verdict_colors = {"强烈推荐": "🟢", "推荐": "🔵", "观望": "🟡", "规避": "🔴"}
    verdict = str(r.get("final_verdict", ""))

    st.markdown(
        f"<div style='padding:12px;border-radius:8px;background:"
        f"{'#1a3a2a' if verdict=='强烈推荐' else '#1a2a3a' if verdict=='推荐' else '#3a3a1a' if verdict=='观望' else '#3a1a1a'}"
        f";border-left:4px solid "
        f"{'#00cc66' if verdict=='强烈推荐' else '#3399ff' if verdict=='推荐' else '#cccc33' if verdict=='观望' else '#cc3333'}"
        f";margin-bottom:12px'>"
        f"<strong>最终结论：{verdict_colors.get(verdict, '')} {verdict}</strong> "
        f"| 共识等级：{r.get('consensus_stars', '')} "
        f"| 加权分：{r.get('consensus_weighted', 0):.2f} "
        f"| 分歧度：{r.get('E_divergence', 0):.3f}"
        f"</div>",
        unsafe_allow_html=True,
    )

    # 4个专家卡片
    expert_info = [
        ("🦅 趋势猎手", "E_trend", "S_trend", "追强趋势，60日动量加速"),
        ("🐆 回踩猎手", "E_pullback", "S_pullback", "主升浪中缩量回踩MA20/MA60"),
        ("📊 量价分析师", "E_volume", "S_volume", "量在价先，健康量价结构"),
        ("🤖 CTA策略师", "E_cta", "S_cta", "量化模型信号 + 盈亏比"),
    ]

    signal_emoji = {"strong_buy": "🔥 强烈买入", "buy": "✅ 买入", "hold": "⚪ 观望", "avoid": "❌ 规避"}
    signal_colors = {
        "strong_buy": ("#0a3a2a", "#00cc66"),
        "buy": ("#0a2a4a", "#3399ff"),
        "hold": ("#3a3a1a", "#cccc33"),
        "avoid": ("#3a1a1a", "#cc3333"),
    }

    cols = st.columns(4)
    for i, (label, score_col, sig_col, desc) in enumerate(expert_info):
        score = r.get(score_col, 0)
        sig = r.get(sig_col, "hold")
        bg, border = signal_colors.get(sig, ("#222", "#666"))
        with cols[i]:
            st.markdown(
                f"<div style='padding:10px;border-radius:8px;background:{bg};"
                f"border-left:3px solid {border};height:180px'>"
                f"<strong>{label}</strong><br>"
                f"<span style='font-size:28px;font-weight:bold;color:{border}'>{score:.2f}</span><br>"
                f"<span>{signal_emoji.get(sig, sig)}</span><br>"
                f"<small style='color:#999'>{desc}</small>"
                f"</div>",
                unsafe_allow_html=True,
            )

    # 分歧分析
    div = r.get("E_divergence", 0)
    if div > 0.20:
        st.markdown("---")
        st.warning(f"⚠️ 专家分歧较大（分歧度 {div:.3f}），建议综合判断。")
        # 展示各专家原始评分明细
        detail_df = pd.DataFrame([
            {"专家": label, "评分": f"{r.get(score_col, 0):.2f}", "信号": signal_emoji.get(r.get(sig_col, "hold"), r.get(sig_col, ""))}
            for label, score_col, sig_col, _ in expert_info
        ])
        st.dataframe(detail_df, width="stretch", hide_index=True)


def render_ai_panel(
    row: pd.Series,
    *,
    pool_size: int,
    normalize_query,
    lookup_stock,
    all_scores: pd.DataFrame,
) -> None:
    from llm_secrets import (
        DEEPSEEK_MODEL_OPTIONS,
        deepseek_config_hint,
        deepseek_configured,
        deepseek_model_locked,
        get_deepseek_api_key,
        get_deepseek_model,
        resolve_deepseek_model,
    )
    from stock_interpreter import interpret_stock_row

    st.caption("解读仅基于截面因子与历史画像，不构成买卖建议。")

    ds_ok = deepseek_configured()
    if ds_ok:
        if deepseek_model_locked():
            st.caption(f"DeepSeek：已加载 Key；模型 `{get_deepseek_model()}`（由 DEEPSEEK_MODEL 固定）。")
        else:
            st.caption("DeepSeek：已加载 Key；可在下方切换 Pro / Flash。")
    else:
        st.warning(deepseek_config_hint())

    engine_options = ["local", "ollama"]
    if ds_ok:
        engine_options = ["deepseek", "ollama", "local"]
    default_provider = "deepseek" if ds_ok else "local"
    provider = st.radio(
        "解读引擎",
        options=engine_options,
        format_func=lambda x: {
            "deepseek": "DeepSeek API（本机已配置）",
            "ollama": "本机 Ollama",
            "local": "本机规则摘要（无需 API）",
        }[x],
        horizontal=True,
        index=engine_options.index(default_provider),
        key="stock_ai_provider",
    )
    api_key = get_deepseek_api_key() if provider == "deepseek" else ""
    deepseek_model = get_deepseek_model()
    if provider == "deepseek" and ds_ok and not deepseek_model_locked():
        model_choices = list(DEEPSEEK_MODEL_OPTIONS.keys())
        default_model = get_deepseek_model()
        if default_model not in model_choices:
            default_model = model_choices[0]
        picked = st.selectbox(
            "DeepSeek 模型",
            options=model_choices,
            format_func=lambda m: DEEPSEEK_MODEL_OPTIONS[m],
            index=model_choices.index(default_model),
            key="stock_ai_deepseek_model",
            help="Pro 推理更强；Flash 更快更省。",
        )
        deepseek_model = resolve_deepseek_model(picked)
    use_stream = st.checkbox("流式输出（DeepSeek）", value=True, disabled=provider != "deepseek")
    use_tv = st.checkbox(
        "纳入 TradingView 风格技术汇总（振荡+均线）",
        value=bool(st.session_state.get("tv_technicals_report")),
    )

    if st.button("生成解读", type="primary", key="stock_ai_run"):
        try:
            extra = None
            if use_tv and (rep := st.session_state.get("tv_technicals_report")):
                from tradingview_technicals import format_report_for_llm

                extra = {"tradingview_technicals": format_report_for_llm(rep)}
            with st.spinner("生成中…"):
                result = interpret_stock_row(
                    row,
                    pool_size=pool_size,
                    provider=provider,
                    api_key=api_key,
                    deepseek_model=deepseek_model,
                    use_stream=use_stream and provider == "deepseek",
                    extra_context=extra,
                )
            if use_stream and provider == "deepseek":
                st.write_stream(result)
            else:
                st.markdown(result)
            st.session_state["stock_ai_text"] = (
                result if isinstance(result, str) else "(流式已展示)"
            )
        except Exception as exc:
            st.error(f"解读失败：{exc}")
            if provider == "deepseek":
                st.info(deepseek_config_hint())
            elif provider == "ollama":
                st.info("请确认 Ollama 已启动且模型已拉取（如 qwen3:14b）。")

    if txt := st.session_state.get("stock_ai_text"):
        if isinstance(txt, str) and txt != "(流式已展示)":
            with st.expander("上次解读", expanded=False):
                st.markdown(txt)



def render_us_peer_panel(ts_code: str) -> None:
    """美股映射 + RS + 走势相关性（audit-only）。"""
    try:
        from us_peer_stats import aligned_returns, peer_snapshot
        from us_prices import load_us_cache
    except Exception as exc:
        st.warning(f"美股映射模块不可用：{type(exc).__name__}: {exc}")
        return

    try:
        snap = peer_snapshot(ts_code, ensure_cache=False)
    except Exception as exc:
        st.warning(f"映射快照失败：{type(exc).__name__}: {exc}")
        return

    if not snap.get("top_us"):
        st.info("该标的暂无美股主锚。可在 `data/us_ashare_mapping.json` 补充 comps。")
        return

    c1, c2, c3, c4 = st.columns(4)

    def _pct(x):
        return "—" if x is None else f"{float(x) * 100:+.2f}%"

    def _corr(x):
        return "—" if x is None else f"{float(x):+.2f}"

    c1.metric("美股主锚", f"{snap.get('top_us')}", snap.get("top_relation") or "")
    c2.metric("RS 20d", _pct(snap.get("rs_20d")), f"RS5 {_pct(snap.get('rs_5d'))}")
    c3.metric("corr 20d", _corr(snap.get("corr_20d")), f"corr60 {_corr(snap.get('corr_60d'))}")
    c4.metric("β vs 锚", _corr(snap.get("beta_us")), f"重叠 {snap.get('n_overlap') or 0} 日")

    st.caption(
        f"{snap.get('top_us_name') or ''} · w/c={snap.get('top_weight')}/{snap.get('top_confidence')} · "
        f"主题 {', '.join(snap.get('theme_ids') or []) or '—'} · audit-only 不改主分 score_v4"
    )

    briefs = snap.get("comps_brief") or []
    if briefs:
        cols = ["us_ticker", "us_name", "relation", "weight", "confidence", "corr_20d", "corr_60d"]
        st.dataframe(pd.DataFrame(briefs)[cols], hide_index=True, use_container_width=True)

    top_us = snap.get("top_us")
    try:
        cache = load_us_cache([top_us] if top_us else None)
        rets = aligned_returns(ts_code, top_us, lookback=90, cache=cache)
        if rets.empty or len(rets) < 5:
            st.info("重叠交易日不足，暂无法画相关性走势。")
            return
        norm = (1.0 + rets).cumprod()
        norm = norm / norm.iloc[0] * 100.0
        plot_df = norm.rename(columns={"a_ret": "A股(归一)", "us_ret": "美股锚(归一)"}).copy()
        plot_df.index.name = "trade_date"
        plot_df = plot_df.reset_index()

        try:
            import plotly.graph_objects as go

            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=plot_df["trade_date"],
                    y=plot_df["A股(归一)"],
                    name=f"{ts_code}",
                    line=dict(width=2),
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=plot_df["trade_date"],
                    y=plot_df["美股锚(归一)"],
                    name=str(top_us),
                    line=dict(width=2, dash="dot"),
                )
            )
            fig.update_layout(
                height=320,
                margin=dict(l=10, r=10, t=30, b=10),
                title=f"归一化走势对比（共同交易日，起点=100） · corr20={_corr(snap.get('corr_20d'))}",
                legend=dict(orientation="h", yanchor="bottom", y=1.02),
            )
            st.plotly_chart(fig, use_container_width=True)
        except Exception:
            st.line_chart(plot_df.set_index("trade_date")[["A股(归一)", "美股锚(归一)"]], height=300)
        st.caption("相关性按共同日历日日收益计算；A/美休市不同，已做内连接对齐。")
    except Exception as exc:
        st.warning(f"走势对比图失败：{type(exc).__name__}: {exc}")


def render_stock_page(
    *,
    all_scores: pd.DataFrame,
    normalize_query,
    lookup_stock,
) -> None:
    st.caption("左侧选股 · K 线 · 因子与解读（score_v4）")

    watch = _watchlist_options(all_scores)
    watch_codes = [c for c, _ in watch]
    watch_labels = {c: lbl for c, lbl in watch}

    if "stock_selected" not in st.session_state:
        st.session_state.stock_selected = watch_codes[0] if watch_codes else ""

    col_side, col_main = st.columns([1, 4], gap="medium")

    with col_side:
        st.markdown("**自选 / 池内**")
        q = st.text_input("代码或名称", placeholder="688525 / 佰维", key="stock_q")
        if watch_codes:
            pick = st.selectbox(
                "快速切换",
                watch_codes,
                format_func=lambda c: watch_labels.get(c, c),
                key="stock_pick",
            )
            if pick:
                st.session_state.stock_selected = pick
        if q:
            hits = lookup_stock(q, all_scores)
            if not hits.empty:
                st.session_state.stock_selected = str(hits.iloc[0]["ts_code"])
            else:
                code = normalize_query(q)
                from universe import CANDIDATE_TS_CODES, STOCK_NAME_MAP

                if code and code in CANDIDATE_TS_CODES:
                    st.warning("在池内但尚无评分，请先一键分析。")
                    st.session_state.stock_selected = code
                elif code:
                    st.warning("不在池内；可在持仓页保存后自动入池。")
                else:
                    st.warning("未识别代码。")

        sel = st.session_state.stock_selected
        if sel:
            st.markdown(f"当前：**{watch_labels.get(sel, sel)}**")

        lookback = st.select_slider("K 线天数", options=[60, 120, 180, 250], value=120)

    with col_main:
        sel = st.session_state.get("stock_selected", "")
        if not sel:
            st.info("请在左侧输入代码或从列表选择股票。")
            return

        hits = lookup_stock(sel, all_scores)
        if hits.empty and not all_scores.empty:
            hits = all_scores[all_scores["ts_code"].astype(str) == sel]
        if hits.empty:
            from universe import STOCK_NAME_MAP

            name = STOCK_NAME_MAP.get(sel, sel)
            st.warning(f"{sel} {name} — 尚无打分数据，仅展示 K 线（若有行情）。")
            ohlc = load_ohlc(sel, lookback)
            render_candlestick_chart(ohlc, sel, name)
            return

        row = hits.iloc[0]
        ts_code = str(row["ts_code"])
        name = str(row.get("name", "") or ts_code)
        pool_size = len(all_scores) if not all_scores.empty else 0

        render_metric_header(row)
        ohlc = load_ohlc(ts_code, lookback)
        render_candlestick_chart(ohlc, ts_code, name)

        tab_chart, tab_tv, tab_us, tab_factor, tab_expert, tab_ai = st.tabs(
            ["图表说明", "技术指标 (TV)", "美股映射", "因子面板", "专家团队 🧠", "AI 解读"]
        )
        with tab_chart:
            st.markdown(
                "- 深色 K 线 + MA20/MA60 + 成交量\n"
                "- 数据来自 `data/input_data.csv`（与打分同一行情源）\n"
                "- 「技术指标 (TV)」页为振荡+均线汇总，逻辑参考 TradingView\n"
                "- 「美股映射」页：主锚 / RS / 走势相关性（audit-only）"
            )
        with tab_tv:
            render_technicals_panel(ts_code, ohlc)
        with tab_us:
            render_us_peer_panel(ts_code)
        with tab_factor:
            render_factor_panel(row)
        with tab_expert:
            render_expert_panel(row)
        with tab_ai:
            render_ai_panel(
                row,
                pool_size=pool_size,
                normalize_query=normalize_query,
                lookup_stock=lookup_stock,
                all_scores=all_scores,
            )
