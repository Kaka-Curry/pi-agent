"""
build_all_a_panel.py — 合并全A日线(tushare byday parquet) -> 长表 + 收益矩阵。
供 §160 跨截面RankIC / §161 真分散重校准。
输入：data/all_a/byday/{YYYYMMDD}.parquet (tushare pro 按日批量) + data/all_a/industry_map.csv
输出：
  data/all_a/panel_long.parquet  : ts_code,date,open,high,low,pre_close,close,ret_1d,amount,turnover_rate,total_mv,circ_mv,pe,pb,industry,market
  data/all_a/ret_matrix.parquet  : date x ts_code 日收益矩阵(date=YYYYMMDD字符串)
用法：python build_all_a_panel.py
"""
import glob
import os

import pandas as pd

ROOT = "/Users/kaka/stock 0518/adaptive_factor_search"
BYDAY = f"{ROOT}/data/all_a/byday"
IND = f"{ROOT}/data/all_a/industry_map.csv"


def main():
    files = sorted(glob.glob(f"{BYDAY}/*.parquet"))
    print(f"读取 {len(files)} 个交易日 parquet ...")
    parts = []
    for i, f in enumerate(files):
        try:
            parts.append(pd.read_parquet(f))
        except Exception as e:
            print("  读失败", f, e)
        if (i + 1) % 200 == 0:
            print(f"  {i+1}/{len(files)}")
    df = pd.concat(parts, ignore_index=True)
    df["trade_date"] = df["trade_date"].astype(str)
    df = df.rename(columns={"trade_date": "date"})
    df["ret_1d"] = df["pct_chg"] / 100.0
    df["ts_code"] = df["ts_code"].astype(str).str.strip()
    print("合并后行数:", len(df), "股票:", df.ts_code.nunique(),
          "日期:", df.date.min(), "->", df.date.max())

    ind = pd.read_csv(IND)
    ind["ts_code"] = ind["ts_code"].astype(str).str.strip()
    df = df.merge(ind[["ts_code", "industry", "market"]], on="ts_code", how="left")

    keep = ["ts_code", "date", "open", "high", "low", "pre_close", "close",
            "ret_1d", "amount", "turnover_rate",
            "total_mv", "circ_mv", "pe", "pb", "industry", "market"]
    keep = [c for c in keep if c in df.columns]
    long = df[keep].dropna(subset=["ret_1d"]).sort_values(["ts_code", "date"]).reset_index(drop=True)
    long.to_parquet(f"{ROOT}/data/all_a/panel_long.parquet", index=False)
    print("panel_long.parquet 行:", len(long), "股票:", long.ts_code.nunique(),
          "行业:", long.industry.nunique())

    # 收益矩阵(供 RankIC / 校准)
    piv = df.pivot_table(index="date", columns="ts_code", values="ret_1d").sort_index()
    piv.to_parquet(f"{ROOT}/data/all_a/ret_matrix.parquet")
    print("ret_matrix 形状:", piv.shape)


if __name__ == "__main__":
    main()
