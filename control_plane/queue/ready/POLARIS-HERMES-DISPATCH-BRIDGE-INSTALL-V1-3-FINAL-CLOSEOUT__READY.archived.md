# Ready Item

- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT
- Status: READY
- Admitted by: controller authorization (Kaka), conveyed by the Class-B task card of this task id
- Prepared at: 2026-09-24T20:17:07+08:00
- Approval class: B / PROPOSAL_ONLY

## Admission note — the bridge admission gate was deliberately NOT invoked

The card's Required Verification item 4 forbids running bridge dispatch, dry-run, pytest, Hermes or any LLM, and
its stop conditions make "a bridge or dispatcher run would be necessary" a reason to halt. This closeout
therefore declares admission on the controller's written authorization alone. No `decision=`, no gate verdict, no
exit code and no check count is claimed for this task: none was produced, and inventing one would be a
fabrication. The gate verdict quoted in the closeout block belongs to the *previous* task
(`POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION`, `dry_run_ready`, `decision=DISPATCH`, 21 checks,
0 failures) and is cited there as history, not as a run of this task.

## Authorized scope for this task

create:

- control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__INBOX.md
- control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__READY.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT.md
- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__RECEIPT.md

modify (append only):

- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md

## Protected artifacts whose hashes must not move

- control_plane/task_dispatcher.py
- control_plane/hermes_dispatcher_bridge.py
- control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md
- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md
- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md

## Out of scope

`.pyc` and cache files (must not be created, deleted or modified), all `tasks/` state directories, and every
domain this closeout explicitly does not authorize (trading, holdings, scoring, production scheduling,
publish policy, PI Agent, production execution).
