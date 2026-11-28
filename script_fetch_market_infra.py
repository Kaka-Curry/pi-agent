#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
补齐市场闸门基础设施数据（Tushare）：
  - data/index_000001_daily_full.csv  上证指数
  - data/index_000688_daily_full.csv  科创50
  - data/moneyflow_hsgt_daily.csv     北向资金
  - data/market_amount_daily.csv      两市 A 股成交额（亿）

用法：
  python3 script_fetch_market_infra.py
  python3 script_fetch_market_infra.py --skip-amount   # 跳过较慢的 daily_info 循环

Called by: shell / agent when refreshing market infra; market_gate.py reads the CSVs.
"""

from __future__ import annotations

import argparse
import os
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

# 动态截止日：取当日（trade_cal is_open=1 自动跳过周末/节假日）。
TODAY = datetime.now().strftime("%Y%m%d")


def _token() -> str:
    try:
        from tushare_secrets import get_tushare_token

        t = (get_tushare_token() or "").strip()
        if t:
            return t
    except Exception:
        pass
    t = os.environ.get("TUSHARE_TOKEN", "").strip()
    if t:
        return t
    p = ROOT / "tushare_token.txt"
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    raise SystemExit("需要 TUSHARE_TOKEN 或 tushare_token.txt")


def _csv_last_trade_date(path: Path) -> str | None:
    if not path.exists():
        return None
    df = pd.read_csv(path, usecols=["trade_date"])
    if df.empty:
        return None
    s = df["trade_date"].astype(str).str.replace("-", "", regex=False)
    s = s.str.replace(r"\.0$", "", regex=True)
    return str(s.max())


def fetch_index(pro, ts_code: str, out: Path, ranges: list[tuple[str, str]], *, since_last: bool = False) -> None:
    if since_last and out.exists():
        last = _csv_last_trade_date(out) or "20230101"
        df = pro.index_daily(ts_code=ts_code, start_date=last, end_date=TODAY)
        n = 0 if df is None else len(df)
        print(f"  {ts_code} since {last}: {n}")
        if n:
            old = pd.read_csv(out)
            all_ = pd.concat([old, df], ignore_index=True)
            all_["trade_date"] = (
                all_["trade_date"].astype(str).str.replace("-", "", regex=False).str.replace(r"\.0$", "", regex=True)
            )
            all_ = all_.drop_duplicates("trade_date").sort_values("trade_date")
            all_.to_csv(out, index=False)
            print(f"  wrote {out.name} n={len(all_)} {all_.trade_date.min()}→{all_.trade_date.max()}")
        else:
            print(f"  no new rows {ts_code}")
        return
    frames = []
    for start, end in ranges:
        df = pro.index_daily(ts_code=ts_code, start_date=start, end_date=end)
        n = 0 if df is None else len(df)
        print(f"  {ts_code} {start}-{end}: {n}")
        if n:
            frames.append(df)
        time.sleep(0.12)
    if not frames:
        print(f"  WARN empty {ts_code}")
        return
    all_ = (
        pd.concat(frames, ignore_index=True)
        .drop_duplicates("trade_date")
        .sort_values("trade_date")
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    all_.to_csv(out, index=False)
    print(f"  wrote {out.name} n={len(all_)} {all_.trade_date.min()}→{all_.trade_date.max()}")


def fetch_hsgt(pro, out: Path, *, since_last: bool = False) -> None:
    if since_last and out.exists():
        last = _csv_last_trade_date(out) or "20200101"
        old = pd.read_csv(out)
        df = pro.moneyflow_hsgt(start_date=last, end_date=TODAY)
        n = 0 if df is None else len(df)
        print(f"  hsgt since {last}: {n}")
        if not n:
            print("  no new hsgt rows")
            return
        df = df.copy()
        df["trade_date"] = (
            df["trade_date"].astype(str).str.replace("-", "", regex=False).str.replace(r"\.0$", "", regex=True)
        )
        old["trade_date"] = (
            old["trade_date"].astype(str).str.replace("-", "", regex=False).str.replace(r"\.0$", "", regex=True)
        )
        h = pd.concat([old, df], ignore_index=True)
        h = h.drop_duplicates("trade_date").sort_values("trade_date")
        h.to_csv(out, index=False)
        print(f"  wrote {out.name} n={len(h)} {h.trade_date.min()}→{h.trade_date.max()}")
        return
    frames = []
    end = datetime.now().strftime("%Y-%m-%d")
    starts = pd.date_range("2020-01-01", end, freq="90D")
    for i, s in enumerate(starts):
        e = (starts[i + 1] - pd.Timedelta(days=1)) if i + 1 < len(starts) else pd.Timestamp(end)
        df = pro.moneyflow_hsgt(
            start_date=s.strftime("%Y%m%d"), end_date=e.strftime("%Y%m%d")
        )
        n = 0 if df is None else len(df)
        print(f"  hsgt {s.date()}→{e.date()}: {n}")
        if n:
            frames.append(df)
        time.sleep(0.12)
    if not frames:
        return
    h = (
        pd.concat(frames, ignore_index=True)
        .drop_duplicates("trade_date")
        .sort_values("trade_date")
    )
    h.to_csv(out, index=False)
    print(f"  wrote {out.name} n={len(h)}")


def fetch_market_amount(
    pro, out: Path, start: str = "20240101", end: str | None = None, *, since_last: bool = False
) -> None:
    if end is None:
        end = TODAY
    old_df = pd.DataFrame()
    have: set[str] = set()
    if since_last and out.exists():
        old_df = pd.read_csv(out)
        last = _csv_last_trade_date(out)
        if last:
            start = last
        if not old_df.empty:
            have = set(
                old_df["trade_date"].astype(str).str.replace("-", "", regex=False).str.replace(r"\.0$", "", regex=True)
            )
    cal = pro.trade_cal(exchange="SSE", start_date=start, end_date=end, is_open="1")
    dates = cal["cal_date"].tolist()
    rows = []
    for i, d in enumerate(dates):
        if d in have:
            continue
        try:
            info = pro.daily_info(trade_date=d)
        except Exception as e:
            print(f"  fail {d}: {e}")
            time.sleep(0.4)
            continue
        if info is None or info.empty:
            continue
        sh_a = info[info.ts_code == "SH_A"]
        sz_a = info[info.ts_code == "SZ_A"]
        if sh_a.empty:
            sh_a = info[info.ts_code == "SH_MARKET"]
        if sz_a.empty:
            sz_a = info[info.ts_code == "SZ_MARKET"]
        amt = 0.0
        sh = sz = None
        if not sh_a.empty:
            sh = float(sh_a.iloc[0]["amount"] or 0)
            amt += sh
        if not sz_a.empty:
            sz = float(sz_a.iloc[0]["amount"] or 0)
            amt += sz
        rows.append({"trade_date": d, "amount_yi": amt, "sh": sh, "sz": sz})
        if i % 50 == 0:
            print(f"  amount progress {d} {amt:.0f}亿 n={len(rows)}")
        time.sleep(0.12)
    m = pd.DataFrame(rows) if rows else pd.DataFrame()
    if not old_df.empty:
        old_df = old_df.copy()
        old_df["trade_date"] = old_df["trade_date"].astype(str)
        if not m.empty:
            m["trade_date"] = m["trade_date"].astype(str)
        m = pd.concat([old_df, m], ignore_index=True)
        m = m.drop_duplicates("trade_date").sort_values("trade_date")
    elif not m.empty:
        m = m.sort_values("trade_date")
    m.to_csv(out, index=False)
    print(f"  wrote {out.name} n={len(m)}")


def fetch_limit_daily(
    pro, out: Path, start: str = "20240101", end: str | None = None
) -> None:
    """limit_list_d → 日频涨跌停家数。注意频控：约 0.35s/次。"""
    if end is None:
        end = TODAY
    cal = pro.trade_cal(exchange="SSE", start_date=start, end_date=end, is_open="1")
    dates = cal["cal_date"].tolist()
    existing = {}
    if out.exists():
        old = pd.read_csv(out)
        for _, r in old.iterrows():
            existing[str(int(r["trade_date"]) if str(r["trade_date"]).isdigit() else r["trade_date"])] = {
                "trade_date": r["trade_date"],
                "n_up": int(r["n_up"]),
                "n_down": int(r["n_down"]),
                "n_broken": int(r.get("n_broken", 0)),
                "n_total": int(r.get("n_total", 0)),
            }
    rows = list(existing.values())
    have = set(existing)
    for i, d in enumerate(dates):
        if d in have:
            continue
        try:
            df = pro.limit_list_d(trade_date=d)
        except Exception as e:
            print(f"  fail {d}: {e}")
            time.sleep(0.6)
            continue
        if df is None or df.empty:
            rows.append({"trade_date": d, "n_up": 0, "n_down": 0, "n_broken": 0, "n_total": 0})
        else:
            vc = df["limit"].astype(str).value_counts()
            rows.append(
                {
                    "trade_date": d,
                    "n_up": int(vc.get("U", 0)),
                    "n_down": int(vc.get("D", 0)),
                    "n_broken": int(vc.get("Z", 0)),
                    "n_total": int(len(df)),
                }
            )
        if i % 40 == 0:
            print(f"  limit progress {d} n={len(rows)}")
        time.sleep(0.35)
    m = pd.DataFrame(rows)
    if not m.empty:
        # 旧文件 trade_date 可能是 int、新拉取是 str，统一转 str 再排序
        m["trade_date"] = m["trade_date"].astype(str)
        m = m.drop_duplicates("trade_date").sort_values("trade_date")
    m.to_csv(out, index=False)
    print(f"  wrote {out.name} n={len(m)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-amount", action="store_true")
    ap.add_argument("--skip-limit", action="store_true")
    ap.add_argument("--since-last", action="store_true", help="只补最近缺口，合并进已有 CSV")
    args = ap.parse_args()
    sl = args.since_last
    pro = ts.pro_api(_token())
    print("=== 上证 ===")
    fetch_index(
        pro,
        "000001.SH",
        DATA / "index_000001_daily_full.csv",
        [
            ("20080101", "20121231"),
            ("20130101", "20171231"),
            ("20180101", "20221231"),
            ("20230101", TODAY),
        ],
        since_last=sl,
    )
    print("=== 沪深300 ===")
    fetch_index(
        pro,
        "000300.SH",
        DATA / "index_000300_daily_full.csv",
        [
            ("20050101", "20121231"),
            ("20130101", "20171231"),
            ("20180101", "20221231"),
            ("20230101", TODAY),
        ],
        since_last=sl,
    )
    print("=== 科创50 ===")
    fetch_index(
        pro,
        "000688.SH",
        DATA / "index_000688_daily_full.csv",
        [("20200723", "20221231"), ("20230101", TODAY)],
        since_last=sl,
    )
    print("=== 北向 ===")
    fetch_hsgt(pro, DATA / "moneyflow_hsgt_daily.csv", since_last=sl)
    if not args.skip_amount:
        print("=== 两市成交额 ===")
        fetch_market_amount(pro, DATA / "market_amount_daily.csv", since_last=sl)
    if not args.skip_limit:
        print("=== 全市场涨跌停 ===")
        fetch_limit_daily(pro, DATA / "market_limit_daily.csv")
    print("done")


if __name__ == "__main__":
    main()
