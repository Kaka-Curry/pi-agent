# -*- coding: utf-8 -*-
"""tail_ret 等日内因子加入 LightGBM 的增量测试（短窗口 train/test）。

数据限制：15min 只有 134 天，无法跑完整 walk-forward。用前 100 天训练、后 ~29 天样本外，
对比「基线 44 特征」vs「+tail_ret / +3 日内因子」的 OOS IC。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from feedback.ml_rank_model import (
    LABEL_HORIZON, SCORE_ML_COL,
    attach_forward_label, available_feature_cols, fit_model,
    load_factor_panel, predict_scores, prepare_feature_matrix,
)

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "minute_db" / "pool_min15.sqlite"

INTRA_FACTORS = ["tail_ret", "tail_vol_share", "pm_ret"]


def intraday_factors() -> pd.DataFrame:
    con = sqlite3.connect(str(DB))
    m15 = pd.read_sql_query(
        "SELECT ts_code, trade_time, trade_date, open, high, low, close, vol, amount FROM bars_min",
        con)
    con.close()
    m15["trade_time"] = pd.to_datetime(m15["trade_time"])
    m15["hhmm"] = m15["trade_time"].dt.hour * 100 + m15["trade_time"].dt.minute
    rows = []
    for (code, date), g in m15.sort_values("trade_time").groupby(["ts_code", "trade_date"]):
        g = g.sort_values("trade_time")
        tot = g["vol"].sum()
        tail = g[g["hhmm"] >= 1430]
        pm = g[g["hhmm"] > 1130]
        rows.append({
            "ts_code": code,
            "trade_date": pd.to_datetime(date),
            "tail_ret": tail["close"].iloc[-1] / tail["open"].iloc[0] - 1 if not tail.empty else np.nan,
            "tail_vol_share": tail["vol"].sum() / tot if tot else np.nan,
            "pm_ret": pm["close"].iloc[-1] / pm["open"].iloc[0] - 1 if not pm.empty else np.nan,
        })
    return pd.DataFrame(rows)


def oos_ic(pred: pd.Series, y_rank: pd.Series) -> float:
    m = pd.DataFrame({"p": pred, "y": y_rank}).dropna()
    return m["p"].corr(m["y"], method="spearman") if len(m) > 30 else np.nan


def main() -> None:
    panel = load_factor_panel()
    intra = intraday_factors()
    # 只保留日内数据覆盖的日期范围（2026-03-03 ~ 09-11）
    d0, d1 = intra["trade_date"].min(), intra["trade_date"].max()
    panel = panel.merge(intra, on=["ts_code", "trade_date"], how="inner")
    panel = panel[panel["trade_date"].between(d0, d1)]
    panel = panel.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    print(f"日内面板: {panel['ts_code'].nunique()} 只 × {panel['trade_date'].nunique()} 日 "
          f"({d0} ~ {d1})")

    base_feats = [c for c in available_feature_cols(panel) if c not in INTRA_FACTORS]
    dates = sorted(panel["trade_date"].unique())
    split = 100
    train_dates = set(dates[:split])
    test_dates = set(dates[split + LABEL_HORIZON:])  # 禁运
    train = panel[panel["trade_date"].isin(train_dates)]
    test = panel[panel["trade_date"].isin(test_dates)]
    print(f"训练 {train['trade_date'].nunique()} 天 ({len(train)} 行), "
          f"测试 {test['trade_date'].nunique()} 天 ({len(test)} 行)")

    results = {}
    for name, feats in [
        ("基线(44特征)", base_feats),
        ("+tail_ret", base_feats + ["tail_ret"]),
        ("+3日内因子", base_feats + INTRA_FACTORS),
    ]:
        tr = prepare_feature_matrix(train, feats)
        te = prepare_feature_matrix(test, feats)
        tr = attach_forward_label(tr, LABEL_HORIZON).dropna(subset=["y_rank"])
        te = attach_forward_label(te, LABEL_HORIZON).dropna(subset=["y_rank"])
        bundle = fit_model(tr, feats, backend="lightgbm")
        pred = predict_scores(bundle, te)
        ic = oos_ic(pred, te["y_rank"])
        results[name] = ic
        print(f"  {name:<14} OOS IC = {ic:+.4f}  (训练IC {bundle.metrics.get('train_spearman', 0):+.4f})")

    print(f"\n增量: tail_ret {results['+tail_ret'] - results['基线(44特征)']:+.4f}, "
          f"3日内 {results['+3日内因子'] - results['基线(44特征)']:+.4f}")


if __name__ == "__main__":
    main()
