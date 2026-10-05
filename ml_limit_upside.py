"""涨停潜质模型（阶段1）—— 预测涨停基因池内次日涨停
候选池: T日涨停股(limit_pool) + 炸板股
标签:   T+1 是否涨停 (ret_1d >= 9.9%)
特征:   涨停基因(连板/封单强度/首封时间/炸板/换手/流通市值/涨幅)
        + 资金(主力净流入) + 龙虎榜(净买额) + 情绪周期(涨停家数/炸板率) + 板块强度(行业涨停数)
模型:   LightGBM 二分类 + 时间序 walk-forward
评估:   precision@N / lift / AUC (涨停是极端事件, 用分类指标非IC)
输出:   最新交易日涨停潜质 Top 观察池
用法:   ./.venv/bin/python ml_limit_upside.py [train|predict] [起始日期]
"""
import os, sys, joblib
import pandas as pd, numpy as np
import lightgbm as lgb

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data", "all_a")
MODEL_OUT = os.path.join(ROOT, "output", "models", "shap_lgbm_limit_upside.joblib")

FEATS = [
    "limit_times", "fd_mv_ratio", "first_time_min", "open_times",
    "turnover_ratio", "log_float_mv", "pct_chg",
    "industry_limit_count", "n_up", "broken_rate",
    "net_mf_amount", "lhb_net_amount",
]

def load_data():
    lim = pd.read_parquet(os.path.join(DATA, "limit_pool.parquet"))
    pf = pd.read_parquet(os.path.join(DATA, "panel_long.parquet"))
    pf["trade_date"] = pd.to_datetime(pf["date"]).dt.strftime("%Y%m%d")
    mf = pd.read_parquet(os.path.join(DATA, "moneyflow.parquet"))
    lhb = pd.read_parquet(os.path.join(DATA, "lhb.parquet"))
    mkd = pd.read_csv(os.path.join(ROOT, "data", "market_limit_daily.csv"))
    return lim, pf, mf, lhb, mkd

def build_dataset(lim, pf, mf, lhb, mkd):
    """候选池 = T日涨停池; 特征对齐(T日); 标签=T+1涨停"""
    dates = sorted(lim["trade_date"].unique())
    next_d = {d: dates[i + 1] for i, d in enumerate(dates[:-1])}
    lim = lim[lim["trade_date"].isin(next_d)].copy()

    # 板块强度: 行业当日涨停家数
    ind_cnt = lim.groupby(["trade_date", "industry"]).size().rename("industry_limit_count").reset_index()
    # 情绪周期: 全市场涨停家数 + 炸板率
    mkd["broken_rate"] = mkd["n_broken"] / mkd["n_total"].replace(0, np.nan)
    mkd = mkd[["trade_date", "n_up", "broken_rate"]].astype({"trade_date": str})

    df = lim.merge(ind_cnt, on=["trade_date", "industry"], how="left")
    df = df.merge(mkd, on="trade_date", how="left")
    df = df.merge(mf[["ts_code", "trade_date", "net_mf_amount"]], on=["ts_code", "trade_date"], how="left")
    df = df.merge(lhb[["ts_code", "trade_date", "net_amount"]].rename(columns={"net_amount": "lhb_net_amount"}),
                  on=["ts_code", "trade_date"], how="left")
    df["log_float_mv"] = np.log(df["float_mv"].replace(0, np.nan)).fillna(0)
    df["lhb_net_amount"] = df["lhb_net_amount"].fillna(0)
    df["net_mf_amount"] = df["net_mf_amount"].fillna(0)

    # 标签: T+1 涨停
    t1 = []
    for t, nxt in next_d.items():
        sub = df[df["trade_date"] == t][["ts_code"]].copy()
        sub["nxt"] = nxt
        sub["trade_date"] = t
        t1.append(sub)
    t1 = pd.concat(t1)
    rets = pf[pf["trade_date"].isin(set(next_d.values()))][["ts_code", "trade_date", "ret_1d"]]
    rets = rets.rename(columns={"trade_date": "nxt"})
    t1 = t1.merge(rets, on=["ts_code", "nxt"], how="left")
    t1["label"] = (t1["ret_1d"] >= 0.099).astype(int)
    df = df.merge(t1[["ts_code", "trade_date", "label", "ret_1d"]], on=["ts_code", "trade_date"], how="left")
    return df.dropna(subset=["label"])

def walk_forward_train(df, train_days=63, test_days=21, verbose=True):
    """滚动 walk-forward: 每 fold 用前 train_days 天训练, 预测后 test_days 天

    FIX 2026-09-26: 原上界 `len(dates) - test_days + 1` 会静默丢弃最后一个
    不完整 fold, 导致**最近 ~10 个交易日永远不进评估、也不进落盘模型的训练集**
    (落盘模型 = folds[-1], 训练截止一直被卡在末尾前 ~31 天)。
    这是 P2-8「信号时滞」的根因之一 —— 表现为 AUC/样本数每周重训都纹丝不动。
    现改为 `range(train_days, len(dates), test_days)`, 允许尾部不完整 fold
    (te_end 本来就已用 min() 做了钳制), 使最新交易日进入评估。
    """
    dates = sorted(df["trade_date"].unique())
    folds, models = [], []
    for i in range(train_days, len(dates), test_days):
        tr_end = dates[i - 1]
        te_end = dates[min(i + test_days - 1, len(dates) - 1)]
        tr = df[(df["trade_date"] <= tr_end) & (df["trade_date"] >= dates[max(0, i - train_days)])]
        te = df[(df["trade_date"] > tr_end) & (df["trade_date"] <= te_end)]
        if len(tr) < 500 or len(te) < 50:
            continue
        Xtr, ytr = tr[FEATS].values, tr["label"].values
        Xte, yte = te[FEATS].values, te["label"].values
        m = lgb.LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=31,
                               max_depth=-1, subsample=0.8, colsample_bytree=0.8,
                               random_state=42, verbose=-1)
        m.fit(Xtr, ytr)
        proba = m.predict_proba(Xte)[:, 1]
        te = te.assign(proba=proba)
        folds.append((te, m))
        if verbose:
            print(f"  fold {len(folds)-1}: train≤{tr_end} | test {te['trade_date'].min()}→{te['trade_date'].max()} | n_te={len(te)}")
    if verbose and folds:
        covered = max(f[0]["trade_date"].max() for f in folds)
        lag = len([d for d in dates if d > covered])
        print(f"  [覆盖检查] 评估最新日={covered} | 数据集最新日={dates[-1]} | "
              f"未进评估的尾部交易日数={lag}")
    return folds

def evaluate(folds):
    """FIX 2026-09-26: 原口径把各 fold 的 proba 拼在一起全局 nlargest —— 不同 fold
    由不同模型产生, proba 尺度/校准不可比, TopN 会被 proba 尺度最高的 fold 垄断,
    打出「Top10 命中率 100%」这类误导数字(见 audit_limit_upside_metrics.py)。
    现并排报告两个口径, 并新增日内 AUC, 以★标注实盘真实可得口径。"""
    all_te = pd.concat([f[0] for f in folds], ignore_index=True)
    base = all_te["label"].mean()
    print(f"=== 涨停潜质模型 walk-forward 评估 ===")
    print(f"样本: {len(all_te)} | 交易日: {all_te['trade_date'].nunique()} | 涨停样本率(基线): {base*100:.1f}%")

    print("  [口径① 全局跨fold] ⚠️ proba 跨 fold 不可比, 仅作历史对照, 勿据此下结论")
    for n in [10, 20, 30, 50]:
        top = all_te.nlargest(n, "proba")
        prec = top["label"].mean() * 100
        print(f"    Top{n}: 命中率 {prec:.1f}% | lift = {prec/base/100:.1f}x")

    print("  [口径② 日内均值] ★实盘真实可得(每日只能在当天候选池内挑N只)")
    for n in [5, 10, 20, 50]:
        vals = [g.nlargest(n, "proba")["label"].mean() * 100
                for _, g in all_te.groupby("trade_date") if len(g) >= n]
        if vals:
            mv = float(np.mean(vals))
            print(f"    Top{n}: 命中率 {mv:.1f}% | lift = {mv/base/100:.2f}x | 参与天数 {len(vals)}")

    auc = _auc(all_te["label"].values, all_te["proba"].values)
    print(f"  AUC(全局): {auc:.3f}")
    from sklearn.metrics import roc_auc_score
    dauc = []
    for _, g in all_te.groupby("trade_date"):
        if g["label"].nunique() == 2 and len(g) >= 20:
            dauc.append(roc_auc_score(g["label"].values, g["proba"].values))
    if dauc:
        print(f"  AUC(日内均值 ★): {np.mean(dauc):.3f} (n={len(dauc)} 天)")
    return all_te

def _auc(y, p):
    from sklearn.metrics import roc_auc_score
    return roc_auc_score(y, p)

def fit_full(df):
    """部署模型: 用全量数据重训。

    FIX 2026-09-26: 原实现把 walk-forward 的**末 fold 模型**直接落盘当部署模型,
    而末 fold 的训练集截止于「测试窗起点前一日」, 于是部署模型的训练数据
    永远落后数据集末端一个测试窗(21 个交易日)。walk-forward 的用途是
    **无偏评估**, 不该兼任部署。现改为单独用全量数据重训, 时滞归零。
    """
    m = lgb.LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=31,
                           max_depth=-1, subsample=0.8, colsample_bytree=0.8,
                           random_state=42, verbose=-1)
    m.fit(df[FEATS].values, df["label"].values)
    return m


def predict_latest(df, model):
    """用部署模型预测最新交易日候选池(预测下一交易日接力)"""
    latest = df["trade_date"].max()
    sub = df[df["trade_date"] == latest].copy()
    if not len(sub):
        print("最新交易日无候选池(涨停池为空)")
        return
    sub["proba"] = model.predict_proba(sub[FEATS].values)[:, 1]
    sub = sub.sort_values("proba", ascending=False).drop_duplicates("ts_code")
    print(f"\n=== 涨停潜质观察池 ({latest}) ===")
    print("  命中率参考: 池内基线 ~22%, 模型Top50目标 30-50%")
    print(sub.head(20)[["ts_code", "name", "industry", "limit_times", "proba", "pct_chg"]].to_string(index=False))
    return sub

def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "train"
    start = sys.argv[2] if len(sys.argv) > 2 else None
    print("加载数据...")
    lim, pf, mf, lhb, mkd = load_data()
    df = build_dataset(lim, pf, mf, lhb, mkd)
    if start:
        df = df[df["trade_date"] >= start]
    print(f"数据集: {len(df)} 样本, {df['trade_date'].nunique()} 交易日, 涨停率 {df['label'].mean()*100:.1f}%")
    folds = walk_forward_train(df)
    if not folds:
        print("无有效 fold，数据不足")
        return
    all_te = evaluate(folds)
    os.makedirs(os.path.dirname(MODEL_OUT), exist_ok=True)
    deploy = fit_full(df)
    joblib.dump(deploy, MODEL_OUT)
    dts = sorted(df["trade_date"].unique())
    print(f"模型已存: {MODEL_OUT} (全量重训, 训练截止 {dts[-1]})")
    print(f"[时滞自检] 数据集末端={dts[-1]} | 部署模型训练截止={dts[-1]} | 落后 0 个交易日")
    if mode in ("predict", "all"):
        predict_latest(df, deploy)

if __name__ == "__main__":
    main()
