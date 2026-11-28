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


## Desktop entry

### Temporary compatibility baseline

When multiple Python interpreters are present, launch the desktop shell with the explicit python.org 3.14 framework interpreter so `pywebview` resolution is deterministic:

```bash
cd "/Users/kaka/stock 0518/adaptive_factor_search"
/Library/Frameworks/Python.framework/Versions/3.14/bin/python3 control_plane/runtime/polaris_desktop.py
```

This is a temporary desktop compatibility baseline only. It does not change the dashboard authority model, business scope, or local-static-first runtime contract.


## Validation gate regression test

Run the white-box validation-gate regression probe after changing artifact validation, atomic publish, health-alert mapping, or validation-report persistence:

```bash
cd "/Users/kaka/stock 0518/adaptive_factor_search"
python3 control_plane/runtime/test_validation_gate_probe.py
```

The probe temporarily injects a controlled failing validation check, verifies that publish is blocked and that `health.alerts[0]` exposes the validation `check_id` and `evidence_path`, then restores the source and confirms a clean passing rebuild. Review logs in `control_plane/runtime/logs/validation_gate_probe.fail.log` and `control_plane/runtime/logs/validation_gate_probe.restore.log` if it fails.

