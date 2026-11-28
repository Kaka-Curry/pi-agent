# Queue Item

- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3
- Status: INBOX
- Requested by: Kaka
- Requested at: 2026-09-24T18:52:00+08:00
- Assigned agent: Hermes
- Approval class: B
- Queue class: Class-B / PROPOSAL_ONLY (one-time authorization for this task)
- Priority: not assigned

## Objective

Install the production-safe Hermes dispatcher bridge `control_plane/hermes_dispatcher_bridge.py` with two
JSON-Schema contracts and one test suite, so that future Class-B control-plane tasks can be handed from the
controller to Hermes through the existing queue -> ready -> active -> task card -> dispatch chain without
requiring Kaka to re-approve each routine handoff. Deliverable set is fixed by the controller task card
`POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3` dated 2026-09-24.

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

## Authorized write scope (allowed_paths)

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

- No change to `control_plane/task_dispatcher.py` (must remain byte-identical).
- No weakening of dispatcher validation, no new EXECUTION_AUTHORIZED mode.
- No `--yolo`, no removal of `--safe-mode`, no change to Hermes safety flags.
- No real LLM or real Hermes session, in tests or during installation.
- No holdings, trading, scoring mathematics, production scheduling, or publish-policy change.
- No modification of existing queue, active, task, receipt, or runtime records.
- No file written outside the Authorized Write Scope above.

## Stop conditions

- The requested architecture would require changing `control_plane/task_dispatcher.py`.
- The existing queue / active / runtime contract contradicts the required flow.
- A required file lies outside the Authorized Write Scope.
- A protected domain would need to be touched.
- Test failures cannot be resolved within the Authorized Write Scope.
- The bridge would grant Hermes controller/orchestrator authority without a clear controller
  authorization record.

## Expected receipt path

- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md

## Controller authorization

```json
{
  "controller_id": "Polaris / PIT-CORE controller",
  "authorized_by": "Kaka",
  "authorization_ref": "control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md",
  "authorized_at": "2026-09-24T18:52:00+08:00",
  "approval_class": "B",
  "task_mode": "PROPOSAL_ONLY",
  "execution_authorized": false,
  "execution_agent": "Hermes",
  "acceptance": "All 12 required tests pass with a fake agent in a temporary sandbox control plane; tests/test_control_plane_state_machine.py stays green; no real Hermes or LLM call occurs; task_dispatcher.py remains byte-identical; no protected-domain or existing control-plane record is changed; house-format receipt written with file list, commands, SHA-256 hashes, scope proof and authorization statement.",
  "rollback": "Delete the four new files introduced by this installation (control_plane/hermes_dispatcher_bridge.py, control_plane/contracts/hermes_bridge_task.schema.json, control_plane/contracts/hermes_bridge_receipt.schema.json, tests/test_hermes_dispatcher_bridge.py) plus the installation records (queue/inbox, queue/ready, active, receipts, docs/hermes_dispatcher_bridge.md). No existing file is modified, so removal is a clean revert; task_dispatcher.py is untouched and needs no restore.",
  "expires_at": "2026-10-01T23:59:59+08:00"
}
```

## Notes for the gate

- The declared write scope intentionally lists every path the controller authorized, including the two
  repository-level paths (`tests/test_hermes_dispatcher_bridge.py`, `docs/hermes_dispatcher_bridge.md`).
  The queue dispatch policy (`control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md`, dispatch gate
  condition 1: "Scope is fully inside `control_plane/`") is therefore expected to refuse this request.
  That expected refusal is recorded as a governance gap in the installation receipt rather than resolved
  silently by narrowing the declared scope.
