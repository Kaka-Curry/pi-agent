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
  C2 板块映射     所有持仓是否都有板块归类（防静默归 EQUIP）
  C3 guardian同步 guardian_targets 持仓集合是否与账本一致（防指向已清仓票）
  C4 权重合规     单票是否 > 25%（veto_single_name_overweight）
  C5 仓位口径     gross/现金是否在合理区间（防恒等式错误复现）
  C6 账本完整性   必需字段、股数/成本是否为正
  C7 已实现盈亏   卖出成交价是否已补录；自动侦测「已清仓但未登记」的票
  C8 产出陈旧     活产出是否落后于行情日；新增僵尸产出告警（防整份数据过期不自知）
  C9 日链产出     paper_ab / 埋弧缓存 / 板后透镜 / Hermes 简报是否对齐行情日
  C10 双账本一致  dual_account_holdings ↔ holdings（代码/股数/成本）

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
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOLDINGS = ROOT / "data" / "holdings.json"
GUARDIAN = ROOT / "data" / "guardian_targets.json"
SECTOR_MAP = ROOT / "data" / "sector_map.json"
TECH_DIR = ROOT / "output" / "technicals"
DUAL = ROOT / "data" / "dual_account_holdings.json"
PNL_INPUT = ROOT / "data" / "realized_pnl_input.json"
STATE = ROOT / "data" / "output_staleness_state.json"

SINGLE_NAME_CAP = 0.25
DEFAULT_CAPITAL = {"aggressive": 350000.0, "stable": 80000.0}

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
    """
    gaps: list[str] = []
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
            gaps.append(f"lifecycle 主题表缺 {len(miss_th)} 只（{', '.join(miss_th[:4])}）"
                        f"→ 会静默落 UNKNOWN，主题暴露与纪律 breach 均为假分组")
        else:
            ok.append(f"lifecycle 主题表 {len(holdings)}/{len(holdings)}")
    except Exception as e:
        gaps.append(f"lifecycle 主题表不可用（{type(e).__name__}: {e}）→ 本项未检查")

    # ③ universe.STOCK_THEME_TAGS（有关键词回退，缺口不致命，仅提示）
    try:
        import universe as U
        tags = U.STOCK_THEME_TAGS
        miss_tg = [f"{h['name']}" for h in holdings if h["ts_code"] not in tags]
        if miss_tg:
            gaps.append(f"universe 标签缺 {len(miss_tg)} 只（走关键词回退，口径可能漂移）")
        else:
            ok.append(f"universe 标签 {len(holdings)}/{len(holdings)}")
    except Exception as e:
        gaps.append(f"universe 标签不可用（{type(e).__name__}: {e}）→ 本项未检查")

    if gaps:
        ck.add("C2", "分类法覆盖", FAIL,
               "；".join(gaps) + ("｜已覆盖：" + "、".join(ok) if ok else ""),
               "补录 data/sector_map.json 与 lifecycle_overlay.STOCK_THEME；"
               "任何跨表取值前先确认口径（四套分类法互不相通）")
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
               f"dual asof={asof}；改仓后须同步两份")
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
        print("   归类缺失：补录 data/sector_map.json")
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
