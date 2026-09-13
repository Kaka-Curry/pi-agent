#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scores_all 8/24 Top20 + 关注标的提取"""
import pandas as pd

df = pd.read_csv('output/recap/scores_all_20260824.csv')
df['rank_today_v3'] = pd.to_numeric(df['rank_today_v3'], errors='coerce')

cols = ['ts_code','name','close','ret_1d','rank_today_v3','score_v3','bias_ma20','theme_tags','score_v3_launch','score_v3_reversal','score_v3_rhythm']
d = df[cols].copy()
d['ret_1d'] = (d['ret_1d']*100).round(2)
d['bias_ma20'] = (d['bias_ma20']*100).round(1)
d['score_v3'] = d['score_v3'].round(3)

print('=== V3 Top20 (8/24) ===')
top = d.sort_values('rank_today_v3').head(20)
for _, r in top.iterrows():
    print(f"#{int(r['rank_today_v3']):>2} {r['name']:<8} {r['ts_code']} 收{r['close']:>8.2f} 涨跌{r['ret_1d']:+6.2f}% v3={r['score_v3']:.3f} bias={r['bias_ma20']:+6.1f}% {r['theme_tags'][:22]}")

print('\n=== 关注标的 ===')
watch = {'300223.SZ':'北京君正','600183.SH':'生益科技','688362.SH':'甬矽电子','300548.SZ':'长芯博创',
         '002409.SZ':'雅克科技','601208.SH':'东材科技','688195.SH':'腾景科技','300857.SZ':'协创数据',
         '300502.SZ':'新易盛','301205.SZ':'联特科技','688120.SH':'华海清科','300604.SZ':'长川科技',
         '688019.SH':'安集科技','688012.SH':'中微公司','300394.SZ':'天孚通信'}
for code, name in watch.items():
    r = d[d['ts_code']==code]
    if len(r):
        r = r.iloc[0]
        print(f"{name:<6} {code} #{int(r['rank_today_v3'])} v3={r['score_v3']:.3f} 收{r['close']:.2f} 涨跌{r['ret_1d']:+.2f}% bias={r['bias_ma20']:+.1f}% launch={r['score_v3_launch']:.2f} rev={r['score_v3_reversal']:.2f} rhy={r['score_v3_rhythm']:.2f}")
    else:
        print(f"{name:<6} {code} 不在scores_all")

print('\n=== Top20 涨跌统计 ===')
print(f"Top20均涨: {top['ret_1d'].mean():+.2f}% vs 全池均: {d['ret_1d'].mean():+.2f}%")
print(f"Top20上涨: {(top['ret_1d']>0).sum()}/20")

# 防御退出条件: D1-D5 需要连续3日不触发 → 记录 8/19-8/24 指数跌幅
print('\n=== 指数近5日日跌幅 ===')
idx = pd.read_csv('data/index_000300_daily_full.csv', header=None)
idx = idx.iloc[:, 1:3]
idx.columns = ['date','close']
idx['close'] = pd.to_numeric(idx['close'], errors='coerce')
idx = idx.dropna().reset_index(drop=True)
idx['chg'] = idx['close'].pct_change()*100
print(idx.tail(6).to_string(index=False))
