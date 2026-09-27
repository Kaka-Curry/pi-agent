# READY Queue Item — Controller Authorization

- Task ID: POLARIS-EXECUTION-AGENT-ENVELOPE-V1
- Queue state: READY
- Created at: 2026-09-27T17:17:01+0800
- Queue class: Class-B / EXECUTION_AUTHORIZED inside the amended three-root envelope (control_plane/, tests/, docs/)
- Prepared from: this record is the controller-issued authorization document referenced by the task card
  `control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` (`authorization.authorization_ref`).

## Authorization (controller-issued; record of the owner's ruling, not a new grant)

- controller_id: polaris-controller
- authorized_by: Kaka
- authorization_ref: control_plane/queue/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1__READY.md
- authorized_at: 2026-09-27T17:17:01+0800
- expires_at: 2026-10-04T17:17:01+0800
- approval_class: B
- task_mode: EXECUTION_AUTHORIZED
- execution_authorized: true
- assigned execution_agent: Cursor
- authority statement: A capability never authorizes an action; authority remains in task cards and policy files.
  This record carries the owner's decision only. Nothing here widens the Class-B ceiling, the protected-domain
  list, or the envelope.

## Owner rulings this record carries (verbatim, in-session)

1. Design ruling on `execution_agent` authority (option B): 「B：契约放宽为 Hermes | Cursor（与服务代码一致，2 处都要改，且要补"perplexity 永远只许 PROPOSAL_ONLY"的断言）；」
2. Authorization route (option A): 「A（推荐，合角色分工）：主人签发授权文书（我按你的话在 control_plane/queue/ready/ 落 authorization_ref，提及 task_id），交 Cursor 施工，我复核出回执」
3. Chosen route A means: Hermes scribes this record on explicit owner instruction, Cursor constructs, Hermes verifies and issues the receipt. Hermes still does not create authority; it records the owner's.

## Requested objective

Make the bridge-service contract agree with the already-implemented admission-control code for `execution_agent`:
widen the single-identity prose ("must be Hermes") to the controlled identity set `Hermes | Cursor` (matching
`control_plane/hermes_dispatcher_bridge.py` `ALLOWED_EXECUTION_AGENTS`), rename the misleading reason code
`execution_agent_not_hermes` to `execution_agent_not_permitted`, align the stale envelope parenthetical (contract
`:91`) with the owner-amended queue dispatch policy, and encode "a planning-only identity (perplexity) is admissible
only with task_mode PROPOSAL_ONLY" as gate-level and repository-invariant assertions.

## Authorized scope

- `control_plane/contracts/polaris_bridge_service_v0.json` — the three stale spots (`execution_agent` rule prose, the
  envelope parenthetical, the reason-code entry) plus the new explicit `permitted_execution_agents` list.
- `control_plane/contracts/hermes_bridge_task.schema.json` — the `execution_agent` property description only.
- `control_plane/runtime/polaris_bridge_service.py` — the reason-code constant and its check-name mapping only.
- `tests/` — the new assertions (gate rejection, positive Cursor path, repository invariant, contract/code consistency).
- `control_plane/receipts/POLARIS-EXECUTION-AGENT-ENVELOPE-V1_receipt.md` and `control_plane/backups/execution_agent_envelope_v1/` — receipt and pre-image backup.

## Approval ceiling

- B. C and D remain refused. No escalation is authorized by this record.

## Non-goals

- No grant of execution authority to any planning-only identity; this record only narrows the vocabulary.
- No change to role slot responsibilities (`controller` / `bridge` / `investment_adapter` / `editor_adapter` / `future_adapter`).
- No rewriting, moving or re-labelling of historical task cards, receipts or lane files (including `*.json.promoted` shadows).
- No protected-domain work (`holdings`, `trading`, `scoring_math`, `production_scheduling`, `publish_policy`).
- No scoring-math change, no write-back allowlist change, no cron/launchd change, no `git push` or history rewrite.

## Declared target set

- control_plane/contracts/polaris_bridge_service_v0.json
- control_plane/contracts/hermes_bridge_task.schema.json
- control_plane/runtime/polaris_bridge_service.py
- tests/test_hermes_dispatcher_bridge.py
- tests/test_polaris_hermes_perplexity_bridge_e2e.py
- control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json
- control_plane/queue/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1__READY.md
- control_plane/receipts/POLARIS-EXECUTION-AGENT-ENVELOPE-V1_receipt.md

## Stop conditions

- Any write outside the declared target set.
- Any approval escalation above B, or any attempt to widen the envelope or narrow the protected-domain list.
- Any need to modify `control_plane/task_dispatcher.py`, `control_plane/hermes_dispatcher_bridge.py` business logic,
  scoring math, or the write-back allowlist.
- Discovery of any consumer other than the contract entry and the two code lines referencing the old reason-code string.
- Any closed card (bucket `completed`) being rewritten; the five historical perplexity cards stay frozen.

## Next action

Cursor constructs inside the scope above, records per-file before/after hashes in the receipt, and stops at the
first stop condition. Hermes then verifies read-only and issues `control_plane/receipts/POLARIS-EXECUTION-AGENT-ENVELOPE-V1_receipt.md`.
