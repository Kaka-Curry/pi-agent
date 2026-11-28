#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
双账户执行流水线（SELECTION_ENGINE v1.4）

接：market_gate / position_layer / stability_check / serenity_v13
+ 手数闸 / 4席 / 持有宽 / ABC三表 / aggressive_locked_ABCD
+ 执行时段：尾盘优先（data/execution_prefs.json）
+ 防守硬闸门 defense_hard_gates（Guardian/择时/gate → 禁新建/禁摊平/权益顶）

用法：
  python3 pipeline_dual_account_v13.py
  python3 pipeline_dual_account_v13.py 2026-07-24

Called by: agent / shell. Reads data/dual_account_holdings.json.
Writes: output/guardian/aggressive_locked_ABCD_v1.json
        output/guardian/dual_pipeline_abc_YYYYMMDD.json
        output/guardian/dual_account_share_orders_*.json

执行窗口默认 14:30–14:50；灾难止损可盘中。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"
EXEC_PREFS_PATH = ROOT / "data" / "execution_prefs.json"
OUT_DIR = ROOT / "output" / "guardian"
FACTORS = ROOT / "data" / "input_data_with_factors.csv"

NON_AI = {"300274.SZ", "002407.SZ", "300769.SZ", "002384.SZ", "002240.SZ"}
EXPENSIVE = {"002371.SZ", "688072.SH", "688012.SH", "688808.SH", "688037.SH", "688082.SH"}
EXCLUDE_KW = ("光伏", "锂电", "锂矿", "正极", "钠电", "医药", "减肥", "GLP", "白酒", "银行", "保险", "地产")
LOT_NEW = 0.20
LOT_EXP = 0.15
MAX_SEATS = 4


def lot_size(code: str) -> int:
    return 200 if code.startswith("688") else 100


def load_holdings() -> dict:
    return json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))


def load_execution_prefs() -> dict:
    if EXEC_PREFS_PATH.exists():
        return json.loads(EXEC_PREFS_PATH.read_text(encoding="utf-8"))
    return {
        "label": "尾盘优先",
        "execute_hhmm_lo": "14:30",
        "execute_hhmm_hi": "14:50",
        "rules": ["常规买卖尾盘执行；灾难止损可盘中"],
    }


def latest_prices(as_of: str) -> dict[str, float]:
    df = pd.read_csv(
        FACTORS,
        usecols=["trade_date", "ts_code", "close"],
    )
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    ts = pd.to_datetime(as_of)
    sub = df[df["trade_date"] == ts]
    if sub.empty:
        sub = df[df["trade_date"] <= ts].sort_values("trade_date").groupby("ts_code").tail(1)
    return {r.ts_code: float(r.close) for r in sub.itertuples() if pd.notna(r.close)}


def is_expensive(code: str, tags: str) -> bool:
    if code in EXPENSIVE:
        return True
    return any(k in (tags or "") for k in ("刻蚀", "薄膜", "半导体设备", "拓荆", "中微", "华创", "清洗"))


def hard_exit(code: str, name: str, tags: str, r10, a60) -> tuple[bool, str]:
    """候选硬退出；卖出前须再过 rebound_hold（企稳反弹→持股待涨可覆盖）。"""
    if code in NON_AI:
        return True, "非算力主线"
    blob = (tags or "") + (name or "")
    if any(k in blob for k in EXCLUDE_KW):
        return True, "主题剔除"
    if r10 is not None and r10 < -0.20 and not a60:
        return True, "r10<-20%且失MA60"
    return False, ""


def run(as_of: str | None = None) -> dict[str, Any]:
    import market_gate
    import position_layer
    import stability_check
    import serenity_v13

    gate = market_gate.detect_gate(as_of)
    market_gate.save_gate_status(gate)
    pos = position_layer.compute_position_layer(as_of)
    stab = stability_check.check_stability(as_of)
    ser = serenity_v13.compute_serenity_v13(as_of)
    try:
        import turtle_sentiment_v13 as ts13

        turtle_pack = ts13.compute(as_of or gate.trade_date)
    except Exception:
        turtle_pack = {}
    try:
        import earnings_calendar_v13 as earn_cal

        earn_pack = earn_cal.compute(as_of or gate.trade_date)
    except Exception as e:
        earn_pack = {
            "evidence_ok": False,
            "note": f"财报日历证据不足|{e}",
            "ban_new": {},
            "tighten": {},
            "upcoming": [],
        }
    try:
        import regime_tech_v13 as reg_tech

        tech_regime_pack = reg_tech.compute(as_of or gate.trade_date)
    except Exception as e:
        tech_regime_pack = {
            "regime": "range",
            "note": f"tech_regime软层不可用|{e}",
            "counts": {},
            "by_code": {},
            "soft_boost_top": [],
            "phase": "soft_audit_v1",
        }

    as_of_s = gate.trade_date
    px = latest_prices(as_of_s)
    holds = load_holdings()
    cap = float(holds["aggressive"]["capital"])
    agg = holds["aggressive"]["holdings"]

    pos_map = {s["code"]: s for s in pos["stocks"]}
    ser_map = {s["code"]: s for s in ser["stocks"]}
    stab_map = stab["stocks"]

    fac = pd.read_csv(
        FACTORS,
        usecols=["trade_date", "ts_code", "close", "ma20", "ma60", "ret_10d"],
    )
    fac["trade_date"] = pd.to_datetime(fac["trade_date"])
    day = fac[fac["trade_date"] == pd.to_datetime(as_of_s)]
    fmap = {r.ts_code: r for r in day.itertuples()}

    enriched = []
    for h in agg:
        code = h["ts_code"]
        p = pos_map.get(code, {})
        s = ser_map.get(code, {})
        st = stab_map.get(code, {})
        price = px.get(code)
        tags = ""
        try:
            from universe import format_theme_tags

            tags = format_theme_tags(code) or ""
        except Exception:
            tags = ""
        fr = fmap.get(code)
        a20 = a60 = False
        r10 = None
        if fr is not None:
            a20 = bool(fr.close > fr.ma20) if pd.notna(fr.ma20) else False
            a60 = bool(fr.close > fr.ma60) if pd.notna(fr.ma60) else False
            r10 = float(fr.ret_10d) if pd.notna(getattr(fr, "ret_10d", None)) else None
        enriched.append(
            {
                **h,
                "price": price,
                "name": h.get("name") or p.get("name") or s.get("name") or code,
                "tier": p.get("position_tier", "数据不足"),
                "struct": bool(p.get("structure_pass")),
                "mainline": bool(p.get("mainline_pass")),
                "SerS": s.get("SerS", 0),
                "role_ser": s.get("role", "观察"),
                "stability": st.get("stability", "数据不足") if isinstance(st, dict) else "数据不足",
                "tags": tags,
                "lot_pct": (lot_size(code) * price / cap * 100) if price else None,
                "expensive": is_expensive(code, tags),
                "a20": a20,
                "a60": a60,
                "r10": r10,
            }
        )

    # 持股待涨：硬退出前检测企稳反弹 / 次日强势迹象（用户：不因非主线一刀切卖掉反弹票）
    import rebound_hold_v13 as rebound_hold

    rh_map = rebound_hold.evaluate_many(
        [e["ts_code"] for e in enriched],
        as_of_s,
        stability_map=stab_map if isinstance(stab_map, dict) else {},
    )
    rebound_hold.save_diag(
        as_of_s,
        {
            "asof": as_of_s,
            "rule": "score>=5 → 持股待涨，覆盖非主线/主题/r10硬退出",
            "stocks": rh_map,
        },
    )

    sells = []
    seat_cands = []
    hold_rebounds = []
    for e in enriched:
        hx, hr = hard_exit(e["ts_code"], e["name"], e["tags"], e.get("r10"), e.get("a60"))
        rh = rh_map.get(e["ts_code"]) or {}
        e["rebound_hold"] = bool(rh.get("hold"))
        e["rebound_hits"] = rh.get("hits") or []
        e["rebound_score"] = rh.get("score")
        if hx and e["rebound_hold"]:
            # 覆盖硬退出 → 持股待涨（仍可占席；排序略低于正式 A）
            e["hard_exit_deferred"] = hr
            e["pass_A"] = True
            e["why"] = f"持股待涨·覆盖硬退出({hr})|{'/'.join(e['rebound_hits'][:3])}"
            e["via_rebound"] = True
            seat_cands.append(e)
            hold_rebounds.append(
                {
                    "code": e["ts_code"],
                    "name": e["name"],
                    "deferred": hr,
                    "hits": e["rebound_hits"],
                    "score": e["rebound_score"],
                    "action": "持股待涨",
                }
            )
            continue
        if hx:
            sells.append(
                {
                    "code": e["ts_code"],
                    "name": e["name"],
                    "reason": f"硬退出:{hr}",
                    "color": "sell",
                    "rebound_checked": True,
                    "rebound_score": rh.get("score"),
                    "rebound_hits": rh.get("hits") or [],
                }
            )
            continue
        if e["ts_code"] == "000938.SZ":
            # 紫光高位减仓：若持股待涨则只减到目标，不因反弹改口清仓逻辑
            sells.append(
                {
                    "code": e["ts_code"],
                    "name": e["name"],
                    "reason": "高位≤5%，卖至剩余400，不占4席",
                    "shares_keep": 400,
                    "color": "sell",
                }
            )
            continue
        pass_a = False
        why = ""
        if e["tier"] == "低":
            pass_a = e["stability"] in ("强企稳", "企稳") and e["SerS"] >= 5
            why = "低位+企稳" if pass_a else f"低位企稳不足({e['stability']})"
        elif e["tier"] == "中":
            pass_a = (e["struct"] or e.get("a60")) and e["SerS"] >= 5
            why = "中位双过/站MA60" if pass_a else "中位结构未过"
        elif e["tier"] == "高":
            pass_a = e.get("a20") and e.get("a60") and e["SerS"] >= 5
            why = "高位趋势" if pass_a else "高位不足"
        else:
            why = "位置数据不足"
        # 已占席且出现持股待涨：即使 A 差一点也优先留（持有宽+反弹）
        if e["rebound_hold"] and not pass_a:
            pass_a = True
            why = f"持股待涨|{why}|{'/'.join(e['rebound_hits'][:3])}"
            e["via_rebound"] = True
        e["pass_A"] = pass_a
        e["why"] = why
        seat_cands.append(e)

    # 席位：正式 A / 持股待涨优先于无信号；软换出时最后才踢持股待涨票
    seat_cands.sort(
        key=lambda x: (
            x["pass_A"],
            not x.get("via_rebound"),  # 同等条件下主线 A 略优先
            bool(x.get("rebound_hold")),
            x["role_ser"] == "核心",
            x["SerS"],
            int(x.get("rebound_score") or 0),
        ),
        reverse=True,
    )
    kept = seat_cands[:MAX_SEATS]
    soft_drop = seat_cands[MAX_SEATS:]
    for d in soft_drop:
        if d.get("rebound_hold"):
            # 席位满但仍有反弹迹象：不自动卖，标黄灯观察（用户可手增席）
            hold_rebounds.append(
                {
                    "code": d["ts_code"],
                    "name": d["name"],
                    "deferred": "席位溢出",
                    "hits": d.get("rebound_hits") or [],
                    "score": d.get("rebound_score"),
                    "action": "持股待涨·席位溢出不自动卖",
                }
            )
            kept.append(d)  # 临时扩席，宁扩不卖反弹
            continue
        sells.append(
            {
                "code": d["ts_code"],
                "name": d["name"],
                "reason": f"席位溢出·本周软换出|{d['why']}",
                "color": "sell",
            }
        )
    # 若因反弹扩席，去重 kept
    _seen = set()
    kept2 = []
    for k in kept:
        if k["ts_code"] in _seen:
            continue
        _seen.add(k["ts_code"])
        kept2.append(k)
    kept = kept2

    a_table = []
    b_table = []
    for s in ser["stocks"]:
        code = s["code"]
        p = pos_map.get(code, {})
        st = stab_map.get(code, {}) if isinstance(stab_map.get(code), dict) else {}
        price = px.get(code)
        if price is None:
            continue
        tags = ""
        try:
            from universe import format_theme_tags

            tags = format_theme_tags(code) or ""
        except Exception:
            pass
        if code in NON_AI or any(k in ((tags or "") + s.get("name", "")) for k in EXCLUDE_KW):
            continue
        lot_pct = lot_size(code) * price / cap
        exp = is_expensive(code, tags)
        max_lot = LOT_EXP if exp else LOT_NEW
        gates = []
        if gate.gate_mode in ("全局阻断", "防御"):
            gates.append(f"闸门={gate.gate_mode}")
        if lot_pct > max_lot:
            cap_need = lot_size(code) * price / max_lot
            gates.append(f"手数闸:一手{lot_pct*100:.1f}%>{max_lot*100:.0f}%→需≥{cap_need/10000:.1f}万")
        tier = p.get("position_tier", "数据不足")
        struct = bool(p.get("structure_pass"))
        mainline = bool(p.get("mainline_pass"))
        stab_s = st.get("stability", "数据不足")
        ser_s = s.get("SerS", 0)
        role = s.get("role", "观察")
        counter = ser_s >= 8 and s.get("S1", 0) >= 1 and s.get("S2", 0) >= 1 and s.get("S4", 0) >= 1
        fr = fmap.get(code)
        soft_mid = fr is not None and pd.notna(fr.ma60) and fr.close > fr.ma60 and ser_s >= 5
        if tier == "高":
            gates.append("位置=高")
        if tier == "中" and not struct and not soft_mid:
            gates.append("结构不通过")
        if tier == "低" and stab_s not in ("强企稳", "企稳"):
            gates.append(f"企稳={stab_s}")
        if not mainline and not counter:
            gates.append("主线不通过")
        if role == "观察":
            gates.append(f"Serenity观察(SerS={ser_s})")
        # §7.1 财报黑名单：禁止新建进 A；收紧也进 B
        try:
            import earnings_calendar_v13 as earn_cal

            eg = earn_cal.status_for(code, earn_pack)
        except Exception:
            eg = {"gate": None, "ban_new": False}
        if eg.get("ban_new") or eg.get("gate") == "财报日历证据不足":
            if eg.get("ban_new"):
                gates.append(eg["gate"])
            elif not earn_pack.get("evidence_ok"):
                # 证据不足不阻断全池，仅在 summary 标注；已知当周事件才从严
                pass
        elif eg.get("tighten"):
            gates.append(eg["gate"])
        # 环境切换指标组（软层）：只标注字段，不改 gates / 不拦截 new_buys
        try:
            import regime_tech_v13 as reg_tech

            tg = reg_tech.status_for(code, tech_regime_pack)
        except Exception:
            tg = {
                "tech_regime_boost": 0,
                "chase_ban": False,
                "note": None,
                "active_hits": [],
                "allow_soft_boost": False,
            }
        entry = {
            "code": code,
            "name": s.get("name", code),
            "SerS": ser_s,
            "S1": s.get("S1"),
            "S2": s.get("S2"),
            "S3": s.get("S3"),
            "S4": s.get("S4"),
            "S5": s.get("S5"),
            "tier": tier,
            "struct": struct,
            "mainline": mainline,
            "stability": stab_s,
            "lot_pct": round(lot_pct * 100, 1),
            "expensive": exp,
            "price": round(price, 2),
            "gates": gates,
            "tech_regime": tech_regime_pack.get("regime"),
            "tech_regime_boost": tg.get("tech_regime_boost", 0),
            "tech_soft_score": tg.get("soft_score", 0),
            "tech_chase_ban": bool(tg.get("chase_ban")),
            "tech_fund_ok": bool(tg.get("fund_ok")),
            "tech_regime_note": tg.get("note"),
            "tech_active_hits": tg.get("active_hits") or [],
            "ready_when_capital": any("手数闸" in g for g in gates)
            and len([g for g in gates if "手数闸" not in g]) == 0,
            "status": "A可执行" if not gates else "B闸位暂缓",
        }
        # B 表软解锁说明（不改 gates；trial 不作买入令）
        unlock_hints = []
        if tg.get("tech_regime_hint") and gates:
            unlock_hints.append("range仅提示:不进boost排序,勿当买入令")
        if entry["tech_regime_boost"] == 1 and gates:
            unlock_hints.append("软层试跑加分:trend+资金确认,须过闸;非买入令")
        if entry["tech_chase_ban"] and gates:
            unlock_hints.append("软层禁止追高:高位/risk_off勿因便宜新建")
        if entry.get("ready_when_capital") and entry["tech_regime_boost"] != 1:
            unlock_hints.append("资金解锁后仍须复检软层确认")
        entry["tech_regime_hint"] = int(tg.get("tech_regime_hint") or 0)
        entry["tech_boost_scale"] = float(
            tech_regime_pack.get("boost_scale", tg.get("boost_scale") or 0.0)
        )
        entry["tech_risk_budget_scale"] = float(
            tech_regime_pack.get("risk_budget_scale", tg.get("risk_budget_scale") or 0.0)
        )
        entry["tech_unlock_hints"] = unlock_hints
        # 试跑：按 risk_budget_scale 压缩手数展示（不补加信号、不下买入令）
        if entry["tech_risk_budget_scale"] < 1.0 and entry.get("lot_pct") is not None:
            entry["lot_pct_risk_adj"] = round(
                float(entry["lot_pct"]) * float(entry["tech_risk_budget_scale"]), 2
            )
        (b_table if gates else a_table).append(entry)

    # trial/soft_ranker：soft 可参与排序键；shadow 不参与；永不单独下买入令
    use_soft_sort = False
    try:
        import regime_tech_v13 as _rt_sort

        use_soft_sort = _rt_sort.affects_official_sort(tech_regime_pack)
    except Exception:
        use_soft_sort = False

    if use_soft_sort:
        a_table.sort(
            key=lambda x: (
                -x["SerS"],
                -int(x.get("tech_regime_boost") or 0),
                -int(x.get("tech_soft_score") or 0),
                -x.get("price", 0),
            )
        )
        b_table.sort(
            key=lambda x: (
                -x["SerS"],
                -int(x.get("tech_regime_boost") or 0),
                x["lot_pct"],
            )
        )
    else:
        a_table.sort(key=lambda x: (-x["SerS"], -x.get("price", 0)))
        b_table.sort(key=lambda x: (-x["SerS"], x["lot_pct"]))

    book = []
    for e in kept:
        via = "A" if e["pass_A"] else "②b持有宽"
        val = (e["shares"] or 0) * (e["price"] or 0)
        book.append(
            {
                "code": e["ts_code"],
                "name": e["name"],
                "role": "核心" if e["role_ser"] == "核心" or e["SerS"] >= 7 else "弹性",
                "via": via,
                "why": e["why"] if e["pass_A"] else f"持有宽|{e['why']}",
                "pos": e["tier"],
                "shares": e["shares"],
                "price": e["price"],
                "value": round(val, 1),
                "weight_pct": round(val / cap * 100, 1) if e["price"] else None,
                "lot_pct": round(e["lot_pct"], 1) if e["lot_pct"] is not None else None,
                "SerS": e["SerS"],
                "pass_A": e["pass_A"],
                "stability": e["stability"],
            }
        )

    from defense_hard_gates import (
        build_equity_cap_trims,
        evaluate_hard_gates,
        filter_new_buys,
    )

    hard = evaluate_hard_gates(
        as_of_s,
        gate_mode=gate.gate_mode,
        gate_exposure_cap=getattr(gate, "exposure_cap", None),
    )

    free = max(0, MAX_SEATS - len(book))
    new_buys = []
    hard_blocked_new: list[str] = []
    if free > 0 and gate.gate_mode not in ("全局阻断", "防御"):
        held = {b["code"] for b in book}
        for cand in a_table:
            if cand["code"] in held:
                continue
            try:
                import earnings_calendar_v13 as earn_cal

                eg = earn_cal.status_for(cand["code"], earn_pack)
            except Exception:
                eg = {"ban_new": False}
            if eg.get("ban_new"):
                continue  # §7.1 T-3 禁止新建
            new_buys.append(cand)
            if len(new_buys) >= free:
                break
    new_buys, hard_blocked_new = filter_new_buys(new_buys, hard)

    invested = sum(b["value"] or 0 for b in book)
    guardian_names = []
    try:
        from holdings_guardian import evaluate_guardian

        guardian_names = evaluate_guardian(as_of_s).names
    except Exception:
        guardian_names = []
    hard_trims = build_equity_cap_trims(
        book, capital=cap, hard=hard, guardian_names=guardian_names
    )
    trim_map = {t["code"]: t for t in hard_trims}
    # 已在硬退出/席位溢出卖出列表的，不再叠硬闸门减仓
    for code in list(trim_map):
        if any(s.get("code") == code for s in sells):
            trim_map.pop(code, None)

    orders = []
    seq = 1
    for s in sells:
        o = {"seq": seq, **s, "action": "卖出至剩余" if s.get("shares_keep") else "卖出"}
        if not s.get("shares_keep"):
            o["shares"] = "全部"
        orders.append(o)
        seq += 1
    for b in book:
        t = trim_map.get(b["code"])
        if t is not None:
            keep = int(t.get("shares_keep") or 0)
            orders.append(
                {
                    "seq": seq,
                    "action": "卖出至剩余" if keep > 0 else "卖出",
                    "code": b["code"],
                    "name": b["name"],
                    "shares_keep": keep if keep > 0 else None,
                    "shares": None if keep > 0 else "全部",
                    "shares_target": keep if keep > 0 else 0,
                    "price": b["price"],
                    "color": "sell",
                    "hard_gate": True,
                    "reason": t.get("reason")
                    or f"硬闸门权益顶≤{hard.equity_cap:.0%}",
                }
            )
        else:
            orders.append(
                {
                    "seq": seq,
                    "action": "持有",
                    "code": b["code"],
                    "name": b["name"],
                    "shares_target": b["shares"],
                    "price": b["price"],
                    "color": "hold",
                    "reason": f"{b['via']}|{b['why']}|SerS={b['SerS']}",
                }
            )
        seq += 1
    for n in new_buys:
        w = 0.15 if n["SerS"] >= 7 else 0.10
        sh = int((cap * w) // (n["price"] * lot_size(n["code"]))) * lot_size(n["code"])
        if sh <= 0:
            sh = lot_size(n["code"])
        orders.append(
            {
                "seq": seq,
                "action": "买入",
                "code": n["code"],
                "name": n["name"],
                "shares_target": sh,
                "price": n["price"],
                "buy_lo": round(n["price"] * 0.97, 2),
                "buy_hi": n["price"],
                "color": "buy",
                "reason": f"A新|空席补|SerS={n['SerS']}|{n['tier']}",
            }
        )
        seq += 1

    st_cap = float(holds["stable"]["capital"])
    gongniu_px = px.get("603195.SH")
    stable = {
        "monday_orders": [
            {"action": "卖出", "code": "300760.SZ", "name": "迈瑞医疗", "note": "卖到剩余400股", "color": "sell"},
            {
                "action": "买入",
                "code": "603195.SH",
                "name": "公牛集团",
                "shares": 400,
                "buy_lo": 37.5,
                "buy_hi": round(gongniu_px, 2) if gongniu_px else 38.6,
                "stop": 35.5,
                "color": "buy",
            },
        ],
        "mindray_price": px.get("300760.SZ"),
        "gongniu_price": gongniu_px,
        "capital": st_cap,
    }

    soft_drop_sold = [
        d
        for d in soft_drop
        if not d.get("rebound_hold")
        and d["ts_code"] not in {x["code"] for x in hold_rebounds}
    ]
    exec_prefs = load_execution_prefs()
    locked = {
        "version": "aggressive-locked-ABCD-v1.4-pipeline",
        "asof": as_of_s.replace("-", ""),
        "engine": "SELECTION_ENGINE v1.4 + pipeline_dual_account_v13 + rebound_hold",
        "execution_window": {
            "label": exec_prefs.get("label", "尾盘优先"),
            "hhmm_lo": exec_prefs.get("execute_hhmm_lo", "14:30"),
            "hhmm_hi": exec_prefs.get("execute_hhmm_hi", "14:50"),
            "rules": exec_prefs.get("rules") or [],
            "note": exec_prefs.get("note") or "",
        },
        "gate_mode": gate.gate_mode,
        "gate_summary": gate.gate_summary,
        "gate_triggers": gate.triggers,
        "locked_rules": [
            "⓪ 先过§1.1市场闸门",
            "⓪b 硬闸门：Guardian RED/择时看空/gate防御|全局阻断→禁新建；RED/YELLOW或看空→禁摊平；RED→权益顶≤40%（防守减，非灾难止损）",
            "① 硬退出候选须先过持股待涨闸；命中则不卖",
            "①b 单日暴跌/海龟破位仍可卖",
            "② 首次占席须过A",
            "②b 已占席持有宽",
            "③ 空席才按A补；一手≤20%",
            "④ 贵价一手>15%不新建",
            "⑤ 主线优先新建，不强制清掉有反弹迹象的非主线持仓",
            "⑦ 尾盘优先14:30–14:50；灾难止损可盘中",
        ],
        "hard_gates": hard.to_dict(),
        "hard_gate_blocked_new": hard_blocked_new,
        "hard_gate_trims": list(trim_map.values()),
        "book": book,
        "invested_pct": round(invested / cap * 100, 1),
        "cash_pct": round((cap - invested) / cap * 100, 1),
        "monday_orders": orders,
        "hold_rebounds": hold_rebounds,
        "soft_drop": [{"code": d["ts_code"], "name": d["name"], "why": d["why"]} for d in soft_drop_sold],
        "observe_capital_unlock": [x for x in b_table if any("手数闸" in g for g in x["gates"])][:20],
    }

    # 合并海龟止损到 book / orders
    turtle_map = {t["code"]: t for t in turtle_pack.get("turtle", [])}
    for b in book:
        t = turtle_map.get(b["code"])
        if t:
            b["atr14"] = t["atr14"]
            b["stop_2atr"] = t["stop_2atr"]
            b["turtle_action"] = t["turtle_action"]
    for o in orders:
        t = turtle_map.get(o.get("code", ""))
        if t and o.get("action") == "持有":
            o["stop"] = t["stop_2atr"]
            o["atr14"] = t["atr14"]

    abc = {
        "asof": as_of_s,
        "gate": gate.to_dict(),
        "sentiment": turtle_pack.get("sentiment"),
        "earnings": {
            "evidence_ok": earn_pack.get("evidence_ok"),
            "note": earn_pack.get("note"),
            "counts": earn_pack.get("counts"),
            "upcoming_top": (earn_pack.get("upcoming") or [])[:15],
        },
        "tech_regime": {
            "regime": tech_regime_pack.get("regime"),
            "active_group": tech_regime_pack.get("active_group"),
            "phase": tech_regime_pack.get("phase"),
            "access_stage": tech_regime_pack.get("access_stage"),
            "hard_gate_frozen": tech_regime_pack.get("hard_gate_frozen", True),
            "boost_scale": tech_regime_pack.get("boost_scale"),
            "risk_budget_scale": tech_regime_pack.get("risk_budget_scale"),
            "affects_official_sort": use_soft_sort,
            "is_buy_order": tech_regime_pack.get("is_buy_order", False),
            "trial_risk_budget_cap": tech_regime_pack.get("trial_risk_budget_cap"),
            "note": tech_regime_pack.get("note"),
            "counts": tech_regime_pack.get("counts"),
            "regime_reasons": tech_regime_pack.get("regime_reasons"),
            "soft_boost_top": [
                {
                    "code": x.get("code"),
                    "name": x.get("name"),
                    "boost": x.get("tech_regime_boost"),
                    "soft_score": x.get("soft_score"),
                    "fund_quality": (x.get("fund") or {}).get("fund_quality"),
                    "hits": x.get("active_hits"),
                    "note": x.get("note"),
                }
                for x in (tech_regime_pack.get("soft_boost_top") or [])[:15]
            ],
            "hint_top": [
                {
                    "code": x.get("code"),
                    "name": x.get("name"),
                    "hint": x.get("tech_regime_hint"),
                    "soft_score": x.get("soft_score"),
                    "note": x.get("note"),
                }
                for x in (tech_regime_pack.get("hint_top") or [])[:10]
            ],
        },
        "a_table": a_table[:40],
        "b_table_top": b_table[:40],
        "b_capital_unlock": locked["observe_capital_unlock"],
        "c_book": book,
        "stable": stable,
        "summary": {
            "a_count": len(a_table),
            "b_count": len(b_table),
            "c_count": len(book),
            "free_slots": free,
            "gate_mode": gate.gate_mode,
            "tech_regime": tech_regime_pack.get("regime"),
            "tech_soft_boost_n": (tech_regime_pack.get("counts") or {}).get("soft_boost"),
            "sentiment": (turtle_pack.get("sentiment") or {}).get("stage"),
            "earnings_evidence_ok": earn_pack.get("evidence_ok"),
            "earnings_ban_new": (earn_pack.get("counts") or {}).get("ban_new", 0),
            "hard_block_new": hard.block_new_buys,
            "hard_block_add": hard.block_add_elastic,
            "hard_equity_cap": hard.equity_cap,
            "guardian_traffic": hard.guardian_traffic,
            "timing_verdict": hard.timing_verdict,
        },
        "hard_gates": hard.to_dict(),
    }
    locked["earnings"] = abc["earnings"]
    locked["tech_regime"] = abc["tech_regime"]
    locked["sentiment"] = turtle_pack.get("sentiment")
    locked["book"] = book

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "aggressive_locked_ABCD_v1.json").write_text(
        json.dumps(locked, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    stamp = as_of_s.replace("-", "")
    (OUT_DIR / f"dual_pipeline_abc_{stamp}.json").write_text(
        json.dumps(abc, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    share = {
        "asof": stamp,
        "updated": pd.Timestamp.now().strftime("%Y%m%d"),
        "engine": "pipeline_dual_account_v13",
        "stable_capital": st_cap,
        "aggressive_capital": cap,
        "stable": stable,
        "aggressive": locked,
    }
    (OUT_DIR / f"dual_account_share_orders_{pd.Timestamp.now().strftime('%Y%m%d')}.json").write_text(
        json.dumps(share, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"gate={gate.gate_mode} triggers={gate.triggers}")
    print(
        f"HARD_GATE block_new={hard.block_new_buys} block_add={hard.block_add_elastic} "
        f"equity_cap={hard.equity_cap:.0%} guardian={hard.guardian_traffic} "
        f"timing={hard.timing_verdict}"
    )
    for r in hard.reasons:
        print(f"  · {r}")
    ew = locked.get("execution_window") or {}
    print(
        f"EXEC {ew.get('label', '尾盘优先')} "
        f"{ew.get('hhmm_lo', '14:30')}–{ew.get('hhmm_hi', '14:50')}"
    )
    print(f"A={len(a_table)} B={len(b_table)} C={len(book)} invested={locked['invested_pct']}%")
    print("BOOK:")
    for b in book:
        print(f"  {b['name']} {b['shares']} via={b['via']} SerS={b['SerS']} w={b['weight_pct']}%")
    print(
        "SELLS:",
        len(sells),
        "TRIMS:",
        [t.get("name") for t in trim_map.values()],
        "NEW:",
        [n["name"] for n in new_buys],
        "BLOCKED_NEW:",
        hard_blocked_new,
    )
    if hold_rebounds:
        print("HOLD_REBOUND (持股待涨):")
        for x in hold_rebounds:
            print(f"  {x['name']} 覆盖={x.get('deferred')} score={x.get('score')} | {x.get('action')}")
    print("capital-unlock top:")
    for x in locked["observe_capital_unlock"][:8]:
        print(f"  {x['name']} SerS={x['SerS']} lot={x['lot_pct']}% | {';'.join(x['gates'][:2])}")

    # 手法案例库日更（德石三部曲等）；失败不影响主流程
    try:
        from track_pattern_cases import run_daily as _track_cases

        _tc = _track_cases(as_of_s)
        for r in _tc:
            if r.get("skipped") or r.get("error"):
                continue
            print(
                f"CASE {r.get('case_id')}: {r.get('status')}/{r.get('flag')} "
                f"close={r.get('close')}"
            )
            if r.get("promote_to_engine"):
                print("  → 已升格：人工校准后可写入 SELECTION_ENGINE")
    except Exception as e:
        print(f"pattern_cases track skip: {e}")

    # 板后雷达日更（外挂审计）；失败不影响主流程
    # run_daily_all 已跑过时设 BANHOU_ALREADY_RUN=1，避免重复
    if os.environ.get("BANHOU_ALREADY_RUN", "").strip().lower() in ("1", "true", "yes"):
        print("banhou_radar skip: already ran in daily_core / run_daily_all")
    else:
        try:
            from limitup_continuation.banhou_radar_daily import run as _banhou_run

            _br = _banhou_run(as_of_s)
            cont = _br.get("continuation")
            pre = _br.get("prelimit")
            n_cont = 0 if cont is None else len(cont)
            n_pre = 0 if pre is None else len(pre)
            print(f"BANHOU radar asof={_br['asof'].date()} cont={n_cont} pre={n_pre}")
            cov = _br.get("coverage") or {}
            print(f"BANHOU coverage={cov.get('source')} n={cov.get('n_universe')}")
            from limitup_continuation.evolve_rules import can_propose_selection_engine as _gate

            _ok, _msg = _gate(None, _br.get("rules"))
            print(f"BANHOU gate={'OPEN' if _ok else 'BLOCKED'} {_msg}")
        except Exception as e:
            print(f"banhou_radar skip: {e}")

    return abc


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else None
    run(d)
