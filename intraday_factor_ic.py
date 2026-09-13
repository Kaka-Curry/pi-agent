# -*- coding: utf-8 -*-
"""日内因子提取 + IC 检验。

两层：
  A. 日线 OHLC 的「日内形态」因子（bars_daily，2020~2026，1330 天，IC 有意义）
  B. 分钟级真·日内因子（bars_1min，目前仅 ~8 天满覆盖，IC 仅初步、需标注）

前向收益：fwd_1d / fwd_2d / fwd_5d（收盘对收盘）。
IC：每日横截面 Spearman 秩相关 → IC 均值 / ICIR / 正占比 / 截面数。

用法：
  python intraday_factor_ic.py                 # 日线形态因子 IC（全历史）
  python intraday_factor_ic.py --minute        # 追加分钟因子 IC（初步）
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from pkg.data import loader

ROOT = Path(__file__).resolve().parent

# ── 日线日内形态因子 ─────────────────────────────────────────
def daily_shape_factors(df: pd.DataFrame) -> pd.DataFrame:
    """从日线 OHLC 提取刻画日内价格路径的形态因子。"""
    out = df.sort_values(["ts_code", "trade_date"]).copy()
    g = out.groupby("ts_code", group_keys=False)
    prev_close = g["close"].shift(1)
    rng = (out["high"] - out["low"]).replace(0, np.nan)  # 一字板无振幅

    out["open_gap"] = out["open"] / prev_close - 1          # 跳空
    out["open_pos"] = (out["open"] - out["low"]) / rng      # 开盘位置(0=最低,1=最高)
    out["close_pos"] = (out["close"] - out["low"]) / rng    # 收盘位置
    out["close_strength"] = out["close"] / out["open"] - 1  # 收盘对开盘强度
    out["upper_shadow"] = (out["high"] - out[["open", "close"]].max(axis=1)) / prev_close
    out["lower_shadow"] = (out[["open", "close"]].min(axis=1) - out["low"]) / prev_close
    out["amplitude"] = rng / prev_close                     # 振幅
    out["body_ratio"] = (out["close"] - out["open"]).abs() / rng  # 实体占比

    # 前向收益（收盘对收盘）
    out["fwd_1d"] = g["close"].shift(-1) / out["close"] - 1
    out["fwd_2d"] = g["close"].shift(-2) / out["close"] - 1
    out["fwd_5d"] = g["close"].shift(-5) / out["close"] - 1
    return out


# ── 分钟级日内因子（初步，数据浅）──────────────────────────
def minute_factors(con: sqlite3.Connection) -> pd.DataFrame:
    df = pd.read_sql_query(
        "SELECT ts_code, trade_date, trade_time, open, high, low, close, vol, amount "
        "FROM bars_1min",
        con,
    )
    df["trade_time"] = pd.to_datetime(df["trade_time"])
    df["hhmm"] = df["trade_time"].dt.hour * 100 + df["trade_time"].dt.minute

    rows = []
    for (code, date), grp in df.groupby(["ts_code", "trade_date"]):
        grp = grp.sort_values("trade_time")
        o = grp["open"].iloc[0]
        c = grp["close"].iloc[-1]
        vwap = (grp["amount"].sum() / grp["vol"].sum()) if grp["vol"].sum() > 0 else np.nan

        morning = grp[grp["hhmm"] <= 1000]            # 9:30-10:00 早盘
        tail = grp[grp["hhmm"] >= 1430]               # 14:30-15:00 尾盘
        total_vol = grp["vol"].sum()

        def ret_win(w, open_px):
            if w.empty or w["close"].iloc[-1] == 0:
                return np.nan
            return w["close"].iloc[-1] / open_px - 1

        rows.append({
            "ts_code": code,
            "trade_date": date,
            "vwap_dev": (c / vwap - 1) if vwap and not pd.isna(vwap) else np.nan,
            "morning_ret": ret_win(morning, o),       # 早盘动量
            "tail_ret": ret_win(tail, tail["open"].iloc[0] if not tail.empty else np.nan),
            "morning_vol_share": morning["vol"].sum() / total_vol if total_vol > 0 else np.nan,
            "tail_vol_share": tail["vol"].sum() / total_vol if total_vol > 0 else np.nan,
        })
    return pd.DataFrame(rows)


# ── IC 计算 ──────────────────────────────────────────────
def compute_ic(df: pd.DataFrame, factor: str, fwd: str, min_stocks: int = 30) -> dict:
    ics = []
    for _, sub in df.groupby("trade_date"):
        s = sub[[factor, fwd]].dropna()
        if len(s) < min_stocks:
            continue
        if s[factor].nunique() < 3 or s[fwd].nunique() < 3:
            continue
        ics.append(s[factor].corr(s[fwd], method="spearman"))
    ics = pd.Series(ics, dtype=float)
    if ics.empty or ics.std() == 0:
        return {"ic_mean": np.nan, "icir": np.nan, "pct_pos": np.nan, "n_days": len(ics)}
    return {
        "ic_mean": ics.mean(),
        "icir": ics.mean() / ics.std(),
        "pct_pos": float((ics > 0).mean()),
        "n_days": len(ics),
    }


def report(title: str, df: pd.DataFrame, factors: list[str], fwds: list[str],
           note: str = "") -> pd.DataFrame:
    print(f"\n{'='*78}\n{title}\n{'='*78}")
    if note:
        print(f"⚠️  {note}")
    table = []
    for f in factors:
        for fwd in fwds:
            r = compute_ic(df, f, fwd)
            r.update({"factor": f, "fwd": fwd})
            table.append(r)
    out = pd.DataFrame(table).sort_values("icir", ascending=False, key=abs)
    print(out.to_string(index=False, float_format=lambda x: f"{x:+.4f}"))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minute", action="store_true", help="追加分钟因子 IC（初步）")
    args = ap.parse_args()

    # ── A. 日线形态因子 ──
    daily = loader.load_pool_daily()
    daily = daily_shape_factors(daily)
    print(f"日线面板: {daily['ts_code'].nunique()} 只 × {daily['trade_date'].nunique()} 日")

    shape_factors = [
        "open_gap", "open_pos", "close_pos", "close_strength",
        "upper_shadow", "lower_shadow", "amplitude", "body_ratio",
    ]
    report("A. 日线日内形态因子 IC（1330 天，有意义）", daily,
           shape_factors, ["fwd_1d", "fwd_2d", "fwd_5d"])

    # ── B. 分钟因子（初步）──
    if args.minute:
        con = sqlite3.connect(str(ROOT / "data" / "minute_db" / "pool_1min.sqlite"))
        minute = minute_factors(con)
        con.close()
        # 前向收益：接日线
        fwd_map = daily[["ts_code", "trade_date", "fwd_1d", "fwd_2d", "fwd_5d"]].copy()
        fwd_map["trade_date"] = pd.to_datetime(fwd_map["trade_date"]).dt.strftime("%Y-%m-%d")
        minute = minute.merge(fwd_map, on=["ts_code", "trade_date"], how="left")
        ndays = minute["trade_date"].nunique()
        minute_f = ["vwap_dev", "morning_ret", "tail_ret", "morning_vol_share", "tail_vol_share"]
        report(f"B. 分钟级日内因子 IC（仅 {ndays} 天满覆盖，纯初步）", minute,
               minute_f, ["fwd_1d", "fwd_2d"],
               note=f"数据仅 {ndays} 个横截面，ICIR 无统计意义，只作框架验证。")


if __name__ == "__main__":
    main()
