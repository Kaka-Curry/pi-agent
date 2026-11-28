#!/usr/bin/env python3
from __future__ import annotations
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TASK_LANES = ('pending','executing','awaiting_approval','blocked','completed')

def _find_task_card(task_id: str) -> tuple[str | None, Path | None, dict[str, Any] | None]:
    for lane in TASK_LANES:
        candidate = ROOT / 'tasks' / lane / f'{task_id}.json'
        if candidate.exists():
            try:
                return lane, candidate, json.loads(candidate.read_text())
            except Exception:
                return lane, candidate, None
    return None, None, None

def _receipt_candidates(task_id: str) -> dict[str, list[Path]]:
    direct = sorted(RECEIPTS.glob(f'{task_id}*'))
    embedded = sorted(RECEIPTS.glob(f'*{task_id}*'))
    agent = sorted([p for p in embedded if 'agent_receipt' in p.name.lower()])
    dispatcher = sorted([p for p in embedded if 'dispatcher_receipt' in p.name.lower()])
    return {'direct': direct, 'embedded': embedded, 'agent': agent, 'dispatcher': dispatcher}


def _normalize_poll_status(lane: str | None, task_card: dict[str, Any] | None, receipts: dict[str, list[Path]]) -> tuple[str, str]:
    task_status = task_card.get('status') if isinstance(task_card, dict) else None
    has_dispatcher = bool(receipts['dispatcher'])
    has_agent = bool(receipts['agent'])
    if lane == 'completed' or task_status == 'completed':
        return 'completed', 'task card is completed'
    if lane == 'blocked' or task_status == 'blocked':
        return 'blocked', 'task card is blocked'
    if lane == 'awaiting_approval' or task_status == 'awaiting_approval':
        return 'awaiting_approval', 'task card is awaiting approval'
    if lane == 'executing' or task_status == 'executing':
        # A-1a (2026-09-27): the active execution state is reported under its
        # canonical spelling ``executing``.  ``running`` is a legacy on-disk lane
        # spelling only -- read-only, never a lane this adapter may write -- so it
        # is never emitted as an outbound poll/fetch status from here.
        if has_dispatcher or has_agent:
            return 'executing', 'task is executing with receipt evidence present'
        return 'executing', 'task is executing without receipt evidence yet'
    if lane == 'pending' or task_status == 'pending':
        return 'submitted', 'task is pending in queue'
    if has_dispatcher or has_agent:
        return 'stale_or_ambiguous', 'receipt evidence exists but task card state is missing or ambiguous'
    return 'unavailable', 'task card and status evidence not found'


def _normalize_cancel_intent(lane: str | None, task_card: dict[str, Any] | None, receipts: dict[str, list[Path]]) -> tuple[str, str, bool]:
    task_status = task_card.get('status') if isinstance(task_card, dict) else None
    if lane == 'awaiting_approval' or task_status == 'awaiting_approval':
        return 'awaiting_approval', 'cancellation intent requires explicit approval for awaiting_approval tasks', True
    if lane in {'pending', 'executing'} or task_status in {'pending', 'executing'}:
        return 'unavailable', 'control-plane cancellation intent recorded; live Hermes cancellation channel not proven', False
    if lane == 'completed' or task_status == 'completed':
        return 'unavailable', 'task already completed; no live Hermes cancellation channel available', False
    if lane == 'blocked' or task_status == 'blocked':
        return 'unavailable', 'task already blocked; no live Hermes cancellation channel available', False
    if receipts['dispatcher'] or receipts['agent']:
        return 'unavailable', 'receipt evidence exists but no live Hermes cancellation channel is proven', False
    return 'unavailable', 'task not found; no live Hermes cancellation channel available', False

ROOT = Path(__file__).resolve().parents[1]
BRIDGE_SCRIPT = ROOT / 'hermes_dispatcher_bridge.py'
QUEUE_INBOX = ROOT / 'queue' / 'inbox'
QUEUE_READY = ROOT / 'queue' / 'ready'
RECEIPTS = ROOT / 'receipts'

_BRIDGE_SERVICE: Any = None

def bridge_service() -> Any:
    """Load the bridge service (same directory) without assuming sys.path."""
    global _BRIDGE_SERVICE
    if _BRIDGE_SERVICE is not None:
        return _BRIDGE_SERVICE or None
    module: Any = None
    try:
        import polaris_bridge_service as module
    except Exception:
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location('polaris_bridge_service', Path(__file__).resolve().parent / 'polaris_bridge_service.py')
            if spec is not None and spec.loader is not None:
                module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        except Exception:
            module = None
    _BRIDGE_SERVICE = module if module is not None else False
    return module

def bridge_outcome(operation: str, task_id: str) -> dict[str, Any] | None:
    """Call one read-only bridge-service op against this module's ROOT."""
    service = bridge_service()
    if service is None:
        return None
    return getattr(service, operation)(task_id, root=ROOT)

def bridge_details(outcome: dict[str, Any]) -> dict[str, Any]:
    """Merge a bridge-service verdict into adapter details."""
    details = dict(outcome.get('details') or {})
    details['bridge_status'] = outcome.get('status')
    details['reason_code'] = outcome.get('reason_code')
    details['authority'] = outcome.get('authority')
    if outcome.get('reason') is not None:
        details['reason'] = outcome['reason']
    return details

def degrade_completed(status: str, reason: str) -> tuple[str, str]:
    """The legacy reader must never report completed: it cannot prove evidence."""
    if status == 'completed':
        return 'awaiting_approval', 'completion evidence cannot be verified without the bridge service'
    return status, reason

@dataclass
class AdapterResult:
    adapter: str
    operation: str
    ok: bool
    status: str
    details: dict[str, Any]
    def as_dict(self) -> dict[str, Any]:
        return {'adapter': self.adapter, 'operation': self.operation, 'ok': self.ok, 'status': self.status, 'details': self.details}

class PerplexityLocalAdapter:
    name = 'perplexity_local'
    def describe_capabilities(self) -> dict[str, Any]:
        return {'adapter': self.name, 'bounded': True, 'operations': ['submit_task','poll_status','fetch_result','cancel','describe_capabilities'], 'scope': ['control_plane/*','tests/*'], 'notes': 'Local bounded execution for control-plane-only tasks; status/result read through the same evidence reader as the Hermes adapter.'}
    def submit_task(self, task: dict[str, Any]) -> dict[str, Any]:
        """Shape/scope/authorization precheck only; the bridge owns the inbox write."""
        task_id = task.get('task_id') if isinstance(task, dict) else None
        service = bridge_service()
        if service is None:
            return AdapterResult(self.name,'submit_task',False,'blocked',{'task_id': task_id,'mode':'local_bounded_shape_check','bridge_write':False,'reason':'bridge_service_unavailable'}).as_dict()
        check = service.precheck(task, root=ROOT)
        details = {'task_id': task_id,'mode':'local_bounded_shape_check','bridge_write':False,'precheck_status': check['status'],'reason': check['reason'],'reason_code': check['reason_code'],'missing_fields': check['missing_fields'],'gate': check['gate']}
        return AdapterResult(self.name,'submit_task',bool(check['ok']),check['status'],details).as_dict()
    def poll_status(self, task_id: str) -> dict[str, Any]:
        outcome = bridge_outcome('poll_status', task_id)
        if outcome is None:
            lane, task_path, task_card = _find_task_card(task_id)
            receipts = _receipt_candidates(task_id)
            status, reason = degrade_completed(*_normalize_poll_status(lane, task_card, receipts))
            return AdapterResult(self.name,'poll_status',True,status,{'task_id': task_id,'task_found': task_path is not None,'task_lane': lane,'mode':'status_read_only','reason': reason}).as_dict()
        details = bridge_details(outcome)
        details['mode'] = 'status_read_only'
        return AdapterResult(self.name,'poll_status',bool(outcome.get('ok')),outcome['status'],details).as_dict()
    def fetch_result(self, task_id: str) -> dict[str, Any]:
        outcome = bridge_outcome('fetch_result', task_id)
        if outcome is None:
            lane, task_path, task_card = _find_task_card(task_id)
            receipts = _receipt_candidates(task_id)
            status, reason = degrade_completed(*_normalize_poll_status(lane, task_card, receipts))
            return AdapterResult(self.name,'fetch_result',True,status,{'task_id': task_id,'task_found': task_path is not None,'task_lane': lane,'mode':'receipt_first_read_only','reason': reason}).as_dict()
        details = bridge_details(outcome)
        details['mode'] = 'receipt_first_read_only'
        return AdapterResult(self.name,'fetch_result',bool(outcome.get('ok')),outcome['status'],details).as_dict()
    def cancel(self, task_id: str) -> dict[str, Any]:
        lane, task_path, task_card = _find_task_card(task_id)
        receipts = _receipt_candidates(task_id)
        status, reason, approval_required = _normalize_cancel_intent(lane, task_card, receipts)
        return AdapterResult(self.name,'cancel',True,status,{'task_id': task_id,'task_found': task_path is not None,'task_lane': lane,'mode':'cancellation_intent_only','intent_recorded': True,'approval_required': approval_required,'hermes_cancellation_proven': False,'reason': reason}).as_dict()

class HermesAdapter:
    name = 'hermes'
    def describe_capabilities(self) -> dict[str, Any]:
        bridge_present = BRIDGE_SCRIPT.exists()
        inbox_exists = QUEUE_INBOX.exists()
        ready_exists = QUEUE_READY.exists()
        receipt_schema = (ROOT/'contracts'/'hermes_bridge_receipt.schema.json').exists()
        task_schema = (ROOT/'contracts'/'hermes_bridge_task.schema.json').exists()
        return {'adapter': self.name, 'bounded': True, 'operations': ['describe_capabilities','submit_task','poll_status','fetch_result','cancel'], 'bridge_present': bridge_present, 'queue_inbox_present': inbox_exists, 'queue_ready_present': ready_exists, 'receipt_schema_present': receipt_schema, 'task_schema_present': task_schema, 'connectivity_ready': all([bridge_present, inbox_exists, ready_exists, receipt_schema, task_schema]), 'notes': 'Submit/poll/result/cancel are served by polaris_bridge_service; every verdict is evidence-gated and the inbox write stays behind the bridge gate.'}
    def submit_task(self, task: dict[str, Any]) -> dict[str, Any]:
        """Validate and file a bounded request; authorization is never created here."""
        task_id = task.get('task_id') if isinstance(task, dict) else None
        capabilities = self.describe_capabilities()
        if not capabilities['connectivity_ready']:
            return AdapterResult(self.name,'submit_task',False,'blocked',{'task_id': task_id,'reason':'bridge_artifacts_missing','capabilities':capabilities}).as_dict()
        escalation = isinstance(task, dict) and task.get('executor_escalation_required') and not task.get('executor_escalation_approved')
        if escalation:
            return AdapterResult(self.name,'submit_task',False,'awaiting_approval',{'task_id': task_id,'reason':'executor_escalation_required','capabilities':capabilities}).as_dict()
        service = bridge_service()
        if service is None:
            return AdapterResult(self.name,'submit_task',False,'blocked',{'task_id': task_id,'reason':'bridge_service_unavailable','capabilities':capabilities}).as_dict()
        outcome = service.submit_task(task, root=ROOT)
        details: dict[str, Any] = {'task_id': task_id,'capabilities':capabilities}
        details.update(bridge_details(outcome))
        return AdapterResult(self.name,'submit_task',bool(outcome.get('ok')),outcome.get('status','failed'),details).as_dict()
    def poll_status(self, task_id: str) -> dict[str, Any]:
        """Read-only status: the card's lane, refined by completion evidence."""
        lane, task_path, task_card = _find_task_card(task_id)
        receipts = _receipt_candidates(task_id)
        details: dict[str, Any] = {
            'task_id': task_id,
            'task_found': task_path is not None,
            'task_lane': lane,
            'task_path': str(task_path) if task_path else None,
            'task_status': task_card.get('status') if isinstance(task_card, dict) else None,
            'dispatcher_receipts': [str(p) for p in receipts['dispatcher']],
            'agent_receipts': [str(p) for p in receipts['agent']],
            'direct_receipt_matches': [str(p) for p in receipts['direct']],
            'embedded_receipt_matches': [str(p) for p in receipts['embedded']],
            'provenance': ['task_card','dispatcher_receipt','agent_receipt'],
            'mode': 'status_read_only',
        }
        outcome = bridge_outcome('poll_status', task_id)
        if outcome is None:
            status, reason = degrade_completed(*_normalize_poll_status(lane, task_card, receipts))
            details['reason'] = reason
            return AdapterResult(self.name,'poll_status',True,status,details).as_dict()
        details.update(bridge_details(outcome))
        details['mode'] = 'status_read_only'
        return AdapterResult(self.name,'poll_status',bool(outcome.get('ok')),outcome.get('status','failed'),details).as_dict()
    def fetch_result(self, task_id: str) -> dict[str, Any]:
        """Read-only result: completed only when the receipt evidence proves it."""
        lane, task_path, task_card = _find_task_card(task_id)
        receipts = _receipt_candidates(task_id)
        details: dict[str, Any] = {
            'task_id': task_id,
            'task_found': task_path is not None,
            'task_lane': lane,
            'task_path': str(task_path) if task_path else None,
            'task_status': task_card.get('status') if isinstance(task_card, dict) else None,
            'dispatcher_receipts': [str(p) for p in receipts['dispatcher']],
            'agent_receipts': [str(p) for p in receipts['agent']],
            'direct_receipt_matches': [str(p) for p in receipts['direct']],
            'embedded_receipt_matches': [str(p) for p in receipts['embedded']],
            'provenance': ['task_card','dispatcher_receipt','agent_receipt'],
            'mode': 'receipt_first_read_only',
        }
        outcome = bridge_outcome('fetch_result', task_id)
        if outcome is None:
            status, reason = degrade_completed(*_normalize_poll_status(lane, task_card, receipts))
            details['reason'] = reason
            return AdapterResult(self.name,'fetch_result',True,status,details).as_dict()
        details.update(bridge_details(outcome))
        details['mode'] = 'receipt_first_read_only'
        details.setdefault('result_available', outcome.get('status') == 'completed')
        return AdapterResult(self.name,'fetch_result',bool(outcome.get('ok')),outcome.get('status','failed'),details).as_dict()
    def cancel(self, task_id: str) -> dict[str, Any]:
        """Cancellation intent only: no live cancellation channel is proven."""
        lane, task_path, task_card = _find_task_card(task_id)
        receipts = _receipt_candidates(task_id)
        normalized_status, reason, approval_required = _normalize_cancel_intent(lane, task_card, receipts)
        details: dict[str, Any] = {
            'task_id': task_id,
            'task_found': task_path is not None,
            'task_lane': lane,
            'task_path': str(task_path) if task_path else None,
            'task_status': task_card.get('status') if isinstance(task_card, dict) else None,
            'dispatcher_receipts': [str(p) for p in receipts['dispatcher']],
            'agent_receipts': [str(p) for p in receipts['agent']],
            'direct_receipt_matches': [str(p) for p in receipts['direct']],
            'embedded_receipt_matches': [str(p) for p in receipts['embedded']],
            'provenance': ['task_card','dispatcher_receipt','agent_receipt'],
            'mode': 'cancellation_intent_only',
            'intent_recorded': True,
            'approval_required': approval_required,
            'hermes_cancellation_proven': False,
            'reason': reason,
        }
        outcome = bridge_outcome('poll_status', task_id)
        if outcome is not None:
            scan_details = bridge_details(outcome)
            for key in ('lanes_occupied','shadow_copies','conflict_detected','conflict'):
                if scan_details.get(key) is not None:
                    details[key] = scan_details[key]
            if details.get('conflict_detected'):
                # A duplicated card is not safely cancellable by intent alone.
                details['approval_required'] = True
                details['reason'] = 'task card exists in more than one lane; cancellation intent requires human resolution first'
                normalized_status = 'awaiting_approval'
        return AdapterResult(self.name,'cancel',True,normalized_status,details).as_dict()

def registry() -> dict[str, Any]:
    return {'perplexity_local': PerplexityLocalAdapter(), 'hermes': HermesAdapter()}
