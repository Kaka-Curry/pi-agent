# -*- coding: utf-8 -*-
"""周一 EXECUTION_E 执行源（不写回 score_v3）。

把「生产发出 / 复盘 C 表 / 逐票诊断」收成一份计划：
  output/monday_e_plan.json  — r7 / 现场脚本 / 复盘 C 表共用
  data/monday_e_overrides.json — 本周逐票诊断（人手确认后才改）
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from execution_abc import abc_is_live, contract_payload
from monday_b_fill import apply_chase_veto, fill_b_opens
from candidate_score_table import _f, _pct, merge_scoreboard_cols, setup_flag
from phase_label import phase_zh

ROOT = Path(__file__).resolve().parent
TOP10_PATH = ROOT / "output" / "signal_demo_top10.csv"
ALL_PATH = ROOT / "output" / "signal_demo_all.csv"
HOLD_PATH = ROOT / "data" / "dual_account_holdings.json"
OVERRIDES_PATH = ROOT / "data" / "monday_e_overrides.json"
OUT_JSON = ROOT / "output" / "monday_e_plan.json"
OUT_MD = ROOT / "output" / "monday_e_plan.md"


def _yyyymmdd(s: str | None) -> str:
    if not s:
        return datetime.now().strftime("%Y%m%d")
    return str(s).replace("-", "")[:8]


def _as_ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(_yyyymmdd(s))


def is_monday_e_window(asof: str) -> bool:
    """周五收盘计划、或周一当天，都算 E 窗。"""
    d = _as_ts(asof)
    return int(d.weekday()) in (0, 4)


def overtrade_blocks_monday_e(*, n_fill_days: int, asof: str) -> bool:
    """周中过密否决挡周中新开；不挡周一 E 弹性换。"""
    if n_fill_days < 2:
        return False
    return not is_monday_e_window(asof)


def cost_stop_hit(*, cost: float, last: float, threshold: float = -0.10) -> bool:
    if cost <= 0 or last <= 0:
        return False
    return (last / cost - 1.0) <= threshold


def is_limit_up(ts_code: str, pct_chg: float) -> bool:
    code = str(ts_code)
    cap = 0.20 if code.startswith(("300", "301", "688")) else 0.10
    return float(pct_chg) >= cap - 1e-6


def production_emit_codes(rows: list[dict[str, Any]] | pd.DataFrame) -> list[str]:
    if isinstance(rows, pd.DataFrame):
        if rows.empty or "ts_code" not in rows.columns:
            return []
        return [str(c) for c in rows["ts_code"].tolist()]
    return [str(r.get("ts_code") or "").strip() for r in rows if r.get("ts_code")]


def planned_new_open_codes(books: dict[str, Any]) -> list[str]:
    seen: list[str] = []
    for book in ("aggressive", "stable"):
        for row in (books.get(book) or {}).get("open") or []:
            code = str(row.get("ts_code") or "").strip()
            if code and code not in seen:
                seen.append(code)
    return seen


def load_production_emit(path: Path | None = None) -> pd.DataFrame:
    p = path or TOP10_PATH
    if not p.is_file():
        return pd.DataFrame()
    df = pd.read_csv(p)
    if df.empty or "ts_code" not in df.columns:
        return pd.DataFrame()
    df["ts_code"] = df["ts_code"].astype(str)
    return df


def load_overrides(path: Path | None = None) -> dict[str, Any]:
    p = path or OVERRIDES_PATH
    if not p.is_file():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def load_held_codes(path: Path | None = None) -> set[str]:
    p = path or HOLD_PATH
    if not p.is_file():
        return set()
    raw = json.loads(p.read_text(encoding="utf-8"))
    codes: set[str] = set()
    for book in ("aggressive", "stable"):
        for row in (raw.get(book) or {}).get("holdings") or []:
            if row.get("ts_code") and int(row.get("shares") or 0) > 0:
                codes.add(str(row["ts_code"]))
    return codes


def load_setup_flags(
    asof: str,
    path: Path | None = None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """从 signal_demo_all 取追涨码与缩量/浪前候选。缺列或缺日则空。"""
    p = path or ALL_PATH
    want = _yyyymmdd(asof)
    if not p.is_file() or not want:
        return [], []
    df = pd.read_csv(p)
    if df.empty or "ts_code" not in df.columns or "trade_date" not in df.columns:
        return [], []
    df["ts_code"] = df["ts_code"].astype(str)
    df["_d"] = pd.to_datetime(df["trade_date"]).dt.strftime("%Y%m%d")
    d = df[df["_d"] == want].copy()
    if d.empty:
        return [], []
    chase: list[str] = []
    if "v3_lead_chase" in d.columns:
        chase = (
            d.loc[d["v3_lead_chase"].astype(bool), "ts_code"].astype(str).tolist()
        )
    cands: list[dict[str, Any]] = []
    for _, r in d.iterrows():
        hard = bool(r["v3_prewave_hard"]) if "v3_prewave_hard" in d.columns and pd.notna(r.get("v3_prewave_hard")) else False
        lead = bool(r["v3_lead_setup"]) if "v3_lead_setup" in d.columns and pd.notna(r.get("v3_lead_setup")) else False
        pre = bool(r["v3_prewave_setup"]) if "v3_prewave_setup" in d.columns and pd.notna(r.get("v3_prewave_setup")) else False
        if not (hard or lead or pre):
            continue
        kind = "hard" if hard else ("lead" if lead else "prewave")
        score = None
        if "score_v3" in d.columns and pd.notna(r.get("score_v3")):
            score = float(r["score_v3"])
        cands.append({
            "ts_code": str(r["ts_code"]),
            "name": str(r.get("name") or ""),
            "kind": kind,
            "score": score or 0.0,
        })
    return chase, cands


def build_plan(
    *,
    asof: str | None = None,
    emit: pd.DataFrame | None = None,
    overrides: dict[str, Any] | None = None,
    chase_codes: list[str] | set[str] | None = None,
    b_candidates: list[dict[str, Any]] | None = None,
    held_codes: set[str] | None = None,
) -> dict[str, Any]:
    emit_df = emit if emit is not None else load_production_emit()
    ov = overrides if overrides is not None else load_overrides()
    asof_s = _yyyymmdd(asof or ov.get("asof") or (
        str(emit_df["trade_date"].iloc[0]) if not emit_df.empty and "trade_date" in emit_df.columns else None
    ))
    emit_rows = []
    if not emit_df.empty:
        extra_src = pd.DataFrame()
        if ALL_PATH.is_file():
            all_df = pd.read_csv(ALL_PATH)
            if not all_df.empty and "trade_date" in all_df.columns:
                all_df["_d"] = pd.to_datetime(all_df["trade_date"]).dt.strftime("%Y%m%d")
                extra_src = all_df[all_df["_d"] == asof_s]
        merged_emit = merge_scoreboard_cols(emit_df, extra_src) if not extra_src.empty else emit_df
        for _, r in merged_emit.iterrows():
            emit_rows.append({
                "ts_code": str(r["ts_code"]),
                "name": str(r.get("name") or ""),
                "score_v3": float(r["score_v3"]) if "score_v3" in merged_emit.columns and pd.notna(r.get("score_v3")) else None,
                "close": float(r["close"]) if "close" in merged_emit.columns and pd.notna(r.get("close")) else None,
                "ret_1d": float(r["ret_1d"]) if "ret_1d" in merged_emit.columns and pd.notna(r.get("ret_1d")) else None,
                "ml_rank": float(r["ml_rank"]) if "ml_rank" in merged_emit.columns and pd.notna(r.get("ml_rank")) else None,
                "final_score": float(r["final_score"]) if "final_score" in merged_emit.columns and pd.notna(r.get("final_score")) else None,
                "flag": setup_flag(r),
            })
    books = {
        "aggressive": json.loads(json.dumps(ov.get("aggressive") or {})),
        "stable": json.loads(json.dumps(ov.get("stable") or {})),
    }
    exec_s = _yyyymmdd(str(ov.get("exec_date") or asof_s))
    b_live = abc_is_live(exec_s)
    abc = contract_payload(asof_s)
    plan = {
        "asof": asof_s,
        "exec_date": str(ov.get("exec_date") or ""),
        "window": "14:30-14:50",
        "writes_main_chain": False,
        "source": "EXECUTION_E + per-name overrides",
        "abc": abc,
        "production_emit": emit_rows,
        "planned": books,
        "planned_new_opens": planned_new_open_codes(books),
        "do_not_open": [str(c) for c in (ov.get("do_not_open") or [])],
        "live_gates": [
            "r7_at_1430",
            "limit_up_no_substitute",
            "changfei_cost_minus_10",
            "v3_lead_chase_veto",
        ],
        "note": (
            "生产发出是候选池。执行只认 planned.open。"
            "追涨旗硬否决。9/14 起缩量回踩/浪前未持有自动进 B（每本账最多 2），升势放量/全A不进。"
            "周中过密否决不挡周一 E。闸门新建暂停在 E 窗让位给现金地板内的一手换股。"
            + ("" if abc.get("abc_is_live") else " A/B/C 袖仓 9/14 才 live，本周买卖仍只认本计划。")
        ),
    }
    plan = apply_chase_veto(plan, chase_codes or [])
    plan = fill_b_opens(
        plan,
        b_candidates or [],
        live=b_live,
        held=held_codes or set(),
    )
    return plan


def render_markdown(plan: dict[str, Any]) -> str:
    emit = plan.get("production_emit") or []
    opens = plan.get("planned_new_opens") or []
    lines = [
        "## 周一 E 执行源（不写回 score_v3）",
        "",
        f"> 信号日 **{plan.get('asof')}** · 执行日 **{plan.get('exec_date')}** · "
        f"窗 {plan.get('window')} · 生产发出 {len(emit)} 只 · 计划新开 {', '.join(opens) or '无'}",
        "",
        str(plan.get("note") or ""),
        "",
        "### 生产发出（候选，不是整榜买单）",
        "",
        "| # | 代码 | 名称 | 阶段 | 收 | 1d | 旗 | v3 | ml | final |",
        "|--:|------|------|------|---:|---:|----|---:|---:|------:|",
    ]
    for i, r in enumerate(emit, 1):
        code = r["ts_code"]
        lines.append(
            f"| {i} | {code} | {r.get('name')} | {phase_zh(code)} | {_f(r.get('close'), 2)} | "
            f"{_pct(r.get('ret_1d'))} | {r.get('flag') or '—'} | "
            f"{_f(r.get('score_v3'))} | {_f(r.get('ml_rank'))} | {_f(r.get('final_score'))} |"
        )
    lines += ["", "### 计划新开（r7 / 现场脚本认这一列）", ""]
    if opens:
        lines.append(", ".join(opens))
    else:
        lines.append("无。")
    abc = plan.get("abc") or {}
    chase = plan.get("chase_veto") or []
    b_fill = plan.get("b_fill") or {}
    added = b_fill.get("added") or []
    added_s = ", ".join(f"{r.get('ts_code')}({r.get('book')})" for r in added)
    b_line = (
        f"B fill live={'是' if b_fill.get('live') else '否'} · 写入 {len(added)} 条"
        + (f" · {added_s}" if added_s else "")
    )
    lines += [
        "",
        "### 追涨硬否决 / B 自动填",
        "",
        f"chase → do_not_open：{', '.join(chase) or '无'}。",
        b_line,
        "",
        "### A/B/C 袖仓",
        "",
        f"live_from **{abc.get('abc_live_from')}** · 信号日 live="
        f"{'是' if abc.get('abc_is_live') else '否'}。"
        "exec_date ≥ 20260914 才自动把缩量/浪前写入 planned.open。"
        f"{abc.get('note') or ''}",
        "",
        f"> 产出 `{OUT_JSON.relative_to(ROOT)}` / `{OUT_MD.relative_to(ROOT)}`。",
        "",
    ]
    return "\n".join(lines)


def write_plan(asof: str | None = None) -> dict[str, Any]:
    ov = load_overrides()
    asof_s = _yyyymmdd(asof or ov.get("asof"))
    chase, cands = load_setup_flags(asof_s)
    plan = build_plan(
        asof=asof_s,
        overrides=ov,
        chase_codes=chase,
        b_candidates=cands,
        held_codes=load_held_codes(),
    )
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_markdown(plan), encoding="utf-8")
    try:
        from analyst_ledger import seed_monday_e_plan

        n = seed_monday_e_plan()
        if n:
            print(f"[analyst_ledger] seeded monday_e {n}")
    except Exception as exc:
        print(f"⚠️ analyst_ledger seed skip: {exc}")
    return plan


if __name__ == "__main__":
    plan = write_plan()
    print(
        f"asof={plan.get('asof')} opens={plan.get('planned_new_opens')} "
        f"abc_live={plan.get('abc', {}).get('abc_is_live')}"
    )


def format_recap_section(as_of: str | None = None) -> str:
    if OUT_JSON.is_file():
        prev = json.loads(OUT_JSON.read_text(encoding="utf-8"))
        if not as_of or _yyyymmdd(str(prev.get("asof"))) == _yyyymmdd(as_of):
            return render_markdown(prev)
    return render_markdown(write_plan(asof=as_of))
