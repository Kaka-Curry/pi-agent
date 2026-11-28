# Active Task - POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1

- Task ID: POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1
- Status: AWAITING_CONTROLLER_REVIEW (bridge and test alignment implemented, suites green, evidence recorded)
- Requested by: Kaka
- Assigned agent: Hermes
- Approval class: B
- Execution mode: PROPOSAL_ONLY
- Execution authorization: false *** the code alignment only; Kaka's explicit authorization covers only the
  six paths declared below
- Authorized at: 2026-09-24T19:25:00+08:00
- Expires at: 2026-10-01T23:59:59+08:00

## Objective

Replace the single hard-coded admission root `control_plane/` in `control_plane/hermes_dispatcher_bridge.py`
with the enumerated non-business repository envelope `control_plane/`, `tests/`, `docs/`, rename the scope
check to `scope.inside_class_b_envelope`, and update the one existing test assertion that encodes the old
envelope plus add positive coverage for the two newly admitted roots, so that the implemented gate agrees
with the amended Class-B queue dispatch policy without widening admission beyond those three roots and
without weakening the protected-domain restrictions.

## Authorized write scope

- modify: control_plane/hermes_dispatcher_bridge.py
- modify: tests/test_hermes_dispatcher_bridge.py
- create: control_plane/receipts/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__RECEIPT.md
- create: control_plane/queue/inbox/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__INBOX.md
- create: control_plane/queue/ready/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__READY.md
- create: control_plane/active/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1.md

## Non-goals

- No modification of `control_plane/task_dispatcher.py` (byte-identical requirement).
- No widening of the envelope beyond the three enumerated roots; no repository root, no parent, no home
  directory, no absolute paths, no traversal, no additional top-level directory.
- No new EXECUTION_AUTHORIZED mode, no weakened dispatcher validation, no change to Hermes safety flags.
- No real Hermes session or model call; `/bin/echo` or a stub only.
- No holdings, trading, scoring-math, production-scheduling or publish-policy change.
- No modification of existing queue, ready, active, task, receipt or runtime records.

## Envelope semantics recorded by the alignment

- Admissible for Class-B `READ_ONLY` / `PROPOSAL_ONLY` requests: paths under `control_plane/`, `tests/`,
  `docs/` only. Anything else is refused before any agent invocation.
- Protected domains stay categorically forbidden even under a permitted top-level directory: holdings,
  trading, scoring_math, production_scheduling, publish_policy, PI Agent authoritative portfolio records.
- Unchanged: explicit controller/orchestrator authorization, expiry, duplicate-task protection, receipts,
  dispatcher validation, single-card dispatch, and `awaiting_approval` for any unresolved governance conflict.
- `tests/` and `docs/` are repository support artifacts only; no business-domain authorization follows.

## Evidence of the alignment

- The pre-change bridge is preserved outside the repository as a byte-verified image
  (`/Users/kaka/.hermes/cache/scratch/preimage/hermes_dispatcher_bridge.py`, sha256
  `6fd6f1a011c9eee679e107605e8ec25c65fc30dd3c90a1d4fd6fd44482844d48`), so the before/after gate outcome is
  reproducible: the `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3` request is refused with four
  `scope.inside_control_plane` failures under the pre-change image and admitted with zero failures under the
  aligned bridge, on the same request and the same control-plane root, with the control-plane tree unchanged
  in both runs.
- Both existing suites pass: `tests/test_hermes_dispatcher_bridge.py` and
  `tests/test_control_plane_state_machine.py`.
- `control_plane/task_dispatcher.py` is byte-identical before and after.

## Stop conditions

- Any write outside the authorized scope above.
- Any alignment wording that would permit a path beyond `control_plane/`, `tests/`, `docs/`.
- Any weakening of the protected-domain list or authorization to run EXECUTION_AUTHORIZED tasks.
- Any change required to `control_plane/task_dispatcher.py`.
- Any real Hermes/LLM invocation.

## Open governance item

The policy text and the implemented gate now agree on the envelope, but the policy `.md` is still not read by
code: the enforcement point remains the constant and check in
`control_plane/hermes_dispatcher_bridge.py`. Two follow-ups stay with the controller: (1) the V1-3 installation
task can now clear its scope gate and should be re-evaluated for `awaiting_approval` release on its own merits,
and (2) a durable convention is still missing that keeps the policy text and the bridge constant from drifting
apart again, since neither is generated from the other.

## Expected receipt path

- control_plane/receipts/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__RECEIPT.md

## Next action

- Controller review of the receipt: confirm the aligned envelope is the intended rule, then decide whether to
  release the V1-3 installation task and whether to require a single-source-of-truth mechanism for the
  envelope constant.
