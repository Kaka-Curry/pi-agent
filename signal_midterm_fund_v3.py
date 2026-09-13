# -*- coding: utf-8 -*-
"""
中期核心/波段仓：fund_v3 Top20% 等权组合（月/季重平衡口径）。

运行：
  cd adaptive_factor_search
  python signal_midterm_fund_v3.py

输出：
  output/midterm_fund_v3_monthly.csv
  output/midterm_fund_v3_quarterly.csv
  output/midterm_fund_v3_report.md
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from fund_v3_daily import attach_fund_v3_snapshot, ensure_fundamental_history
from scoring import get_latest_snapshot, score_cross_section
from risk_event_score import attach_risk_event_scores, save_risk_event_scores_snapshot
from scoring_config import (
    FUND_V3_MID_MAX_NAMES,
    FUND_V3_MID_MIN_NAMES,
    FUND_V3_MID_TOP_PCT,
    PRIMARY_ELIGIBLE_COL,
    RISK_EVENT_ENABLED,
    RISK_EVENT_EXCLUDE_THRESHOLD,
    RISK_EVENT_LOOKBACK_DAYS,
    RISK_EVENT_WATCH_THRESHOLD,
)
from universe import CANDIDATE_TS_CODES, attach_stock_names

ROOT = Path(__file__).resolve().parent
INPUT_PATH = ROOT / "data" / "input_data_with_factors.csv"
OUTPUT_DIR = ROOT / "output"
OUT_MONTHLY = OUTPUT_DIR / "midterm_fund_v3_monthly.csv"
OUT_QUARTERLY = OUTPUT_DIR / "midterm_fund_v3_quarterly.csv"
OUT_MD = OUTPUT_DIR / "midterm_fund_v3_report.md"


def _first_trading_day_of_period(
    trade_date: pd.Timestamp,
    all_dates: pd.Series,
    freq: str,
) -> bool:
    dates = pd.DatetimeIndex(sorted(pd.to_datetime(all_dates).unique()))
    td = pd.Timestamp(trade_date)
    if freq == "monthly":
        period_dates = dates[dates.to_period("M") == td.to_period("M")]
    elif freq == "quarterly":
        period_dates = dates[dates.to_period("Q") == td.to_period("Q")]
    else:
        raise ValueError(freq)
    return len(period_dates) > 0 and td == period_dates[0]


def build_midterm_book(
    df_scored: pd.DataFrame,
    *,
    top_pct: float = FUND_V3_MID_TOP_PCT,
    min_names: int = FUND_V3_MID_MIN_NAMES,
    max_names: int = FUND_V3_MID_MAX_NAMES,
    schedule: str,
) -> pd.DataFrame:
    elig = df_scored.dropna(subset=["fundamental_score_v3"]).copy()
    if elig.empty:
        return elig

    n_top = int(np.floor(top_pct * len(elig)))
    n_top = max(min_names, min(max_names, n_top, len(elig)))

    ranked = elig.sort_values("fundamental_score_v3", ascending=False)
    if RISK_EVENT_ENABLED and "risk_tier" in ranked.columns:
        candidates = ranked[ranked["risk_tier"] != "exclude"].copy()
        excluded = ranked[ranked["risk_tier"] == "exclude"]
        if not excluded.empty:
            print(
                f"  风险事件剔除 {len(excluded)} 只 "
                f"(score≥{RISK_EVENT_EXCLUDE_THRESHOLD}): "
                + ", ".join(
                    f"{r['ts_code']}({r.get('risk_event_score', '—')})"
                    for _, r in excluded.head(5).iterrows()
                )
            )
    else:
        candidates = ranked

    book = candidates.head(n_top).copy()
    if len(book) < n_top:
        print(f"  warning: 风险过滤后仅 {len(book)} 只，目标 {n_top}")

    if "midterm_weight_mult" in book.columns:
        book["weight_raw"] = book["midterm_weight_mult"].fillna(1.0)
    else:
        book["weight_raw"] = 1.0
    wsum = float(book["weight_raw"].sum())
    book["weight"] = book["weight_raw"] / wsum if wsum > 0 else 1.0 / max(len(book), 1)
    book["rebalance_schedule"] = schedule
    book["hold_horizon_hint"] = "60-120 trading days"
    if RISK_EVENT_ENABLED and "risk_tier" in book.columns:
        n_watch = int((book["risk_tier"] == "watch").sum())
        if n_watch:
            print(f"  观察仓（score≥{RISK_EVENT_WATCH_THRESHOLD}，半仓权重）: {n_watch} 只")
    return book


def _book_table_md(book: pd.DataFrame) -> str:
    if book.empty:
        return "（无成分）"
    cols = [
        "ts_code",
        "name",
        "fund_v3",
        "fundamental_score_v3",
        "risk_event_score",
        "risk_tier",
        "midterm_position_cap",
        "weight",
        "close",
    ]
    view = book[[c for c in cols if c in book.columns]].copy()
    if "weight" in view.columns:
        view["weight"] = view["weight"].map(lambda x: f"{x * 100:.2f}%")
    if "close" in view.columns:
        view["close"] = view["close"].map(lambda x: f"{x:.2f}" if pd.notna(x) else "—")
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    rows = ["| " + " | ".join(str(v) for v in row) + " |" for row in view.values]
    return "\n".join([header, sep, *rows])


def main() -> None:
    if not INPUT_PATH.exists():
        print(f"缺少 {INPUT_PATH}")
        return

    base_df = pd.read_csv(INPUT_PATH)
    base_df["trade_date"] = pd.to_datetime(base_df["trade_date"])
    base_df = base_df[base_df["ts_code"].isin(CANDIDATE_TS_CODES)]

    latest_trade_date, df_latest = get_latest_snapshot(base_df)
    hist = ensure_fundamental_history()
    df_scored = attach_fund_v3_snapshot(
        score_cross_section(df_latest),
        latest_trade_date,
        hist=hist,
    )
    df_scored = attach_stock_names(df_scored)
    if RISK_EVENT_ENABLED:
        df_scored = attach_risk_event_scores(df_scored, latest_trade_date)
        n_excl = int((df_scored["risk_tier"] == "exclude").sum())
        n_watch = int((df_scored["risk_tier"] == "watch").sum())
        print(f"风险事件因子: exclude={n_excl}, watch={n_watch}")
        snap_path = save_risk_event_scores_snapshot(df_scored, latest_trade_date)
        print(f"风险分快照: {snap_path}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    lines = [
        "# fund_v3 中期核心仓（Top20% 等权）",
        "",
        f"- **定价日**：{latest_trade_date.date()}",
        f"- **可评分池**：{int(df_scored[PRIMARY_ELIGIBLE_COL].sum())} 只",
        f"- **选股**：fund_v3 Top {int(FUND_V3_MID_TOP_PCT * 100)}%，等权",
    ]
    if RISK_EVENT_ENABLED:
        lines.extend(
            [
                f"- **公告风控**：近 {RISK_EVENT_LOOKBACK_DAYS} 日风险事件分；≥{RISK_EVENT_EXCLUDE_THRESHOLD} 剔除，"
                f"≥{RISK_EVENT_WATCH_THRESHOLD} 观察仓半权",
            ]
        )
    lines.append("")

    for schedule, out_path in (
        ("monthly", OUT_MONTHLY),
        ("quarterly", OUT_QUARTERLY),
    ):
        book = build_midterm_book(df_scored, schedule=schedule)
        book["is_rebalance_day"] = _first_trading_day_of_period(
            latest_trade_date, base_df["trade_date"], schedule
        )
        book.to_csv(out_path, index=False, encoding="utf-8-sig")
        print(f"{schedule} 组合 ({len(book)} 只): {out_path}")
        lines.extend(
            [
                f"## {schedule}",
                "",
                f"- 重平衡日：**{'是' if book['is_rebalance_day'].iloc[0] else '否'}**",
                f"- 成分：**{len(book)}**",
                "",
                _book_table_md(book),
                "",
            ]
        )

    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告: {OUT_MD}")


if __name__ == "__main__":
    main()
