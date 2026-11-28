# -*- coding: utf-8 -*-
"""
Chokepoint Theory 全A模型（Serenity @aleabitoreddit 五步法落地）
=============================================================
S1 锁大叙事钱流 -> 个股净流强度 + 北向/融资市场级
S2 找卡点硬度   -> Serenity 159只打分(S2/S4/SerS) + 数据代理
S3 低关注度     -> 换手同业低位(不拥挤) + Serenity S3
S4 咽喉临界     -> Serenity S4 + 数据代理
S5 验错误定价   -> PE/PB 行业/历史分位低位(被低估)
+ 低位买点      -> 52w回撤/长均距(低位) 且非崩盘
标签: fwd60/fwd120 前瞻收益（长期持有博取最大收益）
审计: audit-only，不写回 score_v3 / 不进主链。
单位: amount=千元, circ_mv/total_mv=万元, moneyflow.net_mf_amount=万元
"""
from __future__ import annotations
import json, os, time
import numpy as np
import pandas as pd
import lightgbm as lgb
from pathlib import Path

ROOT = Path(".").resolve()
PANEL = ROOT / "data/all_a/panel_long.parquet"
MF = ROOT / "data/all_a/moneyflow.parquet"
SER = ROOT / "output/serenity_v13.json"
HSGT = ROOT / "data/moneyflow_hsgt_daily.csv"
MARGIN = ROOT / "data/margin_daily.csv"
BASIC = ROOT / "data/stock_basic_L.csv"
OUT = ROOT / "output"
t0 = time.time()

def log(*a):
    print(f"[{time.time()-t0:6.1f}s]", *a, flush=True)

# ---------- 1. 载入面板 ----------
log("载入面板...")
df = pd.read_parquet(PANEL)
df["date"] = pd.to_datetime(df["date"].astype(str), format="%Y%m%d")
df = df.sort_values(["ts_code", "date"]).reset_index(drop=True)
df = df[df["market"].isin(["主板", "创业板", "科创板"])].copy()
# ST / 退市 过滤
try:
    sb = pd.read_csv(BASIC)
    namecol = "name" if "name" in sb.columns else sb.columns[1]
    sb["_bad"] = sb[namecol].astype(str).str.contains("ST|退|\\*", regex=True, na=False)
    bad = set(sb.loc[sb["_bad"], sb.columns[0]].astype(str))
    n0 = len(df)
    df = df[~df["ts_code"].astype(str).isin(bad)]
    log(f"剔除 ST/退市 {n0-len(df)} 行 -> {len(df)} 行")
except Exception as e:
    log("ST过滤跳过:", e)

# ---------- 2. pivot 高效特征 ----------
def pivot(col):
    return df.pivot(index="date", columns="ts_code", values=col).sort_index()

log("构建价格 pivot...")
close = pivot("close"); amount = pivot("amount"); turn = pivot("turnover_rate")
circ = pivot("circ_mv"); pe = pivot("pe"); pb = pivot("pb")

ret = close.pct_change()
rmax252 = close.rolling(252).max(); ma250 = close.rolling(250).mean()
ma60 = close.rolling(60).mean(); ma20 = close.rolling(20).mean()
vol60 = ret.rolling(60).std()
drawdown252 = close / rmax252 - 1.0
ma250_dist = close / ma250 - 1.0
pullback_20_60 = ma20 / ma60 - 1.0
ret20 = close.pct_change(20); ret60 = close.pct_change(60); ret120 = close.pct_change(120)
fwd60 = close.shift(-60) / close - 1.0
fwd120 = close.shift(-120) / close - 1.0

def melt(x, name):
    s = x.stack(dropna=False); s.index = s.index.set_names(["date", "ts_code"])
    return s.rename(name).reset_index()

def melt_s(x, name):
    """返回以 [date, ts_code] 为 MultiIndex 的 Series，供 axis=1 拼接（无重复列）。"""
    s = x.stack(dropna=False); s.index = s.index.set_names(["date", "ts_code"])
    return s.rename(name)

feat = pd.concat([
    melt_s(drawdown252, "drawdown252"), melt_s(ma250_dist, "ma250_dist"),
    melt_s(pullback_20_60, "pullback_20_60"), melt_s(ret20, "ret20"),
    melt_s(ret60, "ret60"), melt_s(ret120, "ret120"), melt_s(vol60, "vol60"),
    melt_s(fwd60, "fwd60"), melt_s(fwd120, "fwd120"),
], axis=1).reset_index()

log("计算错误定价分位...")
tmp = df[["date", "ts_code", "industry", "pe", "pb"]].copy()
tmp["pe_pct_ind"] = tmp.groupby(["date", "industry"])["pe"].rank(pct=True, method="first")
tmp["pb_pct_ind"] = tmp.groupby(["date", "industry"])["pb"].rank(pct=True, method="first")
pe_hist = pe.rolling(252).rank(pct=True); pb_hist = pb.rolling(252).rank(pct=True)
feat = feat.merge(tmp[["date","ts_code","pe_pct_ind","pb_pct_ind"]], on=["date","ts_code"], how="left") \
           .merge(melt(pe_hist,"pe_pct_hist"), on=["date","ts_code"], how="left") \
           .merge(melt(pb_hist,"pb_pct_hist"), on=["date","ts_code"], how="left")

log("计算资金流强度...")
mf = pd.read_parquet(MF); mf["trade_date"] = pd.to_datetime(mf["trade_date"].astype(str), format="%Y%m%d")
mf = mf[["trade_date","ts_code","net_mf_amount"]].copy()
mfp = mf.pivot(index="trade_date", columns="ts_code", values="net_mf_amount").sort_index().reindex(close.index)
mf20 = mfp.rolling(20).sum()
intensity = (mf20 / circ).replace([np.inf,-np.inf], np.nan)   # 万元/万元 无量纲
feat = feat.merge(melt(intensity,"flow_intensity"), on=["date","ts_code"], how="left")
# 资金流仅 2025-11 起；先按日填中位数(横截面中性)，残余整日无资金流再用全局中位数兜底，避免丢弃 2023+ 样本
_glob_med = feat["flow_intensity"].median()
feat["flow_intensity"] = feat.groupby("date")["flow_intensity"].transform(lambda s: s.fillna(s.median())).fillna(_glob_med)
turn_pct = turn.rank(pct=True, axis=1, method="first")        # 横截面分位，低=不拥挤
feat = feat.merge(melt(turn_pct,"turn_pct_cs"), on=["date","ts_code"], how="left")

log("载入 Serenity 卡点打分...")
with open(SER) as f:
    ser = json.load(f)
smap = {s["code"]: {"S2":s.get("S2"),"S4":s.get("S4"),"SerS":s.get("SerS"),"role":s.get("role")} for s in ser["stocks"]}
feat["is_chokepoint"] = feat["ts_code"].isin(smap.keys()).astype(int)
feat["cp_S2"] = feat["ts_code"].map(lambda c: smap.get(c,{}).get("S2",np.nan))
feat["cp_S4"] = feat["ts_code"].map(lambda c: smap.get(c,{}).get("S4",np.nan))
feat["cp_SerS"] = feat["ts_code"].map(lambda c: smap.get(c,{}).get("SerS",np.nan))
feat["cp_role"] = feat["ts_code"].map(lambda c: smap.get(c,{}).get("role",np.nan))

# ---------- 3. 合并 / 过滤 ----------
log("合并主表...")
base = df[["date","ts_code","close","amount","turnover_rate","circ_mv","industry"]]
F_all = base.merge(feat, on=["date","ts_code"], how="left")
# 流动性过滤: circ_mv(万元)>5e4=50亿, amount(千元)>3e4=3千万, vol60>0
F_all = F_all[(F_all["circ_mv"] > 5e4) & (F_all["amount"] > 3e4) & (F_all["vol60"] > 0)]
need = ["drawdown252","ma250_dist","ret20","ret60","ret120","vol60","pe_pct_ind","pb_pct_ind",
        "pe_pct_hist","pb_pct_hist","flow_intensity","turn_pct_cs"]
F_all = F_all.dropna(subset=need).reset_index(drop=True)
# 训练集需标签: 以 fwd60(60日前瞻)为主标签，窗口延伸至 2026-06；fwd120 仅作辅助列不门控
F = F_all.dropna(subset=["fwd60"]).reset_index(drop=True)
log("全特征样本:", len(F_all), "| 训练(有标签):", len(F),
    "| 股票:", F["ts_code"].nunique(), "| 日期:", F["date"].min().date(), "~", F["date"].max().date())
F = F.sort_values("date").reset_index(drop=True)

# ---------- 4. walk-forward ----------
FEATS = ["drawdown252","ma250_dist","pullback_20_60","ret20","ret60","ret120","vol60",
         "pe_pct_ind","pb_pct_ind","pe_pct_hist","pb_pct_hist","flow_intensity","turn_pct_cs",
         "cp_S2","cp_S4","cp_SerS","is_chokepoint"]

def sic(a,b):
    return np.corrcoef(pd.Series(a).rank(), pd.Series(b).rank())[0,1]

log("划分 walk-forward 折...")
dates = pd.DatetimeIndex(np.sort(F["date"].unique()))
# 每季(1/4/7/10月)只取该月首个交易日作切分点，避免把每月每个交易日都当折
_qdf = pd.DataFrame({"d": dates}); _qdf["ym"] = _qdf["d"].dt.to_period("M")
cuts = _qdf.groupby("ym")["d"].min().tolist()
cuts = [d for d in cuts if d >= pd.Timestamp("2023-01-01")]
log("折切点:", [str(c.date()) for c in cuts])
all_oos, imp_acc = [], []
for i, cut in enumerate(cuts[:-1]):
    nxt = cuts[i+1]
    tr = F[F["date"] < cut]; te = F[(F["date"] >= cut) & (F["date"] < nxt)]
    if len(tr) < 50000 or len(te) < 1000: continue
    if len(tr) > 1_500_000: tr = tr.sample(1_500_000, random_state=42)
    m = lgb.LGBMRegressor(n_estimators=300, learning_rate=0.05, num_leaves=63,
                          subsample=0.8, colsample_bytree=0.8, n_jobs=-1, random_state=42, min_child_samples=100)
    m.fit(tr[FEATS].values, tr["fwd60"].values,
          eval_set=[(tr[FEATS].values, tr["fwd60"].values)], eval_metric="l2",
          callbacks=[lgb.early_stopping(30, verbose=False), lgb.log_evaluation(0)])
    pred = m.predict(te[FEATS].values, num_iteration=m.best_iteration_)
    ic = sic(pred, te["fwd60"].values)
    te2 = te.copy(); te2["pred"] = pred
    dic = te2.groupby("date").apply(lambda g: sic(g["pred"], g["fwd60"]) if len(g) > 30 else np.nan)
    all_oos.append({"cut":str(cut.date()),"n_te":len(te),"IC":ic,"IC_pos_days":float(np.nanmean(dic>0)),
                    "mean_day_IC":float(np.nanmean(dic))})
    imp_acc.append(pd.Series(m.booster_.feature_importance(importance_type="gain"), index=FEATS))
    log(f"折 {cut.date()} OOS IC={ic:+.4f} 正IC日={np.nanmean(dic>0):.2%}")
agg_ic = np.mean([r["IC"] for r in all_oos]); agg_pos = np.mean([r["IC_pos_days"] for r in all_oos])
log(f"=== 平均 OOS IC = {agg_ic:+.4f} | 正IC日 = {agg_pos:.2%} ===")

# ---------- 5. 透明复合分 ----------
def z(s): return (s - s.mean())/(s.std()+1e-9)
Fa = F_all.copy()
Fa["s_cp"] = z(Fa["cp_SerS"].fillna(Fa["cp_SerS"].mean()))
Fa["s_misp"] = z(-(Fa["pe_pct_ind"].fillna(0.5)+Fa["pb_pct_ind"].fillna(0.5))/2)
Fa["s_low"] = z(-Fa["drawdown252"].fillna(0)-Fa["ma250_dist"].fillna(0))
Fa["s_flow"] = z(Fa["flow_intensity"].fillna(0))
Fa["s_uncrowd"] = z(-Fa["turn_pct_cs"].fillna(0.5))
Fa["s_mom"] = z(Fa["ret60"].fillna(0))*0.3
W = {"s_cp":0.30,"s_misp":0.25,"s_low":0.20,"s_flow":0.15,"s_uncrowd":0.05,"s_mom":0.05}
Fa["composite"] = sum(Fa[k]*w for k,w in W.items())
F_all["composite"] = Fa["composite"]   # 同步回 F_all，供当前截面/卡点核心使用
# 复合分 IC 与十分位仅在 fwd60 有标签的样本上计算（尾部无未来收益的日期排除，避免 NaN）
_m = Fa["fwd60"].notna()
comp_ic = sic(Fa.loc[_m,"composite"], Fa.loc[_m,"fwd60"])
log(f"透明复合分 IC = {comp_ic:+.4f}")
Fa_dec = Fa[_m].copy()
Fa_dec["dec"] = pd.qcut(Fa_dec["composite"].rank(method="first"),10,labels=False)
dec_tbl = Fa_dec.groupby("dec")["fwd60"].agg(["mean","count"])

# ---------- 6. 最终模型 + 当前截面打分(最新日) ----------
log("训练最终模型并打最新日截面...")
mfin = lgb.LGBMRegressor(n_estimators=400, learning_rate=0.05, num_leaves=63,
                         subsample=0.8, colsample_bytree=0.8, n_jobs=-1, random_state=42, min_child_samples=100)
mfin.fit(F[FEATS].values, F["fwd60"].values,
         eval_set=[(F[FEATS].values, F["fwd60"].values)], eval_metric="l2",
         callbacks=[lgb.early_stopping(30, verbose=False), lgb.log_evaluation(0)])
latest = F_all["date"].max()
cur = F_all[F_all["date"] == latest].copy()
cur["model_score"] = mfin.predict(cur[FEATS].values, num_iteration=mfin.best_iteration_)
cur = cur.sort_values("model_score", ascending=False)
top = cur.head(60)[["ts_code","industry","cp_SerS","is_chokepoint","drawdown252","ma250_dist",
                   "pe_pct_ind","pb_pct_ind","flow_intensity","turn_pct_cs","ret60","model_score","composite"]]
# 卡点核心 159 当前低位买点
core = F_all[(F_all["date"] == latest) & (F_all["is_chokepoint"] == 1)].copy()
core["buy_low_signal"] = ((core["drawdown252"] < -0.25) & (core["ma250_dist"] < 0) &
                          (core["pe_pct_hist"] < 0.5)).astype(int)
core["model_score"] = mfin.predict(core[FEATS].values, num_iteration=mfin.best_iteration_)
core_rank = core.sort_values("cp_SerS", ascending=False)[
    ["ts_code","cp_SerS","cp_role","drawdown252","ma250_dist","pe_pct_hist","pb_pct_hist",
     "flow_intensity","buy_low_signal","composite","model_score"]]

# ---------- 7. 落盘 ----------
out_json = {
    "as_of": str(latest.date()), "n_universe": int(F_all["ts_code"].nunique()),
    "n_chokepoint_core": int(core["ts_code"].nunique()),
    "walk_forward_folds": all_oos, "agg_OOS_IC": float(agg_ic), "agg_IC_pos_day_share": float(agg_pos),
    "composite_IC": float(comp_ic),
    "feature_importance_avg": {k: float(v) for k,v in pd.DataFrame(imp_acc).mean().sort_values(ascending=False).items()},
    "decile_table": dec_tbl.reset_index().to_dict(orient="records"),
    "top60": top.to_dict(orient="records"),
    "chokepoint_core_lowbuy": core_rank.to_dict(orient="records"),
}
json.dump(out_json, open(OUT/"dsh_chokepoint_model.json","w"), ensure_ascii=False, indent=2, default=str)
top.to_csv(OUT/"dsh_chokepoint_top60.csv", index=False, encoding="utf-8-sig")
core_rank.to_csv(OUT/"dsh_chokepoint_core_lowbuy.csv", index=False, encoding="utf-8-sig")

L = []
L.append("# Chokepoint Theory 全A模型报告（Serenity 五步法）\n")
L.append(f"- as_of(打分截面): **{latest.date()}** ｜ 样本池: {F_all['ts_code'].nunique()} 只 ｜ 卡点核心: {core['ts_code'].nunique()} 只")
L.append(f"- 训练区间(有标签): {F['date'].min().date()} ~ {F['date'].max().date()} ｜ 标签: fwd60 前瞻收益\n")
L.append("## 一、walk-forward 外样本 IC（LGBM, 60d前瞻）")
L.append("| 折 | 样本 | IC | 正IC日占比 | 日均IC |")
for r in all_oos:
    L.append(f"| {r['cut']} | {r['n_te']} | {r['IC']:+.4f} | {r['IC_pos_days']:.1%} | {r['mean_day_IC']:+.4f} |")
L.append(f"| **平均** | | **{agg_ic:+.4f}** | **{agg_pos:.1%}** | |\n")
L.append("## 二、透明复合分 IC")
L.append(f"- 复合分(卡点30%+错误定价25%+低位20%+钱流15%+低拥挤5%+动量5%) IC = **{comp_ic:+.4f}**")
L.append("\n## 三、复合分十分位（fwd60 平均收益，应单调）")
L.append("| 十分位 | 平均fwd60 | 样本 |")
for _,r in dec_tbl.reset_index().iterrows():
    L.append(f"| {int(r['dec'])} | {r['mean']*100:+.2f}% | {int(r['count'])} |")
L.append("\n## 四、特征重要性（增益均值，跨折）")
for k,v in pd.DataFrame(imp_acc).mean().sort_values(ascending=False).items():
    L.append(f"- {k}: {v:.1f}")
L.append(f"\n## 五、卡点核心 159 只 -> 当前低位买点信号 (as_of {latest.date()})")
L.append(f"- 满足[52w回撤<-25% & 低于年线 & PE历史分位<0.5]的买低信号 **{int(core['buy_low_signal'].sum())}/{len(core)}** 只\n")
L.append("| 代码 | 卡点SerS | 角色 | 回撤 | 距年线 | PE历史分位 | 净流入强度 | 买低信号 | 模型分 |")
for _,r in core_rank.head(15).iterrows():
    L.append(f"| {r['ts_code']} | {r['cp_SerS'] if pd.notna(r['cp_SerS']) else '-'} | {r['cp_role'] if pd.notna(r.get('cp_role')) else '-'} | "
             f"{r['drawdown252']*100:+.1f}% | {r['ma250_dist']*100:+.1f}% | {r['pe_pct_hist']*100:.0f}% | "
             f"{r['flow_intensity']:.2e} | {int(r['buy_low_signal'])} | {r['model_score']:+.3f} |")
L.append("## 六、全A 模型分 Top15（候选观察池，当前截面）")
L.append("| 代码 | 行业 | 卡点SerS | 回撤 | 距年线 | PE分位 | 净流入强度 | 模型分 |")
for _,r in top.head(15).iterrows():
    L.append(f"| {r['ts_code']} | {r['industry']} | {r['cp_SerS'] if pd.notna(r['cp_SerS']) else '-'} | "
             f"{r['drawdown252']*100:+.1f}% | {r['ma250_dist']*100:+.1f}% | {r['pe_pct_ind']*100:.0f}% | "
             f"{r['flow_intensity']:.2e} | {r['model_score']:+.3f} |")
L.append("\n> 审计: audit-only，不写回 score_v3。卡点硬度(S2/S4/SerS)为 Serenity 框架定性打分(159只)，"
         "非纯数据可得；其余为全A可量化维度。标签为收盘收益，未计成本/分红/涨跌停不可成交。不构成投资建议。")
open(OUT/"dsh_chokepoint_model.md","w").write("\n".join(L))
log("完成 -> output/dsh_chokepoint_model.md / .json / .csv")
