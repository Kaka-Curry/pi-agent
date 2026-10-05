#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
每日自主进化复盘 · 第十四轮（2026-09-29 盘前补跑）读数脚本
用途：用本地 panel_long（末交易日 20260928，遵循铁律113：禁外部限流实时API）
      重算 9/28 20:37 网页回写后的新持仓结构（进取8+稳健3）分账户主题暴露/单票/gross。
只读：不写任何主链产物。
"""
import json
import os
import sys
import pandas as pd

ROOT = "/Users/kaka/stock 0518/adaptive_factor_search"
os.chdir(ROOT)

# ---------- 1. 面板末交易日 ----------
panel = pd.read_parquet("data/all_a/panel_long.parquet",
                        columns=["ts_code", "date", "close", "ret_1d"])
maxd = panel["date"].max()
snap = panel[panel["date"] == maxd].drop_duplicates("ts_code").set_index("ts_code")
print(f"[面板] 末交易日={maxd}  票数={len(snap)}  全表行={len(panel)}")

# ---------- 2. 权威持仓 ----------
dual = json.load(open("data/dual_account_holdings.json"))

# ---------- 3. 板块映射 ----------
smap = json.load(open("data/sector_map.json"))
_meta = smap.pop("_meta", None)
sec_of = {k: v.get("sector") for k, v in smap.items()}
conf_of = {k: v.get("confidence") for k, v in smap.items()}

# 5 只新持仓未收录 → 按其自身 maintenance 规则应告警并入 UNKNOWN。
# 同时给一个「按业务实质的候选归类」场景（仅提案，不改 sector_map.json）。
PROPOSED = {
    "688337.SH": ("EQUIP", "电子测量仪器(示波器/信号源)——通用设备"),
    "300782.SZ": ("SEMI", "射频前端芯片(RF-SOI/滤波器)——半导体设计"),
    "688120.SH": ("SEMI", "CMP 化学机械抛光设备——半导体设备"),
    "688548.SH": ("SEMI", "电子大宗气体/特种气体——半导体材料"),
    "688795.SH": ("SEMI", "GPU 图形/AI 芯片设计——半导体设计"),
}

rows = []
for acct, label in [("aggressive", "进取"), ("stable", "稳健")]:
    a = dual[acct]
    for h in a["holdings"]:
        code = h["ts_code"]
        px = snap["close"].get(code)
        if px is None or pd.isna(px):
            px = h.get("last_price")
            src = "holdings.last_price"
        else:
            src = "panel_20260928"
        mv = (h["shares"] or 0) * (px or 0)
        sec = sec_of.get(code, "UNKNOWN")
        rows.append(dict(acct=label, code=code, name=h.get("name"), shares=h["shares"],
                         cost=h.get("cost_price"), px=px, px_src=src, mv=mv,
                         sector=sec, conf=conf_of.get(code, "-"),
                         proposed=PROPOSED.get(code, (sec, "已收录"))[0],
                         pnl_pct=h.get("pnl_pct")))

df = pd.DataFrame(rows)
df["cost_basis"] = df["shares"] * df["cost"]

print("\n=== 逐票（市值按本地 panel 20260928 收盘） ===")
for _, r in df.iterrows():
    print(f"{r.acct} {r.code} {r['name']:<6} 股{r.shares:>5.0f} 成本{r.cost:>9.3f} "
          f"收盘{r.px:>9.2f}({r.px_src}) 市值¥{r.mv:>11,.2f} sector={r.sector}")

print("\n=== 文件内聚合字段 vs 现算（自洽性检查） ===")
for acct, label in [("aggressive", "进取"), ("stable", "稳健")]:
    a = dual[acct]
    sub = df[df.acct == label]
    print(f"[{label}] holdings.json: capital=¥{a['capital']:,.2f} invested=¥{a['invested']:,.2f} "
          f"cash=¥{a['cash']:,.2f} cash_pct={a['cash_pct']}")
    print(f"        现算: 成本合计=¥{sub.cost_basis.sum():,.2f}  市值合计=¥{sub.mv.sum():,.2f}")
    print(f"        capital−成本合计 = ¥{a['capital']-sub.cost_basis.sum():,.2f}")

# ---------- 4. 分账户主题暴露（UNKNOWN 单列，两种场景） ----------
print("\n=== 分账户主题暴露 = 主题市值 / 账户资本（capital=成本合计口径） ===")
for acct, label in [("aggressive", "进取"), ("stable", "稳健")]:
    cap = dual[acct]["capital"]
    sub = df[df.acct == label]
    for scen, col in [("现状(UNKNOWN 单列)", "sector"), ("提案归类后", "proposed")]:
        agg = sub.groupby(col)["mv"].sum().sort_values(ascending=False)
        print(f"\n  [{label}] {scen}  资本 ¥{cap:,.2f}")
        for k, v in agg.items():
            flag = "🔴" if v / cap > 0.30 else ("🟡" if v / cap > 0.25 else "✅")
            print(f"      {k:<10} ¥{v:>11,.2f}  {v/cap*100:>6.2f}%  {flag}")

print("\n=== 单票权重（/账户资本），阈值 25% ===")
for acct, label in [("aggressive", "进取"), ("stable", "稳健")]:
    cap = dual[acct]["capital"]
    sub = df[df.acct == label].sort_values("mv", ascending=False)
    for _, r in sub.iterrows():
        pct = r.mv / cap * 100
        flag = "🔴" if pct > 25 else "✅"
        print(f"  [{label}] {r['name']:<6} ¥{r.mv:>11,.2f} {pct:>6.2f}% {flag}")

# ---------- 5. gross ----------
cap_a = dual["aggressive"]["capital"]
cap_s = dual["stable"]["capital"]
mv_a = df[df.acct == "进取"].mv.sum()
mv_s = df[df.acct == "稳健"].mv.sum()
print(f"\n=== gross ===")
print(f"  进取 市值¥{mv_a:,.2f} / 资本¥{cap_a:,.2f} = {mv_a/cap_a*100:.2f}%")
print(f"  稳健 市值¥{mv_s:,.2f} / 资本¥{cap_s:,.2f} = {mv_s/cap_s*100:.2f}%")
print(f"  合计 市值¥{mv_a+mv_s:,.2f} / 资本¥{cap_a+cap_s:,.2f} = {(mv_a+mv_s)/(cap_a+cap_s)*100:.2f}%")
print(f"  合计 成本¥{df.cost_basis.sum():,.2f}")

# ---------- 6. 全市场广度（panel 口径，参考） ----------
mkt = panel[panel["date"] == maxd]
print(f"\n=== 全市场 {maxd} 广度（panel {len(mkt)} 只） ===")
print(f"  均值 {mkt.ret_1d.mean()*100:.2f}%  中位 {mkt.ret_1d.median()*100:.2f}%  "
      f"上涨占比 {(mkt.ret_1d > 0).mean()*100:.1f}%")

# ---------- 7. 未收录映射清单 ----------
miss = df[df.sector == "UNKNOWN"][["acct", "code", "name", "mv"]]
print(f"\n=== sector_map.json 未收录（{len(miss)} 只，市值合计 ¥{miss.mv.sum():,.2f}） ===")
for _, r in miss.iterrows():
    print(f"  {r.acct} {r.code} {r['name']} ¥{r.mv:,.2f}  建议 {PROPOSED[r.code][0]} · {PROPOSED[r.code][1]}")

df.to_csv("/tmp/_sir14_holdings.csv", index=False)
print("\n[done] 明细已存 /tmp/_sir14_holdings.csv")
