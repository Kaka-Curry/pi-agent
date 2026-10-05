#!/usr/bin/env python3
"""Read-only guard: 周一 E 执行源（overrides/plan/开关）陈旧与一致性。

为什么存在
----------
2026-09-28 实测：``data/monday_e_overrides.json`` 的 ``asof=20260911 / exec_date=20260914``
（文件 09-11 后未更新），而日链每天照常产出 ``output/monday_e_plan.json``（``override_is_stale=true``），
旧计划的 6 只买单经 ``planned_new_opens`` 继续下传到 ``monday_e_session`` / ``r7_new_open_gate``。
D003（登记表：陈旧计划自动置空）在 09-29 被 owner 授权后才由 ``auto_defaults_state.json`` 开关接管。
本脚本只做一件事：**让「执行源陈旧 / 开关与产物不一致」变成结构化、可机器判读的事实**，
不修复、不写盘、不联网。

判定分层（结构化字段为准，不以 grep 文本为唯一判据）
------------------------------------------------------
C1 override_stale        exec_date < 最近数据日 → 报告交易日差/日历日差
C2 flag_vs_plan          auto_defaults_state 开关 与 plan.auto_defaults 是否一致
C3 stale_handling        stale 且开关=on ⇒ 必须已置空（否则 BLOCKER）；stale 且开关=off ⇒ WARN（政策=只出声）
C4 orphan_planned_ok     未 stale 但 planned_new_opens 与 override 的 open 不一致 ⇒ WARN
C5 unclassified_scope    do_not_open_unclassified 非空 ⇒ WARN（需 owner 给 scope，系统不代猜）
C6 readable             任一必需产物缺失/不可解析 ⇒ BLOCKER（拒绝以「无待办」静默通过）

用法
----
    ./check_monday_e_staleness_readonly.py            # 人读
    ./check_monday_e_staleness_readonly.py --json      # 机器读
    ./check_monday_e_staleness_readonly.py --as-of 20260928

退出码：0 = OK（无 WARN 以上）｜1 = WARN｜2 = BLOCKER

降级纪律
--------
离线交易日序号 = ``output/recap/`` 文件名日期 ∪ ``reco_performance_log.csv:reco_date``。
序号稀疏（<10 个）时显式 ``degraded=true`` 并退回日历日差，**不假装算得出交易日差**。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OVERRIDES_PATH = ROOT / "data" / "monday_e_overrides.json"
STATE_PATH = ROOT / "data" / "auto_defaults_state.json"
PLAN_PATH = ROOT / "output" / "monday_e_plan.json"
RECAP_DIR = ROOT / "output" / "recap"
RECO_LOG = ROOT / "output" / "reco_performance_log.csv"
REGISTRY_PATH = ROOT / "data" / "decision_registry.json"

STALE_FLAG = "D003_blank_stale_planned"
DATE_RE = re.compile(r"(20\d{6})")


def _die(msg: str, findings: list[dict]) -> None:
    findings.append({"id": "C6", "level": "BLOCKER", "msg": msg})
    print(json.dumps({"ok": False, "findings": findings}, ensure_ascii=False, indent=2))
    sys.exit(2)


def _read_json(p: Path, findings: list[dict]) -> dict:
    if not p.is_file():
        _die(f"必需产物不存在：{p.relative_to(ROOT)}", findings)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _die(f"产物不可解析：{p.relative_to(ROOT)} :: {type(exc).__name__}: {exc}", findings)
        return {}  # unreachable


def trading_days() -> tuple[list[str], str, bool]:
    """离线交易日序号（降级显式标注）。"""
    days: set[str] = set()
    if RECAP_DIR.is_dir():
        for p in RECAP_DIR.iterdir():
            for m in DATE_RE.findall(p.name):
                days.add(m)
    if RECO_LOG.is_file():
        try:
            txt = RECO_LOG.read_text(encoding="utf-8").splitlines()[1:]
            for line in txt:
                m = DATE_RE.search(line.replace("-", ""))
                if m:
                    days.add(m.group(1))
        except OSError:
            pass
    seq = sorted(days)
    degraded = len(seq) < 10
    src = "output/recap 文件名 ∪ reco_performance_log.reco_date" + ("（稀疏⇒降级）" if degraded else "")
    return seq, src, degraded


def _cal_days(a: str, b: str) -> int:
    return (datetime.strptime(b, "%Y%m%d").date() - datetime.strptime(a, "%Y%m%d").date()).days


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    ap.add_argument("--as-of", default=None, help="覆盖最近数据日 YYYYMMDD")
    args = ap.parse_args()

    findings: list[dict] = []
    ov = _read_json(OVERRIDES_PATH, findings)
    plan = _read_json(PLAN_PATH, findings)
    state = _read_json(STATE_PATH, findings) if STATE_PATH.is_file() else {}

    seq, src, degraded = trading_days()
    latest = args.as_of or (seq[-1] if seq else None)
    if latest is None:
        findings.append({"id": "C1", "level": "WARN", "msg": "无离线数据日序号 ⇒ 无法判定陈旧（degraded）"})

    ov_asof = str(ov.get("asof") or "")
    ov_exec = str(ov.get("exec_date") or "")
    flag_on = bool((state.get("flags") or {}).get(STALE_FLAG)) if state else False
    plan_flag = bool((plan.get("auto_defaults") or {}).get(STALE_FLAG))
    plan_stale = bool(plan.get("override_is_stale"))
    plan_blanked = bool(plan.get("stale_planned_blanked"))
    opens = list(plan.get("planned_new_opens") or [])
    orig_opens = list(plan.get("planned_original_new_opens") or [])
    unclassified = list(plan.get("do_not_open_unclassified") or [])

    # C1 陈旧
    stale = bool(latest and ov_exec and ov_exec < latest)
    td_gap = len([d for d in seq if ov_exec < d <= latest]) if (seq and latest and ov_exec) else None
    findings.append({
        "id": "C1", "level": ("WARN" if stale else "OK"),
        "msg": (f"执行源 exec_date={ov_exec} < 最近数据日={latest}"
                f"（交易日差={td_gap if td_gap is not None else 'n/a'}，日历日差={_cal_days(ov_exec, latest) if ov_exec and latest else 'n/a'}）"
                if stale else f"执行源不陈旧（exec_date={ov_exec} ≥ 最近数据日={latest}）"),
        "exec_date": ov_exec, "asof": ov_asof, "latest_data_day": latest,
        "trading_day_gap": td_gap, "days_source": src, "degraded": degraded,
        "plan_override_is_stale": plan_stale,
    })

    # C2 开关一致性
    if flag_on != plan_flag:
        findings.append({"id": "C2", "level": "WARN",
                         "msg": f"开关不一致：auto_defaults_state={flag_on} vs plan.auto_defaults={plan_flag}"
                                "（产物生成早于/晚于开关置位 ⇒ 需下一次日链刷新）",
                         "state_flag": flag_on, "plan_flag": plan_flag})
    else:
        findings.append({"id": "C2", "level": "OK",
                         "msg": f"开关一致：{STALE_FLAG}={flag_on}（state 与 plan 同值）"})

    # C3 陈旧处置
    if stale and flag_on and not plan_blanked:
        findings.append({"id": "C3", "level": "BLOCKER",
                         "msg": "已授权置空但产物未生效：flag=on 而 stale_planned_blanked=false "
                                "⇒ 旧买单仍在 planned_new_opens，禁止当作已处理",
                         "planned_new_opens": opens})
    elif stale and flag_on and plan_blanked:
        findings.append({"id": "C3", "level": "OK",
                         "msg": f"陈旧已按授权置空：planned_new_opens=[]，原买单存档 {len(orig_opens)} 只，do_not_open 保留",
                         "planned_original_new_opens": orig_opens})
    elif stale and not flag_on:
        findings.append({"id": "C3", "level": "WARN",
                         "msg": "陈旧但未授权置空（政策=只出声）；旧买单仍会下传 planned_new_opens ⇒ 需 owner 决策",
                         "planned_new_opens": opens})
    else:
        findings.append({"id": "C3", "level": "OK", "msg": "无陈旧待处置"})

    # C4 非 stale 时 planned 与 override.open 的一致性
    ov_opens = []
    for book in ("aggressive", "stable"):
        for row in (ov.get(book) or {}).get("open") or []:
            if row.get("ts_code"):
                ov_opens.append(str(row["ts_code"]))
    if not stale and plan_blanked:
        findings.append({"id": "C4", "level": "WARN", "msg": "非 stale 却 stale_planned_blanked=true ⇒ 状态自相矛盾"})
    elif not stale and ov_opens and set(opens) != set(ov_opens) and opens:
        findings.append({"id": "C4", "level": "WARN",
                         "msg": f"planned_new_opens 与 overrides.open 不一致：plan={sorted(set(opens))} vs override={sorted(set(ov_opens))}"})
    else:
        findings.append({"id": "C4", "level": "OK", "msg": "planned 与 overrides 口径一致（或本次无新开）"})

    # C5 无依据 scope
    findings.append({"id": "C5", "level": ("WARN" if unclassified else "OK"),
                     "msg": (f"do_not_open 无依据条目 {len(unclassified)} 条需 owner 指定 scope（系统不代猜）"
                             if unclassified else "do_not_open 无 unclassified 条目"),
                     "unclassified": unclassified})

    # 汇总
    levels = [f["level"] for f in findings]
    worst = "BLOCKER" if "BLOCKER" in levels else ("WARN" if "WARN" in levels else "OK")
    out = {
        "schema": 1, "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "read_only": True, "worst": worst,
        "summary": {
            "exec_date": ov_exec, "override_asof": ov_asof, "latest_data_day": latest,
            "stale": stale, "trading_day_gap": td_gap, "days_source": src, "degraded": degraded,
            "flag": {STALE_FLAG: flag_on, "plan_flag": plan_flag, "plan_blanked": plan_blanked},
            "unclassified_do_not_open": unclassified,
        },
        "findings": findings,
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"# 周一 E 执行源只读检查 · worst={worst}")
        print(f"- exec_date={ov_exec} / override_asof={ov_asof} / 最近数据日={latest} / 交易日差={td_gap} ({src})")
        for f in findings:
            print(f"- [{f['level']}] {f['id']}: {f['msg']}")
    return {"OK": 0, "WARN": 1, "BLOCKER": 2}[worst]


if __name__ == "__main__":
    sys.exit(main())
