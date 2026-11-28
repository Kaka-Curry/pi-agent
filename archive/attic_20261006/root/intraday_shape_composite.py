# -*- coding: utf-8 -*-
"""日内形态复合因子：合成 + IC + 正交性检验。

把负 IC 的形态因子（下影线/振幅/上影线/收盘位置/收盘强度）合成一个
「形态弱」分数（越高 = 日内形态越妖 = 次日反转概率越高）。

再做两件事：
  1. 合成因子 IC（应比单因子更负）
  2. 与现有因子（ret_1d/5d/20d、vol_20d）的正交性（横截面 Spearman 相关）

用法：python intraday_shape_composite.py
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pkg.data import loader

NEG_FACTORS = ["lower_shadow", "amplitude", "upper_shadow", "close_pos", "close_strength"]


def pct_rank(s: pd.Series) -> pd.Series:
    return s.rank(pct=True)


def daily_panel() -> pd.DataFrame:
    df = loader.load_pool_daily().sort_values(["ts_code", "trade_date"])
    g = df.groupby("ts_code", group_keys=False)
    prev_close = g["close"].shift(1)
    rng = (df["high"] - df["low"]).replace(0, np.nan)

    df["open_gap"] = df["open"] / prev_close - 1
    df["open_pos"] = (df["open"] - df["low"]) / rng
    df["close_pos"] = (df["close"] - df["low"]) / rng
    df["close_strength"] = df["close"] / df["open"] - 1
    df["upper_shadow"] = (df["high"] - df[["open", "close"]].max(axis=1)) / prev_close
    df["lower_shadow"] = (df[["open", "close"]].min(axis=1) - df["low"]) / prev_close
    df["amplitude"] = rng / prev_close

    df["ret_1d"] = df["close"] / prev_close - 1
    df["ret_5d"] = df["close"] / g["close"].shift(5) - 1
    df["ret_20d"] = df["close"] / g["close"].shift(20) - 1
    df["vol_20d"] = df.groupby("ts_code")["ret_1d"].transform(lambda s: s.rolling(20).std())
    df["fwd_1d"] = g["close"].shift(-1) / df["close"] - 1
    df["fwd_5d"] = g["close"].shift(-5) / df["close"] - 1
    return df


def compute_ic(df: pd.DataFrame, factor: str, fwd: str, min_stocks: int = 30) -> dict:
    ics = []
    for _, sub in df.groupby("trade_date"):
        s = sub[[factor, fwd]].dropna()
        if len(s) < min_stocks or s[factor].nunique() < 3:
            continue
        ics.append(s[factor].corr(s[fwd], method="spearman"))
    ics = pd.Series(ics, dtype=float)
    if ics.empty or ics.std() == 0:
        return {"ic_mean": np.nan, "icir": np.nan, "n": len(ics)}
    return {"ic_mean": ics.mean(), "icir": ics.mean() / ics.std(), "n": len(ics)}


def main() -> None:
    df = daily_panel()

    # 合成：每日横截面内，各负向因子转百分位后等权相加，再转百分位
    for f in NEG_FACTORS:
        df[f"{f}_r"] = df.groupby("trade_date")[f].transform(pct_rank)
    df["shape_weak"] = df[[f"{f}_r" for f in NEG_FACTORS]].mean(axis=1)
    df["shape_weak"] = df.groupby("trade_date")["shape_weak"].transform(pct_rank)

    print("=" * 70)
    print("1. 合成因子「shape_weak」IC（越高越弱，应负 IC）")
    print("=" * 70)
    for fwd in ("fwd_1d", "fwd_5d"):
        r = compute_ic(df, "shape_weak", fwd)
        print(f"  shape_weak → {fwd}: IC={r['ic_mean']:+.4f}  ICIR={r['icir']:+.4f}  n={r['n']}")

    print()
    print("=" * 70)
    print("2. 与现有因子的横截面正交性（Spearman 相关，跨日平均）")
    print("=" * 70)
    existing = ["ret_1d", "ret_5d", "ret_20d", "vol_20d", "close_pos", "amplitude"]
    corrs = []
    for f in existing:
        c = []
        for _, sub in df.dropna(subset=["shape_weak", f]).groupby("trade_date"):
            if len(sub) >= 30:
                c.append(sub["shape_weak"].corr(sub[f], method="spearman"))
        if c:
            corrs.append((f, float(np.mean(c))))
    corrs.sort(key=lambda x: abs(x[1]), reverse=True)
    print(f"  {'因子':<16}{'与 shape_weak 平均相关':>22}")
    for f, c in corrs:
        print(f"  {f:<16}{c:>+22.3f}")

    print()
    print("=" * 70)
    print("3. 分层单调性：按 shape_weak 分 5 组，看 fwd_1d 均值")
    print("=" * 70)
    df["q"] = df.groupby("trade_date")["shape_weak"].transform(
        lambda s: pd.qcut(s, 5, labels=False, duplicates="drop"))
    g = df.dropna(subset=["q", "fwd_1d"]).groupby("q")["fwd_1d"]
    print(f"  {'组':<4}{'fwd_1d 均值':>12}{'样本数':>10}")
    for q, grp in g:
        print(f"  Q{q+1:<3}{grp.mean():>+12.4%}{len(grp):>10}")

    print()
    print("=" * 70)
    print("4. Walk-forward 年度稳定性：分年看 IC 是否符号稳定")
    print("=" * 70)
    df["year"] = pd.to_datetime(df["trade_date"]).dt.year
    print(f"  {'年份':<6}{'shape_weak IC':>16}{'残差IC(剔ret_1d)':>18}{'n天':>8}")
    for yr, sub in df.groupby("year"):
        ics, rics = [], []
        for _, s in sub.dropna(subset=["shape_weak", "fwd_1d"]).groupby("trade_date"):
            if len(s) >= 30 and s["shape_weak"].nunique() >= 3:
                ics.append(s["shape_weak"].corr(s["fwd_1d"], method="spearman"))
        for _, s in sub.dropna(subset=["shape_weak", "ret_1d", "fwd_1d"]).groupby("trade_date"):
            if len(s) >= 30:
                z = (s["shape_weak"] - s["shape_weak"].mean()) / s["shape_weak"].std()
                w = (s["ret_1d"] - s["ret_1d"].mean()) / s["ret_1d"].std()
                beta = np.cov(z, w)[0, 1]
                resid = pd.Series(z - beta * w, index=s.index)
                rics.append(resid.corr(s["fwd_1d"], method="spearman"))
        ics, rics = pd.Series(ics), pd.Series(rics)
        print(f"  {yr:<6}{ics.mean():>+16.4f}{rics.mean():>+18.4f}{len(ics):>8}")


if __name__ == "__main__":
    main()
