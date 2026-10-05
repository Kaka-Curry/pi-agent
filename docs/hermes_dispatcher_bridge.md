# Hermes Dispatcher Bridge

`control_plane/hermes_dispatcher_bridge.py` is the admission-controlled handoff between the Polaris
controller and Hermes. It turns one controller-authorized queue request into exactly one conformant
dispatcher task card and dispatches only that card.

## Position in the authority chain

```text
structured request
-> control_plane/queue/inbox/
-> controller/orchestrator gate            (bridge evaluate_gate)
-> control_plane/queue/ready/
-> control_plane/active/
-> conformant control_plane/tasks/pending/ card
-> task_dispatcher.dispatch_card(single card only)
-> Hermes
-> agent receipt
-> dispatcher archive
```

The bridge never calls `task_dispatcher.dispatch_pending()` (that helper sweeps the whole pending queue).
It only ever dispatches the card it created for the request it was given.

## Usage

```bash
python3 control_plane/hermes_dispatcher_bridge.py \
  --inbox control_plane/queue/inbox/<TASK>__INBOX.md \
  --control-plane-root control_plane \
  --hermes-bin <hermes executable> \
  --json
```

| Flag | Meaning |
|---|---|
| `--inbox PATH` | Queue request to convert (required). |
| `--control-plane-root PATH` | Control-plane root; defaults to the directory holding the bridge. |
| `--hermes-bin PATH` | Agent executable handed to the dispatcher. |
| `--dry-run` | Run every gate check, write nothing. |
| `--stage-only` | Write the card into `tasks/pending/` but do not dispatch. |
| `--overwrite` + `--overwrite-reason TEXT` | Replace an existing card for the same task id, with an audit record. |
| `--now ISO8601` | Evaluate expiry against a fixed instant (tests, replayed decisions). |
| `--json` | Emit the machine-readable result document. |

## Exit codes and statuses

| Exit | Status | Meaning |
|---|---|---|
| 0 | `completed` | Card dispatched and archived as completed. |
| 1 | `usage_error` | Bad invocation or missing overwrite reason. |
| 2 | `rejected` / `dry_run_rejected` | Boundary refusal (scope, protected domain, approval class, mode, authorization); the `dry_run_` prefix marks a `--dry-run` refusal, which writes nothing. |
| 3 | `held` | Valid but blocked (expired request, duplicate task id, stale agent receipt, awaiting approval). |
| 4 | `failed` | Dispatched but the run failed or the receipt is unusable. |
| 5 | `dry_run_ready` | Gate satisfied; nothing written. |

## Request format

An inbox request is markdown with `- Key: value` bullets and `## ` sections. The bridge reads:

- `- Task ID`, `- Requested by`, `- Requested at`, `- Expected receipt path`
- `## Objective`
- `## Declared target set` (bullets)
- `## Authorized write scope (allowed_paths)` (bullets; `## Allowed paths` is accepted too)
- `## Non-goals` (bullets)
- `## Stop conditions` (bullets)
- `## Controller authorization` — one fenced ```json block

The authorization block is what makes the handoff legitimate. It must carry `controller_id`,
`authorized_by`, `authorization_ref`, `authorized_at`, `approval_class` (A or B), `task_mode`
(`READ_ONLY` or `PROPOSAL_ONLY`), `execution_authorized` absent or `false`, `execution_agent`, `acceptance`,
`rollback` and `expires_at`. `authorization_ref` must resolve to an existing document under
`active/` or `queue/ready/` that mentions the task id; references written with the house
`control_plane/` prefix are normalized.

## Card contract

Cards are emitted against `control_plane/contracts/hermes_bridge_task.schema.json` and the dispatcher's own
`validate()` contract: `schema_version: control_plane.task_card/1.0`, `task_id`, `objective`,
`task_mode`, `execution_authorized: false`, `prohibited_domains` containing holdings, trading, scoring_math,
production_scheduling and publish_policy, `execution_agent`, `allowed_paths`, `acceptance`, `rollback` and
`expires_at`. `validate_card_shape()` re-checks the required keys before the card is written, so a malformed
card is refused rather than handed to the dispatcher.

The bridge's own result document is described by
`control_plane/contracts/hermes_bridge_receipt.schema.json`, and it surfaces the dispatcher's real fields:
`status`, `status_authority`, `detail`, `card_json_status`, the dispatcher receipt path and the archive
path.

## Admission control, not execution isolation

The bridge's checks (scope inside `control_plane/`, protected-domain tokens, path shape, approval ceiling,
mode, expiry) are **admission control**: they decide whether a request may become a card. They are not
execution isolation. `control_plane/task_dispatcher.py` does not re-validate `target` or `allowed_paths`,
so the bridge is the only gate on the declared path set — a card that reached `tasks/pending/` by another
route would not be re-checked by the dispatcher. This is a known limitation of the current dispatcher and is
recorded as a governance gap in the installation receipt.

## Scope boundary

The house dispatch policy (`control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md`) requires a dispatchable
task's scope to be fully inside `control_plane/`. The bridge enforces that rule, so a repository-level
request (`tests/`, `docs/`, or any other path outside `control_plane/`) is refused with
`scope.inside_control_plane`. Tasks that must write outside `control_plane/` need either a direct one-time
authorization or an amended policy envelope; the bridge must not be loosened unilaterally.

## Safety envelope

- No trading, portfolio, scoring-math, production-scheduling or publish-policy authority — ever.
- No `EXECUTION_AUTHORIZED` mode; the bridge cannot authorize execution.
- No environment mutation beyond what the dispatcher itself needs.
- No silent overwrite: replacement requires `--overwrite` plus a recorded reason, and the replaced card's
  path and hash are written to the audit log.
- No real agent invocation in tests: the suites use a fake agent binary against a temporary control plane.

## Tests

```bash
python3 -m pytest -q tests/test_hermes_dispatcher_bridge.py
python3 -m pytest -q tests/test_control_plane_state_machine.py
```

The bridge suite builds a throwaway control plane in a temporary directory, drops a fake agent binary into
it and covers the twelve required cases (archive routing for completed/failed/awaiting_approval, missing
agent binary, unrelated pending cards, duplicate task id, overwrite audit, expiry, protected domain,
no `dispatch_pending()`, and the pre-existing state-machine suite staying green).
