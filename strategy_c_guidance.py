# -*- coding: utf-8 -*-
"""
C 策略每日指引：主线+设备关注池 × score_eligible_rank × 10 日调仓 × 年线择时 × 分批建仓。

供 daily_core / daily_recap 复盘模板调用。
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL
from universe import STOCK_THEME_TAGS, attach_stock_names, format_code_name_list

ROOT = Path(__file__).resolve().parent
REBALANCE_FREQ = 10
TRANCHE_PCTS = (30, 35, 35)
BIAS_PULLBACK_BAND = 0.02


def focus_ts_codes() -> list[str]:
    return sorted(STOCK_THEME_TAGS.keys())


def _coerce_bool(s) -> bool:
    if isinstance(s, bool):
        return s
    if pd.isna(s):
        return False
    return str(s).strip().lower() in ("true", "1", "yes", "是")


def _eligible_mask(series: pd.Series) -> pd.Series:
    if series.dtype == bool:
        return series.fillna(False)
    return series.map(_coerce_bool)


def _rebalance_meta(trade_dates: list[pd.Timestamp], as_of: pd.Timestamp) -> dict:
    dates = sorted(trade_dates)
    if as_of not in dates:
        idx = max(i for i, d in enumerate(dates) if d <= as_of)
    else:
        idx = dates.index(as_of)
    days_since = idx % REBALANCE_FREQ
    is_rebalance_day = days_since == 0
    next_in = 0 if is_rebalance_day else REBALANCE_FREQ - days_since
    return {
        "days_since_rebalance": days_since,
        "is_rebalance_day": is_rebalance_day,
        "days_to_next_rebalance": next_in,
    }


def build_strategy_c_snapshot(
    all_scores: pd.DataFrame,
    *,
    timing_bullish: bool | None = None,
    crisis_active: bool = False,
    crisis_level: str = "OK",
    crisis_exposure_cap: float | None = None,
) -> dict:
    df = attach_stock_names(all_scores.copy())
    if "trade_date" not in df.columns or df.empty:
        raise ValueError("signal 数据缺少 trade_date 或为空")

    df["trade_date"] = pd.to_datetime(df["trade_date"])
    as_of = df["trade_date"].max()
    day = df[df["trade_date"] == as_of].copy()
    day = day[day["ts_code"].isin(focus_ts_codes())]

    rank_col = PRIMARY_RANK_COL if PRIMARY_RANK_COL in day.columns else "rank_today_v2"
    eligible_col = "score_eligible_rank" if "score_eligible_rank" in day.columns else None

    if eligible_col and eligible_col in day.columns:
        c_pool = day[_eligible_mask(day[eligible_col])].copy()
    elif "score_eligible_new" in day.columns:
        c_pool = day[_eligible_mask(day["score_eligible_new"])].copy()
    else:
        c_pool = day.iloc[0:0].copy()

    if rank_col in c_pool.columns:
        c_pool = c_pool.sort_values(rank_col, ascending=True, na_position="last")

    reb = _rebalance_meta(sorted(df["trade_date"].unique()), as_of)
    n = len(c_pool)
    weight_each = (100.0 / n) if n else 0.0

    pullback_hits = []
    if "bias_ma20" in c_pool.columns:
        for _, r in c_pool.iterrows():
            b = r.get("bias_ma20")
            if pd.notna(b) and abs(float(b)) <= BIAS_PULLBACK_BAND:
                pullback_hits.append(str(r["ts_code"]))

    if crisis_active:
        cap_s = f"{crisis_exposure_cap:.0%}" if crisis_exposure_cap is not None else "上限内"
        action = f"危机降仓（{crisis_level}）"
        tranche_note = (
            f"**{crisis_level} 广度危机**：禁止新开/加仓；总仓压到 **≤{cap_s}**；"
            "分批建仓计划暂停，只执行减仓与止损。"
        )
    elif timing_bullish is False:
        action = "空仓/不加仓"
        tranche_note = "大盘在年线下方：**禁止新开仓与加仓**，仅处理持仓止盈止损。"
    elif timing_bullish is None:
        action = "待确认择时"
        tranche_note = "请先确认沪深300 与年线关系，再执行分批。"
    elif n == 0:
        action = "观望"
        tranche_note = "关注池内暂无 `score_eligible_rank` 标的，**不建仓**。"
    else:
        action = "可执行 C（分批）"
        if reb["is_rebalance_day"]:
            tranche_note = (
                f"今日为 **10 日调仓日**：可将目标仓位补至 100%（分批见下）。"
            )
        else:
            tranche_note = (
                f"非调仓日（距下次评估约 **{reb['days_to_next_rebalance']}** 个交易日）。"
                "新开宜小仓或等回踩带。"
            )

    return {
        "as_of": as_of.strftime("%Y-%m-%d"),
        "timing_bullish": timing_bullish,
        "crisis_active": crisis_active,
        "crisis_level": crisis_level,
        "action": action,
        "tranche_note": tranche_note,
        "rebalance": reb,
        "c_pool": c_pool,
        "n_eligible": n,
        "weight_each_pct": weight_each,
        "pullback_codes": pullback_hits,
        "focus_count": len(focus_ts_codes()),
    }


def _c_table_md(c_pool: pd.DataFrame) -> str:
    if c_pool.empty:
        return "> 当前无符合条件的 C 标的。\n"
    rank_col = PRIMARY_RANK_COL if PRIMARY_RANK_COL in c_pool.columns else "rank_today_v2"
    score_col = PRIMARY_SCORE_COL if PRIMARY_SCORE_COL in c_pool.columns else "score_v2"
    cols = [
        c
        for c in [
            "ts_code",
            "name",
            "theme_tags",
            "close",
            rank_col,
            score_col,
            "ret_60d",
            "bias_ma20",
            "score_pullback_20",
        ]
        if c in c_pool.columns
    ]
    view = c_pool[cols].copy()
    if "close" in view.columns:
        view["close"] = view["close"].map(lambda x: f"{x:.2f}" if pd.notna(x) else "—")
    for c in (score_col, "score_pullback_20"):
        if c in view.columns:
            view[c] = view[c].map(lambda x: f"{x:.3f}" if pd.notna(x) else "—")
    for c in ("ret_60d", "bias_ma20"):
        if c in view.columns:
            view[c] = view[c].map(
                lambda x: f"{float(x) * 100:+.1f}%" if pd.notna(x) else "—"
            )
    if rank_col in view.columns:
        view[rank_col] = view[rank_col].map(
            lambda x: "—" if pd.isna(x) else str(int(x))
        )
    labels = {
        "ts_code": "代码",
        "name": "名称",
        "theme_tags": "主题",
        "close": "收盘",
        PRIMARY_RANK_COL: "排名",
        "rank_today_v2": "v2排名",
        PRIMARY_SCORE_COL: "score_v3",
        "score_v2": "score_v2",
        "ret_60d": "60日涨跌",
        "bias_ma20": "乖离MA20",
        "score_pullback_20": "回踩分",
    }
    header = "| " + " | ".join(labels.get(c, c) for c in cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    rows = ["| " + " | ".join(str(v) for v in row) + " |" for row in view.values]
    return "\n".join([header, sep, *rows])


def format_strategy_c_recap_section(
    all_scores: pd.DataFrame,
    *,
    timing_bullish: bool | None = None,
    crisis_active: bool = False,
    crisis_level: str = "OK",
    crisis_exposure_cap: float | None = None,
) -> str:
    try:
        snap = build_strategy_c_snapshot(
            all_scores,
            timing_bullish=timing_bullish,
            crisis_active=crisis_active,
            crisis_level=crisis_level,
            crisis_exposure_cap=crisis_exposure_cap,
        )
    except Exception as exc:
        return f"> C 策略指引生成失败: {exc}\n"

    reb = snap["rebalance"]
    codes = snap["c_pool"]["ts_code"].tolist() if not snap["c_pool"].empty else []
    hold_line = format_code_name_list(codes) if codes else "（无）"
    if snap.get("crisis_active"):
        timing_s = f"危机覆盖（{snap.get('crisis_level', 'DEFCON')} · 禁止加仓）"
    else:
        timing_s = (
            "看多（可加仓）"
            if snap["timing_bullish"] is True
            else "看空（不加仓）"
            if snap["timing_bullish"] is False
            else "未加载"
        )
    pullback_line = (
        format_code_name_list(snap["pullback_codes"])
        if snap["pullback_codes"]
        else "无（第 2 批可延后至调仓日）"
    )

    lines = [
        "## C 策略指引（主线+设备 · 择时 · 分批）",
        "",
        "> **纪律**：只买关注池内且 `score_eligible_rank=是`；**沪深300>年线**才新开/加仓；"
        f"每 **{REBALANCE_FREQ}** 日评估换股；不追不可评分票。",
        "",
        "| 项 | 内容 |",
        "|---|---|",
        f"| 数据日 | {snap['as_of']} |",
        f"| 关注池 | {snap['focus_count']} 只 |",
        f"| 大盘择时 | **{timing_s}** |",
        f"| 今日动作 | **{snap['action']}** |",
        f"| C 标的数 | {snap['n_eligible']} 只 |",
        f"| 等权目标 | 单票约 **{snap['weight_each_pct']:.1f}%** |",
        f"| 调仓节奏 | {'**今日调仓日**' if reb['is_rebalance_day'] else f"距下次调仓约 {reb['days_to_next_rebalance']} 日"} |",
        "",
        "### 分批建仓（总计划 100%）",
        "",
        f"1. **第 1 批 {TRANCHE_PCTS[0]}%**：择时看多 + 下有 eligible → 底仓（可先 3–5 只）。",
        f"2. **第 2 批 {TRANCHE_PCTS[1]}%**：回踩带加仓；参考乖离 MA20 ±{BIAS_PULLBACK_BAND*100:.0f}%：**{pullback_line}**。",
        f"3. **第 3 批 {TRANCHE_PCTS[2]}%**：**10 日调仓日**补至等权；非调仓日原则上只减不加。",
        "",
        snap["tranche_note"],
        "",
        "### 今日 C 标的（eligible · 按排名）",
        "",
        _c_table_md(snap["c_pool"]),
        "",
        f"**名单**：{hold_line}",
        "",
    ]
    return "\n".join(lines)


def format_strategy_c_checks(
    all_scores: pd.DataFrame,
    *,
    timing_bullish: bool | None = None,
    crisis_active: bool = False,
    crisis_level: str = "OK",
    crisis_exposure_cap: float | None = None,
) -> tuple[str, str, str]:
    try:
        snap = build_strategy_c_snapshot(
            all_scores,
            timing_bullish=timing_bullish,
            crisis_active=crisis_active,
            crisis_level=crisis_level,
            crisis_exposure_cap=crisis_exposure_cap,
        )
    except Exception as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原兜底返回一段**看起来完全正常**
        # 的三行策略指引（"确认沪深300年线 / 30%·35%·35% 分批"），
        # 报告里跟真实分析结果长得一模一样 —— 读者会把它当成 C 策略的真实结论，
        # 实际是 build_strategy_c_snapshot 崩了、一个字都没算出来。
        # 铁律：**兜底值绝不能是"看起来正常"的值**，必须一眼可辨是降级。
        print(f"[strategy_c] ⚠️ C 策略快照生成失败（{type(exc).__name__}: {exc}）"
              f"→ 报告中的 C 策略指引为**降级占位**，非真实分析结论")
        return (
            "⚠️ **C 策略快照生成失败**（非真实结论）：快照计算异常，"
            "以下为通用纪律占位，不可作为今日 C 层操作依据",
            f"⚠️ 失败原因 {type(exc).__name__}: {exc}（需修复 build_strategy_c_snapshot）",
            "⚠️ 今日 C 层操作请先人工复核，勿按下方默认节奏执行",
        )

    reb = snap["rebalance"]
    if snap.get("crisis_active"):
        cap = crisis_exposure_cap
        cap_s = f"{cap:.0%}" if cap is not None else "上限内"
        t1 = (
            f"**{snap.get('crisis_level', 'DEFCON')} 广度危机**：禁止 C 新开/加仓；"
            f"总仓压到 ≤{cap_s}（覆盖年线看多）"
        )
    else:
        t1 = (
            "开盘确认：沪深300 仍 **高于年线** → 才执行 C 分批加仓；否则只减仓/观望"
            if snap["timing_bullish"] is not False
            else "大盘 **年线下方**：C 策略 **禁止买入/加仓**"
        )
    t2 = (
        "今日为 **调仓评估日**：按 eligible 等权换股"
        if reb["is_rebalance_day"]
        else f"非调仓日（约 {reb['days_to_next_rebalance']} 日后评估）；持股为主"
    )
    t3 = (
        f"C 池 {snap['n_eligible']} 只约 {snap['weight_each_pct']:.1f}%/只；"
        f"分批 {TRANCHE_PCTS[0]}/{TRANCHE_PCTS[1]}/{TRANCHE_PCTS[2]}%，勿一次打满"
    )
    return t1, t2, t3
