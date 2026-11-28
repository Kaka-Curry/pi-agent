#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小7 8/24 竞赛复盘数据提取"""
import pandas as pd

df = pd.read_csv('data/input_data.csv', dtype={'ts_code': str})
df['trade_date'] = df['trade_date'].astype(str)
dates = sorted(df['trade_date'].unique())
print('最新交易日:', dates[-1], '| 共', len(dates), '个交易日')

# 1) 雅克科技 8/14-8/24 价格路径
print('\n=== 雅克科技 002409.SZ 近10日 ===')
yake = df[(df['ts_code']=='002409.SZ') & (df['trade_date']>='2026-08-12')][['trade_date','open','high','low','close']]
print(yake.to_string(index=False))

# 2) 全池 8/24 涨跌统计
prev, curr = dates[-2], dates[-1]
p = df[df['trade_date']==prev][['ts_code','close']].rename(columns={'close':'c_prev'})
c = df[df['trade_date']==curr][['ts_code','close','vol']].rename(columns={'close':'c_curr','vol':'vol_curr'})
m = p.merge(c, on='ts_code')
m['chg'] = (m['c_curr']/m['c_prev']-1)*100
print(f"\n=== 全池 {curr} ===")
print(f"池均涨幅: {m['chg'].mean():+.2f}% | 上涨: {(m['chg']>0).sum()} | 下跌: {(m['chg']<0).sum()} | 平: {(m['chg']==0).sum()}")
print(f"涨停(>=9.8%): {(m['chg']>=9.8).sum()} | 跌停(<=-9.8%): {(m['chg']<=-9.8).sum()} | 跌幅>5%: {(m['chg']<=-5).sum()}")
print(f"涨幅Top8:\n{m.nlargest(8,'chg')[['ts_code','chg']].to_string(index=False)}")
print(f"跌幅Top8:\n{m.nsmallest(8,'chg')[['ts_code','chg']].to_string(index=False)}")

# 3) 关键主线标的 8/24 收盘
print('\n=== 主线/关注标的 ===')
watch = {'688195.SH':'腾景科技','600183.SH':'生益科技','601208.SH':'东材科技','300223.SZ':'北京君正',
         '002980.SZ':'华盛昌','002409.SZ':'雅克科技','688362.SH':'甬矽电子','300857.SZ':'协创数据',
         '301217.SZ':'铜冠铜箔','600206.SH':'有研新材','300502.SZ':'新易盛','601869.SH':'长飞光纤',
         '300548.SZ':'长芯博创','002975.SZ':'博杰股份','300751.SZ':'迈为股份','688808.SH':'联讯仪器',
         '688807.SH':'优迅股份','600353.SH':'旭光电子','300139.SZ':'晓程科技'}
w = df[df['ts_code'].isin(watch.keys()) & (df['trade_date']==curr)][['ts_code','close']]
for _,r in w.iterrows():
    code = r['ts_code']
    prev_c = p[p['ts_code']==code]['c_prev'].values
    chg = (r['close']/prev_c[0]-1)*100 if len(prev_c) else float('nan')
    print(f"{watch[code]:<6} {code} 收{r['close']:>8.2f} 涨跌{chg:+6.2f}%")

# 4) 沪深300 vs MA20/MA60/MA250
print('\n=== 沪深300 位置 ===')
idx = pd.read_csv('data/index_000300_daily_full.csv')
idx.columns = [c.strip() for c in idx.columns]
idx = idx.iloc[:, :2]
idx.columns = ['date','close']
idx['close'] = pd.to_numeric(idx['close'], errors='coerce')
idx = idx.dropna()
idx['date'] = idx['date'].astype(str).str.replace(',','')
cl = idx['close']
ma20 = cl.rolling(20).mean().iloc[-1]
ma60 = cl.rolling(60).mean().iloc[-1]
ma250 = cl.rolling(250).mean().iloc[-1]
last = cl.iloc[-1]
print(f"最新: {idx['date'].iloc[-1]} 收{last:.2f}")
print(f"MA20={ma20:.2f} ({(last/ma20-1)*100:+.2f}%) | MA60={ma60:.2f} ({(last/ma60-1)*100:+.2f}%) | MA250={ma250:.2f} ({(last/ma250-1)*100:+.2f}%)")
print(f"年线上方: {'是' if last>ma250 else '否'} | MA20上方: {'是' if last>ma20 else '否'}")
