#!/usr/bin/env python3
"""Polaris <-> Hermes / Perplexity restricted-task bridge service (v1).

Implements the five bridged operations required by
``control_plane/contracts/polaris_executor_adapter_contract_v0.json`` --
``submit_task``, ``poll_status``, ``fetch_result``, ``cancel``,
``describe_capabilities`` -- as a thin, additive layer over
``control_plane/hermes_dispatcher_bridge.py``.

The dispatch gate is *reused*, never re-implemented: this module calls
``hermes_dispatcher_bridge.evaluate_gate()`` and reads its check list.  A policy
change therefore lands in exactly one place, and this layer can never be a
weaker second opinion than the gate it delegates to.

Authority model -- what this layer may never do
-----------------------------------------------
* The controller / user supplies ``authorization``; this module only *checks*
  it.  It never creates, edits, extends, re-issues or back-dates an
  authorization record, and it never approves a task.
* The approval ceiling stays class B (A/B accepted, C/D refused) and is
  enforced by the reused gate rather than by a second rule set here.
* An ``EXECUTION_AUTHORIZED`` request is confined to the Class-B repository
  envelope -- ``control_plane/``, ``tests/`` or ``docs/`` -- exactly as every
  other task mode is (queue dispatch policy §4; owner ruling G7, 2026-09-27: an
  execution mode that cannot reach ``tests/`` could never dispatch construction
  work inside the envelope at all).  The envelope predicate is *not* re-declared
  here: ``_mode_scope_violation()`` asks the bridge's own
  ``_scope_envelope_root()``, the function behind the gate's
  ``scope.inside_class_b_envelope`` check, so this layer cannot hold a second,
  divergent copy of the envelope.
* Nothing here deletes, moves, renames or rewrites a task card, receipt, log or
  authorization document -- including stale ``*.promoted`` shadow copies, which
  are reported and left in place.
* ``completed`` is never derived from a lane name or from the mere existence of
  a receipt.  It requires: one authoritative card in the completed lane whose
  own ``status`` agrees with that lane, a dispatcher receipt, an agent receipt,
  every declared artifact present on disk, and no contradicting evidence.
* A ``task_id`` whose card exists in more than one lane is reported as a
  governance conflict (``awaiting_approval``) with a copy-by-copy diagnostic.
  Such a task is never reported as completed.
* No network access, no business-domain (holdings / trading / scoring_math /
  production_scheduling / publish_policy) read or write, and no live agent
  invocation unless the caller passes an explicit agent binary.

Status vocabulary (state machine)
---------------------------------
``submitted``          passed format / scope / authorization prechecks; not yet
                       executing
``executing``          card claimed and running in the executing lane
``completed``          full evidence set present (see above)
``awaiting_approval``  recoverable governance conflict: needs approval, a
                       re-issued authorization, an unfinished dependency, or a
                       duplicate-lane resolution
``blocked``            boundary violation, protected domain, invalid card or an
                       unrecoverable conflict
``failed``             execution started and produced an error
``unavailable``        no card and no receipt evidence at all

Reason codes carried on every operation result are listed in
``control_plane/contracts/polaris_bridge_service_v0.json``.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SERVICE_VERSION = "1.0.0"
SERVICE_CONTRACT = "control_plane.bridge_service/1.0"
SERVICE_OPERATIONS = (
    "submit_task",
    "poll_status",
    "fetch_result",
    "cancel",
    "describe_capabilities",
)

# Module-level defaults, mirroring polaris_executor_adapters.py.  Callers may
# override with ``root=`` (the adapters pass their monkeypatchable constant).
ROOT = Path(__file__).resolve().parents[1]
RECEIPTS = ROOT / "receipts"
QUEUE = ROOT / "queue"

# Card lanes.  ``running`` is a **read-only legacy lane spelling**: it appears in
# the dispatcher's historical duplicate scan and in pre-canonicalization cards
# already on disk, so it must stay *readable*; it carries no writable meaning.
# A-1a (2026-09-27): the canonical active/writable state is ``executing``.  Both
# maps below resolve ``running`` towards ``executing``, never the reverse, and
# this module contains no write path into ``tasks/running/`` (see
# control_plane/reports/POLARIS_A1A_ACCEPTANCE_EVIDENCE_20260927.md).
# ``failed`` was missing from the previous adapter lane list, which made failed
# tasks invisible to poll_status/fetch_result.
CARD_LANES = (
    "pending",
    "executing",
    "awaiting_approval",
    "blocked",
    "failed",
    "completed",
    "running",
)
# A card file is ``<task_id>.json``; anything carrying a suffix after that is a
# shadow copy (``.promoted`` and friends).  Classification is by "any suffix",
# not by membership here: this tuple only names the spellings seen in the
# control plane so diagnostics can label them.
SHADOW_SUFFIXES = (".promoted", ".superseded", ".bak", ".orig", ".old")

LANE_STATUS = {
    "pending": "submitted",
    "executing": "executing",
    "running": "executing",
    "awaiting_approval": "awaiting_approval",
    "blocked": "blocked",
    "failed": "failed",
    "completed": "completed",
}
LANE_CARD_STATUS = {
    "pending": "pending",
    "executing": "executing",
    "running": "executing",
    "awaiting_approval": "awaiting_approval",
    "blocked": "blocked",
    "failed": "failed",
    "completed": "completed",
}
LANE_REASONS = {
    "pending": "task is pending in queue",
    "executing": "task card is executing",
    "running": "task card is executing",
    "awaiting_approval": "task card is awaiting approval",
    "blocked": "task card is blocked",
    "failed": "task card failed",
    "completed": "task card is completed",
}
# Card-field spellings seen in the control plane, normalised to lanes.
CARD_STATUS_ALIASES = {
    "PENDING": "pending",
    "SUBMITTED": "pending",
    "READY": "pending",
    "EXECUTING": "executing",
    "RUNNING": "executing",
    "IN_PROGRESS": "executing",
    "AWAITING_APPROVAL": "awaiting_approval",
    "BLOCKED": "blocked",
    "FAILED": "failed",
    "COMPLETED": "completed",
    "DONE": "completed",
}
TERMINAL_STATUSES = ("completed", "blocked", "failed", "awaiting_approval")

# Reason codes (contract: contracts/polaris_bridge_service_v0.json).
REASON_REQUEST_MISSING_REQUIRED_FIELDS = "request_missing_required_fields"
REASON_REQUEST_NOT_AN_OBJECT = "request_not_an_object"
REASON_AUTHORIZATION_MISSING = "authorization_missing"
REASON_AUTHORIZATION_FIELD_MISSING = "authorization_field_missing"
REASON_AUTHORIZATION_REF_NOT_FOUND = "authorization_ref_not_found"
REASON_AUTHORIZATION_REF_NOT_LINKED = "authorization_ref_does_not_mention_task"
REASON_AUTHORIZATION_EXPIRED = "authorization_expired"
REASON_APPROVAL_CLASS_ABOVE_CEILING = "approval_class_above_ceiling"
REASON_TASK_MODE_NOT_PERMITTED = "task_mode_not_permitted"
REASON_EXECUTION_AUTHORIZED_INCONSISTENT = "execution_authorized_inconsistent"
REASON_EXECUTION_AGENT_NOT_PERMITTED = "execution_agent_not_permitted"
REASON_PATH_OUTSIDE_SCOPE = "path_outside_scope"
REASON_MODE_SCOPE_VIOLATION = "mode_scope_violation"
REASON_PROTECTED_DOMAIN = "protected_domain"
REASON_TASK_ID_INVALID = "task_id_invalid"
REASON_NON_GOALS_MISSING = "non_goals_missing"
REASON_STOP_CONDITIONS_MISSING = "stop_conditions_missing"
REASON_ACCEPTANCE_MISSING = "acceptance_missing"
REASON_ROLLBACK_MISSING = "rollback_missing"
REASON_OBJECTIVE_MISSING = "objective_missing"
REASON_ALLOWED_PATHS_MISSING = "allowed_paths_missing"
REASON_STALE_AGENT_RECEIPT = "stale_agent_receipt"
REASON_DUPLICATE_TASK_ID = "duplicate_task_id"
REASON_LANE_CONFLICT = "lane_conflict"
REASON_NO_AUTHORITATIVE_COPY = "no_authoritative_copy"
REASON_INVALID_CARD = "invalid_task_card"
REASON_COMPLETION_EVIDENCE_INCOMPLETE = "completion_evidence_incomplete"
REASON_COMPLETION_EVIDENCE_CONTRADICTED = "completion_evidence_contradicted"
REASON_TASK_NOT_FOUND = "task_not_found"
REASON_NO_EXECUTION_CHANNEL = "no_bound_execution_channel"
REASON_DISPATCH_REQUIRES_AGENT_BINARY = "dispatch_requires_explicit_agent_binary"
REASON_DISPATCH_FAILED = "dispatch_failed"
REASON_GATE_REJECTED = "gate_rejected"
REASON_GATE_HELD = "gate_held"
REASON_BRIDGE_ARTIFACTS_MISSING = "bridge_artifacts_missing"
REASON_EXECUTOR_ESCALATION = "executor_escalation_required"
REASON_CANCELLATION_INTENT = "cancellation_intent_only"
REASON_CANCELLATION_NEEDS_APPROVAL = "cancellation_requires_approval"

# Gate check name -> reason code.  The gate owns the policy; this map only
# translates its verdict into a machine-readable code.
CHECK_REASON_CODES = {
    "task_id": REASON_TASK_ID_INVALID,
    "task_id_shape": REASON_TASK_ID_INVALID,
    "controller_authorization": REASON_AUTHORIZATION_MISSING,
    "authorization.controller_id": REASON_AUTHORIZATION_FIELD_MISSING,
    "authorization.authorized_by": REASON_AUTHORIZATION_FIELD_MISSING,
    "authorization.authorization_ref": REASON_AUTHORIZATION_FIELD_MISSING,
    "authorization.authorized_at": REASON_AUTHORIZATION_FIELD_MISSING,
    "approval_ceiling": REASON_APPROVAL_CLASS_ABOVE_CEILING,
    "task_mode": REASON_TASK_MODE_NOT_PERMITTED,
    "execution_authorized_consistent": REASON_EXECUTION_AUTHORIZED_INCONSISTENT,
    "execution_agent": REASON_EXECUTION_AGENT_NOT_PERMITTED,
    "objective": REASON_OBJECTIVE_MISSING,
    "allowed_paths_declared": REASON_ALLOWED_PATHS_MISSING,
    "scope.inside_class_b_envelope": REASON_PATH_OUTSIDE_SCOPE,
    "protected_domain": REASON_PROTECTED_DOMAIN,
    "non_goals": REASON_NON_GOALS_MISSING,
    "stop_conditions": REASON_STOP_CONDITIONS_MISSING,
    "acceptance": REASON_ACCEPTANCE_MISSING,
    "rollback": REASON_ROLLBACK_MISSING,
    "expires_at": REASON_AUTHORIZATION_EXPIRED,
    "authorization_ref.exists": REASON_AUTHORIZATION_REF_NOT_FOUND,
    "authorization_ref.mentions_task": REASON_AUTHORIZATION_REF_NOT_LINKED,
    "duplicate_task_id": REASON_DUPLICATE_TASK_ID,
    "stale_agent_receipt": REASON_STALE_AGENT_RECEIPT,
}

# Fields the caller must supply for a standards-conformant request (interface
# requirement 3).  Everything beyond shape presence is the gate's business.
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
# Fields hermes_dispatcher_bridge.read_request() must be able to recover from
# the rendered queue item.
BRIDGE_REQUIRED_FIELDS = (
    "task_id",
    "requested_by",
    "objective",
    "targets",
    "allowed_paths",
    "non_goals",
    "stop_conditions",
    "authorization",
)
EXECUTION_AUTHORIZED_MODE = "EXECUTION_AUTHORIZED"
# Execution mode has no scope root of its own: the Class-B repository envelope
# belongs to the bridge (``hermes_dispatcher_bridge.CLASS_B_SCOPE_ROOTS``) and this
# module deliberately keeps no copy of it -- see ``_mode_scope_violation()``.


class BridgeServiceError(Exception):
    """The request cannot be examined at all (usage-level failure)."""


# --------------------------------------------------------------------------- #
# bridge / dispatcher loading
# --------------------------------------------------------------------------- #
_BRIDGE_CACHE: dict[str, Any] = {}


def load_bridge(root: Path | None = None):
    """Load ``hermes_dispatcher_bridge.py`` by path (one source of gate truth)."""
    base = Path(root or ROOT)
    path = base / "hermes_dispatcher_bridge.py"
    if not path.is_file():
        # The gate implementation is code, not sandbox data: a caller may pass a
        # data root (tmp sandbox) that carries only tasks/ and receipts/.
        fallback = Path(__file__).resolve().parents[1] / "hermes_dispatcher_bridge.py"
        if path.resolve() != fallback.resolve() and fallback.is_file():
            path = fallback
        else:
            raise BridgeServiceError("hermes_dispatcher_bridge.py not found under {0}".format(base))
    key = str(path)
    spec = importlib.util.spec_from_file_location("hermes_dispatcher_bridge_for_service", path)
    if spec is None or spec.loader is None:
        raise BridgeServiceError("hermes_dispatcher_bridge.py is not importable: {0}".format(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    # Loading a control-plane module must not drop a __pycache__ next to it.
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    _BRIDGE_CACHE[key] = module
    return module


def _bridge_path(root: Path) -> Path:
    return Path(root) / "hermes_dispatcher_bridge.py"


def relative(path: Path | None, root: Path) -> str | None:
    if path is None:
        return None
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return str(path)


def _now(override: str | None = None) -> datetime:
    if override:
        parsed = _parse_instant(override)
        if parsed is None:
            raise BridgeServiceError("--now must be an ISO-8601 instant, got {0!r}".format(override))
        return parsed
    return datetime.now(timezone.utc).astimezone()


def _parse_instant(value: Any) -> datetime | None:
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


def _iso(moment: datetime) -> str:
    return moment.astimezone().isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _result(
    operation: str,
    *,
    ok: bool,
    status: str,
    details: dict[str, Any],
    reason: str,
    reason_code: str | None = None,
    authority: str = "bridge.service",
) -> dict[str, Any]:
    payload = {
        "service_version": SERVICE_VERSION,
        "service_contract": SERVICE_CONTRACT,
        "operation": operation,
        "ok": ok,
        "status": status,
        "status_authority": authority,
        "reason": reason,
        "reason_code": reason_code,
        "details": details,
    }
    return payload


# --------------------------------------------------------------------------- #
# card discovery: every lane, including shadows
# --------------------------------------------------------------------------- #
def _normalize_card_status(value: Any) -> str | None:
    if value is None:
        return None
    token = str(value).strip().upper()
    return CARD_STATUS_ALIASES.get(token)


def scan_task_cards(task_id: str, root: Path | None = None) -> dict[str, Any]:
    """Return every card-like file for ``task_id`` across all lanes.

    Detects the condition the previous adapter could not see: the same
    ``task_id`` present in more than one lane, and ``<task_id>.json.<suffix>``
    shadow copies left behind by promotions.
    """
    base = Path(root or ROOT)
    rows: list[dict[str, Any]] = []
    for lane in CARD_LANES:
        directory = base / "tasks" / lane
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if not path.is_file():
                continue
            suffix = ""
            if path.name == "{0}.json".format(task_id):
                suffix = ""
            elif path.name.startswith("{0}.json".format(task_id)):
                suffix = path.name[len("{0}.json".format(task_id)) :]
            else:
                continue
            row = {
                "lane": lane,
                "path": relative(path, base),
                "absolute_path": str(path),
                "shadow_suffix": suffix or None,
                "is_shadow": bool(suffix),
                "sha256": _sha256(path),
                "size": path.stat().st_size,
                "mtime": datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds"),
                "card_status": None,
                "card_task_id": None,
                "normalized_card_status": None,
                "parse_error": None,
            }
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:  # an unreadable card is evidence, not a crash
                row["parse_error"] = str(exc)
            else:
                if isinstance(data, dict):
                    row["card_status"] = data.get("status")
                    row["card_task_id"] = data.get("task_id")
                    row["normalized_card_status"] = _normalize_card_status(data.get("status"))
                else:
                    row["parse_error"] = "task card is not a JSON object"
            rows.append(row)

    primary = [row for row in rows if not row["is_shadow"]]
    self_consistent = [
        row
        for row in primary
        if row["normalized_card_status"] is not None
        and row["normalized_card_status"] == LANE_CARD_STATUS.get(row["lane"])
    ]
    lanes_occupied = sorted({row["lane"] for row in primary})
    authority = self_consistent[0] if len(self_consistent) == 1 else None
    return {
        "task_id": task_id,
        "copies": rows,
        "primary_copies": primary,
        "self_consistent_copies": self_consistent,
        "lanes_occupied": lanes_occupied,
        "shadow_copies": [row for row in rows if row["is_shadow"]],
        "authoritative": authority,
        "lane_conflict": len(lanes_occupied) > 1,
        "copy_conflict": len(rows) > 1,
        "ambiguous_authority": bool(primary) and len(self_consistent) != 1,
    }


def _conflict_diagnostic(scan: dict[str, Any]) -> dict[str, Any]:
    return {
        "reason_code": REASON_LANE_CONFLICT if scan["lane_conflict"] else REASON_NO_AUTHORITATIVE_COPY,
        "task_id": scan["task_id"],
        "lanes_occupied": scan["lanes_occupied"],
        "authoritative_copy": scan["authoritative"]["path"] if scan["authoritative"] else None,
        "copies": [
            {
                "lane": row["lane"],
                "path": row["path"],
                "card_status": row["card_status"],
                "shadow_suffix": row["shadow_suffix"],
                "sha256": row["sha256"],
                "mtime": row["mtime"],
                "parse_error": row["parse_error"],
                "self_consistent": row in scan["self_consistent_copies"],
            }
            for row in scan["copies"]
        ],
        "stale_shadow_copies": [row["path"] for row in scan["shadow_copies"]],
        "resolution": "human resolution required: one authoritative copy per task_id",
        "mutation_performed": False,
    }


# --------------------------------------------------------------------------- #
# receipts / completion evidence
# --------------------------------------------------------------------------- #
def _dispatcher_paths(root: Path):
    """Receipt paths, taken from the dispatcher when available."""
    bridge = load_bridge(root)
    try:
        dispatcher = bridge.load_dispatcher(root)
        return dispatcher.resolve_paths(control_plane=root)
    except Exception:
        return None


def receipt_paths(task_id: str, root: Path | None = None) -> dict[str, Path]:
    base = Path(root or ROOT)
    paths = _dispatcher_paths(base)
    agent: Path | None = None
    dispatcher: Path | None = None
    log: Path | None = None
    for name, attr in (("agent", "agent_receipt"), ("dispatcher", "dispatcher_receipt"), ("log", "dispatcher_log")):
        getter = getattr(paths, attr, None) if paths is not None else None
        if not callable(getter):
            continue
        try:
            value = getter(task_id)
        except Exception:
            value = None
        resolved = Path(str(value)) if value else None
        if name == "agent":
            agent = resolved
        elif name == "dispatcher":
            dispatcher = resolved
        else:
            log = resolved
    receipts = getattr(paths, "receipts", None) if paths is not None else None
    receipts_dir = Path(str(receipts)) if receipts else base / "receipts"
    return {
        "dispatcher": Path(dispatcher) if dispatcher else base / "receipts" / "{0}_dispatcher_receipt.md".format(task_id),
        "agent": Path(agent) if agent else base / "receipts" / "{0}_agent_receipt.md".format(task_id),
        "log": Path(log) if log else base / "receipts" / "{0}_dispatcher.log".format(task_id),
        "bridge": base / "receipts" / "{0}_bridge_receipt.json".format(task_id),
        "audit": base / "receipts" / "{0}_bridge_audit.jsonl".format(task_id),
        "receipts_dir": receipts_dir,
    }


def _declared_status(text: str) -> str | None:
    """Best-effort read of a declared completion status from a receipt body."""
    for line in text.splitlines():
        stripped = line.strip().lstrip("-*# ").strip()
        lowered = stripped.lower()
        if lowered.startswith(("status:", "**status:", "status =", "declared status:", "task status:")):
            token = stripped.split(":", 1)[-1] if ":" in stripped else stripped.split("=", 1)[-1]
            token = token.strip().strip("*` ").upper()
            if token in CARD_STATUS_ALIASES or token in {"COMPLETED", "FAILED", "BLOCKED", "AWAITING_APPROVAL"}:
                return token
    return None


def evaluate_completion(
    task_id: str, root: Path | None = None, *, require_archived_card: bool = True
) -> dict[str, Any]:
    """Decide whether the ``completed`` state may be reported for ``task_id``.

    Completion is evidence-gated: authoritative self-consistent card in the
    completed lane, dispatcher receipt, agent receipt, every declared artifact
    present on disk, and no contradicting evidence.  Anything short of that
    yields ``awaiting_approval`` (recoverable) or ``blocked`` (invalid card).

    ``require_archived_card=False`` is the pre-move variant: it grades every
    piece of evidence a caller can still supply (receipts, deliverables,
    contradictions, lane consistency) and drops only the two checks that
    describe a card already sitting in the completed lane.  Use it to judge a
    self-reported ``completed`` *before* the card is written to that lane; never
    use it to report the state of a card that is already archived.
    """
    base = Path(root or ROOT)
    scan = scan_task_cards(task_id, base)
    paths = receipt_paths(task_id, base)
    files = {
        "dispatcher_receipt": paths["dispatcher"],
        "agent_receipt": paths["agent"],
        "bridge_receipt": paths["bridge"],
        "dispatcher_log": paths["log"],
    }
    existing = {name: path for name, path in files.items() if path.is_file()}
    receipts_dir = paths["receipts_dir"]
    embedded = []
    if receipts_dir.is_dir():
        embedded = sorted(str(relative(p, base)) for p in receipts_dir.glob("*{0}*".format(task_id)))
    dispatcher_files: list[Path] = []
    agent_files: list[Path] = []
    if paths["dispatcher"].is_file():
        dispatcher_files.append(paths["dispatcher"])
    if paths["agent"].is_file():
        agent_files.append(paths["agent"])
    if receipts_dir.is_dir():
        for candidate in sorted(receipts_dir.glob("*{0}*".format(task_id))):
            if not candidate.is_file():
                continue
            name = candidate.name.lower()
            if "dispatcher_receipt" in name and candidate not in dispatcher_files:
                dispatcher_files.append(candidate)
            elif "agent_receipt" in name and candidate not in agent_files:
                agent_files.append(candidate)
    dispatcher_evidence = sorted({item for item in (relative(path, base) for path in dispatcher_files) if item})
    agent_evidence = sorted({item for item in (relative(path, base) for path in agent_files) if item})
    missing_evidence: list[str] = []
    notes: list[str] = []
    anomalies: list[dict[str, Any]] = []

    if scan["lane_conflict"] or scan["ambiguous_authority"]:
        anomalies.append(
            {
                "code": REASON_LANE_CONFLICT if scan["lane_conflict"] else REASON_NO_AUTHORITATIVE_COPY,
                "detail": "task card is not present in exactly one self-consistent lane",
                "diagnostic": _conflict_diagnostic(scan),
            }
        )
    if (
        not anomalies
        and scan["copy_conflict"]
        and scan["authoritative"] is not None
        and scan["authoritative"]["lane"] == "completed"
    ):
        # A completed card that shares its task_id with a shadow copy in another
        # lane is exactly the case that must not be read as completion.
        anomalies.append(
            {
                "code": REASON_LANE_CONFLICT,
                "detail": "a copy of this task card also exists in another lane; completion needs one unambiguous copy",
                "diagnostic": _conflict_diagnostic(scan),
            }
        )
    if any(row["parse_error"] for row in scan["copies"]):
        anomalies.append({"code": REASON_INVALID_CARD, "detail": "a card for this task_id is unreadable"})

    card: dict[str, Any] = {}
    card_row = scan["authoritative"]
    if card_row is None:
        missing_evidence.append("authoritative_task_card")
    else:
        try:
            card = json.loads(Path(card_row["absolute_path"]).read_text(encoding="utf-8"))
        except Exception as exc:
            anomalies.append({"code": REASON_INVALID_CARD, "detail": str(exc)})
            card = {}
        if require_archived_card:
            if card_row["lane"] != "completed":
                missing_evidence.append("card_in_completed_lane")
            if card_row["normalized_card_status"] != "completed":
                missing_evidence.append("card_status_completed")

    if not files["dispatcher_receipt"].is_file():
        missing_evidence.append("dispatcher_receipt")
    if not files["agent_receipt"].is_file():
        missing_evidence.append("agent_receipt")

    declared_artifacts = []
    candidates: list[str] = []
    closeout = card.get("closeout_receipt")
    if isinstance(closeout, str) and closeout.strip():
        candidates.append(closeout.strip())
    for entry in card.get("targets") or []:
        if isinstance(entry, dict):
            value = entry.get("path")
            if isinstance(value, str) and value.strip():
                candidates.append(value.strip())
        elif isinstance(entry, str) and entry.strip():
            candidates.append(entry.strip())
    for text in candidates:
        if "/" not in text or not text.startswith(("control_plane/", "tests/", "docs/")):
            continue
        target = base.parent / text
        exists = target.exists()
        declared_artifacts.append({"path": text, "exists": exists})
        if not exists:
            missing_evidence.append("declared_artifact_missing:{0}".format(text))
    recorded_deliverables = len(card.get("required_deliverables") or []) + len(card.get("deliverables") or [])
    if recorded_deliverables:
        notes.append("{0}_declared_deliverable_entries_recorded_on_card".format(recorded_deliverables))
    acceptance = card.get("acceptance") or []
    if not acceptance:
        notes.append("acceptance_not_declared_on_card")

    if files["bridge_receipt"].is_file():
        try:
            bridge_receipt = json.loads(files["bridge_receipt"].read_text(encoding="utf-8"))
        except Exception as exc:
            anomalies.append({"code": REASON_INVALID_CARD, "detail": "bridge receipt unreadable: {0}".format(exc)})
        else:
            exit_code = bridge_receipt.get("exit_code")
            bridge_status = str(bridge_receipt.get("status") or "")
            if exit_code not in (0, None) or bridge_status.startswith(("rejected", "failed", "dry_run")):
                anomalies.append(
                    {
                        "code": REASON_COMPLETION_EVIDENCE_CONTRADICTED,
                        "detail": "bridge receipt reports exit_code={0} status={1}".format(exit_code, bridge_status),
                        "path": relative(files["bridge_receipt"], base),
                    }
                )
    for name in ("agent_receipt", "dispatcher_receipt"):
        path = files[name]
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        declared = _declared_status(text)
        if declared is None:
            notes.append("{0}_declares_no_explicit_status".format(name))
        elif declared in {"FAILED", "BLOCKED", "AWAITING_APPROVAL"}:
            anomalies.append(
                {
                    "code": REASON_COMPLETION_EVIDENCE_CONTRADICTED,
                    "detail": "{0} declares status {1}".format(name, declared),
                    "path": relative(path, base),
                }
            )

    complete = not missing_evidence and not anomalies
    if complete:
        status = "completed"
        reason_code = None
        reason = "task card is completed"
    elif anomalies:
        status = "blocked" if any(a["code"] == REASON_INVALID_CARD for a in anomalies) else "awaiting_approval"
        reason_code = REASON_COMPLETION_EVIDENCE_CONTRADICTED
        reason = "completion evidence is contradicted; human review required"
    else:
        status = "awaiting_approval"
        reason_code = REASON_COMPLETION_EVIDENCE_INCOMPLETE
        reason = "completion evidence incomplete: {0}".format(", ".join(missing_evidence))
    return {
        "status": status,
        "reason": reason,
        "reason_code": reason_code,
        "complete": complete,
        "missing_evidence": missing_evidence,
        "anomalies": anomalies,
        "notes": notes,
        "dispatcher_receipts": [p for p in dispatcher_evidence if p],
        "agent_receipts": [p for p in agent_evidence if p],
        "existing_evidence": {name: relative(path, base) for name, path in existing.items()},
        "declared_artifacts": declared_artifacts,
        "acceptance": acceptance,
        "card_path": card_row["path"] if card_row else None,
        "card_lane": card_row["lane"] if card_row else None,
        "card_status": card_row["card_status"] if card_row else None,
        "scan": scan,
    }


def completion_gate(task_id: str, root: Path | None = None) -> dict[str, Any]:
    """Verdict on whether a card MAY be moved into the completed lane.

    This is :func:`evaluate_completion` minus the archived-card pair, so a
    runner can grade an executor's self-reported ``completed`` before writing
    the card into that lane.  ``complete`` is the only licence to archive;
    everything else must be handed back as ``awaiting_approval`` (or
    ``blocked``) rather than recorded as done.
    """
    verdict = evaluate_completion(task_id, root, require_archived_card=False)
    verdict["gate"] = "completion_evidence_pre_move"
    return verdict


def _task_has_evidence(task_id: str, root: Path) -> bool:
    scan = scan_task_cards(task_id, root)
    if scan["copies"]:
        return True
    paths = receipt_paths(task_id, root)
    return any(paths[key].is_file() for key in ("dispatcher", "agent", "bridge", "log"))


# --------------------------------------------------------------------------- #
# policy prechecks (shape only; policy itself is the gate's)
# --------------------------------------------------------------------------- #
def _missing_fields(payload: dict[str, Any], fields: tuple[str, ...] = REQUEST_REQUIRED_FIELDS) -> list[str]:
    missing = []
    for field in fields:
        value = payload.get(field)
        if value is None:
            missing.append(field)
        elif isinstance(value, (list, tuple, dict, str)) and not value:
            missing.append(field)
    return missing


REQUEST_FIELDS_EXCLUDING_AUTHORIZATION = tuple(
    field for field in REQUEST_REQUIRED_FIELDS if field != "authorization"
)


def _mode_scope_violation(authorization: dict[str, Any], declared: list[str], bridge) -> list[str]:
    """EXECUTION_AUTHORIZED stays inside the Class-B envelope (queue policy §4).

    The envelope is the bridge's, never a second copy of it: each declared path
    is tested with ``hermes_dispatcher_bridge._scope_envelope_root()``, the very
    predicate behind the gate's ``scope.inside_class_b_envelope`` check.  Paths
    are passed through untouched -- an earlier ``lstrip("./")`` normalisation here
    stripped the dots off ``../tests/x`` and accepted it, which the bridge's
    separator-anchored test refuses.
    """
    mode = str(authorization.get("task_mode") or "").strip().upper()
    if mode != EXECUTION_AUTHORIZED_MODE:
        return []
    envelope_root = getattr(bridge, "_scope_envelope_root")
    return [path for path in declared if envelope_root(path) is None]


def _envelope_roots(root: Path) -> list[str] | None:
    """The bridge's Class-B envelope, or ``None`` when the bridge is unloadable."""
    try:
        return list(load_bridge(root).CLASS_B_SCOPE_ROOTS)
    except BridgeServiceError:
        return None

def _first_failed_check(gate) -> Any:
    for check in gate.checks:
        if not check.ok:
            return check
    return None


def precheck(request: Any, *, root: Path | None = None, now: datetime | None = None) -> dict[str, Any]:
    """Shape check + the reused gate.  Pure: never writes, never mutates."""
    base = Path(root or ROOT)
    moment = now or _now()
    if not isinstance(request, dict):
        return {
            "ok": False,
            "status": "blocked",
            "reason_code": REASON_REQUEST_NOT_AN_OBJECT,
            "reason": "submit_task requires a structured request object",
            "missing_fields": [],
            "gate": None,
            "checks": [],
            "mode_scope_violations": [],
        }
    missing = _missing_fields(request, fields=REQUEST_FIELDS_EXCLUDING_AUTHORIZATION)
    if missing:
        return {
            "ok": False,
            "status": "blocked",
            "reason_code": REASON_REQUEST_MISSING_REQUIRED_FIELDS,
            "reason": "request is missing required field(s): {0}".format(", ".join(missing)),
            "missing_fields": missing,
            "gate": None,
            "checks": [],
            "mode_scope_violations": [],
        }
    authorization = request.get("authorization")
    if authorization is None or (isinstance(authorization, dict) and not authorization):
        return {
            "ok": False,
            "status": "blocked",
            "reason_code": REASON_AUTHORIZATION_MISSING,
            "reason": "no controller/orchestrator authorization record was supplied; the bridge never authorizes its own dispatch",
            "missing_fields": ["authorization"],
            "gate": None,
            "checks": [],
            "mode_scope_violations": [],
        }
    if not isinstance(authorization, dict):
        return {
            "ok": False,
            "status": "blocked",
            "reason_code": REASON_AUTHORIZATION_MISSING,
            "reason": "authorization must be a controller-supplied object",
            "missing_fields": ["authorization"],
            "gate": None,
            "checks": [],
            "mode_scope_violations": [],
        }
    declared = [str(p) for p in list(request.get("allowed_paths") or []) + list(request.get("targets") or [])]
    bridge = load_bridge(base)
    violations = _mode_scope_violation(
        authorization if isinstance(authorization, dict) else {}, declared, bridge
    )
    if violations:
        return {
            "ok": False,
            "status": "blocked",
            "reason_code": REASON_MODE_SCOPE_VIOLATION,
            "reason": "EXECUTION_AUTHORIZED requests are confined to the Class-B envelope ({0}): {1}".format(
                ", ".join(bridge.CLASS_B_SCOPE_ROOTS), ", ".join(violations)
            ),
            "missing_fields": [],
            "gate": None,
            "checks": [],
            "mode_scope_violations": violations,
        }
    gate_request = {key: request.get(key) for key in BRIDGE_REQUIRED_FIELDS}
    gate_request["expected_receipt_path"] = request.get("expected_receipt_path")
    gate_request["requested_at"] = request.get("requested_at")
    gate = bridge.evaluate_gate(gate_request, base, moment)
    failed = _first_failed_check(gate)
    checks = [check.as_dict() for check in gate.checks]
    if gate.decision == bridge.DECISION_DISPATCH:
        return {
            "ok": True,
            "status": "submitted",
            "reason_code": None,
            "reason": "request satisfies format, scope and controller-authorization prechecks",
            "missing_fields": [],
            "gate": gate.as_dict(),
            "checks": checks,
            "mode_scope_violations": [],
            "decision": gate.decision,
        }
    reason_code = CHECK_REASON_CODES.get(failed.name if failed else "", REASON_GATE_REJECTED)
    if gate.decision == bridge.DECISION_HOLD:
        return {
            "ok": False,
            "status": "awaiting_approval",
            "reason_code": reason_code,
            "reason": gate.detail,
            "missing_fields": [],
            "gate": gate.as_dict(),
            "checks": checks,
            "mode_scope_violations": [],
            "decision": gate.decision,
        }
    return {
        "ok": False,
        "status": "blocked",
        "reason_code": reason_code,
        "reason": gate.detail,
        "missing_fields": [],
        "gate": gate.as_dict(),
        "checks": checks,
        "mode_scope_violations": [],
        "decision": gate.decision,
    }


# --------------------------------------------------------------------------- #
# submit
# --------------------------------------------------------------------------- #
def render_inbox_request(request: dict[str, Any]) -> str:
    """Render the structured queue item the bridge parses.

    Shape parity with ``hermes_dispatcher_bridge.REQUEST_TEMPLATE`` is asserted
    by tests (round-trip through ``read_request``), so a queue item produced
    here is exactly what the gate consumes.
    """
    authorization = request.get("authorization") or {}
    lines = [
        "# Structured Task Request (INBOX)",
        "",
        "- Task ID: {0}".format(request.get("task_id")),
        "- Status: INBOX",
        "- Requested by: {0}".format(request.get("requested_by")),
        "- Requested at: {0}".format(request.get("requested_at") or _iso(_now())),
        "- Objective: {0}".format(request.get("objective")),
        "",
        # House queue items carry this as a section; the bridge parser reads the
        # bullet form (hermes_dispatcher_bridge.read_request), so both are written
        # and the machine-readable value survives the round trip.
        "- Expected receipt path: {0}".format(request.get("expected_receipt_path")),
        "",
        "## Declared target set",
        "",
    ]
    for target in request.get("targets") or []:
        lines.append("- {0}".format(target))
    lines += ["", "## Authorized write scope (allowed_paths)", ""]
    for path in request.get("allowed_paths") or []:
        lines.append("- {0}".format(path))
    lines += ["", "## Non-goals", ""]
    for item in request.get("non_goals") or []:
        lines.append("- {0}".format(item))
    lines += ["", "## Stop conditions", ""]
    for item in request.get("stop_conditions") or []:
        lines.append("- {0}".format(item))
    lines += [
        "",
        "## Expected receipt path",
        "",
        "- {0}".format(request.get("expected_receipt_path")),
        "",
        "## Controller authorization",
        "",
        "```json",
        json.dumps(authorization, ensure_ascii=False, indent=2, sort_keys=True),
        "```",
        "",
    ]
    return "\n".join(lines)


def _existing_queue_records(task_id: str, root: Path) -> list[str]:
    records = []
    for lane in ("inbox", "ready", "running", "blocked", "done"):
        directory = root / "queue" / lane
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if path.is_file() and task_id in path.name:
                records.append(relative(path, root))
    return records


def _precheck_refusal(request: Any, base: Path, moment: datetime, details: dict[str, Any]) -> dict[str, Any]:
    """Shape/policy refusal for a request that carries no usable task identity."""
    check = precheck(request, root=base, now=moment)
    details["precheck"] = {key: check[key] for key in ("reason_code", "missing_fields", "mode_scope_violations")}
    details["gate"] = check["gate"]
    details["gate_checks"] = check["checks"]
    return _result(
        "submit_task",
        ok=False,
        status=check["status"],
        reason=check["reason"],
        reason_code=check["reason_code"],
        details=details,
        authority="bridge.gate" if check["gate"] else "bridge.service.precheck",
    )


def submit_task(
    request: Any,
    *,
    root: Path | None = None,
    dispatch: bool = False,
    hermes_bin: str | None = None,
    stage_only: bool = False,
    timeout: int = 900,
    workdir: str | None = None,
    now: str | None = None,
    requested_at: str | None = None,
) -> dict[str, Any]:
    """Submit a restricted task request to the Hermes bridge.

    ``authorization`` must already exist in the caller's payload: this function
    only verifies it (on disk, through the gate).  With ``dispatch=False`` the
    call files the request into ``queue/inbox/`` and stops at ``submitted``.
    ``dispatch=True`` additionally runs the bridge CLI for that one queue item;
    it refuses to run without an explicit agent binary so that no live agent is
    ever invoked implicitly.

    Idempotent by construction: a ``task_id`` that already has a card (in any
    lane, including a shadow copy) or a queue record is reported as a duplicate
    and **nothing is written or overwritten**.
    """
    base = Path(root or ROOT)
    moment = _now(now)
    details: dict[str, Any] = {
        "task_id": request.get("task_id") if isinstance(request, dict) else None,
        "mode": "bridge_gate_submitted",
        "authorization_source": "caller_supplied_verified_on_disk",
        "network_used": False,
        "mutation_performed": False,
    }
    identity = request.get("task_id") if isinstance(request, dict) else None
    if not identity:
        # No identity to check for duplicates: the shape precheck owns the refusal.
        return _precheck_refusal(request, base, moment, details)

    task_id = str(identity)
    details["task_id"] = task_id
    scan = scan_task_cards(task_id, base)
    if scan["lane_conflict"] or scan["ambiguous_authority"]:
        details["conflict"] = _conflict_diagnostic(scan)
        return _result(
            "submit_task",
            ok=False,
            status="awaiting_approval",
            reason="task_id already exists in more than one lane; resolve the authoritative copy first",
            reason_code=REASON_LANE_CONFLICT,
            details=details,
            authority="bridge.service.duplicate_scan",
        )
    if scan["primary_copies"] or scan["shadow_copies"]:
        details["existing_copies"] = [
            {"lane": row["lane"], "path": row["path"], "shadow_suffix": row["shadow_suffix"]} for row in scan["copies"]
        ]
        return _result(
            "submit_task",
            ok=False,
            status="duplicate_submission",
            reason="task_id already has a task card; no new submission and no overwrite",
            reason_code=REASON_DUPLICATE_TASK_ID,
            details=details,
            authority="bridge.service.duplicate_scan",
        )
    queue_records = _existing_queue_records(task_id, base)
    if queue_records:
        details["existing_queue_records"] = queue_records
        return _result(
            "submit_task",
            ok=False,
            status="duplicate_submission",
            reason="task_id already has a queue record; no new submission and no overwrite",
            reason_code=REASON_DUPLICATE_TASK_ID,
            details=details,
            authority="bridge.service.duplicate_scan",
        )

    check = precheck(request, root=base, now=moment)
    details["precheck"] = {key: check[key] for key in ("reason_code", "missing_fields", "mode_scope_violations")}
    details["gate"] = check["gate"]
    details["gate_checks"] = check["checks"]
    if not check["ok"]:
        return _result(
            "submit_task",
            ok=False,
            status=check["status"],
            reason=check["reason"],
            reason_code=check["reason_code"],
            details=details,
            authority="bridge.gate",
        )

    if dispatch and not hermes_bin:
        return _result(
            "submit_task",
            ok=False,
            status="blocked",
            reason="dispatch requires an explicit agent binary; no live agent is invoked implicitly",
            reason_code=REASON_DISPATCH_REQUIRES_AGENT_BINARY,
            details=details,
        )

    payload = {key: request.get(key) for key in REQUEST_REQUIRED_FIELDS}
    payload["requested_at"] = request.get("requested_at") or requested_at or _iso(moment)
    inbox_dir = base / "queue" / "inbox"
    inbox_path = inbox_dir / "{0}__{1}__INBOX.md".format(moment.strftime("%Y%m%d-%H%M%S"), task_id)
    if not stage_only:
        inbox_dir.mkdir(parents=True, exist_ok=True)
        if inbox_path.exists():
            details["existing_queue_records"] = [relative(inbox_path, base)]
            return _result(
                "submit_task",
                ok=False,
                status="duplicate_submission",
                reason="queue item for this task_id already exists; refused to overwrite",
                reason_code=REASON_DUPLICATE_TASK_ID,
                details=details,
                authority="bridge.service.duplicate_scan",
            )
        inbox_path.write_text(render_inbox_request(payload), encoding="utf-8")
        details["queue_item"] = relative(inbox_path, base)
        details["queue_item_sha256"] = _sha256(inbox_path)
        details["mutation_performed"] = True

    if not dispatch:
        details["dispatched"] = False
        return _result(
            "submit_task",
            ok=True,
            status="submitted",
            reason="request filed in queue/inbox/; dispatch not requested",
            details=details,
            authority="bridge.service.submit",
        )

    cmd = [
        sys.executable,
        str(_bridge_path(base)),
        "--inbox",
        str(inbox_path),
        "--control-plane-root",
        str(base),
        "--hermes-bin",
        str(hermes_bin),
        "--timeout",
        str(int(timeout)),
        "--quiet",
    ]
    if workdir:
        cmd += ["--workdir", str(workdir)]
    if stage_only:
        cmd += ["--stage-only"]
    try:
        completed_process = subprocess.run(
            cmd, capture_output=True, text=True, timeout=int(timeout) + 60, cwd=str(Path(workdir) if workdir else Path.cwd())
        )
    except subprocess.TimeoutExpired:
        details["dispatched"] = True
        details["bridge_command"] = cmd[1:]
        return _result(
            "submit_task",
            ok=False,
            status="failed",
            reason="bridge dispatch timed out",
            reason_code=REASON_DISPATCH_FAILED,
            details=details,
            authority="bridge.service.dispatch",
        )
    bridge_result: dict[str, Any] = {}
    if completed_process.stdout.strip():
        try:
            bridge_result = json.loads(completed_process.stdout)
        except json.JSONDecodeError:
            bridge_result = {"stdout": completed_process.stdout[-4000:]}
    exit_code = completed_process.returncode
    details.update(
        {
            "dispatched": True,
            "bridge_exit_code": exit_code,
            "bridge_status": bridge_result.get("status"),
            "bridge_status_authority": bridge_result.get("status_authority"),
            "bridge_detail": bridge_result.get("detail"),
            "bridge_card_path": bridge_result.get("card_path"),
            "bridge_receipt_path": bridge_result.get("bridge_receipt_path"),
            "bridge_blocked_path": bridge_result.get("blocked_path"),
            "bridge_gate_decision": (bridge_result.get("gate") or {}).get("decision"),
        }
    )
    if exit_code == 0:
        evidence = evaluate_completion(task_id, base)
        details["completion_evidence"] = {
            "complete": evidence["complete"],
            "missing_evidence": evidence["missing_evidence"],
            "anomalies": evidence["anomalies"],
        }
        if evidence["complete"]:
            return _result(
                "submit_task",
                ok=True,
                status="completed",
                reason="dispatch completed with a full evidence set",
                details=details,
                authority="bridge.service.dispatch",
            )
        return _result(
            "submit_task",
            ok=False,
            status="awaiting_approval",
            reason="dispatch returned completed but the evidence set is incomplete",
            reason_code=REASON_COMPLETION_EVIDENCE_INCOMPLETE,
            details=details,
            authority="bridge.service.dispatch",
        )
    if exit_code == 3:
        return _result(
            "submit_task",
            ok=False,
            status="awaiting_approval",
            reason=str(bridge_result.get("detail") or "bridge held the request for approval"),
            reason_code=REASON_GATE_HELD,
            details=details,
            authority="bridge.gate",
        )
    if exit_code == 2:
        return _result(
            "submit_task",
            ok=False,
            status="blocked",
            reason=str(bridge_result.get("detail") or "bridge rejected the request"),
            reason_code=REASON_GATE_REJECTED,
            details=details,
            authority="bridge.gate",
        )
    return _result(
        "submit_task",
        ok=False,
        status="failed",
        reason="bridge dispatch failed (exit {0}): {1}".format(exit_code, bridge_result.get("detail") or completed_process.stderr[-400:]),
        reason_code=REASON_DISPATCH_FAILED,
        details=details,
        authority="bridge.service.dispatch",
    )


# --------------------------------------------------------------------------- #
# poll / fetch / cancel
# --------------------------------------------------------------------------- #
def poll_status(task_id: str, root: Path | None = None) -> dict[str, Any]:
    base = Path(root or ROOT)
    scan = scan_task_cards(task_id, base)
    details: dict[str, Any] = {
        "task_id": task_id,
        "task_found": bool(scan["copies"]),
        "task_lane": None,
        "task_path": None,
        "task_status": None,
        "mode": "status_read_only",
        "provenance": ["task_card", "dispatcher_receipt", "agent_receipt"],
        "lanes_occupied": scan["lanes_occupied"],
        "shadow_copies": [row["path"] for row in scan["shadow_copies"]],
        "conflict_detected": scan["copy_conflict"],
    }
    if scan["copy_conflict"]:
        details["conflict"] = _conflict_diagnostic(scan)
    if not scan["copies"] and not _task_has_evidence(task_id, base):
        details["reason"] = "task card and status evidence not found"
        return _result(
            "poll_status", ok=True, status="unavailable", reason=details["reason"], reason_code=REASON_TASK_NOT_FOUND, details=details
        )
    if scan["lane_conflict"] or scan["ambiguous_authority"]:
        details["conflict"] = _conflict_diagnostic(scan)
        row = scan["authoritative"] or (scan["primary_copies"][0] if scan["primary_copies"] else scan["copies"][0])
        evidence = evaluate_completion(task_id, base)
        details.update(
            {
                "task_lane": row["lane"],
                "task_path": row["path"],
                "task_status": row["card_status"],
                "dispatcher_receipts": evidence["dispatcher_receipts"],
                "agent_receipts": evidence["agent_receipts"],
                "missing_evidence": evidence["missing_evidence"],
                "anomalies": evidence["anomalies"],
            }
        )
        reason = "task card exists in more than one lane; authoritative copy requires human resolution"
        details["reason"] = reason
        return _result(
            "poll_status",
            ok=False,
            status="awaiting_approval",
            reason=reason,
            reason_code=REASON_LANE_CONFLICT if scan["lane_conflict"] else REASON_NO_AUTHORITATIVE_COPY,
            details=details,
            authority="bridge.service.lane_scan",
        )

    row = scan["authoritative"] or scan["primary_copies"][0]
    evidence = evaluate_completion(task_id, base)
    status = LANE_STATUS[row["lane"]]
    reason = LANE_REASONS[row["lane"]]
    reason_code = None
    authority = "bridge.service.lane_scan"
    if row["lane"] == "completed":
        status = evidence["status"]
        reason = evidence["reason"]
        reason_code = evidence["reason_code"]
        authority = "bridge.service.completion_evidence"
    elif row["normalized_card_status"] is None:
        status = "blocked"
        reason = "task card status is missing or unrecognised"
        reason_code = REASON_INVALID_CARD
        authority = "bridge.service.card_scan"
    details.update(
        {
            "task_lane": row["lane"],
            "task_path": row["path"],
            "task_status": row["card_status"],
            "card_sha256": row["sha256"],
            "dispatcher_receipts": [p for p in evidence["dispatcher_receipts"] if p],
            "agent_receipts": [p for p in evidence["agent_receipts"] if p],
            "missing_evidence": evidence["missing_evidence"],
            "anomalies": evidence["anomalies"],
            "reason": reason,
        }
    )
    return _result("poll_status", ok=True, status=status, reason=reason, reason_code=reason_code, details=details, authority=authority)


def fetch_result(task_id: str, root: Path | None = None) -> dict[str, Any]:
    base = Path(root or ROOT)
    scan = scan_task_cards(task_id, base)
    evidence = evaluate_completion(task_id, base) if scan["copies"] else None
    details: dict[str, Any] = {
        "task_id": task_id,
        "task_found": bool(scan["copies"]),
        "task_lane": None,
        "task_path": None,
        "task_status": None,
        "mode": "receipt_first_read_only",
        "provenance": ["task_card", "dispatcher_receipt", "agent_receipt"],
        "dispatcher_receipts": [p for p in (evidence or {}).get("dispatcher_receipts", []) if p],
        "agent_receipts": [p for p in (evidence or {}).get("agent_receipts", []) if p],
        "result_available": False,
        "lanes_occupied": scan["lanes_occupied"],
        "shadow_copies": [row["path"] for row in scan["shadow_copies"]],
        "conflict_detected": scan["copy_conflict"],
    }
    if not scan["copies"] and not _task_has_evidence(task_id, base):
        details["reason"] = "task card and structured receipts not found"
        return _result(
            "fetch_result", ok=True, status="unavailable", reason=details["reason"], reason_code=REASON_TASK_NOT_FOUND, details=details
        )
    if not scan["copies"]:
        details["reason"] = "receipt evidence exists without a task card"
        return _result(
            "fetch_result",
            ok=True,
            status="stale_or_ambiguous",
            reason=details["reason"],
            reason_code=REASON_NO_AUTHORITATIVE_COPY,
            details=details,
        )
    if scan["lane_conflict"] or scan["ambiguous_authority"]:
        details["conflict"] = _conflict_diagnostic(scan)
        row = scan["authoritative"] or scan["primary_copies"][0]
        details.update({"task_lane": row["lane"], "task_path": row["path"], "task_status": row["card_status"]})
        reason = "task card exists in more than one lane; no result may be reported until the authoritative copy is resolved"
        details["reason"] = reason
        return _result(
            "fetch_result",
            ok=False,
            status="awaiting_approval",
            reason=reason,
            reason_code=REASON_LANE_CONFLICT if scan["lane_conflict"] else REASON_NO_AUTHORITATIVE_COPY,
            details=details,
            authority="bridge.service.lane_scan",
        )

    row = scan["authoritative"] or scan["primary_copies"][0]
    details.update({"task_lane": row["lane"], "task_path": row["path"], "task_status": row["card_status"]})
    if evidence is not None:
        details.update(
            {
                "missing_evidence": evidence["missing_evidence"],
                "anomalies": evidence["anomalies"],
                "notes": evidence["notes"],
                "declared_artifacts": evidence["declared_artifacts"],
                "acceptance": evidence["acceptance"],
                "existing_evidence": evidence["existing_evidence"],
                "card_sha256": row["sha256"],
            }
        )
    if evidence is not None and evidence["complete"]:
        details["result_available"] = True
        details["reason"] = "complete evidence set: card, dispatcher receipt, agent receipt, declared artifacts"
        return _result(
            "fetch_result",
            ok=True,
            status="completed",
            reason=details["reason"],
            details=details,
            authority="bridge.service.completion_evidence",
        )
    if not details["dispatcher_receipts"] and not details["agent_receipts"]:
        # The card is the only evidence present: report its lane.  The completed
        # lane never yields "completed" here -- that needs receipts plus verified
        # deliverables, so an unproven completed card degrades to awaiting_approval.
        if row["normalized_card_status"] is None:
            details["reason"] = "task card status is missing or unrecognised"
            return _result(
                "fetch_result",
                ok=False,
                status="blocked",
                reason=details["reason"],
                reason_code=REASON_INVALID_CARD,
                details=details,
                authority="bridge.service.card_scan",
            )
        lane_status = LANE_STATUS[row["lane"]]
        if lane_status == "completed":
            details["reason"] = "card sits in the completed lane but no receipt evidence is present; no result may be reported"
            return _result(
                "fetch_result",
                ok=False,
                status="awaiting_approval",
                reason=details["reason"],
                reason_code=REASON_COMPLETION_EVIDENCE_INCOMPLETE,
                details=details,
                authority="bridge.service.completion_evidence",
            )
        details["reason"] = "task card located; no result artifacts exist yet"
        return _result(
            "fetch_result",
            ok=True,
            status=lane_status,
            reason=details["reason"],
            reason_code=None,
            details=details,
            authority="bridge.service.lane_scan",
        )
    status = "awaiting_approval"
    reason_code = REASON_COMPLETION_EVIDENCE_INCOMPLETE
    if evidence is not None and evidence["anomalies"]:
        reason_code = REASON_COMPLETION_EVIDENCE_CONTRADICTED
    reason = "receipts exist but the completed state is not proven: {0}".format(
        ", ".join((evidence or {}).get("missing_evidence") or ["evidence not decisive"])
    )
    details["reason"] = reason
    return _result(
        "fetch_result",
        ok=False,
        status=status,
        reason=reason,
        reason_code=reason_code,
        details=details,
        authority="bridge.service.completion_evidence",
    )


def cancel(task_id: str, root: Path | None = None) -> dict[str, Any]:
    """Record a cancellation *intent* only.

    There is no job registry, status endpoint or cancel path in the control
    plane, so a live stop is never claimed.  The intent is fail-closed:
    ``unavailable`` or ``awaiting_approval``, never a claimed cancellation.
    """
    base = Path(root or ROOT)
    scan = scan_task_cards(task_id, base)
    details: dict[str, Any] = {
        "task_id": task_id,
        "task_found": bool(scan["copies"]),
        "task_lane": scan["authoritative"]["lane"] if scan["authoritative"] else None,
        "task_path": scan["authoritative"]["path"] if scan["authoritative"] else None,
        "task_status": scan["authoritative"]["card_status"] if scan["authoritative"] else None,
        "mode": "cancellation_intent_only",
        "intent_recorded": True,
        "approval_required": False,
        "hermes_cancellation_proven": False,
        "provenance": ["task_card"],
        "lanes_occupied": scan["lanes_occupied"],
        "shadow_copies": [row["path"] for row in scan["shadow_copies"]],
        "conflict_detected": scan["copy_conflict"],
    }
    if scan["lane_conflict"] or scan["ambiguous_authority"]:
        details["conflict"] = _conflict_diagnostic(scan)
        details["approval_required"] = True
        reason = "cancellation intent requires human resolution of a multi-lane task-card conflict"
        details["reason"] = reason
        return _result(
            "cancel",
            ok=True,
            status="awaiting_approval",
            reason=reason,
            reason_code=REASON_CANCELLATION_NEEDS_APPROVAL,
            details=details,
            authority="bridge.service.lane_scan",
        )
    row = scan["authoritative"] or (scan["primary_copies"][0] if scan["primary_copies"] else None)
    lane = row["lane"] if row else None
    card_status = row["card_status"] if row else None
    paths = receipt_paths(task_id, base)
    has_receipts = any(paths[key].is_file() for key in ("dispatcher", "agent", "bridge"))
    normalized_lane = (card_status or lane or "").strip().lower().replace(" ", "_")
    if lane == "awaiting_approval" or normalized_lane == "awaiting_approval":
        details["approval_required"] = True
        reason = "cancellation intent requires explicit approval for awaiting_approval tasks"
        details["reason"] = reason
        return _result(
            "cancel",
            ok=True,
            status="awaiting_approval",
            reason=reason,
            reason_code=REASON_CANCELLATION_NEEDS_APPROVAL,
            details=details,
        )
    # Lane membership is read-only.  ``running`` is the legacy spelling of an
    # active card (canonical ``executing``); accepting it here decides only how a
    # cancellation *intent* is answered -- it never authorizes writing that lane.
    if lane in {"pending", "executing", "running", "failed"}:
        reason = "control-plane cancellation intent recorded; live Hermes cancellation channel not proven"
        details["reason"] = reason
        return _result(
            "cancel", ok=True, status="unavailable", reason=reason, reason_code=REASON_CANCELLATION_INTENT, details=details
        )
    if lane == "completed":
        reason = "task already completed; no live Hermes cancellation channel available"
        details["reason"] = reason
        return _result(
            "cancel", ok=True, status="unavailable", reason=reason, reason_code=REASON_CANCELLATION_INTENT, details=details
        )
    if lane == "blocked":
        reason = "task already blocked; no live Hermes cancellation channel available"
        details["reason"] = reason
        return _result(
            "cancel", ok=True, status="unavailable", reason=reason, reason_code=REASON_CANCELLATION_INTENT, details=details
        )
    if has_receipts:
        reason = "receipt evidence exists but no live Hermes cancellation channel is proven"
        details["reason"] = reason
        return _result(
            "cancel", ok=True, status="unavailable", reason=reason, reason_code=REASON_CANCELLATION_INTENT, details=details
        )
    reason = "task not found; no live Hermes cancellation channel available"
    details["reason"] = reason
    return _result("cancel", ok=True, status="unavailable", reason=reason, reason_code=REASON_CANCELLATION_INTENT, details=details)


# --------------------------------------------------------------------------- #
# capabilities
# --------------------------------------------------------------------------- #
def describe_capabilities(root: Path | None = None) -> dict[str, Any]:
    base = Path(root or ROOT)
    bridge_present = _bridge_path(base).is_file()
    inbox_present = (base / "queue" / "inbox").is_dir()
    ready_present = (base / "queue" / "ready").is_dir()
    receipt_schema = (base / "contracts" / "hermes_bridge_receipt.schema.json").is_file()
    task_schema = (base / "contracts" / "hermes_bridge_task.schema.json").is_file()
    service_contract = (base / "contracts" / "polaris_bridge_service_v0.json").is_file()
    return {
        "adapter": "hermes",
        "service_version": SERVICE_VERSION,
        "service_contract": SERVICE_CONTRACT,
        "bounded": True,
        "operations": list(SERVICE_OPERATIONS),
        "statuses": ["submitted", "executing", "completed", "awaiting_approval", "blocked", "failed", "unavailable", "duplicate_submission"],
        "reason_codes": sorted(set(CHECK_REASON_CODES.values())),
        "lane_status_map": dict(LANE_STATUS),
        "gates": {
            "approval_ceiling": "B",
            "approval_classes": ["A", "B"],
            "task_modes": ["READ_ONLY", "PROPOSAL_ONLY", "EXECUTION_AUTHORIZED"],
            # read from the bridge so the capability surface cannot drift from the gate
            # it describes: this used to be a control_plane/-only string that
            # contradicted the class_b_envelope entry right below it
            "execution_authorized_scope": _envelope_roots(base),
            "class_b_envelope": ["control_plane/", "tests/", "docs/"],
            "authorization_authority": "controller_supplied_verified_on_disk",
            "duplicate_protection": True,
            "lane_conflict_detection": True,
            "completion_requires_evidence": True,
        },
        "dispatch_mode": "synchronous_single_card_via_bridge_cli",
        "dispatch_requires_explicit_agent_binary": True,
        "network_used": False,
        "bridge_present": bridge_present,
        "queue_inbox_present": inbox_present,
        "queue_ready_present": ready_present,
        "receipt_schema_present": receipt_schema,
        "task_schema_present": task_schema,
        "service_contract_present": service_contract,
        "connectivity_ready": all([bridge_present, inbox_present, ready_present, receipt_schema, task_schema]),
        "notes": "Bounded bridge service: the dispatch gate in hermes_dispatcher_bridge.py is reused verbatim; no task may be approved, escalated or widened here, and no business-domain artifact is read or written.",
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Polaris <-> Hermes restricted-task bridge service.")
    parser.add_argument("--op", choices=("submit", "poll", "fetch", "cancel", "caps"), required=True)
    parser.add_argument("--request", help="path to a JSON structured request (submit)")
    parser.add_argument("--task-id", help="task_id (poll/fetch/cancel)")
    parser.add_argument("--control-plane-root", default=None, help="control_plane directory (default: this module's parent)")
    parser.add_argument("--dispatch", action="store_true", help="run the bridge for the filed queue item")
    parser.add_argument("--stage-only", action="store_true", help="render the queue item without writing it")
    parser.add_argument("--hermes-bin", default=None, help="agent binary passed to the bridge (required for --dispatch)")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--now", default=None, help="ISO-8601 instant override (testing)")
    return parser


def _exit_code_for(result: dict[str, Any]) -> int:
    status = result.get("status")
    if status in ("completed", "submitted", "duplicate_submission", "unavailable", "missing"):
        return 0
    if status == "blocked":
        return 2
    if status == "awaiting_approval":
        return 3
    if status == "failed":
        return 4
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = Path(args.control_plane_root).expanduser().resolve() if args.control_plane_root else ROOT
    try:
        if args.op == "submit":
            if not args.request:
                parser.error("--request is required for --op submit")
            request = json.loads(Path(args.request).read_text(encoding="utf-8"))
            result = submit_task(
                request,
                root=root,
                dispatch=args.dispatch,
                hermes_bin=args.hermes_bin,
                stage_only=args.stage_only,
                timeout=args.timeout,
                workdir=args.workdir,
                now=args.now,
            )
        elif args.op == "poll":
            if not args.task_id:
                parser.error("--task-id is required for --op poll")
            result = poll_status(args.task_id, root)
        elif args.op == "fetch":
            if not args.task_id:
                parser.error("--task-id is required for --op fetch")
            result = fetch_result(args.task_id, root)
        elif args.op == "cancel":
            if not args.task_id:
                parser.error("--task-id is required for --op cancel")
            result = cancel(args.task_id, root)
        else:
            result = describe_capabilities(root)
    except BridgeServiceError as exc:
        print(json.dumps({"status": "usage_error", "detail": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return _exit_code_for(result)


if __name__ == "__main__":
    raise SystemExit(main())
