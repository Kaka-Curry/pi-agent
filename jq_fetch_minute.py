# -*- coding: utf-8 -*-
"""聚宽 jqdatasdk 拉 1 分钟线 → pool_1min.sqlite（深历史）。

JoinQuant 1分钟线可回溯多年（取决于订阅），volume=股 / money=元，与 bars_1min 规范一致。

用法：
  export JQ_USER=你的聚宽账号
  export JQ_PASS=你的聚宽密码
  python jq_fetch_minute.py --start 2024-01-01 --limit 5   # 先试 5 只
  python jq_fetch_minute.py --start 2024-01-01             # 全量 193 只

断点续跑：已入库的 (ts_code, trade_date) 自动跳过。
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

import jqdatasdk as jq

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "minute_db" / "pool_1min.sqlite"
CHUNK_DAYS = 30  # 聚宽单次分钟数据量限制，按 ~30 自然日切段

# 频率 → 表名
FREQ_TABLE = {"1m": "bars_1min", "5m": "bars_5min", "15m": "bars_15min", "30m": "bars_30min"}


def ts_to_jq(ts_code: str) -> str:
    code, mkt = ts_code.upper().split(".")
    suffix = {"SH": "XSHG", "SZ": "XSHE", "BJ": "BSE"}.get(mkt, "XSHG")
    return f"{code}.{suffix}"


def connect(table: str) -> sqlite3.Connection:
    con = sqlite3.connect(str(DB))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {table} (
            ts_code TEXT NOT NULL,
            trade_time TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL,
            vol REAL, amount REAL, source TEXT,
            PRIMARY KEY (ts_code, trade_time)
        )
        """
    )
    con.execute(
        f"CREATE INDEX IF NOT EXISTS idx_{table}_date_code ON {table}(trade_date, ts_code)"
    )
    return con


def have_dates(con: sqlite3.Connection, table: str, ts_code: str, dates: list[str]) -> set[str]:
    q = ",".join("?" * len(dates))
    rows = con.execute(
        f"SELECT DISTINCT trade_date FROM {table} WHERE ts_code=? AND trade_date IN ({q})",
        [ts_code, *dates],
    ).fetchall()
    return {r[0] for r in rows}


def upsert(con: sqlite3.Connection, table: str, ts_code: str, df: pd.DataFrame) -> int:
    """df: index=datetime, columns=[open,high,low,close,volume,money]"""
    rows = []
    for t, r in df.iterrows():
        rows.append((
            ts_code,
            t.strftime("%Y-%m-%d %H:%M:%S"),
            t.strftime("%Y-%m-%d"),
            float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
            float(r["volume"]), float(r["money"]),
            "joinquant",
        ))
    con.executemany(
        f"""
        INSERT INTO {table} (ts_code, trade_time, trade_date, open, high, low, close, vol, amount, source)
        VALUES (?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(ts_code, trade_time) DO UPDATE SET
          open=excluded.open, high=excluded.high, low=excluded.low, close=excluded.close,
          vol=excluded.vol, amount=excluded.amount, source=excluded.source
        """,
        rows,
    )
    con.commit()
    return len(rows)


def fetch_one(ts_code: str, start: str, end: str, freq: str) -> pd.DataFrame | None:
    jq_code = ts_to_jq(ts_code)
    try:
        df = jq.get_price(
            jq_code, start_date=start, end_date=end, frequency=freq,
            fields=["open", "high", "low", "close", "volume", "money"],
            skip_paused=False, fq=None,
        )
    except Exception as e:
        print(f"  {ts_code} 失败 {start}~{end}: {type(e).__name__}: {str(e)[:60]}")
        return None
    if df is None or df.empty:
        return None
    df.index = pd.to_datetime(df.index)
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2024-01-01")
    ap.add_argument("--end", default="")
    ap.add_argument("--freq", default="15m", choices=["1m", "5m", "15m", "30m"])
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    table = FREQ_TABLE[args.freq]
    print(f"频率: {args.freq} → 表 {table}")

    user = os.environ.get("JQ_USER")
    pwd = os.environ.get("JQ_PASS")
    if not user or not pwd:
        raise SystemExit("请先 export JQ_USER=账号 JQ_PASS=密码")

    if not jq.auth(user, pwd):
        raise SystemExit("聚宽登录失败，检查账号密码")

    from universe import CANDIDATE_TS_CODES
    codes = list(CANDIDATE_TS_CODES)
    if args.limit:
        codes = codes[: args.limit]

    end = args.end or datetime.now().strftime("%Y-%m-%d")
    # 按 ~30 自然日切段
    ranges = []
    cur = pd.Timestamp(args.start)
    end_ts = pd.Timestamp(end)
    while cur < end_ts:
        nxt = min(cur + pd.Timedelta(days=CHUNK_DAYS), end_ts)
        ranges.append((cur.strftime("%Y-%m-%d"), nxt.strftime("%Y-%m-%d")))
        cur = nxt

    con = connect(table)
    total = 0
    for i, ts_code in enumerate(codes, 1):
        # 断点续跑：检查已有日期
        all_dates = []
        for a, b in ranges:
            all_dates += [d.strftime("%Y-%m-%d") for d in pd.date_range(a, b, freq="D")]
        have = have_dates(con, table, ts_code, all_dates)
        n = 0
        for a, b in ranges:
            # 该段若全部日期已有则跳过（粗粒度）
            seg_dates = {d.strftime("%Y-%m-%d") for d in pd.date_range(a, b, freq="D")}
            if seg_dates.issubset(have):
                continue
            df = fetch_one(ts_code, a, b, args.freq)
            if df is not None and not df.empty:
                n += upsert(con, table, ts_code, df)
            time.sleep(0.4)
        if n:
            total += n
            print(f"  [{i}/{len(codes)}] {ts_code}: +{n} 行", flush=True)
        elif i % 10 == 0:
            print(f"  [{i}/{len(codes)}] {ts_code}: 无新数据/已齐", flush=True)

    print(f"完成，共新增 {total} 行")
    con.close()


if __name__ == "__main__":
    main()
