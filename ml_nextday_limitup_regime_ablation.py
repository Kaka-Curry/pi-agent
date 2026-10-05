"""regime 分层消融 v2（修正版）：
  - regime 改用【宽度法】：个股站上60日线占比 bull>60% / bear<40% / 震荡。
    经典牛熊判别，能真正抓到 2022-23 低宽度熊市（样本充足）。
  - AUC 口径统一回【逐 fold 平均】，与原消融 +0.010 同口径，可直接对比。
  - base(12) 与 cand(18) 用同一套 expanding-window fold 切分，每样本成对可比。
  - 对每个 fold 的测试集，按 regime 拆分子样本，算该 regime 内的 per-fold AUC(base/cand)，
    再跨 fold 平均 => 各 regime 的 mean AUC_base / mean AUC_cand / mean Δ。
"""
import os, sys, json, warnings
import numpy as np, pandas as pd
import lightgbm as lgb
from sklearn.metrics import roc_auc_score
warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import ml_nextday_limitup as M

OUT = os.path.join(ROOT, "output", "ml_nextday_limitup_regime_ablation.json")
# 原始 12 特征（写回前的 base）
ORIG_BASE = ["ret_5d", "ret_20d", "log_amount", "amount_ratio", "turnover_rate",
             "log_circ_mv", "log_total_mv", "pe", "pb",
             "industry_limit_count", "n_up", "broken_rate"]
# 写回后的 15 特征 = ORIG_BASE + 3 个净新增（ret_10d/ret_1d/amount_chg10）
IMPROVED_FEATS = ORIG_BASE + ["ret_10d", "ret_1d", "amount_chg10"]
TRAIN_DAYS, TEST_DAYS = 63, 21


def add_candidates(df):
    g = df.groupby("ts_code", sort=False)
    df["mom5"]  = g["close"].transform(lambda s: s / s.shift(5) - 1)
    df["mom10"] = g["close"].transform(lambda s: s / s.shift(10) - 1)
    df["mom20"] = g["close"].transform(lambda s: s / s.shift(20) - 1)
    amt20 = g["amount"].transform(lambda s: s.rolling(20, min_periods=5).mean())
    df["vol_ratio"] = df["amount"] / amt20
    df["amt_chg10"] = g["amount"].transform(lambda s: s.pct_change(10))
    df["ret1"] = g["ret_1d"].transform(lambda s: s)
    return df


def compute_regime_breadth(df):
    """宽度法：个股 close 站上自身 60 日线占比。bull>60% / bear<40% / 震荡。"""
    ma60 = df.groupby("ts_code", sort=False)["close"].transform(
        lambda s: s.rolling(60, min_periods=40).mean())
    above = (df["close"] > ma60)
    br = above.groupby(df["date"]).mean()
    reg = pd.Series(index=br.index, dtype=object)
    reg[br > 0.60] = "bull"
    reg[br < 0.40] = "bear"
    reg[(br >= 0.40) & (br <= 0.60)] = "sideways"
    return reg.to_dict(), br.to_dict()


def fold_bounds(dates):
    fb = []
    for i in range(TRAIN_DAYS, len(dates) - TEST_DAYS + 1, TEST_DAYS):
        tr_end = dates[i - 1]
        te_end = dates[min(i + TEST_DAYS - 1, len(dates) - 1)]
        lo = dates[max(0, i - TRAIN_DAYS)]
        fb.append((lo, tr_end, te_end))
    return fb


def p_at_n(sub, col, n):
    ps = []
    for d, g in sub.groupby("date"):
        if len(g) >= n:
            ps.append(g.nlargest(n, col)["label"].mean())
    return float(np.mean(ps)) * 100 if ps else float("nan")


def main():
    print("构建全市场面板（M.build_dataset）…")
    df = M.build_dataset()
    df = add_candidates(df)
    df = df.dropna(subset=IMPROVED_FEATS + ["label"]).reset_index(drop=True)
    print(f"[panel] {df['ts_code'].nunique()} 只 | {len(df):,} 行 | "
          f"{df['date'].nunique()} 交易日 | 次日涨停基线 {df['label'].mean()*100:.2f}%")

    reg_map, br_map = compute_regime_breadth(df)
    df["regime"] = df["date"].map(reg_map)
    print("\n[regime 分布（按交易日）]")
    rd = pd.Series(reg_map).value_counts()
    for k in ["bull", "bear", "sideways"]:
        v = int((pd.Series(reg_map) == k).sum())
        sub = pd.DataFrame({"date": list(br_map.keys()), "br": list(br_map.values())})
        sub["regime"] = sub["date"].map(reg_map)
        ss = sub[sub.regime == k]
        if len(ss):
            print(f"  {k}: {v} 交易日 | {ss.date.min()} ~ {ss.date.max()} | 中位宽度 {ss.br.median():.3f}")
        else:
            print(f"  {k}: 0 交易日")

    dates = sorted(df["date"].unique())
    fb = fold_bounds(dates)
    print(f"\n[folds] {len(fb)} 个 expanding-window 切分")

    # 收集逐 fold × regime 记录
    rec = {r: [] for r in ["ALL", "bull", "bear", "sideways"]}
    for k, (lo, tr_end, te_end) in enumerate(fb):
        tr = df[(df["date"] <= tr_end) & (df["date"] >= lo)]
        te = df[(df["date"] > tr_end) & (df["date"] <= te_end)]
        if len(tr) < 2000 or len(te) < 200:
            continue
        pos = (tr["label"] == 1).sum(); neg = (tr["label"] == 0).sum()
        spw = neg / pos if pos > 0 else 1
        mb = lgb.LGBMClassifier(n_estimators=300, learning_rate=0.05,
                               num_leaves=31, max_depth=-1,
                               subsample=0.8, colsample_bytree=0.8,
                               scale_pos_weight=spw, random_state=42, verbose=-1)
        mc = lgb.LGBMClassifier(n_estimators=300, learning_rate=0.05,
                               num_leaves=31, max_depth=-1,
                               subsample=0.8, colsample_bytree=0.8,
                               scale_pos_weight=spw, random_state=42, verbose=-1)
        mb.fit(tr[ORIG_BASE].values, tr["label"].values)
        mc.fit(tr[IMPROVED_FEATS].values, tr["label"].values)
        te = te.copy()
        te["pb"] = mb.predict_proba(te[ORIG_BASE].values)[:, 1]
        te["pc"] = mc.predict_proba(te[IMPROVED_FEATS].values)[:, 1]

        # ALL（整 fold）
        if te["label"].nunique() == 2:
            rec["ALL"].append(dict(
                auc_b=roc_auc_score(te["label"], te["pb"]),
                auc_c=roc_auc_score(te["label"], te["pc"]),
                n=len(te), n_pos=int(te["label"].sum()),
                p30b=p_at_n(te, "pb", 30), p30c=p_at_n(te, "pc", 30),
                p100b=p_at_n(te, "pb", 100), p100c=p_at_n(te, "pc", 100)))
        # 按 regime 拆
        for r in ["bull", "bear", "sideways"]:
            sr = te[te["regime"] == r]
            if len(sr) < 50 or sr["label"].nunique() < 2:
                continue
            rec[r].append(dict(
                auc_b=roc_auc_score(sr["label"], sr["pb"]),
                auc_c=roc_auc_score(sr["label"], sr["pc"]),
                n=len(sr), n_pos=int(sr["label"].sum()),
                p30b=p_at_n(sr, "pb", 30), p30c=p_at_n(sr, "pc", 30),
                p100b=p_at_n(sr, "pb", 100), p100c=p_at_n(sr, "pc", 100)))
        if (k + 1) % 10 == 0:
            print(f"  fold {k+1}/{len(fb)} done")

    def agg(records):
        if not records:
            return None
        n = sum(x["n"] for x in records)
        n_pos = sum(x["n_pos"] for x in records)
        return dict(
            n_folds=len(records), n_samples=n, n_pos=n_pos,
            base_rate=n_pos / n * 100,
            auc_base=float(np.mean([x["auc_b"] for x in records])),
            auc_cand=float(np.mean([x["auc_c"] for x in records])),
            delta=float(np.mean([x["auc_c"] - x["auc_b"] for x in records])),
            p30_base=float(np.nanmean([x["p30b"] for x in records])),
            p30_cand=float(np.nanmean([x["p30c"] for x in records])),
            p100_base=float(np.nanmean([x["p100b"] for x in records])),
            p100_cand=float(np.nanmean([x["p100c"] for x in records])),
        )

    result = {r: agg(rec[r]) for r in ["ALL", "bull", "bear", "sideways"]}
    print("\n=== regime 分层（逐 fold 平均 AUC，与原 +0.010 同口径）===")
    print(f"{'regime':<9}{'folds':>6}{'n':>10}{'base%':>7}{'AUCb':>8}{'AUCc':>8}{'Δ':>8}{'P30b':>7}{'P30c':>7}")
    for r in ["ALL", "bull", "bear", "sideways"]:
        m = result[r]
        if not m:
            print(f"{r:<9}  (无足够样本)"); continue
        print(f"{r:<9}{m['n_folds']:>6}{m['n_samples']:>10,}{m['base_rate']:>7.2f}"
              f"{m['auc_base']:>8.4f}{m['auc_cand']:>8.4f}{m['delta']:>+8.4f}"
              f"{m['p30_base']:>7.2f}{m['p30_cand']:>7.2f}")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(result, open(OUT, "w"), ensure_ascii=False, indent=2)
    print(f"\n[saved] {OUT}")


if __name__ == "__main__":
    main()
