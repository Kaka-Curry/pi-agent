# -*- coding: utf-8 -*-
"""主线闸：sector 全空时从 L2+ret_5d 现算；弱于池中位则 skip。

无生产调用方。运行：python test_ml_rank_mainline.py
Glob：adaptive_factor_search/test_*.py 仅有 test_lot_guard / test_pre_crash_watch。
合成字段：ts_code, trade_date (Timestamp), ret_5d, sector_ret_5d, score_ml。
用户：「那要考虑下现在怎么去优化，不要等了。」
"""
import pandas as pd

from feedback.ml_rank_model import ensure_sector_ret_5d, mainline_emit


def test_ensure_fills_when_panel_all_nan():
    reco = pd.Timestamp("2026-08-21")
    prices = pd.DataFrame(
        {
            "ts_code": ["AAA", "BBB", "CCC", "DDD"],
            "trade_date": reco,
            "ret_5d": [0.10, 0.10, -0.05, -0.05],
            "sector_ret_5d": [None, None, None, None],
        }
    )
    day = prices[["ts_code", "trade_date"]].copy()
    day["score_ml"] = [0.9, 0.8, 0.1, 0.2]
    out = ensure_sector_ret_5d(day, prices, reco)
    assert out["sector_ret_5d"].notna().all()


def test_mainline_skips_when_top_weaker_than_pool():
    day = pd.DataFrame(
        {
            "ts_code": ["A", "B", "C", "D"],
            "score_ml": [1.0, 0.9, 0.1, 0.0],
            "sector_ret_5d": [-0.04, -0.04, 0.08, 0.08],
        }
    )
    ok, why, top_m, pool = mainline_emit(day, top_n=2)
    assert not ok
    assert why == "ml_top_sector5_le_pool"
    assert top_m < pool


def test_attach_sector_momentum_writes_both_horizons():
    from l2_sector_rotation import attach_sector_momentum

    reco = pd.Timestamp("2026-08-21")
    df = pd.DataFrame(
        {
            "ts_code": ["AAA", "BBB", "CCC", "DDD"],
            "trade_date": reco,
            "ret_5d": [0.10, 0.10, -0.05, -0.05],
            "ret_20d": [0.20, 0.20, -0.10, -0.10],
        }
    )
    out = attach_sector_momentum(df)
    assert out["sector_ret_5d"].notna().all()
    assert out["sector_ret_20d"].notna().all()


def test_mainline_nan_is_skip_not_fail_open():
    day = pd.DataFrame(
        {
            "ts_code": ["A", "B"],
            "score_ml": [1.0, 0.9],
            "sector_ret_5d": [None, None],
        }
    )
    ok, why, _, _ = mainline_emit(day, top_n=2)
    assert not ok
    assert why == "sector_nan"


def test_v33_sector_overlay_tilts_equal_scores():
    from v3_stage import attach_sector_momentum_blend

    df = pd.DataFrame(
        {
            "ts_code": ["HI", "LO"],
            "score_v3": [0.50, 0.50],
            "score_eligible_new": [True, True],
            "sector_ret_20d": [0.20, -0.10],
        }
    )
    out = attach_sector_momentum_blend(df)
    assert out.loc[0, "score_v3"] > out.loc[1, "score_v3"]
    # n=2 pct rank → 1.0 / 0.5；0.95*0.50 + 0.05*1.0 = 0.525
    assert abs(float(out.loc[0, "score_v3"]) - 0.525) < 1e-9
    again = attach_sector_momentum_blend(out)
    assert abs(float(again.loc[0, "score_v3"]) - float(out.loc[0, "score_v3"])) < 1e-12


def test_v33_sector_overlay_skips_nan_sector():
    from v3_stage import attach_sector_momentum_blend

    df = pd.DataFrame(
        {
            "ts_code": ["A", "B"],
            "score_v3": [0.40, 0.60],
            "score_eligible_new": [True, True],
            "sector_ret_20d": [None, 0.10],
        }
    )
    out = attach_sector_momentum_blend(df)
    assert abs(float(out.loc[0, "score_v3"]) - 0.40) < 1e-12
    assert float(out.loc[1, "score_v3"]) != 0.60


def test_always_arm_emits_when_mainline_fails():
    import pandas as pd
    from feedback import paper_ab_engine as p

    day = pd.DataFrame(
        {
            "ts_code": ["A", "B", "C", "D"],
            "score_ml": [1.0, 0.9, 0.1, 0.0],
            "sector_ret_5d": [-0.04, -0.04, 0.08, 0.08],
        }
    )
    orig = p._pick_top10

    def fake(day_df, *, score_col, n):
        return pd.DataFrame({"ts_code": ["A", "B"], "rank": [1, 2]})

    p._pick_top10 = fake
    try:
        always = p.pick_ml_rank_top("experiment_ml_rank", day, 2)
        gated = p.pick_ml_rank_top("experiment_ml_rank_gated", day, 2)
    finally:
        p._pick_top10 = orig
    assert not always.empty
    assert gated.empty


if __name__ == "__main__":
    test_ensure_fills_when_panel_all_nan()
    test_mainline_skips_when_top_weaker_than_pool()
    test_always_arm_emits_when_mainline_fails()
    test_attach_sector_momentum_writes_both_horizons()
    test_mainline_nan_is_skip_not_fail_open()
    test_v33_sector_overlay_tilts_equal_scores()
    test_v33_sector_overlay_skips_nan_sector()
    from data_freshness import HSGT, infra_stale

    assert HSGT.name == "moneyflow_hsgt_daily.csv"
    assert infra_stale({"lags": ["hsgt 2026-08-14 < 行情 2026-08-21"]})
    assert not infra_stale({"lags": []})
    from output_cleanup import KEEP_ROOT_NAMES

    assert "fundamental_history_panel.csv" in KEEP_ROOT_NAMES
    print("ok")
