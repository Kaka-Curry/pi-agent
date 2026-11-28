"""
标签定义（特征仅用 L 及以前；标签用 L+1 起）。

1. y_limit_next — 次日是否继续涨停
2. y_excess_1d — 次日是否跑赢基准（默认沪深300收盘同比）
3. y_maxret_hit — 未来 H 日最大浮盈是否 ≥ 阈值
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from tqdm import tqdm

from .config import ResearchConfig
from .data_loader import build_calendar, load_csi300_returns, next_trade_day


def _is_limit_up(pct: float, code: str, thr_main: float = 9.5, thr_20: float = 19.0) -> bool:
    if pct != pct:
        return False
    if str(code).startswith(("300", "301", "688")):
        return pct >= thr_20
    return pct >= thr_main


def attach_labels(
    factors: pd.DataFrame,
    ohlcv: pd.DataFrame,
    cfg: ResearchConfig,
    show_progress: bool = True,
) -> pd.DataFrame:
    if factors.empty:
        return factors

    cal = build_calendar(ohlcv)
    px = ohlcv.copy()
    px["trade_date"] = pd.to_datetime(px["trade_date"])
    px = px.sort_values(["ts_code", "trade_date"])
    idx = px.set_index(["ts_code", "trade_date"])
    bm_map = load_csi300_returns().set_index("trade_date")["bm_ret_1d"].to_dict()

    records = list(factors.itertuples(index=False))
    it = tqdm(records, desc="labels") if show_progress else records
    tmp = []

    for row in it:
        r = row._asdict() if hasattr(row, "_asdict") else dict(zip(factors.columns, row))
        code = str(r["ts_code"])
        L = pd.Timestamp(r["event_date"])
        d1 = next_trade_day(cal, L, 1)
        if d1 is None or (code, d1) not in idx.index:
            continue
        bar1 = idx.loc[(code, d1)]
        if isinstance(bar1, pd.DataFrame):
            bar1 = bar1.iloc[-1]

        entry = float(bar1["open"] if cfg.entry == "next_open" else bar1["close"])
        prev_close = float(r.get("close_L") or np.nan)
        open_pct = (entry / prev_close - 1) if prev_close and prev_close == prev_close else np.nan
        fillable = 0 if (pd.notna(open_pct) and _is_limit_up(open_pct * 100, code)) else 1

        close1 = float(bar1["close"])
        ret_1d = close1 / entry - 1 if entry > 0 else np.nan
        pct_chg_1 = (close1 / prev_close - 1) * 100 if prev_close else np.nan
        y_limit = int(_is_limit_up(float(pct_chg_1), code)) if pct_chg_1 == pct_chg_1 else 0

        max_px = entry
        for h in range(1, cfg.max_ret_horizon + 1):
            dh = next_trade_day(cal, L, h)
            if dh is None or (code, dh) not in idx.index:
                break
            bh = idx.loc[(code, dh)]
            if isinstance(bh, pd.DataFrame):
                bh = bh.iloc[-1]
            max_px = max(max_px, float(bh["high"]))

        max_ret = max_px / entry - 1 if entry > 0 else np.nan
        y_max = int(max_ret >= cfg.max_ret_threshold) if max_ret == max_ret else 0

        dN = next_trade_day(cal, L, cfg.hold_days)
        ret_hold = np.nan
        if dN is not None and (code, dN) in idx.index:
            bN = idx.loc[(code, dN)]
            if isinstance(bN, pd.DataFrame):
                bN = bN.iloc[-1]
            ret_hold = float(bN["close"]) / entry - 1

        bm_ret = float(bm_map[d1]) if d1 in bm_map and bm_map[d1] == bm_map[d1] else np.nan
        tmp.append(
            {
                **r,
                "entry_date": d1,
                "entry_px": entry,
                "fillable": fillable,
                "ret_1d_trade": ret_1d,
                "bm_ret_1d": bm_ret,
                "y_limit_next": y_limit,
                "max_ret_H": max_ret,
                "y_maxret_hit": y_max,
                "ret_hold": ret_hold,
            }
        )

    out = pd.DataFrame(tmp)
    if out.empty:
        return out

    if cfg.excess_benchmark == "csi300":
        out["ret_excess_1d"] = out["ret_1d_trade"] - out["bm_ret_1d"]
        miss = out["ret_excess_1d"].isna()
        if miss.any():
            day_mean = out.groupby("entry_date")["ret_1d_trade"].transform("mean")
            out.loc[miss, "ret_excess_1d"] = out.loc[miss, "ret_1d_trade"] - day_mean.loc[miss]
            out["excess_benchmark_used"] = np.where(miss, "equal_weight_fallback", "csi300")
        else:
            out["excess_benchmark_used"] = "csi300"
    elif cfg.excess_benchmark == "equal_weight_sample":
        day_mean = out.groupby("entry_date")["ret_1d_trade"].transform("mean")
        out["ret_excess_1d"] = out["ret_1d_trade"] - day_mean
        out["excess_benchmark_used"] = "equal_weight_sample"
    else:
        out["ret_excess_1d"] = out["ret_1d_trade"]
        out["excess_benchmark_used"] = "zero"

    out["y_excess_1d"] = (out["ret_excess_1d"] > 0).astype(int)
    return out
