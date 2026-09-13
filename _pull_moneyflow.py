"""拉全A逐股主力净流入(moneyflow.net_mf_amount)做 §168 最终 rigor。per-stock 断点续拉。"""
import tushare as ts, pandas as pd, numpy as np, time, os, json, sys
TOKEN=os.environ.get("TUSHARE_TOKEN")
ts.set_token(TOKEN); pro=ts.pro_api()
OUT="/Users/kaka/stock 0518/adaptive_factor_search/data/raw_mf"
os.makedirs(OUT,exist_ok=True)
FAIL=OUT+"/_fails.json"
fails=json.load(open(FAIL)) if os.path.exists(FAIL) else {}
# 用面板 universe (>=2亿可交易) 对齐
PANEL="/Users/kaka/stock 0518/adaptive_factor_search/data/all_a/panel_long.parquet"
df=pd.read_parquet(PANEL)
med=df.groupby('ts_code')['amount'].median()
tradable=sorted(med[med>=2e5].index)
done=set(f[:-8] for f in os.listdir(OUT) if f.endswith("_mf.parquet"))
todo=[c for c in tradable if c not in done and c not in fails]
sd="20220101"; ed="20260814"
print(f"todo={len(todo)} done={len(done)} fails={len(fails)}")
t0=time.time(); ok=0
for i,code in enumerate(todo):
    try:
        mf=pro.moneyflow(ts_code=code, start_date=sd, end_date=ed,
                         fields="ts_code,trade_date,net_mf_amount")
        if mf is None or len(mf)==0:
            fails[code]="empty"; continue
        mf['trade_date']=pd.to_datetime(mf['trade_date'])
        mf=mf.sort_values('trade_date')
        mf.to_parquet(f"{OUT}/{code}_mf.parquet",index=False)
        ok+=1
    except Exception as e:
        msg=str(e)
        if "每分钟" in msg or "频率" in msg or "每分钟" in msg:
            print("RATE LIMIT, sleep 60",flush=True); time.sleep(60)
            try:
                mf=pro.moneyflow(ts_code=code, start_date=sd, end_date=ed, fields="ts_code,trade_date,net_mf_amount")
                if mf is not None and len(mf)>0:
                    mf['trade_date']=pd.to_datetime(mf['trade_date']); mf=mf.sort_values('trade_date')
                    mf.to_parquet(f"{OUT}/{code}_mf.parquet",index=False); ok+=1; continue
            except Exception as e2:
                fails[code]=f"retryfail:{e2}"
        else:
            fails[code]=str(e)[:80]
    if (i+1)%200==0:
        json.dump(fails,open(FAIL,"w")); print(f"{i+1}/{len(todo)} ok={ok} fails={len(fails)} {time.time()-t0:.0f}s",flush=True)
json.dump(fails,open(FAIL,"w"))
print(f"DONE ok={ok} fails={len(fails)} {time.time()-t0:.0f}s")
