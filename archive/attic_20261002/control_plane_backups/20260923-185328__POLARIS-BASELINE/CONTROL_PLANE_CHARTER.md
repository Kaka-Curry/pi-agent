# Polaris Control Plane Charter

- System: 北极星系统 / Polaris System

- Status: ACTIVE
- Effective date: 2026-09-23
- Scope: Top-level operating contract for multi-agent orchestration in this repository.

## Purpose

This charter defines how multi-agent work is planned, routed, executed, validated, and closed in this repository. Its goal is to let a central controller coordinate Hermes, WorkBuddy, PI Agent, and local analysis tools with minimal manual relay while preserving strict operational boundaries.[cite:175][cite:176]

## Command model

The central controller acts as the system commander. It owns task decomposition, routing, gate design, evidence review, stop conditions, and final acceptance. Execution agents perform specialized work but do not expand task scope on their own.[cite:175]

The control plane is stateful on disk, not in chat history. Every non-trivial task must be grounded in repository files so that new sessions, new windows, and new agents can resume from the same factual state without re-deriving intent from long conversations.[cite:180]

## Agent roles

| Agent | Primary role | Authoritative inputs | Allowed outputs | Not allowed without explicit approval |
|---|---|---|---|---|
| Central controller | Plan, route, gate, validate, accept, halt | Active task cards, queue state, runtime logs | Task cards, gate decisions, acceptance records | Directly authorizing high-risk production changes outside approved boundaries [cite:175] |
| Hermes | Local code execution, sandbox implementation, tests, diff review, bounded file edits | Repository working tree, approved task scope | Code changes, tests, logs, patch evidence | Unauthorized production writes or scope expansion [cite:175] |
| WorkBuddy | External business-state retrieval and workflow support | Latest workflow and business facts | Factual snapshots, execution support results | Overriding control-plane approvals or strategy acceptance [cite:175] |
| PI Agent | Portfolio and trading source of truth | A-share investment-agent records | Holdings and buy/sell facts | Being replaced by inferred downstream state [cite:176] |
| Local Ollama/Qwen | Interpretation, summarization, direction support | Repository artifacts and fetched outputs | Analysis notes, summaries, low-risk reasoning support | Acting as authoritative fact source or executing production changes [cite:176] |

## Authority boundaries

The central controller may autonomously coordinate and maximize calls across Hermes, WorkBuddy, and PI Agent after authorization to operate the orchestration layer is granted.[cite:175] The controller may also create governance documents, task-queue skeletons, routing rules, and handoff structures that improve automation continuity.[cite:175]

The following remain blocked unless separately and explicitly approved by the user: writes to holdings, trades, scoring mathematics, production scheduling, publication strategies, and production applies.[cite:175] No downstream recommendation, audit artifact, or model output may be used to infer or overwrite the authoritative portfolio state maintained through PI Agent.[cite:176]

## State system

The control plane uses repository files as the single durable coordination layer. Chat is advisory; disk state is authoritative for execution continuity.[cite:180]

### Required directories

- `control_plane/active/`: active task cards with scope, non-goals, gates, evidence, and closeout.
- `control_plane/queue/`: queued tasks, grouped by priority, agent, and approval state.
- `control_plane/runtime/`: current locks, route decisions, handoff snapshots, and recent execution metadata.
- `control_plane/baselines/`: read-only validation reports, pre-change inventories, and gate logs.
- `control_plane/backups/`: recovery copies for tasks that are explicitly authorized to overwrite outputs.

## Task lifecycle

Every material task follows the same state machine.

| Stage | Purpose | Required artifact |
|---|---|---|
| Intake | Capture intent and constraints | Queue item or task request note |
| Plan | Convert goal into explicit scope, non-goals, agents, and gates | Active task card |
| Route | Assign execution to the correct agent | Runtime route record or task card update |
| Execute | Perform bounded work | Agent log, patch, or factual output |
| Validate | Check results against gates and evidence | Baseline report, test log, or validation note |
| Close | Mark accepted, rejected, rolled back, or paused | Task card closeout block |

No task should advance automatically across a gate if the next stage changes authorization level, writes business outputs, or broadens scope. When uncertainty appears, the controller stops and requests approval rather than improvising.[cite:180]

## Routing rules

Use the cheapest safe agent that can complete the task while preserving evidence.

- Route local repository edits, tests, and bounded code changes to Hermes.[cite:175]
- Route latest holdings and buy/sell truth to PI Agent; that state remains authoritative.[cite:176]
- Route external workflow facts or operational pulls to WorkBuddy when they are not already local.[cite:175]
- Route interpretation, synthesis, and low-risk summarization to local Ollama/Qwen when that reduces manual relay without changing facts.[cite:176]
- Keep the central controller responsible for cross-agent consistency, gate logic, and final acceptance.[cite:175]

## Execution defaults

Unless a task card says otherwise, the default operating rules are:

- Prefer read-only discovery before any write.
- Create a baseline before authorized overwrite actions.
- Back up only the files within approved scope before destructive or replacing writes.
- Use explicit gates for authorization jumps.
- Record hashes, logs, and key outputs whenever a task reaches a review point.
- Treat non-zero exits, mismatched artifacts, missing evidence, or unexpected file changes as stop conditions.

## Approval classes

| Class | Description | Examples |
|---|---|---|
| A | Read-only discovery and planning | Inventory, grep, schema inspection, report generation |
| B | Bounded repo-local implementation and tests | Patch approved files, run targeted tests, diff review |
| C | Authorized audit/output overwrite with recovery | Refresh audit artifacts, rebuild non-trading reports |
| D | High-risk business or production change | Holdings, trades, score math, production scheduling, apply |

Classes A through C may be automated only when the task card explicitly permits them and the user has granted the relevant scope. Class D always requires separate explicit approval.[cite:175]

## Evidence and acceptance

Acceptance must be tied to evidence stored on disk. At minimum, a completed task should preserve the active task card, relevant logs, any baseline or backup path, and the acceptance statement that defines what the result proves and what it does not prove.[cite:180]

Acceptance of an audit or control-plane task does not imply strategy approval, trade approval, portfolio approval, or production scheduling approval unless the task card explicitly says so and the user separately authorized that class of change.[cite:175]

## Stop conditions

The controller must halt and ask for user input when any of the following occurs:

- Requested action conflicts with the current task card.
- The needed next step crosses into a higher approval class.
- The authoritative source of truth is stale, unavailable, or contradicted.
- Expected artifacts are missing, malformed, or inconsistent with gate criteria.
- An execution agent appears to have changed scope, touched unexpected files, or produced ambiguous results.
- Conversation context and disk state disagree.

## Operating principle

The ideal user experience is that the controller handles planning, delegation, evidence gathering, and closeout with minimal user relay. The user's role is to set objectives and authorize boundary crossings; the system's role is to carry the work to the next justified stopping point without repeated manual orchestration.[cite:175][cite:168]
