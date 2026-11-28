- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-
# POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3 — RECEIPT

| Field | Value |
|---|---|
| Task ID | `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3` |
| Queue state | `queue/inbox/` → `queue/ready/` → `active/` → receipt |
| **Result** | **`awaiting_approval`** — implementation verified, card stop condition triggered (§7) |
| Approval class | B (ceiling B) |
| Execution mode | `PROPOSAL_ONLY`, `execution_authorized: false` |
| Executing agent | Hermes (小7) |
| Authorization | one-time controller card, 2026-09-24; authorized write scope = 9 paths |
| Authorized files written | 9 / 9 |
| Real Hermes / LLM invocations | 0 (fake agent binary in tests; `/bin/echo` as `--hermes-bin` for the live dry-run) |
| Closed at | 2026-09-24T18:58:33+08:00 |

---

## 1. Result

The installation is complete: the bridge, its two JSON-Schema contracts, its test suite and its operator
documentation are in place and verified against the **real** `control_plane/task_dispatcher.py`
(not a stub). All 12 required test cases pass, the pre-existing state-machine suite passes unchanged, and
`control_plane/task_dispatcher.py` is untouched.

The card's own stop condition is nevertheless triggered, because this card's authorized scope
(`tests/`, `docs/`) lies outside the envelope the house dispatch policy admits. Under the card's
"Stop Conditions" section the required status is therefore `awaiting_approval`, not `completed`. Nothing was
loosened to make the request pass — see §7.

Decisive evidence, produced with the installed artifact against **this task's own inbox request**:

```
$ python3 control_plane/hermes_dispatcher_bridge.py \
    --inbox control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__INBOX.md \
    --control-plane-root control_plane --hermes-bin /bin/echo --dry-run
exit=2   status=dry_run_rejected   decision=REJECT   bridge_receipt_path=None
gate: 24 checks, 20 ok, 4 failed
  FAIL scope.inside_control_plane -> path must stay inside control_plane/: tests/test_hermes_dispatcher_bridge.py
  FAIL scope.inside_control_plane -> path must stay inside control_plane/: docs/hermes_dispatcher_bridge.md
  FAIL scope.inside_control_plane -> path must stay inside control_plane/: tests/test_hermes_dispatcher_bridge.py
  FAIL scope.inside_control_plane -> path must stay inside control_plane/: docs/hermes_dispatcher_bridge.md
CONTROL PLANE UNCHANGED (170 files hashed before and after)
```

## 2. Files created — exact paths and SHA-256

All nine are new files; none pre-existed. Nothing else in the repository was created, modified, moved,
renamed or deleted by this installation.

| # | Path | SHA-256 | Lines |
|---|---|---|---|
| 1 | `control_plane/hermes_dispatcher_bridge.py` | `6fd6f1a011c9eee679e107605e8ec25c65fc30dd3c90a1d4fd6fd44482844d48` | 1245 |
| 2 | `control_plane/contracts/hermes_bridge_task.schema.json` | `51b884d7d2ed89e23d506016f38f1101bade987c0a1988c4eac0aacd93fb321c` | 163 |
| 3 | `control_plane/contracts/hermes_bridge_receipt.schema.json` | `00b785cfe1053c3d042e52737dd4251c3c7f8ad242e9d7018d13388582bc96b9` | 109 |
| 4 | `control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__INBOX.md` | `fbd51197e7d8929e8a5b89ecf3b98b2779baa1a5525a8e8eeb553d1772d2a21e` | 93 |
| 5 | `control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__READY.md` | `66732adff65db8b4842e82e2f03f254f556362c6795f10081282c9e12e0e5313` | 63 |
| 6 | `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md` | `d883c70517d9f05c392761d26fb071bcb87e47f2d2d88184529ec83252ef8975` | 79 |
| 7 | `tests/test_hermes_dispatcher_bridge.py` | `cb8f78e04fd2642f3566834f207fb2e5bd3510b37d63eaa792b9af641916fe99` | 789 |
| 8 | `docs/hermes_dispatcher_bridge.md` | `a005125958ef58b1efbf4c42a21d217f23232b493ba33a9b99b884bd03c58de8` | 126 |
| 9 | `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md` | this file — hash reported out-of-band (a file cannot contain its own hash) | — |

Directories created: none beyond what already existed (the authorization permits creating a missing parent
directory for an authorized file; no such case arose).

## 3. Test commands and results

```
$ python3 -m pytest -q tests/test_hermes_dispatcher_bridge.py -p no:cacheprovider
............................                                             [100%]   exit 0   (28 passed)

$ python3 -m pytest -q tests/test_control_plane_state_machine.py -p no:cacheprovider
...................................                                      [100%]   exit 0   (35 passed)
```

Required-test coverage (card "Required Tests", items 1–12) — every case named explicitly:

| Card item | Test |
|---|---|
| 1. `completed` + rc 0 archives to `tasks/completed/` | `test_receipt_with_rc0_archives_to_completed` |
| 2. rc 0 with no receipt archives to `tasks/failed/` | `test_rc0_without_receipt_fails` |
| 3. receipt without status → `tasks/awaiting_approval/` | `test_receipt_without_status_is_held` |
| 4. receipt `completed` but rc 1 → `tasks/awaiting_approval/` | `test_receipt_completed_with_rc1_is_held` |
| 5. missing Hermes binary → `tasks/failed/` | `test_missing_agent_binary_fails` |
| 6. unrelated pending card stays pending | `test_unrelated_pending_card_is_not_dispatched` |
| 7. duplicate task id rejected without `--overwrite` | `test_duplicate_task_id_is_held_without_overwrite` |
| 8. `--overwrite` needs a reason + leaves an audit record | `test_overwrite_requires_reason_and_leaves_audit_record` |
| 9. expired task rejected before agent invocation | `test_expired_request_never_invokes_agent` |
| 10. protected-domain card rejected before agent invocation | `test_protected_domain_target_never_invokes_agent` |
| 11. bridge never calls `dispatch_pending()` | `test_bridge_never_calls_dispatch_pending` (AST check, not string scan) |
| 12. `tests/test_control_plane_state_machine.py` remains green | `test_state_machine_suite_still_passes` (runs the suite in-process) **and** the standalone run above |

Additional coverage (16 further cases, all green): controller authorization missing / not on disk /
inbox-lane refusal / approval class above ceiling / wrong execution agent / declared scope outside
`control_plane/` / queue+card written for a dispatched run / `--stage-only` / `--dry-run` writes nothing /
`load_dispatcher` under `from __future__ import annotations` + `KW_ONLY` / no process-environment mutation /
schemas match bridge constants / protected domains mirror the dispatcher / bridge never writes the agent
receipt / stale agent receipt blocks dispatch / bridge never touches safety flags or the dispatcher source.

## 4. Scope proof

1. **Live dry-run wrote nothing.** `shasum -a 256` over every file under `control_plane/` before and after
   the run: 170 files, identical sets, identical hashes (`diff` clean).
2. **`control_plane/task_dispatcher.py` is unchanged.** `sha256
   3d72543ceafbeaeb340f5f436395105eb4d75cb37709e10b52c8e0f8c00f65d8`, mtime `2026-09-23 11:13:00`
   — both predate this session. `git status --porcelain -- control_plane/task_dispatcher.py` reports
   `?? control_plane/task_dispatcher.py` (the file is untracked in git, so a HEAD comparison is not
   available; the pre-existing hash + mtime are the evidence used instead). No `EXECUTION_AUTHORIZED`
   mode, no weakened validation, no safety-flag change.
3. **No existing record was touched.** `find queue active runtime receipts tasks -newermt '2026-09-24 00:00'`
   returns exactly the three authorized lifecycle files (items 4–6 above) and nothing else. Lane counts are
   unchanged: `pending 0`, `completed 5`, `failed 0`, `awaiting_approval 1` (the five completed and the one
   parked card are the pre-existing 2026-09-23 cards).
4. **No trace outside the authorized scope.** `grep -rl POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3
   control_plane/` matches only the three authorized lifecycle files.
5. **No protected domain touched**: holdings, trading, scoring_math, production_scheduling, publish_policy,
   PIT-CORE weights, PI Agent records — all untouched.

## 5. Defects found and fixed during installation

Found by exercising the artifact against the real tree, not by inspection:

1. **`--dry-run` wrote a receipt** (violates its "write nothing" contract). `_emit()` wrote
   `receipts/<TASK>_bridge_receipt.json` unconditionally; the live dry-run produced one. Fixed:
   `if args.dry_run or args.no_bridge_receipt: …` with `bridge_receipt_path: None`.
   Regression: `test_dry_run_writes_nothing` now compares a full recursive tree snapshot before/after.
2. **Importing the dispatcher wrote bytecode into the control plane.** `load_dispatcher()` executes
   `task_dispatcher.py` via importlib, which created `control_plane/__pycache__/*.pyc` — a write outside
   the authorized scope. Fixed: `sys.dont_write_bytecode` is raised for the duration of `exec_module`.
3. **`AttributeError: 'NoneType' object has no attribute '__dict__'` for any dispatcher loaded from
   source.** `dataclasses` resolves string annotations (and the `KW_ONLY` pseudo-field) through
   `sys.modules[cls.__module__]`; a module created by `module_from_spec` and executed without being
   registered is absent from `sys.modules`, so the class-processing step raises. Mechanism proven directly:
   an unregistered module reproduces the exact traceback, the same module registered loads fine. Fixed:
   `sys.modules[spec.name] = module` before `exec_module`.
   Regression: `test_load_dispatcher_supports_future_annotations_and_kw_only`.
4. **Test-fixture defect (not a bridge defect).** The fake agent resolved its receipt path with a
   left-boundary regex that matched the *relative* path inside the card JSON, so its target directory could
   not be created and every dispatch was archived as `failed`. Fixed in the fixture by taking the longest
   match (the absolute instruction line) — the bridge's dispatch semantics were not altered to make tests
   pass.

## 6. Frozen test evidence

Both suites were last run after every artifact edit (`pytest -p no:cacheprovider`; bytecode writing disabled
so the runs themselves leave no artifact). The hashes in §2 are the hashes of the files that produced
`28 passed` / `35 passed`.

## 7. Stop condition triggered (hard stop)

The card requires stopping and writing `awaiting_approval` when *"the existing queue / active / runtime
contract contradicts the required flow"*.

- `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md`, dispatch gate condition 1: *"Scope is fully
  inside `control_plane/`."* Outcome table: `REJECT` — *"task violates scope, approval, or business-state
  boundaries."*
- This card's authorised write scope (card lines 43–51) includes `tests/test_hermes_dispatcher_bridge.py`
  and `docs/hermes_dispatcher_bridge.md` — both **outside** `control_plane/`.
- The bridge implements condition 1 as admission control, so this card's own request is `REJECT`ed before a
  card is ever created (§1). The contradiction is real, not cosmetic: the installed gate refuses the
  request that installed it.

Resolution requires a controller decision (§9). The bridge was **not** loosened, the policy text was
**not** edited, and no card was self-issued into `tasks/pending/` to work around the gate.

## 8. What this installation does and does not authorize

**Does authorize:** one controller-authorized queue request to be converted into exactly one conformant
dispatcher card and dispatched through `task_dispatcher.dispatch_card()` — restricted to `task_mode`
`READ_ONLY` / `PROPOSAL_ONLY`, `execution_authorized: false`, and the five house prohibited domains; and
only when a controller authorization record naming the task id exists on disk under `active/` or
`queue/ready/` and carries acceptance, rollback and expiry.

**Does not authorize:** any execution authority; any controller/orchestrator authority for the bridge; any
`EXECUTION_AUTHORIZED` mode; any change to `control_plane/task_dispatcher.py` or to dispatcher validation;
changes to Hermes safety flags; `dispatch_pending()` or any queue sweep; any holdings, trading, scoring-math,
production-scheduling or publish-policy action; and any write outside its authorized scope. The bridge holds
no authority of its own — the authorization record is what makes a handoff legitimate.

The bridge's path checks are **admission control, not execution isolation**: per card item 11 this is stated
explicitly in the module docstring, in the result document (`admission_control_note`) and in
`docs/hermes_dispatcher_bridge.md` §"Admission control, not execution isolation", because
`task_dispatcher.py` does not independently re-validate `target` / `allowed_paths`.

## 9. Unresolved governance gap

Two related gaps, both needing a controller ruling:

1. **Policy vs. practice.** The dispatch policy admits only `control_plane/` scope, yet three existing
   cards declare paths outside it: `tasks/completed/20260923_fix_c13_b_hermes_proposal.json` and
   `tasks/completed/20260923_fix_c13_b_proposal.json` (`output/audit/`), and the parked
   `tasks/awaiting_approval/20260923_control_plane_state_machine_implementation.json`
   (`tests/test_control_plane_state_machine.py`) — i.e. the parked card is parked in the same class of
   contradiction as this one.
2. **Two coherent resolutions** — the controller picks one:
   - **(a)** The bridge stays `control_plane`-only; repository-level work (`tests/`, `docs/`) keeps requiring
     a direct one-time authorization each time. This receipt's status is then correct as written.
   - **(b)** The dispatch policy is amended to enumerate an approved non-business repository envelope (for
     example `tests/`, `docs/`) that the bridge may admit for Class-B `PROPOSAL_ONLY` tasks. Until such a
     clause exists, the bridge must keep refusing them.

In neither case may the bridge be loosened unilaterally.

## 10. Deviations, and out-of-scope artifacts created then removed

Three artifact classes were created **outside** the authorized scope as side effects of running the code
(defects 1–3 of §5). All were removed, and the file-set was then verified byte-identical:

- `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3_bridge_receipt.json` — produced by the
  pre-fix `--dry-run`; deleted.
- `control_plane/__pycache__/` — bytecode written while the bridge and the dispatcher were imported during
  the session (last file 18:57:39); every `.pyc` deleted and the then-empty directory removed.
- `tests/__pycache__/` — test-module bytecode from the suite runs (18:26); deleted, and the then-empty
  directory removed.

`control_plane/runtime/__pycache__/` predates this session (2026-09-23, `polaris_dashboard`) and was left
untouched. After the fixes, a fresh live dry-run changed nothing at all (170 files, byte-identical).

No other deviation occurred. No authorized file was left unfinalized, and no unwhitelisted path holds any
change from this task.

## 11. Rollback

The installation adds nine new files and modifies nothing. Rollback is deletion of exactly those nine paths
plus the two contract files' parent directory only if it becomes empty:

```bash
rm control_plane/hermes_dispatcher_bridge.py \
   control_plane/contracts/hermes_bridge_task.schema.json \
   control_plane/contracts/hermes_bridge_receipt.schema.json \
   control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__INBOX.md \
   control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__READY.md \
   control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md \
   control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md \
   tests/test_hermes_dispatcher_bridge.py \
   docs/hermes_dispatcher_bridge.md
```

Rollback must restore the pre-install queue/active/runtime record set, which is unchanged by this
installation. `control_plane/task_dispatcher.py` is unaffected by any rollback path.
