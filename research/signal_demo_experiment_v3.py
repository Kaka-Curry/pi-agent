# -*- coding: utf-8 -*-
"""
v3 实验信号：启动分 + 加强惯性衰减（在 v2 条件 ret20 之上）。

- ret_60 分位 >80% 且 ret_20 分位 <50%：因子分扣 0.12（强于 v2 的 0.08）
- ret_60d < 截面中位数 且 短期动量分位高：加 0.10×短期动量分位（有 ret_10d 用 10 日，否则 ret_5d）
- ret_20d < 0 且短期动量分位 > 阈值：加 0.08 突破豁免
- 之后仍走 CTA 融合（与生产一致）

运行：
  python signal_demo_experiment_v3.py
  # 或 SCORE_V2_EXPERIMENT=launch_boost

输出：
  output/signal_demo_top10_experiment_v3.csv
  output/signal_demo_all_experiment_v3.csv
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
    EXPERIMENT_MODE_LAUNCH_BOOST,
    V2_REQUIRED_FACTORS,
    assert_v2_input_factors,
    get_cta_blend_config,
    get_latest_snapshot,
    resolve_experiment_mode,
    score_cross_section,
    top_n_eligible,
    validate_score_v2,
)
from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL
from signal_demo import INPUT_PATH, TOP_N, calc_elastic_score
from universe import CANDIDATE_TS_CODES, attach_stock_names

OUTPUT_DIR = "./output"
OUTPUT_ALL_PATH = os.path.join(OUTPUT_DIR, "signal_demo_all_experiment_v3.csv")
OUTPUT_TOP10_PATH = os.path.join(OUTPUT_DIR, "signal_demo_top10_experiment_v3.csv")


def main() -> None:
    mode = resolve_experiment_mode(EXPERIMENT_MODE_LAUNCH_BOOST)
    print(
        "signal_demo_experiment_v3.py — launch_boost "
        f"(mode={mode})"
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
        score_cross_section(
            df_latest, experiment_mode=EXPERIMENT_MODE_LAUNCH_BOOST
        )
    )
    df_scored["elastic_score"] = calc_elastic_score(df_scored)
    n_eligible_v2 = int(df_scored["score_eligible_new"].sum())
    print(f"v3 可评分: {n_eligible_v2} / {len(df_scored)}")

    validate_score_v2(df_scored, label="signal_demo_experiment_v3")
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
        "ret_5d",
        "ret_20d",
        "ret_60d",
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
        "ret_5d",
        "ret_20d",
        "ret_60d",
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
    print(f"实验 v3 Top {TOP_N}: {OUTPUT_TOP10_PATH}")
    print(df_top_n[output_cols_top].to_string(index=False))
    print(
        "\n对照: signal_demo.py | v1 ret20_blend | v2 ret20_cond_decay"
    )


if __name__ == "__main__":
    main()
