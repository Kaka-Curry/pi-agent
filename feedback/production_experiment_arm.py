# -*- coding: utf-8 -*-
"""生产链路 experiment arm 读写（Hermes Phase 2 闸门写入，signal_demo 读取）。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from feedback.paper_ab_engine import ARM_SCORE_KWARGS, ARMS, PAPER_ONLY_ARMS

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "output"
ACTIVE_ARM_JSON = OUTPUT_DIR / "active_experiment_arm.json"
DEFAULT_ARM = "baseline"
# ML 等旁路臂仅 paper 对照，不可写入生产 active arm
PRODUCTION_ARMS = tuple(a for a in ARMS if a not in PAPER_ONLY_ARMS)


def experiment_mode_for_arm(arm: str | None) -> str | None:
    if not arm or arm == "baseline":
        return None
    kw = ARM_SCORE_KWARGS.get(arm) or {}
    return kw.get("experiment_mode")


def load_active_arm() -> str:
    if not ACTIVE_ARM_JSON.exists():
        return DEFAULT_ARM
    try:
        data = json.loads(ACTIVE_ARM_JSON.read_text(encoding="utf-8"))
        arm = str(data.get("arm") or DEFAULT_ARM)
        return arm if arm in PRODUCTION_ARMS else DEFAULT_ARM
    except (OSError, json.JSONDecodeError, TypeError):
        return DEFAULT_ARM


def load_active_arm_record() -> dict:
    if not ACTIVE_ARM_JSON.exists():
        return {"arm": DEFAULT_ARM, "experiment_mode": None, "source": "default"}
    try:
        return json.loads(ACTIVE_ARM_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"arm": DEFAULT_ARM, "experiment_mode": None, "source": "default"}


def save_active_arm(
    arm: str,
    *,
    proposal_id: str | None = None,
    source: str = "hermes_apply",
    rationale: str | None = None,
    regime: str | None = None,
) -> dict:
    if arm not in PRODUCTION_ARMS:
        raise ValueError(f"非法 experiment arm: {arm}")
    payload = {
        "arm": arm,
        "experiment_mode": experiment_mode_for_arm(arm),
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": source,
        "proposal_id": proposal_id,
        "rationale": (rationale or "")[:240] or None,
    }
    if regime:
        payload["regime"] = regime
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    ACTIVE_ARM_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return payload
