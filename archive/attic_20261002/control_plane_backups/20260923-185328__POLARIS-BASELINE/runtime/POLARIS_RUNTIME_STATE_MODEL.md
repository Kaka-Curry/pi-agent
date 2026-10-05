# POLARIS Runtime State Model

- System: 北极星系统 / Polaris System
- State model status: ACTIVE
- Established by: POLARIS-C-RUNTIME-FRAMEWORK

## State objects

| Object | Canonical path/pattern | Primary fields |
|---|---|---|
| Active task | `control_plane/active/*.md` | Task ID, status, scope, non-goals, acceptance |
| Route record | `control_plane/runtime/routes/*.route.md` | Route status, executor, stop conditions, completion |
| Receipt | `control_plane/receipts/*.md` | Completion status, hashes, scope proof |
| Progress board | `control_plane/runtime/POLARIS_PROGRESS.md` | Stage status, progress, ETA, blockers, next steps |
| Registry / governance | `control_plane/registry/*.md`, `control_plane/governance/*.md` | Canonical names and rules |

## Lifecycle

`READY -> EXECUTING -> COMPLETED` for tasks.

`PENDING -> READY -> IN_PROGRESS -> COMPLETED` for stages.

## Heartbeat model

- Dashboard heartbeat: API and page refresh remain available.
- Task heartbeat: only task-related file changes or progress-board updates count as task progress.
- A task is `OVERDUE` when its ETA window expires without matching task-heartbeat evidence.
- A task is `BLOCKED` only when blockers are substantive, not when the dashboard itself is merely alive.

## Evidence model

- Every completion requires a receipt.
- Every receipt must reference its declared target set.
- Hashes and scope proof attach to the receipt, not only to chat output.
