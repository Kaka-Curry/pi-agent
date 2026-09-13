# -*- coding: utf-8 -*-
"""感知简报：拼八族、不写权重、复盘段可读。"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from perception_brief import (
    FAMILIES,
    assemble,
    emit_from_events,
    events_are_stale,
    format_recap_section,
    last_mapping_date,
    load_phases,
    render_md,
    write_brief,
)


def _events():
    return {
        "asof": "2026-09-12",
        "trade_date": "2026-09-11",
        "headline": "测试头条",
        "notes": ["不是买单"],
        "families": [
            {
                "id": "us_rates",
                "title": "美利率/美元/人民币",
                "stance": "PRESSURE",
                "headline": "FOMC 临近",
                "why_a": "分母",
                "names": ["AAA.SZ"],
            }
        ],
        "emits": [
            {
                "ts_code": "AAA.SZ",
                "name": "甲",
                "verdict": "WATCH",
                "book": "watch",
                "conviction": 3,
                "horizon_days": 5,
                "family": "us_rates",
                "call": "甲 AAA.SZ 未标注：测试可证伪原话",
            }
        ],
    }


def test_assemble_fills_eight_families_and_missing():
    p = assemble(
        _events(),
        holdings=[{"ts_code": "AAA.SZ", "name": "甲", "book": "aggressive", "role": "core"}],
        phases={"AAA.SZ": "主升期"},
        us_peer={"AAA.SZ": {"top_us": "NVDA", "rs_20d": 0.1, "a_ret_20d": 0.2, "us_ret_20d": 0.1}},
        hermes="neutral",
        mapping_date="2026-08-04",
        today=date(2026, 9, 12),
    )
    assert [f["id"] for f in p["families"]] == [fid for fid, _ in FAMILIES]
    assert p["families"][0]["stance"] == "PRESSURE"
    assert p["families"][1]["stance"] == "MISSING"
    assert p["holdings"][0]["phase"] == "主升期"
    assert p["stale"] is False
    assert p["writes_score_v3"] is False


def test_stale_after_three_days():
    ev = {"asof": "2026-09-08"}
    assert events_are_stale(ev, today=date(2026, 9, 12)) is True
    assert events_are_stale({"asof": "2026-09-12"}, today=date(2026, 9, 12)) is False


def test_render_and_recap_are_readable(tmp_path):
    p = assemble(
        _events(),
        holdings=[{"ts_code": "AAA.SZ", "name": "甲", "book": "aggressive", "role": "core"}],
        phases={"AAA.SZ": "主升期"},
        us_peer={},
        hermes="neutral",
        mapping_date="2026-08-04",
        today=date(2026, 9, 12),
    )
    md = render_md(p)
    assert "美利率/美元/人民币" in md
    assert "不写 score_v3" in md
    out = write_brief(p, out_path=tmp_path / "ashare_perception.md")
    assert out.exists()
    sec = format_recap_section(p)
    assert "A股感知" in sec
    assert "PRESSURE" in sec


def test_phase_file(tmp_path):
    md = tmp_path / "a.md"
    md.write_text(
        "| 代码 | 名称 | 阶段 |\n|---|---|---|\n| 300408.SZ | 三环集团 | 主升期 |\n",
        encoding="utf-8",
    )
    assert load_phases(md)["300408.SZ"] == "主升期"


def test_mapping_last_date(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(
        '{"events":[{"date":"2026-05-22"},{"date":"2026-08-04"}]}',
        encoding="utf-8",
    )
    assert last_mapping_date(p) == "2026-08-04"


def test_emit_writes_ledger_only(tmp_path):
    lp = tmp_path / "ledger.json"
    ids = emit_from_events(_events(), ledger_path=lp)
    assert len(ids) == 1
    raw = lp.read_text(encoding="utf-8")
    assert "perception" in raw
    assert "测试可证伪原话" in raw
    src = Path(__file__).with_name("perception_brief.py").read_text(encoding="utf-8")
    assert "SCORE_WEIGHTS_JSON.write_text" not in src


def test_source_does_not_write_weights():
    src = Path(__file__).with_name("perception_brief.py").read_text(encoding="utf-8")
    assert "score_v3" in src
    assert "SCORE_WEIGHTS_JSON" not in src
    assert "event_overlay_scores" not in src
