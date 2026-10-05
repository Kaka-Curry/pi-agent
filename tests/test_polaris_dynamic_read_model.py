from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / 'control_plane/runtime/polaris_dashboard.py'

spec = importlib.util.spec_from_file_location('polaris_dashboard', MODULE_PATH)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


class PolarisDynamicReadModelTests(unittest.TestCase):
    def test_build_state_has_expected_sections(self) -> None:
        state = module.build_state()
        self.assertEqual(state['mode'], 'local-static-first')
        self.assertTrue({'overview', 'tasks', 'receipts', 'runtime', 'task_board', 'agent_activity', 'agent_slots', 'health'} <= set(state))

    def test_state_contains_current_task_card(self) -> None:
        state = module.build_state()
        task_ids = {item['id'] for item in state['tasks']['items']}
        self.assertIn('20260925_polaris_dynamic_control_plane_v1a', task_ids)
        self.assertEqual(state['overview']['task_count'], state['tasks']['count'])

    def test_receipts_grouping_shape(self) -> None:
        receipts = module.scan_receipts()
        self.assertGreaterEqual(receipts['count'], 0)
        self.assertIsInstance(receipts['by_task'], dict)

    def test_agent_slots_shape_and_canonical_entries(self) -> None:
        state = module.build_state()
        agent_slots = state['agent_slots']
        self.assertIn('slots', agent_slots)
        self.assertIn('schema_source', agent_slots)
        self.assertTrue(agent_slots['schema_source'].endswith('control_plane/runtime/POLARIS_AGENT_SLOT_SCHEMA_V1C.md'))
        slots = agent_slots['slots']
        self.assertGreaterEqual(agent_slots['count'], 5)
        self.assertEqual(agent_slots['count'], len(slots))
        required_fields = {
            'slot_id', 'agent_key', 'display_name', 'role', 'status', 'status_reason',
            'current_task', 'handoff', 'capabilities', 'evidence', 'inspector', 'updated_at'
        }
        for slot in slots:
            self.assertTrue(required_fields <= set(slot))
            self.assertIsInstance(slot['capabilities'], list)
            self.assertIsInstance(slot['handoff'], dict)
            self.assertIsInstance(slot['evidence'], dict)
            self.assertIsInstance(slot['inspector'], dict)
        by_slot = {slot['slot_id']: slot for slot in slots}
        self.assertTrue({'perplexity', 'hermes', 'pi_agent', 'cursor', 'workbuddy'} <= set(by_slot))
        perplexity = by_slot['perplexity']
        self.assertEqual(perplexity['role'], 'controller')
        self.assertIn(perplexity['status'], {'active', 'idle', 'waiting'})
        # 2026-09-27 role realignment: the designer slot holds no execution grant, so no executing-lane card
        # may be attributed to it, and no stale .promoted shadow may be surfaced as anybody's current task.
        self.assertIsNotNone(perplexity['current_task'])
        self.assertNotIn('/executing/', perplexity['current_task']['path'])
        self.assertEqual(by_slot['cursor']['role'], 'editor_adapter')
        for slot in slots:
            current = slot['current_task']
            if not current:
                continue
            self.assertFalse(current['path'].endswith('.promoted'))
            if '/executing/' in current['path']:
                self.assertEqual(slot['slot_id'], 'cursor')
        v1c_copies = [item for item in state['tasks']['items'] if item['id'] == '20260926_polaris_control_panel_v1c_agent_slots']
        self.assertTrue(v1c_copies)
        for copy in v1c_copies:
            self.assertEqual(copy['execution_agent'], 'Cursor')
        self.assertIn('control_plane/runtime/polaris_dashboard.state.json', perplexity['evidence']['related_runtime_artifacts'])
        hermes = by_slot['hermes']
        self.assertEqual(hermes['role'], 'bridge')
        self.assertIn(hermes['handoff']['state'], {'informational_only', 'waiting_on_other_agent', 'handoff_ready', 'blocked', 'not_required'})

    def test_health_is_local_static_first(self) -> None:
        state = module.build_state()
        health = state['health']
        self.assertEqual(health['mode'], 'local-static-first')
        self.assertTrue(health['static_html']['path'].endswith('control_plane/runtime/polaris_dashboard.static.html'))
        self.assertTrue(health['derived_state']['path'].endswith('control_plane/runtime/polaris_dashboard.state.json'))
        capability_names = {item['name'] for item in health['capabilities']}
        self.assertIn('localhost_bind', capability_names)
        bind_cap = next(item for item in health['capabilities'] if item['name'] == 'localhost_bind')
        self.assertIn(bind_cap['status'], {'ok', 'warn'})

    def test_rebuild_artifacts_writes_files(self) -> None:
        tmp_path = ROOT / 'tests' / '.tmp_polaris_dynamic_read_model'
        tmp_path.mkdir(parents=True, exist_ok=True)
        # Redirect through the module's own entry point. Hand-repointing the constants is exactly
        # what used to leave the validation report being written into the canonical runtime dir.
        previous = module.set_artifact_dir(tmp_path)
        try:
            state = module.rebuild_artifacts()
            self.assertTrue(module.STATE_JSON.exists())
            self.assertTrue(module.HEALTH_JSON.exists())
            self.assertTrue(module.STATIC_HTML.exists())
            self.assertTrue(module.VALIDATION_REPORT_JSON.exists())
            self.assertEqual(module.VALIDATION_REPORT_JSON.parent, tmp_path)
            payload = json.loads(module.STATE_JSON.read_text(encoding='utf-8'))
            health = json.loads(module.HEALTH_JSON.read_text(encoding='utf-8'))
            html = module.STATIC_HTML.read_text(encoding='utf-8')
            self.assertEqual(payload['generated_at'], state['generated_at'])
            self.assertIn('agent_slots', payload)
            self.assertGreaterEqual(payload['agent_slots']['count'], 5)
            self.assertEqual(health['mode'], 'local-static-first')
            self.assertIn('Polaris Dynamic Control Plane', html)
        finally:
            for kind, original in previous.items():
                setattr(module, module.ARTIFACT_CONSTANTS[kind], original)
            for child in list(tmp_path.glob('*')) + [item for item in tmp_path.glob('.*') if item.is_file()]:
                child.unlink()
            tmp_path.rmdir()


if __name__ == '__main__':
    unittest.main()
