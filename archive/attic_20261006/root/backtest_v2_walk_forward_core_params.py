# -*- coding: utf-8 -*-
"""
v2 核心参数 Walk-Forward（独立脚本）。
4 组 score_v2 参数 × 2 折样本外（S1→S2, S2→S3），回测口径同 backtest_demo。
"""

from __future__ import annotations

import os
from copy import deepcopy

import numpy as np
import pandas as pd

from backtest_engine import compute_avg_turnover, run_topn_equal_weight_backtest, summarize_nav_metrics
from backtest_v2_param_sensitivity import (
    apply_score_v2_param,
    prepare_base_panel,
    score_panel_v2_param,
)
from scoring_config import (
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_SCORE_COL,
    V2_ALT_PRODUCTION_LEGACY,
    V2_ALT_VOLMID_090,
    V2_ALT_VOLMID_099,
    V2_DEFAULT_PULLBACK_BANDS,
    V2_VOL_PENALTY_QUANTILE_HI,
    V2_VOL_PENALTY_QUANTILE_MID,
)

INPUT_PATH = "./data/input_data_with_factors.csv"
OUTPUT_PATH = "./output/backtest_v2_walk_forward_core_params.csv"

TOP_N = 5
REBALANCE_FREQ = 5

PARAM_COMBOS: list[dict] = [
    {
        "param_pullback_band": "[-0.02,0.02]",
        "param_vol_mid": V2_VOL_PENALTY_QUANTILE_MID,
        "bands": V2_DEFAULT_PULLBACK_BANDS,
        "vol_mid": V2_VOL_PENALTY_QUANTILE_MID,
        "vol_hi": V2_VOL_PENALTY_QUANTILE_HI,
    },
    {
        "param_pullback_band": "[-0.02,0.02]",
        "param_vol_mid": V2_ALT_VOLMID_099["vol_penalty_quantile_mid"],
        "bands": V2_ALT_VOLMID_099["pullback_bands"],
        "vol_mid": V2_ALT_VOLMID_099["vol_penalty_quantile_mid"],
        "vol_hi": V2_ALT_VOLMID_099["vol_penalty_quantile_hi"],
    },
    {
        "param_pullback_band": "[-0.02,0.02]",
        "param_vol_mid": V2_ALT_VOLMID_090["vol_penalty_quantile_mid"],
        "bands": V2_ALT_VOLMID_090["pullback_bands"],
        "vol_mid": V2_ALT_VOLMID_090["vol_penalty_quantile_mid"],
        "vol_hi": V2_ALT_VOLMID_090["vol_penalty_quantile_hi"],
    },
    {
        "param_pullback_band": "production_bands",
        "param_vol_mid": V2_ALT_PRODUCTION_LEGACY["vol_penalty_quantile_mid"],
        "bands": deepcopy(V2_ALT_PRODUCTION_LEGACY["pullback_bands"]),
        "vol_mid": V2_ALT_PRODUCTION_LEGACY["vol_penalty_quantile_mid"],
        "vol_hi": V2_ALT_PRODUCTION_LEGACY["vol_penalty_quantile_hi"],
    },
]

WF_FOLDS = [("1", "2"), ("2", "3")]


def split_three_segments(dates: list) -> tuple[list, list, list, dict]:
    """按交易日数量均分 3 段，返回各段日期列表与范围说明。"""
    n = len(dates)
    i1, i2 = n // 3, (2 * n) // 3
    s1, s2, s3 = dates[:i1], dates[i1:i2], dates[i2:]
    seg_map = {"1": s1, "2": s2, "3": s3}

    def _range(ds: list) -> str:
        if not ds:
            return "empty"
        a = pd.Timestamp(ds[0]).strftime("%Y-%m-%d")
        b = pd.Timestamp(ds[-1]).strftime("%Y-%m-%d")
        return f"{a} ~ {b}"

    ranges = {k: _range(v) for k, v in seg_map.items()}
    return s1, s2, s3, ranges


def slice_panel(base_df: pd.DataFrame, dates: list) -> pd.DataFrame:
    return base_df[base_df["trade_date"].isin(dates)].copy()


def run_period_backtest(df_slice: pd.DataFrame, bands: list, vol_mid: float, vol_hi: float) -> dict:
    if df_slice.empty:
        return {}
    df_scored = score_panel_v2_param(df_slice, bands, vol_mid, vol_hi)
    nav, hold = run_topn_equal_weight_backtest(
        df_scored,
        score_col=PRIMARY_SCORE_COL,
        eligible_col=PRIMARY_ELIGIBLE_COL,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
    )
    m = summarize_nav_metrics(nav, version="v2")
    m["avg_turnover"] = compute_avg_turnover(hold, TOP_N)
    return m


def metrics_to_row(prefix: str, m: dict) -> dict:
    if not m:
        return {
            f"{prefix}total_return": np.nan,
            f"{prefix}annual_return": np.nan,
            f"{prefix}max_drawdown": np.nan,
            f"{prefix}annual_vol": np.nan,
            f"{prefix}sharpe": np.nan,
        }
    return {
        f"{prefix}total_return": m["total_return"],
        f"{prefix}annual_return": m["annual_return"],
        f"{prefix}max_drawdown": m["max_drawdown"],
        f"{prefix}annual_vol": m["annual_volatility"],
        f"{prefix}sharpe": m["sharpe"],
    }


def print_segment_ranges(ranges: dict) -> None:
    print("\n--- 时间三段（按交易日均分）---")
    for k in ("1", "2", "3"):
        print(f"  Segment {k}: {ranges[k]}")


def summarize_results(df: pd.DataFrame) -> None:
    print("\n=== Walk-Forward 简要总结 ===")
    for _, combo in df.drop_duplicates(["param_pullback_band", "param_vol_mid"]).iterrows():
        pb, vm = combo["param_pullback_band"], combo["param_vol_mid"]
        sub = df[(df["param_pullback_band"] == pb) & (df["param_vol_mid"] == vm)]
        print(f"\n[{pb} | vol_mid={vm}]")
        for _, r in sub.iterrows():
            ins, outs = r["in_sharpe"], r["out_sharpe"]
            same_sign = (ins >= 0 and outs >= 0) or (ins < 0 and outs < 0) if pd.notna(ins) and pd.notna(outs) else False
            collapse = pd.notna(ins) and pd.notna(outs) and ins > 0.3 and outs < ins * 0.5
            flag = []
            if same_sign:
                flag.append("同向")
            else:
                flag.append("反向")
            if collapse:
                flag.append("样本外明显塌陷")
            print(
                f"  {r['segment_in']}→{r['segment_out']}: "
                f"in_Sharpe={ins:.2f}, out_Sharpe={outs:.2f} ({', '.join(flag)})"
            )

    # 稳定性：两折样本外 Sharpe 均值与最小值
    stab = (
        df.groupby(["param_pullback_band", "param_vol_mid"], as_index=False)
        .agg(
            mean_out_sharpe=("out_sharpe", "mean"),
            min_out_sharpe=("out_sharpe", "min"),
            mean_in_sharpe=("in_sharpe", "mean"),
        )
        .sort_values(["mean_out_sharpe", "min_out_sharpe"], ascending=False)
    )
    print("\n--- 样本外稳定性（两折 out_sharpe 均值 / 最小值）---")
    print(stab.to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    best = stab.iloc[0]
    print(
        f"\n综合最稳（样本外 Sharpe 均值最高）: pullback={best['param_pullback_band']}, "
        f"vol_mid={best['param_vol_mid']}, mean_out_Sharpe={best['mean_out_sharpe']:.2f}, "
        f"min_out_Sharpe={best['min_out_sharpe']:.2f}"
    )


def main() -> None:
    print("backtest_v2_walk_forward_core_params")
    if not os.path.exists(INPUT_PATH):
        raise FileNotFoundError(INPUT_PATH)

    base_df = prepare_base_panel(INPUT_PATH)
    all_dates = sorted(base_df["trade_date"].unique())
    _, _, _, seg_ranges = split_three_segments(all_dates)
    print_segment_ranges(seg_ranges)

    seg_dates = {
        "1": all_dates[: len(all_dates) // 3],
        "2": all_dates[len(all_dates) // 3 : (2 * len(all_dates)) // 3],
        "3": all_dates[(2 * len(all_dates)) // 3 :],
    }

    rows: list[dict] = []
    for combo in PARAM_COMBOS:
        bands, vm, vh = combo["bands"], combo["vol_mid"], combo["vol_hi"]
        for seg_in, seg_out in WF_FOLDS:
            in_df = slice_panel(base_df, seg_dates[seg_in])
            out_df = slice_panel(base_df, seg_dates[seg_out])
            m_in = run_period_backtest(in_df, bands, vm, vh)
            m_out = run_period_backtest(out_df, bands, vm, vh)
            row = {
                "param_pullback_band": combo["param_pullback_band"],
                "param_vol_mid": combo["param_vol_mid"],
                "segment_in": seg_in,
                "segment_out": seg_out,
                "segment_in_range": seg_ranges[seg_in],
                "segment_out_range": seg_ranges[seg_out],
                **metrics_to_row("in_", m_in),
                **metrics_to_row("out_", m_out),
            }
            row["out_avg_turnover"] = m_out.get("avg_turnover", np.nan) if m_out else np.nan
            rows.append(row)

    out = pd.DataFrame(rows)
    os.makedirs(os.path.dirname(OUTPUT_PATH) or ".", exist_ok=True)
    out.to_csv(OUTPUT_PATH, index=False)
    print(f"\n已写入: {OUTPUT_PATH} ({len(out)} 行)")

    summarize_results(out)


if __name__ == "__main__":
    main()
