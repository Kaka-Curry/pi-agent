#!/usr/bin/env python3
"""调试tushare fina_indicator字段"""
import tushare as ts
import re

with open('tushare_secrets.py') as f:
    content = f.read()
m = re.search(r'TUSHARE_TOKEN\s*=\s*["\'](.+?)["\']', content)
token = m.group(1)
ts.set_token(token)
pro = ts.pro_api()

# Check fina_indicator for 688012.SH
fina = pro.fina_indicator(ts_code='688012.SH', start_date='20220101', end_date='20260808')
if len(fina) > 0:
    fina = fina.sort_values('end_date').reset_index(drop=True)
    annual = fina[fina['end_date'].str.endswith('1231')].tail(3)
    print('=== fina_indicator ALL columns ===')
    for i, col in enumerate(fina.columns):
        print(f'  {i}: {col}')
    print()
    print(f'=== Annual rows ({len(annual)}) ===')
    for _, r in annual.iterrows():
        print(f'end_date={r["end_date"]}')
        for col in fina.columns:
            val = r[col]
            if val is not None and str(val) != 'nan':
                print(f'  {col} = {val}')
        print('---')
        break  # just show first row
