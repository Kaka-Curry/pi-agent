# -*- coding: utf-8 -*-
"""Kronos 账本：每日发出方向，T+5 收盘结算。audit-only，不写 score_v3。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent
JOURNAL = ROOT / "output" / "kronos_journal.json"
SCOREBOARD = ROOT / "output" / "kronos_journal_scoreboard.md"
BARS = ROOT / "data" / "input_data.csv"
HORIZON = 5
WILD_ABS = 0.15
WILD_SPAN = 0.40


def _dash(asof: str) -> str:
    s = str(asof).replace("-", "")[:8]
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}"


def is_wild(fwd_median: float | None, pred_closes: list | None, last: float | None) -> bool:
    try:
        if fwd_median is not None and abs(float(fwd_median)) >= WILD_ABS:
            return True
    except (TypeError, ValueError):
        pass
    if not pred_closes or last is None or abs(float(last)) < 1e-9:
        return False
    try:
        xs = [float(x) for x in pred_closes]
        span = (max(xs) - min(xs)) / abs(float(last))
        return span >= WILD_SPAN
    except (TypeError, ValueError):
        return False


def load_journal(path: Path | None = None) -> dict[str, Any]:
    p = path or JOURNAL
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "rows" in data:
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "version": 1,
        "notes": "Kronos 5 日前瞻账本。audit-only，不写回 score_v3。",
        "rows": [],
    }


def save_journal(journal: dict[str, Any], path: Path | None = None) -> None:
    dest = path or JOURNAL
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(journal, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _row_key(asof: str, ts_code: str) -> str:
    return f"{_dash(asof)}|{str(ts_code).upper()}"


def emit_rows(
    rows: list[dict[str, Any]],
    *,
    asof: str,
    path: Path | None = None,
) -> dict[str, Any]:
    journal = load_journal(path)
    existing = {_row_key(r.get("asof", ""), r.get("ts_code", "")): i for i, r in enumerate(journal["rows"])}
    asof_d = _dash(asof)
    for raw in rows:
        if str(raw.get("status") or "ok") not in {"ok", ""}:
            continue
        code = str(raw.get("ts_code") or "").upper()
        if not code:
            continue
        last = raw.get("last_close")
        closes = raw.get("pred_closes") or []
        fwd = raw.get("fwd_median_ret")
        wild = bool(raw.get("wild")) or is_wild(fwd, closes, last)
        rec = {
            "asof": asof_d,
            "ts_code": code,
            "name": str(raw.get("name") or ""),
            "source": str(raw.get("source") or "top10"),
            "direction": str(raw.get("direction") or "flat"),
            "fwd_median_ret": fwd,
            "fwd_end_ret": raw.get("fwd_end_ret"),
            "last_close": last,
            "wild": wild,
            "usable_mag": not wild,
            "settled": False,
            "settle_date": None,
            "actual_ret": None,
            "actual_dir": None,
            "dir_hit": None,
        }
        key = _row_key(asof_d, code)
        if key in existing:
            old = journal["rows"][existing[key]]
            if old.get("settled"):
                continue
            rec["settled"] = old.get("settled", False)
            rec["settle_date"] = old.get("settle_date")
            rec["actual_ret"] = old.get("actual_ret")
            rec["actual_dir"] = old.get("actual_dir")
            rec["dir_hit"] = old.get("dir_hit")
            journal["rows"][existing[key]] = rec
        else:
            existing[key] = len(journal["rows"])
            journal["rows"].append(rec)
    save_journal(journal, path)
    return journal


def _dir_from_ret(ret: float) -> str:
    if ret >= 0.02:
        return "up"
    if ret <= -0.02:
        return "down"
    return "flat"


def _hit(pred_dir: str, actual_dir: str, actual_ret: float) -> bool:
    p = (pred_dir or "flat").lower()
    if p == "flat":
        return actual_dir == "flat"
    if p == "up":
        return float(actual_ret) > 0
    if p == "down":
        return float(actual_ret) < 0
    return False


def settle_journal(bars: pd.DataFrame, *, path: Path | None = None) -> dict[str, Any]:
    journal = load_journal(path)
    if bars is None or bars.empty or "close" not in bars.columns:
        return journal
    d = bars.copy()
    d["ts_code"] = d["ts_code"].astype(str).str.upper()
    d["trade_date"] = pd.to_datetime(d["trade_date"], errors="coerce")
    d = d.dropna(subset=["trade_date"]).sort_values(["ts_code", "trade_date"])
    cal = sorted(d["trade_date"].dropna().unique())
    cal_ts = [pd.Timestamp(x) for x in cal]

    def t_plus(asof: str, n: int) -> pd.Timestamp | None:
        a = pd.Timestamp(_dash(asof))
        later = [x for x in cal_ts if x > a]
        if len(later) < n:
            return None
        return later[n - 1]

    for rec in journal["rows"]:
        if rec.get("settled"):
            continue
        code = rec.get("ts_code")
        asof = rec.get("asof")
        last = rec.get("last_close")
        settle_d = t_plus(asof, HORIZON)
        if settle_d is None or last is None:
            continue
        sub = d[(d["ts_code"] == code) & (d["trade_date"] == settle_d)]
        if sub.empty:
            continue
        px = float(sub["close"].iloc[-1])
        if abs(float(last)) < 1e-9:
            continue
        actual = px / float(last) - 1.0
        adir = _dir_from_ret(actual)
        rec["settled"] = True
        rec["settle_date"] = settle_d.strftime("%Y-%m-%d")
        rec["actual_ret"] = round(actual, 4)
        rec["actual_dir"] = adir
        rec["dir_hit"] = _hit(str(rec.get("direction") or "flat"), adir, actual)
    save_journal(journal, path)
    return journal


def write_scoreboard(journal: dict[str, Any] | None = None, path: Path | None = None) -> str:
    j = journal or load_journal()
    rows = j.get("rows") or []
    settled = [r for r in rows if r.get("settled")]
    open_rows = [r for r in rows if not r.get("settled")]
    hits = [r for r in settled if r.get("dir_hit")]
    n = len(settled)
    hit_s = f"{len(hits)}/{n} = {len(hits)/n:.0%}" if n else "未到期"
    note = f"- 已结算方向命中：{hit_s}"
    if n < 10:
        note = f"- 已结算方向命中：{hit_s}（n<10 不足为例）"
    lines = [
        "# Kronos 账本（audit-only）",
        "",
        f"- 生成：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
        note,
        f"- 未到期：{len(open_rows)} 条。T+5 收盘才填实际，不猜。",
        "- 不写回 score_v3。狂野路径只记方向，不当目标价。",
        "",
        "## 未到期（持仓优先）",
        "",
        "| asof | 代码 | 名称 | 来源 | 方向 | 中位 | 狂野 |",
        "|------|------|------|------|------|------|------|",
    ]
    hold_first = sorted(
        open_rows, key=lambda r: (0 if r.get("source") == "holding" else 1, r.get("ts_code") or "")
    )
    for r in hold_first:
        fwd = r.get("fwd_median_ret")
        fwd_s = f"{float(fwd):+.2%}" if fwd is not None else "—"
        lines.append(
            f"| {r.get('asof')} | {r.get('ts_code')} | {r.get('name','')} | {r.get('source')} | "
            f"{r.get('direction')} | {fwd_s} | {'是' if r.get('wild') else '否'} |"
        )
    if not hold_first:
        lines.append("| — | — | — | — | — | — | — |")
    lines.extend(
        [
            "",
            "## 已结算",
            "",
            "| asof | 代码 | 名称 | 预测 | 实际 | 命中 |",
            "|------|------|------|------|------|------|",
        ]
    )
    if not settled:
        lines.append("| — | — | — | — | — | 未到期 |")
    else:
        for r in settled[-30:]:
            act = r.get("actual_ret")
            act_s = f"{float(act):+.2%}" if act is not None else "—"
            lines.append(
                f"| {r.get('asof')} | {r.get('ts_code')} | {r.get('name','')} | "
                f"{r.get('direction')} {float(r.get('fwd_median_ret') or 0):+.2%} | "
                f"{act_s} | {'是' if r.get('dir_hit') else '否'} |"
            )
    text = "\n".join(lines) + "\n"
    dest = path or SCOREBOARD
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    return text
