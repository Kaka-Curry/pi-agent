#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
财报日历（SELECTION_ENGINE §7.1）

数据：Tushare disclosure_date（end_date=报告期）
  字段: ts_code, ann_date, end_date, pre_date(预约), actual_date(实际)
事件日优先 actual_date，否则 pre_date。

规则（相对 as_of 交易日）：
  - 财报前 ≤3 个交易日：禁止新建 (ban_new)
  - 财报前 ≤1 个交易日：弹性减半 / 核心不加 (tighten)
  - 无日历：evidence_ok=False，输出「财报日历证据不足」

用法：
  python3 earnings_calendar_v13.py
  python3 earnings_calendar_v13.py 2026-07-24

Called by: pipeline_dual_account_v13.run() → status_for / compute
Writes: output/earnings_calendar_status.json
Cache:  data/disclosure_calendar_cache.csv
  cols: ts_code, end_date(YYYYMMDD), pre_date, actual_date, event_date(YYYYMMDD)
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
CACHE = DATA / "disclosure_calendar_cache.csv"
OUT = ROOT / "output" / "earnings_calendar_status.json"
FACTORS = DATA / "input_data_with_factors.csv"

REPORT_ENDS = ["20260331", "20260630", "20260930", "20261231"]


def _token() -> str:
    t = os.environ.get("TUSHARE_TOKEN", "").strip()
    if t:
        return t
    p = ROOT / "tushare_token.txt"
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    raise SystemExit("需要 TUSHARE_TOKEN 或 tushare_token.txt")


def _norm_date(x) -> str | None:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return None
    s = str(x).strip().replace("-", "")[:8]
    if len(s) != 8 or not s.isdigit():
        return None
    return s


def fetch_and_cache(force: bool = False) -> pd.DataFrame:
    if CACHE.exists() and not force:
        age_h = (time.time() - CACHE.stat().st_mtime) / 3600
        if age_h < 24:
            df = pd.read_csv(CACHE, dtype=str)
            if len(df):
                return df

    pro = ts.pro_api(_token())
    frames = []
    for end in REPORT_ENDS:
        try:
            df = pro.disclosure_date(end_date=end)
        except Exception as e:
            print(f"disclosure_date {end} FAIL {e}")
            time.sleep(0.2)
            continue
        n = 0 if df is None else len(df)
        print(f"disclosure_date end={end} n={n}")
        if n:
            frames.append(df)
        time.sleep(0.25)
    if not frames:
        if CACHE.exists():
            return pd.read_csv(CACHE, dtype=str)
        return pd.DataFrame()

    raw = pd.concat(frames, ignore_index=True)
    rows = []
    for r in raw.itertuples(index=False):
        pre = _norm_date(getattr(r, "pre_date", None))
        act = _norm_date(getattr(r, "actual_date", None))
        event = act or pre
        if not event:
            continue
        rows.append(
            {
                "ts_code": str(r.ts_code),
                "end_date": _norm_date(getattr(r, "end_date", None)) or "",
                "pre_date": pre or "",
                "actual_date": act or "",
                "event_date": event,
            }
        )
    out = pd.DataFrame(rows).drop_duplicates(["ts_code", "end_date", "event_date"])
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(CACHE, index=False)
    print(f"wrote {CACHE.name} n={len(out)}")
    return out


def _trading_days_ahead(as_of: str, horizon: int = 15) -> list[pd.Timestamp]:
    as_ts = pd.to_datetime(as_of)
    td = pd.read_csv(FACTORS, usecols=["trade_date"])
    days = sorted(pd.to_datetime(td["trade_date"]).dropna().unique())
    future = [d for d in days if d > as_ts][:horizon]
    if len(future) < horizon:
        extra = pd.bdate_range(as_ts + pd.Timedelta(days=1), periods=horizon, freq="B")
        for e in extra:
            if e not in future:
                future.append(pd.Timestamp(e))
        future = sorted(set(future))[:horizon]
    return future


def classify(as_of: str, cal: pd.DataFrame) -> dict[str, Any]:
    as_s = pd.to_datetime(as_of).strftime("%Y%m%d")
    as_ts = pd.to_datetime(as_of)
    evidence_ok = cal is not None and len(cal) > 0
    if not evidence_ok:
        return {
            "asof": as_s,
            "evidence_ok": False,
            "note": "财报日历证据不足",
            "ban_new": {},
            "tighten": {},
            "upcoming": [],
        }

    ahead = _trading_days_ahead(as_of, 20)
    ahead_set = {d.strftime("%Y%m%d"): i + 1 for i, d in enumerate(ahead)}

    ban_new: dict[str, dict] = {}
    tighten: dict[str, dict] = {}
    upcoming = []

    for r in cal.itertuples(index=False):
        ev = str(r.event_date)
        if not ev or len(ev) != 8:
            continue
        ev_ts = pd.to_datetime(ev)
        if ev_ts < as_ts:
            continue
        if ev == as_s:
            td_to = 0
        elif ev in ahead_set:
            td_to = ahead_set[ev]
        else:
            td_to = int(len(pd.bdate_range(as_ts, ev_ts, freq="B")) - 1)
            if td_to < 0 or td_to > 10:
                continue

        info = {
            "ts_code": r.ts_code,
            "event_date": ev,
            "end_date": r.end_date,
            "td_to_event": td_to,
            "source": "actual" if r.actual_date else "pre",
        }
        if td_to <= 10:
            upcoming.append(info)
        if td_to <= 3:
            ban_new[r.ts_code] = {**info, "rule": "T-3禁止新建"}
        if td_to <= 1:
            tighten[r.ts_code] = {**info, "rule": "T-1弹性减半/核心不加"}

    upcoming.sort(key=lambda x: (x["td_to_event"], x["ts_code"]))
    return {
        "asof": as_s,
        "evidence_ok": True,
        "note": "disclosure_date ok",
        "ban_new": ban_new,
        "tighten": tighten,
        "upcoming": upcoming[:80],
        "counts": {"ban_new": len(ban_new), "tighten": len(tighten), "upcoming": len(upcoming)},
    }


def status_for(code: str, pack: dict[str, Any]) -> dict[str, Any]:
    if not pack.get("evidence_ok"):
        return {"ok": False, "gate": "财报日历证据不足", "ban_new": False, "tighten": False}
    if code in pack.get("ban_new", {}):
        info = pack["ban_new"][code]
        return {
            "ok": True,
            "gate": f"财报黑名单:{info['rule']}|event={info['event_date']}",
            "ban_new": True,
            "tighten": code in pack.get("tighten", {}),
            **info,
        }
    if code in pack.get("tighten", {}):
        info = pack["tighten"][code]
        return {
            "ok": True,
            "gate": f"财报收紧:{info['rule']}|event={info['event_date']}",
            "ban_new": False,
            "tighten": True,
            **info,
        }
    return {"ok": True, "gate": None, "ban_new": False, "tighten": False}


def compute(as_of: str | None = None, force_fetch: bool = False) -> dict[str, Any]:
    if as_of is None:
        td = pd.read_csv(FACTORS, usecols=["trade_date"])
        as_of = str(pd.to_datetime(td["trade_date"]).max().date())
    cal = fetch_and_cache(force=force_fetch)
    pack = classify(as_of, cal)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"earnings asof={pack['asof']} evidence={pack['evidence_ok']} "
        f"ban_new={pack.get('counts', {}).get('ban_new', 0)} "
        f"tighten={pack.get('counts', {}).get('tighten', 0)}"
    )
    return pack


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else None
    compute(d, force_fetch="--force" in sys.argv)
