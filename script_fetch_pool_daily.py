# -*- coding: utf-8 -*-
"""193 池个股多年日线拉取器 -> data/minute_db/pool_daily.sqlite (表 bars_daily).

源: tushare pro.daily (qfq 由日线本身即未复权, 这里取不复权原始日线).
区间: 2020-01-01 ~ 今 (每只一次调用, 多年全量).

单位约定 (与 bars_1min / vipdoc 一致):
  - OHLC: 元
  - vol: 股    (tushare 返回"手", 这里 *100 转股)
  - amount: 元 (tushare 返回"千元", 这里 *1000 转元)

限频: tushare daily 基础限速 ~2 次/分钟 -> 默认 sleep 31s.
幂等: INSERT OR REPLACE, 重跑只补/覆盖.
用法:
  python script_fetch_pool_daily.py               # 增量：只补库内最新日之后的缺口（默认）
  python script_fetch_pool_daily.py --full        # 强制全量 2020~今 重拉
  python script_fetch_pool_daily.py --start 20240101 --sleep 31
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "minute_db" / "pool_daily.sqlite"


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(str(DB))
    con.execute(
        """CREATE TABLE IF NOT EXISTS bars_daily(
            ts_code    TEXT,
            trade_date TEXT,
            open       REAL,
            high       REAL,
            low        REAL,
            close      REAL,
            vol        REAL,
            amount     REAL,
            source     TEXT,
            PRIMARY KEY(ts_code, trade_date))"""
    )
    return con


def get_pro():
    token = os.environ.get("TUSHARE_TOKEN")
    if not token and (ROOT / "tushare_token.txt").exists():
        token = (ROOT / "tushare_token.txt").read_text(encoding="utf-8").strip()
    if not token:
        raise SystemExit("缺 TUSHARE_TOKEN / tushare_token.txt")
    return ts.pro_api(token)


def fetch_one(pro, ts_code: str, start: str, end: str):
    df = pro.daily(ts_code=ts_code, start_date=start, end_date=end)
    if df is None or df.empty:
        return None
    df = df[["trade_date", "open", "high", "low", "close", "vol", "amount"]].copy()
    df["vol"] = df["vol"] * 100.0          # 手 -> 股
    df["amount"] = df["amount"] * 1000.0   # 千元 -> 元
    df["trade_date"] = df["trade_date"].astype(str)
    return df


def upsert(con, ts_code, df) -> int:
    rows = [
        (ts_code, r.trade_date, float(r.open), float(r.high), float(r.low),
         float(r.close), float(r.vol), float(r.amount), "tushare")
        for r in df.itertuples()
    ]
    con.executemany(
        "INSERT OR REPLACE INTO bars_daily VALUES(?,?,?,?,?,?,?,?,?)", rows
    )
    con.commit()
    return len(rows)


def last_date(con: sqlite3.Connection, ts_code: str) -> str | None:
    """库内该代码最新 trade_date（YYYYMMDD），无则 None。"""
    row = con.execute(
        "SELECT MAX(trade_date) FROM bars_daily WHERE ts_code=?", (ts_code,)
    ).fetchone()
    return row[0] if row and row[0] else None


def latest_trade_day(pro) -> str | None:
    """最近一个交易日（YYYYMMDD），失败返回 None。"""
    end = datetime.now().strftime("%Y%m%d")
    start = (pd.Timestamp(end) - pd.Timedelta(days=15)).strftime("%Y%m%d")
    try:
        cal = pro.trade_cal(exchange="SSE", start_date=start, end_date=end, is_open="1")
        days = sorted(cal["cal_date"].astype(str).tolist())
        return days[-1] if days else None
    except Exception:
        return None


def main() -> None:
    ap = argparse.ArgumentParser(description="193池多年日线(tushare) -> pool_daily.sqlite")
    ap.add_argument("--start", default="20200101")
    ap.add_argument("--end", default="")
    ap.add_argument("--sleep", type=float, default=31.0)
    ap.add_argument("--full", action="store_true", help="强制全量重拉（默认增量只补缺口）")
    args = ap.parse_args()

    from universe import CANDIDATE_TS_CODES
    codes = list(CANDIDATE_TS_CODES)
    end = args.end or datetime.now().strftime("%Y%m%d")
    incremental = not args.full

    pro = get_pro()
    con = connect()
    latest = latest_trade_day(pro) if incremental else None
    print(f"[daily/tushare] {len(codes)} 只, 模式={'增量' if incremental else '全量'}, "
          f"区间 {args.start}~{end}, 最新交易日={latest}", flush=True)

    ok = 0
    skipped = 0
    fail = []
    for code in codes:
        start = args.start
        if incremental:
            last = last_date(con, code)
            if last and latest and last >= latest:
                skipped += 1
                continue
            if last:
                start = last  # 从库内最新日补起，INSERT OR REPLACE 覆盖重叠日
        try:
            df = fetch_one(pro, code, start, end)
            if df is not None and not df.empty:
                n = upsert(con, code, df)
                ok += 1
                print(f"  {code}: +{n} 行, {df['trade_date'].min()}~{df['trade_date'].max()}", flush=True)
            else:
                fail.append(code)
                print(f"  {code}: 空", flush=True)
        except Exception as e:  # noqa: BLE001
            fail.append(code)
            print(f"  {code}: ERR {type(e).__name__}: {e}", flush=True)
        time.sleep(args.sleep)

    print(f"[done] ok={ok} skip={skipped} fail={len(fail)} {fail}", flush=True)
    con.close()


if __name__ == "__main__":
    main()
