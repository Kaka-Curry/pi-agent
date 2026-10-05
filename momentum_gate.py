#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
momentum_gate.py — §24.4 规则1「动量追高禁令」的可执行闸门
==============================================================================
实证依据（§167 `factor_tradeable_frontier.py`，真·全A 5733只/56月末）：
  20日动量最高档 D10 纯多头净超额在**全部 5 个流动性域**都显著为负，
  且门槛越高惩罚越重：无门槛 −24.1%(t−2.3) → ≥30亿 **−31.3%(t−3.0)**。
  60/120日动量在 ≥10亿 / ≥30亿 域同向显著负。

因此本闸门做一件事：
  把每只持仓的动量放回**它自己所属的流动性域**里算分位，
  若落在 D10（前10%）→ 触发『减仓/移动止盈候选』；D9（80~90%）→ 警戒。

为什么必须按"自己的流动性域"比较：
  §167 的负超额是在各自门槛内测出来的。拿一只 30亿成交额的大票去和
  全市场（含微盘）比动量分位，会低估它的拥挤程度——大票域的动量惩罚最重。

严格边界（§21）：
  - 本闸门只输出『减仓/止盈候选』，**不输出买入信号**。动量低 ≠ 该买
    （§167 里动量低档并无显著正超额，rev/illiq 全部不显著）。
  - 触发不等于立即卖出，须与 §19.3 再平衡纪律、禁新开窗口、战略
    conviction(§23) 一起裁决。这是**风险提示层**，不是交易指令。
  - 重要：禁新开只禁"新开/加仓"，本就允许"守/清/减"（daily_recap 492
    行）。本闸门输出正是"减仓/移动止盈候选"，**在禁新开窗口内完全可执行，
    不等 8/18**。须等 8/18 解除的仅是 §19.3 再平衡里的"加仓"腿。

输出：
  data/momentum_gate.json
  output/recap/momentum_gate_{date}.md
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from data_hygiene import clean_ret_matrix

ROOT = Path(__file__).resolve().parent
RET = ROOT / "data" / "all_a" / "ret_matrix.parquet"
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
HOLDINGS = ROOT / "data" / "holdings.json"
OUT_JSON = ROOT / "data" / "momentum_gate.json"
OUT_MD_DIR = ROOT / "output" / "recap"

# 与 §167 完全一致的流动性域定义（千元）
FLOORS = [(300_000, "≥30亿"), (100_000, "≥10亿"), (50_000, "≥5亿"),
          (20_000, "≥2亿"), (0, "无门槛")]
# §167 实测：各周期动量 D10 的净超额年化与 t 值（分层真实成本后）。
# 只登记 |t|>=2 即"该域内显著为负"的组合 —— 不显著的域不构成约束，不得据此减仓。
#   mom_20d  : 全 5 域显著（门槛越高惩罚越重）
#   mom_60d  : 仅 ≥10亿 / ≥30亿 显著（低门槛域 t≈−1.9 未过线）
#   mom_120d : 仅 ≥30亿 显著
MOM_EVIDENCE: dict[int, dict[str, tuple[float, float]]] = {
    20: {"≥30亿": (-0.313, -2.98), "≥10亿": (-0.240, -2.44), "≥5亿": (-0.234, -2.31),
         "≥2亿": (-0.236, -2.28), "无门槛": (-0.241, -2.30)},
    60: {"≥30亿": (-0.295, -2.74), "≥10亿": (-0.226, -2.06)},
    120: {"≥30亿": (-0.233, -2.15)},
}
HORIZONS = (20, 60, 120)
TRIGGER_PCT = 0.90    # D10 → 触发
WARN_PCT = 0.80       # D9  → 警戒
MIN_PEERS = 200


def liquidity_domain(amount_kyuan: float) -> str:
    for floor, label in FLOORS:
        if amount_kyuan >= floor:
            return label
    return "无门槛"


def domain_floor(label: str) -> float:
    return {lab: fl for fl, lab in FLOORS}[label]


def main() -> None:
    print("=== §24.4 动量追高禁令闸门 ===")
    ret = clean_ret_matrix(pd.read_parquet(RET).sort_index())
    last = ret.index[-1]
    logret = np.log1p(ret)

    mom = {}
    for n in (20, 60, 120):
        mom[n] = np.expm1(logret.tail(n).sum(min_count=max(5, n // 2)))

    panel = pd.read_parquet(PANEL, columns=["ts_code", "date", "amount", "total_mv"])
    snap = panel[panel["date"] == last].set_index("ts_code")
    if snap.empty:
        raise SystemExit(f"面板缺少 {last} 快照，请先跑 fetch_all_a_tushare.py update")

    holdings = json.loads(HOLDINGS.read_text())
    # 真实风险 = 权重 × 拥挤度。只按拥挤度排序会把 2.9% 的小仓位排在 18.5% 前面，
    # 减 40% 只有 5200 元、手续费吃掉意义。故必须带权重。
    tot_mv = sum(float(h["shares"]) * float(h["last_price"]) for h in holdings) or 1.0
    print(f"数据日期 {last} | 宇宙 {ret.shape[1]}只 | 持仓 {len(holdings)}只 | "
          f"合计市值 {tot_mv/1e4:.1f}万\n")

    rows, n_trigger, n_warn = [], 0, 0
    for h in holdings:
        code = h["ts_code"]
        amt = float(snap["amount"].get(code, np.nan)) if code in snap.index else np.nan
        if not np.isfinite(amt):
            rows.append({"ts_code": code, "name": h.get("name"),
                         "status": "NO_DATA",
                         "note": "面板无该股当日成交额，无法定域"})
            continue
        dom = liquidity_domain(amt)
        floor = domain_floor(dom)
        peers = snap.index[(snap["amount"] >= floor) & snap["amount"].notna()]

        mv = float(h["shares"]) * float(h["last_price"])
        r = {"ts_code": code, "name": h.get("name"), "role": h.get("role"),
             "pnl_pct": h.get("pnl_pct"),
             "mv_wan": round(mv / 1e4, 2), "weight": round(mv / tot_mv, 4),
             "amount_yi": round(amt / 1e5, 2),      # 千元→亿元
             "domain": dom, "peers": int(len(peers))}

        pcts = {}
        for n in (20, 60, 120):
            s = mom[n].reindex(peers).dropna()
            if len(s) < MIN_PEERS or code not in s.index:
                pcts[f"mom_{n}d_pct"] = None
                pcts[f"mom_{n}d"] = None
                continue
            pcts[f"mom_{n}d"] = round(float(s[code]), 4)
            pcts[f"mom_{n}d_pct"] = round(float((s < s[code]).mean()), 3)
        r.update(pcts)

        # 逐周期判定：只在"该周期 × 该流动性域"实证显著为负时才构成约束
        hits, warns = [], []
        for n in HORIZONS:
            ev = MOM_EVIDENCE.get(n, {}).get(dom)
            if ev is None:
                continue                      # 该域该周期不显著 → 不构成约束
            p = r.get(f"mom_{n}d_pct")
            if p is None:
                continue
            if p >= TRIGGER_PCT:
                hits.append((n, p, ev))
            elif p >= WARN_PCT:
                warns.append((n, p))

        if all(r.get(f"mom_{n}d_pct") is None for n in HORIZONS):
            r["status"] = "NO_DATA"
        elif hits:
            hits.sort(key=lambda x: x[2][0])   # 最负的实证排前
            r["status"] = "TRIGGER"
            r["triggered_horizons"] = [f"{n}d({p:.0%})" for n, p, _ in hits]
            r["evidence"] = " ; ".join(
                f"{dom}域 mom_{n}d D10 实测净超额 {ev[0]:+.1%}/年 (t={ev[1]})"
                for n, _, ev in hits)
            r["action"] = "减仓/移动止盈候选（禁止以此为加仓理由）"
            n_trigger += 1
        elif warns:
            r["status"] = "WARN"
            r["warn_horizons"] = [f"{n}d({p:.0%})" for n, p in warns]
            r["action"] = "接近 D10，禁止加仓，设移动止盈"
            n_warn += 1
        else:
            r["status"] = "OK"
            r["action"] = "动量未拥挤（≠买入信号）"
        rows.append(r)

    # 真实风险排序 = 权重 × 拥挤度。
    # 拥挤度分：TRIGGER 1.0 + 每多命中一周期 +0.25；WARN 0.5；OK 0。
    # 不再按"命中周期数"单独排序——那会把 2.9% 三周期全中的小仓位排到
    # 18.5% 单周期触发的最大持仓之前，减仓建议因此完全失真（2026-08-15 实错）。
    for x in rows:
        n_hit = len(x.get("triggered_horizons") or [])
        if x["status"] == "TRIGGER":
            crowd = 1.0 + 0.25 * max(0, n_hit - 1)
        elif x["status"] == "WARN":
            crowd = 0.5
        else:
            crowd = 0.0
        x["crowd_score"] = round(crowd, 2)
        x["risk_score"] = round((x.get("weight") or 0.0) * crowd * 100, 2)

    rows.sort(key=lambda x: (x["status"] == "NO_DATA", -x["risk_score"]))

    icon = {"TRIGGER": "🔴", "WARN": "🟡", "OK": "🟢", "NO_DATA": "⚪"}
    for r in rows:
        if r["status"] == "NO_DATA":
            print(f"  ⚪ {r.get('name') or r['ts_code']:8s} {r['ts_code']:10s} 无数据")
            continue
        pc = " ".join(
            f"{n}d {r[f'mom_{n}d_pct']:.0%}" for n in HORIZONS
            if r.get(f"mom_{n}d_pct") is not None)
        flag = ""
        if r.get("triggered_horizons"):
            flag = f" ←触发 {','.join(r['triggered_horizons'])}"
        elif r.get("warn_horizons"):
            flag = f" ←警戒 {','.join(r['warn_horizons'])}"
        print(f"  {icon[r['status']]} {r['name']:8s} {r['ts_code']:10s} "
              f"权重{r['weight']*100:5.1f}% 风险分{r['risk_score']:5.1f} "
              f"{r['domain']:>6s}({r['peers']:4d}只) 分位[{pc}]{flag}")
        print(f"       → {r['action']}")
        if r.get("evidence"):
            print(f"       实证: {r['evidence']}")

    print(f"\n汇总: TRIGGER {n_trigger} / WARN {n_warn} / 共 {len(holdings)} 只持仓")
    top = [x for x in rows if x.get("risk_score", 0) > 0][:3]
    if top:
        print("→ 减仓优先级（权重×拥挤度，非只看拥挤度）: "
              + " > ".join(f"{x['name']}({x['risk_score']:.1f})" for x in top))
        print("→ 候选须并入再平衡裁决（非立即卖出指令）；小仓位即使三周期全中也不优先减")

    today = date.today().isoformat()
    payload = {
        "generated_at": today, "data_date": last,
        "universe_size": int(ret.shape[1]),
        "rule": "§24.4-1 动量追高禁令",
        "evidence_source": "§167 factor_tradeable_frontier.py (真·全A 5733只/56月末)",
        "thresholds": {"trigger_pct": TRIGGER_PCT, "warn_pct": WARN_PCT},
        "mom_d10_evidence": {f"mom_{n}d": {dom: {"excess_ann": v[0], "t": v[1]}
                                          for dom, v in doms.items()}
                             for n, doms in MOM_EVIDENCE.items()},
        "evidence_note": ("只登记 |t|>=2 的(周期,流动性域)组合；不显著的域不构成约束。"
                          "mom_20d 全5域显著 / mom_60d 仅≥10亿·≥30亿 / mom_120d 仅≥30亿"),
        "boundary": ("只输出减仓/止盈候选，不输出买入信号；减仓在禁新开窗口内可执行"
                     "（禁新开只禁新开/加仓，不禁守/清/减）；须等禁新开解除的仅§19.3加仓腿"),
        "summary": {"trigger": n_trigger, "warn": n_warn, "total": len(holdings)},
        "holdings": rows,
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\n→ {OUT_JSON}")

    md = [f"# 动量追高禁令闸门 — {today}（数据日 {last}）", "",
          f"- 规则：§24.4-1 | 实证：§167 真·全A {ret.shape[1]}只 / 56月末",
          f"- 判定：持仓动量在**自身流动性域**内分位 ≥90%(D10) → 🔴TRIGGER；"
          f"≥80% → 🟡WARN",
          "- 边界：**只提示减仓/止盈，不产生买入信号**；减仓在禁新开窗口内可执行"
          "（禁新开只禁新开/加仓，不禁守/清/减）；须等禁新开解除的仅 §19.3 加仓腿", "",
          f"## 汇总：🔴{n_trigger} / 🟡{n_warn} / 共 {len(holdings)} 只", "",
          "> **按真实风险（权重×拥挤度）降序**，非只按拥挤度——2.9% 仓位即使三周期"
          "全中，减 40% 也仅数千元，手续费吃掉意义。", "",
          "| # | 状态 | 标的 | 权重 | 风险分 | 流动性域 | 同域数 | 20日分位 | "
          "60日分位 | 120日分位 | 命中周期 | 盈亏 | 处置 |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        if r["status"] == "NO_DATA":
            md.append(f"| {i} | ⚪ | {r.get('name') or '-'} | - | - | - | - "
                      f"| - | - | - | 面板无数据 |")
            continue
        p20 = r.get("mom_20d_pct")
        p60 = r.get("mom_60d_pct")
        p120 = r.get("mom_120d_pct")
        pnl = r.get("pnl_pct")
        # 只加粗**命中的那个周期**：否则会出现"20日/60日都 <90% 却标 🔴"读不通
        # （命中 120 日分位时表格也没有该列可看）。触发周期列同理由。
        _hits = r.get("triggered_horizons") or r.get("warn_horizons") or []
        _hitd = {s.split("d(")[0] for s in _hits}

        def _f(p, n):
            if p is None:
                return "-"
            return f"**{p:.0%}**" if str(n) in _hitd else f"{p:.0%}"

        c_p20, c_p60, c_p120 = _f(p20, 20), _f(p60, 60), _f(p120, 120)
        c_pnl = "-" if pnl is None else f"{pnl:+.1f}%"
        if r["status"] == "TRIGGER":
            c_hit = "🔴 " + ", ".join(r.get("triggered_horizons") or [])
        elif r["status"] == "WARN":
            c_hit = "🟡 " + ", ".join(r.get("warn_horizons") or [])
        else:
            c_hit = "—"
        md.append(
            f"| {i} | {icon[r['status']]} | {r['name']} | {r['weight']*100:.1f}% "
            f"| **{r['risk_score']:.1f}** | {r['domain']} "
            f"| {r['peers']} | {c_p20} | {c_p60} | {c_p120} | {c_hit} | {c_pnl} "
            f"| {r['action']} |")
    trg = [r for r in rows if r["status"] == "TRIGGER"]
    if trg:
        md += ["", "## 🔴 触发项实证依据", ""]
        for r in trg:
            _p = " / ".join(f"{n}d {r.get(f'mom_{n}d_pct'):.0%}" for n in HORIZONS
                            if r.get(f"mom_{n}d_pct") is not None)
            md.append(f"- **{r['name']}（{r['ts_code']}）**：{r['domain']}域（同域 "
                      f"{r['peers']} 只）**命中 {' , '.join(r.get('triggered_horizons') or [])}**"
                      f"（20/60/120 日分位 = {_p}）。{r['evidence']} → {r['action']}")
        wn = [r for r in rows if r["status"] == "WARN"]
        if wn:
            md += ["", "## 🟡 警戒项", ""]
            for r in wn:
                _p = " / ".join(f"{n}d {r.get(f'mom_{n}d_pct'):.0%}" for n in HORIZONS
                                if r.get(f"mom_{n}d_pct") is not None)
                md.append(f"- **{r['name']}（{r['ts_code']}）**：命中 "
                          f"{' , '.join(r.get('warn_horizons') or [])}"
                          f"（20/60/120 日分位 = {_p}）→ {r['action']}")
    md += ["", "> 动量低 ≠ 该买：§167 显示动量低档并无显著正超额，"
           "反转/非流动性因子全域不显著。本闸门是单向风险提示层。"]
    OUT_MD_DIR.mkdir(parents=True, exist_ok=True)
    p = OUT_MD_DIR / f"momentum_gate_{today}.md"
    p.write_text("\n".join(md))
    print(f"→ {p}")


if __name__ == "__main__":
    main()
