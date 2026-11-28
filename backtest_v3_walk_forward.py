# -*- coding: utf-8 -*-
"""
v2 (score_v2) vs v3 (score_v3) Walk-Forward：3 段 × 2 折样本外（S1→S2, S2→S3）。
回测口径同 compare_backtest_v2_v3.py / backtest_demo。
"""

from __future__ import annotations

import os

import numpy as np
import pandas as pd

from backtest_engine import (
    compute_avg_turnover,
    eval_topn_hit1d,
    prepare_scored_panel,
    run_topn_equal_weight_backtest,
    summarize_hit1d,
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
PANEL_CACHE_PATH = "./output/cache/backtest_v3_scored_panel.parquet"
OUTPUT_PATH = "./output/backtest_v3_walk_forward.csv"
OUTPUT_SUMMARY = "./output/backtest_v3_walk_forward_summary.md"
OUTPUT_HIT1D_DAILY = "./output/backtest/walkforward_hit1d_daily.csv"
OUTPUT_HIT1D_SUMMARY = "./output/backtest/walkforward_hit1d_summary.csv"
OUTPUT_HIT1D_REPORT = "./output/backtest/walkforward_hit1d_report.md"

CACHE_SCORED_PANEL_ONLY = os.getenv("CACHE_SCORED_PANEL_ONLY", "").strip().lower() in {"1", "true", "yes", "y"}
USE_SCORED_PANEL_CACHE = os.getenv("USE_SCORED_PANEL_CACHE", "").strip().lower() in {"1", "true", "yes", "y"}

TOP_N = 5
TOP_N_HIT1D = 10
REBALANCE_FREQ = 5
WF_FOLDS = [("1", "2"), ("2", "3")]
WF_ONLY_FOLD = os.getenv("WF_ONLY_FOLD", "").strip()
WF_SKIP_HIT1D = os.getenv("WF_SKIP_HIT1D", "").strip().lower() in {"1", "true", "yes", "y"}


def split_three_segments(dates: list) -> tuple[dict, dict]:
    n = len(dates)
    i1, i2 = n // 3, (2 * n) // 3
    seg_map = {"1": dates[:i1], "2": dates[i1:i2], "3": dates[i2:]}

    def _range(ds: list) -> str:
        if not ds:
            return "empty"
        return f"{pd.Timestamp(ds[0]).date()} ~ {pd.Timestamp(ds[-1]).date()}"

    ranges = {k: _range(v) for k, v in seg_map.items()}
    return seg_map, ranges


def run_period(df_slice: pd.DataFrame, score_col: str, eligible_col: str, label: str) -> dict:
    if df_slice.empty:
        return {}
    nav, hold = run_topn_equal_weight_backtest(
        df_slice,
        score_col=score_col,
        eligible_col=eligible_col,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
        version_label=label,
    )
    m = summarize_nav_metrics(nav, version=label)
    m["avg_turnover"] = compute_avg_turnover(hold, TOP_N)
    return m


def metrics_row(prefix: str, m: dict) -> dict:
    if not m:
        return {
            f"{prefix}total_return": np.nan,
            f"{prefix}annual_return": np.nan,
            f"{prefix}max_drawdown": np.nan,
            f"{prefix}annual_vol": np.nan,
            f"{prefix}sharpe": np.nan,
            f"{prefix}avg_turnover": np.nan,
        }
    return {
        f"{prefix}total_return": m["total_return"],
        f"{prefix}annual_return": m["annual_return"],
        f"{prefix}max_drawdown": m["max_drawdown"],
        f"{prefix}annual_vol": m["annual_volatility"],
        f"{prefix}sharpe": m["sharpe"],
        f"{prefix}avg_turnover": m["avg_turnover"],
    }


def main() -> None:
    print("backtest_v3_walk_forward — v2 / v3 两折样本外")
    if not os.path.exists(INPUT_PATH):
        raise FileNotFoundError(INPUT_PATH)

    if USE_SCORED_PANEL_CACHE:
        if not os.path.exists(PANEL_CACHE_PATH):
            raise FileNotFoundError(f"评分缓存不存在: {PANEL_CACHE_PATH}")
        print(f"加载评分缓存: {PANEL_CACHE_PATH}")
        panel = pd.read_parquet(PANEL_CACHE_PATH)
        panel["trade_date"] = pd.to_datetime(panel["trade_date"])
    else:
        base_df = pd.read_csv(INPUT_PATH, parse_dates=["trade_date"])
        print("横截面评分（全样本一次）…")
        panel = prepare_scored_panel(base_df)
        os.makedirs(os.path.dirname(PANEL_CACHE_PATH), exist_ok=True)
        panel.to_parquet(PANEL_CACHE_PATH, index=False)
        print(f"评分缓存写入: {PANEL_CACHE_PATH}")

    if V3_SCORE_COL not in panel.columns:
        raise ValueError(f"缺少 {V3_SCORE_COL}，请先完成 scoring.py v3 接入")
    if CACHE_SCORED_PANEL_ONLY:
        print("评分缓存完成（CACHE_SCORED_PANEL_ONLY=1），退出。")
        return

    dates = sorted(panel["trade_date"].unique())
    seg_map, ranges = split_three_segments(dates)
    print("\n--- 时间三段 ---")
    for k in ("1", "2", "3"):
        print(f"  Segment {k}: {ranges[k]}")

    rows: list[dict] = []
    wf_folds = WF_FOLDS
    if WF_ONLY_FOLD:
        wanted = {part.strip() for part in WF_ONLY_FOLD.split(',') if part.strip()}
        wf_folds = [fold for fold in WF_FOLDS if f"{fold[0]}->{fold[1]}" in wanted or f"{fold[0]}-{fold[1]}" in wanted]
        if not wf_folds:
            raise ValueError(f"WF_ONLY_FOLD 未命中任何 fold: {WF_ONLY_FOLD}")
        print(f"仅运行 fold: {', '.join(f'{a}->{b}' for a, b in wf_folds)}")
    for seg_in, seg_out in wf_folds:
        in_dates, out_dates = seg_map[seg_in], seg_map[seg_out]
        df_in = panel[panel["trade_date"].isin(in_dates)].copy()
        df_out = panel[panel["trade_date"].isin(out_dates)].copy()

        m_v2_in = run_period(df_in, LEGACY_V2_SCORE_COL, PRIMARY_ELIGIBLE_COL, "v2")
        m_v3_in = run_period(df_in, V3_SCORE_COL, V3_ELIGIBLE_COL, "v3")
        m_v2_out = run_period(df_out, LEGACY_V2_SCORE_COL, PRIMARY_ELIGIBLE_COL, "v2")
        m_v3_out = run_period(df_out, V3_SCORE_COL, V3_ELIGIBLE_COL, "v3")

        row = {
            "segment_in": seg_in,
            "segment_out": seg_out,
            "in_range": ranges[seg_in],
            "out_range": ranges[seg_out],
            "top_n": TOP_N,
            "rebalance_freq": REBALANCE_FREQ,
        }
        row.update(metrics_row("v2_in_", m_v2_in))
        row.update(metrics_row("v3_in_", m_v3_in))
        row.update(metrics_row("v2_out_", m_v2_out))
        row.update(metrics_row("v3_out_", m_v3_out))
        row["v3_out_sharpe_minus_v2"] = row["v3_out_sharpe"] - row["v2_out_sharpe"]
        rows.append(row)

        print(
            f"\n{seg_in}→{seg_out}: v2 out Sharpe={row['v2_out_sharpe']:.2f}, "
            f"v3 out Sharpe={row['v3_out_sharpe']:.2f} "
            f"(Δ={row['v3_out_sharpe_minus_v2']:+.2f})"
        )

    df = pd.DataFrame(rows)
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    df.to_csv(OUTPUT_PATH, index=False)

    mean_v2_out = float(df["v2_out_sharpe"].mean())
    mean_v3_out = float(df["v3_out_sharpe"].mean())
    min_v2_out = float(df["v2_out_sharpe"].min())
    min_v3_out = float(df["v3_out_sharpe"].min())
    promote = mean_v3_out >= mean_v2_out and min_v3_out >= min_v2_out * 0.8

    summary_lines = [
        "# v3 Walk-Forward 摘要",
        "",
        f"- TopN={TOP_N}, rebalance={REBALANCE_FREQ}d",
        f"- v2 样本外 Sharpe 均值/最小: {mean_v2_out:.2f} / {min_v2_out:.2f}",
        f"- v3 样本外 Sharpe 均值/最小: {mean_v3_out:.2f} / {min_v3_out:.2f}",
        f"- v3 相对 v2 均值差: {mean_v3_out - mean_v2_out:+.2f}",
        "",
        f"**初步结论**：{'v3 样本外不劣于 v2，可继续 paper 跟踪' if promote else 'v3 样本外优势不稳定，暂不切生产'}",
        "",
        f"明细 CSV: `{OUTPUT_PATH}`",
    ]
    with open(OUTPUT_SUMMARY, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines) + "\n")

    print(f"\n写入: {OUTPUT_PATH}")
    print(f"摘要: {OUTPUT_SUMMARY}")
    print("\n=== 样本外行 ===")
    print(
        df[
            [
                "segment_in",
                "segment_out",
                "v2_out_sharpe",
                "v3_out_sharpe",
                "v3_out_sharpe_minus_v2",
                "v2_out_max_drawdown",
                "v3_out_max_drawdown",
            ]
        ].to_string(index=False, float_format=lambda x: f"{x:.3f}")
    )

    # ----- Top10 次日 hit_1d（v2 vs v3，按时间三等分）-----
    if WF_SKIP_HIT1D:
        print("\n跳过 Top10 次日 hit_1d（WF_SKIP_HIT1D=1）")
        return

    hit_rows: list[dict] = []
    hit_summary: list[dict] = []
    for seg_id, seg_dates in seg_map.items():
        if len(seg_dates) < 15:
            continue
        sub = panel[panel["trade_date"].isin(seg_dates)].copy()
        d0, d1 = seg_dates[0], seg_dates[-1]
        for score_col, elig_col, ver in [
            (LEGACY_V2_SCORE_COL, PRIMARY_ELIGIBLE_COL, "v2"),
            (V3_SCORE_COL, V3_ELIGIBLE_COL, "v3"),
        ]:
            daily_hit = eval_topn_hit1d(
                sub,
                score_col=score_col,
                eligible_col=elig_col,
                top_n=TOP_N_HIT1D,
            )
            if daily_hit.empty:
                continue
            daily_hit["segment"] = seg_id
            daily_hit["version"] = ver
            hit_rows.extend(daily_hit.to_dict("records"))
            sm = summarize_hit1d(daily_hit, label=f"seg{seg_id}_{ver}")
            sm["segment"] = seg_id
            sm["version"] = ver
            sm["date_from"] = str(pd.Timestamp(d0).date())
            sm["date_to"] = str(pd.Timestamp(d1).date())
            hit_summary.append(sm)

    if hit_rows:
        hit_df = pd.DataFrame(hit_rows)
        hit_sum_df = pd.DataFrame(hit_summary)
        os.makedirs(os.path.dirname(OUTPUT_HIT1D_DAILY), exist_ok=True)
        hit_df.to_csv(OUTPUT_HIT1D_DAILY, index=False, encoding="utf-8-sig")
        hit_sum_df.to_csv(OUTPUT_HIT1D_SUMMARY, index=False, encoding="utf-8-sig")

        print(f"\n=== Walk-forward Top{TOP_N_HIT1D} hit_1d（次日）===")
        if not hit_sum_df.empty:
            pivot = hit_sum_df.pivot_table(index="segment", columns="version", values="hit_1d", aggfunc="first")
            print(pivot.to_string())

        hit_lines = [
            "# Walk-forward Top10 次日 hit_1d",
            "",
            f"- Top N: {TOP_N_HIT1D}",
            f"- 分段: 3（同 Sharpe walk-forward）",
            "",
            hit_sum_df.to_markdown(index=False) if not hit_sum_df.empty else "_无数据_",
        ]
        with open(OUTPUT_HIT1D_REPORT, "w", encoding="utf-8") as f:
            f.write("\n".join(hit_lines) + "\n")
        print(f"hit_1d 报告: {OUTPUT_HIT1D_REPORT}")


if __name__ == "__main__":
    main()
