# -*- coding: utf-8 -*-
"""
MVP: 中期特征工程验证 IC 是否跃升。

复用 ml_model_retrain 的 load_and_prepare_panel（187只精选池 + 原39技术特征），
从 panel_long.parquet 派生"中期特征"（ret_120d / MA斜率 / close-to-MA距离 / MA交叉），
并入面板后在 H5/H20/H60 前瞻标签下跑同款 walk-forward IC，
对比 base(原特征) vs base+中期特征。

用法:
  python ml_midterm_feature_test.py          # 跑全部 6 组
  python ml_midterm_feature_test.py all
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ml_model_retrain as M  # noqa: E402

PANEL_PARQUET = ROOT / "data" / "all_a" / "panel_long.parquet"

# 新增中期特征
MID_FEATURES = [
    "ret_120d",        # 120日动量（长期动能）
    "ma60_slope",      # 60日MA近20日斜率（中期趋势）
    "ma120_slope",     # 120日MA近20日斜率（长期趋势）
    "close_to_ma120",  # 价相对120日MA偏离
    "ma20_to_ma120",   # 短/长MA比（趋势多空）
    "ma60_to_ma120",   # 中/长MA比（趋势多空）
]


def build_mid_features() -> pd.DataFrame:
    """从 panel_long 派生中期特征（仅用历史价，无前视泄漏）。"""
    print("[MID] Deriving medium-term features from panel_long ...")
    df = pd.read_parquet(PANEL_PARQUET)
    df["date"] = pd.to_datetime(df["date"])
    df["ts_code"] = df["ts_code"].astype(str)
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.sort_values(["ts_code", "date"]).reset_index(drop=True)
    g = df.groupby("ts_code")

    df["ret_120d"] = g["close"].pct_change(120)
    ma20 = g["close"].transform(lambda s: s.rolling(20).mean())
    ma60 = g["close"].transform(lambda s: s.rolling(60).mean())
    ma120 = g["close"].transform(lambda s: s.rolling(120).mean())
    df["ma60_slope"] = ma60.pct_change(20)
    df["ma120_slope"] = ma120.pct_change(20)
    df["close_to_ma120"] = df["close"] / ma120 - 1.0
    df["ma20_to_ma120"] = ma20 / ma120 - 1.0
    df["ma60_to_ma120"] = ma60 / ma120 - 1.0

    out = df[["ts_code", "date"] + MID_FEATURES].copy()
    out = out.replace([np.inf, -np.inf], np.nan)
    print(f"  derived {len(out)} rows x {len(MID_FEATURES)} mid features")
    return out


def load_panel_with_horizon(horizon: int):
    """用指定前瞻标签窗口加载精选池面板（monkeypatch LABEL_HORIZON）。"""
    M.LABEL_HORIZON = horizon
    panel, all_feats = M.load_and_prepare_panel()
    return panel, all_feats


def attach_mid(panel: pd.DataFrame, mid: pd.DataFrame, use_mid: bool):
    """并入中期特征并做截面rank归一化（与base特征一致）。"""
    if not use_mid:
        return panel, list(M.ALL_FEATURES)
    p = panel.merge(mid, left_on=["ts_code", "trade_date"],
                    right_on=["ts_code", "date"], how="left").drop(columns=["date"])
    feats = list(M.ALL_FEATURES) + MID_FEATURES
    for c in MID_FEATURES:
        p[c] = pd.to_numeric(p[c], errors="coerce")
        p[c] = p.groupby("trade_date")[c].transform(M._cs_rank).fillna(0.5)
    p = p.dropna(subset=feats + ["y_rank"]).reset_index(drop=True)
    return p, feats


def walk_forward_ic(panel: pd.DataFrame, features: list, horizon: int):
    """复刻 ml_model_retrain 的 walk-forward 协议（63天/折, TRAIN_DAYS=504）。"""
    dates = sorted(panel["trade_date"].unique())
    embargo = horizon + 2
    test_days = 63
    folds = []
    i = M.TRAIN_DAYS
    while i + embargo + test_days <= len(dates):
        train_end_idx = i - 1
        test_start_idx = i + embargo
        test_end_idx = min(test_start_idx + test_days - 1, len(dates) - 1)
        train_dates = dates[max(0, train_end_idx - M.TRAIN_DAYS + 1): train_end_idx + 1]
        test_dates = dates[test_start_idx: test_end_idx + 1]
        train = panel[panel["trade_date"].isin(train_dates)]
        test = panel[panel["trade_date"].isin(test_dates)]
        if len(train) < 5000 or test.empty:
            i += test_days
            continue
        import lightgbm as lgb
        import warnings
        model = lgb.LGBMRegressor(**M.LGBM_PARAMS)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.fit(train[features].to_numpy(dtype=float),
                      train["y_rank"].to_numpy(dtype=float))
        pred = model.predict(test[features].to_numpy(dtype=float))
        ic = float(pd.Series(pred).corr(test["y_rank"], method="spearman"))
        folds.append({
            "train_end": str(pd.Timestamp(train_dates[-1]).date()),
            "test_start": str(pd.Timestamp(test_dates[0]).date()),
            "test_end": str(pd.Timestamp(test_dates[-1]).date()),
            "n_train": len(train), "n_test": len(test),
            "ic_spearman": ic,
        })
        i += test_days
    avg = float(np.nanmean([f["ic_spearman"] for f in folds])) if folds else 0.0
    return avg, folds


def run_one(horizon: int, use_mid: bool, mid: pd.DataFrame):
    panel, _ = load_panel_with_horizon(horizon)
    panel, feats = attach_mid(panel, mid, use_mid)
    avg, folds = walk_forward_ic(panel, feats, horizon)
    tag = f"H{horizon}{'+MID' if use_mid else ''}"
    print(f"\n[{tag}] rows={len(panel)} feats={len(feats)} "
          f"avg_IC={avg:+.4f} ({len(folds)} folds)")
    for f in folds:
        print(f"   train≤{f['train_end']} | test {f['test_start']}→{f['test_end']} "
              f"| IC={f['ic_spearman']:+.4f}")
    return tag, avg, folds


def main() -> int:
    mid = build_mid_features()
    results = []
    for horizon in (5, 20, 60):
        for use_mid in (False, True):
            tag, avg, folds = run_one(horizon, use_mid, mid)
            results.append((tag, avg, folds))

    print("\n" + "=" * 64)
    print("SUMMARY — walk-forward IC (base vs +midterm features)")
    print("=" * 64)
    print(f"{'config':<10}{'avg_IC':>10}{'median_IC':>12}")
    for tag, avg, folds in results:
        med = float(np.nanmedian([f["ic_spearman"] for f in folds])) if folds else 0.0
        print(f"{tag:<10}{avg:>+10.4f}{med:>+12.4f}")

    # 关键对比: +MID 相对 base 的 delta
    base, midc = {}, {}
    for tag, avg, _ in results:
        if tag.endswith("+MID"):
            midc[int(tag[1:tag.index("+")])] = avg
        else:
            base[int(tag[1:])] = avg
    print("\nDelta (+mid - base):")
    for h in (5, 20, 60):
        print(f"  H{h}: {midc[h] - base[h]:+.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
