#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""沪深300 技术位置修正"""
import pandas as pd

idx = pd.read_csv('data/index_000300_daily_full.csv', header=None)
idx = idx.iloc[:, 1:3]
idx.columns = ['date','close']
idx['close'] = pd.to_numeric(idx['close'], errors='coerce')
idx = idx.dropna().reset_index(drop=True)
idx['date'] = idx['date'].astype(str)
print(idx.tail(3).to_string(index=False))

cl = idx['close']
last = cl.iloc[-1]
ma20 = cl.rolling(20).mean().iloc[-1]
ma60 = cl.rolling(60).mean().iloc[-1]
ma250 = cl.rolling(250).mean().iloc[-1]
print(f"\n最新 {idx['date'].iloc[-1]} 收 {last:.2f}")
print(f"MA20 {ma20:.2f} ({(last/ma20-1)*100:+.2f}%)")
print(f"MA60 {ma60:.2f} ({(last/ma60-1)*100:+.2f}%)")
print(f"MA250 {ma250:.2f} ({(last/ma250-1)*100:+.2f}%)")
print(f"年线上方: {'是' if last>ma250 else '否'} | MA20上方: {'是' if last>ma20 else '否'}")

# 近5日指数
print('\n近6日:')
for i in range(-6, 0):
    print(f"  {idx['date'].iloc[i]}  {cl.iloc[i]:.2f}")

# 防御退出条件检查: 连续3日不再触发D1-D5
print('\n=== 8/24 池内各主题 ===')
df = pd.read_csv('output/recap/scores_all_20260824.csv')
print('scores_all 行数:', len(df))
print('主题列样例:', df['theme_tags'].head(3).tolist())
