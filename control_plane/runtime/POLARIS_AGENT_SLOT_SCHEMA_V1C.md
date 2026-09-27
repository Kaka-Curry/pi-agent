# Polaris Agent Slot Schema v1-C

## Scope and boundary

This is the canonical, read-only pane contract for the Polaris Workspace Shell. It is derived from authority task cards, receipts, and local runtime read models; it does not create a live chat service, command-routing channel, approval write-back, or any business-domain authority.

A slot describes the presentation state of an agent adapter. It must remain inspectable, reconstructible, and safe to render when a source is unavailable.

## Canonical slot contract

```json
{
  "schema_version": "1.0",
  "slot_id": "perplexity",
  "agent_key": "perplexity",
  "display_name": "Perplexity",
  "role": "controller",
  "status": "active",
  "status_reason": "Executing an explicitly authorized control-plane task.",
  "current_task": {
    "task_id": "20260926_polaris_control_panel_v1c_agent_slots",
    "title": "Polaris Control Panel v1-C: Agent slots / pane contracts",
    "status": "PENDING",
    "task_mode": "EXECUTION_AUTHORIZED",
    "path": "control_plane/tasks/pending/20260926_polaris_control_panel_v1c_agent_slots.json"
  },
  "evidence": {
    "receipt_paths": [],
    "runtime_artifact_paths": [],
    "summary": "No execution receipt has been emitted yet."
  },
  "capabilities": [
    {
      "key": "planning",
      "label": "Planning",
      "availability": "available",
      "detail": "Plans bounded control-plane work within task authority."
    }
  ],
  "handoff": {
    "state": "not_required",
    "target_agent_key": null,
    "reason": "No cross-agent handoff is currently required.",
    "handoff_artifact_path": null
  },
  "inspector": {
    "summary": "Primary planning and validation controller for the current bounded task.",
    "highlights": ["Authority-file-backed", "Read-model presentation"],
    "labels": ["controller", "bounded"]
  },
  "source": {
    "authority_paths": [],
    "derived_at": "2026-09-26T00:00:00+00:00"
  },
  "updated_at": "2026-09-26T00:00:00+00:00"
}
```

## Required fields

| Field | Type | Contract |
|---|---|---|
| `schema_version` | string | Semantic schema version. Readers must reject unsupported major versions safely. |
| `slot_id` | string | Stable lowercase UI-layout identifier; unique within a slots document. |
| `agent_key` | string | Canonical adapter key; unique within a slots document. |
| `display_name` | string | Human-readable pane label. |
| `role` | string | Presentation role from the controlled vocabulary below. |
| `status` | string | Read-only current state from the controlled vocabulary below. |
| `status_reason` | string | Plain-language explanation of the displayed status. |
| `current_task` | object or `null` | Link to the authoritative task card, never an execution command. |
| `evidence` | object | Read-only receipts and runtime-artifact linkage. |
| `capabilities` | array | Descriptive capability declarations, not grants. |
| `handoff` | object | Read-only coordination posture. |
| `inspector` | object | Summary payload for the shell inspector pane. |
| `source` | object | Authority provenance and derivation timestamp. |
| `updated_at` | RFC 3339 string | Last known slot refresh time. |

## Nested contracts

### `current_task`

- Required when non-null: `task_id`, `title`, `status`, `task_mode`, `path`
- `path` must be repository-relative and point to a task card.
- `status` is a display copy of task-card status; the task card remains authoritative.

### `evidence`

- Required: `receipt_paths`, `runtime_artifact_paths`, `summary`
- Paths are repository-relative, read-only links.
- An empty list is valid; it means no matching evidence was derived, not a missing execution record.

### `capabilities[]`

- Required: `key`, `label`, `availability`, `detail`
- `availability` is one of `available`, `limited`, `unavailable`.
- A capability never authorizes an action; authority remains in task cards and policy files.

### `handoff`

- Required: `state`, `target_agent_key`, `reason`, `handoff_artifact_path`
- `state` is one of `not_required`, `waiting_on_other_agent`, `handoff_ready`, `blocked`, `informational_only`.
- A handoff changes no task state and triggers no communication or routing.

### `source`

- Required: `authority_paths`, `derived_at`
- `authority_paths` records task cards, receipts, and state files used to derive the pane.

## Controlled vocabularies

| Field | Allowed values |
|---|---|
| `role` | `controller`, `bridge`, `investment_adapter`, `editor_adapter`, `ops_adapter`, `future_adapter` |
| `status` | `active`, `idle`, `waiting`, `blocked`, `unavailable` |
| `capabilities[].availability` | `available`, `limited`, `unavailable` |
| `handoff.state` | `not_required`, `waiting_on_other_agent`, `handoff_ready`, `blocked`, `informational_only` |

## Canonical starter adapters

| Agent | `slot_id` / `agent_key` | Role | Pane purpose |
|---|---|---|---|
| Perplexity | `perplexity` | `controller` | Bounded planning, specification and validation coordination. Issues `PROPOSAL_ONLY` artifacts and holds no execution grant (2026-09-27 role realignment). |
| Hermes | `hermes` | `bridge` | Restricted-action bridge when a bounded environmental constraint requires it. |
| Pi Agent | `pi_agent` | `investment_adapter` | Read-only investment-analysis adapter; never a broker or capital-movement surface. |
| Cursor | `cursor` | `editor_adapter` | Designated executor of authorized bounded control-plane changes inside the Class-B envelope: the only starter slot that holds the hands (2026-09-27 role realignment). |
| WorkBuddy | `workbuddy` | `ops_adapter` | Data acquisition, backfill, versioning and PIT-layer maintenance. Read-only pane presence: no routing, no control-plane writes, no executor authority. |
| Future adapter | caller-defined | `future_adapter` | Reserved vocabulary value for a future starter slot with the same read-only contract and explicit provenance. Not itself a starter slot. |

## Compatibility and safety rules

- Readers should ignore unknown additive fields.
- Unknown controlled-vocabulary values must render as `unavailable` with a visible reason rather than being treated as commands.
- All displayed paths must remain repository-relative; absolute paths, URLs, live connection descriptors, secrets, prompts, or executable payloads are forbidden.
- The shell may render this document but may not use it to invoke an agent, mutate task status, write approvals, or route messages.
