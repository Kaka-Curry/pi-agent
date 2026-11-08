# -*- coding: utf-8 -*-
"""score_v4 主分 → 中短期持股动作/仓位指引（核心池 vs 交易池）。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping

import logging

import numpy as np

from storage_watchlist import LONG_HOLD_CORE10_CODES

try:
    from scoring_config import (
        DEFENSIVE_MAX_REDUCTION_RATIO as _CFG_DEFENSIVE_MAX_REDUCTION_RATIO,
        FACTOR_SLOW_MIN as _CFG_FACTOR_SLOW_MIN,
        LOW_POSITION_THRESHOLD as _CFG_LOW_POSITION_THRESHOLD,
        TREND_WEAK_ACTION_THRESHOLD as _CFG_TREND_WEAK_THRESHOLD,
        PRIMARY_SCORE_COL as _CFG_PRIMARY_SCORE_COL,
    )
except ImportError:
    _CFG_LOW_POSITION_THRESHOLD = 0.30
    _CFG_FACTOR_SLOW_MIN = 0.40
    _CFG_DEFENSIVE_MAX_REDUCTION_RATIO = 0.30
    _CFG_TREND_WEAK_THRESHOLD = 0.45
    _CFG_PRIMARY_SCORE_COL = "score_v4"

# 用户长期核心 + 典型底仓（与 storage_watchlist 对齐，可扩展）
EXTRA_CORE_CODES = {
    "300760.SZ",  # 迈瑞
    "603501.SH",  # 豪威
    "688563.SH",  # 航材
    "603629.SH",  # 利通电子
    "003009.SZ",  # 中天火箭（底仓/防守）
    "300181.SZ",  # 佐力药业（底仓/防守）
}
CORE_POOL_CODES = set(LONG_HOLD_CORE10_CODES) | EXTRA_CORE_CODES

# 单票阈值（risk_adjusted score_v4，0~1）
SCORE_WEAK = 0.20
SCORE_STRONG = 0.50
# 组合加权阈值
PORT_WEAK = 0.20
PORT_NEUTRAL = 0.40

# 低位安全标的 / 趋势极弱动作分支（action_guide 层，不改主分 score_v4）
LOW_POSITION_THRESHOLD = _CFG_LOW_POSITION_THRESHOLD
FACTOR_SLOW_MIN = _CFG_FACTOR_SLOW_MIN
DEFENSIVE_MAX_REDUCTION_RATIO = _CFG_DEFENSIVE_MAX_REDUCTION_RATIO
TREND_WEAK_ACTION_THRESHOLD = _CFG_TREND_WEAK_THRESHOLD


@dataclass(frozen=True)
class DefensiveActionConfig:
    low_position_threshold: float = LOW_POSITION_THRESHOLD
    factor_slow_min: float = FACTOR_SLOW_MIN
    defensive_max_reduction_ratio: float = DEFENSIVE_MAX_REDUCTION_RATIO
    trend_weak_threshold: float = TREND_WEAK_ACTION_THRESHOLD
    allow_one_miss: bool = True


DEFAULT_DEFENSIVE_CONFIG = DefensiveActionConfig()


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None:
        return default
    try:
        x = float(val)
        if np.isnan(x):
            return default
        return x
    except (TypeError, ValueError):  # AUDIT-OK: 类型转换助手，解析失败返回调用方显式传入的 default（默认 None），非伪装正常值
        return default


def _truthy(val: Any) -> bool | None:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    s = str(val).strip().lower()
    if s in {"true", "1", "yes", "y"}:
        return True
    if s in {"false", "0", "no", "n", ""}:
        return False
    return None


def infer_price_position(row: Mapping[str, Any]) -> float | None:
    """价格/估值分位：优先显式列，否则用 pos_stage / ret_60d 粗估。"""
    for key in (
        "price_position",
        "price_pct_52w",
        "price_pct_120d",
        "valuation_pct",
        "pe_pct",
        "ps_pct",
    ):
        v = _safe_float(row.get(key))
        if v is not None:
            return max(0.0, min(1.0, v))

    ps = str(row.get("pos_stage") or "").strip()
    if ps == "pullback_zone":
        return 0.20
    if ps == "high_zone":
        return 0.85

    ret60 = _safe_float(row.get("ret_60d"))
    if ret60 is not None:
        if ret60 <= -0.10:
            return 0.15
        if ret60 <= 0.05:
            return 0.25
        if ret60 >= 0.80:
            return 0.90
        if ret60 >= 0.50:
            return 0.70
    return None


def _serenity_ok(row: Mapping[str, Any]) -> bool | None:
    core = _truthy(row.get("serenity_core_eligible"))
    if core is True:
        return True
    tier = str(row.get("serenity_tier") or "").strip().lower()
    if tier in {"core", "satellite"}:
        return True
    if core is False and tier in {"", "watch", "avoid", "reject"}:
        return False
    code = str(row.get("ts_code") or "")
    if code in CORE_POOL_CODES:
        return True
    return None


def _factor_slow_ok(row: Mapping[str, Any], config: DefensiveActionConfig) -> bool | None:
    slow = _safe_float(row.get("factor_slow"))
    if slow is not None:
        return slow >= config.factor_slow_min
    slow_v2 = _safe_float(row.get("factor_slow_v2"))
    if slow_v2 is not None:
        return slow_v2 >= config.factor_slow_min
    fund = _safe_float(row.get("fundamental_score_v3")) or _safe_float(row.get("fundamental_score"))
    if fund is not None:
        return fund >= 40.0
    return None


def _crowding_ok(row: Mapping[str, Any]) -> bool | None:
    if "crowding_flag" not in row:
        return None
    crowded = _truthy(row.get("crowding_flag"))
    if crowded is None:
        return None
    return not crowded


def is_low_risk_defensive_candidate(
    row: Mapping[str, Any],
    config: DefensiveActionConfig | None = None,
) -> bool:
    """
    低位 + 结构/慢变量较安全的标的。
    字段缺失时不直接判 False；允许 1 项条件略放宽（allow_one_miss）。
    """
    cfg = config or DEFAULT_DEFENSIVE_CONFIG
    checks: list[bool | None] = []

    pp = infer_price_position(row)
    if pp is not None:
        checks.append(pp <= cfg.low_position_threshold)
    else:
        checks.append(None)

    checks.append(_serenity_ok(row))
    checks.append(_factor_slow_ok(row, cfg))
    checks.append(_crowding_ok(row))

    known = [c for c in checks if c is not None]
    if not known:
        return False
    passed = sum(1 for c in known if c)
    if cfg.allow_one_miss:
        return passed >= max(2, len(known) - 1)
    return passed == len(known)


def is_trend_weak_signal(exit_signals: list[str], trend: float | None, config: DefensiveActionConfig | None = None) -> bool:
    cfg = config or DEFAULT_DEFENSIVE_CONFIG
    if trend is not None and trend < cfg.trend_weak_threshold:
        return True
    return any("趋势分项极弱" in s or "趋势分项偏弱" in s for s in exit_signals)


def is_trend_dominant_exit(exit_signals: list[str]) -> bool:
    """趋势走弱为主因，而非高位止盈/过热类信号。"""
    if not exit_signals:
        return False
    profit_like = any(
        any(k in s for k in ("浮盈", "乖离过热", "乖离偏高", "过热"))
        for s in exit_signals
    )
    structure_break = any(
        any(k in s for k in ("深度跌破", "回踩结构极差", "组合技术"))
        for s in exit_signals
    )
    trend_like = any(
        any(k in s for k in ("趋势分项", "中期动量转弱"))
        for s in exit_signals
    )
    return trend_like and not profit_like and not structure_break


def resolve_trend_weak_action(
    row: Mapping[str, Any],
    *,
    exit_signals: list[str],
    severity: str,
    signal_count: int,
    critical: bool,
    pnl: float | None,
    status: str,
    held_action: str,
    allow_add: str,
    config: DefensiveActionConfig | None = None,
) -> tuple[str, str, str, list[str], bool]:
    """
    趋势极弱时的动作分支：低位安全标的 → 防守持有/轻微可减；否则保留原止盈减仓模板。
    返回 (status, held_action, allow_add, extra_notes, defensive_lot_mode)。
    """
    cfg = config or DEFAULT_DEFENSIVE_CONFIG
    trend = _safe_float(row.get("score_trend_60"))
    extra: list[str] = []
    defensive = is_low_risk_defensive_candidate(row, cfg)
    trend_weak = is_trend_weak_signal(exit_signals, trend, cfg)
    trend_dominant = is_trend_dominant_exit(exit_signals)

    if not trend_weak:
        return status, held_action, allow_add, extra, False

    if defensive and trend_dominant:
        pp = infer_price_position(row)
        pp_s = f"{pp:.0%}" if pp is not None else "偏低区"
        trend_s = f"{trend:.3f}" if trend is not None else "—"
        status = "防守持有"
        held_action = "轻微可减"
        allow_add = "否"
        extra.append(
            f"趋势分项暂弱（score_trend_60={trend_s}），但当前处于估值/价格低位（约 {pp_s}）"
            f"且基本面/结构较安全，建议以防守持有为主，可视整体仓位情况轻微减仓，不必强制减到只留 1 手。"
        )
        extra.append("该标的被视为防守仓/观察仓，优先保证底仓稳定性。")
        if str(row.get("macro_regime_flag") or "") == "risk_off":
            extra.append(
                "组合整体需去杠杆时，可按比例从各仓位中减，低位安全标的非优先减仓对象。"
            )
        return status, held_action, allow_add, extra, True

    # 非低位安全：保留原逻辑（含止盈语义）
    if signal_count >= 2 or (severity == "strong" and critical):
        if (pnl or 0) > 0.15 and any(
            k in s for s in exit_signals for k in ("浮盈", "乖离", "过热")
        ):
            status = "止盈减仓"
            held_action = "减仓"
        else:
            status = "防守持有" if (pnl or 0) <= 0 else "止盈减仓"
            held_action = "减仓"
        allow_add = "否"
    elif severity == "strong" or critical or signal_count == 1:
        status = "若走弱则退出" if critical else "防守持有"
        held_action = "收紧止损" if not critical else "减仓"
        allow_add = "否"
        if trend_dominant and (pnl or 0) > 0:
            status = "止盈减仓"
            held_action = "减仓"
    return status, held_action, allow_add, extra, False


def lot_aware_defensive_action_phrase(
    ts_code: str,
    shares: int,
    held_action: str,
    status: str = "",
    *,
    lot_size: int | None = None,
    max_reduction_ratio: float | None = None,
) -> str:
    """
    低位安全标的的手数建议：允许轻微减仓，不出现「强信号减到只留 1 手」。
    科创板最低保留 200 股：持仓=200 时只能全清或不动。
    """
    from lot_guard import board_label, feasible_sell_actions, min_unit

    ratio = max_reduction_ratio if max_reduction_ratio is not None else DEFENSIVE_MAX_REDUCTION_RATIO
    lot = int(lot_size) if lot_size else min_unit(ts_code)
    shares = max(0, int(shares or 0))
    op = (held_action or "").strip()
    st = (status or "").strip()

    if shares <= 0:
        return op or st or "观望"
    if shares <= lot:
        acts = " / ".join(feasible_sell_actions(ts_code, shares))
        return (
            f"继续持有（{board_label(ts_code)}最低{lot}股，本仓{shares}股不可减半）；"
            f"趋势暂弱但属低位安全仓。仅可：{acts}"
        )

    lots = shares // lot
    max_reduce_lots = max(1, int(lots * ratio))
    max_reduce_lots = min(max_reduce_lots, 1)  # 文案：最多减 1 手，非必须
    max_reduce_shares = max_reduce_lots * lot
    remain = shares - max_reduce_shares
    if remain < lot:
        acts = " / ".join(feasible_sell_actions(ts_code, shares))
        return f"持有 {shares} 股。减仓仅可：{acts}"

    if any(k in (op + st) for k in ("轻微", "防守", "观察", "保持", "持有")):
        return (
            f"持有 {shares} 股：趋势暂弱，底仓以防守持有为主；"
            f"若需腾挪仓位，最多减 {max_reduce_shares} 股留 {remain} 股（非必须）"
        )
    return (
        f"持有 {shares} 股：可减 {max_reduce_shares} 股留 {remain} 股（非必须）；"
        f"低位安全仓不建议减至只留最低单位"
    )


class PoolKind(str, Enum):
    CORE = "core"
    TRADE = "trade"


class V3Action(str, Enum):
    FORBID_BUY = "forbid_buy"
    WATCH = "watch"
    SMALL = "small"
    FULL = "full"


ACTION_LABEL_CN: dict[V3Action, str] = {
    V3Action.FORBID_BUY: "禁止新开/退出",
    V3Action.WATCH: "观察/小减",
    V3Action.SMALL: "持有/小仓",
    V3Action.FULL: "可加满",
}

V3_BAND_CN = {
    "weak": "弱区",
    "mid": "中强区",
    "strong": "强区",
}

V3_BAND_TO_LEGACY_GROUP = {"weak": "low", "mid": "mid", "strong": "high"}


def v3_score_band(score: float | None) -> str | None:
    if score is None or (isinstance(score, float) and np.isnan(score)):
        return None
    s = float(score)
    if s <= SCORE_WEAK:
        return "weak"
    if s <= SCORE_STRONG:
        return "mid"
    return "strong"


def guide_to_position_advice(
    guide: V3Guide,
    *,
    delta: str = "",
    distribution_flag: bool = False,
    crowding_flag: bool = False,
) -> tuple[str, str, str, list[str], bool]:
    notes: list[str] = [
        f"V4 {ACTION_LABEL_CN.get(guide.action, guide.action.value)}（score_v4={guide.score:.3f}）",
        guide.note,
    ]
    if delta and delta not in ("维持", "数据不足", "无分"):
        notes.append(f"score 变化：{delta}")
    if distribution_flag:
        notes.append("派发/高位放量标签：谨慎追高")
    if crowding_flag:
        notes.append("拥挤度偏高：不宜追价")

    action = guide.action
    pool = guide.pool
    defensive_lot = False

    if action == V3Action.FORBID_BUY:
        return "若走弱则退出", "减仓", "否", notes, False

    if action == V3Action.WATCH:
        if pool == PoolKind.CORE:
            notes.append("核心池弱区：底仓防守，仅可视情况轻微减仓")
            defensive_lot = True
            return "防守持有", "轻微可减", "否", notes, defensive_lot
        return "观察为主", "停止加仓", "否", notes, False

    if action == V3Action.SMALL:
        if pool == PoolKind.CORE:
            return "继续持有", "保持", "否", notes, False
        return "继续持有", "保持", "仅限小仓试错", notes, False

    if pool == PoolKind.CORE:
        return "继续持有", "可加满", "是", notes, False
    return "继续持有", "保持", "仅限小仓试错", notes, False



@dataclass(frozen=True)
class V3Guide:
    score: float
    pool: PoolKind
    action: V3Action
    position_pct: float
    note: str


@dataclass(frozen=True)
class PortfolioGuide:
    weighted_score: float
    target_exposure: float
    regime: str
    note: str
    macro_regime_flag: str = ""
    trading_regime: str = ""
    raw_target_position: float | None = None
    portfolio_risk_budget_cap: float = 1.0
    macro_capped_target_position: float | None = None
    macro_cap_note: str = "" 


def classify_pool(ts_code: str) -> PoolKind:
    return PoolKind.CORE if str(ts_code) in CORE_POOL_CODES else PoolKind.TRADE


def score_to_guide(
    score: float,
    *,
    pool: PoolKind | None = None,
    ts_code: str | None = None,
) -> V3Guide:
    s = float(score)
    pk = pool or (classify_pool(ts_code) if ts_code else PoolKind.TRADE)

    if pk == PoolKind.CORE:
        if s <= SCORE_WEAK:
            return V3Guide(
                s,
                pk,
                V3Action.WATCH,
                0.15,
                "核心池：仅小幅减仓，不轻易清零",
            )
        if s <= SCORE_STRONG:
            return V3Guide(
                s,
                pk,
                V3Action.SMALL,
                0.50,
                "核心池：持有/可轻微加仓",
            )
        return V3Guide(
            s,
            pk,
            V3Action.FULL,
            1.0,
            "核心池：可加到策略单票上限",
        )

    if s <= SCORE_WEAK:
        return V3Guide(
            s,
            pk,
            V3Action.FORBID_BUY,
            0.0,
            "交易池：禁止新开；已有仓按风控逐步退出",
        )
    if s <= SCORE_STRONG:
        return V3Guide(
            s,
            pk,
            V3Action.WATCH,
            0.25,
            "交易池：小仓试错",
        )
    return V3Guide(
        s,
        pk,
        V3Action.SMALL,
        0.50,
        "交易池：短中期主力信号（仍受持有期/回撤约束）",
    )


def score_delta_guide(
    prev: float | None,
    curr: float,
    *,
    pool: PoolKind = PoolKind.TRADE,
) -> str:
    if prev is None or (isinstance(prev, float) and np.isnan(prev)) or np.isnan(curr):
        return "数据不足"
    if curr >= SCORE_STRONG and prev < SCORE_STRONG - 0.05 and curr > prev:
        return "上穿强区：考虑加仓"
    if prev >= SCORE_STRONG and curr < SCORE_STRONG - 0.05:
        return "离开强区：分批减仓"
    if curr <= SCORE_WEAK:
        if pool == PoolKind.CORE:
            return "进入弱区：核心池小幅减仓"
        return "进入禁止区：止盈/止损"
    if curr > prev + 0.05:
        return "分数抬升：持有"
    if curr < prev - 0.05:
        return "分数走弱：谨慎"
    return "维持"


# paper 反复误选/持仓负贡献标的（action plan 观察/降级，不改主分 score_v4）
PAPER_NEGATIVE_WATCH_CODES: frozenset[str] = frozenset({"603629.SH"})  # 利通电子：paper 负贡献反复出现

HIGH_RET_60_INERTIA_MIN = 0.45
HIGH_RET_60_POOL_Q = 0.75
RET20_WEAK_POOL_Q = 0.50
BIAS_CHASE_THRESHOLD = 0.10


def inertia_chase_flags(
    row: Mapping[str, Any],
    *,
    pool_ret60_q75: float | None = None,
    pool_ret20_q50: float | None = None,
) -> list[str]:
    """高位惯性 / 乖离追高风险标签（对齐 paper 误选归因 high_ret_60_inertia）。"""
    flags: list[str] = []
    ret60 = _safe_float(row.get("ret_60d"))
    ret20 = _safe_float(row.get("ret_20d"))
    bias = _safe_float(row.get("bias_ma20"))

    high60 = False
    if ret60 is not None:
        if pool_ret60_q75 is not None and ret60 >= pool_ret60_q75:
            high60 = True
        elif ret60 >= HIGH_RET_60_INERTIA_MIN:
            high60 = True
    if high60:
        flags.append("high_ret_60_inertia")

    if high60 and ret20 is not None:
        weak20 = ret20 <= (pool_ret20_q50 if pool_ret20_q50 is not None else 0.0)
        if weak20:
            flags.append("inertia_weak_ret20")

    if bias is not None and bias >= BIAS_CHASE_THRESHOLD:
        if high60 or (ret60 is not None and ret60 >= 0.30):
            flags.append("bias_chase_risk")

    if bool(row.get("distribution_flag")):
        flags.append("distribution_flag")

    return flags


def format_inertia_chase_notes(flags: list[str]) -> list[str]:
    notes: list[str] = []
    if "high_ret_60_inertia" in flags:
        notes.append("60日涨幅偏高（惯性区）：不宜追价")
    if "inertia_weak_ret20" in flags:
        notes.append("60日强但20日走弱：典型高位惯性")
    if "bias_chase_risk" in flags:
        notes.append("乖离偏高叠加中期涨幅：追高风险")
    if "distribution_flag" in flags:
        notes.append("派发/高位放量标签：谨慎追高")
    return notes


def weak_week_regime_from_paper(paper_df, window: int = 5) -> dict | None:
    """近 window 日 baseline pick_avg_5d 偏弱 → 弱周 regime 提示。"""
    try:
        import pandas as pd
    except ImportError as exc:
        logging.warning(
            "[SILENT-FAIL] pandas 不可用，弱周 regime 判定直接跳过并返回 None"
            "（与「确无弱周数据」不可区分，下游会当成没有信号）: %s", exc)
        return None
    if paper_df is None or getattr(paper_df, "empty", True):
        return None
    df = paper_df.copy()
    if "reco_date" in df.columns:
        df = df.sort_values("reco_date")
    col = "pick_avg_5d_baseline"
    if col not in df.columns:
        return None
    df = df.dropna(subset=[col])
    if df.empty:
        return None
    sub = df.tail(window)
    if len(sub) < max(2, window // 2):
        return None
    avg5 = float(sub[col].mean())
    hit_col = "pick_hit_5d_baseline"
    hit5 = float(sub[hit_col].mean()) if hit_col in sub.columns and sub[hit_col].notna().any() else None
    if avg5 < 0.0 and (hit5 is None or hit5 < 0.45):
        return {
            "weak": True,
            "window_days": len(sub),
            "avg_pick_5d": avg5,
            "hit_5d": hit5,
            "hint": f"近{len(sub)}日 paper baseline 5日偏弱（均 {avg5 * 100:+.2f}%），宜控仓、少追惯性股",
        }
    return None


def paper_negative_watch_note(ts_code: str) -> str | None:
    code = str(ts_code or "").strip().upper()
    if code in PAPER_NEGATIVE_WATCH_CODES:
        return "paper 负贡献观察名单：宜观察/降级，不追价（利通电子等反复误选）"
    return None


def portfolio_target_exposure(weighted_score: float) -> tuple[float, str]:
    """返回 (目标总仓位比例, 说明)。"""
    m = float(weighted_score)
    if m < PORT_WEAK:
        return 0.40, "目标总仓 30–50%"
    if m < PORT_NEUTRAL:
        return 0.60, "目标总仓 50–70%"
    return 0.80, "目标总仓 70–90%"


def portfolio_regime(mean_score: float) -> str:
    m = float(mean_score)
    if m < PORT_WEAK:
        return "防守：目标总仓 30–50%"
    if m < PORT_NEUTRAL:
        return "中性偏谨慎：目标总仓 50–70%"
    return "适度进攻：目标总仓 70–90%"



def apply_macro_portfolio_cap(
    raw_target_position: float,
    portfolio_risk_budget_cap: float | None,
    *,
    use_cap: bool | None = None,
) -> tuple[float, str]:
    """宏观组合仓位上限 overlay：min(raw, cap)。"""
    raw = float(raw_target_position)
    if use_cap is None:
        try:
            from scoring_config import USE_JUNJUN_MACRO_PORTFOLIO_CAP
            use_cap = bool(USE_JUNJUN_MACRO_PORTFOLIO_CAP)
        except ImportError:
            use_cap = False
    if not use_cap or portfolio_risk_budget_cap is None or (
        isinstance(portfolio_risk_budget_cap, float) and np.isnan(portfolio_risk_budget_cap)
    ):
        return raw, ""
    cap = float(max(0.0, min(1.0, portfolio_risk_budget_cap)))
    capped = min(raw, cap)
    if capped < raw - 1e-6:
        return capped, f"宏观仓位上限 {cap:.0%}（raw {raw:.0%} → capped {capped:.0%}）"
    return raw, ""


def macro_context_from_panel_row(row: dict | None) -> dict:
    """从面板行提取宏观 regime 上下文（同日各股相同）。"""
    if not row:
        return {}
    return {
        "macro_regime_flag": str(row.get("macro_regime_flag") or ""),
        "trading_regime": str(row.get("trading_regime") or ""),
        "portfolio_risk_budget_cap": row.get("portfolio_risk_budget_cap"),
        "reversal_multiplier_macro": row.get("reversal_multiplier_macro"),
        "effective_reversal_multiplier": row.get("effective_reversal_multiplier"),
        "macro_reason_tags": str(row.get("macro_reason_tags") or ""),
    }

def summarize_portfolio(
    rows: list[dict],
    *,
    score_key: str = _CFG_PRIMARY_SCORE_COL,
    weight_key: str = "position_pct",
    macro_context: dict | None = None,
) -> PortfolioGuide | None:
    weighted = 0.0
    wsum = 0.0
    for r in rows:
        sc = r.get(score_key)
        w = float(r.get(weight_key) or 0)
        if sc is None or (isinstance(sc, float) and np.isnan(sc)) or w <= 0:
            continue
        weighted += float(sc) * w
        wsum += w
    if wsum <= 0:
        return None
    mean_sc = weighted / wsum
    raw_target, note = portfolio_target_exposure(mean_sc)
    ctx = macro_context or {}
    cap_val = ctx.get("portfolio_risk_budget_cap")
    capped, cap_note = apply_macro_portfolio_cap(raw_target, cap_val)
    full_note = note
    if cap_note:
        full_note = f"{note}；{cap_note}"
    return PortfolioGuide(
        mean_sc,
        capped,
        portfolio_regime(mean_sc),
        full_note,
        macro_regime_flag=str(ctx.get("macro_regime_flag") or ""),
        trading_regime=str(ctx.get("trading_regime") or ""),
        raw_target_position=raw_target,
        portfolio_risk_budget_cap=float(cap_val) if cap_val is not None and not (
            isinstance(cap_val, float) and np.isnan(cap_val)
        ) else 1.0,
        macro_capped_target_position=capped,
        macro_cap_note=cap_note,
    )


def format_action_log_markdown(
    rows: list[dict],
    *,
    trade_date: str,
    score_col_label: str = _CFG_PRIMARY_SCORE_COL,
    portfolio: PortfolioGuide | None = None,
) -> str:
    lines = [
        f"## V3 持股指引 · {trade_date}",
        "",
        f"- 评分列：`{score_col_label}`（生产入口 = risk_adjusted score_v4）",
    ]
    if portfolio is not None:
        lines.extend(
            [
                f"- 持仓加权 score：**{portfolio.weighted_score:.3f}**",
                f"- 组合 regime：**{portfolio.regime}**",
            ]
        )
        if portfolio.macro_regime_flag or portfolio.trading_regime:
            rev = ""
            if portfolio.raw_target_position is not None:
                lines.append(
                    f"- 宏观：**{portfolio.macro_regime_flag}** / **{portfolio.trading_regime}**"
                    f" | raw 目标仓 **{portfolio.raw_target_position:.0%}**"
                    f" | cap **{portfolio.portfolio_risk_budget_cap:.0%}**"
                    f" | 宏观封顶后 **{portfolio.macro_capped_target_position:.0%}**"
                )
            else:
                lines.append(
                    f"- 宏观：**{portfolio.macro_regime_flag}** / **{portfolio.trading_regime}**"
                )
        lines.append(
            f"- 目标总仓：**{portfolio.target_exposure:.0%}**（{portfolio.note}）"
        )
    lines.extend(
        [
            "",
            "| 代码 | 名称 | 池 | 仓位% | score | 动作 | 目标仓% | 变化 | 说明 |",
            "|---|---|---|---:|---:|---|---:|---|---|",
        ]
    )
    for r in rows:
        sc = r.get(score_col_label)
        sc_s = f"{float(sc):.3f}" if sc is not None and not (isinstance(sc, float) and np.isnan(sc)) else "—"
        act = r.get("action_label") or r.get("action") or "—"
        tgt = r.get("target_position_pct")
        tgt_s = f"{float(tgt):.0%}" if tgt not in (None, "", "—") and pd_notna(tgt) else "—"
        lines.append(
            f"| {r.get('ts_code', '')} | {r.get('name', '')} | {r.get('pool', '')} | "
            f"{float(r.get('position_pct') or 0):.2f} | {sc_s} | {act} | {tgt_s} | "
            f"{r.get('delta_guide', '')} | {r.get('note', '')} |"
        )
    return "\n".join(lines)


def pd_notna(v) -> bool:
    try:
        import pandas as pd

        return bool(pd.notna(v))
    except Exception as exc:
        logging.warning(
            "[SILENT-FAIL] pandas 不可用，pd_notna 退化为 `v is not None`"
            "（NaN 会被误判成有效值，下游过滤会放行脏数据）: %s", exc)
        return v is not None
