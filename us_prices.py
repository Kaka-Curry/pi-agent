# -*- coding: utf-8 -*-
"""美股日线拉取与缓存（东财为主，供 A/美股 RS 使用）。

本机 Yahoo 常 403；东财 search + kline 可用。
缓存：data/us_daily_cache.csv 、 data/us_secid_cache.json

用法：
  python us_prices.py --tickers NVDA,COHR,MDT
  python us_prices.py --from-mapping
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Iterable

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent
CACHE_CSV = ROOT / "data" / "us_daily_cache.csv"
SECID_CACHE = ROOT / "data" / "us_secid_cache.json"
MAPPING_PATH = ROOT / "data" / "us_ashare_mapping.json"

SESSION = requests.Session()
SESSION.headers.update(
    {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        "Referer": "https://quote.eastmoney.com/",
    }
)


def _load_secid_cache() -> dict[str, str]:
    if SECID_CACHE.is_file():
        try:
            return json.loads(SECID_CACHE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_secid_cache(d: dict[str, str]) -> None:
    SECID_CACHE.parent.mkdir(parents=True, exist_ok=True)
    SECID_CACHE.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def resolve_secid(ticker: str, cache: dict[str, str] | None = None, sleep_s: float = 0.15) -> str | None:
    t = str(ticker or "").strip().upper()
    if not t:
        return None
    cache = _load_secid_cache() if cache is None else cache
    if t in cache:
        return cache[t]
    url = "https://searchapi.eastmoney.com/api/suggest/get"
    params = {
        "input": t,
        "type": "14",
        "token": "D43BF0A5C0C24A77B353656D908D5C66",
        "count": "8",
    }
    for attempt in range(3):
        try:
            r = SESSION.get(url, params=params, timeout=20)
            r.raise_for_status()
            data = ((r.json().get("QuotationCodeTable") or {}).get("Data")) or []
            exact = [d for d in data if str(d.get("Code", "")).upper() == t]
            pick = exact[0] if exact else (data[0] if data else None)
            if not pick:
                return None
            # prefer equity QuoteID like 105.NVDA / 106.MDT
            qid = str(pick.get("QuoteID") or "").strip()
            if not qid and pick.get("MktNum") is not None:
                qid = f"{pick.get('MktNum')}.{t}"
            if qid:
                cache[t] = qid
                _save_secid_cache(cache)
            time.sleep(sleep_s)
            return qid or None
        except Exception:
            time.sleep(0.4 * (attempt + 1))
    return None


def fetch_us_daily(ticker: str, limit: int = 120, sleep_s: float = 0.25) -> pd.DataFrame:
    """返回 columns: trade_date, us_ticker, open, high, low, close, vol"""
    t = str(ticker).strip().upper()
    secid = resolve_secid(t)
    if not secid:
        return pd.DataFrame(columns=["trade_date", "us_ticker", "open", "high", "low", "close", "vol"])
    url = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    params = {
        "secid": secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": "101",
        "fqt": "1",
        "end": "20500101",
        "lmt": str(limit),
    }
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            r = SESSION.get(url, params=params, timeout=25)
            r.raise_for_status()
            data = r.json().get("data") or {}
            klines = data.get("klines") or []
            rows = []
            for line in klines:
                parts = str(line).split(",")
                if len(parts) < 7:
                    continue
                rows.append(
                    {
                        "trade_date": parts[0],
                        "us_ticker": t,
                        "open": float(parts[1]),
                        "close": float(parts[2]),
                        "high": float(parts[3]),
                        "low": float(parts[4]),
                        "vol": float(parts[5]),
                    }
                )
            time.sleep(sleep_s)
            return pd.DataFrame(rows)
        except Exception as e:
            last_err = e
            time.sleep(0.5 * (attempt + 1))
    if last_err:
        print(f"[us_prices] fetch fail {t} ({secid}): {last_err}")
    return pd.DataFrame(columns=["trade_date", "us_ticker", "open", "high", "low", "close", "vol"])


def tickers_from_mapping(path: Path | None = None) -> list[str]:
    p = path or MAPPING_PATH
    m = json.loads(p.read_text(encoding="utf-8"))
    out: set[str] = set()
    for row in m.get("identity") or []:
        if row.get("us_ticker"):
            out.add(str(row["us_ticker"]).upper())
    for row in m.get("comps") or []:
        if row.get("us_ticker"):
            out.add(str(row["us_ticker"]).upper())
    for th in m.get("themes") or []:
        for x in th.get("us_anchors") or []:
            out.add(str(x).upper())
    return sorted(out)


def update_cache(tickers: Iterable[str], limit: int = 120) -> pd.DataFrame:
    frames = []
    for t in tickers:
        df = fetch_us_daily(t, limit=limit)
        if not df.empty:
            frames.append(df)
            print(f"  {t}: {len(df)} bars, last={df['trade_date'].iloc[-1]} close={df['close'].iloc[-1]}")
        else:
            print(f"  {t}: EMPTY")
    if not frames:
        return pd.DataFrame(columns=["trade_date", "us_ticker", "open", "high", "low", "close", "vol"])
    new = pd.concat(frames, ignore_index=True)
    if CACHE_CSV.is_file():
        old = pd.read_csv(CACHE_CSV)
        all_df = pd.concat([old, new], ignore_index=True)
    else:
        all_df = new
    all_df["trade_date"] = all_df["trade_date"].astype(str)
    all_df["us_ticker"] = all_df["us_ticker"].astype(str).str.upper()
    all_df = all_df.drop_duplicates(["us_ticker", "trade_date"], keep="last")
    all_df = all_df.sort_values(["us_ticker", "trade_date"]).reset_index(drop=True)
    CACHE_CSV.parent.mkdir(parents=True, exist_ok=True)
    all_df.to_csv(CACHE_CSV, index=False)
    print(f"wrote {CACHE_CSV} rows={len(all_df)}")
    return all_df


def load_us_cache(tickers: Iterable[str] | None = None) -> pd.DataFrame:
    if not CACHE_CSV.is_file():
        return pd.DataFrame(columns=["trade_date", "us_ticker", "open", "high", "low", "close", "vol"])
    df = pd.read_csv(CACHE_CSV)
    if tickers is not None:
        ts = {str(x).upper() for x in tickers}
        df = df[df["us_ticker"].astype(str).str.upper().isin(ts)]
    return df


def pct_return(closes: pd.Series, n: int) -> float | None:
    if closes is None or len(closes) <= n:
        return None
    a = float(closes.iloc[-1])
    b = float(closes.iloc[-(n + 1)])
    if b == 0:
        return None
    return a / b - 1.0


def us_returns(ticker: str, windows: tuple[int, ...] = (5, 20), cache: pd.DataFrame | None = None) -> dict[str, float | None]:
    df = cache if cache is not None else load_us_cache([ticker])
    sub = df[df["us_ticker"].astype(str).str.upper() == str(ticker).upper()].sort_values("trade_date")
    out: dict[str, float | None] = {"us_ticker": str(ticker).upper(), "us_last_date": None, "us_last_close": None}
    if sub.empty:
        for n in windows:
            out[f"us_ret_{n}d"] = None
        return out
    out["us_last_date"] = str(sub["trade_date"].iloc[-1])
    out["us_last_close"] = float(sub["close"].iloc[-1])
    for n in windows:
        out[f"us_ret_{n}d"] = pct_return(sub["close"], n)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", default="", help="逗号分隔")
    ap.add_argument("--from-mapping", action="store_true")
    ap.add_argument("--limit", type=int, default=120)
    args = ap.parse_args()
    tickers: list[str] = []
    if args.from_mapping:
        tickers.extend(tickers_from_mapping())
    if args.tickers.strip():
        tickers.extend([x.strip().upper() for x in args.tickers.split(",") if x.strip()])
    tickers = sorted(set(tickers))
    if not tickers:
        raise SystemExit("no tickers")
    print(f"fetching {len(tickers)} tickers …")
    update_cache(tickers, limit=args.limit)


if __name__ == "__main__":
    main()
