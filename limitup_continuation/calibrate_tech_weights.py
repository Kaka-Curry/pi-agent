"""
科技子集权重重标定。
Called by: main.py --recalibrate → calibrate_tech_weights()
Writes: output/tech_weights.json {weights, component_ics, ...}
"""
from __future__ import annotations

import json
from itertools import product
from typing import Dict, Tuple

import pandas as pd

from .config import TECH_PRIOR_WEIGHTS, TECH_WEIGHTS_JSON, ResearchConfig
from .scorer import (
    apply_scores,
    score_limit_quality,
    score_risk_penalty,
    score_sentiment,
    score_trend,
    score_volume,
)


def _spearman(x: pd.Series, y: pd.Series) -> float:
    d = pd.DataFrame({"x": x, "y": y}).dropna()
    if len(d) < 30:
        return 0.0
    return float(d["x"].corr(d["y"], method="spearman"))


def _top_spread(df: pd.DataFrame, score_col: str = "score_total", q: float = 0.7) -> float:
    sub = df.dropna(subset=[score_col, "ret_excess_1d"])
    if len(sub) < 40:
        return -1e9
    thr = sub[score_col].quantile(q)
    top = sub[sub[score_col] >= thr]["ret_excess_1d"].mean()
    base = sub["ret_excess_1d"].mean()
    return float(top - base)


def calibrate_tech_weights(panel: pd.DataFrame, cfg: ResearchConfig) -> Dict:
    tech = panel[(panel["is_tech"] == 1) & (panel["fillable"] == 1)].copy()
    if tech.empty:
        raise RuntimeError("科技可买样本为空，无法校准")

    comps = pd.DataFrame(
        {
            "trend": tech.apply(score_trend, axis=1),
            "volume": tech.apply(score_volume, axis=1),
            "limit_quality": tech.apply(score_limit_quality, axis=1),
            "sentiment": tech.apply(score_sentiment, axis=1),
            "risk_penalty": tech.apply(score_risk_penalty, axis=1),
            "ret_excess_1d": tech["ret_excess_1d"].values,
        }
    )
    ics = {
        "trend": _spearman(comps["trend"], comps["ret_excess_1d"]),
        "volume": _spearman(comps["volume"], comps["ret_excess_1d"]),
        "limit_quality": _spearman(comps["limit_quality"], comps["ret_excess_1d"]),
        "sentiment": _spearman(comps["sentiment"], comps["ret_excess_1d"]),
        "risk_penalty": -_spearman(comps["risk_penalty"], comps["ret_excess_1d"]),
    }
    pos = {k: max(0.0, v) for k, v in ics.items()}
    s = sum(pos.values())
    if s <= 1e-9:
        base_w = dict(TECH_PRIOR_WEIGHTS)
        method = "prior_fallback"
    else:
        base_w = {k: v / s for k, v in pos.items()}
        method = "spearman_ic"

    best: Tuple[float, Dict[str, float]] = (-1e9, base_w)
    for risk_w, vb in product([0.06, 0.08, 0.10, 0.12, 0.15], [0.0, 0.03, 0.05]):
        w = dict(base_w)
        w["volume"] = w.get("volume", 0) + vb
        pos_keys = ["trend", "volume", "limit_quality", "sentiment"]
        ps = sum(max(0.0, w[k]) for k in pos_keys) or 1.0
        cand = {k: max(0.0, w[k]) / ps * (1 - risk_w) for k in pos_keys}
        cand["risk_penalty"] = risk_w
        cfg2 = ResearchConfig(
            start=cfg.start,
            end=cfg.end,
            score_pass=cfg.score_pass,
            weight_overrides=cand,
            tech_boost=cfg.tech_boost,
            excess_benchmark=cfg.excess_benchmark,
        )
        scored = apply_scores(tech, cfg2)
        spread = _top_spread(scored)
        if spread > best[0]:
            best = (spread, cand)

    payload = {
        "method": method,
        "n_tech_fillable": int(len(tech)),
        "component_ics": {k: round(v, 4) for k, v in ics.items()},
        "weights": {k: round(v, 4) for k, v in best[1].items()},
        "top30_excess_spread": round(best[0], 6),
        "benchmark": cfg.excess_benchmark,
    }
    TECH_WEIGHTS_JSON.parent.mkdir(parents=True, exist_ok=True)
    TECH_WEIGHTS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload
