# Active Task — POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1

- Task ID: POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1
- Status: COMPLETED
- Requested by: Kaka
- Assigned agent: Hermes
- Approval class: B
- Execution mode: PROPOSAL_ONLY
- Execution authorization: false *** the policy text only; Kaka's explicit authorization covers only the file
  set declared below
- Authorized at: 2026-09-24T19:10:00+08:00
- Expires at: 2026-10-01T23:59:59+08:00

## Objective

Amend `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` so that a task is admissible when every
authorized path lies inside the enumerated non-business repository envelope (`control_plane/`, `tests/`,
`docs/`), replacing the former condition "Scope is fully inside `control_plane/`", without weakening the
protected-domain restrictions or the Class-B ceiling.

## Authorized write scope

- modify: control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md
- create: control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md
- create: control_plane/queue/inbox/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__INBOX.md
- create: control_plane/queue/ready/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__READY.md
- create: control_plane/active/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1.md

## Non-goals

- No modification of `control_plane/task_dispatcher.py` (byte-identical requirement).
- No modification of `control_plane/hermes_dispatcher_bridge.py` or of any test file.
- No new EXECUTION_AUTHORIZED mode, no weakened dispatcher validation, no change to Hermes safety flags.
- No real Hermes session or model call; `/bin/echo` or a stub only.
- No holdings, trading, scoring-math, production-scheduling or publish-policy change.
- No modification of existing queue, active, task, receipt or runtime records.

## Envelope semantics recorded by the amendment

- Admissible for Class-B `READ_ONLY` / `PROPOSAL_ONLY` requests: paths under `control_plane/`, `tests/`,
  `docs/` only. Anything else is refused.
- Protected domains stay categorically forbidden even under a permitted top-level directory: holdings,
  trading, scoring_math, production_scheduling, publish_policy, PI Agent authoritative portfolio records.
- Unchanged: explicit controller/orchestrator authorization, expiry, duplicate-task protection, receipts,
  dispatcher validation, single-card dispatch, and `awaiting_approval` for any unresolved governance conflict.
- `tests/` and `docs/` are repository support artifacts only; no business-domain authorization follows.

## Stop conditions

- Any write outside the authorized scope above.
- Any amendment wording that would permit a path beyond `control_plane/`, `tests/`, `docs/`.
- Any weakening of the protected-domain list or authorization to run EXECUTION_AUTHORIZED tasks.
- Any change required to `control_plane/task_dispatcher.py` or to the bridge.
- Any real Hermes/LLM invocation.

## Open governance item

The amended policy is the contract, but admission control is implemented in
`control_plane/hermes_dispatcher_bridge.py` (`_path_shape_violation`, line 376, check name
`scope.inside_control_plane`). No code reads the policy `.md`. Measured consequence: the existing
`POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3` request is still refused with four
`scope.inside_control_plane` failures in dry-run after the amendment, so the card's acceptance criterion 5
cannot be met inside this card's write scope. Closing the gap requires a separate authorization covering the
bridge's envelope constant, its scope check name and the single test assertion that encodes the old envelope
(see the receipt's "Remaining change" section). Until the controller authorizes that follow-up, this task and
the V1-3 installation task stay AWAITING_APPROVAL.

## Expected receipt path

- control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md

## Next action

- Controller decision: authorize a Class-B follow-up card amending the bridge's envelope constant and the one
  test assertion that encodes the pre-amendment rule, then re-run the V1-3 request through the gate.
- Route status: ARCHIVED
