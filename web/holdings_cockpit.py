# -*- coding: utf-8 -*-
"""
持仓驾驶舱：同一界面展示持仓 + V3 建议 + TradingView 风格技术面结论。

供 Streamlit 首页使用；不改 PRIMARY 打分。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent
for _p in (str(ROOT), str(WEB)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from holdings_loader import load_holdings
from universe import STOCK_NAME_MAP

ACTION_ORDER = {"卖出": 0, "减仓": 1, "观望": 2, "持有": 3, "可加": 4}

_OHLC_CACHE: dict[str, Any] = {"mtime": None, "df": None}


def _parse_allow_add(raw: Any) -> bool:
    """advise_one 返回中文：是 / 否 / 仅限小仓试错；不可用 bool()。"""
    s = str(raw or "").strip()
    if not s or s.startswith("否"):
        return False
    return s in ("是", "仅限小仓试错") or s.startswith("是")


def _load_ohlc_frame() -> pd.DataFrame:
    path = ROOT / "data" / "input_data.csv"
    if not path.exists():
        return pd.DataFrame()
    mtime = path.stat().st_mtime
    cached = _OHLC_CACHE.get("df")
    if cached is not None and _OHLC_CACHE.get("mtime") == mtime:
        return cached
    df = pd.read_csv(path, parse_dates=["trade_date"])
    _OHLC_CACHE["mtime"] = mtime
    _OHLC_CACHE["df"] = df
    return df


def _load_ohlc(ts_code: str, lookback: int = 260) -> pd.DataFrame:
    df = _load_ohlc_frame()
    if df.empty:
        return pd.DataFrame()
    sub = df[df["ts_code"].astype(str) == str(ts_code)].sort_values("trade_date")
    if sub.empty:
        return sub
    return sub.tail(lookback).copy()


def _load_tv_weights() -> dict[str, float]:
    """加载校准后的 TV 指标权重；无文件则空 dict（等权）。"""
    path = ROOT / "output" / "technicals" / "indicator_weights.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in (data.get("weights") or {}).items()}
    except Exception:
        return {}


def _tv_snapshot(ts_code: str) -> dict[str, Any]:
    from tradingview_technicals import apply_indicator_weights, compute_technicals

    ohlc = _load_ohlc(ts_code)
    if ohlc.empty or len(ohlc) < 60:
        return {
            "tv_rating": "—",
            "tv_key": "neutral",
            "tv_buy": 0,
            "tv_sell": 0,
            "tv_neutral": 0,
            "rsi": None,
            "macd_hist": None,
            "ma_bias": "",
            "weighted": False,
        }
    report = compute_technicals(ohlc, ts_code)
    if report is None:
        return {
            "tv_rating": "—",
            "tv_key": "neutral",
            "tv_buy": 0,
            "tv_sell": 0,
            "tv_neutral": 0,
            "rsi": None,
            "macd_hist": None,
            "ma_bias": "",
            "weighted": False,
        }
    weights = _load_tv_weights()
    weighted = False
    if weights:
        report = apply_indicator_weights(report, weights)
        weighted = True
    raw = report.raw_values or {}
    ov = report.overall
    ma = report.moving_averages
    ma_bias = ""
    if ma.buy > ma.sell + 2:
        ma_bias = "均线偏多"
    elif ma.sell > ma.buy + 2:
        ma_bias = "均线偏空"
    else:
        ma_bias = "均线中性"
    return {
        "tv_rating": ov.rating_zh,
        "tv_key": ov.rating_key,
        "tv_buy": ov.buy,
        "tv_sell": ov.sell,
        "tv_neutral": ov.neutral,
        "rsi": raw.get("rsi"),
        "macd_hist": raw.get("macd_hist"),
        "ma_bias": ma_bias,
        "report": report,
        "weighted": weighted,
    }


def _fuse_decision(
    *,
    held_action: str,
    v3_action: str,
    status: str,
    allow_add: bool,
    tv_key: str,
    soft_active: bool,
    crisis_active: bool,
) -> tuple[str, str]:
    """返回 (决策, 一句话理由)。决策 ∈ 卖出/减仓/观望/持有/可加。"""
    act = str(held_action or "")
    v3 = str(v3_action or "")
    st = str(status or "")
    reasons: list[str] = []
    risk_on = soft_active or crisis_active

    tv_sell = tv_key in ("strong_sell", "sell")
    tv_buy = tv_key in ("strong_buy", "buy")

    # 整笔退出才标「卖出」；「若走弱则退出」多为减仓/防守，不默认清仓
    if "清仓" in act or "整笔卖出" in act:
        return "卖出", "仓位建议整笔卖出 / 清仓"
    if st == "若走弱则退出":
        if tv_sell or "减" in act:
            return "减仓", "若走弱则退出 · 优先瘦身"
        return "观望", "若走弱则退出 · 暂不加，走弱再减"

    if act == "减仓" or v3 in ("禁止新开/退出",):
        reasons.append(f"V3:{v3 or act}")
        if tv_sell:
            reasons.append("技术面偏空")
        return "减仓", "；".join(reasons) or "建议减仓"

    if tv_sell and (v3 in ("观察/小减", "禁止新开/退出") or "停止加仓" in act or "轻微可减" in act):
        return "减仓", f"技术面偏空 + {v3 or act}"

    if risk_on and tv_sell:
        return "减仓", "危机/soft 日技术偏空，优先瘦身"

    if risk_on:
        # soft / DEFCON / 危机：禁止「可加」；技术空则观望/减仓，否则最高持有
        if "轻微可减" in act or v3 == "观察/小减":
            return "观望", "防守模式 · 不加仓，弱票可再瘦"
        if tv_sell:
            return "观望", "防守模式 · 技术偏空，暂不加"
        return "持有", "防守模式 · 持有观望，禁止加仓"

    if allow_add and (act in ("可加满", "保持") or v3 in ("可加满", "持有/小仓")) and tv_buy:
        return "可加", "V3允许加仓 + 技术面偏多"
    if allow_add and act in ("可加满",) and not tv_sell:
        return "可加", "V3可加满"
    if "停止加仓" in act or "轻微可减" in act:
        return "观望", act or v3
    if tv_buy and v3 in ("持有/小仓", "观察/小减"):
        return "持有", "技术偏多但仓位建议不追"
    if tv_sell:
        return "观望", "技术偏空，暂不加"
    return "持有", v3 or act or "维持"


def build_holdings_cockpit() -> dict[str, Any]:
    """组装驾驶舱数据。"""
    from generate_position_action_plan import (
        advise_one,
        attach_score_and_position,
        build_score_group_map,
        compute_holdings_pnl,
        enrich_holding,
        load_ollama_json,
        load_quadrant_lookup,
        load_signal_all,
        load_watch_list,
        portfolio_overview,
    )
    from soft_risk_off import evaluate_soft_risk_off
    from market_crisis_alert import detect_market_crisis
    from universe import CANDIDATE_TS_CODES

    all_df = load_signal_all()
    quadrant_lookup = load_quadrant_lookup()
    ollama = load_ollama_json()
    watch_list = load_watch_list(ollama)
    sg_map = build_score_group_map(all_df)

    holdings_raw = [
        attach_score_and_position(enrich_holding(h, all_df, quadrant_lookup), sg_map)
        for h in load_holdings()
        if int(h.get("shares") or 0) > 0
    ]
    pnl = compute_holdings_pnl(holdings_raw)
    overview = portfolio_overview(holdings_raw, ollama, pnl=pnl)

    # crisis / soft
    px_path = ROOT / "data" / "input_data_with_factors.csv"
    soft_active = False
    soft_skip = False
    crisis_active = False
    crisis_level = "OK"
    soft_sev = "ok"
    as_of = "—"
    if px_path.exists():
        px = pd.read_csv(px_path, parse_dates=["trade_date"])
        px = px[px["ts_code"].isin(CANDIDATE_TS_CODES)]
        as_of_ts = px["trade_date"].max()
        as_of = str(as_of_ts.date())
        crisis = detect_market_crisis(px, as_of=as_of_ts, compute_streak=False)
        risk = evaluate_soft_risk_off(px, as_of_ts, df_scored=all_df if not all_df.empty else None)
        crisis_active = bool(crisis.active)
        crisis_level = crisis.level
        soft_sev = risk.severity
        soft_skip = bool(risk.skip_new_entries)
        soft_active = bool(risk.active)  # soft hangover / DEFCON / skip_new

    rows: list[dict[str, Any]] = []
    detail_map: dict[str, Any] = {}
    for h in holdings_raw:
        code = str(h["ts_code"])
        adv = advise_one(h, ollama, watch_list)
        tv = _tv_snapshot(code)
        decision, why = _fuse_decision(
            held_action=str(adv.get("held_action") or ""),
            v3_action=str(adv.get("v3_action") or ""),
            status=str(adv.get("status") or ""),
            allow_add=_parse_allow_add(adv.get("allow_add")),
            tv_key=str(tv.get("tv_key") or "neutral"),
            soft_active=soft_active,
            crisis_active=crisis_active,
        )
        cost = float(h.get("cost_price") or 0)
        last = h.get("last_price")
        if last is None:
            last = h.get("close")
        last_f = float(last) if last is not None else None
        # holdings.json 的 pnl_pct 是百分数；这里一律用现价/成本算小数，避免看板 ×100 放大
        pnl_dec = ((last_f - cost) / cost) if (cost > 0 and last_f is not None) else None
        shares = int(h.get("shares") or 0)
        mv = (last_f or 0) * shares
        row = {
            "决策": decision,
            "代码": code,
            "名称": h.get("name") or STOCK_NAME_MAP.get(code, ""),
            "股数": shares,
            "现价": None if last_f is None else round(last_f, 2),
            "成本": round(cost, 2) if cost else None,
            "浮盈%": None if pnl_dec is None else round(float(pnl_dec) * 100, 2),
            "市值": round(mv, 0),
            "仓位%": h.get("position_pct"),
            "score_v3": h.get("score_v3"),
            "排名": h.get("rank_today_v3"),
            "象限": h.get("quadrant") or "—",
            "V3建议": adv.get("v3_action") or "",
            "仓位动作": adv.get("held_action") or "",
            "技术面": tv.get("tv_rating") or "—",
            "买/中/卖": f"{tv.get('tv_buy', 0)}/{tv.get('tv_neutral', 0)}/{tv.get('tv_sell', 0)}",
            "RSI": None if tv.get("rsi") is None else round(float(tv["rsi"]), 1),
            "MACD柱": None if tv.get("macd_hist") is None else round(float(tv["macd_hist"]), 3),
            "均线": tv.get("ma_bias") or "",
            "理由": why,
        }
        rows.append(row)
        detail_map[code] = {
            "holding": h,
            "advice": adv,
            "tv": tv,
            "decision": decision,
            "why": why,
        }

    rows.sort(key=lambda r: (ACTION_ORDER.get(str(r["决策"]), 9), -(r.get("市值") or 0)))

    counts = {k: 0 for k in ACTION_ORDER}
    for r in rows:
        counts[str(r["决策"])] = counts.get(str(r["决策"]), 0) + 1

    return {
        "as_of": as_of,
        "rows": rows,
        "detail_map": detail_map,
        "counts": counts,
        "pnl": pnl,
        "tone": overview.get("stance") or overview.get("tone") or "—",
        "crisis_level": crisis_level,
        "crisis_active": crisis_active,
        "soft_severity": soft_sev,
        "soft_skip": soft_skip,
        "soft_active": soft_active,
        "block_add": soft_active or crisis_active,
        "table": pd.DataFrame(rows),
    }


def decision_color(decision: str) -> str:
    return {
        "卖出": "🔴",
        "减仓": "🟠",
        "观望": "🟡",
        "持有": "🟢",
        "可加": "🔵",
    }.get(decision, "⚪")
