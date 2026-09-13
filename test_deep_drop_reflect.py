# -*- coding: utf-8 -*-
"""深跌反思：≤−8%、前黄灯、同日不双计。不写 score_v3。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from deep_drop_reflect import (
    _read_playbooks,
    classify_warn_prev,
    is_deep_drop,
    update_card_drop,
    was_warned,
)


def test_deep_drop_threshold():
    assert is_deep_drop("000001.SZ", -0.08)
    assert is_deep_drop("000001.SZ", -0.10)
    assert not is_deep_drop("000001.SZ", -0.079)
    assert is_deep_drop("688167.SH", -0.20)


def test_warn_prev_high_bias():
    got = classify_warn_prev(
        {
            "ts_code": "688167.SH",
            "bias_ma20": 0.14,
            "close": 316.0,
            "ma20": 276.0,
            "lg_net": -100.0,
            "ret_1d": 0.05,
            "v3_lead_chase": False,
            "v3_accel_setup": False,
        }
    )
    assert "高乖离≥12%" in got
    assert "大单净流出" in got
    assert was_warned(got)


def test_miss_warn_when_no_flags():
    got = classify_warn_prev(
        {
            "ts_code": "600488.SH",
            "bias_ma20": 0.06,
            "close": 5.9,
            "ma20": 5.5,
            "lg_net": 10.0,
            "ret_1d": 0.02,
            "v3_lead_chase": False,
            "v3_accel_setup": False,
        }
    )
    assert got == []
    assert not was_warned(got)


def test_card_same_day_no_double():
    card = {
        "n_drop_warned": 0,
        "n_drop_miss_warn": 0,
        "drop_warn_counts": {},
        "typical_drop_warn": None,
        "notes": ["人写"],
    }
    ev = {"asof": "2026-09-11", "status": "miss_warn", "warns": ["无前黄灯"]}
    card = update_card_drop(card, ev)
    again = update_card_drop(card, ev)
    assert again["n_drop_miss_warn"] == 1
    assert again["notes"] == ["人写"]


def test_playbook_load_fails_closed(tmp_path: Path):
    bad = tmp_path / "stock_playbooks.json"
    bad.write_text("{not-json", encoding="utf-8")
    with pytest.raises(ValueError, match="拒写"):
        _read_playbooks(bad)
    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps({"cards": {"688167.SH": {"notes": ["人写"]}}}), encoding="utf-8")
    assert _read_playbooks(ok)["cards"]["688167.SH"]["notes"] == ["人写"]
