# -*- coding: utf-8 -*-
"""Score-version receipt: emission, integrity and dirty-tree refusal."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import emit_score_v4_receipt as receipt_mod


CLEAN_SOURCE = {
    "branch": "main",
    "commit": "0123456789abcdef0123456789abcdef01234567",
    "commit_available": True,
    "state": "CLEAN",
    "dirty_runtime_files": [],
}

DIRTY_SOURCE = {
    "branch": "main",
    "commit": "0123456789abcdef0123456789abcdef01234567",
    "commit_available": True,
    "state": "WORKTREE_UNCOMMITTED",
    "dirty_runtime_files": [" M scoring_config.py"],
}


@pytest.fixture()
def clean_receipt(monkeypatch):
    monkeypatch.setattr(receipt_mod, "git_source_state", lambda: dict(CLEAN_SOURCE))
    return receipt_mod.build_receipt()


def test_receipt_records_v4_identity(clean_receipt):
    assert clean_receipt["contract"] == receipt_mod.CONTRACT
    assert clean_receipt["version"] == "v4.0"
    assert clean_receipt["primary_score_col"] == "score_v3"
    assert clean_receipt["value_source"] == "score_v4"
    assert clean_receipt["outer_weights"] == receipt_mod.OUTER_WEIGHTS
    assert clean_receipt["status"] == "VERIFIED"
    assert clean_receipt["sync_status"] == "SYNCED"
    assert clean_receipt["runtime_evidence"]["all_pipeline_v4"] is True
    assert clean_receipt["runtime_evidence"]["score_v3_equals_score_v4"] == clean_receipt["runtime_evidence"]["rows"]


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


def test_dirty_tree_receipt_is_not_synced(monkeypatch):
    monkeypatch.setattr(receipt_mod, "git_source_state", lambda: dict(DIRTY_SOURCE))
    receipt = receipt_mod.build_receipt()
    assert receipt["status"] == "VERIFIED"
    assert receipt["sync_status"] == "WORKTREE_UNCOMMITTED"
    assert receipt["source"]["state"] == "WORKTREE_UNCOMMITTED"
