# -*- coding: utf-8 -*-
"""口径回归：PE/PB 估值层的 (a) 综合分位评级、(b) 代码→中文名、(c) NaN 回退。

2026-09-29 修的两处可见缺陷：
  1. 低估/高估两表只有代码、没有中文名 → 复盘里要回查代码；且「持仓基本面+估值综合」
     表的池外持仓名显示成字符串 `nan`（fund_df.name 缺失），而非 `—`。
  2. 评级回退用 `A or B`：pandas 的 NaN 是**真值**，故 pe_ttm_pct=NaN 时不会回退到
     pe_pct，而是直接判成无分位「—」。
     （实测 300149.SZ：pe_ttm 缺失、pe_pct=88.05、pb_pct=19.79 → 应判「合理」）

用测试钉住：评级口径 = (PE_TTM池内分位 + PB池内分位)/2 的 20/40/60/80 分档，
不是只看 PE。
"""

import pandas as pd

from fundamental_floor import (
    _first_pct,
    _name_map,
    calc_valuation_percentiles,
    format_valuation_section,
)


def test_valuation_freshness_parses_int_trade_date():
    """整数 trade_date 不得被 pd.to_datetime 当成纳秒。

    2026-09-29 实际踩到：`pd.to_datetime(20260929)` → 1970-01-01，
    新鲜度判据永远为「落后」→ 每次跑都重抓 195 次 API。
    """
    from fundamental_floor import _norm_ymd, valuation_cache_is_fresh

    assert _norm_ymd(20260929) == "20260929"
    assert _norm_ymd("2026-09-29") == "20260929"
    assert _norm_ymd(None) is None
    assert _norm_ymd(float("nan")) is None

    df = pd.DataFrame([{"trade_date": 20260929}, {"trade_date": 20260928}])
    assert valuation_cache_is_fresh(df, "20260929") is True
    assert valuation_cache_is_fresh(df, "20260930") is False
    assert valuation_cache_is_fresh(pd.DataFrame(), "20260929") is False


def test_first_pct_skips_nan_but_keeps_zero():
    assert _first_pct(float("nan"), 88.05) == 88.05
    assert _first_pct(None, None) is None
    assert _first_pct(0.0, 50.0) == 0.0  # 0.0 是合法分位，不得被跳过


def _val_df() -> pd.DataFrame:
    """6 行 × 构造分位（calc_valuation_percentiles 需 >3 个有效值才排分位）。"""
    rows = []
    for i, (pe, pb) in enumerate([(10.0, 1.0), (20.0, 2.0), (30.0, 3.0), (40.0, 4.0), (50.0, 5.0)]):
        rows.append(
            {
                "ts_code": f"60000{i + 1}.SH",
                "pe": pe,
                "pe_ttm": pe,
                "pb": pb,
                "total_mv": 1_000_000.0 * (i + 1),
            }
        )
    # pe_ttm 缺失（NaN）但 pe 有值：必须回退 PE 分位，而不是判成「—」
    rows.append(
        {"ts_code": "600090.SH", "pe": 90.0, "pe_ttm": float("nan"), "pb": 9.0, "total_mv": 9_000_000.0}
    )
    return pd.DataFrame(rows)


def test_grade_falls_back_when_pe_ttm_is_nan():
    df = calc_valuation_percentiles(_val_df())
    g = dict(zip(df["ts_code"], df["valuation_grade"]))
    assert g["600090.SH"] != "—", "pe_ttm=NaN 时应回退 pe 分位，不得判成无分位"
    assert g["600090.SH"] == "高估"  # pe_pct 83.3 + pb_pct 83.3 → avg 83.3
    assert g["600001.SH"] == "低估"  # pe_ttm_pct 0 + pb_pct 0 → avg 0
    assert g["600005.SH"] == "偏高"  # pe_ttm_pct 80 + pb_pct 66.7 → avg 73.3


def test_name_map_resolves_and_ignores_nan_string():
    fund = pd.DataFrame([{"ts_code": "600001.SH", "name": "nan"}])
    names = _name_map(fund, include_holdings=False)
    # 'nan' 字符串不得当名字写入
    assert names.get("600001.SH") != "nan"


def test_valuation_section_has_name_column():
    fund = pd.DataFrame(
        [
            {
                "ts_code": "600001.SH",
                "name": "甲股",
                "fundamental_score": 70,
                "quality_tier": "良好",
                "HOLD_CORE": True,
            }
        ]
    )
    md = format_valuation_section(calc_valuation_percentiles(_val_df()), fund)
    low_start = md.index("### 估值偏低")
    assert "名称" in md[low_start:].splitlines()[2], "低估表必须含中文名称列"
    high_start = md.index("### 估值偏高")
    assert "名称" in md[high_start:].splitlines()[2], "高估表必须含中文名称列"

