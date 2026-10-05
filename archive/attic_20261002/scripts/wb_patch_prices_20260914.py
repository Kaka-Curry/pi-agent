#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""wb_patch_prices_20260914.py —— 把 2026-09-14 收盘价写回全部账本文件。

为什么需要它
------------
`refresh_prices.py` 的价格源是 `output/technicals/technicals_YYYYMMDD.csv`，
而 9/14 的技术面文件要等主链（≈23h，VeighNa 段）跑完才生成。在此之前的
最新文件是 technicals_20260911.csv → 跑 refresh_prices 会把 9/14 收盘价
**倒退覆盖成 9/11 收盘价**（本次实测：市值 424,233 → 427,834，差 3,601 元）。

所以做一次显式补丁，并对齐下列 4 个文件：
  data/holdings.json
  data/dual_account_holdings.json
  data/guardian_targets.json      （按 refresh_prices.sync_guardian 的格式重建）
  data/quotes_cache.json

用法：./.venv/bin/python wb_patch_prices_20260914.py [--dry-run]

⚠️ 后续：technicals_20260914.csv 生成后，应正常跑一次
   `refresh_prices.py --sync-guardian` 覆盖本补丁（两者应收敛到同一数字）。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
ASOF = "20260914"

CLOSE = {
    "688362.SH": 57.63, "301486.SZ": 180.40, "600176.SH": 45.29,
    "688820.SH": 126.80, "300408.SZ": 125.83, "688807.SH": 334.00,
    "688167.SH": 286.78, "002008.SZ": 92.28, "688700.SH": 63.31,
    "601869.SH": 459.66, "300620.SZ": 288.33, "002428.SZ": 90.25,
    "301312.SZ": 80.41, "301095.SZ": 71.71,
    # ⚠️ 301312 首版误写 79.16 —— 那是 signal_demo_top10.csv（trade_date 2026-09-11）
    #    里的 close，不是 9/14 收盘。9/14 实收 80.41。
}
CAPITAL = {"aggressive": 366280.54, "stable": 62096.20}


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def jdump(p: Path, obj, indent=2):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=indent), encoding="utf-8")


def main(dry: bool):
    # ---------- 1. holdings.json ----------
    hs = jload(DATA / "holdings.json")
    total_cap = sum(CAPITAL.values())
    for h in hs:
        c = h["ts_code"]
        if c not in CLOSE:
            print(f"  ⚠ holdings.json 里的 {c} 无 9/14 收盘价 → 保持原值（不编造）")
            continue
        h["last_price"] = CLOSE[c]
        h["pnl_pct"] = round((CLOSE[c] / h["cost_price"] - 1) * 100, 2)
        h["position_pct"] = round(CLOSE[c] * h["shares"] / total_cap * 100, 2)
    if not dry:
        jdump(DATA / "holdings.json", hs, indent=1)

    # ---------- 2. dual_account_holdings.json ----------
    dd = jload(DATA / "dual_account_holdings.json")
    for acc in ("aggressive", "stable"):
        sub = dd[acc]
        cap = float(sub["capital"])
        inv = 0.0
        for h in sub["holdings"]:
            c = h["ts_code"]
            px = CLOSE.get(c, h["last_price"])
            h["last_price"] = px
            h["pnl_pct"] = round((px / h["cost_price"] - 1) * 100, 2)
            h["market_value"] = round(px * h["shares"], 2)
            h["weight_pct"] = round(px * h["shares"] / cap * 100, 2)
            inv += px * h["shares"]
        sub["invested"] = round(inv, 2)
        sub["invested_pct"] = round(inv / cap * 100, 2)
        sub["cash"] = round(cap - inv, 2)
        sub["cash_pct"] = round((cap - inv) / cap * 100, 2)
    dd["price_asof"] = ASOF
    dd["price_note"] = ("asof = 成交/回写日；price_asof = 行情日。2026-09-14 由 "
                        "wb_patch_prices_20260914.py 显式写入（technicals_20260914.csv "
                        "尚未生成，refresh_prices 会倒退到 9/11）。")
    if not dry:
        jdump(DATA / "dual_account_holdings.json", dd)

    # ---------- 3. guardian_targets.json（照 sync_guardian 格式）----------
    out = {"asof": ASOF, "cash_target": None, "names": {},
           "stable": {"asof": ASOF, "capital": CAPITAL["stable"],
                      "cash_target": None, "names": {}}, "note": ""}
    for acc in ("aggressive", "stable"):
        tgt = out if acc == "aggressive" else out["stable"]
        cap = CAPITAL[acc]
        mv = 0.0
        for h in hs:
            if h.get("account") != acc:
                continue
            px = CLOSE.get(h["ts_code"], h["last_price"])
            v = px * h["shares"]
            mv += v
            tgt["names"][h["ts_code"]] = {
                "name": h["name"], "shares": int(h["shares"]),
                "cost_price": float(h["cost_price"]), "last_price": px,
                "pnl_pct": round((px / h["cost_price"] - 1) * 100, 2),
                "weight": round(v / cap, 4), "role": h.get("role", "unknown"),
            }
        tgt["capital"] = cap
        tgt["cash_target"] = round(max(0.0, 1 - mv / cap), 4)
    out["note"] = (f"{ASOF} 由 wb_patch_prices_20260914.py 重建：以 data/holdings.json + "
                   f"9/14 收盘价为准。weight = 市值/账户资本，仅作 Guardian 基准，"
                   f"不等于建议配置；DEFCON 下的总仓上限由危机规则另行覆盖。")
    if not dry:
        jdump(DATA / "guardian_targets.json", out)

    # ---------- 4. quotes_cache.json ----------
    qc = {"as_of": "2026-09-14",
          "source": "wb_patch_prices_20260914 (holdings last_price)",
          "prices": {h["ts_code"]: CLOSE.get(h["ts_code"], h["last_price"]) for h in hs}}
    if not dry:
        jdump(DATA / "quotes_cache.json", qc)

    # ---------- 汇报 ----------
    print(f"asof {ASOF} 补丁完成{'（dry-run）' if dry else ''}")
    for acc, label in (("aggressive", "进取"), ("stable", "稳健")):
        sub = dd[acc]
        print(f"  {label}: 资本 {sub['capital']:,.2f} | 市值 {sub['invested']:,.2f} "
              f"| gross {sub['invested_pct']:.2f}% | 现金 {sub['cash']:,.2f}")
    cm = sum(h["cost_price"] * h["shares"] for h in hs)
    lm = sum(CLOSE.get(h["ts_code"], h["last_price"]) * h["shares"] for h in hs)
    print(f"  合计: 成本 {cm:,.2f} | 市值 {lm:,.2f} | 浮盈 {lm-cm:+,.2f} ({(lm/cm-1)*100:+.2f}%)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    main(a.dry_run)
