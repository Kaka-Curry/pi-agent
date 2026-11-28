# READY Queue Item

- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3
- Queue state: READY
- Created at: 2026-09-24T18:52:00+0800
- Queue class: Class-B / PROPOSAL_ONLY, one-time authorization for this task
- Prepared from: control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__INBOX.md

## Requested objective

Install the production-safe Hermes dispatcher bridge and its contracts, tests, documentation and
installation records, so that future Class-B control-plane tasks can be handed from the controller to
Hermes through the existing queue -> ready -> active -> task card -> dispatch chain without requiring a
fresh user approval for each routine handoff.

## Authorized scope

- control_plane/ for the bridge, contracts, queue records, active record and receipt
- tests/ and docs/ for the bridge test suite and the bridge operator documentation

## Approval ceiling

- B

## Declared target set

- control_plane/hermes_dispatcher_bridge.py
- control_plane/contracts/hermes_bridge_task.schema.json
- control_plane/contracts/hermes_bridge_receipt.schema.json
- control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__INBOX.md
- control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__READY.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md
- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md
- tests/test_hermes_dispatcher_bridge.py
- docs/hermes_dispatcher_bridge.md

## Non-goals

- No change to control_plane/task_dispatcher.py.
- No real Hermes session and no model call during installation or tests.
- No business-state mutation (holdings, trading, scoring, scheduling, publish policy).
- No change to existing queue, active, task, receipt or runtime records.
- No automatic dispatch of any task card beyond the single card assigned to this installation task.

## Stop conditions

- Any write outside the declared target set.
- Any approval escalation above B.
- Any requested business-state touch.
- Any step that would require modifying control_plane/task_dispatcher.py.
- Any contradiction between the existing queue/active/runtime contract and the required bridge flow.

## Expected receipt path

- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md

## Gate note

- Dispatch gate condition 1 of `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` requires the scope to
  be fully inside `control_plane/`. This task's authorized scope includes `tests/` and `docs/`, so the
  queue gate is expected to record a boundary refusal for this request. The refusal and the unresolved
  policy question are documented in the installation receipt under "Unresolved governance gap"; the scope
  was deliberately not narrowed to make the gate pass.
