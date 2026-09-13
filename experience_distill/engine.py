# -*- coding: utf-8 -*-
"""
经验蒸馏层（audit-only）：cards.json → 聚类模式 → 当日 experience_lens。
不写回 score_v3 / SELECTION_ENGINE。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PKG = Path(__file__).resolve().parent
CARDS_PATH = PKG / "cards.json"
PATTERNS_PATH = ROOT / "output" / "experience_patterns.json"
LENS_JSON = ROOT / "output" / "experience_lens.json"
LENS_MD = ROOT / "output" / "experience_lens.md"
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"
FACTORS_PATH = ROOT / "data" / "input_data_with_factors.csv"
L1_JSON = ROOT / "output" / "l1_market_timing.json"
TOP10_PATH = ROOT / "output" / "signal_demo_top10.csv"
BANHOU_PRED_DIR = ROOT / "limitup_continuation" / "output" / "journal"
AUDIT_RULES = ROOT / "limitup_continuation" / "output" / "audit_rules.json"

HARD_RET_5D = 0.30
WARN_RET_5D = 0.15
MAX_WEIGHT_PCT = 25.0
FOMO_CODES = {"300502.SZ", "002384.SZ"}
HARVEST_TAGS = {"distribution_bait", "fake_breakout", "late_seal_trap"}

CATALOG: dict[str, dict[str, Any]] = {
    "chase_high": {
        "pattern_id": "veto_overheat_no_new",
        "track": "veto",
        "plain_rule": "IF 5日涨幅>30% 或 新开当日已亏 THEN 不新建仓、不加仓摊薄",
        "observable": ["ret_5d", "pnl_pct", "filled_at"],
        "fails_when": "S3/S4 且 OQS≥75 的主升健康结构；一刀切会踏空龙头",
        "regime_scope": ["all_except_healthy_thrust"],
        "maps_to_existing": "RULE_IMMU_2 / overheat_quality HARD_RET_5D / RULE_YJ_1",
        "do_not": "不要把>15%一律改成必须卖",
    },
    "size_too_big": {
        "pattern_id": "veto_single_name_overweight",
        "track": "veto",
        "plain_rule": "IF 单票市值/该户资产>25% THEN 不加仓，优先降到25%以下",
        "observable": ["weight_pct"],
        "fails_when": "账户过小、最低手数已被迫超限（须注明）",
        "regime_scope": ["all"],
        "maps_to_existing": "RULE_IMMU_1",
        "do_not": "不要为凑25%在弱势里硬砍核心仓",
    },
    "overtrading": {
        "pattern_id": "veto_weekly_overtrade",
        "track": "veto",
        "plain_rule": "IF 本周已调仓≥2个交易日 THEN 本周不再为换血新开",
        "observable": ["filled_at"],
        "fails_when": "灾难例外可盘中卖，但不等于再开一篮子新仓。周一 EXECUTION_E 弹性换（现金地板内一手）不受本条挡。",
        "regime_scope": ["all"],
        "maps_to_existing": "Decision-Habits 每周≤1–2次 / 周转≤30%",
        "do_not": "不要把周检必要减仓算成违规换血",
    },
    "fomo": {
        "pattern_id": "veto_late_fomo_leader",
        "track": "veto",
        "plain_rule": "IF 已错过龙头第一买点且标的已大涨 THEN 不追高补涨",
        "observable": ["ret_5d", "held", "ts_code"],
        "fails_when": "缩量回踩确认、情绪仍在扩散期、且未超涨",
        "regime_scope": ["高潮", "期待", "疯狂"],
        "maps_to_existing": "none",
        "do_not": "不要把所有未持有的龙头都标成永远不能买",
    },
    "theme_late": {
        "pattern_id": "veto_theme_late_or_sniff",
        "track": "veto",
        "plain_rule": "IF 板后嗅探未过晋升门 或 主题已拥挤 THEN 不按嗅探/补涨名单买",
        "observable": ["audit_rules.promotion_gate", "ret_5d"],
        "fails_when": "嗅探命中率≥15%且样本≥40 之后可再审",
        "regime_scope": ["all"],
        "maps_to_existing": "banhou audit_rules pause_prelimit / promotion blocked",
        "do_not": "不要把暂停展示理解成事件没记账",
    },
    "distribution_bait": {
        "pattern_id": "veto_harvest_limitup",
        "track": "veto",
        "plain_rule": "IF 主力标签∈诱多出货/假突破/尾盘偷袭 THEN 不追次日",
        "observable": ["smart_money_tags", "harvest_risk"],
        "fails_when": "标签误判；仍不得写回主分",
        "regime_scope": ["高潮", "疯狂"],
        "maps_to_existing": "audit_rules.exclude_harvest_risk / allowed_primary_tags",
        "do_not": "不要把所有涨停都当成出货板",
    },
    "fake_breakout": {
        "pattern_id": "veto_harvest_limitup",
        "track": "veto",
        "plain_rule": "IF 主力标签∈诱多出货/假突破/尾盘偷袭 THEN 不追次日",
        "observable": ["smart_money_tags"],
        "fails_when": "标签误判",
        "regime_scope": ["高潮"],
        "maps_to_existing": "audit_rules.exclude_harvest_risk",
        "do_not": "不要把所有涨停都当成出货板",
    },
    "mainline_probe": {
        "pattern_id": "playbook_mainline_small_probe",
        "track": "playbook",
        "plain_rule": "IF 主线扩散且未超涨 THEN 可小仓试错（仍须过五层过滤）",
        "observable": ["ret_5d", "l1_state"],
        "fails_when": "高潮/期待期追高、或5日>15%仍加仓",
        "regime_scope": ["扩散"],
        "maps_to_existing": "none",
        "do_not": "单次神单不得自动买",
    },
    "fire_sale": {
        "pattern_id": "veto_fire_sale_dump_winners",
        "track": "veto",
        "plain_rule": "IF L1=CRASH 且买逻辑未坏 THEN 不在踩踏日清赢家；逻辑破坏仍卖",
        "observable": ["l1_state", "net_mf_amount", "pnl_pct"],
        "fails_when": "价涨钱走 / 主力持续大额流出 / 硬风控 -10%~-12%",
        "regime_scope": ["CRASH", "崩溃"],
        "maps_to_existing": "EXECUTION_D 卖因 / Bian-He-Shue-Zhou 2015 fire sales",
        "do_not": "不要把踩踏日清仓理解成必须空仓；逻辑坏仍按 D 卖",
    },
}

# ===================== 升级①：regime 活 gate =====================
# L1_state → 当前情绪相位集合。用于让`fails_when`例外真正因环境而异，
# 避免经验透镜退化成"一刀切"（这正是用户批评的"超涨不能买太武断"）。
REGIME_PHASES: dict[str, set[str]] = {
    "BULL": {"健康主升", "扩散", "高潮", "疯狂"},
    "NEUTRAL": {"期待", "扩散"},
    "BEAR": {"风险"},
    "CRASH": {"崩溃"},
    "unknown": set(),
}


def regime_scope_active(scope: Any, l1_state: str) -> bool:
    """当前 L1 regime 下，该模式的 veto 是否生效。

    scope:
      - 'all'                      : 永远生效
      - 'all_except_healthy_thrust': 仅当 L1==BULL(健康主升) 时不硬拦
      - ['高潮','疯狂',...]        : 仅当当前情绪相位命中列表时生效
    """
    if scope == "all":
        return True
    if scope == "all_except_healthy_thrust":
        return l1_state != "BULL"
    phases = set(scope) if isinstance(scope, (list, tuple, set)) else {scope}
    cur = REGIME_PHASES.get(l1_state, set())
    return bool(cur & phases)


# ===================== 升级②：样本分层晋升 =====================
# L1_own=亲身错/对（慢攒、可信、低门槛）；L2_system=板后统计/外部（高门槛、需大样本）。
# 两者升级门槛不同，且必须在输出里显式标注来源，禁止"4次亲身错"与"122次外部统计"被平等对待。
GRADE_VETO_OWN = {"min_loss": 3, "min_n": 5}        # 亲身亏损≥3次 或 总样本≥5 进透镜
GRADE_VETO_SYSTEM = {"min_n": 20}                   # 外部统计需≥20样本才进透镜
GRADE_PB_OWN = {"min_win": 3, "min_months": 2}      # 亲身盈利剧本门槛
GRADE_PB_SYSTEM = {"min_win": 10, "min_months": 3}  # 外部统计盈利剧本门槛


def load_cards() -> list[dict[str, Any]]:
    raw = json.loads(CARDS_PATH.read_text(encoding="utf-8"))
    keep = []
    for c in raw.get("cards") or []:
        if c.get("discard"):
            continue
        rule = c.get("rule") or {}
        mech = (c.get("inference") or {}).get("mechanism") or []
        if not rule.get("if_then") or not rule.get("fails_when") or not mech:
            continue
        keep.append(c)
    return keep


def cluster(cards: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    cards = cards if cards is not None else load_cards()
    buckets: dict[str, dict[str, Any]] = {}
    for card in cards:
        track = (card.get("rule") or {}).get("track") or "veto"
        mechs = (card.get("inference") or {}).get("mechanism") or []
        n = int(card.get("sample_n") or 1)
        outcome = card.get("outcome")
        symbols: set[str] = set()
        dates: list[str] = []
        sym = (card.get("facts") or {}).get("symbol")
        if sym:
            symbols.add(str(sym))
        d = (card.get("facts") or {}).get("date")
        if d:
            dates.append(str(d)[:10])
        for mech in mechs:
            tmpl = CATALOG.get(mech)
            if not tmpl:
                continue
            pid = tmpl["pattern_id"]
            b = buckets.setdefault(
                pid,
                {
                    **tmpl,
                    "mechanism": mech,
                    "n": 0,
                    "n_loss": 0,
                    "n_win": 0,
                    "n_scratch": 0,
                    "n_own": 0,
                    "n_own_loss": 0,
                    "n_own_win": 0,
                    "n_system": 0,
                    "n_system_loss": 0,
                    "n_system_win": 0,
                    "grades": set(),
                    "symbols": set(),
                    "dates": [],
                    "card_ids": [],
                    "track": tmpl.get("track") or track,
                },
            )
            b["n"] += n
            grade = card.get("grade") or "L1_own"
            b["grades"].add(grade)
            if grade == "L2_system":
                b["n_system"] += n
                if outcome == "loss":
                    b["n_system_loss"] += n
                elif outcome == "win":
                    b["n_system_win"] += n
            else:
                b["n_own"] += n
                if outcome == "loss":
                    b["n_own_loss"] += n
                elif outcome == "win":
                    b["n_own_win"] += n
            if outcome == "loss":
                b["n_loss"] += n
            elif outcome == "win":
                b["n_win"] += n
            else:
                b["n_scratch"] += n
            b["symbols"].update(symbols)
            b["dates"].extend(dates)
            b["card_ids"].append(card.get("id"))

    patterns = []
    for pid, b in buckets.items():
        months = {d[:7] for d in b["dates"] if len(d) >= 7}
        n_sym = len(b["symbols"])
        track = b["track"]
        # 分层晋升：亲身错低门槛、外部统计高门槛
        own_ok = (b["n_own_loss"] >= GRADE_VETO_OWN["min_loss"]) or (b["n_own"] >= GRADE_VETO_OWN["min_n"])
        sys_ok = b["n_system"] >= GRADE_VETO_SYSTEM["min_n"]
        if track == "veto":
            if own_ok or sys_ok:
                promotion = "lens_only"
                status = "lens_only"
            else:
                promotion = "watch"
                status = "watch"
        elif (b["n_own_win"] >= GRADE_PB_OWN["min_win"] and len(months) >= GRADE_PB_OWN["min_months"]) or (
            b["n_system_win"] >= GRADE_PB_SYSTEM["min_win"] and len(months) >= GRADE_PB_SYSTEM["min_months"]
        ):
            promotion = "lens_only"
            status = "hypothesis"
        else:
            promotion = "watch"
            status = "hypothesis"
        if b["n_own"] > 0 and b["n_system"] > 0:
            dominant_grade = "mixed"
        elif b["n_own"] > 0:
            dominant_grade = "L1_own"
        else:
            dominant_grade = "L2_system"
        grade_breakdown = (
            f"own={b['n_own']}(loss {b['n_own_loss']}) / "
            f"sys={b['n_system']}(loss {b['n_system_loss']})"
        )
        patterns.append(
            {
                "pattern_id": pid,
                "track": track,
                "mechanism": b["mechanism"],
                "n": b["n"],
                "n_loss": b["n_loss"],
                "n_win": b["n_win"],
                "n_scratch": b["n_scratch"],
                "n_own": b["n_own"],
                "n_own_loss": b["n_own_loss"],
                "n_system": b["n_system"],
                "n_system_loss": b["n_system_loss"],
                "grade": dominant_grade,
                "grade_breakdown": grade_breakdown,
                "plain_rule": b["plain_rule"],
                "observable": b["observable"],
                "fails_when": b["fails_when"],
                "regime_scope": b["regime_scope"],
                "counterexample": None,
                "maps_to_existing": b["maps_to_existing"],
                "promotion": promotion,
                "status": status,
                "do_not": b["do_not"],
                "n_symbols": n_sym,
                "n_months": len(months),
                "card_ids": b["card_ids"],
            }
        )
    patterns.sort(key=lambda p: (-p["n"], p["pattern_id"]))
    return patterns


def save_patterns(patterns: list[dict[str, Any]]) -> Path:
    PATTERNS_PATH.parent.mkdir(parents=True, exist_ok=True)
    PATTERNS_PATH.write_text(
        json.dumps(
            {
                "audit_only": True,
                "writes_main_chain": False,
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "patterns": patterns,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return PATTERNS_PATH


def _load_dual_holdings() -> list[dict[str, Any]]:
    if not HOLDINGS_PATH.exists():
        return []
    raw = json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))
    rows = []
    for account in ("aggressive", "stable"):
        block = raw.get(account) or {}
        capital = float(block.get("capital") or 0)
        for h in block.get("holdings") or []:
            last = float(h.get("last_price") or 0)
            cost = float(h.get("cost_price") or 0)
            shares = int(h.get("shares") or 0)
            mv = float(h.get("market_value") or last * shares)
            pnl = ((last / cost) - 1) * 100 if cost else None
            weight = float(h.get("weight_pct") or 0)
            if not weight and capital:
                weight = 100.0 * mv / capital
            rows.append(
                {
                    "account": account,
                    "ts_code": str(h.get("ts_code") or ""),
                    "name": h.get("name") or "",
                    "shares": shares,
                    "role": h.get("role") or "",
                    "cost_price": cost,
                    "last_price": last,
                    "pnl_pct": round(pnl, 2) if pnl is not None else None,
                    "weight_pct": round(weight, 2),
                    "filled_at": str(h.get("filled_at") or ""),
                    "note": h.get("note") or "",
                }
            )
    return rows


def _load_ret_5d(codes: set[str]) -> dict[str, float]:
    if not FACTORS_PATH.exists() or not codes:
        return {}
    try:
        import pandas as pd
    except ImportError:
        return {}
    usecols = ["ts_code", "trade_date", "ret_5d"]
    df = pd.read_csv(FACTORS_PATH, usecols=lambda c: c in usecols)
    if df.empty or "ret_5d" not in df.columns:
        return {}
    latest = df["trade_date"].max()
    day = df[df["trade_date"] == latest]
    out: dict[str, float] = {}
    for _, r in day.iterrows():
        code = str(r["ts_code"])
        if code not in codes:
            continue
        try:
            out[code] = float(r["ret_5d"])
        except (TypeError, ValueError):
            continue
    return out


def _load_l1() -> dict[str, Any]:
    if not L1_JSON.exists():
        return {}
    try:
        return json.loads(L1_JSON.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _load_top10() -> list[dict[str, Any]]:
    if not TOP10_PATH.exists():
        return []
    try:
        import pandas as pd
    except ImportError:
        return []
    df = pd.read_csv(TOP10_PATH)
    rows = []
    for _, r in df.head(10).iterrows():
        rows.append(
            {
                "ts_code": str(r.get("ts_code") or ""),
                "name": str(r.get("name") or ""),
                "score_v3": r.get("score_v3"),
            }
        )
    return rows


def _load_banhou_tags() -> dict[str, str]:
    if not BANHOU_PRED_DIR.exists():
        return {}
    files = sorted(BANHOU_PRED_DIR.glob("predictions_*.csv"))
    if not files:
        return {}
    try:
        import pandas as pd
    except ImportError:
        return {}
    df = pd.read_csv(files[-1], dtype={"ts_code": str})
    out: dict[str, str] = {}
    if "ts_code" not in df.columns:
        return out
    tag_col = "smart_money_tags" if "smart_money_tags" in df.columns else None
    for _, r in df.iterrows():
        code = str(r["ts_code"])
        tag = str(r.get(tag_col) or "").split("|")[0] if tag_col else ""
        out[code] = tag
    return out


def _fill_dates(holdings: list[dict[str, Any]], days: int = 7) -> list[str]:
    cutoff = datetime.now() - timedelta(days=days)
    seen: list[str] = []
    for h in holdings:
        raw = h.get("filled_at") or ""
        if not raw:
            continue
        try:
            dt = datetime.strptime(raw[:10], "%Y-%m-%d")
        except ValueError:
            continue
        if dt >= cutoff:
            day = dt.strftime("%Y-%m-%d")
            if day not in seen:
                seen.append(day)
    return seen


def route(patterns: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    if patterns is None:
        if PATTERNS_PATH.exists():
            patterns = json.loads(PATTERNS_PATH.read_text(encoding="utf-8")).get("patterns") or []
        else:
            patterns = cluster()
    by_id = {p["pattern_id"]: p for p in patterns}
    holdings = _load_dual_holdings()
    codes = {h["ts_code"] for h in holdings}
    ret5 = _load_ret_5d(codes | FOMO_CODES)
    l1 = _load_l1()
    top10 = _load_top10()
    tags = _load_banhou_tags()
    held_codes = {h["ts_code"] for h in holdings}
    fill_days = _fill_dates(holdings)

    l1_state = l1.get("state") or l1.get("l1_state") or "unknown"
    veto_hits: list[dict[str, Any]] = []

    def add_veto(pattern_id: str, who: str, trigger: str, advice: str, exception: str | None = None) -> None:
        p = by_id.get(pattern_id)
        if not p:
            return
        veto_hits.append(
            {
                "pattern_id": pattern_id,
                "who": who,
                "trigger": trigger,
                "advice": advice,
                "plain_rule": p.get("plain_rule"),
                "maps_to_existing": p.get("maps_to_existing"),
                "status": p.get("status"),
                "grade": p.get("grade"),
                "exception": exception,
            }
        )

    today = datetime.now().strftime("%Y-%m-%d")
    for h in holdings:
        code, name = h["ts_code"], h["name"]
        r5 = ret5.get(code)
        who = f"{code} {name}（{h['account']}）"
        if r5 is not None and r5 >= HARD_RET_5D:
            if l1_state == "BULL":
                # 健康主升例外：持有可保留（拿住主升浪），仅禁新建/加仓追高同类
                add_veto(
                    "veto_overheat_no_new",
                    who,
                    f"ret_5d={r5:.1%}（主升健康结构例外生效）",
                    "持有可保留，仅禁新建/加仓追高同类",
                    exception="healthy_thrust",
                )
            else:
                add_veto("veto_overheat_no_new", who, f"ret_5d={r5:.1%}", "不加仓、不新建同类")
        elif r5 is not None and r5 >= WARN_RET_5D:
            add_veto(
                "veto_overheat_no_new",
                who,
                f"ret_5d={r5:.1%}（警戒带）",
                "不加仓；是否减仓看 OQS，不因涨幅本身卖",
            )
        filled = h.get("filled_at") or ""
        if h.get("pnl_pct") is not None and h["pnl_pct"] < 0 and filled.startswith(today):
            add_veto(
                "veto_overheat_no_new",
                who,
                f"新开当日已亏 {h['pnl_pct']:+.1f}%",
                "不加仓摊薄",
            )
        if (h.get("weight_pct") or 0) > MAX_WEIGHT_PCT:
            add_veto(
                "veto_single_name_overweight",
                who,
                f"weight={h['weight_pct']:.1f}%>25%",
                "不加仓，优先降到25%以下",
            )
        tag = tags.get(code, "")
        if tag in HARVEST_TAGS:
            add_veto("veto_harvest_limitup", who, f"banhou tag={tag}", "不追次日、不加仓")

    if len(fill_days) >= 2:
        try:
            from monday_e_plan import is_monday_e_window, load_overrides

            _asof = str((load_overrides() or {}).get("asof") or "")
        except Exception:
            _asof = ""
        e_ok = bool(_asof) and is_monday_e_window(_asof)
        add_veto(
            "veto_weekly_overtrade",
            "组合",
            f"近7日开仓日 {', '.join(fill_days)}",
            "周一 E 窗一手换股不受挡" if e_ok else "本周不再为换血新开",
            exception="monday_e_window" if e_ok else None,
        )

    for row in top10:
        code = row["ts_code"]
        if code in held_codes:
            continue
        r5 = ret5.get(code)
        name = row.get("name") or code
        if code in FOMO_CODES and r5 is not None and r5 >= WARN_RET_5D:
            if regime_scope_active(["高潮", "期待", "疯狂"], l1_state):
                add_veto(
                    "veto_late_fomo_leader",
                    f"{code} {name}（Top10未持有）",
                    f"ret_5d={r5:.1%}",
                    "不追高补涨；回踩且未超涨再谈",
                )
        tag = tags.get(code, "")
        if tag in HARVEST_TAGS:
            add_veto(
                "veto_harvest_limitup",
                f"{code} {name}（候选）",
                f"banhou tag={tag}",
                "不按板后名单买",
            )

    gate: dict[str, Any] = {}
    if AUDIT_RULES.exists():
        try:
            gate = json.loads(AUDIT_RULES.read_text(encoding="utf-8")).get("promotion_gate") or {}
        except json.JSONDecodeError:
            gate = {}
    if str(gate.get("status") or "").lower() == "blocked":
        add_veto(
            "veto_theme_late_or_sniff",
            "板后嗅探",
            f"promotion={gate.get('status')}",
            "不按嗅探名单买入",
        )

    # Bian 踩踏：CRASH 日硬路由，不依赖卡片晋升门槛
    if str(l1_state).upper() == "CRASH":
        add_veto(
            "veto_fire_sale_dump_winners",
            "组合",
            "L1=CRASH",
            "禁止因恐慌/凑席位在踩踏日清逻辑未坏的赢家。价涨钱走或主力持续大额流出仍卖。",
        )
        if not any(h.get("pattern_id") == "veto_fire_sale_dump_winners" for h in veto_hits):
            veto_hits.append(
                {
                    "pattern_id": "veto_fire_sale_dump_winners",
                    "who": "组合",
                    "trigger": "L1=CRASH",
                    "advice": "禁止因恐慌/凑席位在踩踏日清逻辑未坏的赢家。价涨钱走或主力持续大额流出仍卖。",
                    "plain_rule": CATALOG["fire_sale"]["plain_rule"],
                    "maps_to_existing": CATALOG["fire_sale"]["maps_to_existing"],
                    "status": "lens_only",
                    "grade": "L2_system",
                    "exception": None,
                }
            )

    playbook_hits = []
    for p in patterns:
        if p.get("track") != "playbook":
            continue
        playbook_hits.append(
            {
                "pattern_id": p["pattern_id"],
                "who": "模式库",
                "trigger": f"n_win={p['n_win']} 未达晋升",
                "advice": "剧本匹配也不得自动买；须过五层过滤",
                "plain_rule": p.get("plain_rule"),
                "status": p.get("status"),
            }
        )
    if str(l1_state).upper() == "CRASH":
        playbook_hits.append(
            {
                "pattern_id": "playbook_fire_sale_hold_winners",
                "who": "组合",
                "trigger": "L1=CRASH",
                "advice": "Bian 踩踏：逻辑未坏的赢家不要当日清。逻辑破坏仍按 EXECUTION_D 卖。不得自动买。",
                "plain_rule": CATALOG["fire_sale"]["plain_rule"],
                "status": "lens_only",
            }
        )

    seen: set[tuple[str, str, str]] = set()
    uniq = []
    for hit in veto_hits:
        k = (hit["pattern_id"], hit["who"], hit["trigger"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(hit)
    veto_hits = uniq

    overweight = any(h["pattern_id"] == "veto_single_name_overweight" for h in veto_hits)
    overtrade = any(h["pattern_id"] == "veto_weekly_overtrade" for h in veto_hits)
    e_exempt = any(h.get("exception") == "monday_e_window" for h in veto_hits)
    if overweight:
        action = "减"
        action_note = "超限单票不加仓，优先把权重降到25%以下。"
        if overtrade and not e_exempt:
            action_note += " 本周已有≥2个开仓日，不再为换血新开。"
        elif overtrade:
            action_note += " 周中过密否决不挡周一 E 一手。"
    elif overtrade and not e_exempt:
        action = "不动"
        action_note = "本周已有≥2个开仓日，默认不再为换血新开。"
    elif overtrade:
        action = "不动"
        action_note = "周中过密否决不挡周一 E 弹性换（现金地板内一手）。"
    elif any("不加仓摊薄" in (h.get("advice") or "") for h in veto_hits):
        action = "不动"
        action_note = "新开已亏的票不加仓；其余无强制卖出。"
    elif any(h.get("pattern_id") == "veto_fire_sale_dump_winners" for h in veto_hits):
        action = "不动"
        action_note = "CRASH 踩踏日：逻辑未坏的赢家不因恐慌清仓；逻辑坏仍卖。"
    else:
        action = "不动"
        action_note = "无强制买卖；Veto 只拦新开/加仓。"

    overlap = sorted(
        {
            h.get("maps_to_existing") or "none"
            for h in veto_hits
            if h.get("maps_to_existing") and h.get("maps_to_existing") != "none"
        }
    )

    return {
        "audit_only": True,
        "writes_main_chain": False,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "l1_state": l1_state,
        "holdings_n": len(holdings),
        "fill_days_7d": fill_days,
        "veto_hits": veto_hits,
        "playbook_hits": playbook_hits,
        "overlap": overlap,
        "action": action,
        "action_note": action_note,
        "pattern_n": len(patterns),
    }


def format_markdown(payload: dict[str, Any]) -> str:
    lines = [
        "## 经验透镜（audit-only）",
        "",
        f"> L1={payload.get('l1_state')} ｜ 持仓 {payload.get('holdings_n')} 只 ｜ "
        f"模式 {payload.get('pattern_n')} 条 ｜ **不写回 score_v3**",
        "",
        f"**今日唯一行动：{payload.get('action')}** — {payload.get('action_note')}",
        "",
    ]
    vetos = payload.get("veto_hits") or []
    if not vetos:
        lines += ["### Veto 命中", "", "_无命中_", ""]
    else:
        lines += [
            "### Veto 命中",
            "",
            "| 谁 | 模式 | 来源 | 触发 | 建议 |",
            "|----|------|------|------|------|",
        ]
        for h in vetos:
            grade = h.get("grade") or "—"
            grade_label = {"L1_own": "亲身", "L2_system": "外部", "mixed": "混合"}.get(grade, grade)
            note = " ⚠️例外生效" if h.get("exception") else ""
            lines.append(
                f"| {h['who']} | `{h['pattern_id']}` | {grade_label} | {h['trigger']}{note} | {h['advice']} |"
            )
        lines.append("")
    pbs = [h for h in (payload.get("playbook_hits") or []) if h.get("status") == "lens_only"]
    lines += ["### Playbook 命中", ""]
    if not pbs:
        lines.append("_无已晋升剧本。赚钱样本不足，禁止当选股指引。_")
        lines.append("")
    else:
        for h in pbs:
            lines.append(f"- `{h['pattern_id']}` {h['who']}：{h['advice']}")
        lines.append("")
    overlap = payload.get("overlap") or []
    lines += ["### 与已有规则重叠", ""]
    if overlap:
        for item in overlap:
            lines.append(f"- {item}")
    else:
        lines.append("- 无（或本次未触发已有硬规则对照）")
    lines += [
        "",
        "> 新增卡片请写入 `experience_distill/cards.json` 后重跑 `python -m experience_distill`。",
        "",
    ]
    return "\n".join(lines)


def run(as_of: str | None = None) -> dict[str, Any]:
    patterns = cluster()
    save_patterns(patterns)
    payload = route(patterns)
    payload["recap_asof"] = as_of
    LENS_JSON.parent.mkdir(parents=True, exist_ok=True)
    LENS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md = format_markdown(payload)
    LENS_MD.write_text(md, encoding="utf-8")
    return payload


def format_recap_section(as_of: str | None = None) -> str:
    try:
        payload = run(as_of=as_of)
        return format_markdown(payload)
    except Exception as exc:
        return f"## 经验透镜（audit-only）\n\n> 生成失败: {exc}\n"


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(description="经验蒸馏透镜（不写主链）")
    ap.add_argument("cmd", nargs="?", default="run", choices=["run", "cluster", "route"])
    args = ap.parse_args(argv)
    if args.cmd == "cluster":
        patterns = cluster()
        path = save_patterns(patterns)
        print(f"patterns n={len(patterns)} -> {path}")
        return
    if args.cmd == "route":
        payload = route()
        print(format_markdown(payload))
        return
    payload = run()
    print(format_markdown(payload))
    print(f"wrote {LENS_MD} / {LENS_JSON} / {PATTERNS_PATH}")


if __name__ == "__main__":
    main()
