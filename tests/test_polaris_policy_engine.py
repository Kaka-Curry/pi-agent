import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "control_plane" / "runtime"))

from polaris_policy_engine import evaluate_task

POLICY = json.loads(
    (ROOT / "control_plane" / "policies" / "polaris_automation_policy_v0.json").read_text(
        encoding="utf-8"
    )
)
PROTECTED = ["holdings", "trading", "scoring_math", "production_scheduling", "publish_policy"]


def task_card(risk_class: str, **overrides):
    card = {
        "task_id": f"test-{risk_class.lower()}",
        "risk_class": risk_class,
        "allowed_paths": ["control_plane/runtime/"],
        "allowed_actions": ["read"],
        "prohibited_domains": PROTECTED,
        "prohibited_actions": ["execute trades", "move capital"],
        "requested_domains": [],
        "requested_actions": [],
        "execution_authorized": True,
    }
    card.update(overrides)
    return card


def test_risk_class_a_is_auto_executable_when_authorized_and_in_scope():
    result = evaluate_task(task_card("A"), POLICY)
    assert result["decision"] == "auto_execute"
    assert result["executor_eligible"] is True
    assert result["reason_codes"] == ["risk_class_auto_execution"]


def test_risk_class_b_is_auto_executable_when_authorized_and_in_scope():
    result = evaluate_task(task_card("B"), POLICY)
    assert result["decision"] == "auto_execute"
    assert result["executor_eligible"] is True
    assert result["reason_codes"] == ["risk_class_auto_execution"]


def test_risk_class_c_requires_human_approval():
    result = evaluate_task(task_card("C"), POLICY)
    assert result["decision"] == "awaiting_approval"
    assert result["executor_eligible"] is False
    assert result["reason_codes"] == ["human_approval_required"]


def test_risk_class_d_requires_human_approval():
    result = evaluate_task(task_card("D"), POLICY)
    assert result["decision"] == "awaiting_approval"
    assert result["executor_eligible"] is False
    assert result["reason_codes"] == ["human_approval_required"]


def test_a_or_b_without_execution_authorization_requires_approval():
    result = evaluate_task(task_card("B", execution_authorized=False), POLICY)
    assert result["decision"] == "awaiting_approval"
    assert result["executor_eligible"] is False


def test_protected_domain_is_denied_even_for_risk_class_a():
    result = evaluate_task(task_card("A", requested_domains=["trading"]), POLICY)
    assert result["decision"] == "denied"
    assert "protected_domain_requested" in result["reason_codes"]
    assert result["executor_eligible"] is False


def test_prohibited_action_is_denied_even_for_risk_class_b():
    result = evaluate_task(task_card("B", requested_actions=["execute trades"]), POLICY)
    assert result["decision"] == "denied"
    assert "prohibited_action_requested" in result["reason_codes"]
    assert result["executor_eligible"] is False


def test_unknown_risk_class_is_denied():
    result = evaluate_task(task_card("X"), POLICY)
    assert result["decision"] == "denied"
    assert "unknown_risk_class" in result["reason_codes"]


def test_missing_required_fields_is_denied():
    incomplete = task_card("A")
    del incomplete["allowed_actions"]
    result = evaluate_task(incomplete, POLICY)
    assert result["decision"] == "denied"
    assert "missing_required_task_fields" in result["reason_codes"]


def test_unapproved_executor_escalation_requires_approval():
    result = evaluate_task(task_card("A", executor_escalation_required=True), POLICY)
    assert result["decision"] == "awaiting_approval"
    assert result["reason_codes"] == ["unapproved_executor_escalation"]
    assert result["executor_eligible"] is False
