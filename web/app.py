# -*- coding: utf-8 -*-
"""
股票 v3 · 本机看板（Streamlit）

主界面 = 持仓驾驶舱（持仓 + 技术面 + 买卖决策同一页）
副页：单股深挖 · 编辑持仓 · 运行链路

  streamlit run web/app.py
  或双击桌面「股票v3看板.command」
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
for _p in (str(ROOT), str(WEB)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

def _load_web_module(module_name: str):
    import importlib.util

    path = WEB / f"{module_name}.py"
    spec = importlib.util.spec_from_file_location(f"stock_factor_web.{module_name}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


try:
    _dh = _load_web_module("data_helpers")
    _holdings_ui = _load_web_module("holdings_ui")
    _runner = _load_web_module("runner")
    _cockpit = _load_web_module("holdings_cockpit")
except Exception as exc:
    raise ImportError(
        "Web 看板模块加载失败。请在 adaptive_factor_search 目录执行：\n"
        "  .venv/bin/pip install -r requirements-web.txt\n"
        f"原始错误: {exc}"
    ) from exc

data_as_of = _dh.data_as_of
extract_md_section = _dh.extract_md_section
latest_recap_path = _dh.latest_recap_path
load_all_scores = _dh.load_all_scores
load_top10 = _dh.load_top10
lookup_stock = _dh.lookup_stock
normalize_query = _dh.normalize_query
top10_display_columns = _dh.top10_display_columns
pipeline_exit_ok = _dh.pipeline_exit_ok
tomorrow_plan_path = _dh.tomorrow_plan_path
RECAP_DISPLAY_SECTIONS = _dh.RECAP_DISPLAY_SECTIONS
RECAP_DISPLAY_SECTIONS_FULL = getattr(_dh, "RECAP_DISPLAY_SECTIONS_FULL", RECAP_DISPLAY_SECTIONS)
load_dual_ranking_csv = _dh.load_dual_ranking_csv
load_dual_ranking_md = _dh.load_dual_ranking_md
dual_ranking_display_columns = _dh.dual_ranking_display_columns
dual_ranking_summary_from_csv = _dh.dual_ranking_summary_from_csv

enrich_for_pnl = _holdings_ui.enrich_for_pnl
holdings_editor_df = _holdings_ui.holdings_editor_df
persist_holdings_editor = _holdings_ui.persist_holdings_editor
pnl_summary_df = _holdings_ui.pnl_summary_df
run_full_chain = _runner.run_full_chain
build_holdings_cockpit = _cockpit.build_holdings_cockpit
decision_color = _cockpit.decision_color


def _render_recap_sections(md: str, headings: tuple[str, ...]) -> None:
    for title in headings:
        sec = extract_md_section(md, title)
        if sec:
            st.markdown(f"**{title}**")
            st.markdown(sec)


def _render_dual_ranking_block() -> None:
    dr = load_dual_ranking_csv()
    if dr.empty:
        st.info("尚无主榜/副榜。请到「运行」页执行完整链路。")
        return
    summary = dual_ranking_summary_from_csv(dr)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("强共识", summary.get("overlap", "—"))
    c2.metric("baseline-only", summary.get("baseline_only", "—"))
    c3.metric("breakout-only", summary.get("breakout_only", "—"))
    c4.metric("宏观", f"{summary.get('macro_regime_flag', '—')}")
    cols = dual_ranking_display_columns(dr)
    tabs = st.tabs(["强共识", "Breakout-only", "Baseline-only"])
    with tabs[0]:
        sub = dr[dr["section"] == "intersection"] if "section" in dr.columns else dr.iloc[0:0]
        st.dataframe(sub[cols], width="stretch", hide_index=True)
    with tabs[1]:
        sub = dr[dr["section"] == "breakout_only"] if "section" in dr.columns else dr.iloc[0:0]
        st.dataframe(sub[cols], width="stretch", hide_index=True)
    with tabs[2]:
        sub = dr[dr["section"] == "baseline_only"] if "section" in dr.columns else dr.iloc[0:0]
        st.dataframe(sub[cols], width="stretch", hide_index=True)


def _render_top10_block() -> None:
    top = load_top10()
    if top.empty:
        st.info("Top10 为空（可能 soft risk-off 停新开，或尚未跑 signal_demo）。")
        return
    st.dataframe(top[top10_display_columns(top)], width="stretch", hide_index=True)


def _render_cockpit_page() -> None:
    try:
        data = build_holdings_cockpit()
    except Exception as exc:
        st.error(f"持仓驾驶舱加载失败：{exc}")
        st.exception(exc)
        return

    as_of = data["as_of"]
    pnl = data["pnl"]
    counts = data["counts"]
    table = data["table"]
    detail_map = data["detail_map"]

    # —— 顶栏状态 ——
    st.markdown(f"**组合基调**：{data.get('tone') or '—'}")
    crisis_txt = data["crisis_level"]
    soft_txt = data["soft_severity"]
    if data.get("soft_skip"):
        soft_txt = f"{soft_txt} · 停新开"
    elif data.get("soft_active"):
        soft_txt = f"{soft_txt} · 防守"
    st.caption(
        f"基准日 {as_of} · 危机 {crisis_txt} · soft {soft_txt} · "
        f"决策 = V3仓位建议 ⊕ TradingView技术面（已按回溯权重）"
    )

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("卖出", counts.get("卖出", 0))
    m2.metric("减仓", counts.get("减仓", 0))
    m3.metric("观望", counts.get("观望", 0))
    m4.metric("持有", counts.get("持有", 0))
    m5.metric("可加", counts.get("可加", 0))
    if pnl.get("market_total") is not None:
        m6.metric(
            "浮盈",
            f"{pnl.get('pnl_amt_total', 0):,.0f}",
            f"{(pnl.get('pnl_pct_total') or 0) * 100:.1f}%",
        )
    else:
        m6.metric("市值", f"{pnl.get('cost_total', 0):,.0f}")

    if data.get("block_add") or data.get("soft_active") or data.get("crisis_active"):
        st.warning(
            f"当前 {crisis_txt} / soft={data['soft_severity']}："
            "看板不会给出「可加」；新开与加仓一律禁止，优先处理卖出/减仓。"
        )

    # 持仓美股映射（首页可见）
    try:
        from holdings_daily_focus import format_holdings_us_mapping_section
        with st.expander("持仓美股映射（代码 + 中文名 / RS / 相关）", expanded=True):
            st.markdown(format_holdings_us_mapping_section())
    except Exception as exc:
        st.caption(f"美股映射暂不可用：{exc}")

    st.subheader("持仓一览 · 技术面与操作")
    if table.empty:
        st.info("暂无持仓。请到「编辑持仓」页录入，或检查 data/holdings.json。")
        return

    show_cols = [
        "决策", "代码", "名称", "股数", "现价", "成本", "浮盈%", "仓位%",
        "score_v3", "排名", "象限", "技术面", "买/中/卖", "RSI", "MACD柱", "均线",
        "V3建议", "仓位动作", "理由",
    ]
    show_cols = [c for c in show_cols if c in table.columns]
    st.dataframe(table[show_cols], width="stretch", hide_index=True, height=min(520, 48 + 36 * len(table)))

    # —— 按决策分组速览 ——
    for label in ("卖出", "减仓", "观望", "持有", "可加"):
        sub = table[table["决策"] == label]
        if sub.empty:
            continue
        with st.expander(f"{decision_color(label)} {label}（{len(sub)}）", expanded=(label in ("卖出", "减仓"))):
            for _, r in sub.iterrows():
                st.markdown(
                    f"**{r['名称']}** `{r['代码']}` · "
                    f"技术面 **{r['技术面']}**（{r['买/中/卖']}）· "
                    f"RSI {r['RSI']} · {r['均线']} · "
                    f"{r['理由']}"
                )

    st.divider()
    st.subheader("个股技术细节")
    codes = [str(r["代码"]) for _, r in table.iterrows()]
    labels = {f"{r['名称']} ({r['代码']}) · {r['决策']}": str(r["代码"]) for _, r in table.iterrows()}
    pick_label = st.selectbox("选择持仓查看 K 线与完整技术指标", options=list(labels.keys()))
    sel = labels[pick_label]
    detail = detail_map.get(sel) or {}
    tv = detail.get("tv") or {}
    report = tv.get("report")

    c_a, c_b = st.columns([1.2, 1])
    with c_a:
        st.markdown(
            f"### {decision_color(detail.get('decision', ''))} "
            f"{detail.get('decision', '—')} · {detail.get('why', '')}"
        )
        adv = detail.get("advice") or {}
        h = detail.get("holding") or {}
        st.write(
            f"V3：**{adv.get('v3_action', '—')}** · "
            f"仓位动作：**{adv.get('held_action', '—')}** · "
            f"状态：{adv.get('status', '—')} · "
            f"象限：{h.get('quadrant', '—')}"
        )
        if report is not None:
            ov = report.overall
            o1, o2, o3 = st.columns(3)
            o1.metric("综合技术", ov.rating_zh)
            o2.metric("振荡器", report.oscillators.rating_zh)
            o3.metric("均线", report.moving_averages.rating_zh)
            st.caption(
                f"买 {ov.buy} / 中立 {ov.neutral} / 卖 {ov.sell} · "
                f"收盘 {report.close} · {report.as_of}"
            )
            t1, t2 = st.tabs(["振荡指标", "均线"])
            with t1:
                osc_df = pd.DataFrame(
                    [{"指标": x.name, "数值": x.value, "信号": x.action_zh} for x in report.oscillators.rows]
                )
                st.dataframe(osc_df, width="stretch", hide_index=True, height=280)
            with t2:
                ma_df = pd.DataFrame(
                    [{"指标": x.name, "数值": x.value, "信号": x.action_zh} for x in report.moving_averages.rows]
                )
                st.dataframe(ma_df, width="stretch", hide_index=True, height=280)
        else:
            st.caption("技术指标不足（行情过短或缺失）")

    with c_b:
        try:
            _stock_ui = _load_web_module("stock_detail_ui")
            ohlc = _stock_ui.load_ohlc(sel, 120)
            name = (detail.get("holding") or {}).get("name") or sel
            if ohlc is not None and not ohlc.empty:
                _stock_ui.render_candlestick_chart(ohlc, sel, name)
            else:
                st.caption("无 K 线数据")
        except Exception as exc:
            st.warning(f"K 线加载失败：{exc}")

    st.divider()
    with st.expander("市场 Top10 · Dual Ranking · 砸后拉 · 复盘 / 明日计划"):
        st.markdown("##### 短线 Top10")
        _render_top10_block()
        st.markdown("##### 砸后拉扫描（大资金介入代理）")
        try:
            dump_files = sorted((ROOT / "output").glob("scanner_dump_rally_????????.md"), reverse=True)
            if dump_files:
                st.markdown(dump_files[0].read_text(encoding="utf-8"))
                st.caption(f"来源 `{dump_files[0].name}` · 重跑：`python scanner_dump_rally.py`")
            else:
                st.info("尚无砸后拉结果。运行页或：`python scanner_dump_rally.py`")
        except Exception as exc:
            st.warning(f"砸后拉加载失败：{exc}")
        st.markdown("##### 主副榜")
        _render_dual_ranking_block()
        recap_p = latest_recap_path()
        if recap_p and recap_p.exists():
            st.markdown(f"##### 复盘 `{recap_p.name}`")
            md = recap_p.read_text(encoding="utf-8")
            # 新格式 daily_recap 可能没有旧 section 标题，整文展示
            if any(extract_md_section(md, t) for t in RECAP_DISPLAY_SECTIONS):
                _render_recap_sections(md, RECAP_DISPLAY_SECTIONS)
            else:
                st.markdown(md)
        plan_p = tomorrow_plan_path()
        if plan_p.exists():
            st.markdown("##### 明日持仓计划")
            st.markdown(plan_p.read_text(encoding="utf-8"))


st.set_page_config(
    page_title="股票 v3 驾驶舱",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)

all_scores = load_all_scores()
as_of = data_as_of(all_scores)

st.title("股票 v3 · 持仓驾驶舱")
st.caption(f"打分基准 {as_of} · 持仓 / 技术面 / 买卖决策同一页")

with st.sidebar:
    if not all_scores.empty and "score_eligible_new" in all_scores.columns:
        n = int(all_scores["score_eligible_new"].sum())
        st.write(f"可评分 {n}/{len(all_scores)}")
    if st.button("刷新数据", type="primary"):
        st.cache_data.clear() if hasattr(st, "cache_data") else None
        st.rerun()

tab_cockpit, tab_stock, tab_edit, tab_run = st.tabs(
    ["持仓决策", "单股深挖", "编辑持仓", "运行"]
)

with tab_cockpit:
    _render_cockpit_page()

with tab_stock:
    _stock_ui = _load_web_module("stock_detail_ui")
    _stock_ui.render_stock_page(
        all_scores=all_scores,
        normalize_query=normalize_query,
        lookup_stock=lookup_stock,
    )

with tab_edit:
    st.caption("保存到 `data/holdings.json`；股数 0 = 已卖出。")
    edited = st.data_editor(
        holdings_editor_df(), num_rows="dynamic", width="stretch", key="holdings_editor"
    )
    c1, c2 = st.columns(2)
    with c1:
        if st.button("保存持仓", type="primary"):
            rows, added_pool = persist_holdings_editor(edited)
            st.success(f"已保存 {len(rows)} 只")
            if added_pool:
                st.info("新入池请到「运行」页补行情与打分。")
            st.rerun()
    with c2:
        if st.button("刷新盈亏"):
            persist_holdings_editor(edited)
            st.rerun()
    try:
        _, pnl = enrich_for_pnl()
        c1, c2, c3 = st.columns(3)
        c1.metric("成本", f"{pnl['cost_total']:,.0f}")
        if pnl.get("market_total") is not None:
            c2.metric("市值", f"{pnl['market_total']:,.0f}")
            c3.metric(
                "浮盈",
                f"{pnl['pnl_amt_total']:,.0f}",
                f"{(pnl['pnl_pct_total'] or 0) * 100:.2f}%",
            )
        st.dataframe(pnl_summary_df(pnl), width="stretch", hide_index=True)
    except Exception as exc:
        st.error(f"盈亏计算失败：{exc}")

with tab_run:
    st.subheader("完整链路")
    st.caption("下载 → 因子 → score_v3 → Dual Ranking → 复盘 → 明日计划")
    skip_dl = st.checkbox("跳过行情下载", value=True)
    if "pipeline_log" not in st.session_state:
        st.session_state.pipeline_log = []

    if st.button("开始运行", type="primary"):
        lines: list[str] = []
        log_live = st.empty()
        with st.spinner("运行中…"):
            for line in run_full_chain(skip_download=skip_dl):
                lines.append(line)
                if len(lines) % 8 == 0:
                    log_live.code("\n".join(lines[-40:]))
        st.session_state.pipeline_log = lines
        st.session_state.pipeline_ok = pipeline_exit_ok(lines)
        log_live.code("\n".join(lines[-80:]))

    st.subheader("砸后拉扫描")
    st.caption("盘中先砸→带量收回；有分钟线则给出收回时刻。`python scanner_dump_rally.py`")
    if st.button("运行砸后拉扫描"):
        import subprocess

        with st.spinner("扫描中…"):
            r = subprocess.run(
                [sys.executable, str(ROOT / "scanner_dump_rally.py")],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
            )
        st.code((r.stdout or "") + (r.stderr or ""))
        dump_files = sorted((ROOT / "output").glob("scanner_dump_rally_????????.md"), reverse=True)
        if dump_files:
            st.markdown(dump_files[0].read_text(encoding="utf-8"))

    if st.session_state.pipeline_log:
        ok = st.session_state.get("pipeline_ok", False)
        with st.expander("运行日志", expanded=not ok):
            st.code("\n".join(st.session_state.pipeline_log[-120:]))
        if ok:
            st.success("完成。请回到「持仓决策」查看。")
            st.subheader("最新 Top10")
            _render_top10_block()
        else:
            st.warning("部分步骤失败，请查看日志。")
