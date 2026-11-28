#!/usr/bin/env python3
"""计算投资组合的Alpha和Beta"""
import pandas as pd
import numpy as np
from numpy.linalg import lstsq
import sys
sys.path.insert(0, '.')
from universe import STOCK_NAME_MAP

data = pd.read_csv('data/input_data.csv')
data['trade_date'] = pd.to_datetime(data['trade_date'])
data = data.sort_values(['ts_code', 'trade_date'])

portfolio_codes = ['300657.SZ','300620.SZ','002384.SZ','688019.SH','600183.SH','600584.SH',
                '601869.SH','603929.SH','688008.SH','688313.SH','300776.SZ','002281.SZ',
                '301377.SZ','003009.SZ']
n = len(portfolio_codes)

# 最近150个交易日
all_dates = sorted(data['trade_date'].unique())
dates = [d for d in all_dates if d >= pd.Timestamp('2025-11-01')][-150:]
print(f'窗口: {dates[0].date()} ~ {dates[-1].date()} ({len(dates)}天)')

# 构建每只持仓收益率
portfolio_rets = {}
for code in portfolio_codes:
    sd = data[(data['ts_code'] == code) & (data['trade_date'].isin(dates))].copy()
    sd = sd.set_index('trade_date').reindex(pd.DatetimeIndex(dates))
    if sd['close'].notna().sum() < 30:
        print(f'{code} {STOCK_NAME_MAP.get(code, code)}: 数据不足({sd["close"].notna().sum()}天)')
        continue
    rets = sd['close'].pct_change().dropna()
    portfolio_rets[code] = rets

print(f'有效持仓: {len(portfolio_rets)}/{n}')

# 市场基准：全池（剔除持仓）等权平均
all_close = data[data['trade_date'].isin(dates)].pivot_table(
    index='trade_date', columns='ts_code', values='close'
)
market_codes = [c for c in all_close.columns if c not in portfolio_codes]
market_rets = all_close[market_codes].pct_change().mean(axis=1).dropna()
market_rets = market_rets[market_rets.index.isin(dates)]
print(f'市场基准: {len(market_codes)}只等权, {len(market_rets)}个日收益率')

# 组合等权收益率
portfolio_df = pd.DataFrame(portfolio_rets)
daily_portfolio_rets = portfolio_df.mean(axis=1)
common_idx = daily_portfolio_rets.index.intersection(market_rets.index)
daily_portfolio_rets = daily_portfolio_rets[common_idx]
market_rets = market_rets[common_idx]
print(f'共同交易日: {len(common_idx)}')

# 回归求组合Beta
X = np.column_stack([np.ones(len(market_rets)), market_rets.values])
y = daily_portfolio_rets.values
beta_alpha = lstsq(X, y, rcond=None)[0]
alpha_daily = beta_alpha[0]
beta = beta_alpha[1]

print()
print('=' * 55)
print('  投资组合量化指标（等权 · 全池市场基准）')
print('=' * 55)
rf_daily = 0.02 / 252
mkt_excess = market_rets.mean() - rf_daily
print(f'  组合 β (Beta):              {beta:.4f}')
print(f'  组合 α (Alpha, 日度):       {alpha_daily*100:.4f}%')
print(f'  组合 α 年化:                {alpha_daily*252*100:.2f}%')
print(f'  组合日收益均值:             {daily_portfolio_rets.mean()*100:.4f}%')
print(f'  市场日收益均值:             {market_rets.mean()*100:.4f}%')
print(f'  组合日波动率:               {daily_portfolio_rets.std()*100:.2f}%')
print(f'  市场日波动率:               {market_rets.std()*100:.2f}%')
print(f'  夏普比率(日):               {daily_portfolio_rets.mean()/daily_portfolio_rets.std():.4f}')
print(f'  信息比率(年化):             {(alpha_daily/daily_portfolio_rets.std())*np.sqrt(252):.4f}')
print(f'  R² (与市场):                {np.corrcoef(daily_portfolio_rets, market_rets)[0,1]**2:.4f}')
print(f'  相关系数:                   {np.corrcoef(daily_portfolio_rets, market_rets)[0,1]:.4f}')
print(f'  CAPM预期日收益(组合):       {(rf_daily + beta * mkt_excess)*100:.4f}%')
print()

# 每只个股Beta
print('每只持仓的Beta:')
individual_betas = {}
for code_name, rets in portfolio_rets.items():
    common = rets.index.intersection(market_rets.index)
    if len(common) < 20:
        name = STOCK_NAME_MAP.get(code_name, code_name)
        print(f'  {code_name} {name}: 数据不足')
        continue
    r_s = rets[common].values
    r_m = market_rets[common].values
    X_i = np.column_stack([np.ones(len(r_m)), r_m])
    alpha_i, beta_i = lstsq(X_i, r_s, rcond=None)[0]
    individual_betas[code_name] = beta_i
    name = STOCK_NAME_MAP.get(code_name, code_name)
    capm_exp = (rf_daily + beta_i * mkt_excess) * 100
    print(f'  {code_name} {name}: β={beta_i:.4f}  α日={alpha_i*100:.4f}%  CAPM预期日={capm_exp:.4f}%')

print()

# 排序：最高Beta和最低Beta
sorted_by_beta = sorted(individual_betas.items(), key=lambda x: x[1])
print('🔴 最高Beta（进攻型）：')
for code, bi in sorted_by_beta[-3:][::-1]:
    name = STOCK_NAME_MAP.get(code, code)
    print(f'  {name}: β={bi:.3f}')

print('🟢 最低Beta（防御型）：')
for code, bi in sorted_by_beta[:3]:
    name = STOCK_NAME_MAP.get(code, code)
    print(f'  {name}: β={bi:.3f}')

print()
print('📈 正Alpha个股：')
for code, rets in portfolio_rets.items():
    common = rets.index.intersection(market_rets.index)
    if len(common) < 20:
        continue
    r_s = rets[common].values
    r_m = market_rets[common].values
    X_i = np.column_stack([np.ones(len(r_m)), r_m])
    alpha_i, beta_i = lstsq(X_i, r_s, rcond=None)[0]
    if alpha_i > 0:
        name = STOCK_NAME_MAP.get(code, code)
        print(f'  {name}: α日={alpha_i*100:.4f}%  β={beta_i:.3f}')
