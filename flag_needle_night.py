# -*- coding: utf-8 -*-
"""过夜旗×针训练心跳：事先写死的稳健切片，不写 score_v3。

用法：
  .venv/bin/python flag_needle_night.py --tick
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from flag_needle_conditions import attach_location
from flag_needle_lens import ENRICHED, _load_enriched
from flag_needle_train import (
    MIN_OOS_RET,
    joint_mask,
    two_holdouts,
)
from flag_needle_tracker import (
    MIN_N_OOS,
    TRACK_FLAGS,
    _as_bool,
    _mean,
    _mean_zh,
    eval_combo,
    fill_fwd_5d,
    load_ledger,
)

ROOT = Path(__file__).resolve().parent
OUT_JSON = ROOT / "output" / "flag_needle_night.json"
OUT_MD = ROOT / "output" / "flag_needle_night.md"
TRAIN_JSON = ROOT / "output" / "flag_needle_train.json"
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"

STOP_AT = datetime(2026, 9, 9, 7, 0, 0)
MAX_TICKS = 36
QUEUE = (
    "kcb_split",
    "near_miss_lead",
    "holdings_hist",
    "fold_balance",
    "prewave_non_kcb",
    "weekday_split",
    "washout_overlap",
    "cyb_prewave",
    "washout_trim_tail",
    "washout_non_kcb_search",
    "main_prewave",
    "washout_name_conc",
    "washout_materials",
    "native_board_split",
    "washout_and",
    "lead_non_kcb",
    "live_native",
    "and_trim_tail",
    "and_board_split",
    "live_and",
    "live_macd",
    "cyb_washout_search",
    "douyin_hist_washout",
)


NATIVE_WASH = {
    "kind": "ex",
    "needles": ["OBV"],
    "cond_ids": ["near_ma20"],
    "combo_zh": "排除OBV卖 × 贴近MA20(|bias|≤5%)",
}
APPLIED_WASH = {
    "kind": "buy",
    "needles": ["MACD"],
    "cond_ids": ["ret20_down"],
    "combo_zh": "要求MACD买 × 20日跌幅≥15%",
}


def is_kcb(ts_code: Any) -> bool:
    return str(ts_code or "").upper().startswith("688")


def is_cyb(ts_code: Any) -> bool:
    return str(ts_code or "").upper().startswith("300") or str(ts_code or "").upper().startswith("301")


def is_main(ts_code: Any) -> bool:
    return not is_kcb(ts_code) and not is_cyb(ts_code)


def should_stop(now: datetime, state: dict[str, Any]) -> tuple[bool, str]:
    if now >= STOP_AT:
        return True, "到点 09-09 07:00，过夜停"
    if int(state.get("ticks") or 0) >= MAX_TICKS:
        return True, f"达到 {MAX_TICKS} 轮上限"
    return False, ""


def pending_jobs(state: dict[str, Any]) -> list[str]:
    done = set(state.get("done") or [])
    return [j for j in QUEUE if j not in done]


def _load_state() -> dict[str, Any]:
    if OUT_JSON.is_file():
        return json.loads(OUT_JSON.read_text(encoding="utf-8"))
    return {
        "started_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "ticks": 0,
        "done": [],
        "queue": list(QUEUE),
        "findings": [],
        "stop": False,
        "stop_reason": None,
        "writes_main_chain": False,
        "audit_only": True,
    }


def _save(state: dict[str, Any]) -> None:
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    OUT_MD.write_text(_render(state), encoding="utf-8")


def _render(state: dict[str, Any]) -> str:
    lines = [
        "## 过夜旗×针训练（audit-only）",
        "",
        f"> 开始 {state.get('started_at')} ｜ 已跑 {state.get('ticks', 0)} 轮 ｜ "
        f"{'已停：' + (state.get('stop_reason') or '') if state.get('stop') else '还在跑'} ｜ "
        "**不写回 score_v3**",
        "",
    ]
    for f in state.get("findings") or []:
        lines += [f"### {f.get('id')}", "", f.get("md") or "", ""]
    if not state.get("findings"):
        lines += ["还没有切片结论。", ""]
    lines += ["不改 monday_e_plan，不写 score_v3。", ""]
    return "\n".join(lines)


def _prepared_ledger() -> tuple[pd.DataFrame, list[str]]:
    ledger = load_ledger()
    if ledger.empty:
        return ledger, []
    prices = _load_enriched() if ENRICHED.is_file() else pd.DataFrame()
    if not prices.empty:
        ledger = fill_fwd_5d(ledger, prices)
        ledger = attach_location(ledger, prices)
        calendar = prices["trade_date"].astype(str).str[:10].tolist()
    else:
        calendar = ledger["trade_date"].astype(str).tolist()
    return ledger, calendar


def _expired(ledger: pd.DataFrame) -> pd.DataFrame:
    if ledger.empty or "fwd_5d" not in ledger.columns:
        return ledger
    fwd = pd.to_numeric(ledger["fwd_5d"], errors="coerce")
    return ledger.loc[np.isfinite(fwd.to_numpy())]


def _eval_recipe(
    work: pd.DataFrame,
    rec: dict[str, Any],
    is_dates: set[str],
    oos_dates: set[str],
) -> dict[str, Any]:
    if work.empty:
        return {"n_oos": 0, "mean_oos": None, "gap_oos": None}
    dcol = work["trade_date"].astype(str).str[:10]
    oos_m = dcol.isin(oos_dates)
    fwd = pd.to_numeric(work["fwd_5d"], errors="coerce")
    oos_fwd = fwd.loc[oos_m]
    base = _mean(oos_fwd)
    mask = joint_mask(
        work, str(rec["kind"]), list(rec["needles"]), rec.get("cond_ids") or rec.get("cond_id")
    )
    stats = (
        eval_combo(oos_fwd, mask.loc[oos_m], base)
        if oos_m.any()
        else {"n": 0, "mean_5d": None, "gap": None}
    )
    return {"n_oos": stats["n"], "mean_oos": stats["mean_5d"], "gap_oos": stats["gap"]}


def exp_kcb_split(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    train = json.loads(TRAIN_JSON.read_text(encoding="utf-8")) if TRAIN_JSON.is_file() else {}
    expired = _expired(ledger)
    dates = expired["trade_date"].astype(str).tolist() if not expired.empty else []
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    oos = oos1 | oos2
    rows: list[str] = []
    payload: list[dict[str, Any]] = []
    kcb = expired["ts_code"].astype(str).map(is_kcb) if not expired.empty else pd.Series(dtype=bool)
    for flag in TRACK_FLAGS:
        recs = (train.get("feasible") or {}).get(flag) or []
        flagged = expired.loc[_as_bool(expired[flag])] if flag in expired.columns else expired.iloc[0:0]
        for rec in recs:
            all_s = _eval_recipe(flagged, rec, set(), oos)
            star_idx = kcb.reindex(flagged.index).fillna(False)
            star = _eval_recipe(flagged.loc[star_idx], rec, set(), oos)
            board = _eval_recipe(flagged.loc[~star_idx], rec, set(), oos)
            zh = rec.get("combo_zh")
            board_ok = (
                (board.get("mean_oos") or 0) >= MIN_OOS_RET
                and (board.get("n_oos") or 0) >= MIN_N_OOS
                and (board.get("gap_oos") or 0) > 0
            )
            rows.append(
                f"- {zh}｜全池 {_mean_zh(all_s.get('mean_oos'))} n={all_s.get('n_oos')}；"
                f"科创 {_mean_zh(star.get('mean_oos'))} n={star.get('n_oos')}；"
                f"非科创 {_mean_zh(board.get('mean_oos'))} n={board.get('n_oos')}；"
                f"{'非科创仍过门' if board_ok else '非科创不过门'}"
            )
            payload.append(
                {
                    "combo_zh": zh,
                    "flag": flag,
                    "all": all_s,
                    "kcb": star,
                    "non_kcb": board,
                    "non_kcb_ok": board_ok,
                }
            )
    md = "科创 vs 非科创（同一套可行配方，两段合并对照）：\n" + (
        "\n".join(rows) if rows else "没有可行配方可切。"
    )
    return {"id": "kcb_split", "md": md, "data": payload}


def exp_near_miss_lead(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    from flag_needle_train import search_flag_feasible

    expired = _expired(ledger)
    dates = expired["trade_date"].astype(str).tolist() if not expired.empty else []
    is_d, oos1, oos2 = two_holdouts(dates, calendar)
    folds = [(is_d, oos1), (is_d, oos2)] if is_d and oos1 and oos2 else []
    rows = search_flag_feasible(
        expired, "v3_lead_setup", is_dates=is_d, oos_dates=oos1 | oos2, folds=folds
    )
    almost = [
        r
        for r in rows
        if r.get("wf_ok")
        and (r.get("mean_oos") or -1) > 0
        and (r.get("mean_oos") or 0) < MIN_OOS_RET
        and (r.get("n_oos") or 0) >= MIN_N_OOS
    ]
    almost.sort(key=lambda r: -(r.get("mean_oos") or 0))
    lines = []
    data = []
    for r in almost[:8]:
        lines.append(
            f"- {r.get('combo_zh')} 对照 {_mean_zh(r.get('mean_oos'))} n={r.get('n_oos')} "
            f"vs旗 {_mean_zh(r.get('gap_oos'))} 折 {r.get('folds_pass')}/{r.get('n_folds')}"
        )
        data.append(
            {
                "combo_zh": r.get("combo_zh"),
                "mean_oos": r.get("mean_oos"),
                "n_oos": r.get("n_oos"),
                "gap_oos": r.get("gap_oos"),
            }
        )
    if not lines:
        neg = [r for r in rows if r.get("mean_oos") is not None]
        neg.sort(key=lambda r: -(r.get("mean_oos") or -99))
        top = neg[:3] if neg else []
        lines = [
            f"- 最近也没摸到 0～+1%：最好 {t.get('combo_zh')} {_mean_zh(t.get('mean_oos'))} n={t.get('n_oos')}"
            for t in top
        ] or ["- 缩量旗样本不够，搜不到近门配方"]
        data = [
            {"combo_zh": t.get("combo_zh"), "mean_oos": t.get("mean_oos"), "n_oos": t.get("n_oos")}
            for t in top
        ]
    md = "缩量回踩近门（两段对照为正、但合并对照 < +1%）：\n" + "\n".join(lines)
    return {"id": "near_miss_lead", "md": md, "data": data, "n_searched": len(rows)}


def exp_holdings_hist(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    train = json.loads(TRAIN_JSON.read_text(encoding="utf-8")) if TRAIN_JSON.is_file() else {}
    holds: list[dict[str, str]] = []
    if HOLDINGS_PATH.is_file():
        raw = json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))
        for book in ("aggressive", "stable"):
            for h in (raw.get(book) or {}).get("holdings") or []:
                code = str(h.get("ts_code") or "").upper()
                if code:
                    holds.append({"ts_code": code, "name": str(h.get("name") or ""), "book": book})
    expired = _expired(ledger)
    dates = expired["trade_date"].astype(str).tolist() if not expired.empty else []
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    oos = oos1 | oos2
    lines = []
    data = []
    for h in holds:
        sub = expired.loc[expired["ts_code"].astype(str).str.upper() == h["ts_code"]]
        hits = []
        for flag in TRACK_FLAGS:
            recs = (train.get("feasible") or {}).get(flag) or []
            if flag not in sub.columns:
                continue
            flagged = sub.loc[_as_bool(sub[flag])]
            if flagged.empty:
                continue
            for rec in recs:
                m = joint_mask(
                    flagged,
                    str(rec["kind"]),
                    list(rec["needles"]),
                    rec.get("cond_ids") or rec.get("cond_id"),
                )
                hit = flagged.loc[m]
                if hit.empty:
                    continue
                oos_hit = hit.loc[hit["trade_date"].astype(str).str[:10].isin(oos)]
                n = int(len(oos_hit))
                mean = _mean(pd.to_numeric(oos_hit["fwd_5d"], errors="coerce")) if n else None
                if n:
                    hits.append(f"{rec.get('combo_zh')} n={n} {_mean_zh(mean)}")
                    data.append(
                        {
                            "ts_code": h["ts_code"],
                            "name": h["name"],
                            "combo_zh": rec.get("combo_zh"),
                            "n_oos": n,
                            "mean_oos": mean,
                        }
                    )
        if hits:
            lines.append(f"- {h['name']} {h['ts_code']}：" + "；".join(hits[:4]))
        else:
            lines.append(f"- {h['name']} {h['ts_code']}：对照窗没有命中现行可行配方")
    md = "当前持仓在对照窗是否曾命中可行配方：\n" + "\n".join(lines)
    return {"id": "holdings_hist", "md": md, "data": data}


def exp_fold_balance(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    train = json.loads(TRAIN_JSON.read_text(encoding="utf-8")) if TRAIN_JSON.is_file() else {}
    lines = []
    data = []
    for flag in TRACK_FLAGS:
        for rec in (train.get("feasible") or {}).get(flag) or []:
            folds = rec.get("folds") or []
            ns = [int(f.get("n") or 0) for f in folds]
            ratio = (max(ns) / min(ns)) if ns and min(ns) > 0 else None
            skewed = bool(ratio and ratio >= 4)
            lines.append(
                f"- {rec.get('combo_zh')} 折样本 {ns}；"
                f"{'末段过重，结论偏近期' if skewed else '两段样本量还算匀'}"
            )
            data.append({"combo_zh": rec.get("combo_zh"), "ns": ns, "skewed": skewed, "ratio": ratio})
    md = "两段对照样本量是否一头沉：\n" + ("\n".join(lines) if lines else "没有可行配方。")
    return {"id": "fold_balance", "md": md, "data": data}


def exp_prewave_non_kcb(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    from flag_needle_train import pick_feasible, search_flag_feasible

    expired = _expired(ledger)
    if expired.empty:
        return {"id": "prewave_non_kcb", "md": "账本空。", "data": []}
    expired = expired.loc[~expired["ts_code"].astype(str).map(is_kcb)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    is_d, oos1, oos2 = two_holdouts(dates, calendar)
    folds = [(is_d, oos1), (is_d, oos2)] if is_d and oos1 and oos2 else []
    lines = []
    data = []
    for flag, label in (("v3_prewave_setup", "浪前v2"), ("v3_prewave_hard", "第三门")):
        rows = search_flag_feasible(
            expired, flag, is_dates=is_d, oos_dates=oos1 | oos2, folds=folds
        )
        picked = pick_feasible(rows)
        if not picked:
            lines.append(f"- {label} 非科创：没有过可行门的配方")
        for rec in picked:
            lines.append(
                f"- {label} 非科创可行：{rec.get('combo_zh')} 对照 "
                f"{_mean_zh(rec.get('mean_oos'))} n={rec.get('n_oos')}"
            )
            data.append(
                {
                    "flag": flag,
                    "combo_zh": rec.get("combo_zh"),
                    "mean_oos": rec.get("mean_oos"),
                    "n_oos": rec.get("n_oos"),
                }
            )
    md = "只在非科创里重搜浪前（稳健能用的才算）：\n" + "\n".join(lines)
    return {"id": "prewave_non_kcb", "md": md, "data": data}


def exp_weekday_split(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    train = json.loads(TRAIN_JSON.read_text(encoding="utf-8")) if TRAIN_JSON.is_file() else {}
    expired = _expired(ledger)
    if expired.empty:
        return {"id": "weekday_split", "md": "账本空。", "data": []}
    expired = expired.copy()
    expired["_dow"] = pd.to_datetime(expired["trade_date"]).dt.dayofweek
    dates = expired["trade_date"].astype(str).tolist()
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    oos = oos1 | oos2
    recs = (train.get("feasible") or {}).get("v3_washout_setup") or []
    lines = []
    data = []
    for rec in recs:
        flagged = expired.loc[_as_bool(expired["v3_washout_setup"])]
        mon = _eval_recipe(flagged.loc[flagged["_dow"] == 0], rec, set(), oos)
        rest = _eval_recipe(flagged.loc[flagged["_dow"] != 0], rec, set(), oos)
        lines.append(
            f"- {rec.get('combo_zh')}｜周一 {_mean_zh(mon.get('mean_oos'))} n={mon.get('n_oos')}；"
            f"周二到周五 {_mean_zh(rest.get('mean_oos'))} n={rest.get('n_oos')}"
        )
        data.append({"combo_zh": rec.get("combo_zh"), "monday": mon, "rest": rest})
    md = "洗盘可行配方是否只在周一有效：\n" + ("\n".join(lines) if lines else "没有洗盘配方。")
    return {"id": "weekday_split", "md": md, "data": data}


def exp_washout_overlap(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    train = json.loads(TRAIN_JSON.read_text(encoding="utf-8")) if TRAIN_JSON.is_file() else {}
    recs = (train.get("feasible") or {}).get("v3_washout_setup") or []
    if len(recs) < 2:
        return {"id": "washout_overlap", "md": "洗盘可行配方不足两条，没法看重叠。", "data": []}
    expired = _expired(ledger)
    dates = expired["trade_date"].astype(str).tolist() if not expired.empty else []
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    oos = oos1 | oos2
    flagged = expired.loc[_as_bool(expired["v3_washout_setup"])]
    flagged = flagged.loc[flagged["trade_date"].astype(str).str[:10].isin(oos)]
    keys = []
    for rec in recs[:2]:
        m = joint_mask(
            flagged,
            str(rec["kind"]),
            list(rec["needles"]),
            rec.get("cond_ids") or rec.get("cond_id"),
        )
        hit = flagged.loc[m]
        keys.append(set(zip(hit["ts_code"].astype(str), hit["trade_date"].astype(str).str[:10])))
    a, b = keys[0], keys[1]
    both = a & b
    md = (
        f"洗盘两条对照窗命中：跌≥15% {len(a)} 条，<MA20 {len(b)} 条，交集 {len(both)} "
        f"（{100 * len(both) / max(len(a | b), 1):.0f}% 是同一批）。"
        "交集大说明第二条几乎是第一条的子集，不必并排执行。"
        if a or b
        else "对照窗没有命中。"
    )
    return {
        "id": "washout_overlap",
        "md": md,
        "data": {"n_drop": len(a), "n_below": len(b), "n_both": len(both)},
    }


def exp_cyb_prewave(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    from flag_needle_train import pick_feasible, search_flag_feasible

    expired = _expired(ledger)
    if expired.empty:
        return {"id": "cyb_prewave", "md": "账本空。", "data": []}
    expired = expired.loc[expired["ts_code"].astype(str).map(is_cyb)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    is_d, oos1, oos2 = two_holdouts(dates, calendar)
    folds = [(is_d, oos1), (is_d, oos2)] if is_d and oos1 and oos2 else []
    lines = []
    data = []
    for flag, label in (("v3_prewave_setup", "浪前v2"), ("v3_prewave_hard", "第三门")):
        rows = search_flag_feasible(
            expired, flag, is_dates=is_d, oos_dates=oos1 | oos2, folds=folds
        )
        picked = pick_feasible(rows)
        if not picked:
            lines.append(f"- {label} 创业板：没有过可行门的配方")
        for rec in picked:
            lines.append(
                f"- {label} 创业板可行：{rec.get('combo_zh')} 对照 "
                f"{_mean_zh(rec.get('mean_oos'))} n={rec.get('n_oos')}"
            )
            data.append(
                {
                    "flag": flag,
                    "combo_zh": rec.get("combo_zh"),
                    "mean_oos": rec.get("mean_oos"),
                    "n_oos": rec.get("n_oos"),
                }
            )
    md = "只在创业板（300/301）里重搜浪前：\n" + "\n".join(lines)
    return {"id": "cyb_prewave", "md": md, "data": data}


def exp_washout_trim_tail(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    train = json.loads(TRAIN_JSON.read_text(encoding="utf-8")) if TRAIN_JSON.is_file() else {}
    recs = (train.get("feasible") or {}).get("v3_washout_setup") or []
    expired = _expired(ledger)
    dates = expired["trade_date"].astype(str).tolist() if not expired.empty else []
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    tail = sorted(oos2)
    cut = set(tail[:-20]) if len(tail) > 20 else set(tail)
    oos = oos1 | cut
    lines = []
    data = []
    flagged = expired.loc[_as_bool(expired["v3_washout_setup"])] if "v3_washout_setup" in expired.columns else expired.iloc[0:0]
    for rec in recs:
        stats = _eval_recipe(flagged, rec, set(), oos)
        ok = (
            (stats.get("mean_oos") or 0) >= MIN_OOS_RET
            and (stats.get("n_oos") or 0) >= MIN_N_OOS
            and (stats.get("gap_oos") or 0) > 0
        )
        lines.append(
            f"- {rec.get('combo_zh')} 去掉末段最后 20 日｜"
            f"{_mean_zh(stats.get('mean_oos'))} n={stats.get('n_oos')}；"
            f"{'仍过门' if ok else '不过门'}"
        )
        data.append({**stats, "combo_zh": rec.get("combo_zh"), "ok": ok})
    md = "洗盘对照去掉最近 20 个交易日后再看，减轻末段过重：\n" + (
        "\n".join(lines) if lines else "没有洗盘配方。"
    )
    return {"id": "washout_trim_tail", "md": md, "data": data}


def exp_washout_non_kcb_search(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    from flag_needle_train import pick_feasible, search_flag_feasible

    expired = _expired(ledger)
    if expired.empty:
        return {"id": "washout_non_kcb_search", "md": "账本空。", "data": []}
    expired = expired.loc[~expired["ts_code"].astype(str).map(is_kcb)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    is_d, oos1, oos2 = two_holdouts(dates, calendar)
    folds = [(is_d, oos1), (is_d, oos2)] if is_d and oos1 and oos2 else []
    rows = search_flag_feasible(
        expired, "v3_washout_setup", is_dates=is_d, oos_dates=oos1 | oos2, folds=folds
    )
    picked = pick_feasible(rows)
    if not picked:
        md = "非科创洗盘重搜：没有过可行门的配方。"
        return {"id": "washout_non_kcb_search", "md": md, "data": []}
    lines = []
    data = []
    for rec in picked:
        lines.append(
            f"- {rec.get('combo_zh')} 对照 {_mean_zh(rec.get('mean_oos'))} "
            f"n={rec.get('n_oos')} vs旗 {_mean_zh(rec.get('gap_oos'))} "
            f"折 {rec.get('folds_pass')}/{rec.get('n_folds')}"
        )
        data.append(
            {
                "combo_zh": rec.get("combo_zh"),
                "mean_oos": rec.get("mean_oos"),
                "n_oos": rec.get("n_oos"),
                "gap_oos": rec.get("gap_oos"),
                "n_is": rec.get("n_is"),
            }
        )
    md = "非科创池里重搜洗盘可行配方：\n" + "\n".join(lines)
    return {"id": "washout_non_kcb_search", "md": md, "data": data}


def exp_main_prewave(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    from flag_needle_train import pick_feasible, search_flag_feasible

    expired = _expired(ledger)
    if expired.empty:
        return {"id": "main_prewave", "md": "账本空。", "data": []}
    expired = expired.loc[expired["ts_code"].astype(str).map(is_main)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    is_d, oos1, oos2 = two_holdouts(dates, calendar)
    folds = [(is_d, oos1), (is_d, oos2)] if is_d and oos1 and oos2 else []
    lines = []
    data = []
    for flag, label in (("v3_prewave_setup", "浪前v2"), ("v3_prewave_hard", "第三门")):
        rows = search_flag_feasible(
            expired, flag, is_dates=is_d, oos_dates=oos1 | oos2, folds=folds
        )
        picked = pick_feasible(rows)
        if not picked:
            lines.append(f"- {label} 主板：没有过可行门的配方")
        for rec in picked:
            lines.append(
                f"- {label} 主板可行：{rec.get('combo_zh')} 对照 "
                f"{_mean_zh(rec.get('mean_oos'))} n={rec.get('n_oos')}"
            )
            data.append(
                {
                    "flag": flag,
                    "combo_zh": rec.get("combo_zh"),
                    "mean_oos": rec.get("mean_oos"),
                    "n_oos": rec.get("n_oos"),
                }
            )
    md = "只在主板（非 688/300/301）里重搜浪前：\n" + "\n".join(lines)
    return {"id": "main_prewave", "md": md, "data": data}


def exp_washout_name_conc(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    train = json.loads(TRAIN_JSON.read_text(encoding="utf-8")) if TRAIN_JSON.is_file() else {}
    recs = (train.get("feasible") or {}).get("v3_washout_setup") or []
    if not recs:
        return {"id": "washout_name_conc", "md": "没有洗盘可行配方。", "data": []}
    rec = recs[0]
    expired = _expired(ledger)
    dates = expired["trade_date"].astype(str).tolist() if not expired.empty else []
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    oos = oos1 | oos2
    flagged = expired.loc[_as_bool(expired["v3_washout_setup"])]
    flagged = flagged.loc[flagged["trade_date"].astype(str).str[:10].isin(oos)]
    m = joint_mask(
        flagged, str(rec["kind"]), list(rec["needles"]), rec.get("cond_ids") or rec.get("cond_id")
    )
    hit = flagged.loc[m]
    if hit.empty:
        return {"id": "washout_name_conc", "md": "对照窗没有命中。", "data": []}
    vc = hit["ts_code"].astype(str).str.upper().value_counts()
    n = int(len(hit))
    n_names = int(vc.size)
    top5 = vc.head(5)
    share = float(top5.sum() / n) if n else 0.0
    names = []
    for code, cnt in top5.items():
        nm = hit.loc[hit["ts_code"].astype(str).str.upper() == code, "name"]
        names.append(f"{nm.iloc[0] if len(nm) else code} {code} ×{int(cnt)}")
    md = (
        f"{rec.get('combo_zh')} 对照 {n} 条、{n_names} 只不同的票；"
        f"前 5 名占 {share:.0%}：{'；'.join(names)}。"
        + ("票很集中，可能是几只反弹在撑。" if share >= 0.35 else "分散还够，不像几只票撑起来的。")
    )
    return {
        "id": "washout_name_conc",
        "md": md,
        "data": {"n": n, "n_names": n_names, "top5_share": share, "top5": names},
    }


def exp_washout_materials(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    from universe import SEMICONDUCTOR_MATERIAL_CODES

    train = json.loads(TRAIN_JSON.read_text(encoding="utf-8")) if TRAIN_JSON.is_file() else {}
    recs = (train.get("feasible") or {}).get("v3_washout_setup") or []
    if not recs:
        return {"id": "washout_materials", "md": "没有洗盘可行配方。", "data": []}
    rec = recs[0]
    mat = {str(c).upper() for c in SEMICONDUCTOR_MATERIAL_CODES}
    expired = _expired(ledger)
    dates = expired["trade_date"].astype(str).tolist() if not expired.empty else []
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    oos = oos1 | oos2
    flagged = expired.loc[_as_bool(expired["v3_washout_setup"])]
    flagged = flagged.loc[flagged["trade_date"].astype(str).str[:10].isin(oos)]
    m = joint_mask(
        flagged, str(rec["kind"]), list(rec["needles"]), rec.get("cond_ids") or rec.get("cond_id")
    )
    hit = flagged.loc[m]
    codes = hit["ts_code"].astype(str).str.upper()
    in_mat = codes.isin(mat)
    n = int(len(hit))
    n_mat = int(in_mat.sum())
    share = (n_mat / n) if n else 0.0
    mat_mean = _mean(pd.to_numeric(hit.loc[in_mat, "fwd_5d"], errors="coerce")) if n_mat else None
    rest_mean = _mean(pd.to_numeric(hit.loc[~in_mat, "fwd_5d"], errors="coerce")) if (n - n_mat) else None
    md = (
        f"{rec.get('combo_zh')} 对照里材料九大 {n_mat}/{n}（{share:.0%}）；"
        f"材料 {_mean_zh(mat_mean)}，非材料 {_mean_zh(rest_mean)}。"
        + ("材料占比过高，配方可能只是板块反弹。" if share >= 0.40 else "不是材料池在独撑。")
    )
    return {
        "id": "washout_materials",
        "md": md,
        "data": {"n": n, "n_mat": n_mat, "share": share, "mat_mean": mat_mean, "rest_mean": rest_mean},
    }


def _ok_oos(stats: dict[str, Any]) -> bool:
    return (
        (stats.get("mean_oos") or 0) >= MIN_OOS_RET
        and (stats.get("n_oos") or 0) >= MIN_N_OOS
        and (stats.get("gap_oos") or 0) > 0
    )


def exp_native_board_split(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    expired = _expired(ledger)
    if expired.empty or "v3_washout_setup" not in expired.columns:
        return {"id": "native_board_split", "md": "账本空。", "data": []}
    expired = expired.loc[~expired["ts_code"].astype(str).map(is_kcb)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    oos = oos1 | oos2
    flagged = expired.loc[_as_bool(expired["v3_washout_setup"])]
    flagged = flagged.copy()
    flagged["_dow"] = pd.to_datetime(flagged["trade_date"]).dt.dayofweek
    main = flagged.loc[flagged["ts_code"].astype(str).map(is_main)]
    cyb = flagged.loc[flagged["ts_code"].astype(str).map(is_cyb)]
    rec = NATIVE_WASH
    slices = {
        "主板": _eval_recipe(main, rec, set(), oos),
        "创业板": _eval_recipe(cyb, rec, set(), oos),
        "周一": _eval_recipe(flagged.loc[flagged["_dow"] == 0], rec, set(), oos),
        "周二到周五": _eval_recipe(flagged.loc[flagged["_dow"] != 0], rec, set(), oos),
    }
    tail = sorted(oos2)
    cut = set(tail[:-20]) if len(tail) > 20 else set(tail)
    slices["去掉末段20日"] = _eval_recipe(flagged, rec, set(), oos1 | cut)
    lines = []
    data = {}
    for name, stats in slices.items():
        ok = _ok_oos(stats)
        lines.append(
            f"- {name} {_mean_zh(stats.get('mean_oos'))} n={stats.get('n_oos')}；"
            f"{'过门' if ok else '不过门'}"
        )
        data[name] = {**stats, "ok": ok}
    md = f"{rec['combo_zh']} 在非科创里再切：\n" + "\n".join(lines)
    return {"id": "native_board_split", "md": md, "data": data}


def exp_washout_and(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    expired = _expired(ledger)
    if expired.empty or "v3_washout_setup" not in expired.columns:
        return {"id": "washout_and", "md": "账本空。", "data": []}
    expired = expired.loc[~expired["ts_code"].astype(str).map(is_kcb)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    oos = oos1 | oos2
    work = expired.loc[_as_bool(expired["v3_washout_setup"])]
    if work.empty:
        return {"id": "washout_and", "md": "没有洗盘行。", "data": []}
    dcol = work["trade_date"].astype(str).str[:10]
    oos_m = dcol.isin(oos)
    fwd = pd.to_numeric(work["fwd_5d"], errors="coerce")
    oos_fwd = fwd.loc[oos_m]
    base = _mean(oos_fwd)
    a = joint_mask(work, NATIVE_WASH["kind"], NATIVE_WASH["needles"], NATIVE_WASH["cond_ids"])
    b = joint_mask(work, APPLIED_WASH["kind"], APPLIED_WASH["needles"], APPLIED_WASH["cond_ids"])
    both = eval_combo(oos_fwd, (a & b).loc[oos_m], base) if oos_m.any() else {"n": 0, "mean_5d": None, "gap": None}
    stats = {"n_oos": both["n"], "mean_oos": both["mean_5d"], "gap_oos": both["gap"]}
    ok = _ok_oos(stats)
    md = (
        f"非科创洗盘上两条同时成立（OBV非卖×贴近MA20 且 MACD买×跌≥15%）："
        f"对照 {_mean_zh(stats.get('mean_oos'))} n={stats.get('n_oos')} vs旗 {_mean_zh(stats.get('gap_oos'))}；"
        f"{'过门，可比单条更严' if ok else '不过门，不要用 AND 当买单'}。"
    )
    return {"id": "washout_and", "md": md, "data": {**stats, "ok": ok}}


def exp_lead_non_kcb(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    from flag_needle_train import pick_feasible, search_flag_feasible

    expired = _expired(ledger)
    if expired.empty:
        return {"id": "lead_non_kcb", "md": "账本空。", "data": []}
    expired = expired.loc[~expired["ts_code"].astype(str).map(is_kcb)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    is_d, oos1, oos2 = two_holdouts(dates, calendar)
    folds = [(is_d, oos1), (is_d, oos2)] if is_d and oos1 and oos2 else []
    rows = search_flag_feasible(
        expired, "v3_lead_setup", is_dates=is_d, oos_dates=oos1 | oos2, folds=folds
    )
    picked = pick_feasible(rows)
    pos = [r for r in rows if r.get("mean_oos") is not None]
    pos.sort(key=lambda r: -(r.get("mean_oos") or -99))
    lines = []
    data = []
    if picked:
        for rec in picked:
            lines.append(
                f"- 过门：{rec.get('combo_zh')} {_mean_zh(rec.get('mean_oos'))} n={rec.get('n_oos')}"
            )
            data.append({"combo_zh": rec.get("combo_zh"), "mean_oos": rec.get("mean_oos"), "n_oos": rec.get("n_oos")})
    else:
        lines.append("没有过可行门的配方。")
        for t in pos[:3]:
            lines.append(
                f"- 最好 {t.get('combo_zh')} {_mean_zh(t.get('mean_oos'))} n={t.get('n_oos')}"
            )
            data.append({"combo_zh": t.get("combo_zh"), "mean_oos": t.get("mean_oos"), "n_oos": t.get("n_oos")})
    md = "非科创缩量回踩重搜：\n" + "\n".join(lines)
    return {"id": "lead_non_kcb", "md": md, "data": data, "n_searched": len(rows)}


def exp_live_native(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    from flag_needle_lens import _iso, latest_trade_date

    day = _iso(latest_trade_date("20260908"))
    today = ledger.loc[ledger["trade_date"].astype(str).str[:10] == day].copy()
    if today.empty or "v3_washout_setup" not in today.columns:
        return {"id": "live_native", "md": f"{day} 没有账本行。", "data": []}
    flagged = today.loc[_as_bool(today["v3_washout_setup"])]
    m = joint_mask(flagged, NATIVE_WASH["kind"], NATIVE_WASH["needles"], NATIVE_WASH["cond_ids"])
    hit = flagged.loc[m]
    lines = [f"{day} 洗盘∩{NATIVE_WASH['combo_zh']}：{len(hit)} 只。"]
    names = []
    for _, row in hit.iterrows():
        code = str(row.get("ts_code") or "")
        star = "科创" if is_kcb(code) else ("创业板" if is_cyb(code) else "主板")
        names.append({"name": str(row.get("name") or ""), "ts_code": code, "board": star})
        if len(names) <= 12:
            lines.append(f"- {row.get('name')} {code}（{star}）")
    non = [n for n in names if n["board"] != "科创"]
    lines.append(f"其中非科创 {len(non)} 只。记账，不是买单。")
    return {"id": "live_native", "md": "\n".join(lines), "data": names}


def _and_mask(work: pd.DataFrame) -> pd.Series:
    a = joint_mask(work, NATIVE_WASH["kind"], NATIVE_WASH["needles"], NATIVE_WASH["cond_ids"])
    b = joint_mask(work, APPLIED_WASH["kind"], APPLIED_WASH["needles"], APPLIED_WASH["cond_ids"])
    return a & b


def exp_and_trim_tail(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    expired = _expired(ledger)
    if expired.empty:
        return {"id": "and_trim_tail", "md": "账本空。", "data": []}
    expired = expired.loc[~expired["ts_code"].astype(str).map(is_kcb)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    tail = sorted(oos2)
    cut = set(tail[:-20]) if len(tail) > 20 else set(tail)
    oos = oos1 | cut
    work = expired.loc[_as_bool(expired["v3_washout_setup"])]
    dcol = work["trade_date"].astype(str).str[:10]
    oos_m = dcol.isin(oos)
    fwd = pd.to_numeric(work["fwd_5d"], errors="coerce")
    oos_fwd = fwd.loc[oos_m]
    base = _mean(oos_fwd)
    stats_raw = eval_combo(oos_fwd, _and_mask(work).loc[oos_m], base) if oos_m.any() else {"n": 0, "mean_5d": None, "gap": None}
    stats = {"n_oos": stats_raw["n"], "mean_oos": stats_raw["mean_5d"], "gap_oos": stats_raw["gap"]}
    ok = _ok_oos(stats)
    md = (
        f"两条同时砍掉末段 20 日：对照 {_mean_zh(stats.get('mean_oos'))} n={stats.get('n_oos')}；"
        f"{'仍过门' if ok else '砍尾不过门，AND 也依赖近期'}"
    )
    return {"id": "and_trim_tail", "md": md, "data": {**stats, "ok": ok}}


def exp_and_board_split(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    expired = _expired(ledger)
    if expired.empty:
        return {"id": "and_board_split", "md": "账本空。", "data": []}
    expired = expired.loc[~expired["ts_code"].astype(str).map(is_kcb)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    oos = oos1 | oos2
    work = expired.loc[_as_bool(expired["v3_washout_setup"])].copy()
    lines = []
    data = {}
    for name, pred in (("主板", is_main), ("创业板", is_cyb)):
        sub = work.loc[work["ts_code"].astype(str).map(pred)]
        dcol = sub["trade_date"].astype(str).str[:10]
        oos_m = dcol.isin(oos)
        fwd = pd.to_numeric(sub["fwd_5d"], errors="coerce")
        oos_fwd = fwd.loc[oos_m]
        base = _mean(oos_fwd)
        raw = eval_combo(oos_fwd, _and_mask(sub).loc[oos_m], base) if (not sub.empty and oos_m.any()) else {"n": 0, "mean_5d": None, "gap": None}
        stats = {"n_oos": raw["n"], "mean_oos": raw["mean_5d"], "gap_oos": raw["gap"]}
        ok = _ok_oos(stats)
        lines.append(f"- {name} {_mean_zh(stats.get('mean_oos'))} n={stats.get('n_oos')}；{'过门' if ok else '不过门'}")
        data[name] = {**stats, "ok": ok}
    md = "两条同时再按板块切：\n" + "\n".join(lines)
    return {"id": "and_board_split", "md": md, "data": data}


def _live_hits(ledger: pd.DataFrame, mask_fn, title: str) -> dict[str, Any]:
    from flag_needle_lens import _iso, latest_trade_date

    day = _iso(latest_trade_date("20260908"))
    today = ledger.loc[ledger["trade_date"].astype(str).str[:10] == day].copy()
    if today.empty or "v3_washout_setup" not in today.columns:
        return {"id": title, "md": f"{day} 没有账本行。", "data": []}
    flagged = today.loc[_as_bool(today["v3_washout_setup"])]
    hit = flagged.loc[mask_fn(flagged)]
    lines = [f"{day} {title}：{len(hit)} 只。"]
    names = []
    for _, row in hit.iterrows():
        code = str(row.get("ts_code") or "")
        star = "科创" if is_kcb(code) else ("创业板" if is_cyb(code) else "主板")
        names.append({"name": str(row.get("name") or ""), "ts_code": code, "board": star})
        if len(names) <= 12:
            lines.append(f"- {row.get('name')} {code}（{star}）")
    non = [n for n in names if n["board"] != "科创"]
    lines.append(f"其中非科创 {len(non)} 只。记账，不是买单。")
    return {"md": "\n".join(lines), "data": names}


def exp_live_and(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    out = _live_hits(ledger, _and_mask, "洗盘∩两条同时")
    out["id"] = "live_and"
    return out


def exp_live_macd(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    def macd_m(df: pd.DataFrame) -> pd.Series:
        return joint_mask(df, APPLIED_WASH["kind"], APPLIED_WASH["needles"], APPLIED_WASH["cond_ids"])

    out = _live_hits(ledger, macd_m, "洗盘∩MACD买×跌≥15%")
    out["id"] = "live_macd"
    return out


def exp_cyb_washout_search(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    from flag_needle_train import pick_feasible, search_flag_feasible

    expired = _expired(ledger)
    if expired.empty:
        return {"id": "cyb_washout_search", "md": "账本空。", "data": []}
    expired = expired.loc[expired["ts_code"].astype(str).map(is_cyb)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    is_d, oos1, oos2 = two_holdouts(dates, calendar)
    folds = [(is_d, oos1), (is_d, oos2)] if is_d and oos1 and oos2 else []
    rows = search_flag_feasible(
        expired, "v3_washout_setup", is_dates=is_d, oos_dates=oos1 | oos2, folds=folds
    )
    picked = pick_feasible(rows)
    if not picked:
        return {"id": "cyb_washout_search", "md": "创业板洗盘重搜：没有过可行门的配方。", "data": []}
    lines = [
        f"- {r.get('combo_zh')} {_mean_zh(r.get('mean_oos'))} n={r.get('n_oos')}"
        for r in picked
    ]
    md = "创业板洗盘自己定榜：\n" + "\n".join(lines)
    return {
        "id": "cyb_washout_search",
        "md": md,
        "data": [{"combo_zh": r.get("combo_zh"), "mean_oos": r.get("mean_oos"), "n_oos": r.get("n_oos")} for r in picked],
    }


def exp_douyin_hist_washout(ledger: pd.DataFrame, calendar: list[str]) -> dict[str, Any]:
    from flag_needle_conditions import condition_mask

    expired = _expired(ledger)
    if expired.empty:
        return {"id": "douyin_hist_washout", "md": "账本空。", "data": []}
    expired = expired.loc[~expired["ts_code"].astype(str).map(is_kcb)].copy()
    dates = expired["trade_date"].astype(str).tolist()
    _is_d, oos1, oos2 = two_holdouts(dates, calendar)
    oos = oos1 | oos2
    work = expired.loc[_as_bool(expired["v3_washout_setup"])]
    rec = {
        "kind": "ex",
        "needles": ["OBV"],
        "cond_ids": ["hist_buy_macd_not_buy"],
        "combo_zh": "排除OBV卖 × 柱买但DIF未金叉",
    }
    stats = _eval_recipe(work, rec, set(), oos)
    dcol = work["trade_date"].astype(str).str[:10]
    oos_m = dcol.isin(oos)
    fwd = pd.to_numeric(work["fwd_5d"], errors="coerce")
    oos_fwd = fwd.loc[oos_m]
    base = _mean(oos_fwd)
    hist_m = condition_mask(work, "hist_buy_macd_not_buy")
    raw = eval_combo(oos_fwd, hist_m.loc[oos_m], base) if oos_m.any() else {"n": 0, "mean_5d": None, "gap": None}
    hist_stats = {"n_oos": raw["n"], "mean_oos": raw["mean_5d"], "gap_oos": raw["gap"]}
    md = (
        f"抖音那格（柱买但 DIF 未金叉）非科创洗盘：单独 {_mean_zh(hist_stats.get('mean_oos'))} "
        f"n={hist_stats.get('n_oos')}；叠 OBV 非卖 {_mean_zh(stats.get('mean_oos'))} n={stats.get('n_oos')}。"
        f"{'单独过门' if _ok_oos(hist_stats) else '单独不过门'}；"
        f"{'叠量能过门' if _ok_oos(stats) else '叠量能不过门'}。"
    )
    return {
        "id": "douyin_hist_washout",
        "md": md,
        "data": {"hist": hist_stats, "hist_obv": stats},
    }


EXPS = {
    "kcb_split": exp_kcb_split,
    "near_miss_lead": exp_near_miss_lead,
    "holdings_hist": exp_holdings_hist,
    "fold_balance": exp_fold_balance,
    "prewave_non_kcb": exp_prewave_non_kcb,
    "weekday_split": exp_weekday_split,
    "washout_overlap": exp_washout_overlap,
    "cyb_prewave": exp_cyb_prewave,
    "washout_trim_tail": exp_washout_trim_tail,
    "washout_non_kcb_search": exp_washout_non_kcb_search,
    "main_prewave": exp_main_prewave,
    "washout_name_conc": exp_washout_name_conc,
    "washout_materials": exp_washout_materials,
    "native_board_split": exp_native_board_split,
    "washout_and": exp_washout_and,
    "lead_non_kcb": exp_lead_non_kcb,
    "live_native": exp_live_native,
    "and_trim_tail": exp_and_trim_tail,
    "and_board_split": exp_and_board_split,
    "live_and": exp_live_and,
    "live_macd": exp_live_macd,
    "cyb_washout_search": exp_cyb_washout_search,
    "douyin_hist_washout": exp_douyin_hist_washout,
}


def run_tick(*, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now()
    state = _load_state()
    stop, reason = should_stop(now, state)
    if stop:
        state["stop"] = True
        state["stop_reason"] = reason
        state["stopped_at"] = now.strftime("%Y-%m-%dT%H:%M:%S")
        _save(state)
        return state
    queue = list(state.get("queue") or [])
    if not queue:
        queue = pending_jobs(state)
    if not queue:
        state["stop"] = False
        state["needs_invent"] = True
        state["last_tick_at"] = now.strftime("%Y-%m-%dT%H:%M:%S")
        _save(state)
        return state
    state["stop"] = False
    state["needs_invent"] = False
    job = queue.pop(0)
    ledger, calendar = _prepared_ledger()
    fn = EXPS[job]
    finding = fn(ledger, calendar)
    state["ticks"] = int(state.get("ticks") or 0) + 1
    state["done"] = list(state.get("done") or []) + [job]
    state["queue"] = queue
    state["findings"] = list(state.get("findings") or []) + [finding]
    state["last_tick_at"] = now.strftime("%Y-%m-%dT%H:%M:%S")
    stop, reason = should_stop(now, {**state, "queue_left": len(queue)})
    if stop:
        state["stop"] = True
        state["stop_reason"] = reason
        state["stopped_at"] = now.strftime("%Y-%m-%dT%H:%M:%S")
    _save(state)
    return state


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--tick", action="store_true")
    args = p.parse_args()
    if args.tick:
        state = run_tick()
        print(_render(state))
        print(f"wrote {OUT_MD}")
        if state.get("stop"):
            print("STOP", state.get("stop_reason"))
        return
    p.print_help()


if __name__ == "__main__":
    main()
