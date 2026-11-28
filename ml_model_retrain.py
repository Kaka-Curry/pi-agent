# -*- coding: utf-8 -*-
"""
ML 模型每周重训脚本。

用最新的增强因子面板 + 事件叠加分 + 技术指标，
重新训练 LightGBM 模型并保存到 output/models/shap_lgbm_model_v2.joblib。

SHAP v2 已冻结周重训。仅环境变量 ML_SHAP_RETRAIN=1 时由 daily_core 覆盖模型。
旁路 ml_rank 仍走周一 / ML_RETRAIN=1 → feedback/train_ml_rank_model.py。

产物：
  output/models/shap_lgbm_model_v2.joblib  — 重训后的模型（覆盖旧版）
  output/models/model_history/             — 历史模型版本（保留最近4个）
  output/ml_retrain_log.json               — 重训日志
"""

from __future__ import annotations

import json
import shutil
import sys
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import logging

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUTPUT_DIR = ROOT / "output"
MODEL_DIR = OUTPUT_DIR / "models"
MODEL_PATH = MODEL_DIR / "shap_lgbm_model_v2.joblib"
HISTORY_DIR = MODEL_DIR / "model_history"
RETRAIN_LOG = OUTPUT_DIR / "ml_retrain_log.json"

ENRICHED_CSV = ROOT / "data" / "input_data_enriched.csv"
EVENT_OVERLAY_CSV = ROOT / "output" / "event_overlay_scores.csv"

LABEL_HORIZON = 5
TRAIN_DAYS = 504  # 约2年交易日

LGBM_PARAMS = {
    "n_estimators": 400,
    "learning_rate": 0.03,
    "num_leaves": 31,
    "min_child_samples": 50,
    "subsample": 0.80,
    "colsample_bytree": 0.80,
    "reg_lambda": 2.0,
    "reg_alpha": 0.5,
    "random_state": 42,
    "n_jobs": -1,
    "verbosity": -1,
}

BASE_FEATURES = [
    "ret_1d", "ret_5d", "ret_10d", "ret_20d", "ret_60d",
    "bias_ma5", "bias_ma20", "bias_ma60",
    "vol_20d", "vol_60d", "vol_ratio_5_20", "vol_day_ratio", "volume_rhythm_score",
    "obv_slope_5d", "close_loc", "upper_shadow_ratio",
    "net_mf_amount", "buy_lg_amount", "sell_lg_amount",
    "rzye", "rzmre", "hk_ratio", "hk_ratio_chg",
    "sector_ret_5d", "sector_ret_20d",
    "minute_am_ret", "minute_pm_ret", "minute_pm_vs_am", "minute_mom_open30",
]
TECH_FEATURES = ["macd_trend", "ao", "aroon_osc"]
EVENT_FEATURES = ["event_score", "event_score_norm", "event_count"]
INTERACTION_FEATURES = [
    "ret_5d_x_vol_ratio",
    "bias_ma20_x_close_loc",
    "macd_trend_x_aroon",
    "ao_x_vol_60d",
]

ALL_FEATURES = BASE_FEATURES + TECH_FEATURES + EVENT_FEATURES + INTERACTION_FEATURES


def _cs_rank(s: pd.Series) -> pd.Series:
    return s.rank(method="average", pct=True)


def load_and_prepare_panel() -> pd.DataFrame:
    """加载增强因子面板 + 事件叠加 + 交互特征 + 前瞻标签。"""
    import lightgbm as lgb  # noqa: F401

    print("[RETRAIN] Loading enriched panel...")
    df = pd.read_csv(ENRICHED_CSV)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)

    # 2026-09-03 修正（第 6 波静默失效治理）：原 `except Exception: pass` → **不过滤**，
    # 会在全市场 5733 只上重训。这比 ml_daily_score 那处更严重：重训的产出会
    # **覆盖部署模型** shap_lgbm_model_v2.joblib，而该模型的 IC +0.0210 是在
    # H5 精选池上 walk-forward 验证的 —— 换宇宙重训等于把已验证模型换成
    # 一个没验证过的，且训练日志格式完全正常、看不出异常。
    # 与 ml_daily_score 等 5 处共用 universe.filter_candidate_pool 唯一实现。
    from universe import filter_candidate_pool

    df = filter_candidate_pool(df)

    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    print(f"  {len(df)} rows, {df['ts_code'].nunique()} stocks, "
          f"{df['trade_date'].nunique()} days")

    # 事件叠加分
    if EVENT_OVERLAY_CSV.is_file():
        evt = pd.read_csv(EVENT_OVERLAY_CSV)
        evt["trade_date_str"] = evt["trade_date"].astype(str)
        df["trade_date_str"] = df["trade_date"].dt.strftime("%Y-%m-%d")
        df = df.merge(
            evt[["trade_date_str", "ts_code", "event_score", "event_score_norm", "event_count"]],
            on=["trade_date_str", "ts_code"], how="left"
        )
        df.drop(columns=["trade_date_str"], inplace=True)
    else:
        for c in ["event_score", "event_score_norm", "event_count"]:
            df[c] = 0.0
    for c in ["event_score", "event_score_norm", "event_count"]:
        df[c] = df[c].fillna(0)
    df["event_count"] = df["event_count"].astype(int)

    # 交互特征
    df["ret_5d_x_vol_ratio"] = pd.to_numeric(df["ret_5d"], errors="coerce") * pd.to_numeric(df["vol_ratio_5_20"], errors="coerce")
    df["bias_ma20_x_close_loc"] = pd.to_numeric(df["bias_ma20"], errors="coerce") * pd.to_numeric(df["close_loc"], errors="coerce")
    df["macd_trend_x_aroon"] = pd.to_numeric(df["macd_trend"], errors="coerce") * pd.to_numeric(df["aroon_osc"], errors="coerce") / 100.0
    df["ao_x_vol_60d"] = pd.to_numeric(df["ao"], errors="coerce") * pd.to_numeric(df["vol_60d"], errors="coerce")

    # 截面标准化
    all_feats = [f for f in ALL_FEATURES if f in df.columns]
    for c in all_feats:
        df[c] = pd.to_numeric(df[c], errors="coerce")
        df[c] = df.groupby("trade_date")[c].transform(_cs_rank).fillna(0.5)

    # 前瞻标签
    df = df.sort_values(["ts_code", "trade_date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df[f"fwd_{LABEL_HORIZON}d"] = df.groupby("ts_code")["close"].shift(-LABEL_HORIZON) / df["close"] - 1.0
    df["y_rank"] = df.groupby("trade_date")[f"fwd_{LABEL_HORIZON}d"].transform(_cs_rank)

    panel = df.dropna(subset=["y_rank"]).reset_index(drop=True)
    print(f"  Labeled panel: {len(panel)} rows, "
          f"date range: {panel['trade_date'].min().date()} ~ {panel['trade_date'].max().date()}")

    return panel, all_feats


def _backup_current_model() -> None:
    """备份当前模型到 history 目录，保留最近4个。"""
    if not MODEL_PATH.is_file():
        return

    HISTORY_DIR.mkdir(parents=True, exist_ok=True)

    # 读取当前模型信息
    import joblib
    bundle = joblib.load(MODEL_PATH)
    train_end = bundle.get("train_end", "unknown")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_name = f"shap_lgbm_model_v2_{train_end}_{timestamp}.joblib"
    backup_path = HISTORY_DIR / backup_name
    shutil.copy2(MODEL_PATH, backup_path)
    print(f"[RETRAIN] Backed up current model → {backup_path}")

    # 清理旧备份，保留最近4个
    backups = sorted(HISTORY_DIR.glob("shap_lgbm_model_v2_*.joblib"),
                     key=lambda f: f.stat().st_mtime, reverse=True)
    for old in backups[4:]:
        old.unlink()
        print(f"  Removed old backup: {old.name}")


def _save_retrain_log(train_start: str, train_end: str, n_rows: int,
                      n_features: int, features: list[str],
                      walk_forward_ic: float) -> None:
    """保存重训日志。"""
    log_entry = {
        "retrain_time": datetime.now().isoformat(),
        "train_start": train_start,
        "train_end": train_end,
        "n_rows": n_rows,
        "n_features": n_features,
        "features": features,
        "walk_forward_ic": walk_forward_ic,
        "params": LGBM_PARAMS,
    }

    # 追加到日志文件
    logs = []
    if RETRAIN_LOG.is_file():
        try:
            logs = json.loads(RETRAIN_LOG.read_text(encoding="utf-8"))
            if not isinstance(logs, list):
                logs = []
        except Exception:
            logs = []

    logs.append(log_entry)
    # 保留最近20条
    logs = logs[-20:]
    RETRAIN_LOG.write_text(json.dumps(logs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[RETRAIN] Log saved → {RETRAIN_LOG}")


def retrain_model() -> bool:
    """重训 LightGBM 模型。"""
    import lightgbm as lgb
    import joblib

    print("=" * 60)
    print("ML Model Retrain")
    print("=" * 60)

    # 1. 加载数据
    panel, features = load_and_prepare_panel()
    if len(panel) < 5000:
        print(f"[RETRAIN] Not enough data ({len(panel)} rows) — skip")
        return False

    # 2. Walk-forward IC 验证（3折）
    dates = sorted(panel["trade_date"].unique())
    embargo = LABEL_HORIZON + 2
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
        model = lgb.LGBMRegressor(**LGBM_PARAMS)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.fit(train[features].to_numpy(dtype=float), train["y_rank"].to_numpy(dtype=float))
        pred = model.predict(test[features].to_numpy(dtype=float))
        ic = float(pd.Series(pred).corr(test["y_rank"], method="spearman"))
        folds.append({
            "train_start": str(pd.Timestamp(train_dates[0]).date()),
            "train_end": str(pd.Timestamp(train_dates[-1]).date()),
            "test_start": str(pd.Timestamp(test_dates[0]).date()),
            "test_end": str(pd.Timestamp(test_dates[-1]).date()),
            "n_train": len(train), "n_test": len(test),
            "ic_spearman": ic,
        })
        i += test_days

    avg_ic = float(np.nanmean([f["ic_spearman"] for f in folds])) if folds else 0.0
    print(f"\n[RETRAIN] Walk-forward IC ({len(folds)} folds): {avg_ic:+.4f}")
    for f in folds:
        print(f"  {f['train_start']}→{f['train_end']} | "
              f"test {f['test_start']}→{f['test_end']} | "
              f"IC={f['ic_spearman']:+.4f}")

    # 3. 用最新数据训练最终模型
    last_label_date = dates[-(embargo + 1)]
    last_idx = dates.index(last_label_date)
    final_dates = dates[max(0, last_idx - TRAIN_DAYS + 1): last_idx + 1]
    final_train = panel[panel["trade_date"].isin(final_dates)]

    print(f"\n[RETRAIN] Final model training:")
    print(f"  Train: {final_dates[0]} → {final_dates[-1]}")
    print(f"  Rows: {len(final_train)}, Features: {len(features)}")

    final_model = lgb.LGBMRegressor(**LGBM_PARAMS)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        final_model.fit(
            final_train[features].to_numpy(dtype=float),
            final_train["y_rank"].to_numpy(dtype=float)
        )

    # 4. 备份旧模型
    _backup_current_model()

    # 5. 保存新模型
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({
        "model": final_model,
        "features": features,
        "train_start": str(pd.Timestamp(final_dates[0]).date()),
        "train_end": str(pd.Timestamp(final_dates[-1]).date()),
        "params": LGBM_PARAMS,
        "n_train_rows": len(final_train),
        "retrain_time": datetime.now().isoformat(),
        "walk_forward_ic": avg_ic,
        "n_folds": len(folds),
    }, MODEL_PATH)
    print(f"\n[RETRAIN] Model saved → {MODEL_PATH}")

    # 6. 保存日志
    _save_retrain_log(
        train_start=str(pd.Timestamp(final_dates[0]).date()),
        train_end=str(pd.Timestamp(final_dates[-1]).date()),
        n_rows=len(final_train),
        n_features=len(features),
        features=features,
        walk_forward_ic=avg_ic,
    )

    # 7. IC 健康检查
    if avg_ic < -0.02:
        print(f"\n[RETRAIN] ⚠️ WARNING: Walk-forward IC = {avg_ic:+.4f} < -0.02")
        print("  Model may be overfitting or regime has shifted. Consider:")
        print("  1. Check for data quality issues")
        print("  2. Adjust LGBM_PARAMS (reduce num_leaves, increase min_child_samples)")
        print("  3. Review feature importance for signs of regime change")
    elif avg_ic > 0.02:
        print(f"\n[RETRAIN] ✅ Walk-forward IC = {avg_ic:+.4f} > 0.02 — model looks healthy")
    else:
        print(f"\n[RETRAIN] Walk-forward IC = {avg_ic:+.4f} — neutral")

    print(f"\n[RETRAIN] Done. Model retrained with {len(final_train)} rows, "
          f"{len(features)} features, IC={avg_ic:+.4f}")

    return True


def check_retrain_needed(max_days_stale: int = 7) -> bool:
    """检查模型是否需要重训（超过max_days_stale天未重训）。"""
    import joblib

    if not MODEL_PATH.is_file():
        print("[RETRAIN] No model found — retrain needed")
        return True

    bundle = joblib.load(MODEL_PATH)
    retrain_time = bundle.get("retrain_time")
    if retrain_time:
        retrain_dt = pd.Timestamp(retrain_time)
        days_since = (pd.Timestamp.now() - retrain_dt).days
        if days_since > max_days_stale:
            print(f"[RETRAIN] Model is {days_since} days old (>{max_days_stale}) — retrain needed")
            return True
        else:
            print(f"[RETRAIN] Model is {days_since} days old (≤{max_days_stale}) — no retrain needed")
            return False

    # 如果没有 retrain_time，用 train_end 估算
    train_end = bundle.get("train_end", "unknown")
    try:
        train_end_dt = pd.Timestamp(train_end)
        days_since = (pd.Timestamp.now() - train_end_dt).days
        if days_since > max_days_stale + LABEL_HORIZON:
            print(f"[RETRAIN] Train end is {train_end}, {days_since} days ago — retrain needed")
            return True
    except Exception as exc:
        logging.warning("[SILENT-FAIL] 模型年龄判定失败，按需要重训处理: %s", exc)
        pass

    print(f"[RETRAIN] Cannot determine model age (train_end={train_end}) — retrain to be safe")
    return True


def main() -> int:
    """主入口：检查是否需要重训，如果需要则重训。"""
    import argparse

    parser = argparse.ArgumentParser(description="ML模型每周重训")
    parser.add_argument("--force", action="store_true", help="强制重训，跳过新鲜度检查")
    parser.add_argument("--check-only", action="store_true", help="只检查是否需要重训，不执行")
    args = parser.parse_args()

    if args.check_only:
        needed = check_retrain_needed()
        return 0 if needed else 1

    if not args.force:
        if not check_retrain_needed():
            print("[RETRAIN] Model is fresh. Use --force to retrain anyway.")
            return 0

    success = retrain_model()
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
