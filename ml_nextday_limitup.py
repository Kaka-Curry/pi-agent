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

def walk_forward_train(df, train_days=63, test_days=21):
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
        m.fit(tr[FEATS].values, tr["label"].values)
        te = te.copy()
        te["proba"] = m.predict_proba(te[FEATS].values)[:, 1]
        folds.append((te, m, spw))
    return folds

def evaluate(folds):
    all_te = pd.concat([f[0] for f in folds], ignore_index=True)
    base = all_te["label"].mean()
    print("=== T-1 抓 T 日涨停 walk-forward 评估 ===")
    print(f"测试样本: {len(all_te)} | 次日涨停基线: {base*100:.2f}%")
    for n in [10, 20, 30, 50, 100]:
        top = all_te.nlargest(n, "proba")
        prec = top["label"].mean() * 100
        print(f"  Top{n:>3}: 命中率 {prec:5.1f}% | lift = {prec/base/100:4.1f}x")
    auc = roc_auc_score(all_te["label"].values, all_te["proba"].values)
    print(f"  AUC: {auc:.3f}")
    return all_te

def train_and_save():
    print("构建数据集(全市场)...")
    df = build_dataset()
    print(f"样本: {len(df)} | 正样本(次日涨停): {int(df['label'].sum())} ({df['label'].mean()*100:.2f}%)")
    print("walk-forward 训练...")
    folds = walk_forward_train(df)
    print(f"folds: {len(folds)}")
    evaluate(folds)
    # 用最后一个 fold 的模型作为推理模型(覆盖最新历史)
    model = folds[-1][1]
    joblib.dump(model, MODEL_OUT)
    print(f"模型已存: {MODEL_OUT}")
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
