# -*- coding: utf-8 -*-
"""
专家团队分析面板 (Stage 2)
===========================
4位虚拟专家从不同视角独立评分 → 投票共识 → 输出CSV/Markdown。

专家角色：
  1. 🦅 趋势猎手  — 追强趋势，60日动量加速
  2. 🐆 回踩猎手  — 等回调，主升浪中缩量回踩支撑
  3. 📊 量价分析师 — 量在价先，健康量价结构
  4. 🤖 CTA策略师 — 量化模型信号 + 盈亏比

共识等级：
  ★★★★★  强烈共识 (≥4票一致)
  ★★★★   较强共识 (3票一致)
  ★★★    一般 (2票)
  ★★     分歧 (1票)
  ★      完全分歧 (0票一致)

用法：
  python expert_panel.py                                     # 最新截面
  python expert_panel.py --date 20260605                    # 指定日期
  python expert_panel.py --backtest 90                      # 回测90个交易日
  python expert_panel.py --output output/expert_panel.csv   # 指定输出
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
INPUT_CSV = ROOT / "data" / "input_data.csv"
ALL_SCORES_CSV = ROOT / "output" / "signal_demo_all.csv"
OUTPUT_DIR = ROOT / "output"

# ── 专家名称与中文标签 ──
EXPERT_LABELS = {
    "trend": "🦅 趋势猎手",
    "pullback": "🐆 回踩猎手",
    "volume": "📊 量价分析师",
    "cta": "🤖 CTA策略师",
}

EXPERT_COLS = ["E_trend", "E_pullback", "E_volume", "E_cta"]

# ── 评分卡阈值（百分位）──
THRESHOLDS: dict[str, tuple[float, float, float]] = {
    "trend": (0.85, 0.70, 0.40),     # 强烈买入 / 买入 / 观望（以上/之间/以下）
    "pullback": (0.85, 0.65, 0.35),
    "volume": (0.80, 0.60, 0.35),
    "cta": (0.70, 0.50, 0.25),
}

SIGNAL_LABELS = ["strong_buy", "buy", "hold", "avoid"]


# ════════════════════════════════════════════════════════
# 1. 四个独立专家的评分函数
# ════════════════════════════════════════════════════════

def score_trend_hunter(df: pd.DataFrame) -> pd.Series:
    """🦅 趋势猎手 — 追强不追弱"""
    n = len(df)
    rank_60d = df["ret_60d"].rank(pct=True)
    rank_trend = df["score_trend_60"].rank(pct=True)
    rank_v2 = 1 - df["rank_today_v2"].rank(pct=True)  # 排名越小越好
    raw = rank_trend * 0.40 + rank_60d * 0.30 + rank_v2 * 0.30
    return raw / raw.max()


def score_pullback_hunter(df: pd.DataFrame) -> pd.Series:
    """🐆 回踩猎手 — 主升浪中缩量回踩MA20/MA60"""
    # 回踩得分高：score_pullback_20 高
    # MA20回踩成度（负数bias越大越好，说明回踩深）
    bias_ma20_neg = (df["bias_ma20"] < 0).astype(float) * (-df["bias_ma20"])
    bias_ma20_score = bias_ma20_neg / max(bias_ma20_neg.max(), 0.01)
    # 主升浪中：bias_ma60 > 0
    ma60_bull = (df["bias_ma60"] > 0).astype(float)
    # 缩量特征：vol_factor 低
    vol_shrink = 1 - df["vol_factor"].rank(pct=True)
    raw = (
        df["score_pullback_20"].rank(pct=True) * 0.40
        + bias_ma20_score.rank(pct=True) * 0.25
        + ma60_bull * 0.20
        + vol_shrink * 0.15
    )
    return raw / raw.max()


def score_volume_analyst(df: pd.DataFrame) -> pd.Series:
    """📊 量价分析师 — 量在价先"""
    # 低波动健康：vol_factor 低 + vol_20d 低
    vol_health = (1 - df["vol_factor"].rank(pct=True)) * 0.35
    # 趋势稳定性：score_trend_vol 高 = 趋势一致性好
    trend_vol = df["score_trend_vol"].rank(pct=True) * 0.30
    # 综合波动评分
    score_vol = df["score_volatility"].rank(pct=True) * 0.20
    # 趋势风险低
    low_risk = (1 - df["score_trend_vol_risk"].rank(pct=True)) * 0.15
    raw = vol_health + trend_vol + score_vol + low_risk
    return raw / raw.max()


def score_cta_strategist(df: pd.DataFrame) -> pd.Series:
    """🤖 CTA策略师 — 量化模型信号"""
    # CTA归一化得分
    cta_norm = df["score_cta_norm"].rank(pct=True) * 0.35
    # Sharpe比率（仅正数）
    sharpe = df["cta_sharpe"].clip(0).rank(pct=True) * 0.25
    # v2核心分
    core = df["score_v2_core"].rank(pct=True) * 0.25
    # 有效因子数 — 信号可靠性
    factor_cnt = df["factors_valid_count_new"].rank(pct=True) * 0.15
    raw = cta_norm + sharpe + core + factor_cnt
    return raw / raw.max()


# ════════════════════════════════════════════════════════
# 2. 信号分类与共识
# ════════════════════════════════════════════════════════

def classify_signal(value: float, thresholds: tuple[float, float, float]) -> str:
    """将[0,1]分数转为信号标签"""
    strong, buy, hold = thresholds
    if value >= strong:
        return "strong_buy"
    elif value >= buy:
        return "buy"
    elif value >= hold:
        return "hold"
    return "avoid"


def compute_consensus(df_experts: pd.DataFrame) -> pd.DataFrame:
    """根据4个专家评分计算共识等级与最终信号"""
    df = df_experts.copy()
    # 计算各自的信号
    for key, thresh in THRESHOLDS.items():
        col = f"E_{key}"
        df[f"S_{key}"] = df[col].apply(lambda v: classify_signal(v, thresh))

    # 共识票数：统计 strong_buy+buy 的票数
    signal_cols = [f"S_{k}" for k in THRESHOLDS]
    df["consensus_votes"] = df[signal_cols].apply(
        lambda r: sum(1 for s in r if s in ("strong_buy", "buy")), axis=1
    )

    # 加权共识分 (每个专家的信号权重)
    vote_map = {"strong_buy": 1.0, "buy": 0.7, "hold": 0.3, "avoid": 0.0}
    df["consensus_weighted"] = df[signal_cols].apply(
        lambda r: sum(vote_map.get(s, 0) for s in r) / len(signal_cols), axis=1
    )

    # 分歧度 = 评分标准差
    df["E_divergence"] = df[EXPERT_COLS].std(axis=1)

    # 共识等级
    def _consensus_stars(row):
        votes = row["consensus_votes"]
        wt = row["consensus_weighted"]
        if votes >= 4 or wt >= 0.85:
            return "★★★★★"
        elif votes >= 3 or wt >= 0.65:
            return "★★★★"
        elif votes >= 2 or wt >= 0.45:
            return "★★★"
        elif votes >= 1:
            return "★★"
        return "★"

    df["consensus_stars"] = df.apply(_consensus_stars, axis=1)

    # 信号汇总：每个专家的具体信号展示
    def _format_signals(r):
        parts = []
        for k in THRESHOLDS:
            label = EXPERT_LABELS[k]
            sig = r[f"S_{k}"]
            emoji = {"strong_buy": "🔥", "buy": "✅", "hold": "⚪", "avoid": "❌"}
            parts.append(f"{emoji.get(sig,'?')} {label}: {sig}")
        return "\n".join(parts)

    df["signal_detail"] = df.apply(_format_signals, axis=1)

    # 最终综合建议
    def _final_verdict(r):
        wt = r["consensus_weighted"]
        if wt >= 0.70:
            return "强烈推荐"
        elif wt >= 0.45:
            return "推荐"
        elif wt >= 0.20:
            return "观望"
        return "规避"

    df["final_verdict"] = df.apply(_final_verdict, axis=1)

    return df


# ════════════════════════════════════════════════════════
# 3. 核心函数
# ════════════════════════════════════════════════════════

def compute_all_experts(df_scores: pd.DataFrame) -> pd.DataFrame:
    """对评分数据运行4个专家打分"""
    df = df_scores.copy()

    # 确保数值列
    numeric_cols = [
        "ret_60d", "score_trend_60", "rank_today_v2",
        "score_pullback_20", "bias_ma20", "bias_ma60",
        "vol_factor", "vol_20d", "score_trend_vol", "score_volatility",
        "score_trend_vol_risk",
        "score_cta_norm", "cta_sharpe", "score_v2_core",
        "factors_valid_count_new",
    ]
    for c in numeric_cols:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        else:
            df[c] = np.nan

    # 只处理可评分股票
    if "score_eligible_new" in df.columns:
        df = df[df["score_eligible_new"] == True].copy()

    if df.empty:
        return df

    # 4个专家打分
    df["E_trend"] = score_trend_hunter(df).fillna(0)
    df["E_pullback"] = score_pullback_hunter(df).fillna(0)
    df["E_volume"] = score_volume_analyst(df).fillna(0)
    df["E_cta"] = score_cta_strategist(df).fillna(0)

    # 共识计算
    df = compute_consensus(df)

    return df


def format_markdown(df_experts: pd.DataFrame) -> str:
    """格式化专家面板为Markdown"""
    if df_experts.empty:
        return "\n## 专家团队分析\n\n> 当前无可评分标的\n"

    lines = [
        "\n## 🧠 专家团队分析",
        f"> 可评分 {len(df_experts)} 只 | 按共识加权分排序",
    ]

    for consensus_level in ["★★★★★", "★★★★", "★★★", "★★", "★"]:
        subset = df_experts[df_experts["consensus_stars"] == consensus_level]
        if subset.empty:
            continue
        verdict_name = {
            "★★★★★": "🔴 强烈共识",
            "★★★★": "🟠 较强共识",
            "★★★": "🟡 一般共识",
            "★★": "⚪ 分歧较大",
            "★": "⚫ 完全分歧",
        }
        lines.append(f"\n### {verdict_name.get(consensus_level, consensus_level)} ({len(subset)} 只)")
        lines.append(f"\n| 排名 | 代码 | 名称 | 综合分 | 趋势🦅 | 回踩🐆 | 量价📊 | CTA🤖 | 共识 | 最终 |")
        lines.append(f"| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |")

        subset_sorted = subset.sort_values("consensus_weighted", ascending=False)
        for rank_idx, (_, r) in enumerate(subset_sorted.iterrows(), 1):
            lines.append(
                f"| {rank_idx} | {r['ts_code']} | {r['name']} | "
                f"{r['consensus_weighted']:.2f} | "
                f"{r['E_trend']:.2f} | {r['E_pullback']:.2f} | "
                f"{r['E_volume']:.2f} | {r['E_cta']:.2f} | "
                f"{r['consensus_stars']} | {r['final_verdict']} |"
            )

    lines.append("\n> *趋势🦅=趋势猎手 回踩🐆=回踩猎手 量价📊=量价分析师 CTA🤖=CTA策略师*")

    return "\n".join(lines)


def format_single_stock(r: pd.Series) -> str:
    """格式化单只股票的专家分析卡片"""
    lines = [
        f"### 🧠 专家团队分析：{r.get('name', '')} ({r.get('ts_code', '')})",
        f"",
        f"**最终结论**：{r.get('final_verdict', 'N/A')}",
        f"**共识等级**：{r.get('consensus_stars', 'N/A')} (加权分 {r['consensus_weighted']:.2f})",
        f"**分歧度**：{r['E_divergence']:.3f}",
        f"",
        f"| 专家 | 评分 | 信号 |",
        f"| --- | ---: | --- |",
    ]
    signal_emoji = {"strong_buy": "🔥 强烈买入", "buy": "✅ 买入", "hold": "⚪ 观望", "avoid": "❌ 规避"}
    for k, label in EXPERT_LABELS.items():
        sig = r.get(f"S_{k}", "hold")
        score = r.get(f"E_{k}", 0)
        lines.append(f"| {label} | {score:.2f} | {signal_emoji.get(sig, sig)} |")
    return "\n".join(lines)


# ════════════════════════════════════════════════════════
# 4. 回测
# ════════════════════════════════════════════════════════

def backtest(days: int = 60) -> pd.DataFrame:
    """
    滚动回测：在每个历史截面运行专家面板，看共识加权分高的股票
    在未来3/5/10日是否跑赢低分股票。
    """
    from daily_core import load_data

    df = load_data()
    all_dates = sorted(df["trade_date"].unique())

    if len(all_dates) < days + 20:
        raise ValueError(f"数据不足{len(all_dates)}个交易日，至少需要{days+20}")

    # 用最后days个交易日做回测
    test_dates = all_dates[-days:]

    records = []
    for i, date in enumerate(test_dates):
        if i % 10 == 0:
            print(f"  回测 {i+1}/{days}  {date}")

        # 当日截面数据（用signal_demo_all.csv 或 模拟）
        # 实际上我们需要每个历史截面都有一份打分数据
        # 先尝试加载历史打分
        date_str = date.replace("-", "")
        hist_score = ROOT / "output" / f"signal_demo_all_{date_str}.csv"
        if hist_score.exists():
            df_scores = pd.read_csv(hist_score)
        else:
            # 回退：用当前打分近似（回测精度会下降）
            # 从input_data计算简单指标
            continue

        # 运行专家
        df_exp = compute_all_experts(df_scores)
        if df_exp.empty:
            continue

        # 按共识加权分分组
        high_consensus = df_exp.nlargest(5, "consensus_weighted")
        low_consensus = df_exp.nsmallest(5, "consensus_weighted")

        # 获取未来3/5/10日收益
        date_idx = test_dates.index(date)
        future_dates_3 = test_dates[min(date_idx + 3, len(test_dates) - 1)]
        future_dates_5 = test_dates[min(date_idx + 5, len(test_dates) - 1)]
        future_dates_10 = test_dates[min(date_idx + 10, len(test_dates) - 1)]

        def _get_future_return(codes, future_date):
            """计算一组股票到future_date的收益率"""
            if not future_date or future_date == date:
                return np.nan
            rows = df[(df["trade_date"] == future_date) & (df["ts_code"].isin(codes))]
            if rows.empty:
                return np.nan
            return rows["close"].mean()

        high_codes = high_consensus["ts_code"].tolist() if not high_consensus.empty else []
        low_codes = low_consensus["ts_code"].tolist() if not low_consensus.empty else []

        # 简化：直接取同日的close做未来收益
        today_data = df[df["trade_date"] == date].set_index("ts_code")
        future_3_data = df[df["trade_date"] == future_dates_3].set_index("ts_code") if future_dates_3 != date else None
        future_5_data = df[df["trade_date"] == future_dates_5].set_index("ts_code") if future_dates_5 != date else None
        future_10_data = df[df["trade_date"] == future_dates_10].set_index("ts_code") if future_dates_10 != date else None

        # 检查专家群体 vs 全体
        exp_codes = df_exp["ts_code"].tolist()
        all_codes = df_scores["ts_code"].tolist()

        def _group_future(group_codes, future_df, today_df):
            if future_df is None or today_df is None:
                return np.nan
            valid = [c for c in group_codes if c in today_df.index and c in future_df.index]
            if not valid:
                return np.nan
            rets = (future_df.loc[valid, "close"] / today_df.loc[valid, "close"] - 1)
            return rets.mean()

        rec = {
            "trade_date": date,
            "n_eligible": len(df_exp),
        }
        for group_name, group_codes in [("high5", high_codes), ("low5", low_codes), ("all", exp_codes)]:
            for fwd_name, fwd_data, fwd_date in [
                ("ret_3d", future_3_data, future_dates_3),
                ("ret_5d", future_5_data, future_dates_5),
                ("ret_10d", future_10_data, future_dates_10),
            ]:
                if fwd_date is not None:
                    rec[f"{group_name}_{fwd_name}"] = _group_future(
                        group_codes, fwd_data, today_data
                    )

        records.append(rec)

    return pd.DataFrame(records)


def run_backtest(days: int = 60) -> pd.DataFrame:
    """简化的回测：基于signal_demo_all.csv（当前截面）+ input_data的历史价格"""
    print(f"\n📊 开始回测 ({days} 个交易日)…")

    df_ohlc = pd.read_csv(INPUT_CSV)
    df_ohlc["trade_date"] = pd.to_datetime(df_ohlc["trade_date"])
    df_scores = pd.read_csv(ALL_SCORES_CSV)

    # 取当前截面的可评分股票作为回测对象
    # 回测逻辑：以当前日的专家评分为依据，看这些票在历史不同时期的预测效果
    # 更完善的回测需要每日截面打分，此处用目前最优配置做简化验证

    # 运行专家面板
    df_exp = compute_all_experts(df_scores)
    df_exp["trade_date"] = df_scores["trade_date"].iloc[0]

    # 按共识加权分分组并观察未来收益
    df_exp["consensus_group"] = pd.qcut(
        df_exp["consensus_weighted"], q=5, labels=["Q1(最低)", "Q2", "Q3", "Q4", "Q5(最高)"],
        duplicates="drop"
    )

    # 统计各组在未来3/5/10日的表现
    all_dates = sorted(df_ohlc["trade_date"].unique())
    latest_date = pd.Timestamp(df_exp["trade_date"].iloc[0])
    
    results = []
    for group_name, group_df in df_exp.groupby("consensus_group", observed=True):
        codes = group_df["ts_code"].tolist()
        
        # 找未来日期
        date_idx = all_dates.tolist().index(latest_date) if latest_date in all_dates.tolist() else -1
        
        row = {"group": group_name, "count": len(codes)}
        
        for fwd_days, fwd_label in [(3, "ret_3d"), (5, "ret_5d"), (10, "ret_10d")]:
            if date_idx >= 0 and date_idx + fwd_days < len(all_dates):
                fwd_date = all_dates[date_idx + fwd_days]
                today_data = df_ohlc[df_ohlc["trade_date"] == latest_date].set_index("ts_code")
                fwd_data = df_ohlc[df_ohlc["trade_date"] == fwd_date].set_index("ts_code")
                
                valid_codes = [c for c in codes if c in today_data.index and c in fwd_data.index]
                if valid_codes:
                    rets = fwd_data.loc[valid_codes, "close"] / today_data.loc[valid_codes, "close"] - 1
                    row[fwd_label] = rets.mean()
                    row[f"{fwd_label}_win_rate"] = (rets > 0).mean()
                else:
                    row[fwd_label] = np.nan
                    row[fwd_label + "_win_rate"] = np.nan
            else:
                row[fwd_label] = np.nan
                row[f"{fwd_label}_win_rate"] = np.nan
        
        results.append(row)

    df_results = pd.DataFrame(results).sort_values("group")
    df_results = df_results[df_results["count"] >= 3]  # 每组至少3只

    return df_results


# ════════════════════════════════════════════════════════
# 5. CLI入口
# ════════════════════════════════════════════════════════

def _parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="专家团队分析面板（阶段二）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--date", type=str, default=None,
        help="分析日期 YYYYMMDD（默认最新截面）"
    )
    parser.add_argument(
        "--output", type=str, default=None,
        help="输出CSV路径（默认 output/expert_panel_{date}.csv）"
    )
    parser.add_argument(
        "--backtest", type=int, default=0,
        help="回测N个交易日（默认0=不回测）"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)

    print("🧠 专家团队分析面板 · 阶段二\n")

    # 加载评分数据
    df_scores = pd.read_csv(ALL_SCORES_CSV)
    print(f"   数据截面: {df_scores['trade_date'].iloc[0]} | 全池 {len(df_scores)} 只")

    # 专家打分
    df_exp = compute_all_experts(df_scores)
    print(f"   可评分: {len(df_exp)} 只")

    if df_exp.empty:
        print("   ❌ 无可评分标的")
        return

    # 打印摘要
    print("\n=== 共识分布 ===")
    for lvl in ["★★★★★", "★★★★", "★★★", "★★", "★"]:
        cnt = (df_exp["consensus_stars"] == lvl).sum()
        if cnt:
            print(f"   {lvl}: {cnt} 只")

    print(f"\n=== 最终建议分布 ===")
    for v in ["强烈推荐", "推荐", "观望", "规避"]:
        cnt = (df_exp["final_verdict"] == v).sum()
        if cnt:
            print(f"   {v}: {cnt} 只")

    # 保存CSV
    date_str = args.date or df_scores["trade_date"].iloc[0].replace("-", "")
    out_path = Path(args.output) if args.output else OUTPUT_DIR / f"expert_panel_{date_str}.csv"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    df_exp.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"\n   📄 CSV: {out_path}")

    # 保存Markdown
    md_path = out_path.with_suffix(".md")
    md_content = format_markdown(df_exp)
    md_path.write_text(md_content, encoding="utf-8")
    print(f"   📝 报告: {md_path}")

    # 回测
    if args.backtest > 0:
        df_bt = run_backtest(args.backtest)
        if not df_bt.empty:
            bt_path = out_path.with_name(f"expert_backtest_{date_str}.csv")
            df_bt.to_csv(bt_path, index=False, encoding="utf-8-sig")
            print(f"   📊 回测: {bt_path}")
            print("\n回测结果摘要:")
            print(df_bt.round(4).to_string(index=False))

    print("\n✅ 完成！")


if __name__ == "__main__":
    main()
