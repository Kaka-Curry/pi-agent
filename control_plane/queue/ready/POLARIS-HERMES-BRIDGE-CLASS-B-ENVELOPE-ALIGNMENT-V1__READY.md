# READY Queue Item

- Task ID: POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1
- Queue state: READY
- Created at: 2026-09-24T19:25:00+0800
- Queue class: Class-B / PROPOSAL_ONLY, bridge envelope alignment limited to this card
- Prepared from: control_plane/queue/inbox/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__INBOX.md

## Requested objective

Make the implemented admission-control envelope agree with the amended Class-B queue dispatch policy: a
Class-B `READ_ONLY` / `PROPOSAL_ONLY` request is admissible when every authorized path lies inside the
enumerated non-business repository envelope (`control_plane/`, `tests/`, `docs/`), with protected domains
still categorically forbidden and the Class-B ceiling, expiry, duplicate-task protection, receipt
requirements, dispatcher validation, single-card dispatch and `awaiting_approval` stop all unchanged.

## Authorized scope

- `control_plane/` for the bridge constant, the scope check name, the queue records, the active record and the receipt
- `tests/` for the one suite that encodes the envelope, including its new positive and negative coverage

No other directory is reachable: `docs/` is admitted by the aligned envelope, but this card writes nothing
there.

## Approval ceiling

- B

## Declared target set

- control_plane/hermes_dispatcher_bridge.py
- tests/test_hermes_dispatcher_bridge.py
- control_plane/receipts/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__RECEIPT.md
- control_plane/queue/inbox/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__INBOX.md
- control_plane/queue/ready/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__READY.md
- control_plane/active/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1.md

## Non-goals

- No change to `control_plane/task_dispatcher.py` (must remain byte-identical).
- No widening of the envelope beyond `control_plane/`, `tests/`, `docs/`; no new EXECUTION_AUTHORIZED mode.
- No weakening of the protected-domain list, including the PI Agent authoritative portfolio records.
- No change to any file outside the declared target set, and no change to existing queue, ready, active,
  task, receipt or runtime records.
- No real Hermes session and no model call; `/bin/echo` or a stub only.
- No business-state mutation (holdings, trading, scoring, scheduling, publish policy).

## Stop conditions

- Any write outside the declared target set.
- Any approval escalation above B, or any wording that would reach beyond `control_plane/`, `tests/`, `docs/`.
- Any weakening of the protected-domain list.
- Any step that would require modifying `control_plane/task_dispatcher.py`.
- Any required proof that cannot be produced inside the authorized scope.

## Expected receipt path

- control_plane/receipts/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__RECEIPT.md

## Gate note

- This card closes the divergence recorded by the preceding policy card: the policy text is not read by code,
  the rule lives in `control_plane/hermes_dispatcher_bridge.py` (`_path_shape_violation`), and only the bridge
  decides admission. The alignment therefore changes the enforcement point itself, and the pre-change
  behaviour is preserved as a byte-verified pre-image so the before/after outcome is reproducible rather than
  asserted.
