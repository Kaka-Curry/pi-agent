# POLARIS Runtime Operations

- System: 北极星系统 / Polaris System
- Operations status: ACTIVE
- Established by: POLARIS-C-RUNTIME-FRAMEWORK

## Operator checklist

1. Confirm scope and approval ceiling before writing.
2. Create or update route and active task records.
3. Update the progress board whenever stage state materially changes.
4. Distinguish dashboard heartbeat from task heartbeat.
5. When ETA expires, mark the task or stage as overdue or remove ETA confidence.
6. Close every completed task with a receipt containing hashes and scope proof.

## Runtime hygiene

- Keep runtime artifacts human-readable and restart-safe.
- Prefer append-only historical context over destructive rewrite.
- Preserve prior closeout receipts as baselines for later stages.
- Avoid deriving task completion from dashboard liveness alone.

## Local console expectations

- The dashboard must remain read-only.
- Connection state, task state, progress, ETA confidence, and heartbeat state should be visible without inspecting files manually.
- Errors must surface directly in the console rather than leaving the page permanently in a loading state.
