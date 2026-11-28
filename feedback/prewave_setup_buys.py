# -*- coding: utf-8 -*-
"""主升浪前旗 → B 席。audit-only，不写回 score_v3。不改周一三只。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from execution_abc import (
    ABC_LIVE_FROM,
    AGGRESSIVE_WEIGHT,
    CORE_MAX_NAMES,
    ROLE_B,
    ROLE_C,
    SETUP_MAX_NAMES,
    STABLE_WEIGHT,
    core_notional_cap,
    core_open_shares,
    load_sleeves,
    sleeve_codes,
)
from lot_guard import board_label, min_unit
from monday_b_fill import collect_hard_now_opens, hard_now_is_live
from trade_calendar import next_trade_day_with_source
from v3_lead_overlay import tag_lead_flags

ALL = ROOT / "output" / "signal_demo_all.csv"
HOLD = ROOT / "data" / "dual_account_holdings.json"
PANEL = ROOT / "data" / "input_data_with_factors.csv"
PLAN = ROOT / "output" / "monday_e_plan.json"
OUT_MD = ROOT / "output" / "prewave_setup_buys.md"
OUT_JSON = ROOT / "output" / "prewave_setup_buys.json"
QUEUE = ROOT / "data" / "prewave_b_queue.json"
NOW_PLAN = ROOT / "output" / "prewave_now_plan.json"


def _held() -> set[str]:
    if not HOLD.is_file():
        return set()
    raw = json.loads(HOLD.read_text(encoding="utf-8"))
    codes = set()
    for book in ("aggressive", "stable"):
        for row in (raw.get(book) or {}).get("holdings") or []:
            if row.get("ts_code") and int(row.get("shares") or 0) > 0:
                codes.add(str(row["ts_code"]))
    return codes


def _monday_codes() -> tuple[set[str], set[str], set[str]]:
    keep_open: set[str] = set()
    sells: set[str] = set()
    banned: set[str] = set()
    if not PLAN.is_file():
        return keep_open, sells, banned
    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    books = plan.get("planned") or {}
    for book in books.values():
        for key in ("keep", "open"):
            for row in book.get(key) or []:
                if row.get("ts_code"):
                    keep_open.add(str(row["ts_code"]))
        for row in book.get("sell") or []:
            if row.get("ts_code"):
                sells.add(str(row["ts_code"]))
    for code in plan.get("do_not_open") or []:
        banned.add(str(code))
    return keep_open, sells, banned


def _plan_provenance(asof_key: str) -> tuple[str, bool]:
    """返回 (来源计划日, 该计划是否早于本次 asof)。

    ★★ 2026-09-15 新增：本模块的 B/C 席预算与「已在周一计划 / 禁开」否决**全部继承**
      `output/monday_e_plan.json`，而该文件的内容来自 `data/monday_e_overrides.json`
      （人工维护、**经常滞后**：9/15 时它仍是 9/11 写给 9/14 的那版，9/14 早已执行完毕）。
      ⇒ 产物会顶着当天的 asof、装着过期内容。必须把来源日戳出来，让消费方能分辨。

    ★ 判据用**源文件本身**（`data/monday_e_overrides.json` 的 `asof`）而不是派生产物 ——
      派生产物可能还没重新生成、缺 `override_asof` 字段，那样会把「过期」误判成「新鲜」。
    """
    src = ""
    for cand in (ROOT / "data" / "monday_e_overrides.json", PLAN):
        try:
            d = json.loads(cand.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            print(f"⚠️ [SILENT-FAIL] 读不动 {cand.name}：{exc} ⇒ 跳过该来源")
            continue
        src = str(d.get("override_asof") or d.get("asof") or "")
        if src:
            break
    if not src:
        print(f"⚠️ [SILENT-FAIL] 取不到计划来源日 ⇒ B/C 席预算与"
              f"「已在周一计划 / 禁开」否决的依据**不可追溯**")
        return "", False
    stale = src != asof_key
    if stale:
        print(f"⚠️ [STALE-PLAN] B/C 席预算与「已在周一计划 / 禁开」否决依据的是 "
              f"**{src} 那版计划**（本产物 asof={asof_key}）⇒ 这些否决理由可能已失效。")
    return src, stale


def _book_capital() -> dict[str, float]:
    """分账户资本。★ 2026-09-15 修：原兜底返回 **350000/80000（旧资本）** ——
    文件缺失时会静默用错分母（现权威值为 373744.55 / 66214.00）。改为**缺源即显式失败**：
    宁可不跑，也不要拿旧分母算出看起来正常的席位数。"""
    if not HOLD.is_file():
        sys.exit(f"❌ 权威持仓源不存在：{HOLD}（拒绝退化成旧资本 350000/80000 静默算席）")
    raw = json.loads(HOLD.read_text(encoding="utf-8"))
    out: dict[str, float] = {}
    for book in ("aggressive", "stable"):
        cap = (raw.get(book) or {}).get("capital")
        if not cap:
            sys.exit(f"❌ {HOLD.name} 缺 {book}.capital（拒绝用兜底值算席）")
        out[book] = float(cap)
    return out


def occupied_core(book: str, plan: dict[str, Any], sleeves: dict[str, Any]) -> set[str]:
    codes = set(sleeve_codes(sleeves, book, ROLE_C))
    planned = (plan.get("planned") or {}).get(book) or {}
    for key in ("keep", "open"):
        for row in planned.get(key) or []:
            if str(row.get("role") or "") == ROLE_C and row.get("ts_code"):
                codes.add(str(row["ts_code"]))
    return codes


def _buyback(plan: dict[str, Any], sells: set[str]) -> set[str]:
    emit = {
        str(row["ts_code"])
        for row in (plan.get("production_emit") or [])
        if row.get("ts_code")
    }
    # 刚清且仍在发出，或本周计划卖出：冷却，不反手
    return set(sells) | (emit & set(str(c) for c in (plan.get("do_not_open") or [])))


def diagnose_b(
    code: str,
    *,
    book: str,
    lot_notional: float,
    budget: float,
    monday: set[str],
    sells: set[str],
    banned: set[str],
    buyback: set[str],
    held: set[str],
) -> tuple[bool, str]:
    if code in sells:
        return False, "monday_sell"
    if code in monday:
        return False, "monday_plan"
    if code in banned:
        return False, "do_not_open"
    if code in buyback:
        return False, "buyback_cooldown"
    if code in held:
        return False, "already_held"
    if book == "stable" and str(code).startswith("688"):
        return False, "stable_star_board"
    if lot_notional > budget:
        return False, "lot_guard"
    return True, "ok"


def sort_b_candidates(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按浪前证据排：近 3 日大单净额，不是生产 rank。"""
    return sorted(
        rows,
        key=lambda r: (
            -int(bool(r.get("hard"))),
            -float(r.get("lg3") or 0),
            float(r.get("lot_notional") or 0),
        ),
    )


def pack_b_seats(
    rows: list[dict[str, Any]],
    *,
    book: str,
    budget: float,
    monday: set[str],
    sells: set[str],
    banned: set[str],
    buyback: set[str],
    held: set[str],
    taken_codes: set[str] | None = None,
    max_names: int = SETUP_MAX_NAMES,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    taken: list[dict[str, Any]] = []
    veto: list[dict[str, Any]] = []
    spent = 0.0
    overlap = set(taken_codes or [])
    for row in rows:
        code = str(row["ts_code"])
        lot = float(row["lot_notional"])
        if code in overlap:
            veto.append({**row, "book": book, "gate": "household_overlap"})
            continue
        ok, why = diagnose_b(
            code,
            book=book,
            lot_notional=lot,
            budget=budget,
            monday=monday,
            sells=sells,
            banned=banned,
            buyback=buyback,
            held=held,
        )
        if ok and spent + lot > budget:
            ok, why = False, "b_cash"
        rec = {**row, "book": book, "gate": why}
        if not ok:
            veto.append(rec)
            continue
        if len(taken) >= max_names:
            rec["gate"] = "sleeve_full"
            veto.append(rec)
            continue
        rec["shares"] = int(row.get("shares") or min_unit(code))
        rec["role"] = ROLE_B
        taken.append(rec)
        spent += lot
    return taken, veto


def pack_c_seats(
    rows: list[dict[str, Any]],
    *,
    book: str,
    cap_per_name: float,
    monday: set[str],
    sells: set[str],
    banned: set[str],
    buyback: set[str],
    held: set[str],
    occupied: set[str],
    taken_codes: set[str] | None = None,
    max_names: int = CORE_MAX_NAMES,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    taken: list[dict[str, Any]] = []
    veto: list[dict[str, Any]] = []
    overlap = set(taken_codes or [])
    remaining = max(0, max_names - len(occupied))
    spent = 0.0
    budget = cap_per_name * remaining
    for row in rows:
        if not row.get("hard"):
            continue
        code = str(row["ts_code"])
        lot = float(row["lot_notional"])
        if code in occupied:
            veto.append({**row, "book": book, "gate": "already_core"})
            continue
        if code in overlap:
            veto.append({**row, "book": book, "gate": "household_overlap"})
            continue
        ok, why = diagnose_b(
            code,
            book=book,
            lot_notional=lot,
            budget=cap_per_name,
            monday=monday,
            sells=sells,
            banned=banned,
            buyback=buyback,
            held=held,
        )
        if not ok:
            veto.append({**row, "book": book, "gate": why})
            continue
        if remaining <= 0 or len(taken) >= remaining:
            veto.append({**row, "book": book, "gate": "c_sleeve_full"})
            continue
        shares, notional = core_open_shares(code, lot, cap_per_name)
        if shares <= 0:
            veto.append({**row, "book": book, "gate": "lot_guard"})
            continue
        if spent + notional > budget + 1e-9:
            veto.append({**row, "book": book, "gate": "c_cash"})
            continue
        rec = {
            **row,
            "book": book,
            "gate": "promote_same_week",
            "role": ROLE_C,
            "shares": shares,
            "lot_notional": lot,
            "c_notional": round(notional, 0),
            "promote_same_week": True,
        }
        taken.append(rec)
        spent += notional
    return taken, veto


def _why_zh(why: str) -> str:
    return {
        "monday_sell": "周一计划卖出，浪前不拦卖、不开 B",
        "monday_plan": "已在周一计划，不加第四只",
        "do_not_open": "禁开（周一 do_not_open）",
        "buyback_cooldown": "禁买回（刚清或发出冷却）",
        "already_held": "已持有，不加 B",
        "stable_star_board": "稳健禁 688",
        "lot_guard": "一手超过 B 袖仓预算",
        "b_cash": "B 现金不够再装一手",
        "sleeve_full": "B 已满 2 席",
        "c_sleeve_full": "C 已满 3 席，不挤已有 C，降级 B",
        "c_cash": "C 现金不够再装一票",
        "already_core": "已在 C",
        "household_overlap": "另一本账已占，不重复",
        "promote_same_week": "过第三门，当周晋 C",
        "ok": "B 候选（普通 v2 仍 9/14 进计划）",
    }.get(why, why)


def _ensure(d: pd.DataFrame, asof) -> pd.DataFrame:
    out = d.copy()
    if not PANEL.is_file():
        out["v3_prewave_setup"] = False
        out["v3_prewave_hard"] = False
        out["lg3"] = pd.NA
        out["lg_consec"] = pd.NA
        return out
    prices = pd.read_csv(
        PANEL,
        usecols=[
            "trade_date", "ts_code", "close", "high", "vol", "ret_1d", "ret_20d",
            "buy_lg_amount", "sell_lg_amount",
        ],
    )
    tagged = tag_lead_flags(out, prices, asof)
    out["v3_prewave_setup"] = tagged["v3_prewave_setup"].astype(bool).to_numpy()
    out["v3_prewave_hard"] = tagged["v3_prewave_hard"].astype(bool).to_numpy()
    out["lg3"] = pd.to_numeric(tagged["lg3"], errors="coerce").to_numpy()
    out["lg_consec"] = pd.to_numeric(tagged["lg_consec"], errors="coerce").to_numpy()
    return out


def run() -> dict[str, Any]:
    df = pd.read_csv(ALL)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    d = df[df["trade_date"] == df["trade_date"].max()].copy()
    asof = pd.Timestamp(d["trade_date"].iloc[0])
    d = _ensure(d, asof)
    held = _held()
    monday, sells, banned = _monday_codes()
    plan = json.loads(PLAN.read_text(encoding="utf-8")) if PLAN.is_file() else {}
    buyback = _buyback(plan, sells)
    hit = d[d["v3_prewave_setup"].astype(bool)].copy()
    rows = []
    for _, r in hit.iterrows():
        code = str(r["ts_code"])
        lot = min_unit(code)
        px = float(r["close"])
        rows.append({
            "name": str(r.get("name") or ""),
            "ts_code": code,
            "held": code in held,
            "shares": lot,
            "lot_notional": round(px * lot, 0),
            "board": board_label(code),
            "rank": int(r["rank_today_v3"]) if "rank_today_v3" in r and pd.notna(r.get("rank_today_v3")) else None,
            "lg3": float(r["lg3"]) if "lg3" in r and pd.notna(r.get("lg3")) else 0.0,
            "lg_consec": int(r["lg_consec"]) if "lg_consec" in r and pd.notna(r.get("lg_consec")) else 0,
            "hard": bool(r["v3_prewave_hard"]) if "v3_prewave_hard" in r and pd.notna(r.get("v3_prewave_hard")) else False,
            "score_v3": float(r["score_v3"]) if "score_v3" in r and pd.notna(r.get("score_v3")) else 0.0,
            "eligible": bool(r["score_eligible_rank"]) if "score_eligible_rank" in r and pd.notna(r.get("score_eligible_rank")) else False,
        })
    rows = sort_b_candidates(rows)
    capital = _book_capital()
    sleeves = load_sleeves()
    budgets = {
        "aggressive": capital["aggressive"] * AGGRESSIVE_WEIGHT[ROLE_B],
        "stable": capital["stable"] * STABLE_WEIGHT[ROLE_B],
    }
    c_caps = {
        "aggressive": core_notional_cap("aggressive", capital["aggressive"]),
        "stable": core_notional_cap("stable", capital["stable"]),
    }
    packed_c: dict[str, Any] = {}
    veto_c: dict[str, Any] = {}
    packed: dict[str, Any] = {}
    vetoes: dict[str, Any] = {}
    used: set[str] = set()
    for book in ("aggressive", "stable"):
        occ = occupied_core(book, plan, sleeves)
        take_c, vc = pack_c_seats(
            rows,
            book=book,
            cap_per_name=c_caps[book],
            monday=monday,
            sells=sells,
            banned=banned,
            buyback=buyback,
            held=held,
            occupied=occ,
            taken_codes=used,
        )
        packed_c[book] = take_c
        veto_c[book] = vc
        used.update(str(r["ts_code"]) for r in take_c)
    for book in ("aggressive", "stable"):
        leftover = [r for r in rows if str(r["ts_code"]) not in used]
        take, veto = pack_b_seats(
            leftover,
            book=book,
            budget=budgets[book],
            monday=monday,
            sells=sells,
            banned=banned,
            buyback=buyback,
            held=held,
            taken_codes=used,
        )
        packed[book] = take
        vetoes[book] = veto
        used.update(str(r["ts_code"]) for r in take)
    asof_s = str(asof.date())
    asof_key = asof_s.replace("-", "")
    scores = {str(r["ts_code"]): float(r.get("score_v3") or 0.0) for r in rows}
    eligible = {str(r["ts_code"]) for r in rows if r.get("eligible")}
    now_opens = collect_hard_now_opens(
        packed_c,
        packed,
        scores=scores,
        eligible=eligible,
    )
    now_live = hard_now_is_live(asof_key)
    # ★★ 2026-09-15 修：`refresh_after` 原为**写死的字面量 "20260911"**（两处），
    #   于是产物顶着当天的 asof、却声称「刷新于 9/11」⇒ 消费方无从判断它依据的是哪版计划。
    #   改为从 `PLAN`（monday_e_plan.json）现读来源日，并显式标出「依据的计划是否过期」。
    _plan_src, _plan_stale = _plan_provenance(asof_key)
    payload = {
        "asof": asof_s,
        "plan_source_asof": _plan_src,
        "plan_is_stale": _plan_stale,
        "n": len(rows),
        "rows": rows,
        "c_seats": packed_c,
        "c_veto": veto_c,
        "c_cap": {k: round(v, 0) for k, v in c_caps.items()},
        "b_seats": packed,
        "b_veto": vetoes,
        "b_budget": {k: round(v, 0) for k, v in budgets.items()},
        "promote_same_week": True,
        "execute_from": ABC_LIVE_FROM,
        "execute_now": False,
        "hard_now_live": bool(now_live and now_opens),
        "preview": not bool(now_live and now_opens),
        "refresh_after": _plan_src or "",
        "audit_only": not bool(now_live and now_opens),
        "writes_score_v3": False,
        "changes_monday_plan": False,
        "hard_now_opens": [
            {
                "book": r.get("book"),
                "ts_code": r.get("ts_code"),
                "name": r.get("name"),
                "shares": int(r.get("shares") or 0),
                "role": r.get("role") or ("core" if r.get("now_role") == "C" else "setup"),
                "now_role": r.get("now_role"),
                "lot_notional": float(r.get("c_notional") or r.get("lot_notional") or 0),
                "hard": True,
                "lg_consec": int(r.get("lg_consec") or 0),
                "score_v3": float(r.get("score_v3") or scores.get(str(r.get("ts_code") or ""), 0.0)),
            }
            for r in now_opens
        ],
    }

    def _q(rows_in: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "ts_code": r["ts_code"],
                "name": r["name"],
                "shares": r["shares"],
                "lot_notional": r.get("c_notional") or r.get("lot_notional"),
                "role": r.get("role"),
                "hard": bool(r.get("hard")),
                "lg_consec": int(r.get("lg_consec") or 0),
                "promote_same_week": bool(r.get("promote_same_week")),
            }
            for r in rows_in
        ]

    queue = {
        "asof": asof_key,
        "live_from": ABC_LIVE_FROM,
        "preview": True,
        "plan_source_asof": _plan_src,
        "plan_is_stale": _plan_stale,
        "refresh_after": _plan_src or "",
        "execute_now": False,
        "changes_monday_plan": False,
        "writes_score_v3": False,
        "promote_same_week": True,
        "core": {"aggressive": _q(packed_c["aggressive"]), "stable": _q(packed_c["stable"])},
        "setup": {"aggressive": _q(packed["aggressive"]), "stable": _q(packed["stable"])},
        "aggressive": _q(packed["aggressive"]),
        "stable": _q(packed["stable"]),
        "hard_now_opens": payload["hard_now_opens"],
        "note": "很好第三门周中可下，不被禁新开/等到9/14压掉。v2 普通旗仍 9/14 进 B。不写 score_v3。",
    }
    # G14（2026-09-27）：原来只跳周末（asof+1，weekday≥5 再加）⇒ 不认节假日，
    # 9/24 收盘后把执行日算成 20260925（中秋休市），计划落在休市日、当天无从执行。
    # 改走交易所日历；取不到时降级跳周末，但来源写进产物（不静默）。
    exec_key, exec_src = next_trade_day_with_source(asof_key)
    now_plan = {
        "asof": asof_key,
        "exec_date": exec_key,
        "exec_date_source": exec_src,
        "window": "14:30-14:50",
        "source": "hard_prewave_overrides_new_entry",
        "writes_score_v3": False,
        "execute_now": bool(now_live and now_opens),
        "open": payload["hard_now_opens"],
        "note": (
            "很好第三门（v2+连入≥3，且 eligible 或 score_v3≥0.40）下一交易日 14:30 下。"
            "闸门新建暂停 / 周中过密 / 等到 9/14 不挡。升势放量不是浪前。"
            "高波须 r7≥0。稳健禁 688。刚清禁买回仍有效。"
        ),
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    QUEUE.write_text(json.dumps(queue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    NOW_PLAN.write_text(json.dumps(now_plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(render_markdown(payload) + "\n", encoding="utf-8")
    return payload


def render_markdown(payload: dict[str, Any]) -> str:
    asof = payload.get("asof") or ""
    rows = payload.get("rows") or []
    c_seats = payload.get("c_seats") or {}
    seats = payload.get("b_seats") or {}
    veto = payload.get("b_veto") or {}
    veto_c = payload.get("c_veto") or {}
    budgets = payload.get("b_budget") or {}
    caps = payload.get("c_cap") or {}
    live = (
        "很好第三门下一交易日 14:30 下，不被禁新开束缚"
        if payload.get("hard_now_live")
        else "普通 v2 仍预演，9/14 才自动进 B"
    )
    now_rows = payload.get("hard_now_opens") or []
    lines = [
        f"# 主升浪前席 · {asof}",
        "",
        "> 很好第三门（v2+连入≥3，且 eligible 或 score_v3≥0.40）周中即可买。"
        "不被闸门新建暂停 / 周中过密 / 等到 9/14 压掉。"
        "仍过 14:30、高波 r7、手数、刚清禁买回、稳健禁 688。"
        "升势放量不是浪前。C 满不挤已有 C，降级 B。",
        f"> 不写 score_v3。周中买单认 `output/prewave_now_plan.json`。{live}。",
        "",
        f"浪前旗 {len(rows)} 只，其中第三门 {sum(1 for r in rows if r.get('hard'))} 只。"
        f"进取 C 单票上限 {float(caps.get('aggressive') or 0):,.0f}，"
        f"稳健 C 单票上限 {float(caps.get('stable') or 0):,.0f}。"
        f"进取 B 预算 {float(budgets.get('aggressive') or 0):,.0f}，"
        f"稳健 B 预算 {float(budgets.get('stable') or 0):,.0f}。",
        "",
        "## 周中即买（很好第三门）",
        "",
        "| 账本 | 角色 | 名称 | 代码 | 股数 | 金额 | 连入 | score_v3 |",
        "|---|---|---|---|---:|---:|---:|---:|",
    ]
    if now_rows:
        for r in now_rows:
            lines.append(
                f"| {'进取' if r.get('book')=='aggressive' else '稳健'} | "
                f"{r.get('now_role') or r.get('role')} | {r.get('name')} | {r.get('ts_code')} | "
                f"{int(r.get('shares') or 0)} | {float(r.get('lot_notional') or 0):,.0f} | "
                f"{int(r.get('lg_consec') or 0)} | {float(r.get('score_v3') or 0):.3f} |"
            )
    else:
        lines.append("| — | — | — | — | — | — | — | 无很好第三门 |")
    lines += [
        "",
        "## 当周晋 C（过第三门）",
        "",
        "| 账本 | 名称 | 代码 | 股数 | 金额 | 连入 |",
        "|---|---|---|---:|---:|---:|",
    ]
    any_c = False
    for book, label in (("aggressive", "进取"), ("stable", "稳健")):
        for r in c_seats.get(book) or []:
            any_c = True
            lines.append(
                f"| {label} | {r.get('name')} | {r.get('ts_code')} | "
                f"{int(r.get('shares') or 0)} | {float(r.get('c_notional') or 0):,.0f} | "
                f"{int(r.get('lg_consec') or 0)} |"
            )
    if not any_c:
        lines.append("| — | — | — | — | — | 无空席或无第三门 |")
    lines += [
        "",
        "## 可执行 B（最多 2 席）",
        "",
        "| 账本 | 名称 | 代码 | 股数 | 一手 | 3日大单 | 连入 | 第三门 |",
        "|---|---|---|---:|---:|---:|---:|---|",
    ]
    any_seat = False
    for book, label in (("aggressive", "进取"), ("stable", "稳健")):
        for r in seats.get(book) or []:
            any_seat = True
            lines.append(
                f"| {label} | {r.get('name')} | {r.get('ts_code')} | "
                f"{int(r.get('shares') or 0)} | {float(r.get('lot_notional') or 0):,.0f} | "
                f"{float(r.get('lg3') or 0):,.0f} | {int(r.get('lg_consec') or 0)} | "
                f"{'是' if r.get('hard') else '否'} |"
            )
    if not any_seat:
        lines.append("| — | — | — | — | — | — | — | 无过闸席位 |")
    lines += [
        "",
        "## 否决",
        "",
        "| 账本 | 名称 | 代码 | 一手 | 原因 |",
        "|---|---|---|---:|---|",
    ]
    seen: set[tuple[str, str]] = set()
    for book, label in (("aggressive", "进取"), ("stable", "稳健")):
        for r in list(veto_c.get(book) or []) + list(veto.get(book) or []):
            key = (label, str(r.get("ts_code")))
            if key in seen:
                continue
            seen.add(key)
            lines.append(
                f"| {label} | {r.get('name')} | {r.get('ts_code')} | "
                f"{float(r.get('lot_notional') or 0):,.0f} | {_why_zh(str(r.get('gate')))} |"
            )
    if not seen:
        lines.append("| — | — | — | — | — |")
    return "\n".join(lines)


def format_recap_section(as_of: str | None = None) -> str:
    try:
        payload = run()
        want = str(as_of or "").replace("-", "")[:8]
        got = str(payload.get("asof") or "").replace("-", "")[:8]
        extra = ""
        if want and got and want != got:
            extra = f"\n> 截面日期 {got}，复盘日 {want}。\n"
        body = render_markdown(payload)
        return extra + body.replace("# 主升浪前席", "## 主升浪前（周中认 prewave_now_plan）", 1)
    except Exception as exc:
        return (
            "## 主升浪前（周中认 prewave_now_plan）\n\n"
            f"> 生成失败：{exc}。可手动运行 `python feedback/prewave_setup_buys.py`。\n"
        )


def main() -> None:
    print(render_markdown(run()))
    print("wrote", OUT_MD)


if __name__ == "__main__":
    main()
