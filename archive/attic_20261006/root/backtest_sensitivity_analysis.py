# -*- coding: utf-8 -*-
"""参数敏感性分析（使用 scoring_config 主评分列）。"""

import itertools
import os

import numpy as np
import pandas as pd
import tushare as ts

from scoring import score_panel_by_date
from scoring_config import PRIMARY_ELIGIBLE_COL, PRIMARY_SCORE_COL

INPUT_PATH = "./data/input_data_with_factors.csv"
OUTPUT_DIR = "./output"
OUTPUT_SENSITIVITY_PATH = os.path.join(OUTPUT_DIR, "sensitivity_analysis_report.csv")

TOP_N_VALUES = [3, 5, 10]
REBALANCE_FREQ_VALUES = [5, 10, 20]
MARKET_INDEX_CODE = "000300.SH"
TIMING_MA_WINDOW = 250

_timing_signal_cache = None


def get_market_timing_signal(start_date, end_date):
    global _timing_signal_cache
    if _timing_signal_cache is not None:
        return _timing_signal_cache

    print(f"首次获取大盘 {MARKET_INDEX_CODE} 数据用于择时...")
    token = os.environ.get("TUSHARE_TOKEN")
    if not token and os.path.exists("tushare_token.txt"):
        token = open("tushare_token.txt", encoding="utf-8").read().strip()
    pro = ts.pro_api(token)
    df_index = pro.index_daily(ts_code=MARKET_INDEX_CODE, start_date=start_date, end_date=end_date)
    df_index["trade_date"] = pd.to_datetime(df_index["trade_date"], format="%Y%m%d")
    df_index = df_index.sort_values("trade_date").reset_index(drop=True)
    df_index[f"ma{TIMING_MA_WINDOW}"] = df_index["close"].rolling(TIMING_MA_WINDOW).mean()
    df_index["timing_signal"] = np.where(df_index["close"] > df_index[f"ma{TIMING_MA_WINDOW}"], 1, 0)
    _timing_signal_cache = df_index[["trade_date", "timing_signal"]]
    print(f"择时信号已缓存；主评分列: {PRIMARY_SCORE_COL}")
    return _timing_signal_cache


def run_single_backtest(df, df_timing_signal, top_n, rebalance_freq):
    df_merged = pd.merge(df, df_timing_signal, on="trade_date", how="left")
    df_merged["timing_signal"] = df_merged["timing_signal"].fillna(0)

    all_dates = sorted(df_merged["trade_date"].unique())
    rebalance_dates = all_dates[::rebalance_freq]
    current_holdings = []
    portfolio_history = []

    for date in all_dates:
        signal_today = df_merged[df_merged["trade_date"] == date]["timing_signal"].iloc[0]
        if signal_today == 0:
            current_holdings = []
        elif date in rebalance_dates:
            mask = (df_merged["trade_date"] == date) & df_merged[PRIMARY_ELIGIBLE_COL].astype(bool)
            today_scores = df_merged.loc[mask].dropna(subset=[PRIMARY_SCORE_COL])
            current_holdings = today_scores.nlargest(top_n, PRIMARY_SCORE_COL)["ts_code"].tolist()

        if not current_holdings:
            strategy_daily_ret = 0.0
        else:
            today_returns = df_merged[
                (df_merged["trade_date"] == date) & (df_merged["ts_code"].isin(current_holdings))
            ]
            strategy_daily_ret = today_returns["daily_ret"].mean()

        portfolio_history.append({"trade_date": date, "strategy_daily_ret": strategy_daily_ret})

    return pd.DataFrame(portfolio_history).fillna(0)


def calculate_metrics(df_nav):
    if df_nav.empty:
        return {}
    days = len(df_nav)
    total_return = (1 + df_nav["strategy_daily_ret"]).prod() - 1
    annual_return = (1 + total_return) ** (252 / days) - 1 if days > 0 else 0
    nav = (1 + df_nav["strategy_daily_ret"]).cumprod()
    max_drawdown = (1 - nav / nav.cummax()).max()
    return {"annual_return": annual_return, "max_drawdown": max_drawdown}


def main():
    print(f"参数敏感性分析（主评分: {PRIMARY_SCORE_COL}）")
    base_df = pd.read_csv(INPUT_PATH, parse_dates=["trade_date"])
    base_df = base_df.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)
    base_df["daily_ret"] = base_df.groupby("ts_code")["close"].pct_change()

    print("横截面评分 score_panel_by_date ...")
    df_scored = score_panel_by_date(base_df)

    start_date_str = base_df["trade_date"].min().strftime("%Y%m%d")
    end_date_str = base_df["trade_date"].max().strftime("%Y%m%d")
    df_timing_signal = get_market_timing_signal(start_date_str, end_date_str)
    if df_timing_signal is None:
        return

    results = []
    for i, (top_n, rebalance_freq) in enumerate(itertools.product(TOP_N_VALUES, REBALANCE_FREQ_VALUES)):
        print(f"\n--- [{i+1}] Top N={top_n}, Freq={rebalance_freq} ---")
        df_nav = run_single_backtest(df_scored.copy(), df_timing_signal, top_n, rebalance_freq)
        metrics = calculate_metrics(df_nav)
        metrics.update({"top_n": top_n, "rebalance_freq": rebalance_freq, "score_col": PRIMARY_SCORE_COL})
        results.append(metrics)
        print(f"  年化: {metrics['annual_return']:.2%}, MDD: {metrics['max_drawdown']:.2%}")

    df_results = pd.DataFrame(results)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    df_results.to_csv(OUTPUT_SENSITIVITY_PATH, index=False)
    print(f"\n报告: {OUTPUT_SENSITIVITY_PATH}")


if __name__ == "__main__":
    main()
