#!/usr/bin/env python3
import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def run_json(command, cwd):
    proc = subprocess.run(command, capture_output=True, text=True, cwd=str(cwd))
    if not proc.stdout.strip():
        raise RuntimeError(f'command produced no stdout: {command!r}; stderr={proc.stderr.strip()}')
    try:
        return proc.returncode, json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f'command produced invalid JSON: {exc}; stdout={proc.stdout[:500]}') from exc


def has_changes(diff):
    if any(item.get('delta') for item in diff.get('summary_deltas', {}).values()):
        return True
    for key in (
        'issue_type_count_deltas',
        'suggested_authority_source_count_deltas',
        'auto_resolution_hint_count_deltas',
        'became_consistent',
        'became_manual_review',
        'manual_review_cleared',
        'changed_tasks',
    ):
        if diff.get(key):
            return True
    return False


def compact_summary(diff):
    deltas = diff.get('summary_deltas', {})
    bits = []
    for name in ('issue_count', 'consistent_task_count', 'inconsistent_task_count', 'manual_review_task_count', 'auto_resolvable_task_count'):
        entry = deltas.get(name, {})
        delta = entry.get('delta', 0)
        if delta:
            bits.append(f'{name} {entry.get("before")}→{entry.get("after")} ({delta:+d})')
    changed = len(diff.get('changed_tasks', []))
    if changed:
        bits.append(f'changed_tasks={changed}')
    return '; '.join(bits) if bits else 'task-level metadata changed'


def main() -> int:
    parser = argparse.ArgumentParser(description='Export a consistency snapshot and notify only when it differs from the previous snapshot.')
    parser.add_argument('--dry-run', action='store_true', help='Write the notification payload but do not execute any external notifier.')
    parser.add_argument('--notifier', help='Optional executable command; receives the notification JSON path as its only argument.')
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    reports_dir = repo_root / 'control_plane' / 'reports'
    export_script = repo_root / 'control_plane' / 'export_task_archive_consistency_snapshot.py'
    diff_script = repo_root / 'control_plane' / 'diff_task_archive_consistency_snapshots.py'

    existing = sorted(reports_dir.glob('task_archive_consistency_snapshot_*.json'), key=lambda p: p.stat().st_mtime, reverse=True)
    previous = existing[0] if existing else None
    export_code, export_result = run_json([sys.executable, str(export_script)], repo_root)
    current = Path(export_result['snapshot_path'])

    if previous is None:
        result = {
            'status': 'baseline_created',
            'current_snapshot': str(current),
            'notification_sent': False,
            'message': 'No prior snapshot existed; created baseline without notification.',
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    _, diff = run_json([sys.executable, str(diff_script), str(previous), str(current)], repo_root)
    if not has_changes(diff):
        print(json.dumps({
            'status': 'no_change',
            'previous_snapshot': str(previous),
            'current_snapshot': str(current),
            'notification_sent': False,
            'message': 'No task archive consistency changes detected.',
        }, ensure_ascii=False, indent=2))
        return 0

    notifications_dir = reports_dir / 'notifications'
    notifications_dir.mkdir(parents=True, exist_ok=True)
    notification_path = notifications_dir / f'task_archive_consistency_change_{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")}.json'
    notification = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'event': 'task_archive_consistency_changed',
        'summary': compact_summary(diff),
        'previous_snapshot': str(previous),
        'current_snapshot': str(current),
        'diff': diff,
    }
    notification_path.write_text(json.dumps(notification, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    notifier_exit_code = None
    if args.notifier and not args.dry_run:
        notifier = subprocess.run([args.notifier, str(notification_path)], cwd=str(repo_root))
        notifier_exit_code = notifier.returncode

    print(json.dumps({
        'status': 'change_detected',
        'previous_snapshot': str(previous),
        'current_snapshot': str(current),
        'notification_path': str(notification_path),
        'notification_sent': bool(args.notifier and not args.dry_run and notifier_exit_code == 0),
        'notifier_exit_code': notifier_exit_code,
        'summary': notification['summary'],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
