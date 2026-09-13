# -*- coding: utf-8 -*-
"""分析师账本：发出即可证伪、到期自动结算、不猜未到期。"""
from __future__ import annotations

import json

import pandas as pd
import pytest

from analyst_ledger import (
    VERDICT_DIR,
    _judge,
    build_scoreboard,
    emit_call,
    format_recap_section,
    load_ledger,
    refresh_loop,
    seed_monday_e_plan,
    seed_prewave,
    settle,
)

DATES = [(pd.Timestamp("2025-01-02") + pd.offsets.BDay(i)) for i in range(30)]


def _panel_csv(tmp_path, n_days: int = 30):
    """AAA 每天 +1 元；BBB 恒定 10 元（当等权池基准）。"""
    rows = []
    for i, d in enumerate(DATES[:n_days]):
        rows.append(
            {"trade_date": d.date().isoformat(), "ts_code": "AAA.SZ",
             "open": 10 + i, "high": 10 + i, "low": 10 + i,
             "close": float(10 + i), "vol": 1000.0, "amount": (10 + i) * 1000.0}
        )
        rows.append(
            {"trade_date": d.date().isoformat(), "ts_code": "BBB.SZ",
             "open": 10, "high": 10, "low": 10,
             "close": 10.0, "vol": 1000.0, "amount": 10000.0}
        )
    p = tmp_path / "panel.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    return p


def test_verdict_map_is_explicit():
    assert VERDICT_DIR == {
        "BUY": "bull", "ADD": "bull",
        "REDUCE": "bear", "CLEAR": "bear", "AVOID": "bear",
        "HOLD": "flat", "WATCH": "flat",
    }


def test_emit_rejects_unknown_verdict(tmp_path):
    with pytest.raises(ValueError):
        emit_call(ts_code="AAA.SZ", verdict="STRONG_BUY", call="x",
                  ledger_path=tmp_path / "l.json")


def test_emit_requires_original_call_text(tmp_path):
    with pytest.raises(ValueError):
        emit_call(ts_code="AAA.SZ", verdict="BUY", call="   ",
                  ledger_path=tmp_path / "l.json")


def test_emit_is_idempotent_per_day_code_verdict(tmp_path):
    lp = tmp_path / "l.json"
    a = emit_call(ts_code="AAA.SZ", verdict="BUY", call="先买 100",
                  asof="2025-01-09", exec_date="2025-01-10", ledger_path=lp)
    b = emit_call(ts_code="AAA.SZ", verdict="BUY", call="改成 200",
                  asof="2025-01-09", exec_date="2025-01-10", ledger_path=lp)
    calls = load_ledger(lp)["calls"]
    assert a == b
    assert len(calls) == 1
    assert calls[0]["call"] == "改成 200"


def test_settle_computes_returns_and_excess(tmp_path):
    lp, panel = tmp_path / "l.json", _panel_csv(tmp_path)
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="主升浪前形态",
              asof="2025-01-09", exec_date="2025-01-10", ledger_path=lp)
    settle(ledger_path=lp, panel_path=panel)
    c = load_ledger(lp)["calls"][0]
    st = c["settle"]
    # exec=index6 close=16；+1→17；+5→21；+20→36
    assert st["ref_close"] == 16.0
    assert st["ret_1d"] == pytest.approx(17 / 16 - 1)
    assert st["ret_5d"] == pytest.approx(21 / 16 - 1)
    assert st["ret_20d"] == pytest.approx(36 / 16 - 1)
    # 池均（AAA 0.3125 / BBB 0）→ 超额 = 0.3125 - 0.15625
    assert st["ex_5d"] == pytest.approx(0.15625)
    assert st["status"] == "settled"
    assert st["verdict_ok"] is True


def test_settle_does_not_guess_unexpired(tmp_path):
    lp, panel = tmp_path / "l.json", _panel_csv(tmp_path)
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="今天刚发",
              asof="2025-02-12", exec_date="2025-02-12", ledger_path=lp)
    settle(ledger_path=lp, panel_path=panel)
    st = load_ledger(lp)["calls"][0]["settle"]
    assert st["ret_5d"] is None and st["ex_5d"] is None
    assert st["status"] in ("open", "partial")


def test_settle_is_stable_on_rerun(tmp_path):
    lp, panel = tmp_path / "l.json", _panel_csv(tmp_path)
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="x",
              asof="2025-01-09", exec_date="2025-01-10", ledger_path=lp)
    settle(ledger_path=lp, panel_path=panel)
    first = json.dumps(load_ledger(lp)["calls"][0]["settle"], sort_keys=True)
    settle(ledger_path=lp, panel_path=panel)
    assert json.dumps(load_ledger(lp)["calls"][0]["settle"], sort_keys=True) == first


def test_reemit_keeps_settlement(tmp_path):
    lp, panel = tmp_path / "l.json", _panel_csv(tmp_path)
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="x",
              asof="2025-01-09", exec_date="2025-01-10", ledger_path=lp)
    settle(ledger_path=lp, panel_path=panel)
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="x（重发）",
              asof="2025-01-09", exec_date="2025-01-10", ledger_path=lp)
    st = load_ledger(lp)["calls"][0]["settle"]
    assert st["status"] == "settled"
    assert st["ret_5d"] is not None


def test_first_touch_target_and_stop(tmp_path):
    lp, panel = tmp_path / "l.json", _panel_csv(tmp_path)
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="到 21 止盈",
              asof="2025-01-09", exec_date="2025-01-10",
              target_price=21.0, ledger_path=lp)
    emit_call(ts_code="AAA.SZ", verdict="ADD", call="跌破 18 止损",
              asof="2025-01-09", exec_date="2025-01-10",
              stop_loss=18.0, ledger_path=lp)
    settle(ledger_path=lp, panel_path=panel)
    touches = {c["verdict"]: c["settle"]["first_touch"] for c in load_ledger(lp)["calls"]}
    assert str(touches["BUY"]).startswith("target_day")
    assert str(touches["ADD"]).startswith("stop_day")


def test_same_day_same_code_same_verdict_dedupes(tmp_path):
    """去重键 = (emit 日, 标的, 裁决)；同日同票同裁决的多次表述只留一条。"""
    lp = tmp_path / "l.json"
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="第一版",
              asof="2025-01-09", ledger_path=lp)
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="第二版",
              asof="2025-01-09", ledger_path=lp)
    emit_call(ts_code="AAA.SZ", verdict="ADD", call="加仓另记一条",
              asof="2025-01-09", ledger_path=lp)
    ids = [c["id"] for c in load_ledger(lp)["calls"]]
    assert len(ids) == 2 and len(set(ids)) == 2


def test_judge_direction_semantics():
    assert _judge("bull", 0.01, -0.05) is True      # 超额为正 → 看多对
    assert _judge("bull", -0.01, 0.05) is False     # 绝对涨但跑输 → 看多错
    assert _judge("bear", -0.02, 0.05) is True      # 看空且跑输 → 对
    assert _judge("bear", 0.02, -0.05) is False
    assert _judge("flat", 0.02, 0.02) is None       # HOLD/WATCH 不判胜负
    assert _judge("bull", None, None) is None


def test_pending_exec_date_is_not_no_price(tmp_path):
    """执行日在最新行情之后 → pending_date（还没到），不是 no_price（查不到）。"""
    lp, panel = tmp_path / "l.json", _panel_csv(tmp_path)
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="下一交易日才执行",
              asof="2025-02-12", exec_date="2025-02-20", ledger_path=lp)
    settle(ledger_path=lp, panel_path=panel)
    assert load_ledger(lp)["calls"][0]["settle"]["status"] == "pending_date"


def test_unknown_code_is_recorded_as_no_price(tmp_path):
    lp = tmp_path / "l.json"
    emit_call(ts_code="999999.SZ", verdict="BUY", call="不存在的票",
              asof="2025-01-09", ledger_path=lp)
    settle(ledger_path=lp, panel_path=_panel_csv(tmp_path))
    assert load_ledger(lp)["calls"][0]["settle"]["status"] == "no_price"


def test_scoreboard_counts_settled_vs_open(tmp_path):
    lp, panel = tmp_path / "l.json", _panel_csv(tmp_path)
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="已到期",
              asof="2025-01-09", exec_date="2025-01-10", ledger_path=lp)
    emit_call(ts_code="AAA.SZ", verdict="WATCH", call="未到期",
              asof="2025-02-12", exec_date="2025-02-12", ledger_path=lp)
    settle(ledger_path=lp, panel_path=panel)
    sb = build_scoreboard(lp)
    assert sb["total_calls"] == 2
    assert sb["settled_calls"] == 1
    assert sb["open_calls"] == 1
    assert sb["writes_score_v3"] is False
    assert sb["by_verdict"]["BUY"]["n_5d"] == 1
    assert sb["open_list"][0]["verdict"] == "WATCH"


def test_seed_prewave_reads_plan(tmp_path):
    lp = tmp_path / "l.json"
    plan = tmp_path / "prewave_now_plan.json"
    plan.write_text(
        json.dumps(
            {
                "asof": "20260910", "exec_date": "20260911", "window": "14:30-14:50",
                "source": "hard_prewave_overrides_new_entry", "note": "note",
                "open": [{"book": "aggressive", "ts_code": "002938.SZ", "name": "鹏鼎控股",
                          "hard": True, "lg_consec": 4, "score_v3": 0.62, "role": "setup",
                          "now_role": "B", "lot_notional": 9185.0}],
            }
        ),
        encoding="utf-8",
    )
    assert seed_prewave(ledger_path=lp, plan_path=plan) == 1
    c = load_ledger(lp)["calls"][0]
    assert c["verdict"] == "BUY"
    assert c["book"] == "aggressive"
    assert c["exec_date"] == "2026-09-11"
    assert c["source"].startswith("prewave_now_plan")
    # 再跑一次不重复
    assert seed_prewave(ledger_path=lp, plan_path=plan) == 1
    assert len(load_ledger(lp)["calls"]) == 1


def test_seed_monday_e_plan_emits_open_and_sell(tmp_path):
    lp = tmp_path / "l.json"
    plan = tmp_path / "monday_e_plan.json"
    plan.write_text(
        json.dumps(
            {
                "asof": "20260911",
                "exec_date": "20260914",
                "planned": {
                    "aggressive": {
                        "open": [{"ts_code": "300408.SZ", "name": "三环集团",
                                  "shares": 100, "role": "setup", "source": "hard"}],
                        "sell": [{"ts_code": "300857.SZ", "name": "协创数据",
                                  "shares": 200, "reason": "monday_A_swap"}],
                    },
                    "stable": {
                        "open": [{"ts_code": "301095.SZ", "name": "广立微",
                                  "shares": 100, "role": "core", "source": "hard"}],
                        "sell": [],
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    assert seed_monday_e_plan(ledger_path=lp, plan_path=plan) == 3
    calls = load_ledger(lp)["calls"]
    by_code = {c["ts_code"]: c for c in calls}
    assert by_code["300408.SZ"]["verdict"] == "BUY"
    assert by_code["300408.SZ"]["book"] == "aggressive"
    assert by_code["300408.SZ"]["exec_date"] == "2026-09-14"
    assert by_code["300857.SZ"]["verdict"] == "CLEAR"
    assert by_code["301095.SZ"]["book"] == "stable"
    assert seed_monday_e_plan(ledger_path=lp, plan_path=plan) == 3
    assert len(load_ledger(lp)["calls"]) == 3


def test_refresh_loop_settles_and_writes_scoreboard(tmp_path):
    lp, panel = tmp_path / "l.json", _panel_csv(tmp_path)
    out = tmp_path / "scoreboard.md"
    emit_call(ts_code="AAA.SZ", verdict="BUY", call="已到期",
              asof="2025-01-09", exec_date="2025-01-10", ledger_path=lp)
    stats = refresh_loop(ledger_path=lp, panel_path=panel, out_path=out, seed_plans=False)
    assert stats.get("settled_now", stats.get("settled", 0)) >= 1
    assert out.exists()
    md = format_recap_section(ledger_path=lp)
    assert "复盘先看" in md
    assert "不写 score_v3" in md
    assert "已发出" in md or "发出" in md
