#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全A日线面板拉取 —— tushare pro 按交易日批量(一次拿全市场)。
优于逐只新浪源：一次调用拿当天所有股票，且带 total_mv/circ_mv/pe/pb + adj_factor(复权因子)。

用法：
  python fetch_all_a_tushare.py cal          # 生成交易日历(要拉的天数)
  python fetch_all_a_tushare.py full         # 按日批量拉取(断点续传)
  python fetch_all_a_tushare.py build        # 合并 byday/*.parquet -> 统一长表面板

数据源：
  pro.daily(trade_date)       OHLC/pct_chg/vol/amount   (~5540行/天)
  pro.daily_basic(trade_date) total_mv/circ_mv/pe/pb/turnover_rate
  pro.adj_factor(trade_date)  复权因子(qfq/hfq 用)
"""
import os
import sys
import time
import datetime

import pandas as pd
import tushare as ts

# 代理绕过（必需）：Tushare Pro 走明文 HTTP（http://api.tushare.pro），
# 本机系统代理转发明文 HTTP 会污染响应体 → JSONDecodeError(
#   "Expecting value: line 1 column 1 (char 0)")。
from tushare_secrets import ensure_tushare_no_proxy, get_tushare_token  # noqa: E402

ensure_tushare_no_proxy()

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "data", "all_a")
BYDAY = os.path.join(OUT, "byday")
os.makedirs(BYDAY, exist_ok=True)

START = "20220101"

pro = ts.pro_api(get_tushare_token() or None)

BASIC_FIELDS = "ts_code,trade_date,turnover_rate,pe,pb,ps,total_mv,circ_mv"


def today_str():
    return datetime.date.today().strftime("%Y%m%d")


def get_cal(end=None):
    end = end or today_str()
    cal = pro.trade_cal(exchange="SSE", start_date=START, end_date=end, is_open="1")
    days = sorted(cal["cal_date"].tolist())
    path = os.path.join(OUT, "trade_days.csv")
    pd.DataFrame({"trade_date": days}).to_csv(path, index=False)
    print(f"[cal] {len(days)} 个交易日 {days[0]}->{days[-1]} -> {path}")
    return days


def _retry(fn, trade_date, tries=4):
    for k in range(tries):
        try:
            r = fn(trade_date=trade_date)
            if r is not None and len(r) > 0:
                return r
            return None
        except Exception as e:
            wait = 2.0 * (k + 1)
            if "每分钟" in str(e) or "limit" in str(e).lower() or "频率" in str(e):
                wait = 60.0  # 触发分钟限流，歇一分钟
            print(f"    重试{k+1} {trade_date} {getattr(fn,'__name__','?')} {repr(e)[:80]} 等{wait:.0f}s")
            time.sleep(wait)
    return None


def fetch_day(d):
    dly = _retry(pro.daily, d)
    if dly is None:
        return None
    bas = _retry(lambda trade_date: pro.daily_basic(trade_date=trade_date, fields=BASIC_FIELDS), d)
    adj = _retry(pro.adj_factor, d)
    df = dly[["ts_code", "trade_date", "open", "high", "low", "close",
              "pre_close", "pct_chg", "vol", "amount"]].copy()
    if adj is not None:
        df = df.merge(adj[["ts_code", "adj_factor"]], on="ts_code", how="left")
    if bas is not None:
        keep = [c for c in ["ts_code", "turnover_rate", "pe", "pb", "ps", "total_mv", "circ_mv"] if c in bas.columns]
        df = df.merge(bas[keep], on="ts_code", how="left")
    return df


def run_full():
    days = get_cal() if not os.path.exists(os.path.join(OUT, "trade_days.csv")) \
        else pd.read_csv(os.path.join(OUT, "trade_days.csv"))["trade_date"].astype(str).tolist()
    done = {f[:-8] for f in os.listdir(BYDAY) if f.endswith(".parquet")}
    todo = [d for d in days if d not in done]
    print(f"[full] 总={len(days)} 已完成={len(done)} 待拉={len(todo)}")
    ok = err = 0
    t0 = time.time()
    for i, d in enumerate(todo):
        df = fetch_day(d)
        if df is not None and len(df) > 0:
            df.to_parquet(os.path.join(BYDAY, f"{d}.parquet"), index=False)
            ok += 1
        else:
            err += 1
            print(f"  [空] {d}")
        time.sleep(0.05)
        if (i + 1) % 100 == 0:
            el = time.time() - t0
            eta = el / (i + 1) * (len(todo) - i - 1)
            print(f"  [进度] {i+1}/{len(todo)} ok={ok} err={err} 用时{el/60:.1f}min ETA{eta/60:.1f}min")
    print(f"[full] 完成 ok={ok} err={err} 总用时{(time.time()-t0)/60:.1f}min")


def run_update():
    """每日增量：刷新交易日历到今天，只拉缺失的新交易日(+重建面板)。"""
    get_cal()  # 覆盖 trade_days.csv 到今天
    run_full()  # 跳过已有，仅拉新交易日
    run_build()  # 重建统一面板


def run_build():
    files = sorted(f for f in os.listdir(BYDAY) if f.endswith(".parquet"))
    print(f"[build] 合并 {len(files)} 个交易日...")
    parts = []
    for i, f in enumerate(files):
        parts.append(pd.read_parquet(os.path.join(BYDAY, f)))
        if (i + 1) % 200 == 0:
            print(f"  读取 {i+1}/{len(files)}")
    panel = pd.concat(parts, ignore_index=True)
    panel["trade_date"] = panel["trade_date"].astype(str)
    panel["ret_1d"] = panel["pct_chg"] / 100.0
    panel = panel.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    out = os.path.join(OUT, "panel_all_a.parquet")
    panel.to_parquet(out, index=False)
    print(f"[build] 面板 行={len(panel)} 股票={panel.ts_code.nunique()} "
          f"日期={panel.trade_date.min()}->{panel.trade_date.max()} -> {out}")
    print(f"  字段: {list(panel.columns)}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "cal"
    if mode == "cal":
        get_cal()
    elif mode == "full":
        run_full()
    elif mode == "update":
        run_update()
    elif mode == "build":
        run_build()
    else:
        print("未知模式:", mode)
