# Queue Lifecycle Governance

## Scope

This document formalizes the control-plane governance rules for task state, queue bucket, write authority, reassignment, and approval boundaries. It is read-only governance: it does not modify historical task facts and does not authorize execution by itself.

## Canonical buckets

The canonical task buckets are:

- `pending`
- `running`
- `completed`
- `awaiting_approval`
- `failed`

These buckets are both directory buckets under `control_plane/tasks/` and the canonical values of `task.status`.

## Status to bucket mapping

| task.status | canonical bucket | terminal | meaning |
|---|---|---:|---|
| `pending` | `pending` | no | Task is proposed, queued, or waiting for dispatch eligibility. |
| `running` | `running` | no | Task has an active execution owner or active dispatcher-controlled attempt. |
| `awaiting_approval` | `awaiting_approval` | yes | Task work is paused pending explicit human approval before any further state-advancing action. |
| `completed` | `completed` | yes | Task has satisfied its declared acceptance boundary and no further execution is required. |
| `failed` | `failed` | yes | Task attempt terminated without satisfying acceptance and requires explicit recovery or re-issue. |

Rule: the directory bucket and `task.status` should match. Directory location is an operational view; `task.status` is the semantic fact. Divergence is an audit issue, not an alternate truth source.

## Queue relation

Queue bucket and scheduler-facing terms map as follows:

| scheduler term | lifecycle interpretation |
|---|---|
| `inbox` | Pre-normalization intake. Not yet a canonical lifecycle status. Items here must normalize into `pending` before normal dispatch semantics apply. |
| `ready` | A dispatchable subset of `pending`, gated by dependencies, approval class, authorization, and resource readiness. |
| `running` | Equivalent to canonical `running`. |
| `completed` | Equivalent to canonical `completed`. |
| `failed` | Equivalent to canonical `failed`. |

Rule: `ready` is not a durable task.status. It is a derived scheduler eligibility view over `pending` tasks.

## Allowed transitions

| from | to | allowed | notes |
|---|---|---:|---|
| `pending` | `running` | yes | Normal dispatch start. |
| `pending` | `awaiting_approval` | yes | Human or governance gate blocks execution pending approval. |
| `pending` | `failed` | yes | Validation or setup failure before meaningful execution. |
| `pending` | `completed` | yes | Allowed only for proposal-only / administrative closeout with explicit authority trail. |
| `running` | `completed` | yes | Normal successful completion. |
| `running` | `failed` | yes | Attempt failed or aborted without acceptance. |
| `running` | `awaiting_approval` | yes | Mid-flight escalation requiring explicit human decision. |
| `running` | `pending` | yes | Requeue allowed only when execution is intentionally reset and ownership is cleared. |
| `awaiting_approval` | `pending` | yes | Approval denied, deferred, or sent back for re-queue. |
| `awaiting_approval` | `running` | yes | Approval granted and dispatch resumed. |
| `awaiting_approval` | `failed` | yes | Approval path terminated negatively. |
| `failed` | `pending` | yes | Explicit retry / recovery / requeue path. |
| `failed` | `running` | yes | Immediate supervised retry with explicit operator intent. |
| `completed` | `pending` | no | Completed is terminal; reopen only by creating a new task or explicit one-time administrative override. |
| `completed` | `running` | no | Disallowed absent one-time administrative override. |
| `completed` | `failed` | no | Disallowed; post-hoc failure should be a new incident or audit record. |
| `awaiting_approval` | `completed` | no | Approval itself is not completion; a separate completion act is required. |

## Terminal-state conditions

### completed

A task may be marked `completed` only when all of the following are true:

1. The task's declared acceptance boundary is satisfied, or an explicitly documented administrative closeout was approved.
2. There is a durable authority trail, such as `status_authority`, receipt evidence, or explicit status history.
3. No further execution step is required for the same task identity.

### awaiting_approval

A task may be marked `awaiting_approval` only when:

1. A concrete approval decision is needed from a human or designated approval gate.
2. The next state-advancing step is blocked on that approval.
3. The approval question is narrower than full task execution and is documented in task context.

### failed

A task may be marked `failed` only when:

1. The current attempt cannot satisfy acceptance within the present execution path.
2. The failure condition is durable enough to require retry, reassignment, or replacement.
3. Evidence of the failure or termination reason is captured in receipt, history, or operator note.

## Write authority

| field or action | primary authority | secondary authority | notes |
|---|---|---|---|
| `task.status` during active dispatch | dispatcher-controlled execution authority | none | Execution path owns state advancement while a task is actively running. |
| `status_authority` | dispatcher / receipt writer | none | Must identify the fact source that justified the status. |
| `status_history` append | dispatcher or approved admin repair path | none | History is append-oriented evidence, not a freeform rewrite log. |
| directory bucket placement | control-plane maintenance / dispatcher archival path | audited admin repair path | Directory movement must reflect canonical status, not replace it. |
| `execution_authorized` | human / governance approval authority | none | This is an approval gate, not an execution result. |
| reassignment / owner handoff | dispatcher with explicit operator intent | human operator | Must preserve history and clear stale running ownership before reuse. |

Rule: receipts and status history are stronger evidence than raw directory placement. Directory placement is a projection that must be reconciled to semantic state.

## Reassignment and fallback rules

1. Reassignment is only allowed from `pending`, `running`, or `failed`.
2. Reassignment from `running` requires clearing or superseding the active execution owner and recording the handoff basis.
3. Reassignment must not silently rewrite acceptance, approval class, or execution scope.
4. Fallback from `running` to `pending` means re-queue, not silent success.
5. Completed tasks are not reassigned; replacement work should use a new task identity unless a one-time admin override is explicitly approved.

## Approval boundary

`awaiting_approval` and `execution_authorized` are related but not interchangeable.

| concept | meaning |
|---|---|
| `execution_authorized` | Boolean or gate fact indicating whether execution is currently allowed. |
| `awaiting_approval` | Lifecycle state indicating the task is blocked pending approval before the next state-advancing action. |

Rules:

- A task can be `pending` with `execution_authorized = false`; this means it is not yet dispatchable, but has not been actively escalated into approval workflow.
- A task in `awaiting_approval` should generally have execution blocked until approval resolves.
- Approval grant changes dispatch eligibility; it does not itself prove completion.
- Approval denial may return a task to `pending`, leave it parked, or move it to `failed` depending on governance outcome.

## Governance interpretation rules

1. `task.status` is the canonical lifecycle fact.
2. Directory bucket should mirror `task.status` and is auditable for drift.
3. `ready` is derived scheduler eligibility, not a stored status.
4. Terminal statuses are `completed`, `awaiting_approval`, and `failed`.
5. Any exception path must carry an explicit authority trail in history or receipt evidence.

## Notes for validation tooling

Validation tooling should:

- detect directory/status drift,
- detect non-terminal status in terminal buckets,
- distinguish manual-review candidates from auto-resolvable drift,
- avoid rewriting historical facts automatically unless a documented authority rule allows it.
