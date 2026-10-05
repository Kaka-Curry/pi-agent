#!/usr/bin/env python3
"""调试income API字段"""
import tushare as ts
import re

with open('tushare_secrets.py') as f:
    content = f.read()
m = re.search(r'TUSHARE_TOKEN\s*=\s*["\'](.+?)["\']', content)
token = m.group(1)
ts.set_token(token)
pro = ts.pro_api()

# Check income API for 688012.SH
income = pro.income(ts_code='688012.SH', start_date='20220101', end_date='20260808')
if len(income) > 0:
    income = income.sort_values('end_date').reset_index(drop=True)
    annual = income[income['end_date'].str.endswith('1231')].tail(3)
    print(f'=== income API annual rows ({len(annual)}) ===')
    for _, r in annual.iterrows():
        print(f'end_date={r["end_date"]}')
        for col in ['total_revenue','revenue','n_income_attr_p','n_income','net_profit','oper_profit','total_cogs','oper_cost']:
            if col in r.index:
                val = r[col]
                if val is not None and str(val) != 'nan':
                    print(f'  {col} = {val} ({val/1e8:.2f}亿)')
        print()

# Check fina_indicator annual with correct fields
fina = pro.fina_indicator(ts_code='688012.SH', start_date='20220101', end_date='20260808')
if len(fina) > 0:
    fina = fina.sort_values('end_date').reset_index(drop=True)
    annual = fina[fina['end_date'].str.endswith('1231')].tail(3)
    print(f'=== fina_indicator annual ({len(annual)}) ===')
    for _, r in annual.iterrows():
        print(f'end_date={r["end_date"]}')
        print(f'  tr_yoy={r.get("tr_yoy","NA")} or_yoy={r.get("or_yoy","NA")} netprofit_yoy={r.get("netprofit_yoy","NA")}')
        print(f'  roe={r.get("roe","NA")} debt_to_assets={r.get("debt_to_assets","NA")} grossprofit_margin={r.get("grossprofit_margin","NA")}')
        print(f'  ocfps={r.get("ocfps","NA")} cfps={r.get("cfps","NA")}')
        print()

# Check cashflow
cf = pro.cashflow(ts_code='688012.SH', start_date='20220101', end_date='20260808')
if len(cf) > 0:
    cf = cf.sort_values('end_date').reset_index(drop=True)
    annual_cf = cf[cf['end_date'].str.endswith('1231')].tail(3)
    print(f'=== cashflow annual ({len(annual_cf)}) ===')
    for _, r in annual_cf.iterrows():
        print(f'end_date={r["end_date"]}')
        for col in ['n_cashflow_act','n_cashflow_inv_act','n_cash_flows_fnc_act','free_cashflow']:
            if col in r.index:
                val = r[col]
                if val is not None and str(val) != 'nan':
                    print(f'  {col} = {val} ({val/1e8:.2f}亿)')
        print()
