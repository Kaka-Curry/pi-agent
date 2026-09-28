#!/usr/bin/env python3
"""gate 4 结构化判据 · 只读复核器（owner 裁定 · PPX 2026-09-28 回执 9甲）。

背景
----
`feedback/trading_agents_lens.py` 的 `_debate_local()` 标签字面 `ollama_debate`
曾同时承担「本地辩论发生了」的叙述作用与「full 图失败了」的判定作用。两者必须
解耦：字面命中 ≠ 发生降级，字面消失 ≠ full 图成功。本复核器**只认结构化字段**：

    mode                         顶层模式（local / full）
    rows[].mode                  行内模式（full / research_incomplete）
    rows[].decision              行内裁决
    rows[].full_graph.status     整图结果（ok / runtime_error / …）
    gates.gate4.*                透镜自出的结构化结论

判定规则
--------
    PASS ⇔ 行内 mode 全部 ∈ {full, research_incomplete}
           且凡带 `local_debate_non_authoritative` 的行都显式 `authoritative: false`
           且 `gates.gate4.literal_grep_forbidden is true`
           且 `gates.gate4.criterion == "structured_fields_only"`

任一不满足 = FAIL(exit 1)。产物缺失/不可解析 = exit 2（fail-closed，不静默通过）。
本件**只读**：不写任何产出、不调用网络、不执行交易/持仓/评分/发布链路。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
DEFAULT_JSON = REPO / "output" / "trading_agents_lens.json"

ROW_MODES_OK = {"full", "research_incomplete"}
CRITERION = "structured_fields_only"


def evaluate(payload: dict[str, Any]) -> dict[str, Any]:
    """从结构化字段重算 gate 4 结论（独立于透镜自出的 gates.gate4）。"""
    rows = payload.get("rows") or []
    row_modes = [str((r or {}).get("mode")) for r in rows]
    literal_hits = sum(1 for m in row_modes if m == "ollama_debate")
    problems: list[str] = []

    invalid = sorted({m for m in row_modes if m not in ROW_MODES_OK})
    if invalid:
        problems.append(f"行内 mode 非受控值：{invalid}")

    for r in rows:
        blk = (r or {}).get("local_debate_non_authoritative")
        if blk and blk.get("authoritative") is not False:
            problems.append(f"{ (r or {}).get('ts_code') } 本地辩论块缺 authoritative:false")

    gate = ((payload.get("gates") or {}).get("gate4")) or {}
    if not gate:
        problems.append("缺少 gates.gate4（透镜未出结构化结论）")
    else:
        if gate.get("criterion") != CRITERION:
            problems.append(f"gates.gate4.criterion != {CRITERION}（实为 {gate.get('criterion')!r}）")
        if gate.get("literal_grep_forbidden") is not True:
            problems.append("gates.gate4.literal_grep_forbidden 非 true")
        recomputed = bool(not invalid and not any(
            (r or {}).get("local_debate_non_authoritative")
            and r["local_debate_non_authoritative"].get("authoritative") is not False
            for r in rows
        ))
        if bool(gate.get("passed")) != recomputed:
            problems.append(
                f"gates.gate4.passed({gate.get('passed')}) 与只读重算({recomputed}) 不一致"
            )
        # 字面仅作诊断：命中数不得参与结论
        if bool(gate.get("passed")) and literal_hits and gate.get("applicable"):
            pass  # 允许字面存在且判 PASS —— 正是「字面不作判据」的证据

    return {
        "criterion": CRITERION,
        "source": "structured_fields_only",
        "n_rows": len(rows),
        "row_modes": sorted(set(row_modes)),
        "literal_label_matches": literal_hits,
        "literal_used_as_criterion": False,
        "problems": problems,
        "passed": not problems,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=str(DEFAULT_JSON), help="透镜 JSON 产物路径")
    args = ap.parse_args()

    path = Path(args.json)
    if not path.is_file():
        print(f"[gate4] 产物缺失：{path} ⇒ FAIL-CLOSED exit 2", file=sys.stderr)
        return 2
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - 只读复核，任何异常都 fail-closed
        print(f"[gate4] 产物不可解析：{exc} ⇒ exit 2", file=sys.stderr)
        return 2

    verdict = evaluate(payload)
    print(json.dumps(verdict, ensure_ascii=False, indent=2))
    if not verdict["passed"]:
        for p in verdict["problems"]:
            print(f"[gate4] FAIL: {p}", file=sys.stderr)
        return 1
    print("[gate4] PASS（结构化字段判据；字面命中不影响结论）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
