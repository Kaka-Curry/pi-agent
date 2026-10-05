# POLARIS-NAMING-REGISTRY

- Task ID: POLARIS-NAMING-REGISTRY
- Status: COMPLETED
- Approval class: B
- Authorized: 2026-09-23T16:03+08:00
- Executor: Hermes
- Controller: Polaris Control Plane

## Objective

Register the POLARIS system identity and align the specified control-plane document titles and identifiers without changing historical task identifiers, paths, or business artifacts.

## Exact scope

- Create `control_plane/POLARIS_SYSTEM_IDENTITY.md`.
- Make the explicitly authorized title and system-identifier edits to the three named control-plane documents.
- Update only the named intake and route records.
- Create this active task card.

## Non-goals

- No writes outside `control_plane/`.
- Do not restore, overwrite, or delete existing backups.
- Do not write `output/`, `data/`, or `feedback/`.
- Do not write PIT snapshots, `dual_account_holdings.json`, holdings, trades, rankings, scoring, risk mathematics, scheduling, apply actions, publication strategy, or other business state.
- Do not rename historical task IDs, paths, or business artifacts.

## Verification gates

- Verify every changed path is under `control_plane/`.
- Produce SHA-256 digests for all target files.
- Produce a scoped Git diff stat.
- Verify the number of changed files outside `control_plane/` is zero for this task.
- Stop without scope expansion upon any scope or approval-class conflict.

## Closeout

- Completed at: 2026-09-23T18:40:14+08:00
- Acceptance receipt: `control_plane/receipts/POLARIS-NAMING-REGISTRY__A-CLOSEOUT.md`
- Result: All declared A-stage target files verified inside `control_plane/`; closeout completed without scope expansion.
