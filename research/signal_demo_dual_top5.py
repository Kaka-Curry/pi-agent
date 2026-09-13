# -*- coding: utf-8 -*-
"""
双榜原型：5 只质量（生产 score_v2）+ 5 只突破（breakout 排序，不与质量重复）。

运行：
  python signal_demo_dual_top5.py

输出：
  output/signal_demo_top10_dual_5_5.csv
  output/signal_demo_all_dual_5_5.csv（质量轨全量 + score_breakout）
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
    EXPERIMENT_MODE_BREAKOUT,
    assert_v2_input_factors,
    get_latest_snapshot,
    score_cross_section,
    top_n_dual_quality_breakout,
    validate_score_v2,
)
from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL
from signal_demo import INPUT_PATH, calc_elastic_score
from universe import CANDIDATE_TS_CODES, attach_stock_names

OUTPUT_DIR = "./output"
OUTPUT_ALL_PATH = os.path.join(OUTPUT_DIR, "signal_demo_all_dual_5_5.csv")
OUTPUT_TOP10_PATH = os.path.join(OUTPUT_DIR, "signal_demo_top10_dual_5_5.csv")
N_QUALITY = 5
N_BREAKOUT = 5


def main() -> None:
    print(
        f"signal_demo_dual_top5.py — {N_QUALITY} 质量 + {N_BREAKOUT} 突破"
    )

    if not os.path.exists(INPUT_PATH):
        print(f"错误：输入文件 {INPUT_PATH} 不存在。")
        return

    base_df = pd.read_csv(INPUT_PATH)
    base_df["trade_date"] = pd.to_datetime(base_df["trade_date"])
    base_df = base_df[base_df["ts_code"].isin(CANDIDATE_TS_CODES)]
    assert_v2_input_factors(base_df)

    latest_trade_date, df_latest = get_latest_snapshot(base_df)
    print(f"最新交易日: {latest_trade_date.date()} | 标的数: {len(df_latest)}")

    df_quality = attach_stock_names(score_cross_section(df_latest))
    df_breakout = attach_stock_names(
        score_cross_section(df_latest, experiment_mode=EXPERIMENT_MODE_BREAKOUT)
    )
    df_quality["elastic_score"] = calc_elastic_score(df_quality)
    df_quality["score_breakout"] = df_breakout.set_index("ts_code")["score_v2"].reindex(
        df_quality["ts_code"]
    ).values

    validate_score_v2(df_quality, label="dual_quality")
    validate_score_v2(df_breakout, label="dual_breakout")

    dual = top_n_dual_quality_breakout(
        df_quality, df_breakout, n_quality=N_QUALITY, n_breakout=N_BREAKOUT
    )
    if dual.empty:
        print("错误：双榜为空。")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    df_quality.to_csv(OUTPUT_ALL_PATH, index=False)
    print(f"全量（含 score_breakout）: {OUTPUT_ALL_PATH}")

    cols = [
        "trade_date",
        "ts_code",
        "name",
        "list_channel",
        "rank",
        "close",
        "ret_5d",
        "ret_10d",
        "ret_20d",
        "ret_60d",
        "vol_ratio_5_20",
        PRIMARY_SCORE_COL,
        PRIMARY_RANK_COL,
        "score_breakout",
        "theme_tags",
    ]
    dual = dual.merge(
        df_quality[["ts_code", "score_breakout"]],
        on="ts_code",
        how="left",
    )
    dual[[c for c in cols if c in dual.columns]].to_csv(OUTPUT_TOP10_PATH, index=False)
    print(f"双榜 Top {N_QUALITY + N_BREAKOUT}: {OUTPUT_TOP10_PATH}")
    print(dual[[c for c in cols if c in dual.columns]].to_string(index=False))


if __name__ == "__main__":
    main()
