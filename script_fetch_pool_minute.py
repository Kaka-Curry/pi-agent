# -*- coding: utf-8 -*-
"""全池 1 分钟线 → CSV 镜像 + SQLite 库（可断点续跑）。

指定落点：
  CSV  : data/minute_bars/YYYYMMDD/{CODE}_{SH|SZ}.csv
  库   : data/minute_db/pool_1min.sqlite
         表 bars_1min / fetch_log

数据源优先级：
  1) 已有本地 CSV（--import-csv）
  2) AKShare 新浪（近约 5–10 交易日，较快）
  3) Tushare stk_mins（可深；本账号常 1 次/分钟，撞墙后可能 1 次/小时）

用法：
  python script_fetch_pool_minute.py --import-csv
  python script_fetch_pool_minute.py --source akshare --sleep 1.0
  python script_fetch_pool_minute.py --source tushare --days 60 --sleep 65
  python script_fetch_pool_minute.py --status

调用方：本脚本手工/日链可选；不写 score_v3。
用户：把分钟级别交易数据全池拉出来，到指定和数据库，尽量拉多点日期。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from universe import CANDIDATE_TS_CODES

ROOT = Path(__file__).resolve().parent
CSV_DIR = ROOT / "data" / "minute_bars"
DB_DIR = ROOT / "data" / "minute_db"
DB_PATH = DB_DIR / "pool_1min.sqlite"
STATE_PATH = DB_DIR / "fetch_state.json"
TUSHARE_CHUNK_DAYS = 25


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect(db: Path = DB_PATH) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS bars_1min (
            ts_code TEXT NOT NULL,
            trade_time TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            vol REAL,
            amount REAL,
            source TEXT,
            PRIMARY KEY (ts_code, trade_time)
        );
        CREATE INDEX IF NOT EXISTS idx_bars_date_code
            ON bars_1min(trade_date, ts_code);
        CREATE TABLE IF NOT EXISTS fetch_log (
            ts_code TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            source TEXT NOT NULL,
            n_rows INTEGER,
            status TEXT,
            updated_at TEXT,
            PRIMARY KEY (ts_code, trade_date, source)
        );
        """
    )
    return con


def _norm_frame(df: pd.DataFrame, ts_code: str, source: str) -> pd.DataFrame:
    out = df.copy()
    if "trade_time" not in out.columns:
        for c in ("day", "时间", "time"):
            if c in out.columns:
                out = out.rename(columns={c: "trade_time"})
                break
    if "vol" not in out.columns and "volume" in out.columns:
        out = out.rename(columns={"volume": "vol"})
    out["trade_time"] = pd.to_datetime(out["trade_time"], errors="coerce")
    out = out.dropna(subset=["trade_time"])
    out["ts_code"] = str(ts_code).upper()
    out["trade_date"] = out["trade_time"].dt.strftime("%Y-%m-%d")
    out["trade_time"] = out["trade_time"].dt.strftime("%Y-%m-%d %H:%M:%S")
    out["source"] = source
    for c in ("open", "high", "low", "close", "vol", "amount"):
        if c not in out.columns:
            out[c] = None
        else:
            out[c] = pd.to_numeric(out[c], errors="coerce")
    cols = [
        "ts_code",
        "trade_time",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "vol",
        "amount",
        "source",
    ]
    return out[cols].drop_duplicates(subset=["ts_code", "trade_time"])


def upsert_bars(con: sqlite3.Connection, df: pd.DataFrame) -> int:
    if df is None or df.empty:
        return 0
    rows = [
        (
            r.ts_code,
            r.trade_time,
            r.trade_date,
            None if pd.isna(r.open) else float(r.open),
            None if pd.isna(r.high) else float(r.high),
            None if pd.isna(r.low) else float(r.low),
            None if pd.isna(r.close) else float(r.close),
            None if pd.isna(r.vol) else float(r.vol),
            None if pd.isna(r.amount) else float(r.amount),
            r.source,
        )
        for r in df.itertuples(index=False)
    ]
    con.executemany(
        """
        INSERT INTO bars_1min
        (ts_code, trade_time, trade_date, open, high, low, close, vol, amount, source)
        VALUES (?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(ts_code, trade_time) DO UPDATE SET
          open=excluded.open,
          high=excluded.high,
          low=excluded.low,
          close=excluded.close,
          vol=excluded.vol,
          amount=COALESCE(excluded.amount, bars_1min.amount),
          source=excluded.source
        """,
        rows,
    )
    return len(rows)


def log_fetch(
    con: sqlite3.Connection,
    ts_code: str,
    trade_date: str,
    source: str,
    n_rows: int,
    status: str,
) -> None:
    con.execute(
        """
        INSERT INTO fetch_log (ts_code, trade_date, source, n_rows, status, updated_at)
        VALUES (?,?,?,?,?,?)
        ON CONFLICT(ts_code, trade_date, source) DO UPDATE SET
          n_rows=excluded.n_rows,
          status=excluded.status,
          updated_at=excluded.updated_at
        """,
        (ts_code, trade_date, source, int(n_rows), status, _now()),
    )


def write_csv_mirror(df: pd.DataFrame, ts_code: str) -> None:
    if df is None or df.empty:
        return
    code_file = ts_code.replace(".", "_")
    tmp = df.copy()
    tmp["_d8"] = pd.to_datetime(tmp["trade_date"]).dt.strftime("%Y%m%d")
    for d8, g in tmp.groupby("_d8"):
        out_dir = CSV_DIR / str(d8)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{code_file}.csv"
        keep = [c for c in ("trade_time", "open", "high", "low", "close", "vol", "amount") if c in g.columns]
        g[keep].sort_values("trade_time").to_csv(path, index=False)


def import_existing_csv(con: sqlite3.Connection) -> dict[str, int]:
    n_files = 0
    n_rows = 0
    if not CSV_DIR.is_dir():
        return {"files": 0, "rows": 0}
    for day_dir in sorted(CSV_DIR.iterdir()):
        if not day_dir.is_dir() or not day_dir.name.isdigit():
            continue
        for path in sorted(day_dir.glob("*.csv")):
            stem = path.stem
            if "_" not in stem:
                continue
            code, mkt = stem.rsplit("_", 1)
            ts_code = f"{code}.{mkt}".upper()
            try:
                raw = pd.read_csv(path)
            except Exception:
                continue
            df = _norm_frame(raw, ts_code, "csv")
            n = upsert_bars(con, df)
            for d in sorted(df["trade_date"].unique()):
                sub_n = int((df["trade_date"] == d).sum())
                log_fetch(con, ts_code, str(d), "csv", sub_n, "ok")
            n_files += 1
            n_rows += n
        con.commit()
    return {"files": n_files, "rows": n_rows}


def ts_code_to_sina(ts_code: str) -> str:
    code, mkt = ts_code.upper().split(".")
    if mkt == "SH":
        return f"sh{code}"
    if mkt == "BJ":
        return f"bj{code}"
    return f"sz{code}"


def fetch_akshare(ts_code: str, retries: int = 3) -> pd.DataFrame | None:
    import akshare as ak

    sym = ts_code_to_sina(ts_code)
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            raw = ak.stock_zh_a_minute(symbol=sym, period="1", adjust="")
            if raw is None or raw.empty:
                return None
            return _norm_frame(raw, ts_code, "akshare")
        except Exception as exc:
            last_exc = exc
            wait = 2.0 * (attempt + 1)
            print(f"  akshare fail {ts_code} try{attempt+1}/{retries}: {exc}; sleep {wait:.0f}s", flush=True)
            time.sleep(wait)
    print(f"  akshare giveup {ts_code}: {last_exc}", flush=True)
    return None


def _get_pro():
    import os
    import tushare as ts

    token = os.environ.get("TUSHARE_TOKEN")
    if not token and (ROOT / "tushare_token.txt").exists():
        token = (ROOT / "tushare_token.txt").read_text(encoding="utf-8").strip()
    if not token:
        raise SystemExit("缺 TUSHARE_TOKEN / tushare_token.txt")
    return ts.pro_api(token)


def trade_dates(pro: Any, days: int, end: str | None = None) -> list[str]:
    end = end or datetime.now().strftime("%Y%m%d")
    start = (pd.Timestamp(end) - pd.Timedelta(days=max(days * 2, 40))).strftime("%Y%m%d")
    cal = pro.trade_cal(exchange="SSE", start_date=start, end_date=end, is_open="1")
    out = sorted(cal["cal_date"].astype(str).tolist())
    return out[-days:]


def fetch_tushare_range(
    pro: Any,
    ts_code: str,
    start_yyyymmdd: str,
    end_yyyymmdd: str,
) -> pd.DataFrame | None:
    start = f"{start_yyyymmdd[:4]}-{start_yyyymmdd[4:6]}-{start_yyyymmdd[6:8]} 09:00:00"
    end = f"{end_yyyymmdd[:4]}-{end_yyyymmdd[4:6]}-{end_yyyymmdd[6:8]} 19:00:00"
    try:
        raw = pro.stk_mins(ts_code=ts_code, freq="1min", start_date=start, end_date=end)
    except Exception as exc:
        msg = str(exc)
        print(f"  stk_mins fail {ts_code} {start_yyyymmdd}-{end_yyyymmdd}: {exc}")
        if "小时" in msg or "1次/小时" in msg:
            raise RuntimeError("RATE_HOUR") from exc
        if "分钟" in msg or "1次/分钟" in msg:
            raise RuntimeError("RATE_MIN") from exc
        return None
    if raw is None or raw.empty:
        return None
    return _norm_frame(raw, ts_code, "tushare")


def coverage(con: sqlite3.Connection) -> dict[str, Any]:
    row = con.execute(
        """
        SELECT COUNT(*) AS n_rows,
               COUNT(DISTINCT ts_code) AS n_codes,
               MIN(trade_date) AS d0,
               MAX(trade_date) AS d1
        FROM bars_1min
        """
    ).fetchone()
    by_day = con.execute(
        """
        SELECT trade_date, COUNT(DISTINCT ts_code) AS n
        FROM bars_1min
        GROUP BY trade_date
        ORDER BY trade_date DESC
        LIMIT 15
        """
    ).fetchall()
    return {
        "n_rows": row[0],
        "n_codes": row[1],
        "date_min": row[2],
        "date_max": row[3],
        "recent_days": [{"trade_date": d, "n_codes": n} for d, n in by_day],
        "db": str(DB_PATH),
        "csv_dir": str(CSV_DIR),
    }


def dates_have_code(con: sqlite3.Connection, ts_code: str, dates: Iterable[str]) -> set[str]:
    want = list(dates)
    if not want:
        return set()
    q = ",".join("?" for _ in want)
    rows = con.execute(
        f"SELECT DISTINCT trade_date FROM bars_1min WHERE ts_code=? AND trade_date IN ({q})",
        [ts_code, *want],
    ).fetchall()
    return {r[0] for r in rows}


def run_akshare(con: sqlite3.Connection, codes: list[str], sleep_s: float, mirror_csv: bool) -> None:
    print(f"[akshare] 全池 {len(codes)} 只 → {DB_PATH}", flush=True)
    for i, code in enumerate(codes, 1):
        # 近端已有 ≥5 个交易日则跳过（断点续跑）
        n_days = con.execute(
            "SELECT COUNT(DISTINCT trade_date) FROM bars_1min WHERE ts_code=?",
            (code,),
        ).fetchone()[0]
        recent = con.execute(
            """
            SELECT COUNT(DISTINCT trade_date) FROM bars_1min
            WHERE ts_code=? AND trade_date >= date('now', '-20 day')
            """,
            (code,),
        ).fetchone()[0]
        if recent >= 5:
            print(f"  [{i}/{len(codes)}] {code} 近端已有 {recent} 日，跳过", flush=True)
            continue
        print(f"  [{i}/{len(codes)}] {code} (库内历史日={n_days})", flush=True)
        try:
            df = fetch_akshare(code)
        except Exception as exc:
            print(f"  akshare exception {code}: {exc}", flush=True)
            log_fetch(con, code, datetime.now().strftime("%Y-%m-%d"), "akshare", 0, "error")
            con.commit()
            time.sleep(sleep_s)
            continue
        if df is None or df.empty:
            log_fetch(con, code, datetime.now().strftime("%Y-%m-%d"), "akshare", 0, "empty")
            con.commit()
            time.sleep(sleep_s)
            continue
        n = upsert_bars(con, df)
        for d, g in df.groupby("trade_date"):
            log_fetch(con, code, str(d), "akshare", int(len(g)), "ok")
        if mirror_csv:
            write_csv_mirror(df, code)
        con.commit()
        print(f"    +{n} rows days={df['trade_date'].nunique()}", flush=True)
        time.sleep(sleep_s)


def run_tushare(
    con: sqlite3.Connection,
    codes: list[str],
    days: int,
    sleep_s: float,
    mirror_csv: bool,
    end: str | None,
) -> None:
    pro = _get_pro()
    dates = trade_dates(pro, days, end)
    iso = [f"{d[:4]}-{d[4:6]}-{d[6:8]}" for d in dates]
    sleep_s = max(sleep_s, 65.0)
    print(
        f"[tushare] {len(codes)} 只 × {len(dates)} 日 ({dates[0]}→{dates[-1]}) sleep={sleep_s}s",
        flush=True,
    )
    for i, code in enumerate(codes, 1):
        have = dates_have_code(con, code, iso)
        missing = [d for d, iso_d in zip(dates, iso) if iso_d not in have]
        if not missing:
            print(f"  [{i}/{len(codes)}] {code} 已齐，跳过", flush=True)
            continue
        chunks: list[tuple[str, str]] = []
        start = missing[0]
        prev = missing[0]
        for d in missing[1:]:
            span = len([x for x in missing if start <= x <= d])
            if span <= TUSHARE_CHUNK_DAYS:
                prev = d
            else:
                chunks.append((start, prev))
                start = d
                prev = d
        chunks.append((start, prev))

        for a, b in chunks:
            print(f"  [{i}/{len(codes)}] {code} {a}-{b}", flush=True)
            df = None
            rate_giveup = False
            for attempt in range(1, 41):
                try:
                    df = fetch_tushare_range(pro, code, a, b)
                    break
                except RuntimeError as exc:
                    kind = str(exc)
                    if kind == "RATE_HOUR":
                        wait = 3700
                        print(f"    命中 1次/小时，睡 {wait}s 再试 ({attempt}/40)", flush=True)
                        time.sleep(wait)
                        continue
                    if kind == "RATE_MIN":
                        wait = max(sleep_s, 65.0)
                        print(f"    命中 1次/分钟，睡 {wait:.0f}s 再试 ({attempt}/40)", flush=True)
                        time.sleep(wait)
                        continue
                    raise
                except Exception as exc:
                    print(f"    unexpected {type(exc).__name__}: {exc}", flush=True)
                    df = None
                    break
            else:
                rate_giveup = True
                print("    限流重试耗尽，本段跳过（不写 empty）", flush=True)
            if rate_giveup:
                break  # stop further chunks for this code; resume later
            if df is None or df.empty:
                for d in [x for x in dates if a <= x <= b]:
                    log_fetch(con, code, f"{d[:4]}-{d[4:6]}-{d[6:8]}", "tushare", 0, "empty")
                con.commit()
                time.sleep(sleep_s)
                continue
            n = upsert_bars(con, df)
            for d, g in df.groupby("trade_date"):
                log_fetch(con, code, str(d), "tushare", int(len(g)), "ok")
            if mirror_csv:
                write_csv_mirror(df, code)
            con.commit()
            print(f"    +{n} rows", flush=True)
            time.sleep(sleep_s)


def save_state(payload: dict[str, Any]) -> None:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="全池分钟线 → SQLite + CSV")
    ap.add_argument("--import-csv", action="store_true")
    ap.add_argument("--source", choices=["akshare", "tushare", "none"], default="none")
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--end", default="")
    ap.add_argument("--sleep", type=float, default=1.0)
    ap.add_argument("--no-csv-mirror", action="store_true")
    ap.add_argument("--codes", default="")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    con = connect()
    if args.status and not args.import_csv and args.source == "none":
        print(json.dumps(coverage(con), ensure_ascii=False, indent=2))
        return

    if args.import_csv:
        stats = import_existing_csv(con)
        con.commit()
        print("imported", stats, flush=True)
        save_state({"last_import": _now(), **stats, **coverage(con)})

    codes = (
        [c.strip().upper() for c in args.codes.split(",") if c.strip()]
        if args.codes
        else [c.upper() for c in CANDIDATE_TS_CODES]
    )
    if args.limit and args.limit > 0:
        codes = codes[: args.limit]
    mirror = not args.no_csv_mirror

    if args.source == "akshare":
        run_akshare(con, codes, max(args.sleep, 0.8), mirror)
        save_state({"last_akshare": _now(), "n_codes": len(codes), **coverage(con)})
    elif args.source == "tushare":
        run_tushare(
            con,
            codes,
            days=max(args.days, 1),
            sleep_s=max(args.sleep, 65.0),
            mirror_csv=mirror,
            end=args.end or None,
        )
        save_state({"last_tushare": _now(), "n_codes": len(codes), **coverage(con)})

    print(json.dumps(coverage(con), ensure_ascii=False, indent=2), flush=True)
    con.close()


if __name__ == "__main__":
    main()
