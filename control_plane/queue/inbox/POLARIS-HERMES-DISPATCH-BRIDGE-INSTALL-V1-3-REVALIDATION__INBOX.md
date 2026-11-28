# Queue Item

- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION
- Status: INBOX
- Requested by: Kaka
- Requested at: 2026-09-24T20:12:00+08:00
- Assigned agent: Hermes
- Approval class: B
- Queue class: Class-B / PROPOSAL_ONLY (governance closeout, no execution)
- Priority: not assigned

## Objective

Revalidate the previously installed Hermes dispatcher bridge after the approved Class-B envelope alignment
(`POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1`), and prove whether the existing
`POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3` inbox request now passes the bridge admission gate under the
current policy and current bridge implementation. Governance closeout only: no real Hermes/LLM run, no
`tasks/pending/` card, no dispatch. The historical installation receipt and the historical awaiting_approval
state remain part of the record, not to be rewritten.

## Declared target set

- control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__INBOX.md
- control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__READY.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION.md
- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md (append-only revalidation note; no existing line altered)

## Authorized write scope (allowed_paths)

- control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__INBOX.md
- control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__READY.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION.md
- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md

The four paths above the last line are created by this task; the last line is modified only by appending a
revalidation note. Nothing else is created, modified, moved, renamed or deleted.

## Non-goals

- No modification of `control_plane/task_dispatcher.py` (must remain byte-identical).
- No modification of `control_plane/hermes_dispatcher_bridge.py`, its contracts, its test suite or its docs.
- No modification, move, rewrite or deletion of the historical installation receipt.
- No real Hermes session, model call, or agent dispatch; `--hermes-bin /bin/echo` only.
- No card written to `tasks/pending/`, no queue sweeps, no `dispatch_pending()` call.
- No holdings, trading, scoring mathematics, production scheduling, or publish-policy change.
- No change to the approved Class-B envelope, the queue dispatch policy text, or the bridge gate.

## Stop conditions

- The V1-3 request still fails because `tests/` or `docs/` are outside the Class-B envelope.
- A real Hermes/LLM call is required.
- Any task would be dispatched.
- Any path outside the Authorized Write Scope above would need to be touched.
- `control_plane/task_dispatcher.py` would need modification.
- The historical V1-3 receipt would need alteration.

## Expected receipt path

- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md

## Controller authorization

```json
{
  "controller_id": "Polaris / PIT-CORE controller",
  "authorized_by": "Kaka",
  "authorization_ref": "control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION.md",
  "authorized_at": "2026-09-24T20:12:00+08:00",
  "approval_class": "B",
  "task_mode": "PROPOSAL_ONLY",
  "execution_authorized": false,
  "execution_agent": "Hermes",
  "acceptance": "The dry-run re-run of the V1-3 inbox request is ready for dispatch with no tests/ or docs/ scope rejection; both regression suites pass; task_dispatcher.py is byte-identical before and after; no real Hermes/LLM call occurs; no pending task is created or dispatched; the historical V1-3 receipt remains byte-identical; the only source-of-record mutation outside this task's own lifecycle files is the permitted appended revalidation note on the V1-3 active card; and this task's receipt records hashes, commands, results, scope proof and any pycache disclosure.",
  "rollback": "Delete the four files created by this task (queue/inbox, queue/ready, active, receipts revalidation records) and remove the appended revalidation block from control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md, restoring it to its pre-closeout bytes (sha256 d883c70517d9f05c392761d26fb071bcb87e47f2d2d88184529ec83252ef8975). No other file is modified by this task.",
  "expires_at": "2026-10-01T23:59:59+08:00"
}
```

## Notes for the gate

- `authorization_ref` names this task's own active record, which is created by this same closeout delivery.
  That is a property of a governance-closeout card whose authorization comes directly from the controller's
  written task card rather than from a pre-existing active record.
- This request declares the V1-3 active card as a modify target, not a create target, because the closeout
  appends a note to an existing record. The existing lines of that card are preserved unaltered; the file
  grows by the appended block only.
- The controller task card for this revalidation lists the V1-3 active card under "Required Verification" as
  "Read, but do not modify", while the Authorized Write Scope and the acceptance criteria both permit exactly
  one appended revalidation note. That internal tension is resolved in favour of the stricter reading
  (append-only, no existing byte altered) and is disclosed in section 11 of the receipt.
