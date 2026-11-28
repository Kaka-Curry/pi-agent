# Polaris Global Handoff

- System: Polaris / 北极星系统
- Purpose: Durable cross-session handoff for the control-plane program.
- Scope ceiling: `control_plane/` only.
- Approval ceiling: Class B.
- Canonical status sources: task cards, receipts, dispatcher evidence, and the files listed below.
- Last updated: 2026-09-25.

## Read This First

A new agent or new conversation must restore context from files, not from chat history:

1. Read root `AGENTS.md` and `SYSTEM_ROLE_CONTRACT.md` for non-negotiable project boundaries.
2. Read `control_plane/README.md`, `CONTROL_PLANE_CHARTER.md`, `CONTROL_PLANE_WORKFLOW.md`, and `POLARIS_SYSTEM_IDENTITY.md`.
3. Read this handoff plus `control_plane/runtime/POLARIS_PROGRESS.md`.
4. Inspect `control_plane/tasks/{pending,running,awaiting_approval,completed,failed}/` and `control_plane/receipts/`.
5. Inspect `control_plane/runtime/` only after the governance and task state are understood.

Chat summaries are convenience context only. Files above are the durable source of truth.

## System Mission

Polaris is a machine-readable orchestration, handoff, and audit control plane for authorized multi-agent work. It must not become a second trading, scoring, holdings, or business-state system.

The production A-share chain remains governed by root project rules. Polaris must not modify score mathematics, factor formulas, selection gates, universe weights, holdings facts, or trading decisions unless separately authorized through the project governance process.

## Baseline Status

The original staged Polaris baseline is complete:

| Stage | Deliverable | Status |
|---|---|---|
| A | Naming task closeout | Completed |
| B | Governance skeleton | Completed |
| C | Runtime framework | Completed |
| D | Research pipeline blueprint | Completed |
| E | Autonomous Class-B build queue | Completed |

Acceptance evidence is retained in `control_plane/receipts/`, including the A-E closeouts and `POLARIS-FINAL-ACCEPTANCE__SUMMARY.md`.

## Task-State Contract

Task state is represented by cards and folders under `control_plane/tasks/`:

| State | Meaning |
|---|---|
| `pending` | Waiting for dispatcher pickup |
| `running` | Claimed and executing |
| `awaiting_approval` | Requires Kaka's decision or conflict resolution |
| `completed` | Agent receipt explicitly states `status: completed` and process exit code is zero |
| `failed` | Mechanical failure or agent receipt explicitly states `status: failed` |

Never infer completion from a folder name alone. The agent receipt's explicit status is the semantic authority; exit code, timeouts, and receipt presence are mechanical evidence. Any conflict or ambiguous receipt must remain in `awaiting_approval`.

## Current Runtime Capability

The local runtime supports a read-only operational surface:

- `polaris_dashboard.py`: dashboard renderer and static-page generation.
- `poll_dashboard_health.py`: health polling with watch, auto-start, daemon, stop-daemon, child-exit, child-log-tail, and exception logging support.
- `polaris_dashboard.static.html`: current static dashboard artifact.
- `polaris_desktop.py`: local desktop launcher; opens the static HTML first, renders it if absent, uses pywebview when installed, and falls back to the default browser when pywebview is unavailable.
- Root `Makefile`: `make polaris-desktop` runs the desktop launcher.

The runtime should prefer local file loading plus the desktop launcher. Do not introduce a service dependency merely to display the dashboard. Sandbox inability to bind a listening socket is an environment limitation, not proof that the local macOS user lacks port permissions.

## Known Operational Constraint

A native `.app` shortcut named `Polaris Control Plane.app` has not been created on Desktop or in `~/Applications`. Attempts were blocked by macOS permission denial for the current automation environment.

This does not block use of Polaris. The supported immediate launch command remains:

```bash
make polaris-desktop
```

The `.app` shortcut is a convenience task to retry only after the executing process receives write permission for the desired user-directory target.

## Current Work Position

- Polaris baseline A-E: complete and accepted.
- Runtime observability / static dashboard: available.
- Local desktop entry script: available and syntax-checked.
- Make entrypoint: available.
- Native macOS icon shortcut: blocked by filesystem privacy permissions.
- Any new work must enter via an explicitly authorized task card and obey the Class-B, control-plane-only boundary.

## Operating Rules

- Do not expand into business state, holdings, transactions, score formulas, production decision logic, or external publishing without explicit authorization.
- Do not alter task card state directly from an execution agent; agents write receipts only.
- Do not treat dashboard views or logs as stronger evidence than task cards and receipts.
- Preserve receipts, logs, backups, and historical task cards. Do not overwrite or delete evidence unless separately authorized.
- On scope ambiguity, approval-class escalation, conflicting evidence, or a request to touch business state: stop and route to `awaiting_approval`.

## RAG Decision

Do not introduce vector RAG as a core dependency yet. Polaris already has a structured, low-volume, high-authority memory substrate: governance files, task cards, receipts, runtime state, and deterministic paths.

Use deterministic retrieval first:

1. Read the fixed bootstrap set listed in "Read This First".
2. Enumerate task folders and receipts.
3. Search exact IDs, statuses, dates, and filenames.
4. Read only the directly relevant records.

Reassess RAG only when the evidence corpus becomes large enough that deterministic search no longer retrieves context reliably, for example: hundreds or thousands of receipts, long research artifacts, repeated semantic discovery needs, and demonstrable context-recovery latency or miss-rate problems.

If RAG is later introduced, it must be read-only, derived, rebuildable, and non-authoritative. The vector index must never control task transitions, approval outcomes, or overwrite the canonical file record.

## Suggested Next Task

Create a small, explicitly authorized Class-B task to make this handoff discoverable from the runtime dashboard or to add a deterministic `polaris_context.py` read-only context report. Do not add semantic/vector retrieval until its operational benefit is measured against deterministic file retrieval.
