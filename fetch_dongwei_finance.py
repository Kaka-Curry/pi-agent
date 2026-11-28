#!/usr/bin/env python3
"""获取东威科技(688700.SH)完整财务数据"""
import tushare as ts
import pandas as pd
import numpy as np
import re

with open('tushare_secrets.py') as f:
    content = f.read()
m = re.search(r"TUSHARE_TOKEN\s*=\s*['\"](.+?)['\"]", content)
token = m.group(1)
ts.set_token(token)
pro = ts.pro_api()

code = '688700.SH'

# 1. 基本信息
info = pro.stock_basic(ts_code=code)
if len(info) > 0:
    r = info.iloc[0]
    print(f"=== {code} {r['name']} ===")
    print(f"行业: {r.get('industry','?')} | 上市日期: {r.get('list_date','?')} | 市场: {r.get('market','?')}")

# 2. 财务指标
fina = pro.fina_indicator(ts_code=code, start_date='20220101', end_date='20260808')
if fina is not None and len(fina) > 0:
    fina = fina.sort_values('end_date').reset_index(drop=True)
    annual = fina[fina['end_date'].str.endswith('1231')].tail(4)
    print(f"\n=== 财务指标 (年报) ===")
    header = f"{'end_date':>10} | {'营收YoY%':>8} | {'净利YoY%':>8} | {'ROE%':>6} | {'毛利率%':>7} | {'净利率%':>6} | {'负债率%':>6} | {'现金流TTM':>10}"
    print(header)
    for _, r in annual.iterrows():
        tr_yoy = r.get('tr_yoy', 0) or 0
        np_yoy = r.get('netprofit_yoy', 0) or 0
        roe = r.get('roe', 0) or 0
        gm = r.get('grossprofit_margin', 0) or 0
        nm = r.get('netprofit_margin', 0) or 0
        debt = r.get('debt_to_assets', 0) or 0
        ocf = r.get('cfr_operating_ttm', 0) or 0
        print(f"{r['end_date']:>10} | {tr_yoy:>8.1f} | {np_yoy:>8.1f} | {roe:>6.1f} | {gm:>7.1f} | {nm:>6.1f} | {debt:>6.1f} | {ocf:>10.0f}")

# 3. 利润表
income = pro.income(ts_code=code, start_date='20220101', end_date='20260808')
if income is not None and len(income) > 0:
    income = income.sort_values('end_date').reset_index(drop=True)
    annual_inc = income[income['end_date'].str.endswith('1231')].tail(4)
    print(f"\n=== 利润表 (年报, 单位:亿) ===")
    print(f"{'end_date':>10} | {'营收':>8} | {'归母净利':>8} | {'扣非净利':>8}")
    for _, r in annual_inc.iterrows():
        rev = r.get('total_revenue', 0) or 0
        np_val = r.get('n_income_attr_p', 0) or 0
        np_deduct = r.get('n_income_attr_p_deduct', 0) or 0
        print(f"{r['end_date']:>10} | {rev/1e8:>8.2f} | {np_val/1e8:>8.2f} | {np_deduct/1e8:>8.2f}")

# 4. 最近报告期趋势
if fina is not None and len(fina) > 0:
    quarterly = fina.tail(8).iloc[::-1]
    print(f"\n=== 最近报告期趋势 (含季报/半年报) ===")
    print(f"{'end_date':>10} | {'营收YoY%':>8} | {'净利YoY%':>8} | {'ROE%':>6} | {'毛利率%':>7}")
    for _, r in quarterly.iterrows():
        tr_yoy = r.get('tr_yoy', 0) or 0
        np_yoy = r.get('netprofit_yoy', 0) or 0
        roe = r.get('roe', 0) or 0
        gm = r.get('grossprofit_margin', 0) or 0
        print(f"{r['end_date']:>10} | {tr_yoy:>8.1f} | {np_yoy:>8.1f} | {roe:>6.1f} | {gm:>7.1f}")

# 5. 现金流
cf = pro.cashflow(ts_code=code, start_date='20220101', end_date='20260808')
if cf is not None and len(cf) > 0:
    cf = cf.sort_values('end_date').reset_index(drop=True)
    annual_cf = cf[cf['end_date'].str.endswith('1231')].tail(4)
    print(f"\n=== 经营现金流 (年报, 单位:亿) ===")
    for _, r in annual_cf.iterrows():
        ocf = r.get('n_cashflow_act', 0) or 0
        print(f"{r['end_date']:>10} | 经营现金流: {ocf/1e8:.2f}亿")

# 6. 资产负债表关键指标
bs = pro.balancesheet(ts_code=code, start_date='20220101', end_date='20260808')
if bs is not None and len(bs) > 0:
    bs = bs.sort_values('end_date').reset_index(drop=True)
    annual_bs = bs[bs['end_date'].str.endswith('1231')].tail(4)
    print(f"\n=== 资产负债表 (年报, 单位:亿) ===")
    print(f"{'end_date':>10} | {'总资产':>8} | {'总负债':>8} | {'归母权益':>8} | {'商誉':>8}")
    for _, r in annual_bs.iterrows():
        ta = r.get('total_assets', 0) or 0
        tl = r.get('total_liab', 0) or 0
        eq = r.get('total_hldr_eqy_exc_min', 0) or 0
        gw = r.get('goodwill', 0) or 0
        print(f"{r['end_date']:>10} | {ta/1e8:>8.2f} | {tl/1e8:>8.2f} | {eq/1e8:>8.2f} | {gw/1e8:>8.2f}")

# 7. 最新行情
df = pro.daily(ts_code=code, start_date='20260101', end_date='20260808')
if len(df) > 0:
    df = df.sort_values('trade_date').reset_index(drop=True)
    close = df['close'].values
    latest = df.iloc[-1]
    print(f"\n=== 最新行情 ===")
    print(f"日期: {latest['trade_date']} | 收盘: {latest['close']} | 涨跌: {latest['pct_chg']:.1f}%")
    if len(close) >= 61:
        ret_5d = (close[-1]/close[-6]-1)*100
        ret_20d = (close[-1]/close[-21]-1)*100
        ret_60d = (close[-1]/close[-61]-1)*100
        s = pd.Series(close)
        ma60 = s.rolling(60).mean().iloc[-1]
        bias_ma60 = (close[-1]/ma60 - 1) * 100
        print(f"5日: {ret_5d:+.1f}% | 20日: {ret_20d:+.1f}% | 60日: {ret_60d:+.1f}%")
        print(f"MA60: {ma60:.2f} | 偏离年线: {bias_ma60:+.1f}%")

# 8. 持仓信息
print(f"\n=== 持仓 ===")
print(f"688700 东威科技 | 科创板 | 持仓459股")
print(f"科创板规则: 最低200股, 超过以1股递增, 卖出后余额<200须全卖")
print(f"当前459股: 可卖出259股(保留200股) 或 全清459股")
