#!/usr/bin/env python3
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path('/Users/kaka/stock 0518/adaptive_factor_search')
TASKS_ROOT = ROOT / 'control_plane' / 'tasks'
OUTPUT_JSON = ROOT / 'control_plane' / 'runtime' / 'queue_lifecycle_inventory.json'

CANONICAL_STATUS_TO_BUCKET = {
    'PENDING': 'pending',
    'AWAITING_APPROVAL': 'awaiting_approval',
    'READY': 'ready',
    # A-1a canonicalization: historical IN_PROGRESS normalises onto the canonical status
    # `executing`. `running` is a legacy wire token only (see contracts/task_lifecycle_contract.json).
    'IN_PROGRESS': 'executing',
    'BLOCKED': 'blocked',
    'COMPLETED': 'completed',
    'FAILED': 'failed',
    'CANCELLED': 'cancelled',
}

READ_ALIASES = {
    'ACTIVE': 'IN_PROGRESS',
    'EXECUTING': 'IN_PROGRESS',
    'RUNNING': 'IN_PROGRESS',
    'IN_PROGRESS': 'IN_PROGRESS',
    'PENDING': 'PENDING',
    'AWAITING_APPROVAL': 'AWAITING_APPROVAL',
    'READY': 'READY',
    'BLOCKED': 'BLOCKED',
    'COMPLETED': 'COMPLETED',
    'FAILED': 'FAILED',
    'CANCELLED': 'CANCELLED',
}

SEVERITY_ORDER = {'error': 3, 'warn': 2, 'info': 1}


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding='utf-8'))


def normalize_status(value: Any) -> str | None:
    if value is None:
        return None
    token = str(value).strip().upper()
    return READ_ALIASES.get(token)


def add_issue(issues: list[dict[str, Any]], severity: str, code: str, message: str, **extra: Any) -> None:
    issue = {'severity': severity, 'code': code, 'message': message}
    issue.update(extra)
    issues.append(issue)


def scan_task(path: Path) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    try:
        data = load_json(path)
    except Exception as exc:
        add_issue(issues, 'error', 'json_parse_error', f'Failed to parse JSON: {exc}')
        return {
            'path': str(path.relative_to(ROOT)),
            'bucket_from_path': path.parent.name,
            'status': None,
            'normalized_status': None,
            'task_mode': None,
            'execution_authorized': None,
            'issues': issues,
            'max_severity': 'error',
        }

    bucket_from_path = path.parent.name
    status = data.get('status')
    normalized_status = normalize_status(status)
    bucket = data.get('bucket')
    task_mode = data.get('task_mode')
    execution_authorized = data.get('execution_authorized')
    task_id = data.get('id') or path.stem

    if not data.get('id'):
        add_issue(issues, 'warn', 'missing_id', 'Task card has no explicit id; filename fallback used.', fallback_id=path.stem)
    if normalized_status is None:
        add_issue(issues, 'error', 'unknown_status', 'Task status is missing or unsupported.', raw_status=status)
    else:
        expected_bucket = CANONICAL_STATUS_TO_BUCKET[normalized_status]
        if bucket_from_path != expected_bucket:
            add_issue(issues, 'error', 'status_bucket_path_mismatch', 'Path bucket does not match canonical bucket for status.', expected_bucket=expected_bucket, actual_bucket=bucket_from_path, normalized_status=normalized_status)
        if bucket is None:
            add_issue(issues, 'warn', 'missing_bucket_field', 'Task card has no bucket field.', expected_bucket=expected_bucket)
        elif bucket != expected_bucket:
            add_issue(issues, 'error', 'bucket_field_mismatch', 'Task card bucket field does not match canonical bucket for status.', expected_bucket=expected_bucket, actual_bucket=bucket)

    if task_mode not in {'PROPOSAL_ONLY', 'EXECUTION_AUTHORIZED', 'READ_ONLY', 'proposal_only', 'read_only'}:
        add_issue(issues, 'warn', 'unknown_task_mode', 'Task mode is missing or non-canonical.', raw_task_mode=task_mode)

    canonical_mode = None if task_mode is None else str(task_mode).upper()
    if canonical_mode == 'PROPOSAL_ONLY' and execution_authorized not in {False, None}:
        add_issue(issues, 'error', 'proposal_with_execution_auth', 'PROPOSAL_ONLY task cannot have execution_authorized=true.')
    if normalized_status == 'AWAITING_APPROVAL' and execution_authorized is True:
        add_issue(issues, 'error', 'awaiting_approval_with_execution_auth', 'AWAITING_APPROVAL task cannot have execution_authorized=true.')
    if normalized_status in {'READY', 'IN_PROGRESS', 'BLOCKED'}:
        if canonical_mode != 'EXECUTION_AUTHORIZED' or execution_authorized is not True:
            add_issue(issues, 'error', 'execution_state_without_auth', 'Execution state requires EXECUTION_AUTHORIZED and execution_authorized=true.', normalized_status=normalized_status)

    if normalized_status == 'COMPLETED':
        if not data.get('closeout_receipt'):
            add_issue(issues, 'warn', 'completed_missing_receipt', 'COMPLETED task lacks closeout_receipt.')
        if not data.get('completed_at'):
            add_issue(issues, 'warn', 'completed_missing_completed_at', 'COMPLETED task lacks completed_at.')

    max_severity = 'info'
    for issue in issues:
        if SEVERITY_ORDER[issue['severity']] > SEVERITY_ORDER[max_severity]:
            max_severity = issue['severity']

    return {
        'id': task_id,
        'title': data.get('title'),
        'path': str(path.relative_to(ROOT)),
        'bucket_from_path': bucket_from_path,
        'bucket_field': bucket,
        'status': status,
        'normalized_status': normalized_status,
        'task_mode': task_mode,
        'execution_authorized': execution_authorized,
        'issues': issues,
        'max_severity': max_severity,
    }


def main() -> int:
    tasks = [scan_task(path) for path in sorted(TASKS_ROOT.rglob('*.json'))]
    severity_counts = Counter(issue['severity'] for task in tasks for issue in task['issues'])
    status_counts = Counter(task['normalized_status'] or 'UNKNOWN' for task in tasks)
    mismatched = [task for task in tasks if task['issues']]

    report = {
        'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'scope': 'control_plane/tasks/',
        'mode': 'inventory_only',
        'summary': {
            'task_count': len(tasks),
            'tasks_with_issues': len(mismatched),
            'issue_counts': dict(severity_counts),
            'normalized_status_counts': dict(status_counts),
        },
        'tasks': tasks,
    }
    OUTPUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report['summary'], ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
