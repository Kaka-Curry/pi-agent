# -*- coding: utf-8 -*-
"""主升刚启动 vs 持仓卖因（audit-only，不写回 score_v3）。

红字换仓只在双条件同时成立：新票仍早（5日 3–15%、未走完），
且仓内已有 EXECUTION_D 卖因。涨幅榜落后 ≠ 弱。本周≥2个开仓日灭红灯。

用法：
  .venv/bin/python early_thrust_swap_lens.py
  .venv/bin/python early_thrust_swap_lens.py --date 20260821
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from lot_guard import board_label, feasible_sell_actions, min_unit
from universe import STOCK_NAME_MAP
import logging

ROOT = Path(__file__).resolve().parent
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"
ALL_PATH = ROOT / "output" / "signal_demo_all.csv"
TOP10_PATH = ROOT / "output" / "signal_demo_top10.csv"
FACTORS_PATH = ROOT / "data" / "input_data_with_factors.csv"
OUT_JSON = ROOT / "output" / "early_thrust_swap_lens.json"
OUT_MD = ROOT / "output" / "early_thrust_swap_lens.md"

RET5_EARLY_LO = 0.03
RET5_EARLY_HI = 0.15
RET10_LATE = 0.25
FUND_EARLY_MIN = 50.0
VOL_RATIO_MIN = 1.15
HARD_DD = -0.10
MF20_BLOCK_YI = -50000.0  # 万元；Tushare net_mf_amount
MF5_DIVERGE_YI = -5000.0
OVERTRADE_DAYS = 7
OVERTRADE_OPEN_DAYS = 2
EARLY_TOP_N = 12


def _yyyymmdd(s: str | None) -> str:
    if not s:
        return datetime.now().strftime("%Y%m%d")
    return str(s).replace("-", "")[:8]


def _iso(d: str) -> str:
    d = _yyyymmdd(d)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def latest_trade_date(prefer: str | None = None) -> str:
    if prefer:
        return _yyyymmdd(prefer)
    if ALL_PATH.is_file():
        all_df = pd.read_csv(ALL_PATH, usecols=["trade_date"])
        if not all_df.empty:
            return _yyyymmdd(str(all_df["trade_date"].iloc[0]))
    if TOP10_PATH.is_file():
        top = pd.read_csv(TOP10_PATH, usecols=["trade_date"])
        if not top.empty:
            return _yyyymmdd(str(top["trade_date"].iloc[0]))
    return datetime.now().strftime("%Y%m%d")


def load_all(asof: str) -> pd.DataFrame:
    if not ALL_PATH.is_file():
        return pd.DataFrame()
    df = pd.read_csv(ALL_PATH)
    if df.empty:
        return df
    df["ts_code"] = df["ts_code"].astype(str).str.strip().str.upper()
    df["_d"] = df["trade_date"].astype(str).map(_yyyymmdd)
    return df.loc[df["_d"] == asof].copy()


def load_holdings() -> list[dict[str, Any]]:
    raw = json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for book in ("aggressive", "stable"):
        payload = raw.get(book) or {}
        for h in payload.get("holdings") or []:
            code = str(h.get("ts_code") or "").strip().upper()
            if not code:
                continue
            cost = h.get("cost_price")
            last = h.get("last_price")
            pnl = None
            if cost not in (None, "") and last not in (None, ""):
                try:
                    c, p = float(cost), float(last)
                    if c:
                        pnl = p / c - 1.0
                except (TypeError, ValueError):
                    pnl = None
            rows.append(
                {
                    "ts_code": code,
                    "name": str(h.get("name") or STOCK_NAME_MAP.get(code) or code),
                    "shares": int(h.get("shares") or 0),
                    "role": str(h.get("role") or "elastic"),
                    "account": book,
                    "cost_price": cost,
                    "last_price": last,
                    "pnl_pct": pnl,
                    "filled_at": str(h.get("filled_at") or ""),
                    "weight_pct": h.get("weight_pct"),
                }
            )
    return rows


def fill_open_days(holdings: list[dict[str, Any]], asof: str) -> list[str]:
    cut = datetime.strptime(asof, "%Y%m%d") - timedelta(days=OVERTRADE_DAYS)
    seen: list[str] = []
    for h in holdings:
        raw = h.get("filled_at") or ""
        if len(raw) < 10:
            continue
        try:
            dt = datetime.strptime(raw[:10], "%Y-%m-%d")
        except ValueError as exc:
            logging.warning("[SILENT-FAIL] filled_at 日期解析失败，该条跳过: %s", exc)
            continue
        if dt >= cut:
            day = dt.strftime("%Y-%m-%d")
            if day not in seen:
                seen.append(day)
    return seen


def trade_calendar(asof: str) -> list[str]:
    if not FACTORS_PATH.is_file():
        return [asof]
    s = pd.read_csv(FACTORS_PATH, usecols=["trade_date"])["trade_date"].astype(str)
    days = sorted({_yyyymmdd(x) for x in s if _yyyymmdd(x) <= asof})
    return days or [asof]


def clock_d(filled_at: str, asof: str, days: list[str]) -> int | None:
    if len(filled_at) < 10:
        return None
    fill = _yyyymmdd(filled_at[:10])
    window = [d for d in days if fill <= d <= asof]
    if not window:
        return None
    return len(window) - 1


def load_moneyflow(codes: list[str], asof: str) -> dict[str, dict[str, float | None]]:
    out: dict[str, dict[str, float | None]] = {c: {"mf5": None, "mf20": None} for c in codes}
    if not FACTORS_PATH.is_file() or not codes:
        return out
    df = pd.read_csv(FACTORS_PATH, usecols=["trade_date", "ts_code", "net_mf_amount"])
    df["ts_code"] = df["ts_code"].astype(str).str.strip().str.upper()
    df["trade_date"] = df["trade_date"].astype(str).map(_yyyymmdd)
    df = df[df["ts_code"].isin(codes) & (df["trade_date"] <= asof)]
    df["net_mf_amount"] = pd.to_numeric(df["net_mf_amount"], errors="coerce")
    for code, g in df.groupby("ts_code", sort=False):
        g = g.sort_values("trade_date")
        out[str(code)] = {
            "mf5": float(g["net_mf_amount"].tail(5).sum()) if len(g) else None,
            "mf20": float(g["net_mf_amount"].tail(20).sum()) if len(g) else None,
        }
    return out


def _f(row: pd.Series | None, col: str) -> float | None:
    if row is None or col not in row.index:
        return None
    try:
        x = float(row[col])
    except (TypeError, ValueError):  # AUDIT-OK: _f 取列助手：缺失列返回 None，下游显式判空
        return None
    if pd.isna(x):
        return None
    return x


def classify_name(row: pd.Series, held: set[str], mf20: float | None) -> dict[str, Any]:
    code = str(row["ts_code"])
    name = str(row.get("name") or STOCK_NAME_MAP.get(code) or code)
    r5 = _f(row, "ret_5d")
    r10 = _f(row, "ret_10d")
    r60 = _f(row, "ret_60d")
    fund = _f(row, "fund_v3")
    vol = _f(row, "vol_day_ratio")
    tag = str(row.get("v3_stage_tag") or "").strip()
    cross = int(_f(row, "v3_stage_ma60_cross") or 0) == 1 or tag == "MA60_CROSS"
    score = _f(row, "score_v3")
    rank = _f(row, "rank_today_v3")

    base = {
        "ts_code": code,
        "name": name,
        "ret_5d": r5,
        "ret_10d": r10,
        "ret_60d": r60,
        "fund_v3": fund,
        "vol_day_ratio": vol,
        "v3_stage_tag": tag,
        "score_v3": score,
        "rank_today_v3": rank,
        "mf20": mf20,
        "held": code in held,
    }
    if code in held:
        return {**base, "tier": "HELD", "why": "已在两户持仓"}
    if r5 is None:
        return {**base, "tier": "SKIP", "why": "无5日收益"}
    if r5 > RET5_EARLY_HI or (r10 is not None and r10 > RET10_LATE):
        return {**base, "tier": "LATE", "why": "5日或10日已走过头"}
    mf_block = mf20 is not None and mf20 <= MF20_BLOCK_YI
    early_shape = (
        RET5_EARLY_LO <= r5 <= RET5_EARLY_HI
        and (r10 is None or r10 <= RET10_LATE)
        and (cross or (vol is not None and vol >= VOL_RATIO_MIN))
    )
    if not early_shape:
        return {**base, "tier": "SKIP", "why": "未达刚启动形态"}
    if mf_block:
        return {**base, "tier": "BLOCK_MF", "why": "主力20日净流出超过约5亿，资金闸"}
    if fund is not None and fund < FUND_EARLY_MIN:
        return {**base, "tier": "WATCH_FUND", "why": f"形态还早但基本面分 {fund:.0f}<{FUND_EARLY_MIN:.0f}"}
    return {**base, "tier": "EARLY", "why": "刚启动：5日未过15%且量能/站上MA60"}


def sell_reasons(
    h: dict[str, Any],
    sig: pd.Series | None,
    mf: dict[str, float | None],
    clock: int | None,
) -> list[str]:
    reasons: list[str] = []
    pnl = h.get("pnl_pct")
    if pnl is not None and pnl <= HARD_DD:
        reasons.append(f"硬回撤 {pnl:.1%}≤−10%")
    if clock is not None and clock >= 5 and pnl is not None and pnl < 0:
        reasons.append(f"5日时钟 D{clock} 且相对成本回吐 {pnl:.1%}")
    r5 = _f(sig, "ret_5d")
    mf5, mf20 = mf.get("mf5"), mf.get("mf20")
    if (
        r5 is not None
        and r5 > 0.02
        and mf5 is not None
        and mf5 <= MF5_DIVERGE_YI
        and mf20 is not None
        and mf20 < 0
    ):
        reasons.append("价涨钱走（5日上涨且5日/20日主力净流出）")
    return reasons


def run(asof: str | None = None) -> dict[str, Any]:
    asof = latest_trade_date(asof)
    holdings = load_holdings()
    held = {h["ts_code"] for h in holdings}
    all_df = load_all(asof)
    days = trade_calendar(asof)
    open_days = fill_open_days(holdings, asof)
    overtrade = len(open_days) >= OVERTRADE_OPEN_DAYS

    codes_mf = list(held)
    if not all_df.empty:
        codes_mf.extend(all_df["ts_code"].astype(str).tolist())
    mf_map = load_moneyflow(sorted(set(codes_mf)), asof)

    classified: list[dict[str, Any]] = []
    if not all_df.empty:
        for _, row in all_df.iterrows():
            mf20 = (mf_map.get(str(row["ts_code"])) or {}).get("mf20")
            classified.append(classify_name(row, held, mf20))

    early = [c for c in classified if c["tier"] == "EARLY"]
    early.sort(key=lambda x: (x.get("score_v3") is None, -(x.get("score_v3") or 0)))
    late = [c for c in classified if c["tier"] == "LATE"]
    late.sort(key=lambda x: -(x.get("ret_5d") or 0))
    watch_fund = [c for c in classified if c["tier"] == "WATCH_FUND"]
    watch_fund.sort(key=lambda x: (x.get("score_v3") is None, -(x.get("score_v3") or 0)))

    sig_by: dict[str, pd.Series] = {}
    if not all_df.empty:
        sig_by = {str(r["ts_code"]): r for _, r in all_df.iterrows()}

    holding_rows: list[dict[str, Any]] = []
    outgoing: list[dict[str, Any]] = []
    for h in holdings:
        code = h["ts_code"]
        clock = clock_d(h.get("filled_at") or "", asof, days)
        sig = sig_by.get(code)
        raw_reasons = sell_reasons(h, sig, mf_map.get(code) or {}, clock)
        if h["role"] == "core":
            reasons = [r for r in raw_reasons if "硬回撤" in r]
            observe = [r for r in raw_reasons if "硬回撤" not in r]
        else:
            reasons = raw_reasons
            observe = []
        row = {
            **h,
            "clock_d": clock,
            "sell_reasons": reasons,
            "observe": observe,
            "ret_5d": _f(sig, "ret_5d"),
            "ret_10d": _f(sig, "ret_10d"),
            "fund_v3": _f(sig, "fund_v3"),
            "score_v3": _f(sig, "score_v3"),
            "lot_line": (
                f"{board_label(code)}最低{min_unit(code)}股；"
                + " / ".join(feasible_sell_actions(code, int(h["shares"])))
            ),
        }
        holding_rows.append(row)
        if reasons and h["account"] == "aggressive":
            outgoing.append(row)

    red_ok = bool(early) and bool(outgoing) and not overtrade
    if overtrade:
        lamp = "OFF"
        lamp_note = f"近{OVERTRADE_DAYS}日开仓日 {', '.join(open_days)}，灭红灯，不为换血新开"
    elif red_ok:
        lamp = "RED"
        lamp_note = "新票还早且进取户已有卖因，红字换仓"
    elif early and not outgoing:
        lamp = "YELLOW"
        lamp_note = "有刚启动新票，但仓内卖因未成立，只黄字观察"
    elif outgoing and not early:
        lamp = "YELLOW"
        lamp_note = "仓内有卖因，但没有还早的新票可换"
    else:
        lamp = "OFF"
        lamp_note = "无刚启动新票，仓内也无卖因"

    payload = {
        "asof": asof,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "audit_only": True,
        "writes_score_v3": False,
        "lamp": lamp,
        "lamp_note": lamp_note,
        "overtrade": overtrade,
        "open_days": open_days,
        "n_early": len(early),
        "n_outgoing": len(outgoing),
        "early": early[:EARLY_TOP_N],
        "late_top": late[:8],
        "watch_fund": watch_fund[:8],
        "holdings": holding_rows,
        "outgoing": outgoing,
        "rules": {
            "ret5_early": [RET5_EARLY_LO, RET5_EARLY_HI],
            "ret10_late": RET10_LATE,
            "fund_min": FUND_EARLY_MIN,
            "vol_ratio_min": VOL_RATIO_MIN,
            "hard_dd": HARD_DD,
            "mf20_block_yi": MF20_BLOCK_YI,
        },
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(render_markdown(payload), encoding="utf-8")
    return payload


def _pct(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x:+.1%}"


def _num(x: float | None, nd: int = 1) -> str:
    if x is None:
        return "—"
    return f"{x:.{nd}f}"


def render_markdown(payload: dict[str, Any]) -> str:
    lamp = payload.get("lamp")
    if lamp == "RED":
        head = '<span style="color:#c62828;font-weight:700">【红】换仓提醒</span>'
    elif lamp == "YELLOW":
        head = '<span style="color:#f9a825;font-weight:700">【黄】观察</span>'
    else:
        head = '<span style="color:#616161;font-weight:700">【灭灯】不换</span>'
    lines = [
        "## 刚启动换仓透镜（audit-only）",
        "",
        f"> 信号日 **{_iso(str(payload.get('asof')))}** ｜ {head} ｜ {payload.get('lamp_note')}",
        "",
        "> 不写回 score_v3。红 = 新票还早 **且** 进取户卖因成立。弱 ≠ 5 日落后。",
        "",
    ]
    early = payload.get("early") or []
    if early:
        lines += [
            "### 还早的新票",
            "",
            "| 代码 | 名称 | 5日 | 10日 | 基本面 | 量比 | 阶段 | v3 | 为何还早 |",
            "|---|---|---:|---:|---:|---:|---|---:|---|",
        ]
        for r in early:
            lines.append(
                f"| {r['ts_code']} | {r['name']} | {_pct(r.get('ret_5d'))} | {_pct(r.get('ret_10d'))} | "
                f"{_num(r.get('fund_v3'))} | {_num(r.get('vol_day_ratio'), 2)} | "
                f"{r.get('v3_stage_tag') or '—'} | {_num(r.get('score_v3'), 3)} | {r.get('why')} |"
            )
        lines.append("")
    else:
        lines += ["### 还早的新票", "", "当日截面没有刚启动、过资金闸的新票。", ""]

    late = payload.get("late_top") or []
    if late:
        lines += [
            "### 已晚（禁止红字去追）",
            "",
            "| 代码 | 名称 | 5日 | 10日 |",
            "|---|---|---:|---:|",
        ]
        for r in late:
            lines.append(
                f"| {r['ts_code']} | {r['name']} | {_pct(r.get('ret_5d'))} | {_pct(r.get('ret_10d'))} |"
            )
        lines.append("")

    lines += [
        "### 持仓审视",
        "",
        "| 户 | 代码 | 名称 | 角色 | 时钟 | 相对成本 | 5日 | 卖因 | 手数 |",
        "|---|---|---|---|---:|---:|---:|---|---|",
    ]
    for h in payload.get("holdings") or []:
        reasons = "；".join(h.get("sell_reasons") or []) or "无"
        clock = h.get("clock_d")
        clock_s = "—" if clock is None else f"D{clock}"
        lines.append(
            f"| {h['account']} | {h['ts_code']} | {h['name']} | {h['role']} | {clock_s} | "
            f"{_pct(h.get('pnl_pct'))} | {_pct(h.get('ret_5d'))} | {reasons} | {h.get('lot_line')} |"
        )
    lines += [
        "",
        f"开仓日（近{OVERTRADE_DAYS}日）：{', '.join(payload.get('open_days') or []) or '无'}",
        "",
        f"> 产出 `{OUT_MD.relative_to(ROOT)}` / `{OUT_JSON.relative_to(ROOT)}`。",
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
        return (
            "## 刚启动换仓透镜（audit-only）\n\n"
            f"> 生成失败：{exc}。可手动运行 `python early_thrust_swap_lens.py`。\n"
        )


def main() -> None:
    p = argparse.ArgumentParser(description="刚启动换仓透镜（不改 score_v3）")
    p.add_argument("--date", default=None, help="YYYYMMDD")
    p.add_argument("--section", action="store_true")
    args = p.parse_args()
    if args.section:
        print(format_recap_section(args.date))
        return
    payload = run(asof=args.date)
    print(render_markdown(payload))
    print(f"wrote {OUT_MD}  lamp={payload['lamp']}  early={payload['n_early']}")


if __name__ == "__main__":
    main()
