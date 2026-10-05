"""
mainline_orthogonalize_realindustry.py — §17 增强：用 tushare 真实110行业重做 mainline 正交化检验。
对比原 mainline_orthogonalize_check.py（自造80组），确认"mainline是行业beta非选股alpha"结论稳健。
数据：input_data_with_factors.csv(187宇宙面板) + data/all_a/industry_map.csv(真实行业)
输出：data/orthogonalize_realindustry.json
"""
import json
import numpy as np
import pandas as pd

ROOT = "/Users/kaka/stock 0518/adaptive_factor_search"
PANEL = f"{ROOT}/data/input_data_with_factors.csv"
IND = f"{ROOT}/data/all_a/industry_map.csv"
OUT = f"{ROOT}/data/orthogonalize_realindustry.json"


def load():
    df = pd.read_csv(PANEL)
    print("面板列:", [c for c in df.columns if c in
          ["ts_code", "trade_date", "ret_1d", "sector_ret_20d", "vol_20d", "amount"]])
    ind = pd.read_csv(IND)
    ind["ts_code"] = ind["ts_code"].astype(str).str.strip()
    df["ts_code"] = df["ts_code"].astype(str).str.strip()
    df = df.merge(ind[["ts_code", "industry"]], on="ts_code", how="left")
    # 截面日期
    df["trade_date"] = df["trade_date"].astype(str)
    dates = sorted(df["trade_date"].unique())
    return df, dates


def fwd_ret(df, n=5):
    df = df.sort_values(["ts_code", "trade_date"])
    df["fwd"] = df.groupby("ts_code")["ret_1d"].transform(
        lambda s: (1 + s).shift(-1).rolling(n).apply(np.prod, raw=True) - 1)
    return df


def main():
    df, dates = load()
    df = fwd_ret(df)
    df = df.dropna(subset=["fwd", "sector_ret_20d"])
    # 基准：面板内等权截面均值
    base = df.groupby("trade_date")["fwd"].mean()
    # 再平衡月频（取每月最后一个交易日）
    month_end = df.groupby(df["trade_date"].str[:7])["trade_date"].transform("max")
    reb = df[df["trade_date"] == month_end]

    # 1) 原始 mainline：每月按 sector_ret_20d 选 Top10
    raw_rets = []
    # 2) 行业中性 mainline：每真实行业选该行业内 score 最高1只
    neutral_rets = []
    # 行业因子收益 + 权重（用于分解）
    secfac = {}   # date -> {industry: mean fwd}
    weights = {}  # date -> {industry: weight}
    for d, g in reb.groupby("trade_date"):
        g = g.dropna(subset=["sector_ret_20d", "fwd"])
        if len(g) < 5:
            continue
        g = g.sort_values("sector_ret_20d", ascending=False)
        top = g.head(10)
        w = 1.0 / len(top)
        pr = (top["fwd"] * w).sum()
        raw_rets.append(pr - base[d])
        # 行业中性
        gn = g.sort_values(["industry", "sector_ret_20d"], ascending=[True, False]) \
               .groupby("industry").head(1)
        wn = 1.0 / len(gn)
        pn = (gn["fwd"] * wn).sum()
        neutral_rets.append(pn - base[d])
        # 分解数据
        secfac[d] = g.groupby("industry")["fwd"].mean().to_dict()
        weights[d] = gn.groupby("industry")["fwd"].apply(lambda x: wn).to_dict() \
            if False else {ind: wn for ind in gn["industry"].unique()}

    raw = np.array(raw_rets); neu = np.array(neutral_rets)
    # 3) 精确分解：组合收益 = Σ 行业权重 × 行业均值fwd + 残差(行业内选股alpha)
    resid = []
    for d in secfac:
        port = neu[list(secfac.keys()).index(d)] + base[d]  # 行业中性组合绝对收益
        # 组合绝对收益 = Σ w_i * fwd_i (行业中性组合)
        g = reb[reb["trade_date"] == d].dropna(subset=["sector_ret_20d", "fwd"])
        gn = g.sort_values(["industry", "sector_ret_20d"], ascending=[True, False]) \
               .groupby("industry").head(1)
        wn = 1.0 / len(gn)
        sec_part = sum(wn * secfac[d][ind] for ind in gn["industry"].unique()
                       if ind in secfac[d])
        resid.append(port - sec_part)
    resid = np.array(resid)

    res = {
        "n_periods": int(len(raw)),
        "raw_mainline_mean_excess_pp": round(float(raw.mean() * 100), 4),
        "raw_mainline_win_vs_base": round(float((raw > 0).mean()), 4),
        "sector_neutral_mean_excess_pp": round(float(neu.mean() * 100), 4),
        "sector_neutral_win_vs_base": round(float((neu > 0).mean()), 4),
        "decomposition": {
            "industry_explained_excess_pp": round(float(neu.mean() * 100), 4),
            "pure_within_industry_alpha_pp": round(float(resid.mean() * 100), 4),
            "pure_alpha_t": round(float(resid.mean() / (resid.std() / np.sqrt(len(resid)))), 2),
        },
        "real_industry_count": int(df["industry"].nunique()),
    }
    with open(OUT, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
