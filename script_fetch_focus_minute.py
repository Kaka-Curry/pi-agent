# -*- coding: utf-8 -*-
"""
拉取关注池 + 主线 6 的 1 分钟线，写入 data/minute_bars/YYYYMMDD/。

数据源：
  - 默认 Tushare stk_mins（需积分）
  - --akshare：新浪 stock_zh_a_minute（东财 hist_min_em 易断连时用）

用法：
  python script_fetch_focus_minute.py --date 20260603
  python script_fetch_focus_minute.py --akshare --codes 688498.SH,601869.SH,002980.SZ --date 20260603
"""

from __future__ import annotations

import argparse
import os
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

from intraday_divergence import FOCUS_CODES, MINUTE_DIR

ROOT = Path(__file__).resolve().parent

STRONG_603_CODES = ["688498.SH", "601869.SH", "002980.SZ"]  # 6/3 强势收高：源杰、长飞、华盛昌


def ts_code_to_sina(ts_code: str) -> str:
    code, mkt = ts_code.upper().split(".")
    return f"{'sh' if mkt == 'SH' else 'sz'}{code}"


def fetch_akshare_sina(ts_code: str, yyyymmdd: str) -> pd.DataFrame | None:
    import akshare as ak

    sym = ts_code_to_sina(ts_code)
    try:
        raw = ak.stock_zh_a_minute(symbol=sym, period="1", adjust="")
    except Exception as e:
        print(f"    akshare 失败 {ts_code} ({sym}): {e}")
        return None
    if raw is None or raw.empty:
        return None
    df = raw.rename(columns={"day": "trade_time", "volume": "vol"})
    df["trade_time"] = pd.to_datetime(df["trade_time"])
    day = pd.Timestamp(yyyymmdd).date()
    df = df[df["trade_time"].dt.date == day]
    keep = [c for c in ["trade_time", "open", "high", "low", "close", "vol"] if c in df.columns]
    if df.empty:
        return None
    return df[keep].sort_values("trade_time")


def _get_pro():
    import tushare as ts

    token = os.environ.get("TUSHARE_TOKEN")
    if not token and (ROOT / "tushare_token.txt").exists():
        token = (ROOT / "tushare_token.txt").read_text(encoding="utf-8").strip()
    if not token:
        raise ValueError("请设置 TUSHARE_TOKEN 或创建 tushare_token.txt")
    return ts.pro_api(token)


def _trade_dates(pro, n: int, end_yyyymmdd: str | None) -> list[str]:
    end = end_yyyymmdd or datetime.now().strftime("%Y%m%d")
    cal = pro.trade_cal(
        exchange="SSE",
        start_date=(pd.Timestamp(end) - pd.Timedelta(days=30)).strftime("%Y%m%d"),
        end_date=end,
        is_open="1",
    )
    days = sorted(cal["cal_date"].astype(str).tolist())
    return days[-n:]


def fetch_one(pro, ts_code: str, yyyymmdd: str) -> pd.DataFrame | None:
    start = f"{yyyymmdd} 09:00:00"
    end = f"{yyyymmdd} 19:00:00"
    try:
        df = pro.stk_mins(ts_code=ts_code, freq="1min", start_date=start, end_date=end)
    except Exception as e:
        print(f"    stk_mins 失败 {ts_code}: {e}")
        return None
    if df is None or df.empty:
        return None
    if "trade_time" not in df.columns and "time" in df.columns:
        df = df.rename(columns={"time": "trade_time"})
    keep = [c for c in ["trade_time", "open", "high", "low", "close", "vol"] if c in df.columns]
    return df[keep].sort_values("trade_time")


def main() -> None:
    parser = argparse.ArgumentParser(description="关注池分钟线下载")
    parser.add_argument("--days", type=int, default=3, help="回溯交易日数量（Tushare）")
    parser.add_argument("--date", type=str, default=None, help="单日 YYYYMMDD")
    parser.add_argument("--akshare", action="store_true", help="用 AKShare 新浪分钟线")
    parser.add_argument(
        "--codes",
        type=str,
        default=None,
        help="逗号分隔 ts_code；与 --akshare 联用。默认关注池或 --strong-603",
    )
    parser.add_argument(
        "--strong-603",
        action="store_true",
        help="仅抓 6/3 强势收高三只：688498/601869/002980",
    )
    parser.add_argument(
        "--holdings",
        action="store_true",
        help="并入 data/holdings.json 持仓代码",
    )
    parser.add_argument(
        "--top",
        action="store_true",
        help="并入 output/signal_demo_top10.csv",
    )
    parser.add_argument("--sleep", type=float, default=0.35, help="请求间隔秒")
    args = parser.parse_args()

    if args.strong_603:
        codes = STRONG_603_CODES
    elif args.codes:
        codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    else:
        codes = list(FOCUS_CODES)

    if args.holdings:
        import json
        hp = ROOT / "data" / "holdings.json"
        if hp.exists():
            for r in json.loads(hp.read_text(encoding="utf-8")):
                if int(r.get("shares") or 0) > 0:
                    codes.append(str(r["ts_code"]))
    if args.top:
        tp = ROOT / "output" / "signal_demo_top10.csv"
        if tp.exists():
            codes.extend(pd.read_csv(tp)["ts_code"].astype(str).tolist())

    # 去重
    seen = set()
    codes = [c for c in codes if not (c in seen or seen.add(c))]

    if args.akshare:
        if not args.date:
            raise SystemExit("--akshare 需指定 --date YYYYMMDD")
        dates = [args.date]
        print(f"AKShare 新浪 → {len(codes)} 只 × {dates[0]} → {MINUTE_DIR}")
        for d in dates:
            out_dir = MINUTE_DIR / d
            out_dir.mkdir(parents=True, exist_ok=True)
            for i, code in enumerate(codes):
                out_path = out_dir / f"{code.replace('.', '_')}.csv"
                if out_path.exists():
                    print(f"  [{i+1}/{len(codes)}] {d} {code} 已存在，跳过")
                    continue
                print(f"  [{i+1}/{len(codes)}] {d} {code} ({ts_code_to_sina(code)})")
                df = fetch_akshare_sina(code, d)
                if df is not None:
                    df.to_csv(out_path, index=False)
                    print(f"    写入 {len(df)} 行")
                else:
                    print(f"    无 {d} 当日分钟数据（未收盘或数据源未更新）")
                time.sleep(max(args.sleep, 1.0))
        print("完成。运行 daily_core.py --recap-only 刷新上午/下午列。")
        return

    pro = _get_pro()
    dates = [args.date] if args.date else _trade_dates(pro, args.days, None)

    print(f"Tushare stk_mins → {len(codes)} 只 × {len(dates)} 日 → {MINUTE_DIR}")
    for d in dates:
        out_dir = MINUTE_DIR / d
        out_dir.mkdir(parents=True, exist_ok=True)
        for i, code in enumerate(codes):
            out_path = out_dir / f"{code.replace('.', '_')}.csv"
            if out_path.exists():
                print(f"  [{i+1}/{len(codes)}] {d} {code} 已存在，跳过")
                continue
            print(f"  [{i+1}/{len(codes)}] {d} {code}")
            df = fetch_one(pro, code, d)
            if df is not None:
                df.to_csv(out_path, index=False)
            time.sleep(args.sleep)
    print("完成。复盘将自动读取分钟线并显示上午/下午列。")


if __name__ == "__main__":
    main()
