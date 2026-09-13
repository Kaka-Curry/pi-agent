# -*- coding: utf-8 -*-
"""统一数据读取入口。

按根目录 DATA_CONVENTIONS.md 的口径提供统一读接口，收敛散落各脚本的 read_csv。
规范单位：vol=股, amount=元, OHLC=元, 不复权；trade_date 统一 `YYYY-MM-DD`。

各数据源现状（详见 DATA_CONVENTIONS.md）：
  - input_data.csv                 日线 raw，vol=手 / amount=千元，trade_date=YYYY-MM-DD
  - input_data_with_factors.csv    日线 raw + 因子列，同上单位
  - pool_daily.sqlite (bars_daily) 日线，vol=股 / amount=元（已归一），trade_date=YYYYMMDD
  - pool_1min.sqlite  (bars_1min)  1min，vol=股 / amount=元（已归一），trade_date=YYYY-MM-DD
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]  # pkg/data/loader.py -> 项目根
DATA = ROOT / "data"

# 单位转换（tushare 原生 -> 规范）
SHARES_PER_LOT = 100.0
YUAN_PER_KYUAN = 1000.0

RAW_DAILY_CSV = DATA / "input_data.csv"
FACTOR_PANEL_CSV = DATA / "input_data_with_factors.csv"
POOL_DAILY_DB = DATA / "minute_db" / "pool_daily.sqlite"
POOL_MINUTE_DB = DATA / "minute_db" / "pool_1min.sqlite"


def load_raw_daily(usecols=None) -> pd.DataFrame:
    """读 input_data.csv（tushare 原始口径：vol=手, amount=千元, trade_date=YYYY-MM-DD）。

    注意：这是 手/千元，不是规范单位。跨表比量能前先转股/元（×100 / ×1000）。
    """
    return pd.read_csv(RAW_DAILY_CSV, usecols=usecols)


def load_factor_panel(usecols=None, canonical_units: bool = True) -> pd.DataFrame:
    """读 input_data_with_factors.csv（日线 + 因子面板）。

    canonical_units=True 时把 vol/amount 转规范口径（股/元），其余因子列原样。
    trade_date 保持 YYYY-MM-DD。
    """
    df = pd.read_csv(FACTOR_PANEL_CSV, usecols=usecols)
    if canonical_units and "vol" in df.columns:
        df["vol"] = df["vol"] * SHARES_PER_LOT
    if canonical_units and "amount" in df.columns:
        df["amount"] = df["amount"] * YUAN_PER_KYUAN
    return df


def _in_clause(col: str, values: list[str]) -> str:
    return f"{col} IN ({','.join('?' * len(values))})"


def load_pool_daily(ts_codes: list[str] | None = None, start: str | None = None,
                    end: str | None = None) -> pd.DataFrame:
    """读 pool_daily.sqlite 的 bars_daily（已是规范口径 股/元, trade_date=YYYYMMDD）。

    返回前把 trade_date 转成 YYYY-MM-DD，与 input_data 口径对齐。
    start/end 用 YYYYMMDD（与库内一致）。
    """
    q = ("SELECT ts_code, trade_date, open, high, low, close, vol, amount "
         "FROM bars_daily WHERE 1=1")
    params: list[str] = []
    if ts_codes:
        q += f" AND {_in_clause('ts_code', ts_codes)}"
        params += list(ts_codes)
    if start:
        q += " AND trade_date >= ?"
        params.append(start)
    if end:
        q += " AND trade_date <= ?"
        params.append(end)
    con = sqlite3.connect(str(POOL_DAILY_DB))
    df = pd.read_sql_query(q, con, params=params)
    con.close()
    if not df.empty:
        df["trade_date"] = pd.to_datetime(df["trade_date"], format="%Y%m%d").dt.strftime("%Y-%m-%d")
    return df


def load_pool_minute(ts_codes: list[str] | None = None, start: str | None = None,
                     end: str | None = None) -> pd.DataFrame:
    """读 pool_1min.sqlite 的 bars_1min（规范口径 股/元, trade_date=YYYY-MM-DD）。

    start/end 用 YYYY-MM-DD（与库内一致）。返回含 trade_time（datetime）。
    """
    q = ("SELECT ts_code, trade_time, trade_date, open, high, low, close, vol, amount "
         "FROM bars_1min WHERE 1=1")
    params: list[str] = []
    if ts_codes:
        q += f" AND {_in_clause('ts_code', ts_codes)}"
        params += list(ts_codes)
    if start:
        q += " AND trade_date >= ?"
        params.append(start)
    if end:
        q += " AND trade_date <= ?"
        params.append(end)
    con = sqlite3.connect(str(POOL_MINUTE_DB))
    df = pd.read_sql_query(q, con, params=params)
    con.close()
    if not df.empty:
        df["trade_time"] = pd.to_datetime(df["trade_time"])
    return df
