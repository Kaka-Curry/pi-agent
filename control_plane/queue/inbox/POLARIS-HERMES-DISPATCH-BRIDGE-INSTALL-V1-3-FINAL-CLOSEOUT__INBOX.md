# Queue Item

- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT
- Status: INBOX
- Requested by: Kaka (controller)
- Requested at: 2026-09-24T20:17:07+08:00
- Assigned agent: Hermes
- Approval class: Class-B
- Execution mode: PROPOSAL_ONLY
- Priority: normal
- Queue class: Class-B governance closeout (no dispatch lane)
- Subject card: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3

## Objective

Perform the controller closeout of `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3`, which was revalidated and
lifted to READY_FOR_CONTROLLER_CLOSEOUT by `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION`.
The closeout consists of one append-only block on the subject card plus this task's own lifecycle records.
Nothing is executed, dispatched, or verified by running code: the card forbids bridge, dry-run, pytest, Hermes
and LLM invocation.

## Declared target set

- `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md` (append only; existing bytes preserved)
- `control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__INBOX.md` (this file)
- `control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__READY.md`
- `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT.md`
- `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__RECEIPT.md`

## Authorized write scope (paths verbatim, bare paths, no prefixes)

create:

- control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__INBOX.md
- control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__READY.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT.md
- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__RECEIPT.md

modify (append only):

- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md

No other file may be created, modified, moved, renamed or deleted.

## Non-goals

- No bridge invocation, no dry-run, no dispatch, no pytest, no Hermes session, no model call.
- No task-state directory change: nothing created under `tasks/pending/`, `tasks/running/`, `tasks/completed/`,
  `tasks/failed/` or `tasks/awaiting_approval/`.
- No `.pyc` or cache file is created, deleted or modified; existing cache state is out of scope.
- No rewrite, reorder or edit of any historical text; the existing card content stays an exact prefix.
- No trading, holdings, scoring, production-scheduling, publish-policy, PI Agent or production-execution action
  is authorized or implied by this closeout.

## Stop conditions

Record `awaiting_approval` and stop if: a historical receipt differs; the subject card would need a
non-append edit; any file outside the Authorized Write Scope must change; any cache cleanup is required; a
bridge or dispatcher run would be necessary; any task-state directory would change.

## Acceptance criteria

Completed only if: the subject card receives only an append-only closeout block; both historical receipts remain
byte-identical; all protected artifacts keep their pre-closeout hashes; no dispatch or real-agent invocation
occurs; no task-state directory changes; no `.pyc` file is created, deleted or modified; and a Polaris-format
receipt records before/after hashes, append-only proof, exact write scope and zero-dispatch proof.

## Rollback

Delete the three new lifecycle records and the new receipt, then remove the appended closeout block so that the
subject card hashes again to `34744a80a0747e1b112c5aec0f70e5483a97568c9f7986314cef5b58c670b4a5`. No protected
artifact is written by this task, so none needs restoring.

## Controller authorization record

```json
{
  "schema_version": "control_plane.task_card/1.0",
  "task_id": "POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT",
  "controller_id": "kaka",
  "authorized_by": "Kaka",
  "authorization_ref": "control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md",
  "authorized_at": "2026-09-24T20:16:53+08:00",
  "expires_at": "2026-10-01T23:59:59+08:00",
  "approval_class": "B",
  "task_mode": "PROPOSAL_ONLY",
  "execution_authorized": false,
  "objective": "Controller closeout of POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3 by one append-only closeout block on the subject active card, with byte-identical historical receipts and no execution of any kind."
}
```
