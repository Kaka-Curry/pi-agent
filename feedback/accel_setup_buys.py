# -*- coding: utf-8 -*-
"""升势放量旗 → 浪中透镜。audit-only，不进 monday_e_plan，不写回 score_v3。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lot_guard import board_label, min_unit
from v3_lead_overlay import tag_lead_flags

ALL = ROOT / "output" / "signal_demo_all.csv"
HOLD = ROOT / "data" / "dual_account_holdings.json"
PANEL = ROOT / "data" / "input_data_with_factors.csv"
OUT_MD = ROOT / "output" / "accel_setup_buys.md"
OUT_JSON = ROOT / "output" / "accel_setup_buys.json"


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


def _action(code: str, held: set[str]) -> str:
    if code in held:
        return "已持有，不加"
    if code.startswith("688"):
        return "浪中 · audit-only，不进计划（稳健禁 688）"
    return "浪中 · audit-only，不进计划"


def _ensure_accel(d: pd.DataFrame, asof) -> pd.DataFrame:
    out = d.copy()
    if "v3_accel_setup" in out.columns and out["v3_accel_setup"].notna().any():
        out["v3_accel_setup"] = out["v3_accel_setup"].astype(bool)
        return out
    if not PANEL.is_file():
        out["v3_accel_setup"] = False
        return out
    prices = pd.read_csv(
        PANEL,
        usecols=["trade_date", "ts_code", "close", "vol", "ret_1d", "ret_20d"],
    )
    tagged = tag_lead_flags(out, prices, asof)
    out["v3_accel_setup"] = tagged["v3_accel_setup"].astype(bool).to_numpy()
    if "v3_lead_chase" not in out.columns:
        out["v3_lead_chase"] = tagged["v3_lead_chase"].astype(bool).to_numpy()
    return out


def run() -> dict[str, Any]:
    df = pd.read_csv(ALL)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    d = df[df["trade_date"] == df["trade_date"].max()].copy()
    asof = pd.Timestamp(d["trade_date"].iloc[0])
    d = _ensure_accel(d, asof)
    held = _held()
    accel = d[d["v3_accel_setup"].astype(bool)].copy()
    if "score_v3" in accel.columns:
        accel = accel.sort_values("score_v3", ascending=False)
    rows = []
    for _, r in accel.iterrows():
        code = str(r["ts_code"])
        lot = min_unit(code)
        px = float(r["close"])
        rows.append({
            "name": str(r.get("name") or ""),
            "ts_code": code,
            "held": code in held,
            "lot_notional": round(px * lot, 0),
            "board": board_label(code),
            "rank": int(r["rank_today_v3"]) if "rank_today_v3" in r and pd.notna(r.get("rank_today_v3")) else None,
            "score_v3": float(r["score_v3"]) if "score_v3" in r and pd.notna(r.get("score_v3")) else None,
            "action": _action(code, held),
        })
    chase = []
    if "v3_lead_chase" in d.columns:
        chase = d[d["v3_lead_chase"].astype(bool)]["name"].astype(str).tolist()
    payload = {
        "asof": str(asof.date()),
        "n": len(rows),
        "rows": rows,
        "chase": chase,
        "audit_only": True,
        "writes_score_v3": False,
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(render_markdown(payload) + "\n", encoding="utf-8")
    return payload


def render_markdown(payload: dict[str, Any]) -> str:
    asof = payload.get("asof") or ""
    rows = payload.get("rows") or []
    lines = [
        f"# 升势放量（浪中 · 非计划源） · {asof}",
        "",
        "> audit-only。20 日已涨、量比≥1.2、距 10 日高≤4%、当天收阳、当天没涨停、不是涨停次日追。",
        "> **不进 monday_e_plan。** 推荐只认 `monday_e_plan.open`。不是涨停预言。",
        "> 不写 score_v3。",
        "",
        f"升势放量旗 {len(rows)} 只。精度约 2.7%，召回约 16%，97% 不是次日板。",
        "",
        "| 名称 | 代码 | 持仓 | 一手 | 板 | rank | 动作 |",
        "|---|---|---|---:|---|---:|---|",
    ]
    for r in rows:
        own = "已持有" if r.get("held") else "未持有"
        rank = r.get("rank")
        rank_s = "—" if rank is None else str(rank)
        lines.append(
            f"| {r.get('name')} | {r.get('ts_code')} | {own} | "
            f"{float(r.get('lot_notional') or 0):,.0f} | {r.get('board')} | "
            f"{rank_s} | {r.get('action')} |"
        )
    chase = payload.get("chase") or []
    if chase:
        lines += ["", f"涨停次日追（已从本旗排除）：{', '.join(chase)}", ""]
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
        return extra + body.replace("# 升势放量（浪中 · 非计划源）", "## 升势放量（audit-only）", 1)
    except Exception as exc:
        return (
            "## 升势放量（audit-only）\n\n"
            f"> 生成失败：{exc}。可手动运行 `python feedback/accel_setup_buys.py`。\n"
        )


def main() -> None:
    payload = run()
    print(render_markdown(payload))
    print("wrote", OUT_MD)


if __name__ == "__main__":
    main()
