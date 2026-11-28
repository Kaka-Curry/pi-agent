#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
CP = ROOT / 'control_plane'
RUNTIME = CP / 'runtime'
QUEUE = CP / 'queue'
ACTIVE = CP / 'active'
RECEIPTS = CP / 'receipts'
STAGES = [
    ('A', 'Naming task closeout'),
    ('B', 'Governance skeleton'),
    ('C', 'Runtime framework'),
    ('D', 'Research pipeline blueprint'),
    ('E', 'Autonomous class-B build queue'),
]
STATUS_ALIASES = {
    'PENDING': 'PENDING',
    'PLANNED': 'PENDING',
    'READY': 'READY',
    'QUEUED': 'READY',
    'EXECUTING': 'RUNNING',
    'IN_PROGRESS': 'RUNNING',
    'ACTIVE': 'RUNNING',
    'RUNNING': 'RUNNING',
    'DONE': 'COMPLETED',
    'COMPLETE': 'COMPLETED',
    'COMPLETED': 'COMPLETED',
    'SUCCESS': 'COMPLETED',
    'BLOCKED': 'BLOCKED',
    'FAILED': 'FAILED',
    'ERROR': 'FAILED',
    'CANCELLED': 'CANCELLED',
    'UNKNOWN': 'UNKNOWN',
    'DRAFT': 'PENDING',
    'INBOX': 'PENDING',
    'ACCEPTED': 'COMPLETED',
    'CLOSED': 'COMPLETED',
    'RECORDED': 'COMPLETED',
    'LOGGED': 'COMPLETED',
}


def read(path: Path) -> str:
    try:
        return path.read_text(encoding='utf-8')
    except FileNotFoundError:
        return ''


def field(text: str, name: str, default: str = 'UNKNOWN') -> str:
    match = re.search(rf'(?mi)^-\s*{re.escape(name)}\s*:\s*(.+?)\s*$', text)
    return match.group(1).strip() if match else default


def markdown_section(text: str, name: str) -> list[str]:
    match = re.search(rf'(?ms)^##\s+{re.escape(name)}\s*\n(.*?)(?=^##\s+|\Z)', text)
    if not match:
        return []
    items = []
    for raw in match.group(1).splitlines():
        item = raw.strip()
        if item.startswith('- '):
            items.append(item[2:].strip())
        elif re.match(r'^\d+\.\s+', item):
            items.append(re.sub(r'^\d+\.\s+', '', item))
    return items


def iso_from_ts(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().isoformat(timespec='seconds')


def stage_rows(progress: str) -> list[dict]:
    rows = []
    for stage, default_name in STAGES:
        match = re.search(rf'\|\s*{stage}\s*\|\s*([^|]+)\|\s*([^|]+)\|\s*([^|]+)\|', progress)
        rows.append(
            {
                'stage': stage,
                'name': match.group(1).strip() if match else default_name,
                'status': match.group(2).strip() if match else 'PENDING',
                'notes': match.group(3).strip() if match else 'No status recorded.',
            }
        )
    return rows


def control_plane_files() -> list[dict]:
    files = []
    for file_path in CP.rglob('*'):
        if file_path.is_file() and '.git' not in file_path.parts:
            stat = file_path.stat()
            files.append({'path': str(file_path.relative_to(ROOT)), 'mtime': stat.st_mtime, 'size': stat.st_size})
    return files


def recent_stream(window_seconds: int = 10) -> list[dict]:
    now = datetime.now().timestamp()
    stream = []
    for item in control_plane_files():
        age = now - item['mtime']
        if age <= window_seconds:
            stream.append({**item, 'age_seconds': round(age, 1)})
    return sorted(stream, key=lambda item: item['mtime'], reverse=True)


def infer_live_state(files: list[dict], blockers: list[str]) -> tuple[str, float | None]:
    blocker_text = ' '.join(blockers).lower()
    substantive = blocker_text and 'no active blocker' not in blocker_text and '无阻塞' not in blocker_text
    if substantive:
        return 'BLOCKED', None
    if not files:
        return 'IDLE', None
    age = max(0, datetime.now().timestamp() - max(item['mtime'] for item in files))
    if age <= 15:
        return 'ACTIVE', age
    return 'IDLE', age


def outside_changes() -> list[str]:
    try:
        output = subprocess.check_output(
            ['git', 'status', '--porcelain', '--untracked-files=all'],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return ['Git status unavailable']
    paths = []
    for line in output.splitlines():
        candidates = line[3:].split(' -> ') if ' -> ' in line[3:] else [line[3:]]
        for changed in candidates:
            if changed and not changed.startswith('control_plane/'):
                paths.append(changed)
    return paths[:100]


def normalize_status(raw: str | None, fallback: str = 'UNKNOWN') -> str:
    token = (raw or fallback).strip().upper()
    if token in STATUS_ALIASES:
        return STATUS_ALIASES[token]
    for piece in re.split(r'[^A-Z0-9]+', token):
        if piece in STATUS_ALIASES:
            return STATUS_ALIASES[piece]
    return fallback


def tidy_value(value: str) -> str:
    cleaned = re.sub(r'\s+', ' ', value.strip())
    cleaned = cleaned.strip('`"\' ')
    return cleaned


def canonical_task_id(task_id: str) -> str:
    tid = tidy_value(task_id)
    suffixes = {'AGENT', 'DISPATCHER', 'RECEIPT', 'SUMMARY'}
    parts = [p for p in re.split(r'[_-]+', tid) if p]
    while parts and parts[-1].upper() in suffixes:
        parts.pop()
    return '-'.join(parts) if parts else tid


def infer_id_from_name(name: str) -> str:
    stem = name.rsplit('.', 1)[0]
    stem = re.sub(r'__(INBOX|READY|RECEIPT|CLOSEOUT|SUMMARY)$', '', stem)
    stem = re.sub(r'(?i)(^|[_-])(agent_receipt|dispatcher_receipt|dispatcher|receipt|summary)$', '', stem)
    stem = re.sub(r'[_-]+$', '', stem)
    if '__' in stem:
        parts = [p for p in stem.split('__') if p]
        return parts[1] if len(parts) > 1 else parts[0]
    return stem


def parse_state_document(path: Path, kind: str) -> dict:
    text = read(path)
    stat = path.stat()
    raw_status = {
        'queue': field(text, 'Status', path.stem.split('__')[-1]),
        'active': field(text, 'Status', 'UNKNOWN'),
        'receipt': field(text, 'Status', 'RECORDED'),
    }.get(kind, 'UNKNOWN')
    if kind == 'receipt':
        extracted_task_id = tidy_value(field(text, 'Task ID', ''))
        task_id = extracted_task_id if extracted_task_id and extracted_task_id != 'UNKNOWN' else infer_id_from_name(path.name)
    else:
        task_id = tidy_value(field(text, 'Task ID', infer_id_from_name(path.name)))
    route_status = field(text, 'Route status', 'UNKNOWN') if kind in {'active', 'queue'} else 'N/A'
    approval_class = field(text, 'Approval class', 'UNKNOWN')
    normalized = normalize_status(raw_status, 'UNKNOWN' if kind != 'receipt' else 'COMPLETED')
    return {
        'id': task_id,
        'kind': kind,
        'path': str(path.relative_to(ROOT)),
        'filename': path.name,
        'raw_status': raw_status,
        'normalized_status': normalized,
        'route_status_raw': route_status,
        'route_status_normalized': normalize_status(route_status, 'UNKNOWN'),
        'approval_class': approval_class,
        'updated_at': iso_from_ts(stat.st_mtime),
        'size': stat.st_size,
    }


def collect_queue_state() -> dict:
    items = []
    for subdir in ('inbox', 'ready'):
        directory = QUEUE / subdir
        if directory.exists():
            for item_path in sorted(directory.glob('*.md')):
                if item_path.name.endswith('.archived.md'):
                    continue
                item = parse_state_document(item_path, 'queue')
                item['bucket'] = subdir.upper()
                if subdir == 'inbox' and item['normalized_status'] == 'UNKNOWN':
                    item['normalized_status'] = 'PENDING'
                if subdir == 'ready':
                    item['normalized_status'] = 'READY'
                items.append(item)
    summary = {}
    for item in items:
        summary[item['normalized_status']] = summary.get(item['normalized_status'], 0) + 1
    return {'count': len(items), 'by_status': summary, 'items': items}


def collect_active_state() -> dict:
    items = []
    if ACTIVE.exists():
        for item_path in sorted(ACTIVE.glob('*.md')):
            if item_path.name.endswith('.archived.md'):
                continue
            item = parse_state_document(item_path, 'active')
            item['normalized_status'] = normalize_status(item['raw_status'], 'RUNNING')
            items.append(item)
    summary = {}
    for item in items:
        summary[item['normalized_status']] = summary.get(item['normalized_status'], 0) + 1
    return {'count': len(items), 'by_status': summary, 'items': items}


def collect_receipts_state() -> dict:
    items = []
    if RECEIPTS.exists():
        for item_path in sorted(RECEIPTS.rglob('*')):
            if item_path.is_file() and item_path.name != '.gitkeep':
                item = parse_state_document(item_path, 'receipt')
                suffix = item_path.suffix.lower()
                item['receipt_type'] = 'log' if suffix == '.log' else 'markdown'
                if suffix == '.log':
                    item['normalized_status'] = 'COMPLETED'
                    item['raw_status'] = 'LOGGED'
                items.append(item)
    summary = {}
    for item in items:
        summary[item['normalized_status']] = summary.get(item['normalized_status'], 0) + 1
    return {'count': len(items), 'by_status': summary, 'items': items}


def standard_state_model() -> dict:
    queue_state = collect_queue_state()
    active_state = collect_active_state()
    receipts_state = collect_receipts_state()

    task_index: dict[str, dict] = {}

    def ensure(task_id: str) -> dict:
        if task_id not in task_index:
            task_index[task_id] = {'id': task_id, 'queue': None, 'active': None, 'receipts': []}
        return task_index[task_id]

    for item in queue_state['items']:
        ensure(item['id'])['queue'] = item
    for item in active_state['items']:
        ensure(item['id'])['active'] = item
    for item in receipts_state['items']:
        ensure(item['id'])['receipts'].append(item)

    normalized_statuses = sorted({*STATUS_ALIASES.values()})

    return {
        'queue': queue_state,
        'active': active_state,
        'receipts': receipts_state,
        'normalized_statuses': normalized_statuses,
        'task_index': list(task_index.values()),
    }


def consistency_rules() -> list[dict]:
    return [
        {'rule': 'RECEIPT_WITHOUT_ACTIVE', 'severity': 'info', 'description': 'Receipt exists but no active state document is linked.'},
        {'rule': 'ACTIVE_WITHOUT_QUEUE', 'severity': 'warn', 'description': 'Active state exists but no queue task document is linked.'},
        {'rule': 'MULTIPLE_QUEUE_VARIANTS', 'severity': 'warn', 'description': 'Multiple queue documents collapsed into one canonical task.'},
        {'rule': 'MULTIPLE_ACTIVE_VARIANTS', 'severity': 'warn', 'description': 'Multiple active documents collapsed into one canonical task.'},
        {'rule': 'QUEUE_COMPLETED_WITHOUT_RECEIPT', 'severity': 'warn', 'description': 'Queue task is completed but no receipt is linked.'},
    ]


def evaluate_phase2(state_model: dict) -> dict:
    canonical: dict[str, dict] = {}

    def ensure_row(source_id: str) -> dict:
        cid = canonical_task_id(source_id)
        if cid not in canonical:
            canonical[cid] = {'canonical_id': cid, 'source_ids': set(), 'queue': [], 'active': [], 'receipts': []}
        canonical[cid]['source_ids'].add(source_id)
        return canonical[cid]

    for item in state_model['queue']['items']:
        ensure_row(item['id'])['queue'].append(item)
    for item in state_model['active']['items']:
        ensure_row(item['id'])['active'].append(item)
    for item in state_model['receipts']['items']:
        ensure_row(item['id'])['receipts'].append(item)

    canonical_rows = []
    anomalies = []
    for row in sorted(canonical.values(), key=lambda x: x['canonical_id']):
        row['source_ids'] = sorted(row['source_ids'])
        row['queue_count'] = len(row['queue'])
        row['active_count'] = len(row['active'])
        row['receipt_count'] = len(row['receipts'])
        canonical_rows.append(row)

        if row['receipt_count'] and not row['active_count']:
            anomalies.append({'canonical_id': row['canonical_id'], 'rule': 'RECEIPT_WITHOUT_ACTIVE', 'severity': 'info', 'details': {'receipt_count': row['receipt_count']}})
        if row['active_count'] and not row['queue_count']:
            anomalies.append({'canonical_id': row['canonical_id'], 'rule': 'ACTIVE_WITHOUT_QUEUE', 'severity': 'warn', 'details': {'active_states': sorted({item['normalized_status'] for item in row['active']})}})
        if row['queue_count'] > 1:
            anomalies.append({'canonical_id': row['canonical_id'], 'rule': 'MULTIPLE_QUEUE_VARIANTS', 'severity': 'warn', 'details': {'queue_count': row['queue_count']}})
        if row['active_count'] > 1:
            anomalies.append({'canonical_id': row['canonical_id'], 'rule': 'MULTIPLE_ACTIVE_VARIANTS', 'severity': 'warn', 'details': {'active_count': row['active_count']}})
        queue_states = sorted({item['normalized_status'] for item in row['queue']})
        if row['queue_count'] and 'COMPLETED' in queue_states and not row['receipt_count']:
            anomalies.append({'canonical_id': row['canonical_id'], 'rule': 'QUEUE_COMPLETED_WITHOUT_RECEIPT', 'severity': 'warn', 'details': {'queue_states': queue_states}})

    severity_counts = {}
    rule_counts = {}
    for item in anomalies:
        severity_counts[item['severity']] = severity_counts.get(item['severity'], 0) + 1
        rule_counts[item['rule']] = rule_counts.get(item['rule'], 0) + 1

    coverage = {
        'canonical_tasks': len(canonical_rows),
        'with_queue': sum(1 for row in canonical_rows if row['queue_count']),
        'with_active': sum(1 for row in canonical_rows if row['active_count']),
        'with_receipts': sum(1 for row in canonical_rows if row['receipt_count']),
        'fully_linked': sum(1 for row in canonical_rows if row['queue_count'] and row['active_count'] and row['receipt_count']),
    }

    explicit_targets = ['POLARIS-NAMING-REGISTRY', 'FIX-C13-B']
    explicit_receipt_checks = {}
    for target in explicit_targets:
        row = next((r for r in canonical_rows if r['canonical_id'] == target), None)
        explicit_receipt_checks[target] = {
            'present': bool(row),
            'queue_count': row['queue_count'] if row else 0,
            'active_count': row['active_count'] if row else 0,
            'receipt_count': row['receipt_count'] if row else 0,
            'receipt_paths': [item.get('path') for item in (row.get('receipts', []) if row else [])],
        }

    return {
        'rules': consistency_rules(),
        'coverage': coverage,
        'anomalies': anomalies[:120],
        'severity_counts': severity_counts,
        'rule_counts': rule_counts,
        'canonical_index': canonical_rows,
        'explicit_receipt_checks': explicit_receipt_checks,
    }


def pid_health() -> dict:
    pid_file = RUNTIME / 'polaris_dashboard.pid'
    log_file = RUNTIME / 'polaris_dashboard.log'
    pid_text = read(pid_file).strip()
    pid = int(pid_text) if pid_text.isdigit() else None
    running = False
    process_state = 'missing'
    command = ''
    elapsed = 'missing'
    if pid is not None:
        try:
            result = subprocess.run(
                ['ps', '-p', str(pid), '-o', 'pid=,etime=,state=,command='],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            line = result.stdout.strip()
            if result.returncode == 0 and line:
                running = True
                parts = line.split(None, 3)
                elapsed = parts[1] if len(parts) >= 2 else 'unknown'
                process_state = parts[2] if len(parts) >= 3 else 'running'
                command = parts[3] if len(parts) >= 4 else ''
            else:
                elapsed = 'stale'
                process_state = 'stale'
        except Exception as exc:
            elapsed = 'unknown'
            process_state = 'error'
            command = f'ps unavailable: {exc}'
    log_exists = log_file.exists()
    log_size = log_file.stat().st_size if log_exists else 0
    log_mtime = log_file.stat().st_mtime if log_exists else None
    if running:
        status = 'RUNNING'
    elif pid is None:
        status = 'NO-PID'
    else:
        status = 'STALE-PID'
    return {
        'status': status,
        'pid': pid,
        'running': running,
        'process_state': process_state,
        'elapsed': elapsed,
        'command': command,
        'pid_file': str(pid_file.relative_to(ROOT)),
        'log_file': str(log_file.relative_to(ROOT)),
        'log_exists': log_exists,
        'log_size': log_size,
        'log_mtime': log_mtime,
    }


def route_health() -> dict:
    routes_dir = RUNTIME / 'routes'
    route_files = sorted(p for p in routes_dir.glob('*.md') if p.is_file())
    statuses = {'READY': 0, 'RUNNING': 0, 'COMPLETED': 0, 'UNKNOWN': 0, 'BLOCKED': 0}
    rows = []
    for route_path in route_files:
        text = read(route_path)
        raw_status = field(text, 'Route status', 'UNKNOWN')
        normalized = normalize_status(raw_status, 'UNKNOWN')
        statuses[normalized] = statuses.get(normalized, 0) + 1
        rows.append(
            {
                'name': route_path.name,
                'task': field(text, 'Task ID', route_path.stem),
                'raw_status': raw_status,
                'normalized_status': normalized,
                'updated': iso_from_ts(route_path.stat().st_mtime),
            }
        )
    return {'count': len(route_files), 'statuses': statuses, 'routes': rows[:12]}


def runtime_snapshot(files: list[dict]) -> dict:
    runtime_files = [item for item in files if item['path'].startswith('control_plane/runtime/')]
    handoff = read(RUNTIME / 'handoffs' / 'LATEST.md')
    docs = []
    for doc_path in sorted(p for p in RUNTIME.glob('*.md') if p.is_file()):
        docs.append({'path': str(doc_path.relative_to(ROOT)), 'size': doc_path.stat().st_size, 'updated': iso_from_ts(doc_path.stat().st_mtime)})
    return {
        'file_count': len(runtime_files),
        'route_count': len([item for item in runtime_files if '/routes/' in item['path']]),
        'handoff_present': bool(handoff.strip()),
        'python_entries': [item['path'] for item in runtime_files if item['path'].endswith('.py')],
        'docs': docs[:12],
    }


def snapshot() -> dict:
    progress = read(RUNTIME / 'POLARIS_PROGRESS.md')
    active = read(CP / 'active' / 'POLARIS-NAMING-REGISTRY.md')
    route = read(RUNTIME / 'routes' / 'POLARIS-NAMING-REGISTRY.route.md')
    intake = read(CP / 'queue' / 'inbox' / '20260923-155805__POLARIS-NAMING-REGISTRY__INBOX.md')
    blockers = markdown_section(progress, 'Blockers')
    files = control_plane_files()
    recent = sorted(files, key=lambda item: item['mtime'], reverse=True)[:30]
    live_state, heartbeat_age = infer_live_state(files, blockers)
    state_model = standard_state_model()
    consistency = evaluate_phase2(state_model)
    return {
        'generated_at': datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds'),
        'mode': 'read-only',
        'phase': 'PHASE-2',
        'scope': field(progress, 'Scope', 'control_plane/ only'),
        'approval_ceiling': field(progress, 'Approval ceiling', 'B'),
        'last_updated': field(progress, 'Last updated', 'Not recorded'),
        'progress_summary': field(progress, 'Progress', 'Unknown'),
        'estimated_completion': field(progress, 'Estimated completion', 'Not recorded'),
        'heartbeat_policy': field(progress, 'Heartbeat policy', 'Not recorded'),
        'live_state': live_state,
        'heartbeat_age_seconds': heartbeat_age,
        'task': {
            'id': field(active, 'Task ID', 'POLARIS-NAMING-REGISTRY'),
            'status': field(active, 'Status'),
            'approval_class': field(active, 'Approval class'),
            'route_status': field(route, 'Route status'),
            'queue_status': field(intake, 'Status'),
        },
        'health': pid_health(),
        'runtime': runtime_snapshot(files),
        'routes': route_health(),
        'state_model': state_model,
        'consistency': consistency,
        'stages': stage_rows(progress),
        'recent_actions': markdown_section(progress, 'Recent actions'),
        'next_steps': markdown_section(progress, 'Next steps'),
        'validation': markdown_section(progress, 'Validation'),
        'blockers': blockers,
        'recent_files': recent,
        'recent_stream': recent_stream(10),
        'outside_control_plane_changes': outside_changes(),
        'progress_sha256': hashlib.sha256(progress.encode('utf-8')).hexdigest() if progress else None,
    }


PAGE = """<!doctype html>
<html lang=\"zh-CN\">
<head>
<meta charset=\"utf-8\">
<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">
<title>Polaris Runtime Health Panel</title>
<style>
:root{color-scheme:dark;--bg:#07111f;--panel:#0d1b2d;--panel2:#11233a;--line:#24415d;--text:#e8f1fa;--muted:#91a8bd;--green:#56d58d;--amber:#ffc857;--red:#ff7373;--blue:#77c8ff;--chip:#10263f;--shadow:0 14px 40px rgba(0,0,0,.28)}*{box-sizing:border-box}body{margin:0;min-height:100vh;background:radial-gradient(circle at top,#102541 0,#07111f 46%,#050b14 100%);color:var(--text);font:14px/1.55 -apple-system,BlinkMacSystemFont,\"Segoe UI\",sans-serif}main{max-width:1600px;margin:auto;padding:24px 20px 40px}.hero{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:18px}.hero h1{margin:0;font-size:30px;letter-spacing:.02em}.sub{color:var(--muted);margin-top:8px}.grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:14px}.card{background:linear-gradient(180deg,rgba(17,35,58,.96),rgba(13,27,45,.96));border:1px solid var(--line);border-radius:16px;padding:16px;box-shadow:var(--shadow);min-width:0}.span3{grid-column:span 3}.span4{grid-column:span 4}.span5{grid-column:span 5}.span6{grid-column:span 6}.span7{grid-column:span 7}.span8{grid-column:span 8}.span12{grid-column:span 12}.label{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.08em}.value{font-size:22px;font-weight:700;margin-top:8px;word-break:break-word}.big{font-size:34px;font-weight:800;line-height:1.1}.tiny{font-size:12px;color:var(--muted)}.stack{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}.badge{display:inline-flex;align-items:center;gap:8px;padding:6px 10px;border-radius:999px;background:var(--chip);border:1px solid var(--line);font-size:12px}.dot{width:9px;height:9px;border-radius:999px;display:inline-block;background:currentColor;box-shadow:0 0 14px currentColor}.ok,.ACTIVE,.COMPLETED,.RUNNING,.READY,.good{color:var(--green)}.warn,.IDLE,.PENDING,.STALE,.STALE-PID,.UNKNOWN,.CANCELLED,.warning{color:var(--amber)}.bad,.BLOCKED,.ERROR,.FAILED,.NO-PID,.error{color:var(--red)}.info{color:var(--blue)}table{width:100%;border-collapse:collapse;margin-top:12px}th,td{padding:10px;border-bottom:1px solid rgba(36,65,93,.8);text-align:left;vertical-align:top}th{font-size:12px;color:var(--muted);letter-spacing:.04em}.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;word-break:break-all}code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}.toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center}.toolbar .badge{padding:8px 12px}.note{margin-top:10px;padding:10px 12px;border-radius:12px;background:rgba(16,38,63,.75);border:1px solid rgba(36,65,93,.7);color:var(--muted)}.list{margin:12px 0 0;padding-left:20px}.list li{margin:7px 0}details{margin-top:12px}summary{cursor:pointer;color:var(--blue)}.kpi-note{margin-top:6px;color:var(--muted);font-size:12px}@media(max-width:1200px){.span3,.span4,.span5,.span6,.span7,.span8{grid-column:span 12}.hero{display:block}}
</style>
</head>
<body>
<main>
<section class=\"hero\">
  <div>
    <h1>POLARIS Runtime Health Panel</h1>
    <div class=\"sub\">Phase 0 / read-only snapshot + health panel / auto refresh 1s</div>
  </div>
  <div class=\"toolbar\">
    <div class=\"badge ok\"><span class=\"dot\"></span><span id=\"liveText\">LIVE</span></div>
    <div class=\"badge info\">Read-only /api/status</div>
    <div class=\"badge\"><span id=\"clock\">--</span></div>
  </div>
</section>
<div id=\"app\" class=\"grid\"><div class=\"card span12\">加载中…</div></div>
</main>
<script>
const esc=s=>String(s??'').replace(/[&<>\"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}[c]));
const ts=v=>v?new Date(v).toLocaleString():'--';
const tm=v=>v?new Date(v*1000).toLocaleTimeString():'--';
const pct=(num,den)=>den?Math.round((num/den)*100):0;
const list=(a,tag='ul')=>`<${tag} class=\"list\">${(a||[]).map(x=>`<li>${esc(x)}</li>`).join('')||'<li>暂无数据</li>'}</${tag}>`;
const statusClass=s=>{const v=String(s||'').toUpperCase();if(['ACTIVE','COMPLETED','RUNNING','READY','OK','GOOD'].includes(v)) return 'ok';if(['BLOCKED','ERROR','FAILED','NO-PID','BAD'].includes(v)) return 'bad';return 'warn'};
const summaryBadges=obj=>Object.entries(obj||{}).map(([k,v])=>`<span class=\"badge ${statusClass(k)}\">${esc(k)} ${esc(v)}</span>`).join('');
const renderStateRows=items=>{if(!(items||[]).length) return '<tr><td colspan=\"5\">No items</td></tr>';return items.map(x=>`<tr><td>${esc(x.id)}</td><td class=\"mono\">${esc(x.path)}</td><td>${esc(x.raw_status)}</td><td class=\"${statusClass(x.normalized_status)}\">${esc(x.normalized_status)}</td><td>${esc(x.updated_at||'--')}</td></tr>`).join('');};
const anomalyRows=items=>{if(!(items||[]).length) return '<tr><td colspan=\"4\">No anomalies</td></tr>';return items.map(x=>`<tr><td>${esc(x.canonical_id)}</td><td>${esc(x.rule)}</td><td class=\"${statusClass(x.severity)}\">${esc(x.severity)}</td><td class=\"mono\">${esc(JSON.stringify(x.details||{}))}</td></tr>`).join('');};
const ruleRows=obj=>{const entries=Object.entries(obj||{});if(!entries.length) return '<tr><td colspan=\"2\">No active anomaly rules</td></tr>';return entries.map(([k,v])=>`<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join('');};
const explicitRows=obj=>{const entries=Object.entries(obj||{});if(!entries.length) return '<tr><td colspan=\"6\">No explicit receipt checks</td></tr>';return entries.map(([task,v])=>`<tr><td>${esc(task)}</td><td>${esc(v.present?'yes':'no')}</td><td>${esc(v.queue_count ?? 0)}</td><td>${esc(v.active_count ?? 0)}</td><td>${esc(v.receipt_count ?? 0)}</td><td class=\"mono\">${esc((v.receipt_paths||[]).join(' | ')||'--')}</td></tr>`).join('');};
function healthLabel(cx){const sev=cx?.severity_counts||{};const total=(cx?.anomalies||[]).length;if((sev.error||0)>0) return {label:'ERROR', cls:'bad'};if((sev.warn||0)>0) return {label:'WARN', cls:'warn'};if(total===0) return {label:'HEALTHY', cls:'ok'};return {label:'INFO', cls:'info'};}
function render(d){const t=d.task||{},h=d.health||{},r=d.runtime||{},route=d.routes||{},sm=d.state_model||{},q=sm.queue||{},a=sm.active||{},rc=sm.receipts||{},cx=d.consistency||{},o=d.outside_control_plane_changes||[],stream=d.recent_stream||[],recent=d.recent_files||[];const cov=cx.coverage||{};const sev=cx.severity_counts||{};const live=d.live_state||'IDLE';const age=d.heartbeat_age_seconds==null?'无可用心跳':`${Math.round(d.heartbeat_age_seconds)} 秒前`;const logAge=h.log_mtime?ts(h.log_mtime*1000):'--';const health=healthLabel(cx);const coveragePct=pct(cov.fully_linked||0,cov.canonical_tasks||0);document.getElementById('clock').textContent=d.generated_at||'--';document.getElementById('liveText').textContent=`LIVE ${live}`;document.getElementById('app').innerHTML=`
<div class=\"card span3\"><div class=\"label\">Overall health</div><div class=\"value big ${health.cls}\">${esc(health.label)}</div><div class=\"kpi-note\">Derived from anomaly count and severity mix.</div></div>
<div class=\"card span3\"><div class=\"label\">Anomalies</div><div class=\"value big\">${esc((cx.anomalies||[]).length)}</div><div class=\"stack\"><span class=\"badge bad\">error ${esc(sev.error||0)}</span><span class=\"badge warn\">warn ${esc(sev.warn||0)}</span><span class=\"badge info\">info ${esc(sev.info||0)}</span></div></div>
<div class=\"card span3\"><div class=\"label\">Canonical tasks</div><div class=\"value big\">${esc(cov.canonical_tasks||0)}</div><div class=\"kpi-note\">Fully linked ${esc(cov.fully_linked||0)}</div></div>
<div class=\"card span3\"><div class=\"label\">Coverage</div><div class=\"value big\">${esc(coveragePct)}%</div><div class=\"stack\"><span class=\"badge\">queue ${esc(cov.with_queue||0)}</span><span class=\"badge\">active ${esc(cov.with_active||0)}</span><span class=\"badge\">receipts ${esc(cov.with_receipts||0)}</span></div></div>
<div class=\"card span5\"><div class=\"label\">Dashboard process</div><div class=\"value ${statusClass(h.status)}\">${esc(h.status||'--')}</div><div class=\"stack\"><span class=\"badge\">PID ${esc(h.pid ?? '--')}</span><span class=\"badge ${h.running?'ok':'bad'}\">${esc(h.running?'running':'not running')}</span><span class=\"badge\">state ${esc(h.process_state||'--')}</span><span class=\"badge\">uptime ${esc(h.elapsed||'--')}</span></div><div class=\"note\">PID file: <span class=\"mono\">${esc(h.pid_file||'')}</span><br>Log file: <span class=\"mono\">${esc(h.log_file||'')}</span><br>Log mtime: ${esc(logAge)} / Log size: ${esc(h.log_size ?? 0)} B</div>${h.command?`<details><summary>process command</summary><div class=\"mono\">${esc(h.command)}</div></details>`:''}</div>
<div class=\"card span7\"><div class=\"label\">Runtime + route health</div><table><tbody><tr><th>Live state</th><td class=\"${statusClass(live)}\">${esc(live)}</td></tr><tr><th>Heartbeat</th><td>${esc(age)}</td></tr><tr><th>Runtime files</th><td>${esc(r.file_count ?? 0)}</td></tr><tr><th>Route files</th><td>${esc(r.route_count ?? 0)}</td></tr><tr><th>Handoff</th><td>${esc(r.handoff_present?'present':'missing')}</td></tr><tr><th>Route statuses</th><td>${summaryBadges(route.statuses)}</td></tr><tr><th>Progress</th><td>${esc(d.progress_summary||'--')}</td></tr><tr><th>Estimated completion</th><td>${esc(d.estimated_completion||'--')}</td></tr></tbody></table></div>
<div class=\"card span6\"><div class=\"label\">Rule counts</div><table><thead><tr><th>Rule</th><th>Count</th></tr></thead><tbody>${ruleRows(cx.rule_counts)}</tbody></table></div>
<div class=\"card span6\"><div class=\"label\">Explicit receipt verification</div><table><thead><tr><th>Task</th><th>Present</th><th>Queue</th><th>Active</th><th>Receipts</th><th>Receipt paths</th></tr></thead><tbody>${explicitRows(cx.explicit_receipt_checks)}</tbody></table></div>
<div class=\"card span12\"><div class=\"label\">Recent anomalies</div><table><thead><tr><th>Canonical task</th><th>Rule</th><th>Severity</th><th>Details</th></tr></thead><tbody>${anomalyRows(cx.anomalies)}</tbody></table></div>
<div class=\"card span4\"><div class=\"label\">Recent actions</div>${list(d.recent_actions)}</div>
<div class=\"card span4\"><div class=\"label\">Next steps</div>${list(d.next_steps,'ol')}</div>
<div class=\"card span4\"><div class=\"label\">Validation</div>${list(d.validation)}</div>
<div class=\"card span6\"><div class=\"label\">Workspace sentinel</div><div class=\"value ${o.length?'warn':'ok'}\">control_plane 外部改动 ${esc(o.length)}</div><div class=\"tiny\">用于观测当前工作区其余改动，避免误判为面板写入。</div>${o.length?`<details><summary>show paths</summary><div class=\"mono\">${o.map(esc).join('<br>')}</div></details>`:''}</div>
<div class=\"card span6\"><div class=\"label\">Recent 10s stream</div>${stream.length?`<table><thead><tr><th>Time</th><th>Path</th><th>Age</th></tr></thead><tbody>${stream.map(f=>`<tr><td>${tm(f.mtime)}</td><td class=\"mono\">${esc(f.path)}</td><td>${esc(f.age_seconds)}s</td></tr>`).join('')}</tbody></table>`:'<div class=\"tiny\">最近 10 秒没有新文件变更。</div>'}</div>
<div class=\"card span12\"><details><summary>Show raw state tables</summary><div class=\"note\">用于排查 queue / active / receipts / task index 原始映射，默认折叠以突出 health 信息。</div><div class=\"grid\"><div class=\"card span12\"><div class=\"label\">Queue items</div><table><thead><tr><th>Task</th><th>Path</th><th>Raw</th><th>Normalized</th><th>Updated</th></tr></thead><tbody>${renderStateRows(q.items)}</tbody></table></div><div class=\"card span12\"><div class=\"label\">Active items</div><table><thead><tr><th>Task</th><th>Path</th><th>Raw</th><th>Normalized</th><th>Updated</th></tr></thead><tbody>${renderStateRows(a.items)}</tbody></table></div><div class=\"card span12\"><div class=\"label\">Receipts items</div><table><thead><tr><th>Task</th><th>Path</th><th>Raw</th><th>Normalized</th><th>Updated</th></tr></thead><tbody>${renderStateRows(rc.items)}</tbody></table></div><div class=\"card span12\"><div class=\"label\">Task index</div><table><thead><tr><th>Task</th><th>Queue</th><th>Active</th><th>Receipts</th></tr></thead><tbody>${(sm.task_index||[]).map(x=>`<tr><td>${esc(x.id)}</td><td>${x.queue?`${esc(x.queue.normalized_status)}<br><span class=\"mono\">${esc(x.queue.path)}</span>`:'--'}</td><td>${x.active?`${esc(x.active.normalized_status)}<br><span class=\"mono\">${esc(x.active.path)}</span>`:'--'}</td><td>${x.receipts&&x.receipts.length?x.receipts.map(r=>`<div>${esc(r.normalized_status)} / <span class=\"mono\">${esc(r.path)}</span></div>`).join(''):'--'}</td></tr>`).join('')||'<tr><td colspan=\"4\">No task index</td></tr>'}</tbody></table></div><div class=\"card span12\"><div class=\"label\">Canonical task index</div><table><thead><tr><th>Canonical task</th><th>Source ids</th><th>Queue</th><th>Active</th><th>Receipts</th></tr></thead><tbody>${(cx.canonical_index||[]).map(x=>`<tr><td>${esc(x.canonical_id)}</td><td>${esc((x.source_ids||[]).join(', '))}</td><td>${x.queue_count}</td><td>${x.active_count}</td><td>${x.receipt_count}</td></tr>`).join('')||'<tr><td colspan=\"5\">No canonical index</td></tr>'}</tbody></table></div><div class=\"card span12\"><div class=\"label\">Recent control_plane files</div><table><thead><tr><th>Time</th><th>Path</th><th>Size</th></tr></thead><tbody>${recent.map(f=>`<tr><td>${tm(f.mtime)}</td><td class=\"mono\">${esc(f.path)}</td><td>${esc(f.size)} B</td></tr>`).join('')||'<tr><td colspan=\"3\">No files</td></tr>'}</tbody></table></div></div></details></div>`;}
async function tick(){try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw new Error('HTTP '+r.status);render(await r.json())}catch(e){const m=e&&e.message?e.message:String(e);document.getElementById('app').innerHTML=`<div class=\"card span12 bad\"><div class=\"label\">Connection</div><div class=\"value\">连接失败</div><div class=\"tiny\">${esc(m)}</div></div>`;console.error('dashboard error',e)}}
window.addEventListener('load',tick);setInterval(tick,1000);
</script>
</body>
</html>
"""


def render_page(static_payload: dict | None = None, static_mode: bool = False) -> str:
    page = PAGE
    if static_mode:
        payload_json = json.dumps(static_payload or snapshot(), ensure_ascii=False)
        replacement = (
            "const STATIC_SNAPSHOT = " + payload_json + ";\n"
            "async function tick(){try{render(STATIC_SNAPSHOT)}catch(e){const m=e&&e.message?e.message:String(e);document.getElementById('app').innerHTML=`<div class=\\\"card span12 bad\\\"><div class=\\\"label\\\">Render</div><div class=\\\"value\\\">静态渲染失败</div><div class=\\\"tiny\\\">${esc(m)}</div></div>`;console.error('dashboard error',e)}}\n"
            "window.addEventListener('load',tick);\n"
        )
        page, static_replaced = re.subn(
            r"async function tick\(\)\{.*?\nwindow\.addEventListener\('load',tick\);setInterval\(tick,1000\);",
            lambda _m: replacement,  # callable repl: no backslash-escape interpretation
            page,
            count=1,
            flags=re.S,
        )
        if static_replaced != 1:
            raise RuntimeError(
                "static render: live tick block not found in dashboard template "
                "(template/replacement drift); refusing to emit a page that still needs /api/status"
            )
        page = page.replace('Read-only /api/status', 'Read-only static snapshot')
        page = page.replace('Phase 0 / read-only snapshot + health panel / auto refresh 1s', 'Phase 0 / read-only snapshot + health panel / static render')
    return page


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlparse(self.path).path
        if path == '/api/status':
            body = json.dumps(snapshot(), ensure_ascii=False).encode('utf-8')
            content_type = 'application/json; charset=utf-8'
        else:
            body = render_page().encode('utf-8')
            content_type = 'text/html; charset=utf-8'
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def main():
    parser = argparse.ArgumentParser(description='Read-only POLARIS control-plane dashboard')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', default='8765', help='Primary port, comma list, or 0/auto for OS-assigned port')
    parser.add_argument('--fallback-ports', default='8766,8767,8875,9000,9076', help='Comma-separated fallback ports; use 0 or auto to allow dynamic assignment')
    parser.add_argument('--prefer-dynamic-port', action='store_true', help='Try dynamic port allocation before fixed fallback ports')
    parser.add_argument('--render-static', action='store_true', help='Render a static HTML snapshot without starting an HTTP server')
    parser.add_argument('--output', default=str(RUNTIME / 'polaris_dashboard.static.html'), help='Output HTML path for --render-static mode')
    args = parser.parse_args()

    def parse_ports(*values: str) -> list[int]:
        ports = []
        seen = set()
        for raw in values:
            for value in str(raw).split(','):
                value = value.strip().lower()
                if not value:
                    continue
                if value in {'auto', 'dynamic'}:
                    port = 0
                else:
                    try:
                        port = int(value)
                    except ValueError:
                        continue
                if port < 0 or port > 65535:
                    continue
                if port not in seen:
                    seen.add(port)
                    ports.append(port)
        return ports

    if args.render_static:
        out_path = Path(args.output).expanduser()
        if not out_path.is_absolute():
            out_path = (ROOT / out_path).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        html = render_page(static_payload=snapshot(), static_mode=True)
        out_path.write_text(html, encoding='utf-8')
        print(f'POLARIS static dashboard written to: {out_path}', flush=True)
        return

    primary_ports = parse_ports(args.port)
    fallback_ports = parse_ports(args.fallback_ports)
    candidate_ports = []
    seen = set()

    ordered_groups = [primary_ports, fallback_ports]
    if args.prefer_dynamic_port:
        ordered_groups = [[0], primary_ports, fallback_ports]

    for group in ordered_groups:
        for port in group:
            if port not in seen:
                seen.add(port)
                candidate_ports.append(port)

    if not candidate_ports:
        candidate_ports = [0]

    last_error = None
    server = None
    bound_port = None
    meta_file = RUNTIME / 'polaris_dashboard.json'
    startup_time = datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')
    for port in candidate_ports:
        try:
            server = ThreadingHTTPServer((args.host, port), Handler)
            bound_port = server.server_address[1]
            break
        except OSError as exc:
            last_error = exc

    if server is None or bound_port is None:
        tried = ', '.join('auto' if p == 0 else str(p) for p in candidate_ports)
        raise SystemExit(f'Failed to bind {args.host} on ports [{tried}]: {last_error}')

    metadata = {
        'pid': Path('/proc/self').resolve().name if Path('/proc/self').exists() else None,
        'host': args.host,
        'port': bound_port,
        'requested_port': args.port,
        'fallback_ports': args.fallback_ports,
        'prefer_dynamic_port': args.prefer_dynamic_port,
        'url': f'http://{args.host}:{bound_port}',
        'started_at': startup_time,
    }
    try:
        import os
        metadata['pid'] = os.getpid()
    except Exception:
        pass

    meta_file.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'POLARIS dashboard: http://{args.host}:{bound_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if meta_file.exists():
                meta_file.unlink()
        finally:
            server.server_close()


if __name__ == '__main__':
    main()
