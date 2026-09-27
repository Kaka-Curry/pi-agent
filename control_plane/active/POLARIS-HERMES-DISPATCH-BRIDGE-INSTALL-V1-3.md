# Active Task — POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3

- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3
- Status: AWAITING_APPROVAL (installation artifacts delivered; one governance question open)
- Requested by: Kaka
- Assigned agent: Hermes
- Approval class: B
- Execution mode: PROPOSAL_ONLY
- Execution authorization: false for the bridge's own dispatch path; Kaka's explicit one-time
  authorization covers only the file set declared below
- Authorized at: 2026-09-24T18:52:00+08:00
- Expires at: 2026-10-01T23:59:59+08:00

## Objective

Install `control_plane/hermes_dispatcher_bridge.py`, its two JSON-Schema contracts, its test suite and its
operator documentation, so that future Class-B control-plane tasks can be handed from the controller to
Hermes through the existing queue -> ready -> active -> task card -> dispatch chain without a fresh user
approval for each routine handoff.

## Authorized write scope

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

- No modification of `control_plane/task_dispatcher.py` (byte-identical requirement).
- No new EXECUTION_AUTHORIZED mode, no weakened dispatcher validation, no change to Hermes safety flags.
- No real Hermes session or model call during installation or tests.
- No holdings, trading, scoring-math, production-scheduling or publish-policy change.
- No modification of existing queue, active, task, receipt or runtime records.

## Bridge envelope (what this installation does and does not authorize)

- The bridge converts one controller-authorized queue request into exactly one conformant dispatcher task
  card and dispatches only that card through `task_dispatcher.dispatch_card()`.
- The bridge never calls `task_dispatcher.dispatch_pending()` and never sweeps the pending queue.
- Cards are restricted to `READ_ONLY` / `PROPOSAL_ONLY` with `execution_authorized: false` and the five
  house prohibited domains.
- The bridge holds no authority of its own: without a controller authorization record that names this task
  id, resolves under `active/` or `queue/ready/`, and carries acceptance, rollback and expiry, the request
  is refused before any card exists.
- The bridge grants no trading, portfolio, scoring, scheduling or publish authority, and it does not
  promote itself to controller/orchestrator.

## Stop conditions

- Any write outside the authorized scope above.
- Any change required to `control_plane/task_dispatcher.py`.
- Any real Hermes/LLM invocation.
- Any contradiction between the existing queue/active/runtime contract and the required bridge flow.

## Open governance question

`control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` dispatch gate condition 1 requires the scope of a
dispatchable task to be fully inside `control_plane/`. The bridge implements that rule as admission control,
so a request whose declared scope includes repository-level paths (`tests/`, `docs/`) is refused with
`scope.inside_control_plane` before any card is created. This installation task's own authorized scope
includes both of those paths. The controller has to decide whether (a) the bridge stays control_plane-only
and repository-level work keeps requiring a direct one-time authorization, or (b) the dispatch policy is
amended to enumerate an approved non-business repository envelope (for example `tests/`, `docs/`) that the
bridge may admit for Class-B PROPOSAL_ONLY tasks. Until that decision exists, this installation task stays
AWAITING_APPROVAL.

## Expected receipt path

- control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md

## Next action

- Controller decision on the open governance question above, then close or re-open this active record.

---

## Revalidation note (appended 2026-09-24T20:12:41+08:00 by POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION; every line above this block is preserved unaltered)

- **Current governance state: READY_FOR_CONTROLLER_CLOSEOUT.** This supersedes the AWAITING_APPROVAL status
  recorded on line 4, which is retained above as the historical record. The controller closes this card; Hermes
  does not.
- **The historical scope-gate blocker has been resolved by `POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1`.**
  The bridge admission gate no longer restricts task scope to `control_plane/` alone: the check
  `scope.inside_control_plane` was replaced by `scope.inside_class_b_envelope` over the three roots
  `control_plane/`, `tests/`, `docs/`, matching dispatch-gate condition 1 of
  `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` as amended by `POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1`.
- **Re-run of this card's own inbox request on 2026-09-24T20:11:31+08:00** (bridge 1.3.0, `--dry-run`,
  `--hermes-bin /bin/echo`, `--control-plane-root control_plane`): `dry_run_ready`, `decision=DISPATCH`,
  21 gate checks, 0 failures, exit 5. No `tests/` or `docs/` scope failure. `stage_only=false`, no card written to
  `tasks/pending/`, nothing dispatched, no receipt emitted, and the `control_plane` tree byte-identical before and
  after (178 files).
- **Regression suites:** `tests/test_hermes_dispatcher_bridge.py` 57 passed and
  `tests/test_control_plane_state_machine.py` 35 passed (python3 3.14.3, pytest 9.0.2), exit 0 both, no real
  Hermes or model call.
- **`control_plane/task_dispatcher.py` is byte-identical before and after**
  (sha256 `3d72543ceafbeaeb340f5f436395105eb4d75cb37709e10b52c8e0f8c00f65d8`).
- **The historical installation receipt was not moved, rewritten, deleted or altered**
  (`control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md`, sha256
  `3699ba4c31e9e3eb8f9ad361aa16ffd8d07f523aaf06a49868a0910385b97681` before and after).
- **This appended note is the only mutation to an existing source-of-record file in the closeout.** The
  installation's delivered artifacts are untouched *by this revalidation*; the bridge and its test suite were
  changed earlier only by `POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1` under separate authorization.
- **Evidence:** `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md`.

---

## Closeout block (appended 2026-09-24T20:17:26+08:00 under POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT; every line above is historical text, preserved unaltered)

- **Current status: COMPLETED / CLOSED.**
- **Closeout authority: Kaka controller decision** (Class-B card `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT`,
  `Authorization: Kaka *** approval`, received 2026-09-24T20:16:53+08:00).
- **Closeout basis: `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION`.**
- **Revalidation result: `dry_run_ready`, `decision=DISPATCH`, 21 checks, 0 failures** (run 2026-09-24T20:11:31+08:00,
  bridge 1.3.0, `--dry-run`, `--hermes-bin /bin/echo`, exit 5).
- **Scope gate: `scope.inside_class_b_envelope` passed for `control_plane/`, `tests/`, `docs/`** — the declared
  path set of this card's own request stays inside the Class-B scope envelope.
- **No real Hermes/LLM invocation, no pending task creation, and no task dispatch occurred** — during the
  revalidation or during this closeout; `tasks/pending/` holds 0 files and no dispatcher run was issued.
- **The historical installation receipt and the revalidation receipt remain unchanged:**
  `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md`
  sha256 `3699ba4c31e9e3eb8f9ad361aa16ffd8d07f523aaf06a49868a0910385b97681`, and
  `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md`
  sha256 `8253ded684942121c57fe719df2a4c3b37d858729b71dc898043a30556ae0fc7` — both byte-identical before and
  after this closeout.
- **This closeout authorizes no trading, holdings, scoring, production-scheduling, publish-policy, PI Agent or
  production-execution action.** It grants nothing, extends nothing, and changes no artifact hash of the
  installation itself.
- **Closeout evidence:** `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-FINAL-CLOSEOUT__RECEIPT.md`
  (before/after hashes, append-only prefix proof, exact write scope, zero-dispatch proof).
- This block is appended only: it is the sole change to this file, and the file's pre-closeout bytes
  (6,649 bytes, sha256 `34744a80a0747e1b112c5aec0f70e5483a97568c9f7986314cef5b58c670b4a5`) remain an exact prefix
  of the final file. Any future work on the bridge requires a new controller card.
