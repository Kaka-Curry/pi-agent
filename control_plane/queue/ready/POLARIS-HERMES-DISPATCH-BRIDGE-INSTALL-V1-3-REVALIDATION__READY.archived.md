# Ready Item

- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION
- Status: READY
- Admitted by: bridge admission gate (`control_plane/hermes_dispatcher_bridge.py` 1.3.0), check
  `scope.inside_class_b_envelope`
- Queue class: Class-B / PROPOSAL_ONLY (governance closeout, no execution)
- Approval class: B
- Assigned agent: Hermes
- Request source: control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__INBOX.md

## Purpose

Revalidate the V1-3 installation request against the current bridge under the aligned Class-B envelope
(`control_plane/`, `tests/`, `docs/`), record the outcome, and hand the historical installation card to the
controller as READY_FOR_CONTROLLER_CLOSEOUT.

## Declared target set

- control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__INBOX.md
- control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__READY.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION.md
- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md
- control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md (append-only note)

## Constraints carried into active

- Verification only: one dry-run of the V1-3 request, both regression suites, hashes around each step.
- No real Hermes/LLM call, no `tasks/pending/` card, no dispatch, no receipt emitted by dry-run.
- `control_plane/task_dispatcher.py` and the historical V1-3 receipt must remain byte-identical.
- No existing bytecode cache deleted; any new pycache artifact is listed separately in the receipt.

## Expected receipt path

- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md
