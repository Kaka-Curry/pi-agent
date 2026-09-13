"""特征贡献消融实验：把 daily_model_ic 的 6 个极简因子接入 ml_nextday_limitup 框架，
对照 walk-forward AUC 是否提升。

设计原则（不破坏原链路）：
  - 不修改 ml_nextday_limitup.py（打板雷达主链路保持原样，符合 PAPER_ONLY 精神）
  - 复用 M.build_dataset() 拿全市场面板 + 次日涨停标签
  - 本地 walk_forward：支持传入任意 FEATS 集合，per-fold AUC 均值作主指标
    （原脚本全局 nlargest/全局 AUC 受 scale_pos_weight 跨 fold 偏移污染；
     per-fold AUC 只看单 fold 内排序，干净）
  - 三配置对照：base(原12) / cand(12+6) / pure(仅6候选)

候选因子与现有特征的重叠（诚实标注）：
  mom5   = ret_5d   （完全重复）
  mom20  = ret_20d  （完全重复）
  vol_ratio(amount/amt20) ≈ amount_ratio （强相关）
  amt_chg10 (amount.pct_change10) 与 amount_ratio 相关但定义不同
  mom10  = ret_10d  （★新增，原缺）
  ret1   = ret_1d   （★新增，原仅用 is_limit_D 二值）
"""
import os, sys, json, warnings
import numpy as np, pandas as pd
import lightgbm as lgb
from sklearn.metrics import roc_auc_score
warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import ml_nextday_limitup as M

OUT = os.path.join(ROOT, "output", "ml_nextday_limitup_feat_ablation.json")

BASE_FEATS = list(M.FEATS)                       # 原 12 个
CAND_FEATS = ["mom5", "mom10", "mom20", "vol_ratio", "amt_chg10", "ret1"]


def add_candidates(df):
    """在 T-1 收盘可获取的前提下，补 6 个候选因子。"""
    g = df.groupby("ts_code", sort=False)
    df["mom5"]  = g["close"].transform(lambda s: s / s.shift(5) - 1)
    df["mom10"] = g["close"].transform(lambda s: s / s.shift(10) - 1)
    df["mom20"] = g["close"].transform(lambda s: s / s.shift(20) - 1)
    amt20 = g["amount"].transform(lambda s: s.rolling(20, min_periods=5).mean())
    df["vol_ratio"] = df["amount"] / amt20
    df["amt_chg10"] = g["amount"].transform(lambda s: s.pct_change(10))
    df["ret1"] = g["ret_1d"].transform(lambda s: s)
    return df


def wf_train(df, feats, train_days=63, test_days=21, max_folds=0):
    dates = sorted(df["date"].unique())
    folds = []
    for i in range(train_days, len(dates) - test_days + 1, test_days):
        tr_end = dates[i - 1]
        te_end = dates[min(i + test_days - 1, len(dates) - 1)]
        lo = dates[max(0, i - train_days)]
        tr = df[(df["date"] <= tr_end) & (df["date"] >= lo)]
        te = df[(df["date"] > tr_end) & (df["date"] <= te_end)]
        if len(tr) < 2000 or len(te) < 200:
            continue
        pos = (tr["label"] == 1).sum()
        neg = (tr["label"] == 0).sum()
        spw = neg / pos if pos > 0 else 1
        m = lgb.LGBMClassifier(n_estimators=300, learning_rate=0.05,
                               num_leaves=31, max_depth=-1,
                               subsample=0.8, colsample_bytree=0.8,
                               scale_pos_weight=spw, random_state=42, verbose=-1)
        m.fit(tr[feats].values, tr["label"].values)
        te = te.copy()
        te["proba"] = m.predict_proba(te[feats].values)[:, 1]
        folds.append((te, m))
    if max_folds and len(folds) > max_folds:
        folds = folds[-max_folds:]          # smoke 取近样本，数据更充分
    return folds


def evaluate_folds(folds):
    aucs = []
    for te, _ in folds:
        if te["label"].nunique() == 2:
            aucs.append(roc_auc_score(te["label"].values, te["proba"].values))
    all_te = pd.concat([f[0] for f in folds], ignore_index=True)
    base = all_te["label"].mean()
    global_auc = (roc_auc_score(all_te["label"].values, all_te["proba"].values)
                  if all_te["label"].nunique() == 2 else float("nan"))
    prec = {}
    for n in [30, 100]:
        ps = []
        for d, g in all_te.groupby("date"):
            if len(g) >= n:
                ps.append(g.nlargest(n, "proba")["label"].mean())
        prec[n] = float(np.mean(ps)) * 100 if ps else float("nan")
    return dict(
        n_folds=len(folds),
        per_fold_auc_mean=float(np.mean(aucs)) if aucs else float("nan"),
        per_fold_auc_std=float(np.std(aucs)) if aucs else float("nan"),
        global_auc=float(global_auc),
        base_rate=float(base * 100),
        prec_top30=float(prec.get(30, float("nan"))),
        prec_top100=float(prec.get(100, float("nan"))),
    )


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["base", "cand", "pure", "all"], default="all")
    ap.add_argument("--max-folds", type=int, default=0,
                    help="smoke 用：只保留最后 N 个 fold（0=全量）")
    args = ap.parse_args()

    print("构建全市场面板（复用 M.build_dataset）…")
    df = M.build_dataset()
    df = add_candidates(df)
    df = df.dropna(subset=BASE_FEATS + CAND_FEATS + ["label"]).reset_index(drop=True)
    print(f"[panel] {df['ts_code'].nunique()} 只 | {len(df):,} 行 | "
          f"{df['date'].nunique()} 交易日 | 次日涨停基线 {df['label'].mean()*100:.2f}%")

    configs = {}
    if args.mode in ("base", "all"):
        print("\n[base] 原 12 特征 …")
        configs["base"] = evaluate_folds(wf_train(df, BASE_FEATS, max_folds=args.max_folds))
    if args.mode in ("cand", "all"):
        print("\n[cand] 原 12 + 候选 6 = 18 …")
        configs["cand"] = evaluate_folds(wf_train(df, BASE_FEATS + CAND_FEATS, max_folds=args.max_folds))
    if args.mode in ("pure", "all"):
        print("\n[pure] 仅候选 6 …")
        configs["pure"] = evaluate_folds(wf_train(df, CAND_FEATS, max_folds=args.max_folds))

    print("\n=== 对照结果（per-fold AUC 均值 = 排序能力主指标）===")
    print(f"{'配置':<7}{'folds':>6}{'perAUC':>9}{'globAUC':>9}{'base%':>7}{'P@30':>7}{'P@100':>7}")
    for k, v in configs.items():
        print(f"{k:<7}{v['n_folds']:>6}{v['per_fold_auc_mean']:>9.4f}"
              f"{v['global_auc']:>9.4f}{v['base_rate']:>7.2f}"
              f"{v['prec_top30']:>7.2f}{v['prec_top100']:>7.2f}")

    if "base" in configs and "cand" in configs:
        d = configs["cand"]["per_fold_auc_mean"] - configs["base"]["per_fold_auc_mean"]
        print(f"\n★ cand − base per-fold AUC = {d:+.4f} "
              f"（{'提升' if d > 0 else '下降'}）")
    if "pure" in configs:
        print(f"  [pure 仅6候选] per-fold AUC = {configs['pure']['per_fold_auc_mean']:.4f} "
              f"（单看 6 因子的独立排序能力）")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(configs, open(OUT, "w"), ensure_ascii=False, indent=2)
    print(f"\n[saved] {OUT}")


if __name__ == "__main__":
    main()
