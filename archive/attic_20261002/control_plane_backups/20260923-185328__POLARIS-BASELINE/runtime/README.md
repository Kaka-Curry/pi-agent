# Control Plane Runtime

This directory stores ephemeral but durable-on-disk runtime state for orchestration.

## Subdirectories

- `routes/`: latest route decisions for active tasks.
- `locks/`: lightweight execution locks to prevent duplicate work.
- `handoffs/`: concise cross-session or cross-agent execution summaries.

## Rules

- Runtime files document current coordination state; they do not replace active task cards.
- If chat context and runtime files disagree, prefer disk state and re-validate before acting.
- Locks must be explicit and removable; stale locks require review, not silent deletion.
