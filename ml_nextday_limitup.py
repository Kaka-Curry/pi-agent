"""盘前涨停观察池模型（全市场底座·次日涨停预测）

【定位 · 2026-08-22 正式确立】
  本模型 = 「盘前涨停观察池 / 涨停雷达」, 非自动交易信号。
  用途: T-1 收盘扫描全市场, 输出次日可能涨停的候选清单, 供
        (1) 盘前人工浏览 / (2) 盘中封板确认后打板或排板决策。
  不做: 不直接给出"买入持有"收益预期 —— 回测已证伪"隔日开盘卖"可盈利
        (真实无前视下盘前策略净亏, 见 compare_AB 回测结论)。

纠正说明:
  旧 ml_limit_upside.py 候选池=limit_pool(仅已涨停票), 特征含 limit_times/封单/首封
  -> 退化成"连板接力"器。本模型改为:
  候选池 = panel_long 全市场所有股票(在 T-1 收盘时)
  标签   = ret_1d.shift(-1) >= 0.099  (即 T 日=次日是否涨停; ret_1d 为当日涨幅)
  特征   = 全部可在 T-1 收盘获取的动量/量能/市值/行业热度/市场情绪 (不含任何"已涨停"专属特征)
  评估   = precision@N / lift (对全市场基线 ~1.66%); AUC 0.747 为排序能力, 非收益保证。

独立模型 ml_tail_buy.py 负责"尾盘买入·隔日开盘卖出"的可交易信号(目标收益不同)。
"""
import os, sys, joblib, warnings
import pandas as pd, numpy as np
import lightgbm as lgb
from sklearn.metrics import roc_auc_score
warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data", "all_a")
MODEL_OUT = os.path.join(ROOT, "output", "models", "shap_lgbm_nextday_limitup.joblib")

FEATS = [
    "ret_5d", "ret_10d", "ret_20d", "log_amount", "amount_ratio",
    "amount_chg10", "ret_1d", "turnover_rate",
    "log_circ_mv", "log_total_mv", "pe", "pb",
    "industry_limit_count", "n_up", "broken_rate",
]

def load_panel():
    p = pd.read_parquet(os.path.join(DATA, "panel_long.parquet"))
    p = p.sort_values(["ts_code", "date"]).reset_index(drop=True)
    return p

def add_features(p):
    """全部特征在 T-1 收盘可获取; 标签=次日涨停(shift(-1))."""
    g = p.groupby("ts_code", sort=False)
    p["ret_5d"]  = g["close"].transform(lambda s: s / s.shift(5) - 1)
    p["ret_10d"] = g["close"].transform(lambda s: s / s.shift(10) - 1)
    p["ret_20d"] = g["close"].transform(lambda s: s / s.shift(20) - 1)
    p["log_amount"] = np.log(p["amount"].clip(lower=1e4))
    amt20 = g["amount"].transform(lambda s: s.rolling(20, min_periods=5).mean())
    p["amount_ratio"] = p["amount"] / amt20
    p["amount_chg10"] = g["amount"].transform(lambda s: s / s.shift(10) - 1)
    turn20 = g["turnover_rate"].transform(lambda s: s.rolling(20, min_periods=10).mean())
    turn240 = g["turnover_rate"].transform(lambda s: s.rolling(240, min_periods=60).mean())
    p["turn_abn"] = turn20 / turn240.replace(0, np.nan)
    p["log_circ_mv"] = np.log(p["circ_mv"].clip(lower=1e6))
    p["log_total_mv"] = np.log(p["total_mv"].clip(lower=1e6))
    p["pe"] = p["pe"].clip(-100, 1000).fillna(0)
    p["pb"] = p["pb"].clip(-20, 200).fillna(0)
    # 标签: 次日涨停
    p["label"] = (g["ret_1d"].shift(-1) >= 0.099).astype("float")
    # 是否 T-1 当日已涨停(不可买)
    p["is_limit_D"] = (p["ret_1d"] >= 0.099).astype("float")
    return p

def add_industry_sentiment(p):
    p["date"] = p["date"].astype("int64")
    lim = pd.read_parquet(os.path.join(DATA, "limit_pool.parquet"))
    lim["date"] = lim["trade_date"].astype("int64")
    ind = (lim.groupby(["date", "industry"]).size()
             .rename("industry_limit_count").reset_index())
    p = p.merge(ind, on=["date", "industry"], how="left")
    p["industry_limit_count"] = p["industry_limit_count"].fillna(0)

    mkd = pd.read_csv(os.path.join(ROOT, "data", "market_limit_daily.csv"))
    mkd["date"] = mkd["trade_date"].astype("int64")
    mkd["broken_rate"] = mkd["n_broken"] / mkd["n_total"].replace(0, np.nan)
    mkd = mkd[["date", "n_up", "broken_rate"]]
    p = p.merge(mkd, on="date", how="left")
    p["n_up"] = p["n_up"].fillna(0)
    p["broken_rate"] = p["broken_rate"].fillna(0)
    return p

def build_dataset():
    p = load_panel()
    p = add_features(p)
    p = add_industry_sentiment(p)
    p = p.dropna(subset=["label"] + FEATS).reset_index(drop=True)
    return p

def walk_forward_train(df, train_days=63, test_days=21, verbose=True):
    """FIX 2026-09-26: 上界由 `len(dates) - test_days + 1` 改为 `len(dates)`,
    否则最后一个不完整 fold 被静默丢弃 → 最近 ~13 个交易日永远不进评估,
    也不进落盘模型训练集(P2-8「信号时滞」根因)。te_end 本已用 min() 钳制。
    """
    dates = sorted(df["date"].unique())
    folds = []
    for i in range(train_days, len(dates), test_days):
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
        m.fit(tr[FEATS].values, tr["label"].values)
        te = te.copy()
        te["proba"] = m.predict_proba(te[FEATS].values)[:, 1]
        folds.append((te, m, spw))
    if verbose and folds:
        covered = max(f[0]["date"].max() for f in folds)
        print(f"  [覆盖检查] 评估最新日={covered} | 数据集最新日={dates[-1]} | "
              f"未进评估的尾部交易日数={len([d for d in dates if d > covered])}")
    return folds

def evaluate(folds):
    """FIX 2026-09-26: 原口径把各 fold 的 proba 拼在一起全局 nlargest —— 不同 fold 由
    不同模型产生, proba 尺度不可比, TopN 会被尺度最高的 fold 垄断, 数字偏乐观。
    现并排报告两个口径, 并新增**日内 AUC**(每日在全市场内排名, 实盘真实可得口径)。
    """
    all_te = pd.concat([f[0] for f in folds], ignore_index=True)
    base = all_te["label"].mean()
    print("=== T-1 抓 T 日涨停 walk-forward 评估 ===")
    print(f"测试样本: {len(all_te)} | 交易日: {all_te['date'].nunique()} | 次日涨停基线: {base*100:.2f}%")

    print("  [口径① 全局跨fold] ⚠️ proba 跨 fold 不可比, 仅作历史对照, 勿据此下结论")
    for n in [10, 20, 30, 50, 100]:
        top = all_te.nlargest(n, "proba")
        prec = top["label"].mean() * 100
        print(f"    Top{n:>3}: 命中率 {prec:5.1f}% | lift = {prec/base/100:4.1f}x")

    print("  [口径② 日内均值] ★实盘真实可得(每日在全市场候选内挑N只)")
    all_te["_rk"] = all_te.groupby("date")["proba"].rank(ascending=False, method="first")
    for n in [10, 20, 30, 50, 100]:
        sel = all_te[all_te["_rk"] <= n]
        if len(sel):
            prec = sel["label"].mean() * 100
            print(f"    Top{n:>3}: 命中率 {prec:5.1f}% | lift = {prec/base/100:4.1f}x"
                  f" | 参与天数 {sel['date'].nunique()}")

    auc = roc_auc_score(all_te["label"].values, all_te["proba"].values)
    print(f"  AUC(全局): {auc:.3f}")

    # 日内 AUC: 用秩公式向量化, 避免 1100+ 次日循环
    g = all_te.groupby("date")
    n_pos = g["label"].sum()
    n_tot = g["label"].count()
    n_neg = n_tot - n_pos
    all_te["_r"] = g["proba"].rank(ascending=True, method="average")
    rsum_pos = all_te.loc[all_te["label"] == 1].groupby("date")["_r"].sum()
    denom = (n_pos * n_neg).replace(0, np.nan)
    auc_d = (rsum_pos - n_pos * (n_pos + 1) / 2) / denom
    ok = (n_pos >= 20) & (n_neg >= 20)
    auc_d = auc_d[ok.reindex(auc_d.index).fillna(False)].dropna()
    if len(auc_d):
        print(f"  AUC(日内均值 ★): {auc_d.mean():.3f} (n={len(auc_d)} 天, 日内中位 {auc_d.median():.3f}, "
              f"正比例 {100*(auc_d > 0.5).mean():.1f}%)")
    return all_te

def fit_full(df):
    """部署模型: 用全量数据重训。

    FIX 2026-09-26: 原实现直接把 walk-forward 的**末 fold 模型**落盘当部署模型,
    而末 fold 训练集截止于「测试窗起点前一日」→ 部署模型永远落后数据集末端
    一个测试窗(21 个交易日)。walk-forward 用途是无偏评估, 不该兼任部署。
    """
    pos = (df["label"] == 1).sum()
    neg = (df["label"] == 0).sum()
    spw = neg / pos if pos > 0 else 1
    m = lgb.LGBMClassifier(n_estimators=300, learning_rate=0.05,
                           num_leaves=31, max_depth=-1,
                           subsample=0.8, colsample_bytree=0.8,
                           scale_pos_weight=spw, random_state=42, verbose=-1)
    m.fit(df[FEATS].values, df["label"].values)
    return m


def train_and_save():
    print("构建数据集(全市场)...")
    df = build_dataset()
    print(f"样本: {len(df)} | 正样本(次日涨停): {int(df['label'].sum())} ({df['label'].mean()*100:.2f}%)")
    print("walk-forward 训练...")
    folds = walk_forward_train(df)
    print(f"folds: {len(folds)}")
    evaluate(folds)
    model = fit_full(df)
    joblib.dump(model, MODEL_OUT)
    dts = sorted(df["date"].unique())
    print(f"模型已存: {MODEL_OUT} (全量重训, 训练截止 {dts[-1]})")
    print(f"[时滞自检] 数据集末端={dts[-1]} | 部署模型训练截止={dts[-1]} | 落后 0 个交易日")
    return model

def predict_latest(model, asof=None, top_n=30):
    p = load_panel()
    p["date"] = p["date"].astype("int64")   # 提前统一日期类型, 供 asof 判定
    if asof:
        latest = int(asof)
        if latest not in set(p["date"].unique()):
            raise SystemExit(f"[!] 数据集中无该 T-1 日期: {latest}")
    else:
        latest = int(p["date"].max())
    p = add_features(p)
    p = add_industry_sentiment(p)
    cand = p[p["date"] == latest].dropna(subset=FEATS).copy()
    cand["proba"] = model.predict_proba(cand[FEATS].values)[:, 1]
    # 可买过滤: 剔除 T-1 已涨停(封板不可买)
    cand = cand[cand["is_limit_D"] < 1]
    # 剔除低流动性(难进出); amount 单位为千元, 5e4=5千万=50M元
    cand = cand[cand["amount"] >= 5e4]
    # 名称: 全量股票基本信息(5526 只, 覆盖完整)
    nm = pd.read_csv(os.path.join(ROOT, "data", "stock_basic_L.csv"),
                     usecols=["ts_code", "name"], encoding="utf-8-sig")
    nm = nm.dropna().drop_duplicates("ts_code")
    cand = cand.merge(nm, on="ts_code", how="left")
    cand["name"] = cand["name"].fillna("")
    # 剔除 ST
    cand = cand[~cand["name"].str.contains("ST", case=False, na=False)]
    cand = cand[~cand["ts_code"].str.endswith(".BJ")]   # 剔除北交所
    cand = cand[cand["name"].str.strip() != ""]          # 剔除无中文名(多为已退市)
    from ch3_data import compute_ch3_flags
    cand = compute_ch3_flags(cand)
    cand = cand[~cand["ch3_shell"].astype(bool)]
    cand = cand.sort_values("proba", ascending=False).head(top_n)
    cols = ["ts_code", "name", "industry", "proba", "ret_5d",
            "ret_20d", "amount_ratio", "industry_limit_count",
            "n_up", "close"]
    for extra in ("ch3_shell", "ch3_ep_rank", "ch3_turn_hot", "ch3_keep", "turn_abn"):
        if extra in cand.columns:
            cols.append(extra)
    out = cand[cols].copy()
    out["proba"] = (out["proba"] * 100).round(1)
    out["ret_5d"] = (out["ret_5d"] * 100).round(1)
    out["ret_20d"] = (out["ret_20d"] * 100).round(1)
    out["amount_ratio"] = out["amount_ratio"].round(2)
    out = out.rename(columns={"proba": "涨停概率%"})
    print(f"\n=== 盘前涨停观察池 Top{top_n} (T-1={latest} 收盘, 观察次日涨停候选; 非交易信号, 需盘中封板确认) ===")
    pd.set_option("display.width", 200, "display.max_colwidth", 12)
    print(out.to_string(index=False))
    out.to_csv(os.path.join(ROOT, "output",
                f"nextday_limitup_pool_{latest}.csv"),
               index=False, encoding="utf-8-sig")
    print(f"已存 output/nextday_limitup_pool_{latest}.csv")
    return out

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "predict":
        model = joblib.load(MODEL_OUT)
        asof = sys.argv[2] if len(sys.argv) > 2 else None
        predict_latest(model, asof=asof)
    else:
        model = train_and_save()
        predict_latest(model)
