#!/usr/bin/env python3
import json
import sys
from pathlib import Path


def load_snapshot(path_str: str):
    path = Path(path_str).resolve()
    data = json.loads(path.read_text(encoding='utf-8'))
    payload = data.get('payload', {})
    return path, data, payload


def tasks_by_id(payload):
    return {task.get('task_id'): task for task in payload.get('tasks', []) if task.get('task_id')}


def diff_counter(before: dict, after: dict):
    keys = sorted(set(before) | set(after))
    return {
        key: {
            'before': before.get(key, 0),
            'after': after.get(key, 0),
            'delta': after.get(key, 0) - before.get(key, 0),
        }
        for key in keys
        if before.get(key, 0) != after.get(key, 0)
    }


def main() -> int:
    if len(sys.argv) != 3:
        print('Usage: diff_task_archive_consistency_snapshots.py BEFORE_SNAPSHOT AFTER_SNAPSHOT', file=sys.stderr)
        return 2

    before_path, before_data, before_payload = load_snapshot(sys.argv[1])
    after_path, after_data, after_payload = load_snapshot(sys.argv[2])

    before_summary = before_payload.get('summary', {})
    after_summary = after_payload.get('summary', {})
    before_tasks = tasks_by_id(before_payload)
    after_tasks = tasks_by_id(after_payload)

    all_task_ids = sorted(set(before_tasks) | set(after_tasks))
    changed_tasks = []
    became_consistent = []
    became_manual_review = []
    manual_review_cleared = []

    for task_id in all_task_ids:
        before_task = before_tasks.get(task_id)
        after_task = after_tasks.get(task_id)
        if before_task != after_task:
            changed_tasks.append({
                'task_id': task_id,
                'before': {
                    'is_consistent': before_task.get('is_consistent') if before_task else None,
                    'needs_manual_review': before_task.get('needs_manual_review') if before_task else None,
                    'authoritative_state_guess': before_task.get('authoritative_state_guess') if before_task else None,
                    'manual_review_reason': before_task.get('manual_review_reason') if before_task else None,
                    'auto_resolution_hint': before_task.get('auto_resolution_hint') if before_task else None,
                },
                'after': {
                    'is_consistent': after_task.get('is_consistent') if after_task else None,
                    'needs_manual_review': after_task.get('needs_manual_review') if after_task else None,
                    'authoritative_state_guess': after_task.get('authoritative_state_guess') if after_task else None,
                    'manual_review_reason': after_task.get('manual_review_reason') if after_task else None,
                    'auto_resolution_hint': after_task.get('auto_resolution_hint') if after_task else None,
                }
            })

        if before_task and after_task:
            if not before_task.get('is_consistent') and after_task.get('is_consistent'):
                became_consistent.append(task_id)
            if not before_task.get('needs_manual_review') and after_task.get('needs_manual_review'):
                became_manual_review.append(task_id)
            if before_task.get('needs_manual_review') and not after_task.get('needs_manual_review'):
                manual_review_cleared.append(task_id)

    result = {
        'before_snapshot': str(before_path),
        'after_snapshot': str(after_path),
        'before_generated_at': before_data.get('snapshot_generated_at'),
        'after_generated_at': after_data.get('snapshot_generated_at'),
        'summary_deltas': {
            'issue_count': {
                'before': before_summary.get('issue_count'),
                'after': after_summary.get('issue_count'),
                'delta': (after_summary.get('issue_count') or 0) - (before_summary.get('issue_count') or 0),
            },
            'consistent_task_count': {
                'before': before_summary.get('consistent_task_count'),
                'after': after_summary.get('consistent_task_count'),
                'delta': (after_summary.get('consistent_task_count') or 0) - (before_summary.get('consistent_task_count') or 0),
            },
            'inconsistent_task_count': {
                'before': before_summary.get('inconsistent_task_count'),
                'after': after_summary.get('inconsistent_task_count'),
                'delta': (after_summary.get('inconsistent_task_count') or 0) - (before_summary.get('inconsistent_task_count') or 0),
            },
            'manual_review_task_count': {
                'before': before_summary.get('manual_review_task_count'),
                'after': after_summary.get('manual_review_task_count'),
                'delta': (after_summary.get('manual_review_task_count') or 0) - (before_summary.get('manual_review_task_count') or 0),
            },
            'auto_resolvable_task_count': {
                'before': before_summary.get('auto_resolvable_task_count'),
                'after': after_summary.get('auto_resolvable_task_count'),
                'delta': (after_summary.get('auto_resolvable_task_count') or 0) - (before_summary.get('auto_resolvable_task_count') or 0),
            },
        },
        'issue_type_count_deltas': diff_counter(
            before_summary.get('issue_type_counts', {}),
            after_summary.get('issue_type_counts', {}),
        ),
        'suggested_authority_source_count_deltas': diff_counter(
            before_summary.get('suggested_authority_source_counts', {}),
            after_summary.get('suggested_authority_source_counts', {}),
        ),
        'auto_resolution_hint_count_deltas': diff_counter(
            before_summary.get('auto_resolution_hint_counts', {}),
            after_summary.get('auto_resolution_hint_counts', {}),
        ),
        'became_consistent': became_consistent,
        'became_manual_review': became_manual_review,
        'manual_review_cleared': manual_review_cleared,
        'changed_tasks': changed_tasks,
    }

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
