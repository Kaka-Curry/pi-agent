#!/usr/bin/env python3
"""End-to-end tests for the Polaris <-> Hermes / Perplexity restricted-task bridge.

Task: POLARIS-HERMES-PERPLEXITY-BRIDGE-V1.  Deliverable: a minimum end-to-end
suite that proves the closed loop

    Perplexity / controller
      -> control_plane/queue/inbox/ structured request
      -> Hermes bridge service (validate + restricted submit)
      -> Hermes executes the control-plane task (hermes_dispatcher_bridge CLI)
      -> control_plane/receipts/ standard receipts
      -> dispatcher / queue runner update the task state from those receipts

and that refuses everything that must be refused:

  1. a valid class A/B authorized task can be submitted;
  2. a missing authorization is refused;
  3. an expired authorization is refused;
  4. class C / D tasks are refused;
  5. out-of-scope, traversing and protected-domain paths are refused;
  6. a repeated task_id is idempotent (no duplicate run, no overwritten receipt);
  7. awaiting_approval / blocked / failed / completed receipts and transitions;
  8. a task card present in several lanes is never reported as completed;
  9. nothing but control_plane/ paths is touched, and no business domain is read.

Everything runs in a temporary sandbox control plane against a *fake* agent
binary: no real Hermes run, no LLM call, no network access, and no business
(holdings / trading / scoring_math / production_scheduling / publish_policy)
artifact is ever read or written.
"""
from __future__ import annotations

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

sys.path.insert(0, str(CONTROL_PLANE / "runtime"))
import polaris_bridge_service as service  # noqa: E402

PROTECTED_DOMAINS = (
    "holdings",
    "trading",
    "scoring_math",
    "production_scheduling",
    "publish_policy",
)

REQUEST_REQUIRED_FIELDS = (
    "task_id",
    "requested_by",
    "objective",
    "targets",
    "allowed_paths",
    "non_goals",
    "stop_conditions",
    "expected_receipt_path",
    "authorization",
)

AUTHORIZATION_REQUIRED_FIELDS = (
    "controller_id",
    "authorized_by",
    "authorization_ref",
    "authorized_at",
    "approval_class",
    "task_mode",
    "expires_at",
    "acceptance",
    "rollback",
)

# Same fake-agent contract as tests/test_hermes_dispatcher_bridge.py: invoked as
# "<agent> -z <prompt>", writes exactly one receipt, appends argv to a log.
FAKE_AGENT_SOURCE = r'''"""Fake control-plane agent for the bridge service tests."""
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
    matches = re.findall(r"(/[^\s]*_agent_receipt\.md)", prompt)
    receipt = max(matches, key=len) if matches else None

body = os.environ.get("FAKE_AGENT_BODY", "")
if body and receipt:
    Path(receipt).parent.mkdir(parents=True, exist_ok=True)
    Path(receipt).write_text(body, encoding="utf-8")

sys.exit(int(os.environ.get("FAKE_AGENT_EXIT", "0")))
'''


def load_bridge():
    spec = importlib.util.spec_from_file_location("hermes_bridge_for_service_tests", BRIDGE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["hermes_bridge_for_service_tests"] = module
    spec.loader.exec_module(module)
    return module


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


LANE_POLICY_FILENAME = "polaris_dispatch_lane_policy_v0.json"


def lane_policy_document(decision):
    """A-1c dispatch-lane policy for a *sandbox* control-plane root.

    ``permitted`` re-opens the legacy `running` lane inside this sandbox only, so
    the end-to-end flows below can keep driving the dispatcher claim/archive
    path; ``blocked`` mirrors the shipped production policy.  The gate refuses a
    `permitted` entry with no authorization record, and a missing policy blocks.
    """
    entry = {"decision": decision}
    if decision == "permitted":
        entry["authorized_by"] = "test fixture (sandbox only, not an owner decision)"
        entry["authorized_at"] = "test fixture"
    return {"policy_id": "polaris.dispatch_lane.v0", "version": 1, "lanes": {"running": entry}}


class Sandbox:
    """Temporary control plane with a fake agent: the bridge service is driven
    in-process, the bridge itself is driven through its CLI."""

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.bridge_path = self.root / "hermes_dispatcher_bridge.py"
        self.bridge_path.write_text(BRIDGE.read_text(encoding="utf-8"), encoding="utf-8")
        (self.root / "task_dispatcher.py").write_text(DISPATCHER.read_text(encoding="utf-8"), encoding="utf-8")
        contracts = self.root / "contracts"
        contracts.mkdir(parents=True, exist_ok=True)
        for name in (
            "hermes_bridge_task.schema.json",
            "hermes_bridge_receipt.schema.json",
            "polaris_bridge_service_v0.json",
        ):
            (contracts / name).write_text((CONTRACTS / name).read_text(encoding="utf-8"), encoding="utf-8")
        for lane in (
            "queue/inbox",
            "queue/ready",
            "queue/running",
            "queue/blocked",
            "queue/done",
            "active",
            "tasks/pending",
            "tasks/executing",
            "tasks/running",
            "tasks/completed",
            "tasks/blocked",
            "tasks/failed",
            "tasks/awaiting_approval",
            "receipts",
        ):
            (self.root / lane).mkdir(parents=True, exist_ok=True)
        # A-1c: the legacy `running` lane is closed unless a policy opens it.  This
        # sandbox declares the compatibility authorization in its own root.
        self.policies = self.root / "policies"
        self.policies.mkdir(parents=True, exist_ok=True)
        (self.policies / LANE_POLICY_FILENAME).write_text(
            json.dumps(lane_policy_document("permitted"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        implementation = self.root / "fake_agent_impl.py"
        implementation.write_text(FAKE_AGENT_SOURCE, encoding="utf-8")
        self.agent = self.root / "fake_agent"
        self.agent.write_text(
            '#!/bin/sh\nexec "{0}" "{1}" "$@"\n'.format(sys.executable, implementation), encoding="utf-8"
        )
        self.agent.chmod(0o755)
        self.agent_log = self.root / "agent_argv.log"

    # -- fixtures ---------------------------------------------------------- #
    def authorization_doc(self, task_id: str, name: str | None = None) -> Path:
        path = self.root / "active" / (name or "CONTROLLER-AUTHORIZATION-{0}.md".format(task_id))
        path.write_text(
            "# Controller authorization (test fixture)\n\n"
            "- Task ID: {0}\n- Issued by: Polaris controller (test)\n".format(task_id),
            encoding="utf-8",
        )
        return path

    def request(self, task_id: str, **overrides) -> dict:
        authorization = {
            "controller_id": "polaris-controller",
            "authorized_by": "Kaka",
            "authorization_ref": "control_plane/active/CONTROLLER-AUTHORIZATION-{0}.md".format(task_id),
            "authorized_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(timespec="seconds"),
            "approval_class": "B",
            "task_mode": "EXECUTION_AUTHORIZED",
            "execution_authorized": True,
            "execution_agent": "Hermes",
            "acceptance": ["the bridge service files the request and the receipts exist"],
            "rollback": "delete the queue item and the receipts created for this task id",
        }
        request = {
            "task_id": task_id,
            "requested_by": "Perplexity",
            "objective": "bridged control-plane task for {0}".format(task_id),
            "targets": ["control_plane/receipts/"],
            "allowed_paths": ["control_plane/receipts/"],
            "non_goals": ["no writes outside control_plane/"],
            "stop_conditions": ["any requested write outside control_plane/"],
            "expected_receipt_path": "control_plane/receipts/{0}_agent_receipt.md".format(task_id),
            "authorization": authorization,
        }
        for key, value in overrides.items():
            if key == "authorization" and isinstance(value, dict):
                merged = dict(authorization)
                merged.update(value)
                request["authorization"] = merged
            else:
                request[key] = value
        return request

    # -- driving ------------------------------------------------------------- #
    def submit(self, request, **kwargs):
        kwargs.setdefault("root", self.root)
        return service.submit_task(request, **kwargs)

    def inbox_items(self):
        return sorted(path.name for path in (self.root / "queue" / "inbox").glob("*.md"))

    def lane(self, name: str):
        return sorted(path.name for path in (self.root / "tasks" / name).glob("*.json"))

    def write_card(self, lane: str, task_id: str, status: str, **extra) -> Path:
        card = {"task_id": task_id, "status": status}
        card.update(extra)
        path = self.root / "tasks" / lane / "{0}.json".format(task_id)
        path.write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path

    def write_receipt(self, task_id: str, kind: str = "agent", body: str | None = None) -> Path:
        path = self.root / "receipts" / "{0}_{1}_receipt.md".format(task_id, kind)
        path.write_text(
            body
            or "# {0} receipt\n\n- task_id: {1}\n- status: completed\n- files read: none\n".format(kind, task_id),
            encoding="utf-8",
        )
        return path

    def agent_body(self, task_id: str, status: str = "completed") -> str:
        return (
            "# Agent receipt\n\n- task_id: {0}\n- status: {1}\n\n"
            "- files read: none\n- files written: none\n"
            "- no protected domain was modified\n".format(task_id, status)
        )

    def run_bridge_cli(self, inbox: Path, *extra: str, env: dict | None = None):
        process_env = {"PATH": "/usr/bin:/bin", "HOME": str(Path.home()), "PYTHONPATH": ""}
        process_env.update(env or {})
        command = [
            sys.executable,
            str(self.bridge_path),
            "--inbox",
            str(inbox),
            "--control-plane-root",
            str(self.root),
            "--hermes-bin",
            str(self.agent),
            *extra,
        ]
        completed = subprocess.run(command, capture_output=True, text=True, env=process_env, timeout=180)
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError:  # pragma: no cover - surfaces in the assertion
            payload = {"_stdout": completed.stdout, "_stderr": completed.stderr}
        return completed.returncode, payload

    def tree(self):
        return sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*"))


@pytest.fixture()
def sandbox(tmp_path):
    return Sandbox(tmp_path / "control_plane")


# --------------------------------------------------------------------------- #
# 1 - valid A/B authorized task can be submitted
# --------------------------------------------------------------------------- #
def test_valid_class_b_authorized_request_is_submitted_and_filed_in_inbox(sandbox):
    task_id = "E2E-SUBMIT-OK"
    sandbox.authorization_doc(task_id)
    result = sandbox.submit(sandbox.request(task_id))

    assert result["ok"] is True
    assert result["status"] == "submitted"
    assert result["reason_code"] is None
    assert result["details"]["mutation_performed"] is True
    assert result["details"]["dispatched"] is False
    assert sandbox.inbox_items() == ["{0}__{1}__INBOX.md".format(
        result["details"]["queue_item"].split("__")[0].split("/")[-1], task_id
    )]
    queue_item = sandbox.root / result["details"]["queue_item"]
    assert queue_item.is_file()
    assert result["details"]["queue_item_sha256"] == sha256_of(queue_item)
    # nothing was executed: the card is only written by the bridge CLI
    assert sandbox.lane("pending") == []
    assert not sandbox.agent_log.exists()


def test_rendered_queue_item_round_trips_through_the_bridge_parser(sandbox):
    task_id = "E2E-ROUNDTRIP"
    sandbox.authorization_doc(task_id)
    request = sandbox.request(task_id)
    rendered = service.render_inbox_request(request)
    path = sandbox.root / "queue" / "inbox" / "20260927-000000__{0}__INBOX.md".format(task_id)
    path.write_text(rendered, encoding="utf-8")

    parsed = load_bridge().read_request(path)
    assert parsed["task_id"] == request["task_id"]
    assert parsed["requested_by"] == request["requested_by"]
    assert parsed["objective"] == request["objective"]
    assert parsed["targets"] == request["targets"]
    assert parsed["allowed_paths"] == request["allowed_paths"]
    assert parsed["non_goals"] == request["non_goals"]
    assert parsed["stop_conditions"] == request["stop_conditions"]
    assert parsed["expected_receipt_path"] == request["expected_receipt_path"]
    assert parsed["authorization"] == request["authorization"]


# --------------------------------------------------------------------------- #
# 2 - missing authorization is refused
# --------------------------------------------------------------------------- #
def test_submit_rejects_missing_authorization(sandbox):
    task_id = "E2E-NO-AUTH"
    result = sandbox.submit(sandbox.request(task_id, authorization=None))
    assert result["ok"] is False
    assert result["status"] == "blocked"
    assert result["reason_code"] == "authorization_missing"
    assert sandbox.inbox_items() == []


def test_submit_rejects_authorization_without_required_fields(sandbox):
    task_id = "E2E-AUTH-INCOMPLETE"
    request = sandbox.request(task_id)
    request["authorization"] = {key: value for key, value in request["authorization"].items() if key != "authorized_by"}
    result = sandbox.submit(request)
    assert result["status"] == "blocked"
    assert result["reason_code"] == "authorization_field_missing"
    assert sandbox.inbox_items() == []


def test_submit_rejects_authorization_ref_that_is_not_on_disk(sandbox):
    task_id = "E2E-AUTH-REF-MISSING"
    result = sandbox.submit(
        sandbox.request(task_id, authorization={"authorization_ref": "control_plane/active/NEVER-ISSUED.md"})
    )
    assert result["status"] == "blocked"
    assert result["reason_code"] == "authorization_ref_not_found"
    assert sandbox.inbox_items() == []


def test_submit_rejects_authorization_document_that_does_not_mention_the_task(sandbox):
    task_id = "E2E-AUTH-REF-UNLINKED"
    sandbox.authorization_doc("SOME-OTHER-TASK", name="CONTROLLER-AUTHORIZATION-OTHER.md")
    result = sandbox.submit(
        sandbox.request(task_id, authorization={"authorization_ref": "control_plane/active/CONTROLLER-AUTHORIZATION-OTHER.md"})
    )
    assert result["status"] == "blocked"
    assert result["reason_code"] == "authorization_ref_does_not_mention_task"
    assert sandbox.inbox_items() == []


# --------------------------------------------------------------------------- #
# 3 - expired authorization is refused
# --------------------------------------------------------------------------- #
def test_submit_rejects_expired_authorization(sandbox):
    task_id = "E2E-EXPIRED"
    sandbox.authorization_doc(task_id)
    expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    result = sandbox.submit(sandbox.request(task_id, authorization={"expires_at": expired}))

    assert result["ok"] is False
    assert result["status"] == "awaiting_approval"  # bridge gate HOLD: refused, re-authorization needed
    assert result["reason_code"] == "authorization_expired"
    assert sandbox.inbox_items() == []
    assert not sandbox.agent_log.exists()
    assert result["details"]["gate"]["decision"] == "HOLD"


# --------------------------------------------------------------------------- #
# 4 - approval classes above the ceiling are refused
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("approval_class", ["C", "D"])
def test_submit_rejects_approval_class_above_ceiling(sandbox, approval_class):
    task_id = "E2E-CLASS-{0}".format(approval_class)
    sandbox.authorization_doc(task_id)
    result = sandbox.submit(sandbox.request(task_id, authorization={"approval_class": approval_class}))
    assert result["ok"] is False
    assert result["status"] == "blocked"
    assert result["reason_code"] == "approval_class_above_ceiling"
    assert sandbox.inbox_items() == []


def test_submit_rejects_unknown_task_mode_and_inconsistent_execution_flag(sandbox):
    sandbox.authorization_doc("E2E-MODE")
    mode = sandbox.submit(sandbox.request("E2E-MODE", authorization={"task_mode": "AUTO_DEPLOY"}))
    assert mode["status"] == "blocked"
    assert mode["reason_code"] == "task_mode_not_permitted"

    sandbox.authorization_doc("E2E-FLAG")
    flag = sandbox.submit(
        sandbox.request("E2E-FLAG", authorization={"task_mode": "PROPOSAL_ONLY", "execution_authorized": True})
    )
    assert flag["status"] == "blocked"
    assert flag["reason_code"] == "execution_authorized_inconsistent"
    assert sandbox.inbox_items() == []


# --------------------------------------------------------------------------- #
# 5 - out-of-scope, traversing and protected-domain paths are refused
# --------------------------------------------------------------------------- #
def test_submit_rejects_paths_outside_the_repo_envelope(sandbox):
    task_id = "E2E-OUT-OF-SCOPE"
    sandbox.authorization_doc(task_id)
    result = sandbox.submit(
        sandbox.request(task_id, authorization={"task_mode": "PROPOSAL_ONLY", "execution_authorized": False},
                        allowed_paths=["data_cache/whatever.json"])
    )
    assert result["status"] == "blocked"
    assert result["reason_code"] == "path_outside_scope"
    assert sandbox.inbox_items() == []


def test_submit_rejects_absolute_and_traversing_paths(sandbox):
    sandbox.authorization_doc("E2E-ABS")
    absolute = sandbox.submit(sandbox.request("E2E-ABS", allowed_paths=["/etc/passwd"]))
    assert absolute["status"] == "blocked"
    assert absolute["reason_code"] in {"path_outside_scope", "mode_scope_violation"}

    sandbox.authorization_doc("E2E-TRAV")
    traversal = sandbox.submit(sandbox.request("E2E-TRAV", allowed_paths=["control_plane/../holdings/x.json"]))
    assert traversal["status"] == "blocked"
    assert traversal["reason_code"] == "path_outside_scope"
    assert sandbox.inbox_items() == []


@pytest.mark.parametrize("domain", PROTECTED_DOMAINS)
def test_submit_rejects_protected_domain_paths(sandbox, domain):
    task_id = "E2E-PROTECTED-{0}".format(domain)
    sandbox.authorization_doc(task_id)
    hit = "control_plane/{0}/payload.json".format(domain)
    result = sandbox.submit(sandbox.request(task_id, targets=[hit], allowed_paths=[hit]))
    assert result["status"] == "blocked"
    assert result["reason_code"] == "protected_domain"
    assert sandbox.inbox_items() == []


def test_execution_authorized_requests_are_confined_to_the_class_b_envelope(sandbox):
    for root in ("tests/", "docs/"):
        task_id = "E2E-EXECUTION-{0}".format(root.strip("/").upper())
        sandbox.authorization_doc(task_id)
        accepted = sandbox.submit(
            sandbox.request(task_id, allowed_paths=[root], targets=[root])
        )
        assert accepted["status"] == "submitted", accepted.get("reason")

    task_id = "E2E-EXECUTION-OUTSIDE"
    sandbox.authorization_doc(task_id)
    before = sandbox.inbox_items()
    refused = sandbox.submit(
        sandbox.request(task_id, allowed_paths=["output/audit/"], targets=["output/audit/"])
    )
    assert refused["status"] == "blocked"
    assert refused["reason_code"] == "mode_scope_violation"
    assert "Class-B envelope" in refused.get("reason", "")
    assert sandbox.inbox_items() == before


def test_read_only_requests_may_use_the_class_b_repo_roots(sandbox):
    task_id = "E2E-READONLY-TESTS"
    sandbox.authorization_doc(task_id)
    result = sandbox.submit(
        sandbox.request(
            task_id,
            authorization={"task_mode": "READ_ONLY", "execution_authorized": False},
            allowed_paths=["tests/"],
            targets=["tests/"],
        )
    )
    assert result["status"] == "submitted"
    assert sandbox.inbox_items() == ["{0}__{1}__INBOX.md".format(
        result["details"]["queue_item"].split("__")[0].split("/")[-1], task_id
    )]


# --------------------------------------------------------------------------- #
# 6 - duplicate task_id is idempotent
# --------------------------------------------------------------------------- #
def test_repeated_submit_is_idempotent_and_writes_nothing_new(sandbox):
    task_id = "E2E-IDEMPOTENT"
    sandbox.authorization_doc(task_id)
    first = sandbox.submit(sandbox.request(task_id))
    assert first["status"] == "submitted"
    items_after_first = sandbox.inbox_items()
    queue_item = sandbox.root / first["details"]["queue_item"]
    digest = sha256_of(queue_item)

    second = sandbox.submit(sandbox.request(task_id))
    assert second["ok"] is False
    assert second["status"] == "duplicate_submission"
    assert second["reason_code"] == "duplicate_task_id"
    assert sandbox.inbox_items() == items_after_first
    assert sha256_of(queue_item) == digest
    assert sandbox.lane("pending") == []


def test_repeated_submit_with_an_existing_card_is_refused_without_overwrite(sandbox):
    task_id = "E2E-DUPLICATE-CARD"
    sandbox.authorization_doc(task_id)
    card = sandbox.write_card("executing", task_id, "executing")
    digest = sha256_of(card)
    receipt = sandbox.write_receipt(task_id, "agent")
    receipt_digest = sha256_of(receipt)

    result = sandbox.submit(sandbox.request(task_id))
    assert result["status"] == "duplicate_submission"
    assert result["reason_code"] == "duplicate_task_id"
    assert sandbox.inbox_items() == []
    assert sandbox.lane("executing") == ["{0}.json".format(task_id)]
    assert sha256_of(card) == digest
    assert sha256_of(receipt) == receipt_digest


# --------------------------------------------------------------------------- #
# 7 - status transitions and receipts
# --------------------------------------------------------------------------- #
def test_full_loop_submit_dispatch_complete_and_fetch_the_result(sandbox, monkeypatch):
    task_id = "E2E-FULL-LOOP"
    sandbox.authorization_doc(task_id)
    monkeypatch.setenv("FAKE_AGENT_BODY", sandbox.agent_body(task_id, "completed"))
    monkeypatch.setenv("FAKE_AGENT_LOG", str(sandbox.agent_log))

    result = sandbox.submit(sandbox.request(task_id), dispatch=True, hermes_bin=str(sandbox.agent))
    assert result["status"] == "completed", result
    assert result["details"]["bridge_exit_code"] == 0
    assert sandbox.lane("completed") == ["{0}.json".format(task_id)]
    assert sandbox.agent_log.exists()  # the agent really ran, in the sandbox

    status = service.poll_status(task_id, sandbox.root)
    assert status["status"] == "completed"
    assert status["details"]["task_lane"] == "completed"
    assert status["details"]["missing_evidence"] == []

    fetched = service.fetch_result(task_id, sandbox.root)
    assert fetched["status"] == "completed"
    assert fetched["details"]["result_available"] is True
    assert fetched["details"]["dispatcher_receipts"]
    assert fetched["details"]["agent_receipts"]


def test_dispatch_without_receipts_lands_in_failed_and_is_reported_as_failed(sandbox, monkeypatch):
    task_id = "E2E-FAILED"
    sandbox.authorization_doc(task_id)
    monkeypatch.setenv("FAKE_AGENT_EXIT", "7")
    monkeypatch.setenv("FAKE_AGENT_LOG", str(sandbox.agent_log))

    result = sandbox.submit(sandbox.request(task_id), dispatch=True, hermes_bin=str(sandbox.agent))
    assert result["ok"] is False
    assert sandbox.lane("failed") == ["{0}.json".format(task_id)]

    status = service.poll_status(task_id, sandbox.root)
    assert status["status"] == "failed"
    assert status["details"]["task_lane"] == "failed"


def test_blocked_and_awaiting_approval_cards_are_reported_with_their_lane(sandbox):
    sandbox.write_card("blocked", "E2E-CARD-BLOCKED", "blocked")
    sandbox.write_card("awaiting_approval", "E2E-CARD-AWAITING", "awaiting_approval")

    blocked = service.poll_status("E2E-CARD-BLOCKED", sandbox.root)
    assert blocked["status"] == "blocked"
    assert blocked["details"]["task_lane"] == "blocked"

    awaiting = service.poll_status("E2E-CARD-AWAITING", sandbox.root)
    assert awaiting["status"] == "awaiting_approval"
    assert awaiting["details"]["task_lane"] == "awaiting_approval"

    fetched = service.fetch_result("E2E-CARD-BLOCKED", sandbox.root)
    assert fetched["status"] == "blocked"
    assert fetched["details"]["result_available"] is False


def test_completed_lane_without_a_full_evidence_set_is_not_reported_completed(sandbox):
    task_id = "E2E-EVIDENCE-INCOMPLETE"
    sandbox.write_card("completed", task_id, "completed")
    sandbox.write_receipt(task_id, "dispatcher")  # agent receipt deliberately absent

    status = service.poll_status(task_id, sandbox.root)
    assert status["status"] == "awaiting_approval"
    assert status["reason_code"] == "completion_evidence_incomplete"
    assert "agent_receipt" in status["details"]["missing_evidence"]

    fetched = service.fetch_result(task_id, sandbox.root)
    assert fetched["status"] == "awaiting_approval"
    assert fetched["details"]["result_available"] is False

    # and with the missing receipt the same card becomes completable
    sandbox.write_receipt(task_id, "agent")
    assert service.poll_status(task_id, sandbox.root)["status"] == "completed"
    assert service.fetch_result(task_id, sandbox.root)["details"]["result_available"] is True


def test_completed_lane_with_a_missing_declared_deliverable_is_not_reported_completed(sandbox):
    task_id = "E2E-DELIVERABLE-MISSING"
    sandbox.write_card(
        "completed",
        task_id,
        "completed",
        closeout_receipt="control_plane/receipts/{0}__CLOSEOUT.md".format(task_id),
    )
    sandbox.write_receipt(task_id, "dispatcher")
    sandbox.write_receipt(task_id, "agent")

    result = service.poll_status(task_id, sandbox.root)
    assert result["status"] == "awaiting_approval"
    assert any(
        item.startswith("declared_artifact_missing:") for item in result["details"]["missing_evidence"]
    ), result["details"]["missing_evidence"]


def test_contradicting_agent_receipt_blocks_completion(sandbox):
    task_id = "E2E-CONTRADICTED"
    sandbox.write_card("completed", task_id, "completed")
    sandbox.write_receipt(task_id, "dispatcher", body="# Dispatcher receipt\n\n- task_id: {0}\n- status: completed\n".format(task_id))
    sandbox.write_receipt(task_id, "agent", body="# Agent receipt\n\n- task_id: {0}\n- status: failed\n".format(task_id))

    result = service.poll_status(task_id, sandbox.root)
    assert result["status"] == "awaiting_approval"
    assert result["reason_code"] == "completion_evidence_contradicted"
    assert result["details"]["anomalies"]


# --------------------------------------------------------------------------- #
# 8 - a task card in several lanes is never reported as completed
# --------------------------------------------------------------------------- #
def test_card_in_multiple_lanes_reports_a_conflict_and_never_completes(sandbox):
    task_id = "E2E-LANE-CONFLICT"
    sandbox.write_card("executing", task_id, "executing")
    sandbox.write_card("awaiting_approval", task_id, "awaiting_approval")
    sandbox.write_receipt(task_id, "dispatcher")
    sandbox.write_receipt(task_id, "agent")

    status = service.poll_status(task_id, sandbox.root)
    assert status["ok"] is False
    assert status["status"] == "awaiting_approval"
    assert status["reason_code"] == "lane_conflict"
    conflict = status["details"]["conflict"]
    assert conflict["lanes_occupied"] == ["awaiting_approval", "executing"]
    assert len(conflict["copies"]) == 2
    assert conflict["mutation_performed"] is False

    fetched = service.fetch_result(task_id, sandbox.root)
    assert fetched["status"] == "awaiting_approval"
    assert fetched["details"]["result_available"] is False

    submitted = sandbox.submit(sandbox.request(task_id))
    assert submitted["status"] == "awaiting_approval"
    assert submitted["reason_code"] == "lane_conflict"
    assert sandbox.inbox_items() == []


def test_promoted_shadow_copy_in_another_lane_prevents_a_completed_verdict(sandbox):
    task_id = "E2E-SHADOW-COPY"
    sandbox.write_card("completed", task_id, "completed")
    (sandbox.root / "tasks" / "pending" / "{0}.json.promoted".format(task_id)).write_text(
        json.dumps({"task_id": task_id, "status": "pending"}), encoding="utf-8"
    )
    sandbox.write_receipt(task_id, "dispatcher")
    sandbox.write_receipt(task_id, "agent")

    status = service.poll_status(task_id, sandbox.root)
    assert status["status"] == "awaiting_approval"
    assert status["details"]["conflict"]["stale_shadow_copies"] == [
        "tasks/pending/{0}.json.promoted".format(task_id)
    ]
    assert status["details"]["conflict"]["authoritative_copy"] == "tasks/completed/{0}.json".format(task_id)
    assert "not reported as completed" not in status["reason"]  # the refusal is expressed by the status

    # the shadow copy is reported, never touched
    shadow = sandbox.root / "tasks" / "pending" / "{0}.json.promoted".format(task_id)
    assert shadow.is_file()


def test_duplicate_lane_scanning_also_accepts_a_single_authoritative_copy(sandbox):
    task_id = "E2E-SINGLE-COPY"
    sandbox.write_card("completed", task_id, "completed")
    sandbox.write_receipt(task_id, "dispatcher")
    sandbox.write_receipt(task_id, "agent")
    status = service.poll_status(task_id, sandbox.root)
    assert status["ok"] is True
    assert status["status"] == "completed"
    assert status["details"]["conflict_detected"] is False


# --------------------------------------------------------------------------- #
# 9 - no live channel, no business domain, no network
# --------------------------------------------------------------------------- #
def test_dispatch_without_an_explicit_agent_binary_is_refused(sandbox):
    task_id = "E2E-NO-AGENT-BIN"
    sandbox.authorization_doc(task_id)
    result = sandbox.submit(sandbox.request(task_id), dispatch=True)
    assert result["status"] == "blocked"
    assert result["reason_code"] == "dispatch_requires_explicit_agent_binary"
    assert not sandbox.agent_log.exists()


def test_cancel_is_fail_closed_and_never_claims_a_proven_stop(sandbox):
    assert service.cancel("E2E-CANCEL-ABSENT", sandbox.root)["status"] == "unavailable"
    sandbox.write_card("executing", "E2E-CANCEL-RUNNING", "executing")
    running = service.cancel("E2E-CANCEL-RUNNING", sandbox.root)
    assert running["status"] == "unavailable"
    assert running["details"]["approval_required"] is False
    assert running["details"]["hermes_cancellation_proven"] is False
    sandbox.write_card("awaiting_approval", "E2E-CANCEL-AWAITING", "awaiting_approval")
    awaiting = service.cancel("E2E-CANCEL-AWAITING", sandbox.root)
    assert awaiting["status"] == "awaiting_approval"
    assert awaiting["details"]["approval_required"] is True


def test_describe_capabilities_declares_the_five_operations_and_the_gates(sandbox):
    capabilities = service.describe_capabilities(sandbox.root)
    assert set(capabilities["operations"]) == {
        "submit_task",
        "poll_status",
        "fetch_result",
        "cancel",
        "describe_capabilities",
    }
    assert capabilities["connectivity_ready"] is True
    assert capabilities["gates"]["approval_ceiling"] == "B"
    assert capabilities["gates"]["execution_authorized_scope"] == ["control_plane/", "tests/", "docs/"]
    assert capabilities["gates"]["execution_authorized_scope"] == capabilities["gates"]["class_b_envelope"]
    assert capabilities["gates"]["completion_requires_evidence"] is True
    assert capabilities["network_used"] is False
    assert capabilities["dispatch_requires_explicit_agent_binary"] is True


def test_no_service_path_touches_a_protected_domain_or_a_business_root(sandbox):
    task_id = "E2E-ISOLATION"
    sandbox.authorization_doc(task_id)
    before = set(sandbox.tree())
    sandbox.submit(sandbox.request(task_id))
    after = set(sandbox.tree())
    created = sorted(after - before)

    assert created, "the submission must file exactly one queue item"
    for path in created:
        assert path.startswith("control_plane/" if "control_plane" in path else "")
        assert not any(domain in path for domain in PROTECTED_DOMAINS), path
    assert created == [path for path in created if path.startswith("queue/inbox/")]


def test_contract_lists_match_the_bridge_and_the_service_module():
    contract = json.loads((CONTRACTS / "polaris_bridge_service_v0.json").read_text(encoding="utf-8"))
    bridge_module = load_bridge()

    assert tuple(contract["request_contract"]["required_fields"]) == REQUEST_REQUIRED_FIELDS
    assert tuple(contract["reason_codes"]).__len__() == len(contract["reason_codes"])
    reason_codes = set(contract["reason_codes"])
    for code in (
        service.REASON_AUTHORIZATION_MISSING,
        service.REASON_AUTHORIZATION_EXPIRED,
        service.REASON_APPROVAL_CLASS_ABOVE_CEILING,
        service.REASON_PATH_OUTSIDE_SCOPE,
        service.REASON_MODE_SCOPE_VIOLATION,
        service.REASON_PROTECTED_DOMAIN,
        service.REASON_DUPLICATE_TASK_ID,
        service.REASON_LANE_CONFLICT,
        service.REASON_COMPLETION_EVIDENCE_INCOMPLETE,
        service.REASON_COMPLETION_EVIDENCE_CONTRADICTED,
    ):
        assert code in reason_codes, code

    # the service must not re-declare the gate's policy: it reads it from the bridge
    assert tuple(bridge_module.ALLOWED_APPROVAL_CLASSES) == ("A", "B")
    assert bridge_module.APPROVAL_CEILING == "B"

    # controlled executor vocabulary (card POLARIS-EXECUTION-AGENT-ENVELOPE-V1):
    # the contract's machine-readable whitelist and the code constant are one fact.
    reason_codes = set(contract["reason_codes"])
    assert "execution_agent_not_hermes" not in reason_codes, (
        "the pre-rename reason code survives: a planning-only identity is 'not permitted', not 'not Hermes'"
    )
    missing = sorted(set(service.CHECK_REASON_CODES.values()) - reason_codes)
    assert not missing, "reason codes raised by the service are missing from the contract: {0}".format(missing)
    permitted = contract["request_contract"]["permitted_execution_agents"]
    assert set(permitted) == set(bridge_module.ALLOWED_EXECUTION_AGENTS), (permitted, bridge_module.ALLOWED_EXECUTION_AGENTS)
    assert "perplexity" not in {name.strip().lower() for name in permitted}, permitted
    assert service.CARD_LANES != () and "failed" in service.CARD_LANES
    assert set(contract["statuses"]) >= {
        "submitted",
        "executing",
        "completed",
        "awaiting_approval",
        "blocked",
        "failed",
    }


# --------------------------------------------------------------------------- #
# Repository invariant (same card): an open -- not-yet-archived -- card may
# only address a permitted executor, and a planning-only identity may never
# hold an executor slot.  Shadow copies (*.promoted and friends) are reported
# and left in place by the service, so they are skipped here rather than
# judged: the invariant is about the live board.
# --------------------------------------------------------------------------- #
OPEN_LANES = ("pending", "running", "executing", "awaiting_approval", "blocked", "failed")
SHADOW_SUFFIXES = (".promoted", ".superseded", ".bak", ".orig", ".old")
PROVENANCE_FIELDS = ("requested_by", "provenance", "origin", "source", "proposed_by", "created_by")


def open_cards():
    """Every open card on disk, shadow copies excluded."""
    cards = []
    for lane in OPEN_LANES:
        lane_dir = CONTROL_PLANE / "tasks" / lane
        if not lane_dir.is_dir():
            continue
        for path in sorted(lane_dir.iterdir()):
            if not path.is_file():
                continue
            if any(path.name.endswith(suffix) for suffix in SHADOW_SUFFIXES):
                continue
            try:
                card = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            cards.append((path, card))
    return cards


def provenance_text(card):
    parts = []
    for field in PROVENANCE_FIELDS:
        value = card.get(field)
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, (list, tuple)):
            parts.extend(item for item in value if isinstance(item, str))
        elif isinstance(value, dict):
            parts.extend(item for item in value.values() if isinstance(item, str))
    return " ".join(parts).lower()


def is_planning_only(text):
    return "perplexity" in text or "claude code" in text


def test_no_open_card_addresses_a_non_permitted_executor():
    """T3: the live board never hands a card to an identity outside the vocabulary."""
    permitted = {name.strip().lower() for name in load_bridge().ALLOWED_EXECUTION_AGENTS}
    cards = open_cards()
    assert cards, "the invariant must be evaluated against real cards, not an empty lane set"
    offenders = []
    unsigned_proposals = []
    for path, card in cards:
        agent = card.get("execution_agent")
        if isinstance(agent, str) and agent.strip() and agent.strip().lower() not in permitted:
            offenders.append((str(path.relative_to(REPO_ROOT)), agent))
        if is_planning_only(provenance_text(card)):
            if card.get("task_mode") != "PROPOSAL_ONLY" or card.get("execution_authorized") is not False:
                unsigned_proposals.append(
                    (
                        str(path.relative_to(REPO_ROOT)),
                        card.get("task_mode"),
                        card.get("execution_authorized"),
                    )
                )
    assert offenders == [], "open cards addressed to a non-permitted executor: {0}".format(offenders)
    assert unsigned_proposals == [], (
        "an open card sourced from a planning-only identity must stay PROPOSAL_ONLY without execution "
        "authority: {0}".format(unsigned_proposals)
    )


def test_a_planning_only_identity_holds_no_executor_slot_on_the_live_board():
    """T5/repository: the exclusion holds on the real board, not only in the constants."""
    holders = []
    for path, card in open_cards():
        for value in (card.get("execution_agent"), card.get("agent"), card.get("executor")):
            if isinstance(value, str) and "perplexity" in value.lower():
                holders.append((str(path.relative_to(REPO_ROOT)), value))
    assert holders == [], "a planning-only identity occupies an executor slot: {0}".format(holders)


# --------------------------------------------------------------------------- #
# 12 - T6: execution mode reads the gate envelope, it does not re-declare it
# --------------------------------------------------------------------------- #
def test_execution_mode_scope_is_the_bridge_envelope_not_a_second_copy():
    assert not hasattr(service, "CLASS_B_ROOT_FOR_EXECUTION"), (
        "the service must not keep a scope root of its own; the envelope belongs to the bridge"
    )
    bridge_module = load_bridge()
    probe = [
        "control_plane/x.json",
        "tests/x.py",
        "docs/x.md",
        "output/audit/x.json",
        "tests_old/x.py",
        "docs_archive/x.md",
        "tests",
        "data/x.csv",
    ]
    for path in probe:
        violations = service._mode_scope_violation(
            {"task_mode": "EXECUTION_AUTHORIZED"}, [path], bridge_module
        )
        inside = bridge_module._scope_envelope_root(path) is not None
        assert violations == ([] if inside else [path]), path


def test_non_execution_modes_are_never_scope_refused_by_the_service_layer():
    bridge_module = load_bridge()
    for mode in ("READ_ONLY", "PROPOSAL_ONLY"):
        assert service._mode_scope_violation({"task_mode": mode}, ["data/x.csv"], bridge_module) == []


def test_a_traversing_or_dot_prefixed_path_is_never_treated_as_inside_the_envelope():
    bridge_module = load_bridge()
    for path in ("./tests/x.py", "../tests/x.py", "../control_plane/x.json"):
        violations = service._mode_scope_violation(
            {"task_mode": "EXECUTION_AUTHORIZED"}, [path], bridge_module
        )
        assert violations == [path], path


def test_the_scope_capability_cannot_contradict_the_envelope_it_reports(sandbox):
    gates = service.describe_capabilities(sandbox.root)["gates"]
    assert gates["execution_authorized_scope"] == gates["class_b_envelope"]
    assert list(gates["class_b_envelope"]) == list(load_bridge().CLASS_B_SCOPE_ROOTS)
    assert gates["execution_authorized_scope"] == ["control_plane/", "tests/", "docs/"]


