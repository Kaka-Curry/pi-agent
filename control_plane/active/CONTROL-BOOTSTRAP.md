# CONTROL-BOOTSTRAP

- Status: READY
- Owner: Kaka
- Created: 2026-09-23T14:42:51+08:00
- Scope class: B
- Canonical repository: /Users/kaka/stock 0518/adaptive_factor_search

## Objective

Create the minimal runnable control-plane queue and runtime bootstrap as a standardized task.

## System purpose

Establish a disk-backed orchestration layer so the controller can route and close tasks
without depending on long chat history.

## In scope

- Normalize the bootstrap queue item into READY state.
- Create the first standardized active task card.
- Normalize the route record for this task.

## Out of scope

- Business-code changes
- Output refresh
- Holdings, trades, scoring, risk, scheduling, or publication changes

## Non-goals

- No production apply
- No execution outside control_plane/
- No agent routing beyond governance bootstrap

## Agents

| Role | Agent | Responsibility |
|---|---|---|
| Controller | Central controller | Plan, normalize, and accept governance bootstrap |
| Executor | Hermes | Repository-local control-plane file creation and updates |
| Fact source | Repository disk state | Existing charter, queue, runtime, and template files |
| Reviewer | Kaka | Confirm bootstrap direction and next governance step |

## Inputs

- control_plane/CONTROL_PLANE_CHARTER.md
- control_plane/templates/ACTIVE_TASK_TEMPLATE.md
- control_plane/templates/QUEUE_ITEM_TEMPLATE.md
- control_plane/templates/ROUTE_RECORD_TEMPLATE.md
- /Users/kaka/stock 0518/adaptive_factor_search/control_plane/queue/ready/20260923-144250__CONTROL-BOOTSTRAP__READY.md

## Expected outputs

- control_plane/active/CONTROL-BOOTSTRAP.md
- normalized READY queue card
- normalized route record

## Approval class

- Class: B
- Why this class: bounded repository-local governance work within control_plane/
- Requires explicit user approval before next gate?: no

## Gates

### Gate A

- Purpose: normalize bootstrap artifacts into standard control-plane form.
- Allowed actions: move queue item, write active card, update route record.
- Forbidden actions: edit business files, output files, holdings, trades, scoring, or scheduling.
- Exit criteria: READY queue card, active task card, and standardized route record all exist.

### Gate B

- Purpose: prepare the next governance task using the new templates.
- Allowed actions: create the next queue item or approval request inside control_plane/.
- Forbidden actions: business-side changes or production execution.
- Exit criteria: next governance task is clearly defined.

## Evidence

- Queue READY card path: /Users/kaka/stock 0518/adaptive_factor_search/control_plane/queue/ready/20260923-144250__CONTROL-BOOTSTRAP__READY.md
- Route record path: /Users/kaka/stock 0518/adaptive_factor_search/control_plane/runtime/routes/CONTROL-BOOTSTRAP.route.md

## Stop conditions

- Any proposed edit leaves control_plane/
- Any artifact conflicts with the charter
- Any next step requires a higher approval class

## Next allowed action

Use the standardized templates to create the next governance task or approval request.
