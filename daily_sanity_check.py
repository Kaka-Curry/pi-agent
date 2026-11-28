#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
daily_sanity_check.py — 每日自检：让数据错误自己暴露，而不是等人工复盘发现。

为什么需要它
------------
2026-09-03 一次人工复盘连续挖出 4 个缺陷，它们的共同点是**静默**——
系统每天照常出报告，数字是错的，但没有任何环节报错：

  1. gross 恒等于 100%（权重分母用了持仓市值，数学恒等）→ 现金永远显示 0%，
     据此建议「再砍 35% 仓位」，而真实现金有 26%
  2. 板块映射表 12 个代码全是老持仓，11 只持仓中 9 只缺失被静默归入 EQUIP
     → 伪造出「其他设备 87%」，板块轮动建议方向因此完全相反
  3. 日报「持仓12只」硬编码，12 只里 11 只已清仓，实际持仓零覆盖
  4. holdings.json 的 last_price 无人刷新 → PM 引擎用 8/14 的价算 9/2 的盈亏

这 4 个都在「报告照常生成、数字已失真」的模式下运行了数天到数周。
本脚本把这类检查固化，跑在主链之后，失败即退出码非 0。

检查项
------
  C1 价格新鲜度   账本 last_price 是否等于最新收盘价（防价格滞后）
  C2 分类法覆盖   三套板块/主题表是否覆盖持仓（防静默归 UNKNOWN / 主题暴露假分组）
                  分级（2026-09-14）：主链消费表缺 → FAIL；audit-only 透镜缺 → WARN
  C3 guardian同步 guardian_targets 持仓集合是否与账本一致（防指向已清仓票）
  C4 权重合规     单票是否 > 25%（veto_single_name_overweight）
  C5 仓位口径     gross/现金是否在合理区间（防恒等式错误复现）
  C6 账本完整性   必需字段、股数/成本是否为正
  C7 已实现盈亏   卖出成交价是否已补录；自动侦测「已清仓但未登记」的票
  C8 产出陈旧     活产出是否落后于行情日；新增僵尸产出告警（防整份数据过期不自知）
  C9 日链产出     paper_ab / 埋弧缓存 / 板后透镜 / Hermes 简报是否对齐行情日
  C10 双账本一致  dual_account_holdings ↔ holdings（代码/股数/成本）
  C11 财务池报告期 财报报告期是否落后于法定应披露期（防「产出时间新、内容旧」）
  C12 计划陈旧     人工 overrides 的 asof/exec_date 是否落在数据日（防「顶新 asof、装旧内容」）
  C13 最新一份源   「文件名不带日期」的透镜 signal_date 与写者窗口（防静默漂移 + 第二写者）
                  分级（2026-09-15）：消费方是象限纵轴（展示层）→ WARN
                  2026-09-23 FIX-C13-B：带 provenance 的产物改判 written_by 是否在
                  KNOWN_WRITERS 名单内（合法日链写入不再误报第二写者）
  C14 生产榜vs归档 生产榜 ts_code 有序序列是否等于当日归档版（防「A/B 基线读的榜
                  ≠ 生产实际发出的榜」）；归档只由审计全链做，故两者不同即存在第三写者
  C15 待决队列健康 `data/decision_registry.json` 校验 + 三项治理卫生：声称自动却没落地 /
                  已授权但无实现 / 条件型条目没求值器（防「自动 + 极简人工」本身静默失效）

用法
----
    python3 daily_sanity_check.py                # 全检
    python3 daily_sanity_check.py --json         # 机器可读输出
    python3 daily_sanity_check.py --fix          # 自动修复可修项（价格、guardian）

退出码
------
    0 = 全部通过（可能有 WARN）；1 = 有 FAIL

设计原则
--------
只做「事实核对」，不做任何主观判断，不产生买卖信号。
每项检查都给出可追溯的数据依据（哪个文件、哪个字段、期望值 vs 实际值）。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOLDINGS = ROOT / "data" / "holdings.json"
GUARDIAN = ROOT / "data" / "guardian_targets.json"
SECTOR_MAP = ROOT / "data" / "sector_map.json"
TECH_DIR = ROOT / "output" / "technicals"
DUAL = ROOT / "data" / "dual_account_holdings.json"
PNL_INPUT = ROOT / "data" / "realized_pnl_input.json"
STATE = ROOT / "data" / "output_staleness_state.json"
SANITY_DIR = ROOT / "output" / "sanity_check"   # 2026-09-15 P1：自检结论落盘目录
FUND_CSV = ROOT / "output" / "pool_fundamentals_latest.csv"   # 2026-09-15 C11
SIGNAL_DEMO = ROOT / "output" / "signal_demo_all.csv"          # 2026-09-15 C11（取数据日）

SINGLE_NAME_CAP = 0.25
DEFAULT_CAPITAL = {"aggressive": 387512.76, "stable": 71914.00}   # 2026-09-20 随 9/18 最新持仓同步
# 2026-09-14：Kaka 回写新持仓后按持仓成本重算（旧值 350000/80000 已不匹配）。

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
ICON = {PASS: "✅", WARN: "⚠️ ", FAIL: "❌"}


class Check:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, cid: str, title: str, status: str, detail: str,
            evidence: str = "") -> None:
        self.items.append({"id": cid, "title": title, "status": status,
                           "detail": detail, "evidence": evidence})

    @property
    def n_fail(self) -> int:
        return sum(1 for i in self.items if i["status"] == FAIL)

    @property
    def n_warn(self) -> int:
        return sum(1 for i in self.items if i["status"] == WARN)


def latest_technicals() -> Path | None:
    c = sorted(TECH_DIR.glob("technicals_2*.csv"))
    return c[-1] if c else None


def data_asof() -> str:
    """自检针对的**数据日**（不是运行日）—— 取最新 technicals 文件名的日期。

    用数据日而非「今天」：跨周末 / 节假日运行时，「今天」会把结论挂到错误的
    日期上，从而制造「数据没到当日」的假象。
    """
    t = latest_technicals()
    if t is not None:
        stamp = t.stem.rsplit("_", 1)[-1]
        if stamp.isdigit() and len(stamp) == 8:
            return stamp
    return datetime.now().strftime("%Y%m%d")


def persist_result(ck: "Check") -> Path:
    """把自检结论落盘（带数据日，**不会覆盖别的日子**）。

    背景（铁律 80⑤，2026-09-15 P1 落地）：自检结果原先只 print 进
    `/tmp/daily_decision_step_*.log`，且**同名被下一次运行覆盖** ⇒ 事后无法回答
    「那天到底哪一项 FAIL」。2026-09-14 因此连续两轮误归因：把唯一失败项
    **C2** 误判成 **C1**（C1 实测 PASS），进而重跑了一个对 C2 毫无作用的版本
    （172s×2/日）。

    产出：
      output/sanity_check/sanity_<数据日>.json  —— 当日完整结论（逐项，含依据）
      output/sanity_check/history.csv           —— 一行摘要，供跨日扫描
    """
    SANITY_DIR.mkdir(parents=True, exist_ok=True)
    day = data_asof()
    payload = {
        "as_of": day,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "n_fail": ck.n_fail,
        "n_warn": ck.n_warn,
        "items": ck.items,
    }
    out = SANITY_DIR / f"sanity_{day}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                   encoding="utf-8")

    hist = SANITY_DIR / "history.csv"
    fresh = not hist.exists()
    with open(hist, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if fresh:
            w.writerow(["as_of", "generated_at", "n_fail", "n_warn",
                        "fail_items", "warn_items"])
        w.writerow([day, payload["generated_at"], ck.n_fail, ck.n_warn,
                    "|".join(i["id"] for i in ck.items if i["status"] == FAIL),
                    "|".join(i["id"] for i in ck.items if i["status"] == WARN)])
    return out


def load_prices(path: Path) -> tuple[dict[str, float], str]:
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    px = {}
    bad: list[str] = []
    for r in rows:
        code = (r.get("ts_code") or r.get("code") or "").strip()
        try:
            px[code] = float(r["close"])
        except (KeyError, TypeError, ValueError):
            bad.append(code or "<无代码>")
            continue
    # 2026-09-03 修正（第 6 波静默失效治理）：自检工具自己不能静默。
    # 原实现逐行 `continue`，若 technicals CSV 列名变更会**全部行跳过** → px 全空，
    # 于是 C1「价格新鲜度」检查覆盖 0 只票却照样可能报绿。现在按失败率告警。
    if bad:
        print(f"[sanity] ⚠️ {len(bad)}/{len(rows)} 行收盘价解析失败"
              f"（{len(bad) / max(len(rows), 1):.0%}）：{', '.join(bad[:8])}"
              f"{' …' if len(bad) > 8 else ''}")
        if not px:
            print(f"[sanity] ⚠️ 全部行解析失败 → 价格表为空，"
                  f"极可能是 {path.name} 列名变更；C1 新鲜度检查**无覆盖**")
    stem = path.stem.replace("technicals_", "")
    return px, (stem if stem.isdigit() and len(stem) == 8 else "?")


def load_capital() -> tuple[dict[str, float], str]:
    """返回 (资本字典, 来源说明)。

    2026-09-03 修正：原实现 `except Exception: pass` 后 `return dict(DEFAULT_CAPITAL)`，
    调用方拿到默认值却**无从知晓**，而 C5 的报告文案固定写
    「依据: 资本口径来自 dual_account_holdings.json」—— 读取失败时这句是**假的溯源声明**。
    当前默认值与文件值恰好相同（350000/80000），所以数字暂时没错；
    一旦你调整了账户资金而文件恰好读不了，C5 会用旧默认值算 gross 并仍然声称来自文件。
    现把来源一并返回，由调用方如实标注。
    """
    try:
        d = json.load(open(DUAL, encoding="utf-8"))
        cap = {a: float(d[a]["capital"]) for a in DEFAULT_CAPITAL
               if isinstance(d.get(a), dict) and d[a].get("capital")}
        if set(cap) == set(DEFAULT_CAPITAL):
            return cap, (
                f"dual_account_holdings.json"
                f"（aggressive {cap['aggressive']:,.0f} + stable {cap['stable']:,.0f}）"
            )
    except Exception as exc:
        print(f"[sanity] ⚠️ 资本读取失败（{type(exc).__name__}: {exc}）→ {DUAL}")
        return dict(DEFAULT_CAPITAL), f"⚠️ 回退默认值（{DUAL} 不可用），非真实账户口径"
    return dict(DEFAULT_CAPITAL), f"⚠️ 回退默认值（{DUAL} 缺少账户资本字段）"


def check_price_freshness(ck: Check, holdings: list[dict]) -> None:
    """C1 价格新鲜度"""
    p = latest_technicals()
    if not p:
        ck.add("C1", "价格新鲜度", FAIL, "找不到 technicals_*.csv", str(TECH_DIR))
        return
    px, date = load_prices(p)
    stale = []
    # 2026-09-03 修正：原为 `if new is None: continue` —— 找不到价格的持仓被静默跳过，
    # 结果哪怕 11 只里只有 1 只能比对上，C1 也照样报 PASS「账本价格 = 日期 收盘价」，
    # 等于用**部分覆盖冒充全覆盖**。现把未覆盖的持仓单独列出并告警。
    no_px = []
    for h in holdings:
        new = px.get(h["ts_code"])
        if new is None:
            no_px.append(f"{h['ts_code']} {h.get('name', '')}".strip())
            continue
        if abs(float(h.get("last_price") or 0) - new) > 0.01:
            stale.append(f"{h['name']} 账本{float(h['last_price']):.2f} vs 收盘{new:.2f}")
    if stale:
        ck.add("C1", "价格新鲜度", FAIL,
               f"账本价格滞后于 {date}，{len(stale)} 只不一致（下游盈亏/权重全部失真）",
               "; ".join(stale[:4]))
    elif no_px:
        ck.add("C1", "价格新鲜度", WARN,
               f"{len(no_px)}/{len(holdings)} 只在 {date} 行情文件中无价格，"
               f"**未参与比对**（仅 {len(holdings) - len(no_px)} 只被验证）",
               "; ".join(no_px[:5]))
    else:
        ck.add("C1", "价格新鲜度", PASS, f"账本价格 = {date} 收盘价", p.name)


def check_sector_map(ck: Check, holdings: list[dict]) -> None:
    """C2 分类法覆盖 —— 三套并行的板块/主题表是否都覆盖当前持仓。

    2026-09-03 扩到全口径。原先只查 sector_map.json，结果同一次排查里
    在 lifecycle_overlay 又挖出一处**同型**缺口：它的 STOCK_THEME 有 28 条
    但只覆盖当前 11 只持仓中的 3 只，其余 8 只静默落到 UNKNOWN，
    portfolio_risk 因此输出「UNKNOWN 71%」的主题暴露，并据此报出一条
    **由映射缺口凭空产生**的纪律 breach（UNKNOWN 71% > 30% 上限）。

    项目的分类法现状（互不相通，各有各的口径）：
      - data/sector_map.json        25 条 → 4 个大类（SEMI/OPTICAL/AI_SERVER/EQUIP…）
      - lifecycle_overlay.STOCK_THEME 28 条 → 佩雷斯主题（OPTICAL_800G_1P6T…）
      - universe.STOCK_THEME_TAGS   178 条 → 中文标签（可关键词回退）
      - data/sector_momentum.json   7 个板块（每日刷新，中文名）
    四套**无法直接 join**，任何跨表取值都必须先确认口径，否则又是一次静默错配。

    分级（2026-09-14，Kaka 拍板 P0-1）
    --------------------------------
    原先三套表混成一个 FAIL，后果是 **audit-only 的 lifecycle 缺口把整条主链判失败**：
    C2 每日 FAIL ⇒ step 3（daily_core --recap-only）与 step 8（本脚本）退出码皆 1
    ⇒ 18:00 自动化判定失败并重跑（实测 172s×2/日），而**重跑对缺口毫无作用**
    ——缺口只能靠补录，重跑只是把「生命周期主题表缺 7 只」再打印一遍。

    分流后：
      FAIL —— data/sector_map.json（主链消费：refresh_sector_momentum=step 4、pm_decision_engine）
      WARN —— lifecycle_overlay.STOCK_THEME（消费方 portfolio_risk / portfolio_rebalance /
              indicator_scoreboard / portfolio_risk_budget，**均不在主链 11 步内**）
              universe.STOCK_THEME_TAGS（有关键词回退，原作者注释即「不致命，仅提示」）

    ⚠️ **降级 ≠ 静默**：缺口数字仍逐日打印（只挂在 WARN 而非 FAIL），补录后自动回 PASS。
    """
    gaps: list[str] = []      # 主链消费表缺口 → FAIL
    warns: list[str] = []     # audit-only 透镜缺口 → WARN
    ok: list[str] = []

    # ① sector_map
    if not SECTOR_MAP.exists():
        ck.add("C2", "分类法覆盖", FAIL, "data/sector_map.json 不存在", str(SECTOR_MAP))
        return
    try:
        sm = {k: v for k, v in json.load(
            open(SECTOR_MAP, encoding="utf-8")).items() if not k.startswith("_")}
    except Exception as e:
        ck.add("C2", "分类法覆盖", FAIL, f"sector_map.json 解析失败: {e}", "")
        return
    miss_sm = [f"{h['name']}" for h in holdings if h["ts_code"] not in sm]
    if miss_sm:
        gaps.append(f"sector_map 缺 {len(miss_sm)} 只（{', '.join(miss_sm[:4])}）")
    else:
        ok.append(f"sector_map {len(holdings)}/{len(holdings)}")

    # ② lifecycle_overlay.STOCK_THEME
    try:
        import lifecycle_overlay as life
        th = life.STOCK_THEME
        miss_th = [f"{h['name']}" for h in holdings if h["ts_code"] not in th]
        if miss_th:
            warns.append(f"lifecycle 主题表缺 {len(miss_th)} 只（{', '.join(miss_th[:4])}）"
                         f"→ 会静默落 UNKNOWN，主题暴露与纪律 breach 均为假分组"
                         f"（audit-only，不影响主链打分）")
        else:
            ok.append(f"lifecycle 主题表 {len(holdings)}/{len(holdings)}")
    except Exception as e:
        warns.append(f"lifecycle 主题表不可用（{type(e).__name__}: {e}）→ 本项未检查")

    # ③ universe.STOCK_THEME_TAGS（有关键词回退，缺口不致命，仅提示）
    try:
        import universe as U
        tags = U.STOCK_THEME_TAGS
        miss_tg = [f"{h['name']}" for h in holdings if h["ts_code"] not in tags]
        if miss_tg:
            warns.append(f"universe 标签缺 {len(miss_tg)} 只（走关键词回退，口径可能漂移）")
        else:
            ok.append(f"universe 标签 {len(holdings)}/{len(holdings)}")
    except Exception as e:
        warns.append(f"universe 标签不可用（{type(e).__name__}: {e}）→ 本项未检查")

    covered = ("｜已覆盖：" + "、".join(ok)) if ok else ""
    evidence = ("主链消费表（缺 → FAIL）：data/sector_map.json；"
                "audit-only 透镜（缺 → WARN）：lifecycle_overlay.STOCK_THEME、"
                "universe.STOCK_THEME_TAGS。任何跨表取值前先确认口径（四套分类法互不相通）")
    if gaps:
        ck.add("C2", "分类法覆盖", FAIL,
               "；".join(gaps + warns) + covered, evidence)
    elif warns:
        ck.add("C2", "分类法覆盖", WARN,
               "；".join(warns) + covered + "｜主链消费分类法无缺口", evidence)
    else:
        ck.add("C2", "分类法覆盖", PASS,
               f"{len(holdings)} 只在三套分类法中均已归类（{'、'.join(ok)}）", "")


def check_guardian_sync(ck: Check, holdings: list[dict]) -> None:
    """C3 guardian 与账本同步"""
    if not GUARDIAN.exists():
        ck.add("C3", "Guardian同步", FAIL, "guardian_targets.json 不存在", "")
        return
    try:
        g = json.load(open(GUARDIAN, encoding="utf-8"))
    except Exception as e:
        ck.add("C3", "Guardian同步", FAIL, f"解析失败: {e}", "")
        return
    gset = set(g.get("names", {})) | set(g.get("stable", {}).get("names", {}))
    hset = {h["ts_code"] for h in holdings}
    ghost = gset - hset   # guardian 有、账本没有 = 指向已清仓票
    missing = hset - gset  # 账本有、guardian 没有 = 风控盲区
    if ghost or missing:
        parts = []
        if ghost:
            parts.append(f"幽灵持仓 {len(ghost)} 只（建议指向已清仓票）: "
                         + ", ".join(sorted(ghost)[:5]))
        if missing:
            parts.append(f"风控盲区 {len(missing)} 只: " + ", ".join(sorted(missing)[:5]))
        ck.add("C3", "Guardian同步", FAIL, " ｜ ".join(parts),
               f"guardian asof={g.get('asof')}")
    else:
        ck.add("C3", "Guardian同步", PASS,
               f"持仓集合一致（{len(hset)} 只），asof={g.get('asof')}", "")


def check_weight_compliance(ck: Check, holdings: list[dict]) -> None:
    """C4 单票权重合规"""
    cap, _cap_src = load_capital()
    over = []
    for h in holdings:
        c = float(cap.get(h.get("account", "aggressive"), 1)) or 1
        w = float(h["last_price"]) * int(h["shares"]) / c
        if w > SINGLE_NAME_CAP:
            over.append(f"{h['name']} {w:.1%}（{h.get('account','?')}）")
    if over:
        ck.add("C4", "单票权重", WARN,
               f"{len(over)} 只 > {SINGLE_NAME_CAP:.0%} 上限（veto_single_name_overweight）",
               "; ".join(over))
    else:
        ck.add("C4", "单票权重", PASS, f"全部 ≤ {SINGLE_NAME_CAP:.0%}", "")


def check_gross(ck: Check, holdings: list[dict]) -> None:
    """C5 仓位口径 —— 防 gross 恒等式错误复现"""
    cap, cap_src = load_capital()
    total_cap = sum(cap.values())
    total_mv = sum(float(h["last_price"]) * int(h["shares"]) for h in holdings)
    gross = total_mv / total_cap
    # 恒等错误特征：gross 恰好 == 1.0（分母误用持仓市值时必然发生）
    if abs(gross - 1.0) < 1e-9:
        ck.add("C5", "仓位口径", FAIL,
               "gross 恰好 = 100%（现金 0%）——这是权重分母误用「持仓市值」的"
               "数学恒等特征，非真实满仓。检查 pm_decision_engine 的 load_capital()。",
               f"市值 {total_mv:,.0f} / 资本 {total_cap:,.0f}")
    elif not (0 < gross <= 1.2):
        ck.add("C5", "仓位口径", FAIL,
               f"gross={gross:.1%} 超出合理区间 (0, 120%]",
               f"市值 {total_mv:,.0f} / 资本 {total_cap:,.0f}")
    else:
        cash = 1 - gross
        st = PASS if cash >= 0 else WARN
        ck.add("C5", "仓位口径", st,
               f"gross {gross:.1%} / 现金 {cash:.1%}（市值 {total_mv:,.0f}，资本 {total_cap:,.0f}）",
               # 2026-09-03 修正：原来固定写「来自 dual_account_holdings.json」，
               # 但 load_capital 失败时会静默回退默认值 → 溯源声明是假的。改为如实标注来源。
               f"资本口径来自 {cap_src}，未经券商对账"
               if st == PASS else "现金为负，资本口径可能偏小")


def check_ledger_integrity(ck: Check, holdings: list[dict]) -> None:
    """C6 账本完整性"""
    bad = []
    for h in holdings:
        for f in ("ts_code", "name", "shares", "cost_price", "last_price", "account"):
            if f not in h:
                bad.append(f"{h.get('ts_code','?')} 缺字段 {f}")
                break
        else:
            if int(h["shares"]) <= 0:
                bad.append(f"{h['name']} 股数 {h['shares']} ≤ 0")
            if float(h["cost_price"]) <= 0:
                bad.append(f"{h['name']} 成本 {h['cost_price']} ≤ 0")
            if float(h["last_price"]) <= 0:
                bad.append(f"{h['name']} 现价 {h['last_price']} ≤ 0")
    if bad:
        ck.add("C6", "账本完整性", FAIL, f"{len(bad)} 处问题", "; ".join(bad[:5]))
    else:
        ck.add("C6", "账本完整性", PASS, f"{len(holdings)} 只字段完整且数值为正", "")


def check_realized_pnl(ck: Check, holdings: list[dict]) -> None:
    """C7 已实现盈亏完整性 —— 防清仓盈亏永远不进账本

    背景：2026-09-03 发现 8/31 清仓 8 只 + 生益减 600 股 + 9/1 清中微，
    共 10 笔卖出的盈亏**从未进过任何账本**（系统只有浮盈，没有已实现概念），
    业绩口径残缺了 3 天没人发现。

    本项做两件事：
      (a) 模板里还有多少笔没补成交价 → 提醒补录
      (b) **自动侦测新发生的清仓**：对比持仓历史快照与当前账本，
          任何「曾经持有 → 现在没持有 → 但不在补录模板里」的票都会被点名。
          这样下次再清仓，第二天自检就会喊，不会又攒成历史缺口。
    """
    if not PNL_INPUT.exists():
        ck.add("C7", "已实现盈亏", WARN,
               "data/realized_pnl_input.json 不存在 → 系统没有已实现盈亏核算，"
               "清仓盈亏会永久丢失（当前业绩只含浮盈）",
               "补录入口缺失")
        return

    try:
        cfg = json.loads(PNL_INPUT.read_text(encoding="utf-8"))
    except Exception as exc:
        ck.add("C7", "已实现盈亏", FAIL,
               f"补录模板解析失败（{type(exc).__name__}: {exc}）→ 无法核算已实现盈亏",
               str(PNL_INPUT.relative_to(ROOT)))
        return

    events = cfg.get("events") or []
    unfilled = [e for e in events if e.get("sell_price") is None]
    filled = len(events) - len(unfilled)

    # (b) 侦测未登记的清仓：历史快照里出现过、当前不持有、且模板没覆盖
    seen: dict[str, str] = {}
    for p in sorted((ROOT / "data").glob("holdings.json.bak_*")):
        try:
            for h in json.loads(p.read_text(encoding="utf-8")):
                seen.setdefault(h["ts_code"], h.get("name", h["ts_code"]))
        except Exception as exc:
            # 2026-09-03：单个快照坏了不能静默跳过 —— 那样「历史上持有过什么」就会少一块，
            # 清仓侦测随之漏报。必须喊出来（但不停：其余快照仍可用于侦测）。
            print(f"[sanity] ⚠️ 历史快照 {p.name} 读取失败"
                  f"（{type(exc).__name__}: {exc}）→ 该快照内的代码未纳入清仓侦测，"
                  f"若其中有已清仓票，C7 会**漏报**")
            continue
    for p in (ROOT / "data" / "holdings.json",):
        try:
            for h in json.loads(p.read_text(encoding="utf-8")):
                seen.setdefault(h["ts_code"], h.get("name", h["ts_code"]))
        except Exception as exc:
            print(f"[sanity] ⚠️ 当前账本 {p.name} 读取失败（{type(exc).__name__}: {exc}）"
                  f"→ 清仓侦测的「历史持有集合」可能不完整，C7 可能**误报或漏报**")
    held_now = {h["ts_code"] for h in holdings}
    covered = {e["ts_code"] for e in events}
    ghosts = sorted((c, seen[c]) for c in set(seen) - held_now - covered)

    detail = f"模板 {len(events)} 笔，已补 {filled} 笔"
    if unfilled:
        names = "、".join(f"{e.get('name')}({e.get('sell_date')})" for e in unfilled[:4])
        more = f" 等 {len(unfilled)} 笔" if len(unfilled) > 4 else ""
        detail += f"｜缺 {len(unfilled)} 笔成交价：{names}{more}"
    if ghosts:
        gnames = "、".join(f"{n}({c})" for c, n in ghosts[:4])
        detail += f"｜另有 {len(ghosts)} 只已清仓但未登记：{gnames}"

    if ghosts:
        ck.add("C7", "已实现盈亏", WARN,
               detail,
               "把卖出日期/股数/成交价补进 data/realized_pnl_input.json 的 events，"
               "再跑 ./.venv/bin/python compute_realized_pnl.py")
    elif unfilled:
        ck.add("C7", "已实现盈亏", WARN,
               detail,
               "成交价未补 → 已实现盈亏只有收盘价估算值，不可作业绩引用；"
               "补完跑 compute_realized_pnl.py 生效")
    else:
        ck.add("C7", "已实现盈亏", PASS,
               detail, "全部成交价已补，可跑 compute_realized_pnl.py 出已实现盈亏")


def check_output_staleness(ck: Check) -> None:
    """C8 产出陈旧 —— 防「整份数据过期而不自知」。

    2026-09-03 建立。当天扫描 data/ 下带日期的产出，25 份里 **20 份**停在
    2026-08-14/15（落后 20 个数据日）：格式完好、读取无报错，谁读到谁拿到
    20 天前的数字，而没有任何机制提示。这不是数字算错，是**整份数据过期**——
    比算错更隐蔽，因为算错还有机会被反查发现，过期则连「该去反查」的提示都没有。

    判定（刻意分级，避免天天误报把真信号淹掉）：
      - LIVE_OUTPUTS 里的产出落后 → FAIL（每日链故障，必须修）
      - 新增僵尸（上次还不是僵尸的文件）→ WARN（某个刷新环节停了）
      - 存量僵尸只计数不报警（一次性分析产物，属已知待清理项）
    唯一实现在 data_freshness.output_staleness_report / load_fresh_json。
    """
    try:
        import data_freshness as dfr
    except Exception as e:
        ck.add("C8", "产出陈旧", WARN, f"守卫模块不可用（{type(e).__name__}: {e}）",
               "未做产出新鲜度检查，本项结论为空——不等于没问题")
        return

    rep = dfr.output_staleness_report()
    md = rep["market_date"]

    known: set[str] = set()
    if STATE.exists():
        try:
            known = set(json.load(open(STATE, encoding="utf-8")).get("zombie_files") or [])
        except Exception as e:
            print(f"[C8] ⚠️ 历史僵尸清单读取失败（{type(e).__name__}: {e}）"
                  f"→ 新增僵尸侦测降级：本次全部僵尸视作已知，可能漏报")
    now = {z["file"] for z in rep["zombies"]}
    new = sorted(now - known)
    zombie_days = sorted({z["as_of"] for z in rep["zombies"]})

    if rep["fails"]:
        names = "、".join(f"{f['file']}({f['as_of']}，落后{f['lag_days']}天)"
                         for f in rep["fails"][:3])
        ck.add("C8", "产出陈旧", FAIL,
               f"活产出 {len(rep['fails'])} 份落后于行情日 {md}：{names}",
               "这些是每日链产出，落后说明链没跑或跑到一半挂了 → 先跑 run_daily_decision.sh")
    elif new:
        ck.add("C8", "产出陈旧", WARN,
               f"新增 {len(new)} 份僵尸产出：{'、'.join(new[:4])}"
               f"（它们的刷新环节停了；存量僵尸 {len(now)} 份，基准行情日 {md}）",
               "确认这些产出是否还需要；不再需要的走目录卫生流程归档，仍需要的接回链上")
    else:
        ck.add("C8", "产出陈旧", PASS,
               f"活产出全部新鲜（{len(rep['live_outputs'])} 份 ≤ {rep['max_lag_days']} 天）"
               f"｜存量僵尸 {len(now)} 份"
               f"（停在 {' / '.join(zombie_days) if zombie_days else '无'}，"
               f"非故障但读到须用 load_fresh_json 自检）",
               f"基准行情日 {md}")

    try:
        STATE.write_text(json.dumps({"updated": md, "zombie_files": sorted(now)},
                                    ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[C8] ⚠️ 僵尸清单写入失败（{type(e).__name__}: {e}）→ 下次无法侦测新增僵尸")



def flatten_dual_holdings(dual: dict) -> dict[str, dict]:
    """dual_account_holdings → {ts_code: {account, shares, cost_price, last_price, name}}。"""
    out: dict[str, dict] = {}
    for acct in ("aggressive", "stable"):
        block = dual.get(acct) or {}
        for h in block.get("holdings") or []:
            code = str(h.get("ts_code") or "").strip()
            if not code:
                continue
            out[code] = {
                "account": acct,
                "shares": int(h.get("shares") or 0),
                "cost_price": float(h.get("cost_price") or 0),
                "last_price": float(h.get("last_price") or 0),
                "name": h.get("name") or code,
            }
    return out


def flatten_holdings_list(holdings: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for h in holdings:
        code = str(h.get("ts_code") or "").strip()
        if not code:
            continue
        out[code] = {
            "account": h.get("account") or "",
            "shares": int(h.get("shares") or 0),
            "cost_price": float(h.get("cost_price") or 0),
            "last_price": float(h.get("last_price") or 0),
            "name": h.get("name") or code,
        }
    return out


def check_fundamentals_report_period(ck: Check) -> None:
    """C11 财务池报告期新鲜度 —— 防「产出时间新、内容旧」。

    2026-09-15 建立。当天发现 `output/pool_fundamentals_latest.csv` 里
    **182/193 只**票的报告期冻结在 Q1（20260331，4/21 披露），而中报 8/26 早已披露。
    这份 CSV 的所有常规指标**全部正常**：
      · 每天重写、mtime 每天是新的        → C8「产出陈旧」看不见
      · 行数完整、fundamental_score 非空  → 逐票验收器 0 issues
      · C1–C10 全绿                       → 没有任何一项碰「报告期」这个字段
    而象限纵轴（fundamental_score）就建立在这份数据上 ⇒ 94% 的池票在用过期的财报。

    根因不在数据源（tushare 确实返回了 20260630），在刷新判据只判「有没有记录」
    不判「记录新不新」⇒ 建档即永久冻结（铁律 88）。

    分级：消费方是象限纵轴 —— **展示层**，不进 score_v3、不入选股排序
      ⇒ WARN（不阻塞主链），但必须在自检里可见。判据唯一实现见
      `fetch_pool_fundamentals.refresh_decision`。
    """
    if not FUND_CSV.exists():
        ck.add("C11", "财务池报告期", WARN, "找不到 pool_fundamentals_latest.csv",
               "本项结论为空 —— 不等于没问题")
        return
    try:
        from fetch_pool_fundamentals import (  # noqa: PLC0415
            expected_report_period,
            is_report_period_stale,
        )
    except Exception as e:  # pragma: no cover - 依赖缺失时才触发
        ck.add("C11", "财务池报告期", WARN,
               f"判据模块不可用（{type(e).__name__}: {e}）",
               "未做报告期新鲜度检查，本项结论为空 —— 不等于没问题")
        return

    rows: list[dict] = []
    try:
        with open(FUND_CSV, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    except Exception as e:
        ck.add("C11", "财务池报告期", WARN, f"读取失败: {e}", str(FUND_CSV))
        return
    if not rows:
        ck.add("C11", "财务池报告期", WARN, "财务池为空", str(FUND_CSV))
        return

    as_of = ""
    try:
        if SIGNAL_DEMO.exists():
            with open(SIGNAL_DEMO, encoding="utf-8-sig", newline="") as f:
                dates = [r.get("trade_date") or "" for r in csv.DictReader(f)]
            as_of = max((d for d in dates if d), default="")
    except Exception as e:
        print(f"[C11] ⚠️ 读信号数据日失败（{type(e).__name__}: {e}）→ 回退系统日期，判定可能偏一日")
    if not as_of:
        as_of = datetime.now().strftime("%Y-%m-%d")

    exp = expected_report_period(as_of)
    stale = [
        (r.get("ts_code") or "?")
        for r in rows
        if is_report_period_stale(r.get("latest_report_period"), as_of)
    ]
    if not stale:
        ck.add("C11", "财务池报告期", PASS,
               f"{len(rows)} 只报告期均不落后于应披露期 {exp}",
               f"数据日 {as_of} · {FUND_CSV.name}")
        return
    ck.add("C11", "财务池报告期", WARN,
           f"{len(stale)}/{len(rows)} 只报告期落后于应披露期 {exp}"
           f"（例：{'、'.join(stale[:3])}）",
           f"数据日 {as_of} · {FUND_CSV.name} · "
           f"刷新判据 fetch_pool_fundamentals.refresh_decision；"
           f"象限纵轴据此打分，需打折使用")


def check_dual_holdings_sync(ck: Check, holdings: list[dict]) -> None:
    """C10 dual_account_holdings ↔ holdings 一致性。

    AGENTS.md 声明权威持仓 = dual，但 dual 无写入方、holdings 由 refresh_prices 日更。
    代码/股数/成本不一致 → FAIL；仅 last_price 不一致 → WARN（刷新不同步）。
    """
    if not DUAL.exists():
        ck.add("C10", "双账本一致", FAIL, "dual_account_holdings.json 不存在",
               "权威持仓缺失，无法核对 holdings.json")
        return
    try:
        dual = json.loads(DUAL.read_text(encoding="utf-8"))
    except Exception as e:
        ck.add("C10", "双账本一致", FAIL, f"dual 解析失败: {e}", str(DUAL.relative_to(ROOT)))
        return
    if not isinstance(dual, dict):
        ck.add("C10", "双账本一致", FAIL, "dual 顶层不是 object", "")
        return

    dmap = flatten_dual_holdings(dual)
    hmap = flatten_holdings_list(holdings)
    dset, hset = set(dmap), set(hmap)
    only_dual = sorted(dset - hset)
    only_hold = sorted(hset - dset)
    share_cost = []
    px_mismatch = []
    for code in sorted(dset & hset):
        d, h = dmap[code], hmap[code]
        if d["shares"] != h["shares"] or abs(d["cost_price"] - h["cost_price"]) > 1e-6:
            share_cost.append(
                f"{d['name']} 股数 {d['shares']} vs {h['shares']} / "
                f"成本 {d['cost_price']} vs {h['cost_price']}"
            )
        elif d["account"] and h["account"] and d["account"] != h["account"]:
            share_cost.append(f"{d['name']} 账户 {d['account']} vs {h['account']}")
        elif abs(d["last_price"] - h["last_price"]) > 0.02:
            px_mismatch.append(f"{d['name']} {d['last_price']} vs {h['last_price']}")

    asof = dual.get("asof") or dual.get("as_of") or "?"
    if only_dual or only_hold or share_cost:
        parts = []
        if only_dual:
            parts.append("仅 dual: " + ", ".join(only_dual[:5]))
        if only_hold:
            parts.append("仅 holdings: " + ", ".join(only_hold[:5]))
        if share_cost:
            parts.append("股数/成本: " + "; ".join(share_cost[:4]))
        ck.add("C10", "双账本一致", FAIL, " ｜ ".join(parts),
               f"dual asof={asof}；改仓后须同步两份"
               "（一行修复：python3 sync_holdings_from_dual.py --apply；"
               "日链已内置自动守卫，见 daily_core HOLDINGS_AUTOSYNC）")
    elif px_mismatch:
        ck.add("C10", "双账本一致", WARN,
               f"代码/股数/成本一致，现价不同步 {len(px_mismatch)} 只："
               + "; ".join(px_mismatch[:4]),
               f"dual asof={asof}；跑 refresh_prices.py --sync-guardian")
    else:
        ck.add("C10", "双账本一致", PASS,
               f"持仓集合一致（{len(hset)} 只），asof={asof}", "")


def check_chain_outputs(ck: Check) -> None:
    """C9 日链产出对齐行情日。落后 WARN，不把未到期标签当失败。"""
    try:
        from data_freshness import chain_output_health
    except Exception as e:
        ck.add("C9", "日链产出", WARN, f"chain_output_health 不可用（{type(e).__name__}: {e}）")
        return
    try:
        ch = chain_output_health()
    except Exception as e:
        ck.add("C9", "日链产出", WARN, f"检查失败（{type(e).__name__}: {e}）")
        return
    md = ch.get("market_date") or "?"
    if ch.get("ok"):
        ck.add("C9", "日链产出", PASS,
               f"paper_ab / 埋弧 / 板后透镜 / Hermes 对齐行情日 {md}",
               "data_freshness.chain_output_health")
        return
    issues = "；".join(ch.get("issues") or [])
    ck.add("C9", "日链产出", WARN, issues or f"未对齐 {md}",
           "先跑 daily_core.py --recap-only；T-1/板后快链默认跳过属预期")


# ── C12 / C13（2026-09-15 新增，对应铁律 103 / 104）────────────────────────
MONDAY_OVERRIDES = ROOT / "data" / "monday_e_overrides.json"
MONDAY_PLAN = ROOT / "output" / "monday_e_plan.json"
LENS_LAST_RUN = ROOT / "output" / "audit_lens_last_run.json"
# 「认最新一份」的数据源：文件名**不带日期** ⇒ 谁最后写谁说了算（铁律 104）
LATEST_WINS_SOURCES = [
    ("a_stock_ml_lens.json", "阶段标签 phase_label.py"),
    ("kronos_lens.json", "Kronos 预测透镜"),
    ("ml_rank_lens.json", "ML 排名透镜"),
    ("triad_board.json", "三剑客"),
]
# FIX-C13-B：写入者自证在册名单（策略常量；键 = 产物文件名，值 = 允许的 written_by）。
#   · ml_rank_lens / triad_board：写入者脚本已改造，自报仓库相对路径；
#   · a_stock_ml_lens / kronos_lens：写入者脚本**本次不改造**（超出授权范围），
#     其归属由 refresh_audit_lenses.sh 的共享台账 `writers[]` 间接登记，
#     故此处按刷新器标识在册（待其写入者改造后再收窄为各自脚本名）。
# ⚠️ written_by 是**自报**字段 ⇒ 本机制只提升可观测性，**不构成安全边界**。
KNOWN_WRITERS = {
    "ml_rank_lens.json": {"feedback/ml_rank_lens.py"},
    "triad_board.json": {"triad_dispatch.py"},
    "a_stock_ml_lens.json": {"refresh_audit_lenses.sh"},
    "kronos_lens.json": {"refresh_audit_lenses.sh"},
}
# written_at（带时区，秒级）与 mtime 的允许偏差：两者各自取整到秒，
# 写入跨秒边界时不该报「不一致」（否则每天制造假告警）。
PROVENANCE_MTIME_TOL_S = 2.0


def _jload(p: Path):
    """读 JSON；读不动必须出声（不许静默当空）。

    用 `is_file()` 先判存在而不是 `except FileNotFoundError` —— 后者在静态审计里
    与「吞掉异常返回 None」同形（silent_failure_audit 的 RETURN_NONE），
    会把「本项检查有意跳过」误报成静默失效。
    """
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"⚠️ [SILENT-FAIL] C12/C13 读不动 {p.name}：{type(exc).__name__}: {exc}")
        return None


def _refresher_window(last: dict) -> tuple[str, str] | None:
    """刷新器的 [开始, 结束] 时刻（ISO 秒级），取自 log_dir 后缀 + generated_at。

    `log_dir` 形如 `/tmp/audit_lens_20260915_065724`（**开始**时刻），
    `generated_at` 是**结束**时刻 ⇒ 落在窗口内的 mtime = 这个刷新器写的。
    """
    end = str(last.get("generated_at") or "").strip()[:19]
    parts = str(last.get("log_dir") or "").rstrip("/").rsplit("_", 2)
    if not end or len(parts) != 3 or len(parts[1]) != 8 or len(parts[2]) != 6:
        return None
    d, t = parts[1], parts[2]
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}T{t[:2]}:{t[2:4]}:{t[4:6]}", end


def _mtime_iso(p: Path) -> str:
    """文件 mtime 的本地 ISO 秒级字符串（与 provenance.written_at 同口径比对）。"""
    return datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%dT%H:%M:%S")


def _iso_gap_s(a: str, b: str) -> float:
    """两个本地 ISO 秒级字符串的秒数差；解析不了返回 0（不制造假告警）。"""
    try:
        return (datetime.fromisoformat(a) - datetime.fromisoformat(b)).total_seconds()
    except ValueError:
        return 0.0


def check_plan_staleness(ck: Check) -> None:
    """C12 人工输入 / 计划陈旧 —— 防「顶新 asof、装旧内容」。

    2026-09-15 建立。当天实测：`data/monday_e_overrides.json`（**人工维护**）
    asof=20260911 / exec_date=20260914（9/14 已执行完），而 `monday_e_plan.py`
    **每天把它原样搬进新产物、再盖上当天 asof** ⇒ `output/monday_e_plan.json`
    asof=20260915 却装着 9/14 的 `planned` / `do_not_open`。下游
    `feedback/prewave_setup_buys.py` 当天正拿这份清单做买入否决。

    为什么此前全绿也发现不了：产物 mtime 每天新（C8 看不见）、
    JSON 结构完整、没有任何字段「过期」到不合法的程度 —— 只有把
    **两个日期字段对起来看**才暴露。

    分级：消费方是「主升浪前」透镜的否决理由 + 人读执行名单 ⇒ 不阻塞主链；
    但它是**人工文件**，只有人能改，所以必须每天在自检里可见。
    """
    asof = data_asof()
    ov = _jload(MONDAY_OVERRIDES)
    if ov is None:
        ck.add("C12", "计划陈旧", WARN,
               f"读不到 {MONDAY_OVERRIDES.name} ⇒ 覆盖 0 个来源，无法判定（不是通过）",
               str(MONDAY_OVERRIDES.relative_to(ROOT)))
        return
    ov_asof = str(ov.get("asof") or "")
    exec_s = str(ov.get("exec_date") or "")
    plan = _jload(MONDAY_PLAN) or {}
    plan_asof = str(plan.get("asof") or "")
    flags: list[str] = []
    if ov_asof and ov_asof != asof:
        flags.append(f"overrides.asof={ov_asof} ≠ 数据日 {asof}")
    if exec_s and exec_s < asof:
        flags.append(f"exec_date={exec_s} 已过（数据日 {asof}）")
    if plan_asof and ov_asof and plan_asof != ov_asof:
        flags.append(f"计划产物 asof={plan_asof} 已被盖新，内容仍是 {ov_asof} 那版（顶新装旧）")
    if not flags:
        ck.add("C12", "计划陈旧", PASS,
               f"人工 overrides 与数据日一致（asof={ov_asof or '?'}）",
               str(MONDAY_OVERRIDES.relative_to(ROOT)))
        return
    ck.add("C12", "计划陈旧", WARN,
           "；".join(flags) + " ⇒ 读 planned / do_not_open 前须人工确认是否仍适用",
           f"{MONDAY_OVERRIDES.relative_to(ROOT)} ↔ {MONDAY_PLAN.relative_to(ROOT)}")


def check_latest_wins_sources(ck: Check) -> None:
    """C13 「认最新一份」数据源的新鲜度与写者（防静默漂移 + 第二写者）。

    2026-09-15 建立。当天实测两条：
      ① `phase_label.py` 读 `output/a_stock_ml_lens.json`（文件名不带日期）
         ⇒ 同一逻辑在不同时刻给出不同结果：20:08 生成与 20:22 重生成的
         `monday_e_plan.md`「阶段」列不同（方邦 未标注→加速期、宏和 退潮期→未分类）。
      ② 4 个透镜的 mtime（20:06~20:09）**对齐不到** `audit_lens_last_run.json`
         记的刷新窗口（06:57:24→07:00:02）⇒ 存在**第二个写者**
         （实测是同名审计全链 `run_v2_signal_daily.command` 20:04 起在跑）。

    ⚠️ 覆盖为 0 时必须告警而不是 PASS —— 这是 C1 早就踩过的坑
    （「检查覆盖 0 只票却照样报绿」）。

    2026-09-23 FIX-C13-B：新增 **provenance 优先分支**。
    只凭「mtime 是否落在刷新窗口内」会把**合法的日链写入**误报成第二写者
    （`triad_board.json` 由 `triad_dispatch.py` 在日链里写，天然在窗口之外）。
    现在：文件带 `provenance.written_by` ⇒ 按 `KNOWN_WRITERS` 在册名单判定，
    不再按窗口报第二写者；**无 provenance 的老 JSON 完全走原窗口判定**（逐字向后兼容）。
    """
    asof = data_asof()
    last = _jload(LENS_LAST_RUN) or {}
    win = _refresher_window(last)
    stale: list[str] = []
    second: list[str] = []
    unknown: list[str] = []
    mismatch: list[str] = []
    nostamp: list[str] = []
    checked = 0
    n_prov = 0
    for name, consumer in LATEST_WINS_SOURCES:
        p = ROOT / "output" / name
        if not p.is_file():
            continue
        checked += 1
        d = _jload(p) or {}
        sd = str(d.get("signal_date") or "").replace("-", "")
        if not sd:
            nostamp.append(name)
        elif sd != asof:
            stale.append(f"{name}(signal_date={sd}，消费方 {consumer})")
        prov = d.get("provenance") if isinstance(d, dict) else None
        prov = prov if isinstance(prov, dict) else {}
        if prov:
            # 优先分支（FIX-C13-B）：写入者自证在册 ⇒ 不再按窗口报第二写者。
            n_prov += 1
            wb = str(prov.get("written_by") or "")
            if wb not in KNOWN_WRITERS.get(name, set()):
                unknown.append(f"{name}(written_by={wb or 'EMPTY'})")
            wa = str(prov.get("written_at") or "")[:19]
            if wa:
                mt = _mtime_iso(p)
                if abs(_iso_gap_s(wa, mt)) > PROVENANCE_MTIME_TOL_S:
                    mismatch.append(f"{name}(written_at={wa} ≠ mtime={mt})")
        elif win is not None:
            # 兼容分支：无 provenance 的老 JSON 逐字保持现行判定。
            mtime = _mtime_iso(p)
            if not (win[0] <= mtime <= win[1]):
                second.append(f"{name}({mtime[11:19]} 不在刷新窗口 {win[0][11:16]}~{win[1][11:16]})")
    if checked == 0:
        ck.add("C13", "最新一份数据源", WARN,
               "0 个透镜产物存在 ⇒ 无法判定（不是通过）", "output/{a_stock_ml,kronos}_lens.json 等")
        return
    det: list[str] = []
    if stale:
        det.append("过期：" + "，".join(stale))
    if nostamp:
        det.append("无 signal_date（无从判定新鲜度）：" + "，".join(nostamp))
    if unknown:
        det.append("UNKNOWN_WRITER（不在册的写入者）：" + "，".join(unknown))
    if mismatch:
        det.append("PROVENANCE_MTIME_MISMATCH：" + "，".join(mismatch))
    if second:
        det.append("第二写者：" + "，".join(second))
    if not det:
        detail = f"{checked} 个透镜 signal_date 齐平数据日 {asof}"
        detail += "；写入者自证在册" if n_prov else "，且 mtime 落在刷新窗口内"
        ck.add("C13", "最新一份数据源", PASS, detail, "output/audit_lens_last_run.json")
        return
    ck.add("C13", "最新一份数据源", WARN,
           f"受检 {checked} 个；" + "；".join(det)
           + " ⇒ 读取这些文件的下游可能在不同时刻拿到不同结果",
           "文件名不带日期 ⇒ 谁最后写谁说了算；mtime 出窗口即有第二写者"
           "；带 provenance 的文件改判 written_by 是否在 KNOWN_WRITERS 名单内（FIX-C13-B）")


ARCHIVE_DIR = ROOT / "output" / "_archive" / "dated"

# 归档型产物。**归档只由审计全链 `run_v2_signal_daily.command` 做**
# （主链 `run_daily_decision.sh` 里没有 archive / dated 步骤 —— 已 grep 确认），
# 所以「生产文件 ↔ 当日归档」的对齐关系是判断**今天的产物是谁写的**的凭据：
#   · 两边 ts_code 有序序列相同  ⇒ 生产榜就是归档那一刻的版本（审计链写的）
#   · 不同                        ⇒ 归档之后还有写者，生产榜已不是当日归档版
ARCHIVED_PAIRS = [
    ("signal_demo_top10.csv", "发出榜 Top10"),
    ("signal_demo_all.csv", "全池榜"),
]


def _codes_of(path: Path) -> list[str] | None:
    """读 ts_code 有序序列。

    ★ 读不动 / 缺列一律返回 **`None`**，绝不返回 `[]` —— `[]` 长得就像
      「这一天的榜是空的」（一个完全合法、看起来正常的结论），与「文件读不动」
      在调用方**无法区分**。这正是铁律「兜底值不能落在合法值域内的看起来正常值」
      的教科书场景（同族：lens 缺失时 `phase_zh()` 一律返回 `未标注`）。
    """
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rd = csv.DictReader(f)
            if not rd.fieldnames or "ts_code" not in rd.fieldnames:
                print(f"⚠️ [SILENT-FAIL] C14 {path.name} 缺 ts_code 列"
                      f"（表头={rd.fieldnames}）⇒ 无法比对，不作通过")
                return None
            return [str(r.get("ts_code") or "").strip() for r in rd]
    except (OSError, csv.Error, UnicodeDecodeError) as exc:
        print(f"⚠️ [SILENT-FAIL] C14 读不动 {path.name}："
              f"{type(exc).__name__}: {exc} ⇒ 无法比对，不作通过")
        return None


def check_archive_vs_production(ck: Check) -> None:
    """C14 生产榜 vs 当日归档（2026-09-15 建立）。

    为什么需要它
    ------------
    `wb_period_ab.py` 的 A/B 计分板把 `output/_archive/dated/signal_demo_top10_*.csv`
    当作「**当日归档、不可变**」的唯一诚实 A 期记录来算超额。但这条链上
    `output/signal_demo_top10.csv`（生产实际使用的榜）**会被第三个写者覆盖**：

      实测 2026-09-15 —— 主链 19:41 完成 → 审计全链 20:04 起跑、20:06 写完归档
      → `output/score_v2_weights.json` 在 20:22 又被写（归档是 20:05）
      ⇒ 「基线读的榜」与「生产发出的榜」可能不是同一份，而**双方都不报错**。

    ⚠️ 只比 `ts_code` **有序序列**，不比全列：新增辅助列（如 `rank_pool_v3`）
    不算「榜变了」；只有当**名单或顺序**真的不同时才出声，避免天天噪音。
    ⚠️ 覆盖为 0 必须告警而不是 PASS —— 同为 C1/C13 的既有教训。
    """
    asof = data_asof()
    checked = 0
    mismatch: list[str] = []
    missing: list[str] = []
    for fname, label in ARCHIVED_PAIRS:
        prod = ROOT / "output" / fname
        stem = Path(fname).stem
        cands = sorted(ARCHIVE_DIR.glob(f"{stem}_{asof}.*")) if ARCHIVE_DIR.is_dir() else []
        if not prod.is_file():
            missing.append(f"{fname}（生产侧不存在）")
            continue
        if not cands:
            missing.append(f"{stem}_{asof}.*（当日归档不存在）")
            continue
        arch = cands[-1]
        sa, sb = _codes_of(arch), _codes_of(prod)
        if sa is None or sb is None:
            missing.append(f"{label}（比对读不动 —— 与「当日榜为空」不是一回事，不作通过）")
            continue
        if not sa or not sb:
            missing.append(f"{label}（读到了但 0 行：归档 {len(sa)} / 生产 {len(sb)}）")
            continue
        checked += 1
        if sa == sb:
            continue
        mt_p = datetime.fromtimestamp(prod.stat().st_mtime).strftime("%H:%M:%S")
        mt_a = datetime.fromtimestamp(arch.stat().st_mtime).strftime("%H:%M:%S")
        same_set = set(sa) == set(sb)
        only_a = [c for c in sa if c not in set(sb)]
        only_b = [c for c in sb if c not in set(sa)]
        mismatch.append(
            f"{label}「{'成分相同、顺序不同' if same_set else '成分不同'}」"
            f"（生产 {len(sb)} 只 @{mt_p} vs 归档 {len(sa)} 只 @{mt_a}"
            + (f"；仅归档有 {only_a[:3]}" if only_a else "")
            + (f"；仅生产有 {only_b[:3]}" if only_b else "")
            + "）"
        )
    if checked == 0:
        ck.add("C14", "生产榜 vs 当日归档", WARN,
               "0 对可比 ⇒ 无法判定（不是通过）；" + "；".join(missing),
               str(ARCHIVE_DIR))
        return
    if mismatch:
        ck.add("C14", "生产榜 vs 当日归档", WARN,
               f"受检 {checked} 对；" + "；".join(mismatch)
               + " ⇒ A/B 计分板读的是**归档版**，与生产实际使用的榜已不同源；"
                 "跨日比较前须先确认基准是哪一份",
               f"{ARCHIVE_DIR}/<name>_{asof}.*")
        return
    ck.add("C14", "生产榜 vs 当日归档", PASS,
           f"{checked} 对 ts_code 有序序列逐行一致（数据日 {asof}）",
           str(ARCHIVE_DIR))


def check_decision_queue(ck: Check) -> None:
    """C15 待决队列自身健康（2026-09-15 建立）。

    为什么需要它
    ------------
    「自动 + 极简人工」的全部依据是 `data/decision_registry.json`。它一旦写错，
    后果不是报错而是**静默**：

      · `mode=auto` 却 `status=open`（声称自动、实际没落地）
      · `mode=human` 缺 `fallback`（就是「无限等待」这个病本身）
      · 已 `armed` 的条目没有对应实现（人以为批准了，系统什么也没做）

    第三条尤其贵：主链 step 2b 跑 `decision_queue.py --apply` 时，这类条目只会
    在它自己的日志里打印一行，**打不中任何自检项 ⇒ 退出码照旧 0**。
    所以必须在这里升级为可见项。

    ⚠️ 分级：本项是**治理卫生**，不影响当日选股/持仓结论 ⇒ WARN，不阻塞主链。
    ⚠️ 覆盖为 0（登记表不存在/读不动）必须告警而不是 PASS。
    """
    reg_p = ROOT / "data" / "decision_registry.json"
    if not reg_p.is_file():
        ck.add("C15", "待决队列自身健康", WARN,
               f"登记表不存在（{reg_p}）⇒ 无法判定（不是通过）；"
               "「自动 + 极简人工」的登记表缺失，等于所有待办又回到无限等待",
               str(reg_p))
        return
    try:
        import decision_queue as DQ
    except ImportError as exc:                     # pragma: no cover - 依赖缺失须出声
        ck.add("C15", "待决队列自身健康", WARN,
               f"导入 decision_queue 失败：{type(exc).__name__}: {exc} ⇒ 无法判定",
               "decision_queue.py")
        return
    try:
        reg = DQ.load_registry()
    except SystemExit:
        ck.add("C15", "待决队列自身健康", WARN,
               "登记表加载失败（decision_queue 以退出码 2 拒绝加载，原因见其 stderr）",
               str(reg_p))
        return
    errs = DQ.validate(reg)
    if errs:
        ck.add("C15", "待决队列自身健康", WARN,
               f"登记表校验失败 {len(errs)} 条：" + "；".join(errs[:4])
               + " ⇒ 校验不过时 `--apply` 会退出码 2，自动默认**整天不生效**",
               str(reg_p))
        return
    try:
        res = DQ.evaluate(reg, DQ._today())
    except Exception as exc:                       # 求值器崩了也要出声
        ck.add("C15", "待决队列自身健康", WARN,
               f"求值失败：{type(exc).__name__}: {exc}", str(reg_p))
        return

    bad = res["auto_declared_but_open"]
    gap = [r for r in res["due_armed"] if not r.get("auto_flag") and not r.get("notify_only")]
    n_h = len(res["need_human"])
    detail = (f"条目 {len(reg['items'])}｜自动完成 {len(res['auto_done'])}｜"
              f"到期待授权 {len(res['due_notify'])}｜到期待执行 {len(res['due_armed'])}｜"
              f"需人工 {n_h}｜由他处监控 {len(res['delegated'])}｜无求值器 {len(res['unmonitored'])}")
    issues: list[str] = []
    if bad:
        issues.append("声称自动却未落地：" + "、".join(f"{r['id']}({r['title']})" for r in bad))
    if gap:
        issues.append("已授权但无实现：" + "、".join(r["id"] for r in gap)
                      + "（人以为批准了，系统实际什么都没做）")
    if res["unmonitored"]:
        issues.append("条件型条目既无求值器也无监控方（无法自动判断，仍需人工）："
                      + "、".join(r["id"] for r in res["unmonitored"]))
    if n_h > 3:
        issues.append(f"人工队列 {n_h} 条 > 目标 3 条 ⇒ 有条目本该给 fallback 降级为自动")
    if issues:
        ck.add("C15", "待决队列自身健康", WARN, detail + " ⇒ " + "；".join(issues), str(reg_p))
        return
    ck.add("C15", "待决队列自身健康", PASS, detail + " ⇒ 无「声称自动却没落地」「已授权无实现」",
           str(reg_p))


def main() -> int:
    ap = argparse.ArgumentParser(description="持仓与报告口径每日自检")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    if not HOLDINGS.exists():
        print(f"[FATAL] {HOLDINGS} 不存在", file=sys.stderr)
        return 1
    holdings = json.load(open(HOLDINGS, encoding="utf-8"))

    ck = Check()
    check_ledger_integrity(ck, holdings)
    check_price_freshness(ck, holdings)
    check_sector_map(ck, holdings)
    check_guardian_sync(ck, holdings)
    check_weight_compliance(ck, holdings)
    check_gross(ck, holdings)
    check_realized_pnl(ck, holdings)
    check_output_staleness(ck)
    check_chain_outputs(ck)
    check_dual_holdings_sync(ck, holdings)
    check_fundamentals_report_period(ck)   # C11（2026-09-15）
    check_plan_staleness(ck)               # C12（2026-09-15，铁律 104 同族）
    check_latest_wins_sources(ck)           # C13（2026-09-15，铁律 103/104）
    check_archive_vs_production(ck)         # C14（2026-09-15，铁律 103）
    check_decision_queue(ck)                # C15（2026-09-15，自动默认登记表健康）

    # ── 结论落盘（2026-09-15 P1）：任何分支（含 --json）都必须留下带日期的记录 ──
    try:
        _out = persist_result(ck)
        if not args.json:
            print(f"\n>>> 结论已落盘：{_out.relative_to(ROOT)}")
            print(f"    跨日摘要：{(SANITY_DIR / 'history.csv').relative_to(ROOT)}")
    except Exception as exc:   # 落盘失败必须显式，不许静默（铁律 65①）
        print(f"\n⚠️ [SILENT-FAIL] 自检结果落盘失败：{type(exc).__name__}: {exc}")
        print("   （本次结论仅存在于 stdout / /tmp 日志，事后不可追溯）")

    if args.json:
        print(json.dumps({"n_fail": ck.n_fail, "n_warn": ck.n_warn,
                          "items": ck.items}, ensure_ascii=False, indent=2))
        return 1 if ck.n_fail else 0

    print("=" * 66)
    print(f"  每日自检 · {len(holdings)} 只持仓 · "
          f"{'全部通过' if not ck.n_fail else str(ck.n_fail) + ' 项失败'}"
          f"{'' if not ck.n_warn else f' · {ck.n_warn} 项警告'}")
    print("=" * 66)
    for i in ck.items:
        print(f"\n{ICON[i['status']]} [{i['id']}] {i['title']} — {i['status']}")
        print(f"   {i['detail']}")
        if i["evidence"]:
            print(f"   依据: {i['evidence']}")
    print("\n" + "=" * 66)
    if ck.n_fail:
        print(f"❌ {ck.n_fail} 项失败 —— 报告中依赖上述口径的结论在修复前不可信。")
        print("   可修项：python3 refresh_prices.py --sync-guardian")
        print("   归类缺失：按表补录 —— data/sector_map.json（主链消费，必须）；"
              "lifecycle_overlay.STOCK_THEME（audit-only 透镜，仅告警不阻塞）")
    elif ck.n_warn:
        # 2026-09-03：原标题在有 3 条 WARN 时仍写「报告数据可信」，
        # 等于用 ✅ 把告警盖住 —— 这正是训练人忽略告警的措辞，与本项目
        # 「错误静默是第一敌人」直接冲突。改为明确列出警告项。
        print(f"⚠️ 无致命失败，但有 {ck.n_warn} 项警告 —— 无警告项的口径可信，"
              f"下列项对应的数字**需打折使用**：")
        for i in ck.items:
            if i["status"] == WARN:
                print(f"   - [{i['id']}] {i['title']}：{i['detail']}")
    else:
        print("✅ 口径检查全部通过（无失败、无警告），报告数据可信。")
    return 1 if ck.n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
