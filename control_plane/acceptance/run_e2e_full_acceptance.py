"""验收门② 一键跑（`--mode full` CLI 级端到端）+ 六门自动判定。

背景（本件为 2026-09-28 收口产物）：
- 8甲 要求「入参替身必须自证」⇒ 本驱动**必设** `TA_SUBSTITUTE_INPUT=1`，
  让 JSON / MD / stderr / provenance 四处同标 `substitute_input` / `substitute_scope` / `reason`。
- v2 回执把验收门写死为六条（mode=full · full_graph.status=success · 无 `ollama_debate` 回退 ·
  ≤1800 s · 降级在 provenance 可追溯 · 替身自证 + hunk 归属）。
- full 模式加载本地 `qwen3:14b`，单票全图 20–45 min、GPU 重载 ⇒ **默认拒绝在电池态起跑**。

用法：
    /Users/kaka/miniconda3/bin/python3 run_e2e_full_acceptance.py            # 真跑（需接电源）
    /Users/kaka/miniconda3/bin/python3 run_e2e_full_acceptance.py --dry      # 只查前置，不起图
    ... --allow-battery                                                      # 明知费电仍跑

产出：
    ~/.hermes/cache/scratch/ta_full_run/e2e_acceptance_<date>.log   （stdout 全文）
    ~/.hermes/cache/scratch/ta_full_run/e2e_full_<date>/trading_agents_lens.{json,md}
    ~/.hermes/cache/scratch/ta_full_run/ACCEPTANCE_VERDICT_<date>.md
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import time

REPO = pathlib.Path("/Users/kaka/stock 0518/adaptive_factor_search")
SCRATCH = pathlib.Path("/Users/kaka/.hermes/cache/scratch/ta_full_run")
PY313 = "/Users/kaka/miniconda3/bin/python3"
BUDGET_S = 1800          # PPX R2=甲：常规/云端路线预算（保持不动）
LOCAL_SYMBOL_CAP_S = 5400  # PPX R2=甲：本地模型路线单票上限；本地路线不适用 BUDGET_S
STATUS_OK = ("ok", "success")  # PPX R1=甲：gate②-v2 认实现成功态 ok 与规格词 success 等价
LOCAL_HINTS = ("qwen", "ollama", "localhost", "127.0.0.1", "local")
DATE = time.strftime("%Y%m%d")


def _power_state() -> tuple[str, str]:
    out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout.strip()
    line = out.splitlines()[-1] if out else ""
    src = "AC" if "AC Power" in out else ("BATTERY" if "Battery Power" in out else "UNKNOWN")
    return src, line


def preflight(allow_battery: bool) -> tuple[bool, list[str]]:
    """返回 (可否起跑, 说明行)。"""
    notes: list[str] = []
    ok = True

    ver = sys.version_info
    notes.append(f"解释器：{sys.executable} → {sys.version.split()[0]}")
    if ver >= (3, 14):
        ok = False
        notes.append(f"❌ 拒绝：full 模式仅允许 3.13（3.14+ 整图静默挂住）。请用 {PY313}")
    elif ver[:2] != (3, 13):
        notes.append(f"⚠️ 非 3.13（{ver.major}.{ver.minor}）：未实测，风险自担")

    src, line = _power_state()
    notes.append(f"电源：{src} | {line}")
    if src != "AC" and not allow_battery:
        ok = False
        notes.append("❌ 拒绝：电池态。full 图 20–45 min 且加载 14B，务必接电源（--allow-battery 可强跑）")

    lens = REPO / "feedback/trading_agents_lens.py"
    notes.append(f"透镜：{lens} 存在={lens.is_file()}")
    if not lens.is_file():
        ok = False
    gate = REPO / "output/market_gate_status.json"
    if gate.is_file():
        try:
            g = json.loads(gate.read_text(encoding="utf-8"))
            notes.append(
                f"闸门：trade_date={g.get('trade_date')} gate_mode={g.get('gate_mode')} "
                f"crisis={g.get('crisis_level')} cash_floor={g.get('cash_floor')}"
            )
            if not (REPO / "output/signal_demo_top10.csv").is_file():
                notes.append("⚠️ 无 signal_demo_top10.csv")
        except Exception as exc:  # noqa: BLE001
            notes.append(f"⚠️ 闸门读取失败：{exc}")
    return ok, notes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只查前置，不起图")
    ap.add_argument("--allow-battery", action="store_true", help="电池态也跑（不推荐）")
    ap.add_argument("--max-symbols", type=int, default=1)
    args = ap.parse_args()

    ok, notes = preflight(args.allow_battery)
    print("=== 前置检查 ===")
    for n in notes:
        print(" -", n)
    if not ok:
        print("\nVERDICT = PRECONDITION_FAIL")
        return 2
    if args.dry:
        print("\nVERDICT = PRECONDITION_OK（--dry，未起图）")
        return 0

    # 起图前落一份前置快照，便于事后追责
    outdir = SCRATCH / f"e2e_full_{DATE}"
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "preflight.txt").write_text("\n".join(notes) + "\n", encoding="utf-8")

    os.environ["TA_SUBSTITUTE_INPUT"] = "1"          # 8甲：替身自证，四处同标
    os.environ.setdefault("TA_SOCKET_TIMEOUT", "30")  # 第五层：把「挂住」变可捕获异常
    os.environ.setdefault("TQDM_DISABLE", "1")

    # 复用既有 E2E 驱动（只替 `_load_top`，其余全走生产路径）
    drv = SCRATCH / "e2e_full_with_input.py"
    log = SCRATCH / f"e2e_acceptance_{DATE}.log"
    t0 = time.time()
    with log.open("w", encoding="utf-8") as fh:
        proc = subprocess.run([sys.executable, str(drv)], stdout=fh, stderr=subprocess.STDOUT, text=True)
    elapsed = time.time() - t0
    print(f"\n驱动退出码={proc.returncode} 墙钟={elapsed:.0f}s（{(elapsed/60):.1f} min）｜日志：{log}")

    js = outdir / "trading_agents_lens.json"
    verdicts: list[tuple[str, bool, str]] = []
    doc: dict = {}
    if js.is_file():
        doc = json.loads(js.read_text(encoding="utf-8"))
        rows = doc.get("rows") or []
        r0 = rows[0] if rows else {}
        fg = (r0.get("full_graph") or {}) if r0 else {}
        prov = doc.get("provenance") or {}
        raw = json.dumps(doc, ensure_ascii=False)

        # PPX R2=甲：路线识别——本地模型路线不适用常规 1800s 预算，改按单票上限 5400s
        llm_str = json.dumps(prov.get("llm"), ensure_ascii=False).lower()
        is_local = any(h in llm_str for h in LOCAL_HINTS)
        symbols = max(1, len(rows))
        per_symbol = elapsed / symbols
        if is_local:
            budget_ok, budget_ev = per_symbol <= LOCAL_SYMBOL_CAP_S, (
                f"{elapsed:.0f}s / {symbols} 票 = {per_symbol:.0f}s·票⁻¹ ≤ 单票上限 {LOCAL_SYMBOL_CAP_S}s"
                f"｜路线=本地模型（{prov.get('llm')}）⇒ 常规预算 {BUDGET_S}s 不适用"
            )
            budget_name = f"④ 墙钟（本地路线·单票 ≤ {LOCAL_SYMBOL_CAP_S}s）"
        else:
            budget_ok, budget_ev = elapsed <= BUDGET_S, (
                f"{elapsed:.0f}s ≤ 常规预算 {BUDGET_S}s｜路线=常规/云端（{prov.get('llm')}）"
            )
            budget_name = f"④ 墙钟 ≤ {BUDGET_S}s（常规路线）"

        verdicts.append(("① 顶层/行内 mode=full", r0.get("mode") == "full", f"mode={doc.get('mode')}/{r0.get('mode')}"))
        verdicts.append((
            "② full_graph.status ∈ {ok, success}（gate②-v2）",
            fg.get("status") in STATUS_OK,
            f"status={fg.get('status')}｜实现成功态与规格词等价（PPX R1=甲）",
        ))
        verdicts.append(("③ 无 ollama_debate 回退", "ollama_debate" not in raw, "字面/结构化双查"))
        verdicts.append((budget_name, budget_ok, budget_ev))
        verdicts.append((
            "⑤ provenance 记降级",
            bool(prov.get("data_route_degradations") or prov.get("degradations") or prov.get("writers")),
            f"keys={sorted(prov.keys())[:8]}",
        ))
        verdicts.append((
            "⑥ 替身自证（四处同标）",
            bool(doc.get("substitute_input")) and bool(doc.get("substitute_scope")),
            f"substitute_input={doc.get('substitute_input')} scope={str(doc.get('substitute_scope'))[:60]}",
        ))
    else:
        verdicts.append(("① 产物存在", False, f"缺 {js}"))

    vpath = SCRATCH / f"ACCEPTANCE_VERDICT_{DATE}.md"
    lines = [f"# 验收门② 判定（{DATE}）", "", f"- 墙钟：{elapsed:.0f}s（预算 {BUDGET_S}s）｜驱动退出码 {proc.returncode}",
             f"- 日志：`{log}`", f"- 产物：`{outdir}`", "", "| 门 | 通过 | 实测 |", "|---|---|---|"]
    for name, good, ev in verdicts:
        lines.append(f"| {name} | {'✅' if good else '❌'} | {ev} |")
    allgood = all(g for _, g, _ in verdicts)
    lines += [""]
    if is_local:
        lines += [
            "**路线注（PPX R2=甲）**：本次为**本地模型路线**（不适用常规 1800 s 预算，仅按单票上限 5400 s 计）。",
            "**Top10 全量以本地模型跑 full 图不可作为日链方案**（按实测单票耗时外推 ≈12.6 h/10 票）；上式通过仅证明**全链路可用性**，不证明**生产可用性**。",
            "",
        ]
    lines += [f"**总判定：{'PASS（可勾本件 §2 验收门②）' if allgood else 'FAIL（验收门② 仍 OPEN）'}**", ""]
    vpath.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[-14:]))
    print("VERDICT =", "PASS" if allgood else "FAIL", "→", vpath)
    return 0 if allgood else 1


if __name__ == "__main__":
    sys.exit(main())
