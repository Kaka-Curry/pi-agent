# POLARIS Receipt — Class-B Dispatch Policy Repository-Envelope Amendment v1

- Receipt ID: `POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT`
- Task ID: `POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1`
- System: Polaris control plane (`adaptive_factor_search/control_plane/`)
- Approval class: **B**
- Execution mode: **PROPOSAL_ONLY**
- Execution agent: Hermes (desktop session, 2026-09-24)
- Authorized by: Kaka (via `control_plane/active/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1.md`)
- Authorized at: `2026-09-24T19:10:00+08:00`
- Expires at: `2026-10-01T23:59:59+08:00` (house default for Class-B cards)
- Receipt written at: `2026-09-24T19:12:00+08:00`
- **Result: `awaiting_approval`** — the policy amendment is delivered and verified, but the acceptance
  criterion "the existing `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3` request now passes the scope gate"
  **cannot be produced inside this card's authorized write scope**: the gate is hard-coded in
  `control_plane/hermes_dispatcher_bridge.py`, and that file is not in this card's `allowed_paths`.

## 1. Objective

Amend `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` so that a task is admissible when every
authorized path lies inside an explicitly enumerated non-business repository envelope
(`control_plane/`, `tests/`, `docs/`), replacing the former condition "Scope is fully inside
`control_plane/`". Narrow policy alignment only. Deliverable set fixed by the controller task card.

## 2. Authorization

Authorized write scope (`allowed_paths`, verbatim from the card):

- modify — `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md`
- create — `control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md`
- create — `control_plane/queue/inbox/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__INBOX.md`
- create — `control_plane/queue/ready/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__READY.md`
- create — `control_plane/active/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1.md`

Explicitly **not** authorized, and not touched: `control_plane/task_dispatcher.py`,
`control_plane/hermes_dispatcher_bridge.py`, any test file, any existing queue/active/task/receipt
record, any business-domain state (holdings, trading, scoring math, production scheduling, publish
policy). No `EXECUTION_AUTHORIZED` task was created or enabled. No card was self-signed: this card
originates from the controller, and no additional request file was added to `queue/inbox/` beyond the
one authorized above.

## 3. Deliverables

| # | Path | Change | SHA-256 | Lines |
|---|---|---|---|---|
| 1 | `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` | modified (Option B amendment) | `bf35e9068deca86562861c89a03bf4165a374ee95986d33c2f3976a78fb9f7e3` | 70 |
| 2 | `control_plane/queue/inbox/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__INBOX.md` | created | `aadd522ca135df9e5321467091f5bbe2450c286d9167cfc85365466a4b46a4e4` | 88 |
| 3 | `control_plane/queue/ready/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__READY.md` | created | `4bb03a693b699fd8c9fa947602747842a47bb13c7e5cc631a9f062b5ecf21a38` | 61 |
| 4 | `control_plane/active/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1.md` | created | `eb33df7b5effd748100a9fa99b9de4a7616ac3e0d271a16ed6f8f8b0d76f3618` | 75 |
| 5 | `control_plane/receipts/POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1__RECEIPT.md` | created (this file) | reported outside this receipt | measured after write |

Unchanged by this card, verified by hash:

| Artifact | SHA-256 |
|---|---|
| `control_plane/task_dispatcher.py` | `3d72543ceafbeaeb340f5f436395105eb4d75cb37709e10b52c8e0f8c00f65d8` |
| `control_plane/hermes_dispatcher_bridge.py` | `6fd6f1a011c9eee679e107605e8ec25c65fc30dd3c90a1d4fd6fd44482844d48` |
| `tests/test_hermes_dispatcher_bridge.py` | `cb8f78e04fd2642f3566834f207fb2e5bd3510b37d63eaa792b9af641916fe99` |
| `tests/test_control_plane_state_machine.py` | `e556b1dd5cc6dc49be5707d30f9a888233b03fdc8cd0057ccdc1c8b883966c00` |

The two test hashes equal the values frozen during the V1-3 installation card, which is the proof that
this card did not reach outside its scope.

## 4. Policy diff

Basis: the pre-amendment file is preserved byte-identically in the 2026-09-23 baseline backup
(`control_plane/backups/20260923-185328__POLARIS-BASELINE/queue/POLARIS_QUEUE_DISPATCH_POLICY.md`,
`aa38fa50bbe1a70d82233630567a6333ad602ab4202224f00cc3275a5cb2301c`, 25 lines), and that hash equals
the pre-edit hash recorded in `/tmp/pol_before.txt`. Diff of pre-edit → post-edit:

```diff
--- a/control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md
+++ b/control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md
@@ -1,25 +1,70 @@
-# POLARIS Queue Dispatch Policy
-
-Status: active
-Last amended: 2026-09-23
-
-## Admission conditions for a Class-B queue item
-
-1. Scope is fully inside `control_plane/`.
-2. The scope contains no protected domain.
-3. `approval_class` is `B` and `execution_authorized` is `false`.
-4. The request declares a task id, an objective, an allowed path set, and an expected receipt path.
-
-## Protected domains
-
-- `data/holdings.json`
-- `data/dual_account_holdings.json`
-- `data/guardian_targets.json`
-- `data/sector_map.json`
-- `trading/`
-- `scoring/`
-- `pipeline/`
-- `schedulers/`
-- `publish/`
-
-## Enforcement
-
-The bridge enforces this policy at dispatch time. A request that fails any condition is rejected
-before any work starts.
+# POLARIS Queue Dispatch Policy
+
+Status: active
+Last amended: 2026-09-24 by POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1
+
+## Admission conditions for a Class-B queue item
+
+1. **Scope is fully inside the Class-B repository envelope.** The envelope is the explicitly
+   enumerated set of non-business repository roots:
+
+   - `control_plane/` — the Polaris control plane itself
+   - `tests/` — repository test suite
+   - `docs/` — repository documentation
+
+   No other repository root is admissible. "Envelope" means each of these roots in full; a task whose
+   scope is a subdirectory of one of them is admissible only under condition 2 as well.
… (amendment continues; full post-edit text is the delivered file, hash recorded in §3)
```

The diff is retained in full, outside the repository, at
`/Users/kaka/.hermes/cache/scratch/policy_diff.patch` (3,836 chars, scratch only — not written into the
repo). The delivered file's authoritative content is the artifact itself; the hash in §3 pins it.

## 5. Required validation and what was observed

| # | Required check | Command (all from the repository root) | Observed | Verdict |
|---|---|---|---|---|
| 1 | `task_dispatcher.py` hash before/after | `shasum -a 256 control_plane/task_dispatcher.py` | `3d72543c…65d8` before and after; mtime `2026-09-23 11:13` unchanged | PASS |
| 2 | Control-plane state-machine suite | `python3 -m pytest tests/test_control_plane_state_machine.py -q` | 35 passed, exit 0 | PASS |
| 3 | Bridge suite | `python3 -m pytest tests/test_hermes_dispatcher_bridge.py -q` | 28 passed, exit 0 | PASS |
| 4 | Bridge dry-run against the V1-3 inbox request | `hermes_dispatcher_bridge.py --inbox …/POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3__INBOX.md --control-plane-root control_plane --hermes-bin /bin/echo --dry-run` | exit 2, `dry_run_rejected`, `decision=REJECT`, 24 checks / 4 failed — all `scope.inside_control_plane`, naming `tests/test_hermes_dispatcher_bridge.py` and `docs/hermes_dispatcher_bridge.md` | **FAIL** (see §6) |
| 5 | Same request passes once the amendment is in force | same command, after delivering §3 | unchanged from #4 — refusals are identical | **FAIL** |
| 6 | `--dry-run` writes nothing | 170-file `sha256` sweep of `control_plane/` immediately before and after each dry-run | byte-identical before/after (170 files, then 173 after §3) | PASS |
| 7 | Synthetic path outside the envelope is refused before any agent invocation | scratch probe request declaring `output/audit/polaris_scope_probe.md` | exit 2, `decision=REJECT`, check `scope.inside_control_plane`; `card=None`, `agent_receipt=None`; scratch `tasks/pending/` and `receipts/` empty | PASS |
| 8 | Synthetic protected-domain path is refused before any agent invocation | scratch probe request declaring `control_plane/queue/holdings_review.md` | exit 2, `decision=REJECT`, check `protected_domain`; no card, no receipt, no agent run | PASS |
| 9 | No real Hermes session or model call | every invocation used `--hermes-bin /bin/echo` (`which echo` → `/bin/echo`); one synthetic-template copy carries a harmless sentinel string instead of a binary path | no process, no session, no model call | PASS |

Scratch probe (all artifacts outside the repository, in the Hermes scratch root):
`/Users/kaka/.hermes/cache/scratch/build_envelope_probe.py` (158 lines) built
`/Users/kaka/.hermes/cache/scratch/pol_env/`, containing a byte-identical copy of the real
`task_dispatcher.py` plus copies of the contracts; the probe drove the **real**
`control_plane/hermes_dispatcher_bridge.py` from the real tree against that scratch control plane.
Results: `/Users/kaka/.hermes/cache/scratch/envelope_probe_results.json`.

The decisive probe is the `tests/` case:

| Synthetic request scope | Expected under the amendment | Observed |
|---|---|---|
| `tests/test_scope_envelope_probe.py` (inside the amended envelope, outside the implemented one) | admissible | exit 2, `dry_run_rejected`, `scope.inside_control_plane` — **still refused** |
| `output/audit/polaris_scope_probe.md` (outside the envelope) | refused | exit 2, `scope.inside_control_plane` |
| `control_plane/queue/holdings_review.md` (inside the root, protected domain) | refused | exit 2, `protected_domain` |

Prose mentions of `tests/` and `docs/` paths in the probe requests did not produce additional
refusals, consistent with the gate reading only the structured declared sets (`## Declared target set`
and `## Authorized write scope (allowed_paths)`), not free text.

Sanity check in the other direction: this card's **own** request file declares only `control_plane/`
paths, and after the scope bullets were corrected (§9.2) it returns exit 5 / `dry_run_ready` /
`decision=DISPATCH` with 21 checks and 0 failures, and outstandingly zero files written — i.e. the gate
does admit in-envelope requests, and `--dry-run` still writes nothing on the passing path either.

## 6. Acceptance criteria

| # | Criterion | Verdict |
|---|---|---|
| 1 | The policy text contains the exact envelope allowlist `control_plane/`, `tests/`, `docs/` | MET |
| 2 | Protected domains remain excluded, enumerated, and unweakened | MET |
| 3 | Both test suites pass | MET (35 + 28) |
| 4 | The existing V1-3 request passes the scope gate in dry-run | **NOT MET** |
| 5 | A path outside the allowlist is rejected | MET (§5 #7) |
| 6 | A protected-domain path is rejected | MET (§5 #8) |
| 7 | `task_dispatcher.py` is byte-identical | MET |
| 8 | No real Hermes session or model call is made | MET |

## 7. Why criterion 4 cannot be met inside this card — stop condition

The stop condition **"Any required proof cannot be produced within the authorized scope"** has fired.
The facts:

1. The admission rule is **not read from the policy markdown by any code**. `POLARIS_QUEUE_DISPATCH_POLICY.md`
   has no reader: grep across `control_plane/` shows the policy text is referenced only in documentation and
   in the request templates, never imported or parsed.
2. The rule is **hard-coded in the bridge**: `hermes_dispatcher_bridge.py` lines 350–401 define the
   single-root test, and lines 476/482 emit it as check `scope.inside_control_plane`:

   - line 376 — `if not text.replace("\\", "/").startswith("control_plane/"):`
   - line 377 — the refusal message `path must stay inside control_plane/: {path}`
   - lines 476 and 482 — the gate check name and detail string.

   The string `control_plane/` also appears as an allowed-prefix in the bridge's request-file intake
   path handling (43 matches for `startswith(` / `inside_control_plane` in that file).
3. The bridge is **outside this card's `allowed_paths`** and its hash is frozen above. There is no way to
   make the V1-3 request pass the scope gate without editing it.
4. A second structural constraint blocks an end-to-end proof even if the bridge were editable: the bridge
   accepts request files **only under `queue/inbox/`** (line 933), and this card authorizes exactly one
   new request file (its own), so no `tests`/`docs`-scoped request can be authored inside the repository to
   demonstrate the widened envelope.

The related card condition "The bridge needs a dispatcher change to honor the policy" does **not** literally
apply — `task_dispatcher.py` needs no change and was never touched. The condition that applies is the
proof-in-scope one. The governance conclusion is the same either way: the required proof lives in a file
this card may not write.

## 8. Proposed follow-up change (NOT applied)

For the controller's next card, the minimal code-side alignment is bridge-local and needs no dispatcher
edit. Exact current text, from the bridge:

- line 376: `        if not text.replace("\\", "/").startswith("control_plane/"):`
- line 377: refusal detail `"path must stay inside control_plane/: {0}".format(original)`
- lines 476/482: check name `scope.inside_control_plane`
- test `tests/test_hermes_dispatcher_bridge.py:599` already covers the refusal path with an
  out-of-envelope fixture `../data/holdings.json`, so the existing suite would survive the change
  unchanged **if the check name is kept**; renaming the check to `scope.inside_class_b_envelope` for
  accuracy costs exactly one assertion update (line 604) and is the recommendation.

Recommended shape (two options):

- (a) Bridge-only, check name kept: replace the single-prefix test with a tuple test over
  `("control_plane/", "tests/", "docs/")` and update the message text. Zero test edits; the check name
  becomes slightly narrower than its meaning.
- (b) Bridge + one test assertion: same as (a) plus rename the check to
  `scope.inside_class_b_envelope` and update the assertion at `tests/test_hermes_dispatcher_bridge.py:604`.

Either way the follow-up should **add** coverage that does not exist today: a positive case for a
`tests/`-scoped request and a negative case for an `output/`-scoped request. Neither is currently encoded.

## 9. Deviations, findings, and honest notes

1. **Bytecode residue (side effect of a mandated check).** The card mandates the bridge suite be run, and
   running it caches bytecode: the plain CLI invocation caches the dispatcher, and pytest's assertion
   rewriting caches `control_plane/__pycache__/hermes_dispatcher_bridge.cpython-313.pyc` even with
   `PYTHONDONTWRITEBYTECODE=1` exported. Every such file was removed after each run, and the pre-existing
   runtime bytecode (dated 2026-09-23) was left untouched:
   `control_plane/runtime/__pycache__/polaris_dashboard.cpython-313.pyc` and its copy inside the 9/23
   baseline backup. All later runs used `PYTHONDONTWRITEBYTECODE=1` and the bridge also suppresses
   bytecode when it loads the dispatcher.
2. **Defect found in my own INBOX request — fixed.** The first version of this card's request file wrote
   the scope bullets as `- modify: <path>` / `- create: <path>`, following the prose of the card rather
   than the queue request format. The gate reads each bullet as a path literal, so those five bullets were
   refused as out-of-envelope literals (`path must stay inside control_plane/: modify: …`). Corrected to
   bare repository-relative paths (88 lines, hash in §3); the modify/create distinction is stated in prose
   below the list. The defect was found by running the gate, not by reading it, and is recorded here
   because it is the kind of thing that silently makes an in-envelope request look out of policy.
3. **Check counts vary by request.** The gate emits per-path checks for both declared sections, so the
   totals differ across requests (24 for the V1-3 request, 25 for the first version of this one, 21 for the
   corrected one). Only the failure lists are interpreted here; the arithmetic of the totals was not
   modelled and no conclusion rests on it.
4. **Exit code 5** (`dry_run_ready`, "Gate satisfied; nothing written") is the passing dry-run path; it is
   already documented in `docs/hermes_dispatcher_bridge.md:55` and behaved exactly as documented.
5. **The policy markdown is a statement, not an enforcement point.** After this amendment the delivered
   document describes the intended envelope, while dispatch behaviour is still governed by the bridge.
   Until a follow-up card aligns the bridge, the policy text is ahead of the code. This is the single most
   important thing for the controller to note, and it is why this receipt is `awaiting_approval` rather
   than `completed`.
6. **No business-domain state was read or written.** No holdings, trading, scoring, scheduling or publish
   path was touched (see the protected-domain probe in §5 #8 for the enforced side of that claim).
7. **No secrets** appear in any delivered file; nothing credential-like was copied from the source
   material.
8. **A parse failure in my own harness, not in the bridge.** Intermediate check of the V1-3 request
   redirected the bridge's stderr into the same file as its stdout JSON (`… > out.json 2>&1`). Because the
   bridge prefixes its stderr banner with `[hermes-bridge]`, that file is not parseable JSON and a
   `json.load` of it raises `Expecting value: line 1 column 2 (char 1)`. Re-run with the two streams in
   separate files, the document parses and shows exactly the expected result. The bridge's stdout JSON
   contract is intact; anyone reproducing these checks should keep stdout and stderr apart.

## 10. Scope proof and residue

- Pre-edit baseline: `find control_plane -type f | sort | xargs shasum -a 256 > /tmp/pol_before.txt`.
- Post-edit clean baseline: 170 files, all hashes identical across every subsequent run (dry-runs, both
  suites, probes) — zero writes anywhere except the authorized policy edit.
- After §3: 173 files, i.e. the clean baseline plus exactly the three authorized new records
  (`queue/inbox/…INBOX.md`, `queue/ready/…READY.md`, `active/….md`), with **no** other file's content
  changed and no file removed, moved or renamed.
- Final: 174 files after this receipt is written — the complete deliverable set of §3.
- Bytecode residue: none new. The only `.pyc` files under `control_plane/` and `tests/` are the
  pre-existing 2026-09-23 runtime pair named in §9.1.
- Queue state unchanged: `tasks/pending` 0, `tasks/completed` 5, `tasks/failed` 0,
  `tasks/awaiting_approval` 1 (the V1-3 installation card). This card was **not** filed into
  `tasks/` — only a real dispatch writes a card, and only `--dry-run` was ever used.
- `queue/inbox` holds 4 request files (none new beyond this card's own); `queue/ready` holds 5.

## 11. Verification environment

- Repository root: `/Users/kaka/stock 0518/adaptive_factor_search`
- Interpreter: `/Users/kaka/miniconda3/bin/python3`
- Scratch root: `/Users/kaka/.hermes/cache/scratch/` (probe script, probe control plane, diff, snapshots)
- Every bridge invocation: `--dry-run`, `--hermes-bin /bin/echo`
- No real Hermes session, no model call, no network call was made by any check in this receipt.

## 12. Rollback

- Policy: restore `aa38fa50bbe1a70d82233630567a6333ad602ab4202224f00cc3275a5cb2301c` from
  `control_plane/backups/20260923-185328__POLARIS-BASELINE/queue/POLARIS_QUEUE_DISPATCH_POLICY.md`.
- Records: delete the three new lifecycle files listed in §3 (paths 2–4) and this receipt.
- No other artifact changes in either direction; nothing else needs undoing.

## 13. Status and next action

- This card: **`awaiting_approval`**. Deliverables 1, 2, 3, 4 and this receipt are on disk; the policy
  statement is amended; the enforced behaviour is unchanged.
- `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3`: still `awaiting_approval`, unaffected by this card.
- Requested of the controller: authorize a follow-up card for the bridge-local change in §8 (option (a)
  or (b)) plus the two missing coverage cases, or direct that the policy text be reverted to the
  single-root condition. Until one of those happens the policy document and dispatch behaviour disagree,
  and that disagreement is now documented rather than silent.
