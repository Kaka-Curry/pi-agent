# -*- coding: utf-8 -*-
"""清仓后缩量回踩日历（audit-only）。

已清、当前未持有的票，卖掉之后第一次 v3_lead_setup 亮了就记账。
不是买单，不进 monday_e_plan，不写 score_v3，不追涨停 / v3_lead_chase。

用法：
  .venv/bin/python sold_pullback_calendar.py
  .venv/bin/python sold_pullback_calendar.py --asof 20260910
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from universe import STOCK_NAME_MAP
from v3_lead_overlay import compute_stage_flag_frame, _prep_prices

ROOT = Path(__file__).resolve().parent
LEDGER = ROOT / "data" / "rotation_ledger.json"
HOLD = ROOT / "data" / "dual_account_holdings.json"
PANEL = ROOT / "data" / "input_data_with_factors.csv"
OUT_JSON = ROOT / "output" / "sold_pullback_calendar.json"
OUT_MD = ROOT / "output" / "sold_pullback_calendar.md"

# 用户确认成交、台账还没写进 rotation_ledger 的已清。last_held = 收盘仍在账上的最后一天。
EXTRA_SELLS: list[dict[str, str]] = [
    {"ts_code": "688012.SH", "name": "中微公司", "account": "aggressive", "last_held": "20260831", "reason": "9/1 MA20 卖因"},
    {"ts_code": "600183.SH", "name": "生益科技", "account": "aggressive", "last_held": "20260904", "reason": "9/7 计划内清"},
    {"ts_code": "001309.SZ", "name": "德明利", "account": "aggressive", "last_held": "20260904", "reason": "9/7 计划内清"},
    {"ts_code": "601208.SH", "name": "东材科技", "account": "aggressive", "last_held": "20260904", "reason": "9/7 计划内清"},
    {"ts_code": "688700.SH", "name": "东威科技", "account": "aggressive", "last_held": "20260904", "reason": "9/7 计划内清"},
    {"ts_code": "688195.SH", "name": "腾景科技", "account": "aggressive", "last_held": "20260904", "reason": "9/7 计划内清"},
    {"ts_code": "300502.SZ", "name": "新易盛", "account": "aggressive", "last_held": "20260828", "reason": "8/31 清"},
    {"ts_code": "002938.SZ", "name": "鹏鼎控股", "account": "aggressive", "last_held": "20260828", "reason": "8/31 清"},
    {"ts_code": "600487.SH", "name": "亨通光电", "account": "aggressive", "last_held": "20260828", "reason": "8/31 清"},
    {"ts_code": "603929.SH", "name": "亚翔集成", "account": "aggressive", "last_held": "20260828", "reason": "8/31 清"},
    {"ts_code": "688313.SH", "name": "仕佳光子", "account": "aggressive", "last_held": "20260828", "reason": "8/31 清"},
    {"ts_code": "002428.SZ", "name": "云南锗业", "account": "stable", "last_held": "20260828", "reason": "8/31 清"},
    {"ts_code": "300666.SZ", "name": "江丰电子", "account": "stable", "last_held": "20260828", "reason": "8/31 清"},
    {"ts_code": "603256.SH", "name": "宏和科技", "account": "stable", "last_held": "20260904", "reason": "9/7 稳健清"},
    {"ts_code": "600206.SH", "name": "有研新材", "account": "stable", "last_held": "20260904", "reason": "9/7 稳健清"},
    {"ts_code": "600176.SH", "name": "中国巨石", "account": "stable", "last_held": "20260904", "reason": "9/7 稳健清"},
]

USECOLS = [
    "trade_date",
    "ts_code",
    "open",
    "high",
    "low",
    "close",
    "vol",
    "ret_1d",
    "ret_5d",
    "ret_20d",
    "bias_ma20",
    "buy_lg_amount",
    "sell_lg_amount",
]


def _yyyymmdd(s: str | None) -> str:
    return "".join(ch for ch in str(s or "") if ch.isdigit())[:8]


def _iso(s: str | None) -> str:
    d = _yyyymmdd(s)
    if len(d) != 8:
        return ""
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def held_codes() -> set[str]:
    if not HOLD.is_file():
        raise FileNotFoundError(f"missing holdings file: {HOLD}")
    raw = json.loads(HOLD.read_text(encoding="utf-8"))
    out: set[str] = set()
    for book in ("aggressive", "stable"):
        for row in (raw.get(book) or {}).get("holdings") or []:
            if row.get("ts_code") and int(row.get("shares") or 0) > 0:
                out.add(str(row["ts_code"]))
    return out


def merge_sold_events(
    events: list[dict[str, Any]],
    extra: list[dict[str, Any]],
    held: set[str],
) -> list[dict[str, Any]]:
    by_code: dict[str, dict[str, Any]] = {}
    for src in (events, extra):
        for ev in src:
            code = str(ev.get("ts_code") or "").strip()
            last = _yyyymmdd(ev.get("last_held"))
            if not code or not last:
                continue
            prev = by_code.get(code)
            if prev is None or last > prev["last_held"]:
                by_code[code] = {
                    "ts_code": code,
                    "name": str(ev.get("name") or STOCK_NAME_MAP.get(code) or code),
                    "account": str(ev.get("account") or ""),
                    "last_held": last,
                    "reason": str(ev.get("reason") or ""),
                }
    return [row for code, row in sorted(by_code.items()) if code not in held]


def first_lead_after(
    rows: list[dict[str, Any]], last_held: str
) -> tuple[str | None, list[str]]:
    cut = _iso(last_held)
    days: list[str] = []
    for row in rows:
        day = str(row.get("trade_date") or "")[:10]
        if len(day) == 8 and day.isdigit():
            day = _iso(day)
        if not day or day <= cut:
            continue
        if (
            bool(row.get("v3_lead_setup"))
            and not bool(row.get("v3_lead_chase"))
            and not bool(row.get("v3_limit_up_today"))
        ):
            days.append(day)
    days = sorted(set(days))
    return (days[0] if days else None), days


def load_watch() -> list[dict[str, Any]]:
    ledger = {"events": []}
    if LEDGER.is_file():
        ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
    return merge_sold_events(
        list(ledger.get("events") or []),
        EXTRA_SELLS,
        held_codes(),
    )


def _flag_panel(codes: list[str], asof: str) -> pd.DataFrame:
    if not PANEL.is_file() or not codes:
        return pd.DataFrame()
    df = pd.read_csv(PANEL, usecols=lambda c: c in USECOLS)
    df["ts_code"] = df["ts_code"].astype(str)
    df = df[df["ts_code"].isin(codes)].copy()
    if df.empty:
        return df
    asof_ts = pd.Timestamp(_iso(asof))
    prep = _prep_prices(df, asof_ts)
    flags = compute_stage_flag_frame(prep)
    out = prep.copy()
    out["v3_lead_setup"] = flags["v3_lead_setup"].astype(bool).to_numpy()
    out["v3_lead_chase"] = flags["v3_lead_chase"].astype(bool).to_numpy()
    out["v3_limit_up_today"] = flags["v3_limit_up_today"].astype(bool).to_numpy()
    out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.strftime("%Y-%m-%d")
    return out


def build(asof: str | None = None) -> dict[str, Any]:
    watch = load_watch()
    if PANEL.is_file():
        raw = pd.read_csv(PANEL, usecols=["trade_date"])
        latest = _yyyymmdd(str(pd.to_datetime(raw["trade_date"]).max().date()))
    else:
        latest = datetime.now().strftime("%Y%m%d")
    asof = _yyyymmdd(asof) or latest
    panel_ok = PANEL.is_file()
    flags = _flag_panel([w["ts_code"] for w in watch], asof) if panel_ok else pd.DataFrame()
    asof_iso = _iso(asof)
    rows: list[dict[str, Any]] = []
    for w in watch:
        sub = flags[flags["ts_code"] == w["ts_code"]] if not flags.empty else pd.DataFrame()
        recs = sub.to_dict("records") if not sub.empty else []
        first, days = first_lead_after(recs, w["last_held"])
        today = False
        today_chase = False
        today_lu = False
        close = None
        bias = None
        if not sub.empty:
            trow = sub[sub["trade_date"] == asof_iso]
            if not trow.empty:
                r0 = trow.iloc[-1]
                today = (
                    bool(r0.get("v3_lead_setup"))
                    and not bool(r0.get("v3_lead_chase"))
                    and not bool(r0.get("v3_limit_up_today"))
                )
                today_chase = bool(r0.get("v3_lead_chase"))
                today_lu = bool(r0.get("v3_limit_up_today"))
                close = float(r0["close"]) if pd.notna(r0.get("close")) else None
                bias = float(r0["bias_ma20"]) if pd.notna(r0.get("bias_ma20")) else None
        if not panel_ok:
            status = "ERROR"
        elif sub.empty:
            status = "NO_DATA"
        elif today:
            status = "TODAY"
        elif first:
            status = "HAD_LEAD"
        else:
            status = "WAITING"
        if status == "ERROR":
            note = "面板缺失，未计算回踩。"
        elif status == "NO_DATA":
            note = "面板无此票，未计算回踩。"
        elif today:
            note = "今日缩量回踩亮了。记账，不是买单。普通 lead 9/14 起才自动进 B。"
        elif first:
            note = f"卖掉后第一次回踩 {first}，之后共 {len(days)} 次。不是买单。"
        else:
            note = "卖掉后还没有缩量回踩旗。"
        if today_lu or today_chase:
            note += " 今日涨停或涨停次日追，不当今回踩。"
        if w["ts_code"].startswith("688"):
            note += " 稳健禁 688。"
        rows.append(
            {
                **w,
                "last_held_iso": _iso(w["last_held"]),
                "first_lead": first,
                "lead_days": days,
                "n_lead": len(days),
                "today_lead": today,
                "today_chase": today_chase,
                "today_limit_up": today_lu,
                "close": close,
                "bias_ma20": bias,
                "status": status,
                "note": note,
            }
        )
    today_rows = [r for r in rows if r["status"] == "TODAY"]
    had_rows = [r for r in rows if r["status"] == "HAD_LEAD"]
    wait_rows = [r for r in rows if r["status"] == "WAITING"]
    error_rows = [r for r in rows if r["status"] in ("ERROR", "NO_DATA")]
    return {
        "asof": asof_iso,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "writes_score_v3": False,
        "fills_b": False,
        "panel_ok": panel_ok,
        "n_watch": len(rows),
        "n_today": len(today_rows),
        "n_had_lead": len(had_rows),
        "n_waiting": len(wait_rows),
        "n_error": len(error_rows),
        "today": today_rows,
        "had_lead": had_rows,
        "waiting": wait_rows,
        "errors": error_rows,
        "rows": rows,
    }


def _line(r: dict[str, Any]) -> str:
    bias = r.get("bias_ma20")
    bias_s = "na" if bias is None else f"{bias * 100:+.1f}%"
    close = r.get("close")
    close_s = "na" if close is None else f"{close:.2f}"
    first = r.get("first_lead") or "—"
    return (
        f"| {r.get('name')} | {r.get('ts_code')} | {r.get('account') or ''} | "
        f"{r.get('last_held_iso')} | {first} | {r.get('n_lead', 0)} | "
        f"{close_s} | {bias_s} | {r.get('status')} |"
    )


def to_markdown(payload: dict[str, Any]) -> str:
    lines = [
        f"# 清仓回踩日历 · {payload.get('asof')}",
        "",
        "> audit-only。已清、当前未持有。卖掉之后 `v3_lead_setup` 亮了就记账。",
        "> **不是买单。** 不进 monday_e_plan。不写 score_v3。涨停 / 涨停次日追不当回踩。",
        "",
        f"盯 {payload.get('n_watch')} 只 · 今日亮 {payload.get('n_today')} · "
        f"曾经亮过 {payload.get('n_had_lead')} · 还在等 {payload.get('n_waiting')}"
        + (
            f" · 数据缺口 {payload.get('n_error')}"
            if payload.get("n_error")
            else ""
        ),
        "",
        "## 今日亮（记账）",
        "",
    ]
    today = payload.get("today") or []
    if not today:
        lines += ["无。", ""]
    else:
        lines += [
            "| 名称 | 代码 | 户 | 最后持有 | 首次回踩 | 次数 | 收盘 | vs MA20 | 状态 |",
            "|---|---|---|---|---|---:|---:|---:|---|",
        ]
        for r in today:
            lines.append(_line(r))
        lines.append("")
        for r in today:
            lines.append(f"- {r.get('name')}：{r.get('note')}")
        lines.append("")
    lines += [
        "## 卖掉后曾经亮过",
        "",
        "| 名称 | 代码 | 户 | 最后持有 | 首次回踩 | 次数 | 收盘 | vs MA20 | 状态 |",
        "|---|---|---|---|---|---:|---:|---:|---|",
    ]
    had = payload.get("had_lead") or []
    if not had:
        lines.append("| — | — | — | — | — | 0 | — | — | — |")
    else:
        for r in had:
            lines.append(_line(r))
    lines += [
        "",
        "## 还在等回踩",
        "",
        "| 名称 | 代码 | 户 | 最后持有 | 首次回踩 | 次数 | 收盘 | vs MA20 | 状态 |",
        "|---|---|---|---|---|---:|---:|---:|---|",
    ]
    wait = payload.get("waiting") or []
    if not wait:
        lines.append("| — | — | — | — | — | 0 | — | — | — |")
    else:
        for r in wait:
            lines.append(_line(r))
    errs = payload.get("errors") or []
    if errs:
        lines += [
            "",
            "## 数据缺口",
            "",
            "| 名称 | 代码 | 户 | 最后持有 | 首次回踩 | 次数 | 收盘 | vs MA20 | 状态 |",
            "|---|---|---|---|---|---:|---:|---:|---|",
        ]
        for r in errs:
            lines.append(_line(r))
    lines += ["", f"生成 {payload.get('generated_at')}", ""]
    return "\n".join(lines)


def format_recap_section(as_of: str | None = None) -> str:
    payload = build(as_of)
    md = to_markdown(payload)
    return md.replace("# 清仓回踩日历", "## 清仓回踩日历", 1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sold-name pullback calendar")
    parser.add_argument("--asof", default="")
    parser.add_argument("--section", action="store_true")
    args = parser.parse_args()
    payload = build(args.asof or None)
    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    md = to_markdown(payload)
    OUT_MD.write_text(md, encoding="utf-8")
    if args.section:
        print(format_recap_section(args.asof or None))
    else:
        print(md)
    print("wrote", OUT_JSON)
    print("wrote", OUT_MD)


if __name__ == "__main__":
    main()
