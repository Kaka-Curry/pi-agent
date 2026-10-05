# -*- coding: utf-8 -*-
"""
#1 实验：标签 horizon 重训，看 IC 是否跃升。

对比：同一套训练管线(187 只精选池 + 同款 walk-forward 63天协议)，
只改前瞻标签窗口 5 / 20 / 60 日，测 walk-forward IC。
同时叠加基本面特征(pe/pb)测"中期维度基本面是否显信号"。

用法：
  ./.venv/bin/python ml_horizon_test.py 5
  ./.venv/bin/python ml_horizon_test.py 20
  ./.venv/bin/python ml_horizon_test.py 60
  ./.venv/bin/python ml_horizon_test.py all   # 跑全部 6 组合
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ml_model_retrain as M  # reuse load_and_prepare_panel / LGBM_PARAMS

PANEL_PARQUET = ROOT / "data" / "all_a" / "panel_long.parquet"
LGBM_PARAMS = M.LGBM_PARAMS
TRAIN_DAYS = M.TRAIN_DAYS


def _cs_rank(s: pd.Series) -> pd.Series:
    return s.rank(method="average", pct=True)


def build_panel(horizon: int, add_fundamental: bool):
    """复用 load_and_prepare_panel，但临时改写全局 LABEL_HORIZON 以生成
    对应 horizon 的 fwd 标签。可选并入基本面特征。"""
    M.LABEL_HORIZON = horizon  # 改全局 → load_and_prepare_panel 内部据此算 y_rank
    panel, feats = M.load_and_prepare_panel()

    if add_fundamental:
        pan = pd.read_parquet(PANEL_PARQUET)
        pan["date"] = pd.to_datetime(pan["date"])
        pan["ts_code"] = pan["ts_code"].astype(str)
        fund = pan[["ts_code", "date", "pe", "pb"]].copy()
        fund["pe"] = pd.to_numeric(fund["pe"], errors="coerce")
        fund["pb"] = pd.to_numeric(fund["pb"], errors="coerce")
        panel = panel.merge(fund, left_on=["ts_code", "trade_date"],
                            right_on=["ts_code", "date"], how="left").drop(columns=["date"])
        # 基本面特征：cs-rank 归一(同管线风格)，clip 极端值避免污染
        panel["pe_clean"] = panel["pe"].clip(lower=0, upper=200)
        panel["pb_clean"] = panel["pb"].clip(lower=0, upper=30)
        for c in ["pe_clean", "pb_clean"]:
            panel[c] = panel.groupby("trade_date")[c].transform(_cs_rank).fillna(0.5)
        feats = feats + ["pe_clean", "pb_clean"]

    return panel, feats


def walk_forward_ic(panel: pd.DataFrame, feats, horizon: int):
    dates = sorted(panel["trade_date"].unique())
    embargo = horizon + 2
    test_days = 63
    folds = []
    i = TRAIN_DAYS
    while i + embargo + test_days <= len(dates):
        train_end_idx = i - 1
        test_start_idx = i + embargo
        test_end_idx = min(test_start_idx + test_days - 1, len(dates) - 1)
        train_dates = dates[max(0, train_end_idx - TRAIN_DAYS + 1): train_end_idx + 1]
        test_dates = dates[test_start_idx: test_end_idx + 1]
        train = panel[panel["trade_date"].isin(train_dates)]
        test = panel[panel["trade_date"].isin(test_dates)]
        if len(train) < 5000 or test.empty:
            i += test_days
            continue
        import lightgbm as lgb
        model = lgb.LGBMRegressor(**LGBM_PARAMS)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.fit(train[feats].to_numpy(dtype=float), train["y_rank"].to_numpy(dtype=float))
        pred = model.predict(test[feats].to_numpy(dtype=float))
        ic = float(pd.Series(pred).corr(test["y_rank"], method="spearman"))
        folds.append({"test": f"{test_dates[0].date()}~{test_dates[-1].date()}",
                      "n_test": len(test), "ic": ic})
        i += test_days
    avg = float(np.nanmean([f["ic"] for f in folds])) if folds else float("nan")
    return avg, folds


def run_one(horizon: int, add_fundamental: bool):
    tag = f"H{horizon}" + ("+FUND" if add_fundamental else "")
    print(f"\n########## {tag} ##########")
    panel, feats = build_panel(horizon, add_fundamental)
    print(f"  features({len(feats)}): ...{feats[-3:]}")
    avg, folds = walk_forward_ic(panel, feats, horizon)
    print(f"  >>> Walk-forward IC = {avg:+.4f}  ({len(folds)} folds)")
    for f in folds:
        print(f"      {f['test']} n={f['n_test']:>6} IC={f['ic']:+.4f}")
    return tag, avg, folds


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("which", nargs="?", default="all",
                    help="5 | 20 | 60 | all")
    args = ap.parse_args()

    results = []
    if args.which == "all":
        for h in [5, 20, 60]:
            for af in [False, True]:
                results.append(run_one(h, af))
    else:
        h = int(args.which)
        for af in [False, True]:
            results.append(run_one(h, af))

    print("\n" + "=" * 60)
    print("SUMMARY (walk-forward IC)")
    print("=" * 60)
    for tag, avg, folds in results:
        print(f"  {tag:<12} IC={avg:+.4f}")


if __name__ == "__main__":
    main()
