"""事件驱动回测：昨涨停打分 → 次日开盘买 → 持有/止损止盈。"""
from __future__ import annotations

from typing import Dict, List

import numpy as np
import pandas as pd

from .config import ResearchConfig
from .data_loader import build_calendar, next_trade_day


def _path_pnl(
    ohlcv_idx: pd.DataFrame,
    code: str,
    L: pd.Timestamp,
    cal: list,
    entry_px: float,
    cfg: ResearchConfig,
) -> dict:
    last_px = entry_px
    exit_day = None
    reason = "time"
    for h in range(1, cfg.hold_days + 1):
        dh = next_trade_day(cal, L, h)
        if dh is None or (code, dh) not in ohlcv_idx.index:
            break
        bar = ohlcv_idx.loc[(code, dh)]
        if isinstance(bar, pd.DataFrame):
            bar = bar.iloc[-1]
        hi, lo, cl = float(bar["high"]), float(bar["low"]), float(bar["close"])
        ret_lo = lo / entry_px - 1
        ret_hi = hi / entry_px - 1
        if ret_lo <= cfg.stop_loss:
            last_px = entry_px * (1 + cfg.stop_loss)
            exit_day = dh
            reason = "stop_loss"
            break
        if ret_hi >= cfg.take_profit:
            last_px = entry_px * (1 + cfg.take_profit)
            exit_day = dh
            reason = "take_profit"
            break
        last_px = cl
        exit_day = dh
    pnl = last_px / entry_px - 1 if entry_px > 0 else np.nan
    return {"pnl": pnl, "exit_date": exit_day, "exit_reason": reason}


def run_backtest(panel: pd.DataFrame, ohlcv: pd.DataFrame, cfg: ResearchConfig) -> Dict:
    cal = build_calendar(ohlcv)
    px = ohlcv.copy()
    px["trade_date"] = pd.to_datetime(px["trade_date"])
    oidx = px.set_index(["ts_code", "trade_date"])

    df = panel.copy()
    df = df[df["fillable"] == 1]
    if "pass_filter" in df.columns:
        df = df[df["pass_filter"] == 1]
    if df.empty:
        return {"trades": pd.DataFrame(), "metrics": {}, "daily": pd.DataFrame()}

    trades: List[dict] = []
    for entry_date, g in df.groupby("entry_date"):
        g = g.sort_values("score_total", ascending=False).head(cfg.max_positions)
        if cfg.weight_mode == "score":
            w = g["score_total"].clip(lower=1)
            w = w / w.sum()
        else:
            w = pd.Series(1.0 / len(g), index=g.index)

        for idx, r in g.iterrows():
            code = str(r["ts_code"])
            L = pd.Timestamp(r["event_date"])
            entry_px = float(r["entry_px"])
            path = _path_pnl(oidx, code, L, cal, entry_px, cfg)
            trades.append(
                {
                    "event_date": L,
                    "entry_date": entry_date,
                    "ts_code": code,
                    "name": r.get("name"),
                    "industry": r.get("industry"),
                    "is_tech": r.get("is_tech"),
                    "score_total": r.get("score_total"),
                    "weight": float(w.loc[idx]),
                    "pnl": path["pnl"],
                    "exit_date": path["exit_date"],
                    "exit_reason": path["exit_reason"],
                }
            )

    tdf = pd.DataFrame(trades)
    if tdf.empty:
        return {"trades": tdf, "metrics": {}, "daily": pd.DataFrame()}

    tdf["w_pnl"] = tdf["pnl"] * tdf["weight"]
    daily = tdf.groupby("entry_date").agg(port_ret=("w_pnl", "sum"), n=("ts_code", "count")).sort_index()
    rets = daily["port_ret"]

    win = tdf[tdf["pnl"] > 0]["pnl"]
    loss = tdf[tdf["pnl"] <= 0]["pnl"]
    metrics = {
        "n_trades": int(len(tdf)),
        "winrate": float((tdf["pnl"] > 0).mean()),
        "avg_pnl": float(tdf["pnl"].mean()),
        "median_pnl": float(tdf["pnl"].median()),
        "payoff": float(win.mean() / abs(loss.mean())) if len(win) and len(loss) and loss.mean() != 0 else np.nan,
        "tech_winrate": float(tdf.loc[tdf["is_tech"] == 1, "pnl"].gt(0).mean())
        if (tdf["is_tech"] == 1).any()
        else np.nan,
        "ann_ret": float(rets.mean() * 252) if len(rets) else np.nan,
        "ann_vol": float(rets.std(ddof=1) * np.sqrt(252)) if len(rets) > 1 else np.nan,
        "sharpe": np.nan,
        "max_dd": np.nan,
    }
    if metrics["ann_vol"] and metrics["ann_vol"] == metrics["ann_vol"] and metrics["ann_vol"] > 0:
        metrics["sharpe"] = metrics["ann_ret"] / metrics["ann_vol"]
    wealth = (1 + rets.fillna(0)).cumprod()
    if len(wealth):
        metrics["max_dd"] = float((wealth / wealth.cummax() - 1).min())

    monthly = rets.copy()
    monthly.index = pd.to_datetime(monthly.index)
    month = monthly.groupby(monthly.index.to_period("M")).apply(lambda x: (1 + x).prod() - 1)
    metrics["monthly"] = {str(k): float(v) for k, v in month.items()}

    return {"trades": tdf, "metrics": metrics, "daily": daily.reset_index()}
