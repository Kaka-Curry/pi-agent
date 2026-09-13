# -*- coding: utf-8 -*-
"""A/B/C 并存执行合同。不写回 score_v3。

A 弹性：周一换成上周五 eligible 发出，等权、少否决。
B 形态：缩量回踩 / 浪前 v2 → 14:30 一手。升势放量 audit-only，不自动进计划。
C 复利：2–3 只，不因日榜卖；卖因仅 MA20 / 成本−10% / 逻辑坏 / 灾难。
过第三门（v2+连入≥3）当周可晋 C；不挤已有 C。普通 B 仍满 4 周才晋。

9/7 仍认 monday_e_plan；本规则 live_from 起才约束新一周。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from lot_guard import min_unit

ROOT = Path(__file__).resolve().parent
SLEEVES_PATH = ROOT / "data" / "execution_abc_sleeves.json"

EXECUTION_ABC_VERSION = "abc-1"
ABC_LIVE_FROM = "20260914"

ROLE_A = "elastic"
ROLE_B = "setup"
ROLE_C = "core"

AGGRESSIVE_WEIGHT = {ROLE_C: 0.45, ROLE_A: 0.40, ROLE_B: 0.15}
STABLE_WEIGHT = {ROLE_C: 0.30, ROLE_A: 0.40, ROLE_B: 0.30}

CORE_MAX_NAMES = 3
ELASTIC_MAX_NAMES = 4
SETUP_MAX_NAMES = 2
PROMOTE_SETUP_WEEKS = 4

CORE_SELL = frozenset({"ma20_close", "cost_minus_10", "logic_break", "disaster"})
ELASTIC_SELL = CORE_SELL | {"not_in_friday_eligible"}
SETUP_SELL = CORE_SELL | {"setup_failed", "held_expired"}

A_MONDAY_VETO_ONLY = frozenset({
    "limit_up",
    "lot_guard",
    "stable_star_board",
    "buyback_cooldown",
    "high_vol_r7_lt_0",
})


def _yyyymmdd(s: str | None) -> str:
    return "" if not s else str(s).replace("-", "")[:8]


def abc_is_live(asof: str | None) -> bool:
    d = _yyyymmdd(asof)
    return bool(d) and d >= ABC_LIVE_FROM


def sleeve_weights(book: str) -> dict[str, float]:
    if book == "stable":
        return dict(STABLE_WEIGHT)
    return dict(AGGRESSIVE_WEIGHT)


def may_sell(*, role: str, reason: str) -> bool:
    r = str(role or ROLE_A)
    why = str(reason or "")
    if r == ROLE_C:
        return why in CORE_SELL
    if r == ROLE_B:
        return why in SETUP_SELL
    return why in ELASTIC_SELL


def assign_open_role(*, in_emit: bool, has_setup: bool, hard_gate: bool = False) -> str:
    """第三门当周进 C。A∩B 优先进弹性。只形态进 B。只在榜进 A。"""
    if hard_gate:
        return ROLE_C
    if has_setup and in_emit:
        return ROLE_A
    if has_setup:
        return ROLE_B
    if in_emit:
        return ROLE_A
    return ""


def monday_a_veto_allowed(reason: str) -> bool:
    return str(reason or "") in A_MONDAY_VETO_ONLY


def may_promote_setup_to_core(
    *,
    held_weeks: int,
    sell_reason: str | None,
    hard_gate: bool = False,
) -> bool:
    if sell_reason:
        return False
    if hard_gate:
        return True
    return int(held_weeks or 0) >= PROMOTE_SETUP_WEEKS


def core_notional_cap(book: str, capital: float) -> float:
    return float(capital) * sleeve_weights(book)[ROLE_C] / CORE_MAX_NAMES


def core_open_shares(ts_code: str, lot_notional: float, cap: float) -> tuple[int, float]:
    """C 单票：袖仓/3 向下取整手数，至少一手。一手都装不下则 0。"""
    unit = min_unit(ts_code)
    lot = float(lot_notional or 0)
    if lot <= 0 or cap + 1e-9 < lot:
        return 0, 0.0
    n_lots = max(1, int(cap // lot))
    return unit * n_lots, lot * n_lots


def load_sleeves(path: Path | None = None) -> dict[str, Any]:
    p = path or SLEEVES_PATH
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def sleeve_codes(sleeves: dict[str, Any], book: str, role: str) -> list[str]:
    rows = ((sleeves.get(book) or {}).get(role)) or []
    out: list[str] = []
    for row in rows:
        code = str(row.get("ts_code") or "").strip()
        if code and code not in out:
            out.append(code)
    return out


def contract_payload(asof: str | None = None) -> dict[str, Any]:
    sleeves = load_sleeves()
    return {
        "execution_contract": "EXECUTION_ABC",
        "abc_version": EXECUTION_ABC_VERSION,
        "abc_live_from": ABC_LIVE_FROM,
        "abc_is_live": abc_is_live(asof),
        "writes_main_chain": False,
        "aggressive_weight": AGGRESSIVE_WEIGHT,
        "stable_weight": STABLE_WEIGHT,
        "sleeves": sleeves,
        "note": (
            "9/7 买卖仍只认 monday_e_plan。"
            "9/14 起：C 不因日榜卖；过第三门当周可晋 C，不挤已有 C；"
            "A 只换弹性空位；B 形态可周中开。"
        ),
    }
