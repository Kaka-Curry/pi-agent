# Polaris Control Plane Intake Format

- System: 北极星系统 / Polaris System

## Purpose

This document defines the minimal input contract for giving a new task to the central controller.

The goal is to let the controller convert a short user objective into queue, route, active-task,
and approval artifacts with minimal manual relay.

## Minimal intake fields

A new task should preferably provide the following fields:

- `Objective`: what needs to be achieved.
- `Scope`: what files, systems, or domains are allowed to be touched.
- `Non-goals`: what must explicitly not be changed.
- `Approval ceiling`: the highest approval class the controller may plan toward.
- `Preferred agents`: optional execution preference such as Hermes, WorkBuddy, PI Agent, or local analysis.
- `Success criteria`: what must be true for the task to be considered complete.

## Compact intake form

Use this shortest acceptable format when speed matters:

```text
Objective: ...
Scope: ...
Non-goals: ...
Approval ceiling: A|B|C|D
Preferred agents: ...
Success criteria: ...
```

## Omission rules

The controller may infer or fill in the following when they are missing:

- reasonable task ID
- queue priority
- initial route record
- whether an active task card is needed
- likely executor among approved agents
- expected control-plane artifacts

The controller must NOT infer or silently expand:

- authority to write holdings or trades
- authority to change scoring mathematics
- authority to change production scheduling or apply production actions
- authority to overwrite outputs beyond the approved ceiling
- authority to redefine non-goals

## Clarification triggers

The controller must stop and ask before proceeding when:

- scope is ambiguous
- the requested action appears to cross into a higher approval class
- the authoritative fact source is unclear
- success criteria conflict with non-goals
- the task appears to touch business or production state not explicitly allowed

## Default behavior

If the intake is incomplete but safely bounded, the controller should:

1. create a queue item,
2. normalize the task into a route decision,
3. create an active task card if the work is non-trivial,
4. stop at the next justified approval boundary.

## Examples

### Example 1 — read-only audit

```text
Objective: inspect latest audit outputs for freshness mismatches
Scope: output/*.json and control_plane reports only
Non-goals: no file writes outside control_plane
Approval ceiling: A
Preferred agents: Hermes
Success criteria: baseline report written and no business files changed
```

### Example 2 — bounded repo implementation

```text
Objective: implement approved fix in specified repository files
Scope: listed code files plus tests
Non-goals: no output refresh, no trading, no scheduling changes
Approval ceiling: B
Preferred agents: Hermes
Success criteria: patch applied, targeted tests pass, active task card updated
```

### Example 3 — authorized audit overwrite

```text
Objective: refresh approved audit artifacts and validate provenance
Scope: listed output files plus control_plane backups and logs
Non-goals: no day chain, no trading, no scoring changes
Approval ceiling: C
Preferred agents: Hermes
Success criteria: backups created, refresh succeeds, validation passes
```

## Operating rule

The intake format is a planning contract, not blanket authority. The controller may organize,
route, and validate work within the declared ceiling, but must still stop at any explicit gate
or ambiguity that requires user confirmation.
