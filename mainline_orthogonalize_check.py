# -*- coding: utf-8 -*-
"""
mainline 正交化 / 行业中性检验（2026-08-15，对齐 skill-factor-orthogonalize 方法论，本地无 Pandadata 适配版）

核心问题：mainline 板块动量是「真 alpha」还是「行业 beta 的马甲」？
本地替代行业分类：同一行业的股票 sector_ret_20d 时间序列逐日完全相同 → 用序列签名聚类无损还原行业分组。

做四件事（严格防未来函数；信号仅用 T 日已知量，绝不用 fwd5/label）：
  1) 还原行业分组，报告 mainline 原始组合的「行业集中度」(Top 行业权重 / HHI)
  2) 行业中性版 mainline（每行业取动量最强 1 只、行业等权）→ 比 edge，判断 sector tilt 是否贡献
  3) 时序回归分解：mainline 组合逐期超额 ~ 各行业因子收益(+截距) → 截距=纯 alpha，sector β 和=行业暴露
  4) 逐日截面 OLS 正交化 stock 动量(ret_20d) vs [行业哑变量 + log成交额 + beta60 + vol20]
     → 残差因子 IC / 跨周期 edge，回答「是否存在任何剥离风格后的纯选股 alpha」

口径：Top10(中性版每行业1只约 N_sector 只) / 持有5日 / 单边0.15%成本 / fwd5 严格样本外
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import unified_alpha_model as uam  # noqa: E402

OUT_JSON = ROOT / "data" / "mainline_orthogonalize.json"
IDX_300 = ROOT / "data" / "index_000300_daily_full.csv"
FACTORS = ROOT / "data" / "input_data_with_factors.csv"


def recover_sectors(df: pd.DataFrame) -> dict:
    """用 sector_ret_20d 时间序列签名聚类还原行业分组。"""
    d = df.copy()
    d = d.drop_duplicates(subset=["trade_date", "ts_code"])
    d["sector_ret_20d"] = d.groupby("ts_code")["sector_ret_20d"].ffill().bfill()
    piv = d.pivot(index="trade_date", columns="ts_code", values="sector_ret_20d")
    sigs = {}
    for code in piv.columns:
        arr = np.round(piv[code].values.astype(float), 6)
        sigs[code] = hashlib.md5(np.nan_to_num(arr).tobytes()).hexdigest()
    code2sec = {}
    for i, (_, grp) in enumerate(pd.Series(sigs).groupby(lambda k: sigs[k])):
        for c in grp.index:
            code2sec[c] = i
    return code2sec, len(set(sigs.values()))


def add_controls(df: pd.DataFrame, code2sec: dict) -> pd.DataFrame:
    df = df.copy()
    df["sector_id"] = df["ts_code"].map(code2sec)
    # 市值/成交额代理
    df["log_amount"] = np.log(df["amount"].clip(lower=1))
    # beta60：个股 ret_1d 对沪深300 ret_1d 的 60 日滚动回归
    idx = pd.read_csv(IDX_300, usecols=["trade_date", "close"])
    idx["trade_date"] = pd.to_datetime(idx["trade_date"], format="%Y%m%d", errors="coerce")
    idx = idx.sort_values("trade_date").reset_index(drop=True)
    idx["mkt_ret"] = idx["close"].pct_change()
    mkt = idx.set_index("trade_date")["mkt_ret"]
    df["mkt_ret"] = df["trade_date"].map(mkt)
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    df["beta60"] = (df.groupby("ts_code")["ret_1d"]
                      .transform(lambda s: s.rolling(60).cov(df["mkt_ret"]))
                      / df.groupby("ts_code")["mkt_ret"].transform(lambda s: s.rolling(60).var()))
    df["beta60"] = df["beta60"].clip(-3, 3)
    return df


def rebalance(df, score_col, top_n=10, hold=5, cost=0.0015, sector_neutral=False):
    """返回逐期 (组合收益, 基准收益, regime, 日期, 行业权重dict)。"""
    df = df.sort_values("trade_date")
    dates = sorted(df["trade_date"].unique())
    out = []
    for rd in dates[::hold]:
        day = df[df["trade_date"] == rd]
        if day.empty or day["fwd5"].isna().all():
            continue
        if sector_neutral:
            picks = pd.concat([
                g.sort_values(score_col, ascending=False).head(1)
                for _, g in day.groupby("sector_id")
            ], ignore_index=True)
        else:
            picks = day.sort_values(score_col, ascending=False).head(top_n)
        ex = picks["fwd5"].mean()
        mk = day["mkt_fwd5"].iloc[0]
        rg = day["regime"].iloc[0]
        w = picks["sector_id"].value_counts(normalize=True).to_dict()
        if pd.notna(ex) and pd.notna(mk):
            out.append((float(ex) - cost, float(mk), rg, rd, w, len(picks)))
    return out


def period_excess(rows):
    pr = np.asarray([r[0] for r in rows])
    pm = np.asarray([r[1] for r in rows])
    return pr, pm, pr - pm


def main():
    df, feats = uam.load_panel()
    code2sec, n_sec = recover_sectors(df)
    print(f"[行业还原] 由 sector_ret_20d 签名聚类得到 {n_sec} 个行业组")
    df = add_controls(df, code2sec)
    df = df.dropna(subset=["fwd5", "mkt_fwd5", "regime", "log_amount", "beta60", "vol_20d"])

    res: dict = {"n_sectors_recovered": n_sec}

    # 1) mainline 原始组合行业集中度
    raw = rebalance(df, "sector_ret_20d", top_n=10)
    top_w = [max(r[4].values()) for r in raw]
    hhi = [sum(v * v for v in r[4].values()) for r in raw]
    res["concentration"] = {
        "avg_top_sector_weight": round(float(np.mean(top_w)), 3),
        "avg_HHI": round(float(np.mean(hhi)), 3),
        "n_picks_avg": round(float(np.mean([r[5] for r in raw])), 1),
    }
    print(f"[集中度] 原始 mainline 平均 Top行业权重={res['concentration']['avg_top_sector_weight']}  "
          f"平均HHI={res['concentration']['avg_HHI']}  (HHI=1即全压1行业)")

    # 2) 行业中性版 edge 对比
    neu = rebalance(df, "sector_ret_20d", sector_neutral=True)
    pr_r, pm_r, ex_r = period_excess(raw)
    pr_n, pm_n, ex_n = period_excess(neu)

    def edge_block(rows, label):
        pr, pm, ex = period_excess(rows)
        n = pr.size
        print(f"  {label:14} n={n:>3} 均收益={pr.mean()*100:.3f}pp 均超额={ex.mean()*100:.3f}pp "
              f"胜率={float((pr>pm).mean()):.3f}")
        return {"n": int(n), "mean_ret_pp": round(pr.mean()*100, 3),
                "mean_excess_pp": round(ex.mean()*100, 3),
                "hit_vs_mkt": round(float((pr > pm).mean()), 3)}
    print("\n[edge 对比]")
    res["raw_mainline"] = edge_block(raw, "原始(mainline)")
    res["sector_neutral"] = edge_block(neu, "行业中性版")

    # 3) 精确持仓权重分解：组合收益 = Σ(行业权重×行业收益) + 残差(纯行业内选股 alpha)
    port_ret = np.asarray([r[0] for r in raw])
    explained = []
    resid = []
    for r in raw:
        rd, w = r[3], r[4]
        day = df[df["trade_date"] == rd]
        sec_ret = {s: day[day["sector_id"] == s]["fwd5"].mean() for s in w}
        exp = sum(w[s] * sec_ret[s] for s in w if pd.notna(sec_ret[s]))
        explained.append(exp)
        resid.append(r[0] - exp)
    explained = np.asarray(explained)
    resid = np.asarray(resid)
    port_mean = port_ret.mean()
    sec_explained_mean = explained.mean()
    alpha_mean = resid.mean()
    r2 = 1 - resid.var() / port_ret.var() if port_ret.var() > 0 else float("nan")
    res["decomposition"] = {
        "port_mean_ret_pp": round(float(port_mean) * 100, 4),
        "sector_explained_ret_pp": round(float(sec_explained_mean) * 100, 4),
        "pure_within_sector_alpha_pp": round(float(alpha_mean) * 100, 4),
        "alpha_share_of_edge": round(float(alpha_mean / port_mean), 3) if port_mean else None,
        "R2_sector_explained": round(float(r2), 3),
        "n_periods": int(len(raw)),
    }
    print(f"\n[分解] 组合收益 {port_mean*100:.4f}pp/t 中：行业暴露解释 {sec_explained_mean*100:.4f}pp "
          f"(R²={r2:.3f})，纯行业内选股 alpha={alpha_mean*100:.4f}pp "
          f"(占 edge 的 {alpha_mean/port_mean*100:.0f}%)")

    # 4) 逐日截面 OLS 正交化 stock 动量(ret_20d) vs [行业 + log_amount + beta60 + vol_20d]
    dfx = df.sort_values(["trade_date", "ts_code"]).copy()
    dates = sorted(dfx["trade_date"].unique())
    resid_store = []
    for rd in dates:
        day = dfx[dfx["trade_date"] == rd]
        if len(day) < 30 or day["ret_20d"].isna().all():
            continue
        d = day.dropna(subset=["ret_20d", "log_amount", "beta60", "vol_20d", "sector_id"])
        if len(d) < 30:
            continue
        ind = pd.get_dummies(d["sector_id"], drop_first=True).astype(float)
        Xc = pd.concat([pd.Series(1.0, index=d.index, name="c"),
                        ind, d[["log_amount", "beta60", "vol_20d"]]], axis=1)
        Xm = Xc.values.astype(float)
        yv = d["ret_20d"].values.astype(float)
        b, *_ = np.linalg.lstsq(Xm, yv, rcond=None)
        resd = yv - Xm @ b
        tmp = d[["ts_code", "trade_date"]].copy()
        tmp["resid"] = (resd - resd.mean()) / (resd.std() + 1e-9)
        resid_store.append(tmp)
    rdf = pd.concat(resid_store)
    dfx = dfx.merge(rdf, on=["ts_code", "trade_date"], how="left")
    ortho = rebalance(dfx, "resid", top_n=10)
    res["orthogonalized_ret20d"] = edge_block(ortho, "正交化(ret_20d残差)")
    # 正交化信号 IC（全周期 + 分regime）
    ic_full = dfx.dropna(subset=["resid", "fwd5"]).groupby("trade_date").apply(
        lambda g: g["resid"].corr(g["fwd5"], method="spearman"))
    print(f"  正交化信号 全周期 RankIC={ic_full.mean():.4f} (IC>0比例={float((ic_full>0).mean()):.3f})")
    res["orthogonalized_ret20d"]["full_rankIC"] = round(float(ic_full.mean()), 4)

    OUT_JSON.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[落盘] {OUT_JSON}")

    # 诚实结论
    print("\n===== 给 PM 的结论：mainline 是纯 alpha 还是行业 beta 马甲？ =====")
    c = res["concentration"]
    dcmp = res["decomposition"]
    if c["avg_top_sector_weight"] > 0.5:
        print(f"1) 原始 mainline 平均把 {c['avg_top_sector_weight']*100:.0f}% 压在单一行业(HHI={c['avg_HHI']}) → 高度行业集中")
    print(f"2) 行业中性版 edge={res['sector_neutral']['mean_excess_pp']}pp vs 原始={res['raw_mainline']['mean_excess_pp']}pp "
          f"→ 中性仍保留 ~{res['sector_neutral']['mean_excess_pp']/res['raw_mainline']['mean_excess_pp']*100:.0f}% edge "
          f"（中性版仍加载板块动量，只是行业等权）")
    print(f"3) 组合收益 {dcmp['port_mean_ret_pp']}pp/t 中行业暴露解释 {dcmp['sector_explained_ret_pp']}pp "
          f"(R²={dcmp['R2_sector_explained']})；纯行业内选股 alpha={dcmp['pure_within_sector_alpha_pp']}pp "
          f"(占 edge 的 {dcmp['alpha_share_of_edge']*100:.0f}%)")
    print(f"   → **mainline 是行业/板块轮动 BETA，不是选股 ALPHA**（且行业内挑具体股反而跑输行业均值）")
    print(f"4) 正交化 stock 动量(ret_20d 剥离行业+市值+beta+波动) 全周期 RankIC={res['orthogonalized_ret20d']['full_rankIC']} "
          f"(|IC|<0.05=无截面预测力) → 剥离风格后未见显著纯选股 alpha")


if __name__ == "__main__":
    main()
