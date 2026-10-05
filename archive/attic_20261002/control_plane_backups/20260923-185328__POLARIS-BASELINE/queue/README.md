# Control Plane Queue

This directory is the minimal runnable task queue for multi-agent orchestration.

## Queue lanes

- `inbox/`: newly captured tasks not yet normalized.
- `ready/`: planned tasks ready for routing.
- `running/`: tasks currently being executed.
- `blocked/`: tasks waiting for approval, missing evidence, or external dependency.
- `done/`: closed tasks with outcome recorded elsewhere.

## Task card naming

Recommended pattern:

`YYYYMMDD-HHMMSS__TASK-ID__STATE.md`

Example:

`20260923-143800__CONTROL-BOOTSTRAP__READY.md`

## Required task-card fields

Every queue item should include:

- Task ID
- Status
- Requested by
- Objective
- Scope
- Non-goals
- Approval class
- Assigned agent
- Inputs
- Expected outputs
- Stop conditions
- Next action

Queue cards are lightweight routing objects. Detailed gate logic belongs in
`control_plane/active/<TASK-ID>.md`.
