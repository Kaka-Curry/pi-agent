#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Phase 4 · 海龟 ATR + 市场情绪阶段（SELECTION_ENGINE §4）

Called by: pipeline_dual_account_v13.py / shell.
No prior turtle_sentiment_* (Glob 0).

Reads: data/input_data_with_factors.csv, index_000300, market_limit_daily.csv
Writes: output/turtle_sentiment_v13.json
Date: YYYY-MM-DD / YYYYMMDD.

User: 继续剩余 G2/D2、Phase4 海龟/情绪、回测接闸门.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent
FACTORS = ROOT / "data" / "input_data_with_factors.csv"
CSI300 = ROOT / "data" / "index_000300_daily_full.csv"
LIMIT = ROOT / "data" / "market_limit_daily.csv"
OUT = ROOT / "output" / "turtle_sentiment_v13.json"

ATR_N = 14
CH_N = 20
STOP_ATR = 2.0


def _parse_td(s: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(s):
        return s
    if pd.api.types.is_integer_dtype(s) or pd.api.types.is_float_dtype(s):
        return pd.to_datetime(s.astype("Int64").astype(str), format="%Y%m%d", errors="coerce")
    sample = str(s.dropna().iloc[0]) if s.notna().any() else ""
    if len(sample) == 8 and sample.isdigit():
        return pd.to_datetime(s.astype(str), format="%Y%m%d", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


def sentiment_stage(as_of: pd.Timestamp) -> dict[str, Any]:
    idx = pd.read_csv(CSI300)
    idx["trade_date"] = _parse_td(idx["trade_date"])
    idx = idx.dropna(subset=["close"]).sort_values("trade_date")
    sub = idx[idx["trade_date"] <= as_of].tail(60)
    ret1 = float(sub["close"].pct_change().iloc[-1]) if len(sub) > 1 else 0.0
    ma20 = sub["close"].rolling(20).mean().iloc[-1]
    above_ma20 = bool(sub["close"].iloc[-1] > ma20) if pd.notna(ma20) else False

    n_up = n_down = None
    if LIMIT.exists():
        lim = pd.read_csv(LIMIT)
        lim["trade_date"] = _parse_td(lim["trade_date"])
        row = lim[lim["trade_date"] == as_of]
        if not row.empty:
            n_up = int(row.iloc[0]["n_up"])
            n_down = int(row.iloc[0]["n_down"])

    fac = pd.read_csv(FACTORS, usecols=["trade_date", "ts_code", "ret_1d"])
    fac["trade_date"] = _parse_td(fac["trade_date"])
    day = fac[fac["trade_date"] == as_of]
    r1 = pd.to_numeric(day.get("ret_1d"), errors="coerce")
    breadth = float((r1 > 0).mean()) if len(r1) else 0.5

    stage = "分歧"
    reasons: list[str] = []
    if n_down is not None and n_up is not None:
        if n_down >= 100 or (n_down >= 50 and n_up < 30):
            stage = "退潮"
            reasons.append(f"涨跌停恶化 up={n_up} down={n_down}")
        elif n_up >= 80 and breadth >= 0.55 and above_ma20:
            stage = "亢奋"
            reasons.append(f"涨停潮{n_up}+广度{breadth:.0%}+站MA20")
        elif n_down <= 20 and breadth >= 0.45 and ret1 > -0.01:
            stage = "修复"
            reasons.append(f"跌停少{n_down}+广度{breadth:.0%}")
        else:
            stage = "分歧"
            reasons.append(f"up={n_up} down={n_down} breadth={breadth:.0%}")
    else:
        if breadth < 0.30 or ret1 <= -0.03:
            stage = "退潮"
        elif breadth > 0.60 and above_ma20:
            stage = "亢奋"
        elif breadth >= 0.45:
            stage = "修复"
        reasons.append(f"无全市场涨跌停，池广度={breadth:.0%}")

    action = {
        "修复": "可正常过A新建",
        "分歧": "控制弹性；核心持有宽",
        "亢奋": "禁追高；高位只减不加",
        "退潮": "对齐防御：停新建、弹性降仓",
    }[stage]

    return {
        "as_of": str(as_of.date()),
        "stage": stage,
        "csi300_ret1": round(ret1 * 100, 2),
        "above_ma20": above_ma20,
        "breadth_up_pct": round(breadth * 100, 1),
        "n_limit_up": n_up,
        "n_limit_down": n_down,
        "reasons": reasons,
        "action": action,
    }


def turtle_for_codes(as_of: pd.Timestamp, codes: list[str] | None = None) -> list[dict]:
    usecols = ["trade_date", "ts_code", "open", "high", "low", "close"]
    df = pd.read_csv(FACTORS, usecols=usecols)
    df["trade_date"] = _parse_td(df["trade_date"])
    df = df[df["trade_date"] <= as_of].copy()
    if codes:
        df = df[df["ts_code"].isin(codes)]
    out = []
    for code, g in df.groupby("ts_code"):
        g = g.sort_values("trade_date")
        if len(g) < CH_N + 5:
            continue
        prev_close = g["close"].shift(1)
        tr = pd.concat(
            [
                g["high"] - g["low"],
                (g["high"] - prev_close).abs(),
                (g["low"] - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        atr = tr.rolling(ATR_N).mean()
        hi20 = g["high"].rolling(CH_N).max()
        lo20 = g["low"].rolling(CH_N).min()
        row = g.iloc[-1]
        a = float(atr.iloc[-1]) if pd.notna(atr.iloc[-1]) else None
        if a is None or a <= 0:
            continue
        close = float(row["close"])
        break_up = close >= float(hi20.iloc[-2]) * 0.995 if pd.notna(hi20.iloc[-2]) else False
        break_dn = close <= float(lo20.iloc[-2]) * 1.005 if pd.notna(lo20.iloc[-2]) else False
        stop = round(close - STOP_ATR * a, 2)
        out.append(
            {
                "code": code,
                "close": round(close, 2),
                "atr14": round(a, 3),
                "stop_2atr": stop,
                "channel_break_up": bool(break_up),
                "channel_break_dn": bool(break_dn),
                "hi20": round(float(hi20.iloc[-1]), 2) if pd.notna(hi20.iloc[-1]) else None,
                "lo20": round(float(lo20.iloc[-1]), 2) if pd.notna(lo20.iloc[-1]) else None,
                "turtle_action": (
                    "趋势加仓候选" if break_up else ("通道破坏减/清" if break_dn else "持有/观望")
                ),
            }
        )
    out.sort(key=lambda x: x["code"])
    return out


def compute(as_of: str | None = None) -> dict[str, Any]:
    if as_of is None:
        fac = pd.read_csv(FACTORS, usecols=["trade_date"])
        as_of_ts = _parse_td(fac["trade_date"]).max()
    else:
        as_of_ts = pd.to_datetime(as_of)

    sent = sentiment_stage(as_of_ts)
    codes = None
    hold_path = ROOT / "data" / "dual_account_holdings.json"
    if hold_path.exists():
        h = json.loads(hold_path.read_text(encoding="utf-8"))
        codes = [x["ts_code"] for x in h.get("aggressive", {}).get("holdings", [])]
        codes += [x["ts_code"] for x in h.get("stable", {}).get("holdings", [])]
        codes = list(dict.fromkeys(codes))

    turtles = turtle_for_codes(as_of_ts, codes)
    payload = {
        "as_of": str(as_of_ts.date()),
        "sentiment": sent,
        "turtle_n": len(turtles),
        "turtle": turtles,
        "params": {"atr_n": ATR_N, "channel_n": CH_N, "stop_atr": STOP_ATR},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else None
    p = compute(d)
    s = p["sentiment"]
    print(f"情绪={s['stage']} | {s['action']}")
    print(f"  理由: {'; '.join(s['reasons'])}")
    print(f"海龟标的 {p['turtle_n']} 只")
    for t in p["turtle"][:12]:
        print(f"  {t['code']} atr={t['atr14']} stop={t['stop_2atr']} {t['turtle_action']}")
