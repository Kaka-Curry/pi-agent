# POLARIS Autonomous Build Queue

- System: 北极星系统 / Polaris System
- Queue status: ACTIVE
- Established by: POLARIS-E-AUTONOMOUS-BUILD-QUEUE
- Scope: control_plane/ only

## Purpose

Define the bounded autonomous class-B build queue for control-plane tasks that are explicitly authorized, restart-safe, and auditable.

## Queue rules

- Only class-B, control-plane-only tasks may enter this queue.
- Every queued task must have an explicit target set.
- Every queued task must produce route, active, progress, and receipt evidence.
- A queued task must stop immediately if scope expands, approval rises, or business state would be touched.

## Queue states

`READY -> DISPATCHED -> EXECUTING -> COMPLETED`.

Tasks may also move to `BLOCKED` or `REJECTED` with written reason.
