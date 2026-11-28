# -*- coding: utf-8 -*-
"""15分钟线日内因子 IC 检验（134 交易日，2026-03~09）。

从 data/minute_bars_15/YYYYMMDD/*.csv 提取日内因子，与 bars_daily 前向收益
做横截面 Spearman IC。

因子（均可在 T-1 收盘获取，无前视）：
  vwap_dev         收盘相对 VWAP 偏离
  morning_ret      早盘 30 分钟动量（open→10:00）
  tail_ret         尾盘 30 分钟动量（14:30→15:00）
  am_ret / pm_ret  上午/下午拆分
  morning_vol_share 早盘量占比 / tail_vol_share 尾盘量占比
  amplitude        日内振幅
  close_loc        收盘在日内区间位置
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from pkg.data import loader

ROOT = Path(__file__).resolve().parent
CSV_DIR = ROOT / "data" / "minute_bars_15"


def load_minute15() -> pd.DataFrame:
    frames = []
    for day_dir in sorted(CSV_DIR.iterdir()):
        if not day_dir.is_dir() or not day_dir.name.isdigit():
            continue
        for f in day_dir.glob("*.csv"):
            code = f.stem.replace("_", ".")  # 000636_SZ -> 000636.SZ
            df = pd.read_csv(f, parse_dates=["trade_time"])
            df["ts_code"] = code
            df["date"] = df["trade_time"].dt.strftime("%Y-%m-%d")
            frames.append(df)
    return pd.concat(frames, ignore_index=True)


def intraday_factors(m15: pd.DataFrame) -> pd.DataFrame:
    m15 = m15.sort_values(["ts_code", "trade_time"]).copy()
    m15["hhmm"] = m15["trade_time"].dt.hour * 100 + m15["trade_time"].dt.minute

    rows = []
    for (code, date), g in m15.groupby(["ts_code", "date"]):
        g = g.sort_values("trade_time")
        o = g["open"].iloc[0]
        c = g["close"].iloc[-1]
        total_vol = g["vol"].sum()
        vwap = g["amount"].sum() / total_vol if total_vol > 0 else np.nan
        morning = g[g["hhmm"] <= 1000]          # 09:45, 10:00
        tail = g[g["hhmm"] >= 1430]             # 14:30, 14:45, 15:00
        am = g[g["hhmm"] <= 1130]               # 上午
        pm = g[g["hhmm"] > 1130]                # 下午
        rng = g["high"].max() - g["low"].min()

        def ret_of(sub, start_px):
            if sub.empty or start_px == 0:
                return np.nan
            return sub["close"].iloc[-1] / start_px - 1

        rows.append({
            "ts_code": code,
            "trade_date": date,
            "vwap_dev": (c / vwap - 1) if vwap and not pd.isna(vwap) else np.nan,
            "morning_ret": ret_of(morning, o),
            "tail_ret": ret_of(tail, tail["open"].iloc[0]) if not tail.empty else np.nan,
            "am_ret": ret_of(am, am["open"].iloc[0]) if not am.empty else np.nan,
            "pm_ret": ret_of(pm, pm["open"].iloc[0]) if not pm.empty else np.nan,
            "morning_vol_share": morning["vol"].sum() / total_vol if total_vol > 0 else np.nan,
            "tail_vol_share": tail["vol"].sum() / total_vol if total_vol > 0 else np.nan,
            "amplitude": rng / o if o != 0 else np.nan,
            "close_loc": (c - g["low"].min()) / rng if rng != 0 else np.nan,
        })
    return pd.DataFrame(rows)


def compute_ic(df: pd.DataFrame, factor: str, fwd: str, min_stocks: int = 30) -> dict:
    ics = []
    for _, s in df.dropna(subset=[factor, fwd]).groupby("trade_date"):
        if len(s) < min_stocks or s[factor].nunique() < 3 or s[fwd].nunique() < 3:
            continue
        ics.append(s[factor].corr(s[fwd], method="spearman"))
    ics = pd.Series(ics, dtype=float)
    if ics.empty or ics.std() == 0:
        return {"ic_mean": np.nan, "icir": np.nan, "n": len(ics)}
    return {"ic_mean": ics.mean(), "icir": ics.mean() / ics.std(), "n": len(ics)}


def main() -> None:
    print("加载 15min 数据...", flush=True)
    m15 = load_minute15()
    print(f"  15min 行数: {len(m15)}, 覆盖 {m15['ts_code'].nunique()} 只 × {m15['date'].nunique()} 日")

    factors = intraday_factors(m15)
    print(f"  日内因子: {len(factors)} 行")

    # 前向收益（用 bars_daily 收盘对收盘）
    daily = loader.load_pool_daily()
    daily["trade_date"] = pd.to_datetime(daily["trade_date"]).dt.strftime("%Y-%m-%d")
    daily = daily.sort_values(["ts_code", "trade_date"])
    g = daily.groupby("ts_code", group_keys=False)
    daily["fwd_1d"] = g["close"].shift(-1) / daily["close"] - 1
    daily["fwd_5d"] = g["close"].shift(-5) / daily["close"] - 1

    df = factors.merge(
        daily[["ts_code", "trade_date", "fwd_1d", "fwd_5d"]],
        on=["ts_code", "trade_date"], how="left",
    )

    facs = ["vwap_dev", "morning_ret", "tail_ret", "am_ret", "pm_ret",
            "morning_vol_share", "tail_vol_share", "amplitude", "close_loc"]
    print(f"\n{'='*64}")
    print(f"日内因子 IC（{df['trade_date'].nunique()} 天，横截面 Spearman）")
    print(f"{'='*64}")
    print(f"{'因子':<20}{'fwd_1d IC':>12}{'ICIR':>10}{'fwd_5d IC':>12}{'ICIR':>10}")
    rows = []
    for f in facs:
        r1 = compute_ic(df, f, "fwd_1d")
        r5 = compute_ic(df, f, "fwd_5d")
        rows.append({"factor": f, **r1, "fwd": "fwd_1d"})
        rows.append({"factor": f, **r5, "fwd": "fwd_5d"})
        print(f"{f:<20}{r1['ic_mean']:>+12.4f}{r1['icir']:>+10.2f}"
              f"{r5['ic_mean']:>+12.4f}{r5['icir']:>+10.2f}")

    out = pd.DataFrame(rows).sort_values("icir", key=abs, ascending=False)
    print(f"\n最强（按 |ICIR|）:")
    print(out.head(6).to_string(index=False, float_format=lambda x: f"{x:+.4f}"))


if __name__ == "__main__":
    main()
