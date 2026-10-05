# -*- coding: utf-8 -*-
"""静默失效审计（audit-only，不改任何文件）。

背景：2026-09-03 一天内在本项目里发现 5 个"数字错/空但报告格式完全正常"的缺陷，
共同病根都是**异常被吞掉后以默认值继续**。本脚本用 AST 扫描主链文件，
把这些位置列出来，按严重度排序，供人工逐条确认。

只做静态分析，不执行任何被扫描的模块（避免副作用）。

用法：
    python silent_failure_audit.py                 # 扫快速链（默认）
    python silent_failure_audit.py --scope full    # 扫完整主链
    python silent_failure_audit.py --top 30
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASELINE = ROOT / "output" / "silent_failure_baseline.json"

# 返回值里出现这些字样 = 错误已经写进报告/日志，**不算静默失败**（降级为可见）
_VISIBLE_TEXT_RE = re.compile(
    r"失败|错误|异常|生成失败|不可用|未生成|无法|缺失|跳过|加载失败|fault|fail|error",
    re.IGNORECASE,
)

# 2026-09-13 新增：人工复核标记。
# 用法：在 except 那一行的行尾写 `# AUDIT-OK: <理由>`。
# 语义 = 「这条兜底已被人工确认是有意设计（如类型转换助手返回 None/"—"），
#         且返回值不会伪装成正常数据」。带标记的条目**不计入闸门计数**，
#         但会在报告里单列出来并打印理由 —— 防止标记被当成橡皮图章滥用。
# 注意：AUDIT-OK 只允许用于「返回值本身可见地表达了不可用」的兜底；
#       凡是吞掉取数/打分失败并返回看似正常值的，必须改成 logging.warning。
_AUDIT_OK_RE = re.compile(r"#\s*AUDIT-OK\s*:\s*(?P<reason>.+?)\s*$")

# 快速链 8 步入口（run_daily_decision.sh）
FAST_ENTRY = [
    "refresh_prices.py",
    "daily_core.py",
    "refresh_sector_momentum.py",
    "generate_position_action_plan.py",
    "holdings_guardian.py",
    "market_gate.py",
    "daily_sanity_check.py",
]

# 完整主链额外脚本（run_v2_signal_daily.command）
FULL_EXTRA = [
    "signal_demo.py",
    "v3_dual_ranking_daily.py",
    "train_ml_rank_model.py",
    "ml_rank_lens.py",
    "limitup_t1_lens.py",
    "kronos_forecast_lens.py",
    "trading_agents_lens.py",
    "external_systems_lens.py",
    "github_ai_trader_lens.py",
    "a_stock_ml_lens.py",
    "sell_counterfactual_lens.py",
    "sold_pullback_calendar.py",
    "ollama_chain_reviewer.py",
    "ollama_satellite_picker.py",
    "sync_cta_strategies.py",
    "output_cleanup.py",
]

# 不应继续下钻的第三方/标准库顶层名
STDLIB_HINT = {
    "os", "sys", "json", "math", "time", "re", "ast", "argparse", "logging",
    "datetime", "pathlib", "typing", "collections", "itertools", "functools",
    "subprocess", "shutil", "glob", "csv", "io", "pickle", "warnings", "random",
}


def local_module_name(node: ast.AST) -> str | None:
    """从 import 语句里取出**可能是本项目内模块**的名字。"""
    if isinstance(node, ast.Import):
        for a in node.names:
            top = a.name.split(".")[0]
            if top in STDLIB_HINT:
                continue
            if (ROOT / f"{top}.py").exists():
                return top
    elif isinstance(node, ast.ImportFrom):
        if node.level and node.level > 0:  # 相对导入，一定是本地
            if node.module:
                return node.module.split(".")[0]
            return None
        if node.module:
            top = node.module.split(".")[0]
            if top in STDLIB_HINT:
                return None
            if (ROOT / f"{top}.py").exists():
                return top
    return None


def deps_of(py: Path, seen: set[str], depth: int = 0, max_depth: int = 2) -> None:
    """收集本地依赖（含传递），写进 seen。"""
    if depth > max_depth:
        return
    try:
        tree = ast.parse(py.read_text(encoding="utf-8"))
    except Exception:
        return
    for node in ast.walk(tree):
        name = local_module_name(node)
        if not name or name in seen:
            continue
        dep = ROOT / f"{name}.py"
        if dep.exists():
            seen.add(name)
            deps_of(dep, seen, depth + 1, max_depth)


def _is_silent_body(body: list[ast.stmt]) -> tuple[str, str] | None:
    """判断 except 分支是否静默。返回 (模式, 说明) 或 None。

    判定"静默"= 分支内**没有任何** print / logging / warnings / raise /
    写文件 / 追加到列表等可见痕迹。
    """
    if not body:
        return ("EMPTY", "except 分支为空")
    has_visible = False
    kind = None
    for st in body:
        if isinstance(st, ast.Pass):
            kind = kind or "PASS"
            continue
        if isinstance(st, ast.Continue):
            kind = kind or "CONTINUE"
            continue
        if isinstance(st, ast.Return):
            val = st.value
            if val is None:
                kind = kind or "RETURN_NONE"
            elif isinstance(val, ast.Constant) and val.value is None:
                kind = kind or "RETURN_NONE"
            elif isinstance(val, ast.Constant) and isinstance(val.value, str):
                # 返回一段"生成失败：xxx"的文案 = 错误已经暴露在报告里，**不算静默**
                if _VISIBLE_TEXT_RE.search(val.value):
                    return None
                kind = kind or f"RETURN_STR({val.value[:40]})"
            elif isinstance(val, ast.JoinedStr):
                # f-string（如 f"## X 透镜\n\n> 生成失败：{exc}"）——同样要按内容判定，
                # 否则 audit-only 透镜的可见降级会被误判为静默（2026-09-03 修正）
                if _VISIBLE_TEXT_RE.search(ast.unparse(val)):
                    return None
                kind = kind or f"RETURN_FSTR({ast.unparse(val)[:40]})"
            else:
                # 返回一个默认值（0 / "" / {} / [] / 兜底常量）→ 最危险的一类
                desc = ast.unparse(val)
                if desc in ("0", "0.0", "''", '""', "[]", "{}", "None", "False"):
                    kind = kind or f"RETURN_DEFAULT({desc})"
                else:
                    kind = kind or f"RETURN_VALUE({desc[:40]})"
            continue
        if isinstance(st, ast.Raise):
            return None  # 重新抛出 = 不静默
        # 任何调用都可能是 print/log
        for sub in ast.walk(st):
            if isinstance(sub, ast.Call):
                fn = ast.unparse(sub.func)
                if any(
                    k in fn
                    for k in (
                        "print", "log", "warn", "error", "warning", "echo",
                        "write_text", "write(", "append", "notify", "send",
                        # 2026-09-03 补：daily_sanity_check 用 ck.add(..., FAIL) 记录失败，
                        # 属于"错误已上报"，不应被判为静默。
                        ".add", "add_issue", "record",
                    )
                ):
                    has_visible = True
    if has_visible:
        return None
    return (kind or "OTHER", ast.unparse(body[0])[:60])


def scan_file(py: Path) -> list[dict]:
    try:
        src = py.read_text(encoding="utf-8")
        tree = ast.parse(src)
    except Exception:
        return []
    src_lines = src.splitlines()
    out: list[dict] = []
    parent_fn: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for child in ast.walk(node):
                parent_fn[id(child)] = node.name

    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        for h in node.handlers:
            # 人工复核标记优先：带 AUDIT-OK 的不再算静默，但单独留痕
            ln = (h.lineno or 1) - 1
            if 0 <= ln < len(src_lines):
                mk = _AUDIT_OK_RE.search(src_lines[ln])
                if mk:
                    out.append({
                        "file": py.name, "line": h.lineno, "kind": "REVIEWED",
                        "except": ast.unparse(h.type) if h.type else "裸 except",
                        "fn": parent_fn.get(id(h), "<module>"),
                        "detail": mk.group("reason"),
                    })
                    continue
            res = _is_silent_body(h.body)
            if not res:
                continue
            kind, detail = res
            etype = ast.unparse(h.type) if h.type else "裸 except"
            out.append({
                "file": py.name,
                "line": h.lineno,
                "kind": kind,
                "except": etype,
                "fn": parent_fn.get(id(h), "<module>"),
                "detail": detail,
            })
    return out


SEV = {
    "RETURN_DEFAULT": 3,  # 吞异常后返回 0/空 → 下游拿到看似正常的值
    "RETURN_VALUE": 3,  # 返回兜底值
    "PASS": 2,
    "EMPTY": 2,
    "CONTINUE": 2,  # 循环里静默跳过 → 少算样本还不报错
    "RETURN_NONE": 2,
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=["fast", "full"], default="fast")
    ap.add_argument("--top", type=int, default=25)
    # 2026-09-03 新增：基线闸门模式。把当前计数与基线比对，
    # **只许降不许升** —— 让「静默失效治理」从一次性清扫变成持续控制，
    # 防止以后写新代码时又把静默兜底带回来。
    ap.add_argument("--gate", action="store_true",
                    help="闸门模式：与 output/silent_failure_baseline.json 比对，"
                         "高风险/中风险任一超过基线则返回退出码 1")
    ap.add_argument("--update-baseline", action="store_true",
                    help="把本次扫描结果写入基线文件（只在修完一批后手动执行）")
    args = ap.parse_args()

    entries = list(FAST_ENTRY)
    if args.scope == "full":
        entries += FULL_EXTRA

    mods: set[str] = set()
    for e in entries:
        p = ROOT / e
        if p.exists():
            mods.add(p.stem)
            deps_of(p, mods)

    rows: list[dict] = []
    for name in sorted(mods):
        rows.extend(scan_file(ROOT / f"{name}.py"))

    rows.sort(key=lambda r: (-SEV.get(r["kind"].split("(")[0], 1), r["file"], r["line"]))

    print("=" * 78)
    print(f"  静默失效审计 · scope={args.scope} · 扫描 {len(mods)} 个本地模块")
    print("=" * 78)
    if not rows:
        print("  未发现静默异常分支。")
        return

    hi = [r for r in rows if SEV.get(r["kind"].split("(")[0], 1) == 3]
    mid = [r for r in rows if SEV.get(r["kind"].split("(")[0], 1) == 2]
    rev = [r for r in rows if r["kind"] == "REVIEWED"]
    print(f"  高风险（吞异常后返回默认值）: {len(hi)}")
    print(f"  中风险（pass/continue/return None）: {len(mid)}")
    print(f"  已复核保留（# AUDIT-OK，不计入闸门）: {len(rev)}")
    print()
    if rev:
        print(f"  ── 已复核保留 {len(rev)} 条（标记 ≠ 免责，理由必须成立）──────────")
        for r in rev[: args.top]:
            print(f"  {r['file']}:{r['line']}  fn={r['fn']}\n      → {r['detail']}")
        print()

    print(f"── 高风险 Top {min(args.top, len(hi))} ──────────────────────────────")
    for r in hi[: args.top]:
        print(
            f"  {r['file']}:{r['line']}  [{r['kind']}]\n"
            f"      fn={r['fn']}  except {r['except']}\n"
            f"      → {r['detail']}"
        )
    print()
    print(f"── 中风险 Top {min(args.top, len(mid))} ──────────────────────────────")
    for r in mid[: args.top]:
        print(f"  {r['file']}:{r['line']}  [{r['kind']}]  fn={r['fn']}  except {r['except']}")
    print()
    print("  说明：本脚本只做静态扫描，命中 ≠ 一定是 bug。")
    print("        优先人工复核『高风险』里位于主链取数/打分路径上的条目。")

    # ── 基线闸门 ──────────────────────────────────────────────
    # 铁律：静默失效**只许降不许升**。修一批就 --update-baseline 锁定成果，
    # 之后 CI/周更跑 --gate，新增的静默兜底会被拦下。
    counts = {"high": len(hi), "mid": len(mid),
              "reviewed": len(rev), "modules": len(mods)}
    if args.update_baseline:
        BASELINE.write_text(
            json.dumps({"scope": args.scope, "counts": counts,
                        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
                       ensure_ascii=False, indent=2),
            encoding="utf-8")
        print(f"\n  ✅ 基线已更新 → {BASELINE.name}: {counts}")
        return

    if args.gate:
        if not BASELINE.exists():
            print(f"\n  ⚠️ 无基线文件 {BASELINE}，无法比对；先跑 --update-baseline")
            return
        base = json.loads(BASELINE.read_text(encoding="utf-8")).get("counts", {})
        regressions = [k for k in ("high", "mid")
                       if counts[k] > base.get(k, counts[k])]
        if regressions:
            print("\n" + "!" * 78)
            print(f"  ❌ 静默失效**回退**了：{', '.join(regressions)}")
            for k in regressions:
                print(f"     {k}: 基线 {base.get(k)} → 当前 {counts[k]}"
                      f"（+{counts[k] - base.get(k, 0)}）")
            print("  新增代码引入了静默兜底（吞异常后返回默认值/pass/continue）。")
            print("  请修复后再跑；若确属误报或刻意保留，人工确认后 --update-baseline。")
            print("!" * 78)
            sys.exit(1)
        print(f"\n  ✅ 闸门通过：高 {counts['high']}≤{base.get('high')}"
              f" ／ 中 {counts['mid']}≤{base.get('mid')}"
              f"（基线 {json.loads(BASELINE.read_text(encoding='utf-8')).get('updated_at')}）")


if __name__ == "__main__":
    main()
