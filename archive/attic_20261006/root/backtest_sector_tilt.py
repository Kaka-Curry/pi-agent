"""
KPI7: 板块 beta 倾斜净贡献验证（用真实面板 panel_long.parquet）
方法：每期按行业 trailing momentum 选 top-K 行业，等权持有其可买成分股，不重叠调仓，
纯多头，基准=同流动性域(>=2亿)等权，扣真实往返成本。净贡献=组合-基准-成本。
与 §168 单股融合(=随机)对照：这里测的是【行业层】是否有可部署 edge。
"""
import numpy as np, pandas as pd, json, time
t0=time.time()
PANEL="/Users/kaka/stock 0518/adaptive_factor_search/data/all_a/panel_long.parquet"
OUT="/Users/kaka/stock 0518/adaptive_factor_search/data/all_a/sector_tilt_kpi7.json"

print("load panel...")
df=pd.read_parquet(PANEL)
print("rows",len(df),"stocks",df['ts_code'].nunique(),"days",df['date'].nunique())

# 可交易宇宙：日成交额中位数>=2e5千元(=2亿)
med_amt=df.groupby('ts_code')['amount'].median()
tradable=med_amt[med_amt>=2e5].index
print("tradable(>=2亿):",len(tradable))
df=df[df['ts_code'].isin(tradable)].copy()

# pivot
dates=sorted(df['date'].unique()); stocks=list(df['ts_code'].unique())
N=len(stocks); T=len(dates)
si={s:i for i,s in enumerate(stocks)}; di={d:i for i,d in enumerate(dates)}
def w(col):
    v=np.full((T,N),np.nan,"float32")
    idx=df[['date','ts_code']].copy(); idx['i']=df['ts_code'].map(si).values; idx['d']=df['date'].map(di).values
    v[idx['d'].values, idx['i'].values]=df[col].values.astype("float32")
    return v
ret_w=w('ret_1d'); amt_w=w('amount'); close_w=w('close')
# industry & market per stock
def col_per_stock(c):
    return df.drop_duplicates('ts_code').set_index('ts_code')[c].reindex(stocks).values
raw_ind=col_per_stock('industry')
ind=np.array(['NA' if (x is None or (isinstance(x,float) and np.isnan(x))) else str(x) for x in raw_ind])
mkt=col_per_stock('market')
isp=col_per_stock('market')
buyable_thr=np.where(np.isin(isp,["创业板","科创板"]),0.195,0.095).astype("float32")
buyable=(ret_w<buyable_thr)&np.isfinite(ret_w)

# forward return matrix: fwd[t] = 持有 t..t+n-1 (买t收,卖t+n收)
logret=np.log1p(np.nan_to_num(ret_w,0.0)).astype("float32")
cs=np.zeros((T+1,N),"float32"); cs[1:]=np.cumsum(logret,0)
def fwd_mat(n):
    ws=cs[n:]-cs[:-n]              # (T-n, N), sum logret[t:t+n]
    return np.expm1(ws).astype("float32")   # 买t, 卖t+n

# industry daily equal-weight return: T x n_ind
inds=sorted(set(ind)); iim={x:k for k,x in enumerate(inds)}
ind_idx=np.array([iim[x] for x in ind])
n_ind=len(inds)
sec_daily=np.full((T,n_ind),np.nan,"float32")
for t in range(T):
    r=ret_w[t]; m=~np.isnan(r)
    if m.sum()==0: continue
    s=np.bincount(ind_idx[m],weights=r[m],minlength=n_ind)
    c=np.bincount(ind_idx[m],minlength=n_ind)
    sec_daily[t]=np.where(c>0,s/np.maximum(c,1),np.nan)

# universe equal-weight daily return (for regime filter & benchmark basis)
uni_daily=np.full(T,np.nan,"float32")
for t in range(T):
    r=ret_w[t]; m=~np.isnan(r)
    if m.sum()>0: uni_daily[t]=r[m].mean()
uni_cs=np.zeros(T+1,"float32"); uni_cs[1:]=np.cumsum(np.nan_to_num(uni_daily,0.0),0)
uni_trail20=uni_cs[20:]-uni_cs[:-20]   # [t-19..t]

def run(sig_w, hold, topK, cost_bp=45, regime=False):
    # sector momentum = rolling sum sig_w of sec_daily (equal weight per stock within industry)
    sm=np.full((T,n_ind),np.nan,"float32")
    cs2=np.zeros((T+1,n_ind),"float32"); cs2[1:]=np.cumsum(np.nan_to_num(sec_daily,0.0),0)
    ws2=cs2[sig_w:]-cs2[:-sig_w]
    sm[sig_w-1:]=ws2   # sm[t] 用 [t-sig_w+1..t]
    fwd=fwd_mat(hold)
    starts=list(range(sig_w, T-hold, hold))
    port=[]; bench=[]; nsel=[]
    for t in starts:
        sm_t=sm[t]
        if np.isnan(sm_t).all(): continue
        univ=buyable[t] & np.isfinite(fwd[t])
        if univ.sum()<50: continue
        if regime and t>=19 and uni_trail20[t-19]<0:   # L1 下行regime：持中性(全宇宙等权)
            sel=univ
        else:
            order=np.argsort(-sm_t)
            top_ind=set(order[:topK].tolist())
            mask=np.array([i in top_ind for i in ind_idx])
            sel=mask & univ
        if sel.sum()<5: continue
        port.append(fwd[t][sel].mean())
        bench.append(fwd[t][univ].mean())
        nsel.append(int(sel.sum()))
    port=np.array(port); bench=np.array(bench); cost=cost_bp/1e4
    net=port-bench-cost
    n=len(net); ann=net.mean()*(252/hold)*100
    tval=net.mean()/(net.std(ddof=1)/np.sqrt(n)) if n>1 else 0
    win=(net>0).mean()
    return dict(sig_w=sig_w,hold=hold,topK=topK,regime=regime,ann_excess=round(float(ann),4),
                t=round(float(tval),2),win_rate=round(float(win),3),
                n_periods=n,avg_selected=round(float(np.mean(nsel)),1))

results={"as_of":str(df['date'].max()),"universe_tradable":int(N),"method":"sector_tilt_longonly_vs_eqw_bench",
         "configs":[]}
for sw in (20,60):
    for h in (5,10):
        for k in (3,5):
            r=run(sw,h,k,regime=False)
            results["configs"].append(r)
            print(f"[mom]  sig{sw} hold{h} top{k}: ann={r['ann_excess']:+.3f}% t={r['t']:+.2f} win={r['win_rate']:.3f} n={r['n_periods']} sel~{r['avg_selected']}")
for sw in (20,60):
    for h in (5,10):
        for k in (3,5):
            r=run(sw,h,k,regime=True)
            results["configs"].append(r)
            print(f"[regime] sig{sw} hold{h} top{k}: ann={r['ann_excess']:+.3f}% t={r['t']:+.2f} win={r['win_rate']:.3f} n={r['n_periods']} sel~{r['avg_selected']}")

# 健全性：随机选行业
rng=np.random.default_rng(7)
rand_runs=[]
fwd=fwd_mat(5); starts=list(range(60,T-5,5))
bench_series=[fwd[t][buyable[t]&np.isfinite(fwd[t])].mean() for t in starts if (buyable[t]&np.isfinite(fwd[t])).sum()>50]
bench_series=np.array(bench_series)
for trial in range(3):
    ps=[]
    for j,t in enumerate(starts):
        if np.isnan(sec_daily[t]).all(): continue
        pick=rng.choice(n_ind, size=3, replace=False)
        mask=np.array([i in set(pick.tolist()) for i in ind_idx])
        sel=mask&buyable[t]&np.isfinite(fwd[t])
        if sel.sum()<5: continue
        if j<len(bench_series): ps.append(fwd[t][sel].mean())
    ps=np.array(ps[:len(bench_series)])
    net=ps[:len(bench_series)]-bench_series[:len(ps)]-0.0045
    rand_runs.append(dict(ann=round(float(net.mean()*50*100),4),t=round(float(net.mean()/(net.std(ddof=1)/np.sqrt(len(net)))),2)))
results["random_sector"]=rand_runs
print("random_sector:",rand_runs)
json.dump(results,open(OUT,"w"),ensure_ascii=False,indent=2)
print("saved",OUT,"elapsed",round(time.time()-t0,1),"s")
