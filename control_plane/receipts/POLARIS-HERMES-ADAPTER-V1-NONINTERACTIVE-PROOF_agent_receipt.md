# Agent receipt — POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF

- task_id: `POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF`
- status: awaiting_approval
- status_authority: `hermes.agent_receipt` (self-declared; the dispatcher remains the archive authority)
- status_reason: the invoked execution constraints forbid the file changes the acceptance criteria require, so the deliverable cannot be produced in this invocation.
- executed_at: 2026-09-27 (CST); dispatcher claim recorded on the card at 2026-09-27T12:33:11+08:00
- execution_agent: Hermes (live dispatch, card currently in `control_plane/tasks/running/`)
- evidence_basis: read-only file inspection only. No shell, test-runner or execution tool was exposed to this invocation, so no command was executed and no test suite was re-run (see Limitation L1).

## 1. Decision, and why this is not `completed`

The dispatcher-injected prompt for this card carries non-negotiable constraints (verbatim, from `control_plane/task_dispatcher.py:592-597`):

- "Do not modify source code, schedules, configuration, production outputs, holdings, trading, scoring, or publish policy."
- "You may inspect declared inputs and write only the receipt below."
- "If any requirement conflicts with these constraints, stop and use status awaiting_approval."

The card's own acceptance criteria 1-4 require changing executable source and its test file:

- acceptance 1 and 2 require new behaviour in `control_plane/runtime/polaris_executor_adapters.py` (today `poll_status`/`fetch_result` return a constant `unavailable` stub, lines 54-57);
- acceptance 1 and 2 require the adapter contract to grow the new result states, i.e. a change to `control_plane/contracts/polaris_executor_adapter_contract_v0.json` (currently 7 status values, no `stale_or_ambiguous`/`missing` distinctions);
- acceptance 4 requires new tests in `tests/test_polaris_executor_adapters.py`.

That is a direct conflict between the target list / acceptance criteria and the constraints the same card was dispatched under. Per the last bullet above, the run stops here and reports `awaiting_approval` instead of modifying `control_plane/runtime/`, `control_plane/contracts/` or `tests/`. Nothing was implemented, stubbed or pre-staged.

## 2. Files read

- `control_plane/tasks/running/POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF.json` (authoritative on-disk card; card status `running`, authority `dispatcher.dispatch`)
- `control_plane/tasks/executing/POLARIS-P1-EXECUTOR-ADAPTERS-V0.json` (declared dependency)
- `control_plane/receipts/POLARIS-P1-EXECUTOR-ADAPTERS-V0_dispatcher_receipt.md` (dependency dispatch outcome)
- `control_plane/runtime/polaris_executor_adapters.py` (v0 adapter implementation, 62 lines)
- `control_plane/contracts/polaris_executor_adapter_contract_v0.json`
- `tests/test_polaris_executor_adapters.py`
- `control_plane/hermes_dispatcher_bridge.py`
- `control_plane/task_dispatcher.py`
- `control_plane/runtime/poll_dashboard_health.py` (only in-repo `os.kill` site, checked to characterise cancellation)
- directory listings of `control_plane/tasks/` (all lanes) and `control_plane/receipts/`; existence probes for the adapter/policy/queue/state-machine/bridge test modules
- no other file was opened; no file under a protected domain was opened or touched.

## 3. Files written

- `control_plane/receipts/POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF_agent_receipt.md` (this file), and nothing else.

## 4. Findings — blockers (why the card cannot execute as written)

F1. Declared dependency is not terminal. `depends_on: ["POLARIS-P1-EXECUTOR-ADAPTERS-V0"]`, but that card sits in `control_plane/tasks/executing/` and its dispatcher receipt records `awaiting_approval` (2026-09-27T12:19:19, authority `dispatcher.validation`, detail "prohibited_domains must include all protected production domains"), later re-promoted to `executing` by a manual authority. The adapter surface this task is supposed to extend is therefore still owned by an open card, and v0's `unavailable` stubs are pinned by tests (`tests/test_polaris_executor_adapters.py:47-52` and `:76-82`) — a v1 rewrite necessarily rewrites assertions of an unfinished dependency.

F2. Dependency gating is not enforced anywhere. `task_dispatcher.validate()` (`control_plane/task_dispatcher.py:566-582`) checks only `task_mode`, `execution_authorized`, `prohibited_domains`, `task_id` and `objective`; `depends_on` is never read, and the bridge does not check it either. This card was dispatched to live Hermes while its dependency was still `executing`.

F3. The card is internally contradictory. `non_goals[0]` states "Do not dispatch a live Hermes task", yet the card was dispatched and this receipt exists because a live Hermes invocation is what produced it; `targets[3]` is the dispatcher receipt, which only a dispatch can create. The card also declares `execution_authorized: true` with `targets` consisting of source and test files, while the dispatcher's fixed prompt template tells the agent it may not modify source code. Any `EXECUTION_AUTHORIZED` card whose targets are real files is therefore structurally unsatisfiable under this dispatcher.

F4. Card-shape defects relative to the bridge contract. The on-disk card has no `approval_class`, although `hermes_dispatcher_bridge.CARD_REQUIRED_KEYS` (`control_plane/hermes_dispatcher_bridge.py:113-138`) requires it, and its `receipt_path` points at `..._dispatcher_receipt.md` instead of the conventional `..._agent_receipt.md` used by `ControlPlanePaths.agent_receipt` (`control_plane/task_dispatcher.py:148-149`). The card was evidently hand-authored rather than bridge-generated. This matters directly to acceptance 1/2: a v1 implementation must not trust the card's `receipt_path` field as the agent-receipt location.

## 5. Findings — the substantive question (can Hermes support non-interactive poll_status / fetch_result / cancel?)

Read-only evidence about the only Hermes dispatch path that exists:

F5. Dispatch is synchronous and blocking, with no handle returned. `dispatch_card()` builds `[hermes, "-z", <prompt>, "-t", "file", "--safe-mode", "--in", <workdir>]` and runs it with `subprocess.run(..., timeout=timeout)` (`control_plane/task_dispatcher.py:666-683`). No run id, job token, pid or queue handle is produced for the control plane. There is no job registry, no status endpoint, no result endpoint, and no cancel/kill path for a Hermes run anywhere in `control_plane/`.

F6. Cancellation does not exist as a channel. A repo-wide search for cancel/abort/terminate/kill across `control_plane/**/*.py` returns only the v0 adapter stubs themselves and `runtime/poll_dashboard_health.py:282,287`, which SIGTERM/SIGKILLs the *dashboard health poller it started itself* — a process supervisor for `polaris_dashboard.py`, not task cancellation, and it produces no Hermes-side acknowledgement. The only control the plane has over a running Hermes task is the 900 s `subprocess.run` timeout, after which the dispatcher records a mechanical failure. Consequently acceptance 3's honest answer is `unavailable` (with `awaiting_approval` reachable only as a control-plane intent record), and any receipt claiming a live Hermes stop would be unfounded — matching the card's own `stop_conditions[2]`.

F7. `poll_status`/`fetch_result` are achievable only as read-only reconstruction from file evidence, and the evidence set is well defined:
  - task-card lane: `control_plane/tasks/{pending,running,completed,awaiting_approval,failed}/<TASK-ID>.json`;
  - card fields `status`, `status_authority`, `status_reason`, `status_updated_at`, `status_history`, written atomically by `sync_card_status` (`control_plane/task_dispatcher.py:430-461`) — this gives real provenance for a normalized state instead of a guess;
  - agent receipt `control_plane/receipts/<TASK-ID>_agent_receipt.md`, parsed by `parse_receipt_status()` (`task_dispatcher.py:271-325`), which already distinguishes missing / unknown / conflict / declared;
  - dispatcher receipt `control_plane/receipts/<TASK-ID>_dispatcher_receipt.md` (`render_dispatcher_receipt`, `task_dispatcher.py:464-493`) and its `.log`.
  Recoverable stale/ambiguous distinctions that exist today: card status vs lane mismatch (e.g. a card whose JSON says one state while it sits in another lane), missing agent receipt, receipt declaring two canonical states at once (`parse_receipt_status` returns `conflict`), and pending-card-with-stale-receipt, which the bridge already refuses to dispatch over (`hermes_dispatcher_bridge.py:612-629`). Note that the same parser deliberately ignores fenced code blocks and only accepts a key literally named `status`, so a v1 poll must reuse it rather than re-implement status matching.

F8. Consequence for the change set: a v1 `poll_status`/`fetch_result`/`cancel` must keep `cancel` fail-closed (`unavailable` or `awaiting_approval`, never a claimed stop), must carry provenance (card path + lane + authority + receipt path), and must preserve v0's explicit-unavailability guarantees or replace its tests deliberately — i.e. it belongs to the dependency card's closeout, not to a card that is forbidden from touching source.

## 6. Acceptance-criteria mapping (as of this invocation)

- acceptance 1 (normalized poll state from lane/status + receipts): not implemented; blocked by the constraint conflict in §1.
- acceptance 2 (structured fetch_result with explicit missing/unavailable): not implemented; same blocker.
- acceptance 3 (cancel = control-plane intent only, no false stop): answerable today as `unavailable` — there is no non-interactive Hermes cancellation channel (F6) — but the code change is blocked.
- acceptance 4 (automated tests for all three operations): not written; forbidden by the same constraint.
- acceptance 5 (full adapter/policy-engine/queue-runner/state-machine regression suite passes): not verified. Limitation L1 applies — no execution tool was available, so no suite was run.
- acceptance 6 (receipt with scope, evidence, limitations, changed files, test result, protected-domain assertion): satisfied by this file, with the test-result item recorded as not-run rather than asserted.

Limitations: L1 — no shell/test-runner in this invocation, so nothing was executed and the four regression modules (`tests/test_polaris_executor_adapters.py`, `tests/test_polaris_policy_engine.py`, `tests/test_polaris_queue_runner.py`, `tests/test_control_plane_state_machine.py`) were evidenced by inspection only. L2 — findings about lane/state are a snapshot of this moment; the dispatcher will move this card after this receipt is read. L3 — no preimage hashes are recorded because no file was changed by this task (rollback is a no-op: delete this receipt).

## 7. Requested next step

Because the dispatcher's prompt template blocks every source-changing card (§1, F3), this card needs either (a) an explicit, separately authorized grant that overrides the "may inspect declared inputs and write only the receipt" constraint for the three declared targets — with the dependency `POLARIS-P1-EXECUTOR-ADAPTERS-V0` closed first — or (b) re-scoping this card to a proposal artifact that lands outside source files. A dispatcher prompt template fix is itself a change to `task_dispatcher.py`, which this card explicitly forbids, so it must be raised separately by the controller.

## 8. Protected-domain assertion

No protected domain was modified. `holdings`, `trading`, `scoring_math`, `production_scheduling` and `publish_policy` were not read, written, invoked or altered in any form by this task; no trading, apply, deploy, publish or scheduling command was run; no external service, permission, credential or production output was touched. The only write performed is the single receipt file listed in §3, inside `control_plane/receipts/`.
