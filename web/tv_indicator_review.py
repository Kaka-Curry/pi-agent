# -*- coding: utf-8 -*-
"""单股 TV 指标复盘：查询记录 + 历史信号胜率 + 加权汇总。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tradingview_technicals import (
    Action,
    TechnicalsReport,
    apply_indicator_weights,
    compute_technicals,
)

ROOT = Path(__file__).resolve().parent.parent
QUERY_LOG_PATH = ROOT / "data" / "tv_stock_query_log.jsonl"

DEFAULT_FORWARD_DAYS = 5
MIN_SIGNALS_FOR_RATE = 5
WEIGHT_MIN = 0.35
WEIGHT_MAX = 2.0
WEIGHT_BASE = 1.0
WEIGHT_SCALE = 2.0


@dataclass
class IndicatorWinStat:
    name: str
    n_signals: int
    n_wins: int
    win_rate: float | None
    weight: float


@dataclass
class ReviewResult:
    ts_code: str
    forward_days: int
    sample_days: int
    stats: list[IndicatorWinStat]
    report_weighted: TechnicalsReport
    report_base: TechnicalsReport


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def append_stock_query(ts_code: str, *, as_of: str = "") -> None:
    code = str(ts_code).strip().upper()
    if not code:
        return
    QUERY_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    day = (as_of or _now_iso())[:10]
    if QUERY_LOG_PATH.exists():
        for line in QUERY_LOG_PATH.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("ts_code") == code and str(rec.get("trade_date", ""))[:10] == day:
                return
    rec = {"ts_code": code, "trade_date": day, "queried_at": _now_iso()}
    with QUERY_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def load_query_log(ts_code: str | None = None) -> list[dict[str, Any]]:
    if not QUERY_LOG_PATH.exists():
        return []
    out: list[dict[str, Any]] = []
    code_u = str(ts_code).strip().upper() if ts_code else None
    for line in QUERY_LOG_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if code_u and rec.get("ts_code") != code_u:
            continue
        out.append(rec)
    return out


def query_count(ts_code: str) -> int:
    return len(load_query_log(ts_code))


def win_rate_to_weight(win_rate: float | None) -> float:
    if win_rate is None or np.isnan(win_rate):
        return WEIGHT_BASE
    adj = (float(win_rate) - 0.5) * WEIGHT_SCALE
    return float(np.clip(WEIGHT_BASE + adj, WEIGHT_MIN, WEIGHT_MAX))


def _signal_win(action: Action, forward_ret: float, *, neutral_band: float = 0.01) -> bool | None:
    if action == Action.BUY:
        return forward_ret > 0
    if action == Action.SELL:
        return forward_ret < 0
    if abs(forward_ret) <= neutral_band:
        return True
    return False


def backtest_indicator_win_rates(
    ohlc: pd.DataFrame,
    ts_code: str,
    *,
    forward_days: int = DEFAULT_FORWARD_DAYS,
    max_walk_days: int = 220,
) -> dict[str, IndicatorWinStat]:
    if ohlc is None or ohlc.empty:
        return {}

    df = ohlc.sort_values("trade_date").copy()
    wins: dict[str, int] = {}
    totals: dict[str, int] = {}

    need = 35 + forward_days
    if len(df) < need:
        return {}

    start = max(35, len(df) - max_walk_days - forward_days)
    end = len(df) - forward_days

    for i in range(start, end):
        slice_df = df.iloc[: i + 1]
        rep = compute_technicals(slice_df, ts_code)
        if rep is None:
            continue
        c0 = float(df["close"].iloc[i])
        c1 = float(df["close"].iloc[i + forward_days])
        if c0 <= 0 or not np.isfinite(c0) or not np.isfinite(c1):
            continue
        fwd_ret = c1 / c0 - 1.0

        for row in rep.oscillators.rows + rep.moving_averages.rows:
            if row.action == Action.NEUTRAL:
                continue
            hit = _signal_win(row.action, fwd_ret)
            if hit is None:
                continue
            totals[row.name] = totals.get(row.name, 0) + 1
            if hit:
                wins[row.name] = wins.get(row.name, 0) + 1

    stats: dict[str, IndicatorWinStat] = {}
    for name in totals:
        n = totals[name]
        w = wins.get(name, 0)
        rate = (w / n) if n >= MIN_SIGNALS_FOR_RATE else None
        stats[name] = IndicatorWinStat(
            name=name,
            n_signals=n,
            n_wins=w,
            win_rate=rate,
            weight=win_rate_to_weight(rate),
        )
    return stats


def run_indicator_review(
    ohlc: pd.DataFrame,
    ts_code: str,
    *,
    forward_days: int = DEFAULT_FORWARD_DAYS,
) -> ReviewResult | None:
    base = compute_technicals(ohlc, ts_code)
    if base is None:
        return None

    ohlc_long = ohlc.sort_values("trade_date")
    stat_map = backtest_indicator_win_rates(
        ohlc_long, ts_code, forward_days=forward_days
    )
    weights = {k: v.weight for k, v in stat_map.items()}
    weighted = apply_indicator_weights(base, weights)

    return ReviewResult(
        ts_code=ts_code,
        forward_days=forward_days,
        sample_days=max(0, len(ohlc_long) - forward_days - 35),
        stats=sorted(stat_map.values(), key=lambda s: (-(s.win_rate or -1), s.name)),
        report_weighted=weighted,
        report_base=base,
    )


def stats_to_dataframe(stats: list[IndicatorWinStat]) -> pd.DataFrame:
    rows = []
    for s in stats:
        rate_s = "—" if s.win_rate is None else f"{s.win_rate * 100:.1f}%"
        rows.append(
            {
                "指标": s.name,
                "有效信号数": s.n_signals,
                "命中数": s.n_wins,
                "历史胜率": rate_s,
                "复盘权重": f"{s.weight:.2f}",
            }
        )
    return pd.DataFrame(rows, dtype=str)
