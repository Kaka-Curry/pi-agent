# Polaris Control Panel Vision / IA Delta

- Status: Vision supplement / post-v1-A roadmap
- Scope: control-plane-only product vision and information-architecture delta
- Purpose: Freeze the target shape of the Polaris Control Panel above the current v1-A Dynamic Read Model implementation
- Relationship to v1-A: v1-A remains the approved Phase-1 foundation; this document defines the upper-layer cockpit evolution that follows it

## Why this supplement exists

The current v1-A target is intentionally narrow: build a dynamic read model, generate derived state from authority files, keep the desktop/static entry working, and replace the process-centric health model with a local-static-first model. That scope is still correct.

However, the long-term Polaris destination is broader than a health dashboard. Polaris should evolve into the unified visual operating surface for the full system: control-plane state, agent panes, runtime architecture, trading-system views, data freshness, and future extension slots.

This supplement freezes that broader product vision so that:

1. v1-A is treated as a foundation rather than a final UI shape.
2. Future iterations do not drift back toward a narrow "runtime health only" panel.
3. Agent, trading, and realtime-data integration can be layered on top of a stable read model instead of being improvised later.

## Product definition

Polaris Control Panel is the top-level desktop cockpit for the Polaris system.

It should provide, within one unified local-first interface:

- A global control panel for the whole system.
- Embedded panes for Perplexity, Pi Agent, Hermes, WorkBuddy, Cursor, and future agents.
- A continuously refreshed view of Polaris architecture, runtime status, task flow, approvals, receipts, and blockers.
- Embedded investment-system surfaces, including review results, holdings state, trading interfaces, and analysis pages.
- A trustworthy realtime data circulation layer with freshness, source labeling, and integrity signals.
- Reserved extension interfaces for future tools, panes, plugins, and data providers.

## Product principles

### 1. Local-first desktop cockpit

Polaris should behave like a locally openable desktop control surface rather than a browser-dependent admin console. Static HTML and pywebview entry points remain first-class even when localhost sockets are unavailable.

### 2. Authority-file-backed state

Displayed status must be reconstructible from authority files. UI cache, derived read models, and embedded panes may accelerate rendering, but they must not become the source of truth for task state, approvals, receipts, or holdings authority.

### 3. Unified shell, multi-agent backend

The front-end should feel like one operating shell. Behind that shell, distinct agents keep separate responsibilities, permissions, and execution surfaces. Polaris coordinates them; it does not collapse them into one undifferentiated chatbot.

### 4. Explicit source hierarchy

Every major panel must identify where its data comes from, how fresh it is, and whether it is authoritative, derived, cached, or unavailable. Holdings and buy/sell records must continue to treat the Pi Agent A-share investment interface as the authority source unless a later governance document explicitly changes that rule.

### 5. Extensible without redesign

Adding a new agent, data source, analytics page, or execution module should require a new adapter and pane registration, not a control-panel rewrite.

## Vision layers

The target control panel should be understood as five stacked layers.

### Layer A: Shell / workspace UI

The shell is the visible desktop frame.

It owns:

- Top navigation and workspace switching.
- Resizable multi-pane layout.
- Global alerts and approval banners.
- Theme, density, and layout presets.
- Pane docking, pinning, and tab groups.

### Layer B: Control-plane read model

This layer is the core operational substrate.

It owns:

- Aggregation from `control_plane/tasks/`, `control_plane/receipts/`, and `control_plane/runtime/`.
- Derived state artifacts for dashboard rendering.
- Canonical task board views.
- Runtime health and environment capability summaries.
- Approval, blocker, and execution-lane summaries.

v1-A belongs primarily to this layer.

### Layer C: Agent container layer

This layer hosts agents as visible work panes.

Initial target agents:

- Perplexity
- Pi Agent
- Hermes
- WorkBuddy
- Cursor

Future agents should plug into the same pane model through adapter contracts.

Each agent pane should eventually expose:

- Identity and role
- Current mode/status
- Conversation surface or embedded bridge surface
- Current assigned task(s)
- Permission envelope
- Recent evidence / receipts / logs
- Hand-off entry points

### Layer D: Investment application layer

This layer brings trading and research surfaces into the same cockpit.

Target surfaces include:

- Daily review / recap
- Holdings overview
- Trade blotter / execution surface
- Analysis and factor pages
- Risk and exposure views
- Strategy status and diagnostics

These surfaces may start as embedded local pages, static panels, or adapters to existing tools before they become fully native Polaris modules.

### Layer E: Data bus and extension layer

This layer handles realtime circulation and future expansion.

It should own:

- Data-provider adapters
- Freshness and heartbeat tracking
- Source labels and integrity checks
- Event forwarding between panes
- Plugin registration points
- Future agent/tool/panel attachment contracts

## Information architecture delta

The current runtime panel is centered on health, anomalies, queue/active/receipt tables, and phase-era operational diagnostics. That is useful, but it is not yet the final information architecture.

The target IA should evolve toward the following top-level areas.

### 1. System Overview

Purpose: let the operator judge, within seconds, whether Polaris is healthy enough to operate.

Should include:

- Global operating status
- Approval queue summary
- Active task count and blocked task count
- Agent availability summary
- Runtime capability summary
- Data freshness summary
- Key alerts and action-required banners

### 2. Task Board

Purpose: make the task system legible as the main control-plane surface.

Should include:

- Task swimlanes by state
- Awaiting approval queue
- Active execution lanes by agent
- Recent completions and receipts
- Task detail drawer with authority-file provenance
- Filters by class, mode, agent, risk, and domain

### 3. Agent Activity

Purpose: show who is doing what, under what authority, and with what current evidence.

Should include:

- Agent roster and role cards
- Embedded pane entry points
- Current assignment and last handoff
- Permission and execution envelope
- Recent logs / receipts / conversation summary
- Bridge and adapter health

### 4. Runtime Operations

Purpose: surface environment reality without over-weighting process/socket status.

Should include:

- Local-static-first health result
- Desktop entry status
- Render artifact freshness
- Environment capability matrix
- Watchers, pollers, and adapter status
- Degraded-mode explanations

### 5. Investment Workspace

Purpose: merge the trading system into the same operator cockpit.

Should include:

- Holdings summary
- Position and cash state
- Trade execution surface
- Daily review / recap surface
- Analysis pages and diagnostics
- Source freshness and authority labels

### 6. Data & Integrations

Purpose: make data circulation trustworthy and extensible.

Should include:

- Connected sources and freshness
- Schema / adapter health
- Event bus or sync status
- Ingestion failures or drift alerts
- Extension slots and registration state

## Embedded agent vision

Polaris should not merely link outward to agents; it should progressively embed them into one shell.

### Minimum viable embedded-agent model

Before full conversation embedding exists, each agent slot should show:

- Agent name
- Online / degraded / unavailable state
- Current task and queue
- Last evidence timestamp
- Open action button
- Bridge or adapter notes

### Full embedded-agent target

Later iterations should support richer embedded panes with:

- Direct conversation view
- Task-context-aware prompt handoff
- Shared evidence context
- Cross-agent routing controls
- Inline receipt and result inspection

## Trading-system migration vision

The stock system should gradually appear inside Polaris rather than remain operationally separate.

### Migration targets

- Review results panel
- Holdings state panel
- Trading panel
- Analysis / research panel
- Risk-control / anomaly panel

### Authority rule

Until superseded by a future explicit governance document, the Pi Agent A-share investment interface remains the authority source for holdings and buy/sell records. Polaris may display synchronized derived views, but it must not infer live holdings from downstream artifacts when the authority source is available.

## Realtime data requirements

Realtime circulation must be visible and testable rather than assumed.

Every major dynamic data source should expose:

- Source name
- Authority class
- Last update time
- Freshness state
- Validation status
- Degraded-mode explanation when stale or unavailable

The panel should distinguish clearly between:

- authoritative
- derived
- cached
- stale
- unavailable

## Extension interface requirements

The control panel should preserve clean interfaces for future growth.

At minimum, future design should support:

- New agent pane registration
- New local page embedding
- New data-adapter registration
- New analytics module registration
- New approval / action widget registration

Recommended contract families:

- `pane_adapter`
- `agent_adapter`
- `data_adapter`
- `workspace_module`
- `action_widget`

## Relationship to v1-A

v1-A should continue unchanged as the immediate implementation target.

Its job is to provide:

- A stable dynamic read model
- Rebuildable derived state files
- Local-static-first health semantics
- A usable local desktop/static entry
- Offline tests for the read model

Those outputs are prerequisites for the larger cockpit. They are not the full cockpit themselves.

## Recommended roadmap after v1-A

### v1-B: IA uplift

- Rework dashboard information architecture around Overview / Task Board / Agent Activity / Runtime Operations.
- Keep static-first rendering.
- Introduce pane-slot placeholders for agent embedding.

### v1-C: Agent slots

- Add visible slots/cards for Perplexity, Pi Agent, Hermes, WorkBuddy, Cursor.
- Show adapter status, current task, last evidence, and open actions.
- Do not require full chat embedding yet.

### v2-A: Investment workspace bridge

- Add holdings/review/analysis/trading pane shells.
- Introduce authority labels and freshness indicators.
- Synchronize from Pi Agent authority surfaces.

### v2-B: Realtime bus and extensions

- Add data source registry, freshness monitoring, adapter diagnostics, and extension registry.
- Introduce standardized pane and data contracts for future modules.

### v3: Unified embedded cockpit

- Add richer cross-agent pane embedding and routed interaction flows.
- Support shared evidence context and cross-pane navigation.
- Keep authority-file governance and explicit risk gates intact.

## Non-goals for v1-A

To avoid scope confusion, the following remain outside v1-A even though they are part of the long-term vision:

- Full embedded multi-agent conversations
- Trading execution migration
- Live holdings authority bridge implementation
- Realtime market data bus implementation
- Generic plugin marketplace or third-party extension framework
- Full native app rewrite

## Decision

Polaris should be treated as the full-system visual operating shell.

The current `Dynamic Read Model` task is therefore the first operational substrate for that shell, not the endpoint. All future dashboard work should be evaluated against this product vision so the implementation keeps moving toward a unified control panel rather than drifting back to a narrow runtime-only status page.
