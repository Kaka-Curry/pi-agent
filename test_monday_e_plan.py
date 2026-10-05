# -*- coding: utf-8 -*-
"""周一 E 执行缝：名单统一、过密豁免、长飞止损、涨停不补。"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from monday_e_plan import (
    cost_stop_hit,
    is_limit_up,
    is_monday_e_window,
    overtrade_blocks_monday_e,
    planned_new_open_codes,
    production_emit_codes,
)


def test_cost_stop_hit_at_minus_10():
    assert cost_stop_hit(cost=415.2, last=370.0) is True
    assert cost_stop_hit(cost=415.2, last=378.8) is False


def test_limit_up_cyb_20():
    assert is_limit_up("300803.SZ", 0.20) is True
    assert is_limit_up("300803.SZ", 0.199) is False
    assert is_limit_up("002980.SZ", 0.10) is True
    assert is_limit_up("002980.SZ", 0.09) is False


def test_friday_asof_is_monday_e_window():
    assert is_monday_e_window("20260904") is True
    assert is_monday_e_window("20260903") is False
    assert is_monday_e_window("20260907") is True


def test_overtrade_does_not_block_monday_e():
    assert overtrade_blocks_monday_e(n_fill_days=2, asof="20260904") is False
    assert overtrade_blocks_monday_e(n_fill_days=2, asof="20260903") is True
    assert overtrade_blocks_monday_e(n_fill_days=1, asof="20260903") is False


def test_planned_opens_include_compass_and_mindray():
    codes = planned_new_open_codes(
        {
            "aggressive": {"open": [{"ts_code": "300803.SZ"}]},
            "stable": {"open": [{"ts_code": "300760.SZ"}, {"ts_code": "300803.SZ"}]},
        }
    )
    assert codes == ["300803.SZ", "300760.SZ"]


def test_abc_metadata_does_not_change_planned_opens():
    from monday_e_plan import build_plan

    ov = {
        "asof": "20260904",
        "exec_date": "20260907",
        "aggressive": {"open": [{"ts_code": "688807.SH"}]},
        "stable": {"open": [{"ts_code": "300760.SZ"}, {"ts_code": "300803.SZ"}]},
    }
    emit = pd.DataFrame([{"ts_code": "002980.SZ", "name": "华盛昌", "score_v3": 0.5}])
    plan = build_plan(asof="20260904", emit=emit, overrides=ov)
    assert plan["planned_new_opens"] == ["688807.SH", "300760.SZ", "300803.SZ"]
    assert plan["abc"]["abc_is_live"] is False


def test_max_return_overrides_drop_compass():
    from monday_e_plan import build_plan, load_overrides

    # 用归档的 20260904 计划（固定快照）；不要读实时 monday_e_overrides.json（每周更新会导致断言过期）
    ov = load_overrides(
        Path(__file__).resolve().parent / "tests" / "fixtures" / "monday_e_overrides_20260907.json"
    )
    plan = build_plan(asof="20260904", overrides=ov)
    assert plan["planned_new_opens"] == ["688807.SH", "688167.SH", "601869.SH", "300760.SZ"]
    assert "300803.SZ" in plan["do_not_open"]
    assert "300857.SZ" in {r["ts_code"] for r in plan["planned"]["aggressive"]["sell"]}
    assert "688195.SH" in {r["ts_code"] for r in plan["planned"]["aggressive"]["sell"]}


def test_chase_veto_strips_emit_first_from_open():
    from monday_e_plan import build_plan

    ov = {
        "asof": "20260911",
        "exec_date": "20260914",
        "aggressive": {"open": [{"ts_code": "002980.SZ", "name": "华盛昌", "role": "elastic"}]},
        "stable": {"open": []},
        "do_not_open": [],
    }
    emit = pd.DataFrame([{"ts_code": "002980.SZ", "name": "华盛昌", "score_v3": 0.9}])
    plan = build_plan(
        asof="20260911",
        emit=emit,
        overrides=ov,
        chase_codes=["002980.SZ"],
        b_candidates=[{"ts_code": "002980.SZ", "name": "华盛昌", "kind": "lead", "score": 0.9}],
        held_codes=set(),
    )
    assert "002980.SZ" not in plan["planned_new_opens"]
    assert "002980.SZ" in plan["do_not_open"]
    assert plan["chase_stripped"][0]["ts_code"] == "002980.SZ"


def test_b_fill_live_takes_lead_and_prewave_not_accel():
    from monday_e_plan import build_plan

    ov = {
        "asof": "20260911",
        "exec_date": "20260914",
        "aggressive": {"open": [], "keep": [], "sell": []},
        "stable": {"open": [], "keep": [], "sell": []},
        "do_not_open": [],
    }
    emit = pd.DataFrame([{"ts_code": "688807.SH", "name": "优迅", "score_v3": 0.6}])
    plan = build_plan(
        asof="20260911",
        emit=emit,
        overrides=ov,
        chase_codes=[],
        b_candidates=[
            {"ts_code": "688416.SH", "name": "恒烁", "kind": "hard", "score": 0.46},
            {"ts_code": "600330.SH", "name": "天通", "kind": "lead", "score": 0.45},
            {"ts_code": "301312.SZ", "name": "智立方", "kind": "lead", "score": 0.49},
            {"ts_code": "300139.SZ", "name": "晓程", "kind": "lead", "score": 0.42},
            {"ts_code": "688205.SH", "name": "德科立", "kind": "accel", "score": 0.99},
        ],
        held_codes=set(),
    )
    agg = [r["ts_code"] for r in plan["planned"]["aggressive"]["open"]]
    stb = [r["ts_code"] for r in plan["planned"]["stable"]["open"]]
    assert agg == ["688416.SH", "301312.SZ"]
    assert "600330.SH" in stb
    assert "688205.SH" not in plan["planned_new_opens"]
    assert plan["b_fill"]["live"] is True


def test_b_fill_off_before_live_date():
    from monday_e_plan import build_plan

    ov = {
        "asof": "20260904",
        "exec_date": "20260907",
        "aggressive": {"open": [{"ts_code": "688807.SH"}]},
        "stable": {"open": []},
    }
    plan = build_plan(
        asof="20260904",
        emit=pd.DataFrame([{"ts_code": "688807.SH", "name": "优迅", "score_v3": 0.6}]),
        overrides=ov,
        chase_codes=[],
        b_candidates=[{"ts_code": "600330.SH", "name": "天通", "kind": "lead", "score": 0.5}],
        held_codes=set(),
    )
    assert plan["planned_new_opens"] == ["688807.SH"]
    assert plan["b_fill"]["live"] is False
    assert plan["b_fill"]["added"] == []


def test_quality_hard_needs_score_or_eligible():
    from monday_b_fill import collect_hard_now_opens, hard_now_is_live, is_quality_hard

    assert is_quality_hard({"kind": "hard", "score": 0.62}) is True
    assert is_quality_hard({"hard": True, "eligible": True, "score": 0.22}) is True
    assert is_quality_hard({"kind": "hard", "score": 0.22}) is False
    assert is_quality_hard({"kind": "prewave", "score": 0.76}) is False
    assert is_quality_hard({"kind": "accel", "hard": True, "score": 0.99}) is False
    assert hard_now_is_live("20260909") is True
    assert hard_now_is_live("20260908") is False
    opens = collect_hard_now_opens(
        {
            "aggressive": [],
            "stable": [{"ts_code": "003009.SZ", "name": "中天", "hard": True, "shares": 100, "score_v3": 0.60}],
        },
        {
            "aggressive": [{"ts_code": "300408.SZ", "name": "三环", "hard": True, "eligible": True, "shares": 100}],
            "stable": [{"ts_code": "002384.SZ", "name": "东山", "hard": False, "score": 0.60}],
        },
        scores={"003009.SZ": 0.60, "300408.SZ": 0.62, "002384.SZ": 0.60},
        eligible={"300408.SZ"},
    )
    assert [r["ts_code"] for r in opens] == ["300408.SZ", "003009.SZ"]


def test_monthly_screen_rules_and_mode_clears_opens():
    from monthly_screen import HIGH_SCORE_SLICE_QUANTILE, holding_action, ma20_state
    from monday_e_plan import build_plan

    assert HIGH_SCORE_SLICE_QUANTILE is None
    assert ma20_state(10, 11, 10, 11) == "below_two"
    assert ma20_state(12, 11, 10, 11) == "watch_one"
    assert holding_action(ma_state="watch_one", pnl=-0.05)[0] == "hold"
    assert holding_action(ma_state="below_two", pnl=-0.02)[0] == "sell"
    assert holding_action(ma_state="above", pnl=-0.10)[0] == "sell"
    assert holding_action(ma_state="missing", pnl=-0.05)[0] == "hold"

    ov = {
        "asof": "20260904",
        "exec_date": "20260907",
        "aggressive": {
            "open": [{"ts_code": "688807.SH"}],
            "sell": [{"ts_code": "300857.SZ", "reason": "stale"}],
        },
        "stable": {"open": [{"ts_code": "300760.SZ"}]},
    }
    screen = {
        "signal_date": "20260930",
        "prev_date": "20260929",
        "high_score_slice_quantile": None,
        "score_used_as_rank": False,
        "pass_count": 3,
        "universe_count": 5,
        "holdings": [{
            "book": "aggressive",
            "ts_code": "002916.SZ",
            "name": "深南电路",
            "shares": 100,
            "action": "sell",
            "reasons": ["连续两个交易日收盘<MA20"],
        }],
        "sells": [{
            "book": "aggressive",
            "ts_code": "002916.SZ",
            "name": "深南电路",
            "shares": 100,
            "action": "sell",
            "reasons": ["连续两个交易日收盘<MA20"],
        }],
    }
    plan = build_plan(
        asof="20260904",
        emit=pd.DataFrame([{"ts_code": "002980.SZ", "name": "华盛昌", "score_v3": 0.5}]),
        overrides=ov,
        selection_mode="monthly_screen",
        monthly_screen=screen,
    )
    assert plan["planned_new_opens"] == []
    assert plan["planned"]["aggressive"]["open"] == []
    assert plan["planned"]["aggressive"]["sell"][0]["ts_code"] == "002916.SZ"
    assert plan["planned"]["aggressive"]["sell"][0]["source"] == "monthly_screen"
    assert "300857.SZ" in {r["ts_code"] for r in plan["suppressed_stale_sells"]}
    assert plan["monthly_screen"]["high_score_slice_quantile"] is None
    assert plan["score_used_as_rank"] is False


def test_production_emit_prefers_top10_order():
    codes = production_emit_codes(
        [
            {"ts_code": "002980.SZ"},
            {"ts_code": "688167.SH"},
            {"ts_code": "300776.SZ"},
        ]
    )
    assert codes == ["002980.SZ", "688167.SH", "300776.SZ"]
