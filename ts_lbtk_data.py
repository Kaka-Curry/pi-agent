"""罗博特科 深度分析数据拉取 (8/2)"""
import tushare as ts
import pandas as pd
import time

from tushare_secrets import get_tushare_token

TOKEN = get_tushare_token()
if not TOKEN:
    raise RuntimeError("未检测到 Tushare Token，请配置 TUSHARE_TOKEN 或 tushare_token.txt")
pro = ts.pro_api(TOKEN)

CODE = "300757.SZ"

# 1. 日线近120日
df = pro.daily(ts_code=CODE, start_date="20260401", end_date="20260731")
df = df.sort_values("trade_date").reset_index(drop=True)
df.to_csv("/tmp/lbtk_daily.csv", index=False)
print(f"日线: {len(df)} 条, {df['trade_date'].iloc[0]} ~ {df['trade_date'].iloc[-1]}")

# 2. 估值/市值 (daily_basic)
db = pro.daily_basic(ts_code=CODE, start_date="20260401", end_date="20260731",
                     fields="trade_date,close,pe_ttm,pb,total_mv,circ_mv,turnover_rate")
db = db.sort_values("trade_date").reset_index(drop=True)
db.to_csv("/tmp/lbtk_basic.csv", index=False)
latest = db.iloc[-1]
print(f"最新: PE_TTM={latest['pe_ttm']}, PB={latest['pb']}, 总市值={latest['total_mv']/1e4:.0f}亿, 流通市值={latest['circ_mv']/1e4:.0f}亿, 换手={latest['turnover_rate']:.1f}%")

# 3. 个股资金流近30日
mf = pro.moneyflow(ts_code=CODE, start_date="20260701", end_date="20260731")
mf["main_net"] = (mf["buy_lg_amount"] - mf["sell_lg_amount"]) + (mf["buy_elg_amount"] - mf["sell_elg_amount"])
mf = mf.sort_values("trade_date").reset_index(drop=True)
mf.to_csv("/tmp/lbtk_mf.csv", index=False)
print(f"7月主力净额合计: {mf['main_net'].sum()/1e4:+.2f}亿")

# 4. 财务指标 (最新两期)
try:
    fin = pro.fina_indicator(ts_code=CODE, start_date="20250101", end_date="20261231",
                             fields="end_date,eps,roe,netprofit_yoy,or_yoy,grossprofit_margin,debt_to_assets,ocfps")
    fin = fin.sort_values("end_date").tail(6)
    fin.to_csv("/tmp/lbtk_fin.csv", index=False)
    print(fin.to_string(index=False))
except Exception as e:
    print("财务指标失败:", e)

# 5. 利润表 (最新两期累计)
try:
    inc = pro.income(ts_code=CODE, start_date="20250101", end_date="20261231",
                     fields="end_date,revenue,n_income_attr_p,operate_profit")
    inc = inc.sort_values("end_date").tail(4)
    inc.to_csv("/tmp/lbtk_inc.csv", index=False)
    print(inc.to_string(index=False))
except Exception as e:
    print("利润表失败:", e)
