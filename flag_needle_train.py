# -*- coding: utf-8 -*-
"""旗×针组合 × 位置/趋势条件 联合训练。

上一轮分开搜：tracker 只搜针、conditions 只切特点。本轮把两者 AND 起来。
audit-only。样本内 gap 定榜，对照窗只汇报。不写回 score_v3。

用法：
  .venv/bin/python flag_needle_train.py
  .venv/bin/python flag_needle_train.py --date 20260908
"""
from __future__ import annotations

import argparse
import itertools
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from flag_needle_conditions import (
    COND_BY_ID,
    CONDITIONS,
    attach_location,
    condition_mask,
)
from flag_needle_lens import (
    ENRICHED,
    RECIPE_BY_FLAG,
    _iso,
    _load_enriched,
    _yyyymmdd,
    latest_trade_date,
)
from flag_needle_tracker import (
    MIN_N_IS,
    MIN_N_OOS,
    TRACK_FLAGS,
    _as_bool,
    _mean,
    _mean_zh,
    candidate_combos,
    combo_id,
    combo_zh,
    date_split,
    eval_combo,
    fill_fwd_5d,
    keep_mask,
    load_ledger,
    pick_winners,
    purge_is_overlap,
)

ROOT = Path(__file__).resolve().parent
OUT_JSON = ROOT / "output" / "flag_needle_train.json"
OUT_MD = ROOT / "output" / "flag_needle_train.md"
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"

# 针组合已经覆盖「哪根针」；联合训练只叠位置/趋势/提前柱翻（不与针重复计）
JOINT_COND_IDS = (
    "adx_chop",
    "adx_up",
    "adx_dn",
    "near_ma20",
    "below_ma20",
    "above_ma20",
    "extended",
    "ret20_down",
    "hist_buy",
    "hist_buy_macd_not_buy",
)
JOINT_CONDS: list[tuple[str, str, Any]] = [
    (cid, zh, fn) for cid, zh, fn in CONDITIONS if cid in JOINT_COND_IDS
]
if {c[0] for c in JOINT_CONDS} != set(JOINT_COND_IDS):
    missing = set(JOINT_COND_IDS) - {c[0] for c in JOINT_CONDS}
    raise RuntimeError(f"JOINT_COND_IDS 未对齐 CONDITIONS: {sorted(missing)}")


def combo_cond_overlap(kind: str, needles: tuple[str, ...] | list[str], cond_id: str) -> bool:
    """Skip AND that the needle already implies, not every same-column pair."""
    ns = set(needles)
    if cond_id in ("adx_chop", "adx_up", "adx_dn") and "ADX" in ns:
        return True
    if cond_id in ("hist_buy", "hist_not_sell", "hist_buy_macd_not_buy") and "MACD_Trend" in ns:
        return True
    if cond_id == "hist_buy_macd_not_buy" and kind == "buy" and "MACD" in ns:
        return True
    return False


PREWAVE_FLAGS = {"v3_prewave_setup", "v3_prewave_hard"}
CORE_NEEDLES = ("OBV", "MACD", "MACD_Trend", "Momentum")
FEASIBLE_COND_IDS = (
    "adx_dn",
    "adx_chop",
    "near_ma20",
    "above_ma20",
    "below_ma20",
    "ret20_down",
    "hist_buy",
    "hist_buy_macd_not_buy",
)
MIN_OOS_RET = 0.01
MIN_FOLD_N = 12
MIN_FOLD_PASS = 2
CONFLICT_PAIRS = (
    frozenset({"adx_up", "adx_dn"}),
    frozenset({"adx_up", "adx_chop"}),
    frozenset({"adx_dn", "adx_chop"}),
    frozenset({"below_ma20", "above_ma20"}),
    frozenset({"extended", "near_ma20"}),
    frozenset({"hist_buy", "hist_buy_macd_not_buy"}),
)


def as_cond_ids(cond_id: Any) -> tuple[str, ...]:
    if isinstance(cond_id, (list, tuple)):
        return tuple(str(x) for x in cond_id if x)
    if cond_id is None or cond_id == "":
        return ()
    return (str(cond_id),)


def conds_conflict(cids: tuple[str, ...] | list[str]) -> bool:
    s = set(cids)
    if len(s) != len(cids):
        return True
    return any(p <= s for p in CONFLICT_PAIRS)


def flag_meaning_ok(flag: str, cond_ids: list[str] | tuple[str, ...]) -> bool:
    cs = set(cond_ids)
    if flag in PREWAVE_FLAGS and (cs & {"adx_up", "below_ma20", "extended"}):
        return False
    return True


def is_feasible(rec: dict[str, Any]) -> bool:
    if not rec.get("stands"):
        return False
    if (rec.get("mean_oos") or 0) < MIN_OOS_RET:
        return False
    if (rec.get("n_oos") or 0) < MIN_N_OOS:
        return False
    if (rec.get("gap_is") or 0) <= 0 or (rec.get("gap_oos") or 0) <= 0:
        return False
    cids = rec.get("cond_ids") or as_cond_ids(rec.get("cond_id"))
    if not flag_meaning_ok(str(rec.get("flag") or ""), cids):
        return False
    if not rec.get("wf_ok"):
        return False
    return True


def expanding_folds(dates: list[str], n_blocks: int = 4) -> list[tuple[set[str], set[str]]]:
    uniq = sorted({str(d)[:10] for d in dates})
    n = len(uniq)
    if n < n_blocks * 4:
        return []
    edges = [int(round(n * i / n_blocks)) for i in range(n_blocks + 1)]
    folds: list[tuple[set[str], set[str]]] = []
    for i in range(1, n_blocks):
        is_d = set(uniq[: edges[i]])
        oos_d = set(uniq[edges[i] : edges[i + 1]])
        if not is_d or not oos_d:
            continue
        is_d = purge_is_overlap(is_d, oos_d, uniq)
        if is_d and oos_d:
            folds.append((is_d, oos_d))
    return folds


def two_holdouts(
    dates: list[str],
    calendar: list[str] | None = None,
) -> tuple[set[str], set[str], set[str]]:
    """前 50% 定榜；中间 25% 与最后 25% 两段对照。后窗不吃前窗 +5 标签。"""
    uniq = sorted({str(d)[:10] for d in dates})
    n = len(uniq)
    if n < 24:
        return set(), set(), set()
    cut1 = max(8, int(round(n * 0.50)))
    cut2 = max(cut1 + 4, int(round(n * 0.75)))
    cut2 = min(cut2, n - 4)
    is_d = set(uniq[:cut1])
    oos1 = set(uniq[cut1:cut2])
    oos2 = set(uniq[cut2:])
    cal = [str(d)[:10] for d in calendar] if calendar else uniq
    is_d = purge_is_overlap(is_d, oos1 | oos2, cal)
    oos1 = purge_is_overlap(oos1, oos2, cal)
    return is_d, oos1, oos2


def cond_set_zh(cids: tuple[str, ...]) -> str:
    parts = []
    for cid in cids:
        if cid in COND_BY_ID:
            parts.append(COND_BY_ID[cid][0])
        else:
            parts.append(cid)
    return " × ".join(parts)


def candidate_cond_sets() -> list[tuple[str, ...]]:
    singles = [(cid,) for cid in FEASIBLE_COND_IDS]
    duals = [
        pair
        for pair in itertools.combinations(FEASIBLE_COND_IDS, 2)
        if not conds_conflict(pair)
    ]
    return singles + duals


def walk_forward_recipe(
    work: pd.DataFrame,
    kind: str,
    needles: tuple[str, ...],
    cids: tuple[str, ...],
    folds: list[tuple[set[str], set[str]]],
) -> dict[str, Any]:
    if work.empty or not folds:
        return {"folds_pass": 0, "n_folds": 0, "wf_ok": False, "folds": []}
    dcol = work["trade_date"].astype(str).str[:10]
    fwd = pd.to_numeric(work["fwd_5d"], errors="coerce")
    mask = keep_mask(work, needles, kind)
    for cid in cids:
        mask &= condition_mask(work, cid)
    n_pass = 0
    fold_rows: list[dict[str, Any]] = []
    for is_d, oos_d in folds:
        oos_m = dcol.isin(oos_d)
        oos_fwd = fwd.loc[oos_m]
        oos_s = eval_combo(oos_fwd, mask.loc[oos_m], None) if oos_m.any() else {"n": 0, "mean_5d": None, "gap": None}
        ok = (
            oos_s["mean_5d"] is not None
            and oos_s["mean_5d"] > 0
            and oos_s["n"] >= MIN_FOLD_N
        )
        n_pass += int(ok)
        fold_rows.append({"n": oos_s["n"], "mean": oos_s["mean_5d"], "ok": bool(ok)})
    return {
        "folds_pass": n_pass,
        "n_folds": len(folds),
        "wf_ok": n_pass >= MIN_FOLD_PASS,
        "folds": fold_rows,
    }


def _mask_sig(rec: dict[str, Any]) -> tuple[Any, ...]:
    mean = rec.get("mean_oos")
    mean_r = round(float(mean), 6) if mean is not None else None
    return (
        tuple(rec.get("needles") or []),
        tuple(rec.get("cond_ids") or []),
        rec.get("n_oos"),
        mean_r,
    )


def pick_feasible(rows: list[dict[str, Any]], k: int = 2) -> list[dict[str, Any]]:
    ok = [r for r in rows if r.get("feasible")]
    ok.sort(
        key=lambda r: (
            len(r.get("needles") or []) + len(r.get("cond_ids") or []),
            0 if r.get("kind") == "buy" else 1,
            -(r.get("mean_oos") or 0),
            -(r.get("n_oos") or 0),
        )
    )
    kept: list[dict[str, Any]] = []
    seen_sig: set[tuple[Any, ...]] = set()
    for rec in ok:
        sig = _mask_sig(rec)
        if sig in seen_sig:
            continue
        needles = set(rec.get("needles") or [])
        conds = set(rec.get("cond_ids") or [])
        dominated = False
        for prev in kept:
            pn, pc = set(prev.get("needles") or []), set(prev.get("cond_ids") or [])
            if pn <= needles and pc <= conds and (pn, pc) != (needles, conds):
                if (rec.get("mean_oos") or 0) < (prev.get("mean_oos") or 0) + 0.01:
                    dominated = True
                    break
        if dominated:
            continue
        seen_sig.add(sig)
        kept.append(rec)
        if len(kept) >= k:
            break
    return kept


def search_flag_feasible(
    df: pd.DataFrame,
    flag: str,
    *,
    is_dates: set[str],
    oos_dates: set[str],
    folds: list[tuple[set[str], set[str]]],
) -> list[dict[str, Any]]:
    if flag not in df.columns:
        return []
    work = df.loc[_as_bool(df[flag])].copy()
    if work.empty or "fwd_5d" not in work.columns:
        return []
    fwd = pd.to_numeric(work["fwd_5d"], errors="coerce")
    work = work.loc[np.isfinite(fwd.to_numpy())]
    if work.empty:
        return []
    dcol = work["trade_date"].astype(str).str[:10]
    is_m = dcol.isin(is_dates)
    oos_m = dcol.isin(oos_dates)
    is_fwd = pd.to_numeric(work.loc[is_m, "fwd_5d"], errors="coerce")
    oos_fwd = pd.to_numeric(work.loc[oos_m, "fwd_5d"], errors="coerce")
    base_is = _mean(is_fwd)
    base_oos = _mean(oos_fwd)
    rows: list[dict[str, Any]] = []
    for kind, needles in candidate_combos(CORE_NEEDLES):
        combo_m = keep_mask(work, needles, kind)
        for cids in candidate_cond_sets():
            if any(combo_cond_overlap(kind, needles, cid) for cid in cids):
                continue
            if not flag_meaning_ok(flag, cids):
                continue
            mask = combo_m
            for cid in cids:
                mask = mask & condition_mask(work, cid)
            is_s = (
                eval_combo(is_fwd, mask.loc[is_m], base_is)
                if is_m.any()
                else {"n": 0, "mean_5d": None, "gap": None}
            )
            if is_s["n"] < MIN_N_IS:
                continue
            oos_s = (
                eval_combo(oos_fwd, mask.loc[oos_m], base_oos)
                if oos_m.any()
                else {"n": 0, "mean_5d": None, "gap": None}
            )
            stands = (
                is_s["gap"] is not None
                and is_s["gap"] > 0
                and oos_s["gap"] is not None
                and oos_s["gap"] > 0
                and oos_s["mean_5d"] is not None
                and oos_s["mean_5d"] > 0
                and oos_s["n"] >= MIN_N_OOS
            )
            zh = cond_set_zh(cids)
            rec: dict[str, Any] = {
                "flag": flag,
                "label": RECIPE_BY_FLAG[flag]["label"],
                "kind": kind,
                "needles": list(needles),
                "cond_id": "+".join(cids),
                "cond_ids": list(cids),
                "cond_zh": zh,
                "combo": recipe_id(kind, needles, "+".join(cids)),
                "combo_zh": recipe_zh(kind, needles, zh),
                "n_is": is_s["n"],
                "mean_is": is_s["mean_5d"],
                "gap_is": is_s["gap"],
                "n_oos": oos_s["n"],
                "mean_oos": oos_s["mean_5d"],
                "gap_oos": oos_s["gap"],
                "n_flag_is": int(is_m.sum()),
                "n_flag_oos": int(oos_m.sum()),
                "base_is": base_is,
                "base_oos": base_oos,
                "stands": bool(stands),
            }
            rec.update(walk_forward_recipe(work, kind, needles, cids, folds))
            rec["feasible"] = is_feasible(rec)
            rows.append(rec)
    rows.sort(
        key=lambda r: (
            not r.get("feasible"),
            -(r.get("mean_oos") if r.get("mean_oos") is not None else -999),
            -(r.get("n_oos") or 0),
        )
    )
    return rows


def recipe_id(kind: str, needles: tuple[str, ...] | list[str], cond_id: str) -> str:
    return f"{combo_id(kind, tuple(needles))}|{cond_id}"


def recipe_zh(kind: str, needles: tuple[str, ...] | list[str], cond_zh: str) -> str:
    return f"{combo_zh(kind, tuple(needles))} × {cond_zh}"


def joint_mask(
    df: pd.DataFrame,
    kind: str,
    needles: tuple[str, ...] | list[str],
    cond_id: Any,
) -> pd.Series:
    m = keep_mask(df, tuple(needles), kind)
    extra = as_cond_ids(cond_id)
    for cid in extra:
        m = m & condition_mask(df, cid)
    return m


def match_recipe(df: pd.DataFrame, rec: dict[str, Any]) -> bool:
    if df.empty:
        return False
    cids = rec.get("cond_ids") or rec.get("cond_id")
    m = joint_mask(df, str(rec["kind"]), list(rec["needles"]), cids)
    return bool(m.iloc[0]) if len(m) else False


def search_flag_joint(
    df: pd.DataFrame,
    flag: str,
    *,
    is_dates: set[str],
    oos_dates: set[str],
) -> list[dict[str, Any]]:
    if flag not in df.columns:
        return []
    work = df.loc[_as_bool(df[flag])].copy()
    if work.empty or "fwd_5d" not in work.columns:
        return []
    fwd = pd.to_numeric(work["fwd_5d"], errors="coerce")
    work = work.loc[np.isfinite(fwd.to_numpy())]
    if work.empty:
        return []
    dcol = work["trade_date"].astype(str).str[:10]
    is_m = dcol.isin(is_dates)
    oos_m = dcol.isin(oos_dates)
    is_fwd = pd.to_numeric(work.loc[is_m, "fwd_5d"], errors="coerce")
    oos_fwd = pd.to_numeric(work.loc[oos_m, "fwd_5d"], errors="coerce")
    base_is = _mean(is_fwd)
    base_oos = _mean(oos_fwd)
    rows: list[dict[str, Any]] = []
    for kind, needles in candidate_combos():
        combo_m = keep_mask(work, needles, kind)
        for cid, zh, _fn in JOINT_CONDS:
            if combo_cond_overlap(kind, needles, cid):
                continue
            mask = combo_m & condition_mask(work, cid)
            is_s = (
                eval_combo(is_fwd, mask.loc[is_m], base_is)
                if is_m.any()
                else {"n": 0, "mean_5d": None, "gap": None}
            )
            oos_s = (
                eval_combo(oos_fwd, mask.loc[oos_m], base_oos)
                if oos_m.any()
                else {"n": 0, "mean_5d": None, "gap": None}
            )
            if is_s["n"] < MIN_N_IS:
                continue
            stands = (
                is_s["gap"] is not None
                and is_s["gap"] > 0
                and oos_s["gap"] is not None
                and oos_s["gap"] > 0
                and oos_s["mean_5d"] is not None
                and oos_s["mean_5d"] > 0
                and oos_s["n"] >= MIN_N_OOS
            )
            rows.append(
                {
                    "flag": flag,
                    "label": RECIPE_BY_FLAG[flag]["label"],
                    "kind": kind,
                    "needles": list(needles),
                    "cond_id": cid,
                    "cond_zh": zh,
                    "combo": recipe_id(kind, needles, cid),
                    "combo_zh": recipe_zh(kind, needles, zh),
                    "n_is": is_s["n"],
                    "mean_is": is_s["mean_5d"],
                    "gap_is": is_s["gap"],
                    "n_oos": oos_s["n"],
                    "mean_oos": oos_s["mean_5d"],
                    "gap_oos": oos_s["gap"],
                    "n_flag_is": int(is_m.sum()),
                    "n_flag_oos": int(oos_m.sum()),
                    "base_is": base_is,
                    "base_oos": base_oos,
                    "stands": bool(stands),
                }
            )
    rows.sort(
        key=lambda r: (
            r["gap_is"] is None,
            -(r["gap_is"] if r["gap_is"] is not None else -999),
            -(r["n_is"] or 0),
        )
    )
    return rows


def _load_holdings() -> list[dict[str, str]]:
    if not HOLDINGS_PATH.is_file():
        return []
    data = json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))
    out: list[dict[str, str]] = []
    for book in ("aggressive", "stable"):
        for h in (data.get(book) or {}).get("holdings") or []:
            code = str(h.get("ts_code") or "").upper()
            if not code:
                continue
            out.append(
                {
                    "ts_code": code,
                    "name": str(h.get("name") or ""),
                    "book": "进取" if book == "aggressive" else "稳健",
                    "role": str(h.get("role") or ""),
                }
            )
    return out


def apply_live(
    ledger: pd.DataFrame,
    asof: str,
    winners: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    day = str(asof)[:10]
    today = ledger.loc[ledger["trade_date"].astype(str).str[:10] == day].copy()
    holdings = _load_holdings()
    hold_codes = {h["ts_code"] for h in holdings}
    live_hits: list[dict[str, Any]] = []
    hold_hits: list[dict[str, Any]] = []
    if today.empty:
        return {"live": [], "holdings": [], "n_today": 0}

    for flag in TRACK_FLAGS:
        recs = winners.get(flag) or []
        if not recs or flag not in today.columns:
            continue
        flagged = today.loc[_as_bool(today[flag])]
        if flagged.empty:
            continue
        label = RECIPE_BY_FLAG[flag]["label"]
        for rec in recs:
            mask = joint_mask(
                flagged,
                rec["kind"],
                rec["needles"],
                rec.get("cond_ids") or rec.get("cond_id"),
            )
            hit = flagged.loc[mask]
            for _, row in hit.iterrows():
                item = {
                    "flag": flag,
                    "label": label,
                    "combo_zh": rec.get("combo_zh"),
                    "stands": bool(rec.get("stands")),
                    "ts_code": str(row.get("ts_code") or ""),
                    "name": str(row.get("name") or ""),
                }
                live_hits.append(item)
                if item["ts_code"] in hold_codes:
                    book = next((h for h in holdings if h["ts_code"] == item["ts_code"]), {})
                    hold_hits.append({**item, **book})
    return {
        "live": live_hits[:40],
        "holdings": hold_hits,
        "n_today": int(len(today)),
        "n_live": len(live_hits),
    }


def render_markdown(payload: dict[str, Any]) -> str:
    asof = payload.get("asof") or ""
    n_led = payload.get("n_ledger", 0)
    n_exp = payload.get("n_expired", 0)
    n_stand = payload.get("n_stands", 0)
    lines = [
        "## 旗×针×条件联合训练（audit-only）",
        "",
        f"> 数据日 **{asof}** ｜ 账本 {n_led} 行 ｜ 5d 已到期 {n_exp} ｜ "
        f"对照仍同向 {n_stand} 条 ｜ 可行 {payload.get('n_feasible', 0)} 条 ｜ "
        "样本内定榜 / 对照只读 ｜ **不写回 score_v3**",
        "",
        "可行门（事先写死）：前 50% 定榜；中间 25% 与最后 25% 两段对照都要 5 日为正且 n≥12；"
        "合并对照 5 日 ≥+1%、n≥20、相对同旗为正；浪前不叠 ADX 多头/跌破 MA20/乖离>8%。",
        "",
        "### 切实可行",
        "",
        "| 旗 | 配方 | 对照n | 对照5d | vs旗 | 时间折 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    feasible = payload.get("feasible") or {}
    any_feas = False
    for flag in TRACK_FLAGS:
        label = RECIPE_BY_FLAG[flag]["label"]
        rows = feasible.get(flag) or []
        if not rows:
            continue
        any_feas = True
        for rec in rows:
            wf = f"{rec.get('folds_pass', 0)}/{rec.get('n_folds', 0)}"
            lines.append(
                f"| {label} | {rec.get('combo_zh')} | {rec.get('n_oos', 0)} | "
                f"{_mean_zh(rec.get('mean_oos'))} | {_mean_zh(rec.get('gap_oos'))} | {wf} |"
            )
    if not any_feas:
        lines.append("| — | 没有配方同时过经济门、时间折和旗义 | — | — | — | — |")

    lines += [
        "",
        "针组合叠在位置/趋势上。样本内 gap 定榜；对照窗 gap 只汇报。",
        "",
        "### 样本内领先且对照同向",
        "",
        "| 旗 | 配方 | 对照n | 对照5d | vs旗 | 样本内差 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    confirmed = payload.get("confirmed") or {}
    any_stand = False
    for flag in TRACK_FLAGS:
        label = RECIPE_BY_FLAG[flag]["label"]
        stands = confirmed.get(flag) or []
        if not stands:
            continue
        any_stand = True
        for rec in stands:
            lines.append(
                f"| {label} | {rec.get('combo_zh')} | {rec.get('n_oos', 0)} | "
                f"{_mean_zh(rec.get('mean_oos'))} | {_mean_zh(rec.get('gap_oos'))} | "
                f"{_mean_zh(rec.get('gap_is'))} |"
            )
    if not any_stand:
        lines.append("| — | 对照窗没有同向配方 | — | — | — | — |")

    lines += [
        "",
        "### 样本内领先（对照可能翻车，只记账）",
        "",
        "| 旗 | 配方 | 对照n | 对照5d | vs旗 | 样本内差 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    winners = payload.get("winners") or {}
    any_row = False
    for flag in TRACK_FLAGS:
        label = RECIPE_BY_FLAG[flag]["label"]
        rows = winners.get(flag) or []
        if not rows:
            lines.append(f"| {label} | — | — | — | — | 样本不足 |")
            continue
        for rec in rows:
            any_row = True
            mark = rec.get("combo_zh")
            if rec.get("stands"):
                mark = f"{mark} ·对照同向"
            lines.append(
                f"| {label} | {mark} | {rec.get('n_oos', 0)} | "
                f"{_mean_zh(rec.get('mean_oos'))} | {_mean_zh(rec.get('gap_oos'))} | "
                f"{_mean_zh(rec.get('gap_is'))} |"
            )
    if not any_row:
        lines += ["", "> 样本内还不够，先记账。"]

    live = payload.get("live") or {}
    hold_hits = live.get("holdings") or []
    live_hits = live.get("live") or []
    lines += ["", "### 当日命中可行配方（记账，不是买单）", ""]
    if hold_hits:
        lines.append("持仓命中：")
        for h in hold_hits:
            lines.append(
                f"- {h.get('book')} {h.get('name')} {h.get('ts_code')} · "
                f"{h.get('label')} · {h.get('combo_zh')}"
            )
    else:
        lines.append("持仓没有命中可行配方。")
    if live_hits:
        names = []
        seen = set()
        for h in live_hits:
            key = h.get("ts_code")
            if key in seen:
                continue
            seen.add(key)
            names.append(f"{h.get('name')}（{h.get('label')}）")
            if len(names) >= 12:
                break
        lines.append("池内命中（最多 12）：" + "、".join(names))
    else:
        lines.append("当日旗上没有命中可行配方。")

    err = payload.get("error")
    if err:
        lines += ["", f"> 警告：{err}"]
    lines += ["", "不改 monday_e_plan，不写 score_v3。", ""]
    return "\n".join(lines)


def run(*, asof: str | None = None) -> dict[str, Any]:
    d = latest_trade_date(asof)
    warnings: list[str] = []
    ledger = load_ledger()
    if ledger.empty:
        warnings.append("账本空，先跑 flag_needle_tracker.py")
        payload = {
            "asof": _iso(d),
            "error": "; ".join(warnings),
            "winners": {},
            "ranked": {},
            "live": {"live": [], "holdings": [], "n_today": 0},
            "n_ledger": 0,
            "n_expired": 0,
            "n_stands": 0,
            "n_feasible": 0,
            "confirmed": {},
            "feasible": {},
            "writes_main_chain": False,
        }
        OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
        OUT_JSON.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        OUT_MD.write_text(render_markdown(payload), encoding="utf-8")
        return payload

    prices = _load_enriched() if ENRICHED.is_file() else pd.DataFrame()
    if prices.empty:
        warnings.append("enriched 缺失，无乖离切片")
    else:
        ledger = fill_fwd_5d(ledger, prices)
        ledger = attach_location(ledger, prices)
        if "bias_ma20" not in ledger.columns or "ret_20d" not in ledger.columns:
            warnings.append("enriched 无 bias_ma20/ret_20d，位置条件全空")

    fwd_num = pd.to_numeric(ledger["fwd_5d"], errors="coerce")
    expired = ledger.loc[np.isfinite(fwd_num.to_numpy())]
    dates = expired["trade_date"].astype(str).tolist() if not expired.empty else []
    calendar = (
        prices["trade_date"].astype(str).str[:10].tolist()
        if not prices.empty and "trade_date" in prices.columns
        else dates
    )
    is_dates, oos_dates = date_split(dates)
    is_dates = purge_is_overlap(is_dates, oos_dates, calendar)
    feas_is, oos1, oos2 = two_holdouts(dates, calendar)
    feas_oos = oos1 | oos2
    feas_folds = [(feas_is, oos1), (feas_is, oos2)] if feas_is and oos1 and oos2 else []
    ranked: dict[str, list[dict[str, Any]]] = {}
    winners: dict[str, list[dict[str, Any]]] = {}
    n_stands = 0
    confirmed: dict[str, list[dict[str, Any]]] = {}
    feasible: dict[str, list[dict[str, Any]]] = {}
    n_feasible = 0
    for flag in TRACK_FLAGS:
        rows = search_flag_joint(expired, flag, is_dates=is_dates, oos_dates=oos_dates)
        ranked[flag] = rows[:12]
        win = pick_winners(rows)
        winners[flag] = win
        conf = [r for r in rows if r.get("stands")]
        conf.sort(key=lambda r: (-(r.get("gap_is") or 0), -(r.get("n_is") or 0)))
        confirmed[flag] = conf[:3]
        n_stands += sum(1 for r in rows if r.get("stands"))
        feas_rows = search_flag_feasible(
            expired, flag, is_dates=feas_is, oos_dates=feas_oos, folds=feas_folds
        )
        picked = pick_feasible(feas_rows)
        feasible[flag] = picked
        n_feasible += len(picked)

    live = apply_live(ledger, _iso(d), feasible)
    payload = {
        "asof": _iso(d),
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "writes_main_chain": False,
        "audit_only": True,
        "n_ledger": int(len(ledger)),
        "n_expired": int(len(expired)),
        "n_is_dates": len(is_dates),
        "n_oos_dates": len(oos_dates),
        "n_stands": int(n_stands),
        "n_feasible": int(n_feasible),
        "winners": winners,
        "confirmed": confirmed,
        "feasible": feasible,
        "ranked": ranked,
        "live": live,
        "error": "; ".join(warnings) if warnings else None,
        "select_on": "gap_is",
        "report_on": "gap_oos",
        "joint_conds": list(JOINT_COND_IDS),
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    OUT_MD.write_text(render_markdown(payload), encoding="utf-8")
    return payload


def format_recap_section(as_of: str | None = None) -> str:
    try:
        return render_markdown(run(asof=_yyyymmdd(as_of) if as_of else None))
    except Exception as exc:
        return (
            "## 旗×针×条件联合训练（audit-only）\n\n"
            f"> 生成失败：{exc}。可手动运行 `python flag_needle_train.py`。\n"
        )


def main() -> None:
    p = argparse.ArgumentParser(description="旗×针×条件联合训练（不改 score_v3）")
    p.add_argument("--date", default=None)
    p.add_argument("--section", action="store_true")
    args = p.parse_args()
    if args.section:
        print(format_recap_section(args.date))
        return
    payload = run(asof=args.date)
    print(render_markdown(payload))
    print(f"wrote {OUT_MD}")


if __name__ == "__main__":
    main()
