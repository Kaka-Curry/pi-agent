"""§168 最终 rigor: 在 6 因子融合基础上补资金面 factor C (net_mf_amount),
重跑短周期融合回测, 验证"结构性0 alpha"是否改变。
因子(越大越看多): rev5/rev10/vol_ratio/sector_mom/breakout/lowvol + fund_net/fund_5d
输出 data/all_a/short_horizon_fusion_7f.json
"""
import os, glob, json, time, warnings
import numpy as np, pandas as pd
warnings.filterwarnings("ignore")
PANEL="data/all_a/panel_long.parquet"; MF_DIR="data/raw_mf"; OUT="data/all_a"
t0=time.time()
df=pd.read_parquet(PANEL); df["date"]=pd.to_datetime(df["date"],format="%Y%m%d")
n_stock=df["ts_code"].nunique(); n_day=df["date"].nunique()
print(f"panel rows={len(df):,} stocks={n_stock} days={n_day}",flush=True)
piv=lambda v: df.pivot(index="date",columns="ts_code",values=v).astype("float32")
close=piv("close"); amount=piv("amount"); ret1=piv("ret_1d")
pct=(ret1*100.0).astype("float32")
# 因子
vol_ratio=(amount/amount.rolling(20,min_periods=5).mean()).astype("float32")
rev5=close.pct_change(5).astype("float32"); rev10=close.pct_change(10).astype("float32")
breakout=(close/close.rolling(20,min_periods=5).max()).astype("float32")
lowvol=(-ret1.rolling(20,min_periods=5).std()).astype("float32")
rev20=close.pct_change(20).astype("float32")
ind_arr=df.drop_duplicates("ts_code").set_index("ts_code")["industry"].reindex(close.columns).fillna("未知").values
uniq_ind=pd.unique(ind_arr); sector_mom=close.copy().astype("float32")*0
for ind in uniq_ind:
    idx=np.where(ind_arr==ind)[0]
    if len(idx)>1:
        m=rev20.iloc[:,idx].mean(axis=1); sector_mom.iloc[:,idx]=m.values[:,None]
print("  base factors built",flush=True)

# ---- 资金面 factor C: 合并逐股 moneyflow ----
print("  loading moneyflow parquets...",flush=True)
files=glob.glob(f"{MF_DIR}/*_mf.parquet")
parts=[]
for fp in files:
    p=pd.read_parquet(fp)
    if p is None or len(p)==0: continue
    p=p[["ts_code","trade_date","net_mf_amount"]].copy(); p["trade_date"]=pd.to_datetime(p["trade_date"])
    parts.append(p)
mf_long=pd.concat(parts,ignore_index=True) if parts else pd.DataFrame()
if len(mf_long):
    mf_wide=mf_long.pivot_table(index="trade_date",columns="ts_code",values="net_mf_amount").astype("float32")
    # 对齐到 close 的日期/股票轴
    mf_wide=mf_wide.reindex(index=close.index, columns=close.columns)
    fund_net=(mf_wide/amount).astype("float32")          # 当日主力净流入/成交额
    fund_5d=(mf_wide.rolling(5,min_periods=3).sum()/amount.rolling(5,min_periods=3).sum()).astype("float32")
    print(f"  moneyflow merged: {mf_wide.shape} stocks={mf_wide.notna().any(axis=0).sum()}",flush=True)
else:
    fund_net=close*0; fund_5d=close*0; print("  NO moneyflow data",flush=True)

def xsec_pct(mat): return mat.rank(axis=1,pct=True).astype("float32")
F={
 "rev5":xsec_pct(rev5),"rev10":xsec_pct(rev10),"vol_ratio":xsec_pct(vol_ratio),
 "sector_mom":xsec_pct(sector_mom),"breakout":xsec_pct(breakout),"lowvol":xsec_pct(lowvol),
 "fund_net":xsec_pct(fund_net),"fund_5d":xsec_pct(fund_5d),
}
fusion=sum(F.values())/len(F); factor_count=len(F)
print(f"  total factors={factor_count}",flush=True)

# 闸门 + 成本
mkt_arr=df.drop_duplicates('ts_code').set_index('ts_code')['market'].reindex(close.columns).fillna('主板').values
thresh_arr=np.where(np.isin(mkt_arr,["创业板","科创板"]),19.5,9.5).astype("float32")
buyable=((pct.values<thresh_arr[None,:])&np.isfinite(pct.values))
med_amt=amount.median(axis=0)
cost_bp=med_amt.map(lambda v: 35.0 if v>=3e6 else 40.0 if v>=1e6 else 45.0 if v>=5e5 else 55.0 if v>=2e5 else np.nan).values.astype(float)
tradable=~np.isnan(cost_bp)
FW={n:(close.shift(-n)/close-1.0).astype("float32").values for n in (2,3,5)}
P=close.shape[0]

def backtest(score,fwd,gate,n,top_pct=0.10,min_n=30,seed=None):
    net=[]
    for t in range(20,P-n,n):
        sc=score[t]; fw=fwd[t]
        m=np.isfinite(sc)&np.isfinite(fw)&tradable
        if gate: m=m&buyable[t]
        cnt=int(m.sum())
        if cnt<min_n*3: continue
        sc_v=sc[m]; fw_v=fw[m]; cb=cost_bp[m]
        if seed is not None:
            rng=np.random.default_rng(seed+t); order=rng.permutation(cnt)
        else: order=np.argsort(-sc_v)
        k=max(min_n,int(cnt*top_pct)); top=order[:k]
        net.append(fw_v[top].mean()-fw_v.mean()-cb[top].mean()/1e4)
    net=np.array(net)
    if len(net)==0: return None
    ann=net.mean()*(252/n); sd=net.std()
    tstat=net.mean()/(sd/np.sqrt(len(net))) if sd>0 else 0.0
    return {"n_periods":len(net),"net_per_period":round(float(net.mean()),6),"ann_excess":round(float(ann),4),
            "t":round(float(tstat),3),"win_rate":round(float((net>0).mean()),4),"std":round(float(sd),6)}

results={}
for n in (2,3,5):
    results[f"fusion_h{n}"]=backtest(fusion.values,FW[n],True,n)
    results[f"fusion6_h{n}"]=backtest((sum(list(F.values())[:6])/6.0).values,FW[n],True,n)  # 复算6因子对照
    rs=[backtest(fusion.values,FW[n],True,n,seed=s) for s in (0,1,2)]
    results[f"random_h{n}"]={k:round(float(np.mean([r[k] for r in rs if r])),6) for k in ("net_per_period","ann_excess","t","win_rate")}
print("  done",flush=True)
out={"as_of":str(df['date'].max().date()).replace('-',''),"method":"non-overlap pure-long + moneyflow factor C",
     "universe_total":int(n_stock),"tradable_ge_2e":int(tradable.sum()),"n_dates":int(P),
     "factors":list(F.keys()),"factor_count":factor_count,
     "cost_bp_tiers":{"ge2e":55,"ge5e":45,"ge10e":40,"ge30e":35},
     "moneyflow_stocks":int(mf_wide.notna().any(axis=0).sum()) if len(mf_long) else 0,
     "results":results}
with open(f"{OUT}/short_horizon_fusion_7f.json","w") as f: json.dump(out,f,indent=2,ensure_ascii=False)
print(f"WROTE {OUT}/short_horizon_fusion_7f.json {time.time()-t0:.0f}s",flush=True)
for k in ["fusion_h2","fusion6_h2","random_h2","fusion_h3","fusion_h5","random_h5"]:
    r=results.get(k); print(f"  {k:12s}",r)
