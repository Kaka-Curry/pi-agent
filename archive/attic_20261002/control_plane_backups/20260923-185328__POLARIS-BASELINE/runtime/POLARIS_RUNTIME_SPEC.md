# POLARIS Runtime Specification

- System: 北极星系统 / Polaris System
- Runtime spec status: ACTIVE
- Established by: POLARIS-C-RUNTIME-FRAMEWORK
- Scope: control_plane/ only

## Purpose

Define the minimum runtime framework for Polaris control-plane execution, monitoring, routing, handoff, acceptance, and human-visible status.

## Runtime surfaces

| Surface | Path | Purpose |
|---|---|---|
| Progress board | `control_plane/runtime/POLARIS_PROGRESS.md` | Human-readable stage and heartbeat surface |
| Dashboard | `control_plane/runtime/polaris_dashboard.py` | Read-only local runtime console |
| Route records | `control_plane/runtime/routes/*.route.md` | Task routing and stop-condition records |
| Handoffs | `control_plane/runtime/handoffs/` | Latest resumable runtime handoff state |
| Receipts | `control_plane/receipts/` | Acceptance and closeout evidence |

## Required runtime loop

1. Intake is registered under `control_plane/queue/` or `control_plane/active/`.
2. Route decision is written before non-trivial execution.
3. Active task card states scope, non-goals, and acceptance gates.
4. Progress board exposes stage state, next steps, validation, blockers, heartbeat, and ETA confidence.
5. Receipt closes the task with evidence, hashes, and scope proof.

## Stop conditions

- Any write outside explicitly authorized scope.
- Any approval-class escalation beyond the active ceiling.
- Any business-state mutation without explicit approval.
- Any attempt to rename historical identifiers or paths without explicit authorization.
