"""独立预测：用已训好的涨停潜质模型给最新交易日候选打分（预测下一交易日接力）。
绕过重训——预测不需要 T+1 标签，只需 T 日特征。
用法: ./.venv/bin/python predict_limit_pool_latest.py [YYYYMMDD]
"""
import os, sys, joblib
import pandas as pd, numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data", "all_a")
MODEL_OUT = os.path.join(ROOT, "output", "models", "shap_lgbm_limit_upside.joblib")
FEATS = ["limit_times", "fd_mv_ratio", "first_time_min", "open_times",
         "turnover_ratio", "log_float_v", "pct_chg",
         "industry_limit_count", "n_up", "broken_rate",
         "net_mf_amount", "lhb_net_amount"]

def load_data():
    lim = pd.read_parquet(os.path.join(DATA, "limit_pool.parquet"))
    mf = pd.read_parquet(os.path.join(DATA, "moneyflow.parquet"))
    lhb = pd.read_parquet(os.path.join(DATA, "lhb.parquet"))
    mkd = pd.read_csv(os.path.join(ROOT, "data", "market_limit_daily.csv"))
    return lim, mf, lhb, mkd

def main():
    target = sys.argv[1] if len(sys.argv) > 1 else None
    lim, mf, lhb, mkd = load_data()
    dates = sorted(lim["trade_date"].unique())
    latest = target or dates[-1]
    if latest not in dates:
        print(f"{latest} 不在 limit_pool 日期内，可选: {dates[-5:]}")
        return
    sub = lim[lim["trade_date"] == latest].copy()
    if not len(sub):
        print(f"{latest} 无候选池")
        return

    # 板块强度: 当日行业涨停家数
    ind_cnt = sub.groupby("industry").size().rename("industry_limit_count").reset_index()
    sub = sub.merge(ind_cnt, on="industry", how="left")

    # 情绪周期
    mkd["broken_rate"] = mkd["n_broken"] / mkd["n_total"].replace(0, np.nan)
    mk = mkd[mkd["trade_date"].astype(str) == str(latest)][["n_up", "broken_rate"]]
    if len(mk):
        sub["n_up"] = mk.iloc[0]["n_up"]
        sub["broken_rate"] = mk.iloc[0]["broken_rate"]
    else:
        sub["n_up"] = np.nan
        sub["broken_rate"] = np.nan

    # 资金 + 龙虎榜
    m = mf[mf["trade_date"].astype(str) == str(latest)][["ts_code", "net_mf_amount"]]
    l = lhb[lhb["trade_date"].astype(str) == str(latest)][["ts_code", "net_amount"]].rename(columns={"net_amount": "lhb_net_amount"})
    sub = sub.merge(m, on="ts_code", how="left").merge(l, on="ts_code", how="left")
    sub["net_mf_amount"] = sub["net_mf_amount"].fillna(0)
    sub["lhb_net_amount"] = sub["lhb_net_amount"].fillna(0)
    sub["log_float_v"] = np.log(sub["float_mv"].replace(0, np.nan)).fillna(0)

    for f in FEATS:
        if f not in sub.columns:
            sub[f] = 0.0
    sub = sub.dropna(subset=FEATS)

    mdl = joblib.load(MODEL_OUT)
    sub["proba"] = mdl.predict_proba(sub[FEATS].values)[:, 1]
    sub = sub.sort_values("proba", ascending=False).drop_duplicates("ts_code")

    # 基线
    base = (mkd["n_up"] / mkd["n_total"].replace(0, np.nan)).mean()
    print(f"\n=== 涨停潜质观察池 (候选日 {latest}, 预测下一交易日接力) ===")
    print(f"候选 {len(sub)} 只 | 情绪基线涨停率 ~{base*100:.1f}%")
    out = sub.head(25)[["ts_code", "name", "industry", "limit_times", "pct_chg",
                        "turnover_ratio", "net_mf_amount", "lhb_net_amount", "proba"]]
    out["proba"] = (out["proba"] * 100).round(1)
    out["net_mf_amount"] = (out["net_mf_amount"] / 1e8).round(2)
    out["lhb_net_amount"] = (out["lhb_net_amount"] / 1e8).round(2)
    print(out.to_string(index=False))
    # 落盘
    os.makedirs(os.path.join(ROOT, "output"), exist_ok=True)
    sub.to_csv(os.path.join(ROOT, "output", f"limit_upside_pool_{latest}.csv"),
               index=False, encoding="utf-8-sig")
    print(f"\n已存: output/limit_upside_pool_{latest}.csv")

if __name__ == "__main__":
    main()
