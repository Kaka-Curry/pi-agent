# -*- coding: utf-8 -*-
"""单股页：三套技术因子/指标有效性分析 + 「该信谁」总结。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring_config import V2_WEIGHT_DEFAULTS

PROFILE_CSV = ROOT / "output" / "stock_factor_profile.csv"
WEEKLY_FACTOR_CSV = ROOT / "output" / "factor_weekly_feedback.csv"
RECO_LOG_CSV = ROOT / "output" / "reco_performance_log.csv"
STOCK_FACTOR_MIN_SAMPLE = 8

FACTOR_FEEDBACK_NAMES = [
    "ret_60d",
    "bias_ma20",
    "vol_20d",
    "vol_60d",
    "vol_ratio_5_20",
    "score_pullback_20",
    "score_trend_60",
]
FACTOR_LABEL_CN = {
    "ret_60d": "60日收益",
    "bias_ma20": "MA20乖离",
    "vol_20d": "20日波动",
    "vol_60d": "60日波动",
    "vol_ratio_5_20": "量比5/20",
    "score_pullback_20": "回踩附加",
    "score_trend_60": "趋势60",
}

WEEKLY_FACTOR_HINTS: dict[str, dict[str, str]] = {
    "bias_ma20": {
        "positive": "乖离率有效：低位买/高位卖与 3 日收益正相关（±2% 原则）",
        "negative": "乖离与收益反向，注意均值回归",
        "mixed": "乖离方向不稳定，宜结合价位",
    },
    "ret_60d": {
        "positive": "动量有效：涨幅高者后续仍强",
        "negative": "逆转：60 日涨幅越高越不利，追高风险",
        "mixed": "动量信号混杂",
    },
    "vol_20d": {
        "positive": "高波动票后续更强（罕见环境）",
        "negative": "高波动票近日更易跌，低波动抗跌",
        "mixed": "波动因子方向不明",
    },
    "vol_60d": {
        "positive": "长期波动大者后续偏强",
        "negative": "长期波动大是风险信号",
        "mixed": "长期波动方向不明",
    },
    "vol_ratio_5_20": {
        "positive": "量比放大与收益正相关",
        "negative": "量比放大后回落",
        "mixed": "量比差，方向不明确",
    },
    "score_pullback_20": {
        "positive": "回踩位企稳，附加分有效",
        "negative": "回踩分高反而跌更深，位未企稳",
        "mixed": "回踩附加几乎不起作用",
    },
    "score_trend_60": {
        "positive": "趋势 60 分与收益同向",
        "negative": "趋势分高反而弱",
        "mixed": "趋势评分几乎失效",
    },
}

TRUSTED_POOL_INDICATORS = ("MACD_Trend", "AO", "Aroon", "MACD", "WilliamsR", "Momentum")
AVOID_POOL_INDICATORS = ("KDJ_K", "ADX", "StochRSI")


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


def _fmt_corr(v: Any) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        return f"{float(v):+.2f}"
    except (TypeError, ValueError):
        return "—"


def _fmt_spread_pct(v: Any) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        return f"{float(v) * 100:+.2f}%"
    except (TypeError, ValueError):
        return "—"


def _direction_icon(tag: str) -> str:
    if tag == "positive":
        return "✅ 正向"
    if tag == "negative":
        return "❌ 负向"
    if tag == "mixed":
        return "🔀 混合"
    if tag == "insufficient_sample":
        return "— 样本不足"
    return tag or "—"


def _confidence_stars(conf: str) -> str:
    return {"high": "⭐⭐⭐", "mid": "⭐⭐", "low": "⭐"}.get(str(conf), "⭐")


def _indicator_trust_stars(acc: float, n: int) -> str:
    if n >= 50 and acc >= 85:
        return "⭐⭐⭐⭐⭐"
    if n >= 50 and acc >= 70:
        return "⭐⭐⭐⭐"
    if n >= 30 and acc >= 60:
        return "⭐⭐⭐"
    if acc >= 50:
        return "⭐⭐"
    if acc >= 35:
        return "⭐"
    return "❌"


def _weekly_hint(fname: str, tag: str) -> str:
    hints = WEEKLY_FACTOR_HINTS.get(fname, {})
    return hints.get(tag, hints.get("mixed", "—"))


@st.cache_data(ttl=120)
def load_stock_factor_profile_df() -> pd.DataFrame:
    if not PROFILE_CSV.exists():
        return pd.DataFrame()
    return pd.read_csv(PROFILE_CSV)


@st.cache_data(ttl=120)
def load_weekly_factor_feedback_df() -> pd.DataFrame:
    if not WEEKLY_FACTOR_CSV.exists():
        return pd.DataFrame()
    return pd.read_csv(WEEKLY_FACTOR_CSV)


@st.cache_data(ttl=120)
def load_reco_performance_log_df() -> pd.DataFrame:
    if not RECO_LOG_CSV.exists():
        return pd.DataFrame()
    return pd.read_csv(RECO_LOG_CSV)


@st.cache_data(ttl=300)
def load_pool_indicator_accuracy() -> pd.DataFrame:
    try:
        from technicals_recap import compute_indicator_cumulative_accuracy

        return compute_indicator_cumulative_accuracy()
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def load_stock_indicator_accuracy() -> pd.DataFrame:
    try:
        from technicals_recap import compute_stock_indicator_accuracy

        return compute_stock_indicator_accuracy()
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=300)
def load_overall_rating_accuracy() -> dict[str, Any]:
    tech_dir = ROOT / "output" / "technicals"
    val_files = sorted(tech_dir.glob("technicals_validation_????????.csv"))
    if not val_files:
        return {}
    buy_ok = buy_tot = sell_ok = sell_tot = 0
    for fpath in val_files:
        df = pd.read_csv(fpath)
        if "overall_rating" not in df.columns:
            continue
        for _, row in df.iterrows():
            rating = str(row.get("overall_rating", ""))
            ok = bool(row.get("correct", False))
            if "买入" in rating:
                buy_tot += 1
                if ok:
                    buy_ok += 1
            elif "卖出" in rating:
                sell_tot += 1
                if ok:
                    sell_ok += 1
    total = buy_tot + sell_tot
    correct = buy_ok + sell_ok
    return {
        "overall_pct": round(correct / total * 100, 1) if total else None,
        "buy_n": buy_tot,
        "buy_ok": buy_ok,
        "sell_n": sell_tot,
        "sell_ok": sell_ok,
        "total_n": total,
    }


def _reco_summary_for_stock(ts_code: str) -> dict[str, Any]:
    log = load_reco_performance_log_df()
    if log.empty or "ts_code" not in log.columns:
        return {}
    sub = log[log["ts_code"].astype(str) == ts_code]
    if sub.empty:
        return {}
    out: dict[str, Any] = {"n": len(sub)}
    if "ret_3d" in sub.columns:
        r3 = pd.to_numeric(sub["ret_3d"], errors="coerce")
        out["mean_ret_3d"] = float(r3.mean()) if r3.notna().any() else None
    if "hit_3d" in sub.columns:
        h = pd.to_numeric(sub["hit_3d"], errors="coerce")
        out["hit_3d_rate"] = float(h.mean()) if h.notna().any() else None
    if "reco_date" in sub.columns:
        out["obs_days"] = int(sub["reco_date"].nunique())
    return out


def _weekly_core_conclusion(weekly: pd.DataFrame) -> str:
    if weekly.empty or "direction_tag_recent" not in weekly.columns:
        return ""
    pos = weekly[weekly["direction_tag_recent"] == "positive"]["factor_name"].tolist()
    neg = weekly[weekly["direction_tag_recent"] == "negative"]["factor_name"].tolist()
    n_pos, n_neg = len(pos), len(neg)
    trend_w = V2_WEIGHT_DEFAULTS.get("trend", 0.40)
    parts = [f"近窗口 **{n_pos}** 个因子正向、**{n_neg}** 个负向/混合。"]
    if pos == ["bias_ma20"] or (n_pos == 1 and "bias_ma20" in pos):
        parts.append("当前环境下 **bias_ma20** 几乎是唯一可靠正向因子。")
    heavy_neg = [f for f in ("ret_60d", "score_pullback_20") if f in neg]
    if heavy_neg:
        names = "、".join(FACTOR_LABEL_CN.get(f, f) for f in heavy_neg)
        parts.append(
            f"权重最高的 trend（≈{trend_w:.0%}）对应 **ret_60d** 等与 **{names}** "
            f"在反向工作，可解释高分票近期跑输。"
        )
    return " ".join(parts)


def render_weekly_factor_section() -> None:
    st.markdown("#### 📉 一、因子周度反馈（全池截面因子）")
    weekly = load_weekly_factor_feedback_df()
    if weekly.empty:
        st.warning("暂无 `factor_weekly_feedback.csv`，请先运行因子反馈引擎。")
        return

    w0 = weekly.iloc[0]
    win = ""
    if "window_start" in weekly.columns and "window_end" in weekly.columns:
        win = f"{w0.get('window_start', '')} ~ {w0.get('window_end', '')}"
    n_sample = _fmt_num(w0.get("sample_count"), 0)
    wd = w0.get("window_days", "")
    st.caption(
        f"数据来源：`factor_weekly_feedback.csv`"
        + (f" · 近 {wd} 日窗口 {win}" if win else "")
        + (f" · n={n_sample} 样本" if n_sample != "—" else "")
    )

    rows = []
    for _, wr in weekly.iterrows():
        fname = str(wr.get("factor_name", ""))
        tag = str(wr.get("direction_tag_recent", wr.get("direction_tag", "")))
        conf = str(wr.get("confidence_tag", "low"))
        rows.append(
            {
                "因子": FACTOR_LABEL_CN.get(fname, fname),
                "方向": _direction_icon(tag),
                "corr_3d": _fmt_corr(wr.get("corr_3d")),
                "spread_ret_3d": _fmt_spread_pct(wr.get("spread_ret_3d")),
                "信任度": _confidence_stars(conf),
                "解读": _weekly_hint(fname, tag),
            }
        )
    st.dataframe(pd.DataFrame(rows, dtype=str), width="stretch", hide_index=True)

    conclusion = _weekly_core_conclusion(weekly)
    if conclusion:
        st.markdown("**核心结论**")
        st.info(conclusion)


def render_indicator_section(ts_code: str) -> None:
    st.markdown("#### 📊 二、技术指标有效性（13 子指标逐日验证）")
    overall = load_overall_rating_accuracy()
    pool = load_pool_indicator_accuracy()
    if pool.empty:
        st.warning("暂无 `technicals_validation_*.csv`，无法计算子指标历史正确率。")
        return

    if overall.get("overall_pct") is not None:
        st.caption(
            f"汇总评级整体正确率 **{overall['overall_pct']}%** "
            f"（买入 {overall['buy_ok']}/{overall['buy_n']} · "
            f"卖出 {overall['sell_ok']}/{overall['sell_n']}）· "
            f"子指标为逐信号统计，与汇总评级分开看"
        )
    else:
        st.caption("数据来源：`output/technicals/technicals_validation_*.csv` 跨日累积")

    pool = pool.sort_values("accuracy_pct", ascending=False).reset_index(drop=True)
    pool_rows = []
    for rank, (_, r) in enumerate(pool.iterrows(), start=1):
        acc = float(r["accuracy_pct"])
        n = int(r["total_signals"])
        ind = str(r["indicator"])
        medal = ""
        if rank == 1:
            medal = "🥇 "
        elif rank == 2:
            medal = "🥈 "
        elif rank == 3:
            medal = "🥉 "
        pool_rows.append(
            {
                "排名": rank,
                "指标": f"{medal}{ind}",
                "总信号": n,
                "正确率": f"{acc:.1f}%",
                "净胜分": int(r["net_score"]),
                "可信度": _indicator_trust_stars(acc, n),
            }
        )
    st.dataframe(pd.DataFrame(pool_rows, dtype=str), width="stretch", hide_index=True)

    top = pool[(pool["accuracy_pct"] >= 70) & (pool["total_signals"] >= 30)]
    if not top.empty:
        names = "、".join(top["indicator"].astype(str).tolist()[:5])
        st.success(f"可靠信号（正确率≥70% 且样本≥30）：**{names}**")

    bad = pool[(pool["accuracy_pct"] < 35) & (pool["total_signals"] >= 20)]
    if not bad.empty:
        names = "、".join(bad["indicator"].astype(str).tolist())
        st.error(f"疑似反向指标（正确率<35%）：**{names}**")

    stk_all = load_stock_indicator_accuracy()
    stk = stk_all[stk_all["ts_code"].astype(str) == ts_code] if not stk_all.empty else pd.DataFrame()
    if not stk.empty:
        st.markdown("**该股子指标历史**（样本偏少时仅作参考）")
        stk = stk.sort_values("accuracy_pct", ascending=False)
        srows = []
        for _, r in stk.iterrows():
            acc = float(r["accuracy_pct"])
            n = int(r["total_signals"])
            srows.append(
                {
                    "指标": r["indicator"],
                    "信号数": n,
                    "正确率": f"{acc:.1f}%",
                    "均次日涨跌%": _fmt_num(r.get("avg_return"), 2),
                    "可信度": _indicator_trust_stars(acc, n),
                }
            )
        st.dataframe(pd.DataFrame(srows, dtype=str), width="stretch", hide_index=True)
    else:
        st.caption("该股暂无足够子指标验证样本。")


def render_stock_profile_section(ts_code: str, row: pd.Series, stock_name: str) -> None:
    st.markdown("#### 🔍 三、个股级别因子有效性")
    prof = load_stock_factor_profile_df()
    reco = _reco_summary_for_stock(ts_code)

    if not prof.empty:
        mid_plus = prof[prof["confidence_tag"].isin(["mid", "high"])]
        st.caption(
            f"数据来源：`stock_factor_profile.csv` · "
            f"全库 {len(prof)} 条 · mid+ 置信 {len(mid_plus)} 条（"
            f"{len(mid_plus) / max(len(prof), 1) * 100:.0f}%）"
        )
    else:
        st.caption("数据来源：`stock_factor_profile.csv`")

    obs = reco.get("obs_days") or reco.get("n")
    if obs:
        st.markdown(f"**{stock_name}（{ts_code}）** — Top10 观测约 **{obs}** 次")

    stock_prof = (
        prof[prof["ts_code"].astype(str) == ts_code].copy()
        if not prof.empty and "ts_code" in prof.columns
        else pd.DataFrame()
    )
    if stock_prof.empty:
        st.info(
            f"尚无 {ts_code} 因子画像：需多次进入 Top10（样本≥{STOCK_FACTOR_MIN_SAMPLE} 才下结论）。"
        )
        return

    prof_by_name = {str(r["factor_name"]): r for _, r in stock_prof.iterrows()}
    max_sample = max(int(prof_by_name[f].get("sample_count", 0)) for f in prof_by_name)
    has_mid = any(str(prof_by_name[f].get("confidence_tag", "")) in ("mid", "high") for f in prof_by_name)

    if not has_mid:
        st.warning(
            f"当前样本最多 **{max_sample}** 次，均未达 mid 置信；"
            f"下表 corr / spread 可作弱参考。"
        )

    srows = []
    for fname in FACTOR_FEEDBACK_NAMES:
        pr = prof_by_name.get(fname)
        if pr is None:
            continue
        tag = str(pr.get("direction_tag", ""))
        conf = str(pr.get("confidence_tag", ""))
        cur = row.get(fname) if fname in row.index else None
        srows.append(
            {
                "因子": FACTOR_LABEL_CN.get(fname, fname),
                "方向": _direction_icon(tag),
                "corr_3d": _fmt_corr(pr.get("corr_3d")),
                "spread_3d": _fmt_spread_pct(pr.get("spread_ret_3d")),
                "置信": _confidence_stars(conf),
                "样本": _fmt_num(pr.get("sample_count"), 0),
                "当前值": _fmt_num(cur) if cur is not None else "—",
            }
        )
    if srows:
        st.dataframe(pd.DataFrame(srows, dtype=str), width="stretch", hide_index=True)

    mid_stocks = (
        prof[prof["confidence_tag"].isin(["mid", "high"])]["ts_code"].unique().tolist()
        if not prof.empty
        else []
    )
    if mid_stocks and ts_code not in mid_stocks:
        with st.expander(f"全库 mid+ 置信个股（共 {len(mid_stocks)} 只，可作对照）"):
            show = prof[prof["confidence_tag"].isin(["mid", "high"])].copy()
            if "name" in show.columns:
                show = show.sort_values(["ts_code", "factor_name"])
                st.dataframe(
                    show[
                        ["ts_code", "name", "factor_name", "direction_tag", "corr_3d", "confidence_tag"]
                    ].head(40),
                    width="stretch",
                    hide_index=True,
                )


def _build_trust_summary(ts_code: str, row: pd.Series) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    weekly = load_weekly_factor_feedback_df()
    prof = load_stock_factor_profile_df()
    pool = load_pool_indicator_accuracy()
    stk_ind = load_stock_indicator_accuracy()
    stk_prof = (
        prof[prof["ts_code"].astype(str) == ts_code]
        if not prof.empty
        else pd.DataFrame()
    )

    if not weekly.empty:
        bm = weekly[weekly["factor_name"] == "bias_ma20"]
        if not bm.empty:
            tag = str(bm.iloc[0].get("direction_tag_recent", ""))
            if tag == "positive":
                items.append(
                    (
                        "trust",
                        "**bias_ma20（乖离率）** → 全池最可靠正向因子，±2% 原则优先参考",
                    )
                )
            elif tag == "negative":
                items.append(("warn", "**bias_ma20** → 全池近期反向，勿机械套用 ±2%"))

    if not pool.empty:
        for ind in TRUSTED_POOL_INDICATORS[:3]:
            sub = pool[pool["indicator"] == ind]
            if sub.empty:
                continue
            r = sub.iloc[0]
            acc = float(r["accuracy_pct"])
            n = int(r["total_signals"])
            if acc >= 70 and n >= 30:
                items.append(
                    (
                        "trust",
                        f"**{ind}** → 全池正确率 {acc:.1f}%（n={n}），技术指标里优先信",
                    )
                )

    if not stk_prof.empty:
        v20 = stk_prof[stk_prof["factor_name"] == "vol_20d"]
        if not v20.empty:
            r = v20.iloc[0]
            if str(r.get("direction_tag", "")) == "positive" and int(r.get("sample_count", 0)) >= STOCK_FACTOR_MIN_SAMPLE:
                items.append(
                    (
                        "trust",
                        f"**vol_20d** → 该股历史正向（spread {_fmt_spread_pct(r.get('spread_ret_3d'))}）",
                    )
                )

    if not weekly.empty:
        for fname, label in (("ret_60d", "ret_60d"), ("score_pullback_20", "回踩附加")):
            sub = weekly[weekly["factor_name"] == fname]
            if sub.empty:
                continue
            if str(sub.iloc[0].get("direction_tag_recent", "")) == "negative":
                items.append(
                    ("avoid", f"**{label}** → 全池近期负向，勿因高分动量/回踩加分而追高")
                )

    if not pool.empty:
        for ind in AVOID_POOL_INDICATORS:
            sub = pool[pool["indicator"] == ind]
            if sub.empty:
                continue
            r = sub.iloc[0]
            acc = float(r["accuracy_pct"])
            n = int(r["total_signals"])
            if acc < 35 and n >= 20:
                items.append(
                    (
                        "avoid",
                        f"**{ind}** → 全池正确率仅 {acc:.1f}%，信号可能反向",
                    )
                )

    if not stk_ind.empty:
        s = stk_ind[stk_ind["ts_code"].astype(str) == ts_code]
        for ind in ("MACD_Trend", "AO", "Aroon"):
            sub = s[s["indicator"] == ind]
            if sub.empty:
                continue
            r = sub.iloc[0]
            acc = float(r["accuracy_pct"])
            n = int(r["total_signals"])
            if n >= 3 and acc >= 65:
                items.append(
                    (
                        "trust",
                        f"**{ind}（该股）** → 历史正确率 {acc:.1f}%（n={n}）",
                    )
                )

    if not items:
        items.append(("info", "数据不足，请先积累推荐日志与 technicals 验证文件。"))
    return items


def render_trust_summary_section(ts_code: str, row: pd.Series) -> None:
    st.markdown("#### 🧠 该信谁？")
    st.caption("按可靠性排序 · 综合全池因子反馈 + 子指标验证 + 该股画像")

    items = _build_trust_summary(ts_code, row)
    for kind, text in items:
        if kind == "trust":
            st.markdown(f"1️⃣ {text}")
        elif kind == "avoid":
            st.markdown(f"❌ {text}")
        elif kind == "warn":
            st.markdown(f"⚠️ {text}")
        else:
            st.info(text)

    st.markdown("---")
    st.caption(
        "说明：三套体系统计口径不同——因子反馈看 Top10 后 3 日收益；"
        "子指标看信号日 vs 次日涨跌；个股画像需多次进 Top10。"
    )


def render_factor_effectiveness_analysis(ts_code: str, row: pd.Series, stock_name: str = "") -> None:
    name = stock_name or str(row.get("name", "") or ts_code)

    tab_w, tab_i, tab_s, tab_sum = st.tabs(
        ["📉 因子周度反馈", "📊 技术指标有效性", "🔍 个股因子画像", "🧠 该信谁"]
    )
    with tab_w:
        render_weekly_factor_section()
    with tab_i:
        render_indicator_section(ts_code)
    with tab_s:
        render_stock_profile_section(ts_code, row, name)
    with tab_sum:
        render_trust_summary_section(ts_code, row)
