#!/usr/bin/env python3
"""reg_rank(收益导向) 多头腿的换手与成本敏感性 —— 决定 IC 翻正是否可交易。audit-only

只跑 reg_rank 一个配置（LGBMRegressor, y = 次日收益的当日截面 rank）。
逐日取 pred 最高的 10% 为多头组合，计算:
  毛收益/日、市场等权基准/日、日换手率(成分替换比例)
  净收益 = 毛收益 - 换手 x (2 x 单边佣金滑点 + 卖出印花税 0.05%)
两种股票池: 全市场 / 剔除低价(close<2)与当日成交额最低20%(流动性)

输出: output/dsh_nextday_limitup_ret_cost.md / .json
数据来源: 本机全A面板/通达信本地数据。不构成投资建议。
"""
import os, json
import numpy as np, pandas as pd
import lightgbm as lgb
import ml_nextday_limitup as M

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "output")
TRAIN_DAYS, TEST_DAYS = 63, 21
STAMP = 0.0005  # 卖出印花税
PARAMS = dict(n_estimators=300, learning_rate=0.05, num_leaves=31, max_depth=-1,
              subsample=0.8, colsample_bytree=0.8, random_state=42, verbose=-1)
COSTS = [0.0002, 0.0005, 0.0010]


def main():
    print("构建数据集(全市场)...")
    df = M.build_dataset()
    df = df.sort_values(["ts_code", "date"])
    df["ret_next"] = df.groupby("ts_code", sort=False)["ret_1d"].shift(-1)
    keep = ["ts_code", "date", "ret_next", "close", "amount"] + list(M.FEATS)
    df = df[list(dict.fromkeys(keep))].reset_index(drop=True)
    dates = np.sort(df["date"].unique())

    acc = {u: {"gross": [], "bench": [], "turn": [], "days": []}
           for u in ("all", "liq")}
    prev = {"all": None, "liq": None}

    nfold = 0
    for i in range(TRAIN_DAYS, len(dates) - TEST_DAYS + 1, TEST_DAYS):
        tr_end = dates[i - 1]
        te_end = dates[min(i + TEST_DAYS - 1, len(dates) - 1)]
        lo = dates[max(0, i - TRAIN_DAYS)]
        tr = df[(df["date"] <= tr_end) & (df["date"] >= lo)].dropna(subset=["ret_next"])
        te = df[(df["date"] > tr_end) & (df["date"] <= te_end)]
        if len(tr) < 2000 or len(te) < 200:
            continue
        y = tr.groupby("date")["ret_next"].rank(pct=True).values
        m = lgb.LGBMRegressor(**PARAMS)
        m.fit(tr[M.FEATS].values, y)
        te = te.copy()
        te["pred"] = m.predict(te[M.FEATS].values)
        for d, g in te.groupby("date"):
            g = g.dropna(subset=["ret_next"])
            if len(g) < 100:
                continue
            bench = float(g["ret_next"].mean())
            for u in ("all", "liq"):
                h = g
                if u == "liq":
                    q20 = g["amount"].quantile(0.2)
                    h = g[(g["close"] >= 2) & (g["amount"] >= q20)]
                if len(h) < 50:
                    continue
                k = max(1, int(len(h) * 0.10))
                top = set(h.nlargest(k, "pred")["ts_code"])
                gross = float(h[h["ts_code"].isin(top)]["ret_next"].mean())
                t = np.nan if prev[u] is None else len(top - prev[u]) / len(top)
                prev[u] = top
                acc[u]["gross"].append(gross)
                acc[u]["bench"].append(bench)
                acc[u]["turn"].append(t if t == t else 0.0)
                acc[u]["days"].append(int(d))
        del tr, te, m
        nfold += 1
        if nfold % 10 == 0:
            print(f"  fold {nfold} ...")
    print(f"folds: {nfold}")

    def cum(x):
        return float(np.prod(1 + np.array(x)) - 1)

    out = {}
    for u in ("all", "liq"):
        a = acc[u]
        g = np.array(a["gross"]); b = np.array(a["bench"]); t = np.array(a["turn"])
        n = len(g)
        rec = {"n_days": n, "gross_daily": float(g.mean()), "bench_daily": float(b.mean()),
               "excess_daily": float(g.mean() - b.mean()), "turnover_daily": float(t.mean()),
               "gross_cum": cum(g), "gross_annual": float(g.mean() * 242),
               "net": {}}
        for c in COSTS:
            cost = t * (2 * c + STAMP)
            net = g - cost
            rec["net"][f"{c*10000:.0f}bp"] = {
                "cost_daily": float(cost.mean()), "net_daily": float(net.mean()),
                "net_annual": float(net.mean() * 242), "net_cum": cum(net),
                "pct_pos": float((net > 0).mean())}
        out[u] = rec
        print(f"\n[{u}] 天数 {n} | 毛收益/日 {g.mean()*100:+.3f}% | 基准/日 {b.mean()*100:+.3f}% "
              f"| 换手/日 {t.mean()*100:.1f}%")
        for c in COSTS:
            v = rec["net"][f"{c*10000:.0f}bp"]
            print(f"   单边{c*10000:.0f}bp: 成本/日 {v['cost_daily']*100:.3f}% "
                  f"-> 净 {v['net_daily']*100:+.3f}%/日 ({v['net_annual']*100:+.1f}%/年) "
                  f"日胜率 {v['pct_pos']*100:.0f}%")

    with open(os.path.join(OUT, "dsh_nextday_limitup_ret_cost.json"), "w", encoding="utf-8") as f:
        json.dump({"params": PARAMS, "stamp": STAMP, "costs": COSTS, "universes": out},
                  f, ensure_ascii=False, indent=2)

    L = ["# reg_rank 多头腿 · 换手与成本敏感性\n",
         "配置：LGBMRegressor, y = 次日收益当日截面 rank；多头 = 每日 pred 最高 10%。",
         "净收益 = 毛收益 − 换手 ×（2×单边佣金滑点 + 卖出印花税 0.05%）。",
         "数据来源：本机全A面板/通达信本地数据。不构成投资建议。\n"]
    for u, nm in (("all", "全市场"), ("liq", "剔除低价(<2元)与低流动性(当日额后20%)")):
        r = out[u]
        L += [f"## {nm}\n", "| 指标 | 数值 |", "|---|---|",
              f"| 交易日数 | {r['n_days']} |",
              f"| 毛收益/日 | {r['gross_daily']*100:+.3f}% |",
              f"| 市场等权基准/日 | {r['bench_daily']*100:+.3f}% |",
              f"| **超额/日** | **{r['excess_daily']*100:+.3f}%** |",
              f"| **日换手率** | **{r['turnover_daily']*100:.1f}%** |",
              f"| 年化(毛,无成本) | {r['gross_annual']*100:+.1f}% |", "",
              "| 单边成本 | 成本/日 | 净收益/日 | 净年化 | 日胜率 |", "|---|---|---|---|---|"]
        for c in COSTS:
            v = r["net"][f"{c*10000:.0f}bp"]
            L.append(f"| {c*10000:.0f}bp | {v['cost_daily']*100:.3f}% | {v['net_daily']*100:+.3f}% | "
                     f"{v['net_annual']*100:+.1f}% | {v['pct_pos']*100:.0f}% |")
        L.append("")
    L += ["## 局限",
          "- 收盘口径、日频调仓，仅多头腿（A股不可做空）。",
          "- 换手按成分集合替换比例估算，未含冲击成本；实盘冲击通常高于假设。",
          "- 涨停/跌停日无法成交的样本未剔除，实际可交易性更差。",
          "- audit-only，不改主链、不产生交易指令；不构成投资建议。"]
    with open(os.path.join(OUT, "dsh_nextday_limitup_ret_cost.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print("\n已写: output/dsh_nextday_limitup_ret_cost.md / .json")


if __name__ == "__main__":
    main()
