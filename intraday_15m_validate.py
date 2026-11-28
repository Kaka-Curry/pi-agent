# -*- coding: utf-8 -*-
"""tail_ret 等日内因子验证：分月稳定性 + 分层收益（市场中性多空）。

数据：data/minute_db/pool_min15.sqlite 的 bars_min（193只×134天）。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from pkg.data import loader

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "minute_db" / "pool_min15.sqlite"


def load_min15() -> pd.DataFrame:
    con = sqlite3.connect(str(DB))
    df = pd.read_sql_query(
        "SELECT ts_code, trade_time, trade_date, open, high, low, close, vol, amount "
        "FROM bars_min", con)
    con.close()
    df["trade_time"] = pd.to_datetime(df["trade_time"])
    df["hhmm"] = df["trade_time"].dt.hour * 100 + df["trade_time"].dt.minute
    return df


def intraday_factors(m15: pd.DataFrame) -> pd.DataFrame:
    m15 = m15.sort_values(["ts_code", "trade_time"])
    rows = []
    for (code, date), g in m15.groupby(["ts_code", "trade_date"]):
        g = g.sort_values("trade_time")
        o = g["open"].iloc[0]
        c = g["close"].iloc[-1]
        total_vol = g["vol"].sum()
        vwap = g["amount"].sum() / total_vol if total_vol > 0 else np.nan
        morning = g[g["hhmm"] <= 1000]
        tail = g[g["hhmm"] >= 1430]
        pm = g[g["hhmm"] > 1130]
        rng = g["high"].max() - g["low"].min()

        def ret_of(sub, start_px):
            return sub["close"].iloc[-1] / start_px - 1 if not sub.empty and start_px else np.nan

        rows.append({
            "ts_code": code, "trade_date": date,
            "tail_ret": ret_of(tail, tail["open"].iloc[0]) if not tail.empty else np.nan,
            "tail_vol_share": tail["vol"].sum() / total_vol if total_vol > 0 else np.nan,
            "pm_ret": ret_of(pm, pm["open"].iloc[0]) if not pm.empty else np.nan,
            "vwap_dev": (c / vwap - 1) if vwap and not pd.isna(vwap) else np.nan,
            "amplitude": rng / o if o else np.nan,
        })
    return pd.DataFrame(rows)


def main() -> None:
    m15 = load_min15()
    print(f"bars_min: {len(m15)} 行, {m15['ts_code'].nunique()} 只 × {m15['trade_date'].nunique()} 日")
    fac = intraday_factors(m15)

    daily = loader.load_pool_daily()
    daily["trade_date"] = pd.to_datetime(daily["trade_date"]).dt.strftime("%Y-%m-%d")
    daily = daily.sort_values(["ts_code", "trade_date"])
    g = daily.groupby("ts_code", group_keys=False)
    daily["fwd_1d"] = g["close"].shift(-1) / daily["close"] - 1
    daily["fwd_5d"] = g["close"].shift(-5) / daily["close"] - 1

    df = fac.merge(daily[["ts_code", "trade_date", "fwd_1d", "fwd_5d"]],
                   on=["ts_code", "trade_date"], how="left")
    df["month"] = pd.to_datetime(df["trade_date"]).dt.to_period("M").astype(str)

    print("\n" + "=" * 64)
    print("① 分月稳定性：tail_ret / tail_vol_share 的 fwd_1d IC")
    print("=" * 64)
    print(f"{'月份':<10}{'tail_ret IC':>14}{'tail_vol IC':>14}{'n天':>7}")
    for m, sub in df.groupby("month"):
        def ic(f):
            ics = []
            for _, s in sub.dropna(subset=[f, "fwd_1d"]).groupby("trade_date"):
                if len(s) >= 30 and s[f].nunique() >= 3:
                    ics.append(s[f].corr(s["fwd_1d"], method="spearman"))
            return np.mean(ics) if ics else np.nan
        print(f"{m:<10}{ic('tail_ret'):>+14.4f}{ic('tail_vol_share'):>+14.4f}"
              f"{sub['trade_date'].nunique():>7}")

    print("\n" + "=" * 64)
    print("② 分层收益：tail_ret 分 5 层（市场中性多空 Q1-Q5）")
    print("=" * 64)
    df["q"] = df.groupby("trade_date")["tail_ret"].transform(
        lambda s: pd.qcut(s, 5, labels=False, duplicates="drop"))
    print(f"{'层':<6}{'fwd_1d 日均':>14}{'fwd_5d 日均':>14}")
    for q in range(5):
        sub = df[df["q"] == q]
        d1 = sub.groupby("trade_date")["fwd_1d"].mean()
        d5 = sub.groupby("trade_date")["fwd_5d"].mean()
        print(f"Q{q+1:<5}{d1.mean():>+14.4%}{d5.mean():>+14.4%}")
    # 多空
    q0 = df[df["q"] == 0].groupby("trade_date")["fwd_1d"].mean()
    q4 = df[df["q"] == 4].groupby("trade_date")["fwd_1d"].mean()
    ls = (q0 - q4).dropna()
    ann = (1 + ls).prod() ** (252 / len(ls)) - 1 if len(ls) else np.nan
    t = ls.mean() / ls.std() * np.sqrt(len(ls)) if ls.std() > 0 else 0
    print(f"\n多空 Q1-Q5: 日均 {ls.mean():+.4%}, t值 {t:+.2f}, 年化 {ann:+.2%}, n={len(ls)}")

    # 每层超额（对等权池）
    print("\n" + "=" * 64)
    print("③ tail_ret 各层相对等权池的超额（剔除市场 beta）")
    print("=" * 64)
    bench = df.groupby("trade_date")["fwd_1d"].mean()
    print(f"{'层':<6}{'超额/日':>12}")
    for q in range(5):
        sub = df[df["q"] == q]
        d1 = sub.groupby("trade_date")["fwd_1d"].mean()
        ex = (d1 - bench).dropna()
        print(f"Q{q+1:<5}{ex.mean():>+12.4%}")


if __name__ == "__main__":
    main()
