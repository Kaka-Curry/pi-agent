# EXAMPLE-INTAKE

- Status: DRAFT
- Owner: Kaka
- Created: 2026-09-23T14:44:02+0800
- Scope class: A
- Canonical repository: /Users/kaka/stock 0518/adaptive_factor_search

## Objective

Create a reference example showing how a new user objective becomes a routed control-plane task.

## System purpose

Reduce manual relay by making orchestration state explicit on disk and reusable across sessions.

## In scope

- Example queue card
- Example active task card
- Example route record
- Workflow documentation

## Out of scope

- Business-code execution
- Output refresh
- Holdings, trades, scoring, risk, scheduling, or publication changes

## Non-goals

- No production apply
- No repo changes outside control_plane/
- No live external agent execution

## Agents

| Role | Agent | Responsibility |
|---|---|---|
| Controller | Central controller | Convert user goal into planned and routed work |
| Executor | Hermes | Repository-local governance file generation |
| Fact source | Repository disk state | Charter, templates, queue, and runtime artifacts |
| Reviewer | Kaka | Confirm that the example matches intended operating style |

## Inputs

- control_plane/CONTROL_PLANE_CHARTER.md
- control_plane/templates/ACTIVE_TASK_TEMPLATE.md
- control_plane/templates/QUEUE_ITEM_TEMPLATE.md
- control_plane/templates/ROUTE_RECORD_TEMPLATE.md
- control_plane/templates/APPROVAL_REQUEST_TEMPLATE.md
- /Users/kaka/stock 0518/adaptive_factor_search/control_plane/queue/inbox/20260923-144402__EXAMPLE-INTAKE__INBOX.md

## Expected outputs

- /Users/kaka/stock 0518/adaptive_factor_search/control_plane/active/EXAMPLE-INTAKE.md
- /Users/kaka/stock 0518/adaptive_factor_search/control_plane/runtime/routes/EXAMPLE-INTAKE.route.md
- /Users/kaka/stock 0518/adaptive_factor_search/control_plane/CONTROL_PLANE_WORKFLOW.md

## Approval class

- Class: A
- Why this class: read-only governance design expressed as control_plane documentation
- Requires explicit user approval before next gate?: no

## Gates

### Gate A

- Purpose: create the example intake artifacts.
- Allowed actions: write example queue/active/route/workflow documents in control_plane/.
- Forbidden actions: any edits outside control_plane/ or any business execution.
- Exit criteria: all four example artifacts exist.

### Gate B

- Purpose: use the example as the default model for future tasks.
- Allowed actions: cite and reuse these documents as reference.
- Forbidden actions: interpreting the example as blanket authority for production changes.
- Exit criteria: future tasks can be created from templates with less manual relay.

## Evidence

- Example queue card: /Users/kaka/stock 0518/adaptive_factor_search/control_plane/queue/inbox/20260923-144402__EXAMPLE-INTAKE__INBOX.md
- Example active card: /Users/kaka/stock 0518/adaptive_factor_search/control_plane/active/EXAMPLE-INTAKE.md
- Example route record: /Users/kaka/stock 0518/adaptive_factor_search/control_plane/runtime/routes/EXAMPLE-INTAKE.route.md
- Workflow doc: /Users/kaka/stock 0518/adaptive_factor_search/control_plane/CONTROL_PLANE_WORKFLOW.md

## Stop conditions

- Any artifact conflicts with the charter
- Any step leaves control_plane/
- Any claimed automation scope exceeds the documented approval model

## Next allowed action

Promote EXAMPLE-INTAKE from illustration into a reusable standard reference for future tasks.
