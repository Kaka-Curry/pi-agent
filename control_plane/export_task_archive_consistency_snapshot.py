#!/usr/bin/env python3
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    reports_dir = repo_root / 'control_plane' / 'reports'
    reports_dir.mkdir(parents=True, exist_ok=True)

    checker = repo_root / 'control_plane' / 'check_task_archive_consistency.py'
    ts = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out_path = reports_dir / f'task_archive_consistency_snapshot_{ts}.json'

    proc = subprocess.run(
        [sys.executable, str(checker)],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
    )

    if not proc.stdout.strip():
        print('ERROR: checker produced no stdout', file=sys.stderr)
        if proc.stderr:
            print(proc.stderr, file=sys.stderr)
        return 2

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        print(f'ERROR: checker stdout was not valid JSON: {exc}', file=sys.stderr)
        if proc.stdout:
            print(proc.stdout, file=sys.stderr)
        if proc.stderr:
            print(proc.stderr, file=sys.stderr)
        return 2

    snapshot = {
        'snapshot_generated_at': datetime.now(timezone.utc).isoformat(),
        'source_script': str(checker),
        'checker_exit_code': proc.returncode,
        'payload': payload,
    }
    out_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    print(json.dumps({
        'snapshot_path': str(out_path),
        'checker_exit_code': proc.returncode,
        'summary': payload.get('summary', {}),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
