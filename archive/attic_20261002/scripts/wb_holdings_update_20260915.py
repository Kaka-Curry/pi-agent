#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""2026-09-15 Kaka 回写持仓 —— 重建 data/holdings.json 与 data/dual_account_holdings.json。

背景
----
2026-09-15 收盘后 Kaka 回写进取仓 11 只，并说明「因为之前错误的一些信息，导致了一些
错误的决策」。经当场四问确认，本次修订如下：

  · 进取仓：新增 4 只（药明康德 / 彤程新材 / 欧莱新材 / 华兴源创）
  · 进取仓：退出 4 只（致尚科技 / 盛合晶微 / 三环集团 / 炬光科技）—— Kaka 确认「已卖出」
  · 进取仓：修正 7 只的成本价/股数（详见 DISCREPANCIES）
  · 稳健仓：广立微（300 股）卖出，换入 三环集团 200 股 @126.39；云南锗业 / 智立方 不变

口径（经 Kaka 2026-09-15 当场确认）
----------------------------------
1. 成本价一律以 Kaka 给的为准。
2. 资本口径沿用 9/14 拍板：「capital = 该账户持仓成本合计」。
   进取 373,744.55 / 稳健 66,214.00，合计 439,958.55。**不额外增资。**
3. last_price 取 2026-09-15 收盘（腾讯 qt.gtimg.cn，并与日K末行 2026-09-15 逐票比对一致）。
4. role 一律 "unknown" —— 未给分层时不伪造标签，由 generate_position_action_plan.py 推断。
5. 卖出成交价未回写 ⇒ **已实现盈亏依旧不可算**，账本只出浮动盈亏（铁律：浮盈≠业绩）。

用法：./.venv/bin/python wb_holdings_update_20260915.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

ASOF = "20260915"
PRICE_ASOF = "20260915"
PRICE_SOURCE = "close_20260915(tencent qt.gtimg.cn;cross-checked vs day-bar 2026-09-15)"
FILLED_AT = "2026-09-15"

# (ts_code, name, cost_price, shares, account)
RAW = [
    # ---- 进取仓 11 只 ----
    ("603259.SH", "药明康德", 156.720, 200, "aggressive"),
    ("603650.SH", "彤程新材", 68.310, 200, "aggressive"),
    ("688530.SH", "欧莱新材", 62.000, 447, "aggressive"),
    ("688362.SH", "甬矽电子", 57.805, 200, "aggressive"),
    ("688001.SH", "华兴源创", 64.434, 920, "aggressive"),
    ("600176.SH", "中国巨石", 44.087, 300, "aggressive"),
    ("688807.SH", "优迅股份", 327.356, 231, "aggressive"),
    ("002008.SZ", "大族激光", 98.752, 200, "aggressive"),
    ("688700.SH", "东威科技", 65.503, 843, "aggressive"),
    ("601869.SH", "长飞光纤", 369.182, 100, "aggressive"),
    ("300620.SZ", "光库科技", 294.513, 100, "aggressive"),
    # ---- 稳健仓 3 只 ----
    ("002428.SZ", "云南锗业", 87.680, 200, "stable"),
    ("301312.SZ", "智立方", 78.000, 300, "stable"),
    ("300408.SZ", "三环集团", 126.390, 200, "stable"),
]

# Kaka 2026-09-15 拍板的资本（= 各账户成本合计）；下面对账校验，偏差 >0.02 即告警
CAPITAL_CONFIRMED = {"aggressive": 373744.55, "stable": 66214.00}

# 2026-09-15 收盘（逐票拉取并与日K末行交叉验证）
CLOSE = {
    "603259.SH": 156.67,
    "603650.SH": 68.70,
    "688530.SH": 61.61,
    "688362.SH": 58.90,
    "688001.SH": 64.02,
    "600176.SH": 47.09,
    "688807.SH": 325.89,
    "002008.SZ": 93.60,
    "688700.SH": 65.71,
    "601869.SH": 462.00,
    "300620.SZ": 282.70,
    "002428.SZ": 90.27,
    "301312.SZ": 79.29,
    "300408.SZ": 126.21,
}

# 相对 9/14 账本的逐票差异（供人核对；不参与计算）
DISCREPANCIES = [
    ("688807.SH", "优迅股份", "200 股 @327.320", "231 股 @327.356"),
    ("688700.SH", "东威科技", "236 股 @64.640", "843 股 @65.503"),
    ("300620.SZ", "光库科技", "200 股 @290.500", "100 股 @294.513"),
    ("601869.SH", "长飞光纤", "100 股 @456.000", "100 股 @369.182"),
    ("688362.SH", "甬矽电子", "200 股 @57.800", "200 股 @57.805"),
    ("600176.SH", "中国巨石", "300 股 @44.100", "300 股 @44.087"),
    ("002008.SZ", "大族激光", "200 股 @98.760", "200 股 @98.752"),
]

NOTE_BASE = (
    "2026-09-15 Kaka 回写：进取 11 只 + 稳健 3 只，共 14 只。"
    "因「之前错误的一些信息导致错误决策」而整份修订：进取新增药明康德/彤程新材/欧莱新材/华兴源创，"
    "退出致尚科技/盛合晶微/三环集团/炬光科技（Kaka 确认已卖出）；"
    "稳健仓广立微卖出、换入三环集团 200 股@126.390。"
    "成本价以 Kaka 给定为准。账户资本沿用 9/14 口径按持仓成本合计重算"
    "（进取 373,744.55 / 稳健 66,214.00，合计 439,958.55），未额外增资。"
    "last_price=9/15 收盘（与日K末行 2026-09-15 交叉验证一致）。"
    "role 统一 unknown，由系统自动推断核心/交易/观察仓。"
    "⚠️ 9/14 账本已整份备份至 data/_bak_holdings_20260915/（9/14 版另在 data/_bak_holdings_20260914/）。"
    "⚠️ 卖出成交价未回写 → 致尚科技/盛合晶微/三环集团/炬光科技/广立微 的已实现盈亏不可算，"
    "账本只出浮动盈亏。"
)


def build():
    cap = {}
    for _, _, c, s, acc in RAW:
        cap[acc] = cap.get(acc, 0.0) + c * s
    total_cap = sum(cap.values())

    for acc, want in CAPITAL_CONFIRMED.items():
        if abs(cap[acc] - want) > 0.02:
            print(f"[SILENT-FAIL] 资本口径不符：{acc} 成本合计 {cap[acc]:,.4f} "
                  f"≠ Kaka 确认 {want:,.2f} —— 拒绝按确认值落盘。")
            raise SystemExit(2)

    rows = []
    for code, name, cost, sh, acc in RAW:
        last = CLOSE[code]
        rows.append({
            "ts_code": code,
            "name": name,
            "cost_price": round(cost, 3),
            "shares": int(sh),
            "position_pct": round(last * sh / total_cap * 100, 2),
            "last_price": last,
            "pnl_pct": round((last / cost - 1) * 100, 2),
            "role": "unknown",
            "account": acc,
            "_cost_mv": round(cost * sh, 2),
            "_last_mv": round(last * sh, 2),
        })
    return cap, total_cap, rows


def dump(cap, total_cap, rows, dry_run: bool):
    if dry_run:
        print("[dry-run] 不写文件")

    # ---------- 1. data/holdings.json ----------
    payload = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    if not dry_run:
        (DATA / "holdings.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---------- 2. data/dual_account_holdings.json ----------
    # 资本以 Kaka 确认值为权威（成本合计 = 373,744.545，浮点会舍成 .54，
    # 不能让舍入方式决定账户分母 —— 已在上游 build() 里对账，偏差 >0.02 直接失败）
    cap = dict(CAPITAL_CONFIRMED)
    total_cap = round(sum(cap.values()), 2)

    out = {
        "asof": ASOF,
        "updated": ASOF,
        "note": NOTE_BASE,
        "aggressive": {"capital": cap["aggressive"], "holdings": []},
        "stable": {"capital": cap["stable"], "holdings": []},
    }
    for acc in ("aggressive", "stable"):
        sub = out[acc]
        for r in rows:
            if r["account"] != acc:
                continue
            sub["holdings"].append({
                "ts_code": r["ts_code"],
                "name": r["name"],
                "shares": r["shares"],
                "role": r["role"],
                "cost_price": r["cost_price"],
                "last_price": r["last_price"],
                "note": "2026-09-15 Kaka 回写，成本以 Kaka 为准。",
                "filled_at": FILLED_AT,
                "price_source": f"user_cost_20260915;{PRICE_SOURCE}",
                "market_value": r["_last_mv"],
                "shares_estimated": False,
                "weight_pct": round(r["_last_mv"] / sub["capital"] * 100, 2),
                "pnl_pct": r["pnl_pct"],
            })
        inv = round(sum(r["_last_mv"] for r in rows if r["account"] == acc), 2)
        sub["invested"] = inv
        sub["invested_pct"] = round(inv / sub["capital"] * 100, 2)
        sub["cash"] = round(sub["capital"] - inv, 2)
        sub["cash_pct"] = round((sub["capital"] - inv) / sub["capital"] * 100, 2)
        sub["note_cash"] = ("现金 = 资本 − 9/15 收盘市值。资本按持仓成本合计重算，"
                            "故现金为负时即表示持仓市值超过成本（浮盈）。")

    out["confirmed_at"] = "2026-09-15 19:55"
    out["confirmed_by"] = "Kaka"
    out["price_asof"] = PRICE_ASOF
    out["price_note"] = "asof = 成交/回写日；price_asof = 行情日（本次两者同为 9/15）。"
    out["capital_note"] = ("进取 373,744.55 + 稳健 66,214.00 = 439,958.55；"
                           "Kaka 2026-09-15 沿用 9/14 口径按持仓成本重算分配，未增资。")
    out["changes_vs_20260914"] = {
        "added_aggressive": ["603259.SH 药明康德", "603650.SH 彤程新材",
                             "688530.SH 欧莱新材", "688001.SH 华兴源创"],
        "removed_aggressive": ["301486.SZ 致尚科技", "688820.SH 盛合晶微",
                               "300408.SZ 三环集团", "688167.SH 炬光科技"],
        "removed_reason": "Kaka 2026-09-15 确认「已卖出」；成交价未回写 ⇒ 已实现盈亏不可算。",
        "cost_or_shares_revised": [f"{c} {n}: {a} → {b}" for c, n, a, b in DISCREPANCIES],
        "stable_swap": "301095.SZ 广立微(300股) 卖出 → 300408.SZ 三环集团(200股@126.390) 买入",
    }

    if not dry_run:
        (DATA / "dual_account_holdings.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- 3. console ----------
    print(f"总资本 {total_cap:,.2f}  (进取 {cap['aggressive']:,.2f} / 稳健 {cap['stable']:,.2f})")
    print(f"{'代码':<11}{'名称':<9}{'成本':>9}{'股数':>6}{'成本额':>12}{'9/15':>9}{'市值':>12}{'浮盈':>9}")
    for acc, label in (("aggressive", "进取仓"), ("stable", "稳健仓")):
        print(f"--- {label} ---")
        for r in rows:
            if r["account"] != acc:
                continue
            print(f"{r['ts_code']:<11}{r['name']:<9}{r['cost_price']:>9.3f}{r['shares']:>6}"
                  f"{r['_cost_mv']:>12,.0f}{r['last_price']:>9.2f}{r['_last_mv']:>12,.0f}"
                  f"{r['pnl_pct']:>8.2f}%")
        sub = out[acc]
        print(f"  小计: 资本 {sub['capital']:,.2f} | 市值 {sub['invested']:,.2f} "
              f"| 仓位 {sub['invested_pct']:.2f}% | 现金 {sub['cash']:,.2f}")
    cm = sum(r["_cost_mv"] for r in rows)
    lm = sum(r["_last_mv"] for r in rows)
    print(f"合计: 成本 {cm:,.2f} | 市值 {lm:,.2f} | 浮盈 {lm-cm:+,.2f} ({(lm/cm-1)*100:+.2f}%)")
    print("\n相对 9/14 的逐票修订：")
    for c, n, a, b in DISCREPANCIES:
        print(f"  {c} {n}: {a} → {b}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    c, tc, rws = build()
    dump(c, tc, rws, a.dry_run)
