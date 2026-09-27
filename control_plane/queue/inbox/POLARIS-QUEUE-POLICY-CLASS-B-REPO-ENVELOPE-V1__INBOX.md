# Queue Item

- Task ID: POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1
- Status: INBOX
- Requested by: Kaka
- Requested at: 2026-09-24T19:10:00+08:00
- Assigned agent: Hermes
- Approval class: B
- Queue class: Class-B / PROPOSAL_ONLY (policy amendment limited to this card)
- Priority: not assigned

## Objective

Amend the Class-B queue dispatch policy `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` so that a task
is admissible when every authorized path lies inside the explicitly enumerated non-business repository
envelope — `control_plane/`, `tests/`, `docs/` — replacing the former condition "Scope is fully inside
`control_plane/`". Narrow policy alignment only: it creates no repository-wide write permission, and it does
not alter the protected-domain restrictions. Deliverable set is fixed by the controller task card
`POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1` dated 2026-09-24.

## Declared target set

- control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md
- control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md
- control_plane/queue/inbox/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__INBOX.md
- control_plane/queue/ready/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__READY.md
- control_plane/active/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1.md

## Authorized write scope (allowed_paths)

- control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md
- control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md
- control_plane/queue/inbox/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__INBOX.md
- control_plane/queue/ready/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__READY.md
- control_plane/active/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1.md

The first path above is modified in place; the other four are created. No other file may be created, modified,
moved, renamed, or deleted.

## Non-goals

- No change to `control_plane/task_dispatcher.py` (must remain byte-identical).
- No change to `control_plane/hermes_dispatcher_bridge.py` (outside this card's write scope).
- No change to any test file, including `tests/test_hermes_dispatcher_bridge.py`.
- No weakening of protected-domain controls, no new EXECUTION_AUTHORIZED mode.
- No real Hermes session and no model call; `/bin/echo` or a stub only.
- No business-state mutation (holdings, trading, scoring mathematics, production scheduling, publish policy).
- No modification of existing queue, active, task or receipt records.

## Stop conditions

- The amendment would need to permit a path beyond `control_plane/`, `tests/`, `docs/`.
- The amendment would weaken protected-domain controls.
- The amendment would enable EXECUTION_AUTHORIZED tasks.
- The bridge needs a dispatcher change to honor the policy.
- Any required proof cannot be produced within the authorized scope.

## Expected receipt path

- control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md

## Controller authorization

```json
{
  "controller_id": "Polaris / PIT-CORE controller",
  "authorized_by": "Kaka",
  "authorization_ref": "control_plane/active/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1.md",
  "authorized_at": "2026-09-24T19:10:00+08:00",
  "approval_class": "B",
  "task_mode": "PROPOSAL_ONLY",
  "execution_authorized": false,
  "execution_agent": "Hermes",
  "acceptance": "Policy text carries the exact allowlist control_plane/, tests/, docs/; protected domains stay explicitly excluded; both existing suites pass; a non-allowlisted path and a protected-domain path are refused before any agent invocation; task_dispatcher.py byte-identical before and after; no real Hermes/LLM invocation; house-format receipt with hashes, tests, scope proof and policy diff.",
  "rollback": "Restore control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md from control_plane/backups/20260923-185328__POLARIS-BASELINE/queue/POLARIS_QUEUE_DISPATCH_POLICY.md (sha256 aa38fa50bbe1a70d82233630567a6333ad602ab4202224f00cc3275a5cb2301c) and delete the four files this card creates (queue/inbox, queue/ready, active, receipts). No other file is touched, so removal is a clean revert.",
  "expires_at": "2026-10-01T23:59:59+08:00"
}
```

## Notes for the gate

- Every path this request declares lies inside `control_plane/`, so the request is admissible under both the
  amended policy and the pre-amendment rule that the bridge still implements.
- The amended text is the contract for *other* task requests. The gate that enforces it is implemented in
  `control_plane/hermes_dispatcher_bridge.py`, which this card may not modify: acceptance criterion 5 (the
  existing V1-3 request must pass the scope gate) therefore cannot be produced within the authorized scope.
  That reading is verified by measurement in the receipt and left open for the controller rather than resolved
  by narrowing the amendment.
