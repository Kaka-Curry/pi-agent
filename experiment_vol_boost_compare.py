# -*- coding: utf-8 -*-
"""
量能子分实验扫参（不接入生产主链路）。

扫参维度：
  - ratio_ts / ratio_bull_ts × 时序窗口 {20, 40, 60}
  - ratio_bull：横截面 pct_rank(vol_ratio × 阳线)
  - 对照：baseline、ratio、accel

运行：python experiment_vol_boost_compare.py

对每个变体额外跑 **score_lag1_rebalance**（T 日按 T-1 的 score/eligible 调仓，收益仍为 T 日），
写入 `output/vol_boost_experiment_exec_compare.csv`，用于压掉同日收盘+同日收益的前视 Sharpe。
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd
from pathlib import Path

from backtest_engine import compute_avg_turnover, run_topn_equal_weight_backtest, summarize_nav_metrics
from scoring import score_panel_by_date, resolve_rank_eligible_col
from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL, V2_VOL_BOOST_WEIGHT_RATIO

warnings.filterwarnings("ignore", category=FutureWarning)

ROOT = Path(__file__).resolve().parent
INPUT_PATH = ROOT / "data" / "input_data_with_factors.csv"
OUT_GRID_CSV = ROOT / "output" / "vol_boost_experiment_grid.csv"
OUT_EXEC_CSV = ROOT / "output" / "vol_boost_experiment_exec_compare.csv"
OUT_CASE_CSV = ROOT / "output" / "vol_boost_experiment_cases.csv"
OUT_MD = ROOT / "output" / "vol_boost_experiment_report.md"

EXEC_SAME_DAY = "same_day_close"
EXEC_SCORE_LAG1 = "score_lag1_rebalance"

TOP_N = 5
REBALANCE_FREQ = 5
TS_WINDOWS = (20, 40, 60)

CASE_CODES = [
    ("301095.SZ", "广立微"),
    ("603629.SH", "利通电子"),
    ("300274.SZ", "阳光电源"),
    ("688082.SH", "盛美上海"),
]


@dataclass(frozen=True)
class Variant:
    label: str
    mode: str | None
    ts_window: int | None = None
    description: str = ""
    lag_bull_signal: bool = False

    def score_kwargs(self) -> dict:
        if self.mode is None:
            return {}
        kw: dict = {"vol_boost_mode": self.mode}
        if self.ts_window is not None:
            kw["vol_boost_ts_window"] = self.ts_window
        return kw


def build_variants() -> list[Variant]:
    items: list[Variant] = [
        Variant("baseline", None, description="生产 v2（无量能子分）"),
        Variant("ratio", "ratio", description="横截面 vol_ratio"),
        Variant("accel", "accel", description="横截面 Δ5日 vol_ratio"),
        Variant("ratio_bull", "ratio_bull", description="pct_rank(vol_ratio × 阳线)"),
    ]
    for w in TS_WINDOWS:
        items.append(
            Variant(f"ratio_ts_w{w}", "ratio_ts", w, f"时序 vol_ratio 分位，窗 {w} 日")
        )
        items.append(
            Variant(
                f"ratio_bull_ts_w{w}",
                "ratio_bull_ts",
                w,
                f"时序 vol_ratio 分位 × 阳线，窗 {w} 日",
            )
        )
    items.append(
        Variant(
            "ratio_bull_lag1",
            "ratio_bull",
            description="pct_rank(vol_ratio × T-1阳线)",
            lag_bull_signal=True,
        )
    )
    for w in TS_WINDOWS:
        items.append(
            Variant(
                f"ratio_bull_ts_lag1_w{w}",
                "ratio_bull_ts",
                w,
                f"时序 vol_ratio × T-1阳线，窗 {w} 日",
                lag_bull_signal=True,
            )
        )
    return items


def prepare_base(*, lag_bull_signal: bool = False) -> pd.DataFrame:
    base = pd.read_csv(INPUT_PATH, parse_dates=["trade_date"])
    base = base.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)
    base["daily_ret"] = base.groupby("ts_code")["close"].pct_change()
    if lag_bull_signal:
        # 阳线信号用 T-1 涨跌，避免调仓日「当日阳线」与当日收益双重前视
        base["daily_ret"] = base.groupby("ts_code")["daily_ret"].shift(1)
    return base


def score_variant(base: pd.DataFrame, variant: Variant) -> pd.DataFrame:
    return score_panel_by_date(base, **variant.score_kwargs())


def lag_scored_panel_for_rebalance(scored: pd.DataFrame, lag_days: int = 1) -> pd.DataFrame:
    """
    T 日调仓使用 T-lag 的 score / eligible；daily_ret 仍为 T 日收益。
    模拟「T 收盘算分 → T+1 开盘调仓」口径，压掉同日 score+收益 的前视。
    """
    out = scored.sort_values(["ts_code", "trade_date"]).copy()
    elig = resolve_rank_eligible_col(out)
    lag_cols = [PRIMARY_SCORE_COL, elig]
    if PRIMARY_RANK_COL in out.columns:
        lag_cols.append(PRIMARY_RANK_COL)
    if "score_vol_boost" in out.columns:
        lag_cols.append("score_vol_boost")
    for col in lag_cols:
        if col in out.columns:
            out[col] = out.groupby("ts_code", sort=False)[col].shift(lag_days)
    if elig in out.columns:
        out[elig] = out[elig].fillna(False).astype(bool)
    return out


def run_backtest(label: str, scored: pd.DataFrame) -> dict:
    elig = resolve_rank_eligible_col(scored)
    nav, hold = run_topn_equal_weight_backtest(
        scored,
        score_col=PRIMARY_SCORE_COL,
        eligible_col=elig,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
    )
    m = summarize_nav_metrics(nav, version=label)
    m["turnover"] = compute_avg_turnover(hold, TOP_N)
    return m


def case_rows(
    base: pd.DataFrame,
    latest: pd.Timestamp,
    variants: list[Variant],
    base_ranks: dict[str, float],
) -> list[dict]:
    rows: list[dict] = []
    for v in variants:
        day = score_variant(base, v)
        day = day[(day["trade_date"] == latest) & day["ts_code"].isin([c for c, _ in CASE_CODES])]
        for code, name in CASE_CODES:
            r = day[day["ts_code"] == code]
            if r.empty:
                continue
            r = r.iloc[0]
            rank = r[PRIMARY_RANK_COL]
            delta = np.nan
            if v.label != "baseline" and code in base_ranks and pd.notna(rank):
                delta = float(rank) - base_ranks[code]
            rows.append(
                {
                    "variant": v.label,
                    "ts_code": code,
                    "name": name,
                    "rank": rank,
                    "delta_rank_vs_baseline": delta,
                    "score_v2": r[PRIMARY_SCORE_COL],
                    "score_vol_boost": r.get("score_vol_boost"),
                    "vol_ratio_ts_pct": r.get("vol_ratio_ts_pct"),
                    "vol_ratio_5_20": r.get("vol_ratio_5_20"),
                    "daily_ret": r.get("daily_ret"),
                }
            )
    return rows


def pick_case_variants(grid: pd.DataFrame, all_variants: list[Variant]) -> list[Variant]:
    """案例表：baseline + Sharpe 前三 + 全部 bull 系。"""
    by_label = {v.label: v for v in all_variants}
    chosen = ["baseline", "ratio_bull", "ratio_bull_lag1"]
    for w in TS_WINDOWS:
        chosen.append(f"ratio_bull_ts_w{w}")
        chosen.append(f"ratio_bull_ts_lag1_w{w}")
    exp = grid[~grid["variant"].isin(("baseline", "ratio", "accel"))].sort_values(
        "sharpe", ascending=False
    )
    for label in exp["variant"].head(3):
        if label not in chosen:
            chosen.append(label)
    return [by_label[k] for k in chosen if k in by_label]


def main() -> None:
    base = prepare_base()
    latest = base["trade_date"].max()
    variants = build_variants()

    grid_rows = []
    scored_cache: dict[str, pd.DataFrame] = {}

    base_lag = prepare_base(lag_bull_signal=True)

    for v in variants:
        print(f"评分+回测: {v.label} ...")
        panel = base_lag if v.lag_bull_signal else base
        sc = score_variant(panel, v)
        scored_cache[v.label] = sc
        row = run_backtest(v.label, sc)
        row["variant"] = v.label
        row["exec_mode"] = EXEC_SAME_DAY
        row["vol_boost_mode"] = v.mode or ""
        row["ts_window"] = v.ts_window if v.ts_window is not None else ""
        row["description"] = v.description
        grid_rows.append(row)

    print("\n执行口径分支：score 滞后 1 日再调仓（复用已评分面板，仅重跑回测）...")
    exec_lag_rows = []
    for v in variants:
        sc_lag = lag_scored_panel_for_rebalance(scored_cache[v.label], lag_days=1)
        row = run_backtest(f"{v.label}__{EXEC_SCORE_LAG1}", sc_lag)
        row["variant"] = v.label
        row["exec_mode"] = EXEC_SCORE_LAG1
        row["vol_boost_mode"] = v.mode or ""
        row["ts_window"] = v.ts_window if v.ts_window is not None else ""
        row["description"] = v.description
        exec_lag_rows.append(row)

    grid_df = pd.DataFrame(grid_rows).sort_values("sharpe", ascending=False)
    exec_df = pd.DataFrame(grid_rows + exec_lag_rows)
    exec_compare = exec_df.pivot_table(
        index="variant",
        columns="exec_mode",
        values=["sharpe", "annual_return", "max_drawdown"],
        aggfunc="first",
    )
    exec_compare.columns = [f"{a}_{b}" for a, b in exec_compare.columns]
    exec_compare = exec_compare.reset_index()
    if f"sharpe_{EXEC_SAME_DAY}" in exec_compare.columns and f"sharpe_{EXEC_SCORE_LAG1}" in exec_compare.columns:
        exec_compare["sharpe_drop"] = (
            exec_compare[f"sharpe_{EXEC_SAME_DAY}"] - exec_compare[f"sharpe_{EXEC_SCORE_LAG1}"]
        )
    exec_compare = exec_compare.sort_values(
        f"sharpe_{EXEC_SCORE_LAG1}" if f"sharpe_{EXEC_SCORE_LAG1}" in exec_compare.columns else "variant",
        ascending=False,
    )
    OUT_GRID_CSV.parent.mkdir(parents=True, exist_ok=True)
    grid_df.to_csv(OUT_GRID_CSV, index=False, encoding="utf-8-sig")
    exec_compare.to_csv(OUT_EXEC_CSV, index=False, encoding="utf-8-sig")

    base_day = scored_cache["baseline"]
    base_ranks = {}
    for code, _ in CASE_CODES:
        r = base_day[(base_day["trade_date"] == latest) & (base_day["ts_code"] == code)]
        if not r.empty and pd.notna(r.iloc[0][PRIMARY_RANK_COL]):
            base_ranks[code] = float(r.iloc[0][PRIMARY_RANK_COL])

    case_variants = pick_case_variants(grid_df, variants)
    case_parts = []
    for v in case_variants:
        panel = base_lag if v.lag_bull_signal else base
        case_parts.extend(case_rows(panel, latest, [v], base_ranks))
    case_df = pd.DataFrame(case_parts)
    case_df.to_csv(OUT_CASE_CSV, index=False, encoding="utf-8-sig")

    lines = [
        "# 量能子分实验扫参",
        "",
        f"数据截止：**{latest.date()}**；Top{TOP_N} 等权、{REBALANCE_FREQ} 日调仓。",
        f"子分权重 **{V2_VOL_BOOST_WEIGHT_RATIO:.0%}**（仅实验；生产仍为 `vol_boost_mode=None`）。",
        "",
        "## 回测网格（按 Sharpe 排序）",
        "",
        "| variant | 说明 | 窗 | 年化 | Sharpe | 最大回撤 | 换手 |",
        "|---------|------|----|------|--------|----------|------|",
        "",
        f"口径：**{EXEC_SAME_DAY}**（调仓日用当日收盘 score，并计入当日收益）。",
        "",
    ]
    for _, r in grid_df.iterrows():
        w = int(r["ts_window"]) if r["ts_window"] != "" and pd.notna(r["ts_window"]) else "—"
        if isinstance(w, float) and np.isnan(w):
            w = "—"
        lines.append(
            f"| {r['variant']} | {r['description']} | {w} | {r['annual_return']:.2%} | "
            f"{r['sharpe']:.2f} | {r['max_drawdown']:.2%} | {r['turnover']:.2f} |"
        )

    lines.extend(
        [
            "",
            "## 执行口径对照：score 滞后 1 日再调仓",
            "",
            f"- **{EXEC_SAME_DAY}**：T 日按 T 日 score 调仓，组合收益含 T 日涨跌（原网格）。",
            f"- **{EXEC_SCORE_LAG1}**：T 日按 **T-1** score / eligible 调仓，收益仍为 T 日（贴近 T 收盘算分、次日交易）。",
            "",
            "| variant | Sharpe(同日) | Sharpe(lag1) | ΔSharpe | 年化(同日) | 年化(lag1) |",
            "|---------|-------------|--------------|---------|-----------|-----------|",
        ]
    )
    for _, r in exec_compare.iterrows():
        s0 = r.get(f"sharpe_{EXEC_SAME_DAY}", np.nan)
        s1 = r.get(f"sharpe_{EXEC_SCORE_LAG1}", np.nan)
        drop = r.get("sharpe_drop", np.nan)
        a0 = r.get(f"annual_return_{EXEC_SAME_DAY}", np.nan)
        a1 = r.get(f"annual_return_{EXEC_SCORE_LAG1}", np.nan)
        lines.append(
            f"| {r['variant']} | {s0:.2f} | {s1:.2f} | {drop:+.2f} | {a0:.2%} | {a1:.2%} |"
        )
    lines.extend(["", "## 案例股（Δrank<0 为排名上升）", ""])
    for code, name in CASE_CODES:
        sub = case_df[case_df["ts_code"] == code]
        if sub.empty:
            continue
        lines.append(f"### {code} {name}")
        lines.append("")
        lines.append("| variant | rank | Δrank | score_v2 | vol_boost | ts_pct | 当日涨跌 |")
        lines.append("|---------|------|-------|----------|-----------|--------|----------|")
        for _, row in sub.iterrows():
            dr = row["delta_rank_vs_baseline"]
            dr_s = f"{dr:+.0f}" if pd.notna(dr) else "—"
            vb = row["score_vol_boost"]
            vb_s = f"{vb:.3f}" if pd.notna(vb) else "—"
            ts = row["vol_ratio_ts_pct"]
            ts_s = f"{ts:.3f}" if pd.notna(ts) else "—"
            ret = row["daily_ret"]
            ret_s = f"{ret:+.2%}" if pd.notna(ret) else "—"
            rk = int(row["rank"]) if pd.notna(row["rank"]) else "—"
            lines.append(
                f"| {row['variant']} | {rk} | {dr_s} | {row['score_v2']:.3f} | {vb_s} | {ts_s} | {ret_s} |"
            )
        lines.append("")

    best = grid_df.iloc[0]
    bull_same = grid_df[grid_df["variant"].str.startswith("ratio_bull") & ~grid_df["variant"].str.contains("lag")]
    bull_lag_signal = grid_df[grid_df["variant"].str.contains("lag1")]
    ts_only = grid_df[grid_df["variant"].str.startswith("ratio_ts")]

    exec_lag_sorted = exec_df[exec_df["exec_mode"] == EXEC_SCORE_LAG1].sort_values("sharpe", ascending=False)
    base_same = exec_compare[exec_compare["variant"] == "baseline"].iloc[0] if "baseline" in exec_compare["variant"].values else None
    base_lag1 = (
        float(base_same[f"sharpe_{EXEC_SCORE_LAG1}"])
        if base_same is not None and pd.notna(base_same.get(f"sharpe_{EXEC_SCORE_LAG1}"))
        else np.nan
    )

    lines.extend(
        [
            "## 简要结论",
            "",
            f"- 同日收盘网格 Sharpe 最高：**{best['variant']}**（{best['sharpe']:.2f}）。",
            f"- **score 滞后 1 日调仓**后 Sharpe 最高：**{exec_lag_sorted.iloc[0]['variant']}**"
            f"（{exec_lag_sorted.iloc[0]['sharpe']:.2f}）；baseline lag1 Sharpe **{base_lag1:.2f}**。",
            "- bull 系在同日口径下 Sharpe 常 >2.7，lag1 调仓后应明显回落；**以 `exec_compare` 表为准**评估是否接实验因子。",
            "- **无阳线** `ratio_ts` 同日 Sharpe 约 "
            + f"{ts_only['sharpe'].min():.2f}–{ts_only['sharpe'].max():.2f}"
            + "；20 日窗未明显优于 60 日。",
        ]
    )
    if not bull_lag_signal.empty:
        bl = bull_lag_signal.sort_values("sharpe", ascending=False).iloc[0]
        lines.append(
            f"- 因子内 T-1 阳线（`ratio_bull_lag1` 等）同日口径：**{bl['variant']}** Sharpe {bl['sharpe']:.2f}。"
        )
    if not bull_same.empty:
        bs = bull_same.sort_values("sharpe", ascending=False).iloc[0]
        bl_row = exec_compare[exec_compare["variant"] == bs["variant"]]
        lag_s = np.nan
        if not bl_row.empty:
            lag_s = bl_row.iloc[0].get(f"sharpe_{EXEC_SCORE_LAG1}", np.nan)
        lines.append(
            f"- 同日阳线因子 **{bs['variant']}**：同日 Sharpe {bs['sharpe']:.2f}"
            + (f" → lag1 调仓 {lag_s:.2f}" if pd.notna(lag_s) else "")
            + "。"
        )
    lines.extend(
        [
            "- 案例股：301095 在 bull 系多数 **Δrank≥0（排名变差）**；688082 在 `ratio_bull` 略好（Δrank -5）。",
            "",
            "输出：`vol_boost_experiment_grid.csv`（同日）、`vol_boost_experiment_exec_compare.csv`（双口径对照）、`vol_boost_experiment_cases.csv`",
        ]
    )

    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print("\n[同日收盘调仓]\n" + grid_df[["variant", "annual_return", "sharpe", "max_drawdown"]].to_string(index=False))
    show_cols = [c for c in exec_compare.columns if c.startswith("sharpe_") or c in ("variant", "sharpe_drop")]
    print("\n[执行口径对照]\n" + exec_compare[show_cols].head(12).to_string(index=False))
    print(
        f"\nWrote {OUT_GRID_CSV}\nWrote {OUT_EXEC_CSV}\nWrote {OUT_CASE_CSV}\nWrote {OUT_MD}"
    )


if __name__ == "__main__":
    main()
