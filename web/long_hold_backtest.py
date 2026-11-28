# -*- coding: utf-8 -*-
"""核心 10 买入持有回测（Streamlit 看板）。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
INPUT_CSV = ROOT / "data" / "input_data.csv"
INDEX_CSV = ROOT / "data" / "index_000300_daily.csv"

from storage_watchlist import (
    LONG_HOLD_CORE10,
    LONG_HOLD_META,
    LONG_HOLD_PLAN_SHARES,
    LONG_HOLD_BATCH1_SHARES,
    DEFAULT_BACKTEST_CAPITAL,
    DEFAULT_BACKTEST_CASH_PCT,
    _board_and_min_lot,
)

BacktestMode = Literal["full", "batch1", "capital"]


@dataclass
class BacktestResult:
    mode: str
    entry_date: str
    exit_date: str
    cost: float
    value: float
    pnl: float
    return_pct: float
    cash: float
    capital: float | None
    total_return_pct: float | None
    benchmark_return_pct: float | None
    details: pd.DataFrame


def _load_prices() -> pd.DataFrame:
    if not INPUT_CSV.exists():
        return pd.DataFrame()
    df = pd.read_csv(INPUT_CSV, usecols=["trade_date", "ts_code", "close"])
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df


def _first_on_or_after(df: pd.DataFrame, ts_code: str, start: pd.Timestamp) -> pd.Series | None:
    sub = df[(df["ts_code"] == ts_code) & (df["trade_date"] >= start)].sort_values("trade_date")
    if sub.empty:
        return None
    return sub.iloc[0]


def _latest_on_or_before(df: pd.DataFrame, ts_code: str, end: pd.Timestamp) -> pd.Series | None:
    sub = df[(df["ts_code"] == ts_code) & (df["trade_date"] <= end)].sort_values("trade_date")
    if sub.empty:
        return None
    return sub.iloc[-1]


def _benchmark_return(entry: pd.Timestamp, exit_: pd.Timestamp) -> float | None:
    if not INDEX_CSV.exists():
        return None
    idx = pd.read_csv(INDEX_CSV)
    idx["trade_date"] = pd.to_datetime(idx["trade_date"])
    ie = idx[idx["trade_date"] >= entry].head(1)
    il = idx[idx["trade_date"] <= exit_].tail(1)
    if ie.empty or il.empty:
        return None
    return (float(il["close"].iloc[0]) / float(ie["close"].iloc[0]) - 1) * 100


def _scale_shares_by_capital(prices: dict[str, float]) -> dict[str, int]:
    investable = DEFAULT_BACKTEST_CAPITAL * (1 - DEFAULT_BACKTEST_CASH_PCT)
    weight_sum = sum(LONG_HOLD_META[c]["target_weight_pct"] for c in LONG_HOLD_META)
    out: dict[str, int] = {}
    for code, meta in LONG_HOLD_META.items():
        ep = prices.get(code)
        if not ep or ep <= 0:
            continue
        _board, min_lot = _board_and_min_lot(code)
        target = investable * meta["target_weight_pct"] / weight_sum
        shares = max(min_lot, int(target / ep / min_lot) * min_lot)
        out[code] = shares
    return out


def run_backtest(
    entry_anchor: str = "2026-01-01",
    exit_anchor: str | None = None,
    mode: BacktestMode = "full",
) -> BacktestResult | None:
    df = _load_prices()
    if df.empty:
        return None

    start = pd.Timestamp(entry_anchor)
    exit_ = pd.Timestamp(exit_anchor) if exit_anchor else df["trade_date"].max()

    if mode == "full":
        share_map = dict(LONG_HOLD_PLAN_SHARES)
        label = "十只全建（方案股数）"
        capital = None
    elif mode == "batch1":
        share_map = dict(LONG_HOLD_BATCH1_SHARES)
        label = "仅第 1 批"
        capital = None
    else:
        label = f"总资金 {DEFAULT_BACKTEST_CAPITAL/10000:.1f} 万按权重"
        capital = float(DEFAULT_BACKTEST_CAPITAL)
        # prices filled below then scale
        share_map = {}

    entry_prices: dict[str, float] = {}
    rows = []
    entry_date = None
    exit_date = str(exit_.date())

    for code, name, _role, _note in LONG_HOLD_CORE10:
        er = _first_on_or_after(df, code, start)
        xr = _latest_on_or_before(df, code, exit_)
        if er is None or xr is None:
            continue
        entry_prices[code] = float(er["close"])
        if entry_date is None:
            entry_date = str(er["trade_date"].date())

    if mode == "capital":
        share_map = _scale_shares_by_capital(entry_prices)

    cost = value = 0.0
    for code, name, _role, _note in LONG_HOLD_CORE10:
        shares = share_map.get(code, 0)
        if shares <= 0:
            continue
        er = _first_on_or_after(df, code, start)
        xr = _latest_on_or_before(df, code, exit_)
        if er is None or xr is None:
            continue
        ep, xp = float(er["close"]), float(xr["close"])
        c_cost = ep * shares
        c_val = xp * shares
        cost += c_cost
        value += c_val
        rows.append(
            {
                "代码": code,
                "名称": name,
                "股数": shares,
                "买入日": str(er["trade_date"].date()),
                "买入价": round(ep, 2),
                "现价": round(xp, 2),
                "成本": round(c_cost, 0),
                "市值": round(c_val, 0),
                "盈亏": round(c_val - c_cost, 0),
                "涨跌%": round((xp / ep - 1) * 100, 1),
            }
        )

    if cost <= 0 or not rows:
        return None

    details = pd.DataFrame(rows)
    pnl = value - cost
    ret = (value / cost - 1) * 100
    cash = 0.0
    total_ret = None
    if capital is not None:
        cash = max(0.0, capital - cost)
        total_ret = (value + cash) / capital - 1
        total_ret *= 100

    bench = _benchmark_return(pd.Timestamp(entry_date), exit_)

    return BacktestResult(
        mode=label,
        entry_date=entry_date or entry_anchor,
        exit_date=exit_date,
        cost=cost,
        value=value,
        pnl=pnl,
        return_pct=ret,
        cash=cash,
        capital=capital,
        total_return_pct=total_ret,
        benchmark_return_pct=bench,
        details=details,
    )
