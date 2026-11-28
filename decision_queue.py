#!/usr/bin/env python3
"""待决项登记与「自动 + 极简人工」引擎。

问题背景
--------
此前「等你拍板」的待办散落在三处：`SYSTEM_GOVERNANCE.md §8.7`、工作区报告、跨会话记忆。
后果有两个，都是本仓库的核心病：

  1. **无限等待**：条目没有 fallback ⇒ 人不表态，系统就一直停在一个「已知不安全」的
     状态上继续跑（例如 overrides 过期了却每天照用）。
  2. **到期无人记得**：写「建议 10/2 A/B 判定后再改」——10/2 那天没人会想起来。

本模块把待办变成**有默认、有触发、有权威源**的登记表：

  mode=auto     有客观规则       -> 系统自动做，人工只在例外上花时间
  mode=trigger  有触发条件       -> 到期自动做（`armed=true`）或只出声（`armed=false`）
  mode=human    必须人给意图     -> **强制要求 fallback**（不表态时系统默认怎么办）

设计约束（对齐本仓库静默失效铁律）
--------------------------------
- human 条目缺 `fallback` ⇒ **硬报错退出码 2**（不是 WARN。缺 fallback 就是「无限等待」
  这个病本身，必须挡住，不能静默放过）。
- trigger 条目缺 `default_action` ⇒ 同上。
- 条件型触发**必须有求值器**；没有求值器的条目一律进人工队列并标明「条件未接入自动
  求值」，**不许静默显示为「已监控」**。
- 产出**只写日期戳文件**，不写 `*_latest.*` 别名 —— 「认最新一份」的查找式数据源
  本身就是漂移源（铁律 104）。
- `--apply` 只对 **armed=true 且已到期** 的条目生效，且只翻转
  `data/auto_defaults_state.json` 里的开关；**不直接改写产物**（产物每天重生成，
  改写产物等于没改）。

用法
----
    ./decision_queue.py                 # 只读：渲染今日队列
    ./decision_queue.py --json           # 机器可读
    ./decision_queue.py --apply          # 执行 armed+到期的条目（默认不执行）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REGISTRY_PATH = ROOT / "data" / "decision_registry.json"
AUTO_STATE_PATH = ROOT / "data" / "auto_defaults_state.json"
OVERRIDES_PATH = ROOT / "data" / "monday_e_overrides.json"
OUT_DIR = ROOT / "output"

MODES = {"auto", "trigger", "human"}
STATUSES = {"open", "done", "shadow"}
TRIGGER_TYPES = {"date", "condition"}

# 登记表「新鲜度」阈值：超过这么多天没复核过，且还有 open 条目 => 出声
REGISTRY_STALE_DAYS = 45


def _die(msg: str) -> None:
    """配置类错误必须用与「代码崩了」不同的退出码。

    `sys.exit("字符串")` 的退出码恒为 1，与未捕获异常同码，
    消费方无法区分「登记表写错了」与「代码炸了」=> 统一走 2。
    """
    print(f"❌ {msg}")
    sys.exit(2)


# ---------------------------------------------------------------- 基础读取

def _yyyymmdd(raw: object) -> str:
    """把 2026-09-15 / 20260915 / 2026/09/15 统一成 20260915；识别不了返回空串。"""
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return s if len(s) == 8 else ""


def _today() -> str:
    return date.today().strftime("%Y%m%d")


def data_date() -> tuple[str, str]:
    """当日「数据日」。返回 (YYYYMMDD, 来源说明)。

    **不静默兜底到系统日期**：命不中就出声并说明后面用的是系统日期，
    否则「数据日」会悄悄变成「今天」，让所有基于数据日的判断一起漂。
    """
    cands: list[tuple[str, str]] = []
    p = OUT_DIR / "quadrant_thresholds.json"
    if p.is_file():
        try:
            cands.append((_yyyymmdd(json.loads(p.read_text(encoding="utf-8")).get("as_of")), f"{p.name}.as_of"))
        except (OSError, json.JSONDecodeError) as exc:
            # 不许静默 pass：这一路失败会让数据日悄悄换源（甚至退到系统日期），
            # 而「数据日」是所有触发条件的公共输入。
            print(f"⚠️ [SILENT-FAIL] 数据日候选源 {p.name} 读不动：{type(exc).__name__}: {exc} ⇒ 改用下一候选")
    p = OUT_DIR / "signal_demo_all.csv"
    if p.is_file():
        try:
            import csv

            with open(p, newline="", encoding="utf-8-sig") as f:
                vals = [_yyyymmdd(r.get("trade_date")) for r in csv.DictReader(f)]
            vals = [v for v in vals if v]
            if vals:
                cands.append((max(vals), f"{p.name}.max(trade_date)"))
            else:
                print(f"⚠️ [SILENT-FAIL] {p.name} 读到了但 trade_date 全部无法解析 ⇒ 该候选源作废")
        except (OSError, csv.Error, UnicodeDecodeError) as exc:
            print(f"⚠️ [SILENT-FAIL] 数据日候选源 {p.name} 读不动：{type(exc).__name__}: {exc} ⇒ 改用下一候选")
    for v, src in cands:
        if v:
            return v, src
    print("⚠️ [SILENT-FAIL] 数据日三个候选源全部命不中"
          "（quadrant_thresholds.as_of / signal_demo_all.trade_date）"
          f" ⇒ 退化为系统日期 {_today()}，涉及数据日的判断今天都不可信")
    return _today(), "系统日期（兜底）"


# ---------------------------------------------------------------- 登记表

def load_registry(path: Path | None = None) -> dict:
    p = path or REGISTRY_PATH
    if not p.is_file():
        _die(f"登记表不存在：{p}（拒绝以「无待办」静默通过）")
    try:
        reg = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _die(f"登记表读不动 {p.name}：{type(exc).__name__}: {exc}")
    if not isinstance(reg, dict) or not isinstance(reg.get("items"), list):
        _die(f"登记表结构非法：{p.name} 顶层需为对象且含 items 数组")
    return reg


def validate(reg: dict) -> list[str]:
    """返回致命错误列表（非空 => 拒绝继续跑）。"""
    errs: list[str] = []
    if not _yyyymmdd(reg.get("updated")):
        errs.append("顶层 updated 缺失或不是 8 位日期")
    seen: set[str] = set()
    for i, it in enumerate(reg.get("items") or []):
        tag = f"items[{i}]"
        if not isinstance(it, dict):
            errs.append(f"{tag} 不是对象")
            continue
        iid = str(it.get("id") or "").strip()
        if not iid:
            errs.append(f"{tag} 缺 id")
        elif iid in seen:
            errs.append(f"{tag} id 重复：{iid}")
        else:
            seen.add(iid)
            tag = iid
        if not str(it.get("title") or "").strip():
            errs.append(f"{tag} 缺 title")
        mode = str(it.get("mode") or "")
        if mode not in MODES:
            errs.append(f"{tag} mode={mode!r} 非法（需 {sorted(MODES)}）")
        status = str(it.get("status") or "")
        if status not in STATUSES:
            errs.append(f"{tag} status={status!r} 非法（需 {sorted(STATUSES)}）")
        if mode in ("auto", "trigger") and not str(it.get("default_action") or "").strip():
            errs.append(f"{tag} mode={mode} 但缺 default_action（系统不知道自动做什么）")
        # ★ 本模块存在的理由：不允许「无限等待」
        if mode == "human" and not str(it.get("fallback") or "").strip():
            errs.append(f"{tag} mode=human 但缺 fallback ⇒ 就是「无限等待」这个病，拒绝加载")
        trg = it.get("trigger")
        if mode == "trigger":
            if not isinstance(trg, dict):
                errs.append(f"{tag} mode=trigger 但缺 trigger 对象")
            else:
                ttype = str(trg.get("type") or "")
                if ttype not in TRIGGER_TYPES:
                    errs.append(f"{tag} trigger.type={ttype!r} 非法（需 {sorted(TRIGGER_TYPES)}）")
                if ttype == "date" and not _yyyymmdd(trg.get("value")):
                    errs.append(f"{tag} trigger.type=date 但 value 不是 8 位日期：{trg.get('value')!r}")
                if ttype == "condition" and not _evaluator(tag):
                    # 不算致命：如实降级为「需人工判读」，但不许自称已监控
                    pass
    return errs


# ---------------------------------------------------------------- 条件求值器

def _eval_stale_plan() -> tuple[bool, str]:
    """D003：人工计划是否已过期（exec_date < 数据日）。"""
    if not OVERRIDES_PATH.is_file():
        return False, f"{OVERRIDES_PATH.name} 不存在 ⇒ 无计划可陈旧"
    try:
        ov = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"⚠️ [SILENT-FAIL] {OVERRIDES_PATH.name} 读不动：{type(exc).__name__}: {exc}")
        return False, f"读不动 {OVERRIDES_PATH.name}"
    exec_d = _yyyymmdd(ov.get("exec_date"))
    dd, src = data_date()
    if not exec_d:
        return False, f"overrides 缺 exec_date（asof={ov.get('asof')}）"
    hit = exec_d < dd
    return hit, (f"overrides.exec_date={exec_d} " + ("<" if hit else ">=")
                 + f" 数据日={dd}（{src}）；overrides.asof={ov.get('asof')}")


def _eval_archive_conflict() -> tuple[bool, str]:
    """D009：生产产物是否在当日归档之后又被写过（= 存在第三写者）。"""
    dd, _ = data_date()
    prod = OUT_DIR / "signal_demo_top10.csv"
    arch = OUT_DIR / "_archive" / "dated" / f"signal_demo_top10_{dd}.csv"
    if not prod.is_file():
        return False, "生产榜不存在"
    if not arch.is_file():
        return False, f"当日归档不存在（{arch.name}）⇒ 无从比对"
    tm_p = datetime.fromtimestamp(prod.stat().st_mtime)
    tm_a = datetime.fromtimestamp(arch.stat().st_mtime)
    hit = tm_p > tm_a
    return hit, (f"生产榜 {tm_p:%H:%M:%S} vs 归档 {tm_a:%H:%M:%S} "
                 f"=> {'归档后仍有写者' if hit else '一致（生产未被归档后改写）'}")


def _eval_dno_unclassified() -> tuple[bool, str]:
    """D010：do_not_open 里还有多少条「无任何可追溯依据」。

    **动态求值**：读当日产物，不把代码写死在登记表里 —— 名单每周都变，
    写死意味着下周这条待办就过期了（正是登记表要防的病）。
    """
    p = OUT_DIR / "monday_e_plan.json"
    if not p.is_file():
        return False, f"{p.name} 不存在 ⇒ 无从判断（今日不做结论）"
    try:
        plan = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"⚠️ [SILENT-FAIL] 读不动 {p.name}：{type(exc).__name__}: {exc}")
        return False, f"读不动 {p.name}"
    if "do_not_open_unclassified" not in plan:
        # 产物早于本功能上线 => 不能当成「没有」
        return False, "该产物还是旧版（无 do_not_open_unclassified 字段）⇒ 重新生成前不做结论"
    uncls = list(plan.get("do_not_open_unclassified") or [])
    total = len(plan.get("do_not_open") or [])
    hit = bool(uncls)
    return hit, (f"{len(uncls)}/{total} 条无依据：{', '.join(uncls)}" if hit
                 else f"{total} 条全部有可追溯依据 ✅")


_EVALUATORS = {
    "D003": _eval_stale_plan,
    "D009": _eval_archive_conflict,
    "D010": _eval_dno_unclassified,
}


def _evaluator(item_id: str):
    return _EVALUATORS.get(item_id)


# ---------------------------------------------------------------- 求值

def evaluate(reg: dict, today: str) -> dict:
    dd, dd_src = data_date()
    out: dict[str, list] = {"auto_done": [], "auto_declared_but_open": [], "due_armed": [],
                            "due_notify": [], "upcoming": [], "need_human": [],
                            "unmonitored": [], "delegated": [], "notes": []}
    for it in reg["items"]:
        iid = str(it.get("id"))
        mode = str(it.get("mode"))
        status = str(it.get("status"))
        row = {"id": iid, "title": it.get("title"), "mode": mode, "status": status,
               "fallback": it.get("fallback"), "owner": it.get("owner"),
               "auto_flag": it.get("auto_flag"), "notify_only": bool(it.get("notify_only"))}
        if mode == "auto":
            (out["auto_done"] if status == "done" else out["auto_declared_but_open"]).append(row)
            continue
        if mode == "human":
            if status == "open":
                out["need_human"].append(row)
            continue
        # mode == trigger
        trg = it.get("trigger") or {}
        ttype = str(trg.get("type"))
        armed = bool(it.get("armed"))
        detail = ""
        if ttype == "date":
            due_on = _yyyymmdd(trg.get("value"))
            hit = today >= due_on
            days = (datetime.strptime(due_on, "%Y%m%d").date() - datetime.strptime(today, "%Y%m%d").date()).days
            detail = f"触发日 {due_on}" + ("" if hit else f"（还有 {days} 天）")
        else:
            ev = _evaluator(iid)
            if ev is None:
                # 「没人管」与「别的机制在管」必须分开：
                #   前者是真缺口（必须出声）；后者只是本模块不做重复实现。
                (out["delegated"] if it.get("monitored_by") else out["unmonitored"]).append(
                    {**row, "monitored_by": it.get("monitored_by")})
                continue
            try:
                hit, detail = ev()
            except Exception as exc:  # 求值器自己崩了也要出声，不许静默当「未触发」
                print(f"⚠️ [SILENT-FAIL] {iid} 触发求值器异常：{type(exc).__name__}: {exc} ⇒ 按「未触发」显示，但结论不可信")
                hit, detail = False, f"求值器异常：{type(exc).__name__}"
        row["trigger_detail"] = detail
        row["armed"] = armed
        row["default_action"] = it.get("default_action")
        # status=done 才跳过；shadow 只说明「未授权时默认走影子（只出声）」，
        # **不能**用它跳过求值 —— 否则「已授权但状态还写着 shadow」就永远不执行，
        # 而人以为自己已经批准了（本模块首版踩此坑）。
        if status == "done":
            continue
        if hit:
            (out["due_armed"] if armed else out["due_notify"]).append(row)
        else:
            out["upcoming"].append(row)
    out["data_date"] = dd
    out["data_date_src"] = dd_src
    # 登记表自身的新鲜度
    upd = _yyyymmdd(reg.get("updated"))
    if upd:
        age = (datetime.strptime(today, "%Y%m%d").date() - datetime.strptime(upd, "%Y%m%d").date()).days
        if age > REGISTRY_STALE_DAYS and (out["need_human"] or out["due_notify"]):
            out["notes"].append(f"登记表 updated={upd}，已 {age} 天未复核，而仍有 {len(out['need_human'])} 条待人工 ⇒ 复核一次")
    # 人工队列超目标 => 如实报出来（目标 ≤3 是为了让「需要你看」保持可用；超了就该收敛而不是藏起来）
    if len(out["need_human"]) > 3:
        out["notes"].append(
            f"人工队列 {len(out['need_human'])} 条 > 目标 3 条 ⇒ 说明某些条目本该给 fallback 降级为自动"
            f"（而不是靠人多看几条）")
    return out


# ---------------------------------------------------------------- 自动默认开关

def load_auto_state() -> dict:
    """读自动默认开关。文件缺失 => 全关（= 现状行为），但**必须出声**。"""
    if not AUTO_STATE_PATH.is_file():
        print(f"[auto-defaults] {AUTO_STATE_PATH.name} 不存在 ⇒ 所有自动默认开关=off（等于现状行为）")
        return {}
    try:
        d = json.loads(AUTO_STATE_PATH.read_text(encoding="utf-8"))
        flags = d.get("flags") if isinstance(d, dict) and "flags" in d else d
        return flags if isinstance(flags, dict) else {}
    except (OSError, json.JSONDecodeError) as exc:
        print(f"⚠️ [SILENT-FAIL] {AUTO_STATE_PATH.name} 读不动：{type(exc).__name__}: {exc} ⇒ 按全 off 处理")
        return {}


# 自动默认开关 -> 读取它的消费方文件。写开关前**必须**确认有人读，
# 否则就是「写了一个没人消费的标志位」= 假装做过（本仓库最贵的失败模式）。
FLAG_CONSUMERS = {
    "D003_blank_stale_planned": "monday_e_plan.py",
}


def _verify_flag_consumed(flag: str) -> bool:
    src = FLAG_CONSUMERS.get(flag)
    if not src:
        print(f"⚠️ [SILENT-FAIL] 开关 {flag} 没有登记消费方 ⇒ 拒绝置位（写入无人读的标志位等于假装做过）")
        return False
    p = ROOT / src
    if not p.is_file():
        print(f"⚠️ [SILENT-FAIL] 登记的消费方 {src} 不存在 ⇒ 拒绝置位 {flag}")
        return False
    if flag not in p.read_text(encoding="utf-8"):
        print(f"⚠️ [SILENT-FAIL] {src} 里读不到开关名 {flag} ⇒ 消费方已改名/未接线，拒绝置位")
        return False
    return True


def apply_due(res: dict) -> int:
    """只对 armed=true 且已到期的条目翻转开关。返回执行条数。

    开关名来自登记表的 `auto_flag`（**不在代码里另存一份映射**，避免两处不同步）。
    条目没有 `auto_flag` 时：
      · `notify_only=true` -> 正常（该条目的动作就是「出声」，不需要开关）
      · 否则              -> 报警（已授权却没有实现 = 缺口，不许静默当做过）
    """
    state = load_auto_state()
    flags = dict(state)
    n = 0
    for row in res["due_armed"]:
        flag = row.get("auto_flag")
        if not flag:
            if row.get("notify_only"):
                print(f"ℹ️ {row['id']} 为出声型条目（notify_only）⇒ 无需开关，其动作由渲染输出承担")
            else:
                print(f"⚠️ [SILENT-FAIL] {row['id']} 已授权且到期，但既无 auto_flag 也非 notify_only "
                      f"⇒ **不执行**（拒绝假装做过）。要实现请在代码里接线并登记 auto_flag。")
            continue
        if not _verify_flag_consumed(flag):
            continue
        flags[flag] = True
        print(f"✅ 已置位 {flag}=true（{row['id']} {row['title']}）← 消费方 {FLAG_CONSUMERS[flag]}")
        n += 1
    if n:
        AUTO_STATE_PATH.write_text(
            json.dumps({"schema": 1, "updated": date.today().strftime("%Y%m%d"), "flags": flags},
                       ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"   -> 已写 {AUTO_STATE_PATH}")
    return n


# ---------------------------------------------------------------- 渲染

def render(res: dict, reg: dict, today: str) -> str:
    L: list[str] = []
    L.append(f"# 待决队列 · {today[:4]}-{today[4:6]}-{today[6:]}")
    L.append("")
    L.append(f"数据日 {res['data_date']}（{res['data_date_src']}）｜ 登记表 updated={reg.get('updated')}"
             f"｜ 条目 {len(reg['items'])}")

    L.append("")
    L.append(f"## ✅ 已自动（{len(res['auto_done'])}）")
    for r in res["auto_done"]:
        L.append(f"- **{r['id']}** {r['title']}")
    if not res["auto_done"]:
        L.append("- （无）")

    if res["auto_declared_but_open"]:
        L.append("")
        L.append(f"## 🔴 声称自动但未落地（{len(res['auto_declared_but_open'])}）")
        L.append("> `mode=auto` 却 `status=open` ⇒ 登记表与代码不一致，属静默失效，须立刻处理")
        for r in res["auto_declared_but_open"]:
            L.append(f"- **{r['id']}** {r['title']}")

    if res["due_armed"]:
        L.append("")
        L.append(f"## 🤖 已到期 · 已授权（{len(res['due_armed'])}）")
        for r in res["due_armed"]:
            L.append(f"- **{r['id']}** {r['title']}")
            L.append(f"  - 触发：{r.get('trigger_detail')}")
            L.append(f"  - 动作：{r.get('default_action')}")

    if res["due_notify"]:
        L.append("")
        L.append(f"## ⏰ 已到期 · 未授权（{len(res['due_notify'])}）")
        L.append("> 到点了但你没授权 ⇒ 只出声、不动作。授权方式：把登记表里该条的 `armed` 改 true（或直接说一句）")
        for r in res["due_notify"]:
            L.append(f"- **{r['id']}** {r['title']}")
            L.append(f"  - 触发：{r.get('trigger_detail')}")
            L.append(f"  - 授权后会做：{r.get('default_action')}")

    n_h = len(res["need_human"])
    L.append("")
    L.append(f"## ⏳ 需要你看（{n_h} · 目标 ≤3）")
    if n_h == 0:
        L.append("- （无）")
    for i, r in enumerate(res["need_human"], 1):
        L.append(f"{i}. **{r['id']}** {r['title']}")
        L.append(f"   - 你不表态时系统会：{r.get('fallback')}")

    if res["unmonitored"]:
        L.append("")
        L.append(f"## 👁 条件未接入自动求值（{len(res['unmonitored'])}）")
        L.append("> 这些条目声称「条件触发」，但既没有求值器也没有别的机制在管 ⇒ 系统无法自己判断，实际仍需人工判读")
        for r in res["unmonitored"]:
            L.append(f"- **{r['id']}** {r['title']}")

    if res["delegated"]:
        L.append("")
        L.append(f"## 🔗 由其他机制监控（{len(res['delegated'])}）")
        L.append("> 本模块不重复实现，交给既有检测器；这里只做索引")
        for r in res["delegated"]:
            L.append(f"- **{r['id']}** {r['title']} ｜ 监控方：{r.get('monitored_by')}")

    if res["upcoming"]:
        L.append("")
        L.append(f"## 📅 下一到期（{len(res['upcoming'])}）")
        for r in sorted(res["upcoming"], key=lambda x: str(x.get("trigger_detail"))):
            mark = "已授权" if r.get("armed") else "未授权"
            L.append(f"- **{r['id']}** {r['title']} ｜ {r.get('trigger_detail')} ｜ {mark}")

    if res["notes"]:
        L.append("")
        L.append("## ⚠️ 提示")
        for t in res["notes"]:
            L.append(f"- {t}")
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description="待决项登记与自动默认引擎")
    ap.add_argument("--json", action="store_true", help="输出机器可读结果（不落盘）")
    ap.add_argument("--apply", action="store_true",
                    help="执行 armed=true 且已到期的条目（**默认不渲染**，避免用昨天产物写出一个今天日期的文件）")
    ap.add_argument("--render", action="store_true", help="与 --apply 同用时也渲染（默认 --apply 不渲染）")
    ap.add_argument("--registry", type=Path, default=None)
    args = ap.parse_args()

    reg = load_registry(args.registry)
    errs = validate(reg)
    if errs:
        print("❌ 登记表校验失败：")
        for e in errs:
            print(f"   - {e}")
        sys.exit(2)

    today = _today()
    res = evaluate(reg, today)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    # ★ 链上分两个时点跑：早段（step 2b）只 --apply 置位；晚段（step 7e）只渲染。
    #   若早段也渲染，会用**昨天的产物**写出**今天日期**的队列文件 ——
    #   正是本仓库最贵的失败模式（顶新 asof、装旧内容）。
    if args.render or not args.apply:
        md = render(res, reg, today)
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        dest = OUT_DIR / f"decision_queue_{today}.md"
        dest.write_text(md, encoding="utf-8")
        print(md)
        print(f"（已写 {dest}）")

    if args.apply:
        n = apply_due(res)
        print(f"（--apply：执行 {n} 条）")
    elif res["due_armed"]:
        print(f"⚠️ 有 {len(res['due_armed'])} 条已授权且到期，但未加 --apply ⇒ 本次未执行")

    # 声称自动却未落地 = 登记表级静默失效（由 daily_sanity_check 的 C15 升级为 WARN 级）
    return 0


if __name__ == "__main__":
    sys.exit(main())
