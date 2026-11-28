# -*- coding: utf-8 -*-
"""LambdaRank（排序学习） vs 回归 的 OOS IC 对比。

选股本质是排序。当前模型用 LGBMRegressor 回归 y_rank（连续分位数），
本实验改用 LGBMRanker(objective='lambdarank')，把 y_rank 量化成 0~4 档相关性，
按日分组（每日截面=一个 query），直接优化排序指标。

数据：47 特征（含日内因子），134 天窗口，train/test 切分 + 2折滚动。
"""
from __future__ import annotations

import warnings
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd
from lightgbm import LGBMRanker, LGBMRegressor

from feedback.ml_rank_model import (
    LABEL_HORIZON, attach_forward_label, available_feature_cols,
    load_factor_panel, prepare_feature_matrix,
)

REGRESSOR_PARAMS = dict(
    n_estimators=280, learning_rate=0.05, num_leaves=31, min_child_samples=40,
    subsample=0.85, colsample_bytree=0.85, reg_lambda=1.0,
    random_state=42, n_jobs=-1, verbosity=-1,
)
RANKER_PARAMS = dict(
    objective="lambdarank", n_estimators=280, learning_rate=0.05,
    num_leaves=31, min_child_samples=40, subsample=0.85, colsample_bytree=0.85,
    reg_lambda=1.0, random_state=42, n_jobs=-1, verbosity=-1,
    label_gain=[0, 1, 2, 3, 4],
)


def build_panel() -> pd.DataFrame:
    panel = load_factor_panel()
    # 只保留有日内因子的日期
    panel = panel[panel["trade_date"] >= "2026-03-03"]
    return panel.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)


def oos_ic(pred: pd.Series, y: pd.Series, dates: pd.Series) -> float:
    ics = []
    for _, idx in pd.DataFrame({"p": pred, "y": y, "d": dates}).groupby("d").groups.items():
        sub = pd.DataFrame({"p": pred.loc[idx], "y": y.loc[idx]}).dropna()
        if len(sub) >= 30 and sub["p"].nunique() >= 3:
            ics.append(sub["p"].corr(sub["y"], method="spearman"))
    ics = pd.Series(ics)
    return ics.mean() if len(ics) else np.nan


def run_fold(train, test, feats):
    tr = prepare_feature_matrix(train, feats)
    te = prepare_feature_matrix(test, feats)
    tr = attach_forward_label(tr, LABEL_HORIZON).dropna(subset=["y_rank"])
    te = attach_forward_label(te, LABEL_HORIZON).dropna(subset=["y_rank"])
    # 量化标签 0~4 档（每日截面内）
    tr["grade"] = (tr["y_rank"] * 5).astype(int).clip(0, 4)
    te["grade"] = (te["y_rank"] * 5).astype(int).clip(0, 4)

    # 基线：回归
    reg = LGBMRegressor(**REGRESSOR_PARAMS)
    reg.fit(tr[feats], tr["y_rank"])
    reg_ic = oos_ic(pd.Series(reg.predict(te[feats]), index=te.index), te["y_rank"], te["trade_date"])

    # 新：LambdaRank（按日分组）
    tr_sorted = tr.sort_values("trade_date")
    group = tr_sorted.groupby("trade_date").size().values
    ranker = LGBMRanker(**RANKER_PARAMS)
    ranker.fit(tr_sorted[feats], tr_sorted["grade"], group=group)
    rank_ic = oos_ic(pd.Series(ranker.predict(te[feats]), index=te.index), te["y_rank"], te["trade_date"])

    return reg_ic, rank_ic


def main() -> None:
    panel = build_panel()
    feats = available_feature_cols(panel)
    dates = sorted(panel["trade_date"].unique())
    n = len(dates)
    print(f"面板: {panel['ts_code'].nunique()} 只 × {n} 日, {len(feats)} 特征")

    print(f"\n{'='*56}")
    print("回归 vs LambdaRank（单折 + 2折滚动）")
    print(f"{'='*56}")
    rows = []
    for fold, (tr_lo, tr_hi, te_lo, te_hi) in enumerate([
        (0, 100, 105, n),          # 折1: 前100天训, 后~29天测
        (20, 120, 125, n),         # 折2: 滚动
    ]):
        trd = set(dates[tr_lo:tr_hi]); ted = set(dates[te_lo:te_hi])
        train = panel[panel.trade_date.isin(trd)]
        test = panel[panel.trade_date.isin(ted)]
        if len(test) < 500:
            continue
        reg_ic, rank_ic = run_fold(train, test, feats)
        rows.append({"fold": fold, "reg": reg_ic, "rank": rank_ic})
        print(f"  折{fold}: 回归 IC={reg_ic:+.4f}   LambdaRank IC={rank_ic:+.4f}  "
              f"(Δ {rank_ic-reg_ic:+.4f})")

    df = pd.DataFrame(rows)
    print(f"\n均值: 回归 {df['reg'].mean():+.4f}  vs  LambdaRank {df['rank'].mean():+.4f}  "
          f"(Δ {df['rank'].mean()-df['reg'].mean():+.4f})")


if __name__ == "__main__":
    main()
