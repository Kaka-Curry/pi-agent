# -*- coding: utf-8 -*-
"""口径回归：财务体检分的现金流分档 + 象限趋势轴阈值。

2026-09-15 修的两处口径 bug：
  1. `ocf_to_profit` 是百分数（tushare fina_indicator 口径，18.76 = 净利润的 18.76%），
     历史实现按倍数比较（1.0 / 0.5 / 0.8 / 0.3）→ 加档几乎恒成立（当日池 58% 顶格），
     财务分的现金流维度被压成近二值。
  2. 象限趋势轴阈值 0.70 / 0.50 是 score_v2 时代拍的经验线；主分切到 score_v3 后
     分布整体更低，该线几乎打不到（193 只池里 high_trend 只剩 2 只）→ A/C 象限
     结构性为空，看着像「市场没有核心票」。

这两条都是「刻度/单位」问题，不是市场问题，用测试钉住。
"""

import pytest

from build_trend_fundamental_matrix import (
    DEFAULT_TREND_SCALE,
    TURNAROUND_TREND_PCT_MIN,
    TREND_THRESHOLDS,
    QuadrantThresholds,
    assign_quadrant,
    compute_pool_thresholds,
    fund_side,
    is_turnaround,
    primary_trend_score,
    trend_side,
    trend_thresholds,
)
from fetch_pool_fundamentals import _first_float, _ocf_bonus_penalty, calc_fundamental_score
from scoring_config import PRIMARY_SCORE_COL


def _fund_row(**overrides) -> dict:
    """基础财务行：任何分项都不触发「负增长/高负债」惩罚。"""
    row = {
        "revenue_yoy": 10.0,
        "netprofit_yoy": 10.0,
        "roe": 8.0,
        "grossprofit_margin": 30.0,
        "ocf_to_profit": 10.0,
        "debt_to_assets": 55.0,
    }
    row.update(overrides)
    return row


# --- bug ① 现金流分档按百分数 ---


@pytest.mark.parametrize(
    "ocf_pct,expected",
    [
        (150.0, 10.0),  # 1.5 倍净利润 → 顶格
        (100.0, 10.0),  # 边界：1.0 倍
        (80.0, 5.0),
        (50.0, 5.0),  # 边界：0.5 倍
        (20.0, 0.0),
        (0.9, 0.0),  # 旧口径会把 0.9 当成「接近 1 倍」给 +5，实际是 0.9%
        (0.0, 0.0),
    ],
)
def test_ocf_bonus_tiers_read_percent(ocf_pct, expected):
    assert _ocf_bonus_penalty(ocf_pct, None, 1e8) == expected


def test_ocf_penalty_only_when_profit_positive():
    assert _ocf_bonus_penalty(-5.0, None, 1e8) == -10.0
    assert _ocf_bonus_penalty(-5.0, 60.0, 1e8) == -15.0  # 高增长 + 现金流为负，加重
    assert _ocf_bonus_penalty(-5.0, None, -1e8) == 0.0  # 亏损期现金流为负不额外扣
    assert _ocf_bonus_penalty(None, None, 1e8) == 0.0  # 缺字段不加不减
    assert _ocf_bonus_penalty(-5.0, None, None) == 0.0


def test_calc_fundamental_score_cashflow_discriminates():
    weak = calc_fundamental_score(_fund_row(ocf_to_profit=5.0))
    strong = calc_fundamental_score(_fund_row(ocf_to_profit=150.0))
    assert strong - weak == 10.0
    # 同一分档内不该再拉差
    assert calc_fundamental_score(_fund_row(ocf_to_profit=100.0)) == pytest.approx(strong)
    assert calc_fundamental_score(_fund_row(ocf_to_profit=55.0)) == pytest.approx(
        calc_fundamental_score(_fund_row(ocf_to_profit=95.0))
    )


def test_first_float_keeps_legal_zero():
    """0 是合法值，不能被「缺失去回退」吞掉（原实现用 `a or b`）。"""
    assert _first_float(0.0, 12.0) == 0.0
    assert _first_float(None, 12.0) == 12.0
    assert _first_float(float("nan"), 12.0) == 12.0
    assert _first_float("", 3.0) == 3.0
    assert _first_float(None, None) is None


# --- bug ② 象限趋势轴阈值跟主分口径 ---


def test_trend_thresholds_follow_primary_scale():
    assert PRIMARY_SCORE_COL == DEFAULT_TREND_SCALE
    high, mid = trend_thresholds()
    assert (high, mid) == TREND_THRESHOLDS[PRIMARY_SCORE_COL]
    # 不再是 v2 时代的 0.70 / 0.50（v3 分布下几乎打不到）
    assert high < 0.70 and mid < 0.50
    assert high > mid
    # 未知口径回退主分口径
    assert trend_thresholds("score_v99") == (high, mid)
    assert trend_thresholds(DEFAULT_TREND_SCALE) == (high, mid)


def test_trend_side_uses_scale_specific_bar():
    assert trend_side(0.60) == "high_trend"
    assert trend_side(0.40) == "mid_trend"
    assert trend_side(0.30) == "low_trend"
    assert trend_side(None) == "unknown"
    # 同一分数在 v2 口径下只算中趋势（两套刻度不混用）
    assert trend_side(0.50, "score_v2") == "mid_trend"
    assert trend_side(0.50, PRIMARY_SCORE_COL) == "high_trend"


def test_quadrant_a_and_c_reachable_on_primary_scale():
    assert assign_quadrant(0.60, 85.0) == "A_core_trend_fund"
    assert assign_quadrant(0.60, 30.0) == "C_trend_strong_fund_weak"
    assert assign_quadrant(0.40, 85.0) == "D_trend_mid_fund_strong"
    assert assign_quadrant(0.30, 30.0) == "F_trend_low_fund_weak"
    # 残差桶仍然存在，不是靠 A/C 兜底
    assert assign_quadrant(0.40, 30.0) == "G_other"


def test_primary_trend_score_prefers_v3_and_keeps_zero():
    assert primary_trend_score({PRIMARY_SCORE_COL: 0.0, "score_v2": 0.9}) == (0.0, "score_v3")
    assert primary_trend_score({PRIMARY_SCORE_COL: 0.62, "score_v2": 0.10}) == (0.62, "score_v3")
    assert primary_trend_score({PRIMARY_SCORE_COL: None, "score_v2": 0.62}) == (0.62, "score_v2")
    assert primary_trend_score({"score_v2": 0.62}) == (0.62, "score_v2")
    assert primary_trend_score({}) == (None, DEFAULT_TREND_SCALE)
    assert primary_trend_score({PRIMARY_SCORE_COL: float("nan")}) == (None, DEFAULT_TREND_SCALE)


# --- bug ③ 两轴定标不同源 ⇒ A 象限格子被放大 1.7 倍（2026-09-15）---
#
# 症状：趋势轴取**长样本**分位（标称上 20%，实测切 34.7%）、业绩轴取**绝对分** 80/50
#       （实测切 19.7%）⇒ 同一个 2×2 表里的两个「高」不是一回事。
# 处置：两轴统一为**当日池内 p80 / p40** 现算，并让切点可落盘、可被验收方复用。


def test_pool_quantile_thresholds_are_the_pool_quantiles():
    import numpy as np

    rng = np.random.default_rng(7)
    trend = rng.normal(0.45, 0.08, 400)
    fund = rng.normal(60.0, 15.0, 400)
    thr = compute_pool_thresholds(trend, fund, PRIMARY_SCORE_COL, as_of="2026-09-14")

    assert thr.source == "pool_quantile"
    assert thr.n_pool == 400
    assert thr.as_of == "2026-09-14"
    assert thr.trend_high == pytest.approx(float(np.quantile(trend, 0.80)))
    assert thr.trend_mid == pytest.approx(float(np.quantile(trend, 0.40)))
    assert thr.fund_strong == pytest.approx(float(np.quantile(fund, 0.80)))
    assert thr.fund_mid == pytest.approx(float(np.quantile(fund, 0.40)))


def test_pool_quantile_bands_land_near_nominal_two_four_four():
    """连续分布下，池内分位口径应切出 ≈ 2 : 4 : 4（这是「格子可比」的前提）。"""
    import numpy as np

    rng = np.random.default_rng(11)
    trend = rng.normal(0.45, 0.08, 600)
    thr = compute_pool_thresholds(trend, rng.normal(60.0, 15.0, 600))

    sides = [trend_side(v, None, thr) for v in trend]
    n = len(sides)
    assert 0.18 <= sides.count("high_trend") / n <= 0.22
    assert 0.38 <= sides.count("mid_trend") / n <= 0.42
    assert 0.38 <= sides.count("low_trend") / n <= 0.42


def test_pool_quantile_falls_back_on_tiny_pool(capsys):
    """池太小 ⇒ 分位不稳 ⇒ 回退常量，且必须出声（不静默换尺）。"""
    thr = compute_pool_thresholds([0.5] * 5, [60.0] * 5)
    assert thr.source == "constant_fallback"
    assert (thr.trend_high, thr.trend_mid) == trend_thresholds()
    assert "池样本不足" in capsys.readouterr().out


def test_explicit_thresholds_override_constants():
    """同一分数在不同切点下分档不同 —— 切点必须显式传递，不能各持一份副本。"""
    thr = QuadrantThresholds(
        trend_high=0.30, trend_mid=0.20, fund_strong=40.0, fund_mid=30.0
    )
    assert trend_side(0.40) == "mid_trend"  # 常量口径
    assert trend_side(0.40, None, thr) == "high_trend"  # 显式切点
    assert fund_side(35.0) == "weak_fund"
    assert fund_side(35.0, thr) == "mid_fund"
    assert assign_quadrant(0.40, 35.0) == "G_other"
    assert assign_quadrant(0.40, 35.0, None, thr) == "B_trend_strong_fund_mid"


def test_thresholds_roundtrip_through_matrix_columns():
    """落进 CSV 的 thr_* 列必须能把切点**无损**还原 —— 消费方（含逐票验收器）靠它对齐。"""
    thr = QuadrantThresholds(
        trend_high=0.534341,
        trend_mid=0.389887,
        fund_strong=75.0,
        fund_mid=54.0,
        scale=PRIMARY_SCORE_COL,
        source="pool_quantile",
        n_pool=193,
        as_of="2026-09-14",
    )
    back = QuadrantThresholds.from_row(thr.to_columns())
    assert back is not None
    assert back.source == "pool_quantile"
    assert back.scale == PRIMARY_SCORE_COL
    assert back.n_pool == 193  # ⚠️ 曾因未落列而还原成 0，报告显示「n=0 数据日 —」
    assert back.as_of == "2026-09-14"
    assert (back.trend_high, back.trend_mid) == pytest.approx((0.534341, 0.389887))
    assert (back.fund_strong, back.fund_mid) == pytest.approx((75.0, 54.0))
    # 缺列 / 缺值 ⇒ None（调用方据此回退常量**并出声**）
    assert QuadrantThresholds.from_row({"thr_source": "pool_quantile"}) is None
    assert QuadrantThresholds.from_row({}) is None
    assert (
        QuadrantThresholds.from_row(
            {
                "thr_source": "pool_quantile",
                "thr_trend_high": 0.5,
                "thr_trend_mid": None,
                "thr_fund_strong": 75.0,
                "thr_fund_mid": 54.0,
            }
        )
        is None
    )


def test_turnaround_flag_semantics():
    """L 标记 = 强业绩 + 趋势中上（≥池内中位）；它不是象限，也不放宽任何门槛。"""
    assert is_turnaround("mid_trend", "strong_fund", 70.0)
    assert is_turnaround("mid_trend", "strong_fund", TURNAROUND_TREND_PCT_MIN)
    # 趋势在下半区 ⇒ 只是普通 D，不算「转机」
    assert not is_turnaround("mid_trend", "strong_fund", 45.0)
    # 已是 high_trend ⇒ 本应落在 A/B/C，不该再打 L
    assert not is_turnaround("high_trend", "strong_fund", 95.0)
    assert not is_turnaround("low_trend", "strong_fund", 30.0)
    assert not is_turnaround("mid_trend", "mid_fund", 70.0)
    # 分位缺失 ⇒ 不打标（不回退猜测）
    assert not is_turnaround("mid_trend", "strong_fund", None)
    assert not is_turnaround("mid_trend", "strong_fund", float("nan"))


def test_turnaround_does_not_widen_quadrant_a():
    """★ 关键不变量：加 L 标记**不得**改变任何一只票的象限归属。"""
    pool_high = 0.60
    thr = QuadrantThresholds(
        trend_high=0.60, trend_mid=0.40, fund_strong=80.0, fund_mid=50.0
    )
    # 一只「财务极强 + 趋势中上」的票：象限仍是 D（不是 A），但会被 L 捞出来
    assert assign_quadrant(0.50, 90.0, None, thr) == "D_trend_mid_fund_strong"
    assert is_turnaround("mid_trend", "strong_fund", 70.0)
    # 只有当趋势真的跨过 high 线时才进 A
    assert assign_quadrant(pool_high, 90.0, None, thr) == "A_core_trend_fund"
