# -*- coding: utf-8 -*-
"""v4 → PRIMARY(score_v3) cutover gates (no live market dependency)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scoring_config import PRIMARY_RANK_COL, PRIMARY_SCORE_COL, SCORE_PIPELINE_VERSION
from scoring_v4 import promote_v4_to_primary


def _toy_df(*, coverage: float = 1.0, valuation_ok: bool = True, n: int = 10) -> pd.DataFrame:
    """Small scored frame: PRIMARY=v3.7 legacy values, score_v4 distinct."""
    n_valid = int(round(coverage * n))
    v3 = np.linspace(0.10, 0.90, n)
    v4 = np.linspace(0.90, 0.10, n)  # reversed so promote changes values/ranks
    score_v4 = [float(v4[i]) if i < n_valid else np.nan for i in range(n)]
    return pd.DataFrame(
        {
            "trade_date": ["2026-10-31"] * n,
            "ts_code": [f"{i:06d}.SZ" for i in range(n)],
            PRIMARY_SCORE_COL: v3,
            PRIMARY_RANK_COL: pd.Series(v3).rank(method="first", ascending=False),
            "score_v4": score_v4,
            "score_v4_valuation_ok": [valuation_ok] * n,
            "score_v4_valuation_reason": ["ok" if valuation_ok else "stale"] * n,
            "score_v4_weight_valid_until": ["2027-01-01"] * n,
            "score_pipeline_version": ["v3.7"] * n,
        }
    )


def test_coverage_fail_keeps_primary(monkeypatch):
    monkeypatch.setenv("POLARIS_PRIMARY_V4", "1")
    df = _toy_df(coverage=0.5)  # 50% < 80%
    before = df[PRIMARY_SCORE_COL].tolist()
    out, promoted = promote_v4_to_primary(df)
    assert promoted is False
    assert out[PRIMARY_SCORE_COL].tolist() == before
    assert "score_v3_legacy" not in out.columns


def test_gate_success_promotes_and_keeps_legacy(monkeypatch):
    monkeypatch.setenv("POLARIS_PRIMARY_V4", "1")
    df = _toy_df(coverage=1.0, valuation_ok=True)
    legacy_expected = df[PRIMARY_SCORE_COL].tolist()
    v4_expected = pd.to_numeric(df["score_v4"]).tolist()
    out, promoted = promote_v4_to_primary(df)
    assert promoted is True
    assert out[PRIMARY_SCORE_COL].tolist() == pytest.approx(v4_expected)
    assert out["score_v3_legacy"].tolist() == pytest.approx(legacy_expected)
    # ranks: highest score_v4 → rank 1
    assert int(out.loc[out["score_v4"].idxmax(), PRIMARY_RANK_COL]) == 1
    assert (out["score_pipeline_version"] == "v4.0").all()
    assert SCORE_PIPELINE_VERSION == "v4.0"
    assert PRIMARY_SCORE_COL == "score_v3"


def test_env_off_skips_even_with_scores(monkeypatch):
    monkeypatch.setenv("POLARIS_PRIMARY_V4", "0")
    df = _toy_df(coverage=1.0, valuation_ok=True)
    before = df[PRIMARY_SCORE_COL].tolist()
    out, promoted = promote_v4_to_primary(df)
    assert promoted is False
    assert out[PRIMARY_SCORE_COL].tolist() == before
    assert "score_v3_legacy" not in out.columns


@pytest.mark.parametrize("flag", ["false", "FALSE", "no", "No"])
def test_env_falsey_aliases(monkeypatch, flag):
    monkeypatch.setenv("POLARIS_PRIMARY_V4", flag)
    df = _toy_df(coverage=1.0)
    out, promoted = promote_v4_to_primary(df)
    assert promoted is False
    assert out[PRIMARY_SCORE_COL].tolist() == df[PRIMARY_SCORE_COL].tolist()


def test_valuation_not_ok_skips(monkeypatch):
    monkeypatch.setenv("POLARIS_PRIMARY_V4", "1")
    df = _toy_df(coverage=1.0, valuation_ok=False)
    before = df[PRIMARY_SCORE_COL].tolist()
    out, promoted = promote_v4_to_primary(df)
    assert promoted is False
    assert out[PRIMARY_SCORE_COL].tolist() == before
