# -*- coding: utf-8 -*-
"""只读审计: 新落盘 tail_buy 部署模型的真样本外表现（按日口径）。

背景
----
ml_tail_buy.py 的 evaluate() 在 concat 后的全样本上 nlargest → 跨 fold/跨日
的 proba 尺度不可比，TopN 命中率被尺度最高的那一折垄断（与 2026-09-26 在
ml_limit_upside / ml_nextday_limitup 修的缺陷②同源）。日志里
"Top10 命中率 90.0% / 净均 +2.685%" 属失真值。

本脚本不训练、不落盘任何模型，只做一件事：
  用刚重训好的部署模型（= 末 fold 模型，训练数据 ≤ 20260904），
  在其天然样本外窗口（> 20260904）上，按 **逐日** 口径算 TopN 净收益，
  并给出同期等权基线，看模型到底有没有超额。

用法: ./.venv/bin/python audit_tail_buy_oos_20260927.py
"""
import os
import sys
import json
import numpy as np
import pandas as pd
import joblib
from scipy.stats import spearmanr

ROOT = "/Users/kaka/stock 0518/adaptive_factor_search"
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import ml_tail_buy as M  # noqa: E402

COST = M.COST
OUT_JSON = os.path.join(ROOT, "output", "audit_tail_buy_oos_20260927.json")


def tstat(x):
    x = np.asarray(x, dtype=float)
    if len(x) < 2 or x.std(ddof=1) == 0:
        return float("nan")
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))


def main():
    print("构建数据集(与训练完全同源, 保证口径一致)...", flush=True)
    df = M.build_dataset("open")

    mp = os.path.join(ROOT, "output", "models", "shap_lgbm_tail_buy.joblib")
    model = joblib.load(mp)
    tr_end = 20260904  # 末 fold 的 tr_end（见重训日志 [分类] 折 51 tr_end=20260904）

    te = df[df["date"] > tr_end].copy()
    # 注意: build_dataset 只 dropna(label)+FEATS, 末日的 tail_ret 为 NaN
    # （无 t+1 开盘价）而 label 记 0；评估若不过滤会让末日变 nan 并污染池化口径。
    n_raw = len(te)
    te = te[te["tail_ret"].notna()].copy()
    if n_raw != len(te):
        print(f"[口径修正] 剔除 tail_ret 为 NaN 的 {n_raw - len(te)} 行（末日无 t+1 开盘价）",
              flush=True)
    days = sorted(te["date"].unique())
    print(f"部署模型: {os.path.basename(mp)} (mtime "
          f"{pd.Timestamp(os.path.getmtime(mp), unit='s'):%Y-%m-%d %H:%M})", flush=True)
    print(f"训练数据截止: {tr_end}（末 fold 模型=滚动 63 日窗训练）", flush=True)
    print(f"天然样本外窗口: {days[0]} → {days[-1]} | {len(days)} 个交易日 | "
          f"{len(te)} 个候选样本", flush=True)

    te["proba"] = model.predict_proba(te[M.FEATS].values)[:, 1]

    res = {"model": os.path.basename(mp), "train_end": int(tr_end),
           "oos_start": int(days[0]), "oos_end": int(days[-1]), "n_days": len(days),
           "n_samples": int(len(te)), "cost": float(COST),
           "daily": [], "contrast_pooled": {}, "baseline": {}}

    # ---- 逐日基线（全候选等权, 扣成本）----
    base_daily = []
    for dt, sub in te.groupby("date"):
        base_daily.append(sub["tail_ret"].mean() - COST)
    base_daily = np.array(base_daily)
    res["baseline"] = {
        "mean_net_pct": round(float(base_daily.mean() * 100), 4),
        "median_net_pct": round(float(np.median(base_daily) * 100), 4),
        "pos_ratio_pct": round(float((base_daily > 0).mean() * 100), 1),
        "t": round(tstat(base_daily), 3),
        "cum_pct": round(float((np.prod(1 + base_daily) - 1) * 100), 3),
        "n_cand_per_day": int(len(te) / len(days)),
    }
    print(f"\n=== 逐日等权基线（全候选, 扣成本 {COST*100:.2f}%）===")
    print(f"  日均净 {base_daily.mean()*100:+.3f}% | 中位 {np.median(base_daily)*100:+.3f}% "
          f"| 正比例 {(base_daily>0).mean()*100:.1f}% | 累计 {(np.prod(1+base_daily)-1)*100:+.2f}% "
          f"| t={tstat(base_daily):+.2f}")

    # ---- 逐日 TopN（有效口径）----
    print(f"\n=== 逐日 TopN 口径（每个交易日独立取 TopN 后求日均）===")
    print(f"{'TopN':>5} | {'净日均%':>8} | {'超基线%':>8} | {'超额t':>6} | {'净t':>6} | "
          f"{'胜率%':>6} | {'命中率%':>8} | {'累计%':>8} | {'盈亏平衡成本%':>12}")
    for n in [10, 20, 30, 50]:
        nets, hits = [], []
        for dt, sub in te.groupby("date"):
            top = sub.nlargest(n, "proba")
            nets.append(top["tail_ret"].mean() - COST)
            hits.append(top["label"].mean() * 100)
        nets = np.array(nets)
        ex = nets - base_daily
        row = {"topn": n, "net_mean_pct": round(float(nets.mean() * 100), 4),
               "excess_pct": round(float(ex.mean() * 100), 4),
               "excess_t": round(tstat(ex), 3),
               "win_pct": round(float((nets > 0).mean() * 100), 1),
               "net_t": round(tstat(nets), 3),
               "hit_pct": round(float(np.mean(hits)), 1),
               "cum_pct": round(float((np.prod(1 + nets) - 1) * 100), 3),
               # 净 = 毛 − COST ⇒ 毛 = 净 + COST；毛即「盈亏平衡的最大往返成本」
               "breakeven_cost_pct": round(float(nets.mean() + COST) * 100, 4)}
        res["daily"].append(row)
        print(f"{n:>5} | {row['net_mean_pct']:>+8.3f} | {row['excess_pct']:>+8.3f} | "
              f"{row['excess_t']:>+6.2f} | {row['net_t']:>+6.2f} | "
              f"{row['win_pct']:>6.1f} | {row['hit_pct']:>8.1f} | "
              f"{row['cum_pct']:>+8.2f} | {row['breakeven_cost_pct']:>12.4f}")

    # ---- 池化对照（说明旧口径失真幅度）----
    print(f"\n=== 池化 TopN 对照（旧口径, 跨日不可比 → 失真）===")
    for n in [10, 20, 30]:
        top = te.nlargest(n, "proba")
        net = (top["tail_ret"].mean() - COST) * 100
        hit = top["label"].mean() * 100
        res["contrast_pooled"][str(n)] = {"net_pct": round(float(net), 3),
                                          "hit_pct": round(float(hit), 1)}
        print(f"  Top{n}: 命中率 {hit:5.1f}% | 净均 {net:+.3f}%")

    # ---- 逐日 IC（有效口径）----
    ics = []
    for dt, sub in te.groupby("date"):
        if len(sub) >= 30 and sub["proba"].std() > 0:
            ics.append(spearmanr(sub["proba"], sub["tail_ret"]).correlation)
    ics = np.array([x for x in ics if not np.isnan(x)])
    pooled_ic = spearmanr(te["proba"], te["tail_ret"]).correlation
    res["ic"] = {"daily_mean": round(float(ics.mean()), 4),
                 "daily_median": round(float(np.median(ics)), 4),
                 "pos_ratio_pct": round(float((ics > 0).mean() * 100), 1),
                 "t": round(tstat(ics), 3),
                 "pooled": round(float(pooled_ic), 4)}
    print(f"\n=== IC ===")
    print(f"  分日 IC 均值 {ics.mean():+.4f} | 中位 {np.median(ics):+.4f} | "
          f"正比例 {(ics>0).mean()*100:.1f}% | t={tstat(ics):+.2f}   ← 有效口径")
    print(f"  池化 IC   {pooled_ic:+.4f}   ← 跨日硬拼, 无意义")

    # ---- 逐日明细 ----
    print(f"\n=== 逐日明细 (Top30) ===")
    print(f"{'date':>9} | {'候选':>5} | {'Top30净%':>9} | {'基线净%':>9} | {'超额%':>8}")
    detail = []
    for dt, sub in te.groupby("date"):
        top = sub.nlargest(30, "proba")
        net = (top["tail_ret"].mean() - COST) * 100
        b = (sub["tail_ret"].mean() - COST) * 100
        detail.append({"date": int(dt), "n": int(len(sub)),
                       "top30_net_pct": round(float(net), 3),
                       "base_net_pct": round(float(b), 3),
                       "excess_pct": round(float(net - b), 3)})
        print(f"{dt} | {len(sub):>5} | {net:>+9.3f} | {b:>+9.3f} | {net-b:>+8.3f}")
    res["detail"] = detail

    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(f"\n已存 {OUT_JSON}（未训练/未覆盖任何模型）")


if __name__ == "__main__":
    main()
