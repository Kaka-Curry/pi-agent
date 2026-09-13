"""100 分评分：支持科技子集权重覆盖（校准结果 / 先验）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pandas as pd

from .config import (
    BASE_WEIGHTS,
    REGIME_WEIGHT_TILTS,
    TECH_PRIOR_WEIGHTS,
    TECH_WEIGHTS_JSON,
    ResearchConfig,
)


def load_tech_weights(path: Optional[Path] = None) -> Optional[Dict[str, float]]:
    path = path or TECH_WEIGHTS_JSON
    if not path.exists():
        return None
    obj = json.loads(path.read_text(encoding="utf-8"))
    w = obj.get("weights") or obj
    keys = ("trend", "volume", "limit_quality", "sentiment", "risk_penalty")
    if all(k in w for k in keys):
        return {k: float(w[k]) for k in keys}
    return None


def dynamic_weights(regime: str, base: Optional[Dict[str, float]] = None) -> Dict[str, float]:
    w = dict(base or BASE_WEIGHTS)
    for k, v in REGIME_WEIGHT_TILTS.get(regime, {}).items():
        w[k] = w.get(k, 0) + v
    pos = {k: max(0.0, v) for k, v in w.items() if k != "risk_penalty"}
    s = sum(pos.values()) or 1.0
    risk_w = max(0.0, w.get("risk_penalty", 0.1))
    # 正项归一到 (1-risk_w)
    pos = {k: v / s * (1 - risk_w) for k, v in pos.items()}
    pos["risk_penalty"] = risk_w
    return pos


def _resolve_base_weights(cfg: ResearchConfig) -> Dict[str, float]:
    if cfg.weight_overrides:
        return dict(cfg.weight_overrides)
    if cfg.use_tech_weights:
        loaded = load_tech_weights()
        if loaded:
            return loaded
        return dict(TECH_PRIOR_WEIGHTS)
    return dict(BASE_WEIGHTS)


def _clip01(x: float) -> float:
    if x != x:
        return 0.0
    return float(np.clip(x, 0.0, 1.0))


def score_trend(r: pd.Series) -> float:
    s = 0.0
    s += 25 * _clip01(float(r.get("ma_bull") or 0))
    s += 20 * _clip01(float(r.get("above_ma20") or 0))
    s += 15 * _clip01(float(r.get("above_ma60") or 0))
    s += 20 * _clip01(float(r.get("break_platform") or 0))
    bias = float(r.get("bias_ma20") or np.nan)
    if bias == bias:
        if -0.05 <= bias <= 0.12:
            s += 20
        elif bias < -0.05:
            s += 10 * _clip01(1 + bias / 0.15)
        else:
            s += 5
    return float(np.clip(s, 0, 100))


def score_volume(r: pd.Series) -> float:
    s = 0.0
    vr = float(r.get("vol_ratio_5_20") or np.nan)
    spike = float(r.get("vol_spike") or np.nan)
    turn = float(r.get("turnover_ratio") or np.nan)
    if vr == vr:
        s += 40 * _clip01((vr - 0.8) / 1.2)
    if spike == spike:
        s += 30 * _clip01((spike - 1.0) / 3.0)
    if turn == turn:
        if 5 <= turn <= 25:
            s += 30
        elif turn < 5:
            s += 10
        else:
            s += 10 * _clip01((40 - turn) / 15)
    return float(np.clip(s, 0, 100))


def score_limit_quality(r: pd.Series) -> float:
    s = 0.0
    first = float(r.get("first_seal_min") or np.nan)
    opens = float(r.get("open_times") or 0)
    seal = float(r.get("seal_ratio") or np.nan)
    early = float(r.get("early_seal") or 0)
    lt = str(r.get("limit_type") or "")
    if early:
        s += 25
    elif first == first:
        s += 25 * _clip01(1 - first / 120)
    s += 25 * _clip01(1 - opens / 5)
    if seal == seal:
        s += 30 * _clip01(seal / 0.15)
    if lt == "换手板":
        s += 10
    elif lt == "一字板":
        s += 5
    elif lt == "普通板":
        s += 15
    boards = float(r.get("limit_times") or 1)
    if boards <= 2:
        s += 10
    elif boards == 3:
        s += 5
    return float(np.clip(s, 0, 100))


def score_sentiment(r: pd.Series) -> float:
    s = 0.0
    ind_n = float(r.get("ind_limit_n") or np.nan)
    share = float(r.get("ind_share") or np.nan)
    height = float(r.get("mkt_board_height") or np.nan)
    tech = float(r.get("is_tech") or 0)
    if ind_n == ind_n:
        s += 35 * _clip01(ind_n / 8)
    if share == share:
        s += 25 * _clip01(share / 0.15)
    if height == height:
        if 2 <= height <= 6:
            s += 20
        elif height > 6:
            s += 8
        else:
            s += 10
    s += 20 * tech
    return float(np.clip(s, 0, 100))


def score_risk_penalty(r: pd.Series) -> float:
    p = 0.0
    p += 30 * float(r.get("risk_high_pos") or 0)
    p += 25 * float(r.get("risk_high_board") or 0)
    p += 25 * float(r.get("risk_crazy_turn") or 0)
    p += 20 * float(r.get("risk_low_liq") or 0)
    bias60 = float(r.get("bias_ma60") or np.nan)
    if bias60 == bias60 and bias60 > 0.4:
        p += 15
    return float(np.clip(p, 0, 100))


def score_row(r: pd.Series, cfg: ResearchConfig) -> dict:
    regime = str(r.get("regime") or "neutral")
    w = dynamic_weights(regime, _resolve_base_weights(cfg))
    t, v, q, s = score_trend(r), score_volume(r), score_limit_quality(r), score_sentiment(r)
    risk = score_risk_penalty(r)
    total = (
        t * w["trend"]
        + v * w["volume"]
        + q * w["limit_quality"]
        + s * w["sentiment"]
        - risk * w["risk_penalty"]
    )
    if float(r.get("is_tech") or 0) > 0:
        total += cfg.tech_boost
    total = float(np.clip(total, 0, 100))
    return {
        "score_trend": round(t, 2),
        "score_volume": round(v, 2),
        "score_limit_quality": round(q, 2),
        "score_sentiment": round(s, 2),
        "score_risk_penalty": round(risk, 2),
        "score_total": round(total, 2),
        "weights_regime": regime,
        "pass_filter": int(total >= cfg.score_pass),
    }


def apply_scores(df: pd.DataFrame, cfg: ResearchConfig) -> pd.DataFrame:
    if df.empty:
        return df
    # 避免重复打分列
    drop_cols = [c for c in df.columns if c.startswith("score_") or c in ("pass_filter", "weights_regime")]
    base = df.drop(columns=drop_cols, errors="ignore")
    scored = base.apply(lambda r: pd.Series(score_row(r, cfg)), axis=1)
    return pd.concat([base.reset_index(drop=True), scored], axis=1)
