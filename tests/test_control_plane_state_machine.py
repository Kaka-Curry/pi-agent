"""State-machine tests for ``control_plane/task_dispatcher.py``.

Every test runs against a throw-away control-plane tree created under
``tmp_path`` plus a fake agent executable, so the sandbox's real
``control_plane/`` tree is never read or written, no real Hermes binary is
invoked and no network access is needed.  The dispatcher is redirected through
``CONTROL_PLANE_ROOT``, ``CONTROL_PLANE_WORKDIR`` and ``HERMES_BIN``.

Covered here: archiving for completed / awaiting_approval / failed, unknown,
missing and contradictory receipt status, task-card JSON status synchronisation,
and the guarantee that archived (historical) tasks are never scanned, migrated
or rewritten.
"""
import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DISPATCHER_PATH = REPO_ROOT / "control_plane" / "task_dispatcher.py"

PROTECTED_DOMAINS = [
    "holdings",
    "trading",
    "scoring_math",
    "production_scheduling",
    "publish_policy",
]

FAKE_AGENT_SOURCE = r'''"""Fake control-plane agent used by the state-machine tests.

It mimics the real contract: it finds the receipt path in the ``-z`` prompt,
writes exactly one agent receipt (content supplied by the test) and exits with
the requested code.  Nothing outside the temporary sandbox is touched.
"""
import json
import os
import re
import sys

argv = sys.argv[1:]
prompt = argv[argv.index("-z") + 1] if "-z" in argv else ""

argv_log = os.environ.get("FAKE_AGENT_ARGV_FILE")
if argv_log:
    with open(argv_log, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(argv) + "\n")

match = re.search(r"(\S*_agent_receipt\.md)", prompt)
if match is None:
    sys.exit(3)

if os.environ.get("FAKE_AGENT_WRITE_RECEIPT", "1") == "1":
    body = ""
    body_file = os.environ.get("FAKE_AGENT_BODY_FILE", "")
    if body_file and os.path.exists(body_file):
        with open(body_file, encoding="utf-8") as handle:
            body = handle.read()
    with open(match.group(1), "w", encoding="utf-8") as handle:
        handle.write(body)

sys.exit(int(os.environ.get("FAKE_AGENT_EXIT_CODE", "0")))
'''




def test_validate_task_card_accepts_execution_authorized_mode(dispatcher, tmp_path):
    sandbox = Sandbox(tmp_path / "cp", dispatcher)
    card_path = sandbox.card(
        "exec_auth_mode_allowed",
        task_mode="EXECUTION_AUTHORIZED",
        execution_authorized=True,
        status="pending",
        allowed_paths=["control_plane/runtime/", "tests/"],
        prohibited_domains=sorted(PROTECTED_DOMAINS),
    )
    card = json.loads(card_path.read_text(encoding="utf-8"))
    ok, reason = dispatcher.validate(card)
    assert ok is True
    assert reason == "ok"

def load_dispatcher():
    """Import the dispatcher module from its file (no package import needed)."""
    spec = importlib.util.spec_from_file_location("cp_dispatcher_under_test", DISPATCHER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def dispatcher():
    return load_dispatcher()


LANE_POLICY_FILENAME = "polaris_dispatch_lane_policy_v0.json"


def lane_policy_document(decision):
    """A-1c dispatch-lane policy for a *sandbox* control-plane root.

    ``permitted`` re-opens the legacy `running` lane for this sandbox only, so
    the tests below can keep exercising the dispatcher's claim/archive/receipt
    semantics through it.  ``blocked`` mirrors the shipped production policy.
    The gate refuses a `permitted` entry with no authorization record, and a
    missing policy file blocks, so tests may also omit the file entirely.
    """
    entry = {"decision": decision}
    if decision == "permitted":
        entry["authorized_by"] = "test fixture (sandbox only, not an owner decision)"
        entry["authorized_at"] = "test fixture"
    return {"policy_id": "polaris.dispatch_lane.v0", "version": 1, "lanes": {"running": entry}}


class Sandbox:
    """A disposable control-plane tree plus a fake agent command."""

    def __init__(self, root, dispatcher):
        self.dispatcher = dispatcher
        self.root = root
        self.tasks = root / "tasks"
        self.pending = self.tasks / "pending"
        self.running = self.tasks / "running"
        self.completed = self.tasks / "completed"
        self.awaiting = self.tasks / "awaiting_approval"
        self.failed = self.tasks / "failed"
        self.receipts = root / "receipts"
        for folder in (
            self.pending,
            self.running,
            self.completed,
            self.awaiting,
            self.failed,
            self.receipts,
        ):
            folder.mkdir(parents=True, exist_ok=True)
        # A-1c: the legacy `running` lane is closed unless a policy opens it.  This
        # sandbox drives the dispatcher through that legacy path on purpose, so it
        # declares the compatibility authorization explicitly in its own root
        # instead of relying on the shipped policy (which blocks the lane).
        self.policies = root / "policies"
        self.policies.mkdir(parents=True, exist_ok=True)
        (self.policies / LANE_POLICY_FILENAME).write_text(
            json.dumps(lane_policy_document("permitted"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self.argv_log = root / "fake_agent_argv.log"
        self.body_file = root / "fake_agent_body.txt"
        self.fake_agent = self._write_fake_agent()

    def _write_fake_agent(self):
        implementation = self.root / "fake_agent_impl.py"
        implementation.write_text(FAKE_AGENT_SOURCE, encoding="utf-8")
        wrapper = self.root / "fake_agent"
        wrapper.write_text(
            '#!/bin/sh\nexec "{0}" "{1}" "$@"\n'.format(sys.executable, implementation),
            encoding="utf-8",
        )
        wrapper.chmod(0o755)
        return wrapper

    def paths(self):
        return self.dispatcher.resolve_paths(control_plane=self.root)

    def card(self, task_id, directory=None, **overrides):
        card = {
            "schema_version": "control_plane.task_card/1.0",
            "task_id": task_id,
            "requested_by": "Kaka",
            "task_mode": "READ_ONLY",
            "execution_authorized": False,
            "status": "pending",
            "objective": "read-only verification of a control-plane task",
            "prohibited_domains": list(PROTECTED_DOMAINS),
            "acceptance": ["state machine behaviour is verified"],
            "rollback": ["restore the task card from the archive receipt"],
        }
        card.update(overrides)
        target = Path(directory or self.pending) / "{0}.json".format(task_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return target

    def agent_receipt(self, task_id, body):
        path = self.receipts / "{0}_agent_receipt.md".format(task_id)
        path.write_text(body, encoding="utf-8")
        return path

    def run(self, monkeypatch, body="", exit_code=0, write_receipt=True):
        self.body_file.write_text(body, encoding="utf-8")
        monkeypatch.setenv("HERMES_BIN", str(self.fake_agent))
        monkeypatch.setenv("CONTROL_PLANE_ROOT", str(self.root))
        monkeypatch.setenv("CONTROL_PLANE_WORKDIR", str(self.root.parent))
        monkeypatch.setenv("FAKE_AGENT_BODY_FILE", str(self.body_file))
        monkeypatch.setenv("FAKE_AGENT_ARGV_FILE", str(self.argv_log))
        monkeypatch.setenv("FAKE_AGENT_EXIT_CODE", str(exit_code))
        monkeypatch.setenv("FAKE_AGENT_WRITE_RECEIPT", "1" if write_receipt else "0")
        return self.dispatcher.dispatch_pending(self.paths())

    def dispatcher_receipt(self, task_id):
        path = self.receipts / "{0}_dispatcher_receipt.md".format(task_id)
        return path.read_text(encoding="utf-8")

    def tmp_leftovers(self):
        return sorted(str(path) for path in self.tasks.rglob("*.tmp"))


@pytest.fixture()
def box(tmp_path, dispatcher):
    return Sandbox(tmp_path / "control_plane", dispatcher)


def markdown_receipt(task_id, status_line="| status | **`completed`** |"):
    return "\n".join(
        [
            "# Agent receipt",
            "",
            "| field | value |",
            "|---|---|",
            "| task_id | `{0}` |".format(task_id),
            status_line,
            "| protected_domains | none modified |",
            "",
        ]
    )


def card_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def card_status(path):
    return card_json(path)["status"]


def archive_dir(box, status):
    return box.tasks / status


# --------------------------------------------------------------------------- #
# receipt status parsing                                                      #
# --------------------------------------------------------------------------- #

PARSE_CASES = [
    ("table row", "| status | **`completed`** |", "declared", "completed"),
    ("bulleted colon", "- status: `awaiting_approval`", "declared", "awaiting_approval"),
    ("bold fullwidth colon", "- **status**：**`failed`**", "declared", "failed"),
    ("upper case", "Status: COMPLETED", "declared", "completed"),
    ("quoted json", '"status": "awaiting_approval"', "declared", "awaiting_approval"),
    ("trailing annotation", "status: completed (agent rc=0)", "declared", "completed"),
    ("non terminal value", "status: pending", "declared", "pending"),
    ("status_reason key", "status_reason: completed", "missing", None),
    ("prefixed key", "card status: pending", "missing", None),
    ("no status line", "files read: `control_plane/README.md`", "missing", None),
    ("fenced json only", '```json\n{ "status": "completed" }\n```', "missing", None),
    ("unrecognised value", "status: done", "unknown", None),
    (
        "ambiguous value",
        "status: completed, awaiting_approval, or failed",
        "unknown",
        None,
    ),
    (
        "two disagreeing lines",
        "- status: `completed`\n- status: `failed`",
        "conflict",
        None,
    ),
]


@pytest.mark.parametrize("label,text,state,status", PARSE_CASES)
def test_parse_receipt_status(dispatcher, label, text, state, status):
    parsed = dispatcher.parse_receipt_status(text)
    assert parsed.state == state, label
    assert parsed.status == status, label
    assert parsed.declared is (state == "declared")


def test_parse_ignores_fenced_blocks_but_reads_real_declarations(dispatcher):
    text = "\n".join(
        [
            "# Agent receipt",
            "",
            "```json",
            '{ "status": "completed" }',
            "```",
            "- status: `awaiting_approval`",
            "",
        ]
    )
    parsed = dispatcher.parse_receipt_status(text)
    assert parsed.state == "declared"
    assert parsed.status == "awaiting_approval"


# --------------------------------------------------------------------------- #
# explicit agent status drives the archive directory                          #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "status_line,expected",
    [
        ("- status: `completed`", "completed"),
        ("| status | **`awaiting_approval`** |", "awaiting_approval"),
        ("- **status**：**`failed`**", "failed"),
    ],
)
def test_explicit_agent_status_drives_archive_directory(box, monkeypatch, status_line, expected):
    task_id = "20260923_explicit_{0}".format(expected)
    box.card(task_id)
    outcomes = box.run(monkeypatch, markdown_receipt(task_id, status_line))

    assert [outcome.status for outcome in outcomes] == [expected]
    archived = box.tasks / expected / "{0}.json".format(task_id)
    assert archived.exists()
    assert card_status(archived) == expected
    for other in ("pending", "running", "completed", "awaiting_approval", "failed"):
        if other != expected:
            assert not (box.tasks / other / "{0}.json".format(task_id)).exists()
    assert box.tmp_leftovers() == []

    receipt = box.dispatcher_receipt(task_id)
    assert "- status: `{0}`".format(expected) in receipt
    assert "- status_authority: `agent_receipt.status`" in receipt
    assert "- agent_receipt_status_state: `declared`" in receipt
    assert "- agent_returncode: `0`" in receipt
    assert "- task_card_json_status: `{0}`".format(expected) in receipt
    assert "- task_card_json_status_synced: `true`" in receipt
    assert box.argv_log.exists()


def test_completed_requires_agent_receipt_status_and_zero_exit(box, monkeypatch):
    task_id = "20260923_completed_case"
    box.card(task_id)
    outcomes = box.run(monkeypatch, markdown_receipt(task_id, "| status | **`completed`** |"))

    assert outcomes[0].status == "completed"
    assert outcomes[0].authority == "agent_receipt.status"
    archived = box.completed / "{0}.json".format(task_id)
    assert archived.exists()
    assert not (box.running / "{0}.json".format(task_id)).exists()
    assert card_status(archived) == "completed"
    history = card_json(archived)["status_history"]
    assert [entry["status"] for entry in history] == ["running", "completed"]
    assert [entry["authority"] for entry in history] == [
        "dispatcher.dispatch",
        "agent_receipt.status",
    ]


# --------------------------------------------------------------------------- #
# unknown / missing / contradictory status is never archived as completed      #
# --------------------------------------------------------------------------- #

NEVER_COMPLETED_CASES = [
    ("missing_status", "- files read: `control_plane/README.md`", 0, True, "missing"),
    ("unknown_status", "- status: `done`", 0, True, "unknown"),
    (
        "conflicting_status",
        "- status: `completed`\n- status: `awaiting_approval`",
        0,
        True,
        "conflict",
    ),
    (
        "ambiguous_status",
        "- status: completed, awaiting_approval, or failed",
        0,
        True,
        "unknown",
    ),
    ("non_terminal_status", "- status: `pending`", 0, True, "declared"),
    ("completed_with_nonzero_exit", "- status: `completed`", 9, True, "declared"),
    ("no_receipt_file", "- status: `completed`", 0, False, "missing"),
]


@pytest.mark.parametrize(
    "label,status_line,exit_code,write_receipt,expected_state", NEVER_COMPLETED_CASES
)
def test_never_archived_as_completed(
    box, monkeypatch, label, status_line, exit_code, write_receipt, expected_state
):
    task_id = "20260923_{0}".format(label)
    box.card(task_id)
    body = markdown_receipt(task_id, status_line) if write_receipt else ""
    outcomes = box.run(monkeypatch, body, exit_code=exit_code, write_receipt=write_receipt)

    assert len(outcomes) == 1, label
    outcome = outcomes[0]
    assert outcome.status != "completed", label
    assert outcome.receipt_state == expected_state, label
    assert list(box.completed.glob("*.json")) == [], label
    assert not (box.completed / "{0}.json".format(task_id)).exists(), label

    archived = archive_dir(box, outcome.status) / "{0}.json".format(task_id)
    assert archived.exists(), label
    assert card_status(archived) == outcome.status, label

    receipt = box.dispatcher_receipt(task_id)
    assert "- status: `{0}`".format(outcome.status) in receipt, label
    assert "- agent_receipt_status_state: `{0}`".format(expected_state) in receipt, label
    assert "- task_card_json_status_synced: `true`" in receipt, label
    assert box.tmp_leftovers() == [], label


def test_awaiting_approval_receipt_archives_to_awaiting_approval(box, monkeypatch):
    task_id = "20260923_awaiting_receipt"
    box.card(task_id)
    outcomes = box.run(monkeypatch, markdown_receipt(task_id, "- status: `awaiting_approval`"))

    assert outcomes[0].status == "awaiting_approval"
    assert (box.awaiting / "{0}.json".format(task_id)).exists()
    assert not (box.completed / "{0}.json".format(task_id)).exists()


def test_failed_receipt_archives_to_failed(box, monkeypatch):
    task_id = "20260923_failed_receipt"
    box.card(task_id)
    outcomes = box.run(monkeypatch, markdown_receipt(task_id, "- status: `failed`"))

    assert outcomes[0].status == "failed"
    assert outcomes[0].authority == "agent_receipt.status"
    assert (box.failed / "{0}.json".format(task_id)).exists()
    assert not (box.completed / "{0}.json".format(task_id)).exists()


def test_missing_receipt_file_is_a_mechanical_failure(box, monkeypatch):
    task_id = "20260923_no_receipt"
    box.card(task_id)
    outcomes = box.run(monkeypatch, markdown_receipt(task_id, "- status: `completed`"), write_receipt=False)

    assert outcomes[0].status == "failed"
    assert outcomes[0].authority == "dispatcher.mechanics"
    assert (box.failed / "{0}.json".format(task_id)).exists()
    receipt = box.dispatcher_receipt(task_id)
    assert "- agent_receipt_status_state: `missing`" in receipt
    assert "- detail: " in receipt and "never archived as completed" in receipt


def test_archive_refuses_completed_without_agent_receipt_authority(box, dispatcher):
    task_id = "20260923_guard"
    card = box.card(task_id)
    with pytest.raises(ValueError):
        dispatcher.archive_card(
            card,
            box.paths(),
            "completed",
            dispatcher.AUTHORITY_MECHANICS,
            "mechanical facts only",
        )
    assert card.exists()
    assert card_status(card) == "pending"


def test_decide_archive_status_timeout_and_dispatch_error(dispatcher):
    status, authority, reason, state = dispatcher.decide_archive_status(timed_out=True, timeout=5)
    assert (status, authority, state) == ("failed", "dispatcher.mechanics", "not_read")
    assert "timed out" in reason

    status, authority, reason, state = dispatcher.decide_archive_status(
        dispatch_error=RuntimeError("boom")
    )
    assert (status, authority, state) == ("failed", "dispatcher.mechanics", "not_read")
    assert "boom" in reason


# --------------------------------------------------------------------------- #
# task-card JSON status synchronisation                                        #
# --------------------------------------------------------------------------- #

def test_archive_synchronises_task_json_status(box, monkeypatch):
    task_id = "20260923_json_sync"
    origin = box.card(task_id, objective="keep this objective", extra_field={"nested": [1, 2]})
    before = card_json(origin)

    box.run(monkeypatch, markdown_receipt(task_id, "- status: `completed`"))

    card = card_json(box.completed / "{0}.json".format(task_id))
    assert card["status"] == "completed"
    assert card["status_authority"] == "agent_receipt.status"
    assert card["status_reason"]
    datetime.fromisoformat(card["status_updated_at"])

    assert [entry["status"] for entry in card["status_history"]] == ["running", "completed"]
    assert card["status_history"][0]["previous_status"] == "pending"
    assert card["status_history"][1]["previous_status"] == "running"

    for key, value in before.items():
        if key == "status":
            continue
        assert card[key] == value, key
    assert box.tmp_leftovers() == []


def test_validation_failure_stops_at_approval_gate_and_syncs_json(box, monkeypatch):
    task_id = "20260923_unauthorized"
    box.card(task_id, execution_authorized=True)
    outcomes = box.run(monkeypatch, markdown_receipt(task_id, "- status: `completed`"))

    assert outcomes[0].status == "awaiting_approval"
    archived = box.awaiting / "{0}.json".format(task_id)
    assert archived.exists()
    assert not (box.completed / "{0}.json".format(task_id)).exists()
    card = card_json(archived)
    assert card["status"] == "awaiting_approval"
    assert card["status_authority"] == "dispatcher.validation"
    assert not box.argv_log.exists(), "the agent must not run for a card that fails validation"
    assert "- agent_returncode: `not_run`" in box.dispatcher_receipt(task_id)


def test_unparseable_task_card_is_failed_without_json_sync(box, monkeypatch):
    task_id = "20260923_broken_card"
    broken = box.pending / "{0}.json".format(task_id)
    broken.write_text("{ this is not json", encoding="utf-8")

    outcomes = box.run(monkeypatch, "")

    assert [outcome.status for outcome in outcomes] == ["failed"]
    archived = box.failed / "{0}.json".format(task_id)
    assert archived.read_text(encoding="utf-8") == "{ this is not json"
    receipt = box.dispatcher_receipt(task_id)
    assert "- task_card_json_status_synced: `false`" in receipt
    assert "- agent_returncode: `not_run`" in receipt
    assert not box.argv_log.exists(), "the agent must not run for an unreadable card"


# --------------------------------------------------------------------------- #
# no historical migration: only tasks/pending/ is scanned                      #
# --------------------------------------------------------------------------- #

def test_dispatcher_never_scans_or_migrates_archived_tasks(box, monkeypatch):
    historical = [
        (box.completed, "20260901_legacy_completed", "completed"),
        (box.failed, "20260901_legacy_failed", "failed"),
        (box.awaiting, "20260901_legacy_awaiting", "pending"),
        (box.running, "20260901_legacy_running", "pending"),
    ]
    snapshot = {}
    for folder, task_id, stored_status in historical:
        path = box.card(task_id, directory=folder, status=stored_status)
        legacy = box.agent_receipt(
            task_id, markdown_receipt(task_id, "- status: `completed`")
        )
        snapshot[path] = (path.read_text(encoding="utf-8"), path.stat().st_mtime_ns)
        snapshot[legacy] = (legacy.read_text(encoding="utf-8"), legacy.stat().st_mtime_ns)

    assert list(box.pending.glob("*.json")) == []

    outcomes = box.run(monkeypatch, "")
    assert outcomes == []
    assert not box.argv_log.exists(), "no agent may be invoked without a pending card"
    assert list(box.receipts.glob("*_dispatcher_receipt.md")) == []
    assert list(box.receipts.glob("*_dispatcher.log")) == []
    assert list(box.tasks.rglob("*.tmp")) == []

    for path, (text, mtime) in snapshot.items():
        assert path.exists(), path
        assert path.read_text(encoding="utf-8") == text, path
        assert path.stat().st_mtime_ns == mtime, path

    # The only card the dispatcher may touch is the new pending one.
    new_task_id = "20260923_only_pending"
    box.card(new_task_id)
    outcomes = box.run(monkeypatch, markdown_receipt(new_task_id, "- status: `completed`"))

    assert [outcome.task_id for outcome in outcomes] == [new_task_id]
    assert (box.completed / "{0}.json".format(new_task_id)).exists()
    for path, (text, mtime) in snapshot.items():
        assert path.read_text(encoding="utf-8") == text, path
        assert path.stat().st_mtime_ns == mtime, path
    assert list(box.receipts.glob("*_dispatcher_receipt.md")) == [
        box.receipts / "{0}_dispatcher_receipt.md".format(new_task_id)
    ]
