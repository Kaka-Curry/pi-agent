import pandas as pd
import numpy as np

df = pd.read_csv('data/input_data.csv')
df['trade_date'] = pd.to_datetime(df['trade_date'])

stocks_info = [
    ('688017.SH', '绿的谐波', True),
    ('688041.SH', '海光信息', True),
    ('688008.SH', '澜起科技', True),
    ('688313.SH', '仕佳光子', True),
    ('002428.SZ', '云南锗业', True),
    ('001309.SZ', '德明利', True),
    ('688498.SH', '源杰科技', False),
    ('300308.SZ', '中际旭创', False),
    ('300394.SZ', '天孚通信', False),
    ('300502.SZ', '新易盛', False),
    ('002384.SZ', '东山精密', False),
]

target_dates = ['2026-06-12', '2026-06-15', '2026-06-16', '2026-06-17', '2026-06-18']
prior_date = '2026-06-11'

print(f"{'代码':<12} {'名称':<10} {'持仓':<4} {'6/12收盘':<10} {'6/15收盘':<10} {'6/16收盘':<10} {'6/17收盘':<10} {'6/18收盘':<10} {'本周涨跌':<10} {'MA20':<10} {'乖离率%':<10}")
print("="*115)

for ts_code, name, held in stocks_info:
    sub = df[df['ts_code'] == ts_code].set_index('trade_date').sort_index()
    
    closes = {}
    for d in target_dates:
        dt = pd.Timestamp(d)
        closes[d] = sub.loc[dt, 'close'] if dt in sub.index else None
    
    dt_prior = pd.Timestamp(prior_date)
    close_prior = sub.loc[dt_prior, 'close'] if dt_prior in sub.index else None
    
    c18 = closes['2026-06-18']
    wk_chg = (c18 - close_prior) / close_prior * 100 if (c18 is not None and close_prior is not None and close_prior != 0) else None
    
    sub_before = sub.loc[:'2026-06-18']
    if len(sub_before) >= 20:
        ma20 = sub_before['close'].rolling(20).mean().iloc[-1]
        bias = (c18 - ma20) / ma20 * 100 if (c18 is not None and ma20 != 0) else None
    else:
        ma20 = None; bias = None
    
    held_str = '✓持仓' if held else '监控'
    c12, c15, c16, c17 = closes['2026-06-12'], closes['2026-06-15'], closes['2026-06-16'], closes['2026-06-17']
    
    def fmt(v, d=2):
        return f'{v:.{d}f}' if v is not None else 'N/A'
    
    print(f"{ts_code:<12} {name:<10} {held_str:<4} {fmt(c12):<10} {fmt(c15):<10} {fmt(c16):<10} {fmt(c17):<10} {fmt(c18):<10} {fmt(wk_chg,1)+'%' if wk_chg is not None else 'N/A':<10} {fmt(ma20):<10} {fmt(bias,2)+'%' if bias is not None else 'N/A':<10}")

print()
print("="*115)
print("技术形态分析：")
print()

for ts_code, name, held in stocks_info:
    sub = df[df['ts_code'] == ts_code].set_index('trade_date').sort_index()
    sub_before = sub.loc[:'2026-06-18']
    recent = sub_before.tail(60)
    c18 = float(recent.loc[pd.Timestamp('2026-06-18'), 'close'])
    
    ma5 = float(recent['close'].rolling(5).mean().iloc[-1]) if len(recent) >= 5 else None
    ma10 = float(recent['close'].rolling(10).mean().iloc[-1]) if len(recent) >= 10 else None
    ma20 = float(recent['close'].rolling(20).mean().iloc[-1]) if len(recent) >= 20 else None
    ma60 = float(recent['close'].rolling(60).mean().iloc[-1]) if len(recent) >= 60 else None
    
    h20 = float(recent['close'].tail(20).max())
    l20 = float(recent['close'].tail(20).min())
    pos_20 = (c18 - l20) / (h20 - l20) * 100 if h20 != l20 else 50.0
    
    vol_last = float(recent.iloc[-1]['vol'])
    vol_avg_20 = float(recent.tail(20)['vol'].mean())
    vol_ratio = vol_last / vol_avg_20 if vol_avg_20 > 0 else 0.0
    
    patterns = []
    
    if ma5 is not None and ma10 is not None and ma20 is not None:
        if c18 > ma5 > ma10 > ma20:
            patterns.append("多头排列(5>10>20)")
        elif ma20 > ma10 > ma5:
            patterns.append("空头排列(20>10>5)")
        elif c18 > ma20 and ma5 > ma10:
            patterns.append("短期均线上穿")
        elif c18 < ma20 and ma5 < ma10:
            patterns.append("短期均线下压")
        else:
            patterns.append("均线缠绕")
    
    if c18 is not None and ma20 is not None:
        if c18 > ma20 * 1.10:
            patterns.append("远离MA20(超买)")
        elif c18 > ma20 * 1.05:
            patterns.append("偏强运行")
        elif abs(c18 - ma20) / ma20 < 0.02:
            patterns.append("贴近MA20")
        elif c18 < ma20 * 0.95:
            patterns.append("偏离MA20下方(超卖)")
    
    if pos_20 > 80:
        patterns.append("20日高位(>80%)")
    elif pos_20 < 20:
        patterns.append("20日低位(<20%)")
    
    if vol_ratio > 1.5:
        patterns.append(f"放量({vol_ratio:.1f}x)")
    elif vol_ratio < 0.6:
        patterns.append(f"缩量({vol_ratio:.1f}x)")
    
    row = recent.iloc[-1]
    o, h, l, c = float(row['open']), float(row['high']), float(row['low']), float(row['close'])
    body = abs(c - o)
    upper_shadow = h - max(o, c)
    lower_shadow = min(o, c) - l
    
    if body > 0:
        if c > o and upper_shadow < body * 0.3 and lower_shadow < body * 0.3:
            patterns.append("光头光脚阳线")
        elif c < o and upper_shadow < body * 0.3 and lower_shadow < body * 0.3:
            patterns.append("光头光脚阴线")
        elif c > o and lower_shadow > body * 2:
            patterns.append("锤子线(下影线长)")
        elif c < o and upper_shadow > body * 2:
            patterns.append("倒锤线(上影线长)")
        elif c > o:
            patterns.append("收阳")
        else:
            patterns.append("收阴")
    
    last5 = recent.tail(5)['close'].values
    if len(last5) >= 5:
        up_days = sum(1 for i in range(1, 5) if last5[-i] > last5[-i-1])
        down_days = 4 - up_days
        if up_days >= 3:
            patterns.append(f"{up_days}阳/5日")
        elif down_days >= 3:
            patterns.append(f"{down_days}阴/5日")
    
    held_str = '📌持仓' if held else '👀监控'
    print(f"【{held_str} {ts_code} {name}】6/18收盘={c18:.2f}")
    if all(x is not None for x in [ma5, ma10, ma20, ma60]):
        print(f"   MA5={ma5:.2f} MA10={ma10:.2f} MA20={ma20:.2f} MA60={ma60:.2f}")
    print(f"   20日区间: {l20:.2f} ~ {h20:.2f}, 当前在区间{pos_20:.0f}%位置")
    print(f"   量比(20日均): {vol_ratio:.2f}x")
    print(f"   形态: {' | '.join(patterns)}")
    print()
