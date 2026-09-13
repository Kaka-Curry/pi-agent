#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
环境切换指标组（影子盘软层 · SELECTION_ENGINE §3.5）

先判定市场 regime（trend / range / risk_off），再让对应指标组生效；
资金痕迹 + 位置结构作主判据；输出 soft boost / hint / chase_ban，不单独下单。

v1.3 要点：
  - range：仅提示，不进 boost 排序
  - risk_off：禁止升权，只观察/防守
  - n<2 取消当日 boost；幅度按 min(n,cap)/cap 缩放
  - ACCESS_STAGE=trial：小资金试跑（soft 可参与排序键）；仍不作买入令；硬闸冻结

用法：
  python3 regime_tech_v13.py
  python3 regime_tech_v13.py 2026-07-24

Called by: pipeline_dual_account_v13.run() / validate_regime_tech*.py
Reads:
  - data/regime_indicator_framework.csv
  - data/index_000300_daily_full.csv
  - data/input_data_with_factors.csv
  - data/enrichment_daily.csv (net_mf fallback)
  - output/technicals/technicals_YYYYMMDD.csv
  - output/position_layer.json (optional)
Writes: output/regime_tech_status.json
Date format: trade_date YYYY-MM-DD or YYYYMMDD.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUT = ROOT / "output" / "regime_tech_status.json"
FRAMEWORK = DATA / "regime_indicator_framework.csv"
CSI300 = DATA / "index_000300_daily_full.csv"
FACTORS = DATA / "input_data_with_factors.csv"
ENRICH = DATA / "enrichment_daily.csv"
TECH_DIR = ROOT / "output" / "technicals"
POS_JSON = ROOT / "output" / "position_layer.json"
GATE_JSON = ROOT / "output" / "market_gate_status.json"
SENT_JSON = ROOT / "output" / "turtle_sentiment_v13.json"

MF_DAYS_NEED = 3
TREND_AGREE_MIN = 2
RANGE_AGREE_MIN = 1
SOFT_BOOST_CAP = 8  # v1.3：12 → 6–8
MIN_FUND_QUALITY = 3  # 保持；不得旁路 group_match
MIN_SOFT_SCORE_TREND = 6  # trend 略收紧（原 5）
MIN_SOFT_SCORE_RANGE_HINT = 7  # range 仅提示门槛
MIN_SOFT_SCORE = MIN_SOFT_SCORE_TREND  # 兼容旧引用
MIN_BOOST_N = 2  # n < 2 当日不允许 boost
ALLOW_RANGE_BOOST = False  # range 不进 boost 排序
PHASE = "trial_v1.3"
# shadow → trial → soft_ranker
# trial：小资金试跑，soft 可参与 A/B 排序键；仍不作买入令
# soft_ranker：正式软加分器；买入令永远不由本层单独发出
ACCESS_STAGE = "trial"
HARD_GATE_FROZEN = True  # 禁止为短窗成绩解冻
TRIAL_RISK_BUDGET_CAP = 0.35  # 试跑阶段组合风险预算上限（相对满配）
IS_BUY_ORDER = False  # 本层永不直接下发买入令


def normalize_regime(regime: str | None) -> str:
    """统一三类：trend / range / risk_off（兼容旧 fade）。"""
    r = (regime or "range").strip().lower()
    if r in ("fade", "riskoff", "risk-off", "defensive", "defense"):
        return "risk_off"
    if r in ("trend", "range", "risk_off"):
        return r
    return "range"


def _parse_td(s: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(s):
        return s
    sample = str(s.dropna().iloc[0]) if s.notna().any() else ""
    if len(sample) >= 8 and sample[:8].isdigit():
        return pd.to_datetime(
            s.astype(str).str.replace(r"\.0$", "", regex=True).str[:8],
            format="%Y%m%d",
            errors="coerce",
        )
    return pd.to_datetime(s, errors="coerce")


def _norm_asof(as_of: str | None) -> pd.Timestamp:
    if as_of is None:
        fac = pd.read_csv(FACTORS, usecols=["trade_date"])
        return pd.to_datetime(fac["trade_date"]).max()
    raw = str(as_of).replace("-", "")
    if len(raw) == 8 and raw.isdigit():
        return pd.to_datetime(raw, format="%Y%m%d")
    return pd.to_datetime(as_of)


def load_framework() -> list[dict[str, str]]:
    if not FRAMEWORK.exists():
        return []
    df = pd.read_csv(FRAMEWORK, dtype=str)
    return df.to_dict(orient="records")


def _load_index(as_of: pd.Timestamp) -> pd.DataFrame:
    idx = pd.read_csv(CSI300)
    idx["trade_date"] = _parse_td(idx["trade_date"])
    return idx[idx["trade_date"] <= as_of].sort_values("trade_date")


def _load_technicals(as_of: pd.Timestamp) -> pd.DataFrame | None:
    stamp = as_of.strftime("%Y%m%d")
    path = TECH_DIR / f"technicals_{stamp}.csv"
    if not path.exists():
        files = sorted(
            f for f in TECH_DIR.glob("technicals_20*.csv") if "validation" not in f.name
        )
        if not files:
            return None
        chosen = None
        for f in files:
            d = f.stem.replace("technicals_", "")[:8]
            try:
                td = pd.to_datetime(d, format="%Y%m%d")
            except Exception:
                continue
            if td <= as_of:
                chosen = f
        path = chosen
    if path is None or not Path(path).exists():
        return None
    return pd.read_csv(path, dtype={"ts_code": str})


def _pool_adx_median(as_of: pd.Timestamp) -> float | None:
    tech = _load_technicals(as_of)
    if tech is None or tech.empty or "raw_values_json" not in tech.columns:
        return None
    adxs = []
    for raw in tech["raw_values_json"]:
        try:
            j = json.loads(raw) if isinstance(raw, str) else {}
            if j.get("adx") is not None:
                adxs.append(float(j["adx"]))
        except Exception:
            continue
    if len(adxs) < 10:
        return None
    return float(np.median(adxs))


def detect_regime(
    as_of: pd.Timestamp,
    *,
    gate_mode: str | None = None,
    sentiment_stage: str | None = None,
) -> dict[str, Any]:
    """Market-level regime: trend / range / risk_off."""
    reasons: list[str] = []
    idx = _load_index(as_of)
    if len(idx) < 25:
        return {
            "regime": "range",
            "reasons": ["指数样本不足→默认range"],
            "metrics": {},
            "active_group": "oscillator",
        }

    sub = idx.tail(25).copy()
    sub["ma20"] = sub["close"].rolling(20).mean()
    sub["ret_1d"] = sub["close"].pct_change()
    last = sub.iloc[-1]
    ret20 = float(sub["close"].iloc[-1] / sub["close"].iloc[-21] - 1) if len(sub) >= 21 else 0.0
    vol20 = float(sub["ret_1d"].tail(20).std()) if sub["ret_1d"].tail(20).notna().sum() >= 10 else np.nan
    ma20 = float(last["ma20"]) if pd.notna(last["ma20"]) else np.nan
    close = float(last["close"])
    ma_slope = np.nan
    if len(sub) >= 6 and pd.notna(sub["ma20"].iloc[-1]) and pd.notna(sub["ma20"].iloc[-6]):
        base = float(sub["ma20"].iloc[-6])
        if base:
            ma_slope = (float(sub["ma20"].iloc[-1]) - base) / base

    above_ma20 = bool(close > ma20) if pd.notna(ma20) else False
    adx_med = _pool_adx_median(as_of)
    metrics = {
        "ret20": round(ret20, 4),
        "vol20": None if pd.isna(vol20) else round(float(vol20), 4),
        "ma20_slope": None if pd.isna(ma_slope) else round(float(ma_slope), 4),
        "above_ma20": above_ma20,
        "adx_pool_median": adx_med,
        "gate_mode": gate_mode,
        "sentiment_stage": sentiment_stage,
    }

    if gate_mode in ("全局阻断", "防御") or sentiment_stage == "退潮":
        reasons.append(f"闸门/情绪退潮 gate={gate_mode} sent={sentiment_stage}")
        return {
            "regime": "risk_off",
            "reasons": reasons,
            "metrics": metrics,
            "active_group": "none",
        }
    if ret20 <= -0.06 and (pd.isna(vol20) or vol20 >= 0.012):
        reasons.append(f"近20日收益{ret20:.1%}+波动放大→risk_off")
        return {
            "regime": "risk_off",
            "reasons": reasons,
            "metrics": metrics,
            "active_group": "none",
        }

    trend_votes = 0
    if above_ma20 and (pd.notna(ma_slope) and ma_slope > 0):
        trend_votes += 1
        reasons.append("站MA20且MA斜率>0")
    if ret20 > 0.03 and above_ma20:
        trend_votes += 1
        reasons.append(f"近20日+{ret20:.1%}且站MA20")
    if adx_med is not None and adx_med >= 25 and above_ma20:
        trend_votes += 1
        reasons.append(f"池ADX中位{adx_med:.1f}≥25")

    if trend_votes >= 2:
        return {
            "regime": "trend",
            "reasons": reasons or ["趋势票≥2"],
            "metrics": metrics,
            "active_group": "trend",
        }

    reasons.append(f"趋势票={trend_votes}<2→range")
    return {
        "regime": "range",
        "reasons": reasons,
        "metrics": metrics,
        "active_group": "oscillator",
    }


def _mf_window(code: str, as_of: pd.Timestamp, fac: pd.DataFrame) -> tuple[int, float]:
    """近5日净流入：正天数 + 累计净额。"""
    sub = fac[(fac["ts_code"] == code) & (fac["trade_date"] <= as_of)].sort_values("trade_date").tail(5)
    if sub.empty or "net_mf_amount" not in sub.columns:
        return 0, 0.0
    mf = pd.to_numeric(sub["net_mf_amount"], errors="coerce").fillna(0.0)
    return int((mf > 0).sum()), float(mf.sum())


def _mf_positive_days(code: str, as_of: pd.Timestamp, fac: pd.DataFrame) -> int:
    """兼容旧调用。"""
    return _mf_window(code, as_of, fac)[0]


def _fund_trace(row: pd.Series, mf_days: int, mf_sum: float = 0.0) -> dict[str, Any]:
    """资金痕迹：连续净流入为主；放量滞涨一票否决；缩量阴跌降权。"""
    ret1 = float(row.get("ret_1d", 0) or 0) if pd.notna(row.get("ret_1d")) else 0.0
    vr = row.get("vol_ratio_5_20")
    vr_f = float(vr) if pd.notna(vr) else np.nan
    tags: list[str] = []
    volume_stall = bool(pd.notna(vr_f) and vr_f >= 1.3 and ret1 <= 0.005)
    shrink_drop = bool(pd.notna(vr_f) and vr_f <= 0.8 and ret1 < -0.01)
    if volume_stall:
        tags.append("放量滞涨")
    if shrink_drop:
        tags.append("缩量阴跌")

    # 质量分 0–3：天数 + 累计流入方向
    quality = 0
    if mf_days >= MF_DAYS_NEED:
        quality += 1
    if mf_days >= 4:
        quality += 1
    if mf_sum > 0:
        quality += 1
    if volume_stall:
        quality = 0
    if shrink_drop and quality > 0:
        quality -= 1

    ok = quality >= MIN_FUND_QUALITY and not volume_stall
    return {
        "mf_pos_days_5": mf_days,
        "mf_sum_5": round(mf_sum, 2),
        "fund_quality": quality,
        "fund_ok": ok,
        "volume_stall": volume_stall,
        "shrink_drop": shrink_drop,
        "tags": tags,
    }


def _trend_signals(tech_row: pd.Series | None, fac_row: pd.Series) -> list[str]:
    hits: list[str] = []
    close = fac_row.get("close")
    ma20 = fac_row.get("ma20")
    ma60 = fac_row.get("ma60")
    above_ma20 = pd.notna(close) and pd.notna(ma20) and float(close) > float(ma20)
    if above_ma20:
        hits.append("站MA20")
    if pd.notna(close) and pd.notna(ma60) and float(close) > float(ma60):
        hits.append("站MA60")
    vr = fac_row.get("vol_ratio_5_20")
    if pd.notna(vr) and float(vr) >= 1.0 and above_ma20:
        hits.append("量比≥1")
    if tech_row is not None and above_ma20:
        # v1.1：趋势组 MACD 族仅在站 MA20 后计分，减少假金叉
        for col, label in (("MACD", "MACD买"), ("MACD_Trend", "MACD_Trend买")):
            v = str(tech_row.get(col, "neutral")).lower()
            if "buy" in v:
                hits.append(label)
    return hits


def _range_signals(tech_row: pd.Series | None, fac_row: pd.Series) -> list[str]:
    hits: list[str] = []
    bias = fac_row.get("bias_ma20")
    if pd.notna(bias) and float(bias) <= -0.08:
        hits.append("bias≤-8%")
    ret1 = float(fac_row.get("ret_1d", 0) or 0) if pd.notna(fac_row.get("ret_1d")) else 0.0
    vr = fac_row.get("vol_ratio_5_20")
    not_dump = not (pd.notna(vr) and float(vr) >= 1.2 and ret1 < -0.02)
    # 禁止在正乖离上用振荡「买」——反收割：不追超买反弹叙事
    not_chase = not (pd.notna(bias) and float(bias) > 0.05)
    if tech_row is not None and not_dump and not_chase:
        for col, label in (("RSI", "RSI买"), ("KDJ_K", "KDJ买"), ("WilliamsR", "WR买")):
            v = str(tech_row.get(col, "neutral")).lower()
            if "buy" in v:
                hits.append(label)
    elif tech_row is None and not_dump and pd.notna(bias) and float(bias) <= -0.12:
        hits.append("深度负乖离")
    return hits


def _tier_from_pos(pos_map: dict[str, dict], code: str, fac_row: pd.Series) -> str:
    p = pos_map.get(code) or {}
    tier = p.get("position_tier") or p.get("tier")
    if tier in ("低", "中", "高"):
        return str(tier)
    bias = fac_row.get("bias_ma20")
    if pd.notna(bias):
        b = float(bias)
        if b <= -0.12:
            return "低"
        if b >= 0.12:
            return "高"
    return "中"


def score_stock(
    code: str,
    fac_row: pd.Series,
    tech_row: pd.Series | None,
    regime: str,
    pos_map: dict[str, dict],
    mf_days: int,
    mf_sum: float = 0.0,
) -> dict[str, Any]:
    """
    v1.3：资金为主判据，环境匹配指标为确认器；禁止强资金旁路 group_match。
    - trend：fund_ok ∧ group_match ∧ soft_score≥6 → 可进 boost（尚受篮子控制）
    - range：仅 hint（soft_score≥7），绝不进 boost 排序
    - risk_off：禁止升权，只观察/防守
    """
    regime = normalize_regime(regime)
    fund = _fund_trace(fac_row, mf_days, mf_sum)
    tier = _tier_from_pos(pos_map, code, fac_row)
    trend_hits = _trend_signals(tech_row, fac_row)
    range_hits = _range_signals(tech_row, fac_row)

    if regime == "trend":
        active_hits = trend_hits
        group_match = ("站MA20" in active_hits) and (len(active_hits) >= TREND_AGREE_MIN)
        min_soft = MIN_SOFT_SCORE_TREND
    elif regime == "range":
        active_hits = range_hits
        group_match = len(active_hits) >= RANGE_AGREE_MIN
        min_soft = MIN_SOFT_SCORE_RANGE_HINT
    else:
        active_hits = []
        group_match = False
        min_soft = 99

    # 不得旁路：趋势/震荡都必须 group_match；risk_off 无确认
    env_confirm = bool(group_match and regime in ("trend", "range"))
    chase_ban = bool(regime == "risk_off" or tier == "高")

    soft_score = 0
    if fund["fund_ok"]:
        soft_score += fund["fund_quality"]
    soft_score += min(3, len(active_hits))
    if tier == "低":
        soft_score += 1
    if group_match:
        soft_score += 1

    base_ok = (
        fund["fund_ok"]
        and env_confirm
        and tier != "高"
        and not chase_ban
        and not fund["shrink_drop"]
        and soft_score >= min_soft
    )

    # range：只提示（不进 boost）；risk_off：禁止升权
    allow_soft_boost = bool(base_ok and regime == "trend")
    allow_hint = bool(base_ok and regime == "range")

    if regime == "risk_off":
        boost = -1
        hint = 0
        path = "risk_off仅观察/防守"
    elif allow_soft_boost:
        boost = 1
        hint = 0
        path = "trend资金+环境确认"
    elif allow_hint:
        boost = 0
        hint = 1
        path = "range仅提示(不进boost)"
    elif chase_ban:
        boost = -1
        hint = 0
        path = "禁止追高/退潮"
    else:
        boost = 0
        hint = 0
        if fund["fund_ok"] and not env_confirm:
            path = "资金够但环境未确认"
        elif env_confirm and soft_score < min_soft:
            path = f"软分不足(<{min_soft})"
        else:
            path = "中性"

    return {
        "code": code,
        "name": str(fac_row.get("name", "") or (tech_row.get("name") if tech_row is not None else "") or ""),
        "tier": tier,
        "regime": regime,
        "tech_regime_boost": boost,
        "tech_regime_hint": hint,
        "soft_score": soft_score,
        "min_soft_required": min_soft if regime != "risk_off" else None,
        "chase_ban": chase_ban,
        "allow_soft_boost": allow_soft_boost,
        "allow_hint": allow_hint,
        "group_match": group_match,
        "env_confirm": env_confirm,
        "active_hits": active_hits,
        "trend_hits": trend_hits,
        "range_hits": range_hits,
        "fund": fund,
        "note": path,
    }


def apply_basket_controls(
    stocks: list[dict[str, Any]],
    regime: str,
    *,
    cap: int | None = None,
) -> dict[str, Any]:
    """
    小篮子控制（就地修改 stocks）：
    - 截断 Top-cap
    - n < MIN_BOOST_N → 取消全部 boost
    - boost_scale = min(n, cap) / cap
    - risk_off / 无有效候选 → 风险预算降为 0；range 提示环境降半
    """
    regime = normalize_regime(regime)
    cap = int(cap if cap is not None else SOFT_BOOST_CAP)
    boost_all = [s for s in stocks if s.get("tech_regime_boost") == 1]
    boost_all.sort(
        key=lambda x: (
            -x.get("soft_score", 0),
            -x["fund"]["fund_quality"],
            -len(x.get("active_hits") or []),
            x["code"],
        )
    )
    boost_pos = boost_all[:cap]
    boost_codes = {s["code"] for s in boost_pos}
    for s in stocks:
        if s.get("tech_regime_boost") == 1 and s["code"] not in boost_codes:
            s["tech_regime_boost"] = 0
            s["allow_soft_boost"] = False
            s["note"] = f"软加分截断(cap={cap})"

    n = len(boost_pos)
    if n < MIN_BOOST_N:
        for s in stocks:
            if s.get("tech_regime_boost") == 1:
                s["tech_regime_boost"] = 0
                s["allow_soft_boost"] = False
                s["note"] = f"小篮子取消boost(n={n}<{MIN_BOOST_N})"
        boost_pos = []
        n = 0
        boost_scale = 0.0
    else:
        boost_scale = float(min(n, cap) / cap)

    if regime == "risk_off":
        risk_budget_scale = 0.0
    elif regime == "range":
        # 候选过少时降风险预算，不补加信号
        risk_budget_scale = 0.5 if n == 0 else min(0.5, boost_scale)
    else:
        risk_budget_scale = boost_scale

    # 试跑阶段强制压风险预算，避免按满配执行
    if ACCESS_STAGE == "trial":
        risk_budget_scale = float(min(risk_budget_scale, TRIAL_RISK_BUDGET_CAP))
    elif ACCESS_STAGE == "shadow":
        risk_budget_scale = 0.0  # 影子盘只观察

    for s in stocks:
        s["boost_scale"] = boost_scale
        s["risk_budget_scale"] = risk_budget_scale

    hints = [s for s in stocks if s.get("tech_regime_hint") == 1]
    hints.sort(
        key=lambda x: (-x.get("soft_score", 0), -x["fund"]["fund_quality"], x["code"])
    )
    return {
        "soft_boost_raw": len(boost_all),
        "soft_boost": n,
        "soft_boost_top": boost_pos,
        "hint_n": len(hints),
        "hint_top": hints[:cap],
        "boost_scale": boost_scale,
        "risk_budget_scale": risk_budget_scale,
        "cap": cap,
        "min_boost_n": MIN_BOOST_N,
    }


def compute(as_of: str | None = None) -> dict[str, Any]:
    as_ts = _norm_asof(as_of)
    as_s = as_ts.strftime("%Y-%m-%d")

    gate_mode = sentiment_stage = None
    if GATE_JSON.exists():
        try:
            g = json.loads(GATE_JSON.read_text(encoding="utf-8"))
            gate_mode = g.get("gate_mode")
        except Exception:
            pass
    if SENT_JSON.exists():
        try:
            s = json.loads(SENT_JSON.read_text(encoding="utf-8"))
            sentiment_stage = (s.get("sentiment") or {}).get("stage")
        except Exception:
            pass

    try:
        import market_gate

        gate_mode = market_gate.detect_gate(as_s).gate_mode
    except Exception:
        pass
    try:
        import turtle_sentiment_v13 as ts13

        sentiment_stage = ts13.sentiment_stage(as_ts).get("stage", sentiment_stage)
    except Exception:
        pass

    reg = detect_regime(as_ts, gate_mode=gate_mode, sentiment_stage=sentiment_stage)

    fac_all = pd.read_csv(FACTORS, dtype={"ts_code": str}, low_memory=False)
    fac_all["trade_date"] = _parse_td(fac_all["trade_date"])
    if "net_mf_amount" not in fac_all.columns:
        fac_all["net_mf_amount"] = np.nan
    if fac_all["net_mf_amount"].isna().mean() > 0.9 and ENRICH.exists():
        en = pd.read_csv(
            ENRICH, dtype={"ts_code": str}, usecols=["trade_date", "ts_code", "net_mf_amount"]
        )
        en["trade_date"] = _parse_td(en["trade_date"])
        fac_all = fac_all.drop(columns=["net_mf_amount"], errors="ignore").merge(
            en, on=["trade_date", "ts_code"], how="left"
        )

    day = fac_all[fac_all["trade_date"] == as_ts].copy()
    if day.empty:
        day = (
            fac_all[fac_all["trade_date"] <= as_ts]
            .sort_values("trade_date")
            .groupby("ts_code")
            .tail(1)
        )

    tech = _load_technicals(as_ts)
    tech_map: dict[str, pd.Series] = {}
    if tech is not None and not tech.empty:
        for _, r in tech.iterrows():
            tech_map[str(r["ts_code"])] = r

    pos_map: dict[str, dict] = {}
    if POS_JSON.exists():
        try:
            pj = json.loads(POS_JSON.read_text(encoding="utf-8"))
            for s in pj.get("stocks") or []:
                pos_map[s.get("code") or s.get("ts_code")] = s
        except Exception:
            pass
    if not pos_map:
        try:
            import position_layer

            pj = position_layer.compute_position_layer(as_s)
            for s in pj.get("stocks") or []:
                pos_map[s.get("code") or s.get("ts_code")] = s
        except Exception:
            pass

    regime = normalize_regime(reg["regime"])
    stocks: list[dict[str, Any]] = []
    for _, row in day.iterrows():
        code = str(row["ts_code"])
        mf_days, mf_sum = _mf_window(code, as_ts, fac_all)
        tr = tech_map.get(code)
        stocks.append(score_stock(code, row, tr, regime, pos_map, mf_days, mf_sum))

    basket = apply_basket_controls(stocks, regime)
    boost_pos = basket["soft_boost_top"]
    chase = [s for s in stocks if s["chase_ban"]]

    pack = {
        "asof": as_s,
        "regime": regime,
        "active_group": reg["active_group"],
        "regime_reasons": reg["reasons"],
        "regime_metrics": reg["metrics"],
        "framework": load_framework(),
        "phase": PHASE,
        "access_stage": ACCESS_STAGE,
        "hard_gate_frozen": HARD_GATE_FROZEN,
        "boost_scale": basket["boost_scale"],
        "risk_budget_scale": basket["risk_budget_scale"],
        "is_buy_order": IS_BUY_ORDER,
        "trial_risk_budget_cap": TRIAL_RISK_BUDGET_CAP if ACCESS_STAGE == "trial" else None,
        "note": (
            f"v1.3试跑：regime={{trend,range,risk_off}}；"
            f"trend boost fund_q>={MIN_FUND_QUALITY}+group_match+score>={MIN_SOFT_SCORE_TREND}；"
            f"range仅hint(score>={MIN_SOFT_SCORE_RANGE_HINT})；"
            f"n>={MIN_BOOST_N}；cap={SOFT_BOOST_CAP}；scale=min(n,cap)/cap；"
            f"stage={ACCESS_STAGE}；risk_cap={TRIAL_RISK_BUDGET_CAP if ACCESS_STAGE=='trial' else '—'}；"
            f"不作买入令；硬闸冻结"
        ),
        "counts": {
            "universe": len(stocks),
            "soft_boost_raw": basket["soft_boost_raw"],
            "soft_boost": basket["soft_boost"],
            "hint": basket["hint_n"],
            "chase_ban": len(chase),
            "neutral": sum(1 for s in stocks if s["tech_regime_boost"] == 0 and not s.get("tech_regime_hint")),
            "soft_boost_cap": SOFT_BOOST_CAP,
            "min_soft_score_trend": MIN_SOFT_SCORE_TREND,
            "min_soft_score_range_hint": MIN_SOFT_SCORE_RANGE_HINT,
            "min_fund_quality": MIN_FUND_QUALITY,
            "min_boost_n": MIN_BOOST_N,
        },
        "soft_boost_top": boost_pos,
        "hint_top": basket["hint_top"],
        "chase_ban_top": chase[:30],
        "by_code": {s["code"]: s for s in stocks},
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"regime_tech asof={as_s} regime={regime} stage={ACCESS_STAGE} "
        f"boost={basket['soft_boost']} hint={basket['hint_n']} "
        f"scale={basket['boost_scale']:.2f} risk_bud={basket['risk_budget_scale']:.2f} "
        f"chase_ban={len(chase)} univ={len(stocks)}"
    )
    return pack


def status_for(code: str, pack: dict[str, Any]) -> dict[str, Any]:
    by = pack.get("by_code") or {}
    regime = normalize_regime(pack.get("regime"))
    s = by.get(code)
    if not s:
        return {
            "tech_regime_boost": 0,
            "tech_regime_hint": 0,
            "chase_ban": regime == "risk_off",
            "allow_soft_boost": False,
            "note": "无个股软层",
            "regime": regime,
            "boost_scale": pack.get("boost_scale", 0.0),
            "risk_budget_scale": pack.get("risk_budget_scale", 0.0),
            "access_stage": pack.get("access_stage", ACCESS_STAGE),
        }
    return {
        "tech_regime_boost": s["tech_regime_boost"],
        "tech_regime_hint": s.get("tech_regime_hint", 0),
        "soft_score": s.get("soft_score", 0),
        "chase_ban": s["chase_ban"],
        "allow_soft_boost": s["allow_soft_boost"],
        "allow_hint": s.get("allow_hint", False),
        "note": s["note"],
        "regime": s["regime"],
        "tier": s["tier"],
        "active_hits": s["active_hits"],
        "fund_ok": s["fund"]["fund_ok"],
        "fund_quality": s["fund"].get("fund_quality"),
        "group_match": s["group_match"],
        "env_confirm": s.get("env_confirm"),
        "boost_scale": pack.get("boost_scale", s.get("boost_scale", 0.0)),
        "risk_budget_scale": pack.get("risk_budget_scale", s.get("risk_budget_scale", 0.0)),
        "access_stage": pack.get("access_stage", ACCESS_STAGE),
    }


def affects_official_sort(pack: dict[str, Any] | None = None) -> bool:
    """shadow 不改排序；trial/soft_ranker 允许 soft 参与 A/B 排序键（仍不作买入令）。"""
    stage = ACCESS_STAGE if pack is None else pack.get("access_stage", ACCESS_STAGE)
    return stage in ("trial", "soft_ranker")


def is_buy_order_allowed(pack: dict[str, Any] | None = None) -> bool:
    """本层永不单独下发买入令；硬闸冻结时一律 False。"""
    if HARD_GATE_FROZEN or IS_BUY_ORDER is False:
        return False
    stage = ACCESS_STAGE if pack is None else pack.get("access_stage", ACCESS_STAGE)
    return stage == "soft_ranker"


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else None
    compute(d)
