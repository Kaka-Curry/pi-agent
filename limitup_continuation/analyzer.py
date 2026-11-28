"""单因子分层 / 多维分组统计，导出 CSV，可选绘图。"""
from __future__ import annotations

from typing import Iterable, List, Optional

import numpy as np
import pandas as pd

from .config import ResearchConfig
from .factor_engine import CORE_FACTORS


def _max_drawdown(rets: pd.Series) -> float:
    if rets.empty:
        return np.nan
    wealth = (1 + rets.fillna(0)).cumprod()
    peak = wealth.cummax()
    dd = wealth / peak - 1
    return float(dd.min())


def layer_stats(
    df: pd.DataFrame,
    factor: str,
    label_ret: str = "ret_1d_trade",
    n_bins: int = 5,
) -> pd.DataFrame:
    sub = df[[factor, label_ret, "y_excess_1d"]].dropna(subset=[factor, label_ret])
    if sub.empty or sub[factor].nunique() < 2:
        return pd.DataFrame()
    sub = sub.copy()
    if sub[factor].nunique() <= 5:
        sub["bucket"] = sub[factor].astype(str)
    else:
        try:
            sub["bucket"] = pd.qcut(sub[factor], q=n_bins, duplicates="drop")
        except ValueError:
            return pd.DataFrame()

    rows = []
    for b, g in sub.groupby("bucket", observed=True):
        r = g[label_ret]
        rows.append(
            {
                "factor": factor,
                "bucket": str(b),
                "n": len(g),
                "winrate": float((r > 0).mean()),
                "mean_ret": float(r.mean()),
                "median_ret": float(r.median()),
                "excess_winrate": float(g["y_excess_1d"].mean()) if "y_excess_1d" in g else np.nan,
                "max_dd_proxy": _max_drawdown(r.reset_index(drop=True)),
            }
        )
    return pd.DataFrame(rows)


def group_stats(df: pd.DataFrame, group_col: str, label_ret: str = "ret_1d_trade") -> pd.DataFrame:
    rows = []
    for k, g in df.groupby(group_col):
        r = g[label_ret].dropna()
        if r.empty:
            continue
        rows.append(
            {
                "group_col": group_col,
                "group": str(k),
                "n": len(r),
                "winrate": float((r > 0).mean()),
                "mean_ret": float(r.mean()),
                "median_ret": float(r.median()),
                "max_dd_proxy": _max_drawdown(r.reset_index(drop=True)),
            }
        )
    return pd.DataFrame(rows)


def combo_stats(df: pd.DataFrame, label_ret: str = "ret_1d_trade") -> pd.DataFrame:
    d = df.copy()
    d["combo"] = (
        "tech"
        + d["is_tech"].astype(int).astype(str)
        + "|ma20"
        + d["above_ma20"].fillna(0).astype(int).astype(str)
        + "|early"
        + d["early_seal"].fillna(0).astype(int).astype(str)
    )
    return group_stats(d, "combo", label_ret)


def run_analysis(df: pd.DataFrame, cfg: ResearchConfig, factors: Optional[Iterable[str]] = None) -> dict:
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    factors = list(factors or CORE_FACTORS)
    trade = df[df["fillable"] == 1].copy() if "fillable" in df.columns else df

    layer_frames = []
    for f in factors:
        if f not in trade.columns:
            continue
        st = layer_stats(trade, f)
        if not st.empty:
            layer_frames.append(st)
    layers = pd.concat(layer_frames, ignore_index=True) if layer_frames else pd.DataFrame()

    by_regime = group_stats(trade, "regime") if "regime" in trade.columns else pd.DataFrame()
    by_type = group_stats(trade, "limit_type") if "limit_type" in trade.columns else pd.DataFrame()
    by_tech = group_stats(trade, "is_tech") if "is_tech" in trade.columns else pd.DataFrame()
    by_ind = (
        group_stats(trade[trade["is_tech"] == 1], "industry")
        if "industry" in trade.columns and (trade["is_tech"] == 1).any()
        else pd.DataFrame()
    )
    combos = combo_stats(trade)

    paths = {}
    for name, frame in [
        ("factor_layers", layers),
        ("by_regime", by_regime),
        ("by_limit_type", by_type),
        ("by_tech", by_tech),
        ("by_tech_industry", by_ind),
        ("combos", combos),
    ]:
        if frame is not None and not frame.empty:
            p = cfg.out_dir / f"{name}.csv"
            frame.to_csv(p, index=False)
            paths[name] = str(p)

    try:
        plot_factor_boxes(trade, cfg, factors[:6])
    except Exception as e:
        paths["plot_error"] = str(e)

    return {"paths": paths, "n_trade": len(trade), "n_all": len(df)}


def plot_factor_boxes(df: pd.DataFrame, cfg: ResearchConfig, factors: List[str]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cfg.plots_dir.mkdir(parents=True, exist_ok=True)
    for f in factors:
        if f not in df.columns:
            continue
        sub = df[[f, "ret_1d_trade"]].dropna()
        if len(sub) < 30:
            continue
        try:
            sub = sub.copy()
            sub["bucket"] = pd.qcut(sub[f], 5, duplicates="drop")
        except ValueError:
            continue
        fig, axes = plt.subplots(1, 2, figsize=(10, 4))
        sub[f].hist(ax=axes[0], bins=30, color="#4C78A8")
        axes[0].set_title(f"{f} distribution")
        axes[0].set_xlabel(f)
        data = [g["ret_1d_trade"].values for _, g in sub.groupby("bucket", observed=True)]
        axes[1].boxplot(data, showfliers=False)
        axes[1].set_title(f"{f} vs next-day ret")
        axes[1].set_xlabel("quantile bucket")
        axes[1].set_ylabel("ret_1d_trade")
        fig.tight_layout()
        fig.savefig(cfg.plots_dir / f"box_{f}.png", dpi=120)
        plt.close(fig)
