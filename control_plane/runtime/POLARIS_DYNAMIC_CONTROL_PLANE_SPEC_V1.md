# Polaris Dynamic Control Plane Spec v1

- System: Polaris / 北极星系统
- Version: v1
- Status: Draft
- Date: 2026-09-25
- Scope: `control_plane/` only
- Approval ceiling: Class B

## Purpose

This specification defines the first dynamic version of Polaris as a local desktop control plane for multi-agent orchestration in this repository. Polaris should evolve from a static health panel into a stateful operational console that surfaces task state, routing status, agent activity, receipts, logs, approvals, and recovery context while preserving the existing file-authoritative governance model.[cite:38]

Polaris is not a replacement for the production trading chain, holdings truth, scoring logic, or business-state execution systems. It remains an orchestration and audit surface that coordinates work across Hermes, WorkBuddy, PI Agent, Perplexity, and local analysis tools within the project’s explicit boundaries.[cite:38]

## Design Principles

### File-authoritative state

Disk state remains authoritative. Chat and UI are advisory surfaces only. Every meaningful state shown in the UI must be derived from repository artifacts such as task cards, receipts, dispatcher logs, runtime metadata, and handoff files rather than from transient conversation history.[cite:38]

### Unified front-end, separated back-end

The user should be able to initiate work from one control panel, but the back-end may still route execution to distinct agents with different capabilities and environments. The UI should unify visibility and control without pretending that all agents share one native runtime or one identical permission model.[cite:38]

### Local-first runtime

The preferred runtime is a local desktop entry point plus file-backed rendering. A browser-like or embedded desktop shell is acceptable, but the control plane should not depend on a local HTTP service merely to render the main dashboard because the current constrained execution environment may not be allowed to bind listening sockets.[cite:38]

### Progressive integration

Polaris should be built in phases:

1. Dynamic task and runtime visibility.
2. Unified command intake and routing.
3. Embedded or bridged agent panes.
4. Optional semantic retrieval and historical exploration.

## Product Goals

The dynamic control plane should provide the following user-visible capabilities:

- A live overview of all task states: pending, running, awaiting approval, completed, failed.[cite:38]
- A task-centric drill-down view with scope, non-goals, gates, receipts, dispatcher logs, and related files.[cite:38]
- A runtime operations view that shows launcher health, static artifact freshness, route decisions, recent failures, and current blockers.
- A multi-agent activity view that shows which agent last acted, what artifact was produced, and what remains blocked or waiting.
- A unified command box where the user can express intent once and let Polaris route the request to the correct execution path.
- A durable cross-session recovery surface that makes new windows and new agents resume from the same factual project state rather than from remembered chat summaries.[cite:38]

## Non-Goals

Polaris v1 must not:

- Become a direct trading terminal.
- Modify holdings truth, trade execution, score mathematics, universe weights, publish policy, or production scheduling without separately approved tasks.[cite:38]
- Treat downstream summaries as stronger than PI Agent’s authoritative portfolio facts.[cite:38]
- Replace task cards, receipts, or dispatcher records with a purely chat-based memory model.[cite:38]
- Require a new always-on networked backend service.

## Users and Roles

| Role | Need | Polaris responsibility |
|---|---|---|
| Kaka | Single-pane operational visibility and control | Present clear task state, route decisions, approvals, and actionable next steps |
| Central controller | Plan, route, validate, halt | Use Polaris as the command surface and file-backed evidence layer [cite:38] |
| Hermes | Local implementation and test execution | Expose assigned work, output artifacts, logs, and completion receipts [cite:38] |
| WorkBuddy | Business-state retrieval and support | Surface returned facts and waiting inputs without overriding control-plane gates [cite:38] |
| PI Agent | Source of truth for holdings and trade facts | Present authoritative facts as external truth, not as inferred replicas [cite:38] |

## System Architecture

### Layer 1: Authority layer

The authority layer is the repository state:

- `control_plane/tasks/`
- `control_plane/receipts/`
- `control_plane/runtime/`
- `control_plane/active/`
- `control_plane/queue/`
- `control_plane/baselines/`
- governance files such as `AGENTS.md`, `SYSTEM_ROLE_CONTRACT.md`, `control_plane/README.md`, `CONTROL_PLANE_CHARTER.md`, and handoff summaries.[cite:38]

The UI must read from this layer and, when approved, write back through narrow, explicit control-plane actions.

### Layer 2: Aggregation layer

A local read-only aggregation service or script set should compute derived views such as:

- state counts
- active task summaries
- approval blockers
- recent receipts
- recent dispatcher failures
- runtime freshness
- per-agent activity snapshots

This layer is derived and rebuildable. It is not authoritative.

### Layer 3: Presentation layer

The presentation layer is the desktop-facing Polaris UI. It may be implemented as a pywebview desktop app rendering local HTML, or as a richer native-local shell later. The UI should read derived state plus raw artifacts on demand.

### Layer 4: Command and routing layer

A unified command intake component should turn user intent into one of the following:

- navigation only
- read-only query
- proposal generation
- task-card creation
- approval request
- execution routing to Hermes / WorkBuddy / PI Agent / other tool paths

All routed work must still create or update repository artifacts so that state remains durable.[cite:38]

## Core Screens

### 1. Overview screen

Purpose: answer “What is happening now?”

Must display:

- total task counts by state
- current blockers
- recent completions
- recently failed items
- pending approvals
- runtime freshness and control-plane health
- latest agent activity summaries

### 2. Task board

Purpose: answer “What work exists and where is it in the lifecycle?”

Must support:

- filtering by state, agent, priority, approval class, date
- grouped views by lifecycle stage or by agent
- direct opening of the underlying task JSON
- visibility into status authority and status history

### 3. Task detail

Purpose: answer “Why is this task here and what evidence exists?”

Must display:

- objective and frozen scope
- allowed paths and prohibited actions
- current state and authority
- linked receipts and dispatcher logs
- test results and validation notes
- related runtime artifacts
- closeout or rollback instructions

### 4. Agent activity screen

Purpose: answer “What are Hermes, WorkBuddy, PI Agent, and Perplexity doing?”

v1 should show summary tiles or panes for each agent:

- latest task touched
- latest artifact written
- latest status or blocker
- next required input
- last update time

v1 does not require full native chat embedding. A pane may initially show activity summaries, handoff links, and launch/open controls.

### 5. Command console

Purpose: answer “How do I tell Polaris what to do?”

The command console should accept natural-language user intent and produce:

- intent classification
- recommended route
- required approval class
- proposed task card or read-only action
- explicit stop condition if the request exceeds allowed boundaries

The user should see both the plain-language request and the structured route result before execution.

### 6. Runtime operations screen

Purpose: answer “Is Polaris itself healthy?”

Must show:

- static dashboard freshness
- desktop launcher availability
- current runtime files
- recent health-check failures
- known environmental constraints such as socket-binding restrictions
- whether the current environment is using local static mode or a live service mode

## Agent Integration Model

### Perplexity pane

The Perplexity pane should expose:

- current thread summary
- linked repository artifacts referenced in the latest control-plane work
- recommended next actions
- open-in-native-client action

### Hermes pane

The Hermes pane should expose:

- execution-ready tasks
- latest implementation artifacts
- latest test results
- permission-sensitive actions that may need user confirmation or native execution

### WorkBuddy pane

The WorkBuddy pane should expose:

- external business-state lookup results
- pending factual retrieval tasks
- freshness of returned facts

### PI Agent pane

The PI Agent pane should expose:

- source-of-truth portfolio facts and freshness markers
- latest holdings/trade snapshots used by the control plane
- strict warning that these facts are authoritative and must not be overwritten by downstream inference.[cite:38]

## Conversation Integration Model

Polaris should aim for one user-facing command surface, but agent-specific conversation streams should remain logically separate.

v1 approach:

- one unified command box in Polaris
- one route result per command
- one task card or read-only action per accepted route
- one summarized response stream back into Polaris
- optional launch/deep-link actions into native agent tools where true embedding is not yet available

This preserves control and auditability without requiring immediate full chat-session unification.

## Data Model

### Authoritative artifacts

| Artifact | Authority level | Purpose |
|---|---|---|
| Task card JSON | High | Scope, gates, lifecycle state |
| Agent receipt | High semantic authority | Explicit execution result and status |
| Dispatcher receipt/log | High mechanical authority | Route and archival evidence |
| Runtime handoff/progress files | Medium-high | Recovery, status summaries, environment notes |
| Aggregated UI cache | Derived only | Fast rendering, filtering, search |

### Derived UI schema

The dynamic UI should maintain an internal derived schema for rendering, such as:

- `task_summary`
- `task_detail`
- `agent_activity`
- `runtime_health`
- `approval_gate`
- `route_decision`
- `artifact_link`

This schema must be fully rebuildable from authoritative files.

## Routing and Approval

Every command entered into Polaris should pass through the same high-level decision steps defined by the control-plane command model:

1. classify intent
2. detect affected domain
3. determine required approval class
4. decide route
5. create or update the relevant artifact
6. execute or stop
7. validate and surface evidence
8. close or hold the task

If the command touches protected domains or exceeds class-B control-plane scope, Polaris must stop and route to approval rather than silently downgrading the request.[cite:38]

## Local-First Runtime Strategy

v1 should prefer:

- local file reads
- static HTML rendering
- pywebview desktop embedding
- explicit user-launched actions
- repository-backed snapshots

v1 should avoid depending on:

- mandatory local HTTP servers
- socket-bound dashboards for core use
- opaque background daemons without file evidence

If a live service mode is later added, it must be optional and must degrade cleanly back to static mode.

## Search and Memory

### Deterministic retrieval first

Polaris should first rely on deterministic retrieval from known file paths, task IDs, dates, statuses, and receipts. This is sufficient while the corpus remains structured and moderate in size.

### RAG as optional derived layer

RAG should not be a v1 dependency. It may be added later as a read-only semantic exploration layer for questions such as “show similar past tasks” or “find prior approval patterns,” but it must never become the source of truth for task state, approval outcomes, or business facts.

If introduced, the vector index must be:

- rebuildable from repository artifacts
- read-only
- non-authoritative
- clearly separated from the state machine

## Security and Permissions

Polaris must explicitly distinguish among:

- repository file permissions
- macOS user-folder permissions
- agent-specific runtime permissions
- platform sandbox constraints

The UI should surface permission failures as first-class operational facts rather than generic warnings. When possible, Polaris should recommend the minimum correct remediation path, including “delegate this action to Hermes” for operations blocked in the current Perplexity runtime.

## Failure Modes

Polaris v1 should handle the following cleanly:

- missing task files
- malformed task cards
- missing receipts
- conflicting receipt states
- stale runtime summaries
- blocked permissions
- unavailable agent bridges
- environment-specific limitations such as inability to bind local ports

Failures should become visible artifacts or UI states, not silent console issues.

## Implementation Phasing

### v1-A: Dynamic read model

- Build a read-only dynamic dashboard from repository state.
- Replace misleading HTTP-first health assumptions with local static/runtime awareness.
- Add agent activity summaries and drill-down navigation.

### v1-B: Command routing shell

- Add a unified command console.
- Implement intent classification and route preview.
- Create task cards or read-only actions through explicit control-plane flows.

### v1-C: Agent panes

- Add summarized Perplexity, Hermes, WorkBuddy, and PI Agent panes.
- Add deep-link or launch actions into native tools where full embedding is unavailable.

### v1-D: Historical exploration

- Add deterministic history search.
- Reassess semantic retrieval only after corpus scale and retrieval pain justify it.

## Acceptance Criteria

Polaris Dynamic Control Plane v1 is acceptable when:

- the dashboard reflects live repository state without depending on mandatory HTTP service startup
- task states and receipts are visible and navigable from one desktop interface
- the user can understand current blockers, recent actions, and approval needs without opening raw files manually
- the command console can classify and preview routes without violating scope boundaries
- agent panes show useful current-state summaries even if full native chat embedding is deferred
- the implementation preserves file-authoritative control-plane governance and does not expand into blocked business domains.[cite:38]

## Recommended Next Build Task

Create a Class-B, control-plane-only task to implement `v1-A Dynamic read model`, specifically:

1. replace HTTP-first health logic with local-static-first runtime awareness
2. add task-state aggregation from `control_plane/tasks/`
3. add receipt and agent-activity aggregation from `control_plane/receipts/`
4. expose the result in the existing `polaris_desktop.py` local desktop entry path
5. keep all state derived from repository files only
