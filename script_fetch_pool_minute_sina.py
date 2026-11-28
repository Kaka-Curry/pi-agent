# -*- coding: utf-8 -*-
"""池内/动态域多周期分钟线 → SQLite（多源自动降级）。

数据源（2026-09-16 起为多源，自动降级，见 --source）：
  1) tx      腾讯 mkline（主通道）。各周期单次最多 800 根；真实标的连发 300 次
             100% 成功、~0.07s/只、未见限流。15min→50 交易日，30min→100，60min→200，
             1min→5 交易日。无成交额字段。
  2) em      东财 push2his（备选，唯一带成交额）。lmt 参数无效、固定约 497 根
             （15min≈31 交易日），实测约 16% 请求异常。
  3) sina    新浪 kline 直连（money.finance 域名）。可达 datalen=1970（15min≈121
             交易日），但**限流极严**：连续约 200 次后返回 HTTP 456 并封 IP 5~60 分钟。
  4) akshare akshare stock_zh_a_minute —— 走 quotes.sina.cn，该域名对本机 IP 已封禁。

【重要】2026-09-16 实测：新浪 quotes.sina.cn 与 money.finance.sina.com.cn 两个域名
对本机 IP 均已封禁，原「akshare 为主」的链路已不可用，故改为腾讯为主。

落点：
  data/minute_db/{pool|dyn}_min{period}.sqlite  表 bars_min（独立库，不触碰 bars_1min / 主链）
  data/minute_bars_{period}/YYYYMMDD/{CODE}_{SH|SZ}.csv   (--csv 时)

字段：ts_code / trade_time / trade_date / open / high / low / close / vol / amount / source / period
单位：OHLC=元，vol=股（各源已统一，腾讯/东财原始为「手」已 ×100），amount=元（仅东财源有）

动态采集域（--watchlist / --db）：
  --watchlist FILE   从文件读代码列表（每行一个 ts_code，# 注释）
  --db NAME          指定库文件名；动态域用 dyn_min{period}.sqlite 与池内库物理隔离
  注意：动态域每日全量重拉（--force），因为腾讯单次只回 800 根、库里靠 upsert 累积历史。

用法：
  python script_fetch_pool_minute_sina.py --period 15                     # 池内 193 只
  python script_fetch_pool_minute_sina.py --period 15 --watchlist WL.txt --db dyn_min15.sqlite --force
  python script_fetch_pool_minute_sina.py --period 15 --source tx --limit 10
  python script_fetch_pool_minute_sina.py --period 15 --status
  python script_fetch_pool_minute_sina.py --period 15 --csv
"""
from __future__ import annotations

import argparse
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from universe import CANDIDATE_TS_CODES

ROOT = Path(__file__).resolve().parent
DB_DIR = ROOT / "data" / "minute_db"

# 新浪 period 参数 -> 分钟数
PERIOD_MINUTES = {"1": 1, "5": 5, "15": 15, "30": 30, "60": 60}
# 单次调用可回溯的近似交易日跨度（仅用于 --status / 提示）
PERIOD_DAYS_HINT = {"1": 8, "5": 40, "15": 121, "30": 250, "60": 500}   # 新浪口径（当前不可用）
TX_PERIOD_DAYS = {"1": 5, "5": 25, "15": 50, "30": 100, "60": 200}      # 腾讯口径（当前主源，800 根）
# 新浪限流退避（实测：连续请求约 30-40 次后开始返回空，需较长退避）
RETRY_BACKOFF = [5.0, 15.0, 30.0]
# 新浪 kline JSON 直连接口（money.finance 域名）
# 2026-09-16 实测：akshare 走的 quotes.sina.cn 对本机 IP 已封禁（"拒绝访问/IP 存在异常访问"），
# money.finance 一度可用（datalen=1970，15min≈121 交易日），但在连续 200 次请求后同样返回
# HTTP 456 被封。故新浪仅作降级通道，且须低频使用。
SINA_KLINE_URL = ("https://money.finance.sina.com.cn/quotes_service/api/"
                  "json_v2.php/CN_MarketData.getKLineData")
SINA_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
           "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")
# 腾讯行情接口（主通道）
# 2026-09-16 实测：15min 单次最多 800 根（≈50 个交易日，>800 会回退到 320）；
# 真实标的连发 300 次 100% 成功、~0.07s/只、无限流迹象；无 amount 字段。
TX_KLINE_URL = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
TX_MAX_BARS = 800
# 东财（备选通道，带成交额；实测 lmt 无效、固定约 497 根≈31 交易日，且有 ~16% 请求异常）
EM_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def db_path(period: str, db: str | None = None) -> Path:
    """db 为空时沿用旧的 pool_min{period}.sqlite；动态采集域传 dyn_min{period}.sqlite。"""
    return DB_DIR / (db if db else f"pool_min{period}.sqlite")


def csv_dir(period: str) -> Path:
    return ROOT / "data" / f"minute_bars_{period}"


def read_watchlist(path: str | Path) -> list[str]:
    """读动态采集域代码列表：每行一个 ts_code，# 开头为注释。"""
    out: list[str] = []
    seen: set[str] = set()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        s = line.split("#", 1)[0].strip().upper()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def connect(period: str, db: str | None = None) -> sqlite3.Connection:
    db_p = db_path(period, db)
    db_p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_p))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS bars_min (
            ts_code TEXT NOT NULL,
            trade_time TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL,
            vol REAL, amount REAL,
            source TEXT,
            period INTEGER,
            PRIMARY KEY (ts_code, trade_time)
        );
        CREATE INDEX IF NOT EXISTS idx_min_date_code ON bars_min(trade_date, ts_code);
        CREATE TABLE IF NOT EXISTS fetch_log (
            ts_code TEXT NOT NULL PRIMARY KEY,
            n_rows INTEGER, status TEXT, updated_at TEXT
        );
        """
    )
    return con


def ts_code_to_sina(ts_code: str) -> str:
    code, mkt = ts_code.upper().split(".")
    return f"{mkt.lower()}{code}"


def _fetch_tx(ts_code: str, period: str, retries: int = 2) -> pd.DataFrame | None:
    """主通道：腾讯 mkline。返回规范化 DataFrame，失败返回 None。

    腾讯返回结构：data.<sym>.m15 = [["202609151400", 开, 收, 高, 低, 量(手), {}, ...], ...]
    注意量纲：腾讯 vol 单位=手 —— 与新浪 vol=股 相差 100 倍，此处已换算。
    """
    import requests

    sym = ts_code_to_sina(ts_code)
    per = f"m{PERIOD_MINUTES[period]}"
    ses = requests.Session()
    ses.headers.update({"User-Agent": SINA_UA})
    last_exc: Exception | None = None
    for _ in range(retries):
        try:
            r = ses.get(TX_KLINE_URL,
                        params={"param": f"{sym},{per},,{TX_MAX_BARS}"}, timeout=15)
            j = r.json()
            node = (j.get("data") or {}).get(sym) or {}
            arr = node.get(per) or []
            if not arr:
                raise RuntimeError(f"空数据：{str(j)[:90]}")
            rows = []
            for x in arr:
                t = str(x[0])
                if len(t) != 12 or not t.isdigit():
                    continue
                rows.append({
                    "trade_time": f"{t[:4]}-{t[4:6]}-{t[6:8]} {t[8:10]}:{t[10:12]}:00",
                    "open": float(x[1]), "close": float(x[2]),
                    "high": float(x[3]), "low": float(x[4]),
                    "vol": float(x[5]) * 100.0,          # 手 -> 股
                })
            out = pd.DataFrame(rows)
            if out.empty:
                raise RuntimeError("解析后为空")
            return _norm_frame(out, ts_code, PERIOD_MINUTES[period], "tx")
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            time.sleep(RETRY_BACKOFF[0])
    print(f"    tx giveup {ts_code}: {last_exc}", flush=True)
    return None


def _fetch_em(ts_code: str, period: str) -> pd.DataFrame | None:
    """备选通道：东财 push2his（唯一带成交额）。失败返回 None。"""
    import requests

    code, mkt = ts_code.upper().split(".")
    secid = f"{'1' if mkt == 'SH' else '0'}.{code}"
    ses = requests.Session()
    ses.headers.update({"User-Agent": SINA_UA})
    try:
        r = ses.get(EM_KLINE_URL, timeout=20, params={
            "secid": secid, "fields1": "f1,f2,f3,f4,f5",
            "fields2": "f51,f52,f53,f54,f55,f56,f57",
            "klt": str(PERIOD_MINUTES[period]), "fqt": "0",
            "beg": "0", "end": "20500101", "lmt": "3000",
        })
        arr = ((r.json().get("data") or {}).get("klines")) or []
        rows = []
        for line in arr:
            p = line.split(",")
            if len(p) < 6:
                continue
            rows.append({
                "trade_time": p[0] + ":00" if len(p[0]) == 16 else p[0],
                "open": float(p[1]), "close": float(p[2]),
                "high": float(p[3]), "low": float(p[4]),
                "vol": float(p[5]) * 100.0,               # 手 -> 股
                "amount": float(p[6]) if len(p) > 6 else None,
            })
        out = pd.DataFrame(rows)
        if out.empty:
            return None
        return _norm_frame(out, ts_code, PERIOD_MINUTES[period], "em")
    except Exception:  # noqa: BLE001
        return None


def _fetch_sina_direct(ts_code: str, period: str, retries: int = 2) -> pd.DataFrame | None:
    """直连新浪 kline JSON 接口（money.finance 域名），失败返回 None。"""
    import json

    import requests

    sym = ts_code_to_sina(ts_code)
    scale = PERIOD_MINUTES[period]
    ses = requests.Session()
    ses.headers.update({"User-Agent": SINA_UA, "Referer": "https://finance.sina.com.cn/"})
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            r = ses.get(SINA_KLINE_URL,
                        params={"symbol": sym, "scale": scale, "ma": "no", "datalen": 1970},
                        timeout=15)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            txt = r.text.strip()
            if not txt.startswith("["):
                raise RuntimeError(f"非 JSON 响应：{txt[:80]}")
            raw = pd.DataFrame(json.loads(txt))
            if raw.empty:
                raise RuntimeError("空数据")
            raw = raw.rename(columns={"day": "trade_time", "volume": "vol"})
            return _norm_frame(raw, ts_code, scale, "sina")
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            time.sleep(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)])
    print(f"    direct giveup {ts_code}: {last_exc}", flush=True)
    return None


def fetch_bars(ts_code: str, period: str, source: str = "auto",
               retries: int = 3) -> pd.DataFrame | None:
    """多源调度：腾讯(主) → 东财 → 新浪直连 → akshare(兜底)。失败返回 None。

    2026-09-16 起新浪两个域名均已对本机 IP 封禁（quotes.sina.cn / money.finance），
    故默认走腾讯；新浪仅在解封后低频可用。
    """
    sources = {
        "tx": lambda: _fetch_tx(ts_code, period),
        "em": lambda: _fetch_em(ts_code, period),
        "sina": lambda: _fetch_sina_direct(ts_code, period),
        "akshare": lambda: _fetch_sina_akshare(ts_code, period, retries),
    }
    order = {"auto": ["tx", "em", "sina", "akshare"],
             "tx": ["tx"], "em": ["em"],
             "sina": ["sina", "akshare"], "akshare": ["akshare"]}[source]
    for i, src in enumerate(order):
        df = sources[src]()
        if df is not None and not df.empty:
            if i > 0:
                print(f"    [{src} 降级通道] {ts_code}", flush=True)
            return df
    return None


def _fetch_sina_akshare(ts_code: str, period: str, retries: int = 3) -> pd.DataFrame | None:
    """（降级通道）akshare stock_zh_a_minute —— 走 quotes.sina.cn，该域名可能被封。"""
    import akshare as ak

    sym = ts_code_to_sina(ts_code)
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            raw = ak.stock_zh_a_minute(symbol=sym, period=period, adjust="")
            if raw is None or raw.empty:
                # 新浪对高频请求返回空 DataFrame（不是异常），必须退避后重试
                wait = RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)]
                print(f"    empty {ts_code} (限流?) try{attempt+1}/{retries}; sleep {wait}s", flush=True)
                time.sleep(wait)
                continue
            return _norm_frame(raw, ts_code, int(period), "sina")
        except Exception as exc:
            last_exc = exc
            wait = RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)]
            print(f"    sina fail {ts_code} try{attempt+1}/{retries}: {exc}; sleep {wait}s", flush=True)
            time.sleep(wait)
    print(f"    sina giveup {ts_code}: {last_exc}", flush=True)
    return None


def _norm_frame(df: pd.DataFrame, ts_code: str, period: int, source: str) -> pd.DataFrame:
    out = df.copy()
    if "trade_time" not in out.columns:
        for c in ("day", "时间", "time", "datetime"):
            if c in out.columns:
                out = out.rename(columns={c: "trade_time"})
                break
    if "vol" not in out.columns and "volume" in out.columns:
        out = out.rename(columns={"volume": "vol"})
    out["trade_time"] = pd.to_datetime(out["trade_time"], errors="coerce")
    out = out.dropna(subset=["trade_time"])
    out["ts_code"] = ts_code.upper()
    out["trade_date"] = out["trade_time"].dt.strftime("%Y-%m-%d")
    out["trade_time"] = out["trade_time"].dt.strftime("%Y-%m-%d %H:%M:%S")
    out["source"] = source
    out["period"] = period
    for c in ("open", "high", "low", "close", "vol", "amount"):
        if c not in out.columns:
            out[c] = None
        else:
            out[c] = pd.to_numeric(out[c], errors="coerce")
    cols = ["ts_code", "trade_time", "trade_date", "open", "high", "low",
            "close", "vol", "amount", "source", "period"]
    return out[cols].drop_duplicates(subset=["ts_code", "trade_time"]).sort_values("trade_time")


def upsert(con: sqlite3.Connection, df: pd.DataFrame) -> int:
    if df is None or df.empty:
        return 0
    rows = [
        (r.ts_code, r.trade_time, r.trade_date,
         None if pd.isna(r.open) else float(r.open),
         None if pd.isna(r.high) else float(r.high),
         None if pd.isna(r.low) else float(r.low),
         None if pd.isna(r.close) else float(r.close),
         None if pd.isna(r.vol) else float(r.vol),
         None if pd.isna(r.amount) else float(r.amount),
         r.source, int(r.period))
        for r in df.itertuples(index=False)
    ]
    con.executemany(
        """
        INSERT INTO bars_min
        (ts_code, trade_time, trade_date, open, high, low, close, vol, amount, source, period)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(ts_code, trade_time) DO UPDATE SET
          open=excluded.open, high=excluded.high, low=excluded.low, close=excluded.close,
          vol=excluded.vol, amount=COALESCE(excluded.amount, bars_min.amount),
          source=excluded.source, period=excluded.period
        """,
        rows,
    )
    return len(rows)


def log(con: sqlite3.Connection, ts_code: str, n: int, status: str) -> None:
    con.execute(
        """
        INSERT INTO fetch_log (ts_code, n_rows, status, updated_at) VALUES (?,?,?,?)
        ON CONFLICT(ts_code) DO UPDATE SET
          n_rows=excluded.n_rows, status=excluded.status, updated_at=excluded.updated_at
        """,
        (ts_code, int(n), status, _now()),
    )


def write_csv(df: pd.DataFrame, period: str) -> None:
    if df is None or df.empty:
        return
    base = csv_dir(period)
    tmp = df.copy()
    tmp["_d8"] = pd.to_datetime(tmp["trade_date"]).dt.strftime("%Y%m%d")
    code_file = tmp["ts_code"].iloc[0].replace(".", "_")
    for d8, g in tmp.groupby("_d8"):
        out_dir = base / str(d8)
        out_dir.mkdir(parents=True, exist_ok=True)
        keep = ["trade_time", "open", "high", "low", "close", "vol", "amount"]
        g[keep].sort_values("trade_time").to_csv(out_dir / f"{code_file}.csv", index=False)


def coverage(con: sqlite3.Connection) -> dict[str, Any]:
    row = con.execute(
        "SELECT COUNT(*) n, COUNT(DISTINCT ts_code) c, MIN(trade_date) d0, MAX(trade_date) d1 "
        "FROM bars_min"
    ).fetchone()
    n_days = con.execute(
        "SELECT COUNT(DISTINCT trade_date) FROM bars_min"
    ).fetchone()[0]
    return {
        "n_rows": row[0],
        "n_codes": row[1],
        "date_min": row[2],
        "date_max": row[3],
        "n_trade_days": n_days,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="193池多周期分钟线（新浪）→ SQLite")
    ap.add_argument("--period", choices=sorted(PERIOD_MINUTES), default="15")
    ap.add_argument("--sleep", type=float, default=0.5)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--codes", default="")
    ap.add_argument("--watchlist", default="",
                    help="从文件读动态采集域（每行一个 ts_code，# 注释）")
    ap.add_argument("--db", default="",
                    help="库文件名，默认 pool_min{period}.sqlite；动态域用 dyn_min{period}.sqlite")
    ap.add_argument("--csv", action="store_true")
    ap.add_argument("--force", action="store_true", help="忽略已成功记录，强制重拉")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--source", choices=["auto", "tx", "em", "sina", "akshare"],
                    default="auto", help="数据源；auto=腾讯→东财→新浪→akshare")
    args = ap.parse_args()

    period = args.period
    db_name = args.db.strip() or None
    con = connect(period, db_name)

    if args.status:
        cov = coverage(con)
        cov["db"] = str(db_path(period, db_name))
        cov["period_min"] = PERIOD_MINUTES[period]
        cov["hint_trade_days_sina"] = PERIOD_DAYS_HINT[period]
        cov["hint_trade_days_tx"] = TX_PERIOD_DAYS[period]
        print(__import__("json").dumps(cov, ensure_ascii=False, indent=2))
        return

    if args.codes:
        codes = [c.strip().upper() for c in args.codes.split(",") if c.strip()]
    elif args.watchlist:
        wl_file = Path(args.watchlist)
        if not wl_file.exists():
            print(f"[sina {period}min] 采集域文件不存在：{wl_file} —— 本次不拉取（已有库不动）", flush=True)
            con.close()
            return
        codes = read_watchlist(wl_file)
        print(f"[sina {period}min] 采集域 {wl_file.name} → {len(codes)} 只", flush=True)
    else:
        codes = [c.upper() for c in CANDIDATE_TS_CODES]
    if args.limit and args.limit > 0:
        codes = codes[: args.limit]

    done: set[str] = set()
    if not args.force:
        done = {r[0] for r in con.execute(
            "SELECT ts_code FROM fetch_log WHERE status='ok'").fetchall()}

    todo = [c for c in codes if c not in done]
    print(f"[sina {period}min] 目标 {len(codes)} 只，已成功 {len(done)}，待拉 {len(todo)} "
          f"→ {db_path(period, db_name)}", flush=True)
    print(f"  提示：腾讯通道单只最多 800 根，{period}min 约覆盖 "
          f"{TX_PERIOD_DAYS[period]} 个交易日；历史靠每日 upsert 累积加深", flush=True)

    t0 = time.time()
    for i, code in enumerate(todo, 1):
        print(f"  [{i}/{len(todo)}] {code}", flush=True)
        df = fetch_bars(code, period, args.source)
        if df is None or df.empty:
            log(con, code, 0, "empty")
            con.commit()
            time.sleep(args.sleep)
            continue
        n = upsert(con, df)
        log(con, code, n, "ok")
        if args.csv:
            write_csv(df, period)
        con.commit()
        d0, d1 = df["trade_date"].iloc[0], df["trade_date"].iloc[-1]
        print(f"    +{n} rows  {d0} → {d1}", flush=True)
        time.sleep(args.sleep)

    con.commit()
    cov = coverage(con)
    cov["elapsed_sec"] = round(time.time() - t0, 1)
    print(__import__("json").dumps(cov, ensure_ascii=False, indent=2), flush=True)
    con.close()


if __name__ == "__main__":
    main()
