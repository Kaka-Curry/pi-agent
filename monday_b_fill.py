# -*- coding: utf-8 -*-
"""主升浪前执行缝：追涨硬否决 + 9/14 起 B 席自动写入。

不写 score_v3。不读生产文件。只被 monday_e_plan / prewave_setup_buys / 测试调用。
升势放量、全 A、无旗榜尾不进这里。很好第三门周中可下，见 HARD_UNLOCKS_NEW_ENTRY。
"""
from __future__ import annotations

from typing import Any

from execution_abc import ROLE_B, SETUP_MAX_NAMES

KIND_RANK = {"hard": 0, "lead": 1, "prewave": 2}

# 2026-09-09 kaka：很好第三门不被禁新开 / 等到 9/14 / 周中过密压掉。
HARD_UNLOCKS_NEW_ENTRY = True
HARD_MIN_SCORE = 0.40
HARD_NOW_FROM = "20260909"


def _codes_in_books(books: dict[str, Any], keys: tuple[str, ...] = ("keep", "open")) -> set[str]:
    out: set[str] = set()
    for book in ("aggressive", "stable"):
        block = books.get(book) or {}
        for key in keys:
            for row in block.get(key) or []:
                code = str(row.get("ts_code") or "").strip()
                if code:
                    out.add(code)
    return out


def _open_codes(books: dict[str, Any]) -> list[str]:
    seen: list[str] = []
    for book in ("aggressive", "stable"):
        for row in (books.get(book) or {}).get("open") or []:
            code = str(row.get("ts_code") or "").strip()
            if code and code not in seen:
                seen.append(code)
    return seen


def _b_open_count(block: dict[str, Any]) -> int:
    n = 0
    for row in block.get("open") or []:
        if str(row.get("role") or "") == ROLE_B:
            n += 1
    return n


def is_quality_hard(row: dict[str, Any]) -> bool:
    """第三门且（eligible 或主分≥0.40）才算很好浪前。升势放量直接否。

    主分优先 score_v4；缺列时回退 v3.7 legacy score_v3。
    """
    if str(row.get("kind") or "") == "accel":
        return False
    hard = bool(row.get("hard")) or str(row.get("kind") or "") == "hard"
    if not hard:
        return False
    if bool(row.get("eligible") or row.get("score_eligible_rank")):
        return True
    raw = row.get("score")
    if raw is None:
        raw = row.get("score_v4")
    if raw is None:
        raw = row.get("score_v3")
    try:
        score = float(raw or 0.0)
    except (TypeError, ValueError):
        score = 0.0
    return score >= HARD_MIN_SCORE


def collect_hard_now_opens(
    c_seats: dict[str, list] | None,
    b_seats: dict[str, list] | None,
    *,
    scores: dict[str, float] | None = None,
    eligible: set[str] | None = None,
) -> list[dict[str, Any]]:
    """从已打包席位抽出周中可下的很好第三门。v2 / 升势不进。"""
    scores = scores or {}
    eligible = eligible or set()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for book in ("aggressive", "stable"):
        for now_role, block in (("C", c_seats or {}), ("B", b_seats or {})):
            for row in block.get(book) or []:
                code = str(row.get("ts_code") or "").strip()
                if not code or code in seen:
                    continue
                rec = dict(row)
                rec["book"] = book
                rec["now_role"] = now_role
                if (
                    code in scores
                    and rec.get("score") is None
                    and rec.get("score_v4") is None
                    and rec.get("score_v3") is None
                ):
                    rec["score"] = scores[code]
                if code in eligible:
                    rec["eligible"] = True
                if not is_quality_hard(rec):
                    continue
                seen.add(code)
                out.append(rec)
    return out


def hard_now_is_live(asof: str | None) -> bool:
    """很好第三门从 HARD_NOW_FROM 起周中可下。不改 monday_e_plan 的 fill_b_opens。"""
    d = "".join(ch for ch in str(asof or "") if ch.isdigit())[:8]
    return bool(HARD_UNLOCKS_NEW_ENTRY and d and d >= HARD_NOW_FROM)


def sort_b_fill_candidates(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """第三门优先，再缩量回踩，再浪前 v2；同分用 score 高的。"""
    return sorted(
        rows,
        key=lambda r: (
            KIND_RANK.get(str(r.get("kind") or "prewave"), 9),
            -float(r.get("score") or 0.0),
            str(r.get("ts_code") or ""),
        ),
    )


def apply_chase_veto(plan: dict[str, Any], chase_codes: list[str] | set[str] | None) -> dict[str, Any]:
    """v3_lead_chase 进 do_not_open，并从 planned.open 剔除。发出第 1 名也不开。"""
    chase = {str(c).strip() for c in (chase_codes or []) if str(c).strip()}
    plan["chase_veto"] = sorted(chase)
    if not chase:
        return plan
    banned = [str(c) for c in (plan.get("do_not_open") or [])]
    for code in sorted(chase):
        if code not in banned:
            banned.append(code)
    plan["do_not_open"] = banned
    books = plan.get("planned") or {}
    stripped: list[dict[str, Any]] = []
    for book in ("aggressive", "stable"):
        block = books.get(book) or {}
        kept = []
        for row in block.get("open") or []:
            code = str(row.get("ts_code") or "").strip()
            if code in chase:
                stripped.append({**row, "book": book, "gate": "v3_lead_chase"})
            else:
                kept.append(row)
        block["open"] = kept
        books[book] = block
    plan["planned"] = books
    plan["planned_new_opens"] = _open_codes(books)
    plan["chase_stripped"] = stripped
    return plan


def fill_b_opens(
    plan: dict[str, Any],
    candidates: list[dict[str, Any]] | None,
    *,
    live: bool,
    held: set[str] | None = None,
    max_names: int = SETUP_MAX_NAMES,
) -> dict[str, Any]:
    """live 后把缩量 / 浪前未持有写入 B，每本账最多 max_names。不挤 C。不含 accel。"""
    added: list[dict[str, Any]] = []
    plan["b_fill"] = {"live": bool(live), "added": added, "max_names": int(max_names)}
    if not live:
        return plan
    banned = {str(c).strip() for c in (plan.get("do_not_open") or [])}
    occupied = set(held or [])
    books = plan.setdefault("planned", {})
    occupied |= _codes_in_books(books)
    ranked = sort_b_fill_candidates(list(candidates or []))
    for book in ("aggressive", "stable"):
        block = books.setdefault(book, {})
        opens = list(block.get("open") or [])
        n_b = _b_open_count({"open": opens})
        for row in ranked:
            if n_b >= max_names:
                break
            code = str(row.get("ts_code") or "").strip()
            kind = str(row.get("kind") or "")
            if kind not in KIND_RANK:
                continue
            if not code or code in banned or code in occupied:
                continue
            if book == "stable" and code.startswith("688"):
                continue
            rec: dict[str, Any] = {
                "ts_code": code,
                "name": str(row.get("name") or ""),
                "role": ROLE_B,
                "source": str(row.get("kind") or "setup"),
            }
            shares = int(row.get("shares") or 0)
            if shares > 0:
                rec["shares"] = shares
            opens.append(rec)
            occupied.add(code)
            added.append({**rec, "book": book})
            n_b += 1
        block["open"] = opens
        books[book] = block
    plan["planned"] = books
    plan["planned_new_opens"] = _open_codes(books)
    plan["b_fill"]["added"] = added
    return plan
