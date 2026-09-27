#!/usr/bin/env python3
"""Filesystem-backed control-plane queue runner v0; no business-domain execution."""
from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from polaris_policy_engine import evaluate_task, load_json

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / 'tasks'
EVENTS = ROOT / 'events' / 'polaris_queue_runner_events.jsonl'
POLICY = ROOT / 'policies' / 'polaris_automation_policy_v0.json'
TERMINAL = {'completed','blocked','failed','awaiting_approval'}

def bridge_service():
    """Load the bridge service lazily; it lives in this directory."""
    try:
        import polaris_bridge_service
        return polaris_bridge_service
    except Exception:
        try:
            import importlib.util
            path=Path(__file__).resolve().parent/'polaris_bridge_service.py'
            spec=importlib.util.spec_from_file_location('polaris_bridge_service',path)
            if spec is None or spec.loader is None: return None
            module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module
        except Exception:
            return None
def completion_evidence(task_id: str) -> dict[str, Any]:
    """Pre-move completion verdict; fail-closed when no checker is available."""
    service=bridge_service()
    if service is None:
        return {'complete':False,'reason_code':'bridge_service_unavailable','reason':'completion evidence checker unavailable','missing_evidence':['bridge_service'],'anomalies':[]}
    try:
        return service.completion_gate(task_id,TASKS.parent)
    except Exception as exc:
        return {'complete':False,'reason_code':'bridge_service_error','reason':f'completion evidence check failed: {exc}','missing_evidence':['completion_check'],'anomalies':[]}
def no_channel_executor(card: dict[str, Any]) -> dict[str, Any]:
    """Default executor: never self-report success without evidence.

    v0 holds no execution channel, so a card reaches ``completed`` only when the
    bridge already has the full evidence set (dispatcher receipt, agent receipt,
    declared deliverables).  Anything else is handed to a human as
    ``awaiting_approval``; the previous default claimed ``completed`` outright.
    """
    task_id=card.get('task_id',''); verdict=completion_evidence(task_id)
    if verdict.get('complete'):
        return {'status':'completed','reason':'completion evidence verified: dispatcher receipt + agent receipt + declared deliverables'}
    missing=', '.join(verdict.get('missing_evidence') or []) or 'evidence not decisive'
    return {'status':'awaiting_approval','reason':f'no execution channel available; completion evidence incomplete: {missing}','evidence':verdict}

def now() -> datetime: return datetime.now(timezone.utc)
def iso(value: datetime | None = None) -> str: return (value or now()).isoformat(timespec='seconds')
def write_json(path: Path, data: dict[str, Any]) -> None: path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
def append_event(task_id: str, event_type: str, **details: Any) -> None:
    EVENTS.parent.mkdir(parents=True, exist_ok=True)
    row={'event_id':f'{task_id}:{event_type}:{iso()}','event_type':event_type,'task_id':task_id,'at':iso(),'details':details}
    with EVENTS.open('a',encoding='utf-8') as f: f.write(json.dumps(row,ensure_ascii=False)+'\n')
def task_path(task_id: str) -> Path | None:
    for lane in ('pending','executing','completed','blocked','failed','awaiting_approval'):
        candidate=TASKS/lane/f'{task_id}.json'
        if candidate.exists(): return candidate
    return None
def move(card: dict[str, Any], source: Path, status: str, reason: str) -> Path:
    card['status']=status; card['bucket']=status; card['status_reason']=reason; card['status_updated_at']=iso()
    card.setdefault('status_history',[]).append({'status':status,'previous_status':source.parent.name,'authority':'polaris.queue_runner','at':iso(),'reason':reason})
    target=TASKS/status/source.name; target.parent.mkdir(parents=True,exist_ok=True); write_json(target,card); source.unlink(); return target
def recover_stale_locks() -> list[str]:
    recovered=[]
    for path in (TASKS/'executing').glob('*.json'):
        card=load_json(path); lock=card.get('runner_lock') or {}; expires=lock.get('expires_at')
        if expires and datetime.fromisoformat(expires) <= now():
            card.pop('runner_lock',None); target=move(card,path,'pending','stale runner lock recovered')
            append_event(card['task_id'],'stale_lock_recovered',path=str(target)); recovered.append(card['task_id'])
    return recovered
def run_once(executor: Callable[[dict[str, Any]], dict[str, Any]] | None = None, lock_seconds: int = 300) -> list[dict[str, Any]]:
    policy=load_json(POLICY); outcomes=[]; recover_stale_locks()
    for path in sorted((TASKS/'pending').glob('*.json')):
        card=load_json(path); task_id=card.get('task_id',path.stem); append_event(task_id,'task_discovered')
        decision=evaluate_task(card,policy); append_event(task_id,'policy_evaluated',decision=decision['decision'],reasons=decision['reason_codes'])
        if decision['decision'] != 'auto_execute':
            target=move(card,path,'awaiting_approval' if decision['decision']=='awaiting_approval' else 'blocked',decision['decision']); outcomes.append({'task_id':task_id,'status':target.parent.name}); continue
        card['runner_lock']={'task_id':task_id,'owner':'polaris_queue_runner','acquired_at':iso(),'expires_at':iso(now()+timedelta(seconds=lock_seconds))}
        executing=move(card,path,'executing','eligible A/B task locked and dispatched')
        append_event(task_id,'task_locked',expires_at=card['runner_lock']['expires_at']); append_event(task_id,'task_dispatched')
        result=(executor or no_channel_executor)(card)
        status=result.get('status','failed'); reason=result.get('reason') or status
        if status not in TERMINAL: status,reason='failed',f'executor returned unrecognised status {status!r}'
        if status=='completed':
            verdict=completion_evidence(task_id); result['evidence']=verdict
            if not verdict.get('complete'):
                # An execution claim is not evidence: grade it before archiving.
                missing=', '.join(verdict.get('missing_evidence') or []) or 'evidence not decisive'
                status='awaiting_approval'
                reason=f'executor reported completed but completion evidence is not proven: {missing}'
                append_event(task_id,'completion_claim_rejected',missing_evidence=verdict.get('missing_evidence'),reason_code=verdict.get('reason_code'))
        latest=load_json(executing); latest.pop('runner_lock',None)
        target=move(latest,executing,status,reason); append_event(task_id,f'task_{status}',reason=reason)
        outcomes.append({'task_id':task_id,'status':target.parent.name})
    return outcomes
if __name__ == '__main__': print(json.dumps(run_once(),ensure_ascii=False,indent=2))
