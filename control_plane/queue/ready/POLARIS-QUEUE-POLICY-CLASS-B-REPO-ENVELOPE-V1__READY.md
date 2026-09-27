# READY Queue Item

- Task ID: POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1
- Queue state: READY
- Created at: 2026-09-24T19:10:00+0800
- Queue class: Class-B / PROPOSAL_ONLY, policy amendment limited to this card
- Prepared from: control_plane/queue/inbox/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__INBOX.md

## Requested objective

Amend the Class-B queue dispatch policy so that a task is admissible when every authorized path lies inside
the explicitly enumerated non-business repository envelope (`control_plane/`, `tests/`, `docs/`), while the
protected domains stay categorically forbidden and the Class-B ceiling, expiry checks, duplicate-task
protection, receipt requirements, dispatcher validation, single-card dispatch rules and `awaiting_approval`
stop behavior all remain in force.

## Authorized scope

- control_plane/ for the policy text, the queue records, the active record and the receipt

The amendment *describes* an envelope that also covers `tests/` and `docs/`; it does not itself authorize a
write in either directory for this card.

## Approval ceiling

- B

## Declared target set

- control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md
- control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md
- control_plane/queue/inbox/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__INBOX.md
- control_plane/queue/ready/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__READY.md
- control_plane/active/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1.md

## Non-goals

- No change to `control_plane/task_dispatcher.py` or `control_plane/hermes_dispatcher_bridge.py`.
- No change to any test file, no new EXECUTION_AUTHORIZED mode, no weakened protected-domain control.
- No real Hermes session and no model call; `/bin/echo` or a stub only.
- No business-state mutation (holdings, trading, scoring, scheduling, publish policy).
- No change to existing queue, active, task, receipt or runtime records.

## Stop conditions

- Any write outside the declared target set.
- Any approval escalation above B, or any wording that would reach beyond `control_plane/`, `tests/`, `docs/`.
- Any weakening of the protected-domain list.
- Any step that would require modifying `control_plane/task_dispatcher.py` or the bridge.
- Any required proof that cannot be produced inside the authorized scope.

## Expected receipt path

- control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md

## Gate note

- The gate that enforces this policy is implemented in code
  (`control_plane/hermes_dispatcher_bridge.py`, `_path_shape_violation`), not read from this policy text. The
  amendment therefore changes the contract but not the implemented admission behavior. This divergence is
  measured and recorded in the receipt; it is the reason this card cannot close as `completed`.
