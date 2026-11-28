# -*- coding: utf-8 -*-
"""每只股票的"主力画像"诊断：tail_ret 效果是否因股而异 + 异常检测。

回答三个问题：
  1. 193 只票的 tail_ret→次日 的 per-stock 相关系数分布（主力手法差异有多大）
  2. "异常度"(相对自身历史的 z-score) 是否比原始 tail_ret 更能预测次日
  3. 每只票的"尾盘拉升→次日"历史命中率分布
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from pkg.data import loader

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "minute_db" / "pool_min15.sqlite"


def load_panel() -> pd.DataFrame:
    con = sqlite3.connect(str(DB))
    m15 = pd.read_sql_query(
        "SELECT ts_code, trade_time, trade_date, open, high, low, close, vol, amount FROM bars_min",
        con)
    con.close()
    m15["trade_time"] = pd.to_datetime(m15["trade_time"])
    m15["hhmm"] = m15["trade_time"].dt.hour * 100 + m15["trade_time"].dt.minute

    rows = []
    for (code, date), g in m15.sort_values("trade_time").groupby(["ts_code", "trade_date"]):
        g = g.sort_values("trade_time")
        o, c = g["open"].iloc[0], g["close"].iloc[-1]
        tot = g["vol"].sum()
        vwap = g["amount"].sum() / tot if tot else np.nan
        tail = g[g["hhmm"] >= 1430]
        rows.append({
            "ts_code": code, "trade_date": date,
            "tail_ret": tail["close"].iloc[-1] / tail["open"].iloc[0] - 1 if not tail.empty else np.nan,
            "vwap_dev": (c / vwap - 1) if vwap and not pd.isna(vwap) else np.nan,
            "am_vol_share": g[g["hhmm"] <= 1130]["vol"].sum() / tot if tot else np.nan,
        })
    fac = pd.DataFrame(rows)

    daily = loader.load_pool_daily()
    daily["trade_date"] = pd.to_datetime(daily["trade_date"]).dt.strftime("%Y-%m-%d")
    daily = daily.sort_values(["ts_code", "trade_date"])
    g = daily.groupby("ts_code", group_keys=False)
    daily["fwd_1d"] = g["close"].shift(-1) / daily["close"] - 1
    return fac.merge(daily[["ts_code", "trade_date", "fwd_1d"]],
                     on=["ts_code", "trade_date"], how="left")


def main() -> None:
    df = load_panel().dropna(subset=["tail_ret", "fwd_1d"])
    print(f"面板: {df['ts_code'].nunique()} 只 × {df['trade_date'].nunique()} 日")

    # ① per-stock tail_ret → fwd_1d 相关系数分布
    print("\n" + "=" * 64)
    print("① 每只票的 tail_ret→次日 相关系数（主力手法差异）")
    print("=" * 64)
    per_stock = []
    for code, sub in df.groupby("ts_code"):
        if len(sub) < 40:
            continue
        r = sub["tail_ret"].corr(sub["fwd_1d"], method="spearman")
        per_stock.append({"ts_code": code, "corr": r, "n": len(sub),
                          "tail_mean": sub["tail_ret"].mean()})
    ps = pd.DataFrame(per_stock)
    print(f"有效票数: {len(ps)}")
    print(f"相关系数分布: 均值 {ps['corr'].mean():+.3f}, 中位 {ps['corr'].median():+.3f}")
    print(f"  负相关(尾盘拉→跌): {(ps['corr']<0).sum()} 只")
    print(f"  正相关(尾盘拉→涨): {(ps['corr']>0).sum()} 只")
    print(f"  |corr|>0.15 的票: {(ps['corr'].abs()>0.15).sum()} 只")
    print("\n最强负相关 5 只:")
    print(ps.nsmallest(5, "corr")[["ts_code", "corr", "n"]].to_string(index=False))
    print("最强正相关 5 只:")
    print(ps.nlargest(5, "corr")[["ts_code", "corr", "n"]].to_string(index=False))

    # ② 异常检测：tail_ret 相对自身历史的 z-score
    print("\n" + "=" * 64)
    print("② 异常度(z-score) vs 原始 tail_ret 的 IC 对比")
    print("=" * 64)
    df["tail_z"] = df.groupby("ts_code")["tail_ret"].transform(
        lambda s: (s - s.mean()) / s.std())
    df["vwap_z"] = df.groupby("ts_code")["vwap_dev"].transform(
        lambda s: (s - s.mean()) / s.std())

    def ic(factor):
        ics = []
        for _, s in df.dropna(subset=[factor, "fwd_1d"]).groupby("trade_date"):
            if len(s) >= 30 and s[factor].nunique() >= 3:
                ics.append(s[factor].corr(s["fwd_1d"], method="spearman"))
        ics = pd.Series(ics)
        return ics.mean(), ics.mean() / ics.std() if ics.std() > 0 else 0, len(ics)

    for f in ["tail_ret", "tail_z", "vwap_dev", "vwap_z"]:
        m, ir, n = ic(f)
        print(f"  {f:<12} IC={m:+.4f}  ICIR={ir:+.3f}  n={n}")

    # ③ 每只票"尾盘拉升(自身top1/3)→次日"命中率
    print("\n" + "=" * 64)
    print("③ 每只票'尾盘异常拉升'后的次日平均收益分布")
    print("=" * 64)
    cond = []
    for code, sub in df.groupby("ts_code"):
        if len(sub) < 40:
            continue
        thr = sub["tail_ret"].quantile(0.67)  # 该票自己的高尾盘阈值
        high = sub[sub["tail_ret"] >= thr]
        low = sub[sub["tail_ret"] <= sub["tail_ret"].quantile(0.33)]
        cond.append({"ts_code": code,
                     "high_next": high["fwd_1d"].mean(),
                     "low_next": low["fwd_1d"].mean(),
                     "spread": high["fwd_1d"].mean() - low["fwd_1d"].mean()})
    cd = pd.DataFrame(cond)
    print(f"尾盘高组次日均值: {cd['high_next'].mean():+.3%}  (中位 {cd['high_next'].median():+.3%})")
    print(f"尾盘低组次日均值: {cd['low_next'].mean():+.3%}")
    print(f"高低差(spread): 均值 {cd['spread'].mean():+.3%}, "
          f"负占比(尾盘拉反而跌) {(cd['spread']<0).mean():.1%}")


if __name__ == "__main__":
    main()
