# CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA — Implementation / Validation Receipt

- Task ID: `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA`
- Status at receipt time: `executing`
- Scope: bounded agent-slot contract closure, future-adapter empty-state semantics, minimal schema validation, and dashboard-safe degradation behavior.
- Generated at: 2026-09-27T12:12:07+08:00

## Contract and schema locations

- Contract: `control_plane/contracts/agent_slot_schema_contract.json`
- Schema document: `control_plane/runtime/POLARIS_AGENT_SLOT_SCHEMA_V1C.md`
- Read-model: `control_plane/runtime/polaris_agent_slots.v1c.json`
- Static shell renderer: `control_plane/runtime/polaris_dashboard.py`
- Static dashboard artifact: `control_plane/runtime/polaris_dashboard.static.html`

## Unified slot serialization

Five slot classes are serialized in the current read-model:

1. `perplexity` — role=`controller`, task_status=`EXECUTING`
2. `hermes` — role=`bridge`, task_status=`IDLE`
3. `pi_agent` — role=`investment_adapter`, task_status=`IDLE`
4. `cursor` — role=`editor_adapter`, task_status=`IDLE`
5. `future_adapter` — role=`future_adapter`, task_status=`UNBOUND`

All five serialized slots currently include the required pane-contract fields:

- `slot_id`
- `identity`
- `role`
- `status`
- `current_task`
- `evidence`
- `capabilities`
- `handoff`

## Future adapter empty-state semantics

`future_adapter` is represented as a schema-stable reserved placeholder rather than a live execution surface.

- `status=reserved`
- `current_task.status=UNBOUND`
- `current_task.task_mode=PROPOSAL_ONLY`
- `handoff.state=not_applicable`
- evidence summary explicitly states that no active execution surface is enabled

This preserves visibility of future pane contracts without enabling live routing, broker execution, trading, capital movement, or other protected production actions.

## Dashboard degradation behavior

The static dashboard now renders agent slot validation through a dedicated `Slot validation` panel sourced from `agent_slots.validation`.

Observed safe degradation posture:

- missing or partial slot data is normalized through `normalize_agent_slot(...)`
- minimal field validation is enforced through `validate_agent_slot_minimal(...)`
- validation summaries are aggregated through `build_agent_slot_validation_summary(...)`
- template replacement includes `__SLOT_VALIDATION_HTML__`, so degradation output is visible in the static shell instead of failing render

This satisfies the acceptance requirement that dashboard rendering does not crash when slot fields are incomplete.

## Validation evidence

- Rebuilt static dashboard successfully via `python3 control_plane/runtime/polaris_dashboard.py --render-static`
- Dashboard health during validation: `healthy`
- Unified read-model validation summary:
  - `perplexity` → missing fields: none
  - `hermes` → missing fields: none
  - `pi_agent` → missing fields: none
  - `cursor` → missing fields: none
  - `future_adapter` → missing fields: none

## Notes

- Dispatcher receipt already exists separately at `control_plane/receipts/CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA_dispatcher_receipt.md`.
- This receipt covers implementation and validation evidence only; it does not mark the task complete.
