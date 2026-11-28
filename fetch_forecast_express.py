# -*- coding: utf-8 -*-
"""拉取业绩预告(forecast) + 业绩快报(express) 到 data/。

forecast/express 只支持按 ts_code 或 ann_date 查询（无区间）。
本脚本按 193 池个股遍历，拉全历史，合并落盘。

用法：
  python fetch_forecast_express.py --limit 20 --sleep 1.5   # 先试 20 只
  python fetch_forecast_express.py                          # 全量 193 只
"""
from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parent
OUT_FORECAST = ROOT / "data" / "forecast_pool.csv"
OUT_EXPRESS = ROOT / "data" / "express_pool.csv"


def get_pro():
    token = os.environ.get("TUSHARE_TOKEN")
    if not token and (ROOT / "tushare_token.txt").exists():
        token = (ROOT / "tushare_token.txt").read_text(encoding="utf-8").strip()
    if not token:
        raise SystemExit("缺 TUSHARE_TOKEN / tushare_token.txt")
    return ts.pro_api(token)


def fetch_all(pro, codes: list[str], api: str, sleep_s: float) -> pd.DataFrame:
    rows = []
    for i, code in enumerate(codes, 1):
        for attempt in range(3):
            try:
                df = getattr(pro, api)(ts_code=code)
                if df is not None and len(df):
                    rows.append(df)
                break
            except Exception as e:
                msg = str(e)
                if "积分" in msg or "权限" in msg:
                    print(f"  [{i}/{len(codes)}] {code} 无权限: {msg[:40]}")
                    break
                if attempt == 2:
                    print(f"  [{i}/{len(codes)}] {code} 失败: {msg[:50]}")
                else:
                    time.sleep(3)
        if i % 20 == 0:
            print(f"  [{i}/{len(codes)}] 已处理", flush=True)
        time.sleep(sleep_s)
    if not rows:
        return pd.DataFrame()
    return pd.concat(rows, ignore_index=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="只拉前 N 只（0=全量）")
    ap.add_argument("--sleep", type=float, default=1.5)
    args = ap.parse_args()

    from universe import CANDIDATE_TS_CODES
    codes = list(CANDIDATE_TS_CODES)
    if args.limit:
        codes = codes[: args.limit]

    pro = get_pro()
    print(f"拉取 {len(codes)} 只 forecast...", flush=True)
    fc = fetch_all(pro, codes, "forecast", args.sleep)
    print(f"拉取 {len(codes)} 只 express...", flush=True)
    ex = fetch_all(pro, codes, "express", args.sleep)

    if len(fc):
        fc.to_csv(OUT_FORECAST, index=False)
        print(f"✅ forecast: {len(fc)} 行 → {OUT_FORECAST}")
    if len(ex):
        ex.to_csv(OUT_EXPRESS, index=False)
        print(f"✅ express: {len(ex)} 行 → {OUT_EXPRESS}")
    if len(fc):
        print("forecast type 分布:")
        print(fc["type"].value_counts().to_string() if "type" in fc.columns else "(无 type 列)")


if __name__ == "__main__":
    main()
