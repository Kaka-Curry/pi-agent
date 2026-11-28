# -*- coding: utf-8 -*-
"""
v2 参数敏感性（独立脚本，不改主链路 / 不改 v1）。
测试：短期回踩区间宽度、波动惩罚分位阈值。
回测口径与 backtest_demo.py 一致（Top5 / 5日调仓 / score_v2）。
"""

from __future__ import annotations

import os
from copy import deepcopy

import numpy as np
import pandas as pd

from backtest_engine import (
    compute_avg_turnover,
    run_topn_equal_weight_backtest,
    summarize_nav_metrics,
)
from scoring import (
    V2_REQUIRED_FACTORS,
    calc_ram_60,
    mark_factor_eligibility_v2,
    pct_rank,
)
from scoring_config import (
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_SCORE_COL,
    V2_ALT_PRODUCTION_LEGACY,
    V2_DEFAULT_PULLBACK_BANDS,
    V2_LEGACY_PRODUCTION_PULLBACK_BANDS,
    V2_VOL_PENALTY_QUANTILE_HI,
    V2_VOL_PENALTY_QUANTILE_MID,
    build_v2_pullback_bands,
)

INPUT_PATH = "./data/input_data_with_factors.csv"
OUTPUT_PATH = "./output/backtest_v2_param_sensitivity.csv"

TOP_N = 5
REBALANCE_FREQ = 5

# 主链路已定稿默认（与 scoring.py 一致）
V2_DEFAULT_VOL_MID = V2_VOL_PENALTY_QUANTILE_MID
V2_DEFAULT_VOL_HI = V2_VOL_PENALTY_QUANTILE_HI

# 网格：对称回踩舒适区半宽 h -> [-h, h] 得 1.0；外侧简化为两档
PULLBACK_HALF_WIDTHS = [0.02, 0.03, 0.05]
VOL_PENALTY_QUANTILES = [(0.90, 0.99), (0.95, 0.99), (0.99, 0.999)]

pullback_bands_for_half_width = build_v2_pullback_bands


def calc_pullback_score_with_bands(bias: pd.Series, bands: list) -> pd.Series:
    out = pd.Series(np.nan, index=bias.index, dtype=float)
    if bias.empty:
        return out
    b = bias.astype(float)
    for (lo, hi), score in bands:
        mask = b.notna() & (b >= lo) & (b < hi)
        out.loc[mask] = score
    out.loc[b.notna() & (b >= 0.25)] = 0.0
    out.loc[b.notna() & (b < -0.05)] = 0.0
    return out


def calc_vol_factor_with_quantiles(vol_rank_mix: pd.Series, q_mid: float, q_hi: float) -> pd.Series:
    v = vol_rank_mix.astype(float)
    factor = np.where(v <= q_mid, v, np.where(v <= q_hi, v * 0.5, v * 0.2))
    return pd.Series(factor, index=vol_rank_mix.index, dtype=float)


def build_score_v2_param(sub: pd.DataFrame, bands: list, q_mid: float, q_hi: float) -> pd.DataFrame:
    out = sub.copy()
    out["score_pullback_20"] = calc_pullback_score_with_bands(out["bias_ma20"], bands)
    out["score_trend_60"] = pct_rank(out["ret_60d"])
    out["rank_vol_20"] = pct_rank(out["vol_20d"])
    out["rank_vol_60"] = pct_rank(out["vol_60d"])
    out["vol_rank_mix"] = (out["rank_vol_20"] + out["rank_vol_60"]) / 2
    out["vol_factor"] = calc_vol_factor_with_quantiles(out["vol_rank_mix"], q_mid, q_hi)
    out["score_ram_60"] = pct_rank(out["ram_60"]).fillna(0.0)
    out["score_v2"] = (
        0.40 * out["score_trend_60"]
        + 0.30 * out["score_pullback_20"]
        + 0.20 * out["vol_factor"]
        + 0.10 * out["score_ram_60"]
    )
    out["rank_today_v2"] = out["score_v2"].rank(method="first", ascending=False)
    return out


def apply_score_v2_param(df: pd.DataFrame, bands: list, q_mid: float, q_hi: float) -> pd.DataFrame:
    out = mark_factor_eligibility_v2(df)
    eligible = out["score_eligible_new"]
    v2_cols = [
        "score_pullback_20",
        "score_trend_60",
        "rank_vol_20",
        "rank_vol_60",
        "vol_rank_mix",
        "vol_factor",
        "score_ram_60",
        "score_v2",
        "rank_today_v2",
    ]
    for col in v2_cols:
        out[col] = pd.NA
    if not eligible.any():
        return out
    sub = build_score_v2_param(out.loc[eligible], bands, q_mid, q_hi)
    for col in v2_cols:
        out.loc[eligible, col] = sub[col].values
    for col in ["score_v2", "rank_today_v2"]:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    return out


def score_panel_v2_param(df: pd.DataFrame, bands: list, q_mid: float, q_hi: float) -> pd.DataFrame:
    parts = []
    for trade_date, group in df.groupby("trade_date", sort=True):
        scored = apply_score_v2_param(group, bands, q_mid, q_hi)
        scored["trade_date"] = trade_date
        parts.append(scored)
    return pd.concat(parts, ignore_index=True) if parts else df.copy()


def prepare_base_panel(path: str) -> pd.DataFrame:
    base = pd.read_csv(path, parse_dates=["trade_date"])
    base = base.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)
    base["daily_ret"] = base.groupby("ts_code")["close"].pct_change()
    missing = [c for c in V2_REQUIRED_FACTORS if c not in base.columns]
    if missing:
        raise ValueError(f"缺少 v2 因子列: {missing}")
    return base


def format_pullback_value(h: float | None, bands: list | None) -> str:
    if h is not None:
        return f"[-{h:.2f},{h:.2f}]"
    return "v2_default"


def run_one_combo(
    base_df: pd.DataFrame,
    *,
    pullback_half_width: float | None,
    pullback_bands: list,
    vol_mid: float,
    vol_hi: float,
) -> dict:
    df_scored = score_panel_v2_param(base_df, pullback_bands, vol_mid, vol_hi)
    nav, hold = run_topn_equal_weight_backtest(
        df_scored,
        score_col=PRIMARY_SCORE_COL,
        eligible_col=PRIMARY_ELIGIBLE_COL,
        top_n=TOP_N,
        rebalance_freq=REBALANCE_FREQ,
    )
    m = summarize_nav_metrics(nav, version="v2")
    m["avg_turnover"] = compute_avg_turnover(hold, TOP_N)
    return m


def main() -> None:
    print("backtest_v2_param_sensitivity — v2 参数网格（与 backtest_demo 同口径）")
    if not os.path.exists(INPUT_PATH):
        raise FileNotFoundError(INPUT_PATH)

    base_df = prepare_base_panel(INPUT_PATH)
    rows: list[dict] = []

    # 已定稿 v2 默认（与主链路 scoring.py 一致，1 组）
    prod_row = run_one_combo(
        base_df,
        pullback_half_width=None,
        pullback_bands=V2_DEFAULT_PULLBACK_BANDS,
        vol_mid=V2_DEFAULT_VOL_MID,
        vol_hi=V2_DEFAULT_VOL_HI,
    )
    rows.append(
        {
            "param_name_1": "pullback_band",
            "param_value_1": "[-0.02,0.02]",
            "param_name_2": "vol_penalty_quantile_mid",
            "param_value_2": V2_DEFAULT_VOL_MID,
            "vol_penalty_quantile_hi": V2_DEFAULT_VOL_HI,
            "total_return": prod_row["total_return"],
            "annual_return": prod_row["annual_return"],
            "max_drawdown": prod_row["max_drawdown"],
            "annual_vol": prod_row["annual_volatility"],
            "sharpe": prod_row["sharpe"],
            "avg_turnover": prod_row["avg_turnover"],
        }
    )

    for h in PULLBACK_HALF_WIDTHS:
        bands = pullback_bands_for_half_width(h)
        for vol_mid, vol_hi in VOL_PENALTY_QUANTILES:
            m = run_one_combo(
                base_df,
                pullback_half_width=h,
                pullback_bands=bands,
                vol_mid=vol_mid,
                vol_hi=vol_hi,
            )
            rows.append(
                {
                    "param_name_1": "pullback_band",
                    "param_value_1": format_pullback_value(h, bands),
                    "param_name_2": "vol_penalty_quantile_mid",
                    "param_value_2": vol_mid,
                    "vol_penalty_quantile_hi": vol_hi,
                    "total_return": m["total_return"],
                    "annual_return": m["annual_return"],
                    "max_drawdown": m["max_drawdown"],
                    "annual_vol": m["annual_volatility"],
                    "sharpe": m["sharpe"],
                    "avg_turnover": m["avg_turnover"],
                }
            )

    out = pd.DataFrame(rows)
    os.makedirs(os.path.dirname(OUTPUT_PATH) or ".", exist_ok=True)
    out.to_csv(OUTPUT_PATH, index=False)
    print(f"已写入: {OUTPUT_PATH} ({len(out)} 组)")

    ranked = out.sort_values("sharpe", ascending=False, na_position="last")
    best = ranked.head(3)
    parts = []
    for _, r in best.iterrows():
        parts.append(
            f"pullback={r['param_value_1']}, vol_mid={r['param_value_2']}, "
            f"Sharpe={r['sharpe']:.2f}, ann={r['annual_return']:.1%}, MDD={r['max_drawdown']:.1%}"
        )
    print("结论(Sharpe Top3): " + " | ".join(parts))


if __name__ == "__main__":
    main()
