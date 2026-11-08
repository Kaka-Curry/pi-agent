# -*- coding: utf-8 -*-
"""v3.7 权重冻结 + apply_live_primary_overlays 顺序：数学 → MACD → 反弹。"""
from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from scoring import apply_live_primary_overlays
from scoring_config import (
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
    SCORE_PIPELINE_VERSION,
    V3_W_FACTOR,
    V3_W_LAUNCH,
    V3_W_REVERSAL,
    V3_W_VOLUME_RHYTHM,
    V3_RANK_COL,
    V3_SCORE_COL,
)


def test_v37_four_channel_weights():
    assert SCORE_PIPELINE_VERSION == "v4.0"
    assert V3_W_LAUNCH == 0.45
    assert V3_W_REVERSAL == 0.15
    assert V3_W_VOLUME_RHYTHM == 0.40
    assert V3_W_FACTOR == 0.00
    assert abs(V3_W_LAUNCH + V3_W_REVERSAL + V3_W_VOLUME_RHYTHM + V3_W_FACTOR - 1.0) < 1e-12


def _snap(score: float = 0.50) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "ts_code": "000001.SZ",
                V3_SCORE_COL: score,
                V3_RANK_COL: 1,
                PRIMARY_SCORE_COL: 0.99,
                PRIMARY_RANK_COL: 1,
                PRIMARY_ELIGIBLE_COL: True,
            }
        ]
    )


def test_overlay_order_macd_then_rebound():
    order: list[str] = []

    def fake_macd(df, scores, base_score_col=None, **kw):
        order.append(f"macd:{base_score_col}")
        out = df.copy()
        out["score_macd_trend"] = 0.8
        out["score_v3_macd"] = 0.60
        return out

    def fake_rebound(df, boosts=None, panel=None, asof=None, apply_to_primary=True, **kw):
        order.append(f"rebound:{apply_to_primary}")
        out = df.copy()
        out[V3_SCORE_COL] = 0.61
        return out

    prices = pd.DataFrame({"ts_code": ["000001.SZ"], "trade_date": [pd.Timestamp("2026-09-09")], "close": [10.0]})
    with patch("scoring_live.attach_macd_trend_blend", fake_macd), patch(
        "rebound_priority_boost.attach_rebound_priority_boost", fake_rebound
    ):
        out = apply_live_primary_overlays(
            _snap(0.50), prices, "2026-09-09", macd_scores={"000001.SZ": 0.8}
        )
    assert order == ["macd:score_v3_math", "rebound:True"], order
    assert float(out["score_v3_math"].iloc[0]) == 0.50
    assert float(out["score_v3_1"].iloc[0]) == 0.61
    assert float(out["score_v3"].iloc[0]) == 0.61
    assert float(out["score_v4"].iloc[0]) == 0.99  # v4 primary untouched by v3 overlays
    assert out["score_pipeline_version"].iloc[0] == "v4.0"


def test_overlays_disabled_keep_math():
    prices = pd.DataFrame()
    with patch("scoring_config.V3_1_LIVE_OVERLAYS_ENABLED", False):
        out = apply_live_primary_overlays(_snap(0.42), prices, "2026-09-09")
    assert float(out["score_v3_1"].iloc[0]) == 0.42
    assert float(out["score_v3_math"].iloc[0]) == 0.42
    assert float(out["score_v4"].iloc[0]) == 0.99


if __name__ == "__main__":
    test_v37_four_channel_weights()
    test_overlay_order_macd_then_rebound()
    test_overlays_disabled_keep_math()
    print("test_scoring_live_overlays: 3 ok")
