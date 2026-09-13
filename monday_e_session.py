# -*- coding: utf-8 -*-
"""周一 14:30 现场闸：r7 / 涨停不补 / 长飞 −10%。不写回 score_v3，不改持仓。"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from monday_e_plan import (
    OUT_JSON,
    build_plan,
    cost_stop_hit,
    is_limit_up,
    write_plan,
)
from r7_new_open_gate import run as run_r7

ROOT = Path(__file__).resolve().parent
FACTORS = ROOT / "data" / "input_data_with_factors.csv"
OUT_SESSION = ROOT / "output" / "monday_e_session.json"
OUT_MD = ROOT / "output" / "monday_e_session.md"
CHANGFEI = "601869.SH"
CHANGFEI_COST = 415.2


def _yyyymmdd(s: str | None) -> str:
    if not s:
        return datetime.now().strftime("%Y%m%d")
    return str(s).replace("-", "")[:8]


def _last_bar(code: str, asof: str) -> pd.Series | None:
    if not FACTORS.is_file():
        return None
    df = pd.read_csv(FACTORS, usecols=["ts_code", "trade_date", "close"])
    df["ts_code"] = df["ts_code"].astype(str)
    df["trade_date"] = df["trade_date"].astype(str).str.replace("-", "", regex=False)
    hit = df[(df["ts_code"] == code) & (df["trade_date"] <= asof)].sort_values("trade_date")
    if hit.empty:
        return None
    last = hit.iloc[-1].copy()
    if len(hit) >= 2:
        prev = float(hit.iloc[-2]["close"])
        last["pct_chg"] = float(last["close"]) / prev - 1.0 if prev else None
    else:
        last["pct_chg"] = None
    return last


def evaluate(asof: str | None = None, *, live_r7: bool = False) -> dict[str, Any]:
    asof_s = _yyyymmdd(asof)
    if not OUT_JSON.is_file():
        write_plan(asof=asof_s)
    plan = build_plan(asof=asof_s)

    opens = list(plan.get("planned_new_opens") or [])
    cf_bar = _last_bar(CHANGFEI, asof_s)
    last_cf = float(cf_bar["close"]) if cf_bar is not None else None
    cf_hit = cost_stop_hit(cost=CHANGFEI_COST, last=last_cf) if last_cf else False

    r7_map: dict[str, Any] = {}
    if live_r7 and opens:
        payload = run_r7(asof=asof_s, extra_codes=opens)
        for row in payload.get("rows") or []:
            if row.get("ts_code") in opens:
                r7_map[row["ts_code"]] = row

    open_verdicts = []
    for code in opens:
        bar = _last_bar(code, asof_s)
        pct = None
        if bar is not None and pd.notna(bar.get("pct_chg")):
            pct = float(bar["pct_chg"])
        lu = is_limit_up(code, pct) if pct is not None else False
        r7row = r7_map.get(code) or {}
        action = "GO"
        reasons = []
        if lu:
            action = "SKIP"
            reasons.append("涨停买不进，不补替身")
        if r7row.get("action") == "BLOCK":
            action = "SKIP"
            reasons.append(str(r7row.get("note") or "r7 BLOCK"))
        if code == CHANGFEI and cf_hit:
            action = "SKIP"
            reasons.append("已到成本−10%，旧仓卖、不加")
        if not live_r7:
            reasons.append("r7 须 14:30 现场重算")
        open_verdicts.append({
            "ts_code": code,
            "action": action,
            "limit_up": lu,
            "pct_chg": pct,
            "r7": r7row.get("r7"),
            "r7_action": r7row.get("action"),
            "reasons": reasons,
        })

    session = {
        "asof": asof_s,
        "exec_date": plan.get("exec_date"),
        "writes_main_chain": False,
        "holdings_unchanged": True,
        "changfei": {
            "ts_code": CHANGFEI,
            "cost": CHANGFEI_COST,
            "last": last_cf,
            "stop_hit": cf_hit,
            "note": "卖出不受 r7 约束" if cf_hit else "未到成本 −10%，盘中再看",
        },
        "opens": open_verdicts,
        "do_not_open": plan.get("do_not_open") or [],
    }
    OUT_SESSION.write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(_render(session), encoding="utf-8")
    return session


def _render(session: dict[str, Any]) -> str:
    cf = session["changfei"]
    last = cf.get("last")
    last_s = "—" if last is None else f"{float(last):.2f}"
    lines = [
        "## 周一 E 现场闸（不写回 score_v3）",
        "",
        f"> 信号日 {session.get('asof')} · 执行日 {session.get('exec_date')} · 不改持仓 JSON",
        "",
        f"- 长飞：成本 {cf['cost']} / 最新 {last_s} / "
        f"{'卖因成立' if cf.get('stop_hit') else '未到 −10%'}",
        "",
        "| 新开 | 动作 | 涨停 | r7 | 说明 |",
        "|---|---|:---:|---:|---|",
    ]
    for r in session.get("opens") or []:
        r7 = r.get("r7")
        r7s = "待现场" if r7 is None else f"{float(r7):+.2%}"
        lines.append(
            f"| {r['ts_code']} | **{r['action']}** | "
            f"{'是' if r.get('limit_up') else '否'} | {r7s} | "
            f"{'；'.join(r.get('reasons') or [])} |"
        )
    lines += ["", "> 优迅若 SKIP（涨停或高波 r7<0），进取空着那一手，不拿盛合/海光/中船/大普微补。", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="周一 E 现场闸")
    p.add_argument("--date", default=None)
    p.add_argument("--live-r7", action="store_true", help="拉分钟线算 r7；周末不要开")
    args = p.parse_args(argv)
    session = evaluate(args.date, live_r7=bool(args.live_r7))
    print(_render(session))


if __name__ == "__main__":
    main()
