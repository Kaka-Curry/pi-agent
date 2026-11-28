"""A阶段 Stage2 (对齐 investment_master_playbook §167 前沿测试 + §168 短周期):
由真实系统 panel_long.parquet 建宽表 -> 融合因子(v0 等权 rank-average, 缺资金流C) ->
严格回测: 不重叠调仓 x 纯多头 x 同域等权基准 x 真实分层成本 x 双健全性 x 过拟合门(v1)。

因子(越大越看多, 与 blueprint 一致):
  B 量能   vol_ratio = amount / 20d均值
  D 板块beta sector_mom = 行业20d均收益
  E 价格结构 breakout = close/20d高 ; lowvol = -20d收益波动
  动量     rev5 / rev10
  (C 资金面 fund_net/fund_in 因面板无 net_mf_amount 暂缺, v0 不纳入)

可买性闸门 = pct_chg<9.5%(主板)/<19.5%(双创) -- 堵 §168 涨停假edge。
输出 data/all_a/short_horizon_fusion.json + 打印摘要。
"""
import os, glob, json, time, warnings
import numpy as np, pandas as pd
warnings.filterwarnings("ignore")

PANEL = "data/all_a/panel_long.parquet"
OUT = "data/all_a"; os.makedirs(OUT, exist_ok=True)
t0 = time.time()

# ---------- 1. 载入真实面板 ----------
df = pd.read_parquet(PANEL)
print(f"panel rows={len(df):,} cols={list(df.columns)}", flush=True)
df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
# 数据体检(§24.1)
n_stock = df["ts_code"].nunique(); n_day = df["date"].nunique()
print(f"  宇宙={n_stock} 交易日={n_day} 区间={df['date'].min().date()}->{df['date'].max().date()}", flush=True)
assert 5500 <= n_stock <= 5800, f"宇宙异常 {n_stock} (应5500~5800)"

# ---------- 2. 宽表 (date x stock), float32 ----------
piv = lambda val: df.pivot(index="date", columns="ts_code", values=val).astype("float32")
close  = piv("close")
amount = piv("amount")
ret1   = piv("ret_1d")            # 已有日收益
pct    = (ret1 * 100.0).astype("float32")   # pct_chg(百分点) 供可买性闸门
print(f"  wide close={close.shape}", flush=True)

# ---------- 3. 因子 (date x stock, 越大越看多) ----------
vol_ratio  = (amount / amount.rolling(20, min_periods=5).mean()).astype("float32")
rev5  = close.pct_change(5).astype("float32")
rev10 = close.pct_change(10).astype("float32")
breakout   = (close / close.rolling(20, min_periods=5).max()).astype("float32")
lowvol     = (-ret1.rolling(20, min_periods=5).std()).astype("float32")
rev20 = close.pct_change(20).astype("float32")
ind_arr = df.drop_duplicates("ts_code").set_index("ts_code")["industry"].reindex(close.columns).fillna("未知").values
mkt_arr = df.drop_duplicates("ts_code").set_index("ts_code")["market"].reindex(close.columns).fillna("主板").values
uniq_ind = pd.unique(ind_arr)
sector_mom = close.copy().astype("float32") * 0
for ind in uniq_ind:
    idx = np.where(ind_arr == ind)[0]
    if len(idx) > 1:
        m = rev20.iloc[:, idx].mean(axis=1)
        sector_mom.iloc[:, idx] = m.values[:, None]
print("  factors built", flush=True)

def xsec_pct(mat):
    return mat.rank(axis=1, pct=True).astype("float32")
F = {
    "rev5": xsec_pct(rev5), "rev10": xsec_pct(rev10),
    "vol_ratio": xsec_pct(vol_ratio),
    "sector_mom": xsec_pct(sector_mom),
    "breakout": xsec_pct(breakout), "lowvol": xsec_pct(lowvol),
}
fusion = sum(F.values()) / len(F)
factor_count = len(F)

# ---------- 4. 可买性闸门 + 流动性分层成本 ----------
thresh_arr = np.where(np.isin(mkt_arr, ["创业板","科创板"]), 19.5, 9.5).astype("float32")
buyable = ((pct.values < thresh_arr[None, :]) & np.isfinite(pct.values))
med_amt = amount.median(axis=0)
def tier_bp(v):
    if v >= 3e6: return 35.0
    if v >= 1e6: return 40.0
    if v >= 5e5: return 45.0
    if v >= 2e5: return 55.0
    return np.nan
cost_bp = med_amt.map(tier_bp).values.astype(float)
tradable = ~np.isnan(cost_bp)
print(f"  tradable(>=2亿)={int(tradable.sum())}  可买占比(全样本)={float(buyable.mean()):.3f}", flush=True)

# ---------- 5. 标签 (持有n日累计收益, 无前视) ----------
FW = {n: (close.shift(-n) / close - 1.0).astype("float32").values for n in (2, 3, 5)}

# ---------- 6. 回测 (纯 numpy) ----------
SCORE = {
    "fusion": (fusion.values, True),
    "pure_mom_gated": (xsec_pct(ret1).values, True),
    "pure_mom_nogate": (xsec_pct(ret1).values, False),
}
score_np = {k: v[0] for k, v in SCORE.items()}
gate_np  = {k: v[1] for k, v in SCORE.items()}
P = close.shape[0]

def backtest(score, fwd, gate, n, top_pct=0.10, min_n=30, seed=None):
    net = []
    for t in range(20, P - n, n):
        sc = score[t]; fw = fwd[t]
        m = np.isfinite(sc) & np.isfinite(fw) & tradable
        if gate:
            m = m & buyable[t]
        cnt = int(m.sum())
        if cnt < min_n * 3:
            continue
        sc_v = sc[m]; fw_v = fw[m]; cb = cost_bp[m]
        if seed is not None:
            rng = np.random.default_rng(seed + t); order = rng.permutation(cnt)
        else:
            order = np.argsort(-sc_v)
        k = max(min_n, int(cnt * top_pct))
        top = order[:k]
        port = fw_v[top].mean()
        bench = fw_v.mean()
        cost = cb[top].mean() / 1e4
        net.append(port - bench - cost)
    net = np.array(net)
    if len(net) == 0:
        return None
    ann = net.mean() * (252 / n)
    sd = net.std()
    tstat = net.mean() / (sd / np.sqrt(len(net))) if sd > 0 else 0.0
    return {"n_periods": len(net), "net_per_period": round(float(net.mean()), 6),
            "ann_excess": round(float(ann), 4), "t": round(float(tstat), 3),
            "win_rate": round(float((net > 0).mean()), 4), "std": round(float(sd), 6)}

results = {}
for n in (2, 3, 5):
    results[f"fusion_h{n}"] = backtest(score_np["fusion"], FW[n], True, n)
    results[f"pure_mom_gated_h{n}"] = backtest(score_np["pure_mom_gated"], FW[n], True, n)
    results[f"pure_mom_nogate_h{n}"] = backtest(score_np["pure_mom_nogate"], FW[n], False, n)
    rs = [backtest(score_np["fusion"], FW[n], True, n, seed=s) for s in (0, 1, 2)]
    allnone = all(r is None for r in rs)
    results[f"random_h{n}"] = {k: round(float(np.mean([r[k] for r in rs if r is not None])), 6) if not allnone else None
                               for k in ("net_per_period","ann_excess","t","win_rate")}

# 健全性②: 完整10分组超额加权和≈0
def decile_sum(score, fwd, n):
    s = []
    for t in range(20, P - n, n):
        sc = score[t]; fw = fwd[t]
        m = np.isfinite(sc) & np.isfinite(fw) & tradable
        if m.sum() < 300: continue
        sc = sc[m]; fw = fw[m]
        q = pd.qcut(pd.Series(sc), 10, labels=False, duplicates="drop").values
        if np.isnan(q).any(): continue
        grp = np.bincount(q, weights=fw, minlength=10)
        cnt = np.bincount(q, minlength=10)
        w = cnt / cnt.sum()
        s.append((grp * w).sum())
    return round(float(np.mean(s)), 6)
results["decile_weighted_sum_fusion"] = {str(n): decile_sum(score_np["fusion"], FW[n], n) for n in (2,3,5)}

out = {
    "as_of": str(df["date"].max().date()).replace("-", ""),
    "method": "non-overlap pure-long, domain-equalweight bench, real layered cost, dual sanity",
    "note": "因子C(资金面 net_mf)因 panel_long 无 moneyflow 暂缺; 其余6因子融合",
    "universe_total": int(n_stock), "tradable_ge_2e": int(tradable.sum()),
    "n_dates": int(P), "factors": list(F.keys()), "factor_count": factor_count,
    "cost_bp_tiers": {"ge2e":55,"ge5e":45,"ge10e":40,"ge30e":35},
    "results": results,
}
with open(f"{OUT}/short_horizon_fusion.json", "w") as f:
    json.dump(out, f, indent=2, ensure_ascii=False)
print(f"WROTE {OUT}/short_horizon_fusion.json  elapsed={time.time()-t0:.0f}s", flush=True)
print(json.dumps(results, indent=2, ensure_ascii=False))
