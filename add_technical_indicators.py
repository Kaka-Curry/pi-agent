# -*- coding: utf-8 -*-
"""
技术指标增强：MACD_Trend / AO / Aroon。

从 input_data_with_factors.csv 的 OHLCV 列计算三个技术指标，
保存为 input_data_enriched.csv（不修改原始文件）。

指标定义：
  MACD_Trend: MACD状态编码
    2 = MACD>0 且 MACD>Signal（强多头）
    1 = MACD>Signal（弱多头，金叉）
    0 = 中性
   -1 = MACD<Signal（弱空头，死叉）
   -2 = MACD<0 且 MACD<Signal（强空头）

  AO (Awesome Oscillator):
    median = (high+low)/2
    AO = SMA(median,5) - SMA(median,34)

  Aroon_Osc:
    Aroon_Up = (period - bars_since_highest) / period * 100
    Aroon_Down = (period - bars_since_lowest) / period * 100
    Aroon_Osc = Aroon_Up - Aroon_Down  (period=25)
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
INPUT_CSV = ROOT / "data" / "input_data_with_factors.csv"
OUTPUT_CSV = ROOT / "data" / "input_data_enriched.csv"


def compute_macd_trend(df: pd.DataFrame) -> pd.Series:
    """计算 MACD_Trend 编码（per-stock）。"""
    g = df.groupby("ts_code", sort=False)

    ema12 = g["close"].transform(lambda s: s.ewm(span=12, adjust=False).mean())
    ema26 = g["close"].transform(lambda s: s.ewm(span=26, adjust=False).mean())
    macd = ema12 - ema26
    signal = macd.groupby(df["ts_code"], sort=False).transform(
        lambda s: s.ewm(span=9, adjust=False).mean()
    )

    trend = pd.Series(0, index=df.index, dtype=float)
    trend[(macd > 0) & (macd > signal)] = 2
    trend[(macd <= 0) | (macd <= signal)] = 0
    trend[(macd > signal) & (macd <= 0)] = 1
    trend[(macd < signal) & (macd > 0)] = -1
    trend[(macd < 0) & (macd < signal)] = -2

    return trend


def compute_ao(df: pd.DataFrame) -> pd.Series:
    """计算 Awesome Oscillator。"""
    median = (df["high"] + df["low"]) / 2.0
    g = df.groupby("ts_code", sort=False)
    sma5 = g["close"].transform(lambda _: median.groupby(df["ts_code"]).rolling(5, min_periods=1).mean().reset_index(0, drop=True))
    sma34 = g["close"].transform(lambda _: median.groupby(df["ts_code"]).rolling(34, min_periods=1).mean().reset_index(0, drop=True))

    # 简化：用 transform
    sma5 = g.apply(lambda d: d.assign(_m=(d["high"]+d["low"])/2).rolling(5, min_periods=1)["_m"].mean(), include_groups=False).reset_index(drop=True)
    sma34 = g.apply(lambda d: d.assign(_m=(d["high"]+d["low"])/2).rolling(34, min_periods=1)["_m"].mean(), include_groups=False).reset_index(drop=True)

    return sma5 - sma34


def compute_ao_v2(df: pd.DataFrame) -> pd.Series:
    """AO v2 — 用简洁的 transform。"""
    out = df.copy()
    out["_median"] = (out["high"] + out["low"]) / 2.0
    g = out.groupby("ts_code", sort=False)
    out["_sma5"] = g["_median"].rolling(5, min_periods=1).mean().reset_index(0, drop=True)
    out["_sma34"] = g["_median"].rolling(34, min_periods=1).mean().reset_index(0, drop=True)
    return out["_sma5"] - out["_sma34"]


def compute_aroon_osc(
    df: pd.DataFrame,
    period: int = 25,
    chunk_size: int = 24,
) -> pd.Series:
    """计算 Aroon Oscillator = Aroon_Up - Aroon_Down，按股票小分块限峰值内存。"""
    codes = df["ts_code"].drop_duplicates().tolist()
    out = pd.Series(np.nan, index=df.index, dtype=float)
    total = len(codes)

    for start in range(0, total, chunk_size):
        chunk_codes = codes[start : start + chunk_size]
        chunk = df[df["ts_code"].isin(chunk_codes)]
        values = pd.Series(np.nan, index=chunk.index, dtype=float)

        for _, d in chunk.groupby("ts_code", sort=False):
            high_idx = d["high"].rolling(period + 1, min_periods=1).apply(
                lambda w: float(np.argmax(w)), raw=True
            )
            low_idx = d["low"].rolling(period + 1, min_periods=1).apply(
                lambda w: float(np.argmin(w)), raw=True
            )
            bars = d["high"].rolling(period + 1, min_periods=1).count()
            aroon_up = ((bars - high_idx - 1) / period * 100).clip(0, 100)
            aroon_down = ((bars - low_idx - 1) / period * 100).clip(0, 100)
            values.loc[d.index] = aroon_up - aroon_down

        out.loc[chunk.index] = values
        print(
            f"  Aroon chunk {start + 1}-{min(start + len(chunk_codes), total)}/{total} stocks complete",
            flush=True,
        )

    return out


def main() -> int:
    print("=" * 60)
    print("Adding MACD_Trend / AO / Aroon_Osc to factor panel")
    print("=" * 60)

    df = pd.read_csv(INPUT_CSV)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    print(f"Loaded: {len(df)} rows, {df['ts_code'].nunique()} stocks, "
          f"{df['trade_date'].nunique()} days")
    print(f"Date range: {df['trade_date'].min().date()} ~ {df['trade_date'].max().date()}")

    # MACD_Trend
    print("\nComputing MACD_Trend...")
    df["macd_trend"] = compute_macd_trend(df)
    print(f"  Distribution: {df['macd_trend'].value_counts().sort_index().to_dict()}")

    # AO (Awesome Oscillator)
    print("Computing AO (Awesome Oscillator)...")
    df["ao"] = compute_ao_v2(df)
    print(f"  Range: [{df['ao'].min():.4f}, {df['ao'].max():.4f}], mean={df['ao'].mean():.4f}")

    # Aroon Oscillator
    print("Computing Aroon_Osc...")
    df["aroon_osc"] = compute_aroon_osc(df, period=25)
    print(f"  Range: [{df['aroon_osc'].min():.1f}, {df['aroon_osc'].max():.1f}], mean={df['aroon_osc'].mean():.1f}")

    # Save
    df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")
    print(f"\nSaved: {OUTPUT_CSV}")
    print(f"Columns: {len(df.columns)} (was 45, +3 new)")

    # Quick stats
    print("\nNew columns summary:")
    for col in ["macd_trend", "ao", "aroon_osc"]:
        s = df[col].dropna()
        print(f"  {col}: n={len(s)}, mean={s.mean():.3f}, std={s.std():.3f}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
