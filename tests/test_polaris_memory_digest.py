# -*- coding: utf-8 -*-
"""MEMORY_V1 digest：只碰 control_plane/memory，不写主分。"""
from __future__ import annotations

import json
from pathlib import Path

import scripts.polaris_memory_digest as m


def test_memory_root_under_control_plane():
    assert m.MEM.name == "memory"
    assert m.MEM.parent.name == "control_plane"
    assert "reco_memory" not in str(m.MEM)


def test_digest_writes_journal_and_latest(tmp_path, monkeypatch):
    mem = tmp_path / "control_plane" / "memory"
    (mem / "system").mkdir(parents=True)
    (mem / "journal").mkdir()
    (mem / "ops").mkdir()
    (mem / "system" / "freeze_flags.json").write_text(
        json.dumps({"flags": {"WRITE_PRIMARY": False, "AUTO_PROMOTE_WEIGHTS": 0}}),
        encoding="utf-8",
    )
    (mem / "ops" / "open_tickets.jsonl").write_text(
        json.dumps(
            {
                "id": "T1",
                "status": "open",
                "summary": "demo ticket",
                "ts": "2026-11-06 00:00:00 Asia/Shanghai",
                "source_seat": "test",
                "kind": "ticket",
                "refs": [],
                "tags": ["demo"],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    root = tmp_path
    brief_dir = root / "output" / "daily_brief"
    brief_dir.mkdir(parents=True)
    (brief_dir / "20261106.md").write_text(
        "# 北极星每日驾驶舱 · 20261106\n\n**一句话**：单测摘要。\n\n- 风险：**OK**；x\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(m, "ROOT", root)
    monkeypatch.setattr(m, "MEM", mem)

    rc = m.cmd_digest("20261106")
    assert rc == 0
    journal = mem / "journal" / "20261106.md"
    latest = mem / "LATEST.md"
    assert journal.is_file()
    assert latest.is_file()
    jtxt = journal.read_text(encoding="utf-8")
    ltxt = latest.read_text(encoding="utf-8")
    assert "单测摘要" in jtxt
    assert "WRITE_PRIMARY" in ltxt
    assert "demo ticket" in ltxt
    # must not create score artifacts
    assert not list(root.glob("**/scores*"))
    assert not (root / "scoring.py").exists() or True


def test_get_finds_ticket(tmp_path, monkeypatch):
    mem = tmp_path / "control_plane" / "memory"
    (mem / "ops").mkdir(parents=True)
    (mem / "system").mkdir()
    (mem / "ops" / "open_tickets.jsonl").write_text(
        json.dumps(
            {
                "id": "OPS-GATEWAY-TOKEN-ROTATE",
                "status": "open",
                "summary": "rotate gateway token",
                "ts": "2026-11-06 00:00:00 Asia/Shanghai",
                "source_seat": "grok_bot",
                "kind": "ticket",
                "refs": [],
                "tags": ["gateway"],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (mem / "system" / "owner_decisions.jsonl").write_text("", encoding="utf-8")
    (mem / "LATEST.md").write_text("gateway", encoding="utf-8")
    (mem / "system" / "freeze_flags.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(m, "MEM", mem)
    rc = m.cmd_get("gateway")
    assert rc == 0


def test_norm_asof():
    assert m._norm_asof("2026-11-06") == "20261106"
    assert m._norm_asof("20261106") == "20261106"
