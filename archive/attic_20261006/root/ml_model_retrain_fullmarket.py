# -*- coding: utf-8 -*-
"""
全市场 / 精选池 + 基本面特征 重训与 IC 对比 (B + C)。

与原 ml_model_retrain.py 保持同一套 walk-forward 协议 (test_days=63, embargo),
保证 IC 可比:
  - 原187只模型 (base, 无基本面): IC ≈ +0.0210   <- 基准
  - --scope curated + 基本面: 测 C (在精选池上加 pe/pb/mv 是否提分)
  - --scope full    + 基本面: 测 B (全市场5733只是否优于精选池)

数据:
  curated: data/input_data_enriched.csv (187只, 含原39特征)
  full:    data/all_a/panel_long.parquet (5733只, 仅close/量/基本面, 特征集为可派生子集)
"""
from __future__ import annotations

import json
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
MODEL_DIR = OUTPUT_DIR / "models"
ENRICHED_CSV = ROOT / "data" / "input_data_enriched.csv"
PANEL_PARQUET = ROOT / "data" / "all_a" / "panel_long.parquet"
BASE_MODEL = MODEL_DIR / "shap_lgbm_model_v2.joblib"

LABEL_HORIZON = 5
TRAIN_DAYS = 504
TEST_DAYS = 63
EMBARGO = LABEL_HORIZON + 2

LGBM_PARAMS = {
    "objective": "regression", "n_estimators": 400, "learning_rate": 0.03,
    "num_leaves": 63, "max_depth": -1, "min_child_samples": 100,
    "subsample": 0.8, "colsample_bytree": 0.8, "reg_lambda": 1.0,
    "random_state": 42, "n_jobs": -1, "verbose": -1,
}


# ---------------- FULL-MARKET 特征 (panel 派生子集) ----------------
def build_full_features(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["ts_code", "date"]).copy()
    g = df.groupby("ts_code", group_keys=False)
    df["ret_5d"] = g["close"].pct_change(5)
    df["ret_10d"] = g["close"].pct_change(10)
    df["ret_20d"] = g["close"].pct_change(20)
    df["ret_60d"] = g["close"].pct_change(60)
    for w in (5, 20, 60):
        ma = g["close"].transform(lambda s: s.rolling(w).mean())
        df[f"bias_ma{w}"] = df["close"] / ma - 1.0
    df["vol_20d"] = g["ret_1d"].transform(lambda s: s.rolling(20).std())
    df["vol_60d"] = g["ret_1d"].transform(lambda s: s.rolling(60).std())
    df["vol_ratio_5_20"] = df["vol_20d"] / df["vol_60d"]
    amt_20 = g["amount"].transform(lambda s: s.rolling(20).mean())
    amt_60 = g["amount"].transform(lambda s: s.rolling(60).mean())
    df["vol_day_ratio"] = df["amount"] / amt_20
    df["amount_ratio_20_60"] = amt_20 / amt_60
    df["turnover_rate"] = pd.to_numeric(df["turnover_rate"], errors="coerce")
    df["turnover_ratio"] = df["turnover_rate"] / g["turnover_rate"].transform(lambda s: s.rolling(60).mean())
    df["close_loc"] = g["close"].transform(lambda s: (s - s.rolling(60).min()) / (s.rolling(60).max() - s.rolling(60).min()))
    ema12 = g["close"].transform(lambda s: s.ewm(span=12, adjust=False).mean())
    ema26 = g["close"].transform(lambda s: s.ewm(span=26, adjust=False).mean())
    dif = ema12 - ema26
    dea = dif.ewm(span=9, adjust=False).mean()
    df["macd_trend"] = dif / df["close"]
    df["macd_hist"] = (dif - dea) / df["close"]
    df["pe"] = pd.to_numeric(df["pe"], errors="coerce")
    df["pb"] = pd.to_numeric(df["pb"], errors="coerce")
    df["log_total_mv"] = np.log(pd.to_numeric(df["total_mv"], errors="coerce").clip(lower=1e6))
    df["log_circ_mv"] = np.log(pd.to_numeric(df["circ_mv"], errors="coerce").clip(lower=1e6))
    df["pe_ind_med"] = g["pe"].transform(lambda s: s.rolling(60, min_periods=20).median())
    df["pe_rel_ind"] = df["pe"] / df["pe_ind_med"]
    df["sector_ret_5d"] = df.groupby(["date", "industry"])["ret_5d"].transform("mean")
    df["sector_ret_20d"] = df.groupby(["date", "industry"])["ret_20d"].transform("mean")
    df["ret_5d_x_vol_ratio"] = df["ret_5d"] * df["vol_ratio_5_20"]
    df["bias_ma20_x_close_loc"] = df["bias_ma20"] * df["close_loc"]
    df["macd_trend_x_close_loc"] = df["macd_trend"] * df["close_loc"]
    df["is_kcb"] = (df["market"] == "科创板").astype(int)
    df["is_cyb"] = (df["market"] == "创业板").astype(int)
    return df


FULL_FEATURES = [
    "ret_1d", "ret_5d", "ret_10d", "ret_20d", "ret_60d",
    "bias_ma5", "bias_ma20", "bias_ma60", "vol_20d", "vol_60d", "vol_ratio_5_20",
    "vol_day_ratio", "amount_ratio_20_60", "turnover_rate", "turnover_ratio",
    "close_loc", "macd_trend", "macd_hist",
    "pe", "pb", "log_total_mv", "log_circ_mv", "pe_rel_ind",
    "sector_ret_5d", "sector_ret_20d", "is_kcb", "is_cyb",
    "ret_5d_x_vol_ratio", "bias_ma20_x_close_loc", "macd_trend_x_close_loc",
]

# ---------------- CURATED 基本面增强特征 ----------------
FUND_FEATURES = ["pe", "pb", "log_total_mv", "log_circ_mv", "pe_rel_ind", "turnover_ratio"]


def load_panel(scope: str) -> tuple[pd.DataFrame, list[str]]:
    if scope == "full":
        df = pd.read_parquet(PANEL_PARQUET)
        df["date"] = pd.to_datetime(df["date"])
        df = build_full_features(df)
        df = df.rename(columns={"date": "trade_date"})
        df["fwd_5d"] = df.groupby("ts_code")["close"].transform(lambda s: s.shift(-LABEL_HORIZON) / s - 1.0)
        df["y_rank"] = df.groupby("trade_date")["fwd_5d"].rank(pct=True)
        df = df.dropna(subset=FULL_FEATURES + ["y_rank"]).reset_index(drop=True)
        return df, FULL_FEATURES
    else:  # curated: 复用原管线(含cs-rank归一化+事件分) + 基本面
        import ml_model_retrain as base
        df, base_feats = base.load_and_prepare_panel()
        pan = pd.read_parquet(PANEL_PARQUET)
        pan["date"] = pd.to_datetime(pan["date"])
        fund = pan[["ts_code", "date", "pe", "pb", "total_mv", "circ_mv", "turnover_rate"]].copy()
        fund["pe"] = pd.to_numeric(fund["pe"], errors="coerce")
        fund["pb"] = pd.to_numeric(fund["pb"], errors="coerce")
        fund["log_total_mv"] = np.log(pd.to_numeric(fund["total_mv"], errors="coerce").clip(lower=1e6))
        fund["log_circ_mv"] = np.log(pd.to_numeric(fund["circ_mv"], errors="coerce").clip(lower=1e6))
        fund["turnover_rate"] = pd.to_numeric(fund["turnover_rate"], errors="coerce")
        df = df.merge(fund, left_on=["ts_code", "trade_date"], right_on=["ts_code", "date"], how="left")
        gp = df.groupby("ts_code")
        df["pe_ind_med"] = gp["pe"].transform(lambda s: s.rolling(60, min_periods=20).median())
        df["pe_rel_ind"] = df["pe"] / df["pe_ind_med"]
        df["turnover_ratio"] = df["turnover_rate"] / gp["turnover_rate"].transform(lambda s: s.rolling(60).mean())
        # 基本面也做截面rank归一化, 与原管线一致
        for c in FUND_FEATURES:
            df[c] = df.groupby("trade_date")[c].transform(base._cs_rank).fillna(0.5)
        feats = list(base_feats) + FUND_FEATURES
        df = df.dropna(subset=feats + ["y_rank"]).reset_index(drop=True)
        return df, feats


def walk_forward_ic(df: pd.DataFrame, features: list[str]) -> tuple[float, list[dict]]:
    import lightgbm as lgb
    dates = sorted(df["trade_date"].unique())
    folds = []
    i = TRAIN_DAYS
    while i + EMBARGO + TEST_DAYS <= len(dates):
        train_end_idx = i - 1
        test_start_idx = i + EMBARGO
        test_end_idx = min(test_start_idx + TEST_DAYS - 1, len(dates) - 1)
        train_dates = dates[max(0, train_end_idx - TRAIN_DAYS + 1): train_end_idx + 1]
        test_dates = dates[test_start_idx: test_end_idx + 1]
        train = df[df["trade_date"].isin(train_dates)]
        test = df[df["trade_date"].isin(test_dates)]
        if len(train) < 5000 or test.empty:
            i += TEST_DAYS
            continue
        m = lgb.LGBMRegressor(**LGBM_PARAMS)
        m.fit(train[features].to_numpy(dtype=float), train["y_rank"].to_numpy(dtype=float))
        pred = m.predict(test[features].to_numpy(dtype=float))
        ic = float(pd.Series(pred).corr(test["y_rank"], method="spearman"))
        folds.append({"train_end": str(pd.Timestamp(train_dates[-1]).date()),
                      "test": f"{pd.Timestamp(test_dates[0]).date()}~{pd.Timestamp(test_dates[-1]).date()}",
                      "n_train": len(train), "n_test": len(test), "ic_spearman": round(ic, 4)})
        print(f"  train→{folds[-1]['train_end']} | test {folds[-1]['test']} | IC={ic:+.4f}")
        i += TEST_DAYS
    avg = float(np.nanmean([f["ic_spearman"] for f in folds])) if folds else 0.0
    return avg, folds


def main() -> None:
    import sys
    scope = sys.argv[1] if len(sys.argv) > 1 else "full"
    import joblib, lightgbm as lgb
    print("=" * 60)
    print(f"ML Retrain — scope={scope}  (63d walk-forward, 同原协议)")
    print("=" * 60)
    df, feats = load_panel(scope)
    print(f"  rows={len(df)} stocks={df['ts_code'].nunique()} features={len(feats)}")
    print("[IC] walk-forward ...")
    avg_ic, folds = walk_forward_ic(df, feats)
    print(f"\n[IC] avg ({len(folds)} folds): {avg_ic:+.4f}")
    tag = "fullmarket" if scope == "full" else "curated_fund"
    out = {"scope": scope, "walk_forward_ic": avg_ic, "n_folds": len(folds),
           "folds": folds, "n_features": len(feats), "features": feats,
           "retrain_time": datetime.now().isoformat()}
    with open(OUTPUT_DIR / f"ml_ic_{tag}.json", "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"[LOG] output/ml_ic_{tag}.json")
    print(f"\n[RESULT] {scope} IC={avg_ic:+.4f}  (基准 curated-base=+0.0210)")


if __name__ == "__main__":
    main()
