#!/usr/bin/env python3
"""验收门② **重判**（v2 判据）——只读既有产物，不重跑。

依据：PPX v5 回执（2026-09-28 夜）——**R1=甲**（`status=ok` 认定为 full 图成功态；以只增不改方式
追加「gate②-v2：ok 或 success 均为成功态」判据、保留历史原始判定与重判记录）；**R2=甲**（常规/云端
路线保留 1800 s；本地 qwen3:14b 单列「本地模型路线不适用该预算」，单票上限 5400 s；明确 Top10 全量
运行不可作日链方案）。

做法：读 `e2e_full_<date>/trading_agents_lens.json` + 原判定件；按 v2 判据复算；写
`ACCEPTANCE_VERDICT_<date>_V2.md`，并把「重判记录」**追加**到原判定件末尾（原 FAIL 逐字保留）。
"""
from __future__ import annotations

import json
import pathlib
import re

SC = pathlib.Path("/Users/kaka/.hermes/cache/scratch/ta_full_run")
DATE = "20260928"
BUDGET_S, LOCAL_CAP_S = 1800, 5400
STATUS_OK = ("ok", "success")
LOCAL_HINTS = ("qwen", "ollama", "localhost", "127.0.0.1", "local")

js = SC / f"e2e_full_{DATE}/trading_agents_lens.json"
doc = json.loads(js.read_text(encoding="utf-8"))
rows = doc.get("rows") or []
r0 = rows[0] if rows else {}
fg = r0.get("full_graph") or {}
prov = doc.get("provenance") or {}
raw = json.dumps(doc, ensure_ascii=False)
llm = prov.get("llm")
llm_s = json.dumps(llm, ensure_ascii=False).lower()
is_local = any(h in llm_s for h in LOCAL_HINTS)

# 墙钟：优先用产物内 provenance.elapsed_s（图内计时），并读原判定件里跑器计时做对照
elapsed = float(prov.get("elapsed_s") or 0.0)
orig = SC / f"ACCEPTANCE_VERDICT_{DATE}.md"
orig_txt = orig.read_text(encoding="utf-8") if orig.is_file() else ""
m = re.search(r"墙钟：(\d+)s", orig_txt)
runner_s = int(m.group(1)) if m else None
symbols = max(1, len(rows))
per_symbol = elapsed / symbols

gates = [
    ("① 顶层/行内 mode=full", r0.get("mode") == "full" and doc.get("mode") == "full",
     f"mode={doc.get('mode')}/{r0.get('mode')}"),
    ("② full_graph.status ∈ {ok, success}（gate②-v2）", fg.get("status") in STATUS_OK,
     f"status={fg.get('status')}｜透镜自身 gate4.passed={((doc.get('gates') or {}).get('gate4') or {}).get('passed')}｜"
     f"决策={r0.get('decision') or fg.get('decision')}｜gate4 采样 {json.dumps(((doc.get('gates') or {}).get('gate4') or {}).get('full_graph_status'), ensure_ascii=False)}"),
    ("③ 无 ollama_debate 回退（字面/结构化双查）", "ollama_debate" not in raw,
     f"命中数={raw.count('ollama_debate')}｜非权威本地辩论块={bool(r0.get('local_debate_non_authoritative'))}"),
    ("④ provenance 记降级可追溯", bool(prov.get("data_route_degradations") is not None or prov.get("writers")),
     f"data_route_degradations={prov.get('data_route_degradations')}｜keys={sorted(prov.keys())[:9]}"),
    ("⑤ 替身自证（四处同标）", bool(doc.get("substitute_input")) and bool(doc.get("substitute_scope")),
     f"substitute_input={doc.get('substitute_input')}｜scope={str(doc.get('substitute_scope'))[:70]}"),
]
if is_local:
    gates.append((f"⑥ 墙钟·本地路线单票 ≤ {LOCAL_CAP_S}s（常规 {BUDGET_S}s 不适用）",
                  per_symbol <= LOCAL_CAP_S,
                  f"{elapsed:.1f}s / {symbols} 票 = {per_symbol:.1f}s·票⁻¹｜路线=本地模型 {llm}"))
else:
    gates.append((f"⑥ 墙钟 ≤ {BUDGET_S}s（常规/云端路线）", elapsed <= BUDGET_S,
                  f"{elapsed:.0f}s｜路线={llm}"))

allgood = all(g for _, g, _ in gates)
lines = [
    f"# 验收门② 判定 **v2（重判）**（{DATE} 夜）",
    "",
    "- 性质：**重判件**。原始判定 `ACCEPTANCE_VERDICT_20260928.md` **逐字保留**（其 FAIL 为历史事实，未改一字）。",
    "- 依据：PPX v5 回执 **R1=甲 / R2=甲**（`PPX_REPLY_20260928_v5.md` 逐字存档）。",
    "- 方法：**只读既有产物重算**，未重跑；判据变更仅两处（②词表 / ④路线分档），其余判据不变。",
    f"- 产物：`{js}`｜来源运行：pid 9314，驱动 rc=0｜墙钟：图内 {elapsed:.1f}s"
    + (f"（跑器计时 {runner_s}s）" if runner_s else ""),
    "",
    "| 门 | 通过 | 实测 |",
    "|---|---|---|",
]
for n, g, e in gates:
    lines.append(f"| {n} | {'✅' if g else '❌'} | {e} |")
lines += [
    "",
    "## 判据变更（只增不改）",
    "1. **gate②-v2**：`full_graph.status ∈ {ok, success}` 均为**成功态**。理由：实现侧成功值为 `ok`（同产物 `gate4.passed=true`、行级 `full_graph.status=ok`、且输出完整决策 `Hold`）；原判据 `== \"success\"` 是**外层规格词汇与实现不一致**，把成功图误判为失败。",
    "2. **gate④-v2**：预算**按路线分档**——常规/云端路线仍 **1800 s**（未动）；本地模型路线**不适用该预算**，改按**单票上限 5400 s**，并在判定件内明载「Top10 全量以本地模型跑 full 图不可作日链方案」。禁把全局预算抬到 5400 s（会掩盖路线差异、误导生产可用性判断）。",
    "",
]
if is_local:
    lines += [
        "> **路线注**：本次为本地模型路线，⑥ 的通过**只证明全链路可用性**，**不证明生产可用性**。",
        "",
    ]
lines += [f"**重判结论：{'PASS（验收门② 可勾）' if allgood else 'FAIL（验收门② 仍 OPEN）'}**", ""]

v2 = SC / f"ACCEPTANCE_VERDICT_{DATE}_V2.md"
v2.write_text("\n".join(lines), encoding="utf-8")

# 原判定件追加「重判记录」（只增不改；原文一字不动）
add = [
    "",
    "---",
    "",
    f"## 附：重判记录（{DATE} 夜 · PPX R1=甲 / R2=甲）",
    "",
    "- 本件上表的 **FAIL 为历史事实，逐字保留**；重判件另出：`ACCEPTANCE_VERDICT_20260928_V2.md`。",
    "- 变更仅两处：**②** 词表 `{{ok,success}}`（实现成功态与规格词等价）；**④** 预算按路线分档（本地模型路线不适用 1800 s，改单票上限 5400 s；常规/云端仍 1800 s）。",
    f"- 重判结论：**{'PASS' if allgood else 'FAIL'}**（六门：{'、'.join(('✅' if g else '❌') for _, g, _ in gates)}）。",
    "- 边界：「本地模型路线通过」**只证全链路可用性，不证生产可用性**；Top10 全量本地 14B 跑图不可作日链方案。",
    "",
]
MARK = "## 附：重判记录"
if MARK in orig_txt:
    print("原判定件已含重判记录 ⇒ 只刷新 V2 件，不重复追加")
else:
    orig.write_text(orig_txt.rstrip("\n") + "\n" + "\n".join(add), encoding="utf-8")
    print("已追加重判记录 →", orig)

print("\n".join(lines))
print("V2 →", v2)
print("已追加重判记录 →", orig)
