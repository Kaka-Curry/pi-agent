#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
script_fetch_pool_min15_tushare.py
用 tushare stk_mins 把 15 分钟历史往前补到 data/minute_db/pool_min15.sqlite 的 bars_min 表。

背景 / 为什么用 tushare：
- Sina 15min 单只硬上限 1970 根（≈124 交易日），已封顶，无法再往前推；
- 东财 push2his 在本环境被网络层封死（HTTP=000 / RemoteDisconnected）；
- tdx-connector / westock-mcp 的 data_kline 对分钟周期无视 start/end，只回最近一日；
- tushare stk_mins 支持 start/end + freq='15min'，是免费源里唯一能拿 2025 年深历史的通道。

约束：
- stk_mins 限流极严：正常 1 次/分钟，连续触发会罚到 1 次/小时。
- 单只一次调用可覆盖整段窗口（100 交易日 × 16 根 ≈ 1600 行 < 8000 上限），故 1 次/只。
- 193 只 ≈ 3.5 小时（1 次/分钟节奏）；若被罚到 1 次/小时则自动退避，进度变慢但持续推进。

去重：bars_min 主键 (ts_code, trade_time) + INSERT OR IGNORE，tushare 行不会覆盖 Sina 行。
量纲：tushare 原始 vol=手 / amount=千元，归一化为 vol=股(×100) / amount=元(×1000)，与 Sina 一致。
断点续跑：已存在 source='tushare' 且覆盖 ≥100 交易日的 ts_code 自动跳过；中断后重跑即可续。
"""
from __future__ import annotations
import argparse
import os
import sqlite3
import time
from pathlib import Path

import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "minute_db" / "pool_min15.sqlite"
CSV_DIR = ROOT / "data" / "minute_bars_15_tushare"

# 目标窗口：覆盖现有最早 2026-03-03 之前 100 交易日 ≈ 从 2025-09-01 起
WIN_START = "20250901 09:00:00"
WIN_END = "20260302 19:00:00"
PERIOD = 15
SLEEP_MIN = 60        # 尊重 1 次/分钟
SLEEP_HOUR = 1800     # 罚至 1 次/小时时退避 30 分钟再试


def get_pro():
    tok = os.environ.get("TUSHARE_TOKEN")
    if not tok and (ROOT / "tushare_token.txt").exists():
        tok = (ROOT / "tushare_token.txt").read_text(encoding="utf-8").strip()
    if not tok:
        raise SystemExit("缺 TUSHARE_TOKEN / tushare_token.txt")
    return ts.pro_api(tok)


def load_codes(con: sqlite3.Connection, force: bool) -> list[str]:
    codes = [r[0] for r in con.execute(
        "SELECT DISTINCT ts_code FROM bars_min ORDER BY ts_code")]
    if force:
        return codes
    done = set()
    for ts_code, nd in con.execute(
        "SELECT ts_code, COUNT(DISTINCT trade_date) FROM bars_min "
        "WHERE source='tushare' GROUP BY ts_code"):
        if nd >= 100:
            done.add(ts_code)
    return [c for c in codes if c not in done]


def to_rows(df: pd.DataFrame) -> list[tuple]:
    rows = []
    for _, r in df.iterrows():
        tt = str(r["trade_time"])
        # 归一化量纲：tushare vol=手->股(×100), amount=千元->元(×1000)
        vol = float(r["vol"]) * 100.0
        amount = float(r["amount"]) * 1000.0
        rows.append((
            r["ts_code"], tt, tt[:10],
            float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
            vol, amount, "tushare", PERIOD,
        ))
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="忽略已完成标记，全量重拉")
    ap.add_argument("--sleep", type=float, default=SLEEP_MIN, help="成功调用后的节奏间隔(秒)")
    ap.add_argument("--no-csv", action="store_true", help="不写 CSV 镜像")
    args = ap.parse_args()

    con = sqlite3.connect(DB)
    pro = get_pro()
    codes = load_codes(con, args.force)
    print(f"[tushare] 待补 {len(codes)} 只, window {WIN_START[:8]}~{WIN_END[:8]}, db={DB}", flush=True)
    if not args.no_csv:
        CSV_DIR.mkdir(parents=True, exist_ok=True)

    ok = 0
    fail = 0
    consec_hour = 0  # 连续被罚到 1次/小时的计数，超过阈值整体退出
    MAX_CONSEC_HOUR = 20  # 约 20×30min=10h 仍被限流则放弃，避免空转
    for i, code in enumerate(codes, 1):
        while True:
            try:
                df = pro.stk_mins(ts_code=code, freq="15min",
                                  start_date=WIN_START, end_date=WIN_END)
                if df is None or df.empty:
                    print(f"  [{i}/{len(codes)}] {code} EMPTY", flush=True)
                    fail += 1
                    break
                rows = to_rows(df)
                con.executemany(
                    "INSERT OR IGNORE INTO bars_min"
                    "(ts_code,trade_time,trade_date,open,high,low,close,vol,amount,source,period)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
                con.commit()
                if not args.no_csv:
                    df.to_csv(CSV_DIR / f"{code}.csv", index=False)
                print(f"  [{i}/{len(codes)}] {code} +{len(rows)} rows, "
                      f"{df['trade_time'].iloc[0]}~{df['trade_time'].iloc[-1]}", flush=True)
                ok += 1
                consec_hour = 0
                break
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                if "1次/分钟" in msg or "分钟" in msg:
                    consec_hour = 0
                    print(f"  RATE_MIN {code}, sleep {args.sleep}s", flush=True)
                    time.sleep(args.sleep)
                    continue
                if "1次/小时" in msg or "小时" in msg:
                    consec_hour += 1
                    print(f"  RATE_HOUR {code} (连续{consec_hour}/{MAX_CONSEC_HOUR}), sleep {SLEEP_HOUR}s", flush=True)
                    if consec_hour > MAX_CONSEC_HOUR:
                        print(f"[tushare] 持续被限流 {MAX_CONSEC_HOUR} 次，整体退出。稍后重跑续接。", flush=True)
                        con.close()
                        return
                    time.sleep(SLEEP_HOUR)
                    continue
                print(f"  ERR {code}: {msg[:160]}", flush=True)
                fail += 1
                break
        time.sleep(args.sleep)  # 按 1 次/分钟节奏

    print(f"[tushare] DONE ok={ok} fail={fail}", flush=True)
    con.close()


if __name__ == "__main__":
    main()
