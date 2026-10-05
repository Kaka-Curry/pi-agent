#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""第十四轮 · 次日(9/29)观察清单读数：持仓出场线/均线位 + 观察池 Top10 现状。
只读本地 panel_long（末交易日 20260928）。"""
import json
import os
import pandas as pd
import numpy as np

ROOT = "/Users/kaka/stock 0518/adaptive_factor_search"
os.chdir(ROOT)

p = pd.read_parquet("data/all_a/panel_long.parquet",
                    columns=["ts_code", "date", "close", "high", "low", "pre_close", "ret_1d", "amount"])
maxd = p["date"].max()
dual = json.load(open("data/dual_account_holdings.json"))

print(f"面板末交易日 = {maxd}\n")

# ---------- A. 持仓：均线位 + 出场线 ----------
print("=== A. 持仓出场线 / 均线位（9/28 收盘） ===")
print(f"{'账户':<4}{'名称':<7}{'成本':>9}{'收盘':>9}{'盈亏%':>8}{'MA20':>9}{'MA60':>9}"
      f"{'距−12%':>9}{'距MA20':>8}")
for acct, label in [("aggressive", "进取"), ("stable", "稳健")]:
    for h in dual[acct]["holdings"]:
        c = h["ts_code"]
        g = p[p.ts_code == c].sort_values("date")
        if g.empty:
            print(f"{label:<4}{h.get('name',''):<7}  无面板数据")
            continue
        cl = g["close"].iloc[-1]
        ma20 = g["close"].tail(20).mean()
        ma60 = g["close"].tail(60).mean() if len(g) >= 60 else np.nan
        cost = h.get("cost_price") or np.nan
        pnl = (cl / cost - 1) * 100 if cost else np.nan
        stop = cost * 0.88 if cost else np.nan  # −12%
        d_stop = (cl / stop - 1) * 100 if cost else np.nan
        d_ma20 = (cl / ma20 - 1) * 100
        print(f"{label:<4}{h.get('name',''):<7}{cost:>9.2f}{cl:>9.2f}{pnl:>8.2f}"
              f"{ma20:>9.2f}{ma60:>9.2f}{d_stop:>9.2f}{d_ma20:>8.2f}")

# ---------- B. 观察池（asof 20260928 → 结果日 9/29） ----------
print("\n=== B. 9/29 盘前涨停观察池 Top10（asof 20260928，结果日 9/29） ===")
pool = pd.read_csv("output/nextday_limitup_pool_20260928.csv", dtype={"ts_code": str})
snap = p[p.date == maxd].drop_duplicates("ts_code").set_index("ts_code")
pool["close_0928"] = pool.ts_code.map(snap["close"])
pool["ret_0928"] = pool.ts_code.map(snap["ret_1d"]) * 100
pool["ma20"] = [p[(p.ts_code == c) & (p.date <= maxd)].close.tail(20).mean() for c in pool.ts_code]
pool["pos20"] = (pool.close_0928 / pool.ma20 - 1) * 100
pool["in_holdings"] = pool.ts_code.isin(
    [h["ts_code"] for a in ("aggressive", "stable") for h in dual[a]["holdings"]])
cols = ["ts_code", "name", "industry", "涨停概率%", "close_0928", "ret_0928", "ret_5d", "pos20", "in_holdings"]
print(pool[cols].head(10).to_string(index=False, float_format=lambda x: f"{x:.2f}"))

print(f"\n池内持仓重合数 = {int(pool.in_holdings.sum())} / {len(pool)}")

# ---------- C. 全市场 9/28 极端分布（次日的溢出背景） ----------
m = p[p.date == maxd]
print(f"\n=== C. 全市场 {maxd} 分布（{len(m)} 只） ===")
print(f"  均值 {m.ret_1d.mean()*100:+.2f}%  中位 {m.ret_1d.median()*100:+.2f}%")
print(f"  跌停级(≤−9.8%) {int((m.ret_1d <= -0.098).sum())} 只 | "
      f"跌超5% {int((m.ret_1d <= -0.05).sum())} 只 | 上涨 {int((m.ret_1d > 0).sum())} 只")
print(f"  涨停级(≥+9.8%) {int((m.ret_1d >= 0.098).sum())} 只")
