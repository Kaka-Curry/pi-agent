# -*- coding: utf-8 -*-
"""
SOLE v1/v2 comparison entry for this project (backtest layer).
Do not add parallel compare logic to signal_demo or daily_recap.

v1 (score_trend_vol_risk) vs v2 (score_v2) 同框回测对比。
除主评分列 / 可评分池外，其余条件与 backtest_demo 一致。
"""

from __future__ import annotations

import os

import pandas as pd

from backtest_engine import (
    compare_rebalance_overlap,
    compute_avg_turnover,
    prepare_scored_panel,
    run_topn_equal_weight_backtest,
    summarize_holdings_style,
    summarize_nav_metrics,
)
from scoring_config import (
    LEGACY_ELIGIBLE_COL,
    LEGACY_SCORE_COL,
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_SCORE_COL,
)

INPUT_PATH = "./data/input_data_with_factors.csv"
OUTPUT_DIR = "./output"
OUTPUT_METRICS = os.path.join(OUTPUT_DIR, "backtest_compare_metrics.csv")
OUTPUT_OVERLAP = os.path.join(OUTPUT_DIR, "backtest_compare_overlap.csv")
OUTPUT_STYLE = os.path.join(OUTPUT_DIR, "backtest_compare_style.csv")
OUTPUT_NAV = os.path.join(OUTPUT_DIR, "backtest_compare_nav.csv")

TOP_N = 5
REBALANCE_FREQ = 5


def main() -> None:
    print("compare_backtest_v1_v2 — 同口径 v1 / v2 回测对比")
    print(f"  TopN={TOP_N}, 调仓频率={REBALANCE_FREQ} 日, 无择时/无手续费（与 backtest_demo 相同）")

    if not os.path.exists(INPUT_PATH):
        raise FileNotFoundError(f"缺少 {INPUT_PATH}，请先运行 script_0a_calculate_factors.py")

    base_df = pd.read_csv(INPUT_PATH, parse_dates=["trade_date"])
    print("横截面评分（一次计算，含 v1+v2 字段）...")
    df_scored = prepare_scored_panel(base_df)

    print(f"\n>>> v1: {LEGACY_SCORE_COL} + {LEGACY_ELIGIBLE_COL}")
    nav_v1, hold_v1 = run_topn_equal_weight_backtest(
        df_scored,
        score_col=LEGACY_SCORE_COL,
        eligible_col=LEGACY_ELIGIBLE_COL,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
        version_label="v1",
    )

    print(f">>> v2: {PRIMARY_SCORE_COL} + {PRIMARY_ELIGIBLE_COL}")
    nav_v2, hold_v2 = run_topn_equal_weight_backtest(
        df_scored,
        score_col=PRIMARY_SCORE_COL,
        eligible_col=PRIMARY_ELIGIBLE_COL,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
        version_label="v2",
    )

    m_v1 = summarize_nav_metrics(nav_v1, version=LEGACY_SCORE_COL)
    m_v2 = summarize_nav_metrics(nav_v2, version=PRIMARY_SCORE_COL)
    m_v1["avg_turnover"] = compute_avg_turnover(hold_v1, TOP_N)
    m_v2["avg_turnover"] = compute_avg_turnover(hold_v2, TOP_N)

    df_metrics = pd.DataFrame([m_v1, m_v2])
    df_metrics["top_n"] = TOP_N
    df_metrics["rebalance_freq"] = REBALANCE_FREQ

    df_overlap = compare_rebalance_overlap(hold_v1, hold_v2, TOP_N)
    overlap_summary = {
        "mean_overlap_count": df_overlap["overlap_count"].mean(),
        "mean_jaccard_similarity": df_overlap["jaccard_similarity"].mean(),
    }

    style_v1 = summarize_holdings_style(hold_v1, "v1")
    style_v2 = summarize_holdings_style(hold_v2, "v2")
    df_style = pd.concat([style_v1, style_v2], ignore_index=True)

    nav_compare = nav_v1[["trade_date", "strategy_nav", "benchmark_nav"]].rename(
        columns={"strategy_nav": "nav_v1", "benchmark_nav": "benchmark_nav"}
    )
    nav_compare = nav_compare.merge(
        nav_v2[["trade_date", "strategy_nav"]].rename(columns={"strategy_nav": "nav_v2"}),
        on="trade_date",
        how="outer",
    )

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    df_metrics.to_csv(OUTPUT_METRICS, index=False)
    df_overlap.to_csv(OUTPUT_OVERLAP, index=False)
    df_style.to_csv(OUTPUT_STYLE, index=False)
    nav_compare.to_csv(OUTPUT_NAV, index=False)

    print("\n=== A. 收益风险指标 ===")
    print(
        df_metrics[
            [
                "version",
                "total_return",
                "annual_return",
                "max_drawdown",
                "annual_volatility",
                "sharpe",
                "avg_turnover",
            ]
        ].to_string(index=False)
    )

    print("\n=== B. 调仓重合汇总 ===")
    print(f"平均重合股票数: {overlap_summary['mean_overlap_count']:.2f} / {TOP_N}")
    print(f"平均 Jaccard: {overlap_summary['mean_jaccard_similarity']:.2%}")

    print("\n=== 输出文件 ===")
    for p in (OUTPUT_METRICS, OUTPUT_OVERLAP, OUTPUT_STYLE, OUTPUT_NAV):
        print(f"  {p}")

    print("\n=== TODO / 口径说明 ===")
    print("- 本脚本对齐 backtest_demo（无年线择时）；backtest_market_timing 为另一套参数，未纳入本次对比。")
    print("- 工程未实现手续费/滑点；avg_turnover 仅为持仓替换率代理。")
    print("- 无行业字段，风格对照仅含 ret_60d / bias_ma20 / vol_20d / vol_60d。")
    print("- v1/v2 可评分池可能不同（score_eligible vs score_eligible_new），属评分规则差异。")


if __name__ == "__main__":
    main()
