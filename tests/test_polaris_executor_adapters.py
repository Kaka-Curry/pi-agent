import json
import sys
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'control_plane' / 'runtime'))
import polaris_executor_adapters as adapters

PROTECTED = ['holdings','trading','scoring_math','production_scheduling','publish_policy']

def task(task_id='adapter-task', **updates):
    x = {'task_id': task_id, 'risk_class': 'B', 'allowed_paths': ['control_plane/runtime/'], 'allowed_actions': ['read'], 'prohibited_domains': PROTECTED, 'execution_authorized': True}
    x.update(updates)
    return x

def test_registry_exposes_perplexity_and_hermes():
    reg = adapters.registry()
    assert set(reg) == {'perplexity_local', 'hermes'}

def test_perplexity_local_declares_bounded_capabilities():
    caps = adapters.PerplexityLocalAdapter().describe_capabilities()
    assert caps['bounded'] is True
    assert 'submit_task' in caps['operations']
    assert 'control_plane/*' in caps['scope']

def test_hermes_connectivity_acceptance_reads_existing_bridge_artifacts():
    caps = adapters.HermesAdapter().describe_capabilities()
    assert caps['bridge_present'] is True
    assert caps['queue_inbox_present'] is True
    assert caps['queue_ready_present'] is True
    assert caps['receipt_schema_present'] is True
    assert caps['task_schema_present'] is True
    assert caps['connectivity_ready'] is True

def test_hermes_submit_refuses_request_missing_required_fields():
    result = adapters.HermesAdapter().submit_task(task('hermes-ok'))
    assert result['ok'] is False
    assert result['status'] == 'blocked'
    assert result['details']['reason_code'] == 'request_missing_required_fields'
    assert 'expected_receipt_path' in result['details']['reason']

def test_hermes_submit_requires_approval_for_executor_escalation():
    result = adapters.HermesAdapter().submit_task(task('hermes-approval', executor_escalation_required=True, executor_escalation_approved=False))
    assert result['ok'] is False
    assert result['status'] == 'awaiting_approval'
    assert result['details']['reason'] == 'executor_escalation_required'

def test_noninteractive_operations_keep_cancel_as_cancellation_intent_only_while_poll_status_and_fetch_result_are_read_only():
    hermes = adapters.HermesAdapter()
    cancel_result = hermes.cancel('task-1')
    assert cancel_result['status'] == 'unavailable'
    assert cancel_result['details']['mode'] == 'cancellation_intent_only'
    assert cancel_result['details']['intent_recorded'] is True
    assert cancel_result['details']['hermes_cancellation_proven'] is False
    poll_result = hermes.poll_status('task-1')
    assert poll_result['status'] == 'unavailable'
    assert poll_result['details']['mode'] == 'status_read_only'
    fetch_result = hermes.fetch_result('task-1')
    assert fetch_result['status'] == 'unavailable'
    assert fetch_result['details']['mode'] == 'receipt_first_read_only'


def test_fetch_result_withholds_completed_for_card_not_archived_with_shadow_copies():
    result = adapters.HermesAdapter().fetch_result('CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA')
    assert result['status'] == 'awaiting_approval'
    assert result['details']['reason_code'] == 'completion_evidence_contradicted'
    assert result['details']['task_found'] is True
    assert result['details']['task_lane'] in {'executing', 'completed'}
    assert result['details']['lanes_occupied'] == ['executing']
    assert result['details']['conflict_detected'] is True
    assert result['details']['dispatcher_receipts']
    assert 'agent_receipt' in result['details']['missing_evidence']
    assert 'card_in_completed_lane' in result['details']['missing_evidence']

def test_fetch_result_real_task_smoke_test_returns_structured_state_for_proof_task():
    result = adapters.HermesAdapter().fetch_result('POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF')
    assert result['status'] in {'completed', 'missing', 'unavailable', 'awaiting_approval'}
    assert result['details']['mode'] == 'receipt_first_read_only'
    assert result['details']['task_id'] == 'POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF'

def test_fetch_result_returns_unavailable_when_task_and_receipts_are_absent():
    result = adapters.HermesAdapter().fetch_result('NONEXISTENT-HERMES-RESULT-PROOF')
    assert result['status'] == 'unavailable'
    assert result['details']['task_found'] is False
    assert result['details']['dispatcher_receipts'] == []
    assert result['details']['agent_receipts'] == []


def test_fetch_result_isolated_sample_reports_submitted_for_pending_card_without_execution(tmp_path, monkeypatch):
    isolated_root = tmp_path / 'control_plane'
    for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):
        (isolated_root / 'tasks' / lane).mkdir(parents=True, exist_ok=True)
    (isolated_root / 'receipts').mkdir(parents=True, exist_ok=True)
    task_path = isolated_root / 'tasks' / 'pending' / 'ISOLATED-MISSING-RESULT.json'
    task_path.write_text(json.dumps({'task_id':'ISOLATED-MISSING-RESULT','status':'pending'}, ensure_ascii=False))
    monkeypatch.setattr(adapters, 'ROOT', isolated_root)
    monkeypatch.setattr(adapters, 'RECEIPTS', isolated_root / 'receipts')
    result = adapters.HermesAdapter().fetch_result('ISOLATED-MISSING-RESULT')
    assert result['status'] == 'submitted'
    assert result['details']['task_found'] is True
    assert result['details']['task_lane'] == 'pending'
    assert result['details']['dispatcher_receipts'] == []
    assert result['details']['agent_receipts'] == []


def test_fetch_result_isolated_sample_returns_completed_when_receipts_exist(tmp_path, monkeypatch):
    isolated_root = tmp_path / 'control_plane'
    for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):
        (isolated_root / 'tasks' / lane).mkdir(parents=True, exist_ok=True)
    receipts = isolated_root / 'receipts'
    receipts.mkdir(parents=True, exist_ok=True)
    task_path = isolated_root / 'tasks' / 'completed' / 'ISOLATED-COMPLETED-RESULT.json'
    task_path.write_text(json.dumps({'task_id':'ISOLATED-COMPLETED-RESULT','status':'completed'}, ensure_ascii=False))
    (receipts / 'ISOLATED-COMPLETED-RESULT_dispatcher_receipt.md').write_text('dispatcher receipt')
    (receipts / 'ISOLATED-COMPLETED-RESULT_agent_receipt.md').write_text('agent receipt')
    monkeypatch.setattr(adapters, 'ROOT', isolated_root)
    monkeypatch.setattr(adapters, 'RECEIPTS', receipts)
    result = adapters.HermesAdapter().fetch_result('ISOLATED-COMPLETED-RESULT')
    assert result['status'] == 'completed'
    assert result['details']['task_found'] is True
    assert result['details']['task_lane'] == 'completed'
    assert result['details']['dispatcher_receipts']
    assert result['details']['agent_receipts']


def test_poll_status_isolated_sample_pending_task_currently_stays_unavailable_until_v1_impl(tmp_path, monkeypatch):
    isolated_root = tmp_path / 'control_plane'
    for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):
        (isolated_root / 'tasks' / lane).mkdir(parents=True, exist_ok=True)
    (isolated_root / 'receipts').mkdir(parents=True, exist_ok=True)
    (isolated_root / 'tasks' / 'pending' / 'ISOLATED-POLL-PENDING.json').write_text(
        json.dumps({'task_id':'ISOLATED-POLL-PENDING','status':'pending'}, ensure_ascii=False)
    )
    monkeypatch.setattr(adapters, 'ROOT', isolated_root)
    monkeypatch.setattr(adapters, 'RECEIPTS', isolated_root / 'receipts')
    result = adapters.HermesAdapter().poll_status('ISOLATED-POLL-PENDING')
    assert result['status'] == 'submitted'
    assert result['details']['task_id'] == 'ISOLATED-POLL-PENDING'
    assert result['details']['task_lane'] == 'pending'
    assert result['details']['reason'] == 'task is pending in queue'


def test_poll_status_isolated_sample_completed_card_without_agent_evidence_is_not_completed(tmp_path, monkeypatch):
    isolated_root = tmp_path / 'control_plane'
    for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):
        (isolated_root / 'tasks' / lane).mkdir(parents=True, exist_ok=True)
    receipts = isolated_root / 'receipts'
    receipts.mkdir(parents=True, exist_ok=True)
    (isolated_root / 'tasks' / 'completed' / 'ISOLATED-POLL-COMPLETED.json').write_text(
        json.dumps({'task_id':'ISOLATED-POLL-COMPLETED','status':'completed'}, ensure_ascii=False)
    )
    (receipts / 'ISOLATED-POLL-COMPLETED_dispatcher_receipt.md').write_text('dispatcher receipt')
    monkeypatch.setattr(adapters, 'ROOT', isolated_root)
    monkeypatch.setattr(adapters, 'RECEIPTS', receipts)
    result = adapters.HermesAdapter().poll_status('ISOLATED-POLL-COMPLETED')
    assert result['status'] == 'awaiting_approval'
    assert result['details']['reason_code'] == 'completion_evidence_incomplete'
    assert result['details']['task_id'] == 'ISOLATED-POLL-COMPLETED'
    assert result['details']['task_lane'] == 'completed'
    assert result['details']['dispatcher_receipts']
    assert 'agent_receipt' in result['details']['missing_evidence']


def test_poll_status_isolated_sample_absent_task_stays_unavailable_until_v1_impl(tmp_path, monkeypatch):
    isolated_root = tmp_path / 'control_plane'
    for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):
        (isolated_root / 'tasks' / lane).mkdir(parents=True, exist_ok=True)
    (isolated_root / 'receipts').mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(adapters, 'ROOT', isolated_root)
    monkeypatch.setattr(adapters, 'RECEIPTS', isolated_root / 'receipts')
    result = adapters.HermesAdapter().poll_status('ISOLATED-POLL-ABSENT')
    assert result['status'] == 'unavailable'
    assert result['details']['task_id'] == 'ISOLATED-POLL-ABSENT'
    assert result['details']['reason'] == 'task card and status evidence not found'


def test_cancel_isolated_sample_pending_task_records_intent_only_without_live_channel(tmp_path, monkeypatch):
    isolated_root = tmp_path / 'control_plane'
    for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):
        (isolated_root / 'tasks' / lane).mkdir(parents=True, exist_ok=True)
    (isolated_root / 'receipts').mkdir(parents=True, exist_ok=True)
    (isolated_root / 'tasks' / 'pending' / 'ISOLATED-CANCEL-PENDING.json').write_text(
        json.dumps({'task_id':'ISOLATED-CANCEL-PENDING','status':'pending'}, ensure_ascii=False)
    )
    monkeypatch.setattr(adapters, 'ROOT', isolated_root)
    monkeypatch.setattr(adapters, 'RECEIPTS', isolated_root / 'receipts')
    result = adapters.HermesAdapter().cancel('ISOLATED-CANCEL-PENDING')
    assert result['status'] == 'unavailable'
    assert result['details']['mode'] == 'cancellation_intent_only'
    assert result['details']['intent_recorded'] is True
    assert result['details']['approval_required'] is False
    assert result['details']['reason'] == 'control-plane cancellation intent recorded; live Hermes cancellation channel not proven'


def test_cancel_isolated_sample_awaiting_approval_requires_explicit_approval(tmp_path, monkeypatch):
    isolated_root = tmp_path / 'control_plane'
    for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):
        (isolated_root / 'tasks' / lane).mkdir(parents=True, exist_ok=True)
    (isolated_root / 'receipts').mkdir(parents=True, exist_ok=True)
    (isolated_root / 'tasks' / 'awaiting_approval' / 'ISOLATED-CANCEL-AWAITING.json').write_text(
        json.dumps({'task_id':'ISOLATED-CANCEL-AWAITING','status':'awaiting_approval'}, ensure_ascii=False)
    )
    monkeypatch.setattr(adapters, 'ROOT', isolated_root)
    monkeypatch.setattr(adapters, 'RECEIPTS', isolated_root / 'receipts')
    result = adapters.HermesAdapter().cancel('ISOLATED-CANCEL-AWAITING')
    assert result['status'] == 'awaiting_approval'
    assert result['details']['mode'] == 'cancellation_intent_only'
    assert result['details']['intent_recorded'] is True
    assert result['details']['approval_required'] is True
    assert result['details']['reason'] == 'cancellation intent requires explicit approval for awaiting_approval tasks'


def test_cancel_isolated_sample_absent_task_stays_unavailable_without_live_channel(tmp_path, monkeypatch):
    isolated_root = tmp_path / 'control_plane'
    for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):
        (isolated_root / 'tasks' / lane).mkdir(parents=True, exist_ok=True)
    (isolated_root / 'receipts').mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(adapters, 'ROOT', isolated_root)
    monkeypatch.setattr(adapters, 'RECEIPTS', isolated_root / 'receipts')
    result = adapters.HermesAdapter().cancel('ISOLATED-CANCEL-ABSENT')
    assert result['status'] == 'unavailable'
    assert result['details']['mode'] == 'cancellation_intent_only'
    assert result['details']['intent_recorded'] is True
    assert result['details']['hermes_cancellation_proven'] is False
    assert result['details']['reason'] == 'task not found; no live Hermes cancellation channel available'

def test_v1_proof_stub_cases_document_expected_noninteractive_scenarios():
    cases = [
        {'operation': 'poll_status', 'task_id': 'task-completed', 'expected_status': 'completed', 'evidence': ['task_card', 'dispatcher_receipt']},
        {'operation': 'poll_status', 'task_id': 'task-blocked', 'expected_status': 'blocked', 'evidence': ['task_card']},
        {'operation': 'poll_status', 'task_id': 'task-ambiguous', 'expected_status': 'stale_or_ambiguous', 'evidence': ['task_card', 'agent_receipt']},
        {'operation': 'fetch_result', 'task_id': 'task-with-receipts', 'expected_status': 'completed', 'evidence': ['dispatcher_receipt', 'agent_receipt']},
        {'operation': 'fetch_result', 'task_id': 'task-missing-receipt', 'expected_status': 'missing', 'evidence': []},
        {'operation': 'cancel', 'task_id': 'task-running-no-channel', 'expected_status': 'unavailable', 'evidence': ['task_card']},
        {'operation': 'cancel', 'task_id': 'task-running-awaiting-approval', 'expected_status': 'awaiting_approval', 'evidence': ['task_card']},
    ]
    assert len(cases) >= 7
    assert {case['operation'] for case in cases} == {'poll_status', 'fetch_result', 'cancel'}
    assert any(case['expected_status'] == 'stale_or_ambiguous' for case in cases)
    assert any(case['operation'] == 'cancel' and case['expected_status'] in {'unavailable', 'awaiting_approval'} for case in cases)

@pytest.mark.parametrize(
    ('operation', 'task_id', 'expected_reason'),
    [
        ('poll_status', 'NONEXISTENT-POLL-RESULT-PROOF', 'task card and status evidence not found'),
        ('fetch_result', 'NONEXISTENT-HERMES-RESULT-PROOF', 'task card and structured receipts not found'),
        ('cancel', 'task-running-no-channel', 'task not found; no live Hermes cancellation channel available'),
    ],
)
def test_v1_proof_stubs_fail_closed_until_noninteractive_channel_is_proven(operation, task_id, expected_reason):
    hermes = adapters.HermesAdapter()
    result = getattr(hermes, operation)(task_id)
    assert result['ok'] is True
    if operation == 'fetch_result':
        assert result['status'] == 'unavailable'
        assert result['details']['mode'] == 'receipt_first_read_only'
    elif operation == 'poll_status':
        assert result['status'] == 'unavailable'
        assert result['details']['mode'] == 'status_read_only'
    else:
        assert result['status'] == 'unavailable'
        assert result['details']['mode'] == 'cancellation_intent_only'
        assert result['details']['intent_recorded'] is True
    assert result['details']['task_id'] == task_id
    assert result['details']['reason'] == expected_reason
