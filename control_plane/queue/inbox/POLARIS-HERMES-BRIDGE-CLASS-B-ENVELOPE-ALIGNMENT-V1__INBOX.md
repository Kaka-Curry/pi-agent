# Queue Item

- Task ID: POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1
- Status: INBOX
- Requested by: Kaka
- Requested at: 2026-09-24T19:25:00+08:00
- Assigned agent: Hermes
- Approval class: B
- Queue class: Class-B / PROPOSAL_ONLY (bridge envelope alignment limited to this card)
- Priority: not assigned

## Objective

Align the admission-control envelope implemented in `control_plane/hermes_dispatcher_bridge.py` with the
amended Class-B queue dispatch policy: replace the single hard-coded root `control_plane/` with the
explicitly enumerated non-business repository envelope `control_plane/`, `tests/`, `docs/`, and rename the
scope check from `scope.inside_control_plane` to `scope.inside_class_b_envelope`. Update the one existing
test assertion that encodes the old envelope and add positive coverage for the two newly admitted roots.
Narrow alignment only: it creates no repository-wide write permission, it does not alter the protected-domain
list, it adds no execution mode, and it does not touch `control_plane/task_dispatcher.py`. Deliverable set is
fixed by the controller task card `POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1` dated 2026-09-24.

## Declared target set

- control_plane/hermes_dispatcher_bridge.py
- tests/test_hermes_dispatcher_bridge.py
- control_plane/receipts/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__RECEIPT.md
- control_plane/queue/inbox/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__INBOX.md
- control_plane/queue/ready/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__READY.md
- control_plane/active/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1.md

## Authorized write scope (allowed_paths)

- control_plane/hermes_dispatcher_bridge.py
- tests/test_hermes_dispatcher_bridge.py
- control_plane/receipts/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__RECEIPT.md
- control_plane/queue/inbox/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__INBOX.md
- control_plane/queue/ready/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__READY.md
- control_plane/active/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1.md

The first two paths above are modified in place; the other four are created. No other file may be created,
modified, moved, renamed, or deleted.

## Non-goals

- No change to `control_plane/task_dispatcher.py` (must remain byte-identical).
- No widening of the envelope beyond `control_plane/`, `tests/`, `docs/`: no repository root, no parent
  directories, no home-directory paths, no absolute paths, no traversal, no additional top-level directory.
- No weakening of protected-domain controls, no new EXECUTION_AUTHORIZED mode.
- No real Hermes session and no model call; `/bin/echo` or a stub only.
- No business-state mutation (holdings, trading, scoring mathematics, production scheduling, publish policy).
- No modification of existing queue, ready, active, task or receipt records.

## Stop conditions

- The alignment would need to permit a path beyond `control_plane/`, `tests/`, `docs/`.
- The alignment would weaken protected-domain controls or enable EXECUTION_AUTHORIZED tasks.
- The alignment would require a change to `control_plane/task_dispatcher.py`.
- The existing `control_plane` test assertions could not be kept green.
- Any required proof cannot be produced within the authorized scope.

## Expected receipt path

- control_plane/receipts/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__RECEIPT.md

## Controller authorization

```json
{
  "controller_id": "Polaris / PIT-CORE controller",
  "authorized_by": "Kaka",
  "authorization_ref": "control_plane/active/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1.md",
  "authorized_at": "2026-09-24T19:25:00+08:00",
  "approval_class": "B",
  "task_mode": "PROPOSAL_ONLY",
  "execution_authorized": false,
  "execution_agent": "Hermes",
  "acceptance": "Envelope constants enumerate control_plane/, tests/ and docs/ only; the scope check is named scope.inside_class_b_envelope and no check still reports scope.inside_control_plane; positive coverage exists for all three permitted roots and negative coverage for output/, external roots, absolute paths, traversal and for every protected domain under an allowed root; both existing suites pass; the V1-3 inbox dry-run no longer reports scope failures for tests/ or docs/; task_dispatcher.py byte-identical before and after; the control-plane tree is unchanged by dry-run; no real Hermes/LLM invocation; house-format receipt with file hashes, exact test results, scope proof and the before/after gate outcome.",
  "rollback": "Revert the two modified files to their pre-change images: control_plane/hermes_dispatcher_bridge.py sha256 6fd6f1a011c9eee679e107605e8ec25c65fc30dd3c90a1d4fd6fd44482844d48, whose byte-identical pre-image is preserved outside the repository at /Users/kaka/.hermes/cache/scratch/preimage/hermes_dispatcher_bridge.py; tests/test_hermes_dispatcher_bridge.py sha256 cb8f78e04fd2642f3566834f207fb2e5bd3510b37d63eaa792b9af641916fe99, reverted by reversing the diff recorded in the receipt. Then delete the four files this card creates (queue/inbox, queue/ready, active, receipts). No other file is touched, so removal is a clean revert.",
  "expires_at": "2026-10-01T23:59:59+08:00"
}
```

## Notes for the gate

- Four of the six declared paths lie inside `control_plane/`; two lie inside `tests/`. `tests/` was outside
  the pre-alignment rule that this same card is authorized to change, so this request is admissible *after*
  the alignment and would have been refused *before* it. That is the intended demonstration of the change.
- The alignment edits only the envelope constant, the scope check name and the test assertions that encode
  the old envelope. Protected-domain rejection, mode restrictions, expiry, duplicate-task protection, receipt
  handling and the `awaiting_approval` stop remain untouched.
- `control_plane/task_dispatcher.py` is read but never written; the receipt carries its before/after hash.
- The before/after gate outcome for the unrelated `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3` request is
  measured against a byte-verified pre-change image of the bridge and recorded in the receipt.
