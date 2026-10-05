# -*- coding: utf-8 -*-
"""TopN 等权回测引擎（score_col / eligible_col 可参数化）。"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd

from scoring import score_panel_by_date

STYLE_FACTORS = ["ret_60d", "bias_ma20", "vol_20d", "vol_60d"]
SCORING_CHUNK_DATES = max(1, int(os.getenv("SCORING_CHUNK_DATES", "30")))
SCORING_PARTS_DIR = Path(os.getenv("SCORING_PARTS_DIR", "./output/cache/backtest_v3_scored_panel_parts"))
SCORING_COMBINED_CACHE_PATH = Path(os.getenv("SCORING_COMBINED_CACHE_PATH", "./output/cache/backtest_v3_scored_panel.parquet"))


def prepare_scored_panel(df: pd.DataFrame) -> pd.DataFrame:
    """行情+因子表 → daily_ret + 横截面评分（含 v1/v2/v3），按日期分片串行落盘，可断点续跑。"""
    out = df.copy()
    if not np.issubdtype(out["trade_date"].dtype, np.datetime64):
        out["trade_date"] = pd.to_datetime(out["trade_date"].astype(str), format="%Y%m%d", errors="coerce")
    out = out.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)
    out["daily_ret"] = out.groupby("ts_code")["close"].pct_change()

    unique_dates = list(pd.Index(out["trade_date"].dropna().unique()).sort_values())
    if not unique_dates:
        return score_panel_by_date(out)

    date_chunks = [
        unique_dates[i : i + SCORING_CHUNK_DATES]
        for i in range(0, len(unique_dates), SCORING_CHUNK_DATES)
    ]
    if len(date_chunks) == 1:
        return score_panel_by_date(out)

    SCORING_PARTS_DIR.mkdir(parents=True, exist_ok=True)
    SCORING_COMBINED_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    print(
        f"prepare_scored_panel: {len(unique_dates)} dates -> {len(date_chunks)} serial chunks, chunk_dates={SCORING_CHUNK_DATES}",
        flush=True,
    )

    part_paths: list[Path] = []
    total = len(date_chunks)
    for idx, date_chunk in enumerate(date_chunks, start=1):
        part_path = SCORING_PARTS_DIR / f"part_{idx:03d}.parquet"
        part_paths.append(part_path)
        if part_path.exists():
            print(f"  scoring chunk {idx}/{total} exists -> skip ({part_path.name})", flush=True)
            continue
        df_chunk = out[out["trade_date"].isin(date_chunk)].copy()
        scored = score_panel_by_date(df_chunk)
        scored.to_parquet(part_path, index=False)
        print(f"  scoring chunk {idx}/{total} written -> {part_path.name}", flush=True)

    parts = [pd.read_parquet(path) for path in part_paths if path.exists()]
    if not parts:
        raise RuntimeError("未生成任何评分分片")
    combined = pd.concat(parts, ignore_index=True, sort=False)
    combined.to_parquet(SCORING_COMBINED_CACHE_PATH, index=False)
    print(f"评分总缓存写入: {SCORING_COMBINED_CACHE_PATH}", flush=True)
    return combined


def run_topn_equal_weight_backtest(
    df_scored: pd.DataFrame,
    *,
    score_col: str,
    eligible_col: str,
    top_n: int,
    rebalance_freq: int,
    version_label: str = "",
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """等权 TopN 回测（无择时、无手续费；与 backtest_demo 口径一致）。"""
    all_dates = sorted(df_scored["trade_date"].unique())
    rebalance_dates = set(all_dates[::rebalance_freq])

    current_holdings: list[str] = []
    portfolio_history: list[dict] = []
    holdings_history: list[pd.DataFrame] = []

    hold_cols = ["rebalance_date", "ts_code", score_col, "rank_on_rebalance", *STYLE_FACTORS]
    if version_label:
        hold_cols.append("score_version")

    for date in all_dates:
        if date in rebalance_dates:
            mask = (df_scored["trade_date"] == date) & df_scored[eligible_col].astype(bool)
            today = df_scored.loc[mask].dropna(subset=[score_col])
            top = today.nlargest(top_n, score_col).copy()
            current_holdings = top["ts_code"].tolist()
            top["rank_on_rebalance"] = range(1, len(top) + 1)
            top["rebalance_date"] = date
            if version_label:
                top["score_version"] = version_label
            holdings_history.append(top[[c for c in hold_cols if c in top.columns]])

        if not current_holdings:
            strategy_daily_ret = 0.0
        else:
            today_returns = df_scored[
                (df_scored["trade_date"] == date) & (df_scored["ts_code"].isin(current_holdings))
            ]
            strategy_daily_ret = float(today_returns["daily_ret"].mean())

        benchmark_daily_ret = float(df_scored[df_scored["trade_date"] == date]["daily_ret"].mean())

        portfolio_history.append(
            {
                "trade_date": date,
                "strategy_daily_ret": strategy_daily_ret,
                "benchmark_daily_ret": benchmark_daily_ret,
            }
        )

    df_nav = pd.DataFrame(portfolio_history).fillna(0)
    df_nav["strategy_nav"] = (1 + df_nav["strategy_daily_ret"]).cumprod()
    df_nav["benchmark_nav"] = (1 + df_nav["benchmark_daily_ret"]).cumprod()
    if version_label:
        df_nav["score_version"] = version_label

    df_holdings = pd.concat(holdings_history, ignore_index=True) if holdings_history else pd.DataFrame()
    return df_nav, df_holdings


def summarize_nav_metrics(df_nav: pd.DataFrame, *, version: str) -> dict:
    days = len(df_nav)
    if days == 0:
        return {"version": version}

    total_return = float(df_nav["strategy_nav"].iloc[-1] - 1)
    ann_return = (1 + total_return) ** (252 / days) - 1 if days > 0 else 0.0
    mdd = float((1 - df_nav["strategy_nav"] / df_nav["strategy_nav"].cummax()).max())

    daily = df_nav["strategy_daily_ret"].astype(float)
    ann_vol = float(daily.std(ddof=0) * np.sqrt(252)) if days > 1 else 0.0
    sharpe = ann_return / ann_vol if ann_vol > 0 else np.nan

    return {
        "version": version,
        "total_return": total_return,
        "annual_return": ann_return,
        "max_drawdown": mdd,
        "annual_volatility": ann_vol,
        "sharpe": sharpe,
        "trading_days": days,
    }


def compute_avg_turnover(df_holdings: pd.DataFrame, top_n: int) -> float:
    if df_holdings.empty:
        return np.nan
    turnovers: list[float] = []
    prev: set[str] = set()
    for _, grp in df_holdings.groupby("rebalance_date", sort=True):
        curr = set(grp["ts_code"])
        if not prev:
            turnovers.append(1.0)
        else:
            overlap = len(prev & curr)
            turnovers.append(1.0 - overlap / top_n if top_n else 0.0)
        prev = curr
    return float(np.mean(turnovers))


def compare_rebalance_overlap(
    holdings_v1: pd.DataFrame,
    holdings_v2: pd.DataFrame,
    top_n: int,
) -> pd.DataFrame:
    dates = sorted(
        set(holdings_v1["rebalance_date"].unique()) | set(holdings_v2["rebalance_date"].unique())
    )
    rows: list[dict] = []
    for d in dates:
        s1 = set(holdings_v1.loc[holdings_v1["rebalance_date"] == d, "ts_code"])
        s2 = set(holdings_v2.loc[holdings_v2["rebalance_date"] == d, "ts_code"])
        inter = s1 & s2
        union = s1 | s2
        rows.append(
            {
                "rebalance_date": d,
                "overlap_count": len(inter),
                "jaccard_similarity": len(inter) / len(union) if union else np.nan,
                "v1_only_count": len(s1 - s2),
                "v2_only_count": len(s2 - s1),
                "v1_holdings_n": len(s1),
                "v2_holdings_n": len(s2),
            }
        )
    return pd.DataFrame(rows)


def summarize_holdings_style(df_holdings: pd.DataFrame, version: str) -> pd.DataFrame:
    if df_holdings.empty:
        return pd.DataFrame()

    rows: list[dict] = []
    for d, grp in df_holdings.groupby("rebalance_date", sort=True):
        row = {"rebalance_date": d, "version": version, "holdings_n": len(grp)}
        for f in STYLE_FACTORS:
            if f in grp.columns:
                row[f"mean_{f}"] = grp[f].mean()
        rows.append(row)

    detail = pd.DataFrame(rows)
    overall = {"rebalance_date": "ALL_REBALANCES_AVG", "version": version, "holdings_n": detail["holdings_n"].mean()}
    for f in STYLE_FACTORS:
        col = f"mean_{f}"
        if col in detail.columns:
            overall[col] = detail[col].mean()
    return pd.concat([detail, pd.DataFrame([overall])], ignore_index=True)


def eval_topn_hit1d(
    df_scored: pd.DataFrame,
    *,
    score_col: str,
    eligible_col: str,
    top_n: int = 10,
    date_col: str = "trade_date",
) -> pd.DataFrame:
    """Daily Top-N by score; measure next-day return (T close → T+1 close)."""
    df = df_scored.copy()
    df["ret_1d_fwd"] = df.groupby("ts_code")["daily_ret"].shift(-1)
    rows: list[dict] = []
    for d, grp in df.groupby(date_col, sort=True):
        sub = grp[grp[eligible_col].astype(bool)].dropna(subset=[score_col, "ret_1d_fwd"])
        if len(sub) < top_n:
            continue
        top = sub.nlargest(top_n, score_col)
        rets = top["ret_1d_fwd"].astype(float)
        rows.append(
            {
                "trade_date": d,
                "top_n": top_n,
                "score_col": score_col,
                "n_picks": len(top),
                "mean_ret_1d": float(rets.mean()),
                "hit_1d": float((rets > 0).mean()),
                "median_ret_1d": float(rets.median()),
            }
        )
    return pd.DataFrame(rows)


def summarize_hit1d(daily: pd.DataFrame, label: str) -> dict:
    if daily.empty:
        return {"label": label, "n_days": 0, "mean_ret_1d": np.nan, "hit_1d": np.nan}
    return {
        "label": label,
        "n_days": int(len(daily)),
        "mean_ret_1d": float(daily["mean_ret_1d"].mean()),
        "hit_1d": float(daily["hit_1d"].mean()),
        "median_ret_1d": float(daily["median_ret_1d"].median()),
    }
