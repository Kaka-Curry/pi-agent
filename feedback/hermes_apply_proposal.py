# -*- coding: utf-8 -*-
"""
Hermes 提案闸门（Phase 2）。

校验 schema + paper_ab walk-forward 子集 → 写入 score_v2_weights.json / active_experiment_arm.json。

运行：
  python feedback/hermes_apply_proposal.py --dry-run
  python feedback/hermes_apply_proposal.py --today
  python feedback/hermes_apply_proposal.py --proposal output/hermes_proposals/2026-06-06.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from feedback.arm_promotion_gate import gate_arm
from feedback.production_experiment_arm import PRODUCTION_ARMS, load_active_arm, save_active_arm
from scoring_config import V2_WEIGHT_DEFAULTS

OUTPUT_DIR = ROOT / "output"
PROPOSAL_DIR = OUTPUT_DIR / "hermes_proposals"
REVIEW_MD = OUTPUT_DIR / "hermes_daily_review.md"
SCORE_WEIGHTS_JSON = OUTPUT_DIR / "score_v2_weights.json"
APPLY_LOG = OUTPUT_DIR / "hermes_apply_log.jsonl"

WEIGHT_KEYS = ("trend", "pullback", "vol", "ram")
CTA_KEYS = ("enabled", "blend_weight", "sharpe_min", "require_backtest")
MAX_WEIGHT_DELTA = 0.10
PHASE2_ENABLED = os.environ.get("HERMES_PHASE2", "0").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)


def _load_proposal(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _current_weights() -> dict[str, float]:
    if SCORE_WEIGHTS_JSON.exists():
        try:
            data = json.loads(SCORE_WEIGHTS_JSON.read_text(encoding="utf-8"))
            w = data.get("weights") or {}
            return {k: float(w[k]) for k in WEIGHT_KEYS if k in w}
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass
    return dict(V2_WEIGHT_DEFAULTS)


def _proposal_has_mutations(changes: dict) -> bool:
    if changes.get("score_v2_weights"):
        return True
    if changes.get("cta"):
        return True
    if changes.get("experiment_arm") is not None:
        return True
    if changes.get("stance_override"):
        return True
    return False


def validate_proposal(proposal: dict) -> list[str]:
    errors: list[str] = []

    if not proposal.get("proposal_id"):
        errors.append("缺少 proposal_id")
    if proposal.get("regime") not in ("launch", "trend", "chop", "neutral", None):
        errors.append(f"非法 regime: {proposal.get('regime')}")

    confidence = proposal.get("confidence")
    if confidence not in ("low", "mid", "high", None):
        errors.append(f"非法 confidence: {confidence}")

    changes = proposal.get("changes") or {}
    arm = changes.get("experiment_arm")
    if arm is not None and arm not in PRODUCTION_ARMS:
        errors.append(f"experiment_arm 不在生产白名单: {arm}")

    weights = changes.get("score_v2_weights")
    if weights is not None:
        if not isinstance(weights, dict):
            errors.append("score_v2_weights 必须是对象")
        else:
            for k in WEIGHT_KEYS:
                if k not in weights:
                    errors.append(f"score_v2_weights 缺少 {k}")
            try:
                vals = [float(weights[k]) for k in WEIGHT_KEYS]
            except (TypeError, ValueError):
                errors.append("score_v2_weights 含非数字")
            else:
                if any(v < 0 or v > 1 for v in vals):
                    errors.append("权重须在 [0,1]")
                s = sum(vals)
                if abs(s - 1.0) > 0.02:
                    errors.append(f"权重和应为 1，当前 {s:.4f}")
                cur = _current_weights()
                for k in WEIGHT_KEYS:
                    delta = abs(float(weights[k]) - cur.get(k, 0))
                    if delta > MAX_WEIGHT_DELTA + 1e-6:
                        errors.append(f"{k} 日变化 {delta:.3f} 超过上限 {MAX_WEIGHT_DELTA}")

    cta = changes.get("cta")
    if cta is not None and isinstance(cta, dict):
        for k, v in cta.items():
            if k not in CTA_KEYS:
                errors.append(f"cta 非法键: {k}")
            if k == "blend_weight" and v is not None:
                fv = float(v)
                if fv < 0 or fv > 0.5:
                    errors.append("cta.blend_weight 建议在 [0, 0.5]")

    stance = changes.get("stance_override")
    if stance is not None and stance not in ("defensive", "neutral", "aggressive"):
        errors.append(f"非法 stance_override: {stance}")

    return errors


def gate_proposal(proposal: dict) -> tuple[list[str], dict]:
    """Phase 2 walk-forward / confidence 闸门。"""
    errors: list[str] = []
    metrics: dict = {}

    confidence = proposal.get("confidence") or "low"
    changes = proposal.get("changes") or {}

    if not _proposal_has_mutations(changes):
        metrics["mutation"] = "none"
        return errors, metrics

    if confidence == "low":
        errors.append("confidence=low：不自动写入生产（仅记录 review）")

    arm = changes.get("experiment_arm")
    if arm is not None and arm != load_active_arm():
        arm_errors, arm_metrics = _gate_experiment_arm(proposal, arm)
        errors.extend(arm_errors)
        metrics.update(arm_metrics)

    if changes.get("score_v2_weights") or changes.get("cta") or changes.get("stance_override"):
        if confidence == "low":
            pass  # already blocked
        elif not proposal.get("rollback_if"):
            errors.append("权重/CTA/姿态变更须填写 rollback_if")

    return errors, metrics


def _gate_experiment_arm(proposal: dict, arm: str) -> tuple[list[str], dict]:
    expected = str(proposal.get("expected_metric") or "").lower()
    if "overlap" in expected:
        metric = "overlap"
    elif expected:
        metric = "pick"
    else:
        metric = "auto"
    errors, metrics = gate_arm(arm, metric=metric)
    if "valid_days" in metrics:
        metrics["gate_valid_days"] = metrics.pop("valid_days")
    return errors, metrics


def _load_score_weights_payload() -> dict:
    if SCORE_WEIGHTS_JSON.exists():
        try:
            data = json.loads(SCORE_WEIGHTS_JSON.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    from scoring_config import CTA_BLEND_ENABLED, CTA_BLEND_WEIGHT, CTA_SHARPE_MIN_FOR_RANK

    return {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "stance": "neutral",
        "weights": dict(V2_WEIGHT_DEFAULTS),
        "reason": "默认权重",
        "cta": {
            "enabled": CTA_BLEND_ENABLED,
            "blend_weight": CTA_BLEND_WEIGHT,
            "sharpe_min": CTA_SHARPE_MIN_FOR_RANK,
            "require_backtest": False,
        },
    }


def _write_score_weights(proposal: dict, changes: dict) -> bool:
    touched = False
    payload = _load_score_weights_payload()
    weights = changes.get("score_v2_weights")
    if weights:
        payload["weights"] = {k: round(float(weights[k]), 4) for k in WEIGHT_KEYS}
        touched = True
    cta = changes.get("cta")
    if isinstance(cta, dict) and cta:
        cur = dict(payload.get("cta") or {})
        for k, v in cta.items():
            if v is not None:
                cur[k] = v
        payload["cta"] = cur
        touched = True
    stance = changes.get("stance_override")
    if stance:
        payload["stance"] = stance
        touched = True
    if not touched:
        return False
    payload["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload["reason"] = f"hermes:{proposal.get('proposal_id')} {(proposal.get('rationale') or '')[:120]}"
    payload["hermes_proposal_id"] = proposal.get("proposal_id")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    SCORE_WEIGHTS_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return True


def _log(entry: dict) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with APPLY_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def apply_proposal(proposal: dict) -> dict:
    schema_errors = validate_proposal(proposal)
    gate_errors, gate_metrics = gate_proposal(proposal)
    errors = schema_errors + gate_errors

    changes = proposal.get("changes") or {}
    result: dict = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "proposal_id": proposal.get("proposal_id"),
        "valid": not errors,
        "schema_errors": schema_errors,
        "gate_errors": gate_errors,
        "gate_metrics": gate_metrics,
        "errors": errors,
        "applied": False,
        "phase2_enabled": PHASE2_ENABLED,
        "mutations": [],
    }

    if errors:
        _log(result)
        return result

    if not _proposal_has_mutations(changes):
        result["message"] = "无变更项，跳过写入"
        _log(result)
        return result

    if not PHASE2_ENABLED:
        result["message"] = "Phase 2 关闭（HERMES_PHASE2=0），校验通过但未写入"
        _log(result)
        return result

    applied_any = False
    if _write_score_weights(proposal, changes):
        applied_any = True
        result["mutations"].append("score_v2_weights")

    arm = changes.get("experiment_arm")
    if arm is not None and arm != load_active_arm():
        save_active_arm(
            arm,
            proposal_id=str(proposal.get("proposal_id")),
            rationale=str(proposal.get("rationale") or ""),
        )
        applied_any = True
        result["mutations"].append("experiment_arm")
        result["active_arm"] = arm

    result["applied"] = applied_any
    result["message"] = "已写入生产" if applied_any else "校验通过但无实际 diff"
    _log(result)
    return result


def _find_today_proposal() -> Path | None:
    today = datetime.now().strftime("%Y-%m-%d")
    path = PROPOSAL_DIR / f"{today}.json"
    if path.exists():
        return path
    if not PROPOSAL_DIR.exists():
        return None
    files = sorted(PROPOSAL_DIR.glob("*.json"))
    return files[-1] if files else None


def _is_silent_day() -> bool:
    if not REVIEW_MD.exists():
        return False
    text = REVIEW_MD.read_text(encoding="utf-8")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return bool(lines) and lines[-1] == "[SILENT]"


def main() -> None:
    parser = argparse.ArgumentParser(description="Hermes 提案闸门")
    parser.add_argument("--proposal", type=Path, help="提案 JSON 路径")
    parser.add_argument("--today", action="store_true", help="应用今日（或最新）提案")
    parser.add_argument("--dry-run", action="store_true", help="扫描 proposal 目录并校验")
    args = parser.parse_args()

    exit_code = 0

    if args.today:
        if _is_silent_day():
            print("今日 review 为 [SILENT]，跳过 apply")
            sys.exit(3)
        path = _find_today_proposal()
        if path is None:
            print("无提案文件（Hermes 未产出 JSON 或仅写了 review）")
            sys.exit(3)
        paths = [path]
    elif args.proposal:
        paths = [args.proposal]
    elif args.dry_run:
        PROPOSAL_DIR.mkdir(parents=True, exist_ok=True)
        paths = sorted(PROPOSAL_DIR.glob("*.json"))
    else:
        parser.error("请指定 --proposal、--today 或 --dry-run")

    if not paths:
        print("无提案文件")
        sys.exit(3)

    last_result: dict | None = None
    for path in paths:
        print(f"\n--- {path} ---")
        try:
            proposal = _load_proposal(path)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"读取失败: {exc}")
            exit_code = 1
            continue
        last_result = apply_proposal(proposal)
        print(json.dumps(last_result, ensure_ascii=False, indent=2))

    if last_result is None:
        sys.exit(1)
    if not last_result.get("valid"):
        sys.exit(1)
    if last_result.get("applied"):
        sys.exit(0)
    sys.exit(3)


if __name__ == "__main__":
    main()
