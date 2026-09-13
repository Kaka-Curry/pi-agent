# -*- coding: utf-8 -*-
"""
专家团队回测验证
===============
在input_data滚动窗口上重建4个专家的评分，验证共识加权分对未来收益的预测能力。

方法：
  1. 每20个交易日选一个快照日
  2. 用过去60/20日窗口计算各专家评分
  3. 按共识加权分分组
  4. 看未来5/10/20日的各组收益差异

测试指标：
  - 高共识组vs低共识组的收益差（越高越好）
  - 高共识组胜率（越高越好）
  - 信息系数（IC）：共识加权分与未来收益的秩相关
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
INPUT_CSV = ROOT / "data" / "input_data.csv"


def load_ohlc() -> pd.DataFrame:
    df = pd.read_csv(INPUT_CSV)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df.sort_values(["ts_code", "trade_date"], inplace=True)
    return df


def compute_trend_score(df_slice: pd.DataFrame, ret_60d_ser: pd.Series) -> pd.Series:
    """🦅 趋势猎手简化评分"""
    rank_trend = df_slice.groupby("trade_date")["score_trend_60"].rank(pct=True)
    rank_ret60 = ret_60d_ser.groupby("trade_date").rank(pct=True)
    raw = rank_trend * 0.40 + rank_ret60 * 0.30 + 0.30 * 0.5  # rank_today_v2 近似
    return raw / raw.max()


def compute_pullback_score(df_slice: pd.DataFrame) -> pd.Series:
    """🐆 回踩猎手简化评分"""
    score_pb = df_slice["score_pullback_20"].fillna(0.5)
    bias20 = df_slice["bias_ma20"].fillna(0)
    bias60 = df_slice["bias_ma60"].fillna(0)
    ma20_bias_score = (bias20 < 0).astype(float) * (-bias20)
    ma60_bull = (bias60 > 0).astype(float)
    pb_rank = score_pb.groupby(df_slice["trade_date"]).rank(pct=True)
    bias20_rank = ma20_bias_score.groupby(df_slice["trade_date"]).rank(pct=True)
    raw = pb_rank * 0.40 + bias20_rank * 0.25 + ma60_bull * 0.20 + 0.15 * 0.5
    return raw / raw.max()


def compute_volume_score(df_slice: pd.DataFrame) -> pd.Series:
    """📊 量价分析师简化评分"""
    vol_factor = df_slice["vol_factor"].fillna(0.5)
    vol_health = (1 - vol_factor).groupby(df_slice["trade_date"]).rank(pct=True)
    trend_vol = df_slice["score_trend_vol"].fillna(0.5).groupby(df_slice["trade_date"]).rank(pct=True)
    score_vol = df_slice["score_volatility"].fillna(0.5).groupby(df_slice["trade_date"]).rank(pct=True)
    raw = vol_health * 0.35 + trend_vol * 0.30 + score_vol * 0.20 + 0.15 * 0.5
    return raw / raw.max()


def compute_cta_score(df_slice: pd.DataFrame) -> pd.Series:
    """🤖 CTA策略师简化评分"""
    cta_norm = df_slice["score_cta_norm"].fillna(0.5).groupby(df_slice["trade_date"]).rank(pct=True)
    sharpe = df_slice["cta_sharpe"].fillna(0).clip(0).groupby(df_slice["trade_date"]).rank(pct=True)
    core = df_slice["score_v2_core"].fillna(0.5).groupby(df_slice["trade_date"]).rank(pct=True)
    raw = cta_norm * 0.35 + sharpe * 0.25 + core * 0.25 + 0.15 * 0.5
    return raw / raw.max()


def compute_expert_features(df_date: pd.DataFrame, window: int = 60) -> pd.DataFrame:
    """
    对单个日期的截面数据计算4个专家评分。
    df_date: 该日期的所有股票数据，必须含 score_* 系列指标
    """
    df = df_date.copy()
    # 只处理有评分条件的股票
    if "score_eligible_new" in df.columns:
        df = df[df["score_eligible_new"] == True].copy()

    n = len(df)
    if n < 5:
        return df

    # 模拟 rank_today_v2 — 没有真实值，用score_v2近似
    df["_mock_rank"] = df["score_v2"].rank(pct=True)
    df["_mock_ret_60d"] = df["ret_60d"].fillna(0)

    # 4位专家
    df["E_trend"] = compute_trend_score(df, df["_mock_ret_60d"])
    df["E_pullback"] = compute_pullback_score(df)
    df["E_volume"] = compute_volume_score(df)
    df["E_cta"] = compute_cta_score(df)

    # 共识加权分 (简化版，无信号阈值处理)
    df["consensus_weighted"] = (df["E_trend"] * 0.25 + df["E_pullback"] * 0.25
                                + df["E_volume"] * 0.25 + df["E_cta"] * 0.25)
    df["E_divergence"] = df[["E_trend", "E_pullback", "E_volume", "E_cta"]].std(axis=1)

    return df


def compute_future_returns(
    pivot_close: pd.DataFrame,
    all_dates: list,
    date_idx: int,
    codes: list,
    fwd_days: int,
) -> pd.Series:
    """计算一组股票未来fwd_days日的收益率"""
    if date_idx + fwd_days >= len(all_dates):
        return pd.Series(index=codes, dtype=float)
    fwd_date = all_dates[date_idx + fwd_days]
    today = all_dates[date_idx]
    today_prices = pivot_close.loc[today, codes] if today in pivot_close.index else pd.Series(index=codes, dtype=float)
    fwd_prices = pivot_close.loc[fwd_date, codes] if fwd_date in pivot_close.index else pd.Series(index=codes, dtype=float)
    valid = [c for c in codes if c in today_prices.index and c in fwd_prices.index
             and pd.notna(today_prices[c]) and pd.notna(fwd_prices[c]) and today_prices[c] > 0]
    if not valid:
        return pd.Series(index=codes, dtype=float)
    returns = (fwd_prices[valid] / today_prices[valid] - 1)
    return returns


def run_backtest(step: int = 20, fwd_days_list: list | None = None) -> pd.DataFrame:
    """
    滚动回测入口。
    
    Parameters
    ----------
    step : int
        每隔多少交易日取一个截面做回测（默认20=约1个月）
    fwd_days_list : list
        未来多少日看收益，默认 [5, 10, 20]
    """
    if fwd_days_list is None:
        fwd_days_list = [5, 10, 20]

    df_ohlc = load_ohlc()
    
    # 确认有评分指标存在
    required_cols = ["score_trend_60", "score_pullback_20", "score_cta_norm",
                     "vol_factor", "score_v2_core", "score_volatility", "score_trend_vol",
                     "bias_ma20", "bias_ma60", "cta_sharpe", "ret_60d", "score_v2",
                     "score_eligible_new", "name"]
    missing = [c for c in required_cols if c not in df_ohlc.columns]
    if missing:
        print(f"⚠️ 缺少列: {missing}")
        print("score_* 列可能只在 output/signal_demo_all.csv 中。需要先合并数据。")
        return pd.DataFrame()

    all_dates = sorted(df_ohlc["trade_date"].unique())
    print(f"数据: {len(all_dates)} 个交易日, {df_ohlc['ts_code'].nunique()} 只股票")

    # 建立价格矩阵
    pivot_close = df_ohlc.pivot_table(index="trade_date", columns="ts_code", values="close")

    # 取回测日期 (跳过前面的训练期)
    min_date = pd.Timestamp("2025-01-01")
    test_date_indices = [
        i for i, d in enumerate(all_dates)
        if d >= min_date and (all_dates.index(d) % step == 0)
    ]
    
    print(f"回测截面数: {len(test_date_indices)}")
    print(f"  起始: {all_dates[test_date_indices[0]].date()}")
    print(f"  结束: {all_dates[test_date_indices[-1]].date()}")

    all_results = []
    ic_results = []

    for batch_idx, date_idx in enumerate(test_date_indices):
        date = all_dates[date_idx]
        if batch_idx % 5 == 0:
            print(f"  截面 {batch_idx+1}/{len(test_date_indices)}: {date.date()}")

        # 取该日截面
        df_date = df_ohlc[df_ohlc["trade_date"] == date].copy()
        if df_date.empty:
            continue

        # 计算专家评分
        df_exp = compute_expert_features(df_date)
        if df_exp.empty or len(df_exp) < 10:
            continue

        codes = df_exp["ts_code"].tolist()
        weights = df_exp["consensus_weighted"].values

        # 按共识加权分等分5组
        try:
            df_exp["group"] = pd.qcut(weights, q=5, labels=["G1", "G2", "G3", "G4", "G5"],
                                       duplicates="drop")
        except ValueError:
            continue

        # 计算每个组的未来收益
        for fwd in fwd_days_list:
            future_rets = compute_future_returns(pivot_close, all_dates, date_idx, codes, fwd)
            if future_rets.empty:
                continue
            for g in ["G5", "G4", "G3", "G2", "G1"]:
                sub = df_exp[df_exp["group"] == g]
                g_codes = sub["ts_code"].tolist()
                g_rets = future_rets.reindex(g_codes).dropna()
                if len(g_rets) >= 3:
                    all_results.append({
                        "date": date,
                        "fwd_days": fwd,
                        "group": g,
                        "n": len(g_rets),
                        "mean_ret": g_rets.mean(),
                        "win_rate": (g_rets > 0).mean(),
                        "median_ret": g_rets.median(),
                        "std_ret": g_rets.std(),
                    })

            # 信息系数：共识加权分与未来收益的秩相关
            common_codes = [c for c in codes if c in future_rets.index]
            if len(common_codes) >= 10:
                w = [df_exp[df_exp["ts_code"] == c]["consensus_weighted"].iloc[0] for c in common_codes]
                r = [future_rets[c] for c in common_codes]
                from scipy.stats import spearmanr
                ic, ic_p = spearmanr(w, r)
                ic_results.append({
                    "date": date,
                    "fwd_days": fwd,
                    "ic": ic,
                    "ic_pval": ic_p,
                    "n": len(common_codes),
                })

    df_results = pd.DataFrame(all_results)
    df_ic = pd.DataFrame(ic_results)

    return df_results, df_ic


def print_summary(df_results: pd.DataFrame, df_ic: pd.DataFrame) -> None:
    """打印回测摘要"""
    print("\n" + "=" * 80)
    print("📊 回测结果摘要")
    print("=" * 80)

    for fwd in sorted(df_results["fwd_days"].unique()):
        sub = df_results[df_results["fwd_days"] == fwd]
        print(f"\n--- 未来 {fwd} 日 ---")
        print(f"{'组别':<6} {'次数':>5} {'平均收益':>10} {'胜率':>8} {'中位数收益':>10} {'标准差':>8}")
        print("-" * 50)
        for g in ["G5", "G4", "G3", "G2", "G1"]:
            gsub = sub[sub["group"] == g]
            if len(gsub) > 0:
                print(f"{g:<6} {len(gsub):>5} {gsub['mean_ret'].mean():>9.2%} "
                      f"{gsub['win_rate'].mean():>7.1%} "
                      f"{gsub['median_ret'].mean():>9.2%} "
                      f"{gsub['std_ret'].mean():>7.2f}")

        # G5 - G1 spread
        g5 = sub[sub["group"] == "G5"]["mean_ret"]
        g1 = sub[sub["group"] == "G1"]["mean_ret"]
        if len(g5) > 0 and len(g1) > 0:
            spread = g5.mean() - g1.mean()
            print(f"\n  G5-G1 平均回报差: {spread:+.2%}")
            # t-test
            from scipy.stats import ttest_ind
            t, p = ttest_ind(g5, g1, equal_var=False)
            print(f"  t检验: t={t:.3f}, p={p:.4f} {'✅ 显著' if p < 0.10 else '⚠️ 不显著'}")

    # IC
    if len(df_ic) > 0:
        print(f"\n--- 信息系数 (IC) ---")
        print(f"{'未来日':<8} {'平均IC':>8} {'IC标准差':>10} {'IC>0比例':>10} {'平均p值':>10}")
        print("-" * 50)
        for fwd in sorted(df_ic["fwd_days"].unique()):
            ic_sub = df_ic[df_ic["fwd_days"] == fwd]
            if len(ic_sub) > 0:
                ic_mean = ic_sub["ic"].mean()
                ic_std = ic_sub["ic"].std()
                ic_pos = (ic_sub["ic"] > 0).mean()
                p_mean = ic_sub["ic_pval"].mean()
                print(f"{fwd}日       {ic_mean:>+.3f}      {ic_std:.3f}        {ic_pos:.0%}         {p_mean:.3f}")


def main():
    print("🧪 专家团队回测验证\n")
    df_results, df_ic = run_backtest(step=20, fwd_days_list=[5, 10, 20])
    if not df_results.empty:
        print_summary(df_results, df_ic)
        # 保存结果
        out_dir = ROOT / "output"
        out_dir.mkdir(parents=True, exist_ok=True)
        df_results.to_csv(out_dir / "expert_backtest_rolling.csv", index=False, encoding="utf-8-sig")
        if not df_ic.empty:
            df_ic.to_csv(out_dir / "expert_backtest_ic.csv", index=False, encoding="utf-8-sig")
        print(f"\n   📊 结果已保存至: {out_dir}")
    else:
        print("❌ 回测失败：评分指标缺失。尝试从 signal_demo_all.csv 中加载指标合并…")


if __name__ == "__main__":
    main()
