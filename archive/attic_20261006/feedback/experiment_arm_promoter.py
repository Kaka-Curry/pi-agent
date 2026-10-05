# -*- coding: utf-8 -*-
"""
Phase 3：按 regime 自动晋升 / 降级 experiment arm。

规则与 prompts/hermes_optimizer_system.md 一致：
  launch → breakout / mix_ret20_30 / v3（overlap 优先）
  trend  → baseline / v3（pick_avg 优先）
  chop   → baseline
  neutral→ baseline / v1 / v2（pick_avg 优先）

运行：
  python feedback/experiment_arm_promoter.py --dry-run
  python feedback/experiment_arm_promoter.py --apply

退出码：0=已切换 arm，3=无变更，1=错误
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

from feedback.arm_promotion_gate import (
    arm_window_metrics,
    gate_arm,
    load_paper_window,
    should_demote_arm,
)
from feedback.paper_ab_engine import ARM_LABELS
from feedback.production_experiment_arm import load_active_arm, save_active_arm

OUTPUT_DIR = ROOT / "output"
BRIEF_JSON = OUTPUT_DIR / "hermes_eval_brief.json"
PROMOTION_LOG = OUTPUT_DIR / "arm_promotion_log.jsonl"

PHASE3_ENABLED = os.environ.get("PHASE3_ARM_PROMOTION", "0").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)

REGIME_CONFIG: dict[str, dict] = {
    "launch": {
        "candidates": [
            "experiment_breakout",
            "experiment_mix_ret20_30",
            "experiment_v3",
        ],
        "metric": "overlap",
        "fallback": "baseline",
    },
    "trend": {
        "candidates": ["experiment_v3", "baseline"],
        "metric": "pick",
        "fallback": "baseline",
    },
    "chop": {
        "candidates": ["baseline"],
        "metric": "pick",
        "fallback": "baseline",
        "force_fallback": True,
    },
    "neutral": {
        "candidates": ["baseline", "experiment_v2", "experiment"],
        "metric": "pick",
        "fallback": "baseline",
    },
    "unknown": {
        "candidates": ["baseline"],
        "metric": "pick",
        "fallback": "baseline",
    },
}


def _load_regime() -> dict:
    if BRIEF_JSON.exists():
        try:
            data = json.loads(BRIEF_JSON.read_text(encoding="utf-8"))
            regime = data.get("regime") or {}
            if isinstance(regime, dict) and regime.get("label"):
                return regime
        except (OSError, json.JSONDecodeError):
            pass
    return {"label": "unknown", "reasons": ["hermes_eval_brief.json 缺失"]}


def _rank_candidates(candidates: list[str], df, metric: str) -> list[str]:
    scored: list[tuple[float, str]] = []
    for arm in candidates:
        stats = arm_window_metrics(arm, df)
        if stats is None:
            scored.append((float("-inf"), arm))
            continue
        key = stats["arm_overlap_avg"] if metric == "overlap" else stats["arm_pick_avg_3d"]
        scored.append((float(key), arm))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [arm for _, arm in scored]


def decide_arm(*, apply: bool = False) -> dict:
    regime = _load_regime()
    label = str(regime.get("label") or "unknown")
    cfg = REGIME_CONFIG.get(label, REGIME_CONFIG["unknown"])
    current = load_active_arm()
    window = load_paper_window()

    result: dict = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "phase3_enabled": PHASE3_ENABLED,
        "regime": label,
        "regime_reasons": regime.get("reasons") or [],
        "current_arm": current,
        "target_arm": current,
        "metric": cfg["metric"],
        "candidates": list(cfg["candidates"]),
        "changed": False,
        "applied": False,
        "action": "hold",
    }

    demote, demote_info = should_demote_arm(current, load_paper_window(5))
    result["demote_check"] = demote_info
    if demote:
        result["target_arm"] = "baseline"
        result["action"] = "demote_to_baseline"
        result["rationale"] = (
            f"生产轨 {current} 近窗 pick_avg 弱于 baseline，回退 baseline"
        )
    elif cfg.get("force_fallback"):
        result["target_arm"] = cfg["fallback"]
        result["action"] = "regime_force_baseline"
        result["rationale"] = f"regime={label}，固定 baseline"
    else:
        ranked = _rank_candidates(cfg["candidates"], window, cfg["metric"])
        result["ranked_candidates"] = ranked
        chosen = None
        gate_trace: list[dict] = []
        for arm in ranked:
            if arm == "baseline":
                chosen = "baseline"
                gate_trace.append({"arm": arm, "passed": True, "note": "baseline"})
                break
            errors, metrics = gate_arm(arm, window, metric=cfg["metric"])
            gate_trace.append(
                {"arm": arm, "passed": not errors, "errors": errors, "metrics": metrics}
            )
            if not errors:
                chosen = arm
                break
        if chosen is None:
            chosen = cfg["fallback"]
            result["action"] = "fallback"
            result["rationale"] = f"regime={label} 候选均未过闸门，回退 {chosen}"
        else:
            result["action"] = "promote" if chosen != current else "hold"
            label_name = ARM_LABELS.get(chosen, chosen)
            result["rationale"] = (
                f"regime={label} metric={cfg['metric']} → {label_name} ({chosen})"
            )
        result["target_arm"] = chosen
        result["gate_trace"] = gate_trace

    if result["target_arm"] != current:
        result["changed"] = True

    if result["changed"] and apply and PHASE3_ENABLED:
        save_active_arm(
            result["target_arm"],
            proposal_id=datetime.now().strftime("%Y-%m-%d"),
            source="phase3_regime_promoter",
            rationale=str(result.get("rationale") or ""),
            regime=label,
        )
        result["applied"] = True
    elif result["changed"] and not PHASE3_ENABLED:
        result["message"] = "Phase 3 关闭（PHASE3_ARM_PROMOTION=0），未写入"

    _log(result)
    return result


def _log(entry: dict) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with PROMOTION_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 3 experiment arm 按 regime 晋升")
    parser.add_argument("--apply", action="store_true", help="写入 active_experiment_arm.json")
    parser.add_argument("--dry-run", action="store_true", help="只输出决策，不写入")
    args = parser.parse_args()

    if not args.apply and not args.dry_run:
        parser.error("请指定 --apply 或 --dry-run")

    result = decide_arm(apply=args.apply)
    print(json.dumps(result, ensure_ascii=False, indent=2))

    if result.get("applied"):
        sys.exit(0)
    if result.get("changed") and args.dry_run:
        sys.exit(0)
    sys.exit(3)


if __name__ == "__main__":
    main()
