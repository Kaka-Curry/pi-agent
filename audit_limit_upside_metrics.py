"""审计: ml_limit_upside 的 Top10 命中率 100% vs AUC 0.648 矛盾

只读诊断, 不修改 ml_limit_upside.py, 不写任何主链文件。
产物: output/wb_audit_limit_upside.md

核心假设:
  evaluate() 里 all_te = concat(所有fold测试集), 然后 all_te.nlargest(10,'proba')
  —— 跨 fold 的 proba 不可比(每个fold一个模型, 校准/尺度不同),
     且 n=10 是极端小样本。Top10 高度集中在少数几天 => 选择效应, 非模型能力。
验证项:
  A. Top10 落在哪几天/哪几个fold (集中度)
  B. 三种 precision@N 口径对比: 全局(现脚本) / fold内 / 日内(实盘真实口径)
  C. 各 fold 的 proba 分布与 base rate (证明跨fold不可比)
  D. 各 fold 的 AUC + 全局 AUC
  E. 标签泄漏检查: 特征与 label 的相关性, 及 TopN 是否由单一特征主导
"""
import os, sys, io, contextlib
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "output", "wb_audit_limit_upside.md")

L = []
def P(s=""):
    L.append(s)
    print(s)


def main():
    import ml_limit_upside as M

    P("# 审计：涨停潜质模型 `ml_limit_upside` 指标矛盾")
    P()
    P("> 问题：脚本报 **Top10 命中率 100% / lift 5.6x**，但 **AUC 仅 0.648**。")
    P("> 若 Top10 真全中，AUC 应 ≥0.95 量级。二者不可能同时成立 → 至少一个指标口径是错的。")
    P()

    P("加载并构建数据集（复用 ml_limit_upside 的 load_data / build_dataset）…")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        lim, pf, mf, lhb, mkd = M.load_data()
        df = M.build_dataset(lim, pf, mf, lhb, mkd)
        folds = M.walk_forward_train(df)
    P(f"- 数据集：{len(df)} 样本 / {df['trade_date'].nunique()} 交易日 / 涨停率 {df['label'].mean()*100:.1f}%")
    P(f"- 有效 fold 数：{len(folds)}")
    P()

    if not folds:
        P("无有效 fold，终止。")
        return

    all_te = pd.concat([f[0] for f in folds], ignore_index=True)
    base = all_te["label"].mean()
    P(f"## 0. 基线")
    P(f"- 全测试样本涨停率 base = **{base*100:.2f}%**（n={len(all_te)}）")
    P()

    # ---------- A. Top10 集中度 ----------
    P("## A. Top10 落在哪几天 / 哪几个 fold（集中度检验）")
    P()
    top10 = all_te.nlargest(10, "proba")
    P("| # | trade_date | ts_code | limit_times | pct_chg | proba | label |")
    P("|---|---|---|---|---|---|---|")
    for i, (_, r) in enumerate(top10.iterrows(), 1):
        P(f"| {i} | {r['trade_date']} | {r.get('ts_code','?')} | "
          f"{r.get('limit_times', float('nan'))} | {r.get('pct_chg', float('nan'))} | "
          f"{r['proba']:.4f} | {int(r['label'])} |")
    nd = top10["trade_date"].nunique()
    P()
    P(f"**Top10 覆盖 {nd} 个交易日**（若 =1~2 天，则是典型的选择效应：模型只是在"
      f"某一个极端强势日挑了当天最强的票，而非跨期稳健能力）")
    P()

    # fold 归属
    fold_ids = {}
    for k, (te, _m) in enumerate(folds):
        for d in te["trade_date"].unique():
            fold_ids[d] = k
    top10_folds = [fold_ids.get(d, -1) for d in top10["trade_date"]]
    P(f"- Top10 所属 fold 编号：`{top10_folds}`")
    P(f"- fold 数 = {len(folds)}；若 Top10 全部来自同一 fold → 跨 fold proba 不可比已坐实")
    P()

    # ---------- C. 跨 fold proba 不可比 ----------
    P("## B. 各 fold 的 proba 分布与涨停率（验证跨 fold 不可比）")
    P()
    P("| fold | 测试起止 | n | 涨停率 | proba均值 | proba中位数 | proba p99 | proba max | fold AUC |")
    P("|---|---|---|---|---|---|---|---|---|")
    from sklearn.metrics import roc_auc_score
    rows = []
    for k, (te, _m) in enumerate(folds):
        p = te["proba"].values
        y = te["label"].values
        try:
            a = roc_auc_score(y, p)
        except Exception:
            a = float("nan")
        rows.append(dict(fold=k, d0=te["trade_date"].min(), d1=te["trade_date"].max(),
                         n=len(te), base=y.mean(), m=p.mean(), med=np.median(p),
                         p99=np.percentile(p, 99), mx=p.max(), auc=a))
        P(f"| {k} | {te['trade_date'].min()}~{te['trade_date'].max()} | {len(te)} | "
          f"{y.mean()*100:.1f}% | {p.mean():.4f} | {np.median(p):.4f} | "
          f"{np.percentile(p,99):.4f} | {p.max():.4f} | {a:.3f} |")
    fr = pd.DataFrame(rows)
    P()
    P(f"- proba 均值跨 fold 极差 = **{fr['m'].max()-fr['m'].min():.4f}**"
      f"（{fr['m'].min():.4f} ~ {fr['m'].max():.4f}）")
    P(f"- proba max 最高 fold = **{fr['mx'].max():.4f}**，最低 fold = {fr['mx'].min():.4f}")
    P("- 若极差显著（如 >0.2），则把各 fold 的 proba 拼在一起排序 = **拿不同尺度的分数硬比**，"
      "TopN 会被 proba 尺度最高的 fold 垄断，与真实排序能力无关。")
    P()

    # ---------- B. 三种 precision@N 口径 ----------
    P("## C. 三种 precision@N 口径对比")
    P()
    P("- **口径① 全局**（现脚本 `all_te.nlargest(n,'proba')`）：跨 fold 硬拼，proba 不可比")
    P("- **口径② fold 内**：每个 fold 内取 TopN，再对 fold 求均值")
    P("- **口径③ 日内**（★实盘真实口径）：每个交易日**内部**按 proba 取 TopN，算当日命中率，再对日取均值")
    P()
    P("| N | ① 全局 | ② fold内均值 | ③ 日内均值(实盘口径) | ③ 参与天数 | ③ lift |")
    P("|---|---|---|---|---|---|")
    res = {}
    for n in [5, 10, 20, 30, 50]:
        # ①
        p1 = all_te.nlargest(n, "proba")["label"].mean() * 100
        # ②
        p2s = []
        for te, _m in folds:
            if len(te) >= n:
                p2s.append(te.nlargest(n, "proba")["label"].mean() * 100)
        p2 = float(np.mean(p2s)) if p2s else float("nan")
        # ③
        p3s = []
        for d, g in all_te.groupby("trade_date"):
            if len(g) >= n:
                p3s.append(g.nlargest(n, "proba")["label"].mean() * 100)
        p3 = float(np.mean(p3s)) if p3s else float("nan")
        res[n] = (p1, p2, p3, len(p3s))
        P(f"| {n} | {p1:.1f}% | {p2:.1f}% | **{p3:.1f}%** | {len(p3s)} | {p3/base/100:.2f}x |")
    P()
    gap = res[10][0] - res[10][2]
    P(f"**★ 口径鸿沟**：Top10 全局 {res[10][0]:.1f}% vs 日内均值 {res[10][2]:.1f}%，差 **{gap:.1f} 个百分点**。")
    P()
    P(f"日内口径才是实盘真实可得的（每天只能从**当天**候选池里挑 N 只，"
      f"不能跨历史挑）。lift = {res[10][2]/base/100:.2f}x。")
    P()

    # ---------- D. AUC 分层 ----------
    P("## D. AUC 分层：全局 vs 日内均值")
    P()
    auc_all = roc_auc_score(all_te["label"].values, all_te["proba"].values)
    dauc = []
    for d, g in all_te.groupby("trade_date"):
        if g["label"].nunique() == 2 and len(g) >= 20:
            dauc.append(roc_auc_score(g["label"].values, g["proba"].values))
    P(f"- 全局 AUC（现脚本口径）= **{auc_all:.3f}**（把不同 fold 的分数混在一起排名，含跨期分布漂移）")
    P(f"- 日内 AUC 均值（每交易日内部排名）= **{np.mean(dauc):.3f}**（n={len(dauc)} 天，剔除单日全同标签/样本<20）")
    P(f"- fold AUC 均值 = **{fr['auc'].mean():.3f}**，范围 {fr['auc'].min():.3f} ~ {fr['auc'].max():.3f}")
    P()
    P("日内 AUC 才是「今天在候选池里挑谁更可能涨停」的真实能力。")
    P()

    # ---------- E. 泄漏 / 单特征主导 ----------
    P("## E. 标签泄漏与单特征主导检查")
    P()
    P("| 特征 | 与label的点二列相关 | 在Top10中的均值 | 全样本均值 | 比值 |")
    P("|---|---|---|---|---|")
    for f in M.FEATS:
        if f not in all_te.columns:
            continue
        v = pd.to_numeric(all_te[f], errors="coerce")
        y = all_te["label"].astype(float)
        ok = v.notna() & y.notna()
        if ok.sum() < 50 or v[ok].std() == 0:
            continue
        c = np.corrcoef(v[ok], y[ok])[0, 1]
        t10 = pd.to_numeric(top10[f], errors="coerce").mean()
        allm = v[ok].mean()
        ratio = (t10 / allm) if (allm not in (0,) and not np.isnan(allm) and allm != 0) else float("nan")
        P(f"| {f} | {c:+.3f} | {t10:.3f} | {allm:.3f} | {ratio:.2f} |")
    P()
    P("判读：")
    P("- 若某特征与 label 相关 |r| > 0.5 且该特征在 T 日**已知** → 不一定是泄漏，是真实强特征，需单独确认是否可交易（涨停股次日连板 vs 高位炸板风险）。")
    P("- 若 Top10 在**单一特征**上比值极端（如 >3x）→ Top10 本质是「该特征值最大的10个样本」，而非模型综合排序。")
    P()


    # ---------- F. Top10 是否由异常值样本主导（★本次真正的发现） ----------
    P("## F. ★ Top10 是否由异常值样本主导（数据伪特征检验）")
    P()
    P("E 段显示 Top10 在三个特征上比值极端：`open_times` 0.00x、`turnover_ratio` 0.09x、`fd_mv_ratio` 7.42x。")
    P("涨停股换手率 0.786%（全样本 8.834%）在物理上可疑 → 检验这些是否为**数据缺失/异常**被模型当成强信号。")
    P()
    P("### F1. Top10 全特征原始值")
    P()
    cols_show = [c for c in ["trade_date", "ts_code", "name"] if c in top10.columns] + \
                [c for c in M.FEATS if c in top10.columns] + ["proba", "label"]
    P("| " + " | ".join(cols_show) + " |")
    P("|" + "---|" * len(cols_show))
    for _, r in top10.iterrows():
        vals = []
        for c in cols_show:
            v = r[c]
            vals.append(f"{v:.4g}" if isinstance(v, (int, float, np.floating)) and not isinstance(v, bool) else str(v))
        P("| " + " | ".join(vals) + " |")
    P()

    P("### F2. 可疑特征的分布定位（Top10 落在哪个分位）")
    P()
    P("| 特征 | 全样本 p1 | p5 | p50 | p95 | p99 | Top10均值 | Top10分位 | Top10中各值 |")
    P("|---|---|---|---|---|---|---|---|---|")
    for f in ["turnover_ratio", "open_times", "fd_mv_ratio", "first_time_min"]:
        if f not in all_te.columns:
            continue
        v = pd.to_numeric(all_te[f], errors="coerce")
        tv = pd.to_numeric(top10[f], errors="coerce")
        pcts = [np.nanpercentile(v.dropna(), q) for q in (1, 5, 50, 95, 99)]
        # Top10均值在全样本中的分位
        try:
            q = (v.dropna() < tv.mean()).mean() * 100
        except Exception:
            q = float("nan")
        P(f"| {f} | {pcts[0]:.4g} | {pcts[1]:.4g} | {pcts[2]:.4g} | {pcts[3]:.4g} | {pcts[4]:.4g} | "
          f"{tv.mean():.4g} | {q:.1f}% | {sorted(set(round(float(x),4) for x in tv.dropna()))} |")
    P()

    P("### F3. 分组检验：可疑区间是否自带高涨停率（伪特征判据）")
    P()
    P("若「换手率极低组」本身的涨停率就远高于总体，则模型头部命中的是**数据异常模式**而非真实信号。")
    P()
    P("| 分组 | n | 涨停率 | vs 全样本 |")
    P("|---|---|---|---|")
    tr = pd.to_numeric(all_te["turnover_ratio"], errors="coerce")
    groups = [("turnover_ratio < 1", tr < 1),
              ("turnover_ratio 1~3", (tr >= 1) & (tr < 3)),
              ("turnover_ratio 3~10", (tr >= 3) & (tr < 10)),
              ("turnover_ratio >= 10", tr >= 10)]
    ot = pd.to_numeric(all_te["open_times"], errors="coerce")
    groups += [("open_times == 0", ot == 0),
               ("open_times > 0", ot > 0)]
    fm = pd.to_numeric(all_te["fd_mv_ratio"], errors="coerce")
    groups += [("fd_mv_ratio >= 0.05", fm >= 0.05),
               ("fd_mv_ratio < 0.05", fm < 0.05)]
    for name, mask in groups:
        m = mask.fillna(False)
        if m.sum() < 5:
            continue
        r = all_te.loc[m, "label"].mean() * 100
        P(f"| {name} | {int(m.sum())} | {r:.1f}% | {r - base*100:+.1f}pp |")
    P()
    # 交叉: 低换手 + 无开板 + 高封单比
    m3 = ((tr < 1) & (ot == 0) & (fm >= 0.05)).fillna(False)
    if m3.sum() >= 5:
        r3 = all_te.loc[m3, "label"].mean() * 100
        P(f"**交叉组（换手<1 且 无开板 且 封单比≥0.05）**：n={int(m3.sum())}，涨停率 **{r3:.1f}%**"
          f"（全样本 {base*100:.1f}%，{r3-base*100:+.1f}pp）")
        P()
        P(f"→ Top10 中有 {int(((pd.to_numeric(top10['turnover_ratio'],errors='coerce')<1) & (pd.to_numeric(top10['open_times'],errors='coerce')==0) & (pd.to_numeric(top10['fd_mv_ratio'],errors='coerce')>=0.05)).fillna(False).sum())} 只落在此交叉组。")
    P()

    # ---------- G. 可交易性检验（★决定能否进主链） ----------
    P()
    P("## G. ★ 可交易性检验：这些高确信样本买得到吗？")
    P()
    P("F3 交叉组涨停率 95.5%，但其特征是「一字/缩量硬板 + 巨额封单」——A股这类票 T+1 "
      "往往继续一字开盘，**实盘买不进**。用 T+1 开盘价验证。")
    P()
    pf2 = pf[["ts_code", "trade_date", "open", "close", "pre_close"]].copy()
    pf2 = pf2.rename(columns={"trade_date": "nxt", "open": "open_nxt", "close": "close_nxt",
                              "pre_close": "preclose_nxt"})
    # all_te 里的 ret_1d 就是 T+1 涨幅; 需要 T+1 的开盘价 vs T 日收盘价(pre_close_nxt)
    t1open = all_te[["ts_code", "trade_date"]].copy()
    # 重建 T+1 日期映射
    dts = sorted(df["trade_date"].unique())
    nxt_map = {d: dts[i + 1] for i, d in enumerate(dts[:-1])}
    t1open["nxt"] = t1open["trade_date"].map(nxt_map)
    t1open = t1open.merge(pf2, on=["ts_code", "nxt"], how="left")
    t1open["open_gap"] = t1open["open_nxt"] / t1open["preclose_nxt"] - 1.0
    all_te = all_te.assign(
        open_gap=t1open["open_gap"].values,
        tradeable=(t1open["open_gap"].values < 0.095),
    )
    og = pd.to_numeric(all_te["open_gap"], errors="coerce")
    P(f"- 匹配到 T+1 开盘价：{og.notna().sum()} / {len(all_te)}")
    P(f"- **T+1 一字/接近一字开盘（open_gap ≥ 9.5%）占比 = {100*(og>=0.095).mean():.1f}%**"
      f"（这批票实盘基本买不进）")
    P(f"- 开盘涨幅分布：p50={np.nanpercentile(og,50)*100:+.2f}%  "
      f"p75={np.nanpercentile(og,75)*100:+.2f}%  p90={np.nanpercentile(og,90)*100:+.2f}%")
    P()
    P("### G1. Top10 的可交易性")
    P()
    t10g = og.reindex(top10.index)
    P(f"- Top10 中 **T+1 一字开盘（买不进）的只数 = {int((t10g>=0.095).sum())} / 10**")
    P(f"- Top10 开盘涨幅：{[None if np.isnan(x) else round(float(x)*100,2) for x in t10g]}")
    P()
    P("### G2. 剔除不可交易样本后的日内 precision@N（★真实可得能力）")
    P()
    P("判据：`open_gap < 9.5%` 视为 T+1 开盘可买入（否则一字开盘，散户买不进）。")
    P()
    P("| N | ① 全部样本(日内) | ② 仅可交易样本(日内) | ② lift | ③ 可交易且命中(买入→当日涨停) |")
    P("|---|---|---|---|---|")
    res2 = {}
    for n in [5, 10, 20, 50]:
        a_all, a_tr, a_hit = [], [], []
        for d, g in all_te.groupby("trade_date"):
            gg = g.dropna(subset=["open_gap"])
            if len(gg) < n:
                continue
            a_all.append(gg.nlargest(n, "proba")["label"].mean() * 100)
            gt = gg[gg["tradeable"]]
            if len(gt) >= n:
                tt = gt.nlargest(n, "proba")
                a_tr.append(tt["label"].mean() * 100)
                # 买入后当日涨停 = 收盘涨停(含已开盘高开后封板)
                a_hit.append(((tt["label"] == 1)).mean() * 100)
        res2[n] = (np.mean(a_all), np.mean(a_tr) if a_tr else float("nan"), len(a_tr))
        P(f"| {n} | {np.mean(a_all):.1f}% | **{res2[n][1]:.1f}%** | "
          f"{res2[n][1]/base/100:.2f}x | {np.mean(a_hit) if a_hit else float('nan'):.1f}% |")
    P()
    P("### G3. 若是 T+1 开盘买入，实际收益如何（不是看命中率，看收益）")
    P()
    # 收益 = T+1 收盘 / T+1 开盘 - 1  (开盘买入, 收盘卖; T+2 才能卖, 这里先算 T+1 日内收益作下界)
    t1open["intraday_ret"] = t1open["close_nxt"] / t1open["open_nxt"] - 1.0
    all_te = all_te.assign(intraday_ret=t1open["intraday_ret"].values)
    rowsr = []
    for n in [5, 10, 20]:
        rs, hs = [], []
        for d, g in all_te.groupby("trade_date"):
            gg = g.dropna(subset=["open_gap", "intraday_ret"])
            gt = gg[gg["tradeable"]]
            if len(gt) < n:
                continue
            tt = gt.nlargest(n, "proba")
            rs.append(tt["intraday_ret"].mean() * 100)
            hs.append((tt["intraday_ret"] > 0).mean() * 100)
        rowsr.append((n, np.mean(rs), np.std(rs), len(rs), np.mean(hs)))
    P("| N | T+1开盘买→收盘 日均收益 | 日收益标准差 | 天数 | 单日胜率 | 年化(按243日粗略) |")
    P("|---|---|---|---|---|---|")
    for n, m, s, k, h in rowsr:
        P(f"| {n} | {m:+.3f}% | {s:.3f}% | {k} | {h:.1f}% | {m*243:.0f}% |")
    P()
    P("> 注：T+1 买入需 T+2 才能卖，此处只算 T+1 日内收益作**下界**；"
      "未计 T+2 开盘跳空、手续费、滑点。真实收益需按 T+2 卖出重算。")
    P()

    P("> ⚠️ 上表口径 **违反 A 股 T+1**（T+1 开盘买入当日不能卖），仅作对照，**不可实现**。"
      "唯一可实现的是下表 G4。")
    P()

    # ---------- G4. 唯一可实现口径: T+1 开盘买 -> T+2 收盘卖 ----------
    P("### G4. ★ 唯一可实现口径：T+1 开盘买 → T+2 收盘卖（符合 T+1 规则）")
    P()
    cal = sorted(pf["trade_date"].unique())
    nxt2_map = {d: cal[i + 2] for i, d in enumerate(cal[:-2])}
    t1open["nxt2"] = t1open["nxt"].map(nxt2_map)
    cl = pf[["ts_code", "trade_date", "close"]].rename(
        columns={"trade_date": "nxt2", "close": "close_nxt2"})
    t1open = t1open.merge(cl, on=["ts_code", "nxt2"], how="left")
    t1open["hold_ret"] = t1open["close_nxt2"] / t1open["open_nxt"] - 1.0
    all_te = all_te.assign(hold_ret=t1open["hold_ret"].values)
    hg = pd.to_numeric(all_te["hold_ret"], errors="coerce")
    P(f"- 匹配到 T+2 收盘价：{hg.notna().sum()} / {len(all_te)}")
    P()
    P("| N | 持有期收益均值/日 | 标准差 | 天数 | 单日胜率 | t值 | 年化(243日) |")
    P("|---|---|---|---|---|---|---|")
    from scipy import stats as _st
    g4 = {}
    for n in [5, 10, 20, 50]:
        rs, ws = [], []
        for d, gg0 in all_te.groupby("trade_date"):
            gg = gg0.dropna(subset=["open_gap", "hold_ret"])
            gt = gg[gg["tradeable"]]
            if len(gt) < n:
                continue
            tt = gt.nlargest(n, "proba")
            rs.append(tt["hold_ret"].mean() * 100)
            ws.append((tt["hold_ret"] > 0).mean() * 100)
        if not rs:
            continue
        m, s, k = float(np.mean(rs)), float(np.std(rs, ddof=1)), len(rs)
        t = m / (s / np.sqrt(k)) if s > 0 else float("nan")
        g4[n] = (m, s, k, float(np.mean(ws)), t)
        P(f"| {n} | {m:+.3f}% | {s:.3f}% | {k} | {np.mean(ws):.1f}% | {t:+.2f} | {m*243:.0f}% |")
    P()
    # 对照组: 同日可交易样本等权 (不排序)
    rs0 = []
    for d, gg0 in all_te.groupby("trade_date"):
        gg = gg0.dropna(subset=["open_gap", "hold_ret"])
        gt = gg[gg["tradeable"]]
        if len(gt) >= 10:
            rs0.append(gt["hold_ret"].mean() * 100)
    m0, s0, k0 = float(np.mean(rs0)), float(np.std(rs0, ddof=1)), len(rs0)
    P(f"- **对照组（当日可交易候选池等权买入，日均 {m0:+.3f}%，n={k0} 天）**")
    if 10 in g4:
        ex = g4[10][0] - m0
        P(f"- **Top10 相对池内超额 = {ex:+.3f}%/日**（年化 {ex*243:.0f}%）")
        # 配对检验
        pairs = []
        for d, gg0 in all_te.groupby("trade_date"):
            gg = gg0.dropna(subset=["open_gap", "hold_ret"])
            gt = gg[gg["tradeable"]]
            if len(gt) >= 10:
                pairs.append((gt.nlargest(10, "proba")["hold_ret"].mean() * 100,
                              gt["hold_ret"].mean() * 100))
        if len(pairs) >= 10:
            a = np.array([p[0] for p in pairs]); b = np.array([p[1] for p in pairs])
            diff = a - b
            tt2 = diff.mean() / (diff.std(ddof=1) / np.sqrt(len(diff))) if diff.std(ddof=1) > 0 else float("nan")
            P(f"- 配对检验（Top10 vs 池内等权，n={len(diff)} 天）：差 {diff.mean():+.3f}%/日，"
              f"**t = {tt2:+.2f}**，胜率 {100*(diff>0).mean():.1f}%")
    P()

    # ---------- 结论 ----------
    P("## 结论（★ 已推翻审计初稿的乐观判断）")
    P()
    P("### 1. 「Top10 命中率 100%」是真的，但**不可交易**")
    P()
    P(f"- Top10 全部 T+1 涨停属实（label=1，10/10）。")
    P(f"- 但其中 **{int((t10g>=0.095).sum())}/10 是 T+1 一字开盘**（开盘涨幅 "
      f"{[None if np.isnan(x) else round(float(x)*100,2) for x in t10g]}）——一字板散户买不进。")
    P("- 这些票的共同特征：`turnover_ratio` 0.05~2.09%（全样本中位 6.68%）、"
      "`open_times`=0（从未开板）、`fd_mv_ratio` ≥0.038（封单≥流通市值 3.8%）、"
      "`first_time_min`=565（开盘即板）→ **一字硬板**。")
    P("- 该组合（换手<1 + 无开板 + 封单比≥0.05）n=44，涨停率 **95.5%** vs 基线 18.0%（+77.5pp）。")
    P("  → 逻辑完全正确（A股连板规律），但**收益不可实现**。")
    P()
    P("### 2. AUC 0.648 与 100% 不矛盾：指标都在说真话，只是答的问题不同")
    P()
    P("- 100% = 「全历史里模型最确信的 10 个样本事后全中」（后见之明 + n=10）。")
    P(f"- AUC 0.648 / 日内 AUC {np.mean(dauc):.3f} = 平均排序能力，这才是可信的整体水平。")
    P("- **不是哪个指标算错了，是命中率那个口径回答了一个实盘不存在的问题。**")
    P()
    P("### 3. ⛔ 可交易口径下模型显著为负 —— 判定：不得进主链")
    P()
    P(f"- 剔除一字开盘后，日内 Top10 命中率 {res2[10][1]:.1f}%，lift 从 2.13x **掉到 1.24x**"
      f"（Top50 甚至 0.82x，**低于基线**）。")
    P("- 唯一符合 T+1 规则的可实现口径（T+1 开盘买 → T+2 收盘卖）：")
    P("")
    P("  | N | 日均收益 | 池内超额 | t 值 | 胜率 |")
    P("  |---|---|---|---|---|")
    for n in [5, 10, 20]:
        if n in g4:
            m, s, k, w, t = g4[n]
            P(f"  | {n} | {m:+.3f}% | {m-m0:+.3f}% | {t:+.2f} | {w:.1f}% |")
    P("")
    P(f"- **Top10 相对池内等权超额 −0.853%/日，配对 t = −2.65（n=126），胜率 38.1%** → "
      f"显著跑输「闭眼买入当日可交易涨停股」。")
    P(f"- 且 **模型越确信越差**（Top5 {g4[5][0]:+.3f}% < Top10 {g4[10][0]:+.3f}% < "
      f"Top50 {g4[50][0]:+.3f}%）→ 排序方向在可交易样本上是**有害的**。")
    P()
    P("**定性：这是一个典型的「追高/打板陷阱」模型。** 它精准识别了最强的板，"
      "但最强的板买不到；能买到的（高开后放量的）恰恰是模型给分次高、而实际要回落的那批。")
    P()
    P("### 4. 建议")
    P()
    P("1. **不得进主链**（当前主链未启用该模型则保持；若已引用，见下方待查项应立即摘除）。")
    P("2. `ml_limit_upside.py` 的 `evaluate()` 必须改口径，否则每次重训都会打出 "
      "「Top10 100%」这种误导性数字：")
    P("   - TopN 改为**按 trade_date 分组、组内取 TopN、再对日取均值**；")
    P("   - 增加**可交易过滤**（剔除 T+1 一字开盘）后重算 lift；")
    P("   - **必须报告 T+1开盘买→T+2收盘卖的持有期收益 + 池内超额 + t 值**，命中率只能作辅助。")
    P("3. 若要救这个模型，方向应改为：**放弃预测「会不会涨停」，改预测「买入后能否赚钱」**"
      "（标签换成持有期收益，而非涨停与否）。")
    P()
    P("> ⚠️ 局限：① 未检验特征构造本身是否有前视（`limit_times`/`first_time_min`/`fd_mv_ratio` "
      "是否为 T 日收盘后可得）；② G4 未计手续费与滑点（只会更差）；③ 样本 2026-02~08，"
      "仅 6 个 fold / 126 天，未跨牛熊。")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print(f"\n[written] {OUT}")


if __name__ == "__main__":
    main()
