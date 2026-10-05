#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分板块 score_v3 权重轻量级回测对比。

直接从因子面板计算 v3 组件分（launch/reversal/rhythm/factor），
用两组权重分别合成 score，跑 TopN 等权回测对比。
跳过 risk_controls / fund_v3 / cta_blend 等重层，专注权重差异。

口径：TopN=5, 调仓=5日, 无择时/无手续费。

用法：
  python3 backtest_board_specific_weights.py
  python3 backtest_board_specific_weights.py --top-n 10 --rebalance 3
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring import (
    breakout_component_score,
    reversal_component_score,
    volume_rhythm_component_score,
    pct_rank,
)
from scoring_config import (
    V3_W_LAUNCH,
    V3_W_REVERSAL,
    V3_W_VOLUME_RHYTHM,
    V3_W_FACTOR,
    V3_BOARD_WEIGHTS,
)

INPUT_PATH = "./data/input_data_with_factors.csv"
OUTPUT_DIR = "./output"
OUTPUT_METRICS = os.path.join(OUTPUT_DIR, "backtest_board_compare_metrics.csv")
OUTPUT_REPORT = os.path.join(OUTPUT_DIR, "backtest_board_compare_report.md")


def _board_of(code: str) -> str:
    code = str(code)
    if code.endswith(".BJ"):
        return "bj"
    if code.startswith("688"):
        return "star"
    if code.startswith("300") or code.startswith("301"):
        return "chinext"
    return "main"


def _get_board_weights(board: str) -> tuple[float, float, float, float]:
    w = V3_BOARD_WEIGHTS.get(board, V3_BOARD_WEIGHTS["default"])
    return (
        w.get("launch", V3_W_LAUNCH),
        w.get("reversal", V3_W_REVERSAL),
        w.get("volume_rhythm", V3_W_VOLUME_RHYTHM),
        w.get("factor", V3_W_FACTOR),
    )


def _normalize(wl, wr, wv, wf):
    s = wl + wr + wv + wf
    if s <= 0:
        return 0.25, 0.25, 0.25, 0.25
    if abs(s - 1.0) > 1e-6:
        return wl/s, wr/s, wv/s, wf/s
    return wl, wr, wv, wf


def compute_component_scores(df: pd.DataFrame) -> pd.DataFrame:
    """Compute v3 component scores using the scoring pipeline (per cross-section)."""
    from scoring import score_cross_section

    out = df.copy()
    if not np.issubdtype(out["trade_date"].dtype, np.datetime64):
        out["trade_date"] = pd.to_datetime(out["trade_date"].astype(str), format="%Y%m%d", errors="coerce")
    out = out.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)
    out["daily_ret"] = out.groupby("ts_code")["close"].pct_change()

    # Compute volume_rhythm_score if missing
    if "volume_rhythm_score" not in out.columns:
        from volume_factors import compute_volume_rhythm_panel
        out = compute_volume_rhythm_panel(out)

    # Per cross-section scoring (uses score_cross_section which includes v1+v2+v3)
    parts = []
    dates = sorted(out["trade_date"].unique())
    for i, td in enumerate(dates):
        group = out[out["trade_date"] == td].copy()
        scored = score_cross_section(group)
        td_str = pd.Timestamp(td).strftime("%Y%m%d")
        if i % 100 == 0:
            print(f"  scored {i}/{len(dates)} ({td_str})")

        # Extract component scores from the scored panel
        factor = pd.to_numeric(scored.get("score_v2_factor"), errors="coerce")
        eligible = factor.notna()

        launch = breakout_component_score(scored)
        reversal = reversal_component_score(scored)
        rhythm = volume_rhythm_component_score(scored)

        scored["comp_launch"] = launch
        scored["comp_reversal"] = reversal
        scored["comp_rhythm"] = rhythm
        scored["comp_factor"] = factor
        scored["eligible"] = eligible

        # Default weights score
        wl, wr, wv, wf = _normalize(V3_W_LAUNCH, V3_W_REVERSAL, V3_W_VOLUME_RHYTHM, V3_W_FACTOR)
        scored["score_default"] = np.where(
            eligible,
            wl * launch + wr * reversal + wv * rhythm + wf * factor,
            np.nan
        )

        # Board-specific weights score
        boards = scored["ts_code"].astype(str).map(_board_of)
        score_board = pd.Series(np.nan, index=scored.index, dtype=float)
        for board in set(boards):
            bmask = (boards == board) & eligible
            if not bmask.any():
                continue
            bl, br, bv, bf = _get_board_weights(board)
            bl, br, bv, bf = _normalize(bl, br, bv, bf)
            score_board.loc[bmask] = (
                bl * launch.loc[bmask] + br * reversal.loc[bmask]
                + bv * rhythm.loc[bmask] + bf * factor.loc[bmask]
            )
        scored["score_board"] = score_board
        parts.append(scored)

    return pd.concat(parts, ignore_index=True, sort=False)


def run_topn_backtest(df: pd.DataFrame, score_col: str, top_n: int, rebalance: int) -> dict:
    """Simple TopN equal-weight backtest."""
    all_dates = sorted(df["trade_date"].unique())
    rebalance_dates = set(all_dates[::rebalance])

    current_holdings: list[str] = []
    portfolio_returns = []
    benchmark_returns = []
    holdings_log = []

    for date in all_dates:
        day_data = df[df["trade_date"] == date]

        if date in rebalance_dates:
            elig = day_data[day_data["eligible"].astype(bool)].dropna(subset=[score_col])
            if not elig.empty:
                top = elig.nlargest(top_n, score_col)
                current_holdings = top["ts_code"].tolist()
                for _, r in top.iterrows():
                    holdings_log.append({
                        "rebalance_date": date,
                        "ts_code": r["ts_code"],
                        "score": r[score_col],
                    })

        if not current_holdings:
            strategy_ret = 0.0
        else:
            rets = day_data[day_data["ts_code"].isin(current_holdings)]
            if rets.empty:
                strategy_ret = 0.0
            else:
                strategy_ret = rets["daily_ret"].fillna(0).mean()

        # Equal-weight benchmark: all eligible stocks
        elig_day = day_data[day_data["eligible"].astype(bool)]
        bench_ret = elig_day["daily_ret"].fillna(0).mean() if not elig_day.empty else 0.0

        portfolio_returns.append({"trade_date": date, "strategy_ret": strategy_ret, "benchmark_ret": bench_ret})

    nav_df = pd.DataFrame(portfolio_returns)
    nav_df["strategy_nav"] = (1 + nav_df["strategy_ret"]).cumprod()
    nav_df["benchmark_nav"] = (1 + nav_df["benchmark_ret"]).cumprod()

    # Metrics
    total_ret = nav_df["strategy_nav"].iloc[-1] - 1
    bench_ret = nav_df["benchmark_nav"].iloc[-1] - 1
    n_days = len(nav_df)
    annual_ret = (1 + total_ret) ** (252 / max(n_days, 1)) - 1 if total_ret > -1 else 0
    max_dd = (1 - nav_df["strategy_nav"] / nav_df["strategy_nav"].cummax()).max()
    win_rate = (nav_df["strategy_ret"] > 0).sum() / max(n_days, 1)
    if nav_df["strategy_ret"].std() > 0:
        sharpe = nav_df["strategy_ret"].mean() / nav_df["strategy_ret"].std() * np.sqrt(252)
    else:
        sharpe = 0
    calmar = annual_ret / max_dd if max_dd > 0 else 0

    # Turnover
    hold_df = pd.DataFrame(holdings_log)
    if not hold_df.empty:
        reb_dates = sorted(hold_df["rebalance_date"].unique())
        turnovers = []
        prev = set()
        for rd in reb_dates:
            curr = set(hold_df[hold_df["rebalance_date"] == rd]["ts_code"])
            if prev:
                turnover = len(curr.symmetric_difference(prev)) / top_n
                turnovers.append(turnover)
            prev = curr
        avg_turnover = np.mean(turnovers) if turnovers else 0
    else:
        avg_turnover = 0

    # Board distribution
    hold_codes = hold_df["ts_code"].astype(str) if not hold_df.empty else pd.Series(dtype=str)
    board_dist = hold_codes.map(_board_of).value_counts(normalize=True).to_dict() if not hold_codes.empty else {}

    return {
        "total_return": float(total_ret),
        "benchmark_return": float(bench_ret),
        "annual_return": float(annual_ret),
        "max_drawdown": float(max_dd),
        "sharpe": float(sharpe),
        "calmar": float(calmar),
        "win_rate": float(win_rate),
        "avg_turnover": float(avg_turnover),
        "n_days": n_days,
        "n_rebalances": len(set(hold_df["rebalance_date"])) if not hold_df.empty else 0,
        "board_distribution": board_dist,
        "holdings": hold_df,
    }


def generate_report(m_base: dict, m_board: dict) -> str:
    lines = [
        "# 分板块 score_v3 权重回测对比",
        "",
        f"> TopN=5, 调仓=5日, 无择时/无手续费（轻量级：跳过 risk_controls/fund/cta）",
        f"> 生成：{pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')}",
        f"> 回测天数：{m_base['n_days']}, 调仓次数：{m_base['n_rebalances']}",
        "",
        "## 权重配置",
        "",
        "| 方案 | launch | reversal | rhythm | factor |",
        "|------|-------:|---------:|-------:|-------:|",
        f"| 基线(统一) | {V3_W_LAUNCH} | {V3_W_REVERSAL} | {V3_W_VOLUME_RHYTHM} | {V3_W_FACTOR} |",
    ]
    for b in ["chinext", "star", "bj"]:
        w = V3_BOARD_WEIGHTS.get(b, {})
        lines.append(f"| {b} | {w.get('launch', V3_W_LAUNCH)} | {w.get('reversal', V3_W_REVERSAL)} | {w.get('volume_rhythm', V3_W_VOLUME_RHYTHM)} | {w.get('factor', V3_W_FACTOR)} |")

    lines += [
        "",
        "## 核心指标对比",
        "",
        "| 指标 | 基线(统一权重) | 分板块权重 | 差值 |",
        "|------|--------------:|-----------:|-----:|",
    ]
    for key, label in [("total_return", "总收益"), ("annual_return", "年化收益"), ("sharpe", "夏普比率"),
                        ("max_drawdown", "最大回撤"), ("win_rate", "日胜率"), ("avg_turnover", "平均换手率"),
                        ("calmar", "Calmar")]:
        vb = m_base.get(key, 0)
        vs = m_board.get(key, 0)
        diff = vs - vb
        sign = "+" if diff >= 0 else ""
        if key in ("total_return", "annual_return", "max_drawdown", "win_rate", "avg_turnover"):
            lines.append(f"| {label} | {vb:.4f} | {vs:.4f} | {sign}{diff:.4f} |")
        else:
            lines.append(f"| {label} | {vb:.4f} | {vs:.4f} | {sign}{diff:.4f} |")

    # Board distribution
    lines += ["", "## 持仓板块分布", ""]
    lines.append("| 板块 | 基线占比 | 分板块占比 |")
    lines.append("|------|-------:|---------:|")
    all_boards = set(list(m_base.get("board_distribution", {}).keys()) + list(m_board.get("board_distribution", {}).keys()))
    for b in sorted(all_boards):
        pb = m_base.get("board_distribution", {}).get(b, 0)
        ps = m_board.get("board_distribution", {}).get(b, 0)
        lines.append(f"| {b} | {pb:.1%} | {ps:.1%} |")

    # Conclusion
    lines += ["", "## 结论", ""]
    tr_diff = m_board.get("total_return", 0) - m_base.get("total_return", 0)
    sr_diff = m_board.get("sharpe", 0) - m_base.get("sharpe", 0)
    if tr_diff > 0.02 and sr_diff > 0.1:
        lines.append("✅ **分板块权重显著优于基线**：收益提升 {:.1%}，夏普提升 {:.2f}。".format(tr_diff, sr_diff))
        lines.append("建议进入 EXPERIMENT_RULES 流程，做样本外验证后申请晋级。")
    elif tr_diff > 0:
        lines.append("⚠️ **分板块权重小幅优于基线**：收益提升 {:.1%}，夏普变化 {:.2f}。".format(tr_diff, sr_diff))
        lines.append("建议扩大样本范围继续验证。")
    else:
        lines.append("❌ **分板块权重未优于基线**：收益变化 {:.1%}，夏普变化 {:.2f}。".format(tr_diff, sr_diff))
        lines.append("建议保持统一权重，或调整板块权重参数后重新回测。")

    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description="分板块 score_v3 权重轻量级回测对比")
    ap.add_argument("--top-n", type=int, default=5)
    ap.add_argument("--rebalance", type=int, default=5)
    args = ap.parse_args()

    top_n = args.top_n
    rebalance = args.rebalance

    print(f"backtest_board_specific_weights — TopN={top_n}, 调仓={rebalance}日 (轻量级)")

    if not os.path.exists(INPUT_PATH):
        raise FileNotFoundError(f"缺少 {INPUT_PATH}")

    print("加载因子面板...")
    df = pd.read_csv(INPUT_PATH, parse_dates=["trade_date"], dtype={"ts_code": str}, low_memory=False)
    print(f"  行数: {len(df)}, 交易日数: {df['trade_date'].nunique()}")
    print(f"  日期范围: {df['trade_date'].min().date()} → {df['trade_date'].max().date()}")

    print("\n计算 v3 组件分...")
    df_scored = compute_component_scores(df)
    n_changed = (df_scored["score_default"] != df_scored["score_board"]).sum()
    n_total = df_scored["score_default"].notna().sum()
    print(f"  分板块权重影响行数: {n_changed} / {n_total} ({n_changed/max(n_total,1)*100:.1f}%)")

    print(f"\n>>> A. 基线（统一权重）")
    m_base = run_topn_backtest(df_scored, "score_default", top_n, rebalance)
    print(f"  收益={m_base['total_return']:.4f}, 夏普={m_base['sharpe']:.4f}, 回撤={m_base['max_drawdown']:.4f}")

    print(f"\n>>> B. 分板块权重")
    m_board = run_topn_backtest(df_scored, "score_board", top_n, rebalance)
    print(f"  收益={m_board['total_return']:.4f}, 夏普={m_board['sharpe']:.4f}, 回撤={m_board['max_drawdown']:.4f}")

    # Save
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    m_base_s = {k: v for k, v in m_base.items() if k != "holdings"}
    m_board_s = {k: v for k, v in m_board.items() if k != "holdings"}
    m_base_s["version"] = "baseline"
    m_board_s["version"] = "board_specific"
    pd.DataFrame([m_base_s, m_board_s]).to_csv(OUTPUT_METRICS, index=False)
    print(f"\n指标已保存: {OUTPUT_METRICS}")

    report = generate_report(m_base, m_board)
    Path(OUTPUT_REPORT).write_text(report, encoding="utf-8")
    print(f"报告已保存: {OUTPUT_REPORT}")

    # Summary
    print("\n" + "=" * 60)
    print("回测对比总结")
    print("=" * 60)
    print(f"  回测天数:     {m_base['n_days']}")
    print(f"  基线收益:     {m_base['total_return']:.4f}  夏普: {m_base['sharpe']:.4f}")
    print(f"  分板块收益:   {m_board['total_return']:.4f}  夏普: {m_board['sharpe']:.4f}")
    print(f"  收益差:       {m_board['total_return'] - m_base['total_return']:+.4f}")
    print(f"  夏普差:       {m_board['sharpe'] - m_base['sharpe']:+.4f}")
    print(f"  基线换手率:   {m_base['avg_turnover']:.2f}")
    print(f"  分板块换手率: {m_board['avg_turnover']:.2f}")


if __name__ == "__main__":
    main()
