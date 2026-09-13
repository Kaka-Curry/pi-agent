"""数据获取：涨停事件 + 日线 OHLCV（Tushare 字段见模块 docstring）。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from .config import (
    EVENTS_CSV,
    FACTORS_CSV,
    INDEX_CSI300_CSV,
    MOCK_CSI300,
    MOCK_EVENTS,
    MOCK_OHLCV,
    OHLCV_CSV,
    ResearchConfig,
)


def _token() -> str:
    root = Path(__file__).resolve().parents[1]
    p = root / "tushare_token.txt"
    return os.environ.get("TUSHARE_TOKEN") or (p.read_text().strip() if p.exists() else "")


def _norm_trade_date(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.astype(str).str.replace("-", "").str[:8], format="%Y%m%d")


def write_mock_if_needed() -> None:
    MOCK_EVENTS.parent.mkdir(parents=True, exist_ok=True)
    if not MOCK_EVENTS.exists():
        rows = []
        codes = ["688981.SH", "002415.SZ", "300308.SZ", "000001.SZ"]
        names = ["中芯国际", "海康威视", "中际旭创", "平安银行"]
        inds = ["半导体", "光学光电", "通信设备", "银行"]
        base = pd.Timestamp("2026-07-01")
        for i in range(10):
            d = (base + pd.Timedelta(days=i)).strftime("%Y%m%d")
            if pd.Timestamp(d).weekday() >= 5:
                continue
            for j, c in enumerate(codes):
                rows.append(
                    {
                        "trade_date": d,
                        "ts_code": c,
                        "name": names[j],
                        "industry": inds[j],
                        "close": 100 + i + j,
                        "pct_chg": 10.0 if j < 3 else 9.9,
                        "amount": 8e8,
                        "float_mv": 5e10,
                        "total_mv": 6e10,
                        "turnover_ratio": 8.0 + j,
                        "fd_amount": 2e7,
                        "first_time": 93500 + j * 1000,
                        "last_time": 145000,
                        "open_times": j % 3,
                        "up_stat": f"{1 + j % 2}/{1 + j % 2}",
                        "limit_times": 1 + (j % 2),
                        "limit": "U",
                    }
                )
        pd.DataFrame(rows).to_csv(MOCK_EVENTS, index=False)

    if not MOCK_OHLCV.exists():
        rows = []
        codes = ["688981.SH", "002415.SZ", "300308.SZ", "000001.SZ"]
        rng = np.random.default_rng(42)
        for c in codes:
            px = 90.0
            for k in range(90):
                d = (pd.Timestamp("2026-04-01") + pd.Timedelta(days=k)).strftime("%Y%m%d")
                if pd.Timestamp(d).weekday() >= 5:
                    continue
                ret = float(rng.normal(0.002, 0.02))
                o = px
                cpx = max(1.0, px * (1 + ret))
                h = max(o, cpx) * 1.01
                low = min(o, cpx) * 0.99
                rows.append(
                    {
                        "ts_code": c,
                        "trade_date": d,
                        "open": round(o, 2),
                        "high": round(h, 2),
                        "low": round(low, 2),
                        "close": round(cpx, 2),
                        "vol": 1e5,
                        "amount": cpx * 1e5,
                    }
                )
                px = cpx
        pd.DataFrame(rows).to_csv(MOCK_OHLCV, index=False)


def load_limit_events(cfg: ResearchConfig, path: Optional[Path] = None) -> pd.DataFrame:
    path = path or (EVENTS_CSV if EVENTS_CSV.exists() else None)
    if path is None or not Path(path).exists():
        write_mock_if_needed()
        path = MOCK_EVENTS
    df = pd.read_csv(path, dtype={"ts_code": str})
    df["trade_date"] = _norm_trade_date(df["trade_date"])
    if "limit" in df.columns:
        df = df[df["limit"].astype(str).str.upper() == "U"]
    df = df[(df["trade_date"] >= pd.Timestamp(cfg.start)) & (df["trade_date"] <= pd.Timestamp(cfg.end))]
    return df.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)


def load_ohlcv(cfg: ResearchConfig, path: Optional[Path] = None) -> pd.DataFrame:
    path = path or (OHLCV_CSV if OHLCV_CSV.exists() else None)
    if path is None or not Path(path).exists():
        write_mock_if_needed()
        path = MOCK_OHLCV
    df = pd.read_csv(path, dtype={"ts_code": str})
    df["trade_date"] = _norm_trade_date(df["trade_date"])
    return df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)


def load_pool_factors() -> pd.DataFrame:
    if not FACTORS_CSV.exists():
        return pd.DataFrame()
    return pd.read_csv(FACTORS_CSV, parse_dates=["trade_date"], dtype={"ts_code": str}, low_memory=False)


def load_csi300_returns() -> pd.DataFrame:
    """
    沪深300日收益（收盘同比）。
    近期 full 文件可能缺 open/pct_chg，统一用 close.pct_change()。
    返回列：trade_date, bm_ret_1d, bm_close
    """
    path = INDEX_CSI300_CSV if INDEX_CSI300_CSV.exists() else None
    if path is None:
        write_mock_if_needed()
        # 顺带 mock 指数
        if not MOCK_CSI300.exists():
            dates = pd.bdate_range("2026-04-01", "2026-07-29")
            px = 4500.0
            rows = []
            rng = np.random.default_rng(7)
            for d in dates:
                px = px * (1 + float(rng.normal(0.0005, 0.012)))
                rows.append({"trade_date": d.strftime("%Y%m%d"), "close": px})
            pd.DataFrame(rows).to_csv(MOCK_CSI300, index=False)
        path = MOCK_CSI300

    df = pd.read_csv(path)
    df["trade_date"] = _norm_trade_date(df["trade_date"])
    df = df.sort_values("trade_date").drop_duplicates("trade_date", keep="last")
    df["bm_close"] = pd.to_numeric(df["close"], errors="coerce")
    df["bm_ret_1d"] = df["bm_close"].pct_change(1)
    return df[["trade_date", "bm_ret_1d", "bm_close"]].dropna(subset=["bm_close"]).reset_index(drop=True)


def filter_universe(events: pd.DataFrame, cfg: ResearchConfig) -> pd.DataFrame:
    df = events.copy()
    if cfg.drop_st and "name" in df.columns:
        nm = df["name"].astype(str)
        df = df[~nm.str.contains("ST", case=False, na=False)]
    if cfg.drop_bj:
        code = df["ts_code"].astype(str)
        mask_bj = code.str.endswith(".BJ") | code.str.startswith("8") | code.str.startswith("4")
        df = df.loc[~mask_bj]

    if "amount" in df.columns and cfg.min_amount > 0:
        df = df[pd.to_numeric(df["amount"], errors="coerce").fillna(0) >= cfg.min_amount]
    if "list_date" in df.columns and cfg.min_list_days > 0:
        ld = _norm_trade_date(df["list_date"])
        df = df[(df["trade_date"] - ld).dt.days >= cfg.min_list_days]
    return df.reset_index(drop=True)


def build_calendar(ohlcv: pd.DataFrame) -> list[pd.Timestamp]:
    return sorted(pd.to_datetime(ohlcv["trade_date"]).unique())


def next_trade_day(cal: list[pd.Timestamp], d: pd.Timestamp, n: int = 1) -> Optional[pd.Timestamp]:
    arr = list(cal)
    if d in arr:
        i = arr.index(d)
    else:
        i = next((k for k, x in enumerate(arr) if x >= d), None)
        if i is None:
            return None
        if arr[i] != d:
            i -= 1
        if i < 0:
            return None
    j = i + n
    return arr[j] if 0 <= j < len(arr) else None
