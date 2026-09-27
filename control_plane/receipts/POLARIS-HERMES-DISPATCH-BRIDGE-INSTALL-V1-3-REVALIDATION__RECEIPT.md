# Polaris Receipt — POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION

- System: Polaris / PIT-CORE
- Task ID: POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION
- Approval class: Class-B
- Execution mode: PROPOSAL_ONLY (governance closeout; no execution lane opened)
- Execution agent: Hermes
- Authority: controller task card of the same task id, "Authorization: Kaka *** approval", dated 2026-09-24
- Result: **completed** (every acceptance criterion passes; no stop condition triggered)
- Receipt written: 2026-09-24T20:13:18+08:00 (file mtime; content composed after the last measurement)
- Subject of the revalidation: the historical card `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3`
- Bridge under test: `control_plane/hermes_dispatcher_bridge.py` version 1.3.0
- Interpreter used for every command in this receipt: `/usr/local/bin/python3` (Python 3.14.3), pytest 9.0.2

---

## 1. Scope — what this closeout touched

Authorized write scope, and the complete list of files this task created or modified:

| Action | Path | SHA-256 | Lines |
|---|---|---|---|
| create | `control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__INBOX.md` | `5b2d19b517687b553957091ef2fdc3886cebc3b76652f85ea18f601e97b053c0` | 92 |
| create | `control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__READY.md` | `067777584ebf9b8c86c9809a55c5adc1c2fc9072a6052494cc143236db6261b9` | 35 |
| create | `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION.md` | `1ae64bfaeb59a6cce2c832c3ce393792359b3dcabac03d398afc8f814aca914a` | 50 |
| modify (append only) | `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md` | before `d883c70517d9f05c392761d26fb071bcb87e47f2d2d88184529ec83252ef8975` -> after `34744a80a0747e1b112c5aec0f70e5483a97568c9f7986314cef5b58c670b4a5` | 79 -> 109 |
| create | `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md` | this file (hash reported out-of-band in section 12) | see section 12 |

Read but not modified (verification inputs, all hashes unchanged — section 3):

- `control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__INBOX.md`
- `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md` (read in full before the single authorized append)
- `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md`
- `control_plane/hermes_dispatcher_bridge.py`
- `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md`

No other file was created, modified, moved, renamed or deleted. The appended block is the only mutation to an
existing source-of-record file; the two new directories `control_plane/__pycache__/` and `tests/__pycache__/`
hold derived bytecode only and are disclosed separately in section 7.

---

## 2. Commands run, verbatim, with results

**(a) The one mandated dry-run** (executed from the repository root `/Users/kaka/stock 0518/adaptive_factor_search`):

```bash
python3 control_plane/hermes_dispatcher_bridge.py \
  --inbox control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__INBOX.md \
  --control-plane-root control_plane \
  --hermes-bin /bin/echo \
  --dry-run
```

- stdout: the bridge's JSON result document (captured to `/tmp/rev_dry.json`)
- stderr:

```
[hermes-bridge] POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3: dry_run_ready (authority=bridge.gate, decision=DISPATCH)
[hermes-bridge] detail: request satisfies the dispatch gate
```

- exit code: **5** (`dry_run_ready`)
- No other dry-run invocation was made for this task, per "Run only this dry-run command".

**(b) The two regression suites:**

```bash
python3 -m pytest -q tests/test_hermes_dispatcher_bridge.py -p no:cacheprovider
python3 -m pytest -q tests/test_control_plane_state_machine.py -p no:cacheprovider
```

- suite 1: `......................................................... [100%]` -> **57 passed**, exit 0
- suite 2: `................................... [100%]` -> **35 passed**, exit 0

Both commands were run exactly as written in the card: no `PYTHONDONTWRITEBYTECODE` was added, and no existing
bytecode cache was deleted beforehand (card requirement 6). The bytecode artifacts the runs produced are listed
in section 7.

---

## 3. Hash record — before and after, for every file the card names

Recorded immediately before the dry-run, and re-recorded after both suites had run. All values identical.

| File | SHA-256 before | SHA-256 after | Verdict |
|---|---|---|---|
| `control_plane/task_dispatcher.py` | `3d72543ceafbeaeb340f5f436395105eb4d75cb37709e10b52c8e0f8c00f65d8` | `3d72543ceafbeaeb340f5f436395105eb4d75cb37709e10b52c8e0f8c00f65d8` | byte-identical |
| `control_plane/hermes_dispatcher_bridge.py` | `73d418ca0af9f9c922feb43418ceece537d76262d2830b7e5eb2c280e9111bbc` | `73d418ca0af9f9c922feb43418ceece537d76262d2830b7e5eb2c280e9111bbc` | byte-identical |
| `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` | `bf35e9068deca86562861c89a03bf4165a374ee95986d33c2f3976a78fb9f7e3` | `bf35e9068deca86562861c89a03bf4165a374ee95986d33c2f3976a78fb9f7e3` | byte-identical |
| `tests/test_hermes_dispatcher_bridge.py` | `abdb18fdf5e604d5f9e7ec932460fd5b3790bd4db510ff4f804d7b4be2428139` | `abdb18fdf5e604d5f9e7ec932460fd5b3790bd4db510ff4f804d7b4be2428139` | byte-identical |
| `tests/test_control_plane_state_machine.py` | `e556b1dd5cc6dc49be5707d30f9a888233b03fdc8cd0057ccdc1c8b883966c00` | `e556b1dd5cc6dc49be5707d30f9a888233b03fdc8cd0057ccdc1c8b883966c00` | byte-identical |

Historical records of the card under revalidation, likewise unchanged:

| Historical record | SHA-256 before and after | Verdict |
|---|---|---|
| `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__RECEIPT.md` | `3699ba4c31e9e3eb8f9ad361aa16ffd8d07f523aaf06a49868a0910385b97681` | byte-identical |
| `control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__INBOX.md` | `fbd51197e7d8929e8a5b89ecf3b98b2779baa1a5525a8e8eeb553d1772d2a21e` | byte-identical |
| `control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__READY.md` | `66732adff65db8b4842e82e2f03f254f556362c6795f10081282c9e12e0e5313` | byte-identical |
| `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md` | `d883c70517d9f05c392761d26fb071bcb87e47f2d2d88184529ec83252ef8975` -> `34744a80a0747e1b112c5aec0f70e5483a97568c9f7986314cef5b58c670b4a5` | appended only (proof below) |

**Append-only proof** for the one modified record: the first 4,202 bytes of the post-closeout file — exactly the
pre-closeout length — hash to `d883c70517d9f05c392761d26fb071bcb87e47f2d2d88184529ec83252ef8975`, i.e. the entire
historical content is byte-for-byte the historical content:

```bash
head -c 4202 control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md | shasum -a 256
# d883c70517d9f05c392761d26fb071bcb87e47f2d2d88184529ec83252ef8975
```

The file grew by the appended "Revalidation note" block (30 added lines: 79 -> 109) that sets the current
governance state to READY_FOR_CONTROLLER_CLOSEOUT. Nothing in the historical content was rewritten, and the
historical state stays readable as history.

---

## 4. Gate verdict, verbatim

From the dry-run JSON document (`status_authority: bridge.gate`):

```json
{
  "bridge_version": "1.3.0",
  "task_id": "POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3",
  "status": "dry_run_ready",
  "dry_run": true,
  "stage_only": false,
  "overwrite": null,
  "exit_code": 5,
  "detail": "request satisfies the dispatch gate",
  "gate": { "decision": "DISPATCH", "detail": "request satisfies the dispatch gate" }
}
```

The gate returned **21 checks, 0 failures**. The scope check that previously refused this request now passes:

```json
{ "name": "scope.inside_class_b_envelope", "ok": true,
  "detail": "every declared path stays inside the Class-B scope envelope (control_plane/, tests/, docs/)" }
```

Full check list, all `ok: true`: `task_id`, `task_id_shape`, `authorization.controller_id`,
`authorization.authorized_by`, `authorization.authorization_ref`, `authorization.authorized_at`,
`approval_ceiling`, `task_mode`, `execution_authorized_false`, `execution_agent`, `objective`,
`allowed_paths_declared`, `scope.inside_class_b_envelope`, `protected_domain`, `non_goals`,
`stop_conditions`, `acceptance`, `rollback`, `expires_at`, `authorization_ref.exists`,
`authorization_ref.mentions_task`.

Planned-but-unwritten outputs named by the dry-run document, none of which exist on disk:

- `tasks/pending/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.json` — **not created** (`tasks/pending/` holds 0 files)
- `queue/ready/20260924-201131__POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__READY.md` — **not created**
- `receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3_bridge_audit.jsonl` — **not created**
- `bridge_receipt_path: null`, `agent_receipt_path: null`, `dispatcher_log_path: null` — dry-run emitted no receipt

---

## 5. Proof of the seven required conditions (card section 4)

| # | Required | Evidence | Verdict |
|---|---|---|---|
| 1 | decision is DISPATCH or an equivalent ready-for-dispatch state | `decision=DISPATCH`, `status=dry_run_ready`, exit 5 | pass |
| 2 | the V1-3 request does not fail any scope check for `tests/` or `docs/` | gate reports 21 checks / 0 failures; `scope.inside_class_b_envelope: ok=true` with detail naming `control_plane/, tests/, docs/`; the request declares both paths (INBOX lines 29-30, 41-42) | pass |
| 3 | no real Hermes or LLM invocation occurs | `--hermes-bin /bin/echo` on every invocation; dry-run stops at the gate (`stage_only=false`, but no card and no dispatch); the argument is echoed, never executed | pass |
| 4 | no task card is created in `tasks/pending/` | `ls control_plane/tasks/pending/ \| wc -l` = **0**, before and after | pass |
| 5 | no task is dispatched | dry-run; `dispatcher_log_path`/`dispatcher_receipt_path` are `null`; no dispatcher run was issued; awaiting_approval lane still holds exactly its 1 historical card | pass |
| 6 | no receipt is emitted by dry-run | no `*_bridge_audit.jsonl` and no `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3*` receipt newer than the pre-run baseline in `control_plane/receipts/`; `bridge_receipt_path: null` | pass |
| 7 | the full `control_plane` tree is byte-identical before and after dry-run | dry-run window `started_at = finished_at = 2026-09-24T20:11:31+08:00`. Mtime census of every file under `control_plane` at or after 20:11:00 returns exactly 7 entries, none of them from the dry-run: the two derived `.pyc` caches (20:11:42-43, written by the suites that ran afterwards) and the five closeout files this card authorizes (20:12:41-20:13:18, written by Hermes after the dry-run). The other 177 files predate the run, so the tree the dry-run read was byte-identical before and after it. Counted: 177 untouched + 7 = 184 files; a pre-run capture of the same tree hash-listed 178 files (the 178 excludes the bytecode caches created later) | pass |

The `--dry-run`-writes-nothing property was separately hardened and regression-tested in
`POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3` (dry-run `_emit()` path); this closeout re-verified it on the real
tree rather than trusting the earlier result.

---

## 6. Regression suites

| Suite | Command | Result |
|---|---|---|
| Bridge suite | `python3 -m pytest -q tests/test_hermes_dispatcher_bridge.py -p no:cacheprovider` | 57 passed, exit 0 |
| State-machine suite | `python3 -m pytest -q tests/test_control_plane_state_machine.py -p no:cacheprovider` | 35 passed, exit 0 |

No real-agent calls: the bridge suite's fake-agent cases run `/bin/echo` as `--hermes-bin`, and its
agent-session cases run against fixtures, not a live model. Both suites were green on identical file content to
the pre-run hashes in section 3, so the passing result is reproducible against the recorded artifacts.

---

## 7. Bytecode / cache disclosure (card requirement 6)

No existing bytecode cache was deleted before the tests ran. Four **new** bytecode artifacts appeared as a
consequence of running the mandated commands. They are derived caches — not source, not control-plane state, and
not part of any deliverable:

| New artifact (created 2026-09-24 20:11:38-43) | Bytes | SHA-256 |
|---|---|---|
| `control_plane/__pycache__/hermes_dispatcher_bridge.cpython-314.pyc` | 58,323 | `d77e1efa39dee01ca5ab1858f0648ce6d6bc182fdda5b96a90af3a65f81e5290` |
| `control_plane/__pycache__/task_dispatcher.cpython-314.pyc` | 31,463 | `8e09190905f029ba4e9ae9a3f294b495740d3d3861f191ba5f51736518aad022` |
| `tests/__pycache__/test_hermes_dispatcher_bridge.cpython-314-pytest-9.0.2.pyc` | 171,343 | `84ab66b38576f48655258f11f3f43a920eb4e202b865e44fe36eb85c5eae4b5c` |
| `tests/__pycache__/test_control_plane_state_machine.cpython-314-pytest-9.0.2.pyc` | 90,339 | `89947e9cd0b73499b7d593b3e8d40c537222f0a7d17b619ecb997bb0a3c8680e` |

Cause: the two mandated commands do not request bytecode suppression, so the pytest process writes bytecode for
the modules it imports, and the bridge suite additionally launches child interpreters with a sanitized
environment (`{"PATH", "HOME", "PYTHONPATH"}`), which cannot inherit a suppression flag from the parent shell.
`-p no:cacheprovider` governs the pytest cache, not the interpreter's bytecode cache.

Pre-existing bytecode under `control_plane/` was left untouched, as required (mtime 2026-09-24 19:22:59, both
identical, byte-for-byte, in the live tree and in the baseline backup):

| Pre-existing artifact (not deleted, not modified) | Bytes | SHA-256 |
|---|---|---|
| `control_plane/runtime/__pycache__/polaris_dashboard.cpython-313.pyc` | 19,245 | `d9ec3f11d4bfec7783819ce391f950cf223ac85275e2f6328e3e00acae45d877` |
| `control_plane/backups/20260923-185328__POLARIS-BASELINE/runtime/__pycache__/polaris_dashboard.cpython-313.pyc` | 19,245 | `d9ec3f11d4bfec7783819ce391f950cf223ac85275e2f6328e3e00acae45d877` |

These four new artifacts are **left in place**, not removed: the card asks that new pycache artifacts be listed
separately rather than deleted, and removing files is itself a scope action. On the controller's instruction they
can be deleted, restoring the tree to 178 files plus nothing; they are gitignored (`.gitignore` line 26) either way.

Related bookkeeping, disclosed for completeness:

- `.pytest_cache/v/cache/nodeids` (repository root, pre-existing, gitignored) — mtime 2026-09-24 20:14:52. It is
  updated by the bridge suite, which **nests** a pytest run of the state-machine suite, so the parent's
  `-p no:cacheprovider` does not reach it. It first advanced to 20:11:50 during the mandated runs and was
  refreshed to 20:14:52 by one further combined re-confirmation run of both suites, made after this receipt was
  written; that combined run was also green (92 passed, 0 failures). `.pytest_cache/v/cache/lastfailed` is
  unchanged (18:56:21).
- `control_plane` file count: 178 before the closeout -> **183** after (3 new lifecycle records + 2 new `.pyc`
  files). Adding this receipt makes 184.

---

## 8. Acceptance criteria (card section "Acceptance Criteria")

| Criterion | Status | Evidence |
|---|---|---|
| Dry-run is ready for dispatch with no `tests/` or `docs/` scope rejection | met | section 4: `decision=DISPATCH`, 0/21 failures, `scope.inside_class_b_envelope` ok |
| Both regression suites pass | met | section 6: 57 passed, 35 passed, exit 0 both |
| `control_plane/task_dispatcher.py` is byte-identical before and after | met | section 3: `3d72543c…f65d8` before and after |
| No real Hermes/LLM call occurs | met | section 5 row 3; `/bin/echo` throughout |
| No pending task is created or dispatched | met | section 5 rows 4-5; `tasks/pending/` = 0; `awaiting_approval` lane unchanged at 1 |
| Historical V1-3 receipt remains byte-identical | met | section 3: `3699ba4c…7681` before and after |
| The only source-of-record mutation outside this task's own lifecycle files is the permitted appended revalidation note on the V1-3 active card | met | section 3 append-only proof; every other verification-set hash identical in section 3 |
| A separate Polaris-format revalidation receipt with hashes, commands, results, scope proof and pycache disclosure | met | this document |

Required state handling, performed exactly as specified:

- The historical V1-3 receipt was preserved unchanged (never opened for writing, never moved).
- A concise revalidation note was appended to `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md`,
  stating that the historical scope-gate blocker is resolved by
  `POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1`.
- That card's current governance state is now **READY_FOR_CONTROLLER_CLOSEOUT**, not `completed`.
- This task's separate revalidation receipt exists (this file).

---

## 9. Stop conditions: none triggered

| Stop condition | Triggered | Note |
|---|---|---|
| V1-3 still fails because `tests/` or `docs/` are outside the Class-B envelope | no | gate check `scope.inside_class_b_envelope` passes |
| A real Hermes/LLM call is required | no | `/bin/echo` only |
| Any task would be dispatched | no | dry-run; pending lane empty |
| A path outside the Authorized Write Scope must be touched | no | 5 authorized paths, nothing else (section 1) |
| `task_dispatcher.py` would need modification | no | byte-identical (section 3) |
| The historical V1-3 receipt would need alteration | no | byte-identical (section 3) |

Result is therefore `completed`, not `awaiting_approval`.

---

## 10. Governance notes

1. **Internal tension in the card, resolved in favour of the stricter reading.** The card's "Required
   Verification" item 1 lists `control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md` as
   "read, but do not modify", while the Authorized Write Scope and the acceptance criteria both permit exactly one
   appended revalidation note on that same file. The note was appended **without altering a single existing
   byte** (section 3 proof), so both readings are satisfied simultaneously. If the controller intended the
   historical Status line itself to be rewritten, that was deliberately not done: history stays history.
2. **`authorization_ref` is self-referential by construction.** This card's authorization comes from the
   controller's written task card, and its own active record is created by this delivery, so its `authorization_ref`
   names a record that exists as of this closeout (`control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION.md`).
   This is recorded rather than papered over, because it is a property of governance-closeout cards.
3. **Hermes did not close the historical card.** The state is READY_FOR_CONTROLLER_CLOSEOUT; the close is the
   controller's act.
4. **Interpreter drift, stated plainly.** This closeout ran the card's literal `python3`, which on this host is
   `/usr/local/bin/python3` 3.14.3, whereas the earlier bridge installation and envelope-alignment cards were
   verified with the project interpreter `/Users/kaka/miniconda3/bin/python3` 3.13. The suites pass on both; the
   only observable difference is the bytecode artifact names (`cpython-314` vs `cpython-313`). If the controller
   wants a single canonical interpreter per card, it should be named in the card rather than left to `python3`.

---

## 11. Deviations and self-found issues

1. **New bytecode caches (disclosed, not hidden).** Section 7. Left in place per requirement 6; removable on
   instruction. This is the expected consequence of running the mandated commands as written, not a defect in
   the bridge.
2. **`.pytest_cache/v/cache/nodeids` mtime advanced** to 2026-09-24 20:11:50 (and to 20:14:52 by the post-write
   combined re-confirmation run) by the bridge suite's nested pytest run (section 7). Pre-existing, gitignored,
   no control-plane meaning.
3. **File count 178 -> 183** in `control_plane/`: three of the five paths authorized by this card are new
   lifecycle records inside `control_plane/`, plus the two new `.pyc` files. No authorized path was missed and no
   unauthorized path was touched.
4. **Nothing else.** No source file, no policy file, no test file, no historical record was altered by this task.

---

## 12. Rollback

```bash
cd "/Users/kaka/stock 0518/adaptive_factor_search"
rm -f control_plane/queue/inbox/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__INBOX.md \
      control_plane/queue/ready/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__READY.md \
      control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION.md \
      control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md
# then remove the appended "Revalidation note" block from
#   control_plane/active/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3.md
# so that it hashes again to d883c70517d9f05c392761d26fb071bcb87e47f2d2d88184529ec83252ef8975
# and delete the newly created caches if desired:
rm -rf control_plane/__pycache__ tests/__pycache__
```

No existing file outside that list is modified by this task, so rollback is a clean revert; the historical
receipts, the bridge, the policy, the tests and `task_dispatcher.py` need no restore.

- This receipt's own SHA-256 and line count are reported out-of-band (a file cannot carry its own hash):
  `control_plane/receipts/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3-REVALIDATION__RECEIPT.md` —
  hash and measured line count as stated in the delivery message accompanying this file.

## 13. Statement

I, Hermes, state that: every hash in this receipt was measured on this host on 2026-09-24, not estimated; the one
dry-run command and the two pytest commands are quoted verbatim as executed; no real Hermes session, model call or
agent dispatch took place (every invocation used `--hermes-bin /bin/echo`); no card was created in
`tasks/pending/`; no task was dispatched; no receipt was emitted by the dry-run; the historical installation
receipt was not moved, rewritten, deleted or altered; and the only mutation to an existing source-of-record file
by this task is the appended revalidation note proven append-only in section 3.
