# -*- coding: utf-8 -*-
"""真实持仓 P&L 核算 —— 把"实盘证伪"从框架变成数据（仅核算现有持仓，不开新仓）。

输入：data/holdings.json（cost_price / shares / last_price / pnl_pct / role，价基于 8/14 收盘）
输出：data/portfolio_real_pnl.json + 控制台 + output/recap/portfolio_real_pnl_{date}.md

目的：
  - 组合层面真实浮盈（成本市值 vs 现值）
  - 板块层面 P&L（映射同 pm_decision_engine），量化"半导体超配错配"的代价
  - 对比：标注"基准对比需建仓日期"，不臆造
  - 这是 mainline 防御轮动 beta 在真实账户上的第一笔证据（持仓已发生 P&L）
"""
from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOLDINGS = ROOT / "data" / "holdings.json"
OUT_JSON = ROOT / "data" / "portfolio_real_pnl.json"

# ── 板块映射：不再本地硬编码，复用 pm_decision_engine 的唯一实现 ─────────
#   2026-09-03 修正：原实现本地存了一份 12 码的 STOCK_SECTOR（全是 2026-08 前的
#   老持仓），当前 11 只只命中 2 只，其余 9 只被 `.get(code, "EQUIP")` 静默归入
#   「其他设备」→ 板块 P&L 结论建立在假分组上。这正是 C2 检查项要防的那个 bug，
#   只是它藏在这个孤儿脚本里没被扫到。
#   权威映射在 data/sector_map.json（26 条，可由数据维护，无需改代码）。
from pm_decision_engine import SECTOR_LABEL, STOCK_SECTOR  # noqa: E402
from refresh_prices import price_freshness  # noqa: E402


def main() -> None:
    h = json.load(open(HOLDINGS, encoding="utf-8"))

    # 数据日 / 价源 / 滞后检测：唯一事实源（2026-09-03 修正）
    # 原实现 `"as_of": date.today().isoformat()` + 硬编码 "8/14 收盘"，
    # 于是 9/2 跑一次就写出 as_of=2026-09-02、**但价格还停在 8/14**，
    # 滞后 13 个交易日而格式完全正常 —— 用运行日冒充数据日。
    fr = price_freshness(h)
    if not fr["fresh"]:
        print(f"⚠️ [portfolio_real_pnl] 账本价格滞后：{fr['n_stale']} 只 ≠ "
              f"{fr['price_source']} 收盘价（{', '.join(fr['stale_names'])}）"
              f"→ 下方盈亏按滞后价计算，先跑 refresh_prices.py")

    rows = []
    unknown_codes: list[str] = []
    cost_total = last_total = 0.0
    for x in h:
        sh = int(x["shares"])
        cost = float(x["cost_price"])
        last = float(x["last_price"])
        cmv = cost * sh
        lmv = last * sh
        cost_total += cmv
        last_total += lmv
        sec = STOCK_SECTOR.get(x["ts_code"])
        if not sec:
            # 不再静默归 EQUIP：那会让「其他设备」假性膨胀，
            # 板块层面的错配代价量化随之失真。
            sec = "UNKNOWN"
            unknown_codes.append(f"{x['ts_code']} {x['name']}")
        rows.append({
            "code": x["ts_code"], "name": x["name"], "sector": sec,
            "role": x.get("role", "elastic"),
            "cost": cost, "last": last, "shares": sh,
            "cost_mv": round(cmv, 0), "last_mv": round(lmv, 0),
            "pnl_pct": round((last - cost) / cost * 100, 2),
            "pnl_amt": round(lmv - cmv, 0),
            "weight": 0.0,
        })
    for r in rows:
        r["weight"] = round(r["last_mv"] / last_total, 4)

    total_pnl_pct = (last_total - cost_total) / cost_total * 100

    # 板块层面
    sec = {}
    for r in rows:
        s = sec.setdefault(r["sector"], {"cost": 0.0, "last": 0.0, "n": 0, "pnl_amt": 0.0})
        s["cost"] += r["cost_mv"]
        s["last"] += r["last_mv"]
        s["n"] += 1
        s["pnl_amt"] += r["pnl_amt"]
    for k, v in sec.items():
        v["pnl_pct"] = round((v["last"] - v["cost"]) / v["cost"] * 100, 2)
        v["weight"] = round(v["last"] / last_total, 4)
    sec = dict(sorted(sec.items(), key=lambda x: -x[1]["pnl_amt"]))

    res = {
        "as_of": fr["data_date"],
        "price_source": fr["price_source"],
        "price_n_stale": fr["n_stale"],
        "price_stale_names": fr["stale_names"],
        "price_fresh": fr["fresh"],
        "unmapped_codes": unknown_codes,
        "n_holdings": len(rows),
        "cost_total": round(cost_total, 0),
        "last_total": round(last_total, 0),
        "total_pnl_pct": round(total_pnl_pct, 2),
        "total_pnl_amt": round(last_total - cost_total, 0),
        "by_stock": sorted(rows, key=lambda x: x["pnl_amt"]),
        "by_sector": {k: {kk: round(vv, 2) if isinstance(vv, float) else vv for kk, vv in v.items()} for k, v in sec.items()},
        "note": "基准对比需建仓日期；本核算仅组合真实浮盈快照，不开新仓。",
    }
    OUT_JSON.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"=== 真实持仓 P&L · {res['as_of']}（价源 {res['price_source']}）===")
    print(f"成本市值 {cost_total:,.0f} → 现值 {last_total:,.0f} ｜ 组合浮盈 {total_pnl_pct:+.2f}% ({last_total-cost_total:+,.0f})")
    print("\n[板块层面 P&L]")
    for s, v in sec.items():
        print(f"  {SECTOR_LABEL.get(s,s):<20} 权重{v['weight']:.0%} 浮盈 {v['pnl_pct']:+.2f}% 金额 {v['pnl_amt']:+,.0f} (n={v['n']})")
    print("\n[个股 P&L 排序]")
    for r in sorted(rows, key=lambda x: x["pnl_amt"]):
        print(f"  {r['code']} {r['name']:<6} {r['pnl_pct']:+.1f}% 权重{r['weight']:.0%} {r['pnl_amt']:+,.0f} [{r['role']}]")
    print(f"\n→ 已写 {OUT_JSON.name}")

    # markdown
    lines = [
        f"# 真实持仓 P&L 核算 · {res['as_of']}",
        "",
        f"> 价源：{res['price_source']} ｜ 成本市值 {cost_total:,.0f} → 现值 {last_total:,.0f}",
        f"> **组合浮盈 {total_pnl_pct:+.2f}%（{last_total-cost_total:+,.0f}）**",
        "",
        "## 板块层面（错配代价量化）",
    ]
    for s, v in sec.items():
        lines.append(f"- {SECTOR_LABEL.get(s,s)}：权重 {v['weight']:.0%}，浮盈 **{v['pnl_pct']:+.2f}%**，金额 {v['pnl_amt']:+,.0f}")
    lines += ["", "## 个股", "| 代码 | 名称 | 板块 | 角色 | 权重 | 浮盈% | 金额 |", "|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda x: x["pnl_amt"]):
        lines.append(f"| {r['code']} | {r['name']} | {SECTOR_LABEL.get(r['sector'],r['sector'])} | {r['role']} | {r['weight']:.0%} | {r['pnl_pct']:+.1f}% | {r['pnl_amt']:+,.0f} |")
    # 2026-09-03 修正：原脚注硬编码「半导体(SEMI)板块权重 67% 且多只浮亏」
    # ——那是 2026-08 的结论，当前半导体早已降到 37%。写死的叙事会随行情腐烂，
    # 改为按当日实际数据生成。
    # 注意：sec 是按 **pnl_amt 降序**（服务于「错配代价量化」这一节），
    # 所以 sec 的第一项是「盈亏贡献最大」而非「权重最大」。两者要分开取，
    # 否则会把 17% 的板块说成「最大暴露」（2026-09-03 我自己踩了这个坑）。
    if sec:
        top_s, top_v = max(sec.items(), key=lambda kv: kv[1]["weight"])
        best_s, best_v = next(iter(sec.items()))   # sec 已按 pnl_amt 降序
        concl = (f"权重最大板块为 {SECTOR_LABEL.get(top_s, top_s)}"
                 f"（{top_v['weight']:.0%}，浮盈 {top_v['pnl_pct']:+.2f}%）；"
                 f"盈亏贡献最大的是 {SECTOR_LABEL.get(best_s, best_s)}"
                 f"（{best_v['weight']:.0%}，{best_v['pnl_amt']:+,.0f}）。")
    else:
        concl = "无有效板块数据。"
    warn = (f"⚠️ {len(unknown_codes)} 只未归类（已归 UNKNOWN），板块结论不可信。"
            if unknown_codes else "")
    lines += ["", f"> 注：基准对比需补建仓日期；本核算仅现有持仓真实浮盈快照，"
                  f"不开新仓、不交易。{concl}{warn}"]
    (ROOT / "output" / "recap").mkdir(parents=True, exist_ok=True)
    md = ROOT / "output" / "recap" / f"portfolio_real_pnl_{res['as_of']}.md"
    if unknown_codes:
        print(f"\n⚠️ {len(unknown_codes)} 只未纳入 data/sector_map.json，"
              f"已归 UNKNOWN（不再默认 EQUIP）：")
        for c in unknown_codes:
            print(f"   - {c}")
        print("   → 板块层面 P&L 在这些票归类前不可信，请补录映射表。")
    md.write_text("\n".join(lines), encoding="utf-8")
    print(f"→ 已写 {md.name}")

    if not fr["fresh"] or unknown_codes:
        # 与 daily_sanity_check / refresh_prices 一致：口径不可信时用退出码喊出来。
        # 文件已写出（留痕可查），但退出码非 0，接入流水线时不会被静默吞掉。
        raise SystemExit(1)


if __name__ == "__main__":
    main()
