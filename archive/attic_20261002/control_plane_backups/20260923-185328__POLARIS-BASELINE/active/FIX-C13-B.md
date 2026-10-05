# FIX-C13-B — Writer Provenance / C13 Audit Reliability

- Status: ACCEPTED__CLOSED
- Owner: Kaka
- Created: 2026-09-23
- Scope class: Audit/control-plane reliability only
- Canonical repository: /Users/kaka/stock 0518/adaptive_factor_search

## System purpose

This repository is a risk-controlled, auditable, iterative A-share mid/short-term decision system.

Its relevant layers are:

1. Data and facts: current market, financial, holdings, and trading facts.
2. Scoring and candidates: score_v3 and its computed candidate outputs.
3. Risk and action: independent risk controls and action guide translate scores into bounded actions.
4. Audit and learning: lenses, paper/AB tracks, performance feedback, and diagnostics.
5. Control plane: task authorization, sandboxing, testing, review, deployment, and rollback.
6. Provenance/C13: verifies audit-output writer legitimacy and temporal consistency.

C13/provenance improves audit evidence reliability only. It does NOT validate strategy efficacy,
data freshness, risk suitability, position sizing, or trading authorization.

## Task objective

Fix C13 false positives caused by legitimate multiple writers within a refresher window.

Approved behavior:

- Add nested provenance to ml_rank_lens.json and triad_board.json.
- Add timezone-aware generated_at and shared writers[] ledger to audit_lens_last_run.json.
- Allow C13 to prefer provenance.written_by against approved KNOWN_WRITERS.
- Preserve legacy mtime/refresher-window behavior when provenance is absent.
- Unknown writer remains WARN, not FAIL.
- Preserve triad_board.asof semantics and existing production fields.

## Explicit non-goals

This task must NOT:

- Change score_v3 mathematics, ranking logic, factor weights, or production selection behavior.
- Change risk controls, action guide, holdings, trades, or portfolio state.
- Change production scheduling, publication strategy, or broader day-chain orchestration.
- Treat a C13/provenance pass as evidence that data, strategy, or trade action is valid.
- Expand provenance coverage beyond approved scope without a separate task and approval.

## Approved implementation scope

Deployed files:

- feedback/ml_rank_lens.py
- triad_dispatch.py
- refresh_audit_lenses.sh
- daily_sanity_check.py
- tests/test_fix_c13_b_writer_provenance.py

Approved design:

- Nested provenance object.
- Direct provenance coverage: ml_rank_lens.json and triad_board.json.
- Indirect coverage for a_stock_ml_lens.json and kronos_lens.json through refresher shared writers[] ledger.
- Provenance history cap: 10 entries per directly covered JSON.
- Shared refresher ledger cap: 50 entries.
- Approved direct writers:
  - ml_rank_lens.json -> feedback/ml_rank_lens.py
  - triad_board.json -> triad_dispatch.py
- Refresher ledger writer: refresh_audit_lenses.sh.

## Completed evidence

- Sandbox implementation reviewed and deployed to formal repository.
- Formal deployment hashes:
  - feedback/ml_rank_lens.py:
    e62c7f002362df05260928f26f71141b7871112cc4c5d59b1029201b355c1b05
  - triad_dispatch.py:
    3beeb4e2003480bea8bf054d925106b0c1b58463e025964a99ecfebf4398783b
  - refresh_audit_lenses.sh:
    8d9de499c29dd90f9360692ebf6c5c672ad4b94b3eaffbc71bfb8dd83cdc41c8
  - daily_sanity_check.py:
    502be85f42fd7c3e6a54a9f906252e6b185c4a567882ce13f22e355d9e05ccd6
  - tests/test_fix_c13_b_writer_provenance.py:
    aeae1fcb0a6ad2c290bbb554c00faa567331e94f147d95d25e57939bd55c481f
- Formal-repository directed test passed:
  PYTHONDONTWRITEBYTECODE=1 /Users/kaka/miniconda3/bin/python -m pytest
  tests/test_fix_c13_b_writer_provenance.py -q -p no:cacheprovider
- Result: 27 passed.

## Current state

- Code deployment: COMPLETE.
- Offline directed validation: COMPLETE (27 passed).
- Existing target output artifacts migrated to provenance schema: COMPLETE.
- Authorized refresher run: COMPLETE (2026-09-23; 9 success, 0 failure, 0 missing, 1 skipped).
- Runtime provenance validation: COMPLETE.
- Runtime C13 closed-loop validation: COMPLETE (C13 PASS).
- Trading/day-decision-chain validation: OUT OF SCOPE; not implied by this acceptance.

## Mandatory stage gates

### Gate A — Read-only baseline and recovery preparation

Before any refresher execution:

- Record current relevant output metadata and SHA-256.
- Determine whether any current output must be preserved.
- Confirm no competing day chain, scheduler, or human writer is active.
- Create a timestamped recovery copy of only affected audit outputs.
- Do not infer trading permission from this gate.

### Gate B — Explicit refresher authorization

Requires explicit Kaka authorization to overwrite audit outputs.

A refresher execution is a real production-audit write. It can update lens outputs and
audit_lens_last_run.json; it is not a read-only smoke test.

### Gate C — Runtime provenance validation

After one authorized refresher run, verify:

- audit_lens_last_run.json.generated_at has an ISO-8601 timezone offset.
- audit_lens_last_run.json contains writers[] and this run's refresher entry.
- ml_rank_lens.json has valid nested provenance written by feedback/ml_rank_lens.py.
- triad_board.json has valid nested provenance written by triad_dispatch.py.
- triad_board.asof remains present and semantically unchanged.

### Gate D — C13 closed-loop validation

Requires separate explicit authorization to run daily_sanity_check.py.

Validate:

- Approved writers do not create a false second-writer warning.
- Unknown writer remains WARN.
- Legacy no-provenance artifacts retain legacy fallback behavior.
- A C13 PASS proves audit-writer provenance logic only, not strategy or trade validity.

## Stop conditions

Stop and request review if:

- A task would write holdings, trades, score_v3, risk controls, action guide, scheduling,
  publication strategy, or any non-approved business output.
- A required provenance field, timezone offset, writer identity, or expected ledger entry is absent.
- A refresher lens fails, required data is stale/missing, or an unexpected file changes.
- A concurrent writer or day-chain state cannot be ruled out.
- Any proposed next action cannot be tied to a gate above.

## Next allowed action

Gate A only: perform a read-only baseline inventory plus recovery-plan proposal.

No refresher, daily sanity check, day chain, trading, scheduling, holdings update, or scoring change
is authorized by this task card.

## Acceptance closure

- Closed at: 2026-09-23T13:26:41+08:00
- Final status: ACCEPTED__CLOSED
- Scope accepted: FIX-C13-B writer-provenance and C13 audit-reliability behavior only.

### Evidence

- Offline directed test: `tests/test_fix_c13_b_writer_provenance.py` — 27 passed.
- Gate A baseline report:
  `control_plane/baselines/FIX-C13-B/gate_a_baseline_20260923_131445.md`
  SHA-256: `493ce57d36d6e8eb42aafb7596128bc293cd207b267bd3d454e80b6cbdfd00f0`
- Gate B baseline backup:
  `control_plane/backups/FIX-C13-B/20260923_131629/`
- Gate B refresh log:
  `control_plane/baselines/FIX-C13-B/gate_b_refresh_20260923_131629.log`
  Result: 9 success, 0 failure, 0 missing, 1 skipped; exit 0.
- Gate C runtime report:
  `control_plane/baselines/FIX-C13-B/gate_c_runtime_validation_20260923_132102.md`
  Initial result: 14 passed, 2 failed because `triad_board.json` is not written by
  `refresh_audit_lenses.sh`; this was resolved by the separately authorized board-only path.
- Gate C-triad backup:
  `control_plane/backups/FIX-C13-B/triad_only_20260923_132412/`
- Gate C-triad run log:
  `control_plane/baselines/FIX-C13-B/gate_c_triad_20260923_132412.log`
  Result: exit 0.
- Gate C-triad recheck: PASS:
  `triad_board.json` changed, preserved `asof`, and contains nested provenance:
  `written_by=triad_dispatch.py`, timezone-aware `written_at`, run ID, source as-of,
  signal date, and non-empty writer history.
- Gate D daily sanity log:
  `control_plane/baselines/FIX-C13-B/gate_d_daily_sanity_20260923_132527.log`
  Result: exit 0; `[C13] 最新一份数据源 — PASS`:
  4 lenses signal-date aligned to data day `20260922`; writer attestation accepted.

### Accepted behavior

- `ml_rank_lens.json` records nested provenance written by `feedback/ml_rank_lens.py`.
- `triad_board.json` records nested provenance written by `triad_dispatch.py` while retaining `asof`.
- `audit_lens_last_run.json` records timezone-aware `generated_at` and shared `writers[]`.
- C13 accepts approved writers, retains fallback behavior for no-provenance artifacts, and treats
  unknown writers as WARN rather than FAIL.

### Non-implications

This acceptance does NOT validate or authorize strategy efficacy, data tradability, score_v3 changes,
risk-control changes, action-guide changes, holdings, trades, portfolio sizing, production scheduling,
or any broader daily decision-chain change.

### Residual independent warnings

The Gate D warnings below are not FIX-C13-B defects and remain separate work items:

- C2: audit-only taxonomy coverage gaps.
- C4: single-name concentration warning (凯莱英 28.4%).
- C12: stale plan/override content requires manual review before relying on planned/do_not_open.

