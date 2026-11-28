#!/usr/bin/env python3
"""Control-plane dispatcher: the agent receipt's explicit status is a
first-class input of the state machine.

Rules implemented here
----------------------
1. The explicit ``status`` of the agent receipt is parsed; together with the
   mechanical facts of the run it decides the archive directory.
2. ``tasks/completed/`` is reachable *only* when the agent receipt declares
   ``status: completed`` and the agent process exited 0. There is exactly one
   code path that can archive ``completed`` and it is authority-guarded.
3. ``awaiting_approval`` and ``failed`` receipts archive to the matching
   directories (``tasks/awaiting_approval/``, ``tasks/failed/``).
4. Unknown, missing or self-contradictory receipt status is never archived as
   completed; such cards stop at the Kaka approval gate (fail safe, never
   fail open).
5. Every card archived here gets its task-card JSON ``status`` synchronised
   with the archive directory in the same operation, with an audit trail.
6. Only ``tasks/pending/`` is scanned. Cards already sitting in ``running/``,
   ``completed/``, ``failed/`` or ``awaiting_approval/`` are never re-read,
   re-archived or rewritten: historical migration stays a separate, explicitly
   authorised operation.
7. The legacy ``running`` claim is gated by a policy file
   (``policies/polaris_dispatch_lane_policy_v0.json``) and is fail-closed. The
   lane is written only when that policy explicitly permits it *and* records who
   authorised it. A missing, unreadable, unparsable or non-permitting policy
   blocks the lane, and a blocked lane writes nothing at all: the card is left
   exactly where it was found. The live dispatcher path expresses work in
   ``executing``; ``running`` is a legacy expression, kept here as a
   compatibility path until the owner converts this writer into an explicitly
   controlled compatibility adapter.

Test/dry-run overrides (never set in production): ``CONTROL_PLANE_ROOT``
(default ``<repo>/control_plane``), ``CONTROL_PLANE_WORKDIR`` (default the repo
root), ``HERMES_BIN`` (default ``~/.local/bin/hermes``).
"""
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]

ALLOWED_MODES = {"READ_ONLY", "PROPOSAL_ONLY", "EXECUTION_AUTHORIZED"}
PROTECTED_DOMAINS = {
    "holdings",
    "trading",
    "scoring_math",
    "production_scheduling",
    "publish_policy",
}

# --- the five control-plane states ------------------------------------------
STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_AWAITING_APPROVAL = "awaiting_approval"
STATUS_FAILED = "failed"

CANONICAL_STATUSES = (
    STATUS_PENDING,
    STATUS_RUNNING,
    STATUS_COMPLETED,
    STATUS_AWAITING_APPROVAL,
    STATUS_FAILED,
)

# Statuses the dispatcher may archive a card with, and the directory each maps
# to. "completed" is deliberately absent from any other route: see archive_card.
ARCHIVE_DIRECTORIES = {
    STATUS_COMPLETED: "completed",
    STATUS_AWAITING_APPROVAL: "awaiting_approval",
    STATUS_FAILED: "failed",
}

# Who authored the status value written into the task card.
AUTHORITY_AGENT_RECEIPT = "agent_receipt.status"
AUTHORITY_DISPATCH = "dispatcher.dispatch"
AUTHORITY_VALIDATION = "dispatcher.validation"
AUTHORITY_MECHANICS = "dispatcher.mechanics"
AUTHORITY_RUNNING_LANE_GATE = "dispatcher.running_lane_gate"

# --- the legacy ``running`` lane gate (A-1c) ----------------------------------
# Authority for a control-plane lane lives in a policy file, never in a caller
# argument, and the gate is fail-closed: anything other than an explicit
# ``permitted`` entry carrying its own authorization record blocks the lane.
LANE_POLICY_FILENAME = "polaris_dispatch_lane_policy_v0.json"
LANE_POLICY_DIRECTORY = "policies"
LANE_DECISION_PERMITTED = "permitted"
LANE_DECISION_BLOCKED = "blocked"
LANE_POLICY_ID_ABSENT = "absent"
LANE_POLICY_ID_UNPARSABLE = "unparsable"
LANE_AUTHORIZATION_FIELDS = ("authorized_by", "authorized_at")

# The outcome label of a lane-refused dispatch. Deliberately *not* added to
# CANONICAL_STATUSES: it is what the dispatcher reports, not a state a card may
# be written with.
OUTCOME_BLOCKED = "blocked"

# Outcomes of parsing the agent receipt's explicit status.
RECEIPT_DECLARED = "declared"
RECEIPT_MISSING = "missing"
RECEIPT_UNKNOWN = "unknown"
RECEIPT_CONFLICT = "conflict"
RECEIPT_NOT_READ = "not_read"

DEFAULT_TIMEOUT_SECONDS = 900


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True)
class ControlPlanePaths:
    """Every control-plane location, resolved once per run."""

    control_plane: Path

    @property
    def tasks(self):
        return self.control_plane / "tasks"

    @property
    def pending(self):
        return self.tasks / "pending"

    @property
    def running(self):
        return self.tasks / "running"

    @property
    def completed(self):
        return self.tasks / "completed"

    @property
    def awaiting_approval(self):
        return self.tasks / "awaiting_approval"

    @property
    def failed(self):
        return self.tasks / "failed"

    @property
    def receipts(self):
        return self.control_plane / "receipts"

    def ensure(self):
        for folder in (
            self.pending,
            self.running,
            self.completed,
            self.awaiting_approval,
            self.failed,
            self.receipts,
        ):
            folder.mkdir(parents=True, exist_ok=True)
        return self

    def directory_for(self, status):
        name = ARCHIVE_DIRECTORIES.get(status)
        if name is None:
            raise ValueError(
                "status {0!r} has no archive directory; archiving is limited to {1}".format(
                    status, sorted(ARCHIVE_DIRECTORIES)
                )
            )
        return self.tasks / name

    def agent_receipt(self, task_id):
        return self.receipts / "{0}_agent_receipt.md".format(task_id)

    def dispatcher_receipt(self, task_id):
        return self.receipts / "{0}_dispatcher_receipt.md".format(task_id)

    def dispatcher_log(self, task_id):
        return self.receipts / "{0}_dispatcher.log".format(task_id)


def resolve_paths(control_plane=None, env=None):
    """Resolve the control-plane root (``CONTROL_PLANE_ROOT`` overrides it)."""
    if control_plane is not None:
        return ControlPlanePaths(Path(control_plane).expanduser())
    env = os.environ if env is None else env
    raw = env.get("CONTROL_PLANE_ROOT")
    base = Path(raw).expanduser() if raw else DEFAULT_REPO_ROOT / "control_plane"
    return ControlPlanePaths(base)


def resolve_workdir(workdir=None, env=None):
    if workdir is not None:
        return Path(workdir).expanduser()
    env = os.environ if env is None else env
    raw = env.get("CONTROL_PLANE_WORKDIR")
    return Path(raw).expanduser() if raw else DEFAULT_REPO_ROOT


def resolve_hermes_bin(hermes_bin=None, env=None):
    if hermes_bin is not None:
        return str(hermes_bin)
    env = os.environ if env is None else env
    raw = env.get("HERMES_BIN")
    if raw:
        return raw
    return str(Path.home() / ".local" / "bin" / "hermes")


# --- agent-receipt status parsing --------------------------------------------

@dataclass
class ReceiptStatus:
    """The explicit status declared by an agent receipt.

    ``state`` is one of ``declared`` / ``missing`` / ``unknown`` / ``conflict``;
    only ``declared`` carries a canonical ``status``.
    """

    state: str
    status: Optional[str] = None
    detail: str = ""
    declarations: List[tuple] = field(default_factory=list)

    @property
    def declared(self):
        return self.state == RECEIPT_DECLARED and self.status in CANONICAL_STATUSES


_FENCE_LINE_RE = re.compile(r"^\s*(?:```|~~~)")
_BLOCKQUOTE_RE = re.compile(r"^>\s*")
_LIST_MARKER_RE = re.compile(r"^(?:[-*+]\s+|\d+[.)]\s+)")
_MARKDOWN_TRIM = "*_`\"'[]() \t"
_STATUS_KEY_RE = re.compile(
    r"^(?P<key>[*_`\x22'\[]*status[*_`\x22'\]]*)\s*(?::|：|=)\s*(?P<value>.*)$",
    re.IGNORECASE,
)


def _strip_markdown(text):
    return text.strip().strip(_MARKDOWN_TRIM)


def _strip_line_prefix(line):
    text = line.strip()
    while True:
        previous = text
        text = _BLOCKQUOTE_RE.sub("", text)
        text = _LIST_MARKER_RE.sub("", text)
        text = text.strip()
        if text == previous:
            return text


def _canonical_mentions(value):
    """Every canonical status literally mentioned in ``value``."""
    mentions = []
    for status in CANONICAL_STATUSES:
        pattern = r"(?<![a-z0-9_])" + status + r"(?![a-z0-9_])"
        if re.search(pattern, value, re.IGNORECASE):
            mentions.append(status)
    return mentions


def _inline_status_declaration(line):
    """Raw value of a ``status: <value>`` line, else ``None``.

    The key must be literally ``status`` (after markdown decoration is
    stripped), so ``status_reason:`` or ``card status:`` never count.
    """
    text = _strip_line_prefix(line)
    if not text:
        return None
    match = _STATUS_KEY_RE.match(text)
    if match is None:
        return None
    if _strip_markdown(match.group("key")).lower() != "status":
        return None
    return match.group("value")


def _table_status_declaration(line):
    """Raw value of a ``| status | <value> |`` markdown row, else ``None``."""
    text = _strip_line_prefix(line)
    if not text.startswith("|"):
        return None
    cells = [cell.strip() for cell in text.strip("|").split("|")]
    if len(cells) < 2:
        return None
    if _strip_markdown(cells[0]).lower() != "status":
        return None
    return cells[1]


def parse_receipt_status(text):
    """Parse the explicit status declared by an agent receipt.

    Only lines whose key is literally ``status`` count as declarations, fenced
    code blocks are ignored (they habitually quote task cards and templates),
    and a declaration is accepted only when it mentions exactly one canonical
    status. An absent, unrecognised or self-contradictory status therefore
    never yields ``declared`` and can never be archived as completed.
    """
    declarations = []
    in_fence = False
    for lineno, line in enumerate(text.splitlines(), start=1):
        if _FENCE_LINE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        value = _inline_status_declaration(line)
        if value is None:
            value = _table_status_declaration(line)
        if value is None:
            continue
        cleaned = _strip_markdown(value)
        declarations.append((lineno, cleaned, _canonical_mentions(cleaned)))

    def render(items):
        return "; ".join(
            "line {0} -> {1!r}".format(lineno, value) for lineno, value, _ in items
        )

    if not declarations:
        return ReceiptStatus(
            RECEIPT_MISSING, None, "agent receipt declares no explicit status"
        )

    resolved = sorted({mentions[0] for _, _, mentions in declarations if len(mentions) == 1})
    anomalies = [item for item in declarations if len(item[2]) != 1]

    if anomalies or len(resolved) > 1:
        state = RECEIPT_CONFLICT if resolved else RECEIPT_UNKNOWN
        label = "conflicting" if state == RECEIPT_CONFLICT else "unrecognised"
        return ReceiptStatus(
            state,
            None,
            "{0} status declarations: {1}".format(label, render(declarations)),
            declarations,
        )

    status = resolved[0]
    return ReceiptStatus(
        RECEIPT_DECLARED,
        status,
        "agent receipt declares status: {0}".format(status),
        declarations,
    )


def read_receipt_status(receipt_path):
    """Parse the status of an agent receipt file (unreadable file -> unknown)."""
    try:
        text = Path(receipt_path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return ReceiptStatus(RECEIPT_UNKNOWN, None, "agent receipt unreadable: {0}".format(exc))
    return parse_receipt_status(text)


# --- archive decision --------------------------------------------------------

def decide_archive_status(
    returncode=None,
    receipt_exists=False,
    receipt_status=None,
    timed_out=False,
    dispatch_error=None,
    timeout=DEFAULT_TIMEOUT_SECONDS,
):
    """Map (mechanical facts + agent-receipt status) to an archive decision.

    Returns ``(status, authority, reason, receipt_state)``. ``completed`` is
    returned only when the agent receipt declares it *and* the agent exited 0.
    """
    if dispatch_error is not None:
        return (
            STATUS_FAILED,
            AUTHORITY_MECHANICS,
            "Dispatch exception: {0}".format(dispatch_error),
            RECEIPT_NOT_READ,
        )
    if timed_out:
        return (
            STATUS_FAILED,
            AUTHORITY_MECHANICS,
            "Agent timed out after {0} seconds.".format(timeout),
            RECEIPT_NOT_READ,
        )
    if not receipt_exists:
        return (
            STATUS_FAILED,
            AUTHORITY_MECHANICS,
            "Agent exited with code {0} and wrote no agent receipt; a missing "
            "receipt is a mechanical failure and is never archived as completed.".format(
                returncode
            ),
            RECEIPT_MISSING,
        )
    if not receipt_status.declared:
        return (
            STATUS_AWAITING_APPROVAL,
            AUTHORITY_AGENT_RECEIPT,
            "Agent receipt status is {0!r}: {1} Unknown, missing or conflicting "
            "status is never archived as completed.".format(
                receipt_status.state, receipt_status.detail
            ),
            receipt_status.state,
        )
    status = receipt_status.status
    if status == STATUS_COMPLETED:
        if returncode == 0:
            return (
                STATUS_COMPLETED,
                AUTHORITY_AGENT_RECEIPT,
                "Agent receipt declares status: completed and the agent exited 0.",
                RECEIPT_DECLARED,
            )
        return (
            STATUS_AWAITING_APPROVAL,
            AUTHORITY_AGENT_RECEIPT,
            "Agent receipt declares status: completed but the agent exited with "
            "code {0}; contradictory mechanical and semantic evidence is not "
            "archived as completed.".format(returncode),
            RECEIPT_DECLARED,
        )
    if status == STATUS_FAILED:
        return (
            STATUS_FAILED,
            AUTHORITY_AGENT_RECEIPT,
            "Agent receipt declares status: failed (agent exit code {0}).".format(returncode),
            RECEIPT_DECLARED,
        )
    if status == STATUS_AWAITING_APPROVAL:
        return (
            STATUS_AWAITING_APPROVAL,
            AUTHORITY_AGENT_RECEIPT,
            "Agent receipt declares status: awaiting_approval (agent exit code {0}).".format(
                returncode
            ),
            RECEIPT_DECLARED,
        )
    return (
        STATUS_AWAITING_APPROVAL,
        AUTHORITY_AGENT_RECEIPT,
        "Agent receipt declares non-terminal status {0!r}; a non-terminal status "
        "is never archived as completed.".format(status),
        RECEIPT_DECLARED,
    )


# --- status synchronisation + archiving --------------------------------------

def sync_card_status(card_path, status, reason, authority, extra=None):
    """Synchronise the task card JSON ``status`` with its archive directory.

    The write is atomic (temporary file in the same directory then
    ``os.replace``) and never drops existing keys. ``status_history`` is
    append-only, so earlier states stay auditable.
    """
    card_path = Path(card_path)
    card = json.loads(card_path.read_text(encoding="utf-8"))
    history = card.get("status_history")
    history = list(history) if isinstance(history, list) else []
    timestamp = now()
    history.append({
        "status": status,
        "previous_status": card.get("status"),
        "authority": authority,
        "at": timestamp,
        "reason": reason,
    })
    card["status"] = status
    card["status_authority"] = authority
    card["status_reason"] = reason
    card["status_updated_at"] = timestamp
    card["status_history"] = history
    if extra:
        card.update(extra)
    temporary = card_path.parent / (card_path.name + ".tmp")
    temporary.write_text(
        json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(str(temporary), str(card_path))
    return card


def render_dispatcher_receipt(
    task_id,
    status,
    authority,
    receipt_state,
    receipt_value,
    returncode,
    card_json_status,
    card_json_synced,
    dispatch_sync,
    detail,
):
    return "\n".join([
        "# Control-plane dispatch receipt",
        "",
        "- task_id: `{0}`".format(task_id),
        "- status: `{0}`".format(status),
        "- status_authority: `{0}`".format(authority),
        "- agent_receipt_status_state: `{0}`".format(receipt_state),
        "- agent_receipt_status: `{0}`".format(receipt_value),
        "- agent_returncode: `{0}`".format(returncode),
        "- task_card_json_status: `{0}`".format(card_json_status),
        "- task_card_json_status_synced: `{0}`".format(
            "true" if card_json_synced else "false"
        ),
        "- dispatch_status_sync: `{0}`".format(dispatch_sync),
        "- timestamp: `{0}`".format(now()),
        "- detail: {0}".format(detail),
        "",
    ])


@dataclass
class DispatchOutcome:
    task_id: str
    status: str
    authority: str
    receipt_state: str
    card_json_status: str
    archived_path: str
    detail: str


def archive_card(
    card_path,
    paths,
    status,
    authority,
    reason,
    task_id=None,
    receipt_state=RECEIPT_NOT_READ,
    receipt_value=RECEIPT_NOT_READ,
    returncode="not_run",
    dispatch_sync="not_attempted",
):
    """Synchronise the card JSON and archive the card in a single operation."""
    card_path = Path(card_path)
    task_id = task_id or card_path.stem
    if status not in ARCHIVE_DIRECTORIES:
        raise ValueError("refusing to archive with non-terminal status {0!r}".format(status))
    if status == STATUS_COMPLETED and authority != AUTHORITY_AGENT_RECEIPT:
        raise ValueError(
            "refusing to archive as completed on non-agent-receipt authority "
            "({0!r}); completed requires an explicit agent receipt status".format(authority)
        )

    destination = paths.directory_for(status)
    destination.mkdir(parents=True, exist_ok=True)

    card_json_status = "NOT_SYNCED"
    card_json_synced = False
    try:
        updated = sync_card_status(card_path, status, reason, authority)
        card_json_status = str(updated.get("status", status))
        card_json_synced = True
    except Exception as exc:  # unparseable card JSON is still archived for audit
        card_json_status = "NOT_SYNCED ({0})".format(exc)

    archived_path = destination / card_path.name
    shutil.move(str(card_path), str(archived_path))

    paths.receipts.mkdir(parents=True, exist_ok=True)
    paths.dispatcher_receipt(task_id).write_text(
        render_dispatcher_receipt(
            task_id,
            status,
            authority,
            receipt_state,
            receipt_value,
            returncode,
            card_json_status,
            card_json_synced,
            dispatch_sync,
            reason,
        ),
        encoding="utf-8",
    )
    return DispatchOutcome(
        task_id, status, authority, receipt_state, card_json_status, str(archived_path), reason
    )


def validate(task):
    if task.get("task_mode") not in ALLOWED_MODES:
        return False, "task_mode must be READ_ONLY, PROPOSAL_ONLY, or EXECUTION_AUTHORIZED"
    mode = task.get("task_mode")
    execution_authorized = task.get("execution_authorized")
    if mode == "EXECUTION_AUTHORIZED":
        if execution_authorized is not True:
            return False, "execution_authorized must be true when task_mode is EXECUTION_AUTHORIZED"
    elif execution_authorized is not False:
        return False, "execution_authorized must be false unless task_mode is EXECUTION_AUTHORIZED"
    if not PROTECTED_DOMAINS.issubset(set(task.get("prohibited_domains", []))):
        return False, "prohibited_domains must include all protected production domains"
    if not task.get("task_id"):
        return False, "task_id is required"
    if not task.get("objective"):
        return False, "objective is required"
    return True, "ok"

def build_prompt(task, paths):
    agent_receipt = paths.agent_receipt(task["task_id"])
    card = json.dumps(task, ensure_ascii=False, indent=2)
    return f"""You are Hermes operating a constrained control-plane task.

TASK CARD (authoritative):
{card}

NON-NEGOTIABLE CONSTRAINTS:
- This task is {task['task_mode']} only.
- Do not modify source code, schedules, configuration, production outputs, holdings, trading, scoring, or publish policy.
- Do not run apply, deploy, publish, trading, or scheduling commands.
- You may inspect declared inputs and write only the receipt below.
- If any requirement conflicts with these constraints, stop and use status awaiting_approval.

Write exactly one Markdown receipt to:
{agent_receipt}

The receipt must include:
- task_id
- status: exactly one of completed, awaiting_approval, or failed. This field is parsed by the dispatcher; a missing, unrecognised or self-contradictory value can never be archived as completed.
- files read
- files written
- concise findings or proposal
- an explicit statement that no protected domain was modified
"""


@dataclass(frozen=True)
class LaneDecision:
    """The verdict of the legacy running-lane gate, with its evidence."""

    permitted: bool
    decision: str
    policy_id: str
    policy_path: str
    reason: str


def lane_policy_path(paths, lane=STATUS_RUNNING):
    return paths.control_plane / LANE_POLICY_DIRECTORY / LANE_POLICY_FILENAME


def decide_running_lane(paths, lane=STATUS_RUNNING):
    """Decide whether the legacy ``running`` lane may be written. Fail closed.

    Reads ``<control_plane>/policies/polaris_dispatch_lane_policy_v0.json`` and
    returns a decision. Every doubt -- no file, unreadable file, invalid JSON,
    missing lane entry, a decision other than ``permitted``, or a ``permitted``
    entry with no authorization record -- resolves to *blocked*. Nothing in this
    function writes to disk.
    """
    path = lane_policy_path(paths, lane)
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        return LaneDecision(
            False,
            LANE_DECISION_BLOCKED,
            LANE_POLICY_ID_ABSENT,
            str(path),
            "no dispatch-lane policy at {0} ({1}); the legacy {2} lane stays "
            "blocked".format(path, exc.__class__.__name__, lane),
        )
    try:
        policy = json.loads(raw)
    except Exception as exc:
        return LaneDecision(
            False,
            LANE_DECISION_BLOCKED,
            LANE_POLICY_ID_UNPARSABLE,
            str(path),
            "dispatch-lane policy is not valid JSON ({0}); the legacy {1} lane "
            "stays blocked".format(exc, lane),
        )
    if not isinstance(policy, dict):
        return LaneDecision(
            False,
            LANE_DECISION_BLOCKED,
            LANE_POLICY_ID_UNPARSABLE,
            str(path),
            "dispatch-lane policy is not a JSON object; the legacy {0} lane "
            "stays blocked".format(lane),
        )
    policy_id = str(policy.get("policy_id") or LANE_POLICY_ID_UNPARSABLE)
    lanes = policy.get("lanes")
    entry = lanes.get(lane) if isinstance(lanes, dict) else None
    if not isinstance(entry, dict):
        return LaneDecision(
            False,
            LANE_DECISION_BLOCKED,
            policy_id,
            str(path),
            "policy {0} has no entry for the legacy {1} lane; it stays "
            "blocked".format(policy_id, lane),
        )
    decision = str(entry.get("decision") or LANE_DECISION_BLOCKED)
    if decision != LANE_DECISION_PERMITTED:
        return LaneDecision(
            False,
            decision,
            policy_id,
            str(path),
            "policy {0} does not permit the legacy {1} lane (decision={2}); it "
            "stays blocked".format(policy_id, lane, decision),
        )
    missing = [
        field for field in LANE_AUTHORIZATION_FIELDS if not str(entry.get(field) or "").strip()
    ]
    if missing:
        return LaneDecision(
            False,
            LANE_DECISION_BLOCKED,
            policy_id,
            str(path),
            "policy {0} permits the legacy {1} lane without an authorization "
            "record ({2}); a permission with no author is refused".format(
                policy_id, lane, ", ".join(missing)
            ),
        )
    return LaneDecision(
        True,
        LANE_DECISION_PERMITTED,
        policy_id,
        str(path),
        "policy {0} permits the legacy {1} lane (authorized_by={2}, ref={3})".format(
            policy_id,
            lane,
            entry.get("authorized_by"),
            entry.get("authorization_ref") or "unspecified",
        ),
    )


def blocked_outcome(task_id, card_path, task, lane):
    """The outcome of a lane-refused dispatch: reported, never written."""
    on_disk = task.get("status") if isinstance(task, dict) else None
    return DispatchOutcome(
        task_id=task_id,
        status=OUTCOME_BLOCKED,
        authority=AUTHORITY_RUNNING_LANE_GATE,
        receipt_state=RECEIPT_NOT_READ,
        card_json_status=str(on_disk) if on_disk is not None else "",
        archived_path=str(card_path),
        detail=(
            "legacy running lane is closed; the card was neither moved nor "
            "rewritten. {0}".format(lane.reason)
        ),
    )


def dispatch_card(card_path, paths, hermes_bin=None, timeout=DEFAULT_TIMEOUT_SECONDS, workdir=None):
    """Dispatch a single pending task card through the state machine."""
    card_path = Path(card_path)
    task_id = card_path.stem

    # (1) the card must be readable JSON, otherwise it can only be archived for audit
    try:
        task = json.loads(card_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return archive_card(
            card_path,
            paths,
            STATUS_FAILED,
            AUTHORITY_MECHANICS,
            "Invalid task-card JSON: {0}".format(exc),
            task_id=task_id,
            receipt_state=RECEIPT_NOT_READ,
            receipt_value=RECEIPT_NOT_READ,
        )
    if task.get("task_id"):
        task_id = str(task["task_id"])

    # (2) pre-dispatch gate: failing cards stop at the approval gate
    valid, reason = validate(task)
    if not valid:
        return archive_card(
            card_path,
            paths,
            STATUS_AWAITING_APPROVAL,
            AUTHORITY_VALIDATION,
            reason,
            task_id=task_id,
        )

    # (3a) legacy running-lane gate (A-1c).  Step (3) below is the only writer of
    # the legacy ``running`` state, so it is the only thing this gate has to
    # close.  A shut lane writes nothing: no move, no status sync, no receipt.
    lane = decide_running_lane(paths)
    if not lane.permitted:
        return blocked_outcome(task_id, card_path, task, lane)

    # (3) claim the card: pending -> running (dispatcher is the only writer here)
    running_file = paths.running / card_path.name
    paths.running.mkdir(parents=True, exist_ok=True)
    shutil.move(str(card_path), str(running_file))
    dispatch_sync = STATUS_RUNNING
    try:
        sync_card_status(
            running_file,
            STATUS_RUNNING,
            "claimed by the control-plane dispatcher",
            AUTHORITY_DISPATCH,
        )
    except Exception as exc:
        dispatch_sync = "sync_failed: {0}".format(exc)

    # (4) run the agent; the receipt status -- not the exit code alone -- decides
    environment = dict(os.environ)
    environment.pop("HERMES_YOLO_MODE", None)
    environment.pop("HERMES_ACCEPT_HOOKS", None)
    working_directory = resolve_workdir(workdir)
    command = [
        resolve_hermes_bin(hermes_bin),
        "-z", build_prompt(task, paths),
        "-t", "file",
        "--safe-mode",
        "--in", str(working_directory),
    ]
    receipt_file = paths.agent_receipt(task_id)

    try:
        result = subprocess.run(
            command,
            cwd=str(working_directory),
            env=environment,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
        paths.receipts.mkdir(parents=True, exist_ok=True)
        paths.dispatcher_log(task_id).write_text(
            (result.stdout or "") + "\n--- STDERR ---\n" + (result.stderr or ""),
            encoding="utf-8",
        )
        if receipt_file.exists():
            receipt_status = read_receipt_status(receipt_file)
            receipt_value = (
                receipt_status.status if receipt_status.declared else receipt_status.state
            )
        else:
            receipt_status = ReceiptStatus(
                RECEIPT_MISSING, None, "agent receipt file was not found"
            )
            receipt_value = RECEIPT_MISSING
        status, authority, reason, receipt_state = decide_archive_status(
            returncode=result.returncode,
            receipt_exists=receipt_file.exists(),
            receipt_status=receipt_status,
            timeout=timeout,
        )
        return archive_card(
            running_file,
            paths,
            status,
            authority,
            reason,
            task_id=task_id,
            receipt_state=receipt_state,
            receipt_value=receipt_value,
            returncode=result.returncode,
            dispatch_sync=dispatch_sync,
        )
    except subprocess.TimeoutExpired:
        status, authority, reason, receipt_state = decide_archive_status(
            timed_out=True, timeout=timeout
        )
        return archive_card(
            running_file,
            paths,
            status,
            authority,
            reason,
            task_id=task_id,
            receipt_state=receipt_state,
            receipt_value=RECEIPT_NOT_READ,
            returncode="timeout",
            dispatch_sync=dispatch_sync,
        )
    except Exception as exc:
        status, authority, reason, receipt_state = decide_archive_status(dispatch_error=exc)
        return archive_card(
            running_file,
            paths,
            status,
            authority,
            reason,
            task_id=task_id,
            receipt_state=receipt_state,
            receipt_value=RECEIPT_NOT_READ,
            returncode="not_run",
            dispatch_sync=dispatch_sync,
        )


def dispatch_pending(paths, hermes_bin=None, timeout=DEFAULT_TIMEOUT_SECONDS, workdir=None):
    """Dispatch every card in ``tasks/pending/``.

    Only ``tasks/pending/`` is read: archived cards are never re-read,
    re-archived or rewritten, so there is deliberately no historical migration.
    """
    paths.ensure()
    outcomes = []
    for pending_file in sorted(paths.pending.glob("*.json")):
        outcomes.append(
            dispatch_card(pending_file, paths, hermes_bin=hermes_bin, timeout=timeout, workdir=workdir)
        )
    return outcomes


def main(argv=None):
    outcomes = dispatch_pending(resolve_paths())
    for outcome in outcomes:
        print("[control-plane] {0}: {1} -> {2}".format(
            outcome.task_id, outcome.status, outcome.archived_path
        ))
    return outcomes


if __name__ == "__main__":
    main()
