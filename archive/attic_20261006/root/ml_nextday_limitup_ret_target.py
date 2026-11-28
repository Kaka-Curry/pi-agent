#!/usr/bin/env python3
"""收益导向版本：预测目标从"次日涨停(二分类)"改为"次日收益"，检验 Rank-IC 能否翻正。
audit-only —— 不改动 ml_nextday_limitup.py 主链。

四配置（同一套 walk-forward fold，同一 15 维特征，仅换标签/目标函数）:
  cls       : LGBMClassifier, y = 次日是否涨停(ret_next>=0.099)        ← 现网口径(基线)
  reg       : LGBMRegressor,  y = 次日收益 ret_next (原始)
  reg_ex    : LGBMRegressor,  y = 次日收益 - 当日截面均值 (去掉市场beta)
  reg_rank  : LGBMRegressor,  y = 次日收益的当日截面 rank 分位 (最接近"排序"目标)

评估:
  IC_d = 逐日横截面 Spearman(pred, ret_next) -> mean IC / ICIR / t   (非重叠)
  十分位(日内 qcut 后跨日累加): 平均收益 / 涨停率 / 平均 ret_5d
  >>> 关键诊断: D10 的 ret_5d 均值 vs D1 —— 若 D10 更低, 说明学到的是"反转"(买弱票),
      而非"动量"(选强票)。IC 翻正但买弱票 = 不可用于打板/追强。

输出: output/dsh_nextday_limitup_ret_target.md / .json
数据来源: 本机全A面板/通达信本地数据。不构成投资建议。
"""
import os, json
import numpy as np, pandas as pd
import lightgbm as lgb
from scipy.stats import spearmanr
import ml_nextday_limitup as M

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "output")
TRAIN_DAYS, TEST_DAYS = 63, 21
CONFIGS = ["cls", "reg", "reg_ex", "reg_rank"]
LABEL = {  # 中文名
    "cls": "二分类·次日涨停(基线)",
    "reg": "回归·次日收益(原始)",
    "reg_ex": "回归·次日超额收益",
    "reg_rank": "回归·次日收益截面rank",
}
PARAMS = dict(n_estimators=300, learning_rate=0.05, num_leaves=31, max_depth=-1,
              subsample=0.8, colsample_bytree=0.8, random_state=42, verbose=-1)


def make_y(tr, kind):
    if kind == "cls":
        return tr["label"].values.astype(int)
    if kind == "reg":
        return tr["ret_next"].values
    g = tr.groupby("date")["ret_next"]
    if kind == "reg_ex":
        return (tr["ret_next"] - g.transform("mean")).values
    if kind == "reg_rank":
        return g.rank(pct=True).values
    raise ValueError(kind)


def new_dec():
    return {q: {"n": 0, "sum_ret": 0.0, "n_limit": 0, "sum_ret5": 0.0, "n_ret5": 0}
            for q in range(10)}


def acc_deciles(d, dec):
    d = d.dropna(subset=["ret"])
    if d.empty:
        return
    d = d.copy()
    d["q"] = d.groupby("date")["pred"].transform(
        lambda s: pd.qcut(s.rank(method="first"), 10, labels=False))
    for q, g in d.groupby("q"):
        k = int(q)
        dec[k]["n"] += len(g)
        dec[k]["sum_ret"] += float(g["ret"].sum())
        dec[k]["n_limit"] += int((g["ret"] >= 0.099).sum())
        rr = g["ret5"].dropna()
        dec[k]["sum_ret5"] += float(rr.sum())
        dec[k]["n_ret5"] += int(len(rr))


def main():
    print("构建数据集(全市场)...")
    df = M.build_dataset()
    df = df.sort_values(["ts_code", "date"])
    df["ret_next"] = df.groupby("ts_code", sort=False)["ret_1d"].shift(-1)
    keep = ["ts_code", "date", "label", "ret_next", "ret_5d", "ret_1d", "amount_ratio"] + list(M.FEATS)
    keep = list(dict.fromkeys(keep))
    df = df[keep].reset_index(drop=True)
    print(f"样本 {len(df)} | 日期 {df['date'].nunique()}")

    dates = np.sort(df["date"].unique())
    ics = {k: [] for k in CONFIGS}
    decs = {k: new_dec() for k in CONFIGS}
    ic_year = {k: {} for k in CONFIGS}
    nfold = 0
    for i in range(TRAIN_DAYS, len(dates) - TEST_DAYS + 1, TEST_DAYS):
        tr_end = dates[i - 1]
        te_end = dates[min(i + TEST_DAYS - 1, len(dates) - 1)]
        lo = dates[max(0, i - TRAIN_DAYS)]
        tr = df[(df["date"] <= tr_end) & (df["date"] >= lo)].dropna(subset=["ret_next"])
        te = df[(df["date"] > tr_end) & (df["date"] <= te_end)]
        if len(tr) < 2000 or len(te) < 200:
            continue
        Xtr, Xte = tr[M.FEATS].values, te[M.FEATS].values
        for kind in CONFIGS:
            y = make_y(tr, kind)
            if kind == "cls":
                pos = int((y == 1).sum()); neg = int((y == 0).sum())
                kw = dict(PARAMS); kw["scale_pos_weight"] = neg / pos if pos > 0 else 1
                m = lgb.LGBMClassifier(**kw)
            else:
                m = lgb.LGBMRegressor(**PARAMS)
            m.fit(Xtr, y)
            pred = (m.predict_proba(Xte)[:, 1] if kind == "cls" else m.predict(Xte))
            d = pd.DataFrame({"date": te["date"].values, "pred": pred,
                              "ret": te["ret_next"].values, "ret5": te["ret_5d"].values})
            for dd, g in d.groupby("date"):
                g = g.dropna(subset=["ret"])
                if len(g) < 100:
                    continue
                ic = spearmanr(g["pred"], g["ret"]).correlation
                if ic == ic:
                    ics[kind].append(float(ic))
                    ic_year[kind].setdefault(int(dd) // 10000, []).append(float(ic))
            acc_deciles(d, decs[kind])
            del m, pred, d
        del tr, te
        nfold += 1
        if nfold % 10 == 0:
            print(f"  fold {nfold} ...")
    print(f"folds: {nfold}")

    def stats(a):
        a = np.array(a); n = len(a)
        m, s = float(a.mean()), float(a.std(ddof=1))
        return {"n_days": n, "ic": m, "ic_std": s, "icir": m / s if s else np.nan,
                "t": m / (s / np.sqrt(n)) if s else np.nan,
                "pct_pos": float((a > 0).mean()), "median_ic": float(np.median(a))}

    res, out = {}, {}
    for k in CONFIGS:
        s = stats(ics[k])
        dec = []
        for q in range(10):
            v = decs[k][q]
            dec.append({"decile": q + 1, "n": v["n"],
                        "mean_ret": v["sum_ret"] / v["n"] if v["n"] else None,
                        "limit_rate": v["n_limit"] / v["n"] if v["n"] else None,
                        "mean_ret5": v["sum_ret5"] / v["n_ret5"] if v["n_ret5"] else None})
        yr = {y: stats(v) for y, v in sorted(ic_year[k].items())}
        res[k] = s
        out[k] = {"name": LABEL[k], "ic": s, "deciles": dec,
                  "by_year": {str(y): v for y, v in yr.items()}}
        print(f"[{k:9s}] IC={s['ic']:+.4f} ICIR={s['icir']:+.3f} t={s['t']:+.2f} "
              f"IC>0={s['pct_pos']*100:.1f}% | D1ret={dec[0]['mean_ret']*100:+.3f}% "
              f"D10ret={dec[9]['mean_ret']*100:+.3f}% | D1ret5={dec[0]['mean_ret5']*100:+.1f}% "
              f"D10ret5={dec[9]['mean_ret5']*100:+.1f}%")

    with open(os.path.join(OUT, "dsh_nextday_limitup_ret_target.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": {"folds": nfold, "train_days": TRAIN_DAYS, "test_days": TEST_DAYS,
                            "feats": list(M.FEATS)}, "configs": out}, f,
                  ensure_ascii=False, indent=2)

    L = ["# 涨停模型 · 收益导向版本对照（Rank-IC 能否翻正）\n",
         "同一套 walk-forward fold / 同一 15 维特征，仅换标签与目标函数。",
         "口径：逐日横截面 Spearman(pred, 次日收益)，非重叠。",
         "数据来源：本机全A面板/通达信本地数据。不构成投资建议。\n",
         "## 一、IC 对照\n", "| 配置 | IC | 中位IC | ICIR | t | IC>0 | 结论 |", "|---|---|---|---|---|---|---|"]
    for k in CONFIGS:
        s = res[k]
        verdict = "翻正" if s["ic"] > 0 else "仍为负"
        L.append(f"| {LABEL[k]} | {s['ic']:+.4f} | {s['median_ic']:+.4f} | {s['icir']:+.3f} | "
                 f"{s['t']:+.2f} | {s['pct_pos']*100:.1f}% | {verdict} |")
    L += ["", "## 二、分年 IC\n", "| 配置 | " + " | ".join(y for y in sorted(out['cls']['by_year'])) + " |",
          "|---|" + "---|" * len(out["cls"]["by_year"])]
    for k in CONFIGS:
        cells = " | ".join(f"{out[k]['by_year'][y]['ic']:+.4f}"
                           for y in sorted(out[k]["by_year"]))
        L.append(f"| {LABEL[k]} | {cells} |")
    L += ["", "## 三、十分位诊断（日内分组后跨日累加）\n"]
    for k in CONFIGS:
        L += [f"### {LABEL[k]}", "| 分位 | 样本 | 次日平均收益 | 次日涨停率 | 组合平均 ret_5d |",
              "|---|---|---|---|---|"]
        for d in out[k]["deciles"]:
            L.append(f"| D{d['decile']} | {d['n']} | {d['mean_ret']*100:+.3f}% | "
                     f"{d['limit_rate']*100:.2f}% | {d['mean_ret5']*100:+.1f}% |")
        L.append("")
    L += ["## 四、动量/反转诊断（关键）\n",
          "若 D10 的 ret_5d 均值 **低于** D1 → 模型在买「弱票」，学到的是**反转**，",
          "此时 IC 翻正也不适用于追强/打板；若 D10 高于 D1 → 才是**动量**选强。\n",
          "| 配置 | D1 平均ret_5d | D10 平均ret_5d | 方向 |", "|---|---|---|---|"]
    for k in CONFIGS:
        d1 = out[k]["deciles"][0]["mean_ret5"] * 100
        d10 = out[k]["deciles"][9]["mean_ret5"] * 100
        L.append(f"| {LABEL[k]} | {d1:+.1f}% | {d10:+.1f}% | "
                 f"{'动量(选强)' if d10 > d1 else '反转(买弱)'} |")
    L += ["", "## 局限",
          "- 训练集边界处标签含 1 日前瞻重叠（与原模型 walk_forward 一致，为可比性保留）。",
          "- 收盘口径、未计交易成本/滑点；A股不可做空，仅多头腿有意义。",
          "- IC 衡量排序，不等于可实现收益；本实验为 audit-only，不改主链、不产生交易指令。",
          "- 数据来源：通达信本地数据 / 本机全A面板；不构成投资建议。"]
    with open(os.path.join(OUT, "dsh_nextday_limitup_ret_target.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print("\n已写: output/dsh_nextday_limitup_ret_target.md / .json")


if __name__ == "__main__":
    main()
