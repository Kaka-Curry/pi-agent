# -*- coding: utf-8 -*-
"""池内涨停反思：卡住分类 / 先识别 / 档案累计。不写 score_v3。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from limitup_reflect import _read_playbooks, classify_stuck, update_card, was_identified


def test_stuck_fenghua_like_prev_day():
    got = classify_stuck(
        {
            "ret_20d": -0.179,
            "dd60": 0.394,
            "lg3": 9000.0,
            "lg_consec": 2,
            "volr": 0.79,
        }
    )
    assert "缩量回踩:20日未>+8%" in got
    assert "浪前:20日不在[-8%,8%)" in got
    assert "第三门:连入<3" in got
    assert "浪前:3日大单未净流入" not in got


def test_identified_by_prev_prewave():
    assert was_identified(
        in_top10=False,
        prev_flags={"v3_prewave_hard": True, "v3_lead_setup": False},
        in_plan=False,
    )
    assert not was_identified(in_top10=False, prev_flags={"v3_lead_setup": False}, in_plan=False)
    assert was_identified(in_top10=True, prev_flags=None, in_plan=False)


def test_card_typical_stuck_after_three():
    card = {
        "n_miss": 0,
        "n_seen": 0,
        "stuck_counts": {},
        "typical_stuck": None,
        "notes": [],
    }
    ev = {"asof": "2026-09-11", "status": "miss", "stuck": ["浪前:20日不在[-8%,8%)"]}
    for day in ("2026-07-01", "2026-08-03", "2026-09-11"):
        card = update_card(card, {**ev, "asof": day})
    assert card["n_miss"] == 3
    assert card["typical_stuck"] == "浪前:20日不在[-8%,8%)"
    again = update_card(card, {**ev, "asof": "2026-09-11"})
    assert again["n_miss"] == 3


def test_playbook_load_fails_closed(tmp_path: Path):
    bad = tmp_path / "stock_playbooks.json"
    bad.write_text("{not-json", encoding="utf-8")
    with pytest.raises(ValueError, match="拒写"):
        _read_playbooks(bad)
    empty = tmp_path / "missing.json"
    assert _read_playbooks(empty) is None
    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps({"cards": {"000636.SZ": {"notes": ["人写"]}}}), encoding="utf-8")
    assert _read_playbooks(ok)["cards"]["000636.SZ"]["notes"] == ["人写"]
