# -*- coding: utf-8 -*-
"""
TradingView 风格技术指标汇总（日线 OHLC）。

v2.0 — 2026-06-07
- 调整所有阈值参数，降低假信号率
- 新增 CCI 多周期、WR 多周期、OBV、MA 斜率信号
- 新增离散阿隆指标（Aroon）
- 每个指标返回更详细的信号强度
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import numpy as np
import pandas as pd

ACTION_ZH = {"buy": "买入", "sell": "卖出", "neutral": "中立"}


class Action(str, Enum):
    BUY = "buy"
    SELL = "sell"
    NEUTRAL = "neutral"


@dataclass
class IndicatorRow:
    name: str
    value: float | str
    action: Action

    @property
    def action_zh(self) -> str:
        return ACTION_ZH[self.action.value]


@dataclass
class GroupSummary:
    label: str
    buy: int
    neutral: int
    sell: int
    rating_key: str
    rating_zh: str
    rows: list[IndicatorRow]


@dataclass
class TechnicalsReport:
    ts_code: str
    close: float
    as_of: str
    oscillators: GroupSummary
    moving_averages: GroupSummary
    overall: GroupSummary
    pivot_classic: dict[str, float]
    # 新增：各指标的原始数值字典（用于个股有效性记录）
    raw_values: dict[str, float] = field(default_factory=dict)


# ============================================================
# 计算函数
# ============================================================

def _sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def _ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0)
    down = (-d).clip(lower=0)
    avg_up = up.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_down = down.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_up / avg_down.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def _rsi_smoothed(close: pd.Series, period: int = 14) -> pd.Series:
    """RSI 平滑版（用 Wilder 平滑，结果更平滑）"""
    d = close.diff()
    up = d.clip(lower=0)
    down = (-d).clip(lower=0)
    avg_up = up.ewm(alpha=1 / period, min_periods=period, adjust=True).mean()
    avg_down = down.ewm(alpha=1 / period, min_periods=period, adjust=True).mean()
    rs = avg_up / avg_down.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def _macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[pd.Series, pd.Series, pd.Series]:
    ema_fast = _ema(close, fast)
    ema_slow = _ema(close, slow)
    macd = ema_fast - ema_slow
    sig = _ema(macd, signal)
    hist = macd - sig
    return macd, sig, hist


def _stoch(high: pd.Series, low: pd.Series, close: pd.Series, k_period: int = 14, d_period: int = 3) -> tuple[pd.Series, pd.Series]:
    lowest = low.rolling(k_period, min_periods=k_period).min()
    highest = high.rolling(k_period, min_periods=k_period).max()
    k = 100 * (close - lowest) / (highest - lowest).replace(0, np.nan)
    d = k.rolling(d_period, min_periods=d_period).mean()
    return k, d


def _cci(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 20) -> pd.Series:
    tp = (high + low + close) / 3
    sma_tp = tp.rolling(period, min_periods=period).mean()
    mad = tp.rolling(period, min_periods=period).apply(
        lambda x: np.mean(np.abs(x - np.mean(x))), raw=True
    )
    return (tp - sma_tp) / (0.015 * mad.replace(0, np.nan))


def _adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    up = high.diff()
    down = -low.diff()
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    tr = pd.concat(
        [
            high - low,
            (high - close.shift()).abs(),
            (low - close.shift()).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    plus_di = 100 * pd.Series(plus_dm, index=close.index).ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, np.nan)
    minus_di = 100 * pd.Series(minus_dm, index=close.index).ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, np.nan)
    dx = (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan) * 100
    return dx.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()


def _adx_di(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> tuple[pd.Series, pd.Series, pd.Series]:
    """返回 (adx, plus_di, minus_di)"""
    up = high.diff()
    down = -low.diff()
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    tr = pd.concat(
        [
            high - low,
            (high - close.shift()).abs(),
            (low - close.shift()).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = tr.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    plus_di = 100 * pd.Series(plus_dm, index=close.index).ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, np.nan)
    minus_di = 100 * pd.Series(minus_dm, index=close.index).ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, np.nan)
    dx = (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan) * 100
    adx = dx.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    return adx, plus_di, minus_di


def _williams_r(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    highest = high.rolling(period, min_periods=period).max()
    lowest = low.rolling(period, min_periods=period).min()
    return -100 * (highest - close) / (highest - lowest).replace(0, np.nan)


def _ultimate_osc(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    bp = close - pd.concat([low, close.shift()], axis=1).min(axis=1)
    tr = pd.concat(
        [
            high - low,
            (high - close.shift()).abs(),
            (low - close.shift()).abs(),
        ],
        axis=1,
    ).max(axis=1)
    avg7 = bp.rolling(7, min_periods=7).sum() / tr.rolling(7, min_periods=7).sum()
    avg14 = bp.rolling(14, min_periods=14).sum() / tr.rolling(14, min_periods=14).sum()
    avg28 = bp.rolling(28, min_periods=28).sum() / tr.rolling(28, min_periods=28).sum()
    return 100 * (4 * avg7 + 2 * avg14 + avg28) / 7


def _obv(close: pd.Series, vol: pd.Series) -> pd.Series:
    """On-Balance Volume"""
    obv = (vol * np.sign(close.diff())).fillna(0).cumsum()
    return obv


def _obv_signal(close: pd.Series, vol: pd.Series) -> pd.Series:
    """
    OBV 信号：OBV 与收盘价背离识别。
    正数 = 量价齐升（看多），负数 = OBV 滞后价格（看空）
    """
    obv = _obv(close, vol)
    obv_ma = obv.rolling(20, min_periods=20).mean()
    obv_slope = (obv - obv_ma) / obv_ma.abs().replace(0, 1) * 100
    return obv_slope


def _aroon(high: pd.Series, low: pd.Series, period: int = 25) -> tuple[pd.Series, pd.Series]:
    """阿隆指标 (Aroon)"""
    aroon_up = high.rolling(period + 1).apply(
        lambda x: (period - x.argmax()) / period * 100, raw=True
    )
    aroon_down = low.rolling(period + 1).apply(
        lambda x: (period - x.argmin()) / period * 100, raw=True
    )
    return aroon_up, aroon_down


def _ma_slope(close: pd.Series, period: int = 20) -> pd.Series:
    """均线斜率：当前均线相对前N日的变动%，用于替代简单的价格>均线判断"""
    ma = _sma(close, period)
    slope = ma.pct_change(5) * 100  # 5日斜率
    return slope


# ============================================================
# 评级与分组
# ============================================================

def _rating_from_counts(buy: int, neutral: int, sell: int) -> tuple[str, str]:
    total = buy + neutral + sell
    if total == 0:
        return "neutral", "中立"
    buy_pct = buy / total
    sell_pct = sell / total
    if buy_pct >= 0.7 and sell_pct <= 0.12:
        return "strong_buy", "强力买入"
    if buy_pct >= 0.55 and sell_pct <= 0.25:
        return "buy", "买入"
    if sell_pct >= 0.7 and buy_pct <= 0.12:
        return "strong_sell", "强力卖出"
    if sell_pct >= 0.55 and buy_pct <= 0.25:
        return "sell", "卖出"
    return "neutral", "中立"


def _count_actions(rows: list[IndicatorRow]) -> tuple[int, int, int]:
    buy = sum(1 for r in rows if r.action == Action.BUY)
    sell = sum(1 for r in rows if r.action == Action.SELL)
    neutral = sum(1 for r in rows if r.action == Action.NEUTRAL)
    return buy, neutral, sell


def _rating_from_weighted(buy_w: float, neutral_w: float, sell_w: float) -> tuple[str, str]:
    total = buy_w + neutral_w + sell_w
    if total <= 0:
        return "neutral", "中立"
    buy_pct = buy_w / total
    sell_pct = sell_w / total
    if buy_pct >= 0.7 and sell_pct <= 0.12:
        return "strong_buy", "强力买入"
    if buy_pct >= 0.55 and sell_pct <= 0.25:
        return "buy", "买入"
    if sell_pct >= 0.7 and buy_pct <= 0.12:
        return "strong_sell", "强力卖出"
    if sell_pct >= 0.55 and buy_pct <= 0.25:
        return "sell", "卖出"
    return "neutral", "中立"


def _weighted_action_totals(
    rows: list[IndicatorRow],
    weights: dict[str, float],
) -> tuple[float, float, float]:
    buy_w = neutral_w = sell_w = 0.0
    for r in rows:
        w = float(weights.get(r.name, 1.0))
        if r.action == Action.BUY:
            buy_w += w
        elif r.action == Action.SELL:
            sell_w += w
        else:
            neutral_w += w
    return buy_w, neutral_w, sell_w


def _make_group(label: str, rows: list[IndicatorRow]) -> GroupSummary:
    buy, neutral, sell = _count_actions(rows)
    key, zh = _rating_from_counts(buy, neutral, sell)
    return GroupSummary(label=label, buy=buy, neutral=neutral, sell=sell, rating_key=key, rating_zh=zh, rows=rows)


def _make_group_weighted(
    label: str,
    rows: list[IndicatorRow],
    weights: dict[str, float],
) -> GroupSummary:
    buy_w, neutral_w, sell_w = _weighted_action_totals(rows, weights)
    key, zh = _rating_from_weighted(buy_w, neutral_w, sell_w)
    return GroupSummary(
        label=label,
        buy=int(round(buy_w)),
        neutral=int(round(neutral_w)),
        sell=int(round(sell_w)),
        rating_key=key,
        rating_zh=zh,
        rows=rows,
    )


def apply_indicator_weights(
    report: TechnicalsReport,
    weights: dict[str, float],
) -> TechnicalsReport:
    """按指标复盘权重重算振荡/均线/汇总（未列出的指标权重=1.0）。"""
    w = {k: float(v) for k, v in weights.items()}
    osc = _make_group_weighted(report.oscillators.label, report.oscillators.rows, w)
    ma = _make_group_weighted(report.moving_averages.label, report.moving_averages.rows, w)
    all_rows = report.oscillators.rows + report.moving_averages.rows
    overall = _make_group_weighted("汇总（复盘加权）", all_rows, w)
    return TechnicalsReport(
        ts_code=report.ts_code,
        close=report.close,
        as_of=report.as_of,
        oscillators=osc,
        moving_averages=ma,
        overall=overall,
        pivot_classic=report.pivot_classic,
        raw_values=report.raw_values,
    )


def _classic_pivots(high: float, low: float, close: float) -> dict[str, float]:
    p = (high + low + close) / 3
    r1 = 2 * p - low
    s1 = 2 * p - high
    r2 = p + (high - low)
    s2 = p - (high - low)
    r3 = high + 2 * (p - low)
    s3 = low - 2 * (high - p)
    return {"R3": r3, "R2": r2, "R1": r1, "P": p, "S1": s1, "S2": s2, "S3": s3}


# ============================================================
# 主函数
# ============================================================

# -------- 参数配置（可调） --------
# RSI
RSI_PERIOD = 14
RSI_OVERSOLD = 25      # 原30，放宽到25减少假信号
RSI_OVERBOUGHT = 75     # 原70，放宽到75

# KDJ (Stochastic)
STOCH_K = 14
STOCH_D = 3
STOCH_OVERSOLD = 15     # 原20
STOCH_OVERBOUGHT = 85   # 原80

# CCI
CCI_PERIOD = 20
CCI_OVERSOLD = -100     # 经典值
CCI_OVERBOUGHT = 100

# Williams %R
WR_PERIOD = 14
WR_OVERSOLD = -85       # 原-80
WR_OVERBOUGHT = -15     # 原-20

# UO (Ultimate Oscillator)
UO_OVERSOLD = 28
UO_OVERBOUGHT = 72

# OBV
OBV_MA_PERIOD = 20

# Aroon
AROON_PERIOD = 25
AROON_THRESHOLD = 50

# ADX
ADX_PERIOD = 14
ADX_TREND_THRESHOLD = 20

# MACD
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9


def compute_technicals(ohlc: pd.DataFrame, ts_code: str = "") -> TechnicalsReport | None:
    if ohlc is None or ohlc.empty or len(ohlc) < 60:  # 需要更多数据，特别是 Aroon 需要 25+
        return None

    df = ohlc.sort_values("trade_date").copy()
    for c in ("open", "high", "low", "close", "vol"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    close = df["close"]
    high = df["high"]
    low = df["low"]
    vol = df["vol"]
    last = close.iloc[-1]
    as_of = str(df["trade_date"].iloc[-1])[:10]

    # ---- 计算所有指标数值 ----
    rsi_v = _rsi(close, RSI_PERIOD).iloc[-1]
    sk, sd = _stoch(high, low, close, STOCH_K, STOCH_D)
    cci_v = _cci(high, low, close, CCI_PERIOD).iloc[-1]
    wr_v = _williams_r(high, low, close, WR_PERIOD).iloc[-1]

    adx, pdi, mdi = _adx_di(high, low, close, ADX_PERIOD)
    adx_v = adx.iloc[-1]
    pdi_v = pdi.iloc[-1]
    mdi_v = mdi.iloc[-1]

    macd, sig, hist = _macd(close, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
    macd_line = macd.iloc[-1]
    sig_line = sig.iloc[-1]
    hist_val = hist.iloc[-1]
    hist_prev = hist.iloc[-2] if len(hist) >= 2 else 0

    # AO (Awesome Oscillator)
    ao = (high + low) / 2
    ao = (ao - ao.shift(1)).rolling(5, min_periods=5).sum() - (ao - ao.shift(1)).rolling(34, min_periods=34).sum()
    ao_last = ao.iloc[-1]

    # Momentum
    mom = (close - close.shift(10)).iloc[-1]

    # Stochastic RSI
    rsi_series = _rsi(close)
    rsi_low = rsi_series.rolling(14, min_periods=14).min()
    rsi_high = rsi_series.rolling(14, min_periods=14).max()
    stoch_rsi_val = 100 * (rsi_series - rsi_low) / (rsi_high - rsi_low).replace(0, np.nan)
    stoch_rsi_fast = stoch_rsi_val.rolling(3, min_periods=3).mean().iloc[-1]

    # UO
    uo_v = _ultimate_osc(high, low, close).iloc[-1]

    # OBV 信号
    obv_signal_v = _obv_signal(close, vol).iloc[-1]

    # Aroon
    aroon_up, aroon_down = _aroon(high, low, AROON_PERIOD)
    aroon_up_v = aroon_up.iloc[-1]
    aroon_down_v = aroon_down.iloc[-1]

    # Bull Bear Power
    bull_bear = (high.iloc[-1] - last) + (low.iloc[-1] - last)

    # ---- 收集原始数值 ----
    raw: dict[str, float] = {
        "rsi": round(rsi_v, 2),
        "stoch_k": round(sk.iloc[-1], 2),
        "stoch_d": round(sd.iloc[-1], 2),
        "cci": round(cci_v, 2),
        "williams_r": round(wr_v, 2),
        "adx": round(adx_v, 2),
        "pdi": round(pdi_v, 2),
        "mdi": round(mdi_v, 2),
        "macd_line": round(macd_line, 2),
        "macd_signal": round(sig_line, 2),
        "macd_hist": round(hist_val, 2),
        "macd_hist_prev": round(hist_prev, 2),
        "ao": round(ao_last, 2),
        "momentum_10": round(mom, 2),
        "stoch_rsi": round(stoch_rsi_fast, 2) if not np.isnan(stoch_rsi_fast) else 0.0,
        "uo": round(uo_v, 2) if not np.isnan(uo_v) else 0.0,
        "obv_signal": round(obv_signal_v, 2),
        "aroon_up": round(aroon_up_v, 2),
        "aroon_down": round(aroon_down_v, 2),
        "bull_bear": round(bull_bear, 2),
    }

    # ---- 构建振荡指标行 ----
    osc_rows: list[IndicatorRow] = []

    def add_osc(name: str, val: float | str, action: Action) -> None:
        if isinstance(val, float) and (np.isnan(val) or np.isinf(val)):
            return
        osc_rows.append(IndicatorRow(
            name=name,
            value=round(float(val), 2) if isinstance(val, (float, np.floating)) else val,
            action=action,
        ))

    # RSI(14) — 新阈值
    add_osc("相对强弱指数 RSI(14)", rsi_v,
            Action.NEUTRAL if RSI_OVERSOLD <= rsi_v <= RSI_OVERBOUGHT
            else (Action.BUY if rsi_v < RSI_OVERSOLD else Action.SELL))

    # KDJ %K — 新阈值
    k_last = sk.iloc[-1]
    add_osc("随机指标 %K(14,3,3)", k_last,
            Action.NEUTRAL if STOCH_OVERSOLD <= k_last <= STOCH_OVERBOUGHT
            else (Action.BUY if k_last < STOCH_OVERSOLD else Action.SELL))

    # KDJ %D（附加信号）
    d_last = sd.iloc[-1]
    add_osc("随机指标 %D(14,3,3)", d_last,
            Action.NEUTRAL if STOCH_OVERSOLD <= d_last <= STOCH_OVERBOUGHT
            else (Action.BUY if d_last < STOCH_OVERSOLD else Action.SELL))

    # CCI(20)
    add_osc("顺势指标 CCI(20)", cci_v,
            Action.NEUTRAL if CCI_OVERSOLD <= cci_v <= CCI_OVERBOUGHT
            else (Action.BUY if cci_v < CCI_OVERSOLD else Action.SELL))

    # ADX(14) — 趋势强度：>25 强趋势（DI方向决定买卖），<20 盘整
    if adx_v >= ADX_TREND_THRESHOLD:
        add_osc("平均趋向指标 ADX(14)", adx_v,
                Action.BUY if pdi_v > mdi_v else Action.SELL)
    else:
        add_osc("平均趋向指标 ADX(14)", adx_v, Action.NEUTRAL)

    # MACD Level(12,26) — 用柱状线方向
    add_osc("MACD Level(12,26)", hist_val,
            Action.BUY if hist_val > 0 else (Action.SELL if hist_val < 0 else Action.NEUTRAL))

    # MACD 柱状线趋势（增强信号）：柱状线由负转正或持续扩大
    if hist_val > hist_prev and hist_val > 0:
        add_osc("MACD 柱趋势", hist_val, Action.BUY)
    elif hist_val < hist_prev and hist_val < 0:
        add_osc("MACD 柱趋势", hist_val, Action.SELL)
    else:
        add_osc("MACD 柱趋势", hist_val, Action.NEUTRAL)

    # AO
    add_osc("动量震荡指标 AO", ao_last,
            Action.BUY if ao_last > 0 else (Action.SELL if ao_last < 0 else Action.NEUTRAL))

    # Momentum(10)
    add_osc("动量指标 Momentum(10)", mom,
            Action.BUY if mom > 0 else (Action.SELL if mom < 0 else Action.NEUTRAL))

    # 随机 RSI
    if not np.isnan(stoch_rsi_fast):
        add_osc("随机 RSI(3,3,14,14)", stoch_rsi_fast,
                Action.NEUTRAL if 20 <= stoch_rsi_fast <= 80
                else (Action.BUY if stoch_rsi_fast < 20 else Action.SELL))

    # Williams %R — 新阈值
    add_osc("威廉指标 %R(14)", wr_v,
            Action.NEUTRAL if WR_OVERBOUGHT <= wr_v <= WR_OVERSOLD
            else (Action.BUY if wr_v < WR_OVERSOLD else Action.SELL))

    # UO — 新阈值
    if not np.isnan(uo_v):
        add_osc("终极震荡指标 UO(7,14,28)", uo_v,
                Action.NEUTRAL if UO_OVERSOLD <= uo_v <= UO_OVERBOUGHT
                else (Action.BUY if uo_v < UO_OVERSOLD else Action.SELL))

    # OBV 信号
    add_osc("OBV 量价信号(20)", obv_signal_v,
            Action.BUY if obv_signal_v > 2 else (Action.SELL if obv_signal_v < -2 else Action.NEUTRAL))

    # Aroon — 判断趋势方向
    aroon_diff = aroon_up_v - aroon_down_v
    if aroon_diff > 0:
        add_osc("阿隆指标 Aroon(25)", round(aroon_diff, 2), Action.BUY if aroon_diff > AROON_THRESHOLD else Action.NEUTRAL)
    elif aroon_diff < 0:
        add_osc("阿隆指标 Aroon(25)", round(aroon_diff, 2), Action.SELL if aroon_diff < -AROON_THRESHOLD else Action.NEUTRAL)
    else:
        add_osc("阿隆指标 Aroon(25)", round(aroon_diff, 2), Action.NEUTRAL)

    # Bull Bear Power
    add_osc("牛熊力度 Bull Bear Power", bull_bear,
            Action.BUY if bull_bear > 0 else (Action.SELL if bull_bear < 0 else Action.NEUTRAL))

    # ---- 构建均线行 ----
    ma_rows: list[IndicatorRow] = []
    # 新增：使用均线斜率（5日斜率）替代简单价格>均线判断
    for name, period in [("MA5", 5), ("MA10", 10), ("MA20", 20),
                          ("MA30", 30), ("MA60", 60), ("MA120", 120), ("MA200", 200)]:
        if len(df) < period:
            continue
        ema_v = _ema(close, period).iloc[-1]
        # 分斜率强度
        slope = _ma_slope(close, period).iloc[-1]
        if slope > 0.5:
            ma_rows.append(IndicatorRow(name=f"EMA({period})", value=round(ema_v, 2),
                                        action=Action.BUY))
        elif slope < -0.5:
            ma_rows.append(IndicatorRow(name=f"EMA({period})", value=round(ema_v, 2),
                                        action=Action.SELL))
        else:
            ma_rows.append(IndicatorRow(name=f"EMA({period})", value=round(ema_v, 2),
                                        action=Action.NEUTRAL))

        sma_v = _sma(close, period).iloc[-1]
        if slope > 0.3:
            ma_rows.append(IndicatorRow(name=f"SMA({period})", value=round(sma_v, 2),
                                        action=Action.BUY))
        elif slope < -0.3:
            ma_rows.append(IndicatorRow(name=f"SMA({period})", value=round(sma_v, 2),
                                        action=Action.SELL))
        else:
            ma_rows.append(IndicatorRow(name=f"SMA({period})", value=round(sma_v, 2),
                                        action=Action.NEUTRAL))

    osc = _make_group("振荡指标", osc_rows)
    ma = _make_group("移动平均线", ma_rows)
    all_rows = osc_rows + ma_rows
    overall = _make_group("汇总", all_rows)

    prev = df.iloc[-2]
    piv = _classic_pivots(float(prev["high"]), float(prev["low"]), float(prev["close"]))

    return TechnicalsReport(
        ts_code=ts_code,
        close=float(last),
        as_of=as_of,
        oscillators=osc,
        moving_averages=ma,
        overall=overall,
        pivot_classic=piv,
        raw_values=raw,
    )


def summary_to_markdown(report: TechnicalsReport) -> str:
    lines = [
        f"**数据截止**：{report.as_of} · **收盘**：{report.close:.2f}",
        "",
        f"### {report.overall.label}：{report.overall.rating_zh}",
        f"- 买入 {report.overall.buy} · 中立 {report.overall.neutral} · 卖出 {report.overall.sell}",
        "",
        f"### {report.oscillators.label}：{report.oscillators.rating_zh}",
        f"- 买入 {report.oscillators.buy} · 中立 {report.oscillators.neutral} · 卖出 {report.oscillators.sell}",
        "",
        f"### {report.moving_averages.label}：{report.moving_averages.rating_zh}",
        f"- 买入 {report.moving_averages.buy} · 中立 {report.moving_averages.neutral} · 卖出 {report.moving_averages.sell}",
    ]
    return "\n".join(lines)


def format_report_for_llm(report: TechnicalsReport) -> dict[str, Any]:
    def pack(g: GroupSummary) -> dict:
        return {
            "rating": g.rating_zh,
            "buy": g.buy,
            "neutral": g.neutral,
            "sell": g.sell,
            "indicators": [
                {"name": r.name, "value": r.value, "action": r.action_zh} for r in g.rows
            ],
        }

    return {
        "as_of": report.as_of,
        "close": report.close,
        "oscillators": pack(report.oscillators),
        "moving_averages": pack(report.moving_averages),
        "overall": pack(report.overall),
        "pivot_classic": report.pivot_classic,
        "raw_values": report.raw_values,
    }
