"""A-1c: the legacy ``running`` lane is isolated behind a fail-closed policy gate.

Every assertion here is about an *absence of effect* rather than the shape of a
return value: the whole control-plane tree is digested (path + bytes + mtime)
before and after a dispatch that must do nothing, so "the card was not moved,
not rewritten and not receipted" is a byte-level claim.  The suite fails if the
gate is removed, if it is widened to trust a caller argument, or if a policy that
is missing / unparsable / non-permitting is allowed to open the lane.

The gate itself lives in ``control_plane/task_dispatcher.py`` immediately before
step (3) of ``dispatch_card()`` -- the only writer of the legacy ``running``
state.  Production ships ``control_plane/policies/polaris_dispatch_lane_policy_v0.json``
with ``lanes.running.decision = "blocked"``, so the lane is shut where it matters
and stays shut by default; the sandboxes in the other test modules declare an
explicit, sandbox-local compatibility authorization so they can keep exercising
the archive/receipt semantics through that path.
"""

from __future__ import annotations

import hashlib
import importlib.util
import inspect
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROL_PLANE = REPO_ROOT / "control_plane"
DISPATCHER_PATH = CONTROL_PLANE / "task_dispatcher.py"
BRIDGE_PATH = CONTROL_PLANE / "hermes_dispatcher_bridge.py"
SHIPPED_POLICY = CONTROL_PLANE / "policies" / "polaris_dispatch_lane_policy_v0.json"

LANE_POLICY_FILENAME = "polaris_dispatch_lane_policy_v0.json"
LEGACY_LANE = "running"
GATE_AUTHORITY = "dispatcher.running_lane_gate"
BLOCKED = "blocked"
PERMITTED = "permitted"
LANES = ("pending", "running", "completed", "awaiting_approval", "failed")


def load_dispatcher():
    """Import the dispatcher from its file (it is not a package import)."""
    spec = importlib.util.spec_from_file_location("cp_dispatcher_lane_isolation", DISPATCHER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def dispatcher():
    return load_dispatcher()


def lane_policy_document(decision, **entry_overrides):
    """A dispatch-lane policy document for a throwaway root."""
    entry = {"decision": decision}
    entry.update(entry_overrides)
    return {"policy_id": "polaris.dispatch_lane.v0", "version": 1, "lanes": {LEGACY_LANE: entry}}


def write_policy(root, document):
    policies = Path(root) / "policies"
    policies.mkdir(parents=True, exist_ok=True)
    target = policies / LANE_POLICY_FILENAME
    if isinstance(document, str):
        target.write_text(document, encoding="utf-8")
    else:
        target.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def digest(root):
    """Path + bytes + mtime of every entry under ``root``: a strict no-write proof."""
    accumulator = hashlib.sha256()
    for item in sorted(Path(root).rglob("*")):
        stat = item.lstat()
        accumulator.update(str(item.relative_to(root)).encode("utf-8"))
        accumulator.update(b"\x00")
        accumulator.update(str(stat.st_mtime_ns).encode("ascii"))
        accumulator.update(b"\x00")
        if item.is_file():
            accumulator.update(item.read_bytes())
        accumulator.update(b"\x01")
    return accumulator.hexdigest()


def snapshot(root):
    """Every entry under ``root`` with size and mtime -- a readable difference."""
    state = {}
    for item in sorted(Path(root).rglob("*")):
        stat = item.lstat()
        state[str(item.relative_to(root))] = (stat.st_size, stat.st_mtime_ns)
    return state


def task_card(task_id, dispatcher):
    """The minimal card that passes ``dispatcher.validate``."""
    return {
        "schema_version": "control_plane.task_card/1.0",
        "task_id": task_id,
        "requested_by": "Kaka",
        "task_mode": "READ_ONLY",
        "execution_authorized": False,
        "status": "pending",
        "objective": "read-only verification of a control-plane task",
        "prohibited_domains": sorted(dispatcher.PROTECTED_DOMAINS),
        "acceptance": ["the legacy running lane is isolated"],
        "rollback": ["restore the task card from the archive receipt"],
    }


class Root:
    """A disposable control-plane root with only what a test puts in it."""

    def __init__(self, root, dispatcher):
        self.root = Path(root)
        self.dispatcher = dispatcher
        for lane in LANES:
            (self.root / "tasks" / lane).mkdir(parents=True, exist_ok=True)
        (self.root / "receipts").mkdir(parents=True, exist_ok=True)

    @property
    def paths(self):
        return self.dispatcher.resolve_paths(control_plane=self.root)

    def card(self, task_id):
        target = self.root / "tasks" / "pending" / "{0}.json".format(task_id)
        target.write_text(
            json.dumps(task_card(task_id, self.dispatcher), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return target

    def lane(self, name):
        return sorted(item.name for item in (self.root / "tasks" / name).glob("*.json"))

    def receipts(self):
        return sorted(item.name for item in (self.root / "receipts").glob("*"))

    def card_body(self, path):
        return json.loads(Path(path).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# 1: the shipped policy is the one production reads, and it blocks
# --------------------------------------------------------------------------- #
def test_shipped_production_policy_declares_the_lane_blocked(dispatcher):
    document = json.loads(SHIPPED_POLICY.read_text(encoding="utf-8"))
    assert document["lanes"][LEGACY_LANE]["decision"] == BLOCKED
    assert document["consumer"] == "control_plane/task_dispatcher.py :: decide_running_lane()"
    assert document["lanes"][LEGACY_LANE]["canonical_lane"] == "executing"


def test_production_root_resolves_the_shipped_policy_and_refuses(dispatcher):
    paths = dispatcher.resolve_paths(control_plane=CONTROL_PLANE)
    decision = dispatcher.decide_running_lane(paths)
    assert decision.permitted is False
    assert decision.decision == BLOCKED
    assert decision.policy_path == str(SHIPPED_POLICY)
    assert decision.policy_id == "polaris.dispatch_lane.v0"


# --------------------------------------------------------------------------- #
# 2: every doubt blocks -- absent, unparsable, objectless, non-permitting
# --------------------------------------------------------------------------- #
def test_absent_policy_blocks(tmp_path, dispatcher):
    root = Root(tmp_path / "cp", dispatcher)
    decision = dispatcher.decide_running_lane(root.paths)
    assert (decision.permitted, decision.decision) == (False, BLOCKED)
    assert decision.policy_id == "absent"
    assert LEGACY_LANE in decision.reason


def test_unparsable_policy_blocks(tmp_path, dispatcher):
    root = Root(tmp_path / "cp", dispatcher)
    write_policy(root.root, "{ this is not json ")
    decision = dispatcher.decide_running_lane(root.paths)
    assert (decision.permitted, decision.decision) == (False, BLOCKED)
    assert decision.policy_id == "unparsable"


def test_policy_without_a_lane_entry_blocks(tmp_path, dispatcher):
    root = Root(tmp_path / "cp", dispatcher)
    write_policy(root.root, {"policy_id": "polaris.dispatch_lane.v0", "version": 1, "lanes": {}})
    decision = dispatcher.decide_running_lane(root.paths)
    assert (decision.permitted, decision.decision) == (False, BLOCKED)
    assert "no entry" in decision.reason


def test_non_permitting_decision_blocks(tmp_path, dispatcher):
    root = Root(tmp_path / "cp", dispatcher)
    write_policy(root.root, lane_policy_document(BLOCKED))
    decision = dispatcher.decide_running_lane(root.paths)
    assert (decision.permitted, decision.decision) == (False, BLOCKED)


def test_unrecognised_decision_value_blocks(tmp_path, dispatcher):
    root = Root(tmp_path / "cp", dispatcher)
    write_policy(root.root, lane_policy_document("sure-go-ahead"))
    decision = dispatcher.decide_running_lane(root.paths)
    assert decision.permitted is False


@pytest.mark.parametrize("missing", ["authorized_by", "authorized_at"])
def test_permission_without_an_authorization_record_is_refused(tmp_path, dispatcher, missing):
    root = Root(tmp_path / "cp", dispatcher)
    entry = {"authorized_by": "Kaka", "authorized_at": "2026-09-27T00:00:00+08:00"}
    entry.pop(missing)
    write_policy(root.root, lane_policy_document(PERMITTED, **entry))
    decision = dispatcher.decide_running_lane(root.paths)
    assert (decision.permitted, decision.decision) == (False, BLOCKED)
    assert missing in decision.reason


def test_blank_authorization_fields_are_refused(tmp_path, dispatcher):
    root = Root(tmp_path / "cp", dispatcher)
    write_policy(root.root, lane_policy_document(PERMITTED, authorized_by="   ", authorized_at=""))
    decision = dispatcher.decide_running_lane(root.paths)
    assert decision.permitted is False


def test_a_complete_permission_is_granted(tmp_path, dispatcher):
    """The gate is a gate, not dead code: a complete permission opens the lane."""
    root = Root(tmp_path / "cp", dispatcher)
    write_policy(
        root.root,
        lane_policy_document(
            PERMITTED,
            authorized_by="Kaka (test fixture)",
            authorized_at="2026-09-27T00:00:00+08:00",
            authorization_ref="test fixture",
        ),
    )
    decision = dispatcher.decide_running_lane(root.paths)
    assert (decision.permitted, decision.decision) == (True, PERMITTED)


# --------------------------------------------------------------------------- #
# 3: authority cannot arrive as a caller argument
# --------------------------------------------------------------------------- #
def test_the_gate_takes_no_caller_switch(dispatcher):
    """Authority lives in the policy file: no caller argument can open the lane."""
    lane_parameters = list(inspect.signature(dispatcher.decide_running_lane).parameters)
    assert lane_parameters == ["paths", "lane"]
    forbidden = ("permit", "policy", "lane", "force", "bypass", "authorized", "allow", "override")
    for name in ("dispatch_card", "dispatch_pending"):
        parameters = [
            parameter for parameter in inspect.signature(getattr(dispatcher, name)).parameters
        ]
        assert not [item for item in parameters if item in forbidden], (name, parameters)


def test_the_bridge_dispatches_through_the_gated_function(dispatcher):
    """The bridge cannot bypass the gate: its dispatch leg *is* dispatch_card."""
    bridge = BRIDGE_PATH.read_text(encoding="utf-8")
    # the bridge declares and then uses exactly one dispatch entrypoint: the gated
    # function.  Neither the bridge nor its service writes a task lane itself.
    assert '"dispatch_entrypoint": "task_dispatcher.dispatch_card"' in bridge
    assert "dispatcher.dispatch_card(" in bridge
    # the bridge never writes a task lane: it has no move/rename primitive, and
    # every reference it makes to the legacy lane is an existence/hash read
    assert "shutil.move" not in bridge
    references = sorted(line.strip() for line in bridge.splitlines() if '"running"' in line)
    assert references == [
        'QUEUE_LANES = ("inbox", "ready", "running", "blocked", "done")',
        'for lane in ("pending", "running"):',
        'for lane in ("pending", "running"):',
    ]
    assert dispatcher.STATUS_RUNNING == LEGACY_LANE


# --------------------------------------------------------------------------- #
# 4: a refused dispatch writes nothing at all
# --------------------------------------------------------------------------- #
def test_blocked_dispatch_leaves_the_card_byte_identical(tmp_path, dispatcher):
    root = Root(tmp_path / "cp", dispatcher)
    # The shipped production policy, copied verbatim: this is the production case.
    write_policy(root.root, SHIPPED_POLICY.read_text(encoding="utf-8"))
    card_path = root.card("A1C-BLOCKED-DIRECT")
    before_digest, before_state = digest(root.root), snapshot(root.root)

    outcome = dispatcher.dispatch_card(card_path, root.paths)

    assert outcome.status == BLOCKED
    assert outcome.authority == GATE_AUTHORITY
    assert outcome.card_json_status == "pending"
    assert outcome.archived_path == str(card_path)
    assert outcome.receipt_state == "not_read"
    assert "legacy running lane is closed" in outcome.detail
    # nothing moved, nothing rewritten, nothing receipted
    assert digest(root.root) == before_digest
    assert snapshot(root.root) == before_state
    assert root.lane("running") == []
    assert root.receipts() == []
    body = root.card_body(card_path)
    assert body["status"] == "pending"
    assert "status_history" not in body
    assert "status_authority" not in body


def test_blocked_cli_sweep_leaves_every_card_byte_identical(tmp_path, dispatcher):
    root = Root(tmp_path / "cp", dispatcher)
    write_policy(root.root, SHIPPED_POLICY.read_text(encoding="utf-8"))
    for task_id in ("A1C-BLOCKED-SWEEP-1", "A1C-BLOCKED-SWEEP-2"):
        root.card(task_id)
    paths = root.paths
    paths.ensure()
    before_digest, before_state = digest(root.root), snapshot(root.root)

    outcomes = dispatcher.dispatch_pending(paths)

    assert [item.status for item in outcomes] == [BLOCKED, BLOCKED]
    assert [item.authority for item in outcomes] == [GATE_AUTHORITY, GATE_AUTHORITY]
    assert digest(root.root) == before_digest
    assert snapshot(root.root) == before_state
    assert root.lane("pending") == ["A1C-BLOCKED-SWEEP-1.json", "A1C-BLOCKED-SWEEP-2.json"]
    assert root.lane("running") == []
    assert root.receipts() == []


def test_the_refusal_is_recorded_in_the_outcome_not_on_disk(tmp_path, dispatcher):
    """The refusal is *reported*; the card stays untouched and carries no verdict."""
    root = Root(tmp_path / "cp", dispatcher)
    write_policy(root.root, SHIPPED_POLICY.read_text(encoding="utf-8"))
    card_path = root.card("A1C-BLOCKED-REPORTED")

    outcome = dispatcher.dispatch_card(card_path, root.paths)

    assert "polaris.dispatch_lane.v0" in outcome.detail
    assert BLOCKED in outcome.detail
    body = root.card_body(card_path)
    assert BLOCKED not in json.dumps(body, ensure_ascii=False)


def test_a_permitted_lane_still_claims_and_archives_the_card(tmp_path, dispatcher):
    """With an explicit authorization the legacy path still works end to end.

    The claim (step 3) happens before the agent runs, so the card's append-only
    history must carry the ``running`` entry written by ``dispatcher.dispatch``.
    """
    root = Root(tmp_path / "cp", dispatcher)
    write_policy(
        root.root,
        lane_policy_document(
            PERMITTED,
            authorized_by="Kaka (test fixture)",
            authorized_at="2026-09-27T00:00:00+08:00",
            authorization_ref="test fixture",
        ),
    )
    card_path = root.card("A1C-PERMITTED")

    outcome = dispatcher.dispatch_card(card_path, root.paths, hermes_bin=sys.executable, timeout=60)

    assert outcome.status != BLOCKED
    assert outcome.authority != GATE_AUTHORITY
    assert root.lane("pending") == []
    archived = {
        lane: files for lane in LANES for files in [root.lane(lane)] if files
    }
    assert "A1C-PERMITTED.json" in [name for files in archived.values() for name in files]
    claimed = Path(outcome.archived_path)
    history = root.card_body(claimed).get("status_history", [])
    # the claim is the first transition, and it is attributable to the dispatcher
    # rather than to the agent or the archive step
    assert history[0]["status"] == LEGACY_LANE
    assert history[0]["previous_status"] == "pending"
    assert history[0]["authority"] == "dispatcher.dispatch"
    assert [item["status"] for item in history][1:] != [], "the run must also be archived"
    assert root.lane("running") == []
