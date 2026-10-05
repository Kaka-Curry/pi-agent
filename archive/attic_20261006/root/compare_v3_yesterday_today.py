# -*- coding: utf-8 -*-
"""
A/B 回测：HEAD（v3_old） vs 工作区（v3_new） vs v3_new + MACD（score_v3_macd）。
窗口 2025-01-07+（factor_slow 缓存起点，避免 749 日重建）。
"""

from __future__ import annotations

import os
from typing import Any

import numpy as np
import pandas as pd

from backtest_engine import (
    compare_rebalance_overlap,
    compute_avg_turnover,
    prepare_scored_panel,
    run_topn_equal_weight_backtest,
    summarize_nav_metrics,
)
from scoring import blend_score_v3_components, compute_macd_trend_scores
from scoring_config import (
    V3_ELIGIBLE_COL,
    V3_SCORE_COL,
    V3_TV_MACD_W_MACD,
    V3_TV_MACD_W_V3,
)
from v3_factor_filter import apply_v3_factor_filter
from v3_risk_controls import apply_v3_risk_pipeline

INPUT_PATH = "./data/input_data_with_factors.csv"
OUTPUT_DIR = "./output"
OUTPUT_METRICS = os.path.join(OUTPUT_DIR, "backtest_compare_v3_old_new_metrics.csv")
OUTPUT_OVERLAP = os.path.join(OUTPUT_DIR, "backtest_compare_v3_old_new_overlap.csv")
OUTPUT_MACD_OVERLAP = os.path.join(OUTPUT_DIR, "backtest_compare_v3_old_new_macd_overlap.csv")
OUTPUT_SUMMARY = os.path.join(OUTPUT_DIR, "backtest_compare_v3_old_new_summary.md")

TOP_N = 5
REBALANCE_FREQ = 5
WINDOW_START = pd.Timestamp("2025-01-07")

# HEAD scoring_config（v3_old）
OLD_V3_WEIGHTS = {"wl": 0.15, "wr": 0.40, "wv": 0.40, "wf": 0.05}
OLD_V2_CORE = {"trend": 0.40 / 0.70, "vol": 0.20 / 0.70, "ram": 0.10 / 0.70}

# 工作区 scoring_config（v3_new）
NEW_V3_WEIGHTS = {"wl": 0.30, "wr": 0.15, "wv": 0.40, "wf": 0.15}
NEW_V2_CORE = {"trend": 0.48 / 0.70, "vol": 0.10 / 0.70, "ram": 0.12 / 0.70}

SCORE_OLD = "score_v3_old"
SCORE_NEW = "score_v3_new"
SCORE_MACD = "score_v3_macd"


def _require_columns(df: pd.DataFrame, cols: list[str]) -> None:
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValueError(f"面板缺少列: {missing}")


def _v2_core_factor(df: pd.DataFrame, core_weights: dict[str, float]) -> pd.Series:
    trend = pd.to_numeric(df["score_trend_60"], errors="coerce")
    vol = pd.to_numeric(df["vol_factor"], errors="coerce")
    ram = pd.to_numeric(df["score_ram_60"], errors="coerce")
    return (
        core_weights["trend"] * trend
        + core_weights["vol"] * vol
        + core_weights["ram"] * ram
    )


def _rebuild_v3_score_column(
    df: pd.DataFrame,
    *,
    out_col: str,
    v3_weights: dict[str, float],
    v2_core: dict[str, float],
) -> pd.DataFrame:
    """从组件列重混 v3（含 factor 过滤 + 风控），与 apply_score_v3_columns 口径一致。"""
    _require_columns(
        df,
        [
            "score_v3_launch",
            "score_v3_reversal",
            "score_v3_rhythm",
            "score_trend_60",
            "vol_factor",
            "score_ram_60",
            V3_ELIGIBLE_COL,
            "ts_code",
            "trade_date",
            "close",
        ],
    )

    out = df.copy()
    out[out_col] = np.nan
    panel_cols = [c for c in ("ts_code", "trade_date", "close", "ret_1d") if c in out.columns]

    for _, sub in out.groupby("trade_date", sort=True):
        eligible = sub[V3_ELIGIBLE_COL].astype(bool)
        if not eligible.any():
            continue

        sub_elig = sub.loc[eligible]
        factor = _v2_core_factor(sub_elig, v2_core)
        launch = pd.to_numeric(sub_elig["score_v3_launch"], errors="coerce")
        reversal = pd.to_numeric(sub_elig["score_v3_reversal"], errors="coerce")
        rhythm = pd.to_numeric(sub_elig["score_v3_rhythm"], errors="coerce")

        base = blend_score_v3_components(
            sub_elig,
            wl=v3_weights["wl"],
            wr=v3_weights["wr"],
            wv=v3_weights["wv"],
            wf=v3_weights["wf"],
            launch=launch,
            reversal=reversal,
            rhythm=rhythm,
            factor=factor,
            reversal_regime=None,
        )
        raw = apply_v3_factor_filter(sub_elig, base, factor)
        panel = sub[panel_cols] if panel_cols else sub_elig
        final = apply_v3_risk_pipeline(panel, sub_elig, raw)
        out.loc[sub_elig.index, out_col] = final

    return out


def _attach_macd_panel(
    df: pd.DataFrame,
    prices: pd.DataFrame,
    *,
    base_score_col: str,
    out_col: str = SCORE_MACD,
    w_v3: float = V3_TV_MACD_W_V3,
    w_macd: float = V3_TV_MACD_W_MACD,
) -> pd.DataFrame:
    """按 trade_date 计算 MACD_Trend 并混合 base_score_col → out_col。"""
    out = df.copy()
    out[out_col] = np.nan
    out["score_macd_trend"] = np.nan

    price_cols = prices[["ts_code", "trade_date", "close"]].copy()
    if not np.issubdtype(price_cols["trade_date"].dtype, np.datetime64):
        price_cols["trade_date"] = pd.to_datetime(price_cols["trade_date"])

    for trade_date, sub in out.groupby("trade_date", sort=True):
        ts = pd.Timestamp(trade_date)
        macd_scores = compute_macd_trend_scores(price_cols, ts)
        macd_trend = sub["ts_code"].astype(str).map(macd_scores)
        out.loc[sub.index, "score_macd_trend"] = macd_trend

        elig_idx = sub.index[
            sub[V3_ELIGIBLE_COL].astype(bool).values & macd_trend.notna().values
        ]
        if len(elig_idx) == 0 or base_score_col not in sub.columns:
            continue

        macd_rank = macd_trend.loc[elig_idx].rank(pct=True, method="average")
        base = pd.to_numeric(out.loc[elig_idx, base_score_col], errors="coerce")
        out.loc[elig_idx, out_col] = (w_v3 * base + w_macd * macd_rank).clip(0.0, 1.0)

    return out


def _filter_window(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["trade_date"] >= WINDOW_START].copy()


def _run_arm(
    df: pd.DataFrame,
    *,
    score_col: str,
    label: str,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    nav, hold = run_topn_equal_weight_backtest(
        df,
        score_col=score_col,
        eligible_col=V3_ELIGIBLE_COL,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
        version_label=label,
    )
    metrics = summarize_nav_metrics(nav, version=label)
    metrics["score_col"] = score_col
    metrics["avg_turnover"] = compute_avg_turnover(hold, TOP_N)
    metrics["window_start"] = WINDOW_START.strftime("%Y-%m-%d")
    metrics["window_end"] = pd.Timestamp(df["trade_date"].max()).strftime("%Y-%m-%d")
    metrics["top_n"] = TOP_N
    metrics["rebalance_freq"] = REBALANCE_FREQ
    return nav, hold, metrics


def _overlap_summary(df_overlap: pd.DataFrame) -> dict[str, float]:
    return {
        "mean_overlap_count": float(df_overlap["overlap_count"].mean()),
        "mean_jaccard_similarity": float(df_overlap["jaccard_similarity"].mean()),
    }


def _write_summary_md(
    df_metrics: pd.DataFrame,
    overlap_old_new: dict[str, float],
    overlap_new_macd: dict[str, float],
) -> str:
    lines = [
        "# v3 配置 A/B 回测（HEAD vs 工作区 vs MACD）",
        "",
        f"- 窗口：`{WINDOW_START.date()}` 起（factor_slow 缓存可用）",
        f"- TopN={TOP_N}，调仓频率={REBALANCE_FREQ} 日，eligible=`{V3_ELIGIBLE_COL}`",
        "- 无择时、无手续费；与 compare_backtest_v2_v3 口径一致",
        "",
        "## 配置差异",
        "",
        "| 项 | v3_old (HEAD) | v3_new (工作区) |",
        "|---|---:|---:|",
        "| V3_W_LAUNCH | 0.15 | 0.30 |",
        "| V3_W_REVERSAL | 0.40 | 0.15 |",
        "| V3_W_VOLUME_RHYTHM | 0.40 | 0.40 |",
        "| V3_W_FACTOR | 0.05 | 0.15 |",
        "| v2 core trend/vol/ram | 0.571/0.286/0.143 | 0.686/0.143/0.171 |",
        "| MACD 生产接入 | 否 | 是（本脚本 macd 臂单独测） |",
        "",
        "## 收益风险指标",
        "",
    ]

    show_cols = [
        "version",
        "total_return",
        "annual_return",
        "max_drawdown",
        "sharpe",
        "avg_turnover",
        "trading_days",
    ]
    tbl = df_metrics[show_cols].copy()
    for c in ("total_return", "annual_return", "max_drawdown", "sharpe", "avg_turnover"):
        if c in tbl.columns:
            tbl[c] = tbl[c].map(lambda x: f"{x:.4f}" if pd.notna(x) else "nan")
    lines.append("| " + " | ".join(show_cols) + " |")
    lines.append("| " + " | ".join(["---"] * len(show_cols)) + " |")
    for _, row in tbl.iterrows():
        lines.append("| " + " | ".join(str(row[c]) for c in show_cols) + " |")

    lines.extend(
        [
            "",
            "## 调仓重合",
            "",
            f"- v3_old vs v3_new：平均重合 {overlap_old_new['mean_overlap_count']:.2f}/{TOP_N}，"
            f"Jaccard {overlap_old_new['mean_jaccard_similarity']:.2%}",
            f"- v3_new vs v3_macd：平均重合 {overlap_new_macd['mean_overlap_count']:.2f}/{TOP_N}，"
            f"Jaccard {overlap_new_macd['mean_jaccard_similarity']:.2%}",
            "",
            "## 解读",
            "",
        ]
    )

    old = df_metrics[df_metrics["version"] == "v3_old"].iloc[0]
    new = df_metrics[df_metrics["version"] == "v3_new"].iloc[0]
    macd = df_metrics[df_metrics["version"] == "v3_macd"].iloc[0]

    ret_delta = float(new["total_return"]) - float(old["total_return"])
    sharpe_delta = (
        float(new["sharpe"]) - float(old["sharpe"])
        if pd.notna(new["sharpe"]) and pd.notna(old["sharpe"])
        else np.nan
    )
    macd_ret_delta = float(macd["total_return"]) - float(new["total_return"])
    macd_sharpe_delta = (
        float(macd["sharpe"]) - float(new["sharpe"])
        if pd.notna(macd["sharpe"]) and pd.notna(new["sharpe"])
        else np.nan
    )

    lines.append(
        f"- 工作区相对 HEAD：total_return {ret_delta:+.1f}（NAV 倍数差），sharpe {sharpe_delta:+.2f}。"
    )
    lines.append(
        f"- MACD 相对 v3_new：total_return {macd_ret_delta:+.1f}，sharpe {macd_sharpe_delta:+.2f}，"
        f"Jaccard {overlap_new_macd['mean_jaccard_similarity']:.2%}。"
    )

    enter_macd = (
        macd_ret_delta > 0
        and (pd.isna(macd_sharpe_delta) or macd_sharpe_delta >= -0.05)
        and overlap_new_macd["mean_jaccard_similarity"] >= 0.5
    )
    if enter_macd:
        rec = (
            "建议将 `score_v3_macd` 纳入回测主口径做进一步 walk-forward 验证"
            "（本窗口收益/Sharpe 不劣于 v3_new，且持仓重合较高）。"
        )
    elif macd_ret_delta > 0 and overlap_new_macd["mean_jaccard_similarity"] < 0.5:
        rec = "MACD 有收益改善但换手/持仓变化较大；可保留为 paper AB 臂，暂不建议直接替换生产 score_v3。"
    else:
        rec = "本窗口 MACD 混合未明显优于 v3_new；暂不建议将 score_v3_macd 并入回测主口径。"
    lines.append(f"- **结论**：{rec}")
    lines.append("")

    text = "\n".join(lines)
    with open(OUTPUT_SUMMARY, "w", encoding="utf-8") as f:
        f.write(text)
    return text


def main() -> None:
    print("compare_v3_yesterday_today — HEAD vs 工作区 vs MACD")
    print(f"  窗口 >= {WINDOW_START.date()}, TopN={TOP_N}, rebalance={REBALANCE_FREQ}")

    if not os.path.exists(INPUT_PATH):
        raise FileNotFoundError(f"缺少 {INPUT_PATH}，请先运行 script_0a_calculate_factors.py")

    base_df = pd.read_csv(INPUT_PATH, parse_dates=["trade_date"])
    print("横截面评分（全历史一次，再截窗）...")
    df_scored_full = prepare_scored_panel(base_df)
    df_scored = _filter_window(df_scored_full)

    _require_columns(
        df_scored,
        [
            V3_SCORE_COL,
            "score_v3_launch",
            "score_v3_reversal",
            "score_v3_rhythm",
            "score_trend_60",
            "vol_factor",
            "score_ram_60",
        ],
    )

    print("重混 v3_old（HEAD 权重 + 旧 v2 core）...")
    df_scored = _rebuild_v3_score_column(
        df_scored,
        out_col=SCORE_OLD,
        v3_weights=OLD_V3_WEIGHTS,
        v2_core=OLD_V2_CORE,
    )

    print("v3_new：使用当前 score_v3（工作区配置）...")
    df_scored[SCORE_NEW] = pd.to_numeric(df_scored[V3_SCORE_COL], errors="coerce")

    print("计算 score_v3_macd（按日 MACD + 混合 v3_new）...")
    df_scored = _attach_macd_panel(
        df_scored,
        base_df,
        base_score_col=SCORE_NEW,
        out_col=SCORE_MACD,
    )

    arms = [
        (SCORE_OLD, "v3_old"),
        (SCORE_NEW, "v3_new"),
        (SCORE_MACD, "v3_macd"),
    ]

    metrics_rows: list[dict[str, Any]] = []
    holdings: dict[str, pd.DataFrame] = {}

    for score_col, label in arms:
        print(f"\n>>> 回测 {label}: {score_col}")
        _, hold, m = _run_arm(df_scored, score_col=score_col, label=label)
        metrics_rows.append(m)
        holdings[label] = hold

    df_metrics = pd.DataFrame(metrics_rows)
    df_overlap = compare_rebalance_overlap(holdings["v3_old"], holdings["v3_new"], TOP_N)
    df_macd_overlap = compare_rebalance_overlap(holdings["v3_new"], holdings["v3_macd"], TOP_N)

    overlap_old_new = _overlap_summary(df_overlap)
    overlap_new_macd = _overlap_summary(df_macd_overlap)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    df_metrics.to_csv(OUTPUT_METRICS, index=False)
    df_overlap.to_csv(OUTPUT_OVERLAP, index=False)
    df_macd_overlap.to_csv(OUTPUT_MACD_OVERLAP, index=False)
    _write_summary_md(df_metrics, overlap_old_new, overlap_new_macd)

    print("\n=== 收益风险指标 ===")
    print(
        df_metrics[
            ["version", "total_return", "max_drawdown", "sharpe", "avg_turnover"]
        ].to_string(index=False, float_format=lambda x: f"{x:.4f}")
    )
    print("\n=== 调仓重合 ===")
    print(
        f"v3_old vs v3_new: Jaccard={overlap_old_new['mean_jaccard_similarity']:.2%}, "
        f"overlap={overlap_old_new['mean_overlap_count']:.2f}/{TOP_N}"
    )
    print(
        f"v3_new vs v3_macd: Jaccard={overlap_new_macd['mean_jaccard_similarity']:.2%}, "
        f"overlap={overlap_new_macd['mean_overlap_count']:.2f}/{TOP_N}"
    )
    print("\n=== 输出 ===")
    for p in (OUTPUT_METRICS, OUTPUT_OVERLAP, OUTPUT_MACD_OVERLAP, OUTPUT_SUMMARY):
        print(f"  {p}")


if __name__ == "__main__":
    main()
