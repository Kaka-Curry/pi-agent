# -*- coding: utf-8 -*-
"""组合再平衡建议（基于 portfolio_risk breach 脚本化）。

输入：data/holdings.json（真实持仓，经 holdings_loader 归一化）+ lifecycle_overlay（主题/档位/纪律上限）
       + portfolio_risk.py 的纪律闸门口径（单主题≤30% / EARLY单票≤8% / 单票≤25%）
       + lot_guard（交易单位合规单一事实源）

做什么：
  1. 复算持仓主题暴露与权重（市值=last_price×shares）。
  2. 对每条 discipline_breach 生成「可落地」再平衡动作：
     - 超主题上限：把该主题按比例缩到上限；因 A股交易单位限制（688最低200股/
       主板创业板最低100股），很多持仓只能「保留最低单位」或「全清」——脚本如实给出
       合规可达的减仓动作，并贪心组合出「使主题≤上限」的最小操作集。
  3. 把腾出的资金按「佩雷斯战略超配且当前低配」的原则再部署。
  4. 输出 data/portfolio_rebalance.json + output/recap/portfolio_rebalance_{date}.md。

纪律：本脚本**只出建议不执行**；所有减/加动作经 lot_guard 合规校验。

⚠️ 2026-09-03 修正（写死叙事腐烂）：
  - 原文写死「主线 edge 在光模块、当前仅 19.9% 低配」「设备/材料 76% vs 光模块 20%」
    「遵守本周禁新开(至 8/18)」。今天 9/3，那条 veto 已过期 16 天，两个百分比
    更是 20 天前的仓位快照 —— 照抄会得出**看起来权威但已全盘过期**的建议。
    现在：百分比全部现算，禁新开状态实时查 soft_risk_new_entry_blocked()。
  - as_of 原用 date.today()：读的是手工维护的 holdings.json，却顶着运行日，
    与 pm_decision_engine / portfolio_risk 统一改为 price_freshness 的数据日。
  - 不在每日链上（run_daily_decision.sh 7 步里没有它），产出会随持仓变化腐烂；
    活的对等物是 generate_position_action_plan.py + holdings_guardian.py。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
HOLDINGS_JSON = ROOT / "data" / "holdings.json"

import holdings_loader as HL
import lifecycle_overlay as life
import lot_guard as LG
from refresh_prices import price_freshness  # 数据日/价源唯一事实源


def build_positions() -> tuple[list[dict], float]:
    raw = HL.load_holdings()
    positions = []
    for h in raw:
        code = h["ts_code"]
        sh = int(h["shares"])
        lp = float(h.get("last_price") or 0)
        mv = lp * sh
        theme = life.STOCK_THEME.get(code, "UNKNOWN")
        tier = life.THEME_TIER.get(theme, "UNKNOWN")
        positions.append({
            "code": code, "name": h.get("name") or code, "role": h.get("role", "unknown"),
            "shares": sh, "last_price": lp, "mv": mv, "theme": theme, "tier": tier,
        })
    total = sum(p["mv"] for p in positions) or 1.0
    for p in positions:
        p["weight"] = round(p["mv"] / total, 4)
    return positions, total


def theme_exposure(positions: list[dict]) -> dict:
    exp: dict[str, float] = {}
    for p in positions:
        exp[p["theme"]] = exp.get(p["theme"], 0.0) + p["weight"]
    return {k: round(v, 4) for k, v in sorted(exp.items(), key=lambda x: -x[1])}


def find_breaches(positions: list[dict], exp: dict) -> list[dict]:
    rules = life.PERIOD_OVERLAY["rules"]
    cap = rules.get("single_theme_cap", 0.30)
    early_cap = rules.get("early_tier_single_cap", 0.08)
    breaches = []
    for th, w in exp.items():
        if w > cap:
            breaches.append({"rule": "single_theme_cap", "theme": th, "value": w, "limit": cap,
                             "msg": f"主题 {th} 暴露 {w:.0%} 超单主题上限 {cap:.0%}"})
    for p in positions:
        if p["tier"] == "EARLY" and p["weight"] > early_cap:
            breaches.append({"rule": "early_tier_single_cap", "code": p["code"], "name": p["name"],
                             "value": p["weight"], "limit": early_cap,
                             "msg": f"{p['name']}(EARLY档) 单票 {p['weight']:.0%} 超 EARLY 上限 {early_cap:.0%}"})
    for p in positions:
        if p["weight"] > 0.25:
            breaches.append({"rule": "single_stock_cap", "code": p["code"], "name": p["name"],
                             "value": p["weight"], "limit": 0.25,
                             "msg": f"{p['name']} 单票 {p['weight']:.0%} 超 25% 硬上限"})
    return breaches


def _compliant_trim(p: dict) -> dict | None:
    """返回该持仓「合规可达的最大减仓」动作（保留最低单位），None 表示不可减（最低单位）。"""
    b = LG.board_of(p["code"])
    min_keep = LG.STAR_MIN if b == "star" else LG.MAIN_MIN
    if p["shares"] <= min_keep:
        return None  # 仅可全清
    sell = p["shares"] - min_keep
    return {"action": f"减{sell}股保留{min_keep}股", "sell_shares": sell,
            "keep_shares": min_keep, "freed_mv": sell * p["last_price"],
            "compliant": True}


def resolve_theme_cap(p: dict, breach: dict, total: float) -> list[dict]:
    """组合出使 theme≤limit 的**最小合规操作集**（尽量少动、避免多杀）。

    因 688=200股 无法部分减，逻辑优先级：
      1) 在全清可达的持仓里，挑「权重恰≥need 且超出最小」的那只全清（最接近达标、最少overshoot）；
      2) 若单只清不掉（need 超过最大单只），则按权重从大到小逐个全清直到≤limit；
      3) 仅当上述都不够时，才对能保留最低单位的持仓做部分减仓兜底。
    """
    theme = breach["theme"]
    limit = breach["limit"]
    members = [x for x in p if x["theme"] == theme]
    cur_w = breach["value"]
    need = cur_w - limit
    actions = []

    # step1：找单只「权重恰≥need 且超出最小」的全清候选
    full_clearable = [m for m in members if m["shares"] <= (
        LG.STAR_MIN if LG.board_of(m["code"]) == "star" else LG.MAIN_MIN)]
    full_clearable.sort(key=lambda m: m["weight"])  # 权重升序
    pick = None
    for m in full_clearable:
        if m["weight"] >= need:
            pick = m
            break
    if pick is not None:
        cur_w -= pick["weight"]
        actions.append({
            "code": pick["code"], "name": pick["name"], "theme": theme,
            "action": f"全清{pick['shares']}股", "sell_shares": pick["shares"],
            "freed_weight": round(pick["weight"], 4),
            "compliant_line": LG.compliant_action_line(pick["code"], pick["shares"]),
            "note": f"单只全清即达标（主题→{cur_w:.0%}），最小overshoot",
        })
        return actions

    # step2：无单只够 → 从大到小全清直到≤limit
    big = [m for m in members if m["shares"] > (
        LG.STAR_MIN if LG.board_of(m["code"]) == "star" else LG.MAIN_MIN)]
    full_clearable.sort(key=lambda m: -m["weight"])
    big.sort(key=lambda m: -m["weight"])
    for m in full_clearable + big:
        if cur_w <= limit:
            break
        if m["shares"] <= (LG.STAR_MIN if LG.board_of(m["code"]) == "star" else LG.MAIN_MIN):
            cur_w -= m["weight"]
            actions.append({
                "code": m["code"], "name": m["name"], "theme": theme,
                "action": f"全清{m['shares']}股", "sell_shares": m["shares"],
                "freed_weight": round(m["weight"], 4),
                "compliant_line": LG.compliant_action_line(m["code"], m["shares"]),
                "note": f"全清，主题→{cur_w:.0%}",
            })
        else:
            trim = _compliant_trim(m)
            if trim:
                tw = round(trim["freed_mv"] / total, 4)
                cur_w -= tw
                actions.append({
                    "code": m["code"], "name": m["name"], "theme": theme,
                    "action": trim["action"], "sell_shares": trim["sell_shares"],
                    "freed_weight": tw,
                    "compliant_line": LG.compliant_action_line(m["code"], m["shares"]),
                    "note": f"保留最低单位减仓，主题→{cur_w:.0%}",
                })
    return actions


def redeploy_plan(positions: list[dict], total: float, freed_mv: float) -> tuple[list[dict], float]:
    """把腾出资金投入「战略超配且当前低配」主题（主题来自 PERIOD_OVERLAY 的
    strategic_overweight 与当前持仓的交集），**封顶在该主题 30% 上限**，超出部分
    列为现金缓冲（契合 PERIOD_OVERLAY 保留现金应对转折点）。

    返回 (加仓计划, 现金缓冲金额)。仅加仓已有持仓（再平衡非新开）。

    ⚠️ 口径说明（2026-09-03）：strategic_overweight 是 lifecycle_overlay 里的
    **静态配置**（5 个主题，写于 8/14），不会随行情自动更新；而每日刷新的
    data/sector_momentum.json 用的是另一套板块命名（光模块CPO / 元件PCB / 半导体…），
    与本表的佩雷斯主题**无法直接 join**。故此处仍用静态战略清单，
    引用结论时须知道它不代表「当前动量最强」。
    """
    cap = life.PERIOD_OVERLAY["rules"]["single_theme_cap"]
    strat = life.PERIOD_OVERLAY["rules"]["strategic_overweight"]
    targets = [t for t in strat if t in {p["theme"] for p in positions}]
    if not targets or freed_mv <= 0:
        return [], freed_mv
    opt = [p for p in positions if p["theme"] in targets]
    opt_mv = sum(p["mv"] for p in opt)
    opt_cap_mv = cap * total
    optical_add_mv = min(freed_mv, max(0.0, opt_cap_mv - opt_mv))
    if optical_add_mv <= 0:
        return [], freed_mv
    # 贪心买整手：按现价升序（便宜的先填满，分散到多只），花光 optical 预算
    plan = []
    remaining = optical_add_mv
    for p in sorted(opt, key=lambda x: x["last_price"]):
        b = LG.board_of(p["code"])
        min_buy = LG.STAR_MIN if b == "star" else LG.MAIN_MIN
        can = int(remaining // p["last_price"] // min_buy) * min_buy
        if can <= 0:
            continue
        plan.append({
            "code": p["code"], "name": p["name"], "theme": p["theme"],
            "add_shares": can, "add_mv": round(can * p["last_price"], 0),
            "compliant_line": f"⚠ 加仓{can}股（{LG.board_label(p['code'])}整手{min_buy}）",
        })
        remaining -= can * p["last_price"]
    cash_buffer = round(freed_mv - sum(a["add_mv"] for a in plan), 0)
    return plan, cash_buffer


def main() -> None:
    positions, total = build_positions()
    exp = theme_exposure(positions)
    breaches = find_breaches(positions, exp)
    # as_of 必须是**数据日**，不是运行日（同 pm_decision_engine / portfolio_risk）
    fr = price_freshness(HL.load_holdings())
    as_of = fr["data_date"]
    if not fr["fresh"]:
        print(f"⚠️ [再平衡] 账本价格滞后 {fr['n_stale']} 只（{', '.join(fr['stale_names'])}）"
              f"≠ {fr['price_source']} → 下方权重与减仓金额按滞后价算")
    # 禁新开状态**实时查**，不再写死日期（原写「至 8/18」，今天已过期 16 天）
    try:
        from long_portfolio_recap import soft_risk_new_entry_blocked
        blocked, why = soft_risk_new_entry_blocked()
    except Exception as e:
        blocked, why = None, f"禁新开状态**查询失败**（{type(e).__name__}: {e}）→ 不可假定为允许"
        print(f"⚠️ [再平衡] {why}")

    print(f"[再平衡] 持仓 {len(positions)} ｜ 成本市值 {total:,.0f} ｜ 主题暴露 {exp}")
    print(f"[纪律] breach {len(breaches)} 处：")
    for b in breaches:
        print(f"  🔴 {b['msg']}")

    all_actions = []
    freed_total = 0.0
    for b in breaches:
        if b["rule"] == "single_theme_cap":
            acts = resolve_theme_cap(positions, b, total)
            all_actions.extend(acts)
            freed_total += sum(a["freed_weight"] for a in acts)
        else:
            # 单票/EARLY 类：给出合规减仓提示（保留最低单位或全清）
            p = next(x for x in positions if x["code"] == b.get("code"))
            trim = _compliant_trim(p)
            if trim:
                all_actions.append({"code": p["code"], "name": p["name"], "theme": p["theme"],
                                    "action": trim["action"], "sell_shares": trim["sell_shares"],
                                    "freed_weight": round(trim["freed_mv"] / total, 4),
                                    "compliant_line": LG.compliant_action_line(p["code"], p["shares"]),
                                    "note": b["msg"]})
                freed_total += trim["freed_mv"] / total
            else:
                all_actions.append({"code": p["code"], "name": p["name"], "theme": p["theme"],
                                    "action": f"全清{p['shares']}股", "sell_shares": p["shares"],
                                    "freed_weight": round(p["weight"], 4),
                                    "compliant_line": LG.compliant_action_line(p["code"], p["shares"]),
                                    "note": b["msg"]})
                freed_total += p["weight"]

    freed_mv = round(freed_total * total, 0)
    plan, cash_buffer = redeploy_plan(positions, total, freed_mv)

    # 新主题暴露预览（现金中性再平衡：总市值不变，仅内部搬动 + 可能留现金缓冲）
    sim = {p["code"]: p["shares"] for p in positions}
    for a in all_actions:
        if a["action"].startswith("全清"):
            sim[a["code"]] = 0
        elif "减" in a["action"]:
            sim[a["code"]] = sim.get(a["code"], 0) - a["sell_shares"]
    for a in plan:
        sim[a["code"]] = sim.get(a["code"], 0) + a["add_shares"]
    new_exp: dict[str, float] = {}
    for p in positions:
        sh = sim.get(p["code"], 0)
        if sh > 0:
            new_exp[p["theme"]] = new_exp.get(p["theme"], 0.0) + (sh * p["last_price"]) / total
    if cash_buffer > 0:
        new_exp["CASH_BUFFER"] = round(cash_buffer / total, 4)
    new_exp = {k: round(v, 4) for k, v in sorted(new_exp.items(), key=lambda x: -x[1])}

    out = {
        "as_of": as_of, "total_market_value": round(total, 0),
        "theme_exposure_before": exp, "discipline_breaches": breaches,
        "freed_weight": round(freed_total, 4), "freed_mv": freed_mv,
        "trim_actions": all_actions,
        "redeploy_plan": plan, "cash_buffer": cash_buffer,
        "theme_exposure_after": new_exp,
        "blocked_new_entry": blocked,
        "block_reason": why,
        "price_source": fr["price_source"],
        "price_fresh": fr["fresh"],
        "price_n_stale": fr["n_stale"],
        "note": ("仅建议不执行；减/加经用户确认并尊重交易单位；"
                 + (f"当前禁新开：{why}" if blocked else
                    (why if blocked is None else "当前允许新开"))),
    }
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "portfolio_rebalance.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # 报告
    L = [
        f"# 组合再平衡建议 · {as_of}（基于 portfolio_risk breach）",
        "",
        f"> 市值 {total:,.0f} ｜ 纪律 breach {len(breaches)} 处 ｜ 腾出资金 ≈ {freed_mv:,.0f}（{freed_total:.1%}）",
        f"> 原则：减「超配主题」→ 加「战略超配且低配」主题；**仅建议不执行**，"
        f"{'当前禁新开：' + why if blocked else (why if blocked is None else '当前允许新开')}",
        "",
        "## 一、当前主题暴露（再平衡前）",
    ]
    for th, w in exp.items():
        tag = "🔴超" if w > life.PERIOD_OVERLAY["rules"]["single_theme_cap"] else ""
        L.append(f"- {th}：{w:.0%} {tag}")
    L.append("")
    L.append("## 二、减仓动作（合规交易单位）")
    if all_actions:
        for a in all_actions:
            L.append(f"- **{a['code']} {a['name']}**：{a['action']}（腾 {a['freed_weight']:.1%}）")
            L.append(f"  - {a['compliant_line']}")
            if a.get("note"):
                L.append(f"  - 说明：{a['note']}")
    else:
        L.append("- 无 breach，无需减仓。")
    L.append("")
    add_by_theme: dict[str, float] = {}
    for a in plan:
        add_by_theme[a["theme"]] = add_by_theme.get(a["theme"], 0.0) + a["add_mv"]
    strat_list = life.PERIOD_OVERLAY["rules"]["strategic_overweight"]
    top_th = (max(add_by_theme, key=add_by_theme.get) if add_by_theme
              else max((t for t in strat_list if t in exp), key=lambda t: exp[t], default=None))
    L.append(f"## 三、再部署计划（加仓现有「战略超配且低配」主题"
             f"{f'：{top_th}' if top_th else ''}，非新开）")
    if plan:
        for a in plan:
            L.append(f"- **{a['code']} {a['name']}**：+{a['add_shares']}股 ≈ {a['add_mv']:,.0f}"
                     f" ｜ {a['compliant_line']}")
        L.append(f"- 合计投入 ≈ {sum(a['add_mv'] for a in plan):,.0f}（封顶在 30% 上限内）"
                 + (f"，使 {top_th} 从 {exp.get(top_th, 0):.0%} "
                    f"升至约 {new_exp.get(top_th, 0):.0%}" if top_th else ""))
        if cash_buffer > 0:
            L.append(f"- 剩余 ≈ {cash_buffer:,.0f} 列为**现金缓冲**（契合 PERIOD_OVERLAY 保留现金应对转折点，"
                     f"且避免 {top_th or '单主题'} 超 30% 新 breach）")
    else:
        L.append("- 无需再部署。")
    L.append("")
    L.append("## 四、再平衡后主题暴露预览")
    for th, w in new_exp.items():
        if th == "CASH_BUFFER":
            L.append(f"- 现金缓冲：{w:.0%} ✅")
            continue
        tag = "🔴仍超" if w > life.PERIOD_OVERLAY["rules"]["single_theme_cap"] else "✅"
        L.append(f"- {th}：{w:.0%} {tag}")
    L.append("")
    L.append("## 五、诚实说明")
    L.append("- 688(科创板)持仓 200 股时**无法部分减仓**（最低200股），故超配主题只能「全清一只」或"
             "「保留200股减仓」来达标——这是交易单位硬约束，不是建议瑕疵。")
    strat_now = {t: exp[t] for t in strat_list if t in exp}
    L.append(f"- 减仓释放的资金优先补 PERIOD_OVERLAY 的**战略超配**主题"
             f"（{', '.join(strat_list)}）中当前已持有的（现暴露 "
             f"{'、'.join(f'{k} {v:.0%}' for k, v in sorted(strat_now.items(), key=lambda kv: -kv[1])) or '无'}），"
             f"封顶在 30% 上限，超出部分留现金缓冲（见 universe_debias），同时避免制造新的单主题 breach。")
    L.append("- ⚠️ 该战略清单是 **lifecycle_overlay 里的静态配置**（写于 2026-08-14，不随行情更新），"
             "不等同于「当前动量最强」；每日刷新的 data/sector_momentum.json 用的是另一套板块命名，"
             "与本表主题**无法直接 join**，勿混用。")
    veto_line = (f"当前禁新开：{why}" if blocked
                 else (why if blocked is None else "当前**允许**新开（仍建议尾盘执行、不追高）"))
    L.append(f"- 所有动作经 lot_guard 校验；实际执行须用户确认。{veto_line}")
    if not fr["fresh"]:
        L.append(f"- ⚠️ **价源滞后**：{fr['n_stale']} 只 ≠ {fr['price_source']} 收盘价"
                 f"（{', '.join(fr['stale_names'])}）→ 上述权重与金额不可直接执行")

    (ROOT / "output" / "recap").mkdir(parents=True, exist_ok=True)
    out_md = ROOT / "output" / "recap" / f"portfolio_rebalance_{as_of}.md"
    out_md.write_text("\n".join(L), encoding="utf-8")
    print(f"\n[产出] data/portfolio_rebalance.json + {out_md.name}")
    print(f"[再平衡] 腾出 {freed_total:.1%}(≈{freed_mv:,.0f})"
          + (f" → {top_th} {exp.get(top_th, 0):.0%}→{new_exp.get(top_th, 0):.0%}"
             if top_th else ""))


if __name__ == "__main__":
    main()
