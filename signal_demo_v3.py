# -*- coding: utf-8 -*-
"""
可选：显式输出 v3 Top10 并与 score_v2 对照（生产主分已由 signal_demo.py 走 PRIMARY=score_v3）。

与 signal_demo.py 同口径，额外写出 v3 专用 CSV，并附带 score_v2 Top10 对照文件。
"""

import os

import pandas as pd

from scoring import (
    CORE_FACTORS,
    V2_REQUIRED_FACTORS,
    assert_v2_input_factors,
    get_latest_snapshot,
    score_cross_section,
    top_n_eligible,
    validate_score_v2,
    validate_score_v3,
)
from scoring_config import (
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
    V3_ELIGIBLE_COL,
    V3_RANK_COL,
    V3_SCORE_COL,
)
from universe import CANDIDATE_TS_CODES, attach_stock_names

INPUT_PATH = "./data/input_data_with_factors.csv"
OUTPUT_DIR = "./output"
OUTPUT_ALL_PATH = os.path.join(OUTPUT_DIR, "signal_demo_all_v3.csv")
OUTPUT_TOP10_PATH = os.path.join(OUTPUT_DIR, "signal_demo_top10_v3.csv")
OUTPUT_TOP10_V2_PATH = os.path.join(OUTPUT_DIR, "signal_demo_top10_v2_ref.csv")
TOP_N = 10


def main():
    print("signal_demo_v3.py (v3 CSV + v2 ref) ...")

    if not os.path.exists(INPUT_PATH):
        print(f"错误：输入文件 {INPUT_PATH} 不存在。")
        return

    base_df = pd.read_csv(INPUT_PATH)
    base_df["trade_date"] = pd.to_datetime(base_df["trade_date"])
    base_df = base_df[base_df["ts_code"].isin(CANDIDATE_TS_CODES)]
    assert_v2_input_factors(base_df)
    print(f"数据读取完成，共 {len(base_df)} 行（股票池 {len(CANDIDATE_TS_CODES)} 只）。")

    latest_trade_date, df_latest = get_latest_snapshot(base_df)
    print(f"最新交易日: {latest_trade_date.date()} | 标的数: {len(df_latest)}")

    df_scored = attach_stock_names(score_cross_section(df_latest))
    n_eligible = int(df_scored[V3_ELIGIBLE_COL].sum())
    print(f"v3 可评分池 ({V3_ELIGIBLE_COL}): {n_eligible} / {len(df_scored)}")

    validate_score_v2(df_scored, label="signal_demo_v3")
    validate_score_v3(df_scored, label="signal_demo_v3")

    if n_eligible == 0:
        print("错误：无可评分标的。")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    output_cols_all = [
        "trade_date",
        "ts_code",
        "name",
        "close",
        "ret_1d",
        "ret_10d",
        "ret_20d",
        "ret_60d",
        "bias_ma20",
        "vol_ratio_5_20",
        *CORE_FACTORS,
        "score_eligible_new",
        "score_v2_factor",
        LEGACY_V2_SCORE_COL,
        LEGACY_V2_RANK_COL,
        "score_v3_base",
        V3_SCORE_COL,
        V3_RANK_COL,
    ]
    df_scored[[c for c in output_cols_all if c in df_scored.columns]].to_csv(
        OUTPUT_ALL_PATH, index=False
    )
    print(f"全量 v3 评分: {OUTPUT_ALL_PATH}")

    df_top_v3 = top_n_eligible(
        df_scored,
        TOP_N,
        score_col=V3_SCORE_COL,
        eligible_col=V3_ELIGIBLE_COL,
    )
    df_top_v2 = top_n_eligible(df_scored, TOP_N)

    output_cols_top = [
        "trade_date",
        "ts_code",
        "name",
        "close",
        "ret_10d",
        "ret_20d",
        "ret_60d",
        "score_v2_factor",
        PRIMARY_SCORE_COL,
        PRIMARY_RANK_COL,
        "score_v3_base",
        V3_SCORE_COL,
        V3_RANK_COL,
    ]
    df_top_v3[[c for c in output_cols_top if c in df_top_v3.columns]].to_csv(
        OUTPUT_TOP10_PATH, index=False
    )
    df_top_v2[[c for c in output_cols_top if c in df_top_v2.columns]].to_csv(
        OUTPUT_TOP10_V2_PATH, index=False
    )

    overlap = set(df_top_v3["ts_code"]) & set(df_top_v2["ts_code"])
    print(f"v3 Top {TOP_N}: {OUTPUT_TOP10_PATH}")
    print(f"v2 Top {TOP_N}（对照）: {OUTPUT_TOP10_V2_PATH}")
    print(f"v2/v3 Top{TOP_N} 重合: {len(overlap)}/{TOP_N} — {sorted(overlap)}")

    print(f"\n--- v3 Top {TOP_N} ---")
    print(df_top_v3[[c for c in output_cols_top if c in df_top_v3.columns]].to_string(index=False))
    print("\n提示: v2/v3 回测对照 -> python compare_backtest_v2_v3.py")


if __name__ == "__main__":
    main()
