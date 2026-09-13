# -*- coding: utf-8 -*-
"""A/B/C 袖仓冲突规则。"""
from __future__ import annotations

from execution_abc import (
    ABC_LIVE_FROM,
    AGGRESSIVE_WEIGHT,
    ROLE_A,
    ROLE_B,
    ROLE_C,
    STABLE_WEIGHT,
    abc_is_live,
    assign_open_role,
    core_notional_cap,
    core_open_shares,
    may_promote_setup_to_core,
    may_sell,
    monday_a_veto_allowed,
    sleeve_weights,
)


def test_weights_sum_to_one():
    assert abs(sum(AGGRESSIVE_WEIGHT.values()) - 1.0) < 1e-9
    assert abs(sum(STABLE_WEIGHT.values()) - 1.0) < 1e-9
    assert sleeve_weights("stable") == STABLE_WEIGHT


def test_core_not_sold_for_missing_top():
    assert may_sell(role=ROLE_C, reason="not_in_friday_eligible") is False
    assert may_sell(role=ROLE_C, reason="ma20_close") is True
    assert may_sell(role=ROLE_C, reason="cost_minus_10") is True


def test_elastic_sold_when_off_friday_list():
    assert may_sell(role=ROLE_A, reason="not_in_friday_eligible") is True
    assert may_sell(role=ROLE_B, reason="not_in_friday_eligible") is False
    assert may_sell(role=ROLE_B, reason="setup_failed") is True


def test_open_role_prefers_emit_and_setup_as_elastic():
    assert assign_open_role(in_emit=True, has_setup=True) == ROLE_A
    assert assign_open_role(in_emit=False, has_setup=True) == ROLE_B
    assert assign_open_role(in_emit=True, has_setup=False) == ROLE_A
    assert assign_open_role(in_emit=False, has_setup=False) == ""


def test_monday_a_veto_is_narrow():
    assert monday_a_veto_allowed("limit_up") is True
    assert monday_a_veto_allowed("uw_veto") is False
    assert monday_a_veto_allowed("chase") is False


def test_promote_setup_after_four_weeks():
    assert may_promote_setup_to_core(held_weeks=3, sell_reason=None) is False
    assert may_promote_setup_to_core(held_weeks=4, sell_reason=None) is True
    assert may_promote_setup_to_core(held_weeks=8, sell_reason="logic_break") is False


def test_hard_gate_promotes_same_week():
    assert may_promote_setup_to_core(held_weeks=0, sell_reason=None, hard_gate=True) is True
    assert may_promote_setup_to_core(held_weeks=0, sell_reason=None, hard_gate=False) is False
    assert may_promote_setup_to_core(held_weeks=0, sell_reason="logic_break", hard_gate=True) is False
    assert assign_open_role(in_emit=False, has_setup=True, hard_gate=True) == ROLE_C
    assert assign_open_role(in_emit=True, has_setup=True, hard_gate=True) == ROLE_C
    assert assign_open_role(in_emit=True, has_setup=True, hard_gate=False) == ROLE_A


def test_core_open_shares_uses_c_cap():
    cap = core_notional_cap("aggressive", 350000.0)
    assert abs(cap - 52500.0) < 1e-6
    shares, notional = core_open_shares("688416.SH", 14182.0, cap)
    assert shares == 600
    assert abs(notional - 42546.0) < 1e-6
    assert core_open_shares("688627.SH", 88000.0, cap) == (0, 0.0)


def test_abc_not_live_on_monday_0907():
    assert abc_is_live("20260907") is False
    assert abc_is_live(ABC_LIVE_FROM) is True
    assert abc_is_live("2026-09-14") is True
