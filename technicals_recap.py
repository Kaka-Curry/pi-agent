# -*- coding: utf-8 -*-
"""
技术指标每日复盘：对全池股票计算 TV 风格技术指标 → 记录信号 → 次日验证有效性。

v2.0 — 2026-06-07
- 每个子指标单独追踪信号（RSI、MACD、KDJ、CCI、WR、ADX、AO、OBV等等）
- 每个信号逐日验证正确/误导
- 为个股指标有效性档案提供数据基础
"""

from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# 确保能导入 web/ 模块
ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
if str(WEB_DIR) not in sys.path:
    sys.path.insert(0, str(WEB_DIR))

from tradingview_technicals import (  # type: ignore[import-untyped]
    Action,
    IndicatorRow,
    TechnicalsReport,
    compute_technicals,
    _make_group,
    _rating_from_counts,
    apply_indicator_weights,
)

TECH_OUTPUT_DIR = ROOT / "output" / "technicals"
TECH_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

INPUT_CSV = ROOT / "data" / "input_data.csv"
ALL_SCORES_CSV = ROOT / "output" / "signal_demo_all.csv"

# 用于复盘的指标权重（可根据使用效果调整；运行时优先读校准文件）
DEFAULT_INDICATOR_WEIGHTS = {
    "相对强弱指数 RSI(14)": 1.5,
    "随机指标 %K(14,3,3)": 0.8,
    "随机指标 %D(14,3,3)": 0.8,
    "MACD Level(12,26)": 1.5,
    "MACD 柱趋势": 1.2,
    "OBV 量价信号(20)": 1.0,
    "EMA(20)": 1.2,
    "SMA(20)": 1.2,
    "EMA(60)": 1.5,
    "SMA(60)": 1.3,
}


def load_indicator_weights() -> dict[str, float]:
    """优先使用 calibrate_technical_weights.py 产出的校准权重。"""
    path = TECH_OUTPUT_DIR / "indicator_weights.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            w = data.get("weights") or {}
            if w:
                return {str(k): float(v) for k, v in w.items()}
        except Exception as exc:
            # 2026-09-03 修正（第 6 波静默失效治理）：原 `except: pass` 静默。
            # 校准权重文件损坏 → 退 DEFAULT_INDICATOR_WEIGHTS，技术面汇总照常出，
            # 但权重是 calibrate_technical_weights.py 校准前的默认值。
            print(f"[technicals_recap] ⚠️ 指标权重读取失败"
                  f"（{type(exc).__name__}: {exc}）→ {path} 不可用，"
                  f"本轮用默认权重 {DEFAULT_INDICATOR_WEIGHTS}，"
                  f"校准结果**未生效**")
    return dict(DEFAULT_INDICATOR_WEIGHTS)

STOCK_NAME_MAP: dict[str, str] = {}
_name_map_loaded = False
_name_map_warned = False  # 名称表失败告警只打一次（本函数每次调用都会重试）


def _ensure_name_map():
    """加载 STOCK_NAME_MAP（signal_demo_all.csv 中的名称列）"""
    global STOCK_NAME_MAP, _name_map_loaded
    if _name_map_loaded and STOCK_NAME_MAP:
        return
    try:
        if ALL_SCORES_CSV.exists():
            df = pd.read_csv(ALL_SCORES_CSV)
            if "ts_code" in df.columns and "name" in df.columns:
                STOCK_NAME_MAP = dict(zip(df["ts_code"], df["name"]))
    except Exception as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原 `except Exception: pass` 静默。
        # 名称表空 → get_name() 原样返回 ts_code，报告里全是裸代码。
        # 读者会以为是"这些票没名字"，实为读取失败。
        # 注：本函数在取到名称前**每次调用都会重试**，故告警只打一次，避免刷屏。
        global _name_map_warned
        if not _name_map_warned:
            _name_map_warned = True
            print(f"[technicals_recap] ⚠️ 股票名称表加载失败"
                  f"（{type(exc).__name__}: {exc}）→ {ALL_SCORES_CSV} 不可用，"
                  f"本轮报告中股票名将**退化为代码**")
    _name_map_loaded = True


def get_name(ts_code: str) -> str:
    _ensure_name_map()
    return STOCK_NAME_MAP.get(ts_code, ts_code)


# ============================================================
# 核心函数
# ============================================================

def _extract_indicator_actions(report: TechnicalsReport) -> dict[str, str]:
    """
    从 TechnicalsReport 中提取每个子指标的名称 → 动作 映射。
    返回如 {'RSI(14)': 'buy', 'MACD Level(12,26)': 'sell', ...}
    """
    actions = {}
    for row in report.oscillators.rows:
        # 用根名称（去掉编号参数）
        name = row.name.split("(")[0].strip()
        actions[name] = row.action.value
    for row in report.moving_averages.rows:
        name = row.name.split("(")[0].strip()
        actions[name] = row.action.value
    return actions


def compute_technicals_for_all(as_of: str | None = None) -> pd.DataFrame:
    """
    对全池逐只计算技术指标。
    v2.0 输出中增加了每个子指标的信号字段。
    """
    df_all = pd.read_csv(INPUT_CSV)
    if as_of:
        df_all = df_all[df_all["trade_date"] == as_of]
        if df_all.empty:
            as_of = None

    if as_of is None:
        dates = sorted(df_all["trade_date"].unique())
        as_of = dates[-1]

    df_all = df_all[df_all["trade_date"] == as_of]
    codes = sorted(df_all["ts_code"].unique())

    print(f"📊 技术指标 v2.0：计算 {len(codes)} 只股票，基准日 {as_of}")

    records = []
    errors = 0
    for i, code in enumerate(codes):
        if (i + 1) % 30 == 0:
            print(f"  进度: {i+1}/{len(codes)}")

        sub = pd.read_csv(INPUT_CSV)
        sub = sub[sub["ts_code"] == code].copy()
        if len(sub) < 60:
            errors += 1
            continue

        sub = sub.sort_values("trade_date")
        report = compute_technicals(sub, ts_code=code)
        if report is None:
            errors += 1
            continue

        name = get_name(code)

        # 提取所有子指标动作
        actions = _extract_indicator_actions(report)

        rec: dict[str, Any] = {
            "trade_date": as_of,
            "ts_code": code,
            "name": name,
            "close": report.close,
            # 汇总评级
            "overall_rating": report.overall.rating_zh,
            "overall_buy": report.overall.buy,
            "overall_neutral": report.overall.neutral,
            "overall_sell": report.overall.sell,
            # 振荡指标评级
            "osc_rating": report.oscillators.rating_zh,
            "osc_buy": report.oscillators.buy,
            "osc_neutral": report.oscillators.neutral,
            "osc_sell": report.oscillators.sell,
            # 移动平均线评级
            "ma_rating": report.moving_averages.rating_zh,
            "ma_buy": report.moving_averages.buy,
            "ma_neutral": report.moving_averages.neutral,
            "ma_sell": report.moving_averages.sell,
            # 各子指标信号
            "RSI": actions.get("相对强弱指数 RSI", ""),
            "KDJ_K": actions.get("随机指标 %K", ""),
            "KDJ_D": actions.get("随机指标 %D", ""),
            "CCI": actions.get("顺势指标 CCI", ""),
            "ADX": actions.get("平均趋向指标 ADX", ""),
            "MACD": actions.get("MACD Level", ""),
            "MACD_Trend": actions.get("MACD 柱趋势", ""),
            "AO": actions.get("动量震荡指标 AO", ""),
            "Momentum": actions.get("动量指标 Momentum", ""),
            "StochRSI": actions.get("随机 RSI", ""),
            "WilliamsR": actions.get("威廉指标 %R", ""),
            "UO": actions.get("终极震荡指标 UO", ""),
            "OBV": actions.get("OBV 量价信号", ""),
            "Aroon": actions.get("阿隆指标 Aroon", ""),
            "BullBear": actions.get("牛熊力度 Bull Bear", ""),
            # 原始数值（用于分析）
            "raw_values_json": json.dumps(report.raw_values, ensure_ascii=False),
            # 枢轴点
            "pivot_r1": round(report.pivot_classic.get("R1", 0), 2),
            "pivot_s1": round(report.pivot_classic.get("S1", 0), 2),
        }
        records.append(rec)

    df_out = pd.DataFrame(records)
    out_path = TECH_OUTPUT_DIR / f"technicals_{as_of.replace('-', '')}.csv"
    df_out.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"✅ 技术指标 v2.0 已写入: {out_path} ({len(df_out)} 只, {errors} 只跳过)")
    return df_out


# ============================================================
# 子指标验证：逐指标 vs 逐日
# ============================================================

# 所有被追踪的子指标名称（与CSV列名一致）
SUB_INDICATORS = [
    "RSI", "KDJ_K", "KDJ_D", "CCI", "ADX", "MACD", "MACD_Trend",
    "AO", "Momentum", "StochRSI", "WilliamsR", "UO", "OBV", "Aroon", "BullBear",
]


def _sub_indicator_expected_direction(action: str) -> int:
    """
    子指标信号的期望方向。
    返回 +1（预期涨），-1（预期跌），0（中立/无信号）
    """
    if action in ("buy", "买入"):
        return +1
    elif action in ("sell", "卖出"):
        return -1
    else:
        return 0


def validate_technicals(
    tech_date: str,
    next_date: str,
) -> pd.DataFrame:
    """
    v2.0 版本：对每个子指标单独验证有效性。
    
    对比前日每个子指标信号与次日实际涨跌幅。
    输出 DataFrame 包含逐指标的正确/误导判断。
    """
    tech_path = TECH_OUTPUT_DIR / f"technicals_{tech_date}.csv"
    if not tech_path.exists():
        print(f"⚠️ 技术指标文件不存在: {tech_path}")
        return pd.DataFrame()

    df_tech = pd.read_csv(tech_path)

    # 格式化日期
    if "-\n" not in tech_date and len(tech_date) == 8:
        tech_date_fmt = f"{tech_date[:4]}-{tech_date[4:6]}-{tech_date[6:]}"
    else:
        tech_date_fmt = tech_date
    if "-\n" not in next_date and len(next_date) == 8:
        next_date_fmt = f"{next_date[:4]}-{next_date[4:6]}-{next_date[6:]}"
    else:
        next_date_fmt = next_date

    df_all = pd.read_csv(INPUT_CSV)
    df_t1 = df_all[df_all["trade_date"] == next_date_fmt]
    df_t0 = df_all[df_all["trade_date"] == tech_date_fmt]

    if df_t1.empty:
        print(f"⚠️ 次日行情不存在: {next_date}")
        return pd.DataFrame()

    close_map_t1 = dict(zip(df_t1["ts_code"], df_t1["close"]))
    close_map_t0 = dict(zip(df_t0["ts_code"], df_t0["close"]))

    records = []
    for _, row in df_tech.iterrows():
        code = row["ts_code"]
        c1 = close_map_t1.get(code)
        c0 = close_map_t0.get(code)
        if c1 is None or c0 is None or c0 == 0:
            continue

        next_ret = (c1 / c0 - 1) * 100
        overall_rating = row.get("overall_rating", "")

        # === 汇总评级验证（跟原来一样） ===
        correct_overall = False
        wrong_overall = False
        if "买入" in str(overall_rating):
            correct_overall = next_ret > 0
            wrong_overall = next_ret < -0.5
        elif "卖出" in str(overall_rating):
            correct_overall = next_ret < 0
            wrong_overall = next_ret > 0.5

        # === 每个子指标单独验证 ===
        sub_correct: dict[str, bool] = {}
        sub_wrong: dict[str, bool] = {}
        for ind in SUB_INDICATORS:
            sig = str(row.get(ind, "")).strip()
            expected = _sub_indicator_expected_direction(sig)
            if expected == 0:
                sub_correct[ind] = False  # 中立，不计入
                sub_wrong[ind] = False
            else:
                if expected == +1:  # 买入信号，预期涨
                    sub_correct[ind] = next_ret > 0
                    sub_wrong[ind] = next_ret < -0.5
                elif expected == -1:  # 卖出信号，预期跌
                    sub_correct[ind] = next_ret < 0
                    sub_wrong[ind] = next_ret > 0.5

        # 计算每个子指标的 summary 字段
        summary_parts = []
        for ind in SUB_INDICATORS:
            sig = str(row.get(ind, "")).strip()
            if not sig or sig in ("neutral", "中立", "", "nan"):
                continue
            if sub_correct.get(ind, False):
                summary_parts.append(f"{ind}✅")
            elif sub_wrong.get(ind, False):
                summary_parts.append(f"{ind}❌")
        sub_summary = " | ".join(summary_parts) if summary_parts else ""

        # 汇总 summary
        if correct_overall:
            summary = "✅ 信号正确"
        elif wrong_overall:
            summary = "❌ 信号错误"
        elif "中立" in str(overall_rating):
            summary = "➖ 中立"
        else:
            summary = "⬜ 方向不明"

        if sub_summary:
            summary += f" [{sub_summary}]"

        rec = {
            "ts_code": code,
            "name": row.get("name", ""),
            "tech_date": tech_date,
            "next_date": next_date,
            "overall_rating": overall_rating,
            "osc_rating": row.get("osc_rating", ""),
            "ma_rating": row.get("ma_rating", ""),
            "close_t0": round(c0, 2),
            "close_t1": round(c1, 2),
            "next_ret_pct": round(next_ret, 2),
            "correct": correct_overall,
            "wrong_signals": wrong_overall,
            "summary": summary,
        }

        # 为每个子指标添加独立字段
        for ind in SUB_INDICATORS:
            sig = str(row.get(ind, "")).strip()
            rec[f"sig_{ind}"] = sig
            rec[f"ok_{ind}"] = sub_correct.get(ind, False)
            rec[f"bad_{ind}"] = sub_wrong.get(ind, False)

        records.append(rec)

    df_val = pd.DataFrame(records)

    # === 打印汇总统计 ===
    total = len(df_val)
    signal_non_neutral = df_val[~df_val["overall_rating"].str.contains("中立", na=False)]
    if not signal_non_neutral.empty:
        n_correct = signal_non_neutral["correct"].sum()
        n_wrong = signal_non_neutral["wrong_signals"].sum()
        total_signal = len(signal_non_neutral)
        accuracy = n_correct / total_signal * 100 if total_signal > 0 else 0
        mislead = n_wrong / total_signal * 100 if total_signal > 0 else 0

        print(
            f"📈 V2 技术指标有效性：共 {total_signal} 只非中立信号\n"
            f"  ✅ 汇总正确: {n_correct} ({accuracy:.1f}%)\n"
            f"  ❌ 汇总误导: {n_wrong} ({mislead:.1f}%)\n"
            f"  ➖ 中立: {total - total_signal} 只"
        )

        # 打印每个子指标的正确率
        print(f"\n  ── 子指标有效性 ──")
        for ind in SUB_INDICATORS:
            sig_col = f"sig_{ind}"
            ok_col = f"ok_{ind}"
            bad_col = f"bad_{ind}"
            if sig_col not in df_val.columns:
                continue
            # 只统计有非中立信号的股票
            has_signal = df_val[df_val[sig_col].isin(["buy", "sell", "买入", "卖出"])]
            if has_signal.empty:
                continue
            n_ok = has_signal[ok_col].sum()
            n_bad = has_signal[bad_col].sum()
            n_total = len(has_signal)
            acc = n_ok / n_total * 100 if n_total > 0 else 0
            bar = "█" * int(acc / 5) + "░" * (20 - int(acc / 5))
            print(f"  {ind:<12} {n_ok:>3}/{n_total:<3} 正确率 {acc:>5.1f}% {bar}")
    else:
        print("📈 V2 技术指标：当日全部为中立评级")

    out_path = TECH_OUTPUT_DIR / f"technicals_validation_{tech_date.replace('-', '')}.csv"
    df_val.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"✅ V2 有效性验证已写入: {out_path} ({len(df_val)} 只)")
    return df_val


# ============================================================
# 历史累积有效性统计
# ============================================================

def compute_indicator_cumulative_accuracy() -> pd.DataFrame:
    """
    汇总所有历史有效性验证文件，计算每个子指标的历史累积正确率。
    返回 DataFrame 包含每个指标的：总信号数、正确数、误导数、正确率。
    """
    val_files = sorted(TECH_OUTPUT_DIR.glob("technicals_validation_????????.csv"))
    if not val_files:
        print("⚠️ 没有历史验证数据")
        return pd.DataFrame()

    # 累积每个指标的统计
    indicator_stats: dict[str, dict[str, int]] = {}
    for ind in SUB_INDICATORS:
        indicator_stats[ind] = {"total": 0, "correct": 0, "wrong": 0}

    for fpath in val_files:
        df = pd.read_csv(fpath)
        for ind in SUB_INDICATORS:
            sig_col = f"sig_{ind}"
            ok_col = f"ok_{ind}"
            bad_col = f"bad_{ind}"
            if sig_col not in df.columns:
                continue
            has_signal = df[df[sig_col].isin(["buy", "sell", "买入", "卖出"])]
            if has_signal.empty:
                continue
            indicator_stats[ind]["total"] += len(has_signal)
            indicator_stats[ind]["correct"] += int(has_signal[ok_col].sum())
            indicator_stats[ind]["wrong"] += int(has_signal[bad_col].sum())

    rows = []
    for ind, stats in indicator_stats.items():
        total = stats["total"]
        if total == 0:
            continue
        correct = stats["correct"]
        wrong = stats["wrong"]
        acc = correct / total * 100
        rows.append({
            "indicator": ind,
            "total_signals": total,
            "correct": correct,
            "wrong": wrong,
            "accuracy_pct": round(acc, 1),
            "net_score": round(correct - wrong, 0),  # 净胜分
        })

    if not rows:
        print("  (没有历史数据)")
        return pd.DataFrame()
    df_acc = pd.DataFrame(rows).sort_values("accuracy_pct", ascending=False).reset_index(drop=True)
    return df_acc


def compute_stock_indicator_accuracy() -> pd.DataFrame:
    """
    计算每只股票的每个子指标历史累积正确率。
    返回 DataFrame。
    """
    val_files = sorted(TECH_OUTPUT_DIR.glob("technicals_validation_????????.csv"))
    if not val_files:
        print("⚠️ 没有历史验证数据")
        return pd.DataFrame()

    all_records = []
    for fpath in val_files:
        df = pd.read_csv(fpath)
        for _, row in df.iterrows():
            code = row["ts_code"]
            name = row.get("name", code)
            for ind in SUB_INDICATORS:
                sig_col = f"sig_{ind}"
                ok_col = f"ok_{ind}"
                bad_col = f"bad_{ind}"
                if sig_col not in df.columns:
                    continue
                sig = str(row.get(sig_col, "")).strip()
                if sig not in ("buy", "sell", "买入", "卖出"):
                    continue
                all_records.append({
                    "ts_code": code,
                    "name": name,
                    "indicator": ind,
                    "signal": sig,
                    "correct": row.get(ok_col, False),
                    "wrong": row.get(bad_col, False),
                    "next_ret_pct": row.get("next_ret_pct", 0),
                })

    if not all_records:
        return pd.DataFrame()

    df_all = pd.DataFrame(all_records)

    # 按 股票+指标 分组统计
    grouped = df_all.groupby(["ts_code", "name", "indicator"]).agg(
        total_signals=("correct", "count"),
        correct_count=("correct", "sum"),
        wrong_count=("wrong", "sum"),
        avg_return=("next_ret_pct", "mean"),
    ).reset_index()

    grouped["accuracy_pct"] = (grouped["correct_count"] / grouped["total_signals"] * 100).round(1)

    return grouped


# ============================================================
# 复盘板块生成（v2.0）
# ============================================================

def build_technicals_recap_section(
    tech_date: str | None = None,
    as_of: str | None = None,
) -> str:
    """
    v2.0 生成复盘板块 Markdown，增加了：
      - 子指标历史有效性统计
      - 个股指标有效性TOP榜
      - 分指标正确率柱状图（ASCII）
    """
    lines = ["## 技术指标复盘（v2）\n"]

    # ============================================================
    # 1. 当日全池技术指标分布
    # ============================================================
    if tech_date:
        tech_path = TECH_OUTPUT_DIR / f"technicals_{tech_date}.csv"
    else:
        tech_files = sorted(TECH_OUTPUT_DIR.glob("technicals_????????.csv"))
        tech_path = tech_files[-1] if tech_files else None

    if tech_path and tech_path.exists():
        df_tech = pd.read_csv(tech_path)
        total = len(df_tech)

        for label, col, in [
            ("汇总评级", "overall_rating"),
            ("振荡指标", "osc_rating"),
            ("移动平均线", "ma_rating"),
        ]:
            dist = df_tech[col].value_counts()
            lines.append(f"**{label}分布**（{total} 只）")
            for rating in ["强力买入", "买入", "中立", "卖出", "强力卖出"]:
                cnt = dist.get(rating, 0)
                if cnt > 0:
                    icon = {"强力买入": "🔥", "买入": "🟢", "中立": "⚪", "卖出": "🔴", "强力卖出": "⛔"}.get(rating, "")
                    lines.append(f"- {icon} {rating}: {cnt} 只 ({cnt/total*100:.1f}%)")
            lines.append("")

        # 子指标信号分布
        lines.append("**各子指标信号分布**")
        lines.append("| 指标 | 买入 | 卖出 | 买入占比 |")
        lines.append("|------|:---:|:---:|:-------:|")
        for ind in SUB_INDICATORS:
            if ind not in df_tech.columns:
                continue
            buy_cnt = df_tech[df_tech[ind].isin(["buy", "买入"])].shape[0]
            sell_cnt = df_tech[df_tech[ind].isin(["sell", "卖出"])].shape[0]
            if buy_cnt + sell_cnt == 0:
                continue
            pct = buy_cnt / (buy_cnt + sell_cnt) * 100
            lines.append(f"| {ind:<12} | {buy_cnt:>3} | {sell_cnt:>3} | {pct:.0f}% |")
        lines.append("")

    # ============================================================
    # 2. 最近一次有效性验证结果
    # ============================================================
    # 验证文件是 tech_date 前一天（验证当日信号→次日涨跌）
    if tech_date:
        dt = pd.Timestamp(tech_date) if len(str(tech_date)) == 8 else pd.Timestamp.now()
        prev_dt = dt - pd.Timedelta(days=1)
        prev_key = prev_dt.strftime("%Y%m%d")
        val_path = TECH_OUTPUT_DIR / f"technicals_validation_{prev_key}.csv"
        if not val_path.exists():
            # fallback: 直接用 tech_date（兼容旧数据）
            val_path = TECH_OUTPUT_DIR / f"technicals_validation_{tech_date}.csv"
    else:
        val_files = sorted(TECH_OUTPUT_DIR.glob("technicals_validation_????????.csv"))
        val_path = val_files[-1] if val_files else None

    if val_path and val_path.exists():
        df_val = pd.read_csv(val_path)
        non_neutral = df_val[~df_val["overall_rating"].str.contains("中立", na=False)]

        if not non_neutral.empty:
            n_correct = non_neutral["correct"].sum()
            n_wrong = non_neutral["wrong_signals"].sum()
            total_signal = len(non_neutral)
            accuracy = n_correct / total_signal * 100

            lines.append("### 📊 信号有效性验证\n")
            lines.append(
                f"**对比区间**：{df_val['tech_date'].iloc[0]} → {df_val['next_date'].iloc[0]}\n"
            )
            lines.append(f"- ✅ 汇总正确: {int(n_correct)} 只 / {total_signal} 只 ({accuracy:.1f}%)")
            lines.append(f"- ❌ 汇总误导: {int(n_wrong)} 只")
            lines.append(f"- ➖ 中立（不计入）: {len(df_val) - total_signal} 只")
            lines.append("")

            # 子指标正确率
            lines.append("#### 各指标有效性\n")
            lines.append("| 指标 | 信号数 | 正确 | 误导 | 正确率 | 趋势 |")
            lines.append("|------|:-----:|:----:|:----:|:-----:|:----:|")
            for ind in SUB_INDICATORS:
                sig_col = f"sig_{ind}"
                ok_col = f"ok_{ind}"
                bad_col = f"bad_{ind}"
                if sig_col not in df_val.columns:
                    continue
                has_signal = df_val[df_val[sig_col].isin(["buy", "sell", "买入", "卖出"])]
                if has_signal.empty:
                    continue
                n_ok = int(has_signal[ok_col].sum())
                n_bad = int(has_signal[bad_col].sum())
                n_total = len(has_signal)
                acc = n_ok / n_total * 100
                bar = "█" * int(acc / 5) + "░" * (20 - int(acc / 5))
                lines.append(f"| {ind:<12} | {n_total:>3} | {n_ok:>3} | {n_bad:>3} | {acc:>5.1f}% | {bar} |")
            lines.append("")

            # ❌ 误导信号TOP10（汇总）
            df_mislead = non_neutral[non_neutral["wrong_signals"] == True].head(10)
            if not df_mislead.empty:
                lines.append("#### ❌ 汇总误导信号 TOP 10\n")
                lines.append("| 名称 | 代码 | 信号 | 收盘→次日 | 涨跌幅 | 子指标详情 |")
                lines.append("|------|------|:----:|:--------:|:------:|:----------:|")
                for _, r in df_mislead.iterrows():
                    # 找出真正错的子指标
                    bad_indicators = []
                    for ind in SUB_INDICATORS:
                        bad_col = f"bad_{ind}"
                        if bad_col in r.index and r[bad_col]:
                            bad_indicators.append(ind)
                    detail = ", ".join(bad_indicators[:6])  # 最多显示6个
                    if len(bad_indicators) > 6:
                        detail += "..."
                    lines.append(
                        f"| {r['name']} | {r['ts_code']} | {r['overall_rating']} | "
                        f"{r['close_t0']}→{r['close_t1']} | {r['next_ret_pct']:+.2f}% | {detail} |"
                    )

            # 分评级有效性
            lines.append("\n#### 分汇总评级有效性\n")
            lines.append("| 评级 | 数量 | 正确 | 误导 | 正确率 |")
            lines.append("|------|:---:|:----:|:----:|:-----:|")
            for rating_name in ["强力买入", "买入", "卖出", "强力卖出"]:
                sub = df_val[df_val["overall_rating"] == rating_name]
                if not sub.empty:
                    sub_correct = sub["correct"].sum()
                    sub_wrong = sub["wrong_signals"].sum()
                    sub_acc = sub_correct / len(sub) * 100
                    lines.append(
                        f"| {rating_name} | {len(sub)} | {int(sub_correct)} | {int(sub_wrong)} | {sub_acc:.1f}% |"
                    )
            lines.append("")

        # ============================================================
        # 3. 历史累积有效性
        # ============================================================
        df_cum = compute_indicator_cumulative_accuracy()
        if not df_cum.empty:
            lines.append("### 📈 历史累积指标有效性\n")
            lines.append("| 排名 | 指标 | 总信号 | 正确 | 误导 | 正确率 | 净胜分 |")
            lines.append("|:---:|------|:-----:|:----:|:----:|:-----:|:-----:|")
            for idx, r in df_cum.head(15).iterrows():
                lines.append(
                    f"| {idx+1} | {r['indicator']:<12} | {int(r['total_signals']):>3} | "
                    f"{int(r['correct']):>3} | {int(r['wrong']):>3} | "
                    f"{r['accuracy_pct']:>5.1f}% | {int(r['net_score']):>+3} |"
                )
            lines.append("")

        # ============================================================
        # 4. 个股指标有效性档案摘要
        # ============================================================
        df_stock = compute_stock_indicator_accuracy()
        if not df_stock.empty:
            lines.append("### 📋 个股指标有效性（TOP 各指标最佳/最差股）\n")
            for ind in ["RSI", "MACD", "KDJ_K", "CCI", "OBV", "ADX", "Momentum"]:
                sub = df_stock[df_stock["indicator"] == ind]
                if sub.empty:
                    continue
                sub = sub.sort_values("accuracy_pct", ascending=False)
                best = sub.head(1)
                worst = sub.tail(1)
                lines.append(
                    f"**{ind}**：最佳 {best['name'].values[0]}({best['ts_code'].values[0]}) "
                    f"{best['accuracy_pct'].values[0]:.0f}% | "
                    f"最差 {worst['name'].values[0]}({worst['ts_code'].values[0]}) "
                    f"{worst['accuracy_pct'].values[0]:.0f}%"
                )
            lines.append("")

    return "\n".join(lines)


# ============================================================
# 完整运行链路
# ============================================================

def run_full():
    """
    完整运行链路：
      1. 计算当日全池技术指标
      2. 如果有前日数据，做有效性验证
      3. 累积汇总 → 输出复盘板块
    """
    df_all = pd.read_csv(INPUT_CSV)
    dates = sorted(df_all["trade_date"].unique())
    latest_date = dates[-1]

    print(f"{'=' * 54}=")
    print(f"  技术指标复盘 v2.0 · 基准日 {latest_date}")
    print(f"{'=' * 54}=")

    # 1. 计算当日
    df_tech = compute_technicals_for_all(as_of=latest_date)

    # 2. 验证
    prev_date = dates[-2] if len(dates) >= 2 else None
    prev_tech = TECH_OUTPUT_DIR / f"technicals_{prev_date.replace('-', '')}.csv" if prev_date else None

    if prev_date and prev_tech and prev_tech.exists():
        print(f"\n📊 验证区间：{prev_date} → {latest_date}")
        df_val = validate_technicals(
            prev_date.replace("-", ""),
            latest_date,
        )

        # 打印累积统计
        print(f"\n📈 历史累积指标有效性：")
        df_cum = compute_indicator_cumulative_accuracy()
        if not df_cum.empty:
            for _, r in df_cum.iterrows():
                print(f"  {r['indicator']:<14} {r['accuracy_pct']:>5.1f}% ({int(r['correct'])}/{int(r['total_signals'])})")
    elif prev_date:
        print(f"\n⚠️ 前日技术指标({prev_date})数据不存在，跳过验证")
    else:
        print("\n⚠️ 无足够历史数据，跳过验证")

    # 3. 写入复盘文件
    section = build_technicals_recap_section(
        tech_date=latest_date.replace("-", ""),
    )
    recap_path = TECH_OUTPUT_DIR / f"technicals_recap_{latest_date.replace('-', '')}.md"
    recap_path.write_text(section, encoding="utf-8")
    print(f"\n✅ 复盘板块已写入: {recap_path}")
