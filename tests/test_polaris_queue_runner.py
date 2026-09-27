import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'control_plane'/'runtime'))
import polaris_queue_runner as runner

def setup_workspace(tmp_path, monkeypatch):
    tasks=tmp_path/'tasks'; events=tmp_path/'events'/'events.jsonl'; policy=ROOT/'control_plane'/'policies'/'polaris_automation_policy_v0.json'
    for lane in ('pending','executing','completed','blocked','failed','awaiting_approval'): (tasks/lane).mkdir(parents=True)
    monkeypatch.setattr(runner,'TASKS',tasks); monkeypatch.setattr(runner,'EVENTS',events); monkeypatch.setattr(runner,'POLICY',policy)
    return tasks,events

def card(task_id='a-task',risk='A',**updates):
    x={'task_id':task_id,'risk_class':risk,'allowed_paths':['control_plane/runtime/'],'allowed_actions':['read'],'prohibited_domains':['holdings','trading','scoring_math','production_scheduling','publish_policy'],'prohibited_actions':['execute trades'],'requested_domains':[],'requested_actions':[],'execution_authorized':True}
    x.update(updates); return x

def write(path,data): path.write_text(json.dumps(data),encoding='utf-8')
def test_runner_discovers_authorized_task_and_refuses_to_self_report_completion(tmp_path,monkeypatch):
    tasks,events=setup_workspace(tmp_path,monkeypatch); write(tasks/'pending'/'a-task.json',card())
    result=runner.run_once()
    assert result==[{'task_id':'a-task','status':'awaiting_approval'}]
    assert (tasks/'awaiting_approval'/'a-task.json').exists(); assert not (tasks/'pending'/'a-task.json').exists()
    assert 'task_dispatched' in events.read_text()
def test_runner_archives_task_only_when_completion_evidence_is_present(tmp_path,monkeypatch):
    tasks,events=setup_workspace(tmp_path,monkeypatch); write(tasks/'pending'/'a-task.json',card())
    receipts=tmp_path/'receipts'; receipts.mkdir(parents=True,exist_ok=True)
    (receipts/'a-task_dispatcher_receipt.md').write_text('Status: COMPLETED\n',encoding='utf-8')
    (receipts/'a-task_agent_receipt.md').write_text('Status: COMPLETED\n',encoding='utf-8')
    assert runner.run_once()==[{'task_id':'a-task','status':'completed'}]
    assert (tasks/'completed'/'a-task.json').exists(); assert not (tasks/'awaiting_approval'/'a-task.json').exists()
def test_runner_downgrades_executor_completed_claim_without_evidence(tmp_path,monkeypatch):
    tasks,events=setup_workspace(tmp_path,monkeypatch); write(tasks/'pending'/'a-task.json',card())
    assert runner.run_once(lambda _: {'status':'completed','reason':'trust me'})==[{'task_id':'a-task','status':'awaiting_approval'}]
    assert (tasks/'awaiting_approval'/'a-task.json').exists()
    assert 'completion_claim_rejected' in events.read_text()
def test_runner_sends_c_task_to_approval_without_executor(tmp_path,monkeypatch):
    tasks,_=setup_workspace(tmp_path,monkeypatch); write(tasks/'pending'/'c-task.json',card('c-task','C'))
    invoked=[]; assert runner.run_once(lambda _: invoked.append(True) or {'status':'completed'})==[{'task_id':'c-task','status':'awaiting_approval'}]
    assert not invoked; assert (tasks/'awaiting_approval'/'c-task.json').exists()
def test_runner_blocks_protected_domain_without_executor(tmp_path,monkeypatch):
    tasks,_=setup_workspace(tmp_path,monkeypatch); write(tasks/'pending'/'unsafe.json',card('unsafe','A',requested_domains=['trading']))
    assert runner.run_once()==[{'task_id':'unsafe','status':'blocked'}]; assert (tasks/'blocked'/'unsafe.json').exists()
def test_runner_recovers_stale_lock(tmp_path,monkeypatch):
    tasks,_=setup_workspace(tmp_path,monkeypatch); x=card('stale'); x['runner_lock']={'expires_at':'2000-01-01T00:00:00+00:00'}; write(tasks/'executing'/'stale.json',x)
    assert runner.recover_stale_locks()==['stale']; assert (tasks/'pending'/'stale.json').exists()
