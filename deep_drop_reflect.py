# -*- coding: utf-8 -*-
"""池内深跌反思（≤−8% 或跌停）+ 提前预警标记（audit-only）。

每日扫候选池：谁深跌、前一日有没有可数的黄灯、是否持仓。
逐票只记可计数的预警/缺口，不编主力故事。不写 score_v3。
不是卖单指令；复利仓仍认连收<MA20 / 成本−10% / 逻辑坏 / 灾难。

用法：
  python deep_drop_reflect.py
  python deep_drop_reflect.py --asof 20260911 --emit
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
    limit_threshold,
)

ROOT = Path(__file__).resolve().parent
BARS = ROOT / "data" / "input_data_with_factors.csv"
BARS_FALLBACK = ROOT / "data" / "input_data.csv"
ENRICH = ROOT / "data" / "enrichment_daily.csv"
HOLD = ROOT / "data" / "dual_account_holdings.json"
PLAYBOOKS = ROOT / "data" / "stock_playbooks.json"
OUT_JSON = ROOT / "output" / "deep_drop_reflect.json"
OUT_MD = ROOT / "output" / "deep_drop_reflect.md"
OUT_LOG = ROOT / "output" / "deep_drop_reflect.jsonl"

DEEP_DROP_RET = -0.08
BIAS_WARN = 0.12
STUCK_REPEAT = 3


def is_limit_down_ret(ts_code: str, ret: float | None) -> bool:
    if ret is None or pd.isna(ret):
        return False
    return float(ret) <= -limit_threshold(ts_code) + 1e-9


def is_deep_drop(ts_code: str, ret: float | None) -> bool:
    if ret is None or pd.isna(ret):
        return False
    r = float(ret)
    return r <= DEEP_DROP_RET or is_limit_down_ret(ts_code, r)


def _iso(asof: str | None) -> str:
    if asof:
        s = "".join(ch for ch in str(asof) if ch.isdigit())[:8]
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return ""


def _held_codes() -> set[str]:
    if not HOLD.is_file():
        return set()
    try:
        data = json.loads(HOLD.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return set()
    out: set[str] = set()
    for book in ("aggressive", "stable"):
        block = data.get(book) or {}
        if not isinstance(block, dict):
            continue
        for row in block.get("holdings") or []:
            if isinstance(row, dict) and row.get("ts_code"):
                out.add(str(row["ts_code"]).upper())
    for row in data.get("holdings") or []:
        if isinstance(row, dict) and row.get("ts_code"):
            out.add(str(row["ts_code"]).upper())
    return out


def classify_warn_prev(prev: dict[str, Any] | None) -> list[str]:
    """深跌前一日的黄灯。空=缺前一日。"""
    if not prev:
        return ["缺前一日"]
    warns: list[str] = []
    bias = prev.get("bias_ma20")
    close = prev.get("close")
    ma20 = prev.get("ma20")
    lg_net = prev.get("lg_net")
    ret1 = prev.get("ret_1d")
    try:
        if bias is not None and not pd.isna(bias) and float(bias) >= BIAS_WARN:
            warns.append(f"高乖离≥{BIAS_WARN:.0%}")
    except (TypeError, ValueError):
        pass
    try:
        if (
            close is not None
            and ma20 is not None
            and not pd.isna(close)
            and not pd.isna(ma20)
            and float(close) < float(ma20)
        ):
            warns.append("收盘已<MA20")
    except (TypeError, ValueError):
        pass
    if prev.get("v3_lead_chase"):
        warns.append("追涨旗(v3_lead_chase)")
    if prev.get("v3_accel_setup"):
        warns.append("升势放量旗")
    try:
        code = str(prev.get("ts_code") or "")
        if ret1 is not None and not pd.isna(ret1) and is_limit_up_ret(code, float(ret1)):
            warns.append("前日涨停")
    except (TypeError, ValueError):
        pass
    try:
        if lg_net is not None and not pd.isna(lg_net) and float(lg_net) < 0:
            warns.append("大单净流出")
    except (TypeError, ValueError):
        pass
    return warns


def was_warned(warns: list[str]) -> bool:
    return bool(warns) and warns != ["缺前一日"]


def _empty_deep_fields() -> dict[str, Any]:
    return {
        "n_deep_drop_60d": 0,
        "n_drop_warned": 0,
        "n_drop_miss_warn": 0,
        "last_deep_drop": None,
        "last_drop_status": None,
        "last_drop_warns": [],
        "drop_warn_counts": {},
        "typical_drop_warn": None,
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
        "cards": {},
    }


def update_card_drop(card: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    out = dict(card)
    for k, v in _empty_deep_fields().items():
        if k not in out:
            out[k] = dict(v) if isinstance(v, dict) else (list(v) if isinstance(v, list) else v)
    same_day = out.get("last_deep_drop") == event.get("asof")
    out["last_deep_drop"] = event.get("asof")
    out["last_drop_status"] = event.get("status")
    out["last_drop_warns"] = list(event.get("warns") or [])
    if same_day:
        return out
    if event.get("status") == "miss_warn":
        out["n_drop_miss_warn"] = int(out.get("n_drop_miss_warn") or 0) + 1
    else:
        out["n_drop_warned"] = int(out.get("n_drop_warned") or 0) + 1
    counts = dict(out.get("drop_warn_counts") or {})
    for r in out["last_drop_warns"]:
        if r == "缺前一日":
            continue
        counts[r] = int(counts.get(r) or 0) + 1
    if event.get("status") == "miss_warn":
        counts["无前黄灯"] = int(counts.get("无前黄灯") or 0) + 1
    out["drop_warn_counts"] = counts
    typical = None
    if counts:
        key, n = max(counts.items(), key=lambda kv: kv[1])
        if n >= STUCK_REPEAT:
            typical = key
    out["typical_drop_warn"] = typical
    return out


def _load_bars() -> pd.DataFrame:
    path = BARS if BARS.is_file() else BARS_FALLBACK
    return pd.read_csv(path, parse_dates=["trade_date"])


def _ensure_bias(panel: pd.DataFrame) -> pd.DataFrame:
    out = panel.copy()
    if "bias_ma20" not in out.columns:
        ma20 = out.groupby("ts_code")["close"].transform(
            lambda s: s.rolling(20, min_periods=10).mean()
        )
        out["bias_ma20"] = pd.to_numeric(out["close"], errors="coerce") / ma20 - 1.0
        out["ma20"] = ma20
    elif "ma20" not in out.columns:
        out["ma20"] = pd.to_numeric(out["close"], errors="coerce") / (
            1.0 + pd.to_numeric(out["bias_ma20"], errors="coerce")
        )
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
    lg_net = None
    if "buy_lg_amount" in r.index and "sell_lg_amount" in r.index:
        try:
            lg_net = float(pd.to_numeric(r.get("buy_lg_amount"), errors="coerce") or 0) - float(
                pd.to_numeric(r.get("sell_lg_amount"), errors="coerce") or 0
            )
        except (TypeError, ValueError):
            lg_net = None
    return {
        "ts_code": code,
        "ret_1d": None if pd.isna(r.get("ret_1d")) else float(r.get("ret_1d")),
        "close": None if pd.isna(r.get("close")) else float(r.get("close")),
        "ma20": None if pd.isna(r.get("ma20")) else float(r.get("ma20")),
        "bias_ma20": None if pd.isna(r.get("bias_ma20")) else float(r.get("bias_ma20")),
        "lg_net": lg_net,
        "v3_lead_chase": bool(fl.get("v3_lead_chase")) if fl is not None else False,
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
    held = _held_codes()
    books = load_playbooks()
    cards = books.setdefault("cards", {})
    for raw in CANDIDATE_TS_CODES:
        code0 = str(raw).upper()
        if code0 not in cards:
            cards[code0] = {
                "ts_code": code0,
                "name": STOCK_NAME_MAP.get(code0, code0),
                "material": code0 in set(SEMICONDUCTOR_MATERIAL_CODES),
                "notes": [],
                **_empty_deep_fields(),
            }

    today_panel = panel[panel["trade_date"] == today]
    events: list[dict[str, Any]] = []
    for code in sorted({c.upper() for c in CANDIDATE_TS_CODES}):
        row = today_panel[today_panel["ts_code"] == code]
        if row.empty:
            continue
        ret = pd.to_numeric(row.iloc[-1].get("ret_1d"), errors="coerce")
        if not is_deep_drop(code, None if pd.isna(ret) else float(ret)):
            continue
        prev = _row_metrics(panel, flags, code, prev_day) if prev_day is not None else None
        warns = classify_warn_prev(prev)
        warned = was_warned(warns)
        status = "warned" if warned else "miss_warn"
        ev = {
            "asof": today.strftime("%Y-%m-%d"),
            "ts_code": code,
            "name": STOCK_NAME_MAP.get(code, code),
            "ret_1d": None if pd.isna(ret) else float(ret),
            "limit_down": is_limit_down_ret(code, None if pd.isna(ret) else float(ret)),
            "held": code in held,
            "status": status,
            "warns": list(warns) if warned else (["无前黄灯"] if warns != ["缺前一日"] else ["缺前一日"]),
            "material": code in set(SEMICONDUCTOR_MATERIAL_CODES),
        }
        events.append(ev)
        card = cards.get(code) or {
            "ts_code": code,
            "name": STOCK_NAME_MAP.get(code, code),
            "material": code in set(SEMICONDUCTOR_MATERIAL_CODES),
            "notes": [],
            **_empty_deep_fields(),
        }
        cards[code] = update_card_drop(card, ev)

    # 前瞻黄灯：持仓在当日收盘已亮黄灯 → 下周/次日观察（不是卖单）
    proactive: list[dict[str, Any]] = []
    for code in sorted(held):
        cur = _row_metrics(panel, flags, code, today)
        if not cur:
            continue
        w = classify_warn_prev(cur)
        if not was_warned(w):
            continue
        proactive.append(
            {
                "ts_code": code,
                "name": STOCK_NAME_MAP.get(code, code),
                "held": True,
                "warns": w,
                "bias_ma20": cur.get("bias_ma20"),
                "ret_1d": cur.get("ret_1d"),
            }
        )

    lookback = days[-60:] if len(days) >= 60 else days
    win = panel[panel["trade_date"].isin(lookback)]
    for code, grp in win.groupby("ts_code"):
        n = sum(1 for _, r in grp.iterrows() if is_deep_drop(str(code), r.get("ret_1d")))
        card = cards.get(str(code)) or {
            "ts_code": str(code),
            "name": STOCK_NAME_MAP.get(str(code), str(code)),
            "notes": [],
            **_empty_deep_fields(),
        }
        card["n_deep_drop_60d"] = n
        cards[str(code)] = card

    books["asof"] = today.strftime("%Y-%m-%d")
    books["deep_drop_floor"] = {
        "ret_1d_max": DEEP_DROP_RET,
        "bias_warn": BIAS_WARN,
        "or_board_limit_down": True,
    }
    books["cards"] = cards
    PLAYBOOKS.parent.mkdir(parents=True, exist_ok=True)
    PLAYBOOKS.write_text(json.dumps(books, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "asof": today.strftime("%Y-%m-%d"),
        "pool_n": len(CANDIDATE_TS_CODES),
        "deep_drop_n": len(events),
        "warned_n": sum(1 for e in events if e["status"] == "warned"),
        "miss_warn_n": sum(1 for e in events if e["status"] == "miss_warn"),
        "held_n": sum(1 for e in events if e.get("held")),
        "events": events,
        "proactive_warns": proactive,
        "writes_score_v3": False,
        "audit_only": True,
        "early_warn_note": (
            "提前预警=收盘后看前一日黄灯（高乖离/已破MA20/追涨旗/前日涨停/大单流出）。"
            "盘中预警要分钟线；现网只拉关注子集，不是全池193。"
        ),
    }


def to_markdown(payload: dict[str, Any]) -> str:
    lines = [
        f"# 池内深跌反思 · {payload.get('asof')}",
        "",
        f"> 候选池 {payload.get('pool_n')} 只。深跌(≤{DEEP_DROP_RET:.0%}或跌停) "
        f"{payload.get('deep_drop_n')} · 有前黄灯 {payload.get('warned_n')} · "
        f"无前黄灯 {payload.get('miss_warn_n')} · 持仓命中 {payload.get('held_n')}。"
        "audit-only。**不是卖单。不写 score_v3。**",
        "",
        str(payload.get("early_warn_note") or ""),
        "",
    ]
    evs = payload.get("events") or []
    if not evs:
        lines.append("当日池内无深跌。")
        return "\n".join(lines) + "\n"
    lines += [
        "| 名称 | 代码 | 跌幅 | 持仓 | 状态 | 前黄灯/缺口 |",
        "|---|---|---:|---|---|---|",
    ]
    for e in evs:
        st = "有前黄灯" if e.get("status") == "warned" else "无前黄灯"
        held = "是" if e.get("held") else "否"
        ret = e.get("ret_1d")
        ret_s = f"{ret:.2%}" if isinstance(ret, (int, float)) else "—"
        tag = "；".join(e.get("warns") or []) or "—"
        lines.append(
            f"| {e.get('name')} | {e.get('ts_code')} | {ret_s} | {held} | {st} | {tag} |"
        )
    lines += [
        "",
        "### 持仓前瞻黄灯（次日观察，不是卖单）",
        "",
    ]
    pro = payload.get("proactive_warns") or []
    if not pro:
        lines.append("持仓当日无黄灯。")
    else:
        lines += [
            "| 名称 | 代码 | 当日涨跌 | 黄灯 |",
            "|---|---|---:|---|",
        ]
        for e in pro:
            ret = e.get("ret_1d")
            ret_s = f"{ret:.2%}" if isinstance(ret, (int, float)) else "—"
            tag = "；".join(e.get("warns") or []) or "—"
            lines.append(f"| {e.get('name')} | {e.get('ts_code')} | {ret_s} | {tag} |")
    lines += [
        "",
        "逐票档案：`data/stock_playbooks.json`（深跌字段与涨停字段同卡）。"
        "同一预警累计 ≥3 才标 typical_drop_warn。手法笔记只许人写。",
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
    return to_markdown(data).replace("# 池内深跌反思", "## 池内深跌反思", 1)


def emit_events(payload: dict[str, Any]) -> list[str]:
    from analyst_ledger import emit_call
    from phase_label import format_named_phase

    ids: list[str] = []
    asof = str(payload.get("asof") or "")
    for e in payload.get("events") or []:
        if e.get("status") != "miss_warn" and not e.get("held"):
            continue
        warns = "；".join(e.get("warns") or []) or "无前黄灯"
        ret = e.get("ret_1d")
        ret_s = f"{ret:.2%}" if isinstance(ret, (int, float)) else "?"
        held = "持仓" if e.get("held") else "非持仓"
        cid = emit_call(
            ts_code=e["ts_code"],
            verdict="WATCH",
            call=(
                f"{format_named_phase(e['ts_code'], e.get('name'))}："
                f"{asof} 池内深跌 {ret_s}（{held}）。"
                f"{'有前黄灯' if e.get('status') == 'warned' else '无前黄灯'}：{warns}。"
                "不是自动卖单。证伪：若前日已有高乖离/破MA20/追涨旗而复盘没点名，记漏。"
            ),
            asof=asof.replace("-", ""),
            book="watch",
            source="deep_drop_reflect",
            horizon_days=5,
            name=e.get("name"),
        )
        ids.append(cid)
    return ids


def main() -> None:
    ap = argparse.ArgumentParser(description="池内深跌反思（audit-only）")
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
        emitted = emit_events(payload)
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
