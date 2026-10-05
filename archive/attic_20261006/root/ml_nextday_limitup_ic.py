#!/usr/bin/env python3
"""盘前涨停模型 · Rank-IC 与 IC t 值评估（audit-only）

问题: 模型复合打分(proba)对次日收益的排序能力有多强? 显著性如何?

口径:
  IC_d  = Spearman( proba , ret_{t+1} )  在 T 日横截面上
  非重叠: 每个交易日一个横截面, 预测紧邻下一交易日收益 -> IC 序列无重叠, 标准 t 有效
  IC    = mean(IC_d)
  ICIR  = mean / std
  t     = mean / (std / sqrt(N_days))
  主指标 = 逐日横截面 IC 均值(与业界 factor IC 同口径)

对照: 单因子 IC (daily_model_ic 曾测得全A 6 因子 |IC| 0.019~0.045, 为负=反转);
      本模型目标为"次日涨停(极端右尾)", 属动量方向。

输出: output/dsh_nextday_limitup_ic.md / .json
定位: audit-only, 不改主链、不下单。数据来源本机全A面板/通达信本地数据。不构成投资建议。
"""
import os, json
import numpy as np, pandas as pd
import lightgbm as lgb
from scipy.stats import spearmanr
import ml_nextday_limitup as M

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "output")
TRAIN_DAYS, TEST_DAYS = 63, 21


def collect():
    print("构建数据集(全市场)...")
    df = M.build_dataset()
    df = df.sort_values(["ts_code", "date"])
    df["ret_next"] = df.groupby("ts_code", sort=False)["ret_1d"].shift(-1)
    keep = ["ts_code", "date", "label", "ret_next"] + list(M.FEATS)
    df = df[keep].reset_index(drop=True)
    print(f"样本 {len(df)} | 日期 {df['date'].nunique()}")

    dates = np.sort(df["date"].unique())
    recs, nfold = [], 0
    for i in range(TRAIN_DAYS, len(dates) - TEST_DAYS + 1, TEST_DAYS):
        tr_end = dates[i - 1]
        te_end = dates[min(i + TEST_DAYS - 1, len(dates) - 1)]
        lo = dates[max(0, i - TRAIN_DAYS)]
        tr = df[(df["date"] <= tr_end) & (df["date"] >= lo)]
        te = df[(df["date"] > tr_end) & (df["date"] <= te_end)]
        if len(tr) < 2000 or len(te) < 200:
            continue
        pos = int((tr["label"] == 1).sum()); neg = int((tr["label"] == 0).sum())
        spw = neg / pos if pos > 0 else 1
        m = lgb.LGBMClassifier(n_estimators=300, learning_rate=0.05, num_leaves=31,
                               max_depth=-1, subsample=0.8, colsample_bytree=0.8,
                               scale_pos_weight=spw, random_state=42, verbose=-1)
        m.fit(tr[M.FEATS].values, tr["label"].values)
        pr = m.predict_proba(te[M.FEATS].values)[:, 1]
        recs.append(pd.DataFrame({"date": te["date"].values, "proba": pr,
                                  "ret_next": te["ret_next"].values}))
        nfold += 1
        del tr, te, m
        if nfold % 10 == 0:
            print(f"  fold {nfold} ...")
    print(f"folds: {nfold}")
    return pd.concat(recs, ignore_index=True)


def ic_stats(R, min_n=100):
    ics = []
    for d, g in R.groupby("date"):
        g = g.dropna(subset=["proba", "ret_next"])
        if len(g) < min_n:
            continue
        ic = spearmanr(g["proba"], g["ret_next"]).correlation
        if ic == ic:
            ics.append(float(ic))
    a = np.array(ics)
    n = len(a)
    mean, std = float(a.mean()), float(a.std(ddof=1))
    return {
        "n_days": n, "ic": mean, "ic_std": std,
        "icir": mean / std if std else np.nan,
        "t": mean / (std / np.sqrt(n)) if std else np.nan,
        "pct_pos": float((a > 0).mean()),
        "pct_gt_002": float((np.abs(a) > 0.02).mean()),
        "median_ic": float(np.median(a)),
    }, a


def main():
    R = collect()
    R["year"] = (R["date"] // 10000).astype(int)
    overall, arr = ic_stats(R)
    by_year = {}
    for y, g in R.groupby("year"):
        s, _ = ic_stats(g)
        by_year[int(y)] = s

    # 分组收益单调性 (按 proba 十分位)
    dec = []
    R2 = R.dropna(subset=["ret_next"]).copy()
    R2["q"] = R2.groupby("date")["proba"].transform(
        lambda s: pd.qcut(s.rank(method="first"), 10, labels=False))
    for q, g in R2.groupby("q"):
        dec.append({"decile": int(q) + 1, "mean_ret": float(g["ret_next"].mean()),
                    "limit_rate": float((g["ret_next"] >= 0.099).mean()), "n": int(len(g))})

    out = {"overall": overall, "by_year": by_year, "deciles": dec}
    with open(os.path.join(OUT, "dsh_nextday_limitup_ic.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    L = ["# 盘前涨停模型 · Rank-IC 与 IC t 值\n",
         "口径：逐日横截面 Spearman(proba, 次日收益)，非重叠。数据来源：本机全A面板/通达信本地数据。不构成投资建议。\n",
         "## 总体\n", "| 指标 | 数值 |", "|---|---|",
         f"| 有效交易日 N | {overall['n_days']} |",
         f"| **IC 均值** | **{overall['ic']:.4f}** |",
         f"| IC 中位数 | {overall['median_ic']:.4f} |",
         f"| IC 标准差 | {overall['ic_std']:.4f} |",
         f"| ICIR | {overall['icir']:.3f} |",
         f"| **t 值** | **{overall['t']:.2f}** |",
         f"| IC>0 占比 | {overall['pct_pos']*100:.1f}% |",
         f"| \\|IC\\|>0.02 占比 | {overall['pct_gt_002']*100:.1f}% |", "",
         "## 分年\n", "| 年份 | N | IC | ICIR | t | IC>0 |", "|---|---|---|---|---|---|"]
    for y, s in sorted(by_year.items()):
        L.append(f"| {y} | {s['n_days']} | {s['ic']:.4f} | {s['icir']:.3f} | "
                 f"{s['t']:.2f} | {s['pct_pos']*100:.0f}% |")
    L += ["", "## 分组收益单调性（proba 十分位）\n",
          "| 分位 | 样本 | 次日平均收益 | 次日涨停率 |", "|---|---|---|---|"]
    for d in sorted(dec, key=lambda x: x["decile"]):
        L.append(f"| D{d['decile']} | {d['n']} | {d['mean_ret']*100:+.3f}% | {d['limit_rate']*100:.2f}% |")
    with open(os.path.join(OUT, "dsh_nextday_limitup_ic.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))

    print("\n=== 总体 ===")
    for k, v in overall.items():
        print(f"  {k}: {v}")
    print("=== 分年 ===")
    for y, s in sorted(by_year.items()):
        print(f"  {y}: IC={s['ic']:.4f} ICIR={s['icir']:.3f} t={s['t']:.2f} N={s['n_days']}")
    print("=== 十分位 ===")
    for d in sorted(dec, key=lambda x: x["decile"]):
        print(f"  D{d['decile']}: ret={d['mean_ret']*100:+.3f}% limit={d['limit_rate']*100:.2f}%")


if __name__ == "__main__":
    main()
