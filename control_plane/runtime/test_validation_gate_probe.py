#!/usr/bin/env python3
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path('/Users/kaka/stock 0518/adaptive_factor_search')
RUNTIME = ROOT / 'control_plane' / 'runtime'
SRC = RUNTIME / 'polaris_dashboard.py'
BACKUP = RUNTIME / 'polaris_dashboard.py.controlled_probe.backup'
REPORT_JSON = RUNTIME / 'polaris_dashboard.validation_report.json'
HEALTH_JSON = RUNTIME / 'polaris_dashboard.health.json'
LOG_DIR = RUNTIME / 'logs'
PROBE_LOG = LOG_DIR / 'validation_gate_probe.fail.log'
RESTORE_LOG = LOG_DIR / 'validation_gate_probe.restore.log'
CONTROLLED_CHECK_ID = 'controlled_probe_failure'
CONTROLLED_EVIDENCE_PATH = 'control_plane/runtime/polaris_dashboard.py'
INJECTION_ANCHOR = "    overall_status = 'pass' if not any(check['status'] == 'fail' and check['severity'] == 'error' for check in checks) else 'fail'\n"
INJECTION_BLOCK = """    add_check(
        'controlled_probe_failure',
        'error',
        False,
        'Controlled probe failure injected for publish-gate verification.',
        'control_plane/runtime/polaris_dashboard.py',
        'Remove controlled probe injection after validation-gate verification.',
    )
    overall_status = 'pass' if not any(check['status'] == 'fail' and check['severity'] == 'error' for check in checks) else 'fail'\n"""


def run_render() -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ['python3', str(SRC), '--render-static'],
        cwd=str(ROOT),
        text=True,
        capture_output=True,
    )


def write_log(path: Path, proc: subprocess.CompletedProcess[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text((proc.stdout or '') + (proc.stderr or ''), encoding='utf-8')


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> int:
    original = SRC.read_text(encoding='utf-8')
    assert_true(INJECTION_ANCHOR in original, 'controlled probe injection anchor not found')
    shutil.copy2(SRC, BACKUP)
    SRC.write_text(original.replace(INJECTION_ANCHOR, INJECTION_BLOCK, 1), encoding='utf-8')

    try:
        fail_proc = run_render()
        write_log(PROBE_LOG, fail_proc)
        assert_true(fail_proc.returncode != 0, 'controlled validation fail probe unexpectedly passed')

        report = load_json(REPORT_JSON)
        health = load_json(HEALTH_JSON)
        fails = [check for check in report.get('checks', []) if check.get('status') == 'fail']
        controlled = next((check for check in fails if check.get('id') == CONTROLLED_CHECK_ID), None)
        alerts = health.get('alerts', [])
        first_alert = alerts[0] if alerts else {}

        assert_true(report.get('overall_status') == 'fail', 'validation_report overall_status should be fail during probe')
        assert_true(report.get('failure_count', 0) >= 1, 'validation_report failure_count should be positive during probe')
        assert_true(controlled is not None, 'controlled_probe_failure check missing from validation_report')
        assert_true(controlled.get('severity') == 'error', 'controlled_probe_failure severity should be error')
        assert_true(controlled.get('status') == 'fail', 'controlled_probe_failure status should be fail')
        assert_true(controlled.get('evidence_path') == CONTROLLED_EVIDENCE_PATH, 'controlled_probe_failure evidence_path mismatch')
        assert_true(str(first_alert.get('message', '')).startswith('Publish blocked by validation:'), 'health.alerts[0] should be validation block alert')
        assert_true(first_alert.get('check_id') == CONTROLLED_CHECK_ID, 'health.alerts[0].check_id mismatch')
        assert_true(first_alert.get('evidence_path') == CONTROLLED_EVIDENCE_PATH, 'health.alerts[0].evidence_path mismatch')
        assert_true('Artifact validation failed:' in PROBE_LOG.read_text(encoding='utf-8'), 'probe log missing publish-block failure output')
    finally:
        shutil.copy2(BACKUP, SRC)
        BACKUP.unlink(missing_ok=True)

    restore_proc = run_render()
    write_log(RESTORE_LOG, restore_proc)
    assert_true(restore_proc.returncode == 0, 'restore rebuild failed after controlled probe')

    restored_report = load_json(REPORT_JSON)
    restored_health = load_json(HEALTH_JSON)
    restored_validation_alerts = [
        alert for alert in restored_health.get('alerts', [])
        if str(alert.get('message', '')).startswith('Publish blocked by validation:')
    ]

    assert_true(restored_report.get('overall_status') == 'pass', 'restored validation_report overall_status should be pass')
    assert_true(restored_report.get('failure_count') == 0, 'restored validation_report failure_count should be 0')
    assert_true(not restored_validation_alerts, 'validation block alerts should be cleared after restore rebuild')

    result = {
        'probe': {
            'report_overall_status': report.get('overall_status'),
            'report_failure_count': report.get('failure_count'),
            'first_alert': first_alert,
            'controlled_failure': controlled,
            'probe_log': str(PROBE_LOG.relative_to(ROOT)),
        },
        'restore': {
            'restored_build_status': restored_report.get('overall_status'),
            'restored_failure_count': restored_report.get('failure_count'),
            'restore_log': str(RESTORE_LOG.relative_to(ROOT)),
        },
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(json.dumps({'status': 'fail', 'message': str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        raise SystemExit(1)
