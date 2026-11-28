#!/usr/bin/env python3
"""Deterministic control-plane task policy evaluator (v0)."""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_POLICY = ROOT / 'policies' / 'polaris_automation_policy_v0.json'

def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding='utf-8'))

def evaluate_task(task: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    reasons: list[str] = []
    required = ['task_id', 'risk_class', 'allowed_paths', 'allowed_actions', 'prohibited_domains']
    missing = [name for name in required if not task.get(name)]
    risk = task.get('risk_class')
    protected = set(policy.get('protected_domains', []))
    prohibited = set(task.get('prohibited_domains', []))
    requested_domains = set(task.get('requested_domains', []))
    prohibited_actions = set(task.get('prohibited_actions', []))
    requested_actions = set(task.get('requested_actions', []))
    if missing: reasons.append('missing_required_task_fields')
    if risk not in policy.get('risk_classes', {}): reasons.append('unknown_risk_class')
    if protected & requested_domains: reasons.append('protected_domain_requested')
    if prohibited_actions & requested_actions: reasons.append('prohibited_action_requested')
    if task.get('executor_escalation_required') and not task.get('executor_escalation_approved'):
        reasons.append('unapproved_executor_escalation')
    if reasons:
        decision = 'denied' if any(x in reasons for x in ('protected_domain_requested','prohibited_action_requested','missing_required_task_fields','unknown_risk_class')) else 'awaiting_approval'
    elif risk in {'A','B'} and task.get('execution_authorized') is True:
        decision = 'auto_execute'
    else:
        decision = 'awaiting_approval'
    return {
        'task_id': task.get('task_id'),
        'policy_id': policy.get('policy_id'),
        'decision': decision,
        'reason_codes': reasons or ['risk_class_auto_execution' if decision == 'auto_execute' else 'human_approval_required'],
        'evaluated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'risk_class': risk,
        'executor_eligible': decision == 'auto_execute'
    }

def main() -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('task_card', type=Path)
    parser.add_argument('--policy', type=Path, default=DEFAULT_POLICY)
    args = parser.parse_args()
    print(json.dumps(evaluate_task(load_json(args.task_card), load_json(args.policy)), ensure_ascii=False, indent=2))
    return 0

if __name__ == '__main__': raise SystemExit(main())
