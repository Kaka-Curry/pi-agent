# -*- coding: utf-8 -*-
"""v3.6：上涨前 / 洗盘 / 涨停次日。"""
from __future__ import annotations

import pandas as pd

from scoring_config import (
    SCORE_PIPELINE_VERSION,
    V3_LEAD_CHASE_PENALTY,
    V3_LEAD_SETUP_BONUS,
    V3_LEAD_WASHOUT_BONUS,
    V3_W_FACTOR,
    V3_W_LAUNCH,
    V3_W_REVERSAL,
    V3_W_VOLUME_RHYTHM,
)
from feedback.accel_setup_buys import _action
from feedback.prewave_setup_buys import diagnose_b, pack_b_seats, pack_c_seats, sort_b_candidates
from v3_lead_overlay import apply_lead_overlay, is_limit_up_ret


def _panel() -> pd.DataFrame:
    days = pd.bdate_range("2026-08-20", periods=12)
    close = [90, 92, 95, 98, 102, 100, 98, 96, 94, 93, 102.3, 103.0]
    rows = []
    prev = close[0]
    for i, (d, c) in enumerate(zip(days, close)):
        rows.append(
            {
                "ts_code": "002980.SZ",
                "trade_date": d,
                "close": c,
                "ret_1d": c / prev - 1.0,
                "vol": 40000 if i >= 7 else 90000,
            }
        )
        prev = c
    return pd.DataFrame(rows)


def test_accel_buy_action_board_rules():
    assert _action("688205.SH", set()) == "浪中 · audit-only，不进计划（稳健禁 688）"
    assert _action("688167.SH", {"688167.SH"}) == "已持有，不加"
    assert _action("300139.SZ", set()) == "浪中 · audit-only，不进计划"


def test_pipeline_is_v36():
    assert SCORE_PIPELINE_VERSION == "v3.7"
    assert V3_W_FACTOR == 0.00
    assert V3_W_LAUNCH == 0.45
    assert V3_W_REVERSAL == 0.15
    assert V3_W_VOLUME_RHYTHM == 0.40


def test_main_board_limit_up():
    assert is_limit_up_ret("002980.SZ", 0.10) is True
    assert is_limit_up_ret("002980.SZ", 0.06) is False


def test_chase_after_limit_up_penalized():
    prices = _panel()
    as_of = prices["trade_date"].iloc[-1]
    snap = pd.DataFrame(
        [
            {
                "ts_code": "002980.SZ",
                "name": "华盛昌",
                "score_v3": 0.72,
                "ret_1d": 0.006,
                "ret_20d": 0.27,
                "bias_ma20": 0.11,
                "close": 103.0,
            }
        ]
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=True)
    assert bool(out.iloc[0]["v3_lead_chase"]) is True
    assert float(out.iloc[0]["v3_lead_adj"]) == -float(V3_LEAD_CHASE_PENALTY)
    assert abs(float(out.iloc[0]["score_v3"]) - 0.62) < 1e-9


def test_pullback_before_limit_up_bonus():
    prices = _panel()
    as_of = prices["trade_date"].iloc[-3]
    day = prices.loc[prices["trade_date"] == as_of].iloc[0]
    snap = pd.DataFrame(
        [
            {
                "ts_code": "002980.SZ",
                "name": "华盛昌",
                "score_v3": 0.51,
                "ret_1d": float(day["ret_1d"]),
                "ret_20d": 0.27,
                "bias_ma20": 0.03,
                "close": float(day["close"]),
            }
        ]
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=True)
    assert bool(out.iloc[0]["v3_lead_setup"]) is True
    assert float(out.iloc[0]["v3_lead_adj"]) == float(V3_LEAD_SETUP_BONUS)
    assert abs(float(out.iloc[0]["score_v3"]) - (0.51 + float(V3_LEAD_SETUP_BONUS))) < 1e-9


def test_chase_undoes_rebound_boost():
    prices = _panel()
    as_of = prices["trade_date"].iloc[-1]
    snap = pd.DataFrame(
        [
            {
                "ts_code": "002980.SZ",
                "name": "华盛昌",
                "score_v3": 0.72,
                "ret_1d": 0.006,
                "ret_20d": 0.27,
                "bias_ma20": 0.11,
                "close": 103.0,
                "rebound_priority_boost": 0.05,
            }
        ]
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=True)
    assert bool(out.iloc[0]["v3_lead_chase"]) is True
    assert abs(float(out.iloc[0]["v3_lead_adj"]) - (-0.15)) < 1e-9


def _accel_panel() -> pd.DataFrame:
    """20 日爬升，末日创新高且放量收阳。"""
    days = pd.bdate_range("2026-08-03", periods=20)
    close = [80.0 + i * 1.2 for i in range(19)] + [104.0]
    rows = []
    prev = close[0]
    for i, (d, c) in enumerate(zip(days, close)):
        rows.append(
            {
                "ts_code": "002938.SZ",
                "trade_date": d,
                "close": c,
                "ret_1d": c / prev - 1.0,
                "vol": 150000 if i == 19 else 80000,
            }
        )
        prev = c
    return pd.DataFrame(rows)


def test_accel_setup_tags_without_touching_score():
    prices = _accel_panel()
    as_of = prices["trade_date"].iloc[-1]
    day = prices.loc[prices["trade_date"] == as_of].iloc[0]
    snap = pd.DataFrame(
        [
            {
                "ts_code": "002938.SZ",
                "name": "鹏鼎控股",
                "score_v3": 0.55,
                "ret_1d": float(day["ret_1d"]),
                "ret_20d": 0.22,
                "bias_ma20": 0.09,
                "close": float(day["close"]),
            }
        ]
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=False)
    assert out.iloc[0]["v3_accel_setup"] is True or bool(out.iloc[0]["v3_accel_setup"]) is True
    assert pd.notna(out.iloc[0]["v3_accel_setup"])
    assert bool(out.iloc[0]["v3_lead_setup"]) is False
    assert bool(out.iloc[0]["v3_lead_chase"]) is False
    assert float(out.iloc[0]["v3_lead_adj"]) == 0.0
    assert abs(float(out.iloc[0]["score_v3"]) - 0.55) < 1e-9


def test_tag_flags_survive_nonzero_index():
    prices = _accel_panel()
    as_of = prices["trade_date"].iloc[-1]
    day = prices.loc[prices["trade_date"] == as_of].iloc[0]
    snap = pd.DataFrame(
        [
            {
                "ts_code": "000001.SZ",
                "name": "dummy",
                "score_v3": 0.10,
                "ret_1d": 0.0,
                "ret_20d": 0.0,
                "bias_ma20": 0.0,
                "close": 10.0,
            },
            {
                "ts_code": "002938.SZ",
                "name": "鹏鼎控股",
                "score_v3": 0.55,
                "ret_1d": float(day["ret_1d"]),
                "ret_20d": 0.22,
                "bias_ma20": 0.09,
                "close": float(day["close"]),
            },
        ],
        index=[3, 88],
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=False)
    assert list(out.index) == [3, 88]
    assert bool(out.loc[3, "v3_accel_setup"]) is False
    assert pd.notna(out.loc[88, "v3_accel_setup"])
    assert bool(out.loc[88, "v3_accel_setup"]) is True
    assert float(out.loc[3, "v3_lead_adj"]) == 0.0
    assert float(out.loc[88, "v3_lead_adj"]) == 0.0
    assert abs(float(out.loc[88, "score_v3"]) - 0.55) < 1e-9


def test_accel_setup_excludes_limit_up_chase():
    prices = _accel_panel()
    prices = prices.copy()
    prices.loc[prices.index[-2], "ret_1d"] = 0.10
    as_of = prices["trade_date"].iloc[-1]
    snap = pd.DataFrame(
        [
            {
                "ts_code": "002938.SZ",
                "name": "鹏鼎控股",
                "score_v3": 0.55,
                "ret_1d": 0.012,
                "ret_20d": 0.22,
                "bias_ma20": 0.09,
                "close": 104.0,
            }
        ]
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=False)
    assert bool(out.iloc[0]["v3_lead_chase"]) is True
    assert bool(out.iloc[0]["v3_accel_setup"]) is False
    assert float(out.iloc[0]["score_v3"]) < 0.55


def test_washout_allows_limit_down_without_reversal():
    days = pd.bdate_range("2026-07-10", periods=25)
    close = [100.0] * 5 + [90, 85, 80, 75, 70, 68, 66, 64, 63.5]
    close = [100.0] * (25 - len(close)) + close
    rows = []
    prev = close[0]
    for d, c in zip(days, close):
        rows.append(
            {
                "ts_code": "002980.SZ",
                "trade_date": d,
                "close": c,
                "ret_1d": c / prev - 1.0,
                "vol": 40000,
            }
        )
        prev = c
    prices = pd.DataFrame(rows)
    as_of = prices["trade_date"].iloc[-1]
    snap = pd.DataFrame(
        [
            {
                "ts_code": "002980.SZ",
                "name": "华盛昌",
                "score_v3": 0.27,
                "score_v3_reversal": 0.20,
                "ret_1d": -0.10,
                "ret_5d": -0.25,
                "ret_20d": -0.37,
                "bias_ma20": -0.12,
                "close": 63.5,
            }
        ]
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=True)
    assert bool(out.iloc[0]["v3_washout_setup"]) is True
    assert abs(float(out.iloc[0]["v3_lead_adj"]) - float(V3_LEAD_WASHOUT_BONUS)) < 1e-9


def _prewave_panel(*, with_lg: bool = True, lg_from: int = 77):
    days = pd.bdate_range("2026-04-01", periods=80)
    rows = []
    c = 100.0
    for i, d in enumerate(days):
        if i < 50:
            c *= 0.993
        elif i < 70:
            c *= 1.0005
        else:
            c *= 0.996
        vol = 18000.0 if i == 79 else (25000.0 if i >= 60 else 80000.0)
        inflow = with_lg and i >= lg_from
        rows.append(
            {
                "ts_code": "002980.SZ",
                "trade_date": d,
                "close": c,
                "high": c * 1.01,
                "vol": vol,
                "buy_lg_amount": 200.0 if inflow else 40.0,
                "sell_lg_amount": 50.0 if inflow else 80.0,
            }
        )
    prices = pd.DataFrame(rows)
    prices["ret_1d"] = prices.groupby("ts_code")["close"].pct_change(1).fillna(0.0)
    return prices


def test_prewave_setup_tags_without_touching_score():
    prices = _prewave_panel()
    as_of = prices["trade_date"].iloc[-1]
    last = prices.iloc[-1]
    close20 = float(prices["close"].iloc[-21])
    snap = pd.DataFrame(
        [
            {
                "ts_code": "002980.SZ",
                "name": "华盛昌",
                "score_v3": 0.40,
                "ret_1d": float(last["ret_1d"]),
                "ret_5d": 0.01,
                "ret_20d": float(last["close"]) / close20 - 1.0,
                "bias_ma20": 0.0,
                "close": float(last["close"]),
            }
        ]
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=False)
    assert bool(out.iloc[0]["v3_prewave_setup"]) is True
    assert bool(out.iloc[0]["v3_prewave_hard"]) is True
    assert int(out.iloc[0]["lg_consec"]) >= 3
    assert bool(out.iloc[0]["v3_lead_setup"]) is False
    assert bool(out.iloc[0]["v3_accel_setup"]) is False
    assert float(out.iloc[0]["v3_lead_adj"]) == 0.0
    assert abs(float(out.iloc[0]["score_v3"]) - 0.40) < 1e-9


def test_prewave_false_if_already_in_wave():
    prices = _prewave_panel()
    as_of = prices["trade_date"].iloc[-1]
    last = prices.iloc[-1]
    snap = pd.DataFrame(
        [
            {
                "ts_code": "002980.SZ",
                "name": "华盛昌",
                "score_v3": 0.40,
                "ret_1d": float(last["ret_1d"]),
                "ret_5d": 0.01,
                "ret_20d": 0.12,
                "bias_ma20": 0.0,
                "close": float(last["close"]),
            }
        ]
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=False)
    assert bool(out.iloc[0]["v3_prewave_setup"]) is False


def test_prewave_false_without_large_order_inflow():
    prices = _prewave_panel(with_lg=False)
    as_of = prices["trade_date"].iloc[-1]
    last = prices.iloc[-1]
    close20 = float(prices["close"].iloc[-21])
    snap = pd.DataFrame(
        [
            {
                "ts_code": "002980.SZ",
                "name": "华盛昌",
                "score_v3": 0.40,
                "ret_1d": float(last["ret_1d"]),
                "ret_5d": 0.01,
                "ret_20d": float(last["close"]) / close20 - 1.0,
                "bias_ma20": 0.0,
                "close": float(last["close"]),
            }
        ]
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=False)
    assert bool(out.iloc[0]["v3_prewave_setup"]) is False
    assert bool(out.iloc[0]["v3_prewave_hard"]) is False
    assert abs(float(out.iloc[0]["score_v3"]) - 0.40) < 1e-9


def test_prewave_hard_false_if_streak_broken():
    prices = _prewave_panel()
    prices.loc[prices.index[-3], "buy_lg_amount"] = 40.0
    prices.loc[prices.index[-3], "sell_lg_amount"] = 80.0
    as_of = prices["trade_date"].iloc[-1]
    last = prices.iloc[-1]
    close20 = float(prices["close"].iloc[-21])
    snap = pd.DataFrame(
        [
            {
                "ts_code": "002980.SZ",
                "name": "华盛昌",
                "score_v3": 0.40,
                "ret_1d": float(last["ret_1d"]),
                "ret_5d": 0.01,
                "ret_20d": float(last["close"]) / close20 - 1.0,
                "bias_ma20": 0.0,
                "close": float(last["close"]),
            }
        ]
    )
    out = apply_lead_overlay(snap, prices, as_of, rerank=False)
    assert bool(out.iloc[0]["v3_prewave_setup"]) is True
    assert bool(out.iloc[0]["v3_prewave_hard"]) is False
    assert int(out.iloc[0]["lg_consec"]) == 2
    assert abs(float(out.iloc[0]["score_v3"]) - 0.40) < 1e-9


def test_b_seat_gates():
    empty: set[str] = set()
    assert diagnose_b(
        "002130.SZ", book="aggressive", lot_notional=2000, budget=50000,
        monday=empty, sells=empty, banned=empty, buyback=empty, held=empty,
    ) == (True, "ok")
    assert diagnose_b(
        "688183.SH", book="stable", lot_notional=2000, budget=50000,
        monday=empty, sells=empty, banned=empty, buyback=empty, held=empty,
    ) == (False, "stable_star_board")
    assert diagnose_b(
        "300803.SZ", book="aggressive", lot_notional=2000, budget=50000,
        monday=empty, sells=empty, banned={"300803.SZ"}, buyback=empty, held=empty,
    ) == (False, "do_not_open")
    assert diagnose_b(
        "600183.SH", book="aggressive", lot_notional=2000, budget=50000,
        monday=empty, sells={"600183.SH"}, banned=empty, buyback={"600183.SH"}, held={"600183.SH"},
    ) == (False, "monday_sell")
    assert diagnose_b(
        "688627.SH", book="aggressive", lot_notional=88000, budget=52500,
        monday=empty, sells=empty, banned=empty, buyback=empty, held=empty,
    ) == (False, "lot_guard")
    rows = [
        {"ts_code": "002130.SZ", "name": "沃尔核材", "lot_notional": 2000, "shares": 100, "board": "主板"},
        {"ts_code": "300475.SZ", "name": "香农芯创", "lot_notional": 3000, "shares": 100, "board": "创业板(300)"},
        {"ts_code": "002821.SZ", "name": "凯莱英", "lot_notional": 3000, "shares": 100, "board": "主板"},
    ]
    take, veto = pack_b_seats(
        rows, book="stable", budget=24000, monday=empty, sells=empty,
        banned=empty, buyback=empty, held=empty,
    )
    assert [r["ts_code"] for r in take] == ["002130.SZ", "300475.SZ"]
    assert any(r["gate"] == "sleeve_full" for r in veto)


def test_b_seats_sort_by_lg3_and_skip_household_overlap():
    empty: set[str] = set()
    rows = sort_b_candidates([
        {"ts_code": "002130.SZ", "name": "沃尔", "lot_notional": 2000, "lg3": 2000, "shares": 100, "hard": False},
        {"ts_code": "300475.SZ", "name": "香农", "lot_notional": 3000, "lg3": 10000, "shares": 100, "hard": False},
        {"ts_code": "300672.SZ", "name": "国科", "lot_notional": 3000, "lg3": 20000, "shares": 100, "hard": False},
        {"ts_code": "688416.SH", "name": "恒烁", "lot_notional": 14000, "lg3": 5000, "shares": 100, "hard": True},
    ])
    assert [r["ts_code"] for r in rows] == ["688416.SH", "300672.SZ", "300475.SZ", "002130.SZ"]
    agg, _ = pack_b_seats(
        rows, book="aggressive", budget=52500, monday=empty, sells=empty,
        banned=empty, buyback=empty, held=empty,
    )
    assert [r["ts_code"] for r in agg] == ["688416.SH", "300672.SZ"]
    stb, veto = pack_b_seats(
        rows, book="stable", budget=24000, monday=empty, sells=empty,
        banned=empty, buyback=empty, held=empty,
        taken_codes={r["ts_code"] for r in agg},
    )
    assert [r["ts_code"] for r in stb] == ["300475.SZ", "002130.SZ"]
    assert any(r["gate"] == "household_overlap" for r in veto)


def test_hard_gate_packs_c_or_falls_back_to_b():
    empty: set[str] = set()
    hard = {
        "ts_code": "688416.SH",
        "name": "恒烁",
        "lot_notional": 14182,
        "shares": 200,
        "hard": True,
        "lg3": 1493,
        "lg_consec": 9,
    }
    take, veto = pack_c_seats(
        [hard],
        book="aggressive",
        cap_per_name=52500,
        monday=empty,
        sells=empty,
        banned=empty,
        buyback=empty,
        held=empty,
        occupied=set(),
    )
    assert [r["ts_code"] for r in take] == ["688416.SH"]
    assert take[0]["role"] == "core"
    assert take[0]["shares"] == 600
    assert take[0]["promote_same_week"] is True
    full, veto_full = pack_c_seats(
        [hard],
        book="aggressive",
        cap_per_name=52500,
        monday=empty,
        sells=empty,
        banned=empty,
        buyback=empty,
        held=empty,
        occupied={"688167.SH", "688807.SH", "601869.SH"},
    )
    assert full == []
    assert any(r["gate"] == "c_sleeve_full" for r in veto_full)
    b_take, _ = pack_b_seats(
        [hard],
        book="aggressive",
        budget=52500,
        monday=empty,
        sells=empty,
        banned=empty,
        buyback=empty,
        held=empty,
    )
    assert [r["ts_code"] for r in b_take] == ["688416.SH"]
    assert b_take[0]["role"] == "setup"
    assert b_take[0]["shares"] == 200


if __name__ == "__main__":
    test_accel_buy_action_board_rules()
    test_pipeline_is_v36()
    test_main_board_limit_up()
    test_chase_after_limit_up_penalized()
    test_pullback_before_limit_up_bonus()
    test_chase_undoes_rebound_boost()
    test_accel_setup_tags_without_touching_score()
    test_tag_flags_survive_nonzero_index()
    test_accel_setup_excludes_limit_up_chase()
    test_washout_allows_limit_down_without_reversal()
    test_prewave_setup_tags_without_touching_score()
    test_prewave_false_if_already_in_wave()
    test_prewave_false_without_large_order_inflow()
    test_prewave_hard_false_if_streak_broken()
    test_b_seat_gates()
    test_b_seats_sort_by_lg3_and_skip_household_overlap()
    test_hard_gate_packs_c_or_falls_back_to_b()
    print("test_v3_lead_overlay: 17 ok")
