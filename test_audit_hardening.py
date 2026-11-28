# -*- coding: utf-8 -*-
"""2026-09-09 审计五项：ML 作废 / 新鲜度键 / 备份闸 / C10。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from backup_unique_data import should_backup_p3
from daily_sanity_check import flatten_dual_holdings, flatten_holdings_list
from data_freshness import ENRICHED, _pick_as_of, freshness_report
from feedback.backfill_ml_rank_arms import FULL_HISTORY_REFUSED, backfill_ml_rank_arms
from feedback.paper_ab_engine import (
    ML_RANK_ARMS,
    ML_VOID_COL,
    format_ml_metric,
    ml_row_is_void,
    stamp_ml_lookahead_void,
)
from feedback.arm_promotion_gate import gate_arm


def test_full_history_backfill_refused():
    n = backfill_ml_rank_arms(last_n=None, restore_archive=False)
    assert n == 0
    assert "前视偏差" in FULL_HISTORY_REFUSED


def test_ml_void_stamp_and_format():
    daily = pd.DataFrame(
        {
            "reco_date": ["2026-08-20", "2026-09-08"],
            "pick_avg_5d_experiment_ml_rank": [0.07, 0.01],
        }
    )
    out = stamp_ml_lookahead_void(daily, train_end="2026-08-31")
    assert list(out[ML_VOID_COL]) == [1, 0]
    assert ml_row_is_void("2026-08-31", "2026-08-31") is True
    assert ml_row_is_void("2026-09-01", "2026-08-31") is False
    assert format_ml_metric("experiment_ml_rank", "+7.86%") == "作废"
    assert format_ml_metric("baseline", "+3.17%") == "+3.17%"


def test_ml_arm_cannot_promote():
    errs, meta = gate_arm("experiment_ml_rank", df=pd.DataFrame())
    assert errs and "前视偏差" in errs[0]
    assert meta.get("lookahead_void") is True
    errs_ok, _ = gate_arm("baseline")
    assert errs_ok == []


def test_as_of_keys_cover_generated_and_yyyymmdd():
    assert _pick_as_of({"generated": "2026-09-05 09:32"}) == "2026-09-05"
    assert _pick_as_of({"updated": "2026-07-29"}) == "2026-07-29"
    assert _pick_as_of({"asof": "20260907"}) == "2026-09-07"
    assert _pick_as_of({"last_date": "20260803"}) == "2026-08-03"
    assert _pick_as_of({"as_of_input": "2026-09-03"}) == "2026-09-03"
    assert _pick_as_of({"n_days": 54}) is None


def test_enriched_is_in_freshness_report_schema():
    assert ENRICHED.name == "input_data_enriched.csv"
    r = freshness_report()
    assert "enriched_asof" in r


def test_p3_backup_weekday_gate():
    # 2026-09-06 Sunday weekday=6 → P3 开；2026-09-09 Wednesday → 关
    assert datetime(2026, 9, 6).weekday() == 6
    assert should_backup_p3(datetime(2026, 9, 6)) is True
    assert should_backup_p3(datetime(2026, 9, 9)) is False


def test_c10_flatten_and_mismatch():
    dual = {
        "asof": "20260907",
        "aggressive": {
            "holdings": [
                {"ts_code": "AAA.SZ", "name": "甲", "shares": 100, "cost_price": 10.0, "last_price": 11.0}
            ]
        },
        "stable": {"holdings": []},
    }
    holdings = [
        {"ts_code": "AAA.SZ", "name": "甲", "shares": 200, "cost_price": 10.0, "last_price": 11.0, "account": "aggressive"}
    ]
    d = flatten_dual_holdings(dual)
    h = flatten_holdings_list(holdings)
    assert d["AAA.SZ"]["shares"] == 100
    assert h["AAA.SZ"]["shares"] == 200
    assert d.keys() == h.keys()
    assert d["AAA.SZ"]["shares"] != h["AAA.SZ"]["shares"]
    assert ML_RANK_ARMS[0] == "experiment_ml_rank"



def test_daily_core_calls_sanity():
    src = Path(__file__).with_name("daily_core.py").read_text(encoding="utf-8")
    assert "_run_daily_sanity" in src
    assert "daily_sanity_check.py" in src
    assert "_refresh_ledger_prices" in src
    assert "analyst_ledger" in src
    assert "refresh_loop" in src
    assert "perception_brief" in src


def test_score_v2_weights_writeback_allowlist():
    """写回只许 reco_memory 日更，或 hermes_apply 过 Paper 闸。"""
    root = Path(__file__).resolve().parent
    allowed = {
        (root / "feedback" / "reco_memory.py").resolve(),
        (root / "feedback" / "hermes_apply_proposal.py").resolve(),
    }
    found = set()
    for p in root.rglob("*.py"):
        if p.name.startswith("test_") or ".venv" in p.parts:
            continue
        text = p.read_text(encoding="utf-8")
        if "SCORE_WEIGHTS_JSON.write_text" in text:
            found.add(p.resolve())
    assert found == allowed


def test_triad_hides_ml_from_best_arm():
    from triad_dispatch import _paper_window
    from feedback.paper_ab_engine import DAILY_CSV
    if not DAILY_CSV.exists():
        return
    paper = _paper_window(DAILY_CSV, days=60)
    assert paper.get("pick5d_ml") is None
    assert paper.get("pick5d_v3ml") is None
    best = paper.get("best_arm") or ""
    assert best not in {
        "experiment_ml_rank",
        "experiment_ml_rank_gated",
        "experiment_v3_ml",
    }


if __name__ == "__main__":
    test_full_history_backfill_refused()
    test_ml_void_stamp_and_format()
    test_ml_arm_cannot_promote()
    test_as_of_keys_cover_generated_and_yyyymmdd()
    test_enriched_is_in_freshness_report_schema()
    test_p3_backup_weekday_gate()
    test_c10_flatten_and_mismatch()
    test_daily_core_calls_sanity()
    test_score_v2_weights_writeback_allowlist()
    test_triad_hides_ml_from_best_arm()
    print("test_audit_hardening: 10 ok")
