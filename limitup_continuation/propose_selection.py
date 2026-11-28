"""
板后雷达 → SELECTION_ENGINE 人工提案硬闸。

Caller: CLI `python -m limitup_continuation.propose_selection`
Reads: output/audit_rules.json
Writes: 仅当晋升门 eligible_for_human_review 时写 output/human_review_proposal.md
永不写入 SELECTION_ENGINE.md / score_v3。
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime

from .config import OUT
from .evolve_rules import (
    ELIGIBLE_STATUS,
    PromotionBlockedError,
    can_propose_selection_engine,
    load_rules,
    require_human_review_gate,
)

PROPOSAL_MD = OUT / "human_review_proposal.md"
SELECTION_ENGINE_FORBIDDEN = (
    "SELECTION_ENGINE.md",
    "score_v3",
    "pipeline_dual_account_v13.py",
)


def draft_human_proposal(kind: str | None) -> str:
    rules = load_rules()
    gate = require_human_review_gate(kind, rules)
    st = rules.get("promotion_gate") or {}
    kg = (st.get("by_kind") or {}).get(kind or "") or {}
    lines = [
        "# 板后雷达 · 人工提案草稿（不进主链）",
        "",
        f"> 生成：{datetime.now().isoformat(timespec='seconds')} ｜ **audit-only**",
        "",
        f"- 闸门：`{ELIGIBLE_STATUS}`",
        f"- kind：`{kind or 'overall'}`",
        f"- 检查：{gate['message']}",
        f"- 分项：{json.dumps(kg, ensure_ascii=False) if kg else 'overall'}",
        "",
        "## 硬约束",
        "",
        "- 本文件 **不是** SELECTION_ENGINE。禁止自动拷贝进主链。",
        "- 须 kaka 审阅后 **手工** 编辑 SELECTION_ENGINE，并升版本。",
        "- `writes_main_chain=False`；本 CLI 拒绝打开/写入下列文件：",
    ]
    for p in SELECTION_ENGINE_FORBIDDEN:
        lines.append(f"  - `{p}`")
    lines += [
        "",
        "## 建议人工核对",
        "",
        "1. 分项命中率与样本是否仍过门（见 `audit_rules.json`）。",
        "2. 嗅探覆盖是否已是全 A 日线（见 `prelimit_coverage.json`）。",
        "3. 通过后只把**一条**可执行规则写入引擎，不要整表灌入。",
        "",
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="板后雷达晋升门检查（不写主链）")
    ap.add_argument(
        "--kind",
        default=None,
        choices=["continuation", "prelimit"],
        help="查分项门；缺省查总体门",
    )
    ap.add_argument(
        "--draft",
        action="store_true",
        help="门开时写 human_review_proposal.md；门关则失败且不写",
    )
    args = ap.parse_args(argv)
    ok, msg = can_propose_selection_engine(args.kind)
    print(msg)
    if not ok:
        print("blocked: 禁止提案 SELECTION_ENGINE")
        return 2
    if args.draft:
        try:
            text = draft_human_proposal(args.kind)
        except PromotionBlockedError as e:
            print(str(e))
            return 2
        OUT.mkdir(parents=True, exist_ok=True)
        PROPOSAL_MD.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {PROPOSAL_MD} （仍须人工；未写 SELECTION_ENGINE）")
    else:
        print("gate open: 允许人工提案。系统不写入 SELECTION_ENGINE。")
        print("加 --draft 仅生成 human_review_proposal.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
