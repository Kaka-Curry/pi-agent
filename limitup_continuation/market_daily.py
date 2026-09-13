"""
全 A 日线缓存（嗅探扩覆盖用）。

Called by: banhou_radar_daily._prelimit_scan / CLI
Writes: output/market_daily_cache.csv, output/stock_basic_cache.csv

硬约束：只服务板后雷达外挂；不写入 score_v3 / SELECTION_ENGINE。
Tushare `daily(trade_date=)` 按日拉全市场，增量补缺。
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import (
    MARKET_DAILY_CSV,
    MARKET_LOOKBACK_TDAYS,
    MARKET_MIN_AMOUNT_K,
    OUT,
    PRELIMIT_COVERAGE_JSON,
    STOCK_BASIC_CSV,
)

OHLCV_COLS = ["ts_code", "trade_date", "open", "high", "low", "close", "vol", "amount"]


def _token() -> str:
    try:
        from tushare_secrets import get_tushare_token

        return get_tushare_token()
    except Exception:
        root = Path(__file__).resolve().parents[1]
        p = root / "tushare_token.txt"
        import os

        return os.environ.get("TUSHARE_TOKEN") or (p.read_text().strip() if p.exists() else "")


def _norm_trade_date(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.astype(str).str.replace("-", "").str[:8], format="%Y%m%d")


def _yyyymmdd(d) -> str:
    return pd.Timestamp(d).strftime("%Y%m%d")


def load_stock_basic(refresh: bool = False, max_age_days: int = 7) -> pd.DataFrame:
    """ts_code → name/industry/market。缓存一周。"""
    OUT.mkdir(parents=True, exist_ok=True)
    stale = True
    if STOCK_BASIC_CSV.exists() and not refresh:
        age = datetime.now().timestamp() - STOCK_BASIC_CSV.stat().st_mtime
        stale = age > max_age_days * 86400
        if not stale:
            df = pd.read_csv(STOCK_BASIC_CSV, dtype={"ts_code": str})
            if not df.empty and "name" in df.columns:
                return df

    tok = _token()
    if not tok:
        if STOCK_BASIC_CSV.exists():
            return pd.read_csv(STOCK_BASIC_CSV, dtype={"ts_code": str})
        return pd.DataFrame(columns=["ts_code", "name", "industry", "market", "list_date"])

    import tushare as ts

    pro = ts.pro_api(tok)
    try:
        df = pro.stock_basic(
            exchange="",
            list_status="L",
            fields="ts_code,name,industry,market,list_date",
        )
    except Exception as e:
        print(f"stock_basic fail: {e}")
        if STOCK_BASIC_CSV.exists():
            return pd.read_csv(STOCK_BASIC_CSV, dtype={"ts_code": str})
        return pd.DataFrame(columns=["ts_code", "name", "industry", "market", "list_date"])

    if df is None or df.empty:
        if STOCK_BASIC_CSV.exists():
            return pd.read_csv(STOCK_BASIC_CSV, dtype={"ts_code": str})
        return pd.DataFrame(columns=["ts_code", "name", "industry", "market", "list_date"])

    df["ts_code"] = df["ts_code"].astype(str)
    df.to_csv(STOCK_BASIC_CSV, index=False)
    return df


def _open_dates(pro, start: str, end: str) -> list[str]:
    cal = pro.trade_cal(exchange="SSE", start_date=_yyyymmdd(start), end_date=_yyyymmdd(end), is_open="1")
    if cal is None or cal.empty:
        return []
    return sorted(cal["cal_date"].astype(str).tolist())


def load_market_daily_cache() -> pd.DataFrame:
    if not MARKET_DAILY_CSV.exists():
        return pd.DataFrame(columns=OHLCV_COLS)
    df = pd.read_csv(MARKET_DAILY_CSV, dtype={"ts_code": str, "trade_date": str})
    keep = [c for c in OHLCV_COLS if c in df.columns]
    return df[keep]


def ensure_market_daily(
    asof: str | pd.Timestamp | None = None,
    lookback_tdays: int = MARKET_LOOKBACK_TDAYS,
    sleep: float = 0.28,
) -> dict[str, Any]:
    """
    增量补全 asof 往前 lookback_tdays 个交易日的全 A 日线。
    无 token / 失败时保留已有缓存，不抛（嗅探回退因子池）。
    """
    OUT.mkdir(parents=True, exist_ok=True)
    asof_ts = pd.Timestamp(asof) if asof else pd.Timestamp.now().normalize()
    cached = load_market_daily_cache()
    have: set[str] = set()
    if not cached.empty:
        have = set(_norm_trade_date(cached["trade_date"]).dt.strftime("%Y%m%d"))

    tok = _token()
    meta: dict[str, Any] = {
        "asof": str(asof_ts.date()),
        "cache_path": str(MARKET_DAILY_CSV),
        "had_dates": len(have),
        "fetched": 0,
        "failed": 0,
        "source": "cache" if have else "empty",
        "ok": bool(have),
    }
    if not tok:
        meta["note"] = "无 TUSHARE_TOKEN，使用已有缓存"
        return meta

    import tushare as ts

    pro = ts.pro_api(tok)
    cal_start = (asof_ts - timedelta(days=int(lookback_tdays * 2.2) + 20)).strftime("%Y-%m-%d")
    try:
        dates = _open_dates(pro, cal_start, asof_ts)
    except Exception as e:
        meta["note"] = f"trade_cal fail: {e}"
        return meta

    dates = [d for d in dates if d <= _yyyymmdd(asof_ts)]
    dates = dates[-int(lookback_tdays) :]
    missing = [d for d in dates if d not in have]
    meta["need"] = len(missing)
    meta["window"] = dates[:1] + dates[-1:] if dates else []

    parts: list[pd.DataFrame] = []
    for i, d in enumerate(missing):
        try:
            df = pro.daily(trade_date=d)
        except Exception as e:
            print(f"  market daily fail {d}: {e}")
            meta["failed"] += 1
            time.sleep(max(sleep, 0.5))
            continue
        if df is None or df.empty:
            time.sleep(sleep)
            continue
        keep = [c for c in OHLCV_COLS if c in df.columns]
        df = df[keep].copy()
        df["ts_code"] = df["ts_code"].astype(str)
        df["trade_date"] = df["trade_date"].astype(str).str.replace("-", "").str[:8]
        df = df[~df["ts_code"].str.endswith(".BJ")]
        parts.append(df)
        meta["fetched"] += 1
        if i % 10 == 0 or i == len(missing) - 1:
            print(f"  market daily {d} rows={len(df)} ({i + 1}/{len(missing)})")
        time.sleep(sleep)

    if parts:
        fresh = pd.concat(parts, ignore_index=True)
        if not cached.empty:
            cached = pd.concat([cached, fresh], ignore_index=True)
        else:
            cached = fresh
        cached = cached.drop_duplicates(["ts_code", "trade_date"], keep="last")
        keep_from = dates[0] if dates else None
        if keep_from:
            td = cached["trade_date"].astype(str).str.replace("-", "").str[:8]
            cached = cached[td >= keep_from]
        cached.to_csv(MARKET_DAILY_CSV, index=False)
        meta["source"] = "market_daily"
        meta["ok"] = True
        meta["cache_rows"] = int(len(cached))
        meta["cache_codes"] = int(cached["ts_code"].nunique())
        print(f"wrote {MARKET_DAILY_CSV.name} rows={len(cached)} codes={cached['ts_code'].nunique()}")
    elif not cached.empty:
        meta["source"] = "cache"
        meta["ok"] = True
        meta["cache_rows"] = int(len(cached))
        meta["cache_codes"] = int(cached["ts_code"].nunique())
    else:
        meta["note"] = "无缓存且拉取失败"
        meta["ok"] = False
    return meta


def add_prelimit_features(ohlcv: pd.DataFrame) -> pd.DataFrame:
    """在全市场日线上算嗅探所需量价（无未来函数）。"""
    if ohlcv is None or ohlcv.empty:
        return pd.DataFrame()
    df = ohlcv.copy()
    df["trade_date"] = _norm_trade_date(df["trade_date"])
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    g = df.groupby("ts_code", sort=False)
    close = pd.to_numeric(df["close"], errors="coerce")
    high = pd.to_numeric(df["high"], errors="coerce")
    low = pd.to_numeric(df["low"], errors="coerce")
    vol = pd.to_numeric(df["vol"], errors="coerce")
    df["close"] = close
    df["high"] = high
    df["low"] = low
    df["vol"] = vol
    df["ret_1d"] = g["close"].pct_change(1)
    df["ret_5d"] = g["close"].pct_change(5)
    df["ma20"] = g["close"].rolling(20, min_periods=10).mean().reset_index(level=0, drop=True)
    df["ma60"] = g["close"].rolling(60, min_periods=20).mean().reset_index(level=0, drop=True)
    df["bias_ma20"] = close / df["ma20"] - 1
    hl = (high - low).replace(0, np.nan)
    df["close_loc"] = (close - low) / (hl + 1e-8)
    df["vol_ma5"] = g["vol"].rolling(5, min_periods=3).mean().reset_index(level=0, drop=True)
    df["vol_ma20"] = g["vol"].rolling(20, min_periods=10).mean().reset_index(level=0, drop=True)
    df["vol_ratio_5_20"] = df["vol_ma5"] / (df["vol_ma20"] + 1e-8)
    return df


def near_limit_mask(codes: pd.Series, ret_1d: pd.Series) -> pd.Series:
    """已接近涨停的票留给延续扫描，不进嗅探。"""
    prefix = codes.astype(str).str.split(".").str[0]
    cap = pd.Series(0.095, index=codes.index)
    wide = prefix.str.startswith(("688", "689", "300", "301"))
    cap = cap.mask(wide, 0.185)
    return pd.to_numeric(ret_1d, errors="coerce").fillna(0) >= cap


def drop_st_bj(df: pd.DataFrame, name_col: str = "name") -> pd.DataFrame:
    out = df.copy()
    code = out["ts_code"].astype(str)
    out = out[~(code.str.endswith(".BJ") | code.str.startswith("8") | code.str.startswith("4"))]
    if name_col in out.columns:
        nm = out[name_col].astype(str)
        out = out[~nm.str.contains("ST", case=False, na=False)]
    return out


def load_prelimit_cross_section(
    asof: pd.Timestamp,
    *,
    fetch: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    优先全 A 日线截面；缓存不足则返回空表（调用方回退因子池）。
    """
    meta: dict[str, Any] = {
        "source": "empty",
        "asof": str(pd.Timestamp(asof).date()),
        "n_universe": 0,
        "n_scored": 0,
        "cache_max": None,
        "ok": False,
    }
    if fetch:
        fetch_meta = ensure_market_daily(asof)
        meta["fetch"] = {
            k: fetch_meta.get(k)
            for k in ("fetched", "failed", "need", "ok", "note", "cache_rows", "cache_codes")
        }

    raw = load_market_daily_cache()
    if raw.empty:
        meta["note"] = "无全A日线缓存"
        return pd.DataFrame(), meta

    raw["trade_date"] = _norm_trade_date(raw["trade_date"])
    cache_max = raw["trade_date"].max()
    meta["cache_max"] = str(pd.Timestamp(cache_max).date())
    asof_ts = pd.Timestamp(asof).normalize()
    use_asof = asof_ts if (raw["trade_date"] == asof_ts).any() else pd.Timestamp(cache_max)
    if use_asof != asof_ts:
        meta["asof_used"] = str(use_asof.date())
        meta["note"] = f"asof {asof_ts.date()} 无截面，改用缓存最新日 {use_asof.date()}"

    feat = add_prelimit_features(raw)
    day = feat[feat["trade_date"] == use_asof].copy()
    if day.empty:
        meta["note"] = "截面为空"
        return pd.DataFrame(), meta

    basic = load_stock_basic()
    if not basic.empty:
        day = day.merge(basic[["ts_code", "name", "industry", "market"]], on="ts_code", how="left")
    else:
        day["name"] = day["ts_code"]
        day["industry"] = ""
        day["market"] = ""

    day["name"] = day["name"].fillna(day["ts_code"])
    day["industry"] = day["industry"].fillna("")
    day = drop_st_bj(day)
    amt = pd.to_numeric(day.get("amount"), errors="coerce").fillna(0)
    day = day[amt >= MARKET_MIN_AMOUNT_K]
    day = day[~near_limit_mask(day["ts_code"], day["ret_1d"])]
    meta["source"] = "market_daily"
    meta["n_universe"] = int(len(day))
    meta["ok"] = meta["n_universe"] > 0
    meta["asof"] = str(use_asof.date())
    return day, meta


def write_coverage(meta: dict[str, Any]) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    payload = dict(meta)
    payload["updated"] = datetime.now().isoformat(timespec="seconds")
    PRELIMIT_COVERAGE_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return PRELIMIT_COVERAGE_JSON


def main(argv=None) -> None:
    import argparse

    ap = argparse.ArgumentParser(description="补全全A日线缓存（板后雷达嗅探）")
    ap.add_argument("--asof", default=None)
    ap.add_argument("--lookback", type=int, default=MARKET_LOOKBACK_TDAYS)
    ap.add_argument("--refresh-basic", action="store_true")
    args = ap.parse_args(argv)
    if args.refresh_basic:
        n = len(load_stock_basic(refresh=True))
        print(f"stock_basic n={n}")
    meta = ensure_market_daily(args.asof, lookback_tdays=args.lookback)
    print(json.dumps(meta, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
