# -*- coding: utf-8 -*-
"""signal_demo all 面板须写出 v4 分列；默认切主可由 POLARIS_PRIMARY_V4=0 关闭。"""
from __future__ import annotations

from pathlib import Path


def test_signal_demo_source_wires_paper_score_columns() -> None:
    src = Path(__file__).resolve().parents[1] / "signal_demo.py"
    text = src.read_text(encoding="utf-8")
    assert "attach_contrarian_score" in text
    assert "attach_live_v4_score" in text
    assert "promote_v4_to_primary" in text
    assert '"score_v3_8_contrarian", "score_v4", "rank_today_v4"' in text
    assert "score_v4_valuation_ok" in text
    assert "score_v3_legacy" in text
    # 切主开关注释：默认 v4 主分；POLARIS_PRIMARY_V4=0 回退 v3.7 legacy
    assert "POLARIS_PRIMARY_V4" in text
    assert "主分回退" in text or "v3.7 legacy" in text


def test_paper_ab_still_self_attaches_independent_of_panel() -> None:
    from feedback.paper_ab_engine import PAPER_ONLY_ARMS, ARM_PICK_SCORE_COL

    assert "experiment_v3_8_contrarian" in PAPER_ONLY_ARMS
    assert "experiment_v4_dynamic" in PAPER_ONLY_ARMS
    assert ARM_PICK_SCORE_COL["experiment_v3_8_contrarian"] == "score_v3_8_contrarian"
    assert ARM_PICK_SCORE_COL["experiment_v4_dynamic"] == "score_v4"
