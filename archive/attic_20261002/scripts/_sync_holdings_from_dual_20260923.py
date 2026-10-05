#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受控同步：以 dual_account_holdings.json 为准，重建 data/holdings.json。
写前备份；只搬 ts_code/cost_price/shares/role/account，last_price 由 refresh_prices 后续填充。
冠昊生物 300238 不在 technicals 覆盖 → last_price 暂置成本价为中性占位并标记。
"""
import json, shutil
from pathlib import Path
ROOT = Path(__file__).resolve().parent
HOLDINGS = ROOT / "data" / "holdings.json"
DUAL = ROOT / "data" / "dual_account_holdings.json"

dual = json.loads(DUAL.read_text(encoding="utf-8"))
covered = set()
with open(ROOT/"output/technicals/technicals_20260923.csv", encoding="utf-8-sig") as f:
    import csv
    for row in csv.DictReader(f):
        covered.add(row.get("ts_code") or row.get("code"))

out = []
for acc in ("aggressive", "stable"):
    for h in (dual.get(acc) or {}).get("holdings") or []:
        code = h["ts_code"]
        lp = h.get("last_price")
        if lp is None:
            lp = h["cost_price"]  # 中性占位（冠昊生物等无覆盖）
        entry = {
            "ts_code": code,
            "name": h.get("name"),
            "cost_price": h["cost_price"],
            "shares": int(h["shares"]),
            "role": h.get("role", "unknown"),
            "account": acc,
            "last_price": round(float(lp), 3),
        }
        if code not in covered:
            entry["_price_unavailable_technicals"] = True
        out.append(entry)

# 备份
shutil.copy(HOLDINGS, HOLDINGS.with_suffix(".json.bak_20260923_pre_dual_sync"))
HOLDINGS.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
agg = [x for x in out if x["account"] == "aggressive"]
sta = [x for x in out if x["account"] == "stable"]
print(f"✓ holdings.json 已按 dual 重建（备份 .bak_20260923_pre_dual_sync）")
print(f"  进取 {len(agg)} 只 / 稳健 {len(sta)} 只")
print(f"  价不可得（不在 technicals）: {[x['ts_code'] for x in out if x.get('_price_unavailable_technicals')]}")
