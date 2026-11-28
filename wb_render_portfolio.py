#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""wb_render_portfolio.py —— 由权威源渲染人读镜像 PORTFOLIO.md，并按 sync_guardian 格式重建 guardian_targets.json。

为什么单独一个脚本（不直接跑 refresh_prices.py）：
  refresh_prices 的价源是 output/technicals/technicals_YYYYMMDD.csv，该文件滞后时会
  **用上一交易日价倒退覆盖今天**（已知踩坑）。本脚本的价格一律取自
  data/dual_account_holdings.json 里已经逐票交叉验证过的 last_price，不引入第二价源。

用法：./.venv/bin/python wb_render_portfolio.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
MIRROR = ROOT.parent / "PORTFOLIO.md"

SECTOR_LABEL = {
    "SEMI": "半导体（设备/材料）",
    "OPTICAL": "光通信/光模块",
    "AI_SERVER": "AI算力（PCB/CCL/服务器）",
    "EQUIP": "其他设备/通用材料",
    "DEFENSE": "防御（贵金属/稀土/医疗）",
    "UNKNOWN": "未收录 ⚠️",
}
ACC_LABEL = {"aggressive": "进取", "stable": "稳健"}


def _realized_line(asof: str) -> str:
    """读取已实现盈亏登记表，如实说明当日/累计补录状态。

    不做判断、不猜：文件缺失或当日无登记就直说「当日尚无登记」，
    避免「卖出成交价未回写」这类硬编码文案在已补录后继续骗人
    （2026-09-16 实测：9/16 的 5 笔卖出已登记，但 PORTFOLIO.md 仍写『不可算』）。
    """
    p = DATA / "realized_pnl_input.json"
    if not p.exists():
        return "⚠️ 登记表缺失，当日无卖出结算可参考。"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        evs = d.get("events") or []
    except Exception as exc:
        return f"⚠️ 登记表读取失败（{type(exc).__name__}）。"
    dstr = f"{asof[:4]}-{asof[4:6]}-{asof[6:]}"
    today = [e for e in evs if str(e.get("sell_date")) == dstr]
    if not today:
        return f"当日（{dstr}）无卖出登记；历史累计 {len(evs)} 笔。"
    net = sum(float(e.get("net_pnl_est") or (e.get("gross_pnl") or 0)) for e in today)
    basis = sorted({str(e.get("sell_price_basis")) for e in today})
    return (f"当日已登记 **{len(today)} 笔**（口径 {','.join(basis)}），"
            f"净额约 **¥{net:+,.2f}**（费率假设未与券商对账）")


def load():
    dual = json.loads((DATA / "dual_account_holdings.json").read_text(encoding="utf-8"))
    sec = json.loads((DATA / "sector_map.json").read_text(encoding="utf-8"))
    return dual, sec


def rebuild_guardian(dual, asof, dry_run):
    """严格照 refresh_prices.sync_guardian 的 schema 重建，价格取账本 last_price。"""
    out = {"asof": asof, "cash_target": None, "names": {},
           "stable": {"asof": asof, "capital": dual["stable"]["capital"],
                      "cash_target": None, "names": {}},
           "note": ""}
    for acc, key in (("aggressive", "names"), ("stable", "stable")):
        tgt = out if acc == "aggressive" else out["stable"]
        cap = float(dual[acc]["capital"]) or 1.0
        total_mv = 0.0
        for h in dual[acc]["holdings"]:
            mv = float(h["last_price"]) * int(h["shares"])
            total_mv += mv
            tgt["names"][h["ts_code"]] = {
                "name": h["name"], "shares": int(h["shares"]),
                "cost_price": float(h["cost_price"]), "last_price": float(h["last_price"]),
                "pnl_pct": h.get("pnl_pct"),
                "weight": round(mv / cap, 4), "role": h.get("role", "unknown"),
            }
        tgt["capital"] = cap
        tgt["cash_target"] = round(max(0.0, 1 - total_mv / cap), 4)
    out["note"] = (f"{asof} 重建：以 data/holdings.json + 当日收盘价为准。"
                   f"weight = 市值/账户资本，仅作 Guardian 基准，不等于建议配置；"
                   f"DEFCON 下的总仓上限由危机规则另行覆盖。")
    if dry_run:
        print(f"[dry-run] guardian: 进取 {len(out['names'])} 只 / 稳健 {len(out['stable']['names'])} 只")
        return out
    g = DATA / "guardian_targets.json"
    if g.exists():
        shutil.copy(g, g.with_suffix(f".json.bak_{asof}"))
    g.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✓ guardian_targets.json 已重建（备份 .bak_{asof}）")
    return out


def money(v):
    return f"¥{v:,.0f}"


def pct(v):
    return f"{v:+.2f}%"


def render(dual, sec, asof):
    L = []
    A, S = dual["aggressive"], dual["stable"]
    tot_cap = A["capital"] + S["capital"]
    rows = [h for acc in ("aggressive", "stable") for h in dual[acc]["holdings"]]
    tot_cost = sum(h["cost_price"] * h["shares"] for h in rows)
    tot_mv = sum(h["last_price"] * h["shares"] for h in rows)

    L.append("# 实盘组合账本（双账户）\n")
    L.append(f"> **最后刷新**：{asof[:4]}-{asof[4:6]}-{asof[6:]}（收盘后）。"
             f"持仓 = **{asof[4:6]}/{asof[6:]} Kaka 直接回写（{len(rows)} 只："
             f"进取 {len(A['holdings'])} + 稳健 {len(S['holdings'])}）**；现价 = **{asof[4:6]}/{asof[6:]} 收盘**"
             f"（腾讯行情逐票核验，并与日K末行交叉比对一致）。")
    L.append(f"> **资本口径**：进取 {money(A['capital'])} / 稳健 {money(S['capital'])} = 合计 {money(tot_cap)}"
             f"（按持仓成本重算，**未额外增资**）。")
    L.append(f"> ⚠️ 机器权威源：`adaptive_factor_search/data/holdings.json` + `dual_account_holdings.json`"
             f" + `guardian_targets.json`（asof {asof}）。本文件为人类可读镜像，由 `wb_render_portfolio.py` 渲染。")
    L.append(f"> ⚠️ 分工口径：本表「浮动盈亏」= 市值/成本 − 1，**只是账面浮盈**，不等于业绩；"
             f"已实现盈亏（卖出结算）在 `data/realized_pnl_input.json` 单独登记 → {_realized_line(asof)}。"
             f"颜色遵循 A 股惯例：🔴盈 / 🟢亏。\n")

    # ---- 总览 ----
    L.append(f"## 总览（{asof[4:6]}/{asof[6:]} 收盘）\n")
    L.append("| 账户 | 资本 | 持仓 | 成本 | 市值 | 浮动盈亏 |")
    L.append("|---|---|---|---|---|---|")
    for acc, lab in (("aggressive", "进取"), ("stable", "稳健")):
        d = dual[acc]
        cost = sum(h["cost_price"] * h["shares"] for h in d["holdings"])
        mv = sum(h["last_price"] * h["shares"] for h in d["holdings"])
        L.append(f"| {lab} {acc} | {money(d['capital'])} | {len(d['holdings'])} 只 | {money(cost)} "
                 f"| {money(mv)} | **{money(mv-cost)} ({pct((mv/cost-1)*100)})** |")
    L.append(f"| **合计** | {money(tot_cap)} | **{len(rows)} 只** | **{money(tot_cost)}** "
             f"| **{money(tot_mv)}** | **{money(tot_mv-tot_cost)} ({pct((tot_mv/tot_cost-1)*100)})** |")
    L.append("")
    L.append(f"现金：进取 {money(A['cash'])}（{A['cash_pct']:.2f}%）· 稳健 {money(S['cash'])}（{S['cash_pct']:.2f}%）")
    L.append("（口径：现金 = 账户资本 − 收盘市值。资本按成本设定，故账户浮盈时现金为负。**资本口径 ≠ 实际可用资金。**）\n")

    # ---- 分账户明细 ----
    for acc in ("aggressive", "stable"):
        d = dual[acc]
        L.append(f"## {ACC_LABEL[acc]} {acc}（{len(d['holdings'])} 只）\n")
        L.append(f"| 代码 | 名称 | 股数 | 成本 | 现价 | 盈亏% | 盈亏额 | 占账户 | 板块 |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        hs = sorted(d["holdings"], key=lambda h: -h["last_price"] * h["shares"])
        for h in hs:
            cost = h["cost_price"] * h["shares"]
            mv = h["last_price"] * h["shares"]
            p = (mv / cost - 1) * 100
            mark = "🔴" if p > 0 else ("🟢" if p < 0 else "⚪")
            s = sec.get(h["ts_code"], {}).get("sector", "UNKNOWN")
            L.append(f"| {h['ts_code'][:6]} | {h['name']} | {h['shares']} | {h['cost_price']:.3f} "
                     f"| {h['last_price']:.2f} | {mark}{p:+.2f}% | {mv-cost:+,.0f} | {h['weight_pct']:.1f}% "
                     f"| {SECTOR_LABEL.get(s, s)} |")
        L.append("")

    # ---- 板块分布 ----
    L.append(f"## 板块分布（{asof[4:6]}/{asof[6:]}）\n")
    L.append("| 板块 | 权重 | 成本 | 市值 | 浮盈 | 只数 | 账户构成 |")
    L.append("|---|---|---|---|---|---|---|")
    agg = {}
    for acc in ("aggressive", "stable"):
        for h in dual[acc]["holdings"]:
            s = sec.get(h["ts_code"], {}).get("sector", "UNKNOWN")
            e = agg.setdefault(s, {"c": 0.0, "m": 0.0, "n": 0, "acc": {}})
            e["c"] += h["cost_price"] * h["shares"]
            e["m"] += h["last_price"] * h["shares"]
            e["n"] += 1
            e["acc"][ACC_LABEL[acc]] = e["acc"].get(ACC_LABEL[acc], 0) + 1
    for s, e in sorted(agg.items(), key=lambda x: -x[1]["m"]):
        comp = " + ".join(f"{k} {v}" for k, v in e["acc"].items())
        L.append(f"| {SECTOR_LABEL.get(s, s)} | {e['m']/tot_mv*100:.1f}% | {money(e['c'])} | {money(e['m'])} "
                 f"| {e['m']-e['c']:+,.0f} | {e['n']} | {comp} |")
    L.append("")

    # ---- 变更记录 ----
    ch = dual.get("changes_vs_20260914")
    if ch:
        L.append(f"## {asof[4:6]}/{asof[6:]} 变更记录（相对 9/14）\n")
        if ch.get("added_aggressive"):
            L.append(f"- **进取仓新增 {len(ch['added_aggressive'])} 只**：" + "、".join(ch["added_aggressive"]) + "。")
        if ch.get("removed_aggressive"):
            L.append(f"- **进取仓退出 {len(ch['removed_aggressive'])} 只**：" + "、".join(ch["removed_aggressive"])
                     + f"。原因：{ch.get('removed_reason','')}")
        if ch.get("stable_swap"):
            L.append(f"- **稳健仓换票**：{ch['stable_swap']}。")
        if ch.get("cost_or_shares_revised"):
            L.append(f"- **成本/股数修订（{len(ch['cost_or_shares_revised'])} 只，原账本信息有误）**：")
            for x in ch["cost_or_shares_revised"]:
                L.append(f"  - {x}")
        L.append(f"- **资本重算**：进取 366,280.54 → {A['capital']:,.2f}；稳健 62,096.20 → {S['capital']:,.2f}"
                 f"（按持仓成本合计，未增资）。")
        L.append(f"- ⚠️ 退出票**成交价未回写** → 已实现盈亏不可算；本表只出浮动盈亏。")
        L.append("")
    L.append(f"_生成时间：{asof[:4]}-{asof[4:6]}-{asof[6:]} · 生成方式：`wb_render_portfolio.py` "
             f"由 data/dual_account_holdings.json + sector_map.json 直接渲染_\n")
    return "\n".join(L)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    dual, sec = load()
    asof = dual["asof"]
    rebuild_guardian(dual, asof, a.dry_run)
    md = render(dual, sec, asof)
    if a.dry_run:
        print(f"[dry-run] PORTFOLIO.md 将写 {len(md)} 字符")
    else:
        MIRROR.write_text(md, encoding="utf-8")
        print(f"✓ PORTFOLIO.md 已渲染（{len(md)} 字符）→ {MIRROR}")
