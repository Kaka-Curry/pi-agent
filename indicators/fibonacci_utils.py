# -*- coding: utf-8 -*-
"""
工程化使用斐波那契的原则（替代民间'九句口诀'）：

1. 只在已经确认有一段清晰趋势时使用（已有 swing 高低点），
   用来标记可能的回调支撑/反压区间，而不是预测趋势本身。

2. 回调位重点关注 38.2%、50%、61.8% 一带，它们在历史上经常成为
   多空短期博弈较激烈、价格容易暂时停顿或反抽的区域。
   但是否介入，仍需结合趋势方向、量价结构、拥挤度和基本面。

3. 扩展位（1.0、1.272、1.618 等）仅用于估计趋势延续的潜在目标价区，
   作为止盈/减仓的参考带，不是“价格必然到达”的玄学目标。

本模块仅产出报告层辅助价位，不参与 score_v3 / 扫描过滤 / 买卖决策。
"""

from __future__ import annotations

from typing import Dict, List, Tuple

import numpy as np

FIB_RETRACEMENT_LEVELS: List[float] = [0.236, 0.382, 0.5, 0.618]
FIB_EXTENSION_LEVELS: List[float] = [1.0, 1.272, 1.618, 2.0]

# fib_retrace_pct 区间 → 标签（仅报告用）
FIB_ZONE_BANDS: List[Tuple[str, float | None, float | None]] = [
    ("above_236", None, 0.30),
    ("near_236", 0.30, 0.35),
    ("near_382", 0.35, 0.42),
    ("near_5", 0.47, 0.53),
    ("near_618", 0.58, 0.65),
    ("below_618", 0.65, None),
]

SWING_LOOKBACK_DEFAULT = 60
SWING_MIN_RISE_PCT = 0.10


def compute_fib_retracements(
    swing_low: float,
    swing_high: float,
    levels: list[float] | None = None,
) -> Dict[float, float]:
    """给定 swing 区间，返回各斐波那契回调位价格（从高点向下）。"""
    lv = levels if levels is not None else FIB_RETRACEMENT_LEVELS
    diff = float(swing_high) - float(swing_low)
    if diff <= 0:
        return {x: float("nan") for x in lv}
    return {float(level): float(swing_high) - float(level) * diff for level in lv}


def compute_fib_extensions(
    swing_low: float,
    swing_high: float,
    levels: list[float] | None = None,
) -> Dict[float, float]:
    """上升趋势：以 swing 涨幅向外延展，得到潜在目标价。"""
    lv = levels if levels is not None else FIB_EXTENSION_LEVELS
    diff = float(swing_high) - float(swing_low)
    if diff <= 0:
        return {x: float("nan") for x in lv}
    return {float(level): float(swing_high) + (float(level) - 1.0) * diff for level in lv}


def fib_retrace_position(
    price: float,
    swing_low: float,
    swing_high: float,
) -> float:
    """
    当前价相对 swing 的回调比例：0≈前高，1≈起点低。
    可略超出 [0,1]（突破前高或跌破起点）。
    """
    diff = float(swing_high) - float(swing_low)
    if diff <= 0:
        return float("nan")
    return (float(swing_high) - float(price)) / diff


def classify_fib_zone(retrace_pct: float) -> str:
    """根据回调深度返回区间标签（报告用，非交易信号）。"""
    if retrace_pct is None or (isinstance(retrace_pct, float) and np.isnan(retrace_pct)):
        return ""
    p = float(retrace_pct)
    for label, lo, hi in FIB_ZONE_BANDS:
        if lo is None and hi is not None and p < hi:
            return label
        if hi is None and lo is not None and p >= lo:
            return label
        if lo is not None and hi is not None and lo <= p <= hi:
            return label
    # 带间空隙：就近归入相邻常见区
    if 0.42 < p < 0.47:
        return "near_382"
    if 0.53 < p < 0.58:
        return "near_5"
    return "above_236" if p < 0.30 else "below_618"


def detect_uptrend_swing(
    low: np.ndarray,
    high: np.ndarray,
    i: int,
    *,
    lookback: int = SWING_LOOKBACK_DEFAULT,
    min_rise_pct: float = SWING_MIN_RISE_PCT,
) -> Tuple[float, float] | None:
    """
    在最近 lookback 日内识别一段上升 swing：先低后高。
    返回 (swing_low, swing_high)；无法确认则 None。
    """
    start = max(0, i - lookback)
    if i - start < 5:
        return None
    window_low = low[start : i + 1]
    low_rel = int(np.argmin(window_low))
    low_idx = start + low_rel
    if low_idx >= i:
        return None
    post_high = high[low_idx : i + 1]
    if len(post_high) == 0:
        return None
    high_rel = int(np.argmax(post_high))
    swing_low = float(low[low_idx])
    swing_high = float(high[low_idx + high_rel])
    if swing_high <= swing_low:
        return None
    if (swing_high - swing_low) / swing_low < min_rise_pct:
        return None
    return swing_low, swing_high


def attach_fib_retrace_fields(
    row: dict,
    price: float,
    swing_low: float,
    swing_high: float,
) -> dict:
    """为 scanner 行附加回调维度的 fib 字段。"""
    rp = fib_retrace_position(price, swing_low, swing_high)
    row["swing_low"] = swing_low
    row["swing_high"] = swing_high
    row["fib_retrace_pct"] = rp
    row["fib_zone_label"] = classify_fib_zone(rp)
    retr = compute_fib_retracements(swing_low, swing_high)
    for lvl, px in retr.items():
        key = str(lvl).replace(".", "_")
        row[f"fib_retrace_{key}"] = px
    return row


def attach_fib_extension_fields(
    row: dict,
    swing_low: float,
    swing_high: float,
) -> dict:
    """为 scanner 行附加扩展目标价（报告参考）。"""
    ext = compute_fib_extensions(swing_low, swing_high)
    row["fib_target_1_0"] = ext.get(1.0, float("nan"))
    row["fib_target_1_272"] = ext.get(1.272, float("nan"))
    row["fib_target_1_618"] = ext.get(1.618, float("nan"))
    row["fib_target_2_0"] = ext.get(2.0, float("nan"))
    return row


def enrich_row_with_fib(
    row: dict,
    price: float,
    low: np.ndarray,
    high: np.ndarray,
    i: int,
    *,
    include_extensions: bool = False,
    lookback: int = SWING_LOOKBACK_DEFAULT,
    min_rise_pct: float = SWING_MIN_RISE_PCT,
) -> dict:
    """检测 swing 并写入 fib 字段；无有效 swing 时字段留空。"""
    swing = detect_uptrend_swing(low, high, i, lookback=lookback, min_rise_pct=min_rise_pct)
    if swing is None:
        row.setdefault("fib_retrace_pct", float("nan"))
        row.setdefault("fib_zone_label", "")
        if include_extensions:
            for k in ("fib_target_1_0", "fib_target_1_618", "fib_target_1_272", "fib_target_2_0"):
                row.setdefault(k, float("nan"))
        return row
    sl, sh = swing
    attach_fib_retrace_fields(row, price, sl, sh)
    if include_extensions:
        attach_fib_extension_fields(row, sl, sh)
    return row
