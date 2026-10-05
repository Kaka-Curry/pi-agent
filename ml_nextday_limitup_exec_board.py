#!/usr/bin/env python3
"""A + B 合并实验：收益导向策略的可成交性折损 & 打板池二次排序。audit-only，不改主链。

一次 walk-forward（同一 fold、同一 15 维特征）同时训两个模型：
  cls      : LGBMClassifier   y = 次日是否涨停     -> 构造打板池（prob_a）
  reg_rank : LGBMRegressor    y = 次日收益截面rank -> 收益分（pred_b）

【A】reg_rank 多头腿（每日 pred 最高 10%）的可成交性折损，四档口径分解：
  base        全市场，现口径（无过滤）
  exST        剔 ST / 退市(无中文名) / 北交所                        <- 反转策略的"假 alpha"重灾区
  exST_buy    再剔 T 日封涨停（买入侧不可成交）
  exST_lock   再处理 T+1 一字跌停（卖出侧卖不出 -> 收益延后到 T+2 保守计）
  每档给：毛收益/日、换手/日、3 档成本后净收益/日与年化、日胜率。

【B】把 reg_rank 收益分当过滤器叠加到打板池（cls topN）：
  cls_top30        纯打板池（对照）
  cls30_ret10      cls top30 内按收益分取 top10
  cls100_ret30     cls top100 内按收益分取 top30
  cls30_hi15/lo15  cls top30 内按收益分高/低半，检验池内分化
  指标：次日平均收益、收涨胜率、涨停率。

输出: output/dsh_nextday_limitup_exec_board.md / .json
数据来源: 本机全A面板 / 通达信本地数据。不构成投资建议。
"""
import os, json
import numpy as np, pandas as pd
import lightgbm as lgb
import ml_nextday_limitup as M

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "output")
TRAIN_DAYS, TEST_DAYS = 63, 21
STAMP = 0.0005                      # 卖出印花税
COSTS = [0.0002, 0.0005, 0.0010]    # 单边佣金+滑点
N_BOARD = 30
PARAMS = dict(n_estimators=300, learning_rate=0.05, num_leaves=31, max_depth=-1,
              subsample=0.8, colsample_bytree=0.8, random_state=42, verbose=-1)
UNI = ["base", "exST", "exST_buy", "exST_lock"]


def limit_pct(code, name):
    """按板块给涨跌停幅度: ST 5% / 科创创业 20% / 北交所 30% / 其余 10%。"""
    code = code.astype(str)
    name = name.fillna("").astype(str)
    lp = pd.Series(0.10, index=code.index)
    lp[code.str.startswith(("300", "301", "688"))] = 0.20
    lp[code.str.endswith(".BJ")] = 0.30
    lp[name.str.contains("ST", case=False)] = 0.05
    return lp


def load():
    print("构建数据集(全市场)...")
    df = M.build_dataset()
    df = df.sort_values(["ts_code", "date"]).reset_index(drop=True)
    g = df.groupby("ts_code", sort=False)
    df["ret_next"] = g["ret_1d"].shift(-1)
    df["ret_next2"] = g["ret_1d"].shift(-2)
    for c in ("high", "low", "close"):
        df[c + "_n"] = g[c].shift(-1)
    nm = pd.read_csv(os.path.join(ROOT, "data", "stock_basic_L.csv"),
                     usecols=["ts_code", "name"], encoding="utf-8-sig")
    nm = nm.dropna().drop_duplicates("ts_code")
    df = df.merge(nm, on="ts_code", how="left")
    df["name"] = df["name"].fillna("")
    lp = limit_pct(df["ts_code"], df["name"])
    df["lp"] = lp
    pc = df["pre_close"].replace(0, np.nan)
    df["is_lu_D"] = (df["close"] / pc - 1) >= lp * 0.98          # T 日封涨停(买不到)
    cn = df["close_n"] / df["close"].replace(0, np.nan)
    df["is_ld_n"] = (cn - 1) <= -lp * 0.98                        # T+1 跌停
    df["onedn_n"] = df["is_ld_n"] & (df["high_n"] == df["low_n"])  # T+1 一字跌停(卖不出)
    df["bad_name"] = df["name"].str.strip().eq("") | df["name"].str.contains("ST", case=False)
    df["is_bj"] = df["ts_code"].str.endswith(".BJ")
    return df


def new_uni():
    return {"rows": [], "prev": None}


def cum(x):
    return float(np.prod(1 + np.array(x)) - 1)


def main():
    df = load()
    print(f"样本 {len(df)} | 日期 {df['date'].nunique()}")

    dates = np.sort(df["date"].unique())
    A = {u: new_uni() for u in UNI}
    B_keys = ["cls_top30", "cls30_ret10", "cls100_ret30", "cls30_hi15", "cls30_lo15"]
    B = {k: [] for k in B_keys}
    nfold = 0

    for i in range(TRAIN_DAYS, len(dates) - TEST_DAYS + 1, TEST_DAYS):
        tr_end = dates[i - 1]
        te_end = dates[min(i + TEST_DAYS - 1, len(dates) - 1)]
        lo = dates[max(0, i - TRAIN_DAYS)]
        tr = df[(df["date"] <= tr_end) & (df["date"] >= lo)].dropna(subset=["ret_next"])
        te = df[(df["date"] > tr_end) & (df["date"] <= te_end)].dropna(subset=["ret_next"])
        if len(tr) < 2000 or len(te) < 200:
            continue
        te = te.copy()

        # --- cls: 打板概率 ---
        y = tr["label"].values.astype(int)
        pos, neg = int((y == 1).sum()), int((y == 0).sum())
        kw = dict(PARAMS); kw["scale_pos_weight"] = neg / pos if pos > 0 else 1
        mc = lgb.LGBMClassifier(**kw); mc.fit(tr[M.FEATS].values, y)
        te["proba"] = mc.predict_proba(te[M.FEATS].values)[:, 1]

        # --- reg_rank: 收益分 ---
        yr = tr.groupby("date")["ret_next"].rank(pct=True).values
        mr = lgb.LGBMRegressor(**PARAMS); mr.fit(tr[M.FEATS].values, yr)
        te["pred"] = mr.predict(te[M.FEATS].values)

        # ---------- A: 多头腿可成交性折损 ----------
        for d, gd in te.groupby("date"):
            gd = gd.dropna(subset=["ret_next"])
            if len(gd) < 100:
                continue
            for u in UNI:
                h = gd
                if u != "base":
                    h = h[~h["bad_name"] & ~h["is_bj"]]
                if u in ("exST_buy", "exST_lock"):
                    h = h[~h["is_lu_D"]]
                if len(h) < 50:
                    continue
                bench = float(h["ret_next"].mean())   # 基准 = 该口径自身可交易池等权
                k = max(1, int(len(h) * 0.10))
                top = h.nlargest(k, "pred")
                rt = top["ret_next"].values
                gross = float(rt.mean())
                if u == "exST_lock":
                    m = (top["onedn_n"] & top["ret_next2"].notna()).values
                    if m.any():
                        rt = np.where(m, top["ret_next2"].values, rt)
                        gross = float(rt.mean())
                lu = top["is_lu_D"].values.astype(bool)   # 打分日已封板(买不到)
                A[u]["rows"].append({"date": int(d), "bench": bench, "gross": gross,
                                     "n_lu": int(lu.sum()), "sum_lu": float(rt[lu].sum()),
                                     "n_non": int((~lu).sum()), "sum_non": float(rt[~lu].sum()),
                                     "top": set(top["ts_code"])})

        # ---------- B: 打板池叠加收益分 ----------
        for d, gd in te.groupby("date"):
            gd = gd.dropna(subset=["ret_next"])
            c = gd[~gd["bad_name"] & ~gd["is_bj"] & ~gd["is_lu_D"]]
            if len(c) < 120:
                continue
            rr = gd["ret_next"]

            def rec(sub):
                if len(sub) == 0:
                    return None
                r = rr.loc[sub.index]
                return {"n": len(sub), "ret": float(r.mean()),
                        "win": float((r > 0).mean()), "lim": float((r >= 0.099).mean())}

            b30 = c.nlargest(N_BOARD, "proba")
            b100 = c.nlargest(100, "proba")
            variants = {
                "cls_top30": b30,
                "cls30_ret10": b30.nlargest(max(1, len(b30) // 3), "pred"),
                "cls100_ret30": b100.nlargest(N_BOARD, "pred"),
                "cls30_hi15": b30.nlargest(max(1, len(b30) // 2), "pred"),
                "cls30_lo15": b30.nsmallest(max(1, len(b30) // 2), "pred"),
            }
            for k, sub in variants.items():
                r = rec(sub)
                if r:
                    B[k].append(r)
        del tr, te, mc, mr
        nfold += 1
        if nfold % 10 == 0:
            print(f"  fold {nfold} ...")
    print(f"folds: {nfold}")

    # ---------------- 汇总 A ----------------
    outA = {}
    for u in UNI:
        rows = sorted(A[u]["rows"], key=lambda x: x["date"])
        g = np.array([r["gross"] for r in rows])
        b = np.array([r["bench"] for r in rows])
        prev, turns = None, []
        for r in rows:
            t = np.nan if prev is None else len(r["top"] - prev) / len(r["top"])
            prev = r["top"]
            turns.append(t if t == t else 0.0)
        t = np.array(turns)
        rec = {"n_days": len(g), "gross_daily": float(g.mean()),
               "bench_daily": float(b.mean()), "excess_daily": float(g.mean() - b.mean()),
               "turnover_daily": float(t.mean()), "gross_annual": float(g.mean() * 242),
               "net": {}}
        n_lu = sum(r["n_lu"] for r in rows); s_lu = sum(r["sum_lu"] for r in rows)
        n_no = sum(r["n_non"] for r in rows); s_no = sum(r["sum_non"] for r in rows)
        rec["lu_share"] = n_lu / (n_lu + n_no) if (n_lu + n_no) else 0.0
        rec["lu_ret"] = (s_lu / n_lu) if n_lu else None          # 打分日已封板子集收益
        rec["nonlu_ret"] = (s_no / n_no) if n_no else None       # 可成交子集收益
        for cst in COSTS:
            net = g - t * (2 * cst + STAMP)
            rec["net"][f"{cst*10000:.0f}bp"] = {
                "net_daily": float(net.mean()), "net_annual": float(net.mean() * 242),
                "net_cum": cum(net), "pct_pos": float((net > 0).mean())}
        outA[u] = rec
        v = rec["net"]["5bp"]
        print(f"[A:{u:10s}] 天 {rec['n_days']} 毛 {rec['gross_daily']*100:+.3f}%/日 "
              f"(基准 {rec['bench_daily']*100:+.3f}%) 换手 {rec['turnover_daily']*100:.1f}% "
              f"净5bp {v['net_daily']*100:+.3f}%/日 ({v['net_annual']*100:+.1f}%/年) 胜率 {v['pct_pos']*100:.0f}%")

    # ---------------- 汇总 B ----------------
    LBL = {"cls_top30": "纯打板池 cls top30(对照)", "cls30_ret10": "cls top30 内按收益分取 top10",
           "cls100_ret30": "cls top100 内按收益分取 top30", "cls30_hi15": "cls top30 内收益分高半",
           "cls30_lo15": "cls top30 内收益分低半"}
    outB = {}
    for k in B_keys:
        arr = B[k]
        if not arr:
            continue
        n = np.array([a["n"] for a in arr]); r = np.array([a["ret"] for a in arr])
        w = np.array([a["win"] for a in arr]); lm = np.array([a["lim"] for a in arr])
        outB[k] = {"n_days": len(arr), "avg_n": float(n.mean()), "mean_ret": float(r.mean()),
                   "win_rate": float(w.mean()), "limit_rate": float(lm.mean()),
                   "ret_annual": float(r.mean() * 242)}
        print(f"[B:{k:13s}] 天 {len(arr)} 均{outB[k]['avg_n']:.0f}只 次日收益 {r.mean()*100:+.3f}% "
              f"胜率 {w.mean()*100:.1f}% 涨停率 {lm.mean()*100:.2f}%")

    with open(os.path.join(OUT, "dsh_nextday_limitup_exec_board.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": {"folds": nfold, "train_days": TRAIN_DAYS, "test_days": TEST_DAYS,
                            "costs": COSTS, "stamp": STAMP, "feats": list(M.FEATS)},
                   "A_tradability": outA, "B_board_overlay": outB, "B_labels": LBL},
                  f, ensure_ascii=False, indent=2)

    # ---------------- 报告 ----------------
    UNI_CN = {"base": "全市场(现口径)", "exST": "剔ST/退市/北交所",
              "exST_buy": "+剔T日封板(买入侧可成交)",
              "exST_lock": "+处理T+1一字跌停(卖出延后)"}
    L = ["# 涨停线 · A可成交性折损 + B打板池二次排序\n",
         "同一套 walk-forward fold / 同一 15 维特征；cls 出打板概率，reg_rank 出收益分。",
         "净收益 = 毛收益 − 换手 ×（2×单边成本 + 卖出印花税0.05%）。",
         "数据来源：本机全A面板/通达信本地数据。不构成投资建议。\n",
         "## A. reg_rank 多头腿（pred 最高10%）可成交性折损\n",
         "| 口径 | 天数 | 毛收益/日 | 基准/日 | 换手/日 | 净@5bp/日 | 净年化 | 日胜率 |",
         "|---|---|---|---|---|---|---|---|"]
    for u in UNI:
        r = outA[u]; v = r["net"]["5bp"]
        L.append(f"| {UNI_CN[u]} | {r['n_days']} | {r['gross_daily']*100:+.3f}% | "
                 f"{r['bench_daily']*100:+.3f}% | {r['turnover_daily']*100:.1f}% | "
                 f"{v['net_daily']*100:+.3f}% | {v['net_annual']*100:+.1f}% | {v['pct_pos']*100:.0f}% |")
    L += ["", "### A 明细：各档成本后\n",
          "| 口径 | 净@2bp/日 | 净@5bp/日 | 净@10bp/日 | 净年化@5bp |", "|---|---|---|---|---|"]
    for u in UNI:
        n = outA[u]["net"]
        L.append(f"| {UNI_CN[u]} | {n['2bp']['net_daily']*100:+.3f}% | {n['5bp']['net_daily']*100:+.3f}% | "
                 f"{n['10bp']['net_daily']*100:+.3f}% | {n['5bp']['net_annual']*100:+.1f}% |")
    L += ["", "### A 折损来源分解：打分日「已封板(买不到)」子集\n",
          "| 口径 | 已封板占多头比 | 已封板子集次日收益 | 可成交子集次日收益 | 全多头毛收益 |",
          "|---|---|---|---|---|"]
    for u in UNI:
        r = outA[u]
        lu = f"{r['lu_ret']*100:+.3f}%" if r["lu_ret"] is not None else "—"
        no = f"{r['nonlu_ret']*100:+.3f}%" if r["nonlu_ret"] is not None else "—"
        L.append(f"| {UNI_CN[u]} | {r['lu_share']*100:.1f}% | {lu} | {no} | {r['gross_daily']*100:+.3f}% |")
    gb = outA["base"]["gross_daily"]; ge = outA["exST_lock"]["gross_daily"]
    nb = outA["base"]["net"]["5bp"]["net_daily"]; ne = outA["exST_lock"]["net"]["5bp"]["net_daily"]
    L += ["", f"**折损量化**：毛收益/日 {gb*100:+.3f}% → {ge*100:+.3f}%（保留 {ge/gb*100:.0f}%）；"
              f"净收益/日@5bp {nb*100:+.3f}% → {ne*100:+.3f}%（保留 {ne/nb*100:.0f}%）。",
          "（保留比例 >100% 表示过滤反而提升，通常因剔除了拖累样本。）",
          "", "## B. reg_rank 收益分叠加打板池\n",
          "| 组合 | 天数 | 均只数 | 次日平均收益 | 收涨胜率 | 涨停率 |", "|---|---|---|---|---|---|"]
    for k in B_keys:
        if k not in outB:
            continue
        b = outB[k]
        L.append(f"| {LBL[k]} | {b['n_days']} | {b['avg_n']:.0f} | {b['mean_ret']*100:+.3f}% | "
                 f"{b['win_rate']*100:.1f}% | {b['limit_rate']*100:.2f}% |")
    if "cls_top30" in outB and "cls30_ret10" in outB:
        d0 = outB["cls_top30"]["mean_ret"]; d1 = outB["cls30_ret10"]["mean_ret"]
        L += ["", f"**叠加效果**：纯打板池次日 {d0*100:+.3f}% → 叠加收益分后 {d1*100:+.3f}%"
                  f"（{'拉正 ✓' if d1 > 0 and d0 < 0 else '改善 +' if d1 > d0 else '未改善'}）。"]
    if "cls30_hi15" in outB and "cls30_lo15" in outB:
        hi = outB["cls30_hi15"]["mean_ret"]; lo = outB["cls30_lo15"]["mean_ret"]
        L += [f"**池内分化**：cls top30 内，收益分高半 {hi*100:+.3f}% vs 低半 {lo*100:+.3f}%"
              f"（差 {(hi-lo)*100:+.3f}pp）。"]
    L += ["", "## 局限",
          "- T 日收盘口径买入/卖出，成本仅含佣金滑点与印花税，未含冲击成本。",
          "- 一字跌停样本按收益延后至 T+2 近似，未建模资金占用与后续滚动影响。",
          "- 涨跌停幅度按板块近似(ST 5%/创业科创 20%/北交所 30%)，四舍五入价差未逐笔复算。",
          "- audit-only，不改主链、不产生交易指令；观察池属并行研究模块(PAPER_ONLY)。",
          "- 数据来源：通达信本地数据 / 本机全A面板；不构成投资建议。"]
    with open(os.path.join(OUT, "dsh_nextday_limitup_exec_board.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print("\n已写: output/dsh_nextday_limitup_exec_board.md / .json")


if __name__ == "__main__":
    main()
