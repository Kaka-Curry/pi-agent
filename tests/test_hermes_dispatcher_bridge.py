#!/usr/bin/env python3
"""Contract, integration and negative tests for the Hermes dispatcher bridge.

Everything runs inside a temporary sandbox control plane and drives a *fake*
agent binary, so no real Hermes run and no LLM call is ever performed.  The
bridge is exercised through its CLI (subprocess) so the tests cover argument
handling, exit codes and the on-disk evidence trail exactly as the controller
would see them.

Required invariants (install card POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3):
  1.  receipt + rc0                  -> tasks/completed/
  2.  rc0, no receipt                -> tasks/failed/
  3.  receipt without status         -> tasks/awaiting_approval/
  4.  receipt completed + rc1        -> tasks/awaiting_approval/
  5.  missing agent binary           -> tasks/failed/
  6.  unrelated pending card         -> stays pending
  7.  duplicate task id              -> held without --overwrite
  8.  --overwrite                    -> needs a reason, leaves an audit record
  9.  expired request                -> rejected before any agent invocation
  10. protected-domain target        -> rejected before any agent invocation
  11. dispatch_pending               -> never called
  12. tests/test_control_plane_state_machine.py -> still green

Class-B non-business repository envelope (card
POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1): the declared scope may sit
inside exactly control_plane/, tests/ or docs/; everything else -- including
near-miss prefixes such as tests_old/ -- is refused by
``scope.inside_class_b_envelope`` before any agent is invoked.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROL_PLANE = REPO_ROOT / "control_plane"
BRIDGE = CONTROL_PLANE / "hermes_dispatcher_bridge.py"
DISPATCHER = CONTROL_PLANE / "task_dispatcher.py"
CONTRACTS = CONTROL_PLANE / "contracts"

PROTECTED_DOMAINS = (
    "holdings",
    "trading",
    "scoring_math",
    "production_scheduling",
    "publish_policy",
)

FAKE_AGENT_SOURCE = r'''"""Fake control-plane agent for the bridge tests.

Contract-compatible with the real dispatcher: it is invoked as
``<agent> -z <prompt>``, finds the receipt path inside the prompt, writes
exactly one agent receipt (content driven by environment variables) and exits
with the requested code.  Every invocation appends its argv to FAKE_AGENT_LOG so
tests can prove whether the agent ran at all.
"""
import os
import re
import sys
from pathlib import Path

argv = sys.argv[1:]
log = os.environ.get("FAKE_AGENT_LOG")
if log:
    with open(log, "a", encoding="utf-8") as handle:
        handle.write(repr(argv) + "\n")

prompt = ""
if "-z" in argv:
    prompt = argv[argv.index("-z") + 1]

receipt = os.environ.get("FAKE_AGENT_RECEIPT")
if not receipt:
    # The prompt embeds the card JSON (relative receipt_path) *and* the absolute
    # instruction line; the longest match is always the absolute one.
    matches = re.findall(r"(/[^\s]*_agent_receipt\.md)", prompt)
    receipt = max(matches, key=len) if matches else None

body = os.environ.get("FAKE_AGENT_BODY", "")
if body and receipt:
    Path(receipt).parent.mkdir(parents=True, exist_ok=True)
    Path(receipt).write_text(body, encoding="utf-8")

sys.exit(int(os.environ.get("FAKE_AGENT_EXIT", "0")))
'''


def load_bridge():
    spec = importlib.util.spec_from_file_location("hermes_bridge_under_test", BRIDGE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses need the module registered before exec_module runs.
    sys.modules["hermes_bridge_under_test"] = module
    spec.loader.exec_module(module)
    return module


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
    """Temporary control plane with a fake agent, driven through the bridge CLI."""

    def __init__(self, root: Path, lane_policy: str = "permitted"):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.lane_policy = lane_policy
        # The bridge loads <root>/task_dispatcher.py, so every sandbox gets a copy.
        self.dispatcher_path = self.root / "task_dispatcher.py"
        self.dispatcher_path.write_text(DISPATCHER.read_text(encoding="utf-8"), encoding="utf-8")
        for lane in (
            "queue/inbox",
            "queue/ready",
            "queue/blocked",
            "active",
            "tasks/pending",
            "tasks/running",
            "tasks/completed",
            "tasks/failed",
            "tasks/awaiting_approval",
            "receipts",
        ):
            (self.root / lane).mkdir(parents=True, exist_ok=True)
        # A-1c: the legacy `running` lane is closed unless a policy opens it.  The
        # default sandbox declares the compatibility authorization in its own root
        # so it can keep driving the dispatcher end to end; `lane_policy="blocked"`
        # reproduces the shipped production policy for the isolation test.
        self.policies = self.root / "policies"
        self.policies.mkdir(parents=True, exist_ok=True)
        (self.policies / LANE_POLICY_FILENAME).write_text(
            json.dumps(lane_policy_document(lane_policy), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        implementation = self.root / "fake_agent_impl.py"
        implementation.write_text(FAKE_AGENT_SOURCE, encoding="utf-8")
        self.agent = self.root / "fake_agent"
        self.agent.write_text(
            '#!/bin/sh\nexec "{0}" "{1}" "$@"\n'.format(sys.executable, implementation),
            encoding="utf-8",
        )
        self.agent.chmod(0o755)
        self.agent_log = self.root / "agent_argv.log"
        self.body_file = self.root / "agent_body.md"

    # -- fixtures -----------------------------------------------------------
    def authorization_doc(self, task_id, filename="CONTROLLER-AUTHORIZATION.md"):
        """Controller-issued document that must already exist on disk."""
        path = self.root / "active" / filename
        path.write_text(
            "# Controller authorization (test fixture)\n\n"
            "- Task ID: {0}\n- Issued by: Polaris controller (test)\n".format(task_id),
            encoding="utf-8",
        )
        return path

    def request_text(
        self,
        task_id,
        *,
        mode="READ_ONLY",
        approval_class="B",
        expires_at=None,
        authorization=True,
        execute_agent="Hermes",
        authorization_ref=None,
        targets=("control_plane/receipts/",),
        allowed_paths=("control_plane/receipts/",),
        non_goals=True,
        stop_conditions=True,
        acceptance=True,
        rollback=True,
        execution_authorized=None,
    ):
        if expires_at is None:
            expires_at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(timespec="seconds")
        blocks = {
            "controller_id": "polaris-controller",
            "authorized_by": "Kaka",
            "authorization_ref": authorization_ref
            if authorization_ref is not None
            else "control_plane/active/CONTROLLER-AUTHORIZATION.md",
            "authorized_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "expires_at": expires_at,
            "approval_class": approval_class,
            "task_mode": mode,
            "execution_agent": execute_agent,
        }
        if acceptance:
            blocks["acceptance"] = ["the bridge handoff is proven by the dispatcher receipt"]
        if rollback:
            blocks["rollback"] = "delete the staged card and the bridge artifacts for this task id"
        if execution_authorized is not None:
            blocks["execution_authorized"] = execution_authorized
        auth_marker = (
            "## Controller authorization\n\n```json\n"
            + json.dumps(blocks, ensure_ascii=False, indent=2)
            + "\n```\n"
            if authorization
            else ""
        )
        goals = "- No writes outside control_plane/.\n" if non_goals else ""
        stops = "- Any requested write outside control_plane/.\n" if stop_conditions else ""
        return (
            "# Structured Task Request (INBOX)\n\n"
            "- Task ID: {task_id}\n"
            "- Status: INBOX\n"
            "- Requested by: Kaka\n"
            "- Requested at: {now}\n"
            "- Objective: bridge integration test for {task_id}\n\n"
            "## Declared target set\n\n{targets}\n\n"
            "## Authorized write scope (allowed_paths)\n\n{allowed}\n\n"
            "## Non-goals\n\n{goals}\n"
            "## Stop conditions\n\n{stops}\n"
            "## Expected receipt path\n\n- control_plane/receipts/{task_id}_agent_receipt.md\n\n"
            "{auth}".format(
                task_id=task_id,
                now=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                targets="\n".join("- {0}".format(item) for item in targets),
                allowed="\n".join("- {0}".format(item) for item in allowed_paths),
                goals=goals,
                stops=stops,
                auth=auth_marker,
            )
        )

    def write_request(self, task_id, *, filename=None, **kwargs):
        path = self.root / "queue" / "inbox" / (
            filename or "{0}__{1}__INBOX.md".format("20260924-120000", task_id)
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.request_text(task_id, **kwargs), encoding="utf-8")
        return path

    # -- driving the bridge -------------------------------------------------
    def run_bridge(self, inbox, *extra, agent="default", set_env=None):
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(Path.home()),
            "PYTHONPATH": "",
        }
        if agent == "default":
            env["FAKE_AGENT_LOG"] = str(self.agent_log)
        command = [
            sys.executable,
            str(BRIDGE),
            "--inbox",
            str(inbox),
            "--control-plane-root",
            str(self.root),
            "--hermes-bin",
            str(self.agent) if agent == "default" else str(agent),
        ]
        command.extend(extra)
        if set_env:
            env.update(set_env)
        completed = subprocess.run(command, capture_output=True, text=True, env=env, timeout=120)
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError:  # pragma: no cover - reported in the assertion below
            payload = {"_stdout": completed.stdout, "_stderr": completed.stderr}
        return completed.returncode, payload, completed.stderr

    # -- assertions helpers -------------------------------------------------
    def lane(self, name):
        return sorted(item.name for item in (self.root / "tasks" / name).glob("*.json"))

    def snapshot(self):
        """Every path under the sandbox root: proves a run wrote nothing at all."""
        return sorted(str(item.relative_to(self.root)) for item in self.root.rglob("*"))

    def tree_digest(self):
        """sha256 over every sandbox path *and* file content: proves no byte moved."""
        digest = hashlib.sha256()
        for item in sorted(self.root.rglob("*")):
            digest.update(str(item.relative_to(self.root)).encode("utf-8"))
            digest.update(b"\x00")
            if item.is_file():
                digest.update(item.read_bytes())
            digest.update(b"\x01")
        return digest.hexdigest()

    def agent_invocations(self):
        if not self.agent_log.exists():
            return []
        return [line for line in self.agent_log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def receipt_body(self, task_id, status="completed", extra=""):
        return (
            "# Agent receipt\n\n- task_id: {0}\n- status: {1}\n{2}\n"
            "- files read: none\n- files written: none\n"
            "- no protected domain was modified\n".format(task_id, status, extra)
        )


@pytest.fixture()
def sandbox(tmp_path):
    return Sandbox(tmp_path / "control_plane")


@pytest.fixture()
def blocked_sandbox(tmp_path):
    """A sandbox carrying the shipped lane policy: the legacy lane is closed."""
    return Sandbox(tmp_path / "control_plane_blocked", lane_policy="blocked")


# --------------------------------------------------------------------------- #
# 1 - 5: the dispatcher state machine, reached through the bridge
# --------------------------------------------------------------------------- #
def test_receipt_with_rc0_archives_to_completed(sandbox):
    task_id = "BRIDGE-CASE-COMPLETED"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    sandbox.body_file.write_text(sandbox.receipt_body(task_id), encoding="utf-8")
    rc, payload, _ = sandbox.run_bridge(
        inbox, set_env={"FAKE_AGENT_BODY_FILE": "x", "FAKE_AGENT_BODY": sandbox.receipt_body(task_id)}
    )
    assert rc == 0, payload
    assert payload["status"] == "completed"
    assert payload["status_authority"] == "agent_receipt.status"
    assert payload["card_json_status"] == "completed"
    assert sandbox.lane("completed") == ["BRIDGE-CASE-COMPLETED.json"]
    assert sandbox.lane("pending") == []
    assert sandbox.lane("awaiting_approval") == []
    assert (sandbox.root / "receipts" / (task_id + "_agent_receipt.md")).is_file()
    assert payload["archive_path"] == "tasks/completed/{0}.json".format(task_id)


def test_rc0_without_receipt_fails(sandbox):
    task_id = "BRIDGE-CASE-NORECEIPT"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    rc, payload, _ = sandbox.run_bridge(inbox)  # fake agent writes nothing
    assert rc == 4, payload
    assert payload["status"] == "failed"
    assert payload["status_authority"] == "dispatcher.mechanics"
    assert "receipt" in (payload["detail"] or "")
    assert sandbox.lane("failed") == ["BRIDGE-CASE-NORECEIPT.json"]
    assert sandbox.agent_invocations(), "the agent should still have been invoked"


def test_receipt_without_status_is_held(sandbox):
    task_id = "BRIDGE-CASE-NOSTATUS"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    body = "# Agent receipt\n\n- task_id: {0}\n- files read: none\n".format(task_id)
    rc, payload, _ = sandbox.run_bridge(inbox, set_env={"FAKE_AGENT_BODY": body})
    assert rc == 3, payload
    assert payload["status"] == "awaiting_approval"
    assert sandbox.lane("awaiting_approval") == ["BRIDGE-CASE-NOSTATUS.json"]
    assert "status" in (payload["detail"] or "")


def test_receipt_completed_with_rc1_is_held(sandbox):
    task_id = "BRIDGE-CASE-CONTRADICTION"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    rc, payload, _ = sandbox.run_bridge(
        inbox,
        set_env={
            "FAKE_AGENT_BODY": sandbox.receipt_body(task_id, status="completed"),
            "FAKE_AGENT_EXIT": "1",
        },
    )
    assert rc == 3, payload
    assert payload["status"] == "awaiting_approval"
    assert sandbox.lane("awaiting_approval") == ["BRIDGE-CASE-CONTRADICTION.json"]
    assert payload["agent_receipt_path"].endswith("_agent_receipt.md")


def test_missing_agent_binary_fails(sandbox):
    task_id = "BRIDGE-CASE-NOAGENT"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    rc, payload, _ = sandbox.run_bridge(inbox, agent=sandbox.root / "does-not-exist")
    assert rc == 4, payload
    assert payload["status"] == "failed"
    assert "No such file" in (payload["detail"] or "") or "Exception" in (payload["detail"] or "")
    assert sandbox.lane("failed") == ["BRIDGE-CASE-NOAGENT.json"]
    assert sandbox.agent_invocations() == []


# --------------------------------------------------------------------------- #
# 6 - 8: queue hygiene
# --------------------------------------------------------------------------- #
def test_unrelated_pending_card_is_not_dispatched(sandbox):
    unrelated = sandbox.root / "tasks" / "pending" / "UNRELATED-CARD.json"
    unrelated.write_text(
        json.dumps(
            {
                "schema_version": "control_plane.task_card/1.0",
                "task_id": "UNRELATED-CARD",
                "requested_by": "someone-else",
                "task_mode": "READ_ONLY",
                "execution_authorized": False,
                "status": "pending",
                "objective": "a card the bridge must never touch",
                "prohibited_domains": list(PROTECTED_DOMAINS),
                "acceptance": ["untouched"],
                "rollback": "n/a",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    task_id = "BRIDGE-CASE-SWEEP"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    rc, payload, _ = sandbox.run_bridge(inbox, set_env={"FAKE_AGENT_BODY": sandbox.receipt_body(task_id)})
    assert rc == 0, payload
    assert unrelated.is_file(), "the unrelated card must still be in tasks/pending/"
    assert sandbox.lane("pending") == ["UNRELATED-CARD.json"]
    assert sandbox.lane("completed") == ["BRIDGE-CASE-SWEEP.json"]
    assert len(sandbox.agent_invocations()) == 1, "exactly one dispatch, one agent run"


def test_duplicate_task_id_is_held_without_overwrite(sandbox):
    task_id = "BRIDGE-CASE-DUPLICATE"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    existing = sandbox.root / "tasks" / "pending" / (task_id + ".json")
    existing.write_text('{"task_id": "%s", "objective": "first version"}\n' % task_id, encoding="utf-8")
    before = existing.read_text(encoding="utf-8")
    rc, payload, _ = sandbox.run_bridge(inbox, set_env={"FAKE_AGENT_BODY": sandbox.receipt_body(task_id)})
    assert rc == 3, payload
    assert payload["gate"]["decision"] == "HOLD"
    assert "already exists" in (payload["detail"] or "")
    assert existing.read_text(encoding="utf-8") == before, "the existing card must not be rewritten"
    assert sandbox.agent_invocations() == [], "no agent run for a held request"
    assert (sandbox.root / "receipts" / (task_id + "_bridge_audit.jsonl")).is_file()


def test_overwrite_requires_reason_and_leaves_audit_record(sandbox):
    task_id = "BRIDGE-CASE-OVERWRITE"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    existing = sandbox.root / "tasks" / "pending" / (task_id + ".json")
    existing.write_text('{"task_id": "%s", "objective": "first version"}\n' % task_id, encoding="utf-8")

    # --overwrite without a reason is refused before any dispatch
    rc, payload, _ = sandbox.run_bridge(inbox, "--overwrite")
    assert rc == 1, payload
    assert payload["status"] == "usage_error"
    assert existing.read_text(encoding="utf-8").startswith('{"task_id"')
    assert sandbox.agent_invocations() == []

    # --overwrite with a reason replaces the card and records what was replaced
    rc, payload, _ = sandbox.run_bridge(
        inbox,
        "--overwrite",
        "--overwrite-reason",
        "card was filed against a superseded objective",
        set_env={"FAKE_AGENT_BODY": sandbox.receipt_body(task_id)},
    )
    assert rc == 0, payload
    assert payload["overwrite"]["reason"] == "card was filed against a superseded objective"
    assert payload["overwrite"]["sha256"]
    assert payload["overwrite"]["path"] == "tasks/pending/{0}.json".format(task_id)
    audit_lines = (sandbox.root / "receipts" / (task_id + "_bridge_audit.jsonl")).read_text(
        encoding="utf-8"
    ).strip().splitlines()
    assert len(audit_lines) >= 1
    records = [json.loads(line) for line in audit_lines]
    overwritten = [item for item in records if item.get("overwrite")]
    assert overwritten, records
    record = overwritten[-1]
    assert record["overwrite"]["reason"] == "card was filed against a superseded objective"
    assert record["card_sha256"]


# --------------------------------------------------------------------------- #
# 9 - 10: refusal before the agent is ever invoked
# --------------------------------------------------------------------------- #
def test_expired_request_never_invokes_agent(sandbox):
    task_id = "BRIDGE-CASE-EXPIRED"
    sandbox.authorization_doc(task_id)
    past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(timespec="seconds")
    inbox = sandbox.write_request(task_id, expires_at=past)
    rc, payload, _ = sandbox.run_bridge(inbox, set_env={"FAKE_AGENT_BODY": sandbox.receipt_body(task_id)})
    assert rc == 3, payload
    assert payload["gate"]["decision"] == "HOLD"
    assert "expired" in (payload["detail"] or "")
    assert sandbox.agent_invocations() == []
    assert sandbox.lane("pending") == []
    assert (sandbox.root / "tasks" / "pending" / (task_id + ".json")).exists() is False
    blocked = list((sandbox.root / "queue" / "blocked").glob("*__{0}__HOLD.md".format(task_id)))
    assert len(blocked) == 1


def test_protected_domain_target_never_invokes_agent(sandbox):
    task_id = "BRIDGE-CASE-PROTECTED"
    sandbox.authorization_doc(task_id)
    for declared in ("control_plane/holdings/", "control_plane/data/trading/"):
        inbox = sandbox.write_request(task_id, targets=(declared,), allowed_paths=(declared,))
        rc, payload, _ = sandbox.run_bridge(inbox, set_env={"FAKE_AGENT_BODY": sandbox.receipt_body(task_id)})
        assert rc == 2, payload
        assert payload["gate"]["decision"] == "REJECT"
        failed = [check["name"] for check in payload["gate"]["checks"] if not check["ok"]]
        assert "protected_domain" in failed, failed
    assert sandbox.agent_invocations() == []
    assert sandbox.lane("pending") == []
    assert sandbox.lane("completed") == []


# --------------------------------------------------------------------------- #
# 11 - 12: structural guarantees
# --------------------------------------------------------------------------- #
def test_bridge_never_calls_dispatch_pending(sandbox, monkeypatch):
    """Two proofs: a behavioural one (dispatch_pending booby-trapped) and a static one."""
    bridge = load_bridge()

    def boom(*args, **kwargs):  # pragma: no cover - only runs if the bridge misbehaves
        raise AssertionError("the bridge must never sweep the pending queue")

    source = BRIDGE.read_text(encoding="utf-8")
    calls = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "dispatch_pending"
    ]
    assert not calls, "hermes_dispatcher_bridge.py must never call dispatch_pending()"

    dispatcher = bridge.load_dispatcher(sandbox.root)
    monkeypatch.setattr(dispatcher, "dispatch_pending", boom)
    task_id = "BRIDGE-CASE-NOSWEEP"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    # run_bridge spawns a fresh interpreter, so prove the trap in-process as well
    request = bridge.read_request(inbox)
    request["request_path"] = str(inbox)
    gate = bridge.evaluate_gate(request, sandbox.root, datetime.now(timezone.utc).astimezone())
    assert gate.decision == "DISPATCH"
    paths = dispatcher.resolve_paths(control_plane=sandbox.root)
    card = bridge.build_card(
        request,
        sandbox.root,
        request["authorization"],
        created_at="2026-09-24T12:00:00+00:00",
        expires_at=request["authorization"]["expires_at"],
        timeout=900,
        workdir=None,
    )
    bridge.validate_card_shape(card)
    card_path = sandbox.root / "tasks" / "pending" / (task_id + ".json")
    card_path.write_text(json.dumps(card, indent=2), encoding="utf-8")
    monkeypatch.setenv("FAKE_AGENT_BODY", sandbox.receipt_body(task_id))
    monkeypatch.setenv("FAKE_AGENT_LOG", str(sandbox.agent_log))
    outcome = dispatcher.dispatch_card(
        card_path, paths, hermes_bin=sandbox.agent, timeout=60, workdir=sandbox.root.parent
    )
    assert outcome.status == "completed", outcome.detail
    assert sandbox.lane("completed") == ["BRIDGE-CASE-NOSWEEP.json"]


def test_bridge_route_cannot_write_the_legacy_running_lane(blocked_sandbox):
    """A-1c scope (c): the live bridge route cannot claim or move a running card.

    The sandbox carries the *shipped* lane policy (``blocked``), so the bridge may
    stage its card -- that is ingress, not dispatch -- but its dispatch leg must be
    refused, and a refusal writes nothing: no card in ``tasks/running/``, no archive
    lane, no dispatcher log, no agent receipt, and the agent is never invoked.
    """
    task_id = "BRIDGE-CASE-LANE-CLOSED"
    blocked_sandbox.authorization_doc(task_id)
    inbox = blocked_sandbox.write_request(task_id)

    rc, payload, _ = blocked_sandbox.run_bridge(inbox)

    # the refusal, reported with the gate as its authority
    assert rc == 4, payload
    assert payload["status"] == "blocked"
    assert payload["status_authority"] == "dispatcher.running_lane_gate"
    assert payload["card_json_status"] == "pending"
    assert "does not permit the legacy running lane" in payload["detail"]
    # the card the bridge staged is the card that stays put, untouched by the dispatcher
    assert payload["archive_path"] == payload["card_path"] == "tasks/pending/{0}.json".format(task_id)

    # nothing was claimed, moved or archived
    assert blocked_sandbox.lane("running") == []
    assert blocked_sandbox.lane("completed") == []
    assert blocked_sandbox.lane("failed") == []
    assert blocked_sandbox.lane("awaiting_approval") == []
    assert blocked_sandbox.lane("pending") == [task_id + ".json"]

    # the dispatch leg wrote no evidence of its own, and never reached the agent
    assert not (blocked_sandbox.root / "receipts" / (task_id + "_dispatcher.log")).exists()
    assert not (blocked_sandbox.root / "receipts" / (task_id + "_dispatcher_receipt.md")).exists()
    assert not (blocked_sandbox.root / "receipts" / (task_id + "_agent_receipt.md")).exists()
    assert blocked_sandbox.agent_invocations() == []

    # the staged card carries no verdict from the dispatcher
    card = json.loads(
        (blocked_sandbox.root / "tasks" / "pending" / (task_id + ".json")).read_text(encoding="utf-8")
    )
    assert card["status"] == "pending"
    assert "status_history" not in card
    assert "status_authority" not in card


def test_state_machine_suite_still_passes():
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests/test_control_plane_state_machine.py"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "failed" not in completed.stdout.split("\n")[-1] or "0 failed" in completed.stdout


# --------------------------------------------------------------------------- #
# extra contract coverage
# --------------------------------------------------------------------------- #
def test_missing_controller_authorization_is_rejected(sandbox):
    task_id = "BRIDGE-CASE-NOAUTH"
    inbox = sandbox.write_request(task_id, authorization=False)
    rc, payload, _ = sandbox.run_bridge(inbox)
    assert rc == 2, payload
    assert payload["gate"]["decision"] == "REJECT"
    assert "authorization" in (payload["detail"] or "")
    assert sandbox.agent_invocations() == []
    assert sandbox.lane("pending") == []


def test_request_outside_the_inbox_lane_is_refused(sandbox):
    task_id = "BRIDGE-CASE-OUTSIDE"
    sandbox.authorization_doc(task_id)
    stray = sandbox.root / "not-the-inbox__{0}__INBOX.md".format(task_id)
    stray.write_text(sandbox.request_text(task_id), encoding="utf-8")
    rc, payload, _ = sandbox.run_bridge(stray)
    assert rc == 1, payload
    assert payload["status"] == "usage_error"
    assert "queue/inbox" in (payload["detail"] or "")
    assert sandbox.agent_invocations() == []


def test_approval_class_above_ceiling_is_rejected(sandbox):
    task_id = "BRIDGE-CASE-CLASS-C"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id, approval_class="C")
    rc, payload, _ = sandbox.run_bridge(inbox)
    assert rc == 2, payload
    assert "ceiling" in (payload["detail"] or "")
    assert sandbox.agent_invocations() == []


def test_wrong_execution_agent_is_rejected(sandbox):
    task_id = "BRIDGE-CASE-WRONG-AGENT"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id, execute_agent="some-other-agent")
    rc, payload, _ = sandbox.run_bridge(inbox)
    assert rc == 2, payload
    assert "execution_agent" in (payload["detail"] or "")
    assert sandbox.agent_invocations() == []


# --------------------------------------------------------------------------- #
# Controlled executor vocabulary (card POLARIS-EXECUTION-AGENT-ENVELOPE-V1):
# the hands belong to Hermes and Cursor only.  Perplexity is a designer /
# planning-only identity: it is never a permitted execution_agent, at any
# casing and in any task mode.  Assertion semantics = exclusion (option S1).
# --------------------------------------------------------------------------- #
CONTROLLED_EXECUTION_AGENTS = ("Hermes", "Cursor")
PLANNING_ONLY_IDENTITIES = ("Perplexity", "perplexity", "PERPLEXITY", "Perplexity Pro", "Claude Code")


def load_service():
    """The bridge service module, loaded by path (no sys.path side effects)."""
    spec = importlib.util.spec_from_file_location(
        "polaris_service_under_test", CONTROL_PLANE / "runtime" / "polaris_bridge_service.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["polaris_service_under_test"] = module
    spec.loader.exec_module(module)
    return module


def test_the_controlled_executor_vocabulary_is_exactly_hermes_and_cursor():
    """T2/positive: the executor vocabulary is a policy constant, not a card field."""
    bridge = load_bridge()
    assert tuple(bridge.ALLOWED_EXECUTION_AGENTS) == CONTROLLED_EXECUTION_AGENTS


@pytest.mark.parametrize("agent", CONTROLLED_EXECUTION_AGENTS)
def test_permitted_executor_identity_is_dispatched_in_every_task_mode(sandbox, agent):
    """T2/positive: both controlled identities clear the gate with execution authority."""
    task_id = "BRIDGE-CASE-PERMITTED-{0}".format(agent.upper())
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(
        task_id,
        mode="EXECUTION_AUTHORIZED",
        execute_agent=agent,
        execution_authorized=True,
    )
    rc, payload, _ = sandbox.run_bridge(inbox, "--dry-run")
    assert rc == 5, payload
    assert payload["status"] == "dry_run_ready"
    assert failed_checks(payload) == [], failed_checks(payload)
    assert scope_check(payload)["ok"] is True
    assert sandbox.agent_invocations() == []


@pytest.mark.parametrize("agent", PLANNING_ONLY_IDENTITIES)
@pytest.mark.parametrize("mode", ("PROPOSAL_ONLY", "EXECUTION_AUTHORIZED", "READ_ONLY"))
def test_planning_only_identity_is_never_a_permitted_execution_agent(sandbox, agent, mode):
    """T1/exclusion: perplexity is refused as execution_agent in every task mode.

    Even a PROPOSAL_ONLY card may not carry a planning-only identity as its
    execution_agent: such an identity may only be the *source* of a proposal
    (requested_by / provenance), never the addressee of a dispatch.
    """
    task_id = "BRIDGE-CASE-PLANNING-ONLY"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(
        task_id,
        mode=mode,
        execute_agent=agent,
        execution_authorized=(mode == "EXECUTION_AUTHORIZED") or None,
    )
    rc, payload, _ = sandbox.run_bridge(inbox)
    assert rc == 2, payload
    assert failed_checks(payload) == ["execution_agent"], failed_checks(payload)
    assert sandbox.agent_invocations() == []


def test_the_exclusion_is_reported_under_the_renamed_reason_code():
    """T1/T4: the refusal is an advertised, contract-listed reason code."""
    service = load_service()
    assert service.CHECK_REASON_CODES["execution_agent"] == "execution_agent_not_permitted"
    assert service.REASON_EXECUTION_AGENT_NOT_PERMITTED == "execution_agent_not_permitted"
    assert not hasattr(service, "REASON_EXECUTION_AGENT_NOT_HERMES"), (
        "the pre-rename constant must not survive the controlled-vocabulary card"
    )
    contract = json.loads(
        (CONTRACTS / "polaris_bridge_service_v0.json").read_text(encoding="utf-8")
    )
    assert "execution_agent_not_permitted" in contract["reason_codes"]
    assert "execution_agent_not_hermes" not in contract["reason_codes"], (
        "a planning-only identity is not a special case of 'not Hermes': the code is 'not permitted'"
    )


def test_perplexity_is_absent_from_every_machine_readable_whitelist():
    """T5: the whitelist is locked -- a designer identity can never enter it."""
    bridge = load_bridge()
    normalized = {name.strip().lower() for name in bridge.ALLOWED_EXECUTION_AGENTS}
    assert "perplexity" not in normalized, normalized
    assert normalized == {"hermes", "cursor"}, normalized

    contract = json.loads(
        (CONTRACTS / "polaris_bridge_service_v0.json").read_text(encoding="utf-8")
    )
    declared = [name.strip().lower() for name in contract["request_contract"]["permitted_execution_agents"]]
    assert "perplexity" not in declared, declared
    assert set(declared) == normalized, (declared, normalized)

    task_schema = json.loads(
        (CONTRACTS / "hermes_bridge_task.schema.json").read_text(encoding="utf-8")
    )
    schema_text = json.dumps(task_schema).lower()
    assert "permitted execution_agent" in schema_text, (
        "the card schema must describe the controlled executor vocabulary"
    )


def test_authorization_ref_must_exist_on_disk(sandbox):
    task_id = "BRIDGE-CASE-BADREF"
    inbox = sandbox.write_request(
        task_id, authorization_ref="control_plane/active/DOES-NOT-EXIST.md"
    )
    rc, payload, _ = sandbox.run_bridge(inbox)
    assert rc == 2, payload
    assert "authorization_ref" in (payload["detail"] or "")
    assert sandbox.agent_invocations() == []


def failed_checks(payload):
    return [check["name"] for check in payload["gate"]["checks"] if not check["ok"]]


def scope_check(payload):
    for check in payload["gate"]["checks"]:
        if check["name"] == "scope.inside_class_b_envelope":
            return check
    raise AssertionError("the gate did not emit a scope envelope check: {0}".format(payload["gate"]))


def test_declared_scope_outside_the_envelope_is_rejected(sandbox):
    task_id = "BRIDGE-CASE-OUTSIDESCOPE"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(
        task_id, targets=("../data/holdings.json",), allowed_paths=("../data/holdings.json",)
    )
    rc, payload, _ = sandbox.run_bridge(inbox)
    assert rc == 2, payload
    assert "scope.inside_class_b_envelope" in failed_checks(payload), failed_checks(payload)
    assert sandbox.agent_invocations() == []


# --------------------------------------------------------------------------- #
# Class-B non-business repository envelope: control_plane/, tests/, docs/
# (card POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1, acceptance items 1-8)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "declared",
    (
        "control_plane/receipts/",
        "tests/test_hermes_dispatcher_bridge.py",
        "docs/hermes_dispatcher_bridge.md",
    ),
)
def test_envelope_admits_every_permitted_root(sandbox, declared):
    """Positive: each of the three Class-B roots passes the scope envelope."""
    task_id = "BRIDGE-CASE-ENVELOPE-IN"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id, targets=(declared,), allowed_paths=(declared,))
    rc, payload, _ = sandbox.run_bridge(inbox, "--dry-run")
    assert rc == 5, payload
    assert payload["status"] == "dry_run_ready"
    assert scope_check(payload)["ok"] is True, scope_check(payload)
    assert failed_checks(payload) == [], failed_checks(payload)
    assert sandbox.agent_invocations() == []


def test_envelope_admits_a_request_declaring_tests_and_docs_together(sandbox):
    """The V1-3 shape: one request declaring both a tests/ and a docs/ file."""
    task_id = "BRIDGE-CASE-ENVELOPE-V13"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(
        task_id,
        targets=("tests/test_hermes_dispatcher_bridge.py", "docs/hermes_dispatcher_bridge.md"),
        allowed_paths=("tests/test_hermes_dispatcher_bridge.py", "docs/hermes_dispatcher_bridge.md"),
    )
    before = sandbox.tree_digest()
    rc, payload, _ = sandbox.run_bridge(inbox, "--dry-run")
    assert rc == 5, payload
    assert scope_check(payload)["ok"] is True, scope_check(payload)
    assert "scope.inside_class_b_envelope" not in failed_checks(payload), failed_checks(payload)
    assert sandbox.tree_digest() == before, "dry-run must not write a single byte"
    assert sandbox.agent_invocations() == []


def test_gate_labels_the_scope_check_as_the_class_b_envelope(sandbox):
    task_id = "BRIDGE-CASE-ENVELOPE-LABEL"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id, targets=("tests/x.py",), allowed_paths=("tests/x.py",))
    rc, payload, _ = sandbox.run_bridge(inbox, "--dry-run")
    assert rc == 5, payload
    names = [check["name"] for check in payload["gate"]["checks"]]
    assert "scope.inside_class_b_envelope" in names
    assert "scope.inside_control_plane" not in names, names


@pytest.mark.parametrize(
    "declared",
    (
        "output/audit/probe.md",
        "adaptive_factor_search/engine.py",
        "tests_old/test_legacy.py",
        "docs_archive/old.md",
        "control_plane_backup/x.md",
    ),
)
def test_paths_outside_the_envelope_are_rejected_before_agent_invocation(sandbox, declared):
    """Negative: outside all three roots, plus near-miss prefixes that must not slip in."""
    task_id = "BRIDGE-CASE-ENVELOPE-OUT"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id, targets=(declared,), allowed_paths=(declared,))
    rc, payload, _ = sandbox.run_bridge(inbox)
    assert rc == 2, payload
    assert "scope.inside_class_b_envelope" in failed_checks(payload), failed_checks(payload)
    assert sandbox.lane("pending") == []
    assert sandbox.agent_invocations() == []


@pytest.mark.parametrize(
    "declared",
    ("/etc/passwd", "~/secrets.txt", "../outside.md", "tests/../../outside.md", "docs/../holdings.json"),
)
def test_absolute_and_traversal_paths_are_rejected_before_agent_invocation(sandbox, declared):
    task_id = "BRIDGE-CASE-ENVELOPE-SHAPE"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id, targets=(declared,), allowed_paths=(declared,))
    rc, payload, _ = sandbox.run_bridge(inbox)
    assert rc == 2, payload
    assert "scope.inside_class_b_envelope" in failed_checks(payload), failed_checks(payload)
    assert sandbox.agent_invocations() == []


@pytest.mark.parametrize(
    "declared",
    ("tests/cases/holdings_snapshot.json", "docs/trading/notes.md", "tests/scoring_math/test_rank.py"),
)
def test_protected_domains_are_rejected_even_under_an_allowed_root(sandbox, declared):
    """A protected domain stays refused even when the path shape sits in the envelope."""
    task_id = "BRIDGE-CASE-ENVELOPE-DOMAIN"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id, targets=(declared,), allowed_paths=(declared,))
    rc, payload, _ = sandbox.run_bridge(inbox)
    assert rc == 2, payload
    assert "protected_domain" in failed_checks(payload), failed_checks(payload)
    assert scope_check(payload)["ok"] is True, "the envelope admitted the path shape"
    assert sandbox.agent_invocations() == []


@pytest.mark.parametrize("value", ("", "   ", "..", "/abs", "~", "tests_old/x.py", "docs_archive/x.md"))
def test_path_shape_violation_refuses_malformed_and_out_of_envelope_paths(value):
    bridge = load_bridge()
    assert bridge._path_shape_violation(value) is not None, value


@pytest.mark.parametrize(
    "value",
    ("control_plane/", "control_plane/receipts/x.md", "tests/x.py", "docs/x.md"),
)
def test_path_shape_violation_admits_the_three_roots(value):
    bridge = load_bridge()
    assert bridge._path_shape_violation(value) is None, value


def test_queue_records_and_card_are_written_for_a_dispatched_run(sandbox):
    task_id = "BRIDGE-CASE-RECORDS"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    rc, payload, _ = sandbox.run_bridge(
        inbox, set_env={"FAKE_AGENT_BODY": sandbox.receipt_body(task_id)}
    )
    assert rc == 0, payload
    ready = list((sandbox.root / "queue" / "ready").glob("*__{0}__READY.md".format(task_id)))
    assert len(ready) == 1, "the ready lane record must be written before dispatch"
    assert "## Controller authorization" in ready[0].read_text(encoding="utf-8")
    active = sandbox.root / "active" / (task_id + ".md")
    assert active.is_file(), "the active task record must be written before dispatch"
    text = active.read_text(encoding="utf-8")
    assert task_id in text and "control_plane/receipts/" in text

    # the archived card is the conformant card the bridge wrote
    archived = json.loads((sandbox.root / "tasks" / "completed" / (task_id + ".json")).read_text(encoding="utf-8"))
    for key in ("schema_version", "execution_authorized", "task_mode", "objective", "allowed_paths",
                "protected_domains", "prohibited_domains", "acceptance", "rollback", "expires_at",
                "approval_class", "targets"):
        assert key in archived, "archived card is missing {0}".format(key)
    assert archived["execution_authorized"] is False
    assert archived["schema_version"] == "control_plane.task_card/1.0"
    assert archived["bridge_contract"]["single_card_dispatch_only"] is True
    assert set(PROTECTED_DOMAINS).issubset(set(archived["prohibited_domains"]))


def test_stage_only_writes_the_card_but_does_not_dispatch(sandbox):
    task_id = "BRIDGE-CASE-STAGE"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    rc, payload, _ = sandbox.run_bridge(inbox, "--stage-only")
    assert rc == 5, payload
    assert payload["status"] == "staged"
    assert payload["status_authority"] == "bridge.stage_only"
    assert sandbox.lane("pending") == ["BRIDGE-CASE-STAGE.json"]
    assert sandbox.agent_invocations() == []


def test_dry_run_writes_nothing(sandbox):
    task_id = "BRIDGE-CASE-DRYRUN"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    before = sandbox.snapshot()
    digest = sandbox.tree_digest()
    rc, payload, _ = sandbox.run_bridge(inbox, "--dry-run")
    assert rc == 5, payload
    assert payload["status"] == "dry_run_ready"
    assert payload["bridge_receipt_path"] is None
    assert sandbox.lane("pending") == []
    assert list((sandbox.root / "queue" / "ready").glob("*")) == []
    assert list((sandbox.root / "active").glob("*{0}*".format(task_id))) == []
    assert sandbox.agent_invocations() == []
    # Belt and braces: the gate-only mode must leave the whole tree byte-for-byte unchanged
    # (no card, no ready/active record, no bridge receipt, no audit line, no __pycache__).
    assert sandbox.snapshot() == before
    assert sandbox.tree_digest() == digest, "dry-run must not change a single byte"


def test_load_dispatcher_supports_future_annotations_and_kw_only(tmp_path):
    """A dispatcher using `from __future__ import annotations` + KW_ONLY must still load.

    dataclasses resolves string annotations through sys.modules[cls.__module__]; loading a
    module with importlib without registering it raises
    AttributeError: 'NoneType' object has no attribute '__dict__'.
    """
    root = tmp_path / "control_plane"
    root.mkdir()
    (root / "task_dispatcher.py").write_text(
        "from __future__ import annotations\n"
        "\n"
        "import dataclasses\n"
        "\n"
        "STATUS_COMPLETED = 'completed'\n"
        "\n"
        "\n"
        "@dataclasses.dataclass\n"
        "class Outcome:\n"
        "    status: str = ''\n"
        "    detail: str | None = None\n"
        "    tail: dataclasses.KW_ONLY = None\n",
        encoding="utf-8",
    )
    bridge = load_bridge()
    module = bridge.load_dispatcher(str(root))
    assert module.STATUS_COMPLETED == "completed"
    assert module.Outcome(status="completed").status == "completed"


def test_bridge_does_not_mutate_the_process_environment(sandbox):
    task_id = "BRIDGE-CASE-ENV"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    probe = sandbox.root / "env_probe.py"
    probe.write_text(
        "\n".join(
            [
                "import importlib.util, json, os, sys",
                "spec = importlib.util.spec_from_file_location('b', %r)" % str(BRIDGE),
                "module = importlib.util.module_from_spec(spec)",
                "sys.modules['b'] = module",
                "spec.loader.exec_module(module)",
                "before = dict(os.environ)",
                "module.main(['--inbox', %r, '--control-plane-root', %r, '--hermes-bin', %r,"
                " '--dry-run', '--quiet'])" % (str(inbox), str(sandbox.root), str(sandbox.agent)),
                "after = dict(os.environ)",
                "report = {'added': sorted(set(after) - set(before)),"
                " 'changed': sorted(k for k in set(before) & set(after) if before[k] != after[k])}",
                "print(json.dumps(report))",
            ]
        ),
        encoding="utf-8",
    )
    completed = subprocess.run(
        [sys.executable, str(probe)],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())},
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout.strip().splitlines()[-1])
    assert report["added"] == [], "the bridge must not add environment variables"
    assert report["changed"] == [], "the bridge must not rewrite environment variables"


def test_schemas_match_the_bridge_constants():
    bridge = load_bridge()
    task_schema = json.loads((CONTRACTS / "hermes_bridge_task.schema.json").read_text(encoding="utf-8"))
    receipt_schema = json.loads(
        (CONTRACTS / "hermes_bridge_receipt.schema.json").read_text(encoding="utf-8")
    )
    assert list(task_schema["required"]) == list(bridge.REQUEST_REQUIRED_KEYS)
    auth = task_schema["$defs"]["controllerAuthorization"]
    assert list(auth["required"]) == list(bridge.AUTHORIZATION_REQUIRED_KEYS)
    assert task_schema["x-control-plane"]["protected_domains"] == list(bridge.PROTECTED_DOMAINS)
    assert task_schema["x-control-plane"]["allowed_modes"] == list(bridge.ALLOWED_MODES)
    assert task_schema["x-control-plane"]["approval_ceiling"] == bridge.APPROVAL_CEILING
    assert task_schema["x-control-plane"]["contract"] == bridge.BRIDGE_CONTRACT
    assert list(receipt_schema["required"]) == list(bridge.RECEIPT_REQUIRED_KEYS)
    assert receipt_schema["x-control-plane"]["contract"] == bridge.BRIDGE_CONTRACT
    assert set(receipt_schema["properties"]["gate"]["properties"]["decision"]["enum"]) == {
        bridge.DECISION_DISPATCH,
        bridge.DECISION_HOLD,
        bridge.DECISION_REJECT,
    }


def test_protected_domains_mirror_the_dispatcher():
    bridge = load_bridge()
    dispatcher = bridge.load_dispatcher(CONTROL_PLANE)
    assert set(dispatcher.PROTECTED_DOMAINS) == set(bridge.PROTECTED_DOMAINS)
    assert set(dispatcher.ALLOWED_MODES) == set(bridge.ALLOWED_MODES)


def test_agent_receipt_is_never_written_by_the_bridge(sandbox):
    """Preserve the agent-receipt requirement: only the agent writes the receipt."""
    task_id = "BRIDGE-CASE-NORECEIPTWRITE"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    rc, payload, _ = sandbox.run_bridge(inbox, "--stage-only")
    assert rc == 5, payload
    assert not (sandbox.root / "receipts" / (task_id + "_agent_receipt.md")).exists()


def test_stale_agent_receipt_blocks_dispatch(sandbox):
    task_id = "BRIDGE-CASE-STALE"
    sandbox.authorization_doc(task_id)
    inbox = sandbox.write_request(task_id)
    stale = sandbox.root / "receipts" / (task_id + "_agent_receipt.md")
    stale.write_text(sandbox.receipt_body(task_id, status="completed"), encoding="utf-8")
    rc, payload, _ = sandbox.run_bridge(inbox)
    assert rc == 2, payload
    assert "stale agent receipt" in (payload["detail"] or "")
    assert sandbox.agent_invocations() == []


def test_bridge_never_touches_safety_flags_or_the_dispatcher_source():
    source = BRIDGE.read_text(encoding="utf-8")
    assert "--yolo" not in source
    assert "'--safe-mode'" not in source and '"--safe-mode"' not in source
    dispatcher_source = DISPATCHER.read_text(encoding="utf-8")
    assert "--safe-mode" in dispatcher_source, "the dispatcher keeps its own safety flag (unchanged)"
