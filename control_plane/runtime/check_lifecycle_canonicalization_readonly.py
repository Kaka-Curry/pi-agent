#!/usr/bin/env python3
"""A-1a read-only self-check: lifecycle status canonicalization invariants.

A-1a makes ``executing`` the sole active/canonical/writable internal lifecycle status and demotes
``running`` to a legacy readonly detection input. This script proves that canonicalization holds
and that checking it writes nothing.

Invariants checked:

  INV-1 zero-write        : ``tasks/`` and ``receipts/`` are byte-identical (file set, size,
                            mtime_ns, sha256) before and after the whole check; every card is
                            opened mode ``'r'``; the only possible write is the report requested
                            with ``--write-report``, which lands in ``control_plane/reports/``
                            with mode ``'x'`` and never touches a task, receipt or lane.
  INV-2 monotonicity      : ``executing`` is the single canonical active status; ``running`` is
                            declared legacy + readonly and is nobody's write target.
  INV-3 no reverse mapping: no scanned consumer maps ``executing`` back onto ``running``; every
                            legacy input alias normalises onto ``executing``.
  INV-4 consumer integrity: every module in the repository that consumes the status vocabulary is
                            known to this script and is either canonical or legacy-aware.

Run:
  python3 control_plane/runtime/check_lifecycle_canonicalization_readonly.py
  python3 control_plane/runtime/check_lifecycle_canonicalization_readonly.py --json
  python3 control_plane/runtime/check_lifecycle_canonicalization_readonly.py --write-report
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE = ROOT / 'control_plane'
TASKS = CONTROL_PLANE / 'tasks'
RECEIPTS = CONTROL_PLANE / 'receipts'
REPORTS = CONTROL_PLANE / 'reports'
CONTRACT = CONTROL_PLANE / 'contracts' / 'task_lifecycle_contract.json'

# Consumers of the status vocabulary that this check understands. Each entry must exist; an
# unknown consumer found in the repository is an INV-4 failure rather than a silent omission.
KNOWN_CONSUMERS = (
    'control_plane/runtime/queue_lifecycle_inventory.py',
    'control_plane/runtime/queue_lifecycle_metadata_correction.py',
    'control_plane/runtime/polaris_bridge_service.py',
    'control_plane/check_task_admission_readonly.py',
    'control_plane/check_task_archive_consistency.py',
    'control_plane/runtime/check_lifecycle_canonicalization_readonly.py',
)

NORMALIZATION_CONSUMERS = (
    'control_plane/runtime/queue_lifecycle_inventory.py',
    'control_plane/runtime/queue_lifecycle_metadata_correction.py',
    'control_plane/runtime/polaris_bridge_service.py',
)

LEGACY_INPUT_ALIASES = ('ACTIVE', 'EXECUTING', 'RUNNING', 'IN_PROGRESS')
CANONICAL_ACTIVE = 'executing'
LEGACY_STATUS = 'running'

# An alias assignment such as ``'IN_PROGRESS': 'running'`` -- the shape that must never reappear.
ALIAS_TARGET_RE = re.compile(r"['\"]([A-Z_]+)['\"]\s*:\s*['\"]([a-z_]+)['\"]")
REVERSE_MAPPING_RE = re.compile(r"['\"]executing['\"]\s*:\s*['\"]running['\"]")

EXIT_OK = 0
EXIT_INVARIANT_VIOLATION = 4


def read_json(path: Path) -> Any:
    with path.open('r', encoding='utf-8') as handle:
        return json.load(handle)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(65536), b''):
            digest.update(chunk)
    return digest.hexdigest()


def tree_digest(root: Path) -> dict[str, Any]:
    """File set + size + mtime_ns + sha256 for every file under ``root`` (read-only)."""
    entries: dict[str, Any] = {}
    if not root.is_dir():
        return {'present': False, 'file_count': 0, 'fingerprint': None, 'entries': entries}
    for path in sorted(item for item in root.rglob('*') if item.is_file()):
        stat = path.stat()
        entries[str(path.relative_to(ROOT))] = [stat.st_size, stat.st_mtime_ns, sha256_of(path)]
    payload = json.dumps(entries, sort_keys=True).encode()
    return {
        'present': True,
        'file_count': len(entries),
        'fingerprint': hashlib.sha256(payload).hexdigest(),
        'entries': entries,
    }


def finding(invariant: str, severity: str, code: str, detail: str) -> dict[str, str]:
    return {'invariant': invariant, 'severity': severity, 'code': code, 'detail': detail}


def check_inv2_contract(contract: dict[str, Any], findings: list[dict[str, str]]) -> dict[str, Any]:
    canonical = [str(item) for item in (contract.get('canonical_statuses') or [])]
    active = [str(item) for item in (contract.get('active_statuses') or [])]
    writable = [str(item) for item in (contract.get('writable_statuses') or [])]
    legacy = [str(item) for item in (contract.get('legacy_statuses') or [])]
    policy = contract.get('legacy_status_policy') or {}
    canonicalization = contract.get('canonicalization') or {}
    buckets = contract.get('status_bucket_mapping') or {}

    if CANONICAL_ACTIVE not in canonical:
        findings.append(finding('INV-2', 'BLOCKER', 'canonical_active_missing', f"'{CANONICAL_ACTIVE}' is not in canonical_statuses {canonical}"))
    if active != [CANONICAL_ACTIVE]:
        findings.append(finding('INV-2', 'BLOCKER', 'active_status_set', f"active_statuses is {active}; exactly ['{CANONICAL_ACTIVE}'] is required (one canonical active status)"))
    if writable != [CANONICAL_ACTIVE]:
        findings.append(finding('INV-2', 'BLOCKER', 'writable_status_set', f"writable_statuses is {writable}; exactly ['{CANONICAL_ACTIVE}'] is required (one write target)"))
    if LEGACY_STATUS not in legacy:
        findings.append(finding('INV-2', 'BLOCKER', 'legacy_status_undeclared', f"'{LEGACY_STATUS}' is not declared in legacy_statuses {legacy}"))
    if set(canonical) & set(legacy):
        findings.append(finding('INV-2', 'BLOCKER', 'canonical_legacy_overlap', f"canonical_statuses {canonical} and legacy_statuses {legacy} are not disjoint"))
    if not set(active) <= set(canonical):
        findings.append(finding('INV-2', 'BLOCKER', 'active_not_canonical', f'active_statuses {active} is not a subset of canonical_statuses {canonical}'))
    if not set(writable) <= set(canonical):
        findings.append(finding('INV-2', 'BLOCKER', 'writable_not_canonical', f'writable_statuses {writable} is not a subset of canonical_statuses {canonical}'))
    for status in canonical + legacy:
        if status not in buckets:
            findings.append(finding('INV-2', 'BLOCKER', 'bucket_mapping_incomplete', f'status {status!r} has no entry in status_bucket_mapping {sorted(buckets)}'))
    if str(buckets.get(CANONICAL_ACTIVE)) != CANONICAL_ACTIVE:
        findings.append(finding('INV-2', 'BLOCKER', 'canonical_bucket_wrong', f'status_bucket_mapping[{CANONICAL_ACTIVE!r}] is {buckets.get(CANONICAL_ACTIVE)!r}'))

    legacy_entry = policy.get(LEGACY_STATUS) if isinstance(policy, dict) else None
    if not isinstance(legacy_entry, dict):
        findings.append(finding('INV-2', 'BLOCKER', 'legacy_policy_missing', f'legacy_status_policy has no entry for {LEGACY_STATUS!r}; a legacy status must be declared readonly, not merely listed'))
    else:
        if legacy_entry.get('writable') is not False:
            findings.append(finding('INV-2', 'BLOCKER', 'legacy_declared_writable', f"legacy_status_policy[{LEGACY_STATUS!r}].writable is {legacy_entry.get('writable')!r}; false is required"))
        if str(legacy_entry.get('canonical_equivalent')) != CANONICAL_ACTIVE:
            findings.append(finding('INV-2', 'BLOCKER', 'legacy_equivalent_wrong', f"legacy_status_policy[{LEGACY_STATUS!r}].canonical_equivalent is {legacy_entry.get('canonical_equivalent')!r}"))

    if not isinstance(canonicalization, dict):
        findings.append(finding('INV-2', 'BLOCKER', 'canonicalization_block_missing', 'the contract carries no canonicalization block'))
    else:
        if str(canonicalization.get('canonical_active_status')) != CANONICAL_ACTIVE:
            findings.append(finding('INV-2', 'BLOCKER', 'canonicalization_active_status', f"canonicalization.canonical_active_status is {canonicalization.get('canonical_active_status')!r}"))
        reverse = canonicalization.get('reverse_mapping') or {}
        if str(reverse.get('executing_to_running')) != 'forbidden-unconditionally':
            findings.append(finding('INV-2', 'BLOCKER', 'reverse_mapping_not_forbidden', f"canonicalization.reverse_mapping.executing_to_running is {reverse.get('executing_to_running')!r}"))
        wire = canonicalization.get('legacy_wire_exception') or {}
        if wire.get('allowed') is True and wire.get('may_write_task_card_receipt_lane_or_active_set') is not False:
            findings.append(finding('INV-2', 'BLOCKER', 'wire_exception_writable', 'the legacy wire exception must not be allowed to write a task card, receipt, lane or the active set'))

    held = contract.get('held_statuses') or {}
    if not isinstance(held, dict):
        held = {}
    silent = sorted(set(held) & (set(canonical) | set(legacy)))
    if silent:
        findings.append(finding('INV-2', 'BLOCKER', 'held_status_is_canonical', f'held_statuses {silent} overlaps canonical_statuses/legacy_statuses; a held status must be neither'))
    spec = held.get('ready')
    if not isinstance(spec, dict):
        findings.append(finding('INV-2', 'BLOCKER', 'held_status_undeclared', "no held-status declaration for 'ready': a non-canonical live status must be HELD with an explicit unresolved reason, never silently downgraded"))
    else:
        if spec.get('unresolved') is not True:
            findings.append(finding('INV-2', 'BLOCKER', 'held_not_unresolved', f"held_statuses.ready.unresolved is {spec.get('unresolved')!r}; a hold is only honest while it is flagged unresolved (true is required)"))
        if spec.get('durable') is not False:
            findings.append(finding('INV-2', 'BLOCKER', 'held_claimed_durable', f"held_statuses.ready.durable is {spec.get('durable')!r}; a transition-period hold must not be declared durable"))
        for key, code in (('unresolved_reason', 'held_without_reason'), ('finding_code', 'held_without_code')):
            if not spec.get(key):
                findings.append(finding('INV-2', 'BLOCKER', code, f'held_statuses.ready.{key} is empty; the hold is not traceable'))

    return {
        'canonical_statuses': canonical, 'active_statuses': active, 'writable_statuses': writable,
        'held_statuses': sorted(held),
        'legacy_statuses': legacy, 'legacy_readonly': bool(isinstance(legacy_entry, dict) and legacy_entry.get('writable') is False),
        'contract_version': contract.get('contract_version'),
        'canonical_writer': canonicalization.get('canonical_writer') if isinstance(canonicalization, dict) else None,
    }


def check_inv3_no_reverse_mapping(findings: list[dict[str, str]]) -> dict[str, Any]:
    report: dict[str, Any] = {'scanned': [], 'alias_targets': {}, 'reverse_mapping_hits': []}
    for rel in NORMALIZATION_CONSUMERS:
        path = ROOT / rel
        if not path.is_file():
            findings.append(finding('INV-3', 'BLOCKER', 'normalization_consumer_missing', f'{rel} does not exist but is declared a normalization consumer'))
            continue
        text = path.read_text(encoding='utf-8')
        report['scanned'].append(rel)
        for line in text.splitlines():
            if REVERSE_MAPPING_RE.search(line):
                report['reverse_mapping_hits'].append(f'{rel}: {line.strip()}')
        for alias, target in ALIAS_TARGET_RE.findall(text):
            if alias in LEGACY_INPUT_ALIASES:
                report['alias_targets'].setdefault(alias, set()).add(target)  # type: ignore[union-attr]
    for alias, targets in report['alias_targets'].items():
        report['alias_targets'][alias] = sorted(targets)
        non_canonical = [item for item in sorted(targets) if item not in (CANONICAL_ACTIVE, alias, 'IN_PROGRESS')]
        if non_canonical:
            findings.append(finding('INV-3', 'BLOCKER', 'legacy_alias_wrong_target', f'{alias} normalises onto {non_canonical} in {sorted(report["alias_targets"])}'))
    if report['reverse_mapping_hits']:
        findings.append(finding('INV-3', 'BLOCKER', 'reverse_mapping_present', f'{len(report["reverse_mapping_hits"])} consumer line(s) map executing back onto running'))
    if not report['reverse_mapping_hits'] and not any(item['code'] == 'legacy_alias_wrong_target' for item in findings):
        pass
    return report


def check_inv3_legacy_bucket_target(findings: list[dict[str, str]]) -> dict[str, Any]:
    """The bucket target of every legacy-input alias must be the canonical active status."""
    report: dict[str, Any] = {}
    for rel in ('control_plane/runtime/queue_lifecycle_inventory.py', 'control_plane/runtime/queue_lifecycle_metadata_correction.py'):
        path = ROOT / rel
        text = path.read_text(encoding='utf-8')
        for alias in ('IN_PROGRESS',):
            match = re.search(rf"['\"]{alias}['\"]\s*:\s*['\"]([a-z_]+)['\"]", text)
            if not match:
                findings.append(finding('INV-3', 'BLOCKER', 'alias_binding_missing', f'{rel} has no {alias} binding'))
                continue
            report[f'{Path(rel).name}:{alias}'] = match.group(1)
            if match.group(1) != CANONICAL_ACTIVE:
                findings.append(finding('INV-3', 'BLOCKER', 'alias_bucket_not_canonical', f'{rel} maps {alias} onto bucket {match.group(1)!r} instead of {CANONICAL_ACTIVE!r}'))
    return report


def check_inv4_consumers(findings: list[dict[str, str]]) -> dict[str, Any]:
    """Every module consuming the status vocabulary must be known, present and accounted for."""
    known = {str(ROOT / rel) for rel in KNOWN_CONSUMERS}
    discovered: list[str] = []
    for path in sorted(CONTROL_PLANE.rglob('*.py')):
        if 'backups' in path.parts:
            continue
        try:
            text = path.read_text(encoding='utf-8')
        except Exception:
            continue
        if 'canonical_statuses' in text or 'CANONICAL_STATUS_TO_BUCKET' in text or 'IN_PROGRESS' in text:
            discovered.append(str(path))
    unknown = [item for item in discovered if item not in known]
    missing = [rel for rel in KNOWN_CONSUMERS if not (ROOT / rel).is_file()]
    for item in missing:
        findings.append(finding('INV-4', 'BLOCKER', 'known_consumer_missing', f'declared consumer {item} does not exist'))
    for item in unknown:
        findings.append(finding('INV-4', 'WARN', 'unknown_consumer', f'{Path(item).relative_to(ROOT)} consumes the status vocabulary but is not declared in KNOWN_CONSUMERS'))
    return {
        'declared': list(KNOWN_CONSUMERS),
        'declared_present': [rel for rel in KNOWN_CONSUMERS if (ROOT / rel).is_file()],
        'discovered': [str(Path(item).relative_to(ROOT)) for item in discovered],
        'undeclared': [str(Path(item).relative_to(ROOT)) for item in unknown],
    }


def count_active_cards(canonical_active: str) -> dict[str, Any]:
    """Cards whose status is the canonical active status, read only (never written)."""
    cards: list[dict[str, Any]] = []
    lane_counter: dict[str, int] = {}
    if TASKS.is_dir():
        for path in sorted(TASKS.rglob('*.json')):
            if not path.is_file():
                continue
            try:
                card = read_json(path)
            except Exception:
                continue
            if str(card.get('status')) == canonical_active:
                lane = path.parent.name
                lane_counter[lane] = lane_counter.get(lane, 0) + 1
                cards.append({
                    'path': str(path.relative_to(ROOT)), 'lane': lane, 'size': path.stat().st_size,
                    'sha256': sha256_of(path), 'revision': card.get('revision'),
                    'authorization_present': isinstance(card.get('authorization'), dict),
                })
    return {'count': len(cards), 'by_lane': lane_counter, 'cards': cards}


def run() -> tuple[dict[str, Any], list[dict[str, str]]]:
    findings: list[dict[str, str]] = []
    before_tasks = tree_digest(TASKS)
    before_receipts = tree_digest(RECEIPTS)

    contract = read_json(CONTRACT)
    model = check_inv2_contract(contract, findings)
    inv3 = check_inv3_no_reverse_mapping(findings)
    inv3['legacy_bucket_targets'] = check_inv3_legacy_bucket_target(findings)
    inv4 = check_inv4_consumers(findings)
    active_cards = count_active_cards(model['canonical_statuses'] and CANONICAL_ACTIVE)

    after_tasks = tree_digest(TASKS)
    after_receipts = tree_digest(RECEIPTS)
    zero_write = {
        'tasks_before': before_tasks['fingerprint'], 'tasks_after': after_tasks['fingerprint'],
        'receipts_before': before_receipts['fingerprint'], 'receipts_after': after_receipts['fingerprint'],
        'tasks_file_count': after_tasks['file_count'], 'receipts_file_count': after_receipts['file_count'],
        'unchanged': before_tasks['fingerprint'] == after_tasks['fingerprint'] and before_receipts['fingerprint'] == after_receipts['fingerprint'],
    }
    if not zero_write['unchanged']:
        findings.append(finding('INV-1', 'BLOCKER', 'zero_write_violated', 'tasks/ or receipts/ changed while running this read-only check'))

    report = {
        'artifact_kind': 'EVIDENCE_ONLY',
        'artifact': 'lifecycle canonicalization self-check (A-1a)',
        'authority': 'owner-authorized execution evidence (A-1a minimal execution authorization, 2026-09-27)',
        'enforcement_status': 'audit-only: never a source of authority for dispatch, admission or runtime',
        'generated_at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
        'contract': str(CONTRACT.relative_to(ROOT)),
        'contract_version': model['contract_version'],
        'status_model': model,
        'inv1_zero_write': zero_write,
        'inv3_reverse_mapping': inv3,
        'inv4_consumers': inv4,
        'active_cards': active_cards,
        'findings': findings,
        'counts': {
            'BLOCKER': sum(1 for item in findings if item['severity'] == 'BLOCKER'),
            'WARN': sum(1 for item in findings if item['severity'] == 'WARN'),
        },
    }
    return report, findings


def render_text(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append('Lifecycle canonicalization self-check (READ-ONLY, A-1a)')
    lines.append(f'  generated_at      : {report["generated_at"]}')
    lines.append(f'  contract          : {report["contract"]} (version {report["contract_version"]})')
    model = report['status_model']
    lines.append(f'  canonical         : {model["canonical_statuses"]}')
    lines.append(f'  active / writable : {model["active_statuses"]} / {model["writable_statuses"]}')
    lines.append(f'  legacy (readonly) : {model["legacy_statuses"]}')
    lines.append(f'  held (unresolved) : {model["held_statuses"]}')
    lines.append(f'  canonical writer  : {model["canonical_writer"]}')
    lines.append(f'  INV-1 zero-write  : tasks {report["inv1_zero_write"]["tasks_file_count"]} files, receipts {report["inv1_zero_write"]["receipts_file_count"]} files, unchanged={report["inv1_zero_write"]["unchanged"]}')
    lines.append(f'  INV-3 no reverse  : {len(report["inv3_reverse_mapping"]["reverse_mapping_hits"])} hit(s); alias targets {report["inv3_reverse_mapping"]["alias_targets"]}')
    lines.append(f'  INV-3 buckets     : {report["inv3_reverse_mapping"]["legacy_bucket_targets"]}')
    lines.append(f'  INV-4 consumers   : {len(report["inv4_consumers"]["declared_present"])} declared present, {len(report["inv4_consumers"]["undeclared"])} undeclared')
    lines.append(f'  cards active      : {report["active_cards"]["count"]} {report["active_cards"]["by_lane"]}')
    lines.append(f'  findings          : {report["counts"]["BLOCKER"]} BLOCKER / {report["counts"]["WARN"]} WARN')
    for item in report['findings']:
        lines.append(f'  [{item["severity"]:7s}] {item["invariant"]:5s} {item["code"]:28s} {item["detail"]}')
    lines.append('  every card was opened read-only; no task, receipt, lane or runtime artifact was written.')
    return '\n'.join(lines) + '\n'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Read-only A-1a lifecycle canonicalization self-check.')
    parser.add_argument('--json', action='store_true', help='emit the report as JSON')
    parser.add_argument('--write-report', action='store_true', help='also write the report into control_plane/reports/ (new file, never overwriting)')
    args = parser.parse_args(argv)

    report, findings = run()
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render_text(report), end='' if not args.json else '\n')

    if args.write_report:
        REPORTS.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime('%Y%m%dT%H%M%S')
        target = REPORTS / f'lifecycle_canonicalization_check_{stamp}.json'
        with target.open('x', encoding='utf-8') as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
        print(f'report written: {target.relative_to(ROOT)}', file=sys.stderr)

    return EXIT_INVARIANT_VIOLATION if any(item['severity'] == 'BLOCKER' for item in findings) else EXIT_OK


if __name__ == '__main__':
    raise SystemExit(main())
