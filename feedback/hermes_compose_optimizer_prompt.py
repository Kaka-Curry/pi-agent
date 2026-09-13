# -*- coding: utf-8 -*-
"""拼接 Hermes 优化器 oneshot prompt（system + brief + task）。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SYSTEM = ROOT / "prompts" / "hermes_optimizer_system.md"
TASK = ROOT / "prompts" / "hermes_optimizer_task.md"
BRIEF = ROOT / "output" / "hermes_eval_brief.md"


def compose_prompt() -> str:
    parts: list[str] = []
    if SYSTEM.exists():
        parts.append(SYSTEM.read_text(encoding="utf-8").strip())
    if BRIEF.exists():
        parts.append("\n\n=== HERMES_EVAL_BRIEF_START ===\n")
        parts.append(BRIEF.read_text(encoding="utf-8").strip())
        parts.append("\n=== HERMES_EVAL_BRIEF_END ===\n")
    else:
        parts.append("\n\n（警告：output/hermes_eval_brief.md 缺失，请先跑 hermes_eval_brief.py）\n")
    if TASK.exists():
        parts.append("\n\n")
        parts.append(TASK.read_text(encoding="utf-8").strip())
    return "\n".join(parts).strip() + "\n"


def main() -> None:
    sys.stdout.write(compose_prompt())


if __name__ == "__main__":
    main()
