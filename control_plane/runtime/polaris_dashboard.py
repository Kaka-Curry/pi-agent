#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import secrets
import socket
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE = ROOT / 'control_plane'
RUNTIME = CONTROL_PLANE / 'runtime'
TASKS_DIR = CONTROL_PLANE / 'tasks'
RECEIPTS_DIR = CONTROL_PLANE / 'receipts'
# Every build artifact is addressed through this table so that a caller which needs to redirect the
# output (tests, audit runs) can retarget all of them in one move instead of re-pointing module
# constants by hand — re-pointing by hand is exactly how the validation report kept being written
# into the canonical runtime directory from inside the test suite while the other three artifacts
# were safely diverted.
ARTIFACT_NAMES = {
    'state': 'polaris_dashboard.state.json',
    'health': 'polaris_dashboard.health.json',
    'html': 'polaris_dashboard.static.html',
    'validation_report': 'polaris_dashboard.validation_report.json',
}
ARTIFACT_CONSTANTS = {
    'state': 'STATE_JSON',
    'health': 'HEALTH_JSON',
    'html': 'STATIC_HTML',
    'validation_report': 'VALIDATION_REPORT_JSON',
}
STATE_JSON = RUNTIME / ARTIFACT_NAMES['state']
HEALTH_JSON = RUNTIME / ARTIFACT_NAMES['health']
STATIC_HTML = RUNTIME / ARTIFACT_NAMES['html']
VALIDATION_REPORT_JSON = RUNTIME / ARTIFACT_NAMES['validation_report']


def artifact_paths() -> dict[str, Path]:
    """Current output path of every build artifact, read live from the module constants."""
    return {kind: globals()[name] for kind, name in ARTIFACT_CONSTANTS.items()}


def set_artifact_dir(directory: Path | str, *, create: bool = True) -> dict[str, Path]:
    """Retarget *every* build artifact into one output root; returns the paths previously in force.

    This is the single supported way to point a build at a scratch directory. Callers that mutate
    the individual constants instead will keep writing whatever they forget into canonical paths.
    """
    target = Path(directory)
    if create:
        target.mkdir(parents=True, exist_ok=True)
    previous = artifact_paths()
    for kind, name in ARTIFACT_CONSTANTS.items():
        globals()[name] = target / ARTIFACT_NAMES[kind]
    return previous
DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 8765
LOCAL_MODE = 'local-static-first'
TITLE = 'Polaris Dynamic Control Plane'
MAX_RECENT_FILES = 40
TASK_STATUS_ALIASES = {
    'pending': 'PENDING',
    'ready': 'READY',
    'queued': 'READY',
    'proposal_only': 'PENDING',
    'awaiting_approval': 'AWAITING_APPROVAL',
    'execution_authorized': 'READY',
    # A-1a (2026-09-27): ``running`` is a legacy read-only spelling of
    # ``executing``; it is never presented as a currently-active execution.
    'running': 'LEGACY_READONLY',
    'active': 'ACTIVE',
    'executing': 'ACTIVE',
    'in_progress': 'ACTIVE',
    'completed': 'COMPLETED',
    'closed': 'COMPLETED',
    'accepted': 'COMPLETED',
    'failed': 'FAILED',
    'error': 'FAILED',
    'blocked': 'BLOCKED',
    'cancelled': 'BLOCKED',
    'canceled': 'BLOCKED',
    'archived': 'ARCHIVED',
}
HEALTH_STATUS_CLASS = {
    'healthy': 'ok',
    'degraded': 'warn',
    'offline': 'warn',
    'error': 'bad',
}
AGENT_SLOT_SCHEMA_CONTRACT = CONTROL_PLANE / 'contracts' / 'agent_slot_schema_contract.json'
RUNTIME_DATA_SURFACE_INVENTORY = RUNTIME / 'runtime_data_surface_inventory.json'


@dataclass
class CapabilityCheck:
    name: str
    status: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {'name': self.name, 'status': self.status, 'detail': self.detail}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def iso_from_ts(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().isoformat(timespec='seconds')


def load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def load_agent_slot_schema_contract() -> dict[str, Any]:
    contract = load_json(AGENT_SLOT_SCHEMA_CONTRACT)
    if not isinstance(contract, dict):
        return {}
    return contract


def assert_slot_profiles_contract(contract: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    profiles = contract.get('slot_profiles')
    required_profile_fields = [
        'display_name',
        'role',
        'capability_floor',
        'summary',
        'default_handoff',
        'highlights',
        'labels',
    ]
    if not isinstance(profiles, dict) or not profiles:
        return ['slot_profiles missing or empty']
    for slot_id, profile in sorted(profiles.items()):
        if not isinstance(profile, dict):
            errors.append(f'{slot_id}: profile is not an object')
            continue
        for field in required_profile_fields:
            if field not in profile:
                errors.append(f'{slot_id}: missing profile field {field}')
        capability_floor = profile.get('capability_floor')
        if 'capability_floor' in profile and not isinstance(capability_floor, list):
            errors.append(f'{slot_id}: capability_floor must be an array')
        default_handoff = profile.get('default_handoff')
        if 'default_handoff' in profile:
            if not isinstance(default_handoff, dict):
                errors.append(f'{slot_id}: default_handoff must be an object')
            else:
                for field in ['state', 'target_agent', 'reason']:
                    if field not in default_handoff:
                        errors.append(f'{slot_id}: default_handoff missing field {field}')
        for field in ['highlights', 'labels']:
            value = profile.get(field)
            if field in profile and not isinstance(value, list):
                errors.append(f'{slot_id}: {field} must be an array')
    return errors


def normalize_agent_slot(slot: dict[str, Any], contract: dict[str, Any], generated_at: str | None = None) -> dict[str, Any]:
    generated_at = generated_at or now_iso()
    field_contract = contract.get('field_contract') or {}
    allowed_roles = set((field_contract.get('role') or {}).get('allowed') or [])
    allowed_statuses = set((field_contract.get('status') or {}).get('allowed') or [])
    handoff_allowed = set((field_contract.get('handoff') or {}).get('state_allowed') or [])
    capability_allowed = set((field_contract.get('capabilities') or {}).get('status_allowed') or [])
    capability_empty_allowed_roles = set((field_contract.get('capabilities') or {}).get('empty_allowed_for_roles') or [])

    slot_id = safe_text(slot.get('slot_id'), 'unknown-slot')
    role = safe_text(slot.get('role'), 'future_adapter')
    if allowed_roles and role not in allowed_roles:
        role = 'future_adapter' if 'future_adapter' in allowed_roles else sorted(allowed_roles)[0]

    status = safe_text(slot.get('status'), 'unknown')
    degraded = False
    if allowed_statuses and status not in allowed_statuses:
        status = 'unknown' if 'unknown' in allowed_statuses else sorted(allowed_statuses)[0]
        degraded = True

    current_task = slot.get('current_task')
    if not isinstance(current_task, dict):
        current_task = None
    else:
        current_task = {
            'task_id': safe_text(current_task.get('task_id'), 'unknown-task'),
            'title': safe_text(current_task.get('title'), 'Untitled task'),
            'status': safe_text(current_task.get('status'), 'UNKNOWN'),
            'task_mode': safe_text(current_task.get('task_mode'), 'UNKNOWN'),
            'path': safe_text(current_task.get('path'), '—'),
        }

    handoff = slot.get('handoff') if isinstance(slot.get('handoff'), dict) else {}
    handoff_state = safe_text(handoff.get('state'), 'informational_only')
    if handoff_allowed and handoff_state not in handoff_allowed:
        handoff_state = 'informational_only' if 'informational_only' in handoff_allowed else sorted(handoff_allowed)[0]
        degraded = True
    handoff = {
        'state': handoff_state,
        'target_agent': handoff.get('target_agent'),
        'reason': safe_text(handoff.get('reason'), f'No explicit handoff reason recorded for {slot_id}.'),
    }

    capabilities = slot.get('capabilities') if isinstance(slot.get('capabilities'), list) else []
    normalized_capabilities = []
    for capability in capabilities:
        if not isinstance(capability, dict):
            degraded = True
            continue
        capability_status = safe_text(capability.get('status'), 'planned')
        if capability_allowed and capability_status not in capability_allowed:
            capability_status = 'planned' if 'planned' in capability_allowed else sorted(capability_allowed)[0]
            degraded = True
        normalized_capabilities.append({
            'name': safe_text(capability.get('name'), 'unknown_capability'),
            'status': capability_status,
            'detail': safe_text(capability.get('detail'), 'No capability detail provided.'),
        })
    if not normalized_capabilities and role not in capability_empty_allowed_roles:
        degraded = True

    evidence = slot.get('evidence') if isinstance(slot.get('evidence'), dict) else {}
    receipt_count = evidence.get('receipt_count', 0)
    if not isinstance(receipt_count, int):
        try:
            receipt_count = int(receipt_count)
        except Exception:
            receipt_count = 0
            degraded = True
    recent_receipts = evidence.get('recent_receipts') if isinstance(evidence.get('recent_receipts'), list) else []
    related_runtime_artifacts = evidence.get('related_runtime_artifacts') if isinstance(evidence.get('related_runtime_artifacts'), list) else []
    evidence = {
        'receipt_count': receipt_count,
        'recent_receipts': [safe_text(item, '—') for item in recent_receipts],
        'related_runtime_artifacts': [safe_text(item, '—') for item in related_runtime_artifacts],
    }

    inspector = slot.get('inspector') if isinstance(slot.get('inspector'), dict) else {}
    inspector = {
        'summary': safe_text(inspector.get('summary'), f'{role} slot ({slot_id})'),
        'highlights': [safe_text(item, '—') for item in inspector.get('highlights', [])] if isinstance(inspector.get('highlights'), list) else [],
        'labels': [safe_text(item, '—') for item in inspector.get('labels', [])] if isinstance(inspector.get('labels'), list) else [],
    }

    normalized = {
        'slot_id': slot_id,
        'agent_key': safe_text(slot.get('agent_key'), slot_id),
        'display_name': safe_text(slot.get('display_name'), slot_id),
        'role': role,
        'status': 'degraded' if degraded and role not in {'future_adapter'} and status == 'idle' else status,
        'status_reason': safe_text(slot.get('status_reason'), 'Normalized from slot schema contract.'),
        'current_task': current_task,
        'handoff': handoff,
        'capabilities': normalized_capabilities,
        'evidence': evidence,
        'inspector': inspector,
        'updated_at': safe_text(slot.get('updated_at'), generated_at),
        'schema_id': contract.get('schema_id', 'polaris.agent_slot.unknown'),
        'schema_contract_path': str(AGENT_SLOT_SCHEMA_CONTRACT.relative_to(ROOT)) if AGENT_SLOT_SCHEMA_CONTRACT.exists() else str(AGENT_SLOT_SCHEMA_CONTRACT),
    }
    return normalized


def validate_agent_slot_minimal(slot: dict[str, Any], contract: dict[str, Any]) -> list[str]:
    errors = []
    required_fields = contract.get('required_top_level_fields') or []
    for field in required_fields:
        if field not in slot:
            errors.append(f'missing required field: {field}')
    if slot.get('current_task') is not None:
        for field in ['task_id', 'title', 'status', 'task_mode', 'path']:
            if field not in slot['current_task']:
                errors.append(f'current_task missing field: {field}')
    handoff = slot.get('handoff') or {}
    for field in ['state', 'reason']:
        if field not in handoff:
            errors.append(f'handoff missing field: {field}')
    if 'target_agent' not in handoff and 'target_agent_key' not in handoff:
        errors.append('handoff missing field: target_agent or target_agent_key')
    evidence = slot.get('evidence') or {}
    legacy_evidence_ok = all(field in evidence for field in ['receipt_count', 'recent_receipts', 'related_runtime_artifacts'])
    v1c_evidence_ok = all(field in evidence for field in ['receipt_paths', 'runtime_artifact_paths', 'summary'])
    if not (legacy_evidence_ok or v1c_evidence_ok):
        errors.append('evidence missing minimal supported fields')
    inspector = slot.get('inspector') or {}
    for field in ['summary', 'highlights', 'labels']:
        if field not in inspector:
            errors.append(f'inspector missing field: {field}')
    return errors


def build_agent_slot_validation_summary(slots: list[dict[str, Any]], contract: dict[str, Any]) -> dict[str, Any]:
    required_fields = contract.get('required_top_level_fields') or [
        'display_name', 'role', 'status', 'current_task', 'handoff', 'capabilities', 'evidence', 'inspector', 'updated_at'
    ]
    slot_issues = []
    for slot in slots:
        errors = validate_agent_slot_minimal(slot, contract)
        degraded_fields = []
        if not slot.get('capabilities'):
            degraded_fields.append('capabilities')
        inspector = slot.get('inspector') or {}
        if not inspector.get('highlights') or not inspector.get('labels'):
            degraded_fields.append('inspector')
        evidence = slot.get('evidence') or {}
        if not (evidence.get('receipt_count') or evidence.get('recent_receipts') or evidence.get('related_runtime_artifacts') or evidence.get('receipt_paths') or evidence.get('runtime_artifact_paths')):
            degraded_fields.append('evidence')
        if slot.get('current_task') is None:
            degraded_fields.append('current_task')
        if errors or degraded_fields:
            slot_issues.append({
                'slot_id': slot.get('slot_id', 'unknown-slot'),
                'missing_fields': errors,
                'degraded_fields': sorted(set(degraded_fields)),
                'summary': f"Safe fallback applied for {slot.get('display_name', slot.get('slot_id', 'unknown slot'))}.",
            })
    return {
        'status': 'needs_review' if slot_issues else 'ok',
        'summary': 'Safe slot normalization is active; missing fields degrade to bounded placeholders.' if slot_issues else 'All slot records satisfy the minimal schema contract.',
        'required_fields': required_fields,
        'slot_issues': slot_issues,
    }


def apply_slot_profile(spec: dict[str, Any], contract: dict[str, Any]) -> dict[str, Any]:
    profiles = contract.get('slot_profiles') or {}
    profile = profiles.get(spec.get('slot_id'), {}) if isinstance(profiles, dict) else {}
    merged = dict(spec)
    merged['display_name'] = safe_text(profile.get('display_name'), spec.get('display_name') or spec.get('slot_id'))
    merged['role'] = safe_text(profile.get('role'), spec.get('role') or 'future_adapter')
    capability_floor = profile.get('capability_floor') if isinstance(profile.get('capability_floor'), list) else []
    if capability_floor:
        by_name = {
            safe_text(item.get('name'), 'unknown_capability'): dict(item)
            for item in spec.get('capabilities', [])
            if isinstance(item, dict)
        }
        merged_capabilities = []
        for name in capability_floor:
            capability = dict(by_name.get(name, {}))
            capability['name'] = safe_text(capability.get('name'), name)
            capability['status'] = safe_text(capability.get('status'), 'planned')
            capability['detail'] = safe_text(capability.get('detail'), f'{name} capability reserved by slot profile.')
            merged_capabilities.append(capability)
        for name, capability in by_name.items():
            if name not in capability_floor:
                merged_capabilities.append(capability)
        merged['capabilities'] = merged_capabilities
    default_empty_status = 'unavailable' if merged['role'] in {'investment_adapter', 'editor_adapter', 'future_adapter'} else 'idle'
    merged['default_empty_status'] = safe_text(
        profile.get('default_empty_status'),
        spec.get('default_empty_status') or default_empty_status,
    )
    merged['default_empty_reason'] = safe_text(
        profile.get('default_empty_reason'),
        spec.get('default_empty_reason') or 'No current authority-backed task is assigned to this slot.',
    )
    default_handoff = profile.get('default_handoff') if isinstance(profile.get('default_handoff'), dict) else spec.get('default_handoff', {})
    merged['default_handoff'] = {
        'state': safe_text((default_handoff or {}).get('state'), 'informational_only'),
        'target_agent': (default_handoff or {}).get('target_agent'),
        'reason': safe_text(
            (default_handoff or {}).get('reason'),
            f"No explicit handoff reason recorded for {merged.get('slot_id', 'unknown-slot')}.",
        ),
    }
    merged['summary'] = safe_text(
        profile.get('summary'),
        spec.get('summary') or f"{merged['role']} slot ({merged.get('slot_id', 'unknown-slot')})",
    )
    merged['highlights'] = profile.get('highlights') if isinstance(profile.get('highlights'), list) else spec.get('highlights', [])
    merged['labels'] = profile.get('labels') if isinstance(profile.get('labels'), list) else spec.get('labels', [])
    future_adapter_context = spec.get('future_adapter_context') if isinstance(spec.get('future_adapter_context'), dict) else {}
    if merged['role'] in {'investment_adapter', 'editor_adapter', 'ops_adapter', 'future_adapter'} and future_adapter_context:
        metadata_count = future_adapter_context.get('metadata_source_count', 0)
        metadata_paths = future_adapter_context.get('metadata_paths') or []
        schema_source = safe_text(future_adapter_context.get('schema_source'), 'unknown-schema')
        inventory_path = safe_text(future_adapter_context.get('inventory_path'), 'unknown-inventory')
        empty_semantics = safe_text(future_adapter_context.get('empty_semantics'), 'No empty-capability semantics recorded.')
        degradation_rule = safe_text(future_adapter_context.get('degradation_rule'), 'No degradation rule recorded.')
        metadata_hint = ', '.join(metadata_paths) if metadata_paths else 'no metadata-safe sources surfaced yet'
        merged['summary'] = f"{merged['summary']} Schema source: {schema_source}. Inventory source: {inventory_path}."
        merged['highlights'] = list(dict.fromkeys([
            *merged.get('highlights', []),
            f"Metadata-safe sources: {metadata_count}",
            f"Capability empty semantics: {empty_semantics}",
        ]))
        merged['labels'] = list(dict.fromkeys([*merged.get('labels', []), 'schema-aware', 'informational-only']))
        merged['default_handoff'] = {
            'state': safe_text((merged.get('default_handoff') or {}).get('state'), 'informational_only'),
            'target_agent': (merged.get('default_handoff') or {}).get('target_agent'),
            'reason': f"{safe_text((merged.get('default_handoff') or {}).get('reason'), degradation_rule)} Metadata scope: {metadata_hint}.",
        }
        merged['default_empty_reason'] = f"{merged['default_empty_reason']} Metadata scope: {metadata_hint}."
        capabilities = []
        for capability in merged.get('capabilities', []):
            cap = dict(capability)
            cap['status'] = 'planned' if safe_text(cap.get('status'), 'planned') in {'limited', 'planned'} else safe_text(cap.get('status'), 'planned')
            detail = safe_text(cap.get('detail'), f"{cap.get('name', 'unknown_capability')} capability reserved by slot profile.")
            cap['detail'] = f"{detail} Schema-aware placeholder from {schema_source}; inventory {inventory_path}; metadata-safe sources {metadata_count}."
            capabilities.append(cap)
        merged['capabilities'] = capabilities
        merged['future_adapter_notes'] = {
            'inventory_path': inventory_path,
            'schema_source': schema_source,
            'metadata_source_count': metadata_count,
            'metadata_paths': metadata_paths,
            'empty_semantics': empty_semantics,
            'degradation_rule': degradation_rule,
        }
    return merged


def safe_text(value: Any, default: str = '—') -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def display_name(item: dict[str, Any], default: str = 'unknown-artifact') -> str:
    name = item.get('name') or item.get('file_name') or item.get('id')
    if name:
        return safe_text(name, default)
    path_value = item.get('path') or item.get('relative_path')
    if path_value:
        return Path(str(path_value)).name or default
    return default


def classify_task_status(task: dict[str, Any], bucket: str) -> str:
    candidates = [
        str(task.get('status') or '').strip(),
        str(task.get('task_mode') or '').strip(),
        bucket,
    ]
    for raw in candidates:
        token = raw.lower().replace(' ', '_')
        if token in TASK_STATUS_ALIASES:
            return TASK_STATUS_ALIASES[token]
    return TASK_STATUS_ALIASES.get(bucket, 'PENDING')


def scan_tasks() -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    status_counts: dict[str, int] = {}
    bucket_counts: dict[str, int] = {}
    buckets_present: dict[str, int] = {}
    if TASKS_DIR.exists():
        for bucket_dir in sorted(p for p in TASKS_DIR.iterdir() if p.is_dir()):
            bucket = bucket_dir.name
            bucket_counts.setdefault(bucket, 0)
            for task_path in sorted(bucket_dir.glob('*.json')):
                task = load_json(task_path)
                if not task:
                    continue
                stat = task_path.stat()
                status = classify_task_status(task, bucket)
                item = {
                    'id': task.get('task_id') or task_path.stem,
                    'title': task.get('title') or task.get('objective') or task_path.stem,
                    'objective': task.get('objective') or '',
                    'status': status,
                    'bucket': bucket,
                    'task_mode': task.get('task_mode') or 'UNKNOWN',
                    'execution_authorized': bool(task.get('execution_authorized')),
                    'execution_agent': task.get('execution_agent') or '',
                    'approval_class': task.get('approval_class') or '',
                    'updated_at': iso_from_ts(stat.st_mtime),
                    'path': str(task_path.relative_to(ROOT)),
                    'allowed_paths': task.get('allowed_paths') or [],
                    'required_deliverables': task.get('required_deliverables') or [],
                }
                items.append(item)
                status_counts[status] = status_counts.get(status, 0) + 1
                bucket_counts[bucket] = bucket_counts.get(bucket, 0) + 1
            if bucket_counts[bucket]:
                buckets_present[bucket] = bucket_counts[bucket]
    items.sort(key=lambda row: (row['status'], row['id']))
    return {
        'count': len(items),
        'status_counts': status_counts,
        'bucket_counts': bucket_counts,
        'buckets_present': buckets_present,
        'items': items,
    }


def infer_task_id_from_receipt_name(name: str) -> str:
    stem = name.rsplit('.', 1)[0]
    parts = [p for p in stem.split('__') if p]
    if len(parts) >= 2:
        return parts[1]
    return stem


def scan_receipts() -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    by_task: dict[str, list[dict[str, Any]]] = {}
    if RECEIPTS_DIR.exists():
        for receipt_path in sorted(RECEIPTS_DIR.rglob('*')):
            if not receipt_path.is_file() or receipt_path.name == '.gitkeep':
                continue
            stat = receipt_path.stat()
            task_id = infer_task_id_from_receipt_name(receipt_path.name)
            item = {
                'task_id': task_id,
                'name': receipt_path.name,
                'path': str(receipt_path.relative_to(ROOT)),
                'updated_at': iso_from_ts(stat.st_mtime),
                'size': stat.st_size,
                'type': receipt_path.suffix.lower().lstrip('.') or 'file',
            }
            items.append(item)
            by_task.setdefault(task_id, []).append(item)
    items.sort(key=lambda row: row['updated_at'] or '', reverse=True)
    return {'count': len(items), 'items': items, 'by_task': by_task}


def build_future_adapter_context(contract: dict[str, Any]) -> dict[str, Any]:
    inventory = load_json(RUNTIME_DATA_SURFACE_INVENTORY)
    inventory_sources = inventory.get('sources') if isinstance(inventory, dict) else []
    metadata_sources = [
        source for source in inventory_sources
        if isinstance(source, dict)
        and bool(source.get('allowed_in_dashboard'))
        and safe_text(source.get('classification'), 'unknown') == 'metadata_only'
    ]
    rules = contract.get('dashboard_degradation_rules') if isinstance(contract, dict) else []
    semantics = contract.get('null_and_fallback_semantics') if isinstance(contract, dict) else {}
    return {
        'inventory_path': str(RUNTIME_DATA_SURFACE_INVENTORY.relative_to(ROOT)) if RUNTIME_DATA_SURFACE_INVENTORY.exists() else str(RUNTIME_DATA_SURFACE_INVENTORY),
        'schema_source': str(AGENT_SLOT_SCHEMA_CONTRACT.relative_to(ROOT)) if AGENT_SLOT_SCHEMA_CONTRACT.exists() else str(AGENT_SLOT_SCHEMA_CONTRACT),
        'metadata_source_count': len(metadata_sources),
        'metadata_paths': [safe_text(source.get('path'), 'unknown-path') for source in metadata_sources[:5]],
        'empty_semantics': safe_text((semantics or {}).get('capabilities_empty'), 'No empty-capability semantics recorded.'),
        'degradation_rule': safe_text((rules[1] if isinstance(rules, list) and len(rules) > 1 else None), 'No degradation rule recorded.'),
    }


def build_investment_workspace_summary() -> dict[str, Any]:
    inventory = load_json(RUNTIME_DATA_SURFACE_INVENTORY)
    sources = inventory.get('sources') if isinstance(inventory, dict) else []
    allowed_sources = []
    blocked_sources = []
    for source in sources if isinstance(sources, list) else []:
        if not isinstance(source, dict):
            continue
        row = {
            'path': safe_text(source.get('path'), 'unknown-path'),
            'classification': safe_text(source.get('classification'), 'unknown'),
            'authority': safe_text(source.get('authority'), 'unknown authority'),
            'freshness_policy': safe_text(source.get('freshness_policy'), 'No freshness policy recorded.'),
            'rationale': safe_text(source.get('rationale'), 'No rationale recorded.'),
            'allowed_in_dashboard': bool(source.get('allowed_in_dashboard')),
        }
        if row['allowed_in_dashboard']:
            allowed_sources.append(row)
        elif any(token in row['path'].lower() for token in ['data/', 'holdings', 'position', 'portfolio', 'investment', 'market', 'trade', 'sync']):
            blocked_sources.append(row)
    blocked_sources.sort(key=lambda row: row['path'])
    allowed_sources.sort(key=lambda row: row['path'])
    return {
        'status': 'authority_guarded',
        'summary': 'Investment workspace remains authority-aware and read-only: dashboard may describe governance posture and metadata-safe provenance, but may not ingest holdings, targets, trade, or market facts without explicit authority mapping.',
        'inventory_path': str(RUNTIME_DATA_SURFACE_INVENTORY.relative_to(ROOT)) if RUNTIME_DATA_SURFACE_INVENTORY.exists() else str(RUNTIME_DATA_SURFACE_INVENTORY),
        'allowed_metadata_source_count': len([row for row in allowed_sources if row['classification'] == 'metadata_only']),
        'blocked_source_count': len(blocked_sources),
        'allowed_preview': allowed_sources[:4],
        'blocked_preview': blocked_sources[:4],
        'authority_boundary': 'deny_by_default allowlist; metadata-only sources may surface provenance and freshness, but production/raw investment zones remain excluded.',
    }


def scan_runtime_data_surfaces(runtime_state: dict[str, Any]) -> dict[str, Any]:
    inventory = load_json(RUNTIME_DATA_SURFACE_INVENTORY)
    sources = inventory.get('sources') if isinstance(inventory, dict) else []
    runtime_by_path = {row['path']: row for row in runtime_state.get('items', [])}
    source_coverage = []
    data_freshness = []
    for source in sources if isinstance(sources, list) else []:
        if not isinstance(source, dict) or not source.get('allowed_in_dashboard'):
            continue
        rel_path = safe_text(source.get('path'), '')
        abs_path = ROOT / rel_path if rel_path else ROOT
        runtime_match = runtime_by_path.get(rel_path)
        exists = abs_path.exists()
        modified_at = runtime_match.get('updated_at') if runtime_match else (iso_from_ts(abs_path.stat().st_mtime) if exists else None)
        freshness_status = 'missing'
        if exists and modified_at:
            freshness_status = 'available'
        elif exists:
            freshness_status = 'present_without_timestamp'
        coverage_row = {
            'path': rel_path,
            'classification': safe_text(source.get('classification'), 'unknown'),
            'authority': safe_text(source.get('authority'), 'unknown authority'),
            'allowed_in_dashboard': True,
            'exists': exists,
            'freshness_policy': safe_text(source.get('freshness_policy'), 'No freshness policy recorded.'),
            'rationale': safe_text(source.get('rationale'), 'No rationale recorded.'),
            'modified_at': modified_at,
            'status': 'covered' if exists else 'missing',
        }
        freshness_row = {
            'path': rel_path,
            'authority': coverage_row['authority'],
            'classification': coverage_row['classification'],
            'exists': exists,
            'modified_at': modified_at,
            'freshness_status': freshness_status,
            'freshness_policy': coverage_row['freshness_policy'],
        }
        source_coverage.append(coverage_row)
        data_freshness.append(freshness_row)
    source_coverage.sort(key=lambda row: (row['status'] != 'covered', row['path']))
    data_freshness.sort(key=lambda row: ((row.get('modified_at') or ''), row['path']), reverse=True)
    return {
        'inventory_path': str(RUNTIME_DATA_SURFACE_INVENTORY.relative_to(ROOT)) if RUNTIME_DATA_SURFACE_INVENTORY.exists() else str(RUNTIME_DATA_SURFACE_INVENTORY),
        'allowed_source_count': len(source_coverage),
        'source_coverage': source_coverage,
        'data_freshness': data_freshness,
    }


def scan_runtime() -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    if RUNTIME.exists():
        for runtime_path in sorted(RUNTIME.rglob('*')):
            if runtime_path.is_file() and '.git' not in runtime_path.parts:
                stat = runtime_path.stat()
                items.append(
                    {
                        'path': str(runtime_path.relative_to(ROOT)),
                        'name': runtime_path.name,
                        'updated_at': iso_from_ts(stat.st_mtime),
                        'mtime': stat.st_mtime,
                        'size': stat.st_size,
                    }
                )
    items.sort(key=lambda row: row['mtime'], reverse=True)
    return {
        'count': len(items),
        'items': items,
        'recent_files': [
            {'path': row['path'], 'updated_at': row['updated_at'], 'size': row['size']}
            for row in items[:MAX_RECENT_FILES]
        ],
    }


def task_board(tasks_state: dict[str, Any], receipts_state: dict[str, Any]) -> dict[str, Any]:
    receipt_map = receipts_state['by_task']
    lanes: dict[str, list[dict[str, Any]]] = {status: [] for status in sorted(set(TASK_STATUS_ALIASES.values()))}
    for item in tasks_state['items']:
        row = dict(item)
        row['receipt_count'] = len(receipt_map.get(item['id'], []))
        lanes.setdefault(item['status'], []).append(row)
    lane_order = ['PENDING', 'READY', 'AWAITING_APPROVAL', 'ACTIVE', 'COMPLETED', 'BLOCKED', 'FAILED', 'ARCHIVED', 'LEGACY_READONLY']
    return {'lane_order': lane_order, 'lanes': lanes}


def agent_activity(tasks_state: dict[str, Any], receipts_state: dict[str, Any]) -> dict[str, Any]:
    grouped: dict[str, dict[str, Any]] = {}
    for task in tasks_state['items']:
        agent = task['execution_agent'] or 'Unassigned'
        row = grouped.setdefault(
            agent,
            {
                'agent': agent,
                'task_count': 0,
                'active_count': 0,
                'awaiting_approval_count': 0,
                'ready_count': 0,
                'completed_count': 0,
                'receipt_count': 0,
                'tasks': [],
            },
        )
        row['task_count'] += 1
        row['tasks'].append({'id': task['id'], 'status': task['status'], 'task_mode': task['task_mode']})
        if task['status'] == 'ACTIVE':
            row['active_count'] += 1
        if task['status'] == 'AWAITING_APPROVAL':
            row['awaiting_approval_count'] += 1
        if task['status'] == 'READY':
            row['ready_count'] += 1
        if task['status'] == 'COMPLETED':
            row['completed_count'] += 1
        row['receipt_count'] += len(receipts_state['by_task'].get(task['id'], []))
    return {'count': len(grouped), 'agents': sorted(grouped.values(), key=lambda row: row['agent'])}


def _agent_group_key(value: Any) -> str:
    """Case-insensitive slot grouping key (A5: card execution_agent values are free text)."""
    token = str(value or '').strip()
    return token.casefold() if token else 'unassigned'


def pick_current_task(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Q5 rule: prefer the newest executing-lane card with a non-empty status; never a stale .promoted shadow."""
    live = [row for row in rows if 'promoted' not in (row.get('path') or '')]
    executing = [row for row in live if '/executing/' in (row.get('path') or '') and str(row.get('status') or '').strip()]
    pool = executing or live
    return pool[0] if pool else None


def build_agent_slots(tasks_state: dict[str, Any], receipts_state: dict[str, Any], runtime_state: dict[str, Any]) -> dict[str, Any]:
    future_adapter_context = build_future_adapter_context(load_json(AGENT_SLOT_SCHEMA_CONTRACT))
    slot_specs = [
        {
            'slot_id': 'perplexity',
            'agent_key': 'Perplexity',
            'capabilities': [
                {'name': 'planning', 'status': 'available', 'detail': 'Can plan control-plane evolution and define bounded task scope; spec-only after the 2026-09-27 role realignment.'},
                {'name': 'validation', 'status': 'available', 'detail': 'Can review contracts, acceptance criteria and completion evidence; holds no execution grant.'},
            ],
        },
        {
            'slot_id': 'hermes',
            'agent_key': 'Hermes',
            'capabilities': [
                {'name': 'restricted_step_bridge', 'status': 'available', 'detail': 'Can perform tightly bounded environment or file actions when explicitly delegated.'},
                {'name': 'desktop_runtime_support', 'status': 'available', 'detail': 'Can help validate native desktop launcher constraints when direct execution is blocked.'},
            ],
        },
        {
            'slot_id': 'pi_agent',
            'agent_key': 'Pi Agent',
            'capabilities': [
                {'name': 'investment_context_bridge', 'status': 'planned', 'detail': 'Reserved bridge placeholder pending authority-backed investment workspace linkage.'},
            ],
            'future_adapter_context': future_adapter_context,
        },
        {
            'slot_id': 'cursor',
            'agent_key': 'Cursor',
            'capabilities': [
                {'name': 'editor_context', 'status': 'available', 'detail': 'Designated executor of authorized bounded control-plane changes inside the Class-B envelope (2026-09-27 role realignment).'},
            ],
            'future_adapter_context': future_adapter_context,
        },
        {
            'slot_id': 'workbuddy',
            'agent_key': 'WorkBuddy',
            'capabilities': [
                {'name': 'ops_context', 'status': 'planned', 'detail': 'Reserved ops-context placeholder pending authority-backed auxiliary exposure.'},
            ],
            'future_adapter_context': future_adapter_context,
        },
    ]
    grouped_tasks: dict[str, list[dict[str, Any]]] = {}
    grouped_receipts: dict[str, list[dict[str, Any]]] = {}
    for task in tasks_state['items']:
        grouped_tasks.setdefault(_agent_group_key(task['execution_agent']), []).append(task)
    for task_id, task_receipts in receipts_state['by_task'].items():
        task = next((item for item in tasks_state['items'] if item['id'] == task_id), None)
        grouped_receipts.setdefault(_agent_group_key((task or {}).get('execution_agent')), []).extend(task_receipts)

    def sort_tasks(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(rows, key=lambda row: ((row.get('updated_at') or ''), row.get('id') or ''), reverse=True)

    contract = load_agent_slot_schema_contract()
    contract_errors = assert_slot_profiles_contract(contract)
    slots: list[dict[str, Any]] = []
    for raw_spec in slot_specs:
        spec = apply_slot_profile(raw_spec, contract)
        agent_tasks = sort_tasks(grouped_tasks.get(_agent_group_key(spec['agent_key']), []))
        current = pick_current_task(agent_tasks)
        if agent_tasks:
            if any(task['status'] == 'ACTIVE' for task in agent_tasks):
                status = 'active'
                status_reason = 'Owns at least one active authority-backed control-plane task.'
            elif any(task['status'] == 'AWAITING_APPROVAL' for task in agent_tasks):
                status = 'waiting'
                status_reason = 'Has authority-backed work waiting on approval or external decision.'
            elif any(task['status'] == 'READY' for task in agent_tasks):
                status = 'idle'
                status_reason = 'Has ready work available without an active execution lane yet.'
            else:
                status = 'idle'
                status_reason = 'Tracked in authority files without active execution pressure.'
        else:
            status = spec.get('default_empty_status', 'idle')
            status_reason = spec.get('default_empty_reason', 'No current authority-backed task is assigned to this slot.')

        current_task = None
        if current:
            current_task = {
                'task_id': current['id'],
                'title': current['title'],
                'status': current['status'],
                'task_mode': current['task_mode'],
                'path': current['path'],
            }

        slot_receipts = grouped_receipts.get(_agent_group_key(spec['agent_key']), [])
        updated_at_candidates = [row.get('updated_at') for row in agent_tasks if row.get('updated_at')] + [
            row.get('updated_at') for row in slot_receipts if row.get('updated_at')
        ]
        updated_at = sorted(updated_at_candidates, reverse=True)[0] if updated_at_candidates else now_iso()
        slot = {
            'slot_id': spec['slot_id'],
            'agent_key': spec['agent_key'],
            'display_name': spec['display_name'],
            'role': spec['role'],
            'status': status,
            'status_reason': status_reason,
            'current_task': current_task,
            'handoff': dict(spec['default_handoff']),
            'capabilities': spec['capabilities'],
            'evidence': {
                'receipt_count': len(slot_receipts),
                'recent_receipts': [row['path'] for row in sorted(slot_receipts, key=lambda row: row.get('updated_at') or '', reverse=True)[:5]],
                'related_runtime_artifacts': [
                    str(STATE_JSON.relative_to(ROOT)),
                    str(STATIC_HTML.relative_to(ROOT)),
                ] if spec['slot_id'] == 'perplexity' else [],
            },
            'inspector': {
                'summary': spec['summary'],
                'highlights': spec['highlights'],
                'labels': spec['labels'],
            },
            'updated_at': updated_at,
        }
        normalized_slot = normalize_agent_slot(slot, contract, generated_at=updated_at)
        validation_errors = list(contract_errors) + validate_agent_slot_minimal(normalized_slot, contract)
        if validation_errors and normalized_slot.get('status') not in {'unavailable', 'unknown'}:
            normalized_slot['status'] = 'degraded'
            normalized_slot['status_reason'] = safe_text(normalized_slot.get('status_reason')) + ' | normalization issues: ' + '; '.join(validation_errors)
        normalized_slot['validation_errors'] = validation_errors
        slots.append(normalized_slot)

    slot_validation = build_agent_slot_validation_summary(slots, contract)
    return {
        'count': len(slots),
        'generated_at': now_iso(),
        'slots': slots,
        'validation': slot_validation,
        'schema_source': str((RUNTIME / 'POLARIS_AGENT_SLOT_SCHEMA_V1C.md').relative_to(ROOT)),
        'schema_contract_path': str(AGENT_SLOT_SCHEMA_CONTRACT.relative_to(ROOT)) if AGENT_SLOT_SCHEMA_CONTRACT.exists() else str(AGENT_SLOT_SCHEMA_CONTRACT),
        'schema_id': contract.get('schema_id', 'polaris.agent_slot.unknown'),
        'contract_validation_errors': contract_errors,
        'runtime_artifact_count': runtime_state['count'],
    }


def probe_bind(host: str, port: int) -> CapabilityCheck:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))
        return CapabilityCheck('localhost_bind', 'ok', f'Local HTTP bind available on {host}:{port}.')
    except OSError as exc:
        return CapabilityCheck('localhost_bind', 'warn', f'Local HTTP bind unavailable on {host}:{port}: {exc}.')
    finally:
        try:
            sock.close()
        except OSError:
            pass


def environment_capabilities() -> list[CapabilityCheck]:
    desktop_entry = RUNTIME / 'polaris_desktop.py'
    return [
        CapabilityCheck('static_html', 'ok' if STATIC_HTML.exists() else 'warn', 'Static artifact present.' if STATIC_HTML.exists() else 'Static artifact not generated yet.'),
        CapabilityCheck('state_json', 'ok' if STATE_JSON.exists() else 'warn', 'Derived state file present.' if STATE_JSON.exists() else 'Derived state file not generated yet.'),
        CapabilityCheck('desktop_entry', 'ok' if desktop_entry.exists() else 'error', 'Desktop launcher available.' if desktop_entry.exists() else 'Desktop launcher missing.'),
        probe_bind(DEFAULT_HOST, DEFAULT_PORT),
    ]


def build_health(state: dict[str, Any]) -> dict[str, Any]:
    tasks_state = state['tasks']
    receipts_state = state['receipts']
    runtime_state = state['runtime']
    capabilities = environment_capabilities()
    alerts: list[dict[str, str]] = []
    failed = tasks_state['status_counts'].get('FAILED', 0)
    blocked = tasks_state['status_counts'].get('BLOCKED', 0)
    awaiting = tasks_state['status_counts'].get('AWAITING_APPROVAL', 0)
    if failed:
        alerts.append({'severity': 'error', 'message': f'{failed} failed task(s) require review.'})
    if blocked:
        alerts.append({'severity': 'warn', 'message': f'{blocked} blocked task(s) are waiting on blockers.'})
    if awaiting:
        alerts.append({'severity': 'warn', 'message': f'{awaiting} task(s) are awaiting approval.'})
    bind_cap = next((cap for cap in capabilities if cap.name == 'localhost_bind'), None)
    if bind_cap and bind_cap.status != 'ok':
        alerts.append({'severity': 'info', 'message': 'HTTP bind is unavailable; static desktop mode remains supported.'})
    if any(alert['severity'] == 'error' for alert in alerts):
        overall = 'error'
        summary = 'At least one failed task requires attention.'
    elif failed or blocked:
        overall = 'degraded'
        summary = 'Polaris remains usable in local-static-first mode with advisory warnings.'
    else:
        overall = 'healthy'
        summary = 'Polaris is healthy in local-static-first mode; advisory notices do not block static use.'
    static_html = {
        'path': str(STATIC_HTML.relative_to(ROOT)),
        'present': STATIC_HTML.exists(),
        'updated_at': iso_from_ts(STATIC_HTML.stat().st_mtime) if STATIC_HTML.exists() else None,
    }
    state_json = {
        'path': str(STATE_JSON.relative_to(ROOT)),
        'present': STATE_JSON.exists(),
        'updated_at': iso_from_ts(STATE_JSON.stat().st_mtime) if STATE_JSON.exists() else None,
    }
    return {
        'generated_at': now_iso(),
        'mode': LOCAL_MODE,
        'overall_status': overall,
        'summary': summary,
        'health_class': HEALTH_STATUS_CLASS.get(overall, 'warn'),
        'desktop_entry': {'path': str((RUNTIME / 'polaris_desktop.py').relative_to(ROOT)), 'present': (RUNTIME / 'polaris_desktop.py').exists()},
        'static_html': static_html,
        'derived_state': state_json,
        'validation_report': {
            'path': str(VALIDATION_REPORT_JSON.relative_to(ROOT)),
            'overall_status': 'pending',
            'failure_count': 0,
            'summary': 'Validation report will be attached during artifact rebuild.',
        },
        'task_counts': tasks_state['status_counts'],
        'receipt_count': receipts_state['count'],
        'runtime_file_count': runtime_state['count'],
        'capabilities': [cap.to_dict() for cap in capabilities],
        'alerts': alerts,
        'notes': [
            'Static HTML and derived JSON are primary local deliverables.',
            'Unavailable localhost bind does not make the dashboard unhealthy when static rendering works.',
            'Task state remains authority-file-backed and rebuildable.',
        ],
    }


def build_state() -> dict[str, Any]:
    tasks_state = scan_tasks()
    receipts_state = scan_receipts()
    runtime_state = scan_runtime()
    agent_slots = build_agent_slots(tasks_state, receipts_state, runtime_state)
    runtime_data_surfaces = scan_runtime_data_surfaces(runtime_state)
    investment_workspace = build_investment_workspace_summary()
    state = {
        'generated_at': now_iso(),
        'mode': LOCAL_MODE,
        'title': TITLE,
        'overview': {
            'task_count': tasks_state['count'],
            'receipt_count': receipts_state['count'],
            'runtime_file_count': runtime_state['count'],
            'awaiting_approval_count': tasks_state['status_counts'].get('AWAITING_APPROVAL', 0),
            'active_count': tasks_state['status_counts'].get('ACTIVE', 0),
            'ready_count': tasks_state['status_counts'].get('READY', 0),
            'completed_count': tasks_state['status_counts'].get('COMPLETED', 0),
            'blocked_count': tasks_state['status_counts'].get('BLOCKED', 0),
            'failed_count': tasks_state['status_counts'].get('FAILED', 0),
        },
        'tasks': tasks_state,
        'receipts': {
            'count': receipts_state['count'],
            'recent_items': receipts_state['items'][:20],
            'by_task_counts': {key: len(value) for key, value in receipts_state['by_task'].items()},
        },
        'runtime': {'count': runtime_state['count'], 'recent_files': runtime_state['recent_files']},
        'task_board': task_board(tasks_state, receipts_state),
        'agent_activity': agent_activity(tasks_state, receipts_state),
        'agent_slots': agent_slots,
        'source_coverage': runtime_data_surfaces['source_coverage'],
        'data_freshness': runtime_data_surfaces['data_freshness'],
        'runtime_data_surfaces': runtime_data_surfaces,
        'investment_workspace': investment_workspace,
    }
    state['health'] = build_health({'tasks': tasks_state, 'receipts': receipts_state, 'runtime': runtime_state})
    return state


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def dump_json_text(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + '\n'


def validate_build_artifacts(state: dict[str, Any], health: dict[str, Any], html: str) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add_check(check_id: str, severity: str, passed: bool, message: str, evidence: str | None = None, remediation: str | None = None) -> None:
        checks.append({
            'id': check_id,
            'severity': severity,
            'status': 'pass' if passed else 'fail',
            'message': message,
            'evidence_path': evidence,
            'remediation': remediation,
        })

    future_adapter_errors = validate_future_adapter_schema_awareness(state)
    add_check(
        'future_adapter_schema_awareness',
        'error',
        not future_adapter_errors,
        'Future adapter slots preserve schema source, inventory source, metadata scope, and schema-aware labels.' if not future_adapter_errors else '; '.join(future_adapter_errors),
        str(AGENT_SLOT_SCHEMA_CONTRACT.relative_to(ROOT)) if AGENT_SLOT_SCHEMA_CONTRACT.exists() else str(AGENT_SLOT_SCHEMA_CONTRACT),
        'Restore schema-aware slot summary/handoff/capability details before publishing artifacts.',
    )
    add_check(
        'health_payload_integrity',
        'error',
        isinstance(health, dict) and health.get('overall_status') is not None,
        'Health payload includes overall_status.' if isinstance(health, dict) and health.get('overall_status') is not None else 'health payload missing overall_status',
        str(HEALTH_JSON.relative_to(ROOT)),
        'Ensure build_health returns a complete health payload before staging artifacts.',
    )
    add_check(
        'state_health_match',
        'error',
        state.get('health') == health,
        'state.health matches staged health payload.' if state.get('health') == health else 'state.health does not match staged health payload',
        str(STATE_JSON.relative_to(ROOT)),
        'Rebuild state and health from the same in-memory payload before publish.',
    )
    unreplaced_tokens = [
        '__TITLE__','__PRIMARY_ALERT__','__GENERATED_AT__','__HEALTH_CLASS__','__HEALTH_STATUS__','__MODE__','__TASK_COUNT__','__AWAITING_APPROVAL_COUNT__','__RECEIPT_COUNT__','__RUNTIME_FILE_COUNT__','__ALERTS_HTML__','__APPROVAL_HTML__','__BLOCKER_HTML__','__RECENT_TASK_HTML__','__RECEIPT_HIGHLIGHT_HTML__','__RUNTIME_FOCUS_HTML__','__LANE_BLOCKS__','__TASK_TABLE__','__SLOT_CARDS_HTML__','__FOCUSED_SLOT_STATUS_CLASS__','__FOCUSED_SLOT_STATUS__','__FOCUSED_SLOT_NAME__','__FOCUSED_SLOT_ROLE__','__FOCUSED_SLOT_REASON__','__FOCUSED_SLOT_TASK__','__FOCUSED_SLOT_HANDOFF__','__FOCUSED_CAPABILITY_HTML__','__SLOT_VALIDATION_HTML__','__INVESTMENT_WORKSPACE_HTML__','__FOCUSED_RECEIPTS_HTML__','__FOCUSED_ARTIFACTS_HTML__','__SOURCE_COVERAGE_HTML__','__DATA_FRESHNESS_HTML__','__SLOT_DATA_JSON__',
    ]
    dangling_tokens = [token for token in unreplaced_tokens if token in html]
    add_check(
        'static_html_template_resolution',
        'error',
        not dangling_tokens,
        'Static HTML has no unreplaced server-side template tokens.' if not dangling_tokens else 'static HTML still contains unreplaced template tokens: ' + ', '.join(dangling_tokens),
        str(STATIC_HTML.relative_to(ROOT)),
        'Replace or remove dangling template tokens before publish.',
    )
    required_html_tokens = ['Investment workspace', 'Authority boundary', 'schema-aware', 'Source coverage', 'Data freshness']
    missing_html_tokens = [token for token in required_html_tokens if token not in html]
    add_check(
        'static_html_required_panels',
        'error',
        not missing_html_tokens,
        'Static HTML contains required dashboard panels and governance cues.' if not missing_html_tokens else 'static HTML missing required token(s): ' + ', '.join(missing_html_tokens),
        str(STATIC_HTML.relative_to(ROOT)),
        'Restore the missing panel or governance cue in render_html before publish.',
    )
    workspace = state.get('investment_workspace') if isinstance(state.get('investment_workspace'), dict) else {}
    add_check(
        'investment_workspace_status',
        'error',
        safe_text(workspace.get('status'), '') == 'authority_guarded',
        'investment_workspace remains authority_guarded.' if safe_text(workspace.get('status'), '') == 'authority_guarded' else 'investment_workspace status must remain authority_guarded',
        str(RUNTIME_DATA_SURFACE_INVENTORY.relative_to(ROOT)) if RUNTIME_DATA_SURFACE_INVENTORY.exists() else str(RUNTIME_DATA_SURFACE_INVENTORY),
        'Restore authority-aware read-only boundary if investment workspace status drifts.',
    )
    blocked_count = workspace.get('blocked_source_count', 0)
    try:
        blocked_count = int(blocked_count)
    except Exception:
        blocked_count = 0
    add_check(
        'investment_workspace_blocklist',
        'error',
        blocked_count > 0,
        f'investment_workspace blocked_source_count={blocked_count}.' if blocked_count > 0 else 'investment_workspace blocked_source_count must stay positive',
        str(RUNTIME_DATA_SURFACE_INVENTORY.relative_to(ROOT)) if RUNTIME_DATA_SURFACE_INVENTORY.exists() else str(RUNTIME_DATA_SURFACE_INVENTORY),
        'Keep deny-by-default investment sources visible in the blocklist summary.',
    )
    overall_status = 'pass' if not any(check['status'] == 'fail' and check['severity'] == 'error' for check in checks) else 'fail'
    summary = 'All artifact validation checks passed.' if overall_status == 'pass' else 'Artifact validation failed; publish remains blocked until failing checks are resolved.'
    return {
        'generated_at': now_iso(),
        'overall_status': overall_status,
        'summary': summary,
        'check_count': len(checks),
        'failure_count': sum(1 for check in checks if check['status'] == 'fail'),
        'checks': checks,
    }


def attach_validation_signals(state: dict[str, Any], validation_report: dict[str, Any]) -> None:
    state['validation_report'] = validation_report
    validation_failures = [check for check in validation_report.get('checks', []) if check.get('status') == 'fail']
    validation_alert = None
    if validation_failures:
        first_failure = validation_failures[0]
        validation_alert = {
            'severity': 'error',
            'message': f"Publish blocked by validation: {safe_text(first_failure.get('id'), 'unknown-check')} — {safe_text(first_failure.get('message'), 'validation failure')}",
            'check_id': safe_text(first_failure.get('id'), 'unknown-check'),
            'evidence_path': safe_text(first_failure.get('evidence_path'), 'no-evidence'),
        }
    existing_alerts = [
        alert for alert in state['health'].get('alerts', [])
        if not str(alert.get('message', '')).startswith('Publish blocked by validation:')
    ]
    state['health']['alerts'] = [validation_alert, *existing_alerts] if validation_alert else existing_alerts
    state['health']['validation_report'] = {
        'path': str(VALIDATION_REPORT_JSON.relative_to(ROOT)),
        'overall_status': validation_report['overall_status'],
        'failure_count': validation_report['failure_count'],
        'summary': validation_report['summary'],
    }


def stage_artifact_text(path: Path, content: str, suffix: str) -> Path:
    tmp_name = f'.{path.name}.{suffix}.tmp'
    tmp_path = path.with_name(tmp_name)
    tmp_path.write_text(content, encoding='utf-8')
    return tmp_path


def stage_build_artifacts(state: dict[str, Any], health: dict[str, Any], html: str) -> dict[str, Path]:
    suffix = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(4)}"
    staged = {
        'state': stage_artifact_text(STATE_JSON, dump_json_text(state), suffix),
        'health': stage_artifact_text(HEALTH_JSON, dump_json_text(health), suffix),
        'html': stage_artifact_text(STATIC_HTML, html, suffix),
        'validation_report': stage_artifact_text(VALIDATION_REPORT_JSON, dump_json_text(state.get('validation_report', {})), suffix),
    }
    json.loads(staged['state'].read_text(encoding='utf-8'))
    json.loads(staged['health'].read_text(encoding='utf-8'))
    if 'Investment workspace' not in staged['html'].read_text(encoding='utf-8'):
        raise RuntimeError('staged HTML missing Investment workspace panel')
    return staged


def cleanup_staged_artifacts(staged: dict[str, Path]) -> None:
    for path in staged.values():
        try:
            if path.exists():
                path.unlink()
        except FileNotFoundError:
            pass


# Rebuild stamps describe *when* a build ran, not what it produced. They are excluded from the
# publish equivalence check so that rebuilding unchanged inputs does not rewrite the artifacts.
# Everything else — including every timestamp derived from the data — stays inside the comparison,
# so a genuine change can never be skipped.
ARTIFACT_VOLATILE_KEYS = ('generated_at',)


def deterministic_artifact_text(path: Path, kind: str) -> str | None:
    """Artifact content with rebuild-stamp noise removed, for publish equivalence checks."""
    try:
        text = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        return None
    if kind == 'html':
        # The HTML embeds real file mtimes as content, so it is compared byte-for-byte: normalising
        # timestamps here could mask a genuine change.
        return text
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return text
    if isinstance(payload, dict):
        for key in ARTIFACT_VOLATILE_KEYS:
            payload.pop(key, None)
    return dump_json_text(payload)


def publish_staged_artifacts(staged: dict[str, Path]) -> dict[str, bool]:
    """Atomically publish each staged artifact, dropping any that is equivalent to what is on disk.

    Returns a per-kind flag saying whether the artifact was actually replaced. A skipped artifact
    keeps its bytes and mtime, so a rebuild over unchanged inputs leaves the working tree — and the
    git index — untouched instead of showing up as spurious churn.
    """
    published: dict[str, bool] = {}
    for kind, staged_path in staged.items():
        target = artifact_paths()[kind]
        if deterministic_artifact_text(staged_path, kind) == deterministic_artifact_text(target, kind):
            staged_path.unlink(missing_ok=True)
            published[kind] = False
            continue
        staged_path.replace(target)
        published[kind] = True
    return published


def status_class(value: str | None) -> str:
    token = str(value or '').upper()
    if token in {'ACTIVE', 'READY', 'COMPLETED', 'HEALTHY', 'OK'}:
        return 'ok'
    if token in {'FAILED', 'ERROR', 'BAD'}:
        return 'bad'
    if token == 'LEGACY_READONLY':
        # A-1a: legacy ``running`` is a read-only fact, never "currently active".
        return 'warn'
    return 'warn'


def render_badges(status_counts: dict[str, int]) -> str:
    order = ['ACTIVE', 'READY', 'AWAITING_APPROVAL', 'COMPLETED', 'BLOCKED', 'FAILED', 'ARCHIVED', 'PENDING', 'LEGACY_READONLY']
    chunks = []
    for key in order:
        if key in status_counts:
            chunks.append(f'<span class="badge {status_class(key)}">{escape(key)} {status_counts[key]}</span>')
    return ''.join(chunks) or '<span class="badge">No data</span>'


def render_table_rows(items: list[dict[str, Any]], keys: list[str]) -> str:
    if not items:
        return '<tr><td colspan="{}">No items</td></tr>'.format(len(keys))
    rows = []
    for item in items:
        cols = []
        for key in keys:
            value = item.get(key, '')
            if isinstance(value, list):
                value = ', '.join(str(v) for v in value)
            cols.append(f'<td>{escape(str(value))}</td>')
        rows.append('<tr>' + ''.join(cols) + '</tr>')
    return ''.join(rows)


def render_slot_inspector(slot: dict[str, Any] | None) -> dict[str, str]:
    focused_capability_html = ''.join(
        "<article class='list-row'><div><h4>{name}</h4><p>{detail}</p></div><span class='pill {klass}'>{status}</span></article>".format(
            name=escape(cap.get('name', 'unknown-capability')),
            detail=escape(safe_text(cap.get('detail'), 'No detail')),
            klass=status_class(cap.get('status')),
            status=escape(safe_text(cap.get('status'), 'unknown')),
        )
        for cap in ((slot or {}).get('capabilities') or [])
    ) or "<article class='list-row'><div><h4>No capabilities</h4><p>No focused slot capability data.</p></div></article>"
    focused_receipts_html = ''.join(
        "<article class='list-row'><div><h4>{name}</h4><p>{path}</p></div></article>".format(
            name=escape(Path(receipt).name),
            path=escape(receipt),
        )
        for receipt in ((slot or {}).get('evidence') or {}).get('recent_receipts', [])
    ) or "<article class='list-row'><div><h4>No receipts</h4><p>No recent evidence artifacts linked to the focused slot.</p></div></article>"
    focused_runtime_artifacts_html = ''.join(
        "<article class='list-row'><div><h4>{name}</h4><p>{path}</p></div></article>".format(
            name=escape(Path(artifact).name),
            path=escape(artifact),
        )
        for artifact in ((slot or {}).get('evidence') or {}).get('related_runtime_artifacts', [])
    ) or "<article class='list-row'><div><h4>No runtime artifacts</h4><p>No related runtime artifacts attached to the focused slot.</p></div></article>"
    labels = ''.join(
        f'<span class="pill">{escape(str(label))}</span>'
        for label in ((slot or {}).get('inspector') or {}).get('labels', [])
    ) or '<span class="pill">No labels</span>'
    return {
        'name': escape(safe_text((slot or {}).get('display_name'), 'Unknown slot')),
        'role': escape(safe_text((slot or {}).get('role'), 'unknown')),
        'status': escape(safe_text((slot or {}).get('status'), 'unknown')),
        'status_class': status_class((slot or {}).get('status')),
        'summary': escape(safe_text(((slot or {}).get('inspector') or {}).get('summary'), 'No summary available.')),
        'task_id': escape(safe_text(((slot or {}).get('current_task') or {}).get('task_id'), 'none')),
        'handoff_state': escape(safe_text(((slot or {}).get('handoff') or {}).get('state'), 'none')),
        'receipt_count': str(((slot or {}).get('evidence') or {}).get('receipt_count', 0)),
        'updated_at': escape(safe_text((slot or {}).get('updated_at'), 'unknown-time')),
        'labels': labels,
        'capabilities_html': focused_capability_html,
        'receipts_html': focused_receipts_html,
        'runtime_artifacts_html': focused_runtime_artifacts_html,
    }


def render_html(state: dict[str, Any]) -> str:
    slot_validation = state.get('agent_slots', {}).get('validation', {}) if isinstance(state.get('agent_slots'), dict) else {}
    slot_validation_issues = slot_validation.get('slot_issues', []) if isinstance(slot_validation, dict) else []
    slot_validation_html = ''.join(
        "<article class='list-row'><div><h4>{slot_id}</h4><p>{summary}</p><div class='micro'>Degraded: {degraded}</div></div><span class='pill {klass}'>{status}</span></article>".format(
            slot_id=escape(safe_text(item.get('slot_id'), 'unknown-slot')),
            summary=escape(safe_text(item.get('summary'), 'No slot validation summary recorded.')),
            degraded=escape(', '.join(item.get('degraded_fields', [])) or 'none'),
            klass=status_class('warn' if slot_validation.get('status') == 'needs_review' else 'ok'),
            status=escape(safe_text(slot_validation.get('status'), 'unknown')),
        )
        for item in slot_validation_issues[:6]
    ) or "<article class='list-row'><div><h4>{status}</h4><p>{summary}</p><div class='micro'>Required fields: {fields}</div></div><span class='pill {klass}'>{status}</span></article>".format(
        status=escape(safe_text(slot_validation.get('status'), 'ok')),
        summary=escape(safe_text(slot_validation.get('summary'), 'No slot validation summary recorded.')),
        fields=escape(', '.join(slot_validation.get('required_fields', [])) or 'none'),
        klass=status_class('warn' if slot_validation.get('status') == 'needs_review' else 'ok'),
    )
    overview = state['overview']
    health = state['health']
    task_rows = state['tasks']['items'][:24]
    receipt_rows = state['receipts']['recent_items'][:16]
    runtime_rows = state['runtime']['recent_files'][:16]
    slot_rows = state['agent_slots']['slots']
    focused_slot = next((slot for slot in slot_rows if slot.get('slot_id') == 'perplexity'), slot_rows[0] if slot_rows else None)
    focused_slot_view = render_slot_inspector(focused_slot)
    slot_data_json = escape(json.dumps(slot_rows, ensure_ascii=False))
    lane_order = state['task_board']['lane_order']
    lanes = state['task_board']['lanes']
    primary_alert = health['alerts'][0]['message'] if health['alerts'] else 'No active alerts.'
    validation_report = state.get('validation_report', {})
    approval_tasks = [item for item in state['tasks']['items'] if item['status'] == 'awaiting_approval'][:5]
    recent_tasks = state['tasks']['items'][:5]
    blockers = [item for item in state['tasks']['items'] if item['status'] in {'blocked', 'failed'}][:5]
    top_receipts = receipt_rows[:5]
    runtime_focus = runtime_rows[:6]
    validation_rows = validation_report.get('checks', []) if isinstance(validation_report, dict) else []
    validation_report_html = ''.join(
        "<article class='list-row'><div><h4>{check_id}</h4><p>{message}</p><div class='micro'>{evidence}</div></div><span class='pill {klass}'>{status}</span></article>".format(
            check_id=escape(safe_text(item.get('id'), 'unknown-check')),
            message=escape(safe_text(item.get('message'), 'No validation message recorded.')),
            evidence=escape(safe_text(item.get('evidence_path'), 'no-evidence')),
            klass=status_class('ok' if item.get('status') == 'pass' else 'error'),
            status=escape(safe_text(item.get('status'), 'unknown')),
        )
        for item in validation_rows[:8]
    ) or "<article class='list-row'><div><h4>No validation report</h4><p>No machine-readable validation report is attached to this build.</p></div></article>"
    alerts_html = ''.join(
        '<div class="alert-row {klass}"><span class="pill {klass}">{sev}</span><span>{msg}</span></div>'.format(
            klass=status_class(alert['severity']),
            sev=escape(alert['severity'].upper()),
            msg=escape(alert['message']),
        )
        for alert in health['alerts']
    ) or '<div class="alert-row"><span class="pill">INFO</span><span>No active alerts.</span></div>'
    capability_html = ''.join(
        '<tr><td>{name}</td><td><span class="pill {klass}">{status}</span></td><td>{detail}</td></tr>'.format(
            name=escape(cap['name']),
            klass=status_class(cap['status']),
            status=escape(cap['status']),
            detail=escape(cap['detail']),
        )
        for cap in health['capabilities']
    )
    approval_html = ''.join(
        "<article class='queue-item'><div><h4>{task_id}</h4><p>{title}</p></div><span class='pill warn'>{mode}</span></article>".format(
            task_id=escape(safe_text(item.get('id'), 'unknown-task')),
            title=escape(safe_text(item.get('title'), 'Untitled task')),
            mode=escape(item['task_mode']),
        )
        for item in approval_tasks
    ) or "<article class='queue-item empty'><div><h4>No approval queue</h4><p>No tasks are waiting for controller approval.</p></div></article>"
    blocker_html = ''.join(
        "<article class='queue-item'><div><h4>{task_id}</h4><p>{title}</p></div><span class='pill bad'>{status}</span></article>".format(
            task_id=escape(safe_text(item.get('id'), 'unknown-task')),
            title=escape(safe_text(item.get('title'), 'Untitled task')),
            status=escape(safe_text(item.get('status'), 'unknown')),
        )
        for item in blockers
    ) or "<article class='queue-item empty'><div><h4>No blockers</h4><p>No blocked or failed tasks in the current state.</p></div></article>"
    recent_task_html = ''.join(
        "<article class='mini-card'><span class='pill {klass}'>{status}</span><h4>{task_id}</h4><p>{title}</p><div class='mini-meta'><span>{agent}</span><span>{receipts} receipts</span></div></article>".format(
            klass=status_class(item['status']),
            status=escape(item['status']),
            task_id=escape(item['id']),
            title=escape(item['title']),
            agent=escape(safe_text(item.get('execution_agent'), '—')),
            receipts=item.get('receipt_count', 0),
        )
        for item in recent_tasks
    )
    receipt_highlight_html = ''.join(
        "<article class='list-row'><div><h4>{name}</h4><p>{task_id}</p></div><span class='micro'>{updated}</span></article>".format(
            name=escape(display_name(item, 'unknown-receipt')),
            task_id=escape(safe_text(item.get('task_id'), 'unlinked-task')),
            updated=escape(safe_text(item.get('updated_at'), 'unknown-time')),
        )
        for item in top_receipts
    )
    runtime_focus_html = ''.join(
        "<article class='list-row'><div><h4>{name}</h4><p>{path}</p></div><span class='micro'>{updated}</span></article>".format(
            name=escape(display_name(item)),
            path=escape(safe_text(item.get('path') or item.get('relative_path'), 'unknown-path')),
            updated=escape(safe_text(item.get('updated_at'), 'unknown-time')),
        )
        for item in runtime_focus
    )
    data_freshness_html = ''.join(
        "<article class='list-row'><div><h4>{path}</h4><p>{policy}</p><div class='micro'>{updated}</div></div><span class='pill {klass}'>{status}</span></article>".format(
            path=escape(safe_text(item.get('path'), 'unknown-path')),
            policy=escape(safe_text(item.get('freshness_policy'), 'No freshness policy.')),
            updated=escape(safe_text(item.get('modified_at'), 'unknown-time')),
            klass=status_class('ok' if safe_text(item.get('freshness_status'), 'unknown') == 'available' else 'warn' if safe_text(item.get('freshness_status'), 'unknown') == 'present_without_timestamp' else 'bad'),
            status=escape(safe_text(item.get('freshness_status'), 'unknown')),
        )
        for item in state.get('data_freshness', [])[:8]
    ) or "<article class='list-row empty'><div><h4>No freshness data</h4><p>No allowlisted freshness sources are available.</p></div></article>"
    investment_workspace = state.get('investment_workspace', {})
    investment_workspace_html = ''.join([
        "<article class='list-row'><div><h4>{title}</h4><p>{detail}</p></div><span class='pill {klass}'>{status}</span></article>".format(
            title='Authority boundary',
            detail=escape(safe_text(investment_workspace.get('authority_boundary'), 'No authority boundary recorded.')),
            klass=status_class('warn'),
            status=escape(safe_text(investment_workspace.get('status'), 'unknown')),
        ),
        "<article class='list-row'><div><h4>{title}</h4><p>{detail}</p></div><span class='pill'>{count}</span></article>".format(
            title='Metadata-safe sources',
            detail=escape(safe_text(investment_workspace.get('inventory_path'), 'No inventory path recorded.')),
            count=escape(str(investment_workspace.get('allowed_metadata_source_count', 0))),
        ),
        "<article class='list-row'><div><h4>{title}</h4><p>{detail}</p></div><span class='pill bad'>{count}</span></article>".format(
            title='Blocked investment sources',
            detail=escape(' ; '.join(item.get('path', 'unknown-path') for item in investment_workspace.get('blocked_preview', [])[:3]) or 'No blocked sources recorded.'),
            count=escape(str(investment_workspace.get('blocked_source_count', 0))),
        ),
    ])
    source_coverage_html = ''.join(
        "<article class='list-row'><div><h4>{path}</h4><p>{authority}</p><div class='micro'>{rationale}</div></div><span class='pill {klass}'>{status}</span></article>".format(
            path=escape(safe_text(item.get('path'), 'unknown-path')),
            authority=escape(safe_text(item.get('authority'), 'unknown authority')),
            rationale=escape(safe_text(item.get('rationale'), 'No rationale recorded.')),
            klass=status_class('ok' if safe_text(item.get('status'), 'unknown') == 'covered' else 'bad'),
            status=escape(safe_text(item.get('status'), 'unknown')),
        )
        for item in state.get('source_coverage', [])[:8]
    ) or "<article class='list-row empty'><div><h4>No source coverage</h4><p>No allowlisted source coverage data is available.</p></div></article>"
    task_table = render_table_rows(task_rows, ['id', 'status', 'task_mode', 'execution_agent', 'receipt_count', 'path'])
    slot_cards_html = ''.join(
        """<button type='button' class='slot-card slot-button{selected}' data-slot-id='{slot_id}' aria-pressed='{pressed}' aria-label='Focus slot {name}'>
<div class='slot-card-top'><div><h4>{name}</h4><p class='slot-role'>{role}</p></div><span class='pill {klass}'>{status}</span></div>
<p class='slot-summary'>{reason}</p>
<div class='slot-meta'><span>Task {task_id}</span><span>Handoff {handoff}</span><span>Receipts {receipts}</span></div>
<div class='slot-labels'>{labels}</div>
</button>""".format(
            selected=' is-selected' if slot.get('slot_id') == (focused_slot or {}).get('slot_id') else '',
            slot_id=escape(slot['slot_id']),
            pressed='true' if slot.get('slot_id') == (focused_slot or {}).get('slot_id') else 'false',
            name=escape(slot['display_name']),
            role=escape(slot['role']),
            klass=status_class(slot['status']),
            status=escape(slot['status']),
            reason=escape(slot['status_reason']),
            task_id=escape(safe_text((slot.get('current_task') or {}).get('task_id'), 'none')),
            handoff=escape(safe_text((slot.get('handoff') or {}).get('state'), 'none')),
            receipts=slot.get('evidence', {}).get('receipt_count', 0),
            labels=''.join(f'<span class="pill">{escape(str(label))}</span>' for label in slot.get('inspector', {}).get('labels', [])),
        )
        for slot in slot_rows
    ) or "<article class='task-card empty'><p>No agent slots available.</p></article>"
    focused_capability_html = focused_slot_view['capabilities_html']
    focused_receipts_html = focused_slot_view['receipts_html']
    focused_runtime_artifacts_html = focused_slot_view['runtime_artifacts_html']
    focused_slot_name = focused_slot_view['name']
    focused_slot_role = focused_slot_view['role']
    focused_slot_status = focused_slot_view['status']
    focused_slot_status_class = focused_slot_view['status_class']
    focused_slot_reason = focused_slot_view['summary']
    focused_slot_task = focused_slot_view['task_id']
    focused_slot_handoff = focused_slot_view['handoff_state']
    receipt_table = render_table_rows(receipt_rows, ['task_id', 'name', 'updated_at', 'path'])
    runtime_table = render_table_rows(runtime_rows, ['name', 'updated_at', 'size', 'path'])
    lane_blocks = []
    for lane in lane_order:
        items = lanes.get(lane, [])[:6]
        cards = []
        for item in items:
            cards.append(
                """<article class='task-card'>
<div class='task-card-top'><span class='pill {klass}'>{status}</span><span class='micro'>{mode}</span></div>
<h4>{task_id}</h4>
<p>{title}</p>
<div class='task-meta'><span>Agent {agent}</span><span>Receipts {receipts}</span></div>
</article>""".format(
                    klass=status_class(item['status']),
                    status=escape(item['status']),
                    mode=escape(item['task_mode']),
                    task_id=escape(item['id']),
                    title=escape(item['title']),
                    agent=escape(item['execution_agent'] or '—'),
                    receipts=item.get('receipt_count', 0),
                )
            )
        if not cards:
            cards.append("<article class='task-card empty'><p>No items in this lane.</p></article>")
        lane_blocks.append(
            "<section class='lane'><div class='lane-head'><h4>{lane}</h4><span>{count}</span></div>{cards}</section>".format(
                lane=escape(lane),
                count=len(lanes.get(lane, [])),
                cards=''.join(cards),
            )
        )
    template = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#07111f;--surface:#0d1b2d;--surface-2:#10233a;--surface-3:#132a44;--line:#23415f;--text:#ecf3fb;--muted:#8fa8be;--green:#56d58d;--amber:#ffc857;--red:#ff7373;--blue:#77c8ff;--chip:#12263e;--shadow:0 18px 50px rgba(0,0,0,.28)}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;background:radial-gradient(circle at top,#0f2340 0,#07111f 42%,#050a13 100%);color:var(--text);font:15px/1.62 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
button,input,select{font:inherit}
.app{display:grid;grid-template-columns:260px minmax(0,1fr) 320px;min-height:100vh}
.sidebar{border-right:1px solid var(--line);background:rgba(8,18,31,.82);padding:24px 18px;display:flex;flex-direction:column;gap:18px;backdrop-filter:blur(18px)}
.brand h1{margin:0;font-size:22px}
.brand p{margin:8px 0 0;color:var(--muted);font-size:13px;line-height:1.55}
.nav{display:flex;flex-direction:column;gap:8px}
.nav a{text-decoration:none;color:var(--text);padding:14px 14px;border-radius:12px;border:1px solid transparent;background:transparent;font-size:14px;line-height:1.45}
.nav a.active,.nav a:hover{background:rgba(18,38,62,.82);border-color:var(--line)}
.nav small{display:block;color:var(--muted);margin-top:6px;font-size:12px;line-height:1.45}
.sidebar-foot{margin-top:auto;color:var(--muted);font-size:12px;line-height:1.5}
.main{display:flex;flex-direction:column;min-width:0}
.topbar{position:sticky;top:0;z-index:10;display:flex;justify-content:space-between;gap:16px;align-items:flex-start;padding:20px 24px;border-bottom:1px solid var(--line);background:rgba(7,17,31,.88);backdrop-filter:blur(16px)}
.topbar h2{margin:0 0 6px;font-size:30px;line-height:1.15}
.sub{color:var(--muted);font-size:14px;line-height:1.5;max-width:72ch}
.top-actions{display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end}
.pill{display:inline-flex;align-items:center;gap:8px;padding:7px 11px;border-radius:999px;background:var(--chip);border:1px solid var(--line);font-size:12px;line-height:1.2}
.ok{color:var(--green)}
.warn{color:var(--amber)}
.bad{color:var(--red)}
.content{padding:20px 24px 36px;display:grid;gap:18px}
.hero-grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:14px}
.panel{background:linear-gradient(180deg,rgba(16,35,58,.96),rgba(13,27,45,.96));border:1px solid var(--line);border-radius:18px;padding:18px;box-shadow:var(--shadow);min-width:0}
.span3{grid-column:span 3}
.span5{grid-column:span 5}
.span6{grid-column:span 6}
.span7{grid-column:span 7}
.span12{grid-column:span 12}
.kpi-label{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);line-height:1.4}
.kpi-value{font-size:38px;font-weight:800;line-height:1.05;margin-top:12px}
.kpi-note{font-size:13px;color:var(--muted);margin-top:10px;line-height:1.55}
.panel-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:12px}
.panel-head h3{margin:0;font-size:18px;line-height:1.25}
.panel-head p{margin:6px 0 0;color:var(--muted);font-size:13px;line-height:1.55;max-width:68ch}
.alert-stack{display:grid;gap:10px}
.alert-row{display:flex;gap:10px;align-items:flex-start;padding:13px 14px;border-radius:14px;background:rgba(18,38,62,.6);border:1px solid rgba(35,65,95,.85);line-height:1.55}
.sources{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.workspace-section{display:grid;gap:14px}
.queue-stack,.mini-grid,.list-stack{display:grid;gap:10px}
.queue-item,.list-row{display:flex;justify-content:space-between;gap:12px;align-items:flex-start;padding:13px 14px;border-radius:14px;background:rgba(18,38,62,.52);border:1px solid rgba(35,65,95,.72)}
.queue-item h4,.list-row h4,.mini-card h4{margin:0 0 5px;font-size:14px;line-height:1.35}
.queue-item p,.list-row p,.mini-card p{margin:0;color:var(--muted);font-size:13px;line-height:1.55}
.mini-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
.mini-card{padding:14px;border-radius:14px;background:rgba(18,38,62,.58);border:1px solid rgba(35,65,95,.78);display:grid;gap:10px}
.mini-meta{display:flex;justify-content:space-between;gap:8px;color:var(--muted);font-size:12px;line-height:1.45}
.stat-pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.stat-pair .panel{padding:14px}
.section-title{display:flex;justify-content:space-between;align-items:flex-end;gap:12px}
.section-title h3{margin:0;font-size:20px;line-height:1.2}
.section-title p{margin:6px 0 0;color:var(--muted);font-size:13px;line-height:1.55;max-width:68ch}
.lane-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}
.lane{background:rgba(11,23,38,.72);border:1px solid var(--line);border-radius:16px;padding:14px;display:flex;flex-direction:column;gap:12px;min-height:260px}
.lane-head{display:flex;justify-content:space-between;align-items:center}
.lane-head h4{margin:0;font-size:15px;line-height:1.3}
.task-card{padding:14px;border-radius:14px;background:rgba(18,38,62,.78);border:1px solid rgba(35,65,95,.92);display:grid;gap:9px}
.task-card.empty{opacity:.7}
.task-card-top{display:flex;justify-content:space-between;gap:8px;align-items:center}
.task-card h4{margin:0;font-size:14px;line-height:1.35;word-break:break-word}
.task-card p{margin:0;color:var(--muted);font-size:13px;line-height:1.55;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.task-meta{display:flex;justify-content:space-between;gap:8px;color:var(--muted);font-size:12px;line-height:1.45}
.slot-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.slot-button{text-align:left;cursor:pointer;font:inherit;color:inherit;width:100%}
.slot-button:hover{border-color:var(--blue);transform:translateY(-1px)}
.slot-button:focus-visible{outline:2px solid var(--blue);outline-offset:3px}
.slot-button.is-selected{border-color:var(--blue);box-shadow:0 0 0 1px rgba(119,200,255,.25),var(--shadow);background:rgba(18,38,62,.9)}
.slot-card{padding:15px;border-radius:15px;background:rgba(18,38,62,.72);border:1px solid rgba(35,65,95,.85);display:grid;gap:10px}
.slot-card-top{display:flex;justify-content:space-between;gap:10px;align-items:flex-start}
.slot-card h4{margin:0;font-size:15px;line-height:1.35}
.slot-role{margin:4px 0 0;color:var(--muted);font-size:12px;line-height:1.4;text-transform:uppercase;letter-spacing:.05em}
.slot-summary{margin:0;color:var(--muted);font-size:13px;line-height:1.55}
.slot-meta{display:flex;flex-wrap:wrap;gap:8px;color:var(--muted);font-size:12px;line-height:1.45}
.slot-labels{display:flex;flex-wrap:wrap;gap:8px}
.micro{font-size:12px;color:var(--muted);line-height:1.4}
table{width:100%;border-collapse:collapse}
th,td{padding:12px 10px;border-bottom:1px solid rgba(35,65,95,.75);text-align:left;vertical-align:top;font-size:13px;line-height:1.5}
th{font-size:12px;color:var(--muted);letter-spacing:.04em;text-transform:uppercase}
.inspector{border-left:1px solid var(--line);background:rgba(8,18,31,.82);padding:20px 18px;display:flex;flex-direction:column;gap:16px;backdrop-filter:blur(18px)}
.inspector h3{margin:0;font-size:20px;line-height:1.2}
.inspector-block{padding:15px 16px;border-radius:16px;background:rgba(18,38,62,.62);border:1px solid var(--line)}
.inspector-block h4{margin:0 0 8px;font-size:15px;line-height:1.35}
.inspector-block p,.inspector-block li{color:var(--muted);font-size:13px;line-height:1.6}
.inspector-block ul{margin:0;padding-left:18px}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;word-break:break-all;line-height:1.45}
@media(max-width:1440px){.app{grid-template-columns:220px minmax(0,1fr)}.inspector{display:none}.lane-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:980px){.app{grid-template-columns:1fr}.sidebar{border-right:none;border-bottom:1px solid var(--line)}.topbar{position:static;display:block}.top-actions{justify-content:flex-start;margin-top:12px}.hero-grid{grid-template-columns:1fr}.span3,.span5,.span6,.span7,.span12{grid-column:span 1}.lane-grid{grid-template-columns:1fr}.slot-grid{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="app">
  <aside class="sidebar">
    <div class="brand">
      <h1>Polaris Shell</h1>
      <p>v1-B Workspace Shell / static cockpit template</p>
    </div>
    <nav class="nav">
      <a href="#overview" class="active">Overview<small>Health, counts, alerts, recent movement</small></a>
      <a href="#task-board">Task Board<small>Status lanes, cards, receipts, authority paths</small></a>
      <a href="#agent-activity">Agent Activity<small>Role, assignment, evidence, hand-off slots</small></a>
      <a href="#runtime-operations">Runtime Operations<small>Capabilities, artifacts, environment diagnostics</small></a>
    </nav>
    <div class="sidebar-foot">Authority-file-backed. Local-first. Static desktop compatible.</div>
  </aside>
  <main class="main">
    <header class="topbar">
      <div>
        <h2>Workspace Shell</h2>
        <div class="sub">__PRIMARY_ALERT__ · generated __GENERATED_AT__ · static desktop shell optimized for controller readability.</div>
      </div>
      <div class="top-actions">
        <span class="pill __HEALTH_CLASS__">__HEALTH_STATUS__</span>
        <span class="pill">Mode __MODE__</span>
        <span class="pill">Tasks __TASK_COUNT__</span>
        <span class="pill">Receipts __RECEIPT_COUNT__</span>
      </div>
    </header>
    <div class="content">
      <section id="overview" class="workspace-section">
        <div class="section-title"><div><h3>Overview</h3><p>Global control-plane summary tuned for quick operator scanning and low-friction decision making.</p></div><span class="pill">System Overview</span></div>
        <div class="hero-grid">
          <div class="panel span3"><div class="kpi-label">Tasks</div><div class="kpi-value">__TASK_COUNT__</div><div class="kpi-note">Authority task cards</div></div>
          <div class="panel span3"><div class="kpi-label">Awaiting approval</div><div class="kpi-value">__AWAITING_APPROVAL_COUNT__</div><div class="kpi-note">Needs controller decision</div></div>
          <div class="panel span3"><div class="kpi-label">Receipts</div><div class="kpi-value">__RECEIPT_COUNT__</div><div class="kpi-note">Recorded artifacts</div></div>
          <div class="panel span3"><div class="kpi-label">Runtime files</div><div class="kpi-value">__RUNTIME_FILE_COUNT__</div><div class="kpi-note">Current runtime surface</div></div>
          <div class="panel span7"><div class="panel-head"><div><h3>Global alerts</h3><p>Warnings and informational notices that remain visible across the shell.</p></div><span class="pill">Controller attention</span></div><div class="alert-stack">__ALERTS_HTML__</div></div>
          <div class="panel span5"><div class="panel-head"><div><h3>Source hierarchy</h3><p>All sections are reconstructible from authority files and derived runtime artifacts.</p></div><span class="pill">Authority map</span></div><div class="sources"><span class="pill">Tasks → control_plane/tasks</span><span class="pill">Receipts → control_plane/receipts</span><span class="pill">Runtime → control_plane/runtime</span><span class="pill">State → polaris_dashboard.state.json</span><span class="pill">Health → polaris_dashboard.health.json</span></div></div>
          <div class="panel span6"><div class="panel-head"><div><h3>Approval queue</h3><p>Controller decisions surfaced as a first-class queue.</p></div><span class="pill warn">Queue</span></div><div class="queue-stack">__APPROVAL_HTML__</div></div>
          <div class="panel span6"><div class="panel-head"><div><h3>Blockers</h3><p>Blocked and failed tasks separated from healthy flow.</p></div><span class="pill bad">Risk</span></div><div class="queue-stack">__BLOCKER_HTML__</div></div>
          <div class="panel span12"><div class="panel-head"><div><h3>Recent movement</h3><p>Latest task, receipt, and runtime signals in one strip.</p></div><span class="pill">Freshness</span></div><div class="hero-grid"><div class="panel span5"><div class="panel-head"><div><h3>Recent tasks</h3><p>Newest task-card snapshots.</p></div></div><div class="mini-grid">__RECENT_TASK_HTML__</div></div><div class="panel span3"><div class="panel-head"><div><h3>Recent receipts</h3><p>Latest evidence artifacts.</p></div></div><div class="list-stack">__RECEIPT_HIGHLIGHT_HTML__</div></div><div class="panel span4"><div class="panel-head"><div><h3>Runtime focus</h3><p>Most recently touched runtime artifacts.</p></div></div><div class="list-stack">__RUNTIME_FOCUS_HTML__</div></div></div></div>
        </div>
      </section>
      <section id="task-board" class="workspace-section">
        <div class="section-title"><div><h3>Task Board</h3><p>Status lanes emphasize authorization, execution ownership, and evidence linkage without overloading the first read.</p></div><span class="pill">Control-plane lanes</span></div>
        <div class="lane-grid">__LANE_BLOCKS__</div>
        <div class="panel"><div class="panel-head"><div><h3>Task register</h3><p>Dense register view for secondary inspection after the lane-level scan.</p></div><span class="pill">Authority table</span></div><table><thead><tr><th>ID</th><th>Status</th><th>Mode</th><th>Agent</th><th>Receipts</th><th>Path</th></tr></thead><tbody>__TASK_TABLE__</tbody></table></div>
      </section>
      <section id="agent-activity" class="workspace-section">
        <div class="section-title"><div><h3>Agent Activity</h3><p>Execution ownership, evidence posture, and future pane contracts are surfaced without embedding live conversation UI yet.</p></div><span class="pill">v1-C ready shell</span></div>
        <div class="hero-grid">
          <div class="panel span7"><div class="panel-head"><div><h3>Agent slots</h3><p>Normalized pane contracts rendered directly from the v1-C agent_slots read model.</p></div><span class="pill">Pane roster</span></div><div class="slot-grid">__SLOT_CARDS_HTML__</div></div>
          <div class="panel span5"><div class="panel-head"><div><h3>Focused slot</h3><p>Interactive selection stays local to the shell and defaults to the primary controller slot on first render.</p></div><span class="pill">Inspector preview</span></div><div class="alert-stack"><div class="alert-row"><span id="focused-slot-status-pill" class="pill __FOCUSED_SLOT_STATUS_CLASS__">__FOCUSED_SLOT_STATUS__</span><span><strong id="focused-slot-name">__FOCUSED_SLOT_NAME__</strong> · <span id="focused-slot-role">__FOCUSED_SLOT_ROLE__</span> · <span id="focused-slot-reason">__FOCUSED_SLOT_REASON__</span></span></div><div class="alert-row"><span class="pill">Task</span><span id="focused-slot-task">__FOCUSED_SLOT_TASK__</span></div><div class="alert-row"><span class="pill">Handoff</span><span id="focused-slot-handoff">__FOCUSED_SLOT_HANDOFF__</span></div></div></div>
          <div class="panel span6"><div class="panel-head"><div><h3>Slot capabilities</h3><p>Descriptive capability posture for the currently focused agent pane.</p></div><span class="pill">Capabilities</span></div><div id="focused-slot-capabilities" class="list-stack">__FOCUSED_CAPABILITY_HTML__</div></div>
          <div class="panel span6"><div class="panel-head"><div><h3>Slot validation</h3><p>Minimal schema validation and safe degradation status for agent slot panes.</p></div><span class="pill">Validation</span></div><div class="list-stack">__SLOT_VALIDATION_HTML__</div></div>
          <div class="panel span6"><div class="panel-head"><div><h3>Investment workspace</h3><p>Authority-aware read-only summary for reserved investment linkage surfaces.</p></div><span class="pill warn">Guardrail</span></div><div class="list-stack">__INVESTMENT_WORKSPACE_HTML__</div></div>
          <div class="panel span3"><div class="panel-head"><div><h3>Slot receipts</h3><p>Recent evidence linked to the focused slot.</p></div><span class="pill">Evidence</span></div><div id="focused-slot-receipts" class="list-stack">__FOCUSED_RECEIPTS_HTML__</div></div>
          <div class="panel span3"><div class="panel-head"><div><h3>Runtime artifacts</h3><p>Derived runtime surfaces attached to the focused slot.</p></div><span class="pill">Artifacts</span></div><div id="focused-slot-runtime-artifacts" class="list-stack">__FOCUSED_RUNTIME_ARTIFACTS_HTML__</div></div>
        </div>
      </section>
      <section id="runtime-operations" class="workspace-section">
        <div class="section-title"><div><h3>Runtime Operations</h3><p>Capability, artifact, and desktop-entry signals are organized for fast diagnosis under the local-static-first model.</p></div><span class="pill">Diagnostics</span></div>
        <div class="hero-grid">
          <div class="panel span6"><div class="panel-head"><div><h3>Capability matrix</h3><p>Capabilities are shown explicitly so static success does not depend on localhost socket availability.</p></div><span class="pill">Runtime health</span></div><table><thead><tr><th>Capability</th><th>Status</th><th>Detail</th></tr></thead><tbody>__CAPABILITY_HTML__</tbody></table></div>
          <div class="panel span6"><div class="panel-head"><div><h3>Recent artifacts</h3><p>Evidence artifacts stay visible, but summarized for easier desktop reading.</p></div><span class="pill">Artifacts</span></div><table><thead><tr><th>Task</th><th>Name</th><th>Updated</th><th>Path</th></tr></thead><tbody>__RECEIPT_TABLE__</tbody></table></div>
          <div class="panel span6"><div class="panel-head"><div><h3>Data freshness</h3><p>Allowlisted dashboard sources with last-modified freshness signals.</p></div><span class="pill">Freshness</span></div><div class="list-stack">__DATA_FRESHNESS_HTML__</div></div>
          <div class="panel span6"><div class="panel-head"><div><h3>Source coverage</h3><p>Authority-reviewed sources that are currently available to the static dashboard.</p></div><span class="pill">Coverage</span></div><div class="list-stack">__SOURCE_COVERAGE_HTML__</div></div>
          <div class="panel span6"><div class="panel-head"><div><h3>Validation report</h3><p>Machine-readable publish gate results for atomic artifact release.</p></div><span class="pill">Validation</span></div><div class="list-stack">__VALIDATION_REPORT_HTML__</div></div>
          <div class="panel span6"><div class="panel-head"><div><h3>Runtime file movement</h3><p>Derived state and runtime surfaces that back the static desktop control panel.</p></div><span class="pill">Runtime files</span></div><table><thead><tr><th>Name</th><th>Updated</th><th>Size</th><th>Path</th></tr></thead><tbody>__RUNTIME_TABLE__</tbody></table></div>
          <div class="panel span12"><div class="panel-head"><div><h3>Operational posture</h3><p>Local-static-first means the shell remains valid even when some runtime capabilities degrade.</p></div><span class="pill">Policy</span></div><div class="hero-grid"><div class="panel span3"><div class="kpi-label">Desktop entry</div><div class="kpi-note">pywebview / static HTML path remains a first-class delivery channel.</div></div><div class="panel span3"><div class="kpi-label">Bind capability</div><div class="kpi-note">Socket bind status is diagnostic, not the sole success condition.</div></div><div class="panel span3"><div class="kpi-label">Derived artifacts</div><div class="kpi-note">state.json and health.json are rebuildable outputs, never authority sources.</div></div><div class="panel span3"><div class="kpi-label">Inspection flow</div><div class="kpi-note">Operators can inspect receipts and runtime files without leaving the shell model.</div></div></div></div>
        </div>
      </section>
    </div>
  </main>
  <aside class="inspector">
    <h3>Inspector</h3>
    <div class="inspector-block">
      <h4>Focused agent slot</h4>
      <p><strong>__FOCUSED_SLOT_NAME__</strong> is rendered as the default v1-C pane focus. Role: <span class="mono">__FOCUSED_SLOT_ROLE__</span>. Status: <span class="mono">__FOCUSED_SLOT_STATUS__</span>.</p>
    </div>
    <div class="inspector-block">
      <h4>Inspector summary</h4>
      <p>__FOCUSED_SLOT_SUMMARY__</p>
      <ul>__FOCUSED_SLOT_HIGHLIGHTS__</ul>
    </div>
    <div class="inspector-block">
      <h4>Authority / freshness</h4>
      <ul>
        <li>Mode: <span class="mono">__MODE__</span></li>
        <li>Generated: <span class="mono">__GENERATED_AT__</span></li>
        <li>Static HTML: <span class="mono">__STATIC_HTML_PATH__</span></li>
        <li>Derived state: <span class="mono">__STATE_JSON_PATH__</span></li>
        <li>Schema source: <span class="mono">__AGENT_SLOT_SCHEMA_SOURCE__</span></li>
      </ul>
    </div>
  </aside>
</div>
</body>
</html>
"""
    replacements = {
        '__TITLE__': escape(TITLE),
        '__PRIMARY_ALERT__': escape(primary_alert),
        '__GENERATED_AT__': escape(state['generated_at']),
        '__HEALTH_CLASS__': status_class(health['overall_status']),
        '__HEALTH_STATUS__': escape(health['overall_status'].upper()),
        '__MODE__': escape(state['mode']),
        '__TASK_COUNT__': str(overview['task_count']),
        '__RECEIPT_COUNT__': str(overview['receipt_count']),
        '__AWAITING_APPROVAL_COUNT__': str(overview['awaiting_approval_count']),
        '__RUNTIME_FILE_COUNT__': str(overview['runtime_file_count']),
        '__ALERTS_HTML__': alerts_html,
        '__APPROVAL_HTML__': approval_html,
        '__BLOCKER_HTML__': blocker_html,
        '__RECENT_TASK_HTML__': recent_task_html,
        '__RECEIPT_HIGHLIGHT_HTML__': receipt_highlight_html,
        '__RUNTIME_FOCUS_HTML__': runtime_focus_html,
        '__LANE_BLOCKS__': ''.join(lane_blocks),
        '__TASK_TABLE__': task_table,
        '__SLOT_CARDS_HTML__': slot_cards_html,
        '__FOCUSED_SLOT_NAME__': focused_slot_name,
        '__FOCUSED_SLOT_ROLE__': focused_slot_role,
        '__FOCUSED_SLOT_STATUS__': focused_slot_status,
        '__FOCUSED_SLOT_STATUS_CLASS__': focused_slot_status_class,
        '__FOCUSED_SLOT_REASON__': focused_slot_reason,
        '__FOCUSED_SLOT_TASK__': focused_slot_task,
        '__FOCUSED_SLOT_HANDOFF__': focused_slot_handoff,
        '__CAPABILITY_HTML__': capability_html,
        '__FOCUSED_CAPABILITY_HTML__': focused_capability_html,
        '__SLOT_VALIDATION_HTML__': slot_validation_html,
        '__INVESTMENT_WORKSPACE_HTML__': investment_workspace_html,
        '__FOCUSED_RECEIPTS_HTML__': focused_receipts_html,
        '__FOCUSED_RUNTIME_ARTIFACTS_HTML__': focused_runtime_artifacts_html,
        '__FOCUSED_SLOT_SUMMARY__': escape(((focused_slot or {}).get('inspector') or {}).get('summary', 'No focused slot summary available.')),
        '__FOCUSED_SLOT_HIGHLIGHTS__': ''.join(f'<li>{escape(str(item))}</li>' for item in (((focused_slot or {}).get('inspector') or {}).get('highlights', []))) or '<li>No highlights.</li>',
        '__AGENT_SLOT_SCHEMA_SOURCE__': escape(state['agent_slots'].get('schema_source', 'unknown-schema')),
        '__RECEIPT_TABLE__': receipt_table,
        '__DATA_FRESHNESS_HTML__': data_freshness_html,
        '__SOURCE_COVERAGE_HTML__': source_coverage_html,
        '__VALIDATION_REPORT_HTML__': validation_report_html,
        '__RUNTIME_TABLE__': runtime_table,
        '__STATIC_HTML_PATH__': escape(health['static_html']['path']),
        '__STATE_JSON_PATH__': escape(health['derived_state']['path']),
        '__SLOT_DATA_JSON__': slot_data_json,
    }
    html = template
    for key, value in replacements.items():
        html = html.replace(key, value)
    script = """
<script id="slot-data" type="application/json">__SLOT_DATA_JSON__</script>
<script>
(function () {
  const dataNode = document.getElementById('slot-data');
  if (!dataNode) return;
  let slots = [];
  try { slots = JSON.parse(dataNode.textContent || '[]'); } catch (_) { return; }
  if (!Array.isArray(slots) || !slots.length) return;

  const buttons = Array.from(document.querySelectorAll('.slot-button[data-slot-id]'));
  const els = {
    name: document.getElementById('focused-slot-name'),
    role: document.getElementById('focused-slot-role'),
    reason: document.getElementById('focused-slot-reason'),
    task: document.getElementById('focused-slot-task'),
    handoff: document.getElementById('focused-slot-handoff'),
    statusPill: document.getElementById('focused-slot-status-pill'),
    capabilities: document.getElementById('focused-slot-capabilities'),
    receipts: document.getElementById('focused-slot-receipts'),
    artifacts: document.getElementById('focused-slot-runtime-artifacts')
  };

  const statusClass = (value) => {
    const token = String(value || '').toUpperCase();
    if (['ACTIVE', 'READY', 'COMPLETED', 'HEALTHY', 'OK'].includes(token)) return 'ok';
    if (['FAILED', 'ERROR', 'BAD'].includes(token)) return 'bad';
    return 'warn';
  };

  const esc = (value) => String(value ?? '').replace(/[&<>\"']/g, (ch) => (
    {'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}[ch]
  ));

  const capabilityHtml = (slot) => ((slot.capabilities || []).map((cap) =>
    `<article class='list-row'><div><h4>${esc(cap.name || 'unknown-capability')}</h4><p>${esc(cap.detail || 'No detail')}</p></div><span class='pill ${statusClass(cap.status)}'>${esc(cap.status || 'unknown')}</span></article>`
  ).join('')) || "<article class='list-row'><div><h4>No capabilities</h4><p>No focused slot capability data.</p></div></article>";

  const receiptHtml = (slot) => ((((slot.evidence || {}).recent_receipts) || []).map((receipt) => {
    const name = String(receipt || '').split('/').pop() || 'unknown-receipt';
    return `<article class='list-row'><div><h4>${esc(name)}</h4><p>${esc(receipt)}</p></div></article>`;
  }).join('')) || "<article class='list-row'><div><h4>No receipts</h4><p>No recent evidence artifacts linked to the focused slot.</p></div></article>";

  const artifactHtml = (slot) => ((((slot.evidence || {}).related_runtime_artifacts) || []).map((artifact) => {
    const name = String(artifact || '').split('/').pop() || 'unknown-artifact';
    return `<article class='list-row'><div><h4>${esc(name)}</h4><p>${esc(artifact)}</p></div></article>`;
  }).join('')) || "<article class='list-row'><div><h4>No runtime artifacts</h4><p>No related runtime artifacts attached to the focused slot.</p></div></article>";

  const applySlot = (slotId) => {
    const slot = slots.find((item) => item.slot_id === slotId) || slots[0];
    if (!slot) return;

    buttons.forEach((btn) => {
      const selected = btn.dataset.slotId === slot.slot_id;
      btn.setAttribute('aria-pressed', selected ? 'true' : 'false');
      btn.classList.toggle('is-selected', selected);
    });

    if (els.name) els.name.textContent = slot.display_name || 'Unknown slot';
    if (els.role) els.role.textContent = slot.role || 'unknown';
    if (els.reason) els.reason.textContent = ((slot.inspector || {}).summary) || slot.status_reason || 'No summary available.';
    if (els.task) els.task.textContent = ((slot.current_task || {}).task_id) || 'none';
    if (els.handoff) els.handoff.textContent = ((slot.handoff || {}).state) || 'none';

    if (els.statusPill) {
      els.statusPill.textContent = slot.status || 'unknown';
      els.statusPill.className = `pill ${statusClass(slot.status)}`;
    }
    if (els.capabilities) els.capabilities.innerHTML = capabilityHtml(slot);
    if (els.receipts) els.receipts.innerHTML = receiptHtml(slot);
    if (els.artifacts) els.artifacts.innerHTML = artifactHtml(slot);
  };

  buttons.forEach((btn) => {
    btn.addEventListener('click', () => applySlot(btn.dataset.slotId));
    btn.addEventListener('keydown', (event) => {
      if (event.key === ' ' || event.key === 'Enter') {
        event.preventDefault();
        applySlot(btn.dataset.slotId);
      }
    });
  });

  const defaultButton = buttons.find((btn) => btn.dataset.slotId === 'perplexity') || buttons[0];
  if (defaultButton) applySlot(defaultButton.dataset.slotId);
})();
</script>
"""
    script = script.replace('__SLOT_DATA_JSON__', slot_data_json)
    html = html.replace('</body>\n</html>', script + '\n</body>\n</html>')
    return html


def validate_future_adapter_schema_awareness(state: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    schema_token = str(AGENT_SLOT_SCHEMA_CONTRACT.relative_to(ROOT)) if AGENT_SLOT_SCHEMA_CONTRACT.exists() else str(AGENT_SLOT_SCHEMA_CONTRACT)
    inventory_token = str(RUNTIME_DATA_SURFACE_INVENTORY.relative_to(ROOT)) if RUNTIME_DATA_SURFACE_INVENTORY.exists() else str(RUNTIME_DATA_SURFACE_INVENTORY)
    for slot in (state.get('agent_slots') or {}).get('slots', []):
        role = safe_text(slot.get('role'), 'unknown')
        if role not in {'investment_adapter', 'editor_adapter', 'ops_adapter', 'future_adapter'}:
            continue
        summary = safe_text(((slot.get('inspector') or {}).get('summary')), '')
        handoff_reason = safe_text(((slot.get('handoff') or {}).get('reason')), '')
        capability_details = ' '.join(
            safe_text(item.get('detail'), '')
            for item in (slot.get('capabilities') or [])
            if isinstance(item, dict)
        )
        labels = [safe_text(label, '') for label in (((slot.get('inspector') or {}).get('labels')) or [])]
        if schema_token not in summary:
            errors.append(f"{slot.get('slot_id', 'unknown-slot')}: missing schema source in summary")
        if 'Metadata scope:' not in handoff_reason:
            errors.append(f"{slot.get('slot_id', 'unknown-slot')}: missing metadata scope in handoff reason")
        if schema_token not in capability_details or inventory_token not in capability_details:
            errors.append(f"{slot.get('slot_id', 'unknown-slot')}: capability detail missing schema/inventory source")
        if 'schema-aware' not in labels:
            errors.append(f"{slot.get('slot_id', 'unknown-slot')}: missing schema-aware label")
    return errors


def rebuild_artifacts() -> dict[str, Any]:
    state = build_state()
    health = state['health']
    html = render_html(state)

    validation_report = validate_build_artifacts(state, health, html)
    attach_validation_signals(state, validation_report)

    health = state['health']
    html = render_html(state)
    validation_report = validate_build_artifacts(state, health, html)
    attach_validation_signals(state, validation_report)

    if validation_report['overall_status'] != 'pass':
        write_json(STATE_JSON, state)
        write_json(HEALTH_JSON, state['health'])
        write_json(VALIDATION_REPORT_JSON, validation_report)
        raise RuntimeError('Artifact validation failed: ' + '; '.join(check['message'] for check in validation_report['checks'] if check['status'] == 'fail'))

    health = state['health']
    html = render_html(state)
    staged: dict[str, Path] = {}
    try:
        staged = stage_build_artifacts(state, health, html)
        publish_staged_artifacts(staged)
    except Exception:
        cleanup_staged_artifacts(staged)
        raise
    return state


class DashboardHandler(BaseHTTPRequestHandler):
    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str, status: int = 200) -> None:
        body = html.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in {'/', '/index.html'}:
            state = rebuild_artifacts()
            self._send_html(render_html(state))
            return
        if parsed.path == '/api/state':
            self._send_json(build_state())
            return
        if parsed.path == '/api/health':
            self._send_json(build_state()['health'])
            return
        self._send_json({'error': 'not found', 'path': parsed.path}, status=404)

    def log_message(self, format: str, *args: Any) -> None:
        return


def run_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    try:
        server = ThreadingHTTPServer((host, port), DashboardHandler)
    except OSError as exc:
        raise RuntimeError(f'Unable to bind dashboard on {host}:{port}: {exc}') from exc
    print(f'Polaris dashboard listening on http://{host}:{port}')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def print_summary(state: dict[str, Any]) -> None:
    summary = {
        'generated_at': state['generated_at'],
        'task_count': state['overview']['task_count'],
        'receipt_count': state['overview']['receipt_count'],
        'runtime_file_count': state['overview']['runtime_file_count'],
        'health': state['health']['overall_status'],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Polaris Dynamic Control Plane dashboard')
    parser.add_argument('--render-static', action='store_true', help='Rebuild state.json, health.json, and static HTML artifacts.')
    parser.add_argument('--print-state', action='store_true', help='Print the full derived state JSON to stdout.')
    parser.add_argument('--print-health', action='store_true', help='Print the local-static-first health JSON to stdout.')
    parser.add_argument('--serve', action='store_true', help='Run a local HTTP dashboard server.')
    parser.add_argument('--host', default=DEFAULT_HOST)
    parser.add_argument('--port', type=int, default=DEFAULT_PORT)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.serve:
        run_server(args.host, args.port)
        return 0
    state = rebuild_artifacts()
    if args.print_state:
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return 0
    if args.print_health:
        print(json.dumps(state['health'], ensure_ascii=False, indent=2))
        return 0
    print_summary(state)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
