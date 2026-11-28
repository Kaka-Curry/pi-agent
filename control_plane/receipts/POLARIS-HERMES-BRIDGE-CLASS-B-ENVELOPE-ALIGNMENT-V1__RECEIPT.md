# POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1 - RECEIPT

- Task ID: `POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1`
- Card: Polaris Task Card - Bridge Class-B Envelope Alignment v1 (2026-09-24)
- Approval class: B
- Execution mode: `PROPOSAL_ONLY`; `execution_authorized: false`
- Execution agent: Hermes
- Repository: `/Users/kaka/stock 0518/adaptive_factor_search`
- Receipt written: 2026-09-24T19:29:13+08:00
- Authority: Kaka's approval, limited to the six paths declared in sections 2 and 3
- Platform: macOS 26.6.2, Python 3.13.12, pytest 9.0.3

## 1. Result

Result: **completed** - all ten acceptance criteria of the card are verified by measurement (section 7),
both suites pass (section 4), the V1-3 request that motivated the change no longer fails on `tests/` or
`docs/` scope checks (section 9), and `control_plane/task_dispatcher.py` is byte-identical before and after
(section 3).

One self-reported deviation is recorded in section 10, item D1: bytecode housekeeping removed two pre-existing
`.pyc` cache artifacts under a `runtime/__pycache__/` path. They are restored from frozen sources, but **not
byte-identically**, because the original interpreter build that produced them cannot be reproduced in this
environment. Cache artifacts only; both are covered by `.gitignore` line 26 (`__pycache__/`); no repository
content, contract, record or state is affected. Controller acknowledgement is requested for D1; if byte-exact
restoration is required, this card must be re-opened rather than closed over it.

## 2. Files created - exact paths and SHA-256

| # | Path | SHA-256 | Lines |
|---|------|---------|-------|
| 1 | `control_plane/queue/inbox/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__INBOX.md` | `ee47f577ba73e4fb3d2df79297f470fb917162eb78040cb44195f80d309553d3` | 94 |
| 2 | `control_plane/queue/ready/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__READY.md` | `d44ef05f30f7341bdb6399fb5e837328b7d30d877921c0526e0c72f806626e80` | 66 |
| 3 | `control_plane/active/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1.md` | `4a9ef2bf672c786f777319fa8cfe694942fd6ecaf11fe8df3109bb2964082566` | 90 |
| 4 | `control_plane/receipts/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__RECEIPT.md` | this file; hash reported outside it, per house rule | see footer |

Line counts are measured (`wc -l`), not estimated. The receipt's own hash is deliberately not written into the
receipt.

## 3. Files modified - pre-change and post-change SHA-256

| Path | Pre-change SHA-256 | Lines | Post-change SHA-256 | Lines |
|------|--------------------|-------|---------------------|-------|
| `control_plane/hermes_dispatcher_bridge.py` | `6fd6f1a011c9eee679e107605e8ec25c65fc30dd3c90a1d4fd6fd44482844d48` | 1245 | `73d418ca0af9f9c922feb43418ceece537d76262d2830b7e5eb2c280e9111bbc` | 1277 |
| `tests/test_hermes_dispatcher_bridge.py` | `cb8f78e04fd2642f3566834f207fb2e5bd3510b37d63eaa792b9af641916fe99` | 789 | `abdb18fdf5e604d5f9e7ec932460fd5b3790bd4db510ff4f804d7b4be2428139` | 940 |

Bridge diff: **8 hunks, +43 / -11 lines** (`diff -u` pre-image vs current; full diff stored outside the
repository at `/Users/kaka/.hermes/cache/scratch/align_final/align_bridge.diff`, sha256
`e488721990d8365f898db79bc1a50f478954456b21be1900863c396a26bfe761`, 121 lines).

The bridge pre-image is preserved byte-identically **outside the repository** at
`/Users/kaka/.hermes/cache/scratch/preimage/hermes_dispatcher_bridge.py`
(sha256 `6fd6f1a011c9eee679e107605e8ec25c65fc30dd3c90a1d4fd6fd44482844d48`, 1245 lines) so the pre-change
behaviour remains reproducible without touching the delivered tree.

Test-suite pre-image: only its hash and line count are recorded (above, from the preceding card's receipt).
It was never committed to git and no backup copy exists, so a byte-level test diff cannot be reproduced -
recorded honestly as deviation D3 rather than reconstructed or approximated.

Verified untouched by this card:

| Path | SHA-256 | Lines |
|------|---------|-------|
| `control_plane/task_dispatcher.py` | `3d72543ceafbeaeb340f5f436395105eb4d75cb37709e10b52c8e0f8c00f65d8` | 769 |
| `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` | `bf35e9068deca86562861c89a03bf4165a374ee95986d33c2f3976a78fb9f7e3` | 70 |

The dispatcher hash equals the value recorded by the preceding installation card; both values are unchanged.
The policy text hash equals the value the preceding policy card recorded, i.e. this card did not touch the
queue policy text, which its forbidden list requires.

## 4. Test commands and results

All runs used `PYTHONDONTWRITEBYTECODE=1` and `-p no:cacheprovider` so that neither bytecode nor cache state is
written by verification.

```
$ PYTHONDONTWRITEBYTECODE=1 python3 -m pytest tests/test_hermes_dispatcher_bridge.py -q -p no:cacheprovider
bridge=0

$ PYTHONDONTWRITEBYTECODE=1 python3 -m pytest tests/test_control_plane_state_machine.py -q -p no:cacheprovider
state_machine=0

$ PYTHONDONTWRITEBYTECODE=1 python3 -m pytest tests/test_hermes_dispatcher_bridge.py tests/test_control_plane_state_machine.py -q -p no:cacheprovider
92 passed, exit 0
```

- `tests/test_hermes_dispatcher_bridge.py`: **57 passed** (28 test functions before this card, 36 after), exit 0
- `tests/test_control_plane_state_machine.py`: **35 passed**, exit 0
- Envelope-focused selection (`-k "envelope or scope or root"`): 25 selected, all passed
- Collection count verified with `--collect-only -q`: 57 node ids in the bridge suite

## 5. Scope proof

Declared target set (6 paths) and the files actually written (6 paths) are the **same set**; there is no
seventh write.

Zero-write proofs, measured rather than asserted:

1. **This card's own request** - `hermes_dispatcher_bridge.py --dry-run` against
   `queue/inbox/POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1__INBOX.md`:
   `status=dry_run_ready`, `decision=DISPATCH`, `exit=5`, 21 checks, 0 failed; control-plane tree hashed
   before and after the run: `new=[] removed=[] changed=[]`.
2. **V1-3 request, both bridge versions** - two scratch copies of the tree (never the repository), each hashed
   before and after its run: `changed-by-run=[]` in both cases (section 9).

Baseline accounting: `/tmp/pol_before.txt` (170 path/hash rows, taken before the preceding policy card) compared
against a fresh full-tree hash of the delivered state (`find control_plane -type f | sort | xargs shasum -a 256`,
178 rows):

- file count: 170 -> **178**; added **8**, removed **0**, content-changed **4**
- added: the preceding `POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1` card's four lifecycle and receipt files,
  plus this card's inbox, ready, active and this receipt
- content-changed, each with a named cause: `hermes_dispatcher_bridge.py` (this card, authorized),
  `queue/POLARIS_QUEUE_DISPATCH_POLICY.md` (preceding card, authorized there; untouched by this card), and the
  two restored bytecode files (this card's deviation D1)
- no path recorded in the baseline is missing, and no fifth content change exists

No `tasks/pending/` card was created (`control_plane/tasks/pending/` is empty); the dispatcher was never
invoked outside `--dry-run`; no agent binary other than `/bin/echo` was used, and in dry-run the agent is never
invoked at all.

Evidence artifacts (outside the repository, hashes for verification):

| Artifact | SHA-256 | Lines |
|----------|---------|-------|
| `/Users/kaka/.hermes/cache/scratch/align_final/gate_self.json` | `01c9e7b02fabfbc6d5ba53319a31af12a52406396b25d68897d8ec356f48f2a2` | 145 |
| `/Users/kaka/.hermes/cache/scratch/align_final/v13_before.json` | `b6406c66fded3fc6cecaa5d94e935792b357e2522a8baedf0759e3325ae89826` | 160 |
| `/Users/kaka/.hermes/cache/scratch/align_final/v13_after.json` | `c2cbfee5f941f6a1ab2d194d73177056851ef792e61b0f1c1289c2c45fc012f2` | 145 |
| `/Users/kaka/.hermes/cache/scratch/align_final/align_bridge.diff` | `e488721990d8365f898db79bc1a50f478954456b21be1900863c396a26bfe761` | 121 |

## 6. What the change does, and what it leaves alone

Changed:

- New constants next to the approval ceiling: `CLASS_B_SCOPE_ROOTS = ("control_plane/", "tests/", "docs/")`
  and `SCOPE_ENVELOPE_CHECK = "scope.inside_class_b_envelope"`.
- New helper `_scope_envelope_root(value)`: separator-anchored textual test. A declared path must start with one
  of the three roots *in full*, so `tests_old/x.py`, `docs_archive/x.md` and a bare `tests` stay outside the
  envelope.
- `_path_shape_violation()` now rejects a path when `_scope_envelope_root()` returns `None`, with message
  `path must stay inside the Class-B scope envelope (control_plane/, tests/, docs/)`.
- The scope check label emitted by the gate is `scope.inside_class_b_envelope`; the module docstring, the
  card template non-goal/stop-condition lines and the check detail text now name the three-root envelope.
- The bridge's own generated card template no longer says "No writes outside control_plane/".

Unchanged (verified by diff and by tests): protected-domain detection and its six domains, `READ_ONLY` /
`PROPOSAL_ONLY` restriction, `execution_authorized is False` requirement, approval ceiling, authorization
metadata and `authorization_ref` existence/normalization, expiry handling, duplicate-`task_id` refusal and
`--overwrite` audit path, receipt paths and bridge contract version, single-card dispatch, the refusal to sweep
the pending queue, absolute-path and traversal rejection, and `--dry-run` zero-write behaviour.

## 7. Acceptance criteria - mapping

| # | Criterion (card) | Status | Evidence |
|---|------------------|--------|----------|
| 1 | Bridge supports exactly `control_plane/`, `tests/`, `docs/` for Class-B scope | met | `CLASS_B_SCOPE_ROOTS` is a 3-tuple with no other root; `test_envelope_admits_every_permitted_root` (parametrized over the three roots) passes; `test_paths_outside_the_envelope_are_rejected_before_agent_invocation` (parametrized) refuses everything else |
| 2 | Gate label is `scope.inside_class_b_envelope` | met | `gate_self.json` scope check: `{"name": "scope.inside_class_b_envelope", "ok": true, "detail": "every declared path stays inside the Class-B scope envelope (control_plane/, tests/, docs/)"}`; the string `inside_control_plane` no longer occurs anywhere in the bridge (grep, 0 hits); `test_gate_labels_the_scope_check_as_the_class_b_envelope` passes |
| 3 | Positive tests exist for all three permitted roots | met | `test_envelope_admits_every_permitted_root` (3-parametrized cases) and `test_path_shape_violation_admits_the_three_roots` (3-parametrized cases), plus `test_envelope_admits_a_request_declaring_tests_and_docs_together` |
| 4 | Negative tests exist for `output/`, external roots, absolute paths, traversal, protected domains | met | `test_declared_scope_outside_the_envelope_is_rejected`, `test_paths_outside_the_envelope_are_rejected_before_agent_invocation` (includes `output/...`), `test_absolute_and_traversal_paths_are_rejected_before_agent_invocation`, `test_protected_domains_are_rejected_even_under_an_allowed_root`, `test_path_shape_violation_refuses_malformed_and_out_of_envelope_paths` |
| 5 | Both test suites pass | met | section 4: 57 passed and 35 passed, exit 0 for each |
| 6 | V1-3 inbox dry-run no longer reports scope failures for `tests/` or `docs/` | met | section 9: 0 scope failures after, 4 before; the card's stop condition covering this case did not trigger |
| 7 | `control_plane/task_dispatcher.py` byte-identical before and after | met | section 3: `3d72543ceafbeaeb340f5f436395105eb4d75cb37709e10b52c8e0f8c00f65d8` before and after |
| 8 | No real Hermes/LLM invocation | met | every run used `--hermes-bin /bin/echo` and `--dry-run`; no API key or model call is present in any command or artifact; the bridge never spawns an agent in dry-run |
| 9 | No pending card or production/control state changed | met | zero-write proofs (section 5); `tasks/pending/` empty; control-plane tree byte-stable across every run |
| 10 | Receipt includes hashes, exact test results, scope proof, before/after V1-3 result | met | this document: sections 2-3 (hashes), 4 (exact results), 5 (scope proof), 9 (before/after) |

## 8. Required tests - mapping

| Card item | Covered by |
|-----------|-----------|
| 1. allowed path under `control_plane/` passes | `test_envelope_admits_every_permitted_root[control_plane/...]` |
| 2. allowed path under `tests/` passes | `test_envelope_admits_every_permitted_root[tests/...]` (new behaviour) |
| 3. allowed path under `docs/` passes | `test_envelope_admits_every_permitted_root[docs/...]` (new behaviour) |
| 4. `output/anything` rejected before agent invocation | `test_paths_outside_the_envelope_are_rejected_before_agent_invocation[output/...]` |
| 5. path outside all three roots rejected | same test, external-root and sibling-prefix cases |
| 6. absolute path rejected | `test_absolute_and_traversal_paths_are_rejected_before_agent_invocation` |
| 7. parent traversal rejected | same test; also `_path_shape_violation` unit case |
| 8. protected domain rejected even under an allowed root | `test_protected_domains_are_rejected_even_under_an_allowed_root` (parametrized over the six domains) |
| 9. existing bridge tests remain green | 57 passed, exit 0 |
| 10. control-plane state-machine tests remain green | 35 passed, exit 0 |
| 11. V1-3 dry-run: `tests/` and `docs/` no longer fail on scope | section 9 (before/after, same request, same root, same flags) |
| 12. dry-run zero-write proven by hashing the full control_plane tree before/after | section 5, proofs 1 and 2 - `changed-by-run=[]` in every run |

Test functions added or adjusted by this card (names as they exist in the suite):

- `test_declared_scope_outside_the_envelope_is_rejected`
- `test_envelope_admits_every_permitted_root`
- `test_envelope_admits_a_request_declaring_tests_and_docs_together`
- `test_gate_labels_the_scope_check_as_the_class_b_envelope`
- `test_paths_outside_the_envelope_are_rejected_before_agent_invocation`
- `test_absolute_and_traversal_paths_are_rejected_before_agent_invocation`
- `test_protected_domains_are_rejected_even_under_an_allowed_root`
- `test_path_shape_violation_refuses_malformed_and_out_of_envelope_paths`
- `test_path_shape_violation_admits_the_three_roots`

## 9. Before/after outcome for `POLARIS-HERMES-DISPATCH-BRIDGE-INSTALL-V1-3`

Method: two scratch copies of the repository's `control_plane/` and `tests/` trees, one carrying the
byte-verified pre-image bridge and one carrying the delivered bridge. Same request file, same
`--control-plane-root` shape, same flags (`--dry-run --hermes-bin /bin/echo --quiet`), `PYTHONDONTWRITEBYTECODE=1`.
The repository itself was not touched by either run.

| | Before (pre-image `6fd6f1a0…`) | After (delivered `73d418ca…`) |
|---|---|---|
| status | `dry_run_rejected` | `dry_run_ready` |
| decision | `REJECT` | `DISPATCH` |
| exit code | 2 | 5 |
| checks reported | 24 | 21 |
| failures | **4** - all `scope.inside_control_plane` | **0** |
| scope-root failures | `tests/test_hermes_dispatcher_bridge.py` ×2, `docs/hermes_dispatcher_bridge.md` ×2 | none |
| tree changed by the run | `[]` | `[]` |

Check-count note: the pre-change code emitted one failing per-path scope check (four declared paths outside
`control_plane/`, hence four failures and no aggregate pass check); the aligned code emits a single aggregate
`scope.inside_class_b_envelope` check, which passes. 24 → 21 is the arithmetic consequence of that, not a
removal of any other check: the 20 non-scope checks are identical on both sides.

This is the decisive measurement for acceptance criterion 6 and for the card's stop condition: the V1-3 request
no longer fails because `tests/` or `docs/` sit outside the scope envelope. It is *not* a statement about the
V1-3 card's other governance questions, which remain the controller's to decide.

## 10. Deviations, and out-of-scope artifacts touched

**D1 - pre-existing bytecode cache removed, then restored non-identically (self-reported).**
During housekeeping of bytecode created by earlier verification runs, two pre-existing cache files were
removed along with it:

- `control_plane/runtime/__pycache__/polaris_dashboard.cpython-313.pyc`
- `control_plane/backups/20260923-185328__POLARIS-BASELINE/runtime/__pycache__/polaris_dashboard.cpython-313.pyc`

Both are compiled from `runtime/polaris_dashboard.py`
(sha256 `cc5d4be5f53a4b70087a644ca5cf4004723aab72214695509bc81d6e5f20d410`, identical in the live tree and in
the baseline backup). Original hashes as recorded in the pre-change baseline, identical for both paths:
`55564c5af7e6c16477397f1582b57e7e2306653a24a5f0e1faa3038d6052cd5d`.

Restored state, identical for both paths: `d9ec3f11d4bfec7783819ce391f950cf223ac85275e2f6328e3e00acae45d877`,
19,245 bytes - recompiled from the frozen sources with the live source path as `co_filename`, then copied into
the backup snapshot exactly as the snapshot itself was made (the two original files were byte-identical to each
other, which is what a verbatim copy of a bytecode directory produces).

Why the original bytes cannot be reproduced: a `.pyc` embeds the source path and the compiler/interpreter build
behind it. Recompiling from identical sources here yields a stable but different digest across all three
invalidation modes tried, i.e. the original was produced by a bytecode writer this environment does not
reproduce. The file is a cache: covered by `.gitignore` line 26, regenerated automatically by the interpreter on
next import, and never read as a record. No functional effect is claimed or observed. **Controller decision
requested** - accept the functional restoration, or require the card to be re-opened/re-scoped if byte-exact
preservation of pre-existing bytecode is a standing requirement (in which case the housekeeping rule "remove
bytecode" needs an exception for pre-existing files).

**D2 - pytest cache bookkeeping updated (self-reported).**
`.pytest_cache/v/cache/nodeids` (mtime 2026-09-24 19:28:35) and `lastfailed` (mtime 18:56:21) in the repository
root are pre-existing files (the cache directory dates from 2026-06-13) that test runs update. The last suite run
updated `nodeids` **even though it passed `-p no:cacheprovider`**: the suite itself nests a pytest invocation for
the state-machine tests (`tests/test_hermes_dispatcher_bridge.py` line 546,
`[sys.executable, "-m", "pytest", "-q", "tests/test_control_plane_state_machine.py"]`), and the parent's plugin
flag does not reach a child process. `.pytest_cache/` is in `.gitignore` line 29; the files
carry no repository content and no control-plane meaning. Deleting the directory was rejected as a worse
option: it is not my artifact to remove.

**D3 - the test suite's pre-change image is not recoverable.**
`tests/test_hermes_dispatcher_bridge.py` was never committed to git and no backup copy exists, so the
pre-change file cannot be reconstructed and a byte-level test diff cannot be produced. Recorded as a fact
instead of approximated: pre-change hash `cb8f78e04fd2642f3566834f207fb2e5bd3510b37d63eaa792b9af641916fe99`,
789 lines, 28 test functions (both figures from the preceding card's receipt); post-change
`abdb18fdf5e604d5f9e7ec932460fd5b3790bd4db510ff4f804d7b4be2428139`, 940 lines, 36 test functions
(measured). The rollback instruction in section 11 covers this case.

**D4 - not a deviation, recorded to prevent misreading.**

`control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md` appears in the "changed since baseline" list. That
change was made by the preceding `POLARIS-QUEUE-POLICY-CLASS-B-REPO-ENVELOPE-V1` card under its own
authorization; this card neither read-modified nor re-wrote it (hash unchanged before and after this card:
`bf35e9068deca86562861c89a03bf4165a374ee95986d33c2f3976a78fb9f7e3`).

**D5 - bytecode cache written by the suite's own subprocess probes, removed (self-reported; expected behaviour).**
Running the bridge suite writes `control_plane/__pycache__/hermes_dispatcher_bridge.cpython-313.pyc`
(56,598 bytes). Cause, located rather than inferred: the suite launches child interpreters with a **sanitized
environment** - `run_bridge()` passes `{"PATH", "HOME", "PYTHONPATH"}` (lines 229-250) and the environment
mutation probe does the same (lines 875-880) - so a `PYTHONDONTWRITEBYTECODE=1` exported by the parent never
reaches them, and the probe child imports the bridge as a module (`module.main([...])`), which caches its
bytecode next to the source. This is a property of running the suite, not of the deliverable, and the artifact is
gitignored (`.gitignore` line 26). It was removed after the final verification run so that the tree accounting in
section 5 (178 files, 8 added, 0 removed, 4 changed) describes exactly the delivered state. It will reappear
verbatim on the next run of the suite; that is expected and is not a defect in this change. Reported rather than
silently cleaned, because a write outside the declared scope - even a gitignored cache artifact - is something
the controller is entitled to see.
Standing lesson: parent-only `PYTHONDONTWRITEBYTECODE=1` is not sufficient for a suite that sanitizes child
environments; either pass the variable through in the harness or treat the artifact as expected and clean it after
the run.

Apart from D1 and D5 - both cache artifacts, both now in their intended state - nothing outside the six declared
paths was created, modified, moved, renamed or deleted. No queue, ready,
active, task, receipt or runtime *record* was modified: the pre-existing queue/ready/active/task/receipt file
hashes that this card's baseline recorded are unchanged, and `tasks/pending/` is empty.

## 11. Rollback

1. Restore the bridge from the byte-verified pre-image outside the repository:
   `cp /Users/kaka/.hermes/cache/scratch/preimage/hermes_dispatcher_bridge.py control_plane/hermes_dispatcher_bridge.py`
   -> expected sha256 `6fd6f1a011c9eee679e107605e8ec25c65fc30dd3c90a1d4fd6fd44482844d48`.
2. Revert `tests/test_hermes_dispatcher_bridge.py` to
   `cb8f78e04fd2642f3566834f207fb2e5bd3510b37d63eaa792b9af641916fe99` by reversing the recorded changes:
   drop the nine envelope tests listed in section 8, restore the single assertion that expected
   `scope.inside_control_plane`, and restore the parameter list and helper names that referenced the
   pre-alignment checks. (**D3**: no stored copy exists, so this step is a code revert, not a file restore.)
3. Delete the four files this card creates (`queue/inbox/...__INBOX.md`, `queue/ready/...__READY.md`,
   `active/....md`, `receipts/...__RECEIPT.md` for `POLARIS-HERMES-BRIDGE-CLASS-B-ENVELOPE-ALIGNMENT-V1`).
4. Optional, only if the controller rules against D1's functional restoration: delete the two restored
   bytecode files (they regenerate on next import).

Nothing else is touched by this card, so steps 1-3 are a clean revert of the delivered change. After rollback
the V1-3 request returns to `REJECT` / exit 2 with the four `scope.inside_control_plane` failures documented in
section 9.

## 12. Open items for the controller

1. **D1 ruling** (bytecode restoration, section 10) - the only unresolved item in this card.
2. **V1-3 release**: the installation card can now clear its scope gate; whether it may move out of
   `awaiting_approval` is a separate governance decision that this card deliberately does not make on its own.
3. **Single source of truth**: policy text and the implemented envelope are now equal, but neither is generated
   from the other, so they can drift again. A durable mechanism (a test that parses the policy's allowlist and
   compares it to `CLASS_B_SCOPE_ROOTS`, or a generated constant) would close that class of defect; it needs its
   own authorization.
