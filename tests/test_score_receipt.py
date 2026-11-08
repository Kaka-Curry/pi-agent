# -*- coding: utf-8 -*-
"""Score-version receipt: emission, integrity and dirty-tree refusal."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from scripts import emit_score_v4_receipt as receipt_mod


CLEAN_SOURCE = {
    "branch": "codex/score-v4-canonicalization",
    "commit": "0123456789abcdef0123456789abcdef01234567",
    "commit_available": True,
    "state": "CLEAN",
    "dirty_runtime_files": [],
}

DIRTY_SOURCE = {
    "branch": "codex/score-v4-canonicalization",
    "commit": "0123456789abcdef0123456789abcdef01234567",
    "commit_available": True,
    "state": "WORKTREE_UNCOMMITTED",
    "dirty_runtime_files": [" M scoring_config.py"],
}


@pytest.fixture()
def v4_scores(tmp_path: Path) -> Path:
    path = tmp_path / "scores_all_20261106.csv"
    pd.DataFrame(
        {
            "trade_date": ["2026-11-06", "2026-11-06"],
            "ts_code": ["000001.SZ", "000002.SZ"],
            "score_v4": [0.80, 0.20],
            "rank_today_v4": [1, 2],
            "score_v3": [0.30, 0.70],
            "score_v3_legacy": [0.30, 0.70],
            "score_pipeline_version": ["v4.0", "v4.0"],
        }
    ).to_csv(path, index=False)
    return path


@pytest.fixture()
def clean_receipt(v4_scores: Path, monkeypatch):
    monkeypatch.setattr(receipt_mod, "git_source_state", lambda: dict(CLEAN_SOURCE))
    return receipt_mod.build_receipt(v4_scores)


def test_receipt_records_v4_identity(clean_receipt):
    assert clean_receipt["contract"] == receipt_mod.CONTRACT
    assert clean_receipt["version"] == "v4.0"
    assert clean_receipt["primary_score_col"] == "score_v4"
    assert clean_receipt["value_source"] == "score_v4"
    assert clean_receipt["legacy_score_col"] == "score_v3"
    assert clean_receipt["outer_weights"] == receipt_mod.OUTER_WEIGHTS
    assert clean_receipt["status"] == "VERIFIED"
    assert clean_receipt["sync_status"] == "SYNCED"
    evidence = clean_receipt["runtime_evidence"]
    assert evidence["all_pipeline_v4"] is True
    assert evidence["score_v4_nonnull"] == evidence["rows"]
    assert evidence["score_v3_differs_from_v4"] == evidence["rows"]
    assert evidence["score_v3_legacy_equals_score_v3"] == evidence["rows"]
    assert evidence["rank_today_v4_matches_score_v4"] == evidence["rows"]


def test_receipt_roundtrip_verifies(clean_receipt, tmp_path: Path):
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps(clean_receipt, ensure_ascii=False), encoding="utf-8")
    result = receipt_mod.verify_receipt(path)
    assert result["ok"] is True, result["errors"]


def test_tampered_receipt_is_rejected(clean_receipt, tmp_path: Path):
    path = tmp_path / "receipt.json"
    tampered = dict(clean_receipt)
    tampered["version"] = "v3.8"
    path.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
    result = receipt_mod.verify_receipt(path)
    assert result["ok"] is False
    assert any("receipt_id" in error or "version" in error for error in result["errors"])


def test_dirty_tree_receipt_is_not_synced(v4_scores: Path, monkeypatch):
    monkeypatch.setattr(receipt_mod, "git_source_state", lambda: dict(DIRTY_SOURCE))
    receipt = receipt_mod.build_receipt(v4_scores)
    assert receipt["status"] == "VERIFIED"
    assert receipt["sync_status"] == "WORKTREE_UNCOMMITTED"
    assert receipt["source"]["state"] == "WORKTREE_UNCOMMITTED"
