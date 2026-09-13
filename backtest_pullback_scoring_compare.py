# -*- coding: utf-8 -*-
"""
回踩打分：离散三档 vs 连续分段线性 — 同口径 Top5 / 5 日调仓回测对比。
输出：output/backtest_pullback_scoring_compare.csv、output/pullback_scoring_compare_report.md
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from pathlib import Path

from backtest_engine import compute_avg_turnover, run_topn_equal_weight_backtest, summarize_nav_metrics
from scoring import (
    V2_REQUIRED_FACTORS,
    calc_pullback_score,
    get_v2_weights,
    score_panel_by_date,
)
from scoring_config import (
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
    V2_PULLBACK_CONTINUOUS_FAR,
    V2_PULLBACK_CONTINUOUS_MID,
    V2_PULLBACK_CONTINUOUS_OUTER,
    V2_PULLBACK_HALF_WIDTH,
)

ROOT = Path(__file__).resolve().parent
INPUT_PATH = ROOT / "data" / "input_data_with_factors.csv"
OUT_CSV = ROOT / "output" / "backtest_pullback_scoring_compare.csv"
OUT_MD = ROOT / "output" / "pullback_scoring_compare_report.md"

TOP_N = 5
REBALANCE_FREQ = 5


def prepare_base_panel(path: Path) -> pd.DataFrame:
    base = pd.read_csv(path, parse_dates=["trade_date"])
    base = base.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)
    base["daily_ret"] = base.groupby("ts_code")["close"].pct_change()
    missing = [c for c in V2_REQUIRED_FACTORS if c not in base.columns]
    if missing:
        raise ValueError(f"缺少 v2 因子列: {missing}")
    return base


def score_panel_pullback_mode(base: pd.DataFrame, mode: str) -> pd.DataFrame:
    out = base.copy()
    if not np.issubdtype(out["trade_date"].dtype, np.datetime64):
        out["trade_date"] = pd.to_datetime(out["trade_date"].astype(str), format="%Y%m%d", errors="coerce")
    out = out.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)
    out["daily_ret"] = out.groupby("ts_code")["close"].pct_change()
    return score_panel_by_date(out, pullback_mode=mode)


def pullback_distribution(base: pd.DataFrame, mode: str) -> dict:
    last = base.sort_values("trade_date").groupby("ts_code", as_index=False).last()
    pb = calc_pullback_score(last["bias_ma20"], mode=mode).dropna()
    return {
        "mode": mode,
        "n": int(len(pb)),
        "unique": int(pb.nunique()),
        "min": float(pb.min()),
        "p25": float(pb.quantile(0.25)),
        "median": float(pb.median()),
        "p75": float(pb.quantile(0.75)),
        "max": float(pb.max()),
    }


def rank_overlap(discrete: pd.DataFrame, continuous: pd.DataFrame) -> dict:
    a = discrete[["trade_date", "ts_code", PRIMARY_RANK_COL]].rename(
        columns={PRIMARY_RANK_COL: "rank_d"}
    )
    b = continuous[["trade_date", "ts_code", PRIMARY_RANK_COL]].rename(
        columns={PRIMARY_RANK_COL: "rank_c"}
    )
    m = a.merge(b, on=["trade_date", "ts_code"], how="inner")
    m = m.dropna(subset=["rank_d", "rank_c"])
    if m.empty:
        return {"top5_overlap_pct": np.nan, "rank_spearman": np.nan, "n_pairs": 0}
    rows = []
    for _, g in m.groupby("trade_date", sort=True):
        d_top = set(g.nsmallest(TOP_N, "rank_d")["ts_code"])
        c_top = set(g.nsmallest(TOP_N, "rank_c")["ts_code"])
        rows.append(len(d_top & c_top) / TOP_N)
    top5_overlap = float(np.mean(rows)) if rows else np.nan
    spearman = float(m["rank_d"].corr(m["rank_c"], method="spearman"))
    return {
        "top5_overlap_pct": top5_overlap,
        "rank_spearman": spearman,
        "n_pairs": int(len(m)),
    }


def run_backtest(scored: pd.DataFrame, label: str) -> dict:
    nav, hold = run_topn_equal_weight_backtest(
        scored,
        score_col=PRIMARY_SCORE_COL,
        eligible_col=PRIMARY_ELIGIBLE_COL,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
    )
    m = summarize_nav_metrics(nav, version=label)
    m["avg_turnover"] = compute_avg_turnover(hold, TOP_N)
    m["pullback_mode"] = label
    return m


def build_report(
    metrics: list[dict],
    dist: list[dict],
    overlap: dict,
    weights: dict,
) -> str:
    df = pd.DataFrame(metrics)
    lines = [
        "# 回踩打分：离散 vs 连续 回测对比",
        "",
        "## 设定",
        f"- 回测口径：Top{TOP_N} / {REBALANCE_FREQ} 日调仓，与 `backtest_demo.py` 一致（含 CTA 融合）",
        f"- 连续回踩：|bias|≤{V2_PULLBACK_HALF_WIDTH:.0%}→1.0；"
        f"→{V2_PULLBACK_CONTINUOUS_OUTER:.0%}→{V2_PULLBACK_CONTINUOUS_MID}；"
        f"→{V2_PULLBACK_CONTINUOUS_FAR:.0%}→0",
        f"- score_v2 权重：trend={weights['trend']} pullback={weights['pullback']} "
        f"vol={weights['vol']} ram={weights['ram']}",
        "",
        "## 分布（最新截面）",
        "",
        "| 模式 | 唯一值数 | min | p25 | median | p75 | max |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for d in dist:
        lines.append(
            f"| {d['mode']} | {d['unique']} | {d['min']:.3f} | {d['p25']:.3f} | "
            f"{d['median']:.3f} | {d['p75']:.3f} | {d['max']:.3f} |"
        )
    lines.extend(
        [
            "",
            "## 排名一致性（全日截面配对）",
            f"- Top5 重合率（按日平均）：{overlap.get('top5_overlap_pct', np.nan):.1%}",
            f"- rank_today_v2 Spearman：{overlap.get('rank_spearman', np.nan):.3f}",
            "",
            "## 回测绩效",
            "",
            "| 模式 | 总收益 | 年化 | 最大回撤 | Sharpe | 平均换手 |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for _, r in df.iterrows():
        lines.append(
            f"| {r['pullback_mode']} | {r['total_return']:.1%} | {r['annual_return']:.1%} | "
            f"{r['max_drawdown']:.1%} | {r['sharpe']:.2f} | {r['avg_turnover']:.2f} |"
        )
    d_row = df[df["pullback_mode"] == "discrete"].iloc[0]
    c_row = df[df["pullback_mode"] == "continuous"].iloc[0]
    d_sh, c_sh = d_row["sharpe"], c_row["sharpe"]
    if c_sh > d_sh:
        verdict = (
            f"连续回踩 Sharpe **更高**（{c_sh:.2f} vs {d_sh:.2f}）。"
            "可将 `scoring_config.V2_PULLBACK_SCORING_MODE` 设为 `\"continuous\"`。"
        )
    elif c_sh < d_sh:
        verdict = (
            f"离散三档 Sharpe **更高**（{d_sh:.2f} vs {c_sh:.2f}）。"
            "建议暂保留 `V2_PULLBACK_SCORING_MODE = \"discrete\"`。"
        )
    else:
        verdict = "两者 Sharpe 接近，可按展示需求选择连续分。"
    lines.extend(["", "## 建议", "", verdict, ""])
    return "\n".join(lines)


def main() -> None:
    if not INPUT_PATH.exists():
        raise FileNotFoundError(INPUT_PATH)

    print("backtest_pullback_scoring_compare — discrete vs continuous pullback")
    base = prepare_base_panel(INPUT_PATH)
    weights = get_v2_weights()

    scored_d = score_panel_pullback_mode(base, "discrete")
    scored_c = score_panel_pullback_mode(base, "continuous")

    dist = [
        pullback_distribution(base, "discrete"),
        pullback_distribution(base, "continuous"),
    ]
    overlap = rank_overlap(scored_d, scored_c)

    metrics = [
        run_backtest(scored_d, "discrete"),
        run_backtest(scored_c, "continuous"),
    ]

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(metrics).to_csv(OUT_CSV, index=False)
    OUT_MD.write_text(
        build_report(metrics, dist, overlap, weights), encoding="utf-8"
    )

    print(f"已写入: {OUT_CSV}")
    print(f"已写入: {OUT_MD}")
    for m in metrics:
        print(
            f"  {m['pullback_mode']}: Sharpe={m['sharpe']:.2f} "
            f"ann={m['annual_return']:.1%} MDD={m['max_drawdown']:.1%}"
        )
    print(
        f"Top5 overlap={overlap['top5_overlap_pct']:.1%} "
        f"rank_spearman={overlap['rank_spearman']:.3f}"
    )


if __name__ == "__main__":
    main()
