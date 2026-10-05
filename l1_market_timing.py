# -*- coding: utf-8 -*-
"""
L1 大盘择时层 (Market Timing Layer)

三层架构的最上层：在个股打分(L3)之前，先判断大盘状态，输出仓位建议。

5个指标合成0-100连续评分：
  1. 趋势 (30%) — 上证MA5/MA10/MA20/MA60排列 + 创业板趋势
  2. 量能 (25%) — 两市成交额 / 60日均额
  3. 宽度 (25%) — 上涨家数占比（全市场或池代理）
  4. 杠杆 (10%) — 融资净买入5日累计
  5. 两融 (10%) — 融资余额5日环比变化

状态映射：
  BULL (>=70) → position_factor = 1.0  (满仓)
  NEUTRAL (50-70) → position_factor = 0.7  (七仓)
  BEAR (30-50) → position_factor = 0.5  (半仓)
  CRASH (<30) → position_factor = 0.3  (三仓)

DEFCON覆盖：
  DEFCON1 → 强制CRASH (0.3)
  DEFCON2 → 强制BEAR (0.5)
  DEFCON3 → 上限NEUTRAL (0.7)

用法：
  from l1_market_timing import assess_market_timing
  snapshot = assess_market_timing()  # 默认最新日期
  print(snapshot.state, snapshot.position_factor)
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import logging

ROOT = Path(__file__).resolve().parent

# 数据文件路径
SSE_PATH = ROOT / "data" / "index_000001_daily_full.csv"       # 上证指数
CSI300_PATH = ROOT / "data" / "index_000300_daily_full.csv"     # 沪深300
STAR50_PATH = ROOT / "data" / "index_000688_daily_full.csv"     # 科创50
GEM_PATH = ROOT / "data" / "index_399006_daily_full.csv"        # 创业板指 (可能不存在)
MKT_AMT_PATH = ROOT / "data" / "market_amount_daily.csv"        # 两市成交额
HSGT_PATH = ROOT / "data" / "moneyflow_hsgt_daily.csv"           # 北向资金 (已废弃, 数据缺口无法解决)
MARGIN_PATH = ROOT / "data" / "margin_daily.csv"                   # 两融数据 (替代北向)
LIMIT_PATH = ROOT / "data" / "market_limit_daily.csv"            # 涨跌停家数
POOL_PRICE_PATH = ROOT / "data" / "input_data.csv"               # 全池价格（用于宽度）

OUTPUT_JSON = ROOT / "output" / "l1_market_timing.json"
OUTPUT_HTML = ROOT / "output" / "l1_market_timing_{date}.html"
HISTORY_CSV = ROOT / "output" / "l1_market_timing_history.csv"


# ── 阈值配置 ──────────────────────────────────────────────────

# 趋势指标权重和阈值
TREND_WEIGHT = 0.30
TREND_MA_PERIODS = [5, 10, 20, 60]
TREND_BULL_ALIGNMENT = [1, 1, 1, 1]  # MA5>MA10>MA20>MA60 = 多头排列
TREND_CLOSE_VS_MA20_BULL = 0.02      # close > MA20 * 1.02 → 看多
TREND_CLOSE_VS_MA20_BEAR = -0.02     # close < MA20 * 0.98 → 看空

# 量能指标
VOLUME_WEIGHT = 0.25
VOLUME_MA_PERIOD = 60
VOLUME_HOT_RATIO = 1.20               # >120% = 放量
VOLUME_NORMAL_HIGH = 1.10             # 90-110% = 正常
VOLUME_NORMAL_LOW = 0.90
VOLUME_WEAK = 0.70                    # 70-90% = 缩量
VOLUME_DRY = 0.70                     # <70% = 地量

# 宽度指标
BREADTH_WEIGHT = 0.25
BREADTH_VERY_BULL = 0.70              # >70%上涨 = 强势
BREADTH_BULL = 0.55                   # 55-70% = 偏多
BREADTH_NEUTRAL = 0.45                # 45-55% = 中性
BREADTH_BEAR = 0.30                   # 30-45% = 偏空
BREADTH_VERY_BEAR = 0.30              # <30% = 极弱

# 杠杆指标（融资净买入5日累计）
LEVERAGE_WEIGHT = 0.10

# 两融趋势指标（融资余额5日环比变化）
FOREIGN_WEIGHT = 0.10
FOREIGN_LOOKBACK_DAYS = 5
FOREIGN_INFLOW_STRONG = 1.0           # 5日融资余额环比>1% = 强加杠杆
FOREIGN_INFLOW_MILD = 0.1             # 0.1-1% = 温和加杠杆
FOREIGN_OUTFLOW_MILD = -1.0            # -1~0.1% = 温和去杠杆
FOREIGN_OUTFLOW_STRONG = -3.0          # <-3% = 强去杠杆

# 状态映射
STATE_BULL_THRESHOLD = 70.0
STATE_NEUTRAL_THRESHOLD = 50.0
STATE_BEAR_THRESHOLD = 30.0

POSITION_BULL = 1.0
POSITION_NEUTRAL = 0.7
POSITION_BEAR = 0.5
POSITION_CRASH = 0.3

# DEFCON 读取失败时的哨兵值。**不能**用 "OK" 兜底：那会让 DEFCON_OVERRIDE
# 查不到压制，等于风控闸门静默解除（2026-09-03 修正，详见 _get_defcon_level）。
DEFCON_UNKNOWN = "UNKNOWN"

# DEFCON覆盖
DEFCON_OVERRIDE = {
    "DEFCON1": ("CRASH", POSITION_CRASH),
    "DEFCON2": ("BEAR", POSITION_BEAR),
    "DEFCON3": ("NEUTRAL_CAP", POSITION_NEUTRAL),  # 上限到NEUTRAL
    "OK": (None, None),
}


@dataclass
class MarketTimingSnapshot:
    """L1大盘择时快照"""
    trade_date: str = ""
    composite_score: float = 0.0
    state: str = "NEUTRAL"               # BULL / NEUTRAL / BEAR / CRASH
    position_factor: float = 0.7        # 仓位乘数 0.3-1.0
    defcon_level: str = "OK"
    defcon_override: bool = False

    # 各指标分数 (0-100)
    trend_score: float = 0.0
    volume_score: float = 0.0
    breadth_score: float = 0.0
    leverage_score: float = 0.0
    foreign_score: float = 0.0

    # 指标详情
    trend_detail: str = ""              # "多头排列" / "MA5<MA20" / "跌破MA60"
    volume_ratio: float = 0.0            # 今日额/60日均额
    up_ratio: float = 0.0               # 上涨家数占比
    north_5d_yi: float = 0.0             # 融资余额5日环比(%)
    leverage_detail: str = ""

    # 指数数据
    sse_close: float = 0.0
    sse_ma5: float = 0.0
    sse_ma10: float = 0.0
    sse_ma20: float = 0.0
    sse_ma60: float = 0.0
    sse_pct_chg: float = 0.0

    # 警告和建议
    warnings: list[str] = field(default_factory=list)
    position_advice: str = ""
    action_hint: str = ""

    # 底部反转信号
    bottom_reversal_alert: bool = False         # 是否触发底部反转预警
    bottom_reversal_bonus: float = 0.0          # 底部反转bonus分(0-15)
    bottom_reversal_signals: list[str] = field(default_factory=list)  # 触发的信号列表

    # 崩盘前黄灯（audit-only，不改仓位乘数 / 不写回 score_v3）
    pre_crash_watch: bool = False
    pre_crash_reason: str = ""
    l1_drop: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── 数据加载 ──────────────────────────────────────────────────

def _parse_trade_date(s: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(s):
        return s
    if pd.api.types.is_integer_dtype(s) or pd.api.types.is_float_dtype(s):
        return pd.to_datetime(s.astype("Int64").astype(str), format="%Y%m%d", errors="coerce")
    sample = str(s.dropna().iloc[0]) if s.notna().any() else ""
    if len(sample) == 8 and sample.isdigit():
        return pd.to_datetime(s.astype(str), format="%Y%m%d", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


def _enrich_index(df: pd.DataFrame) -> pd.DataFrame:
    df = df.dropna(subset=["close"]).copy()
    df["trade_date"] = _parse_trade_date(df["trade_date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df["amount"] = pd.to_numeric(df.get("amount", 0), errors="coerce").fillna(0)
    if "pct_chg" in df.columns:
        raw = pd.to_numeric(df["pct_chg"], errors="coerce")
        df["pct_chg"] = np.where(raw.abs() > 1.5, raw / 100.0, raw)
    else:
        df["pct_chg"] = df["close"].pct_change()
    df = df.sort_values("trade_date").reset_index(drop=True)
    for p in TREND_MA_PERIODS:
        df[f"ma{p}"] = df["close"].rolling(p).mean()
    df["vol_ma60"] = df["amount"].rolling(60).mean()

    # RSI(6) 计算
    delta = df["close"].diff()
    gain = delta.where(delta > 0, 0).rolling(6).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(6).mean()
    rs = gain / loss.replace(0, np.nan)
    df["rsi6"] = (100 - 100 / (1 + rs)).fillna(50)

    # MA5 斜率 (用于底部反转检测)
    df["ma5_prev"] = df["ma5"].shift(1)

    return df


def _load_index(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    # 兼容沪深300文件格式不一致（有些行ts_code为空）
    if "close" not in df.columns:
        return pd.DataFrame()
    return _enrich_index(df)


def _load_market_amount() -> pd.DataFrame:
    if not MKT_AMT_PATH.exists():
        return pd.DataFrame()
    df = pd.read_csv(MKT_AMT_PATH)
    df["trade_date"] = _parse_trade_date(df["trade_date"])
    df["amount_yi"] = pd.to_numeric(df["amount_yi"], errors="coerce")
    df = df.dropna(subset=["amount_yi"]).sort_values("trade_date").reset_index(drop=True)
    df["amt_ma60"] = df["amount_yi"].rolling(60).mean()
    return df


def _load_hsgt() -> pd.DataFrame:
    if not HSGT_PATH.exists():
        return pd.DataFrame()
    df = pd.read_csv(HSGT_PATH)
    df["trade_date"] = _parse_trade_date(df["trade_date"])
    df["north_money"] = pd.to_numeric(df.get("north_money"), errors="coerce")
    return df.dropna(subset=["north_money"]).sort_values("trade_date").reset_index(drop=True)


def _load_margin() -> pd.DataFrame:
    """加载两融数据（替代北向资金）。"""
    if not MARGIN_PATH.exists():
        return pd.DataFrame()
    df = pd.read_csv(MARGIN_PATH)
    df["trade_date"] = _parse_trade_date(df["trade_date"])
    for col in ["rz_yi", "rz_net_yi", "rq_yi", "rzrq_yi"]:
        df[col] = pd.to_numeric(df.get(col), errors="coerce")
    # 过滤异常数据（如8/7只有上交所数据导致余额骤降>30%）
    df = df.sort_values("trade_date").reset_index(drop=True)
    if len(df) >= 2:
        prev = df["rz_yi"].shift(1)
        valid = (df["rz_yi"] / prev.replace(0, np.nan) > 0.7)
        df = df[valid].reset_index(drop=True)
    return df


def _load_limit_daily() -> pd.DataFrame:
    if not LIMIT_PATH.exists():
        return pd.DataFrame()
    df = pd.read_csv(LIMIT_PATH)
    df["trade_date"] = _parse_trade_date(df["trade_date"])
    for c in ("n_up", "n_down", "n_broken", "n_total"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype(int)
    return df.dropna(subset=["trade_date"]).sort_values("trade_date").reset_index(drop=True)


def _load_pool_breadth(as_of: pd.Timestamp) -> tuple[float | None, int]:
    """从全池价格数据计算当日上涨家数占比。"""
    if not POOL_PRICE_PATH.exists():
        return None, 0
    try:
        df = pd.read_csv(POOL_PRICE_PATH, usecols=["ts_code", "trade_date", "close"],
                         parse_dates=["trade_date"])
        day = df[df["trade_date"] == as_of]
        if day.empty:
            return None, 0
        # 计算涨跌：需要前一日收盘
        prev_dates = sorted(df["trade_date"].unique())
        idx = prev_dates.index(as_of) if as_of in prev_dates else -1
        if idx <= 0:
            return None, 0
        prev_date = prev_dates[idx - 1]
        prev_close = df[df["trade_date"] == prev_date].set_index("ts_code")["close"]
        curr_close = day.set_index("ts_code")["close"]
        common = prev_close.index.intersection(curr_close.index)
        if len(common) == 0:
            return None, 0
        rets = (curr_close.loc[common] / prev_close.loc[common] - 1).dropna()
        if len(rets) == 0:
            return None, 0
        up_ratio = float((rets > 0).mean())
        return up_ratio, len(rets)
    except Exception as exc:
        # 2026-09-03 修正：与上面"当日确实无数据"的两条 return 走同一出口，
        # 调用方无法区分「无数据」与「读取失败」，会静默回退到涨跌停家数代理，
        # 报告里只会写"涨跌停代理"，看起来完全正常。补一条显式告警。
        print(
            f"[L1] ⚠️ 全池宽度读取失败（{type(exc).__name__}: {exc}）"
            f"→ 回退涨跌停家数代理，宽度口径已降级"
        )
        return None, 0


# ── 指标计算 ──────────────────────────────────────────────────

def _detect_bottom_reversal(
    px: pd.DataFrame,
    as_of: pd.Timestamp,
    trend_score: float,
    volume_score: float,
    breadth_score: float,
) -> tuple[bool, float, list[str]]:
    """
    底部反转信号检测。

    仅在趋势极弱(trend_score < 30)时触发，检测以下信号：
      1. RSI(6) 超卖反转 — RSI < 25 且当日RSI开始回升
      2. 量价背离 — 指数创新低但成交额萎缩（卖盘枯竭）
      3. MA5 拐头 — MA5 由下行转上行

    返回：(是否触发, bonus分0-15, 信号描述列表)
    """
    if trend_score >= 30:
        return False, 0.0, []

    if px.empty:
        return False, 0.0, []

    row = px[px["trade_date"] == as_of]
    if row.empty:
        return False, 0.0, []

    r = row.iloc[0]
    signals = []
    bonus = 0.0

    # 信号1: RSI(6) 超卖
    rsi6 = r.get("rsi6", 50)
    if pd.notna(rsi6) and rsi6 < 25:
        # 检查RSI是否开始回升
        prev_row = px[px["trade_date"] < as_of].tail(1)
        if not prev_row.empty:
            prev_rsi = prev_row.iloc[0].get("rsi6", 50)
            if pd.notna(prev_rsi) and rsi6 > prev_rsi:
                signals.append(f"RSI(6)超卖回升: {prev_rsi:.0f}→{rsi6:.0f}")
                bonus += 5.0
            else:
                signals.append(f"RSI(6)超卖: {rsi6:.0f}")
                bonus += 3.0

    # 信号2: 量价背离（指数创新低但量能极度萎缩）
    # 使用传入的volume_score而非指数amount字段（后者存在单位不一致问题）
    close = r.get("close", 0)
    if volume_score <= 30:  # volume_score <= 30 对应量比 <= 90%（缩量或地量）
        # 检查是否近期新低
        lookback = px[px["trade_date"] >= as_of - pd.Timedelta(days=10)]
        if not lookback.empty:
            min_close_10d = lookback["close"].min()
            if close <= min_close_10d * 1.005:  # 接近10日新低
                signals.append(f"量价背离: 指数新低+量能极弱(score={volume_score:.0f})")
                bonus += 5.0

    # 信号3: MA5 拐头向上
    ma5 = r.get("ma5", np.nan)
    ma5_prev = r.get("ma5_prev", np.nan)
    if pd.notna(ma5) and pd.notna(ma5_prev):
        if ma5 > ma5_prev:
            # 检查前3天MA5是否在下行
            prev3 = px[px["trade_date"] < as_of].tail(3)
            if len(prev3) >= 3:
                ma5_series = prev3["ma5"].dropna()
                if len(ma5_series) >= 2:
                    declining = ma5_series.iloc[-1] < ma5_series.iloc[0]
                    if declining:
                        signals.append("MA5拐头: 短期均线由跌转升")
                        bonus += 5.0

    # 信号4: 宽度极端后恢复（breadth_score从极低回升）
    if breadth_score >= 25 and volume_score <= 30:
        # 量能仍弱但宽度已经恢复 → 底部放量前的宽度信号
        signals.append(f"宽度恢复+量能仍弱: 宽度{breadth_score:.0f}/量能{volume_score:.0f}")
        bonus += 3.0

    bonus = min(bonus, 15.0)  # 最大bonus 15分

    return len(signals) > 0, bonus, signals

def _calc_trend_score(px: pd.DataFrame, as_of: pd.Timestamp) -> tuple[float, str, pd.Series]:
    """趋势得分：MA排列 + close vs MA20。返回 (score 0-100, detail_str, row)。"""
    if px.empty:
        return 50.0, "无数据", pd.Series()

    row = px[px["trade_date"] == as_of]
    if row.empty:
        return 50.0, "当日无数据", pd.Series()

    r = row.iloc[0]
    close = r["close"]
    ma5 = r.get("ma5", np.nan)
    ma10 = r.get("ma10", np.nan)
    ma20 = r.get("ma20", np.nan)
    ma60 = r.get("ma60", np.nan)

    if pd.isna(ma20):
        return 50.0, "MA20数据不足", r

    score = 50.0  # 基准
    detail_parts = []

    # MA排列评分
    alignment_score = 0
    if not pd.isna(ma5) and not pd.isna(ma10) and not pd.isna(ma60):
        # 多头排列：MA5>MA10>MA20>MA60
        if ma5 > ma10 > ma20 > ma60:
            alignment_score = 30
            detail_parts.append("多头排列")
        elif ma5 > ma10 and ma5 > ma20:
            alignment_score = 20
            detail_parts.append("短期多头")
        elif ma5 < ma10 < ma20:
            alignment_score = -20
            detail_parts.append("短期空头排列")
        elif ma5 < ma10 < ma20 < ma60:
            alignment_score = -30
            detail_parts.append("空头排列")
        else:
            alignment_score = 0
            detail_parts.append("MA交叉混乱")

    # close vs MA20
    close_vs_ma20 = (close - ma20) / ma20 if ma20 > 0 else 0
    if close_vs_ma20 > TREND_CLOSE_VS_MA20_BULL:
        alignment_score += 15
        detail_parts.append(f"close>MA20 {close_vs_ma20:+.1%}")
    elif close_vs_ma20 < TREND_CLOSE_VS_MA20_BEAR:
        alignment_score -= 15
        detail_parts.append(f"close<MA20 {close_vs_ma20:+.1%}")
    else:
        detail_parts.append(f"close≈MA20 {close_vs_ma20:+.1%}")

    # close vs MA60
    if not pd.isna(ma60):
        if close > ma60:
            alignment_score += 5
            detail_parts.append("在线上")
        else:
            alignment_score -= 10
            detail_parts.append("跌破年线")

    score = max(0, min(100, 50 + alignment_score))
    return score, " | ".join(detail_parts), r


def _calc_volume_score(mkt: pd.DataFrame, as_of: pd.Timestamp) -> tuple[float, float]:
    """量能得分。返回 (score 0-100, volume_ratio)。"""
    if mkt.empty:
        return 50.0, 0.0
    row = mkt[mkt["trade_date"] == as_of]
    if row.empty:
        return 50.0, 0.0
    r = row.iloc[0]
    amt = r["amount_yi"]
    ma60 = r.get("amt_ma60", np.nan)
    if pd.isna(ma60) or ma60 == 0:
        return 50.0, 0.0

    ratio = amt / ma60

    if ratio >= VOLUME_HOT_RATIO:
        score = 90.0
    elif ratio >= VOLUME_NORMAL_HIGH:
        score = 70.0
    elif ratio >= VOLUME_NORMAL_LOW:
        score = 55.0
    elif ratio >= VOLUME_WEAK:
        score = 30.0
    else:
        score = 15.0

    return score, ratio


def _calc_breadth_score(
    lim: pd.DataFrame,
    as_of: pd.Timestamp,
) -> tuple[float, float, str]:
    """宽度得分。返回 (score 0-100, up_ratio, source)。"""
    # 优先使用全池数据
    up_ratio, n = _load_pool_breadth(as_of)
    if up_ratio is not None and n > 10:
        source = f"全池{n}只"
        if up_ratio >= BREADTH_VERY_BULL:
            score = 95.0
        elif up_ratio >= BREADTH_BULL:
            score = 75.0
        elif up_ratio >= BREADTH_NEUTRAL:
            score = 55.0
        elif up_ratio >= BREADTH_BEAR:
            score = 25.0
        else:
            score = 5.0
        return score, up_ratio, source

    # 回退到涨跌停家数代理
    if not lim.empty:
        row = lim[lim["trade_date"] == as_of]
        if not row.empty:
            r = row.iloc[0]
            n_up = int(r.get("n_up", 0))
            n_down = int(r.get("n_down", 0))
            n_total = int(r.get("n_total", 0))
            if n_total > 0:
                # 用涨停/(涨停+跌停) 作为市场情绪代理
                ratio = n_up / max(n_up + n_down, 1)
                if ratio >= 0.8:
                    score = 85.0
                elif ratio >= 0.6:
                    score = 65.0
                elif ratio >= 0.4:
                    score = 45.0
                elif ratio >= 0.2:
                    score = 25.0
                else:
                    score = 10.0
                return score, ratio, f"涨跌停代理({n_up}涨/{n_down}跌)"

    return 50.0, 0.0, "无数据"


def _calc_foreign_score(margin: pd.DataFrame, as_of: pd.Timestamp) -> tuple[float, float]:
    """两融趋势得分（替代外资）。返回 (score 0-100, 5日融资余额环比%)。"""
    if margin.empty:
        return 50.0, 0.0

    sub = margin[margin["trade_date"] <= as_of].tail(FOREIGN_LOOKBACK_DAYS + 1)
    if len(sub) < 2:
        return 50.0, 0.0

    # 5日融资余额环比变化率(%)
    ye_now = float(sub["rz_yi"].iloc[-1])
    ye_5d_ago = float(sub["rz_yi"].iloc[0])
    if ye_5d_ago <= 0:
        return 50.0, 0.0
    pct_chg = (ye_now / ye_5d_ago - 1) * 100  # 百分比

    if pct_chg >= FOREIGN_INFLOW_STRONG:
        score = 90.0
    elif pct_chg >= FOREIGN_INFLOW_MILD:
        score = 70.0
    elif pct_chg >= FOREIGN_OUTFLOW_MILD:
        score = 40.0
    elif pct_chg >= FOREIGN_OUTFLOW_STRONG:
        score = 20.0
    else:
        score = 5.0

    return score, pct_chg


def _calc_leverage_score(margin: pd.DataFrame, as_of: pd.Timestamp) -> tuple[float, str]:
    """杠杆得分（融资净买入5日累计）。返回 (score 0-100, detail)。"""
    if margin.empty:
        return 50.0, "无数据"
    sub = margin[margin["trade_date"] <= as_of].tail(5)
    if len(sub) < 3:
        return 50.0, "数据不足"

    # 5日融资净买入累计(亿)
    net_5d = float(sub["rz_net_yi"].sum())

    if net_5d > 200:
        score = 80.0
        detail = f"融资5日净买入+{net_5d:.0f}💰"
    elif net_5d > 0:
        score = 60.0
        detail = f"融资5日净买入+{net_5d:.0f}💰"
    elif net_5d > -200:
        score = 35.0
        detail = f"融资5日净卖出{net_5d:.0f}💰"
    else:
        score = 15.0
        detail = f"融资5日净卖出{net_5d:.0f}💰"

    return score, detail


def _get_defcon_level(as_of: pd.Timestamp | None = None) -> str:
    """从 defcon_cache 获取 DEFCON 等级。

    2026-09-03 修正：原实现是 `except Exception: return "OK"`。
    读取失败时返回 OK（=无危机）会让 `DEFCON_OVERRIDE.get("OK")` 查不到任何压制，
    等价于**风控闸门静默解除** —— 真实危机中系统照常满仓跑，而报告里
    显示的却是 `DEFCON OK`，格式完全正常，无人会发现。
    现改为返回 `DEFCON_UNKNOWN` 并显式告警，由调用方写入 warnings 上报。
    """
    try:
        from defcon_cache import get_defcon
        crisis = get_defcon(as_of=as_of, compute_streak=False)
        return getattr(crisis, "level", None) or "OK"
    except Exception as exc:
        print(
            f"[L1] ⚠️ DEFCON 读取失败（{type(exc).__name__}: {exc}）"
            f"→ 按 UNKNOWN 处理，**不假设无危机**"
        )
        return DEFCON_UNKNOWN


# ── 主函数 ────────────────────────────────────────────────────

def _prev_composite_score(as_of_ts: pd.Timestamp) -> float | None:
    """上一交易日 L1 综合分：优先读 history CSV。"""
    if not HISTORY_CSV.exists():
        return None
    try:
        df = pd.read_csv(HISTORY_CSV)
    except Exception as exc:
        logging.warning("[SILENT-FAIL] L1 历史综合分读取失败，prev_score 为 None: %s", exc)
        return None
    if df.empty or "trade_date" not in df.columns or "composite_score" not in df.columns:
        return None
    df = df.copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce")
    prior = df[df["trade_date"] < as_of_ts].dropna(subset=["trade_date", "composite_score"])
    if prior.empty:
        return None
    return float(prior.sort_values("trade_date").iloc[-1]["composite_score"])


def assess_market_timing(
    as_of: str | pd.Timestamp | None = None,
    *,
    skip_defcon: bool = False,
    skip_pre_crash: bool = False,
) -> MarketTimingSnapshot:
    """
    执行L1大盘择时评估。

    参数：
        as_of: 评估日期 (None=最新)
        skip_defcon: 跳过DEFCON覆盖（回测时用）

    返回：MarketTimingSnapshot
    """
    # 加载数据
    sse = _load_index(SSE_PATH)
    csi300 = _load_index(CSI300_PATH)
    mkt = _load_market_amount()
    margin = _load_margin()
    lim = _load_limit_daily()

    # 确定评估日期
    if as_of is not None:
        as_of_ts = pd.to_datetime(as_of)
    else:
        candidates = []
        for px in (sse, csi300):
            if not px.empty and px["trade_date"].notna().any():
                candidates.append(px["trade_date"].max())
        if not mkt.empty:
            candidates.append(mkt["trade_date"].max())
        as_of_ts = max(candidates) if candidates else pd.Timestamp.now()

    # 优先用上证，回退沪深300
    primary_idx = sse if not sse.empty else csi300

    # 1. 趋势得分
    trend_score, trend_detail, idx_row = _calc_trend_score(primary_idx, as_of_ts)

    # 2. 量能得分
    volume_score, vol_ratio = _calc_volume_score(mkt, as_of_ts)

    # 3. 宽度得分
    breadth_score, up_ratio, breadth_src = _calc_breadth_score(lim, as_of_ts)

    # 4. 杠杆得分（融资净买入5日累计）
    leverage_score, leverage_detail = _calc_leverage_score(margin, as_of_ts)

    # 5. 两融趋势得分（融资余额5日环比）
    foreign_score, margin_5d_pct = _calc_foreign_score(margin, as_of_ts)

    # 合成得分
    composite = (
        TREND_WEIGHT * trend_score
        + VOLUME_WEIGHT * volume_score
        + BREADTH_WEIGHT * breadth_score
        + LEVERAGE_WEIGHT * leverage_score
        + FOREIGN_WEIGHT * foreign_score
    )

    # 底部反转信号检测（仅在趋势极弱时触发）
    br_alert, br_bonus, br_signals = _detect_bottom_reversal(
        primary_idx, as_of_ts, trend_score, volume_score, breadth_score
    )
    raw_composite = composite  # 保存原始评分用于报告
    if br_alert and br_bonus > 0:
        composite = min(100.0, composite + br_bonus)

    # 状态映射（基于含底部反转bonus的composite）
    if composite >= STATE_BULL_THRESHOLD:
        state = "BULL"
        position_factor = POSITION_BULL
    elif composite >= STATE_NEUTRAL_THRESHOLD:
        state = "NEUTRAL"
        position_factor = POSITION_NEUTRAL
    elif composite >= STATE_BEAR_THRESHOLD:
        state = "BEAR"
        position_factor = POSITION_BEAR
    else:
        state = "CRASH"
        position_factor = POSITION_CRASH

    # DEFCON覆盖
    defcon_level = DEFCON_UNKNOWN
    defcon_override = False
    warnings_list = []

    if not skip_defcon:
        defcon_level = _get_defcon_level(as_of_ts)
        if defcon_level == DEFCON_UNKNOWN:
            warnings_list.append(
                "⚠️ DEFCON 状态未知（读取失败）——危机压制未生效，"
                "当前仓位建议**未**经过风控闸门，请人工确认市场状态"
            )
        override = DEFCON_OVERRIDE.get(defcon_level, (None, None))
        override_state, override_pos = override

        if override_state is not None:
            defcon_override = True
            warnings_list.append(f"DEFCON覆盖：{defcon_level} → 强制状态调整")

            if override_state == "CRASH":
                state = "CRASH"
                position_factor = POSITION_CRASH
            elif override_state == "BEAR":
                if position_factor > POSITION_BEAR:
                    state = "BEAR"
                    position_factor = POSITION_BEAR
            elif override_state == "NEUTRAL_CAP":
                if position_factor > POSITION_NEUTRAL:
                    state = "NEUTRAL"
                    position_factor = POSITION_NEUTRAL

    # 指数数据
    sse_close = float(idx_row.get("close", 0)) if not idx_row.empty else 0
    sse_ma5 = float(idx_row.get("ma5", 0)) if not idx_row.empty else 0
    sse_ma10 = float(idx_row.get("ma10", 0)) if not idx_row.empty else 0
    sse_ma20 = float(idx_row.get("ma20", 0)) if not idx_row.empty else 0
    sse_ma60 = float(idx_row.get("ma60", 0)) if not idx_row.empty else 0
    sse_pct = float(idx_row.get("pct_chg", 0)) if not idx_row.empty else 0

    # 警告
    if volume_score < 30:
        warnings_list.append(f"量能萎缩：成交额仅60日均量的{vol_ratio:.0%}")
    if breadth_score < 25:
        warnings_list.append(f"市场宽度极弱：上涨家数仅{up_ratio:.0%}")
    if foreign_score < 20:
        warnings_list.append(f"两融大幅去杠杆：融资余额5日环比{margin_5d_pct:.1f}%")
    if trend_score < 30:
        warnings_list.append(f"趋势恶化：{trend_detail}")

    # 底部反转信号加入警告
    if br_alert:
        warnings_list.append(f"⚡ 底部反转预警 (bonus +{br_bonus:.0f}分): {'; '.join(br_signals)}")

    # 仓位建议
    if state == "BULL":
        advice = "大盘强势，可满仓操作。关注L2板块轮动信号，超配HOT板块。"
        hint = "正常选股+正常仓位"
    elif state == "NEUTRAL":
        advice = "大盘中性，仓位控制在70%左右。选股正常，但新开仓需谨慎。"
        hint = "正常选股+七成仓位"
    elif state == "BEAR":
        advice = "大盘弱势，仓位控制在50%以下。优先减仓弱势标的，不追涨。"
        hint = "缩减选股+半仓防守"
    else:
        advice = "大盘极弱，仓位控制在30%以下。停止新开仓，优先保住现金。"
        hint = "停止新开+三仓生存"

    # 底部反转触发时，追加前瞻性提示
    if br_alert:
        advice += f" ⚡ 底部反转信号已触发(+{br_bonus:.0f}分)，可关注超跌反弹机会，适当提前布局。"
        hint = "底部反转预警+可试探性建仓"

    pre_crash = False
    pre_crash_reason = ""
    l1_drop = 0.0
    if not skip_pre_crash:
        prev_score = _prev_composite_score(as_of_ts)
        if prev_score is None:
            prior_dates = primary_idx.loc[
                primary_idx["trade_date"] < as_of_ts, "trade_date"
            ]
            if not prior_dates.empty:
                prev_snap = assess_market_timing(
                    prior_dates.max(), skip_defcon=True, skip_pre_crash=True
                )
                prev_score = prev_snap.composite_score
        if prev_score is not None:
            l1_drop = float(prev_score) - float(composite)
        try:
            from pre_crash_watch import detect_pre_crash_watch, median_top10_ret_5d

            pre_crash, pre_crash_reason = detect_pre_crash_watch(
                l1_drop=l1_drop if prev_score is not None else None,
                top10_median_ret_5d=median_top10_ret_5d(),
                l1_state=state,
            )
        except Exception:
            pre_crash, pre_crash_reason = False, ""
        if pre_crash:
            warnings_list.append(pre_crash_reason)

    return MarketTimingSnapshot(
        trade_date=as_of_ts.strftime("%Y-%m-%d"),
        composite_score=round(composite, 1),
        state=state,
        position_factor=position_factor,
        defcon_level=defcon_level,
        defcon_override=defcon_override,
        trend_score=round(trend_score, 1),
        volume_score=round(volume_score, 1),
        breadth_score=round(breadth_score, 1),
        leverage_score=round(leverage_score, 1),
        foreign_score=round(foreign_score, 1),
        trend_detail=trend_detail,
        volume_ratio=round(vol_ratio, 3),
        up_ratio=round(up_ratio, 3),
        north_5d_yi=round(margin_5d_pct, 2),
        leverage_detail=leverage_detail,
        sse_close=round(sse_close, 1),
        sse_ma5=round(sse_ma5, 1),
        sse_ma10=round(sse_ma10, 1),
        sse_ma20=round(sse_ma20, 1),
        sse_ma60=round(sse_ma60, 1),
        sse_pct_chg=round(sse_pct, 4),
        warnings=warnings_list,
        position_advice=advice,
        action_hint=hint,
        bottom_reversal_alert=br_alert,
        bottom_reversal_bonus=round(br_bonus, 1),
        bottom_reversal_signals=br_signals,
        pre_crash_watch=pre_crash,
        pre_crash_reason=pre_crash_reason,
        l1_drop=round(l1_drop, 1),
    )


# ── 回测方法 ──────────────────────────────────────────────────

def backtest_market_timing(
    start_date: str,
    end_date: str,
) -> pd.DataFrame:
    """
    回测L1大盘择时在指定时间段的表现。

    返回 DataFrame: trade_date, composite_score, state, position_factor, 各指标分数
    """
    sse = _load_index(SSE_PATH)
    csi300 = _load_index(CSI300_PATH)
    mkt = _load_market_amount()
    margin = _load_margin()
    lim = _load_limit_daily()

    primary_idx = sse if not sse.empty else csi300
    if primary_idx.empty:
        return pd.DataFrame()

    start_ts = pd.to_datetime(start_date)
    end_ts = pd.to_datetime(end_date)

    dates = primary_idx[
        (primary_idx["trade_date"] >= start_ts)
        & (primary_idx["trade_date"] <= end_ts)
    ]["trade_date"].tolist()

    results = []
    for d in dates:
        snap = assess_market_timing(d, skip_defcon=True, skip_pre_crash=True)
        results.append({
            "trade_date": d.strftime("%Y-%m-%d"),
            "composite_score": snap.composite_score,
            "state": snap.state,
            "position_factor": snap.position_factor,
            "trend_score": snap.trend_score,
            "volume_score": snap.volume_score,
            "breadth_score": snap.breadth_score,
            "leverage_score": snap.leverage_score,
            "foreign_score": snap.foreign_score,
            "volume_ratio": snap.volume_ratio,
            "up_ratio": snap.up_ratio,
            "north_5d_yi": snap.north_5d_yi,
            "trend_detail": snap.trend_detail,
            "sse_close": snap.sse_close,
            "sse_pct_chg": snap.sse_pct_chg,
            "bottom_reversal_alert": snap.bottom_reversal_alert,
            "bottom_reversal_bonus": snap.bottom_reversal_bonus,
            "bottom_reversal_signals": "; ".join(snap.bottom_reversal_signals) if snap.bottom_reversal_signals else "",
        })

    return pd.DataFrame(results)


# ── HTML报告 ─────────────────────────────────────────────────

def generate_html_report(snap: MarketTimingSnapshot) -> str:
    """生成L1大盘择时HTML报告。"""
    state_colors = {
        "BULL": "#1D9E75",
        "NEUTRAL": "#BA7517",
        "BEAR": "#D85A30",
        "CRASH": "#A32D2D",
    }
    state_bg = {
        "BULL": "#E1F5EE",
        "NEUTRAL": "#FAEEDA",
        "BEAR": "#FAECE7",
        "CRASH": "#FCEBEB",
    }
    color = state_colors.get(snap.state, "#5F5E5A")
    bg = state_bg.get(snap.state, "#F1EFE8")

    # 指标条
    def score_bar(score: float, label: str, detail: str = "") -> str:
        pct = max(0, min(100, score))
        if pct >= 70:
            bar_color = "#1D9E75"
        elif pct >= 50:
            bar_color = "#BA7517"
        elif pct >= 30:
            bar_color = "#D85A30"
        else:
            bar_color = "#A32D2D"
        return f"""
        <div style="margin-bottom:12px">
            <div style="display:flex;justify-content:space-between;margin-bottom:4px">
                <span style="font-size:13px;color:#2C2C2A">{label}</span>
                <span style="font-size:13px;font-weight:500;color:#2C2C2A">{score:.1f}</span>
            </div>
            <div style="height:8px;background:#E8E8E8;border-radius:4px;overflow:hidden">
                <div style="height:100%;width:{pct}%;background:{bar_color};border-radius:4px"></div>
            </div>
            {f'<div style="font-size:11px;color:#888780;margin-top:2px">{detail}</div>' if detail else ''}
        </div>"""

    warnings_html = ""
    if snap.warnings:
        items = "".join(f"<li>{w}</li>" for w in snap.warnings)
        warnings_html = f"""
        <div style="margin-top:16px;padding:12px;background:#FCEBEB;border-radius:8px;border:1px solid #F09595">
            <div style="font-size:13px;font-weight:500;color:#791F1F;margin-bottom:4px">警告</div>
            <ul style="margin:0;padding-left:20px;font-size:12px;color:#791F1f">{items}</ul>
        </div>"""

    defcon_html = ""
    if snap.defcon_override:
        defcon_html = f"""
        <div style="margin-top:8px;padding:8px 12px;background:#FCEBEB;border-radius:6px;border:1px solid #E24B4A">
            <span style="font-size:12px;color:#791F1F;font-weight:500">
                DEFCON覆盖：{snap.defcon_level} 已强制调整状态
            </span>
        </div>"""

    pre_crash_html = ""
    if snap.pre_crash_watch:
        pre_crash_html = f"""
        <div style="margin-top:8px;padding:8px 12px;background:#FAEEDA;border-radius:6px;border:1px solid #BA7517">
            <span style="font-size:12px;color:#633806;font-weight:500">
                {snap.pre_crash_reason or "PRE_CRASH_WATCH"}（audit-only，禁止新开，不改 score_v3）
            </span>
        </div>"""

    # 底部反转信号展示
    bottom_reversal_html = ""
    if snap.bottom_reversal_alert:
        signals_items = "".join(f"<li>{s}</li>" for s in snap.bottom_reversal_signals)
        bottom_reversal_html = f"""
        <div style="margin-top:12px;padding:12px;background:#E8F4FD;border-radius:8px;border:1px solid #4A9EDE">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
                <span style="font-size:13px;font-weight:500;color:#1A5276">⚡ 底部反转预警</span>
                <span style="font-size:13px;font-weight:500;color:#1A5276">bonus +{snap.bottom_reversal_bonus:.0f}</span>
            </div>
            <ul style="margin:0;padding-left:20px;font-size:12px;color:#1A5276">{signals_items}</ul>
            <div style="margin-top:6px;font-size:11px;color:#5DADE2">趋势仍弱但出现反转信号，评分已上调，可关注超跌反弹</div>
        </div>"""

    return f"""<div style="font-family:ui-sans-serif,system-ui,sans-serif;max-width:640px;margin:0 auto;padding:16px">
    <h2 style="font-size:15px;font-weight:500;color:#2C2C2A;margin:0 0 4px">L1 大盘择时 · {snap.trade_date}</h2>

    <!-- 状态卡片 -->
    <div style="background:{bg};border:1px solid {color};border-radius:12px;padding:16px;margin:12px 0">
        <div style="display:flex;justify-content:space-between;align-items:center">
            <div>
                <div style="font-size:28px;font-weight:500;color:{color}">{snap.state}</div>
                <div style="font-size:13px;color:#5F5E5A;margin-top:4px">综合评分 {snap.composite_score:.1f} / 100</div>
            </div>
            <div style="text-align:right">
                <div style="font-size:24px;font-weight:500;color:{color}">{snap.position_factor:.0%}</div>
                <div style="font-size:11px;color:#888780">仓位乘数</div>
            </div>
        </div>
        <div style="margin-top:8px;font-size:12px;color:#5F5E5A">{snap.position_advice}</div>
        {defcon_html}
        {pre_crash_html}
    </div>

    <!-- 指标条 -->
    <div style="background:#F8F8F8;border-radius:8px;padding:12px;margin-top:12px">
        {score_bar(snap.trend_score, "趋势 (30%)", snap.trend_detail)}
        {score_bar(snap.volume_score, "量能 (25%)", f"成交额/60日均 = {snap.volume_ratio:.1%}")}
        {score_bar(snap.breadth_score, "宽度 (25%)", f"上涨家数占比 = {snap.up_ratio:.1%}")}
        {score_bar(snap.leverage_score, "杠杆 (10%)", snap.leverage_detail)}
        {score_bar(snap.foreign_score, "两融 (10%)", f"融资余额5日环比 = {snap.north_5d_yi:.1f}%")}
    </div>

    <!-- 指数数据 -->
    <div style="margin-top:12px;padding:12px;background:#F1EFE8;border-radius:8px">
        <div style="font-size:13px;font-weight:500;color:#444441;margin-bottom:8px">上证指数</div>
        <div style="display:flex;gap:16px;font-size:12px;color:#5F5E5A">
            <span>收盘 <b style="color:#2C2C2A">{snap.sse_close:.1f}</b></span>
            <span>涨跌 <b style="color:{'#D85A30' if snap.sse_pct_chg > 0 else '#1D9E75' if snap.sse_pct_chg < 0 else '#5F5E5A'}">{snap.sse_pct_chg:+.2%}</b></span>
            <span>MA5={snap.sse_ma5:.1f}</span>
            <span>MA20={snap.sse_ma20:.1f}</span>
            <span>MA60={snap.sse_ma60:.1f}</span>
        </div>
    </div>

    {bottom_reversal_html}

    {warnings_html}

    <div style="margin-top:12px;padding:8px 12px;background:#EEEDFE;border-radius:6px">
        <span style="font-size:12px;color:#3C3489;font-weight:500">操作提示：{snap.action_hint}</span>
    </div>
</div>"""


def save_snapshot(snap: MarketTimingSnapshot) -> Path:
    """保存L1快照到JSON和HTML，并追加 history CSV。"""
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_JSON.write_text(
        json.dumps(snap.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    html_path = Path(str(OUTPUT_HTML).replace("{date}", snap.trade_date.replace("-", "")))
    html_path.write_text(generate_html_report(snap), encoding="utf-8")
    row = {
        "trade_date": snap.trade_date,
        "composite_score": snap.composite_score,
        "state": snap.state,
        "sse_close": snap.sse_close,
        "l1_drop": snap.l1_drop,
        "pre_crash_watch": int(bool(snap.pre_crash_watch)),
        "pre_crash_reason": snap.pre_crash_reason,
    }
    if HISTORY_CSV.exists():
        old = pd.read_csv(HISTORY_CSV)
        old = old[old["trade_date"].astype(str) != str(snap.trade_date)]
        hist = pd.concat([old, pd.DataFrame([row])], ignore_index=True)
    else:
        hist = pd.DataFrame([row])
    hist.to_csv(HISTORY_CSV, index=False)
    return OUTPUT_JSON


def load_snapshot(path: Path | None = None) -> MarketTimingSnapshot | None:
    """从落盘 JSON 读回 L1 快照（不重算、不写盘）。

    用途：独立入口（如 ml_daily_score.py 单独跑）必须拿到**主链算过的同一份** L1，
    而不是自己造一个默认值。以前没有这个函数 ⇒ 独立入口只能传 None ⇒
    `l1_factor` 静默变 1.0（= BULL 的合法乘数），把体制调制抹平且无法察觉。

    读不到 / 解析失败时**出声**并返回 None（调用方必须显式处理，不得当成 1.0）。
    """
    p = path or OUTPUT_JSON
    if not p.exists():
        print(f"[SILENT-FAIL] L1 快照不存在: {p} — 不得退化为 1.0，请先跑主链 step_2")
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[SILENT-FAIL] L1 快照解析失败: {p} ({exc}) — 不得退化为 1.0")
        return None
    if not isinstance(raw, dict):
        print(f"[SILENT-FAIL] L1 快照格式异常（非 dict）: {p} — 不得退化为 1.0")
        return None
    known = {f.name for f in fields(MarketTimingSnapshot)}
    unknown = set(raw) - known
    if unknown:
        print(f"[SILENT-FAIL] L1 快照含未知字段 {sorted(unknown)} — 已忽略（模型已变更？）")
    snap = MarketTimingSnapshot(**{k: v for k, v in raw.items() if k in known})
    if not snap.trade_date:
        print(f"[SILENT-FAIL] L1 快照无 trade_date: {p} — 无法做数据日一致性校验")
    if not (0.0 < float(snap.position_factor) <= 1.0):
        print(
            f"[SILENT-FAIL] L1 快照 position_factor={snap.position_factor} 越界(0,1]: {p}"
        )
        return None
    return snap


# ── CLI ───────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "backtest":
        # 回测模式
        start = sys.argv[2] if len(sys.argv) > 2 else "2026-07-01"
        end = sys.argv[3] if len(sys.argv) > 3 else "2026-08-07"
        print(f"L1大盘择时回测: {start} ~ {end}")
        df = backtest_market_timing(start, end)
        if df.empty:
            print("无数据")
        else:
            print(df.to_string(index=False))
            out = ROOT / "output" / "l1_backtest.csv"
            df.to_csv(out, index=False)
            print(f"\n已保存: {out}")
    else:
        # 实时模式
        snap = assess_market_timing()
        print(f"\n{'='*60}")
        print(f"L1 大盘择时 · {snap.trade_date}")
        print(f"{'='*60}")
        print(f"综合评分: {snap.composite_score:.1f} / 100")
        print(f"状态: {snap.state}  →  仓位乘数: {snap.position_factor:.0%}")
        print(f"DEFCON: {snap.defcon_level}{' (覆盖)' if snap.defcon_override else ''}")
        print(f"\n指标分解:")
        print(f"  趋势 (30%): {snap.trend_score:.1f}  [{snap.trend_detail}]")
        print(f"  量能 (25%): {snap.volume_score:.1f}  [成交额/60日均={snap.volume_ratio:.1%}]")
        print(f"  宽度 (25%): {snap.breadth_score:.1f}  [上涨占比={snap.up_ratio:.1%}]")
        print(f"  杠杆 (10%): {snap.leverage_score:.1f}  [{snap.leverage_detail}]")
        print(f"  两融 (10%): {snap.foreign_score:.1f}  [融资余额5日环比={snap.north_5d_yi:.1f}%]")
        print(f"\n上证: {snap.sse_close:.1f} ({snap.sse_pct_chg:+.2%})")
        print(f"  MA5={snap.sse_ma5:.1f}  MA20={snap.sse_ma20:.1f}  MA60={snap.sse_ma60:.1f}")
        if snap.warnings:
            print(f"\n警告:")
            for w in snap.warnings:
                print(f"  ! {w}")
        print(f"\n建议: {snap.position_advice}")
        print(f"操作: {snap.action_hint}")
        if snap.pre_crash_watch:
            print(f"\nPRE_CRASH_WATCH: {snap.pre_crash_reason} (L1连降 {snap.l1_drop:.1f})")

        save_snapshot(snap)
        print(f"\n已保存: {OUTPUT_JSON}")


# ── 两融数据更新 ──────────────────────────────────────────────

def update_margin_data(days: int = 30) -> int:
    """增量更新两融数据CSV。返回新增行数。"""
    import tushare as ts

    # 读取token
    token_path = ROOT / "tushare_token.txt"
    token = ""
    if token_path.exists():
        token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        import os
        token = os.environ.get("TUSHARE_TOKEN", "")
    if not token:
        from tushare_secrets import get_tushare_token
        token = get_tushare_token()

    ts.set_token(token)
    pro = ts.pro_api()

    # 读取已有数据的最后日期
    if MARGIN_PATH.exists():
        existing = pd.read_csv(MARGIN_PATH)
        existing["trade_date"] = existing["trade_date"].astype(str)
        last_date = existing["trade_date"].max()
        start_date = str(int(last_date) + 1)
    else:
        existing = None
        start_date = (pd.Timestamp.now() - pd.Timedelta(days=days)).strftime("%Y%m%d")

    end_date = pd.Timestamp.now().strftime("%Y%m%d")
    if start_date > end_date:
        return 0

    # 按月分批下载
    new_rows = []
    cur = start_date
    while cur <= end_date:
        chunk_end = min(
            (pd.to_datetime(cur, format="%Y%m%d") + pd.Timedelta(days=31)).strftime("%Y%m%d"),
            end_date,
        )
        try:
            df = pro.margin(start_date=cur, end_date=chunk_end)
            if df is not None and not df.empty:
                new_rows.append(df)
                print(f"  两融 {cur}~{chunk_end}: {len(df)} rows")
            time.sleep(0.3)
        except Exception as e:
            print(f"  两融 {cur}~{chunk_end} FAILED: {e}")
        cur = (
            pd.to_datetime(chunk_end, format="%Y%m%d") + pd.Timedelta(days=1)
        ).strftime("%Y%m%d")

    if not new_rows:
        return 0

    raw = pd.concat(new_rows, ignore_index=True)
    raw["trade_date"] = raw["trade_date"].astype(str)

    # 按交易日汇总（沪深合计）
    daily = raw.groupby("trade_date").agg(
        rzye=("rzye", "sum"),
        rzmre=("rzmre", "sum"),
        rzche=("rzche", "sum"),
        rqye=("rqye", "sum"),
        rqmcl=("rqmcl", "sum"),
        rzrqye=("rzrqye", "sum"),
    ).reset_index().sort_values("trade_date")

    for col in ["rzye", "rzmre", "rzche", "rqye", "rzrqye"]:
        daily[col] = daily[col] / 1e8  # 元 → 亿

    daily = daily.rename(columns={
        "rzye": "rz_yi", "rzmre": "rz_buy_yi", "rzche": "rz_rep_yi",
        "rqye": "rq_yi", "rqmcl": "rq_sell_vol", "rzrqye": "rzrq_yi",
    })
    daily["rz_net_yi"] = daily["rz_buy_yi"] - daily["rz_rep_yi"]

    # 合并已有数据
    if existing is not None:
        combined = pd.concat([existing, daily], ignore_index=True)
        combined["trade_date"] = combined["trade_date"].astype(str)
        combined = combined.drop_duplicates("trade_date", keep="last").sort_values("trade_date")
    else:
        combined = daily

    combined.to_csv(MARGIN_PATH, index=False)
    n_new = len(combined) - (len(existing) if existing is not None else 0)
    print(f"两融数据更新完成: {MARGIN_PATH.name} ({len(combined)} rows, +{n_new})")
    return n_new
