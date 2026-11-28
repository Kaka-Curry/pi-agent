import pandas as pd
import numpy as np

df = pd.read_csv('data/input_data.csv')

# 保持trade_date为字符串或统一格式
target_dates = ['2026-06-15','2026-06-16','2026-06-17','2026-06-18']

# 先用字符串过滤
week = df[df['trade_date'].isin(target_dates)].copy()
week['trade_date'] = pd.to_datetime(week['trade_date'])

print(f"本周交易日: {target_dates}")
print(f"全池股票数: {week['ts_code'].nunique()}")
print(f"数据行数: {len(week)}")
print(f"各日股票数: {week.groupby('trade_date')['ts_code'].count().to_dict()}")
print()

# 全部数据用于计算prev_close
df_all = df.copy()
df_all['trade_date'] = pd.to_datetime(df_all['trade_date'])
df_all = df_all.sort_values(['ts_code','trade_date'])
df_all['prev_close'] = df_all.groupby('ts_code')['close'].shift(1)
df_all['pct_chg'] = (df_all['close'] - df_all['prev_close']) / df_all['prev_close'] * 100

# 过滤本周数据
week2 = df_all[df_all['trade_date'].isin(pd.to_datetime(target_dates))].copy()

print("=" * 80)
print("一、本周每日大盘概况")
print("=" * 80)

for d in target_dates:
    dd = pd.to_datetime(d)
    day = week2[week2['trade_date'] == dd]
    avg_pct = day['pct_chg'].mean()
    med_pct = day['pct_chg'].median()
    up = (day['pct_chg'] > 0).sum()
    down = (day['pct_chg'] < 0).sum()
    flat = (day['pct_chg'] == 0).sum()
    total = len(day)
    avg_open = day['open'].mean()
    avg_close = day['close'].mean()
    avg_high = day['high'].mean()
    avg_low = day['low'].mean()
    day_range = (day['high'] - day['low']) / day['close'] * 100
    avg_range = day_range.mean()
    max_up = day['pct_chg'].max()
    max_down = day['pct_chg'].min()

    weekday_name = pd.Timestamp(d).strftime('%A')
    print(f"\n{d} ({weekday_name})")
    print(f"  全池平均涨跌幅: {avg_pct:+.2f}%  |  中位数: {med_pct:+.2f}%")
    print(f"  上涨 {up} 只 ({up/total*100:.1f}%) | 下跌 {down} 只 ({down/total*100:.1f}%) | 平盘 {flat} 只")
    print(f"  平均开盘价: {avg_open:.2f} | 平均收盘价: {avg_close:.2f} | 平均最高: {avg_high:.2f} | 平均最低: {avg_low:.2f}")
    print(f"  平均日内波幅: {avg_range:.2f}% | 最大涨幅: {max_up:+.2f}% | 最大跌幅: {max_down:+.2f}%")

# === 2. 本周累计涨跌幅 Top10 / Bottom10 ===
print("\n" + "=" * 80)
print("二、本周累计涨跌幅排名")
print("=" * 80)

first_day = target_dates[0]
last_day = target_dates[-1]

first = df_all[df_all['trade_date'] == pd.to_datetime(first_day)][['ts_code','open']].rename(columns={'open':'week_open'})
last = df_all[df_all['trade_date'] == pd.to_datetime(last_day)][['ts_code','close']].rename(columns={'close':'week_close'})

weekly = pd.merge(first, last, on='ts_code')
weekly['week_pct'] = (weekly['week_close'] - weekly['week_open']) / weekly['week_open'] * 100
weekly = weekly.sort_values('week_pct', ascending=False)

print(f"\n本周累计涨幅 TOP 10 ({first_day}开盘 -> {last_day}收盘):")
print(f"{'排名':<4} {'股票代码':<12} {'周开盘':>10} {'周收盘':>10} {'周涨跌幅':>8}")
print("-" * 48)
for i, (_, row) in enumerate(weekly.head(10).iterrows(), 1):
    print(f"{i:<4} {row['ts_code']:<12} {row['week_open']:>10.2f} {row['week_close']:>10.2f} {row['week_pct']:>+7.2f}%")

print(f"\n本周累计跌幅 BOTTOM 10:")
print(f"{'排名':<4} {'股票代码':<12} {'周开盘':>10} {'周收盘':>10} {'周涨跌幅':>8}")
print("-" * 48)
for i, (_, row) in enumerate(weekly.tail(10).iloc[::-1].iterrows(), 1):
    print(f"{i:<4} {row['ts_code']:<12} {row['week_open']:>10.2f} {row['week_close']:>10.2f} {row['week_pct']:>+7.2f}%")

# === 3. 各日波动率 ===
print("\n" + "=" * 80)
print("三、各日波动率分析（高开低收全距）")
print("=" * 80)

print(f"\n{'交易日期':<14} {'平均波幅%':>10} {'中位波幅%':>10} {'最大波幅%':>10} {'最小波幅%':>10} {'涨/跌家数':>12}")
print("-" * 68)
for d in target_dates:
    dd = pd.to_datetime(d)
    day = week2[week2['trade_date'] == dd]
    ranges = (day['high'] - day['low']) / day['close'] * 100
    up = (day['pct_chg'] > 0).sum()
    down = (day['pct_chg'] < 0).sum()
    print(f"{d:<14} {ranges.mean():>10.2f} {ranges.median():>10.2f} {ranges.max():>10.2f} {ranges.min():>10.2f} {up:>3}/{down:<3}")

# === 4. 周汇总 ===
print("\n" + "=" * 80)
print("四、本周整体市场趋势汇总")
print("=" * 80)

weekly_avg = weekly['week_pct'].mean()
weekly_median = weekly['week_pct'].median()
weekly_up = (weekly['week_pct'] > 0).sum()
weekly_down = (weekly['week_pct'] < 0).sum()
print(f"\n全周累计（{first_day}开盘 -> {last_day}收盘）:")
print(f"  全池平均周涨跌幅: {weekly_avg:+.2f}%")
print(f"  全池中位数周涨跌幅: {weekly_median:+.2f}%")
print(f"  周上涨股票: {weekly_up} 只 ({weekly_up/len(weekly)*100:.1f}%)")
print(f"  周下跌股票: {weekly_down} 只 ({weekly_down/len(weekly)*100:.1f}%)")

if weekly_avg > 3:
    trend = "强势上涨行情"
elif weekly_avg > 1:
    trend = "震荡上行"
elif weekly_avg > -1:
    trend = "横盘震荡"
elif weekly_avg > -3:
    trend = "震荡下行"
else:
    trend = "弱势下跌行情"

up_days = sum(1 for d in target_dates if (week2[week2['trade_date']==pd.to_datetime(d)]['pct_chg']>0).sum() > (week2[week2['trade_date']==pd.to_datetime(d)]['pct_chg']<0).sum())

print(f"\n市场趋势判断: {trend}")
print(f"  上涨天数: {up_days}/4")
print(f"  全池周均涨跌幅: {weekly_avg:+.2f}%")
print(f"  上涨家数占比: {weekly_up/len(weekly)*100:.1f}%")

print(f"\n每日涨跌方向统计:")
print(f"{'日期':<14} {'涨(%)':>8} {'跌(%)':>8} {'涨跌比':>10} {'判断':>12}")
print("-" * 54)
for d in target_dates:
    dd = pd.to_datetime(d)
    day = week2[week2['trade_date'] == dd]
    up_pct = (day['pct_chg'] > 0).sum() / len(day) * 100
    down_pct = (day['pct_chg'] < 0).sum() / len(day) * 100
    ratio = (day['pct_chg'] > 0).sum() / max((day['pct_chg'] < 0).sum(), 1)
    if up_pct > 60:
        judgement = "强势"
    elif up_pct > 50:
        judgement = "偏强"
    elif up_pct > 40:
        judgement = "偏弱"
    else:
        judgement = "弱势"
    print(f"{d:<14} {up_pct:>7.1f}% {down_pct:>7.1f}% {ratio:>9.2f}:1 {judgement:>12}")

with open('weekly_report_20260618.txt', 'w', encoding='utf-8') as f:
    f.write(f"每周行情分析报告（2026-06-15 ~ 2026-06-18）\n")
    f.write("=" * 60 + "\n")
    f.write(f"分析范围: 全池 {week['ts_code'].nunique()} 只股票\n")
    f.write(f"本周交易日: {', '.join(target_dates)}\n\n")
    f.write(f"市场趋势: {trend}\n")
    f.write(f"全池周均涨跌幅: {weekly_avg:+.2f}%\n")
    f.write(f"周上涨股票占比: {weekly_up/len(weekly)*100:.1f}%\n")

print(f"\n报告已保存至: weekly_report_20260618.txt")
