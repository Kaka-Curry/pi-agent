# -*- coding: utf-8 -*-
"""
v2 (score_v2) vs v3 (score_v3) 同框回测对比。
除主评分列外，其余条件与 compare_backtest_v1_v2.py / backtest_demo 一致。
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
    LEGACY_V2_SCORE_COL,
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_SCORE_COL,
    V3_ELIGIBLE_COL,
    V3_SCORE_COL,
)

INPUT_PATH = "./data/input_data_with_factors.csv"
OUTPUT_DIR = "./output"
OUTPUT_METRICS = os.path.join(OUTPUT_DIR, "backtest_compare_v2_v3_metrics.csv")
OUTPUT_OVERLAP = os.path.join(OUTPUT_DIR, "backtest_compare_v2_v3_overlap.csv")
OUTPUT_STYLE = os.path.join(OUTPUT_DIR, "backtest_compare_v2_v3_style.csv")
OUTPUT_NAV = os.path.join(OUTPUT_DIR, "backtest_compare_v2_v3_nav.csv")

TOP_N = 5
REBALANCE_FREQ = 5


def main() -> None:
    print("compare_backtest_v2_v3 — 同口径 v2 / v3 回测对比")
    print(f"  TopN={TOP_N}, 调仓频率={REBALANCE_FREQ} 日, 无择时/无手续费")

    if not os.path.exists(INPUT_PATH):
        raise FileNotFoundError(f"缺少 {INPUT_PATH}，请先运行 script_0a_calculate_factors.py")

    base_df = pd.read_csv(INPUT_PATH, parse_dates=["trade_date"])
    print("横截面评分（一次计算，含 v2+v3 字段）...")
    df_scored = prepare_scored_panel(base_df)

    if V3_SCORE_COL not in df_scored.columns:
        raise ValueError(f"面板缺少 {V3_SCORE_COL}，请确认 scoring.py 已接入 apply_score_v3_columns")

    print(f"\n>>> v2: {LEGACY_V2_SCORE_COL} + {PRIMARY_ELIGIBLE_COL}")
    nav_v2, hold_v2 = run_topn_equal_weight_backtest(
        df_scored,
        score_col=LEGACY_V2_SCORE_COL,
        eligible_col=PRIMARY_ELIGIBLE_COL,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
        version_label="v2",
    )

    print(f">>> v3: {V3_SCORE_COL} + {V3_ELIGIBLE_COL}")
    nav_v3, hold_v3 = run_topn_equal_weight_backtest(
        df_scored,
        score_col=V3_SCORE_COL,
        eligible_col=V3_ELIGIBLE_COL,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
        version_label="v3",
    )

    m_v2 = summarize_nav_metrics(nav_v2, version=LEGACY_V2_SCORE_COL)
    m_v3 = summarize_nav_metrics(nav_v3, version=V3_SCORE_COL)
    m_v2["avg_turnover"] = compute_avg_turnover(hold_v2, TOP_N)
    m_v3["avg_turnover"] = compute_avg_turnover(hold_v3, TOP_N)

    df_metrics = pd.DataFrame([m_v2, m_v3])
    df_metrics["top_n"] = TOP_N
    df_metrics["rebalance_freq"] = REBALANCE_FREQ

    df_overlap = compare_rebalance_overlap(hold_v2, hold_v3, TOP_N)
    overlap_summary = {
        "mean_overlap_count": df_overlap["overlap_count"].mean(),
        "mean_jaccard_similarity": df_overlap["jaccard_similarity"].mean(),
    }

    style_v2 = summarize_holdings_style(hold_v2, "v2")
    style_v3 = summarize_holdings_style(hold_v3, "v3")
    df_style = pd.concat([style_v2, style_v3], ignore_index=True)

    nav_compare = nav_v2[["trade_date", "strategy_nav", "benchmark_nav"]].rename(
        columns={"strategy_nav": "nav_v2", "benchmark_nav": "benchmark_nav"}
    )
    nav_compare = nav_compare.merge(
        nav_v3[["trade_date", "strategy_nav"]].rename(columns={"strategy_nav": "nav_v3"}),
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


if __name__ == "__main__":
    main()
