# -*- coding: utf-8 -*-
"""CH-3 透镜（audit-only）：壳 / E/P / 异常换手，标持仓与 Top20。不写回 score_v3。"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from ch3_data import attach_ch3_flags, _yyyymmdd
from universe import STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"
ALL_PATH = ROOT / "output" / "signal_demo_all.csv"
TOP10_PATH = ROOT / "output" / "signal_demo_top10.csv"
OUT_JSON = ROOT / "output" / "ch3_lens.json"
OUT_MD = ROOT / "output" / "ch3_lens.md"


def latest_trade_date(prefer: str | None = None) -> str:
    if prefer:
        return _yyyymmdd(prefer)
    for path in (ALL_PATH, TOP10_PATH):
        if path.is_file():
            df = pd.read_csv(path, usecols=["trade_date"])
            if not df.empty:
                return _yyyymmdd(str(df["trade_date"].iloc[0]))
    return datetime.now().strftime("%Y%m%d")


def load_holdings() -> list[dict[str, Any]]:
    if not HOLDINGS_PATH.is_file():
        return []
    raw = json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for book in ("aggressive", "stable"):
        for h in (raw.get(book) or {}).get("holdings") or []:
            code = str(h.get("ts_code") or "").strip().upper()
            if not code:
                continue
            rows.append(
                {
                    "ts_code": code,
                    "name": str(h.get("name") or STOCK_NAME_MAP.get(code) or code),
                    "account": book,
                    "role": str(h.get("role") or ""),
                }
            )
    return rows


def _load_ranked(asof: str, n: int = 20) -> pd.DataFrame:
    if not ALL_PATH.is_file():
        return pd.DataFrame()
    df = pd.read_csv(ALL_PATH)
    if df.empty:
        return df
    df["_d"] = df["trade_date"].astype(str).map(_yyyymmdd)
    day = df.loc[df["_d"] == asof].copy()
    if day.empty:
        return day
    score_col = "score_v3" if "score_v3" in day.columns else day.columns[-1]
    return day.sort_values(score_col, ascending=False).head(n)


def _flag_row(r: pd.Series) -> str:
    bits = []
    if bool(r.get("ch3_shell")):
        bits.append("SHELL")
    ep = r.get("ch3_ep_rank")
    if pd.notna(ep):
        bits.append(f"E/P {float(ep):.0%}")
    if bool(r.get("ch3_turn_hot")):
        bits.append("换手热")
    if bool(r.get("ch3_illiquid")):
        bits.append("Amihud高")
    if not bits:
        bits.append("ok")
    return " · ".join(bits)


def run(asof: str | None = None) -> dict[str, Any]:
    d = latest_trade_date(asof)
    holdings = load_holdings()
    hold_df = pd.DataFrame(holdings)
    if hold_df.empty:
        hold_df = pd.DataFrame(columns=["ts_code", "name", "account", "role"])
    hold_df = attach_ch3_flags(hold_df, trade_date=d)

    top = _load_ranked(d, 20)
    if not top.empty:
        top = attach_ch3_flags(top, trade_date=d)

    hold_rows = []
    n_shell = 0
    for _, r in hold_df.iterrows():
        if bool(r.get("ch3_shell")):
            n_shell += 1
        hold_rows.append(
            {
                "ts_code": r["ts_code"],
                "name": r.get("name") or "",
                "account": r.get("account") or "",
                "shell": bool(r.get("ch3_shell")),
                "ep_rank": None if pd.isna(r.get("ch3_ep_rank")) else round(float(r["ch3_ep_rank"]), 3),
                "turn_hot": bool(r.get("ch3_turn_hot")),
                "keep": bool(r.get("ch3_keep", True)),
                "flag": _flag_row(r),
            }
        )

    top_rows = []
    n_top_shell = 0
    if not top.empty:
        for _, r in top.iterrows():
            if bool(r.get("ch3_shell")):
                n_top_shell += 1
            top_rows.append(
                {
                    "ts_code": str(r.get("ts_code") or ""),
                    "name": str(r.get("name") or STOCK_NAME_MAP.get(str(r.get("ts_code") or ""), "")),
                    "shell": bool(r.get("ch3_shell")),
                    "ep_rank": None if pd.isna(r.get("ch3_ep_rank")) else round(float(r["ch3_ep_rank"]), 3),
                    "keep": bool(r.get("ch3_keep", True)),
                    "flag": _flag_row(r),
                }
            )

    lamp = "红" if n_shell or n_top_shell else "绿"
    payload = {
        "audit_only": True,
        "writes_main_chain": False,
        "asof": f"{d[:4]}-{d[4:6]}-{d[6:8]}",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "lamp": lamp,
        "n_hold_shell": n_shell,
        "n_top_shell": n_top_shell,
        "holdings": hold_rows,
        "top20": top_rows,
        "source": hold_df["ch3_source"].iloc[0] if "ch3_source" in hold_df.columns and not hold_df.empty else "direct",
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render_markdown(payload), encoding="utf-8")
    return payload


def render_markdown(payload: dict[str, Any]) -> str:
    lines = [
        "## CH-3 透镜（audit-only）",
        "",
        f"> 数据日 **{payload.get('asof')}** ｜ 灯={payload.get('lamp')} ｜ "
        f"持仓壳 {payload.get('n_hold_shell')} ｜ Top20壳 {payload.get('n_top_shell')} ｜ **不写回 score_v3**",
        "",
        "Liu–Stambaugh–Yuan：最小 30% 流通市值 = 壳；价值用 E/P 不是 B/M。",
        "",
        "### 持仓",
        "",
        "| 账户 | 代码 | 名称 | 旗 |",
        "|------|------|------|----|",
    ]
    holds = payload.get("holdings") or []
    if not holds:
        lines.append("| — | — | — | 无持仓 |")
    else:
        for r in holds:
            lines.append(
                f"| {r.get('account')} | {r.get('ts_code')} | {r.get('name')} | {r.get('flag')} |"
            )
    lines += ["", "### 生产 Top20", "", "| 代码 | 名称 | 旗 |", "|------|------|----|"]
    tops = payload.get("top20") or []
    if not tops:
        lines.append("| — | — | 无 signal_demo_all |")
    else:
        for r in tops:
            lines.append(f"| {r.get('ts_code')} | {r.get('name')} | {r.get('flag')} |")
    lines += [
        "",
        "> SHELL / Amihud 高 = 观察池降权，不是卖出指令。paper 臂 `experiment_ch3` 只对照不晋升。",
        "",
    ]
    return "\n".join(lines)


def format_recap_section(as_of: str | None = None) -> str:
    want = _yyyymmdd(as_of) if as_of else None
    if OUT_JSON.is_file():
        prev = json.loads(OUT_JSON.read_text(encoding="utf-8"))
        if not want or _yyyymmdd(str(prev.get("asof"))) == want:
            return render_markdown(prev)
    try:
        return render_markdown(run(asof=want))
    except Exception as exc:
        return f"## CH-3 透镜（audit-only）\n\n> 生成失败：{exc}。可手动运行 `python ch3_lens.py`。\n"


def main() -> None:
    p = argparse.ArgumentParser(description="CH-3 透镜（不改 score_v3）")
    p.add_argument("--date", default=None, help="YYYYMMDD")
    p.add_argument("--section", action="store_true")
    args = p.parse_args()
    if args.section:
        print(format_recap_section(args.date))
        return
    payload = run(asof=args.date)
    print(render_markdown(payload))
    print(f"wrote {OUT_MD}  lamp={payload['lamp']}  hold_shell={payload['n_hold_shell']}")


if __name__ == "__main__":
    main()
