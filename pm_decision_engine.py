# -*- coding: utf-8 -*-
"""PM 决策引擎 v1 —— 真实持仓 × 真实板块动量 × 防御 regime → 当前姿态与调仓储备。

输入：
  - data/holdings.json         真实持仓（code/name/cost/shares/last_price/role）
  - 硬编码但标注来源的 westock 板块快照（2026-08-15，data_sector ranking）
  - regime 判定（狂热末端，来自 market_overview_cache / 估值分位）

输出：
  - data/pm_posture.json       结构化当前姿态
  - 控制台 + output/recap/pm_posture_{date}.md

设计原则（诚实边界）：
  - 这是「决策层」，输出调仓储备方案，但 8/18 前禁新开，本脚本只生成方案不执行。
  - mainline 已证伪为「板块轮动 beta」（R²=0.949，纯选股 alpha<0），故本引擎
    只做「板块方向 + 环境择时 + 风险预算」，不做个股 alpha 择股。
  - 真实价取自 data/holdings.json 的 last_price，其数据日由
    refresh_prices.price_freshness() 动态判定（**不再硬编码「8/14 收盘」**——
    2026-09-03 修正：该硬编码导致 9/3 生成的报告脚注仍声明价格是 8/14 的，
    而实际价早已刷新，声明与数据双向失真）；板块动量基于实时排名快照。
"""
from __future__ import annotations
import json
from datetime import date, datetime
from pathlib import Path

from refresh_prices import price_freshness

ROOT = Path(__file__).resolve().parent
HOLDINGS = ROOT / "data" / "holdings.json"
DUAL = ROOT / "data" / "dual_account_holdings.json"
OUT_JSON = ROOT / "data" / "pm_posture.json"
OVERLAY = ROOT / "data" / "strategic_overlay.json"

# ── 1) 持仓 → 板块大类映射（基于股票实质业务，非外部凭证） ──────────────
#    SEMI=半导体设备/材料；OPTICAL=光通信/光模块；AI_SERVER=GPU/FPC/服务器；
#    EQUIP=其他设备；DEFENSE=防御（当前组合=0）
STOCK_SECTOR_FALLBACK = {
    "688012.SH": "SEMI",        # 中微公司 - 刻蚀设备
    "688146.SH": "SEMI",        # 中船特气 - 电子特气
    "688025.SH": "SEMI",        # 杰普特 - 激光/半导体检测设备
    "688700.SH": "EQUIP",       # 东威科技 - 电镀设备(PCB+半导体)
    "300474.SZ": "AI_SERVER",   # 景嘉微 - 军工GPU
    "300657.SZ": "AI_SERVER",   # 弘信电子 - FPC/AI服务器
    "601869.SH": "OPTICAL",     # 长飞光纤 - 光纤
    "300548.SZ": "OPTICAL",     # 长芯博创 - 光模块
    "300666.SZ": "SEMI",        # 江丰电子 - 靶材
    "300394.SZ": "OPTICAL",     # 天孚通信 - CPO
    "301319.SZ": "SEMI",        # 唯特偶 - 焊料/封装材料
    "002957.SZ": "EQUIP",       # 科瑞技术 - 设备
}

# ── 1b) 外部映射覆盖（2026-09-03 新增）────────────────────────────────
#  上面的硬编码表仅作回退，不再维护。权威映射在 data/sector_map.json，
#  可由数据补录、无需改代码。原因：2026-09-03 核查发现该表仅 12 个代码、
#  全是 2026-08 前的老持仓，当前 11 只持仓中 9 只缺失并被静默归入默认
#  EQUIP，产生「其他设备 64%」的假板块暴露。
SECTOR_MAP_FILE = ROOT / "data" / "sector_map.json"


def load_sector_map() -> dict:
    """读 data/sector_map.json → {code: sector}。缺失/损坏则回退空表。"""
    if not SECTOR_MAP_FILE.exists():
        return {}
    try:
        d = json.load(open(SECTOR_MAP_FILE, encoding="utf-8"))
        out = {}
        for k, v in d.items():
            if k.startswith("_"):
                continue
            s = v.get("sector") if isinstance(v, dict) else v
            if s:
                out[k] = s
        return out
    except Exception:
        return {}


SECTOR_MAP = load_sector_map()
# 外部表优先；外部表为空时才用硬编码回退
STOCK_SECTOR = SECTOR_MAP or STOCK_SECTOR_FALLBACK

SECTOR_LABEL = {
    "SEMI": "半导体(设备/材料)",
    "OPTICAL": "光通信/光模块",
    "AI_SERVER": "AI算力(GPU/FPC/服务器)",
    "EQUIP": "其他设备",
    "DEFENSE": "防御(贵金属/稀土/医疗)",
    "UNKNOWN": "⚠未分类",
}

# ── 2) 板块动量快照 ────────────────────────────────────────────────────
#  2026-09-03 修改：原为硬编码 2026-08-15 快照，到 9/3 已滞后 13 个交易日，
#  却仍以「真实板块动量快照」的名义出现在日报里 —— 数字过期了但格式完全正常，
#  与本项目已修正的其余「错误静默」同源。
#
#  现改为：优先读 data/sector_momentum.json（由 refresh_sector_momentum.py
#  从最新因子文件的 sector_ret_20d 实时计算）。
#    - 读不到    → 板块趋势标注留空并告警，**不静默回退旧快照**
#    - 数据滞后  → 打印滞后天数告警
#    - 60日/52周 → 本地无对应列，标注「未覆盖」，不填充旧值
#
#  注意：本快照只影响展示层的趋势标注，**不参与权重计算**
#  （TARGET_WEIGHT 与 deviations 另有来源）。主链 score_v3 用的是
#  v3_stage.py 的实时 sector_ret_20d 列，不受此处影响。
_SECTOR_MOMENTUM_FALLBACK_20260815 = {
    "半导体":       {"zdf20": -0.19, "zdf60": -1.48, "zdfW52": 89.33, "trend": "转弱+极度透支", "action": "减/不追"},
    "光模块CPO":    {"zdf20": 11.67, "zdf60": -6.31, "zdfW52": 164.4, "trend": "反弹但60日转负", "action": "持有+移动止盈"},
    "光芯片":       {"zdf20": 10.49, "zdf60": -3.76, "zdfW52": 194.4, "trend": "极度透支", "action": "不追"},
    "元件PCB":      {"zdf20": 5.65,  "zdf60": 9.84,  "zdfW52": 122.2, "trend": "强但52周翻倍", "action": "持有+降配"},
    "医疗服务":     {"zdf20": 25.81, "zdf60": 32.93, "zdfW52": 27.10, "trend": "全市场最强主升+未透支", "action": "轮入"},
    "CRO":          {"zdf20": 27.95, "zdf60": 30.63, "zdfW52": 28.77, "trend": "超跌反弹主升", "action": "轮入"},
    "贵金属":       {"zdf20": 27.96, "zdf60": 4.68,  "zdfW52": 41.31, "trend": "强但涨势放缓", "action": "小幅轮入"},
    "小金属稀土":   {"zdf20": 17.67, "zdf60": 0.64,  "zdfW52": 71.80, "trend": "强+60日温和", "action": "小幅轮入"},
}

SECTOR_MOMENTUM_META: dict = {}


def load_sector_momentum(verbose: bool = True) -> dict:
    """读 data/sector_momentum.json；缺失/滞后时告警，不静默回退旧快照。"""
    p = ROOT / "data" / "sector_momentum.json"
    if not p.exists():
        if verbose:
            print("⚠️  [板块动量] data/sector_momentum.json 不存在 —— 趋势标注留空。"
                  "请运行 refresh_sector_momentum.py（不回退 2026-08-15 旧快照）")
        return {}
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception as e:
        if verbose:
            print(f"⚠️  [板块动量] 读取失败：{e} —— 趋势标注留空")
        return {}
    SECTOR_MOMENTUM_META.update({
        "data_date": d.get("data_date"), "asof": d.get("asof"),
        "pool_median_pct": d.get("pool_median_pct"),
    })
    if verbose:
        dd = d.get("data_date") or ""
        try:
            lag = (datetime.now() - datetime.strptime(dd, "%Y-%m-%d")).days
        except Exception:
            lag = -1
        tag = f"（数据日 {dd}）" if dd else ""
        if lag > 3:
            print(f"⚠️  [板块动量] 快照滞后 {lag} 天 {tag} —— 请运行 refresh_sector_momentum.py")
        else:
            print(f"✓ [板块动量] 已加载实时快照 {tag}，全池中位 {d.get('pool_median_pct')}%")
    return d.get("sectors", {})


SECTOR_MOMENTUM = load_sector_momentum(verbose=False)

# ── 3) regime 与风险预算（狂热末端 → 防御姿态） ────────────────────────
REGIME = "MANIC_END"  # 狂热末端，估值分位>90%，转折点风险高
EXPOSURE_SCALAR = 0.65   # 组合总 exposure 上限（留 35% 现金缓冲）
SINGLE_THEME_CAP = 0.30  # 单主题权重上限（纪律闸门）

# 目标板块配置（防御性板块轮动 beta 表达，gross=EXPOSURE_SCALAR）
# 轮出超配半导体/光模块，轮入零配的防御板块（医疗/CRO/贵金属/稀土）
TARGET_WEIGHT = {
    "SEMI": 0.18,        # 由当前超配降至 18%（半导体转弱）
    "OPTICAL": 0.17,     # 由当前降至 17%（持有但移动止盈，不追）
    "AI_SERVER": 0.13,   # 维持
    "EQUIP": 0.07,       # 维持
    "DEFENSE": 0.10,     # 新轮入：医疗/CRO/贵金属/稀土 共 10%
    # 剩余 ~35% = 现金缓冲（EXPOSURE_SCALAR 之外）
}


def load_holdings() -> list[dict]:
    return json.load(open(HOLDINGS, encoding="utf-8"))


def load_capital(default: float = 430000.0) -> float:
    """账户总资本 = gross/权重的分母。

    2026-09-03 修复：原代码用「持仓市值」做分母（`total`），导致
      weight = 单票市值/持仓总市值 → sum(weight) == 1.0 恒等
      → gross 恒等于 100%、现金缓冲恒等于 0%，且板块偏差全部虚高，
        输出的「减配 X%→Y%」建议建立在错误基准上。
    正确分母应为账户资本（持仓市值 + 现金）。
    权威源 data/dual_account_holdings.json（进取+稳健），回退 holdings_config。
    """
    try:
        d = json.load(open(DUAL, encoding="utf-8"))
        s = sum(
            float(v.get("capital") or 0)
            for v in d.values()
            if isinstance(v, dict) and v.get("capital") is not None
        )
        if s > 0:
            return s
    except Exception:
        pass
    try:
        from holdings_config import TOTAL_CAPITAL
        if TOTAL_CAPITAL:
            return float(TOTAL_CAPITAL)
    except Exception:
        pass
    return default


def load_overlay() -> dict:
    """战略 overlay（strategic_framework.md 的机器可读版）。不存在则回退空结构。"""
    if not OVERLAY.exists():
        return {}
    return json.load(open(OVERLAY, encoding="utf-8"))


def compute(holdings: list[dict]) -> dict:
    rows = []
    unknown_codes: list[str] = []
    for h in holdings:
        code = h["ts_code"]
        sh = int(h["shares"])
        last = float(h.get("last_price") or h["cost_price"])
        mv = last * sh
        sec = STOCK_SECTOR.get(code)
        if not sec:
            # 不再静默默认 EQUIP —— 未分类会让「其他设备」假性膨胀，
            # 板块轮动建议随之失真。显式归 UNKNOWN 并告警。
            sec = "UNKNOWN"
            unknown_codes.append(f"{code} {h['name']}")
        rows.append({
            "code": code, "name": h["name"], "sector": sec,
            "shares": sh, "cost": float(h["cost_price"]),
            "last": last, "mv": mv, "pnl": float(h.get("pnl_pct", 0)),
            "role": h.get("role", "elastic"),
        })
    total = sum(r["mv"] for r in rows)
    capital = load_capital()
    for r in rows:
        # 分母 = 账户资本（含现金），非持仓市值 —— 见 load_capital() 说明
        r["weight"] = round(r["mv"] / capital, 4)

    # 当前板块暴露
    cur = {}
    for r in rows:
        cur[r["sector"]] = cur.get(r["sector"], 0.0) + r["weight"]
    cur = {k: round(v, 4) for k, v in sorted(cur.items(), key=lambda x: -x[1])}

    # 持仓总市值 / 账户资本（原为 sum(板块权重)，在旧分母下恒等于 1.0）
    cur_gross = round(total / capital, 4)

    # 偏差分析（当前 vs 目标）
    all_sec = set(cur) | set(TARGET_WEIGHT)
    deviations = []
    for s in all_sec:
        c = cur.get(s, 0.0)
        t = TARGET_WEIGHT.get(s, 0.0)
        dev = round(c - t, 4)
        if abs(dev) >= 0.02:  # 仅列显著偏差
            deviations.append({
                "sector": s, "label": SECTOR_LABEL.get(s, s),
                "current": c, "target": t, "deviation": dev,
                "signal": "减配" if dev > 0 else "轮入",
            })
    deviations.sort(key=lambda x: -abs(x["deviation"]))

    # 纪律闸门
    breaches = [d for d in deviations if d["sector"] != "DEFENSE" and d["current"] > SINGLE_THEME_CAP]

    # 调仓储备方案（按偏差降序，给出方向性指令，非精确价位）
    plan = []
    for d in deviations:
        if d["signal"] == "减配":
            plan.append({
                "action": "REDUCE", "sector": d["sector"], "label": d["label"],
                "from": d["current"], "to": d["target"],
                "note": f"释放约 {(d['current']-d['target'])*100:.0f}% 仓位 → 转现金/防御",
            })
        else:
            plan.append({
                "action": "ROTATE_IN", "sector": d["sector"], "label": d["label"],
                "to": d["target"],
                "note": f"新开 ~{d['target']*100:.0f}% 防御轮动仓位（医疗/CRO/贵金属/稀土 ETF 或龙头）",
            })

    # ── 战略 overlay 对账（战略核心 vs 战术目标） ─────────────────────
    ov = load_overlay()
    strategic_core = ov.get("strategic_core_weight", {})
    sector_conv = ov.get("sector_conviction", {})
    tactical_guard = ov.get("tactical_guardrails", {})
    reconcile = []
    for s in sorted(set(strategic_core) & set(TARGET_WEIGHT)):
        sc = strategic_core.get(s, 0.0)
        tt = TARGET_WEIGHT.get(s, 0.0)
        gap = round(sc - tt, 4)
        reconcile.append({
            "sector": s, "label": SECTOR_LABEL.get(s, s),
            "strategic_core": sc, "tactical_target": tt,
            "gap": gap,  # >0：战略暂扣(风险预算)，待触发回升；<0：战术超配
            "conviction": sector_conv.get(s, {}).get("level", "—"),
        })
    reconcile.sort(key=lambda x: -x["gap"])
    # 战略核心含但战术目标无的板块 = 观察池(WATCH, 当前无持仓/未建战术权重)
    strategic_watch = [
        {"sector": s, "label": SECTOR_LABEL.get(s, s),
         "strategic_core": strategic_core[s],
         "conviction": sector_conv.get(s, {}).get("level", "—")}
        for s in strategic_core if s not in TARGET_WEIGHT and s != "CASH"
    ]

    # 2026-09-03 修正：as_of 原为 date.today()（**运行日**），价源原为硬编码
    # 「8/14 收盘」→ 9/3 生成的报告顶着 9/3 日期却声明价格是 8/14 的。
    # 改为由 refresh_prices.price_freshness() 统一判定**数据日**，
    # 并顺带查出「账本价 ≠ 最新收盘」的滞后票。
    fr = price_freshness(holdings)
    if not fr["fresh"]:
        print(f"⚠️ [pm_decision_engine] 账本价格滞后：{fr['n_stale']} 只 ≠ "
              f"{fr['price_source']} 的收盘价（{', '.join(fr['stale_names'])}）"
              f"→ 下方板块暴露/盈亏按滞后价计算，先跑 refresh_prices.py")

    return {
        "as_of": fr["data_date"],
        "price_source": fr["price_source"],
        "price_n_stale": fr["n_stale"],
        "price_stale_names": fr["stale_names"],
        "price_fresh": fr["fresh"],
        "regime": REGIME,
        "exposure_scalar": EXPOSURE_SCALAR,
        "single_theme_cap": SINGLE_THEME_CAP,
        "n_holdings": len(rows),
        "total_mv": round(total, 0),
        "capital": round(capital, 0),
        "current_gross": cur_gross,
        "current_cash_pct": round(1 - cur_gross, 4),
        "unmapped_codes": unknown_codes,
        "current_sector_exposure": cur,
        "target_sector_weight": TARGET_WEIGHT,
        "target_gross": EXPOSURE_SCALAR,
        "cash_buffer_target": round(1 - EXPOSURE_SCALAR, 4),
        "deviations": deviations,
        "discipline_breaches": breaches,
        "rebalance_plan": plan,
        "sector_momentum_snapshot": SECTOR_MOMENTUM,
        # ── 战略层（§23）新增 ──
        "strategic_core_weight": strategic_core,
        "sector_strategic_conviction": sector_conv,
        "strategic_tactical_reconcile": reconcile,
        "strategic_watch": strategic_watch,
        "strategic_guardrails": tactical_guard,
        "strategic_overlay_meta": ov.get("meta", {}),
    }


def main() -> None:
    global SECTOR_MOMENTUM
    SECTOR_MOMENTUM = load_sector_momentum(verbose=True)  # 打印滞后/缺失告警
    holdings = load_holdings()
    res = compute(holdings)
    OUT_JSON.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    # 控制台
    print(f"=== PM 决策引擎 · {res['as_of']} · regime={res['regime']} ===")
    print(f"总市值 {res['total_mv']:,.0f} / 资本 {res['capital']:,.0f} ｜ 当前 gross={res['current_gross']:.0%}（现金 {res['current_cash_pct']:.0%}）｜ 目标 gross={res['target_gross']:.0%}（现金 {res['cash_buffer_target']:.0%}）")
    if res.get("unmapped_codes"):
        print(f"\n⚠️ {len(res['unmapped_codes'])} 只未纳入 data/sector_map.json，已归 UNKNOWN（不再默认 EQUIP）：")
        for c in res["unmapped_codes"]:
            print(f"   - {c}")
        print("   → 板块暴露与轮动建议在这些票归类前不可信，请补录映射表。")
    print("\n[当前板块暴露]")
    for s, w in res["current_sector_exposure"].items():
        mom = SECTOR_MOMENTUM.get(_momentum_key(s), {})
        if not mom:
            trend = "动量未刷新"          # 不回退 8/15 旧快照
        elif not mom.get("covered", True):
            trend = "未覆盖"
        else:
            base = mom.get("trend", "—")
            rel = mom.get("rel_pool_pp")
            trend = f"{base}（{rel:+.1f}pp）" if isinstance(rel, (int, float)) else base
        print(f"  {SECTOR_LABEL.get(s, s):<20} {w:>6.0%}  [{trend}]")
    print("\n[显著偏差 → 调仓储备]")
    for d in res["deviations"]:
        print(f"  {d['signal']:<4} {d['label']:<20} {d['current']:.0%}→{d['target']:.0%} (Δ{d['deviation']:+.0%})")
    print(f"\n纪律闸门: {'OK' if not res['discipline_breaches'] else f'{len(res['discipline_breaches'])}处超30%上限'}")
    # 战略对账
    print("\n[战略核心 vs 战术目标 · §23 overlay]")
    for r in res["strategic_tactical_reconcile"]:
        tag = "暂扣(风险预算)" if r["gap"] > 0 else ("战术超配" if r["gap"] < 0 else "一致")
        print(f"  {r['label']:<20} 战略核心 {r['strategic_core']:.0%} → 战术 {r['tactical_target']:.0%} (Δ{r['gap']:+.0%}) [{tag}] conviction={r['conviction']}")
    if res["strategic_watch"]:
        print("  [战略观察池/WATCH, 当前无战术权重]:")
        for w in res["strategic_watch"]:
            print(f"    - {w['label']:<20} 战略核心 {w['strategic_core']:.0%} · conviction={w['conviction']}")
    print(f"→ 已写 {OUT_JSON.name}（方案仅储备，8/18 禁新开解除前不执行）")

    # Markdown
    lines = [
        f"# PM 决策姿态 · {res['as_of']}",
        "",
        f"> regime=**{res['regime']}**（狂热末端）｜ 组合 gross {res['current_gross']:.0%} → 目标 {res['target_gross']:.0%}（现金缓冲 {res['cash_buffer_target']:.0%}）",
        f"> 总市值 {res['total_mv']:,.0f} ｜ 单主题上限 {res['single_theme_cap']:.0%}",
        "",
        "## 当前板块暴露 vs 真实动量",
    ]
    for s, w in res["current_sector_exposure"].items():
        mom = SECTOR_MOMENTUM.get(_momentum_key(s), {})
        if not mom:
            mom_line = "动量未刷新（运行 refresh_sector_momentum.py）"
        elif not mom.get("covered", True):
            mom_line = "未覆盖"
        else:
            rel = mom.get("rel_pool_pp")
            rtxt = f"，相对全池 {rel:+.1f}pp" if isinstance(rel, (int, float)) else ""
            mom_line = f"{mom.get('trend')}（{mom.get('action')}）{rtxt}"
        lines.append(f"- {SECTOR_LABEL.get(s,s)}：**{w:.0%}** ｜ 动量：{mom_line}")
    lines += ["", "## 调仓储备方案（8/18 禁新开解除后执行）"]
    for p in res["rebalance_plan"]:
        if p["action"] == "REDUCE":
            lines.append(f"- **减配** {p['label']}：{p['from']:.0%} → {p['to']:.0%} ｜ {p['note']}")
        else:
            lines.append(f"- **轮入** {p['label']}：0% → {p['to']:.0%} ｜ {p['note']}")
    _dd = SECTOR_MOMENTUM_META.get("data_date") or "未刷新"
    _pm = SECTOR_MOMENTUM_META.get("pool_median_pct")
    lines += ["", f"## 板块动量快照（数据日 {_dd}，来源 sector_ret_20d）"]
    if SECTOR_MOMENTUM:
        lines.append(f"> 全池中位 {_pm}% ｜ 仅覆盖 20 日动量；60 日 / 52 周本地无对应列，不填充旧值。")
        for k, v in SECTOR_MOMENTUM.items():
            if v.get("covered"):
                rel = v.get("rel_pool_pp")
                rtxt = f" 相对全池 {rel:+.1f}pp" if isinstance(rel, (int, float)) else ""
                lines.append(f"- {k}：20日 {v['zdf20']:+.2f}%{rtxt}（n={v['n']}）→ {v['trend']}（{v['action']}）")
            else:
                lines.append(f"- {k}：未覆盖（{v.get('trend','—')}）")
    else:
        lines.append("> ⚠️ 快照未加载 —— 请运行 `python3 refresh_sector_momentum.py`。本文件不回退 2026-08-15 旧值。")
    # 战略对账（§23）
    lines += ["", "## 战略核心 vs 战术目标（§23 strategic overlay）"]
    lines.append("> 战略核心=忽略regime的长期中性配置；战术目标=当前regime调节后的配置。二者之差=风险预算暂扣，非conviction放弃。")
    for r in res["strategic_tactical_reconcile"]:
        tag = "暂扣(风险预算)" if r["gap"] > 0 else ("战术超配" if r["gap"] < 0 else "一致")
        lines.append(f"- {r['label']}：战略核心 **{r['strategic_core']:.0%}** → 战术 {r['tactical_target']:.0%}（Δ{r['gap']:+.0%}）〔{tag}〕conviction={r['conviction']}")
    if res["strategic_watch"]:
        lines += ["", "### 战略观察池（WATCH，当前无战术权重）"]
        for w in res["strategic_watch"]:
            lines.append(f"- {w['label']}：战略核心 {w['strategic_core']:.0%} · conviction={w['conviction']}（先建跟踪池，不急于开仓）")
    src = (f"真实价基于 {res['price_source']}（数据日 {res['as_of']}）"
           if res.get("price_fresh", True)
           else f"⚠️ 真实价**滞后**：{res['price_n_stale']} 只 ≠ {res['price_source']} 收盘价"
                f"（{', '.join(res['price_stale_names'])}），以下板块暴露与盈亏不可信")
    lines += ["", f"> 注：mainline 已证伪为板块轮动 beta（非选股 alpha），本引擎只做板块方向+环境择时+风险预算。{src}。战略 conviction 来自 `data/strategic_overlay.json`（政策/日本管制/存储/黄仁勋/马斯克/中东 真实数据，§23）。"]

    (ROOT / "output" / "recap").mkdir(parents=True, exist_ok=True)
    md = ROOT / "output" / "recap" / f"pm_posture_{res['as_of']}.md"
    md.write_text("\n".join(lines), encoding="utf-8")
    print(f"→ 已写 {md.name}")


def _momentum_key(sector: str) -> str:
    """持仓大类 → 动量快照 key（近似映射，用于标注趋势）。"""
    m = {
        "SEMI": "半导体",
        "OPTICAL": "光模块CPO",
        "AI_SERVER": "元件PCB",
        "EQUIP": "元件PCB",
        "DEFENSE": "医疗服务",
    }
    return m.get(sector, "")


if __name__ == "__main__":
    main()
