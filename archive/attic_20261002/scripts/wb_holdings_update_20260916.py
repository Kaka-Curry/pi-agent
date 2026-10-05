#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""2026-09-16 Kaka 回写持仓 —— 重建 data/holdings.json / data/dual_account_holdings.json
并登记 9/16 当日已实现盈亏（data/realized_pnl_input.json）。

背景
----
2026-09-16 收盘后 Kaka 回写进取仓 12 只（稳健仓无操作，仍 3 只）。相对 9/15 账本：

  · 进取新增 3 只：300456 赛微电子 / 600330 天通股份 / 603688 石英股份
  · 进取清仓 2 只：603259 药明康德 / 600176 中国巨石（Kaka 指示「按开盘价卖出」）
  · 688001 华兴源创日内 T：卖出 920 股 @62.944 → 买回 200 股 @65.21
      ⚠️ Kaka 首版写「卖出 922 股」，但 9/15 账本只有 920 股（922 > 920）。
        经当场确认 → 以账本 920 股为准。
  · 减仓 2 只：688700 东威科技 843→643 (−200)、688807 优迅股份 231→200 (−31)
  · 加仓 1 只：688362 甬矽电子 200→205 (+5)
  · 稳健仓：无操作

口径（Kaka 2026-09-16 当场确认）
-------------------------------
1. 成本价一律以 Kaka 给的为准（新清单给出的是更新后的持仓成本）。
2. 资本口径沿用「capital = 该账户持仓成本合计」并按新成本重算：
   进取 347,209.26 / 稳健 66,214.00，合计 413,423.26。未增资。
3. last_price = 2026-09-16 收盘，脚本现场拉腾讯 qt.gtimg.cn，不手抄。
4. role 一律 "unknown"，由 generate_position_action_plan.py 自动推断。
5. 清仓股卖出价 = 当日开盘价（Kaka 指示）；华兴源创用 Kaka 给的成交价 62.944（real）。

用法：./.venv/bin/python wb_holdings_update_20260916.py [--dry-run] [--skip-realized]
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

ASOF = "20260916"
TRADE_DATE = "2026-09-16"
FILLED_AT = "2026-09-16"

# (ts_code, name, cost_price, shares, account)
RAW = [
    # ---- 进取仓 12 只 ----
    ("300456.SZ", "赛微电子", 34.473, 400, "aggressive"),
    ("600330.SH", "天通股份", 29.553, 2000, "aggressive"),
    ("603688.SH", "石英股份", 48.120, 300, "aggressive"),
    ("603650.SH", "彤程新材", 68.310, 200, "aggressive"),
    ("688530.SH", "欧莱新材", 61.950, 447, "aggressive"),
    ("688362.SH", "甬矽电子", 57.780, 205, "aggressive"),
    ("688001.SH", "华兴源创", 65.210, 200, "aggressive"),
    ("002008.SZ", "大族激光", 98.752, 200, "aggressive"),
    ("688700.SH", "东威科技", 65.391, 643, "aggressive"),
    ("601869.SH", "长飞光纤", 369.182, 100, "aggressive"),
    ("300620.SZ", "光库科技", 294.513, 100, "aggressive"),
    ("688807.SH", "优迅股份", 327.356, 200, "aggressive"),
    # ---- 稳健仓 3 只（9/16 无操作） ----
    ("002428.SZ", "云南锗业", 87.680, 200, "stable"),
    ("301312.SZ", "智立方", 78.000, 300, "stable"),
    ("300408.SZ", "三环集团", 126.390, 200, "stable"),
]

# Kaka 2026-09-16 拍板的资本（= 各账户成本合计）；build() 内对账，偏差 >0.02 直接失败
CAPITAL_CONFIRMED = {"aggressive": 347209.26, "stable": 66214.00}

# 9/16 当日**开盘价**（用于清仓/减仓卖出价代理）—— 由脚本现拉覆盖，此处仅作兜底
OPEN_FALLBACK = {
    "603259.SH": 156.13, "600176.SH": 47.09,
    "688700.SH": 66.10, "688807.SH": 322.07, "688001.SH": 63.46,
}

# ---- 9/16 当日交易流水（都以 9/15 账本的旧成本配对了结） ----
# (ts_code, 方向, 股数, 成交价, 旧成本, 依据)
TRADES = [
    ("603259.SH", "药明康德", "sell", 200, 156.130, 156.720,
     "open_proxy", "Kaka 指示「其他清仓股按开盘价卖出」"),
    ("600176.SH", "中国巨石", "sell", 300, 47.090, 44.087,
     "open_proxy", "Kaka 指示「其他清仓股按开盘价卖出」"),
    ("688001.SH", "华兴源创", "sell", 920, 62.944, 64.434,
     "real", "Kaka 9/16 给出的成交价；⚠️Kaka 首版写 922 股 > 账本 920 股，当场确认以 920 为准"),
    ("688700.SH", "东威科技", "sell", 200, 66.100, 65.503,
     "open_proxy", "843→643 股减仓，卖出价未知，同按当日开盘价代理"),
    ("688807.SH", "优迅股份", "sell", 31, 322.070, 327.356,
     "open_proxy", "231→200 股减仓，卖出价未知，同按当日开盘价代理"),
    ("688001.SH", "华兴源创", "buy", 200, 65.210, None, "real", "当日买回，构成新成本"),
    ("688362.SH", "甬矽电子", "buy", 5, 56.780, None, "real",
     "持仓 200→205 股，增量 5 股成本 = (57.78×205 − 57.805×200)/5 = 56.780（Kaka 给的是更新后整体成本）"),
]

NOTE_BASE = (
    "2026-09-16 Kaka 回写：进取 12 只 + 稳健 3 只，共 15 只（稳健仓无操作）。"
    "进取新增赛微电子/天通股份/石英股份；清仓药明康德/中国巨石（按 9/16 开盘价卖出）；"
    "华兴源创日内 T（卖 920 股@62.944 → 买回 200 股@65.21）；东威科技减 200 股、优迅股份减 31 股；"
    "甬矽电子加 5 股。成本价以 Kaka 给定为准。"
    "账户资本沿用「资本=持仓成本合计」口径并按新成本重算（进取 347,209.26 / 稳健 66,214.00，"
    "合计 413,423.26），未增资。last_price=9/16 收盘（腾讯 qt.gtimg.cn 现场拉取）。"
    "role 统一 unknown，由系统自动推断核心/交易/观察仓。"
    "⚠️ 9/15 账本已整份备份至 data/_bak_holdings_20260916/。"
    "⚠️ 已实现盈亏仅 9/16 当日 5 笔卖出已登记（3 笔 close/open 代理价 + 1 笔真实成交价），"
    "此前的已实现盈亏仍依赖历史补录记录。"
)


def _tx(code: str) -> str:
    return ("sh" if code.endswith(".SH") else "sz") + code.split(".")[0]


def fetch_quotes():
    """拉腾讯云行情，返回 {ts_code: (name, close, open, prev_close, high, low)}"""
    codes = sorted({_tx(c) for c, *_ in RAW} | {_tx(c) for c, *_ in TRADES})
    url = "https://qt.gtimg.cn/q=" + ",".join(codes)
    raw = urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}),
        timeout=25).read().decode("gbk", "ignore")
    out, opens = {}, {}
    for line in raw.strip().split("\n"):
        if '="' not in line:
            continue
        tx = line.split("=")[0].split("_")[-1]
        f = line.split('="')[1].rstrip('";').split("~")
        ts = tx[2:] + (".SH" if tx.startswith("sh") else ".SZ")
        out[ts] = (f[1], float(f[3]), float(f[5]), float(f[4]), float(f[33]), float(f[34]))
        opens[ts] = float(f[5])
    missing = [c for c, *_ in RAW if c not in out]
    if missing:
        print(f"[SILENT-FAIL] 行情拉取缺票：{missing}"); sys.exit(3)
    return out, opens


def build():
    q, opens = fetch_quotes()
    cap: dict[str, float] = {}
    for _, _, c, s, acc in RAW:
        cap[acc] = cap.get(acc, 0.0) + c * s

    for acc, want in CAPITAL_CONFIRMED.items():
        if abs(cap[acc] - want) > 0.02:
            print(f"[SILENT-FAIL] 资本口径不符：{acc} 成本合计 {cap[acc]:,.4f} "
                  f"≠ Kaka 确认 {want:,.2f} —— 拒绝按确认值落盘。")
            sys.exit(2)

    cap = dict(CAPITAL_CONFIRMED)
    total_cap = round(sum(cap.values()), 2)

    rows = []
    for code, name, cost, sh, acc in RAW:
        nm, close, op, prev, hi, lo = q[code]
        if nm != name:
            print(f"[WARN] 名称不一致：{code} 账本「{name}」 vs 行情「{nm}」")
        if not (lo - 0.001 <= cost <= hi + 0.001):
            tag = "（老仓成本，不在 9/16 日内区间，合理）"
        else:
            tag = ""
        rows.append({
            "ts_code": code, "name": name,
            "cost_price": round(cost, 3), "shares": int(sh),
            "position_pct": round(close * sh / total_cap * 100, 2),
            "last_price": close,
            "pnl_pct": round((close / cost - 1) * 100, 2),
            "role": "unknown", "account": acc,
            "_cost_mv": round(cost * sh, 2), "_last_mv": round(close * sh, 2),
            "_tag": tag,
        })
    return cap, total_cap, rows, opens


def realized_withbreaks(opens):
    """9/16 当日卖出结清计算（含费率试算）。"""
    out, net = [], 0.0
    for code, name, side, sh, px, cost, basis, note in TRADES:
        if side != "sell":
            continue
        pnl = round((px - cost) * sh, 2)
        # 费率：佣金万2.5双边 + 印花税0.05%卖出单边 + 过户费0.001%双边
        amt = px * sh
        fee = round(amt * (0.00025 * 2 + 0.0005 + 0.00001 * 2), 2)
        net += pnl - fee
        out.append({
            "id": f"20260916_{code.split('.')[0]}",
            "ts_code": code, "name": name, "account": "aggressive",
            "sell_date": TRADE_DATE, "date_confidence": "confirmed",
            "shares": sh, "cost_price": cost, "sell_price": px,
            "sell_price_basis": basis,
            "sell_price_source": f"9/16 开盘价 {opens.get(code, OPEN_FALLBACK.get(code))}"
                                 if basis == "open_proxy" else "Kaka 2026-09-16 给出的成交回报",
            "gross_pnl": pnl, "fee_est": fee, "net_pnl_est": round(pnl - fee, 2),
            "note": note,
        })
    return out, round(net, 2), opens


def dump(cap, total_cap, rows, opens, dry_run, skip_realized):
    if dry_run:
        print("[dry-run] 不写文件\n")

    # ---------- 1. holdings.json ----------
    payload = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    if not dry_run:
        (DATA / "holdings.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---------- 2. dual_account_holdings.json ----------
    out = {
        "asof": ASOF, "updated": ASOF, "note": NOTE_BASE,
        "aggressive": {"capital": cap["aggressive"], "holdings": []},
        "stable": {"capital": cap["stable"], "holdings": []},
    }
    for acc in ("aggressive", "stable"):
        sub = out[acc]
        for r in rows:
            if r["account"] != acc:
                continue
            sub["holdings"].append({
                "ts_code": r["ts_code"], "name": r["name"], "shares": r["shares"],
                "role": r["role"], "cost_price": r["cost_price"],
                "last_price": r["last_price"],
                "note": "2026-09-16 Kaka 回写，成本以 Kaka 为准。",
                "filled_at": FILLED_AT,
                "price_source": f"user_cost_20260916;close_20260916(tencent qt.gtimg.cn)",
                "market_value": r["_last_mv"], "shares_estimated": False,
                "weight_pct": round(r["_last_mv"] / sub["capital"] * 100, 2),
                "pnl_pct": r["pnl_pct"],
            })
        inv = round(sum(r["_last_mv"] for r in rows if r["account"] == acc), 2)
        sub["invested"] = inv
        sub["invested_pct"] = round(inv / sub["capital"] * 100, 2)
        sub["cash"] = round(sub["capital"] - inv, 2)
        sub["cash_pct"] = round((sub["capital"] - inv) / sub["capital"] * 100, 2)
        sub["note_cash"] = ("现金 = 资本 − 9/16 收盘市值。资本按持仓成本合计重算，"
                            "故现金为负时即表示持仓市值超过成本（浮盈）。")

    out["confirmed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    out["confirmed_by"] = "Kaka"
    out["price_asof"] = ASOF
    out["price_note"] = "asof = 成交/回写日；price_asof = 行情日（本次两者同为 9/16）。"
    out["capital_note"] = ("进取 347,209.26 + 稳健 66,214.00 = 413,423.26；"
                           "Kaka 2026-09-16 选择「按新持仓成本重算」，未增资。")
    out["changes_vs_20260915"] = {
        "added_aggressive": ["300456.SZ 赛微电子", "600330.SH 天通股份", "603688.SH 石英股份"],
        "removed_aggressive": ["603259.SH 药明康德（200 股 @开盘 156.13）",
                               "600176.SH 中国巨石（300 股 @开盘 47.09）"],
        "removed_reason": "Kaka 2026-09-16 指示「其他清仓股按开盘价卖出」。",
        "intraday_roundtrip": "688001.SH 华兴源创：卖 920 股@62.944 → 买回 200 股@65.21 "
                              "（⚠️ Kaka 首版写 922 股 > 账本 920 股，当场确认为 920）",
        "reduced": ["688700.SH 东威科技: 843 股 @65.503 → 643 股 @65.391（−200 股 @开盘 66.10）",
                    "688807.SH 优迅股份: 231 股 @327.356 → 200 股 @327.356（−31 股 @开盘 322.07）"],
        "increased": ["688362.SH 甬矽电子: 200 股 @57.805 → 205 股 @57.780（+5 股 @56.78）"],
        "stable_change": "无操作（云南锗业 / 智立方 / 三环集团 均不变）",
    }

    if not dry_run:
        (DATA / "dual_account_holdings.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---------- 3. realized_pnl_input.json ----------
    evs, net, _ = realized_withbreaks(opens)
    print("=== 9/16 已实现盈亏 ===")
    for e in evs:
        print(f"  {e['ts_code']} {e['name']:<6} 卖 {e['shares']:>4} 股 @{e['sell_price']:<8.3f} "
              f"成本 {e['cost_price']:<8.3f} → 毛 {e['gross_pnl']:>+9.2f} 费 {e['fee_est']:>7.2f} "
              f"净 {e['net_pnl_est']:>+9.2f}  [{e['sell_price_basis']}]")
    print(f"  合计已实现（扣费估算）：{net:+,.2f}\n")

    if not dry_run and not skip_realized:
        p = DATA / "realized_pnl_input.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        ids = {e["id"] for e in d["events"]}
        added = 0
        for e in evs:
            if e["id"] in ids:
                print(f"[skip] 已存在：{e['id']}")
                continue
            d["events"].append(e)
            added += 1
        d.setdefault("capital", {}).setdefault("asof_20260916", {})
        d["capital"]["asof_20260916"] = dict(cap, total=total_cap)
        d["_meta"]["n_events"] = len(d["events"])
        d["_meta"]["update_20260916"] = (
            f"Kaka 9/16 换仓登记 {added} 笔卖出：3 笔 open_proxy（当日开盘价代理，Kaka 指示）+ "
            f"1 笔 real（华兴源创 62.944 Kaka 成交回报）+ 东威/优迅减仓同步按开盘价代理。"
            f"当日已实现净额 {net:+,.2f}（已扣费率估算，费率假设未经券商对账）。"
        )
        p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已写入 realized_pnl_input.json（新增 {added} 笔，n_events={len(d['events'])}）")

    # ---------- 4. console ----------
    print(f"总资本 {total_cap:,.2f}  (进取 {cap['aggressive']:,.2f} / 稳健 {cap['stable']:,.2f})\n")
    print(f"{'代码':<11}{'名称':<9}{'成本':>9}{'股数':>6}{'成本额':>12}{'9/16收':>9}{'市值':>12}{'浮盈':>9}")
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
              f"| 仓位 {sub['invested_pct']:.2f}% | 现金 {sub['cash']:,.2f}\n")
    cm = sum(r["_cost_mv"] for r in rows)
    lm = sum(r["_last_mv"] for r in rows)
    print(f"合计: 成本 {cm:,.2f} | 市值 {lm:,.2f} | 浮盈 {lm-cm:+,.2f} ({(lm/cm-1)*100:+.2f}%)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-realized", action="store_true")
    a = ap.parse_args()
    c, tc, rws, ops = build()
    dump(c, tc, rws, ops, a.dry_run, a.skip_realized)
