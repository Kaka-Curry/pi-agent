# -*- coding: utf-8 -*-
"""v4 PRIMARY cutover gates: score_v4 is the primary column, v3.7 is legacy."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL, SCORE_PIPELINE_VERSION
from scoring_v4 import promote_v4_to_primary


def _toy_df(*, coverage: float = 1.0, valuation_ok: bool = True, n: int = 10) -> pd.DataFrame:
    """Small scored frame: score_v3 is v3.7 legacy, score_v4 is the v4 primary."""
    n_valid = int(round(coverage * n))
    v3 = np.linspace(0.10, 0.90, n)
    v4 = np.linspace(0.90, 0.10, n)  # reversed so v4 ranks differ from v3
    score_v4 = [float(v4[i]) if i < n_valid else np.nan for i in range(n)]
    return pd.DataFrame(
        {
            "trade_date": ["2026-10-31"] * n,
            "ts_code": [f"{i:06d}.SZ" for i in range(n)],
            "score_v3": v3,
            "rank_today_v3": pd.Series(v3).rank(method="first", ascending=False),
            "score_v3_legacy": v3,
            PRIMARY_SCORE_COL: score_v4,
            PRIMARY_RANK_COL: pd.Series(score_v4).rank(method="first", ascending=False),
            "score_v4_valuation_ok": [valuation_ok] * n,
            "score_v4_valuation_reason": ["ok" if valuation_ok else "stale"] * n,
            "score_v4_weight_valid_until": ["2027-01-01"] * n,
            "score_pipeline_version": ["v3.7"] * n,
        }
    )


def test_constants_are_v4_primary():
    assert SCORE_PIPELINE_VERSION == "v4.0"
    assert PRIMARY_SCORE_COL == "score_v4"
    assert PRIMARY_RANK_COL == "rank_today_v4"


def test_coverage_fail_reverts_primary_to_legacy(monkeypatch):
    monkeypatch.setenv("POLARIS_PRIMARY_V4", "1")
    df = _toy_df(coverage=0.5)  # 50% < 80%
    legacy_expected = df["score_v3"].tolist()
    out, promoted = promote_v4_to_primary(df)
    assert promoted is False
    assert out[PRIMARY_SCORE_COL].tolist() == pytest.approx(legacy_expected)
    assert (out["score_pipeline_version"] == "v3.7-legacy").all()


def test_gate_success_keeps_v4_and_legacy(monkeypatch):
    monkeypatch.setenv("POLARIS_PRIMARY_V4", "1")
    df = _toy_df(coverage=1.0, valuation_ok=True)
    v3_expected = df["score_v3"].tolist()
    v4_expected = pd.to_numeric(df["score_v4"]).tolist()
    out, promoted = promote_v4_to_primary(df)

    assert promoted is True
    assert out[PRIMARY_SCORE_COL].tolist() == pytest.approx(v4_expected)
    assert out["score_v3"].tolist() == pytest.approx(v3_expected)
    assert out["score_v3_legacy"].tolist() == pytest.approx(v3_expected)
    # ranks: highest score_v4 -> rank 1
    assert int(out.loc[out["score_v4"].idxmax(), PRIMARY_RANK_COL]) == 1
    assert (out["score_pipeline_version"] == "v4.0").all()


def test_env_off_reverts_to_legacy(monkeypatch):
    monkeypatch.setenv("POLARIS_PRIMARY_V4", "0")
    df = _toy_df(coverage=1.0, valuation_ok=True)
    legacy_expected = df["score_v3"].tolist()
    out, promoted = promote_v4_to_primary(df)
    assert promoted is False
    assert out[PRIMARY_SCORE_COL].tolist() == pytest.approx(legacy_expected)
    assert (out["score_pipeline_version"] == "v3.7-legacy").all()


@pytest.mark.parametrize("flag", ["false", "FALSE", "no", "No"])
def test_env_falsey_aliases(monkeypatch, flag):
    monkeypatch.setenv("POLARIS_PRIMARY_V4", flag)
    df = _toy_df(coverage=1.0)
    legacy_expected = df["score_v3"].tolist()
    out, promoted = promote_v4_to_primary(df)
    assert promoted is False
    assert out[PRIMARY_SCORE_COL].tolist() == pytest.approx(legacy_expected)


def test_valuation_not_ok_reverts(monkeypatch):
    monkeypatch.setenv("POLARIS_PRIMARY_V4", "1")
    df = _toy_df(coverage=1.0, valuation_ok=False)
    legacy_expected = df["score_v3"].tolist()
    out, promoted = promote_v4_to_primary(df)
    assert promoted is False
    assert out[PRIMARY_SCORE_COL].tolist() == pytest.approx(legacy_expected)
    assert (out["score_pipeline_version"] == "v3.7-legacy").all()
