# -*- coding: utf-8 -*-
"""池内涨停反思 + 逐票档案（audit-only）。

每日扫候选池：谁涨停、涨停前一天形态门卡在哪、系统有没有先识别。
逐票只记可计数的卡住原因，不编主力故事。统一地板仍有效。
不写 score_v3，不进 monday_e_plan，不因一只涨停改门槛。

用法：
  .venv/bin/python limitup_reflect.py
  .venv/bin/python limitup_reflect.py --asof 20260911
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from universe import (
    CANDIDATE_TS_CODES,
    SEMICONDUCTOR_MATERIAL_CODES,
    STOCK_NAME_MAP,
)
from v3_lead_overlay import (
    _prep_prices,
    compute_stage_flag_frame,
    is_limit_up_ret,
)

ROOT = Path(__file__).resolve().parent
BARS = ROOT / "data" / "input_data_with_factors.csv"
BARS_FALLBACK = ROOT / "data" / "input_data.csv"
ENRICH = ROOT / "data" / "enrichment_daily.csv"
TOP10 = ROOT / "output" / "signal_demo_top10.csv"
MONDAY = ROOT / "output" / "monday_e_plan.json"
PREWAVE = ROOT / "output" / "prewave_now_plan.json"
PLAYBOOKS = ROOT / "data" / "stock_playbooks.json"
OUT_JSON = ROOT / "output" / "limitup_reflect.json"
OUT_MD = ROOT / "output" / "limitup_reflect.md"
OUT_LOG = ROOT / "output" / "limitup_reflect.jsonl"

FLOOR = {
    "no_open_on_today_limit_up": True,
    "lead_ret20_min": 0.08,
    "prewave_ret20": [-0.08, 0.08],
    "prewave_dd60_min": 0.15,
    "prewave_lg3_min": 0.0,
    "hard_consec": 3,
}
STUCK_REPEAT = 3


def _iso(asof: str | None) -> str:
    if asof:
        s = "".join(ch for ch in str(asof) if ch.isdigit())[:8]
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return ""


def _load_plans() -> set[str]:
    codes: set[str] = set()
    for path in (MONDAY, PREWAVE):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError):
            continue
        raw = data.get("open")
        if isinstance(raw, list):
            for row in raw:
                if isinstance(row, dict) and row.get("ts_code"):
                    codes.add(str(row["ts_code"]).upper())
        planned = data.get("planned")
        if isinstance(planned, dict):
            for book in planned.values():
                if not isinstance(book, dict):
                    continue
                for row in book.get("open") or []:
                    if isinstance(row, dict) and row.get("ts_code"):
                        codes.add(str(row["ts_code"]).upper())
    return codes


def _load_top10() -> set[str]:
    if not TOP10.is_file():
        return set()
    df = pd.read_csv(TOP10)
    if df.empty or "ts_code" not in df.columns:
        return set()
    return {str(c).upper() for c in df["ts_code"].dropna()}


def classify_stuck(prev: dict[str, Any] | None) -> list[str]:
    """涨停前一交易日的门。空=没有前一日。"""
    if not prev:
        return ["缺前一日"]
    reasons: list[str] = []
    r20 = prev.get("ret_20d")
    dd60 = prev.get("dd60")
    lg3 = prev.get("lg3")
    consec = prev.get("lg_consec")
    volr = prev.get("volr")
    try:
        if r20 is None or pd.isna(r20) or float(r20) <= FLOOR["lead_ret20_min"]:
            reasons.append("缩量回踩:20日未>+8%")
    except (TypeError, ValueError):
        reasons.append("缩量回踩:20日未>+8%")
    lo, hi = FLOOR["prewave_ret20"]
    try:
        if r20 is None or pd.isna(r20) or not (lo <= float(r20) < hi):
            reasons.append("浪前:20日不在[-8%,8%)")
    except (TypeError, ValueError):
        reasons.append("浪前:20日不在[-8%,8%)")
    try:
        if dd60 is None or pd.isna(dd60) or float(dd60) < FLOOR["prewave_dd60_min"]:
            reasons.append("浪前:60日回撤<15%")
    except (TypeError, ValueError):
        reasons.append("浪前:60日回撤<15%")
    try:
        if lg3 is None or pd.isna(lg3) or float(lg3) <= FLOOR["prewave_lg3_min"]:
            reasons.append("浪前:3日大单未净流入")
    except (TypeError, ValueError):
        reasons.append("浪前:3日大单未净流入")
    try:
        if consec is None or pd.isna(consec) or int(consec) < int(FLOOR["hard_consec"]):
            reasons.append("第三门:连入<3")
    except (TypeError, ValueError):
        reasons.append("第三门:连入<3")
    try:
        if volr is not None and not pd.isna(volr) and float(volr) >= 0.90:
            reasons.append("缩量:量比>=0.90")
    except (TypeError, ValueError):
        pass
    return reasons


def was_identified(
    *,
    in_top10: bool,
    prev_flags: dict[str, Any] | None,
    in_plan: bool,
) -> bool:
    if in_top10 or in_plan:
        return True
    if not prev_flags:
        return False
    return bool(
        prev_flags.get("v3_lead_setup")
        or prev_flags.get("v3_prewave_setup")
        or prev_flags.get("v3_prewave_hard")
        or prev_flags.get("v3_accel_setup")
    )


def _empty_card(code: str) -> dict[str, Any]:
    return {
        "ts_code": code,
        "name": STOCK_NAME_MAP.get(code, code),
        "material": code in set(SEMICONDUCTOR_MATERIAL_CODES),
        "n_limit_up_60d": 0,
        "n_miss": 0,
        "n_seen": 0,
        "last_limit_up": None,
        "last_status": None,
        "last_stuck": [],
        "stuck_counts": {},
        "typical_stuck": None,
        "notes": [],
    }


def _read_playbooks(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"stock_playbooks.json 读失败，拒写：{exc}") from exc
    if not isinstance(data, dict) or "cards" not in data:
        raise ValueError("stock_playbooks.json 缺 cards，拒写以免抹掉档案")
    return data


def load_playbooks() -> dict[str, Any]:
    existing = _read_playbooks(PLAYBOOKS)
    if existing is not None:
        return existing
    return {
        "version": 1,
        "notes": "逐票档案。统一地板仍有效。audit-only，不写 score_v3。",
        "floor": FLOOR,
        "cards": {},
    }


def update_card(card: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    out = dict(card)
    same_day = out.get("last_limit_up") == event.get("asof")
    out["last_limit_up"] = event.get("asof")
    out["last_status"] = event.get("status")
    out["last_stuck"] = list(event.get("stuck") or [])
    if same_day:
        return out
    if event.get("status") == "miss":
        out["n_miss"] = int(out.get("n_miss") or 0) + 1
        counts = dict(out.get("stuck_counts") or {})
        for r in out["last_stuck"]:
            counts[r] = int(counts.get(r) or 0) + 1
        out["stuck_counts"] = counts
        typical = None
        if counts:
            key, n = max(counts.items(), key=lambda kv: kv[1])
            if n >= STUCK_REPEAT:
                typical = key
        out["typical_stuck"] = typical
    else:
        out["n_seen"] = int(out.get("n_seen") or 0) + 1
    return out


def _load_bars() -> pd.DataFrame:
    path = BARS if BARS.is_file() else BARS_FALLBACK
    return pd.read_csv(path, parse_dates=["trade_date"])


def _ensure_bias(panel: pd.DataFrame) -> pd.DataFrame:
    out = panel.copy()
    if "bias_ma20" in out.columns:
        return out
    ma20 = out.groupby("ts_code")["close"].transform(
        lambda s: s.rolling(20, min_periods=10).mean()
    )
    out["bias_ma20"] = pd.to_numeric(out["close"], errors="coerce") / ma20 - 1.0
    return out


def _merge_lg(prices: pd.DataFrame) -> pd.DataFrame:
    out = prices.copy()
    if "buy_lg_amount" in out.columns and "sell_lg_amount" in out.columns:
        return out
    if not ENRICH.is_file():
        return out
    en = pd.read_csv(ENRICH)
    if "ts_code" not in en.columns or "trade_date" not in en.columns:
        return out
    en["ts_code"] = en["ts_code"].astype(str).str.upper()
    en["trade_date"] = pd.to_datetime(en["trade_date"])
    keep = [c for c in ("ts_code", "trade_date", "buy_lg_amount", "sell_lg_amount") if c in en.columns]
    if len(keep) < 4:
        return out
    out["ts_code"] = out["ts_code"].astype(str).str.upper()
    out["trade_date"] = pd.to_datetime(out["trade_date"])
    return out.merge(en[keep], on=["ts_code", "trade_date"], how="left")


def _row_metrics(panel: pd.DataFrame, flags: pd.DataFrame, code: str, day) -> dict[str, Any] | None:
    sub = panel[(panel["ts_code"] == code) & (panel["trade_date"] == day)]
    if sub.empty:
        return None
    r = sub.iloc[-1]
    fl = flags.loc[sub.index[-1]] if sub.index[-1] in flags.index else None
    close = float(pd.to_numeric(r.get("close"), errors="coerce") or 0)
    high60 = pd.to_numeric(r.get("high60"), errors="coerce")
    dd60 = None
    if pd.notna(high60) and float(high60) > 0:
        dd60 = 1.0 - close / float(high60)
    return {
        "ret_1d": None if pd.isna(r.get("ret_1d")) else float(r.get("ret_1d")),
        "ret_20d": None if pd.isna(r.get("ret_20d")) else float(r.get("ret_20d")),
        "volr": None if pd.isna(r.get("volr")) else float(r.get("volr")),
        "lg3": None if fl is None or pd.isna(fl.get("lg3")) else float(fl.get("lg3")),
        "lg_consec": None if fl is None or pd.isna(fl.get("lg_consec")) else int(fl.get("lg_consec")),
        "dd60": dd60,
        "v3_lead_setup": bool(fl.get("v3_lead_setup")) if fl is not None else False,
        "v3_prewave_setup": bool(fl.get("v3_prewave_setup")) if fl is not None else False,
        "v3_prewave_hard": bool(fl.get("v3_prewave_hard")) if fl is not None else False,
        "v3_accel_setup": bool(fl.get("v3_accel_setup")) if fl is not None else False,
    }


def build(as_of: str | None = None) -> dict[str, Any]:
    prices = _load_bars()
    prices["ts_code"] = prices["ts_code"].astype(str).str.upper()
    prices = _merge_lg(prices)
    asof = pd.to_datetime(_iso(as_of) or prices["trade_date"].max())
    panel = _ensure_bias(_prep_prices(prices, asof))
    panel = panel[panel["ts_code"].isin({c.upper() for c in CANDIDATE_TS_CODES})]
    flags = compute_stage_flag_frame(panel)
    days = sorted(panel["trade_date"].dropna().unique())
    days = [d for d in days if pd.Timestamp(d) <= asof]
    if not days:
        raise SystemExit("无交易日")
    today = pd.Timestamp(days[-1])
    prev_day = pd.Timestamp(days[-2]) if len(days) >= 2 else None
    top10 = _load_top10()
    plans = _load_plans()
    books = load_playbooks()
    cards = books.setdefault("cards", {})
    for raw in CANDIDATE_TS_CODES:
        code0 = str(raw).upper()
        if code0 not in cards:
            cards[code0] = _empty_card(code0)

    today_panel = panel[panel["trade_date"] == today]
    events: list[dict[str, Any]] = []
    for code in sorted({c.upper() for c in CANDIDATE_TS_CODES}):
        row = today_panel[today_panel["ts_code"] == code]
        if row.empty:
            continue
        ret = pd.to_numeric(row.iloc[-1].get("ret_1d"), errors="coerce")
        if not is_limit_up_ret(code, None if pd.isna(ret) else float(ret)):
            continue
        prev = _row_metrics(panel, flags, code, prev_day) if prev_day is not None else None
        identified = was_identified(
            in_top10=code in top10,
            prev_flags=prev,
            in_plan=code in plans,
        )
        stuck = [] if identified else classify_stuck(prev)
        ev = {
            "asof": today.strftime("%Y-%m-%d"),
            "ts_code": code,
            "name": STOCK_NAME_MAP.get(code, code),
            "ret_1d": None if pd.isna(ret) else float(ret),
            "status": "seen" if identified else "miss",
            "in_top10": code in top10,
            "in_plan": code in plans,
            "prev_lead": bool(prev.get("v3_lead_setup")) if prev else False,
            "prev_prewave": bool(prev.get("v3_prewave_setup")) if prev else False,
            "prev_hard": bool(prev.get("v3_prewave_hard")) if prev else False,
            "stuck": stuck,
            "material": code in set(SEMICONDUCTOR_MATERIAL_CODES),
        }
        events.append(ev)
        card = cards.get(code) or _empty_card(code)
        cards[code] = update_card(card, ev)

    lookback = days[-60:] if len(days) >= 60 else days
    win = panel[panel["trade_date"].isin(lookback)]
    for code, grp in win.groupby("ts_code"):
        n = 0
        for _, r in grp.iterrows():
            if is_limit_up_ret(str(code), r.get("ret_1d")):
                n += 1
        card = cards.get(str(code)) or _empty_card(str(code))
        card["n_limit_up_60d"] = n
        cards[str(code)] = card

    books["asof"] = today.strftime("%Y-%m-%d")
    books["floor"] = FLOOR
    books["cards"] = cards
    PLAYBOOKS.parent.mkdir(parents=True, exist_ok=True)
    PLAYBOOKS.write_text(json.dumps(books, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "asof": today.strftime("%Y-%m-%d"),
        "pool_n": len(CANDIDATE_TS_CODES),
        "limit_up_n": len(events),
        "miss_n": sum(1 for e in events if e["status"] == "miss"),
        "seen_n": sum(1 for e in events if e["status"] == "seen"),
        "events": events,
        "floor": FLOOR,
        "writes_score_v3": False,
        "audit_only": True,
    }


def to_markdown(payload: dict[str, Any]) -> str:
    lines = [
        f"# 池内涨停反思 · {payload.get('asof')}",
        "",
        f"> 候选池 {payload.get('pool_n')} 只。涨停 {payload.get('limit_up_n')} · "
        f"先识别 {payload.get('seen_n')} · 未识别 {payload.get('miss_n')}。"
        "audit-only。**不是买单。不写 score_v3。不因一只涨停改门槛。**",
        "",
        "识别 = 涨停前一日已有缩量回踩 / 浪前 / 升势放量，或当日已在发出 Top10 / 周一·浪前计划。"
        "涨停当天本身会扣分，不当新开。",
        "",
    ]
    evs = payload.get("events") or []
    if not evs:
        lines.append("当日池内无涨停。")
        return "\n".join(lines) + "\n"
    lines += [
        "| 名称 | 代码 | 状态 | 卡住 |",
        "|---|---|---|---|",
    ]
    for e in evs:
        stuck = "；".join(e.get("stuck") or []) or "—"
        st = "先识别" if e.get("status") == "seen" else "未识别"
        lines.append(f"| {e.get('name')} | {e.get('ts_code')} | {st} | {stuck} |")
    lines += [
        "",
        "逐票档案：`data/stock_playbooks.json`。同一卡住原因累计 ≥3 次才标 typical_stuck。"
        "手法笔记只许人写，脚本不编主力故事。",
        "",
    ]
    return "\n".join(lines)


def format_recap_section(as_of: str | None = None, payload: dict[str, Any] | None = None) -> str:
    data = payload
    if data is None and OUT_JSON.is_file():
        try:
            cached = json.loads(OUT_JSON.read_text(encoding="utf-8"))
            want = _iso(as_of) if as_of else ""
            if cached.get("events") is not None and (not want or cached.get("asof") == want):
                data = cached
        except (OSError, json.JSONDecodeError, TypeError):
            data = None
    if data is None:
        data = build(as_of)
    return to_markdown(data).replace("# 池内涨停反思", "## 池内涨停反思", 1)


def emit_misses(payload: dict[str, Any]) -> list[str]:
    from analyst_ledger import emit_call
    from phase_label import format_named_phase

    ids: list[str] = []
    asof = str(payload.get("asof") or "")
    for e in payload.get("events") or []:
        if e.get("status") != "miss":
            continue
        stuck = "；".join(e.get("stuck") or []) or "门未过"
        cid = emit_call(
            ts_code=e["ts_code"],
            verdict="WATCH",
            call=(
                f"{format_named_phase(e['ts_code'], e.get('name'))}："
                f"{asof} 池内涨停未先识别。卡住：{stuck}。"
                "不是补买。证伪：若前一日已过浪前第三门或缩量回踩而计划没写，记漏。"
            ),
            asof=asof.replace("-", ""),
            book="watch",
            source="limitup_reflect",
            horizon_days=5,
            name=e.get("name"),
        )
        ids.append(cid)
    return ids


def main() -> None:
    ap = argparse.ArgumentParser(description="池内涨停反思（audit-only）")
    ap.add_argument("--asof", default="")
    ap.add_argument("--section", action="store_true")
    ap.add_argument("--emit", action="store_true")
    args = ap.parse_args()
    payload = build(args.asof or None)
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = to_markdown(payload)
    OUT_MD.write_text(md, encoding="utf-8")
    with OUT_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    emitted: list[str] = []
    if args.emit:
        emitted = emit_misses(payload)
    if args.section:
        print(format_recap_section(args.asof or None, payload=payload))
    else:
        print(md)
    print("wrote", OUT_MD)
    print("wrote", PLAYBOOKS)
    if emitted:
        print("emitted", emitted)


if __name__ == "__main__":
    main()
