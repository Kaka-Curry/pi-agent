# -*- coding: utf-8 -*-
"""短线风险提示模块：基于技术指标的持仓/全池风险标记。"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent


def _latest_expert_panel() -> Path:
    """取最新生成的 expert_panel_*.csv（避免硬编码过期日期）。"""
    cands = sorted((ROOT / "output").glob("expert_panel_*.csv"))
    return cands[-1] if cands else ROOT / "output" / "expert_panel_20260605.csv"


EXPERT_CSV = _latest_expert_panel()


def _risk_level(
    ret_1d: float,
    bias_ma20: float,
    bias_ma60: float,
    ret_60d: float,
    consensus_stars: str,
) -> tuple[str, str, str]:
    """
    根据技术指标返回 (风险等级, 图标, 描述)
    
    风险等级: 🔴高危 / 🟡关注 / 🟢正常
    
    判断规则：
    - 🔴高危：单日跌停(-10%附近) 或 MA20偏离<-8%且60日涨幅>50%(高位深回调)
    - 🟡关注：MA20偏离<-5% 或 放量跌>5%
    - 🟢正常：其余
    """
    is_high_consensus = consensus_stars in ("★★★★★", "★★★★")
    is_low_consensus = consensus_stars in ("★★", "★")
    
    # 🔴高危 -> 红色警告
    if ret_1d <= -8.0:
        # 跌停/近跌停
        if is_high_consensus:
            return "🔴高危", "🔴", f"跌停({ret_1d:.1f}%)，强势股急跌，关注次日是否缩量企稳"
        else:
            return "🔴高危", "🔴", f"跌停({ret_1d:.1f}%)，趋势偏弱，暂不急于抄底"
    if bias_ma20 <= -8.0 and ret_60d > 50:
        return "🔴高危", "🔴", f"高位大幅回调(MA20偏离{bias_ma20:.1f}%)，注意趋势是否破坏"
    if bias_ma20 <= -8.0 and bias_ma60 <= -3.0:
        return "🔴高危", "🔴", f"MA20与MA60双双跌破，趋势转弱信号"
    
    # 🟡关注 -> 黄色预警
    if bias_ma20 <= -5.0:
        return "🟡关注", "🟡", f"MA20下{bias_ma20:.1f}%，接近止损参考位，留意反弹力度"
    if ret_1d <= -5.0:
        return "🟡关注", "🟡", f"单日跌幅{ret_1d:.1f}%，观察是否为板块共振回调"
    if bias_ma20 > 8.0 and ret_60d > 80:
        return "🟡关注", "🟡", f"涨幅巨大(bias_ma20+{bias_ma20:.1f}%)，追高注意波动风险"
    
    # 趋势背离：60日涨很多但MA20已转负
    if ret_60d > 50 and bias_ma20 < -3.0:
        return "🟡关注", "🟡", f"长线强势但短线回调(bias_ma20={bias_ma20:.1f}%)，等待回踩确认"
    
    return "🟢正常", "🟢", "技术面正常，无显著风险信号"


def compute_risk_for_ts_code(ts_code: str) -> dict | None:
    """查单只股票的短线风险。"""
    df_sig = _load_signal()
    df_exp = _load_expert()
    if df_sig is None:
        return None
    
    row = df_sig[df_sig["ts_code"] == ts_code]
    if row.empty:
        return None
    
    r = row.iloc[0]
    stars = ""
    if df_exp is not None:
        er = df_exp[df_exp["ts_code"] == ts_code]
        if not er.empty:
            stars = str(er.iloc[0].get("consensus_stars", ""))
    
    ret_1d = float(r.get("ret_1d", 0)) * 100  # 转百分比
    bias_ma20 = float(r.get("bias_ma20", 0)) * 100
    bias_ma60 = float(r.get("bias_ma60", 0)) * 100
    ret_60d = float(r.get("ret_60d", 0)) * 100
    
    level, icon, desc = _risk_level(ret_1d, bias_ma20, bias_ma60, ret_60d, stars)
    return {
        "ts_code": ts_code,
        "name": str(r.get("name", "")),
        "risk_level": level,
        "risk_icon": icon,
        "risk_desc": desc,
        "ret_1d_pct": ret_1d,
        "bias_ma20_pct": bias_ma20,
        "ret_60d_pct": ret_60d,
    }


def _load_signal() -> pd.DataFrame | None:
    path = ROOT / "output" / "signal_demo_all.csv"
    if not path.exists():
        return None
    return pd.read_csv(path)


def _load_expert() -> pd.DataFrame | None:
    if not EXPERT_CSV.exists():
        return None
    return pd.read_csv(EXPERT_CSV)


def get_all_risk_assessment() -> pd.DataFrame:
    """
    返回全池股票的短线风险评估DataFrame。
    列：ts_code, name, risk_level, risk_icon, risk_desc, ret_1d_pct, bias_ma20_pct
    """
    df_sig = _load_signal()
    if df_sig is None:
        return pd.DataFrame()
    
    df_exp = _load_expert()
    rows = []
    for _, r in df_sig.iterrows():
        ts_code = str(r.get("ts_code", ""))
        if not ts_code.endswith((".SZ", ".SH")):
            continue
        
        stars = ""
        if df_exp is not None:
            er = df_exp[df_exp["ts_code"] == ts_code]
            if not er.empty:
                stars = str(er.iloc[0].get("consensus_stars", ""))
        
        ret_1d = float(r.get("ret_1d", 0)) * 100
        bias_ma20 = float(r.get("bias_ma20", 0)) * 100
        bias_ma60 = float(r.get("bias_ma60", 0)) * 100
        ret_60d = float(r.get("ret_60d", 0)) * 100
        
        level, icon, desc = _risk_level(ret_1d, bias_ma20, bias_ma60, ret_60d, stars)
        rows.append({
            "ts_code": ts_code,
            "name": str(r.get("name", "")),
            "risk_level": level,
            "risk_icon": icon,
            "risk_desc": desc,
            "ret_1d_pct": ret_1d,
            "bias_ma20_pct": bias_ma20,
            "ret_60d_pct": ret_60d,
        })
    
    df = pd.DataFrame(rows)
    # 按风险等级排序：高危→关注→正常
    order = {"🔴高危": 0, "🟡关注": 1, "🟢正常": 2}
    df["_sort_key"] = df["risk_level"].map(order).fillna(9)
    return df.sort_values("_sort_key").drop(columns=["_sort_key"])


def render_risk_banner(risk_info: dict | None = None) -> None:
    """在单股页展示短线风险横幅"""
    if risk_info is None:
        return
    
    level = risk_info.get("risk_level", "")
    icon = risk_info.get("risk_icon", "")
    desc = risk_info.get("risk_desc", "")
    name = risk_info.get("name", "")
    
    colors = {
        "🔴高危": ("#3a1a1a", "#ff4444"),
        "🟡关注": ("#3a3a1a", "#ffcc00"),
        "🟢正常": ("#1a2a1a", "#00cc66"),
    }
    bg, border = colors.get(level, ("#222", "#666"))
    
    st.markdown(
        f"<div style='padding:8px 12px;border-radius:6px;background:{bg};"
        f"border-left:4px solid {border};margin-bottom:8px'>"
        f"<strong>{icon} 短线风险：{level}</strong> "
        f"<span style='color:#ccc'>| {name} | {desc}</span>"
        f"</div>",
        unsafe_allow_html=True,
    )


def render_risk_section(holdings: list[dict] | None = None) -> None:
    """在今日总览中展示短线风险预警板块"""
    st.subheader("🔔 短线风险预警")
    
    all_risk = get_all_risk_assessment()
    if all_risk.empty:
        st.info("暂无数据，请先运行一键分析。")
        return
    
    # 高危和关注分别展示
    high_risk = all_risk[all_risk["risk_level"] == "🔴高危"]
    watch_risk = all_risk[all_risk["risk_level"] == "🟡关注"]
    
    if not high_risk.empty:
        st.markdown("**🔴 高危信号**")
        for _, r in high_risk.iterrows():
            st.markdown(
                f"- **{r['name']}** ({r['ts_code']}) — {r['risk_desc']}  "
                f"<span style='color:#999'>日内{r['ret_1d_pct']:.1f}% | "
                f"MA20偏离{r['bias_ma20_pct']:.1f}%</span>",
                unsafe_allow_html=True,
            )
    
    if not watch_risk.empty:
        st.markdown("**🟡 关注信号**")
        show = watch_risk.head(10)
        for _, r in show.iterrows():
            st.markdown(
                f"- **{r['name']}** ({r['ts_code']}) — {r['risk_desc']}",
                unsafe_allow_html=True,
            )
        if len(watch_risk) > 10:
            st.caption(f"…还有 {len(watch_risk) - 10} 只🟡关注标的，详见单股查询。")
    
    # 专注仓位统计
    if not high_risk.empty:
        st.markdown("---")
        st.warning(f"当前有 **{len(high_risk)}** 只股票出现🔴高危信号，其中包含持仓股的请重点关注操作建议。")
