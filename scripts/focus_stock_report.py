#!/usr/bin/env python3
"""长期持有核心组合 + 存储板块 每日快报"""
import sys
sys.path.insert(0, "/Users/kaka/stock 0518/adaptive_factor_search")

import pandas as pd
from universe import (
    LONG_TERM_HOLD_LIST, LONG_TERM_HOLD_CODES,
    STORAGE_WATCHLIST, STORAGE_WATCHLIST_CODES,
    STOCK_NAME_MAP, theme_tags_for, format_theme_tags
)

try:
    df = pd.read_csv(
        "/Users/kaka/stock 0518/adaptive_factor_search/data/input_data.csv",
        parse_dates=["trade_date"]
    )
except FileNotFoundError:
    print("⚠️ input_data.csv 未找到，请先下载数据")
    sys.exit(1)

latest_date = df["trade_date"].max()
today = df[df["trade_date"] == latest_date].copy()

if today.empty:
    print(f"⚠️ {latest_date.date()} 无数据")
    sys.exit(0)

print(f"📊 长期持有核心组合 + 存储板块 快报（主人精选版）")
print(f"📅 数据日期: {latest_date.date()}")
print("=" * 80)

# ============ 长期持有 ============
print(f"🟢 【主人精选】长期持有核心组合（10只）")
print(f"    光通信/PCB/算力/光模块/机器人/存储")
print("-" * 80)
print(f"{'代码':<12} {'名称':<10} {'收盘价':>8} {'涨跌幅':>8} {'板块标签'}")
print("-" * 80)

for code, name in LONG_TERM_HOLD_LIST:
    row = today[today["ts_code"] == code]
    if row.empty:
        continue
    r = row.iloc[0]
    tags = format_theme_tags(code)
    pct = r.get("pct_chg", 0)
    price = r.get("close", 0)
    print(f"{code:<12} {name:<10} {price:>8.2f} {pct:>+7.2f}%  {tags}")

# ============ 存储板块 ============
print(f"\n🟡 存储板块观察")
print("-" * 80)
print(f"{'代码':<12} {'名称':<10} {'收盘价':>8} {'涨跌幅':>8} {'板块标签'}")
print("-" * 80)

for code, name in STORAGE_WATCHLIST:
    row = today[today["ts_code"] == code]
    if row.empty:
        continue
    r = row.iloc[0]
    tags = format_theme_tags(code)
    pct = r.get("pct_chg", 0)
    price = r.get("close", 0)
    print(f"{code:<12} {name:<10} {price:>8.2f} {pct:>+7.2f}%  {tags}")

print("\n" + "=" * 80)
