from __future__ import annotations

import numpy as np
import pandas as pd
import json

from scoring_v4 import (
    V4_FACTORS,
    V4_COMPONENTS,
    _latest_fundamental_rows,
    _latest_pb_snapshot,
    _weights_are_stale,
    attach_live_slow_composites,
    build_v4_factor_composite,
    build_v4_score,
    load_active_v4_weights,
)


def test_v4_composite_respects_declared_directions() -> None:
    rows = 5
    sub = pd.DataFrame(index=range(rows))
    for column, direction in V4_FACTORS:
        values = np.arange(rows, dtype=float)
        sub[column] = values if direction > 0 else -values

    composite = build_v4_factor_composite(sub)

    assert composite.notna().all()
    assert int(composite.idxmax()) == rows - 1
    assert int(composite.idxmin()) == 0


def test_v4_composite_missing_values_are_neutral() -> None:
    sub = pd.DataFrame(
        {
            "score_v2": [1.0, 2.0, 3.0],
            "v4_ma20_slope_5": [1.0, np.nan, 3.0],
            "v4_grossprofit_margin_delta": [2.0, 3.0, 1.0],
            "v4_log_amount_20d": [3.0, 1.0, 2.0],
            "v4_bp": [1.0, 2.0, 3.0],
        }
    )
    composite = build_v4_factor_composite(sub)

    expected_parts = []
    for column, direction in V4_FACTORS:
        rank = sub[column].rank(pct=True)
        expected_parts.append(rank if direction > 0 else 1.0 - rank)
    expected = pd.concat(expected_parts, axis=1).fillna(0.5).mean(axis=1)

    assert np.allclose(composite.to_numpy(), expected.to_numpy())
    assert np.isfinite(composite.iloc[1])


def test_v4_composite_is_nan_without_any_factor() -> None:
    sub = pd.DataFrame({"score_v2": [1.0, 2.0, 3.0]})
    assert build_v4_factor_composite(sub).isna().all()
    assert build_v4_score(sub).isna().all()


def test_fundamental_requires_prior_announcement(tmp_path) -> None:
    path = tmp_path / "fund.csv"
    pd.DataFrame(
        {
            "ts_code": ["000001.SZ"],
            "end_date": ["2025-12-31"],
            "ann_date": ["2026-01-05"],
            "grossprofit_margin_delta": [1.25],
        }
    ).to_csv(path, index=False)

    same_day = _latest_fundamental_rows(pd.Timestamp("2026-01-05"), path)
    next_day = _latest_fundamental_rows(pd.Timestamp("2026-01-06"), path)

    assert same_day.empty
    assert len(next_day) == 1
    assert next_day.iloc[0]["grossprofit_margin_delta"] == 1.25


def test_valuation_future_and_stale_dates_are_rejected(tmp_path) -> None:
    path = tmp_path / "valuation.csv"
    pd.DataFrame(
        {"ts_code": ["000001.SZ"], "trade_date": ["20260110"], "pb": [2.0]}
    ).to_csv(path, index=False)

    future, latest, age, reason = _latest_pb_snapshot(pd.Timestamp("2026-01-05"), path)
    fresh, _, fresh_age, fresh_reason = _latest_pb_snapshot(pd.Timestamp("2026-01-15"), path)
    stale, _, stale_age, stale_reason = _latest_pb_snapshot(pd.Timestamp("2026-01-25"), path)

    assert future.empty and reason == "future_date"
    assert latest == pd.Timestamp("2026-01-10") and age is None
    assert not fresh.empty and fresh_reason == "ok" and fresh_age == 5
    assert stale.empty and stale_reason == "stale" and stale_age == 15


def test_live_slow_composites_use_both_trend_formulas() -> None:
    sub = pd.DataFrame(
        {
            "score_v2": [0.1, 0.2, 0.3, 0.4],
            "score_v3": [0.4, 0.3, 0.2, 0.1],
            "v4_ma20_slope_5": [0.4, 0.3, 0.2, 0.1],
            "v4_ao_5_34": [0.4, 0.3, 0.2, 0.1],
            "v4_grossprofit_margin_delta": [0.1, 0.2, 0.3, 0.4],
            "v4_log_amount_20d": [4.0, 3.0, 2.0, 1.0],
            "v4_bp": [0.1, 0.2, 0.3, 0.4],
        }
    )
    out = attach_live_slow_composites(sub)

    assert out["score_slow_ma20"].notna().all()
    assert out["score_slow_ao"].notna().all()
    assert out["score_slow_ma20"].idxmax() == 3
    assert out["score_slow_ao"].idxmax() == 3
    assert out["score_v3_v4_rank"].is_monotonic_decreasing


def test_active_v4_weights_must_cover_all_components(tmp_path) -> None:
    path = tmp_path / "weights.json"
    path.write_text(
        json.dumps({"weights": {V4_COMPONENTS[0]: 1.0}}),
        encoding="utf-8",
    )
    try:
        load_active_v4_weights(path)
    except ValueError:
        pass
    else:
        raise AssertionError("partial v4 weights must fail closed")


def test_v4_weight_staleness_grace() -> None:
    payload = {"valid_until": "2026-10-01"}
    fresh, fresh_days = _weights_are_stale(payload, pd.Timestamp("2026-10-20"))
    stale, stale_days = _weights_are_stale(payload, pd.Timestamp("2026-12-01"))
    assert fresh is False and fresh_days == 19
    assert stale is True and stale_days == 61


def test_v4_paper_arm_cannot_be_promoted() -> None:
    from feedback import paper_ab_engine as paper

    assert "experiment_v4_dynamic" in paper.PAPER_ONLY_ARMS
    assert paper.ARM_PICK_SCORE_COL["experiment_v4_dynamic"] == "score_v4"
    assert paper.ARM_TOP_N_OVERRIDE["experiment_v4_dynamic"] == 20


def test_v4_purge_covers_forward_label_and_holidays() -> None:
    import v4_walk_forward as wf

    assert wf.purge_days(horizon=5) == 30
    assert wf.purge_days(horizon=10) == 30
    assert wf.purge_days(horizon=20) == 50
    assert wf.purge_cutoff("2026-10-08", horizon=10) == pd.Timestamp("2026-09-08")
