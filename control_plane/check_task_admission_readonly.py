#!/usr/bin/env python3
"""Read-only admission sweep across the task archive.

Reports, without changing anything:

  * card status values outside the lifecycle contract's canonical set
  * lane/status drift (the directory a card sits in vs the status it declares)
  * the same task id present in more than one lane (duplicates / stale copies)
  * active cards that carry no usable authorization block, or an expired one
  * ``allowed_paths`` entries that fall outside the bridge scope envelope
  * ``execution_agent`` values outside the controlled vocabulary
  * non-``.json`` leftovers sitting in a lane directory

Read-only guarantee: every card is opened with mode ``'r'``. The only write this script can
perform is the report explicitly requested with ``--write-report``, which lands in
``control_plane/reports/`` under a new name and is created with mode ``'x'`` so an existing file
can never be replaced.

The scope envelope is read from ``hermes_dispatcher_bridge.CLASS_B_SCOPE_ROOTS`` — the single
authority for it. This script never re-declares the envelope, and says so when it cannot read it
instead of inventing a fallback.

Run:
  python3 control_plane/check_task_admission_readonly.py
  python3 control_plane/check_task_admission_readonly.py --json
  python3 control_plane/check_task_admission_readonly.py --write-report
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTROL_PLANE = ROOT / 'control_plane'
TASKS = CONTROL_PLANE / 'tasks'
REPORTS = CONTROL_PLANE / 'reports'
LIFECYCLE_CONTRACT = CONTROL_PLANE / 'contracts' / 'task_lifecycle_contract.json'

# A card in one of these states is still expected to be backed by a live authorization; a card in
# a terminal or legacy state is historical evidence and is only checked for structural consistency.
# A-1a canonicalization: `executing` is the canonical active status; `running` is a legacy readonly
# detection input and is therefore no longer treated as active.
ACTIVE_STATUSES = frozenset({'executing', 'ready', 'awaiting_approval'})
LEGACY_STATUSES = frozenset({'running'})
TERMINAL_STATUSES = frozenset({'completed', 'failed'})

# The controlled execution-identity vocabulary. Kept as a reportable finding rather than an
# assertion: an out-of-vocabulary value is drift to surface, not a crash.
CONTROLLED_EXECUTION_AGENTS = ('Hermes', 'Cursor')

STRICTLY_READONLY_NOTE = (
    'Every card in this sweep was opened read-only (mode "r"); no card, receipt or queue file was '
    'written, moved or deleted by this script.'
)


def read_json(path: Path) -> Any:
    with path.open('r', encoding='utf-8') as handle:
        return json.load(handle)


def canonical_statuses() -> list[str]:
    payload = read_json(LIFECYCLE_CONTRACT)
    return [str(item) for item in (payload.get('canonical_statuses') or [])]


def contract_status_model() -> dict[str, Any]:
    """Canonical / active / legacy status sets as declared by the lifecycle contract."""
    payload = read_json(LIFECYCLE_CONTRACT)
    legacy_equivalent: dict[str, str] = {}
    policy = payload.get('legacy_status_policy')
    if isinstance(policy, dict):
        for key, value in policy.items():
            if isinstance(value, dict) and value.get('canonical_equivalent'):
                legacy_equivalent[str(key)] = str(value['canonical_equivalent'])
    held: dict[str, Any] = {}
    held_block = payload.get('held_statuses')
    if isinstance(held_block, dict):
        for key, value in held_block.items():
            if isinstance(value, dict):
                held[str(key)] = value
    return {
        'canonical': [str(item) for item in (payload.get('canonical_statuses') or [])],
        'held': held,
        'active': {str(item) for item in (payload.get('active_statuses') or [])} or set(ACTIVE_STATUSES),
        'legacy': {str(item) for item in (payload.get('legacy_statuses') or [])} or set(LEGACY_STATUSES),
        'legacy_equivalent': legacy_equivalent or {'running': 'executing'},
    }


def scope_envelope() -> tuple[list[str], str]:
    """The one scope envelope, borrowed from the bridge that owns it."""
    if str(CONTROL_PLANE) not in sys.path:
        sys.path.insert(0, str(CONTROL_PLANE))
    try:
        import hermes_dispatcher_bridge as bridge  # noqa: PLC0415 - deliberate late import
    except Exception as exc:  # pragma: no cover - surfaced, never guessed around
        return [], f'unavailable: {exc.__class__.__name__}: {exc}'
    roots = getattr(bridge, 'CLASS_B_SCOPE_ROOTS', None)
    if not roots:
        return [], 'bridge exposes no CLASS_B_SCOPE_ROOTS'
    return [str(item) for item in roots], 'hermes_dispatcher_bridge.CLASS_B_SCOPE_ROOTS'


def lane_names() -> list[str]:
    if not TASKS.is_dir():
        return []
    return sorted(item.name for item in TASKS.iterdir() if item.is_dir())


def parse_expiry(value: Any) -> dt.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace('Z', '+00:00')
    for candidate in (text, text[:19]):
        try:
            return dt.datetime.fromisoformat(candidate)
        except ValueError:
            continue
    return None


def finding(severity: str, code: str, lane: str, task: str, detail: str) -> dict[str, str]:
    return {'severity': severity, 'code': code, 'lane': lane, 'task': task, 'detail': detail}


def residue_finding(lane: str, entry: Path) -> dict[str, str] | None:
    """Classify a non-card file sitting in a lane directory; ordinary placeholders are not drift."""
    name = entry.name
    if name == '.gitkeep':
        return None
    if name == '.DS_Store':
        return finding('WARN', 'os_junk_residue', lane, name, 'macOS Finder metadata inside a task lane; not archive content')
    if name.endswith('.json.promoted'):
        return finding('WARN', 'stale_promoted_copy', lane, name, 'a promoted copy left behind in the lane; the task id it shadows also has a live card elsewhere')
    return finding('WARN', 'non_json_residue', lane, name, f'non-card file in a lane directory (suffix "{entry.suffix or "none"}")')


def sweep(now: dt.datetime | None = None) -> dict[str, Any]:
    now = now or dt.datetime.now(dt.timezone.utc)
    model = contract_status_model()
    canonical = model['canonical']
    canonical_set = set(canonical)
    active_statuses = model['active'] | ACTIVE_STATUSES
    legacy_statuses = model['legacy']
    held_statuses = model['held']
    legacy_equivalent = model['legacy_equivalent']
    roots, roots_source = scope_envelope()
    findings: list[dict[str, str]] = []
    inventory: list[dict[str, Any]] = []
    seen: dict[str, list[str]] = {}

    for lane in lane_names():
        directory = TASKS / lane
        for entry in sorted(directory.iterdir()):
            if entry.is_dir():
                continue
            if not entry.name.endswith('.json'):
                residue = residue_finding(lane, entry)
                if residue is not None:
                    findings.append(residue)
                continue
            try:
                card = read_json(entry)
            except Exception as exc:
                findings.append(finding('BLOCKER', 'card_unreadable', lane, entry.stem, f'{exc.__class__.__name__}: {exc}'))
                continue

            task = str(card.get('task_id') or card.get('id') or entry.stem)
            status = card.get('status')
            seen.setdefault(task, []).append(lane)
            authorization = card.get('authorization') if isinstance(card.get('authorization'), dict) else {}
            allowed = [str(item) for item in (card.get('allowed_paths') or [])]
            agent = card.get('execution_agent')

            inventory.append({
                'task': task, 'lane': lane, 'status': status, 'execution_agent': agent,
                'allowed_paths': len(allowed), 'has_authorization': bool(authorization),
                'authorization_expires_at': authorization.get('expires_at'),
                'file': str(entry.relative_to(ROOT)),
            })

            if str(status) in held_statuses:
                spec = held_statuses[str(status)]
                findings.append(finding(
                    'HOLD', str(spec.get('finding_code') or 'admission_held_unresolved'), lane, task,
                    f'status "{status}" is HELD, admission unresolved: {spec.get("unresolved_reason") or "reason not declared"}'
                    f' (contract scope: {spec.get("scope") or "undeclared"}; unresolved={spec.get("unresolved")}; durable={spec.get("durable")})',
                ))
            elif str(status) in legacy_statuses:
                findings.append(finding(
                    'WARN', 'legacy_status_in_use', lane, task,
                    f'status "{status}" is a legacy readonly detection input, not a canonical status'
                    f' (canonical equivalent: "{legacy_equivalent.get(str(status), "unknown")}")',
                ))
            elif status not in canonical_set:
                severity = 'BLOCKER' if str(status) in active_statuses else 'WARN'
                findings.append(finding(
                    severity, 'status_not_canonical', lane, task,
                    f'status "{status}" is not in canonical_statuses {canonical}'
                    + (' (case-only mismatch with "completed")' if str(status).lower() in canonical_set else ''),
                ))
            if status != lane and str(status).lower() != str(lane).lower():
                # A case-only difference is already reported once, as status_not_canonical; reporting
                # it again here would double-count one underlying defect as two.
                findings.append(finding('WARN', 'lane_status_drift', lane, task, f'card declares status "{status}" while sitting in lane "{lane}"'))

            if agent not in CONTROLLED_EXECUTION_AGENTS:
                findings.append(finding('WARN', 'execution_agent_not_in_vocabulary', lane, task, f'execution_agent "{agent}" is outside {list(CONTROLLED_EXECUTION_AGENTS)}'))

            if not allowed:
                findings.append(finding('WARN', 'allowed_paths_empty', lane, task, 'card declares no allowed_paths at all'))
            for item in allowed:
                normalised = item.replace('\\', '/').lstrip('/')
                if not any(normalised == root or normalised.startswith(root.rstrip('/') + '/') for root in roots):
                    findings.append(finding('WARN', 'allowed_path_outside_envelope', lane, task, f'allowed_path "{item}" is outside {roots} (envelope source: {roots_source})'))

            if str(status) in active_statuses:
                if not authorization:
                    findings.append(finding('WARN', 'authorization_missing_on_active_card', lane, task, f'status "{status}" with no authorization block; a re-admission check would refuse it'))
                else:
                    expires = parse_expiry(authorization.get('expires_at'))
                    if expires is None:
                        findings.append(finding('WARN', 'authorization_expiry_unparseable', lane, task, f'expires_at {authorization.get("expires_at")!r} could not be parsed'))
                    elif expires < now:
                        findings.append(finding('BLOCKER', 'authorization_expired', lane, task, f'authorization expired at {authorization.get("expires_at")}'))

    duplicates = {task: lanes for task, lanes in seen.items() if len(set(lanes)) > 1}
    for task, lanes in sorted(duplicates.items()):
        findings.append(finding('WARN', 'task_id_in_multiple_lanes', ','.join(sorted(set(lanes))), task, f'same task id found in lanes {sorted(set(lanes))}'))

    return {
        'generated_at': now.isoformat(),
        'readonly_note': STRICTLY_READONLY_NOTE,
        'canonical_statuses': canonical,
        'active_statuses': sorted(active_statuses),
        'legacy_statuses': sorted(legacy_statuses),
        'held_statuses': {key: value.get('unresolved_reason') for key, value in held_statuses.items()},
        'envelope_roots': roots,
        'envelope_source': roots_source,
        'lanes': lane_names(),
        'card_count': len(inventory),
        'inventory': inventory,
        'findings': findings,
        'counts': {
            'BLOCKER': sum(1 for item in findings if item['severity'] == 'BLOCKER'),
            'WARN': sum(1 for item in findings if item['severity'] == 'WARN'),
            'HOLD': sum(1 for item in findings if item['severity'] == 'HOLD'),
            'INFO': sum(1 for item in findings if item['severity'] == 'INFO'),
        },
    }


def render_text(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append('Task archive admission sweep (READ-ONLY)')
    lines.append(f'  generated_at      : {report["generated_at"]}')
    lines.append(f'  cards scanned     : {report["card_count"]}')
    lines.append(f'  lanes present     : {", ".join(report["lanes"]) or "none"}')
    lines.append(f'  canonical statuses: {report["canonical_statuses"]}')
    lines.append(f'  legacy statuses   : {report["legacy_statuses"]} (readonly detection input, never written)')
    lines.append(f'  held statuses     : {sorted(report["held_statuses"])} (HOLD with explicit unresolved admission; never a silent downgrade)')
    lines.append(f'  envelope roots    : {report["envelope_roots"] or "UNRESOLVED"}')
    lines.append(f'  envelope source   : {report["envelope_source"]}')
    lines.append(f'  findings          : {report["counts"]["BLOCKER"]} BLOCKER / {report["counts"]["HOLD"]} HOLD / {report["counts"]["WARN"]} WARN')
    lines.append('')
    if not report['findings']:
        lines.append('  no findings')
    for item in report['findings']:
        lines.append(f'  [{item["severity"]:7s}] {item["code"]:36s} {item["lane"]:18s} {item["task"]}')
        lines.append(f'            {item["detail"]}')
    lines.append('')
    lines.append(f'  {report["readonly_note"]}')
    return '\n'.join(lines) + '\n'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Read-only admission sweep over control_plane/tasks/.')
    parser.add_argument('--json', action='store_true', help='emit the sweep as JSON')
    parser.add_argument('--write-report', action='store_true', help='also write the sweep into control_plane/reports/ (new file, never overwriting)')
    args = parser.parse_args(argv)

    report = sweep()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text(report), end='')

    if args.write_report:
        REPORTS.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime('%Y%m%dT%H%M%S')
        target = REPORTS / f'task_admission_sweep_{stamp}.json'
        with target.open('x', encoding='utf-8') as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
        print(f'report written: {target.relative_to(ROOT)}', file=sys.stderr)

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
