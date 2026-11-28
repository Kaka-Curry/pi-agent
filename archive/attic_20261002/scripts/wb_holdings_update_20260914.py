#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""2026-09-14 Kaka 回写持仓 —— 重建 data/holdings.json 与 data/dual_account_holdings.json。

背景
----
2026-09-14 收盘后 Kaka 直接给出 14 只持仓（进取 11 + 稳健 3）的「代码 成本 股数」，
并要求「从今天开始算」。本次不再沿用 9/7 的 7 只账本。

口径（经 Kaka 当场确认）
------------------------
1. 成本价一律以 Kaka 给的为准（部分为 6~9 月老仓成本，故高于/低于 9/14 收盘均正常）。
2. 账户资本按本次持仓成本合计重算：进取 366,280.54 / 稳健 62,096.20，
   合计 428,376.74（替代旧的 350,000 / 80,000）。**不额外增资。**
3. last_price 取 2026-09-14 收盘（腾讯 qt.gtimg.cn，逐票核对）。
4. role 一律写 "unknown" —— Kaka 本次未给分层，系统（generate_position_action_plan.py:779）
   会自动推断「核心仓/交易仓/观察仓」，不伪造标签。

「从今天开始算」的落地位置见 wb_period_ab.py 的 HANDOVER_DATE：
A/B 期对比的 B 期起点由 20260912 改为 20260914（Kaka 2026-09-14 16:40 拍板）。
注意 9/12、9/13 为周末无交易日，故该修订不改变任何已算数字，仅使语义与「今天」对齐。

用法：./.venv/bin/python wb_holdings_update_20260914.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

ASOF = "20260914"
PRICE_ASOF = "20260914"
PRICE_SOURCE = "close_20260914(tencent qt.gtimg.cn)"
FILLED_AT = "2026-09-14 尾盘"

# (ts_code, name, cost_price, shares, account)
RAW = [
    ("688362.SH", "甬矽电子", 57.800, 200, "aggressive"),
    ("301486.SZ", "致尚科技", 177.200, 100, "aggressive"),
    ("600176.SH", "中国巨石", 44.100, 300, "aggressive"),
    ("688820.SH", "盛合晶微", 127.500, 200, "aggressive"),
    ("300408.SZ", "三环集团", 116.050, 100, "aggressive"),
    ("688807.SH", "优迅股份", 327.320, 200, "aggressive"),
    ("688167.SH", "炬光科技", 311.300, 265, "aggressive"),
    ("002008.SZ", "大族激光", 98.760, 200, "aggressive"),
    ("688700.SH", "东威科技", 64.640, 236, "aggressive"),
    ("601869.SH", "长飞光纤", 456.000, 100, "aggressive"),
    ("300620.SZ", "光库科技", 290.500, 200, "aggressive"),
    ("002428.SZ", "云南锗业", 87.680, 200, "stable"),
    ("301312.SZ", "智立方", 78.000, 300, "stable"),
    ("301095.SZ", "广立微", 70.534, 300, "stable"),
]

# 2026-09-14 收盘（逐票拉取，未四舍五入）
CLOSE = {
    "688362.SH": 57.63,
    "301486.SZ": 180.40,
    "600176.SH": 45.29,
    "688820.SH": 126.80,
    "300408.SZ": 125.83,
    "688807.SH": 334.00,
    "688167.SH": 286.78,
    "002008.SZ": 92.28,
    "688700.SH": 63.31,
    "601869.SH": 459.66,
    "300620.SZ": 288.33,
    "002428.SZ": 90.25,
    "301312.SZ": 80.41,   # 9/14 实时收盘。⚠️ 不可用 signal_demo_top10.csv 的 close
                          # （那是 trade_date=2026-09-11 的旧价 79.16，我首版误引过）
    "301095.SZ": 71.71,
}

NOTE_BASE = (
    "2026-09-14 Kaka 直接回写：进取 11 只 + 稳健 3 只，共 14 只。"
    "成本价以 Kaka 给定为准（含 6~9 月老仓成本，故与 9/14 收盘有正负偏离）。"
    "账户资本按本次持仓成本合计重算（进取366,280.54 / 稳健62,096.20，合计428,376.74），"
    "替代旧 350,000/80,000，未额外增资。"
    "last_price=9/14 收盘。role 统一 unknown，由系统自动推断核心/交易/观察仓。"
    "⚠️ 旧账本（9/7 的 7 只）已整份备份至 data/_bak_holdings_20260914/。"
    "卖出成交价仍未回写 → 本次之前的已实现盈亏依旧不可算。"
)


def build():
    cap = {}
    for _, _, c, s, acc in RAW:
        cap[acc] = cap.get(acc, 0.0) + c * s
    total_cap = sum(cap.values())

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
    out = {
        "asof": ASOF,
        "updated": ASOF,
        "note": NOTE_BASE,
        "aggressive": {
            "capital": round(cap["aggressive"], 2),
            "holdings": [],
        },
        "stable": {
            "capital": round(cap["stable"], 2),
            "holdings": [],
        },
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
                "note": "2026-09-14 Kaka 回写，成本以 Kaka 为准。",
                "filled_at": FILLED_AT,
                "price_source": f"user_cost_20260914;{PRICE_SOURCE}",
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
        sub["note_cash"] = ("现金 = 资本 − 9/14 收盘市值。资本按持仓成本合计重算，"
                            "故现金为负时即表示持仓市值超过成本（浮盈）。")

    out["confirmed_at"] = "2026-09-14 16:40"
    out["confirmed_by"] = "Kaka"
    out["price_asof"] = PRICE_ASOF
    out["price_note"] = "asof = 成交/回写日；price_asof = 行情日（本次两者同为 9/14）。"
    out["capital_note"] = ("进取 366,280.54 + 稳健 62,096.20 = 428,376.74；"
                           "Kaka 2026-09-14 拍板按持仓成本重算分配，未增资。")

    if not dry_run:
        (DATA / "dual_account_holdings.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- 3. console ----------
    print(f"总资本 {total_cap:,.2f}  (进取 {cap['aggressive']:,.2f} / 稳健 {cap['stable']:,.2f})")
    print(f"{'代码':<11}{'名称':<9}{'成本':>9}{'股数':>6}{'成本额':>12}{'9/14':>9}{'市值':>12}{'浮盈':>9}")
    for acc, label in (("aggressive", "进取仓"), ("stable", "稳健仓")):
        print(f"--- {label} ---")
        for r in rows:
            if r["account"] != acc:
                continue
            print(f"{r['ts_code']:<11}{r['name']:<9}{r['cost_price']:>9.3f}{r['shares']:>6}"
                  f"{r['_cost_mv']:>12,.0f}{r['last_price']:>9.2f}{r['_last_mv']:>12,.0f}"
                  f"{r['pnl_pct']:>8.2f}%")
    cm = sum(r["_cost_mv"] for r in rows)
    lm = sum(r["_last_mv"] for r in rows)
    print(f"合计: 成本 {cm:,.2f} | 市值 {lm:,.2f} | 浮盈 {lm-cm:+,.2f} ({(lm/cm-1)*100:+.2f}%)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    c, tc, rws = build()
    dump(c, tc, rws, a.dry_run)
