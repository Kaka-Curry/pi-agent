#!/usr/bin/env python3
"""Read-only guard: canonical runtime artifacts must survive a full test run unchanged.

Why this file exists
--------------------
``tests/test_polaris_artifact_publish_contract.py`` (P5) proves that a rebuild *aimed at a scratch
directory* leaves the canonical artifacts alone. It cannot prove the stronger property that matters
in practice: that running the whole ``tests/`` suite — most of which never redirects anything —
leaves ``control_plane/runtime/*`` byte-identical. The P5 defect was exactly that shape: one test
retargeted three artifact constants by hand, forgot the fourth, and every supposedly read-only run
stamped a fresh ``generated_at`` into the canonical ``validation_report.json``. The publish step is
now idempotent, but idempotency is a property of the code, not of the suite; only an end-to-end
check pins it.

What this script does
---------------------
1. Snapshots the four canonical runtime artifacts (sha256 + mtime_ns + size).
2. Runs the control-plane suite (``tests/``) — optionally repeated, to catch churn that only shows
   up on the second or third pass.
3. Optionally runs the repository-root data-fingerprint guards (``--data-guards``).
4. Re-snapshots and compares.

Failure attribution
-------------------
The two batches fail for entirely different reasons and must never be conflated:

* ``CONTROL_PLANE_REGRESSION``        — a control-plane test failed. Owner: control plane.
* ``EXTERNAL_DATA_FINGERPRINT_GUARD`` — a repository-root guard failed. Owner: WorkBuddy (data
  layer). Failing here does not mean the control plane is broken.
* ``CANONICAL_ARTIFACT_MUTATION``     — a canonical artifact changed under a read-only run. This is
  the severe one; it means the publish path regressed.

Only the first and the third gate the exit code. The data-layer guard is reported and then ignored
on purpose: it fails for reasons the control plane does not own, and a guard that is permanently red
is a guard nobody reads.

This script writes nothing. It is safe to run at any time.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_PATH = ROOT / 'control_plane' / 'runtime' / 'polaris_dashboard.py'
PYTEST_PREFIX = [sys.executable, '-m', 'pytest', '-p', 'no:cacheprovider', '-o', 'addopts=', '-q']

CONTROL_PLANE_TESTS = 'tests/'
DATA_GUARD_GLOBS: tuple[str, ...] = ('test_*.py',)

FALLBACK_DESCRIPTION = 'Read-only canonical runtime artifact immutability guard.'


def load_dashboard():
    """Load the dashboard module by path, so the guard reads the same artifact table the code uses."""
    spec = importlib.util.spec_from_file_location('polaris_dashboard_readonly_guard', DASHBOARD_PATH)
    if spec is None or spec.loader is None:
        raise SystemExit(f'CANNOT_LOAD dashboard module: {DASHBOARD_PATH}')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def snapshot(paths: dict[str, Path]) -> dict[str, dict[str, object]]:
    """Content + mtime + size per artifact. Absence is recorded, never assumed away."""
    snap: dict[str, dict[str, object]] = {}
    for kind, path in paths.items():
        if path.exists():
            data = path.read_bytes()
            st = path.stat()
            snap[kind] = {'sha256': hashlib.sha256(data).hexdigest(),
                          'mtime_ns': st.st_mtime_ns,
                          'size': st.st_size,
                          'present': True}
        else:
            snap[kind] = {'sha256': None, 'mtime_ns': None, 'size': None, 'present': False}
    return snap


def diff(before: dict, after: dict) -> list[str]:
    """Return one human-readable line per artifact that changed, plus any that appeared/vanished."""
    changed: list[str] = []
    for kind in sorted(set(before) | set(after)):
        b, a = before.get(kind), after.get(kind)
        if b is None or a is None:
            changed.append(f'{kind}: artifact set changed during the run')
            continue
        if b['present'] != a['present']:
            changed.append(f'{kind}: presence {b["present"]} -> {a["present"]}')
            continue
        if b['sha256'] != a['sha256']:
            changed.append(f'{kind}: sha256 {b["sha256"]} -> {a["sha256"]}')
        if b['mtime_ns'] != a['mtime_ns']:
            changed.append(f'{kind}: mtime_ns {b["mtime_ns"]} -> {a["mtime_ns"]}')
        if b['size'] != a['size']:
            changed.append(f'{kind}: size {b["size"]} -> {a["size"]}')
    return changed


def run_batch(label: str, targets: list[str], repeat: int, env: dict) -> list[dict]:
    """Run pytest on explicit targets, `repeat` times. Returns per-pass rc + a short tail."""
    results: list[dict] = []
    for i in range(1, repeat + 1):
        proc = subprocess.run(PYTEST_PREFIX + targets, cwd=str(ROOT),
                              capture_output=True, text=True, env=env)
        tail = [ln for ln in (proc.stdout or '').strip().splitlines() if ln.strip()][-2:]
        results.append({'label': label, 'pass': i, 'rc': proc.returncode, 'tail': tail})
        print(f'  [{label}] pass {i}/{repeat}  rc={proc.returncode}  {" | ".join(tail)}')
    return results


def main() -> int:
    description = (__doc__ or FALLBACK_DESCRIPTION).strip().splitlines()[0] or FALLBACK_DESCRIPTION
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument('--repeat', type=int, default=1,
                    help='how many times to run the control-plane suite (default 1)')
    ap.add_argument('--data-guards', action='store_true',
                    help='also run repository-root data-fingerprint guards (owner: WorkBuddy)')
    ap.add_argument('--guard', action='append', default=None, metavar='FILE',
                    help='limit --data-guards to this file (repeatable); default: every root guard')
    args = ap.parse_args()

    env = dict(os.environ)
    env['PYTHONDONTWRITEBYTECODE'] = '1'

    module = load_dashboard()
    paths = module.artifact_paths()

    print('=' * 78)
    print('canonical runtime artifacts — read-only immutability guard')
    print('=' * 78)
    print(f'root      : {ROOT}')
    print(f'python    : {sys.executable}')
    for kind, path in sorted(paths.items()):
        print(f'  {kind:<18} {path.relative_to(ROOT)}')

    before = snapshot(paths)
    print('\n--- pre-run snapshot ---')
    for kind, s in sorted(before.items()):
        print(f'  {kind:<18} {s["sha256"]}  mtime_ns={s["mtime_ns"]}  size={s["size"]}')

    print(f'\n--- batch A: control-plane suite ({CONTROL_PLANE_TESTS}) x{args.repeat} ---')
    a = run_batch('control-plane', [CONTROL_PLANE_TESTS], args.repeat, env)

    b: list[dict] = []
    if args.data_guards:
        targets = list(args.guard) if args.guard else list(DATA_GUARD_GLOBS)
        print(f'\n--- batch B: repository-root data-fingerprint guards ({len(targets)} target(s)) ---')
        b = run_batch('data-guards', targets, 1, env)
    else:
        print('\n--- batch B: skipped (pass --data-guards to include) ---')

    after = snapshot(paths)
    print('\n--- post-run snapshot ---')
    for kind, s in sorted(after.items()):
        print(f'  {kind:<18} {s["sha256"]}  mtime_ns={s["mtime_ns"]}  size={s["size"]}')

    artifact_drift = diff(before, after)

    print('\n' + '=' * 78)
    print('ATTRIBUTION')
    print('=' * 78)
    # `blocking` decides the exit code — it covers only control-plane-owned outcomes.
    # `reported` is surfaced loudly but does not gate: those failures belong to other owners,
    # and letting them turn this guard red would make it permanently red and therefore ignored.
    blocking: list[str] = []
    reported: list[str] = []

    cp_failed = [r for r in a if r['rc'] != 0]
    if cp_failed:
        blocking.append('CONTROL_PLANE_REGRESSION')
        print(f'  [FAIL] CONTROL_PLANE_REGRESSION — {len(cp_failed)}/{len(a)} control-plane pass(es) failed')
        print('         owner: control plane')
    else:
        print(f'  [ OK ] control-plane suite green across {len(a)} pass(es)')

    if args.data_guards:
        dg_failed = [r for r in b if r['rc'] != 0]
        if dg_failed:
            reported.append('EXTERNAL_DATA_FINGERPRINT_GUARD')
            print(f'  [WARN] EXTERNAL_DATA_FINGERPRINT_GUARD — {len(dg_failed)}/{len(b)} data-guard pass(es) failed')
            print('         owner: WorkBuddy (data layer) — NOT a control-plane defect, does not gate')
        else:
            print(f'  [ OK ] data-fingerprint guards green across {len(b)} pass(es)')

    if artifact_drift:
        blocking.append('CANONICAL_ARTIFACT_MUTATION')
        print(f'  [FAIL] CANONICAL_ARTIFACT_MUTATION — {len(artifact_drift)} artifact field(s) changed')
        for line in artifact_drift:
            print(f'         {line}')
        print('         owner: control plane (idempotency regression)')
    else:
        print('  [ OK ] canonical artifacts UNCHANGED (sha256 + mtime_ns + size all identical)')

    print('\n' + '=' * 78)
    if blocking:
        print('RESULT: FAIL — ' + ', '.join(blocking))
        return 1
    if reported:
        print('RESULT: PASS (control plane) — reported for other owners: ' + ', '.join(reported))
        return 0
    print('RESULT: PASS — control plane green, canonical artifacts immutable')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
