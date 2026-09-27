# Polaris Agent Slot Schema v1-C Draft

## Purpose

This draft defines the control-plane-only agent slot schema for Polaris v1-C. The schema is intended for static and local-first Workspace Shell rendering. It does not introduce live command routing, trading execution, or authority changes.

## Design goals

- Render agent panes from authority files plus derived read-model state.
- Keep slot data reconstructible and inspectable.
- Support Perplexity, Hermes, Pi Agent, Cursor, and future adapters through one normalized contract.
- Separate presentation-layer pane contracts from live conversation or execution backends.

## Slot object

```json
{
  "slot_id": "perplexity",
  "agent_key": "perplexity",
  "display_name": "Perplexity",
  "role": "controller",
  "status": "active",
  "status_reason": "Owns current control-plane implementation task",
  "current_task": {
    "task_id": "20260925_polaris_dynamic_control_plane_v1a",
    "title": "Polaris Dynamic Control Plane v1-A: Dynamic Read Model",
    "status": "ACTIVE",
    "task_mode": "EXECUTION_AUTHORIZED",
    "path": "control_plane/tasks/awaiting_approval/20260925_polaris_dynamic_control_plane_v1a.json"
  },
  "handoff": {
    "state": "not_required",
    "target_agent": null,
    "reason": "Current work remains within allowed paths and local authority."
  },
  "capabilities": [
    {"name": "planning", "status": "available"},
    {"name": "implementation", "status": "available"},
    {"name": "desktop_validation", "status": "available"}
  ],
  "evidence": {
    "receipt_count": 1,
    "recent_receipts": [
      "control_plane/receipts/20260926__20260925_polaris_dynamic_control_plane_v1a__implementation_receipt.md"
    ]
  },
  "inspector": {
    "summary": "Primary controller and implementation owner for current control-plane evolution.",
    "highlights": [
      "Authority-file-backed execution",
      "Desktop shell validation completed"
    ]
  },
  "updated_at": "2026-09-26T18:33:31+08:00"
}
```

## Required top-level fields

| Field | Type | Meaning |
|---|---|---|
| `slot_id` | string | Stable slot identifier used by UI layout and selection state. |
| `agent_key` | string | Canonical machine key for the agent. |
| `display_name` | string | Human-readable label in shell UI. |
| `role` | string | Control-plane role such as controller, bridge, adapter, analyst, or editor. |
| `status` | string | Current pane status such as active, idle, waiting, blocked, unavailable. |
| `status_reason` | string | Short explanation for the visible state. |
| `current_task` | object or null | Current task linkage to authority task card when present. |
| `handoff` | object | Structured statement of whether the slot is waiting on or targeting another agent. |
| `capabilities` | array | Capability summary for the pane, not a live permission escalator. |
| `evidence` | object | Receipt and artifact linkage for controller inspection. |
| `inspector` | object | Right-panel summary payload for shell rendering. |
| `updated_at` | string | Most recent known refresh time for the slot. |

## Current task object

```json
{
  "task_id": "20260925_polaris_dynamic_control_plane_v1a",
  "title": "Polaris Dynamic Control Plane v1-A: Dynamic Read Model",
  "status": "ACTIVE",
  "task_mode": "EXECUTION_AUTHORIZED",
  "path": "control_plane/tasks/awaiting_approval/20260925_polaris_dynamic_control_plane_v1a.json"
}
```

`current_task` may be `null` when no task is assigned.

## Handoff object

```json
{
  "state": "waiting_on_other_agent",
  "target_agent": "Hermes",
  "reason": "Requires restricted desktop dependency installation outside current Python environment."
}
```

Suggested values for `state`:
- `not_required`
- `waiting_on_other_agent`
- `handoff_ready`
- `blocked`
- `informational_only`

## Capability object

```json
{
  "name": "planning",
  "status": "available",
  "detail": "Can plan and validate control-plane changes within allowed paths."
}
```

Capability status should remain descriptive only:
- `available`
- `limited`
- `unavailable`

## Evidence object

```json
{
  "receipt_count": 2,
  "recent_receipts": [
    "control_plane/receipts/example_receipt_a.md",
    "control_plane/receipts/example_receipt_b.md"
  ],
  "related_runtime_artifacts": [
    "control_plane/runtime/polaris_dashboard.state.json"
  ]
}
```

## Inspector object

```json
{
  "summary": "Execution bridge for actions outside the current controller boundary.",
  "highlights": [
    "Used only when required by environment or tool boundary",
    "Does not redefine authority order"
  ],
  "labels": ["bridge", "bounded", "desktop-support"]
}
```

## Canonical starter slots

| Agent | `slot_id` | Role | Primary meaning |
|---|---|---|---|
| Perplexity | `perplexity` | `controller` | Planning, implementation, validation, acceptance coordination. |
| Hermes | `hermes` | `bridge` | Restricted-action bridge when the controller cannot directly complete a bounded step. |
| Pi Agent | `pi_agent` | `investment_adapter` | Future investment workspace adapter, read-oriented in early phases. |
| Cursor | `cursor` | `editor_adapter` | Editor and code-context adapter. |
| WorkBuddy | `workbuddy` | `ops_adapter` | Auxiliary operations and environment adapter. |

## Derivation rules

- Slot data must be derivable from authority task cards, receipts, runtime artifacts, and explicit shell defaults.
- No slot may claim authority beyond the current task card and governing contracts.
- Capability labels are descriptive UI metadata, not permission grants.
- Missing data should degrade gracefully with explicit fallback values in the shell.

## Out of scope for v1-C

- Live chat transcript embedding
- Real-time broker or trading controls
- Approval write-back actions
- Autonomous cross-agent dispatch execution
- Hidden authority sources outside the documented control-plane files
