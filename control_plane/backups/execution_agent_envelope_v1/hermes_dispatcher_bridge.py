#!/usr/bin/env python3
"""Hermes dispatcher bridge — controller-authorized single-card handoff.

The bridge is the *mechanical gate executor* between the Polaris queue and
``control_plane/task_dispatcher.py``.  It never decides on its own that a task
may run: it requires a structured request that already sits in the approved
queue intake path (``control_plane/queue/inbox/``) and carries a controller /
orchestrator authorization record that references an existing controller-issued
document.  Only then does it walk the sanctioned flow:

    structured request (queue/inbox/)
      -> controller/orchestrator gate (this module)
      -> queue/ready/
      -> active/
      -> conformant tasks/pending/<TASK-ID>.json
      -> task_dispatcher.dispatch_card(<that single card>)
      -> Hermes
      -> agent receipt
      -> dispatcher archive

Guarantees, each covered by tests/test_hermes_dispatcher_bridge.py:

* only ``dispatch_card()`` is ever called, never ``dispatch_pending()`` — the
  bridge can only move the one card it wrote, never sweep the pending queue;
* a request without controller authorization metadata is rejected before a card
  exists and before any agent is invoked;
* expired requests, protected-domain targets, paths outside the Class-B scope
  envelope (``control_plane/``, ``tests/``, ``docs/``), approval classes above
  the ceiling, non-conformant modes and inconsistent execution_authorized flags are all rejected before agent invocation;
* duplicate ``task_id`` is refused by default; ``--overwrite`` additionally
  requires an explicit reason and appends an audit record;
* the process environment is never mutated (no ``CONTROL_PLANE_ROOT`` write,
  no Hermes safety-flag change — the dispatcher keeps ``--safe-mode``);
* the agent-receipt requirement is preserved: the bridge never writes and never
  pre-creates an agent receipt, and refuses to dispatch over a stale one.

What this bridge is NOT:

* it does not enforce ``allowed_paths``/``targets`` at execution time — the
  dispatcher does not independently check them, so this is **admission control,
  not execution isolation** (see docs/hermes_dispatcher_bridge.md);
* it is not an authority escalation: it cannot create a card that the
  controller has not already authorized on disk, and it never writes a task
  card for itself.

Exit codes: 0 completed, 1 usage error, 2 rejected (boundary violation),
3 held / awaiting approval, 4 dispatch failed, 5 staged (no dispatch requested).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

BRIDGE_VERSION = "1.3.0"
BRIDGE_CONTRACT = "control_plane.hermes_bridge/1.0"
TASK_CARD_SCHEMA_VERSION = "control_plane.task_card/1.0"

# Mirrors control_plane/task_dispatcher.py; kept in sync by contract tests that
# read both the dispatcher and contracts/hermes_bridge_task.schema.json.
PROTECTED_DOMAINS = (
    "holdings",
    "trading",
    "scoring_math",
    "production_scheduling",
    "publish_policy",
)
ALLOWED_MODES = ("READ_ONLY", "PROPOSAL_ONLY", "EXECUTION_AUTHORIZED")
ALLOWED_APPROVAL_CLASSES = ("A", "B")
APPROVAL_CEILING = "B"
EXECUTION_AGENT = "Hermes"
# A5 controlled executor vocabulary (2026-09-27 role realignment): the identities that hold the hands.
# Perplexity (designer), Pi Agent (scheduler) and WorkBuddy (data engineering) are not executor identities;
# adding one is a policy change, never a task-card change.
ALLOWED_EXECUTION_AGENTS = ("Hermes", "Cursor")

# The approved Class-B non-business repository envelope
# (control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md).  A declared scope may
# sit inside the control plane or one of the two non-business repository roots --
# never anywhere else.  The comparison is textual and separator-anchored, so
# "tests/foo.py" sits under "tests/" while "tests_old/foo.py" does not.
CLASS_B_SCOPE_ROOTS = ("control_plane/", "tests/", "docs/")
SCOPE_ENVELOPE_CHECK = "scope.inside_class_b_envelope"

# Required keys, mirrored by contracts/hermes_bridge_task.schema.json and
# contracts/hermes_bridge_receipt.schema.json.  tests/test_hermes_dispatcher_bridge.py
# fails if these tuples and the schema files ever drift apart.
REQUEST_REQUIRED_KEYS = (
    "task_id",
    "requested_by",
    "objective",
    "targets",
    "allowed_paths",
    "non_goals",
    "stop_conditions",
    "authorization",
)
AUTHORIZATION_REQUIRED_KEYS = (
    "controller_id",
    "authorized_by",
    "authorization_ref",
    "authorized_at",
    "approval_class",
    "task_mode",
    "execution_authorized",
    "expires_at",
    "acceptance",
    "rollback",
)
CARD_REQUIRED_KEYS = (
    "schema_version",
    "task_id",
    "requested_by",
    "orchestrator",
    "execution_agent",
    "task_mode",
    "execution_authorized",
    "approval_class",
    "status",
    "created_at",
    "expires_at",
    "objective",
    "targets",
    "allowed_paths",
    "protected_domains",
    "prohibited_domains",
    "non_goals",
    "stop_conditions",
    "acceptance",
    "rollback",
    "receipt_path",
    "dispatcher_receipt_path",
    "timeout_seconds",
    "bridge_contract",
)
RECEIPT_REQUIRED_KEYS = (
    "bridge_version",
    "bridge_contract",
    "task_id",
    "status",
    "status_authority",
    "detail",
    "card_json_status",
    "gate",
    "authorization",
    "exit_code",
)

QUEUE_LANES = ("inbox", "ready", "running", "blocked", "done")
AUTHORIZATION_REF_LANES = ("active", "queue/ready")

DECISION_DISPATCH = "DISPATCH"
DECISION_HOLD = "HOLD"
DECISION_REJECT = "REJECT"

STATUS_STAGED = "staged"

EXIT_COMPLETED = 0
EXIT_USAGE = 1
EXIT_REJECTED = 2
EXIT_HELD = 3
EXIT_FAILED = 4
EXIT_STAGED = 5

DEFAULT_BRIDGE_EXPIRY_DAYS = 7
TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")

REQUEST_TEMPLATE = """# Structured Task Request (INBOX)

- Task ID: <TASK-ID>
- Status: INBOX
- Requested by: Kaka
- Requested at: <ISO-8601>
- Objective: <one-sentence objective>

## Declared target set

- control_plane/<file-or-directory>

## Authorized write scope (allowed_paths)

- control_plane/<file-or-directory>/

## Non-goals

- No writes outside the Class-B scope envelope (control_plane/, tests/, docs/).
- No business-state mutation.

## Stop conditions

- Any requested write outside the Class-B scope envelope (control_plane/, tests/, docs/).
- Any approval escalation above the card's class.

## Expected receipt path

- control_plane/receipts/<TASK-ID>__RECEIPT.md

## Controller authorization

```json
{
  "controller_id": "<controller or orchestrator identity>",
  "authorized_by": "Kaka",
  "authorization_ref": "control_plane/active/<CONTROLLER-ISSUED-DOC>.md",
  "approval_class": "B",
  "task_mode": "PROPOSAL_ONLY",
  "execution_authorized": false,
  "authorized_at": "<ISO-8601>",
  "expires_at": "<ISO-8601>",
  "execution_agent": "Hermes",
  "acceptance": ["<acceptance criterion>"],
  "rollback": "<rollback statement>"
}
```
"""


class BridgeError(Exception):
    """Usage-level failure: the request cannot even be examined."""


# --------------------------------------------------------------------------- #
# request parsing
# --------------------------------------------------------------------------- #
def _clean(value):
    return value.strip().strip("*`_ ").strip()


def _bullet(text, label):
    """Return the value of ``- <label>: value`` (case-insensitive)."""
    pattern = re.compile(
        r"^\s*[-*]\s*{0}\s*:\s*(?P<value>.*)$".format(re.escape(label)), re.IGNORECASE
    )
    for line in text.splitlines():
        match = pattern.match(line)
        if match:
            return _clean(match.group("value"))
    return None


def _section(text, heading):
    """Return the body of ``## <heading>`` up to the next level-2 heading."""
    lines = text.splitlines()
    collected = []
    active = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            active = stripped[3:].strip().lower() == heading.lower()
            continue
        if active:
            collected.append(line)
    return "\n".join(collected).strip("\n")


def _bullets(section):
    items = []
    for line in section.splitlines():
        match = re.match(r"^\s*[-*]\s+(?P<value>.*)$", line)
        if match:
            value = _clean(match.group("value"))
            if value:
                items.append(value)
    return items


def _fenced_json(section):
    """Return the first ```json fenced block inside ``section``."""
    match = re.search(r"```json\s*\n(?P<body>.*?)```", section, re.DOTALL | re.IGNORECASE)
    if match is None:
        return None
    try:
        return json.loads(match.group("body"))
    except json.JSONDecodeError as exc:
        raise BridgeError("controller authorization block is not valid JSON: {0}".format(exc))


def parse_instant(value):
    """Parse an ISO-8601 instant; ``Z`` and offsets are honoured."""
    if value is None:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return parsed


def current_instant(override=None):
    if override:
        parsed = parse_instant(override)
        if parsed is None:
            raise BridgeError("--now must be an ISO-8601 instant, got {0!r}".format(override))
        return parsed
    return datetime.now(timezone.utc).astimezone()


def isoformat(instant):
    return instant.astimezone().isoformat(timespec="seconds")


def sha256_file(path):
    digest = hashlib.sha256()
    digest.update(Path(path).read_bytes())
    return digest.hexdigest()


def read_request(path):
    text = Path(path).read_text(encoding="utf-8")
    authorization = _fenced_json(_section(text, "Controller authorization"))
    targets = _bullets(_section(text, "Declared target set"))
    allowed_paths = _bullets(_section(text, "Authorized write scope (allowed_paths)"))
    if not allowed_paths:
        allowed_paths = _bullets(_section(text, "Allowed paths"))
    objective = _bullet(text, "Objective") or _section(text, "Objective")
    request = {
        "task_id": _bullet(text, "Task ID"),
        "requested_by": _bullet(text, "Requested by"),
        "requested_at": _bullet(text, "Requested at"),
        "objective": objective,
        "targets": targets,
        "allowed_paths": allowed_paths,
        "non_goals": _bullets(_section(text, "Non-goals")),
        "stop_conditions": _bullets(_section(text, "Stop conditions")),
        "expected_receipt_path": _bullet(text, "Expected receipt path"),
        "authorization": authorization,
    }
    return request


# --------------------------------------------------------------------------- #
# gate
# --------------------------------------------------------------------------- #
@dataclass
class GateCheck:
    name: str
    ok: bool
    detail: str = ""

    def as_dict(self):
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


@dataclass
class GateResult:
    decision: str
    detail: str
    checks: list = field(default_factory=list)

    def as_dict(self):
        return {
            "decision": self.decision,
            "detail": self.detail,
            "checks": [check.as_dict() for check in self.checks],
        }


def _path_token_violation(value):
    """Return the offending token when a declared path touches a protected domain."""
    normalized = str(value).replace("\\", "/").strip().strip("/")
    for token in normalized.split("/"):
        if token in PROTECTED_DOMAINS:
            return token
    lowered = normalized.lower()
    for domain in PROTECTED_DOMAINS:
        if domain in lowered:
            return domain
    return None


def _scope_envelope_root(value):
    """Return the Class-B scope root a declared path sits under, or ``None``.

    The test is textual and separator-anchored: the path must start with one of
    ``control_plane/``, ``tests/`` or ``docs/`` in full, so ``tests_old/x.py``,
    ``docs_archive/x.md`` and a bare ``tests`` are not inside the envelope.
    """
    text = str(value)
    for root in CLASS_B_SCOPE_ROOTS:
        if text.startswith(root):
            return root
    return None


def _path_shape_violation(value):
    text = str(value)
    if text.startswith("/") or text.startswith("~"):
        return "absolute path is not allowed: {0}".format(text)
    parts = [part for part in text.replace("\\", "/").split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        return "parent traversal is not allowed: {0}".format(text)
    if _scope_envelope_root(text) is None:
        return "path must stay inside the Class-B scope envelope ({0}): {1}".format(
            ", ".join(CLASS_B_SCOPE_ROOTS), text
        )
    return None


def normalize_controller_ref(value):
    """Normalise an authorization_ref.

    House documents write paths with the ``control_plane/`` prefix; the
    authorization reference may therefore be given either as
    ``control_plane/active/X.md`` or as ``active/X.md``.
    """
    text = str(value).strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    text = text.lstrip("/")
    if text.startswith("control_plane/"):
        text = text[len("control_plane/") :]
    return text


def evaluate_gate(request, root, now, *, allow_overwrite=False, overwrite_reason=None):
    """Run every pre-dispatch gate check and classify the request."""
    checks = []

    def add(name, ok, detail=""):
        checks.append(GateCheck(name, ok, detail))
        return ok

    task_id = request.get("task_id")
    add("task_id", bool(task_id), "task_id is {0!r}".format(task_id))
    if task_id:
        add(
            "task_id_shape",
            bool(TASK_ID_PATTERN.match(str(task_id))),
            "task_id must match [A-Za-z0-9][A-Za-z0-9._-]* (no separators, no traversal)",
        )

    authorization = request.get("authorization")
    if not isinstance(authorization, dict):
        add("controller_authorization", False, "no controller/orchestrator authorization record")
        return GateResult(DECISION_REJECT, "no controller/orchestrator authorization record", checks)

    for key in ("controller_id", "authorized_by", "authorization_ref", "authorized_at"):
        add(
            "authorization.{0}".format(key),
            bool(authorization.get(key)),
            "{0} is required in the controller authorization record".format(key),
        )

    approval_class = str(authorization.get("approval_class", "")).strip().upper()
    add(
        "approval_ceiling",
        approval_class in ALLOWED_APPROVAL_CLASSES,
        "approval class {0!r} exceeds the bridge ceiling {1} (allowed: {2})".format(
            authorization.get("approval_class"), APPROVAL_CEILING, ", ".join(ALLOWED_APPROVAL_CLASSES)
        ),
    )

    task_mode = str(authorization.get("task_mode", "")).strip().upper()
    add(
        "task_mode",
        task_mode in ALLOWED_MODES,
        "task_mode {0!r} must be one of {1}".format(
            authorization.get("task_mode"), ", ".join(ALLOWED_MODES)
        ),
    )

    add(
        "execution_authorized_consistent",
        ((task_mode == "EXECUTION_AUTHORIZED" and authorization.get("execution_authorized") is True) or (task_mode != "EXECUTION_AUTHORIZED" and authorization.get("execution_authorized", False) is False)),
        "execution_authorized must be true for EXECUTION_AUTHORIZED and false otherwise; the bridge only forwards existing authority",
    )

    execution_agent = str(
        authorization.get("execution_agent") or EXECUTION_AGENT
    ).strip()
    add(
        "execution_agent",
        execution_agent.lower() in {known.lower() for known in ALLOWED_EXECUTION_AGENTS},
        "execution_agent {0!r} is not one of the controlled executor identities {1}".format(
            execution_agent, ", ".join(ALLOWED_EXECUTION_AGENTS)
        ),
    )

    objective = request.get("objective")
    add("objective", bool(objective and str(objective).strip()), "objective is required")

    allowed_paths = request.get("allowed_paths") or []
    add(
        "allowed_paths_declared",
        bool(allowed_paths),
        "allowed_paths must declare at least one path (declared target set is explicit)",
    )

    declared = list(allowed_paths) + list(request.get("targets") or [])
    shape_ok = True
    domain_ok = True
    for value in declared:
        shape = _path_shape_violation(value)
        if shape:
            shape_ok = False
            add(SCOPE_ENVELOPE_CHECK, False, shape)
        token = _path_token_violation(value)
        if token:
            domain_ok = False
            add("protected_domain", False, "declared path touches protected domain {0!r}: {1}".format(token, value))
    if shape_ok:
        add(
            SCOPE_ENVELOPE_CHECK,
            True,
            "every declared path stays inside the Class-B scope envelope ({0})".format(
                ", ".join(CLASS_B_SCOPE_ROOTS)
            ),
        )
    if domain_ok:
        add("protected_domain", True, "no declared path touches a protected domain")

    add(
        "non_goals",
        bool(request.get("non_goals")),
        "non-goals must be written (queue dispatch policy)",
    )
    add(
        "stop_conditions",
        bool(request.get("stop_conditions")),
        "stop conditions must be written (queue dispatch policy)",
    )
    acceptance = authorization.get("acceptance")
    add(
        "acceptance",
        bool(acceptance),
        "acceptance criteria must be written in the authorization record",
    )
    add(
        "rollback",
        bool(authorization.get("rollback")),
        "rollback statement must be written in the authorization record",
    )

    expires_at = parse_instant(authorization.get("expires_at"))
    expiry_declared = authorization.get("expires_at") is not None
    if expiry_declared and expires_at is None:
        add("expires_at", False, "expires_at is not a valid ISO-8601 instant")
    elif expires_at is None:
        add("expires_at", False, "expires_at is required")
    else:
        add(
            "expires_at",
            now <= expires_at,
            "request expired at {0}".format(isoformat(expires_at)),
        )

    authorization_ref = authorization.get("authorization_ref")
    if authorization_ref:
        normalized_ref = normalize_controller_ref(authorization_ref)
        candidate = (root / normalized_ref).resolve()
        inside_root = root.resolve() in candidate.parents
        lane_ok = any(
            normalized_ref.startswith(lane + "/") for lane in AUTHORIZATION_REF_LANES
        )
        traversal = ".." in normalized_ref.split("/")
        exists = candidate.is_file()
        add(
            "authorization_ref.exists",
            exists and inside_root and lane_ok and not traversal,
            "authorization_ref must be an existing controller document under active/ "
            "or queue/ready/ (got {0!r})".format(authorization_ref),
        )
        mentions = False
        if exists:
            try:
                mentions = str(task_id) in candidate.read_text(encoding="utf-8")
            except Exception as exc:  # unreadable reference is not a valid authorization
                add("authorization_ref.mentions_task", False, "authorization_ref is unreadable: {0}".format(exc))
            else:
                add(
                    "authorization_ref.mentions_task",
                    mentions,
                    "authorization_ref does not mention task_id {0!r}".format(task_id),
                )

    duplicate = None
    if task_id:
        for lane in ("pending", "running"):
            candidate = root / "tasks" / lane / (str(task_id) + ".json")
            if candidate.exists():
                duplicate = candidate
                break
    if duplicate is not None:
        if not allow_overwrite:
            add(
                "duplicate_task_id",
                False,
                "task card already exists at {0}; use --overwrite <reason> to replace it".format(
                    duplicate.relative_to(root)
                ),
            )
        elif not overwrite_reason:
            add(
                "duplicate_task_id",
                False,
                "--overwrite requires --overwrite-reason (auditable replacement)",
            )
        else:
            add(
                "duplicate_task_id",
                True,
                "replacing {0} under --overwrite: {1}".format(
                    duplicate.relative_to(root), overwrite_reason
                ),
            )

    stale_receipt = root / "receipts" / (str(task_id) + "_agent_receipt.md") if task_id else None
    if stale_receipt is not None and stale_receipt.exists():
        if allow_overwrite and overwrite_reason:
            add(
                "stale_agent_receipt",
                True,
                "stale agent receipt {0} will be superseded under --overwrite".format(
                    stale_receipt.relative_to(root)
                ),
            )
        else:
            add(
                "stale_agent_receipt",
                False,
                "stale agent receipt {0} exists; clear it explicitly or use --overwrite <reason>".format(
                    stale_receipt.relative_to(root)
                ),
            )

    failed = [check for check in checks if not check.ok]
    if not failed:
        return GateResult(DECISION_DISPATCH, "request satisfies the dispatch gate", checks)

    hold_names = ("expires_at", "duplicate_task_id")
    boundary = any(
        check.name.startswith(("protected_domain", "scope.", "authorization"))
        or check.name
        in (
            "controller_authorization",
            "approval_ceiling",
            "task_mode",
            "execution_authorized_false",
            "execution_agent",
            "stale_agent_receipt",
            "task_id_shape",
        )
        for check in failed
    )
    if boundary:
        decision = DECISION_REJECT
    elif any(check.name in hold_names for check in failed):
        decision = DECISION_HOLD
    else:
        decision = DECISION_REJECT
    first = failed[0]
    return GateResult(decision, first.detail or first.name, checks)


# --------------------------------------------------------------------------- #
# card + records
# --------------------------------------------------------------------------- #
def build_card(request, root, authorization, *, created_at, expires_at, timeout, workdir):
    task_id = str(request["task_id"])
    card = {
        "schema_version": TASK_CARD_SCHEMA_VERSION,
        "task_id": task_id,
        "requested_by": request.get("requested_by") or authorization.get("authorized_by") or "Kaka",
        "orchestrator": authorization.get("controller_id") or "controller",
        "execution_agent": authorization.get("execution_agent") or EXECUTION_AGENT,
        "task_mode": str(authorization.get("task_mode")).upper(),
        "execution_authorized": authorization.get("execution_authorized") if str(authorization.get("task_mode")).upper() == "EXECUTION_AUTHORIZED" else False,
        "approval_class": str(authorization.get("approval_class")).upper(),
        "status": "pending",
        "created_at": created_at,
        "expires_at": expires_at,
        "project_root": str(root.parent),
        "contract_ref": "CONTROL_PLANE_CHARTER.md",
        "authority_order": [
            "CONTROL_PLANE_CHARTER.md",
            "this task card (explicit authorization fields)",
            "AGENTS.md / DATA_CONVENTIONS.md / production gates",
        ],
        "objective": str(request["objective"]).strip(),
        "inputs": [
            {"path": str(request.get("expected_receipt_path") or "control_plane/receipts/"), "role": "expected receipt path"}
        ],
        "targets": list(request.get("targets") or []),
        "allowed_paths": list(request["allowed_paths"]),
        "allowed_actions": ["read", "analyze", "write_receipt"],
        "protected_domains": list(PROTECTED_DOMAINS),
        "prohibited_domains": list(PROTECTED_DOMAINS),
        "prohibited_actions": [
            "modify, move, rename or delete any file outside allowed_paths",
            "touch holdings, trading, scoring, scheduling or publish policy",
            "run apply, deploy, publish, trading or scheduling commands",
            "read or output secrets, tokens or credentials",
        ],
        "non_goals": list(request.get("non_goals") or []),
        "stop_conditions": list(request.get("stop_conditions") or []),
        "acceptance": list(authorization.get("acceptance") or []),
        "rollback": str(authorization.get("rollback") or ""),
        "receipt_path": "control_plane/receipts/{0}_agent_receipt.md".format(task_id),
        "dispatcher_receipt_path": "control_plane/receipts/{0}_dispatcher_receipt.md".format(task_id),
        "timeout_seconds": int(timeout),
        "bridge_contract": {
            "contract": BRIDGE_CONTRACT,
            "bridge_version": BRIDGE_VERSION,
            "single_card_dispatch_only": True,
            "dispatch_entrypoint": "task_dispatcher.dispatch_card",
            "queue_item": _relative(request.get("request_path"), root),
            "controller_authorization": {
                "controller_id": authorization.get("controller_id"),
                "authorized_by": authorization.get("authorized_by"),
                "authorization_ref": authorization.get("authorization_ref"),
                "authorized_at": authorization.get("authorized_at"),
                "approval_class": str(authorization.get("approval_class", "")).upper(),
            },
            "admission_control_note": (
                "targets/allowed_paths are validated by the bridge only; the dispatcher does "
                "not independently enforce them, so this is admission control, not execution isolation"
            ),
        },
    }
    if workdir is not None:
        card["bridge_contract"]["workdir"] = str(workdir)
    return card


def validate_card_shape(card):
    """Refuse to hand the dispatcher a card that is missing a required key.

    This is the bridge's own belt-and-braces check: the dispatcher validates the
    card too, but a card that fails *its* gate is only discovered after a
    dispatch attempt, which would park the task in ``tasks/awaiting_approval/``.
    """
    missing = [key for key in CARD_REQUIRED_KEYS if key not in card]
    if missing:
        raise BridgeError("task card is missing required keys: {0}".format(", ".join(missing)))
    if card["task_mode"] == "EXECUTION_AUTHORIZED":
        if card["execution_authorized"] is not True:
            raise BridgeError("task card must carry execution_authorized = true when task_mode is EXECUTION_AUTHORIZED")
    elif card["execution_authorized"] is not False:
        raise BridgeError("task card must carry execution_authorized = false unless task_mode is EXECUTION_AUTHORIZED")
    if not set(PROTECTED_DOMAINS).issubset(set(card.get("prohibited_domains") or [])):
        raise BridgeError("task card must prohibit every protected domain")
    contract = card.get("bridge_contract") or {}
    if contract.get("single_card_dispatch_only") is not True:
        raise BridgeError("task card must declare single-card dispatch")
    return card


def _relative(value, root):
    if not value:
        return None
    try:
        return str(Path(value).resolve().relative_to(Path(root).resolve()))
    except Exception:
        return str(value)


def render_ready_record(request, authorization, gate, *, task_id, timestamp, card_path):
    lines = [
        "# READY Queue Item",
        "",
        "- Task ID: {0}".format(task_id),
        "- Queue state: READY",
        "- Created at: {0}".format(timestamp),
        "- Queue class: Class-{0} / scope envelope: {1}".format(
            str(authorization.get("approval_class", "")).upper(),
            ", ".join(CLASS_B_SCOPE_ROOTS),
        ),
        "- Created by: hermes_dispatcher_bridge {0} (controller-authorized)".format(BRIDGE_VERSION),
        "",
        "## Requested objective",
        "",
        str(request["objective"]).strip(),
        "",
        "## Authorized scope",
        "",
        "- control_plane/, tests/, docs/ (Class-B scope envelope)",
        "",
        "## Approval ceiling",
        "",
        "- {0}".format(str(authorization.get("approval_class", "")).upper()),
        "",
        "## Declared target set",
        "",
    ]
    for item in request.get("targets") or []:
        lines.append("- {0}".format(item))
    lines += ["", "## Allowed paths", ""]
    for item in request.get("allowed_paths") or []:
        lines.append("- {0}".format(item))
    lines += ["", "## Non-goals", ""]
    for item in request.get("non_goals") or []:
        lines.append("- {0}".format(item))
    lines += ["", "## Stop conditions", ""]
    for item in request.get("stop_conditions") or []:
        lines.append("- {0}".format(item))
    lines += [
        "",
        "## Controller authorization",
        "",
        "- controller_id: {0}".format(authorization.get("controller_id")),
        "- authorized_by: {0}".format(authorization.get("authorized_by")),
        "- authorization_ref: {0}".format(authorization.get("authorization_ref")),
        "- authorized_at: {0}".format(authorization.get("authorized_at")),
        "- expires_at: {0}".format(authorization.get("expires_at")),
        "",
        "## Gate decision",
        "",
        "- Decision: {0}".format(gate.decision),
        "- Detail: {0}".format(gate.detail),
        "",
        "## Expected outputs",
        "",
        "- control_plane/tasks/pending/{0}.json".format(task_id),
        "- {0}".format(_relative(card_path, card_path.parents[3])),
        "",
        "## Next action",
        "",
        "- Dispatch the single task card through task_dispatcher.dispatch_card().",
        "",
    ]
    return "\n".join(lines)


def render_active_record(request, authorization, card, *, task_id, timestamp):
    lines = [
        "# ACTIVE Task Card — {0}".format(task_id),
        "",
        "- Task ID: {0}".format(task_id),
        "- Status: EXECUTING",
        "- Approval class: {0}".format(card["approval_class"]),
        "- Execution mode: {0}".format(card["task_mode"]),
        "- Execution agent: {0}".format(card["execution_agent"]),
        "- Orchestrator: {0}".format(card["orchestrator"]),
        "- Requested by: {0}".format(card["requested_by"]),
        "- Authorized at: {0}".format(authorization.get("authorized_at")),
        "- Expires at: {0}".format(card["expires_at"]),
        "- Opened at: {0}".format(timestamp),
        "- Single-card dispatch: task_dispatcher.dispatch_card() only (never dispatch_pending)",
        "",
        "## Objective",
        "",
        card["objective"],
        "",
        "## Allowed paths",
        "",
    ]
    for item in card["allowed_paths"]:
        lines.append("- {0}".format(item))
    lines += ["", "## Prohibited domains", ""]
    lines.append("- {0}".format(", ".join(card["prohibited_domains"])))
    lines += ["", "## Non-goals", ""]
    for item in card["non_goals"]:
        lines.append("- {0}".format(item))
    lines += ["", "## Stop conditions", ""]
    for item in card["stop_conditions"]:
        lines.append("- {0}".format(item))
    lines += ["", "## Acceptance", ""]
    for item in card["acceptance"]:
        lines.append("- {0}".format(item))
    lines += [
        "",
        "## Rollback",
        "",
        card["rollback"],
        "",
        "## Evidence paths",
        "",
        "- Agent receipt: control_plane/receipts/{0}_agent_receipt.md".format(task_id),
        "- Dispatcher receipt: control_plane/receipts/{0}_dispatcher_receipt.md".format(task_id),
        "- Dispatcher log: control_plane/receipts/{0}_dispatcher.log".format(task_id),
        "- Bridge receipt: control_plane/receipts/{0}_bridge_receipt.json".format(task_id),
        "",
        "## Governance gap",
        "",
        "- control_plane/runtime/POLARIS_RUNTIME_STATE_MODEL.md declares a route record at",
        "  control_plane/runtime/routes/<TASK-ID>.route.md. The bridge is not authorized to write",
        "  runtime records, so the route record remains a controller action.",
        "",
    ]
    return "\n".join(lines)


def render_blocked_record(request, gate, *, task_id, timestamp):
    lines = [
        "# {0} Queue Item".format(gate.decision),
        "",
        "- Task ID: {0}".format(task_id),
        "- Queue state: {0}".format("BLOCKED" if gate.decision == DECISION_HOLD else "REJECTED"),
        "- Decision: {0}".format(gate.decision),
        "- Decided at: {0}".format(timestamp),
        "- Decided by: hermes_dispatcher_bridge {0}".format(BRIDGE_VERSION),
        "- Detail: {0}".format(gate.detail),
        "",
        "## Gate checks",
        "",
        "| Check | Result | Detail |",
        "|---|---|---|",
    ]
    for check in gate.checks:
        lines.append(
            "| {0} | {1} | {2} |".format(
                check.name,
                "pass" if check.ok else "FAIL",
                check.detail.replace("|", "\\|") if check.detail else "-",
            )
        )
    lines += [
        "",
        "## Next action",
        "",
        "- No task card was written and no agent was invoked.",
        "- Resolve the failing check, correct the queue item, and re-run the bridge.",
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# orchestration
# --------------------------------------------------------------------------- #
def load_dispatcher(root):
    path = Path(root) / "task_dispatcher.py"
    if not path.is_file():
        raise BridgeError("task_dispatcher.py not found under {0}".format(root))
    spec = importlib.util.spec_from_file_location("cp_dispatcher_for_bridge", path)
    if spec is None or spec.loader is None:
        raise BridgeError("task_dispatcher.py is not importable: {0}".format(path))
    module = importlib.util.module_from_spec(spec)
    # Register before exec_module: dataclasses resolves string annotations (and the KW_ONLY
    # pseudo-field) through sys.modules[cls.__module__], so an unregistered module raises
    # AttributeError: 'NoneType' object has no attribute '__dict__' on any dispatcher that
    # uses `from __future__ import annotations`.
    sys.modules[spec.name] = module
    # Loading the dispatcher must not leave a __pycache__ behind in the control plane: the
    # bridge only reads it, and bytecode written next to task_dispatcher.py is a write
    # outside the bridge's authorized scope.
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def append_audit(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def run(args):
    root = Path(args.control_plane_root).expanduser().resolve() if args.control_plane_root else None
    if root is None:
        root = Path(os.environ.get("CONTROL_PLANE_ROOT") or ".").expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)

    started = isoformat(current_instant(args.now))
    inbox_path = Path(args.inbox).expanduser().resolve()
    inbox_dir = (root / "queue" / "inbox").resolve()
    if not inbox_path.is_file():
        raise BridgeError("queue item not found: {0}".format(inbox_path))
    if inbox_dir not in inbox_path.parents:
        raise BridgeError(
            "structured requests are accepted only through {0}; got {1}".format(
                inbox_dir, inbox_path
            )
        )

    request = read_request(inbox_path)
    request["request_path"] = str(inbox_path)
    dispatcher = load_dispatcher(root)
    paths = dispatcher.resolve_paths(control_plane=root)
    paths.ensure()

    now = current_instant(args.now)
    task_id = str(request.get("task_id") or inbox_path.stem)
    authorization = request.get("authorization") or {}
    timeout = args.timeout
    workdir = Path(args.workdir).expanduser() if args.workdir else None

    gate = evaluate_gate(
        request,
        root,
        now,
        allow_overwrite=args.overwrite,
        overwrite_reason=args.overwrite_reason,
    )

    result = {
        "bridge_version": BRIDGE_VERSION,
        "bridge_contract": BRIDGE_CONTRACT,
        "task_id": task_id,
        "started_at": started,
        "status": None,
        "status_authority": None,
        "detail": gate.detail,
        "card_json_status": None,
        "dispatcher_receipt_path": None,
        "dispatcher_log_path": None,
        "agent_receipt_path": None,
        "archive_path": None,
        "card_path": None,
        "request_path": _relative(inbox_path, root),
        "ready_path": None,
        "active_path": None,
        "blocked_path": None,
        "gate": gate.as_dict(),
        "authorization": {
            "controller_id": authorization.get("controller_id"),
            "authorized_by": authorization.get("authorized_by"),
            "authorization_ref": authorization.get("authorization_ref"),
            "authorized_at": authorization.get("authorized_at"),
            "expires_at": authorization.get("expires_at"),
            "approval_class": authorization.get("approval_class"),
            "task_mode": authorization.get("task_mode"),
        },
        "overwrite": None,
        "stage_only": bool(args.stage_only),
        "dry_run": bool(args.dry_run),
        "exit_code": EXIT_REJECTED,
    }
    audit_path = paths.receipts / "{0}_bridge_audit.jsonl".format(task_id)

    if gate.decision != DECISION_DISPATCH:
        blocked_path = root / "queue" / "blocked" / "{0}__{1}__{2}.md".format(
            now.strftime("%Y%m%d-%H%M%S"), task_id, gate.decision
        )
        if not args.dry_run:
            blocked_path.parent.mkdir(parents=True, exist_ok=True)
            blocked_path.write_text(
                render_blocked_record(request, gate, task_id=task_id, timestamp=isoformat(now)),
                encoding="utf-8",
            )
            append_audit(
                audit_path,
                {
                    "at": isoformat(now),
                    "task_id": task_id,
                    "decision": gate.decision,
                    "detail": gate.detail,
                    "request_path": _relative(inbox_path, root),
                    "bridge_version": BRIDGE_VERSION,
                },
            )
            result["blocked_path"] = _relative(blocked_path, root)
        result["status"] = (
            dispatcher.STATUS_AWAITING_APPROVAL
            if gate.decision == DECISION_HOLD
            else "rejected"
        )
        result["status_authority"] = "bridge.gate"
        result["exit_code"] = EXIT_HELD if gate.decision == DECISION_HOLD else EXIT_REJECTED
        result["finished_at"] = isoformat(current_instant(args.now))
        if args.dry_run:
            result["status"] = "dry_run_{0}".format(result["status"])
        _emit(result, paths, args, audit_path, now)
        return result

    card = build_card(
        request,
        root,
        authorization,
        created_at=isoformat(now),
        expires_at=authorization.get("expires_at"),
        timeout=timeout,
        workdir=workdir,
    )
    validate_card_shape(card)
    card_path = root / "tasks" / "pending" / "{0}.json".format(task_id)
    ready_path = root / "queue" / "ready" / "{0}__{1}__READY.md".format(
        now.strftime("%Y%m%d-%H%M%S"), task_id
    )
    active_path = root / "active" / "{0}.md".format(task_id)

    result["card_path"] = _relative(card_path, root)
    result["ready_path"] = _relative(ready_path, root)
    result["active_path"] = _relative(active_path, root)

    previous_card = None
    if args.overwrite:
        for lane in ("pending", "running"):
            candidate = root / "tasks" / lane / "{0}.json".format(task_id)
            if candidate.exists():
                previous_card = {
                    "path": _relative(candidate, root),
                    "sha256": sha256_file(candidate),
                    "reason": args.overwrite_reason,
                    "at": isoformat(now),
                }
                break
    stale_receipt = paths.receipts / "{0}_agent_receipt.md".format(task_id)
    superseded_receipt = None
    if args.overwrite and stale_receipt.exists():
        superseded_receipt = stale_receipt.with_name(
            "{0}_agent_receipt.superseded-{1}.md".format(task_id, now.strftime("%Y%m%d-%H%M%S"))
        )
    result["overwrite"] = previous_card

    if not args.dry_run:
        ready_path.parent.mkdir(parents=True, exist_ok=True)
        active_path.parent.mkdir(parents=True, exist_ok=True)
        card_path.parent.mkdir(parents=True, exist_ok=True)
        if superseded_receipt is not None:
            stale_receipt.replace(superseded_receipt)
        ready_path.write_text(
            render_ready_record(
                request, authorization, gate, task_id=task_id, timestamp=isoformat(now), card_path=card_path
            ),
            encoding="utf-8",
        )
        active_path.write_text(
            render_active_record(request, authorization, card, task_id=task_id, timestamp=isoformat(now)),
            encoding="utf-8",
        )
        card_path.write_text(
            json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        append_audit(
            audit_path,
            {
                "at": isoformat(now),
                "task_id": task_id,
                "decision": gate.decision,
                "card_path": result["card_path"],
                "ready_path": result["ready_path"],
                "active_path": result["active_path"],
                "card_sha256": sha256_file(card_path),
                "overwrite": previous_card,
                "superseded_agent_receipt": _relative(superseded_receipt, root),
                "stage_only": bool(args.stage_only),
                "bridge_version": BRIDGE_VERSION,
            },
        )

    if args.dry_run:
        result["status"] = "dry_run_ready"
        result["status_authority"] = "bridge.gate"
        result["exit_code"] = EXIT_STAGED
        result["finished_at"] = isoformat(current_instant(args.now))
        _emit(result, paths, args, audit_path, now)
        return result

    if args.stage_only:
        result["status"] = STATUS_STAGED
        result["status_authority"] = "bridge.stage_only"
        result["detail"] = "card staged in tasks/pending/; no dispatch requested"
        result["agent_receipt_path"] = _relative(paths.agent_receipt(task_id), root)
        result["dispatcher_receipt_path"] = _relative(paths.dispatcher_receipt(task_id), root)
        result["dispatcher_log_path"] = _relative(paths.dispatcher_log(task_id), root)
        result["exit_code"] = EXIT_STAGED
        result["finished_at"] = isoformat(current_instant(args.now))
        _emit(result, paths, args, audit_path, now)
        return result

    outcome = dispatcher.dispatch_card(
        card_path,
        paths,
        hermes_bin=args.hermes_bin,
        timeout=timeout,
        workdir=workdir,
    )

    result["status"] = outcome.status
    result["status_authority"] = outcome.authority
    result["detail"] = outcome.detail
    result["card_json_status"] = outcome.card_json_status
    result["archive_path"] = _relative(outcome.archived_path, root)
    result["dispatcher_receipt_path"] = _relative(paths.dispatcher_receipt(task_id), root)
    result["dispatcher_log_path"] = _relative(paths.dispatcher_log(task_id), root)
    result["agent_receipt_path"] = _relative(paths.agent_receipt(task_id), root)
    result["exit_code"] = {
        dispatcher.STATUS_COMPLETED: EXIT_COMPLETED,
        dispatcher.STATUS_AWAITING_APPROVAL: EXIT_HELD,
    }.get(outcome.status, EXIT_FAILED)
    result["finished_at"] = isoformat(current_instant(args.now))

    append_audit(
        audit_path,
        {
            "at": isoformat(now),
            "task_id": task_id,
            "decision": gate.decision,
            "status": outcome.status,
            "status_authority": outcome.authority,
            "detail": outcome.detail,
            "archive_path": result["archive_path"],
            "bridge_version": BRIDGE_VERSION,
        },
    )
    _emit(result, paths, args, audit_path, now)
    return result


def _emit(result, paths, args, audit_path, now):
    if args.dry_run or args.no_bridge_receipt:
        # --dry-run means "write nothing", and that includes this receipt: pointing the bridge
        # at the live control plane to read the gate decision must leave the tree untouched.
        result["bridge_receipt_path"] = None
    else:
        receipt_path = paths.receipts / "{0}_bridge_receipt.json".format(result["task_id"])
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        result["bridge_receipt_path"] = _relative(receipt_path, paths.control_plane)
    result["audit_path"] = _relative(audit_path, paths.control_plane)
    if not args.quiet:
        sys.stderr.write(
            "[hermes-bridge] {0}: {1} (authority={2}, decision={3})\n".format(
                result["task_id"],
                result["status"],
                result["status_authority"],
                result["gate"]["decision"],
            )
        )
        sys.stderr.write("[hermes-bridge] detail: {0}\n".format(result["detail"]))
        if result.get("archive_path"):
            sys.stderr.write("[hermes-bridge] archive: {0}\n".format(result["archive_path"]))
    print(json.dumps(result, ensure_ascii=False, indent=2))


def build_parser():
    parser = argparse.ArgumentParser(
        description="Controller-authorized single-card handoff from the Polaris queue to task_dispatcher."
    )
    parser.add_argument("--inbox", help="structured request in control_plane/queue/inbox/")
    parser.add_argument("--control-plane-root", default=None)
    parser.add_argument("--hermes-bin", default=None, help="agent binary (tests use a fake agent)")
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--overwrite-reason", default=None)
    parser.add_argument("--stage-only", action="store_true", help="write the card but do not dispatch")
    parser.add_argument("--dry-run", action="store_true", help="run the gate only; write nothing")
    parser.add_argument("--now", default=None, help="ISO-8601 instant override (testing)")
    parser.add_argument("--no-bridge-receipt", action="store_true")
    parser.add_argument("--print-template", action="store_true", help="print a queue-item template and exit")
    parser.add_argument("--quiet", action="store_true")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.print_template:
        sys.stdout.write(REQUEST_TEMPLATE)
        return EXIT_COMPLETED
    if not args.inbox:
        parser.error("--inbox is required")
    if args.dry_run and args.stage_only:
        parser.error("--dry-run and --stage-only are mutually exclusive")
    if args.overwrite and not args.overwrite_reason:
        # Machine-readable refusal: a JSON receipt on stdout, no writes at all.
        print(
            json.dumps(
                {
                    "status": "usage_error",
                    "detail": "--overwrite requires --overwrite-reason (auditable replacement)",
                    "exit_code": EXIT_USAGE,
                }
            )
        )
        return EXIT_USAGE
    try:
        result = run(args)
    except BridgeError as exc:
        sys.stderr.write("[hermes-bridge] error: {0}\n".format(exc))
        print(json.dumps({"status": "usage_error", "detail": str(exc), "exit_code": EXIT_USAGE}))
        return EXIT_USAGE
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
