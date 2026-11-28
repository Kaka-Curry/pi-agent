# Active Task — POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION

- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION
- Status: COMPLETED (verification passed; forwarded to controller closeout as READY_FOR_CONTROLLER_CLOSEOUT)
- Requested by: Kaka
- Assigned agent: Hermes
- Approval class: B
- Execution mode: PROPOSAL_ONLY
- Execution authorization: false *** governance closeout only; no agent is dispatched, no execution lane is opened
- Authorized at: 2026-09-24T20:12:00+08:00
- Expires at: 2026-10-01T23:59:59+08:00

## Objective

Revalidate the previously installed Hermes dispatcher bridge after the approved Class-B envelope alignment,
prove whether the existing `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3` inbox request now passes the bridge
admission gate, and hand the historical installation card to the controller as READY_FOR_CONTROLLER_CLOSEOUT.

## Authorized write scope

- control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__INBOX.md
- control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__READY.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION.md
- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md (append-only revalidation note)

## Verification performed

1. Dry-run of the V1-3 inbox request, exactly the command mandated by the revalidation card, with
   `--control-plane-root control_plane`, `--hermes-bin /bin/echo`, `--dry-run`:
   `dry_run_ready`, `decision=DISPATCH`, 21 gate checks, 0 failures, exit 5, no receipt emitted,
   `control_plane` tree byte-identical before and after (178 files).
2. Regression suites: `tests/test_hermes_dispatcher_bridge.py` 57 passed;
   `tests/test_control_plane_state_machine.py` 35 passed (python3 3.14.3, pytest 9.0.2); both exit 0.
3. Hash record before and after for `control_plane/task_dispatcher.py`, `control_plane/hermes_dispatcher_bridge.py`,
   `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md`, `tests/test_hermes_dispatcher_bridge.py`,
   `tests/test_control_plane_state_machine.py`, plus the historical V1-3 receipt, inbox and active records.

## Result

- The historical scope-gate blocker is resolved: the V1-3 request declares `tests/` and `docs/`, and the gate now
  carries `scope.inside_class_b_envelope` over `control_plane/`, `tests/`, `docs/` with zero failures.
- The historical installation receipt is byte-identical (`3699ba4c31e9e3eb8f9ad361aa16ffd8d07f523aaf06a49868a0910385b97681`).
- The historical V1-3 active record received one appended revalidation note; no existing line was altered, and its
  recorded historical state is preserved as history.

## Next action

- Controller closes the historical installation card `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3` (state
  READY_FOR_CONTROLLER_CLOSEOUT). Hermes does not close it.
