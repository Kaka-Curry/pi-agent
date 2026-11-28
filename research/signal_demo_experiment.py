# -*- coding: utf-8 -*-
"""
v2 实验信号 v1：全池因子分 + 30% 截面 ret_20d（CTA 前）。第二版见 signal_demo_experiment_v2.py。

运行：
  python signal_demo_experiment.py

输出：
  output/signal_demo_top10_experiment.csv
  output/signal_demo_all_experiment.csv

也可对任意调用 scoring 的脚本传入 experiment_ret20_blend=True，
或设置环境变量 SCORE_V2_EXPERIMENT=ret20_blend。
"""

from __future__ import annotations

import sys
from pathlib import Path
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import os

import pandas as pd

from scoring import (
    CORE_FACTORS,
    V2_REQUIRED_FACTORS,
    assert_v2_input_factors,
    get_cta_blend_config,
    get_latest_snapshot,
    get_v2_experiment_ret20_config,
    score_cross_section,
    top_n_eligible,
    validate_score_v2,
)
from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL
from signal_demo import INPUT_PATH, TOP_N, calc_elastic_score
from universe import CANDIDATE_TS_CODES, attach_stock_names

OUTPUT_DIR = "./output"
OUTPUT_ALL_PATH = os.path.join(OUTPUT_DIR, "signal_demo_all_experiment.csv")
OUTPUT_TOP10_PATH = os.path.join(OUTPUT_DIR, "signal_demo_top10_experiment.csv")


def main() -> None:
    exp = get_v2_experiment_ret20_config(override_enabled=True)
    print(
        "signal_demo_experiment.py — ret20_blend "
        f"(factor={exp['factor_weight']:.0%}, ret_20d rank={exp['momentum_weight']:.0%})"
    )

    if not os.path.exists(INPUT_PATH):
        print(f"错误：输入文件 {INPUT_PATH} 不存在。")
        return

    base_df = pd.read_csv(INPUT_PATH)
    base_df["trade_date"] = pd.to_datetime(base_df["trade_date"])
    base_df = base_df[base_df["ts_code"].isin(CANDIDATE_TS_CODES)]
    assert_v2_input_factors(base_df)
    if "ret_20d" not in base_df.columns:
        print("错误：缺少 ret_20d，请先运行 script_0a_calculate_factors.py。")
        return

    latest_trade_date, df_latest = get_latest_snapshot(base_df)
    print(f"最新交易日: {latest_trade_date.date()} | 标的数: {len(df_latest)}")

    df_scored = attach_stock_names(
        score_cross_section(df_latest, experiment_ret20_blend=True)
    )
    df_scored["elastic_score"] = calc_elastic_score(df_scored)
    n_eligible_v2 = int(df_scored["score_eligible_new"].sum())
    print(f"v2 可评分: {n_eligible_v2} / {len(df_scored)}")

    validate_score_v2(df_scored, label="signal_demo_experiment")
    cfg = get_cta_blend_config()
    if cfg["enabled"]:
        n_rank = (
            int(df_scored["score_eligible_rank"].sum())
            if "score_eligible_rank" in df_scored.columns
            else n_eligible_v2
        )
        print(
            f"CTA 进榜池: {n_rank} | blend={cfg['blend_weight']:.0%} "
            f"sharpe_min={cfg['sharpe_min']}"
        )

    if n_eligible_v2 == 0:
        print("错误：无可评分标的。")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_cols_all = [
        "trade_date",
        "ts_code",
        "name",
        "close",
        "ret_20d",
        *CORE_FACTORS,
        "factors_valid_count_new",
        "score_eligible_new",
        "score_pullback_20",
        "score_trend_60",
        "vol_factor",
        "score_ram_60",
        "score_v2_factor",
        "cta_sharpe",
        "cta_best_strategy",
        "score_cta_norm",
        "score_v2",
        "rank_today_v2",
        "score_eligible_rank",
        "elastic_score",
        "theme_tags",
    ]
    df_scored[[c for c in output_cols_all if c in df_scored.columns]].to_csv(
        OUTPUT_ALL_PATH, index=False
    )
    print(f"全量评分: {OUTPUT_ALL_PATH}")

    df_top_n = top_n_eligible(df_scored, TOP_N)
    output_cols_top = [
        "trade_date",
        "ts_code",
        "name",
        "close",
        "ret_20d",
        "factors_valid_count_new",
        "score_pullback_20",
        "score_trend_60",
        "vol_factor",
        "score_ram_60",
        "score_v2_factor",
        "cta_sharpe",
        PRIMARY_SCORE_COL,
        PRIMARY_RANK_COL,
        "theme_tags",
    ]
    df_top_n[[c for c in output_cols_top if c in df_top_n.columns]].to_csv(
        OUTPUT_TOP10_PATH, index=False
    )
    print(f"实验 Top {TOP_N}: {OUTPUT_TOP10_PATH}")
    print(f"\n--- Top {TOP_N} (实验 {PRIMARY_SCORE_COL}) ---")
    print(df_top_n[output_cols_top].to_string(index=False))
    print("\n对照生产 Top10: python signal_demo.py")


if __name__ == "__main__":
    main()
