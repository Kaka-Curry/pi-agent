#!/usr/bin/env python3
"""C: 收益导向(reg_rank)选股池 —— 用收益分对全市场打分，出次日选股池，与打板池并排对照。
audit-only，不改主链。

模型: LGBMRegressor, y = 次日收益的当日截面 rank；训练窗口 = 最近 TRAIN_DAYS 交易日。
执行口径: T-1 收盘打分 -> 次日候选；与打板池同源过滤(剔ST/退市/北交所/T日封板/低流动性)。

输出: output/nextday_limitup_ret_pool_<T-1>.csv  (+ 控制台并排对照)
数据来源: 本机全A面板 / 通达信本地数据。不构成投资建议。
"""
import os, sys
import numpy as np, pandas as pd
import lightgbm as lgb
import ml_nextday_limitup as M
from ml_nextday_limitup_exec_board import limit_pct

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "output")
TRAIN_DAYS = 63
TOP_N = 30
PARAMS = dict(n_estimators=300, learning_rate=0.05, num_leaves=31, max_depth=-1,
              subsample=0.8, colsample_bytree=0.8, random_state=42, verbose=-1)


def train_reg_rank():
    """用最近 TRAIN_DAYS 交易日训练 reg_rank，标签 = 次日收益截面 rank。"""
    df = M.build_dataset()
    df = df.sort_values(["ts_code", "date"])
    df["ret_next"] = df.groupby("ts_code", sort=False)["ret_1d"].shift(-1)
    df = df.dropna(subset=["ret_next"])
    dates = np.sort(df["date"].unique())
    tr = df[df["date"] >= dates[-TRAIN_DAYS]].copy()
    y = tr.groupby("date")["ret_next"].rank(pct=True).values
    m = lgb.LGBMRegressor(**PARAMS)
    m.fit(tr[M.FEATS].values, y)
    print(f"reg_rank 训练: 窗口 {tr['date'].min()}~{tr['date'].max()} | 样本 {len(tr)}")
    return m


def predict_pool(model, asof=None, top_n=TOP_N):
    p = M.load_panel()
    p["date"] = p["date"].astype("int64")
    latest = int(asof) if asof else int(p["date"].max())
    if latest not in set(p["date"].unique()):
        raise SystemExit(f"[!] 无该 T-1 日期: {latest}")
    p = M.add_features(p)
    p = M.add_industry_sentiment(p)
    cand = p[p["date"] == latest].dropna(subset=M.FEATS).copy()
    cand["pred"] = model.predict(cand[M.FEATS].values)

    # 与打板池同源过滤
    nm = pd.read_csv(os.path.join(ROOT, "data", "stock_basic_L.csv"),
                     usecols=["ts_code", "name"], encoding="utf-8-sig")
    nm = nm.dropna().drop_duplicates("ts_code")
    cand = cand.merge(nm, on="ts_code", how="left")
    cand["name"] = cand["name"].fillna("")
    lp = limit_pct(cand["ts_code"], cand["name"])
    pc = cand["pre_close"].replace(0, np.nan)
    cand["is_lu_D"] = (cand["close"] / pc - 1) >= lp * 0.98
    cand = cand[~cand["is_lu_D"]]                              # T日封板买不到
    cand = cand[~cand["name"].str.strip().eq("")]
    cand = cand[~cand["name"].str.contains("ST", case=False)]
    cand = cand[~cand["ts_code"].str.endswith(".BJ")]
    cand = cand[cand["amount"] >= 5e4]
    cand = cand.sort_values("pred", ascending=False).head(top_n)

    # 收益分的截面分位(便于读: 越接近1越看好)
    allp = p[p["date"] == latest].dropna(subset=M.FEATS).copy()
    allp["pred"] = model.predict(allp[M.FEATS].values)
    allp["pct_rank"] = allp["pred"].rank(pct=True)
    cand = cand.merge(allp[["ts_code", "pct_rank"]], on="ts_code", how="left")

    out = cand[["ts_code", "name", "industry", "pred", "pct_rank",
                "ret_5d", "ret_1d", "amount_ratio", "close"]].copy()
    out["ret_5d"] = (out["ret_5d"] * 100).round(1)
    out["ret_1d"] = (out["ret_1d"] * 100).round(1)
    out["amount_ratio"] = out["amount_ratio"].round(2)
    out["pct_rank"] = (out["pct_rank"] * 100).round(1)
    out = out.rename(columns={"pred": "收益分", "pct_rank": "收益分位%",
                              "ret_5d": "5日涨幅%", "ret_1d": "当日涨幅%"})

    print(f"\n=== 收益导向(reg_rank) 选股池 Top{top_n} (T-1={latest} 收盘; 非交易信号) ===")
    pd.set_option("display.width", 200, "display.max_colwidth", 12)
    print(out.to_string(index=False))
    f = os.path.join(OUT, f"nextday_limitup_ret_pool_{latest}.csv")
    out.to_csv(f, index=False, encoding="utf-8-sig")
    print(f"已存 {f}")
    return latest, out


def compare(latest, ret_pool):
    """与打板池并排对照。"""
    bf = os.path.join(OUT, f"nextday_limitup_pool_{latest}.csv")
    if not os.path.exists(bf):
        print(f"[i] 无打板池对照文件: {bf}")
        return None
    board = pd.read_csv(bf, encoding="utf-8-sig")
    bset = set(board["ts_code"]); rset = set(ret_pool["ts_code"])
    ov = bset & rset
    print(f"\n=== 并排对照 (T-1={latest}) ===")
    print(f"打板池 {len(bset)} 只 | 收益池 {len(rset)} 只 | 重叠 {len(ov)} 只")
    print(f"重叠票: {sorted(ov)}")
    print(f"打板池平均5日涨幅: {board['ret_5d'].mean():+.1f}% | "
          f"收益池平均5日涨幅: {ret_pool['5日涨幅%'].mean():+.1f}%")
    return {"board_n": len(bset), "ret_n": len(rset), "overlap": sorted(ov),
            "board_ret5": float(board["ret_5d"].mean()),
            "ret_ret5": float(ret_pool["5日涨幅%"].mean())}


if __name__ == "__main__":
    asof = sys.argv[1] if len(sys.argv) > 1 else None
    m = train_reg_rank()
    latest, rp = predict_pool(m, asof=asof)
    cmp = compare(latest, rp)
    if cmp:
        import json
        with open(os.path.join(OUT, "dsh_nextday_limitup_ret_pool_cmp.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"latest": latest, **cmp}, f, ensure_ascii=False, indent=2)
        print("已存 output/dsh_nextday_limitup_ret_pool_cmp.json")
