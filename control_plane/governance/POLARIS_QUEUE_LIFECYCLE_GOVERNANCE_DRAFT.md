# Polaris Queue Lifecycle Governance Draft

- Status: APPROVED FOR IMPLEMENTATION
- Scope: `control_plane/` only
- Related task: `CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE`
- Date: 2026-09-26
- Purpose: Define one authoritative lifecycle for file-backed Polaris task cards while preserving the existing Runtime State Model.

## Decision intent

This draft resolves divergences between a task card's JSON `status`, its directory bucket, its authorization metadata, and its closeout evidence. It does not authorize business-state changes, live execution routing, or writes outside `control_plane/`.

The existing Runtime State Model remains authoritative for legacy active-task and stage lifecycles. This draft governs JSON task cards stored beneath `control_plane/tasks/` and provides a compatibility mapping rather than replacing established runtime objects.

## Canonical task record

Each task card must have a stable `id` and these lifecycle fields:

| Field | Requirement | Meaning |
|---|---|---|
| `id` | Required | Stable task identifier; directory moves must not change it. |
| `status` | Required | Canonical lifecycle status from the table below. |
| `bucket` | Required | Must match the parent directory name. |
| `task_mode` | Required | `PROPOSAL_ONLY` or `EXECUTION_AUTHORIZED`. |
| `execution_authorized` | Required boolean | Whether implementation work is currently permitted. |
| `approval_class` | Required when governed | Required approval boundary, such as `B` or `standard`. |
| `updated_at` | Required on every write | Timestamp of the most recent task-card mutation. |
| `completed_at` | Required only in `COMPLETED` | Timestamp of acceptance closeout. |
| `closeout_receipt` | Required only in `COMPLETED` | Relative path to the acceptance receipt. |
| `failure_reason` | Required only in `FAILED` | Concise evidence-backed terminal failure reason. |

Unknown additional fields are allowed when they do not contradict the canonical lifecycle fields.

## Status and bucket mapping

A task has one canonical status and one matching directory bucket. Case normalization occurs only at read time; writers must persist the canonical uppercase status and lowercase bucket.

| Canonical status | Canonical bucket | Meaning | Terminal |
|---|---|---|---|
| `PENDING` | `pending` | Drafted or queued task not yet ready for approval review. | No |
| `AWAITING_APPROVAL` | `awaiting_approval` | Proposal is complete enough for a decision, but execution is not authorized. | No |
| `READY` | `ready` | Execution is authorized and prerequisites are satisfied. | No |
| `IN_PROGRESS` | `running` | An assigned executor is actively working within approved scope. | No |
| `BLOCKED` | `blocked` | Work cannot proceed because of a substantive dependency, evidence gap, or external approval. | No |
| `COMPLETED` | `completed` | Acceptance criteria passed and a closeout receipt is present. | Yes |
| `FAILED` | `failed` | Work ended without acceptance; failure evidence and disposition are recorded. | Yes |
| `CANCELLED` | `cancelled` | Sponsor withdrew the task before completion; reason is recorded. | Yes |

The legacy terms `ACTIVE`, `EXECUTING`, and `IN_PROGRESS` map to canonical `IN_PROGRESS` at read time only. New writes use `IN_PROGRESS` and the `running` bucket.

## Authorization rules

| Task mode | Allowed pre-execution status | Execution authorization | Allowed transition into `READY` |
|---|---|---|---|
| `PROPOSAL_ONLY` | `PENDING` or `AWAITING_APPROVAL` | `false` | Explicit approval must change `task_mode` to `EXECUTION_AUTHORIZED` and set `execution_authorized=true`. |
| `EXECUTION_AUTHORIZED` | `READY`, `IN_PROGRESS`, or `BLOCKED` | `true` | Preconditions, allowed paths, executor, and acceptance criteria must be explicit. |

`AWAITING_APPROVAL` and `execution_authorized=true` are invalid together. A card in that condition must be corrected before any further state transition.

## Allowed transitions

| From | To | Required guard | Authorized writer |
|---|---|---|---|
| `PENDING` | `AWAITING_APPROVAL` | Proposal, scope, allowed paths, expected deliverables, and approval class documented. | Task author or governance maintainer |
| `AWAITING_APPROVAL` | `READY` | Explicit approval; `task_mode=EXECUTION_AUTHORIZED`; `execution_authorized=true`; dependencies satisfied. | Approver or governance maintainer with recorded approval evidence |
| `READY` | `IN_PROGRESS` | Named executor accepts task; execution scope remains unchanged. | Assigned executor |
| `IN_PROGRESS` | `BLOCKED` | Substantive blocker documented with owner and next decision needed. | Assigned executor or governance maintainer |
| `BLOCKED` | `READY` | Blocker resolved and evidence recorded. | Governance maintainer or assigned executor, when resolution is within scope |
| `IN_PROGRESS` | `COMPLETED` | All acceptance criteria pass; closeout receipt exists; `completed_at` and `closeout_receipt` are populated. | Assigned executor proposes; approver/governance maintainer closes |
| `IN_PROGRESS` | `FAILED` | Evidence-backed failure reason and disposition recorded. | Assigned executor proposes; governance maintainer closes |
| Any nonterminal | `CANCELLED` | Sponsor withdrawal or explicit supersession reason recorded. | Sponsor or governance maintainer |

No direct transition may skip `READY` or bypass the required closeout receipt on `COMPLETED`.

## Consistency invariants

Every lifecycle write must satisfy all of the following checks:

1. JSON `status` equals the canonical status for the parent directory bucket.
2. JSON `bucket` equals the parent directory name.
3. A `COMPLETED` card has a readable `closeout_receipt`, non-empty `completed_at`, and no unresolved blocker.
4. A `FAILED` card has non-empty `failure_reason` and a disposition or follow-up reference.
5. A `PROPOSAL_ONLY` card has `execution_authorized=false`.
6. An `AWAITING_APPROVAL` card cannot have `execution_authorized=true`.
7. A `READY`, `IN_PROGRESS`, or `BLOCKED` card must be `EXECUTION_AUTHORIZED` with `execution_authorized=true`.
8. Every mutation refreshes `updated_at` and preserves the stable `id`.

A dashboard may normalize legacy data for display, but validators must emit an error for any persisted invariant violation.

## Roles and writes

| Actor | May create/edit proposal | May approve execution | May start work | May close completed | May reassign |
|---|---|---|---|---|---|
| Task author | Yes | No | No | No | No |
| Assigned executor | Evidence and progress only | No | Yes, after READY | May propose only | No |
| Governance maintainer | Yes | Only with approval evidence | No, unless also assigned | Yes, with receipt | Yes, with reason and acceptance of new executor |
| Approver / sponsor | May request changes | Yes | No | May accept or reject closeout | Yes |

Reassignment preserves `id`, appends a handoff note or route record, updates `execution_agent`, and returns the card to `READY` unless active work can be safely continued by the new executor under the same accepted scope.

## Receipt and evidence requirements

A closeout receipt must include:

- Task ID and task-card path.
- Acceptance criteria and pass/fail evidence for each criterion.
- Exact validation commands and observed results.
- Modified files, explicitly untouched scope, and rollback notes.
- Any known limitations or deferred work.

The receipt is the evidence authority for completion; dashboard summaries are derived views and cannot independently close a task.

## Compatibility mapping

| Existing Runtime State Model | Queue lifecycle interpretation |
|---|---|
| `READY -> EXECUTING -> COMPLETED` task flow | `READY -> IN_PROGRESS -> COMPLETED` JSON task-card flow |
| `PENDING -> READY -> IN_PROGRESS -> COMPLETED` stage flow | Compatible with queue states; queue adds `AWAITING_APPROVAL`, `BLOCKED`, `FAILED`, and `CANCELLED` governance boundaries |
| `control_plane/active/*.md` | Legacy active-task evidence; it may be linked from a JSON card but does not override card status |
| Receipt under `control_plane/receipts/` | Required closeout evidence for `COMPLETED` |

## Migration plan

1. Inventory task cards and report status/bucket/authorization mismatches without moving files.
2. Correct clear metadata mismatches with a receipt or migration log.
3. Create missing `ready`, `running`, `blocked`, `failed`, and `cancelled` buckets only when a task needs them.
4. Add validator checks for the invariants above and run them in the existing artifact validation gate.
5. Update dashboard projections to show `completed_at`, `closeout_receipt`, blocker ownership, and lifecycle consistency warnings.
6. Retire legacy aliases from writers after all active cards conform; preserve read-time normalization for historical cards.

## Approved decisions

The following decisions are confirmed and approved for implementation:

1. Adopt the eight canonical statuses and their matching directory buckets: `PENDING`, `AWAITING_APPROVAL`, `READY`, `IN_PROGRESS`, `BLOCKED`, `COMPLETED`, `FAILED`, and `CANCELLED`.
2. Treat JSON `status`, JSON `bucket`, and physical task-card directory as a strong consistency contract; persisted mismatches become validation errors after the staged migration period.
3. Require explicit approval before `AWAITING_APPROVAL -> READY`, including `task_mode=EXECUTION_AUTHORIZED` and `execution_authorized=true`.
4. Require a readable closeout receipt, `completed_at`, and acceptance evidence before `COMPLETED`.
5. Treat `FAILED` and `CANCELLED` as terminal states. A successor task, rather than direct reopening, is required for renewed work; link supersession evidence when applicable.
6. Allow a governance maintainer to close an accepted task when the required receipt and approval evidence exist; sponsor confirmation remains authoritative when explicitly required by the task approval class.
7. Require reassignment to preserve the stable task ID, record handoff evidence, update the assigned executor, and return the task to `READY` unless explicitly approved continuation evidence supports uninterrupted work.
8. Use staged rollout: inventory and warnings first, metadata correction second, then error-level validator enforcement and dashboard lifecycle metadata projection.

## Implementation authorization

Implementation is authorized within the draft's declared `control_plane/` scope. The authorized work includes task-card inventory, metadata normalization, required queue bucket creation, lifecycle invariant validation, dashboard projection updates, tests, and closeout receipts. It does not authorize business-state changes, external service changes, or writes outside `control_plane/`.
