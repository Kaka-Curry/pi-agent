#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
持股待涨 / 次日强势迹象（SELECTION_ENGINE v1.4 卖出侧）

用户原则：不因「非主线」一刀切硬卖；若企稳反弹、次日有冲板/大涨迹象 → 指令=持股待涨。

调用方：pipeline_dual_account_v13.py（硬退出前先过本闸）
读：data/input_data_with_factors.csv；可选 stability_check 结果
写：output/guardian/rebound_hold_{asof}.json（诊断）

打分 ≥ REBOUND_HOLD_MIN → hold=True，可覆盖「非主线/主题剔除/r10破位」类硬退出。
不覆盖：单日暴跌≤-9%（本模块 veto）；海龟 2×ATR 破位由流水线另判。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent
FACTORS = ROOT / "data" / "input_data_with_factors.csv"
OUT_DIR = ROOT / "output" / "guardian"

REBOUND_HOLD_MIN = 5
CRASH_RET1 = -0.09


def _series_asof(df: pd.DataFrame, code: str, as_of: str) -> pd.DataFrame:
    ts = pd.to_datetime(as_of)
    sub = df[(df["ts_code"] == code) & (df["trade_date"] <= ts)].sort_values("trade_date")
    return sub.tail(25)


def evaluate_row(
    hist: pd.DataFrame,
    *,
    stability: str | None = None,
) -> dict[str, Any]:
    """对单票历史窗（已截到 asof）打持股待涨分。"""
    if hist is None or len(hist) < 8:
        return {
            "hold": False,
            "score": 0,
            "hits": [],
            "veto": "数据不足",
            "action": "无信号",
        }

    h = hist.iloc[-1]
    close = float(h["close"])
    open_ = float(h["open"]) if pd.notna(h.get("open")) else close
    high = float(h["high"]) if pd.notna(h.get("high")) else close
    low = float(h["low"]) if pd.notna(h.get("low")) else close
    ret1 = float(h["ret_1d"]) if pd.notna(h.get("ret_1d")) else 0.0
    ret5 = float(h["ret_5d"]) if pd.notna(h.get("ret_5d")) else None
    bias = float(h["bias_ma20"]) if pd.notna(h.get("bias_ma20")) else None
    volr = float(h["vol_ratio_5_20"]) if pd.notna(h.get("vol_ratio_5_20")) else None
    mf = float(h["net_mf_amount"]) if pd.notna(h.get("net_mf_amount")) else None

    if ret1 <= CRASH_RET1:
        return {
            "hold": False,
            "score": 0,
            "hits": [],
            "veto": f"单日暴跌{ret1:.1%}",
            "action": "允许硬退出",
        }

    hits: list[str] = []
    score = 0

    win = hist.tail(10)
    low10 = float(win["low"].min()) if "low" in win.columns else float(win["close"].min())
    bounce = close / low10 - 1.0 if low10 > 0 else 0.0
    if bounce >= 0.08:
        score += 1
        hits.append(f"距10日低反弹{bounce:.1%}")
    elif bounce >= 0.05:
        score += 1
        hits.append(f"距10日低反弹{bounce:.1%}(弱)")

    if ret5 is not None:
        prev = hist.iloc[-6] if len(hist) >= 6 else None
        prev_r5 = float(prev["ret_5d"]) if prev is not None and pd.notna(prev.get("ret_5d")) else None
        if ret5 > 0:
            score += 1
            hits.append(f"5日转正{ret5:.1%}")
        elif prev_r5 is not None and ret5 > prev_r5 + 0.08:
            score += 1
            hits.append(f"5日跌幅急收({prev_r5:.0%}→{ret5:.0%})")
        elif ret5 > -0.05 and ret1 >= 0:
            score += 1
            hits.append("5日近平+当日非阴")

    last3 = hist.tail(3)
    if "ret_1d" in last3.columns:
        up_days = int((last3["ret_1d"].fillna(0) > 0).sum())
        cum3 = float((1 + last3["ret_1d"].fillna(0)).prod() - 1)
        if up_days >= 2 or cum3 >= 0.05:
            score += 1
            hits.append(f"近3日偏强(红{up_days}/累{cum3:.1%})")

    if bias is not None and bias <= -0.08:
        score += 1
        hits.append(f"低位乖离{bias:.1%}")

    rng = high - low
    if rng > 0:
        close_pos = (close - low) / rng
        if close_pos >= 0.65:
            score += 1
            hits.append(f"强势收盘位{close_pos:.0%}")
        elif close_pos >= 0.5 and ret1 > 0:
            score += 1
            hits.append(f"偏强收盘{close_pos:.0%}")

    body = close - open_
    upper = high - max(close, open_)
    if body > 0 and rng > 0 and upper / rng <= 0.35:
        score += 1
        hits.append("收阳且上影可控")

    if volr is not None and volr >= 0.9:
        score += 1
        hits.append(f"量比回暖{volr:.2f}")
    if mf is not None and mf > 0:
        score += 1
        hits.append("主力净流入")

    if stability in ("强企稳", "企稳"):
        score += 1
        hits.append(stability)
    elif stability == "弱企稳":
        score += 1
        hits.append("弱企稳")

    hold = score >= REBOUND_HOLD_MIN
    return {
        "hold": hold,
        "score": score,
        "hits": hits,
        "veto": None,
        "action": "持股待涨" if hold else "无足够反弹迹象",
        "bounce_from_low10": round(bounce, 4),
        "close_pos": round((close - low) / rng, 3) if rng > 0 else None,
        "ret_1d": ret1,
        "ret_5d": ret5,
        "bias_ma20": bias,
    }


def evaluate_code(
    code: str,
    as_of: str,
    *,
    stability: str | None = None,
    factors: pd.DataFrame | None = None,
) -> dict[str, Any]:
    if factors is None:
        factors = pd.read_csv(FACTORS, parse_dates=["trade_date"], dtype={"ts_code": str})
    hist = _series_asof(factors, code, as_of)
    out = evaluate_row(hist, stability=stability)
    out["code"] = code
    out["as_of"] = pd.to_datetime(as_of).strftime("%Y-%m-%d")
    return out


def evaluate_many(
    codes: list[str],
    as_of: str,
    *,
    stability_map: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    factors = pd.read_csv(FACTORS, parse_dates=["trade_date"], dtype={"ts_code": str})
    out: dict[str, dict[str, Any]] = {}
    for code in codes:
        st = None
        if stability_map and code in stability_map:
            v = stability_map[code]
            st = v.get("stability") if isinstance(v, dict) else None
        out[code] = evaluate_code(code, as_of, stability=st, factors=factors)
    return out


def save_diag(as_of: str, payload: dict[str, Any]) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tag = pd.to_datetime(as_of).strftime("%Y%m%d")
    path = OUT_DIR / f"rebound_hold_{tag}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


if __name__ == "__main__":
    import sys

    asof = sys.argv[1] if len(sys.argv) > 1 else "2026-07-24"
    demo = ["002407.SZ", "300666.SZ", "300769.SZ", "300054.SZ"]
    stab_map: dict[str, Any] = {}
    sp = ROOT / "output" / "stability_check.json"
    if sp.exists():
        try:
            stab_map = json.loads(sp.read_text(encoding="utf-8")).get("stocks") or {}
        except Exception:
            pass
    res = evaluate_many(demo, asof, stability_map=stab_map)
    print(json.dumps(res, ensure_ascii=False, indent=2))
