#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/minute/reader.py — 分钟库统一读入口
======================================
⚠️ 单位与数据缺陷（2026-09-27 实测，全部已在本模块内处理，勿绕过本模块直读）

1. **`vol` 单位是【股】，而日线面板 `panel_all_a.vol` 单位是【手】。**
   实测（2026-09 全样本）：`sum(分钟 vol) / 面板 vol` 中位 **100.000，IQR 也是 [100,100]**。
   谁把两者直接比，就会**错 100 倍且不报错**。本模块统一输出为【股】。

2. **`amount` 单位是【元】（与面板的千元不同），但缺失率中位 96.8%(sina) / 97.6%(tx)。**
   即 amount **实质上不可用**。任何需要成交额加权的特征（真 VWAP、成交额分位）
   在本库上算不出来 —— 只可用 `vol` 加权的典型价代理（见 fingerprint.py）。
   本模块保留该列但不承诺可用性；`amount_coverage()` 可随时复核。

3. **数据源在 2026-07-09 从 `sina` 切换到 `tx`**（无重叠日）。
   两个源的 bar 构造/取整可能不同，跨切换点的日内水平量存在系统性偏移风险。
   故本模块总是输出 `source` 列，供分析层按源分组或至少做切换点前后对照。

4. **早期日期覆盖极少**（2026-03-06 起只有 3~13 只/日）。
   覆盖度演化（16 根完整日）：
     >= 300 只/日 : 2026-03-20 起
     >= 600 只/日 : 2026-03-23 起（129 个交易日）
     >= 900 只/日 : 2026-07-10 起（55 个交易日）
   故跨截面研究实际可用窗口是 **2026-03-23 起**，不是库里最初的 2026-03-06。
   `coverage()` 用来在任何分析前先行确认。

5. **`dyn_min15` 的域本身是「Tier A∪B 低位滞涨候选池」，不是全市场。**
   2026-09 实测：全市场 ≥+9.8% 的 124 只中该域只命中 6 只（4.8%，低于随机的 24.6%）。
   ⇒ 该域跑出来的任何结论都只是【域内条件结论】，不可外推为全市场规律。

6. **每日 15min 应为 16 根**（上午 8 根 09:45~11:30 + 下午 8 根 13:15~15:00）。
   实测存在 2 根/15 根的残缺日 ⇒ 一律用 `min_bars` 过滤，默认 16。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DB_DIR = ROOT / "data" / "minute_db"

DBS: dict[str, Path] = {
    "dyn": DB_DIR / "dyn_min15.sqlite",     # Tier A∪B 动态域，1166 只
    "pool": DB_DIR / "pool_min15.sqlite",   # 池内 195 只
}

# 每日 15min bar 的规范根数与时点（15:00 收盘的最后一根）
BARS_PER_DAY = 16
BAR_END_MINUTES = ["09:45", "10:00", "10:15", "10:30", "10:45", "11:00",
                   "11:15", "11:30", "13:15", "13:30", "13:45", "14:00",
                   "14:15", "14:30", "14:45", "15:00"]


def _norm_date(s) -> str:
    """'2026-09-24' -> '20260924'；已是 8 位则原样。"""
    return str(s).replace("-", "")


def coverage(db: str = "dyn", min_bars: int = 16) -> pd.DataFrame:
    """
    每日覆盖度（用于任何分析前的可行性确认）。
    返回 trade_date(YYYYMMDD) / n_code / first_date_ok 等。
    """
    import sqlite3
    p = DBS[db]
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        q = f"""
        select trade_date, count(*) n_code from (
            select trade_date, ts_code, count(*) k
            from bars_min group by trade_date, ts_code
        ) where k >= {int(min_bars)}
        group by trade_date order by trade_date
        """
        d = pd.read_sql_query(q, con)
    finally:
        con.close()
    d["trade_date"] = d["trade_date"].map(_norm_date)
    return d


def amount_coverage(db: str = "dyn") -> dict:
    """复核 amount 可用性（结论：不可用）。返回整体与分源缺失率。"""
    import sqlite3
    p = DBS[db]
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        d = pd.read_sql_query(
            "select source, count(*) n, "
            "sum(case when amount is null then 1 else 0 end) n_null "
            "from bars_min group by source", con)
    finally:
        con.close()
    d["null_pct"] = (d["n_null"] / d["n"] * 100).round(2)
    return {"by_source": d.to_dict("records"),
            "usable": bool((d["null_pct"] < 5).all()),
            "note": "amount 缺失率 ~97%，实质不可用；请用 vol 加权代理"}


def load_bars(db: str = "dyn", start: str | None = None, end: str | None = None,
              codes: list[str] | None = None, min_bars: int = BARS_PER_DAY,
              verbose: bool = True) -> pd.DataFrame:
    """
    读取分钟 bar，返回长表：
      ts_code / trade_date(YYYYMMDD) / trade_date_raw / bar_idx(0..15) /
      trade_time / open / high / low / close / vol(股) / amount(元, 多为 NaN) /
      source / n_bars

    过滤：
      - 只保留当日 bar 数 >= min_bars 的 (code, date)，杜绝残缺日
      - 只保留 bar_idx < BARS_PER_DAY 的前 16 根（个别日可能有额外根）
    """
    import sqlite3
    p = DBS.get(db)
    if p is None or not p.exists():
        raise FileNotFoundError(f"分钟库不存在：{db} -> {p}")

    cond = []
    if start:
        cond.append(f"trade_date >= '{_iso(start)}'")
    if end:
        cond.append(f"trade_date <= '{_iso(end)}'")
    if codes:
        cs = ",".join("'" + str(c) + "'" for c in codes)
        cond.append(f"ts_code in ({cs})")
    where = (" where " + " and ".join(cond)) if cond else ""

    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        df = pd.read_sql_query(f"select * from bars_min{where}", con)
    finally:
        con.close()

    if df.empty:
        return df

    df = df[["ts_code", "trade_time", "trade_date", "open", "high", "low",
             "close", "vol", "amount", "source"]].copy()
    for c in ("open", "high", "low", "close", "vol", "amount"):
        df[c] = pd.to_numeric(df[c], errors="coerce")

    df["trade_time"] = pd.to_datetime(df["trade_time"], errors="coerce")
    df = df.sort_values(["ts_code", "trade_time"])

    df["trade_date_raw"] = df["trade_date"]
    df["trade_date"] = df["trade_date"].map(_norm_date)

    # 日内序号：按 (code,date) 内的时间排序
    df["bar_idx"] = df.groupby(["ts_code", "trade_date"]).cumcount()
    df["n_bars"] = df.groupby(["ts_code", "trade_date"])["bar_idx"].transform("size")

    n0 = len(df)
    if min_bars and min_bars > 1:
        df = df[df["n_bars"] >= int(min_bars)]
    df = df[df["bar_idx"] < BARS_PER_DAY].reset_index(drop=True)

    if verbose:
        print(f"  [{db}] bars {n0:,} -> {len(df):,} 行"
              f"（min_bars={min_bars}）| {df['ts_code'].nunique()} 只 | "
              f"{df['trade_date'].nunique()} 日 | "
              f"{df['trade_date'].min()} -> {df['trade_date'].max()}")
    return df


def _iso(d: str) -> str:
    """'20260323' -> '2026-03-23'（库内日期是带横线的字符串）。"""
    s = _norm_date(d)
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else str(d)


def to_wide(df: pd.DataFrame, field: str = "close") -> pd.DataFrame:
    """
    (code,date,bar_idx) 长表 -> 宽表。
    index = MultiIndex(trade_date, ts_code)，columns = bar_idx 0..15。
    便于做「同一天同一根 bar」的横截面运算。
    """
    return df.pivot_table(index=["trade_date", "ts_code"], columns="bar_idx",
                          values=field, aggfunc="last").sort_index()
