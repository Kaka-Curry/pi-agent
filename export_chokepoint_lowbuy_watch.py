# -*- coding: utf-8 -*-
"""
导出 Chokepoint 卡点核心「低位买点」观察表（补中文名）。
输入: output/dsh_chokepoint_core_lowbuy.csv  (109 只卡点核心)
输出: output/dsh_chokepoint_lowbuy_watch_29.csv / .md
规则: buy_low_signal == 1  (52w回撤<-25% & 低于年线 & PE历史分位<0.5)
中文名来源: output/serenity_v13.json -> universe/panel 兜底
"""
from __future__ import annotations
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"

core = pd.read_csv(OUT / "dsh_chokepoint_core_lowbuy.csv")
low = core[core["buy_low_signal"] == 1].copy()

# ---- 中文名映射 ----
name_map: dict[str, str] = {}

# 1) serenity_v13.json  (stocks: [{code/ts_code, name, ...}])
ser = OUT / "serenity_v13.json"
if ser.exists():
    try:
        js = json.loads(ser.read_text(encoding="utf-8"))
        for s in js.get("stocks", []):
            code = s.get("code") or s.get("ts_code")
            nm = s.get("name")
            if code and nm:
                name_map[str(code)] = nm
    except Exception as e:
        print("serenity_v13 读取失败:", e)

# 2) panel_long.parquet 兜底
try:
    panel = pd.read_parquet(ROOT / "data/all_a/panel_long.parquet")
    if "name" in panel.columns:
        pm = panel.dropna(subset=["name"]).drop_duplicates("ts_code").set_index("ts_code")["name"].to_dict()
        for k, v in pm.items():
            name_map.setdefault(str(k), v)
except Exception as e:
    print("panel 读取失败:", e)

low["name"] = low["ts_code"].astype(str).map(lambda c: name_map.get(c, ""))

# 未取到的名字，打印出来便于人工补
miss = low[low["name"] == ""]["ts_code"].tolist()
if miss:
    print("[WARN] 缺中文名:", miss)

# 中文列名 + 排序（SerS 降序，其次 model_score 降序）
cn = {
    "ts_code": "代码", "name": "名称", "cp_SerS": "卡点分SerS", "cp_role": "卡点角色",
    "drawdown252": "52周回撤", "ma250_dist": "距年线", "pe_pct_hist": "PE历史分位",
    "pb_pct_hist": "PB历史分位", "flow_intensity": "资金流强度",
    "composite": "复合分", "model_score": "模型分", "buy_low_signal": "低位买点",
}
low = low.sort_values(["cp_SerS", "model_score"], ascending=False).reset_index(drop=True)
watch = low[["ts_code", "name", "cp_SerS", "cp_role", "drawdown252", "ma250_dist",
             "pe_pct_hist", "pb_pct_hist", "flow_intensity", "composite", "model_score"]]
watch_cn = watch.rename(columns=cn)
watch_cn.to_csv(OUT / "dsh_chokepoint_lowbuy_watch_29.csv", index=False, encoding="utf-8-sig")

# ---- Markdown 观察表 ----
lines = []
lines.append("# Chokepoint 卡点核心 · 低位买点观察表（29 只）\n")
lines.append(f"> 数据源：通达信 · 截面日 2026-09-11（T-1 收盘因子状态，非实时价）\n")
lines.append("> 规则：52周回撤 < -25% 且 收盘 < 250日年线 且 PE历史分位 < 0.5\n")
lines.append("> 用途：Serenity Chokepoint Theory「找卡点 → 低点买入 → 长期持有」观察池；audit-only，不自动写回主链\n")
lines.append(f"| # | 代码 | 名称 | 卡点分 | 角色 | 52周回撤 | 距年线 | PE分位 | 资金流强度 | 模型分 |")
lines.append("|---|------|------|-------:|:--:|-------:|------:|------:|------:|------:|")
for i, r in enumerate(watch.itertuples(), 1):
    lines.append(
        f"| {i} | {r.ts_code} | {r.name} | {r.cp_SerS:.0f} | {r.cp_role} | "
        f"{r.drawdown252*100:+.1f}% | {r.ma250_dist*100:+.1f}% | {r.pe_pct_hist:.2f} | "
        f"{r.flow_intensity*100:+.1f}% | {r.model_score:+.3f} |"
    )
(OUT / "dsh_chokepoint_lowbuy_watch_29.md").write_text("\n".join(lines), encoding="utf-8")

print(f"OK: 低位买点 {len(watch)} 只 -> dsh_chokepoint_lowbuy_watch_29.csv/.md")
print(watch_cn[["代码", "名称", "卡点分SerS"]].to_string(index=False))
