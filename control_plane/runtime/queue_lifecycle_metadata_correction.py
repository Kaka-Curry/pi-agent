#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path('/Users/kaka/stock 0518/adaptive_factor_search')
TASKS_ROOT = ROOT / 'control_plane' / 'tasks'
INVENTORY_PATH = ROOT / 'control_plane' / 'runtime' / 'queue_lifecycle_inventory.json'
REPORT_PATH = ROOT / 'control_plane' / 'runtime' / 'queue_lifecycle_metadata_correction.report.json'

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


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding='utf-8'))


def dump_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def should_autofix(task: dict[str, Any]) -> tuple[bool, str]:
    issues = task.get('issues', [])
    error_codes = {issue.get('code') for issue in issues if issue.get('severity') == 'error'}
    if not error_codes:
        return False, 'no_error'
    if error_codes != {'status_bucket_path_mismatch'}:
        return False, 'non_target_error_mix'

    path = task.get('path', '')
    normalized_status = task.get('normalized_status')
    task_mode = task.get('task_mode')
    execution_authorized = task.get('execution_authorized')

    if path.startswith('control_plane/tasks/completed/') and normalized_status == 'PENDING' and execution_authorized is False:
        return True, 'completed_pending_history_candidate'

    if path.startswith('control_plane/tasks/awaiting_approval/') and normalized_status == 'PENDING' and str(task_mode).upper() == 'EXECUTION_AUTHORIZED' and execution_authorized is True:
        return False, 'requires_manual_decision_active_semantics'

    return False, 'not_in_safe_autofix_profile'


def apply_fix(task_path: Path) -> dict[str, Any]:
    before = load_json(task_path)
    after = deepcopy(before)
    task_id = after.get('id') or task_path.stem
    after['id'] = task_id
    after['status'] = 'COMPLETED'
    after['bucket'] = 'completed'
    # Owner decision 2026-09-28 (甲): this tool is FORBIDDEN from writing authorization
    # fields. `task_mode` / `execution_authorized` keep their original values verbatim, so a
    # historical metadata correction can never manufacture an "authorized" claim.
    preserved_authorization = {
        'task_mode': before.get('task_mode'),
        'execution_authorized': before.get('execution_authorized'),
    }
    after['updated_at'] = now_iso()
    correction = {
        'timestamp': now_iso(),
        'tool': 'queue_lifecycle_metadata_correction.py',
        'reason': 'Stage-2 metadata correction: normalize completed historical task card to canonical completed metadata.',
        'authorization_write': 'forbidden_by_owner_decision_20260928',
        'authorization_fields_preserved': preserved_authorization,
        'fields_written': ['id', 'status', 'bucket', 'updated_at'],
    }
    history = after.get('metadata_corrections')
    if isinstance(history, list):
        history.append(correction)
    else:
        after['metadata_corrections'] = [correction]
    dump_json(task_path, after)
    return {
        'path': str(task_path.relative_to(ROOT)),
        'id': task_id,
        'before': {
            'status': before.get('status'),
            'bucket': before.get('bucket'),
            'task_mode': before.get('task_mode'),
            'execution_authorized': before.get('execution_authorized'),
        },
        'after': {
            'status': after.get('status'),
            'bucket': after.get('bucket'),
            'task_mode': after.get('task_mode'),
            'execution_authorized': after.get('execution_authorized'),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description='Stage-2 metadata correction for safe queue lifecycle mismatches.')
    parser.add_argument('--apply', action='store_true', help='Write approved safe corrections to task cards.')
    args = parser.parse_args()

    inventory = load_json(INVENTORY_PATH)
    candidates: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    applied: list[dict[str, Any]] = []

    for task in inventory.get('tasks', []):
        ok, reason = should_autofix(task)
        entry = {
            'id': task.get('id'),
            'path': task.get('path'),
            'reason': reason,
            'normalized_status': task.get('normalized_status'),
            'bucket_from_path': task.get('bucket_from_path'),
            'task_mode': task.get('task_mode'),
            'execution_authorized': task.get('execution_authorized'),
        }
        if ok:
            candidates.append(entry)
            if args.apply:
                applied.append(apply_fix(ROOT / task['path']))
        elif any(issue.get('severity') == 'error' for issue in task.get('issues', [])):
            skipped.append(entry)

    report = {
        'generated_at': now_iso(),
        'mode': 'apply' if args.apply else 'dry_run',
        'inventory_source': str(INVENTORY_PATH.relative_to(ROOT)),
        'safe_autofix_candidates': candidates,
        'skipped_error_tasks': skipped,
        'applied_fixes': applied,
        'summary': {
            'candidate_count': len(candidates),
            'skipped_error_count': len(skipped),
            'applied_fix_count': len(applied),
        },
    }
    dump_json(REPORT_PATH, report)
    print(json.dumps(report['summary'], ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
