# -*- coding: utf-8 -*-
"""
持仓中的 A 股代码若不在 universe.py，自动解析名称并写入股票池。

保存持仓后调用；之后需跑 script_0_download_daily + 因子/打分 才有完整 v2 评分。
"""

from __future__ import annotations

import importlib
import os
import re
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent


def normalize_ts_code(code: str) -> str:
    c = str(code or "").strip().upper()
    if not c:
        return ""
    if re.fullmatch(r"\d{6}", c):
        return f"{c}.SH" if c.startswith("6") else f"{c}.SZ"
    if "." not in c and len(c) == 6:
        return f"{c}.SH" if c.startswith("6") else f"{c}.SZ"
    return c


def _get_tushare_pro():
    import tushare as ts

    token = os.environ.get("TUSHARE_TOKEN")
    token_path = ROOT / "tushare_token.txt"
    if not token and token_path.exists():
        token = token_path.read_text(encoding="utf-8").strip()
    if token:
        return ts.pro_api(token)
    try:
        return ts.pro_api()
    except Exception:
        return None


def fetch_stock_name(ts_code: str) -> str:
    """Tushare stock_basic → AkShare 个股信息 → 代码兜底。"""
    pro = _get_tushare_pro()
    if pro is not None:
        try:
            df = pro.stock_basic(ts_code=ts_code, fields="ts_code,name")
            time.sleep(0.2)
            if df is not None and not df.empty and pd.notna(df.iloc[0].get("name")):
                return str(df.iloc[0]["name"]).strip()
        except Exception:
            pass
    try:
        import akshare as ak

        sym = ts_code.split(".")[0]
        info = ak.stock_individual_info_em(symbol=sym)
        if info is not None and not info.empty:
            col_item = "item" if "item" in info.columns else info.columns[0]
            col_val = "value" if "value" in info.columns else info.columns[1]
            name_row = info[info[col_item].astype(str).str.contains("简称", na=False)]
            if not name_row.empty:
                return str(name_row.iloc[0][col_val]).strip()
    except Exception:
        pass
    return ts_code.split(".")[0]


def sync_holdings_to_universe(ts_codes: list[str]) -> list[dict]:
    """
    将不在池内的 ts_code 追加到 universe.py 的 CANDIDATE_STOCKS（排序去重）。

    返回本次新加入列表：[{ts_code, name}, ...]
    """
    from sort_universe import dedupe_stocks, load_stocks, rewrite_universe
    from universe import CANDIDATE_TS_CODES

    pool = set(CANDIDATE_TS_CODES)
    pending: list[tuple[str, str]] = []
    for raw in ts_codes:
        code = normalize_ts_code(raw)
        if not code or code in pool or code in {c for c, _ in pending}:
            continue
        name = fetch_stock_name(code)
        pending.append((code, name))
        pool.add(code)

    if not pending:
        return []

    text = (ROOT / "universe.py").read_text(encoding="utf-8")
    stocks = load_stocks(text)
    stocks.extend(pending)
    stocks, _ = dedupe_stocks(stocks)
    stocks = sorted(stocks, key=lambda item: (int(item[0].split(".")[0]), item[0].split(".")[1]))
    rewrite_universe(stocks)

    import universe

    importlib.reload(universe)
    return [{"ts_code": c, "name": n} for c, n in pending]
