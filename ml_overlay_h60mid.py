# -*- coding: utf-8 -*-
"""
(ii) H60+MID overlay —— ⛔ 已退役 / 不可部署（2026-08-23 C+D 决策）

诊断结论（output/diag_h60mid_negic_report.md）：
  192 只精选成长池、60 日前瞻标签下，该层 IC 为负（base-only −0.1732，+MID −0.1426），
  且特征方向与经济事实相反（动量反转结构）。其"加仓确认(STRONG)"语义倒置，
  实盘绝不可用于 add-only 确认。

C+D 处置：
  - C：MID 6 个趋势特征移出回归打分（use_mid=False），仅保留 MA20>MA60 的 regime 闸门概念。
  - D：模型标记 deployable=False；compute_overlay 一律返回 OFF，不产生 STRONG/H5_ONLY。
  实盘候选来源改用 H5 overlay + regime 闸门（见 trading_sop.md）。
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

import ml_model_retrain as M   # noqa: E402
import ml_midterm_feature_test as MT  # noqa: E402

MODEL_DIR = ROOT / "output" / "models"
MODEL_PATH = MODEL_DIR / "shap_lgbm_h60mid.joblib"
PANEL_PARQUET = ROOT / "data" / "all_a" / "panel_long.parquet"

# 宽基基准（用于 regime 门控）。panel_long 不含 399006.SZ，
# 用 000001.SZ（上证综指）作最佳可得的宽基上行代理。
DEFAULT_BENCH = "000001.SZ"

MID_FEATURES = MT.MID_FEATURES  # ret_120d/ma60_slope/ma120_slope/close_to_ma120/ma20_to_ma120/ma60_to_ma120

# C+D（2026-08-23）：该 overlay 已退役，不可用于实盘加仓确认。
# MID 特征移出打分（仅保留 regime 闸门概念），模型标记不可部署。
DEPLOYABLE = False


# ──────────────────────────────────────────────────────────────────────────
# 训练
# ──────────────────────────────────────────────────────────────────────────
def train_h60mid(save: bool = True) -> dict:
    """训练 H60 + 中期特征(MID) 辅助模型，返回 bundle。"""
    import lightgbm as lgb
    import joblib

    print("=" * 64)
    print("(ii) H60+MID overlay model training")
    print("=" * 64)

    # 1. 派生 MID 特征（全部 5733 只，无前视）
    mid = MT.build_mid_features()

    # 2. 用 H60 前瞻标签加载 187 精选池面板
    M.LABEL_HORIZON = 60
    panel, _ = MT.load_panel_with_horizon(60)
    panel, feats = MT.attach_mid(panel, mid, use_mid=False)  # C+D: MID 移出打分，仅 base 特征

    # 3. walk-forward IC 复核（与 ml_model_retrain 同协议）
    horizon = 60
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
        model = lgb.LGBMRegressor(**M.LGBM_PARAMS)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.fit(train[feats].to_numpy(dtype=float), train["y_rank"].to_numpy(dtype=float))
        pred = model.predict(test[feats].to_numpy(dtype=float))
        ic = float(pd.Series(pred).corr(test["y_rank"], method="spearman"))
        folds.append({
            "train_end": str(pd.Timestamp(train_dates[-1]).date()),
            "test_start": str(pd.Timestamp(test_dates[0]).date()),
            "test_end": str(pd.Timestamp(test_dates[-1]).date()),
            "n_train": len(train), "n_test": len(test),
            "ic_spearman": ic,
        })
        i += test_days
    avg_ic = float(np.nanmean([f["ic_spearman"] for f in folds])) if folds else 0.0
    print(f"\n[H60+MID] Walk-forward IC ({len(folds)} folds): {avg_ic:+.4f}")
    for f in folds:
        print(f"   train≤{f['train_end']} | test {f['test_start']}→{f['test_end']} | IC={f['ic_spearman']:+.4f}")

    # 4. 用最新数据训练最终模型
    last_label_date = dates[-(embargo + 1)]
    last_idx = dates.index(last_label_date)
    final_dates = dates[max(0, last_idx - M.TRAIN_DAYS + 1): last_idx + 1]
    final_train = panel[panel["trade_date"].isin(final_dates)]
    final_model = lgb.LGBMRegressor(**M.LGBM_PARAMS)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        final_model.fit(final_train[feats].to_numpy(dtype=float), final_train["y_rank"].to_numpy(dtype=float))

    bundle = {
        "model": final_model,
        "features": feats,
        "train_start": str(pd.Timestamp(final_dates[0]).date()),
        "train_end": str(pd.Timestamp(final_dates[-1]).date()),
        "params": M.LGBM_PARAMS,
        "n_train_rows": len(final_train),
        "retrain_time": pd.Timestamp.now().isoformat(),
        "walk_forward_ic": avg_ic,
        "n_folds": len(folds),
        "horizon": 60,
        "label": "H60+MID overlay (RETIRED/non-deployable per C+D 2026-08-23)",
        "deployable": DEPLOYABLE,
    }
    if save:
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, MODEL_PATH)
        print(f"\n[H60+MID] Model saved → {MODEL_PATH}")
        print(f"  features={len(feats)}  train={bundle['train_start']}→{bundle['train_end']}  IC={avg_ic:+.4f}")

    # IC 健康判定 + 部署状态（C+D：永远 non-deployable）
    if DEPLOYABLE:
        if avg_ic > 0.02:
            print(f"[H60+MID] ✅ walk-forward IC={avg_ic:+.4f} > 0.02 — overlay 趋势层有效")
        else:
            print(f"[H60+MID] ⚠️ walk-forward IC={avg_ic:+.4f} — 低于健康线，overlay 仅供参考")
    else:
        print(f"[H60+MID] ⛔ NON-DEPLOYABLE (C+D 2026-08-23)：walk-forward IC={avg_ic:+.4f}")
        print("          该层用于加仓确认的语义倒置，实盘一律 OFF，不参与决策。")
        print("          请勿将本模型用于 STRONG/H5_ONLY 加仓确认。")
    return bundle


# ──────────────────────────────────────────────────────────────────────────
# regime 门控
# ──────────────────────────────────────────────────────────────────────────
def market_in_uptrend(bench: str = DEFAULT_BENCH) -> bool:
    """宽基基准 MA20 > MA60 才判为上行结构（启用 overlay）。"""
    if not PANEL_PARQUET.is_file():
        return False
    pf = pd.read_parquet(PANEL_PARQUET, columns=["ts_code", "date", "close"])
    pf["ts_code"] = pf["ts_code"].astype(str)
    pf["date"] = pd.to_datetime(pf["date"])
    s = pf[pf["ts_code"] == bench].sort_values("date").copy()
    if len(s) < 60:
        return False
    s["ma20"] = s["close"].rolling(20).mean()
    s["ma60"] = s["close"].rolling(60).mean()
    last = s.dropna().iloc[-1]
    up = bool(last["ma20"] > last["ma60"])
    print(f"[OVERLAY] bench {bench} {last['date'].date()} MA20={last['ma20']:.2f} "
          f"MA60={last['ma60']:.2f} -> uptrend={up}")
    return up


# ──────────────────────────────────────────────────────────────────────────
# 每日 overlay 计算（只加不减）
# ──────────────────────────────────────────────────────────────────────────
def compute_overlay(latest_date, h5_selected_codes: set, h5_top_n: int = 30,
                    bench: str = DEFAULT_BENCH) -> pd.DataFrame:
    """对最新交易日计算 overlay_conf。返回 [ts_code, overlay_conf, h60_rank, h60_pred]。

    overlay_conf 取值：
      OFF      — regime 关闭（基准非上行），或该票不在 H5 入选集合；overlay 不参与决策。
      H5_ONLY  — regime 开，但 H60+MID 模型未同向确认（H60 预测低于池中 median）。
      STRONG   — regime 开，且该票在 H5 入选集合且 H60+MID 同向确认（趋势置信高）。
    """
    import joblib
    import ml_daily_score as D  # 复用特征准备逻辑

    out_cols = ["ts_code", "overlay_conf", "h60_rank", "h60_pred"]
    # 兜底：模型缺失
    if not MODEL_PATH.is_file():
        print("[OVERLAY] H60+MID model not found — all OFF")
        return pd.DataFrame({"ts_code": list(h5_selected_codes) or [],
                             "overlay_conf": "OFF", "h60_rank": np.nan, "h60_pred": np.nan})

    regime_up = market_in_uptrend(bench)

    bundle = joblib.load(MODEL_PATH)
    model = bundle["model"]
    feats = bundle["features"]

    # D（2026-08-23）：non-deployable → 一律 OFF，不参与任何决策
    if not bundle.get("deployable", False):
        print("[OVERLAY] ⛔ 模型已标注 non-deployable（C+D 2026-08-23）— 一律 OFF，不参与决策")
        return pd.DataFrame({"ts_code": list(h5_selected_codes) or [],
                             "overlay_conf": "OFF", "h60_rank": np.nan, "h60_pred": np.nan})

    # 特征：复用 ml_daily_score 的面板（187 池，含 ALL_FEATURES + 事件 + 交互）
    df = D._load_and_prepare_features()
    latest_date = pd.to_datetime(latest_date)
    df = df[df["trade_date"] == latest_date].copy()

    # 中期特征（从 panel_long 派生，按最新日截面 rank）
    mid = MT.build_mid_features()
    mid_latest = mid[mid["date"] == latest_date].copy()
    for c in MID_FEATURES:
        mid_latest[c] = pd.to_numeric(mid_latest[c], errors="coerce")
        mid_latest[c] = mid_latest[c].rank(method="average", pct=True)

    # ALL_FEATURES 截面 rank（latest day）
    ranked = df.copy()
    for c in feats:
        if c in ranked.columns:
            ranked[c] = pd.to_numeric(ranked[c], errors="coerce")
            ranked[c] = ranked[c].rank(method="average", pct=True).fillna(0.5)
        else:
            ranked[c] = 0.5

    ranked = ranked.merge(mid_latest[["ts_code"] + MID_FEATURES], on="ts_code", how="left")
    for c in MID_FEATURES:
        if c not in ranked.columns:
            ranked[c] = 0.5

    X = ranked[feats].to_numpy(dtype=float)
    X = np.nan_to_num(X, nan=0.5)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        h60_pred = model.predict(X)
    ranked["h60_pred"] = h60_pred
    ranked["h60_rank"] = ranked["h60_pred"].rank(method="average", pct=True)

    # 组装 overlay_conf
    def _conf(r):
        if not regime_up:
            return "OFF"
        if r["ts_code"] in h5_selected_codes:
            return "STRONG" if r["h60_rank"] >= 0.5 else "H5_ONLY"
        return "OFF"

    res = ranked[["ts_code", "h60_rank", "h60_pred"]].copy()
    res["overlay_conf"] = res.apply(_conf, axis=1)
    res["overlay_conf"] = res["overlay_conf"].fillna("OFF")
    n_strong = int((res["overlay_conf"] == "STRONG").sum())
    n_h5only = int((res["overlay_conf"] == "H5_ONLY").sum())
    print(f"[OVERLAY] regime_up={regime_up}  STRONG={n_strong}  H5_ONLY={n_h5only}  "
          f"OFF={len(res)-n_strong-n_h5only} (h5_top_n={h5_top_n})")
    return res[out_cols]


# ──────────────────────────────────────────────────────────────────────────
def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--score", action="store_true", help="仅跑 overlay（需先训好模型）")
    args = ap.parse_args()
    if args.score:
        # 演示：用 final_rank 由 ml_daily_score 决定 top-N（此处粗略取全池 ml_rank top30）
        from ml_daily_score import _load_and_prepare_features, _cs_rank_normalize_latest_day
        df = _load_and_prepare_features()
        latest = df["trade_date"].max()
        rk = _cs_rank_normalize_latest_day(df, M.ALL_FEATURES)
        rk["ml_rank"] = rk[M.ALL_FEATURES[0]].rank()  # 占位，真正 ml_rank 由模型给
        print(f"[OVERLAY demo] latest={latest.date()} — 请通过 ml_daily_score 接入使用")
        return 0
    train_h60mid(save=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
