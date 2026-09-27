"""Integration checks for the Polaris v1-C read-only agent-slot model."""
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SLOTS_PATH = REPO_ROOT / 'control_plane' / 'runtime' / 'polaris_agent_slots.v1c.json'
SCHEMA_PATH = REPO_ROOT / 'control_plane' / 'runtime' / 'POLARIS_AGENT_SLOT_SCHEMA_V1C.md'

REQUIRED_SLOT_FIELDS = {
    'schema_version', 'slot_id', 'agent_key', 'display_name', 'role', 'status',
    'status_reason', 'current_task', 'evidence', 'capabilities', 'handoff',
    'inspector', 'source', 'updated_at',
}
REQUIRED_TASK_FIELDS = {'task_id', 'title', 'status', 'task_mode', 'path'}
REQUIRED_EVIDENCE_FIELDS = {'receipt_paths', 'runtime_artifact_paths', 'summary'}
REQUIRED_CAPABILITY_FIELDS = {'key', 'label', 'availability', 'detail'}
REQUIRED_HANDOFF_FIELDS = {'state', 'target_agent_key', 'reason', 'handoff_artifact_path'}
REQUIRED_INSPECTOR_FIELDS = {'summary', 'highlights', 'labels'}
REQUIRED_SOURCE_FIELDS = {'authority_paths', 'derived_at'}

ALLOWED_ROLES = {'controller', 'bridge', 'investment_adapter', 'editor_adapter', 'ops_adapter', 'future_adapter'}
ALLOWED_STATUSES = {'active', 'idle', 'waiting', 'blocked', 'unavailable'}
ALLOWED_AVAILABILITY = {'available', 'limited', 'unavailable'}
ALLOWED_HANDOFF_STATES = {'not_required', 'waiting_on_other_agent', 'handoff_ready', 'blocked', 'informational_only'}
EXPECTED_STARTER_KEYS = {'perplexity', 'hermes', 'pi_agent', 'cursor', 'workbuddy'}


def load_slots():
    return json.loads(SLOTS_PATH.read_text(encoding='utf-8'))


def assert_repo_relative_paths(paths):
    for value in paths:
        assert isinstance(value, str) and value
        assert not value.startswith('/')
        assert '://' not in value
        assert not Path(value).is_absolute()


def test_schema_document_and_read_model_exist():
    assert SCHEMA_PATH.is_file()
    assert SLOTS_PATH.is_file()


def test_top_level_contract_and_starter_adapter_set():
    model = load_slots()
    assert model['schema_version'] == '1.0'
    assert isinstance(model['generated_from'], list) and model['generated_from']
    assert_repo_relative_paths(model['generated_from'])
    assert isinstance(model['slots'], list) and model['slots']
    assert {slot['agent_key'] for slot in model['slots']} == EXPECTED_STARTER_KEYS


def test_each_slot_has_complete_and_unique_identity_contract():
    model = load_slots()
    slot_ids = [slot['slot_id'] for slot in model['slots']]
    agent_keys = [slot['agent_key'] for slot in model['slots']]
    assert len(slot_ids) == len(set(slot_ids))
    assert len(agent_keys) == len(set(agent_keys))

    for slot in model['slots']:
        assert REQUIRED_SLOT_FIELDS <= set(slot)
        assert slot['schema_version'] == model['schema_version']
        assert slot['slot_id'] == slot['slot_id'].lower()
        assert slot['agent_key'] == slot['agent_key'].lower()
        assert slot['display_name']
        assert slot['role'] in ALLOWED_ROLES
        assert slot['status'] in ALLOWED_STATUSES
        assert slot['status_reason']
        assert slot['updated_at'].endswith('+00:00')


def test_current_task_linkage_is_complete_when_present():
    for slot in load_slots()['slots']:
        task = slot['current_task']
        if task is None:
            continue
        assert REQUIRED_TASK_FIELDS <= set(task)
        assert task['task_id'] and task['title'] and task['status'] and task['task_mode']
        assert_repo_relative_paths([task['path']])
        assert (REPO_ROOT / task['path']).is_file()


def test_evidence_capabilities_handoff_inspector_and_source_are_complete():
    for slot in load_slots()['slots']:
        evidence = slot['evidence']
        assert REQUIRED_EVIDENCE_FIELDS <= set(evidence)
        assert_repo_relative_paths(evidence['receipt_paths'] + evidence['runtime_artifact_paths'])
        assert evidence['summary']

        assert isinstance(slot['capabilities'], list) and slot['capabilities']
        for capability in slot['capabilities']:
            assert REQUIRED_CAPABILITY_FIELDS <= set(capability)
            assert capability['availability'] in ALLOWED_AVAILABILITY
            assert capability['key'] and capability['label'] and capability['detail']

        handoff = slot['handoff']
        assert REQUIRED_HANDOFF_FIELDS <= set(handoff)
        assert handoff['state'] in ALLOWED_HANDOFF_STATES
        assert handoff['reason']
        if handoff['target_agent_key'] is not None:
            assert handoff['target_agent_key'] in EXPECTED_STARTER_KEYS
        if handoff['handoff_artifact_path'] is not None:
            assert_repo_relative_paths([handoff['handoff_artifact_path']])

        inspector = slot['inspector']
        assert REQUIRED_INSPECTOR_FIELDS <= set(inspector)
        assert inspector['summary']
        assert isinstance(inspector['highlights'], list)
        assert isinstance(inspector['labels'], list)

        source = slot['source']
        assert REQUIRED_SOURCE_FIELDS <= set(source)
        assert_repo_relative_paths(source['authority_paths'])
        assert source['derived_at'].endswith('+00:00')


def test_pi_agent_contract_is_explicitly_non_executing():
    pi_slot = next(slot for slot in load_slots()['slots'] if slot['agent_key'] == 'pi_agent')
    assert pi_slot['role'] == 'investment_adapter'
    details = ' '.join(item['detail'] for item in pi_slot['capabilities']).lower()
    highlights = ' '.join(pi_slot['inspector']['highlights']).lower()
    assert 'cannot trade' in details
    assert 'no capital movement' in highlights
