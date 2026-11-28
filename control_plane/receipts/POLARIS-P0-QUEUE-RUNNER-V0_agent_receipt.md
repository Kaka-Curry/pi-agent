# Agent receipt — POLARIS-P0-QUEUE-RUNNER-V0

- task_id: `POLARIS-P0-QUEUE-RUNNER-V0`
- status: awaiting_approval
- agent: Hermes (control-plane audit / ops-repair role)
- receipt_written_at: 2026-09-27 (session-local, Asia/Shanghai)
- files_written: 1 (this receipt only)

## Why approval is required rather than completion

The task card's required deliverables ("Runner entrypoint and lifecycle contract",
"Atomic lock and state-transition mechanism", ... implementation/validation receipt)
can only be satisfied by authoring new source files under `control_plane/runtime/`
(e.g. a queue-runner module) and `tests/`. The non-negotiable constraints attached to
this dispatch state the opposite: do not modify source code, do not run
apply/deploy/publish/scheduling commands, and "you may inspect declared inputs and
write only the receipt below". Those two instructions are in direct conflict, and the
same constraint block resolves the conflict explicitly: stop and report
awaiting_approval. That is what this receipt does — no runner code was authored, no
queue was executed, and no dispatch was performed.

Two independent blockers reinforce the same outcome, both grounded in files that
were actually read:

1. Declared dependency is not satisfied. `depends_on` = `POLARIS-P0-POLICY-ENGINE-V0`.
   That card is on disk at `control_plane/tasks/executing/POLARIS-P0-POLICY-ENGINE-V0.json`
   with `status` = `executing` and a `status_history` whose last entry is
   `authority: kaka.execution_authorization`. It is not in a terminal or verified-complete
   state, and no agent receipt exists for it (only
   `control_plane/receipts/POLARIS-P0-POLICY-ENGINE-V0_dispatcher_receipt.md`, which
   still records its last mechanical verdict as awaiting_approval). Its evaluator
   module `control_plane/runtime/polaris_policy_engine.py` exists and exports
   `evaluate_task(task, policy)`, but the interface is un-frozen by any
   completion/closeout evidence. Building a runner against an unclosed dependency
   would hard-code an unverified contract.
2. The last mechanical verdict for THIS task is still the pre-execution one. The
   authoritative envelope supplied with this dispatch says status `pending` and
   `status_authority: kaka.execution_authorization`, while the on-disk card has moved to
   `control_plane/tasks/running/POLARIS-P0-QUEUE-RUNNER-V0.json` with status `running`,
   `status_authority: dispatcher.dispatch`. The dispatcher receipt on file
   (`POLARIS-P0-QUEUE-RUNNER-V0_dispatcher_receipt.md`) records
   awaiting_approval / `dispatcher.validation` / "prohibited_domains must include all
   protected production domains" and `dispatch_status_sync: not_attempted`. The pending
   state was restored by manual authority and the card was then claimed without a fresh
   dispatcher revalidation receipt, so dispatch eligibility has never been
   mechanically re-proven after the protected-domain repair.

## Files read

- `control_plane/tasks/running/POLARIS-P0-QUEUE-RUNNER-V0.json` (card on disk; status `running`)
- `control_plane/tasks/executing/POLARIS-P0-POLICY-ENGINE-V0.json` (predecessor; status `executing`)
- `control_plane/receipts/POLARIS-P0-QUEUE-RUNNER-V0_dispatcher_receipt.md`
- `control_plane/receipts/POLARIS-P0-POLICY-ENGINE-V0_dispatcher_receipt.md`
- `control_plane/contracts/task_lifecycle_contract.json`
- `control_plane/contracts/polaris_policy_decision_record_v0.json`
- `control_plane/policies/polaris_automation_policy_v0.json`
- `control_plane/runtime/polaris_policy_engine.py`
- `control_plane/task_dispatcher.py` (receipt-status parser ~L230-335, archive-decision ~L337-361, atomic status sync ~L431-434, dispatch paths ~L612-761)
- `control_plane/governance/QUEUE_LIFECYCLE_GOVERNANCE.md`
- `tests/test_polaris_policy_engine.py`
- Directory inventories of `control_plane/` (including `tasks/pending|running|executing|completed|awaiting_approval/`,
  `receipts/`, `contracts/`, `policies/`, `runtime/`) and of `tests/*polaris*`

## Files written

- `control_plane/receipts/POLARIS-P0-QUEUE-RUNNER-V0_agent_receipt.md` (this file)

No other file was created, edited, moved, or deleted.

## Findings

1. No queue-runner implementation exists anywhere in the repo. `control_plane/runtime/`
   contains `polaris_policy_engine.py`, `polaris_dashboard.py`, `polaris_desktop.py`,
   `queue_lifecycle_inventory.py`, `queue_lifecycle_metadata_correction.py`,
   `poll_dashboard_health.py` and validation probes — no runner, claim, lease, or
   dispatch-registry module, and no `tests/test_polaris_queue_runner*.py`.
2. The current dispatcher has no mutual-exclusion primitive. `task_dispatcher.py` claims
   work by `dispatch_pending()` walking `tasks/pending/*.json` in sorted order and calling
   `dispatch_card()` per card in a single process, with a subprocess timeout
   (`DEFAULT_TIMEOUT_SECONDS = 900`). The only atomic write it uses is the status sync
   (temp file + `os.replace`, L431-434). There is no lock file, lease, owner record, attempt
   counter, or stale-lock detection anywhere in the file (searched for
   lock/atomic/flock/O_EXCL/lease/retry/timeout/stale). Acceptance criteria 2 and 3
   ("cannot be dispatched twice while its lock is valid", "restart ... can identify stale
   locks safely") therefore require a new primitive, not a wiring change.
3. Lifecycle vocabulary is already drifted in the inputs. `task_lifecycle_contract.json`
   and `QUEUE_LIFECYCLE_GOVERNANCE.md` define canonical statuses
   pending / running / completed / awaiting_approval / failed and canonical directories
   of the same names, with `ready` and `inbox` explicitly non-durable derived views.
   `executing` is not canonical, yet three cards live under `control_plane/tasks/executing/`
   with `status` = `executing` (including this task's declared predecessor). A runner that
   scans "pending" and writes transitions must first be told how to treat `executing/`,
   otherwise it will either ignore its own dependency or invent a sixth bucket.
4. Directory/status drift already exists on this card: envelope says pending, disk card says
   running. Governance L104 makes explicit that receipts and history outrank directory
   placement; the runner's recovery logic must reconcile rather than trust placement.
5. `control_plane/events/` is declared in `allowed_paths` but does not exist on disk. The
   deliverable "structured dispatch and outcome receipt" implies an append-only outcome
   surface; its location, rotation, and schema are unset.
6. The policy gate's inputs are usable as-is for the runner: `evaluate_task` returns
   `decision` in {auto_execute, awaiting_approval, denied} with `executor_eligible` and
   `reason_codes`, matching `polaris_policy_decision_record_v0.json`'s required fields
   (task_id, policy_id, decision, reason_codes, evaluated_at, risk_class, executor_eligible).
   Note that `evaluate_task` silently ignores `risk_class` values absent from the policy
   (`unknown_risk_class` → denied) and treats `execution_authorized is not True` as
   awaiting_approval, so the runner can rely on `executor_eligible` alone as the
   executor-invocation gate.
7. Escalation is well-defined but unused: `unapproved_executor_escalation` in the policy's
   `stop_conditions` and `executor_escalation_required` in the evaluator have no runtime
   consumer today — the runner is the intended consumer.

## Proposal (design only — nothing implemented under the current constraints)

If the conflict is resolved by relaxing the write restriction to the card's declared
`allowed_paths`, the following minimal v0 satisfies the stated acceptance criteria. It stays
entirely inside control-plane scope: no holdings, trading, scoring, market-data, or
production workflow is read or written.

1. Entrypoint. `control_plane/runtime/polaris_queue_runner.py`, invoked
   `python control_plane/runtime/polaris_queue_runner.py --once [--dry-run] [--now <iso>]`.
   Pure control-plane: it only reads `control_plane/tasks/**`, `control_plane/policies/**`,
   `control_plane/contracts/**` and writes `control_plane/tasks/**`, `control_plane/events/**`,
   `control_plane/receipts/**`. No shell escape hatch; executors come from a declarative
   registry, never from free-form command strings in cards.
2. Scan and policy gate. Load `tasks/pending/*.json`, ignore `*.promoted` and non-card
   files, skip cards whose risk class is not A/B (C/D are routed by policy, never by the
   runner). Call `polaris_policy_engine.evaluate_task(card, policy)`. Branch strictly on
   `decision`: `denied` → record a decision event and transition the card per governance
   (pending → failed with `status_authority: runner.policy_gate`), executor never invoked;
   `awaiting_approval` → move to `tasks/awaiting_approval/` with history entry, executor
   never invoked; `auto_execute` and `executor_eligible is True` → claim.
3. Atomic lock and transition. Acquire `control_plane/runtime/locks/<task_id>.lock` with
   `os.open(..., O_CREAT | O_EXCL | O_WRONLY)`, writing
   `{task_id, owner_pid, owner_host, claimed_at, lease_expires_at, attempt}`. Only the
   lock holder may then rewrite the card (temp file + `os.replace`) pending → running with
   an appended history entry, and `os.replace` the card file into `tasks/running/`. Lock
   acquisition is the single mutual-exclusion primitive, so a second runner (or a second
   pass) sees `EEXIST` with a live lease and skips without reading-then-acting — this is
   what makes duplicate dispatch impossible while the lock is valid.
4. Dispatch. A registry (declarative file under `control_plane/contracts/`) maps executor
   name → argv template plus the executor's own declared write scope. The runner refuses
   to dispatch when the executor's declared scope exceeds the card's `allowed_paths`, and
   passes the card path as the only task selector — no manual card-selection step anywhere.
   Execution is a bounded subprocess with the card's timeout (default 900s, matching the
   existing dispatcher constant).
5. Outcome recording. Append-only JSONL events at
   `control_plane/events/<task_id>/<ulid>.json`: `policy_decision`, `lock_acquired`,
   `transition(pending→running)`, `dispatch_start`, `dispatch_end(returncode)`,
   `receipt_parsed(status)`, `transition(...terminal)`. For the terminal decision the runner
   reuses `task_dispatcher.decide_archive_status()` rather than re-deriving it, so the
   mechanical-fact → archive-status mapping has exactly one implementation, and it writes
   `control_plane/receipts/<task_id>_agent_receipt.md` whose `status:` line is a single
   canonical token (the existing parser treats absent, unrecognised, or multi-token
   declarations as non-archivable, which the runner must not trip).
6. Timeout / retry. Attempt counter lives in the lock record and the event stream;
   `max_attempts` default 2. Timeout or non-zero return → transition running → failed with
   an explicit termination event. Requeue failed → pending/running only under explicit
   operator intent, per governance L108-112 ("reassignment from running requires clearing or
   superseding the active execution owner", "fallback from running to pending means
   re-queue, not silent success").
7. Restart recovery. On start, scan `runtime/locks/`: live lease (not expired and owner pid
   alive) → skip, never touch; expired lease or dead owner → reconcile by reading the card,
   not by trusting directory placement. Running card with no terminal receipt → clear
   ownership and requeue to pending with `status_authority: runner.recovery` (allowed
   running → pending), or fail the attempt if the retry budget is exhausted; card found in
   pending with a live lock name → release the orphan lock. A crash between lock acquisition
   and card move is resolved deterministically from card status plus the event stream, so
   no state is lost and no duplicate dispatch is possible.
8. Validation. `tests/test_polaris_queue_runner.py`, hermetic (temp dirs, stub executor
   counters, injected clock): two runners racing → exactly one dispatch; denied and
   approval-required cards → executor invocation count 0; auto_execute card → pending →
   running → completed with a well-formed receipt; expired lease → reclaimed; live lease →
   skipped; simulated mid-dispatch kill → recovery restores a consistent terminal or
   pending state with an intact event trail; registry scope wider than `allowed_paths` →
   refused. Run with the repo's configured pytest entrypoint.

Open questions to settle before implementation: (a) whether `executing` becomes an alias of
`running` or is migrated away, and which card is authoritative when envelope and disk
disagree; (b) whether the runner owns `task.status` writes or delegates them to
`task_dispatcher.archive_card`; (c) `events/` schema, retention, and whether it is
git-tracked; (d) whether the runner may also claim from `tasks/ready/` given that `ready`
is defined as a derived, non-durable view.

## Protected-domain statement

No protected domain was modified. Nothing under holdings, trading, positions, portfolio,
scoring mathematics, market data, broker connectivity, capital movement, live order routing,
or production workflow/scheduling was read, written, executed, scheduled, or published. No
trading, apply, deploy, publish, or scheduling command was run. No task card, contract,
policy, receipt other than this one, or business-domain source-of-truth file was created,
edited, moved, or deleted. No executor was invoked and no queue was processed — discovery
was limited to reading the declared control-plane inputs listed above.

## Requested approval

Confirm whether the implementation deliverables may proceed given the write restriction, and
close out `POLARIS-P0-POLICY-ENGINE-V0` (or declare its `polaris_policy_engine.py` interface
frozen at v0). On approval I can implement the runner and its validation coverage within the
card's declared `allowed_paths` (`control_plane/runtime/`, `control_plane/tasks/`,
`control_plane/events/`, `control_plane/contracts/`, `control_plane/receipts/`, `tests/`)
without touching any protected domain.
