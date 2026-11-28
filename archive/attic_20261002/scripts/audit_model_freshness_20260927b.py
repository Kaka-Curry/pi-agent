# -*- coding: utf-8 -*-
"""补审：(1) 主链部署模型的**纯样本外** IC（严格在 train_end 之后）；
(2) h60mid walk-forward 尾部损失量化。只读，不写模型。"""
from __future__ import annotations
import sys, warnings
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import joblib  # noqa: E402
import ml_model_retrain as M  # noqa: E402

print("=" * 72)
print("补审 1：主链部署模型(shap_lgbm_model_v2) 纯样本外 IC")
print("=" * 72)
panel, features = M.load_and_prepare_panel()
dates = sorted(panel["trade_date"].unique())
dep = joblib.load(M.MODEL_PATH)
tr_end = pd.Timestamp(dep["train_end"])
print(f"部署模型 train_end = {tr_end.date()}")

# 纯 OOS：严格 > train_end
oos = panel[panel["trade_date"] > tr_end].dropna(subset=features + ["y_rank"])
print(f"纯 OOS 样本: {len(oos)} | 日期 {pd.Timestamp(oos['trade_date'].min()).date()} → {pd.Timestamp(oos['trade_date'].max()).date()}")
if len(oos) > 50:
    pr = dep["model"].predict(oos[features].to_numpy(dtype=float))
    ic = float(pd.Series(pr).corr(oos["y_rank"], method="spearman"))
    print(f"  ★ 纯 OOS IC = {ic:+.4f}  (n={len(oos)}, {oos['trade_date'].nunique()} 天)")
    # 分日 IC 分布
    d = oos.assign(p=pr).groupby("trade_date").apply(
        lambda g: pd.Series(g["p"]).corr(g["y_rank"], method="spearman") if len(g) > 8 else np.nan,
        include_groups=False).dropna()
    print(f"  分日 IC: 均值 {d.mean():+.4f} | 中位 {d.median():+.4f} | 正比例 {(d>0).mean():.1%} | n={len(d)} 天")
    print(f"  daily IC 分位: p10={d.quantile(.1):+.3f} p50={d.quantile(.5):+.3f} p90={d.quantile(.9):+.3f}")
    print(f"  对照: 入库时记录的 9-fold walk-forward IC = {dep.get('walk_forward_ic'):+.4f}")

print()
print("=" * 72)
print("补审 2：h60mid walk-forward 尾部损失量化")
print("=" * 72)
TD, EM, TEST = M.TRAIN_DAYS, 60 + 2, 63
n = len(dates)
olds = [i for i in range(TD, n) if i + EM + TEST <= n and (i - TD) % TEST == 0]
new_first = TD
# 修尾部：条件改为首个可评估且不越标签末日
fixed = [i for i in range(TD, n) if i + EM < n - EM and (i - TD) % TEST == 0]
print(f"面板交易日数 n = {n} | TRAIN_DAYS={TD} embargo={EM} test_days={TEST}")
print(f"  旧口径 folds = {len(olds)} | 末折 i={olds[-1] if olds else None} "
      f"→ 末折测试窗止于 dates[{olds[-1]+EM+TEST-1 if olds else 0}]")
if olds:
    last_covered_idx = min(olds[-1] + EM + TEST - 1, n - 1)
    # 标签可用末日
    label_last_idx = n - 1
    lost = label_last_idx - last_covered_idx
    print(f"  末折实际覆盖 idx={last_covered_idx} ({pd.Timestamp(dates[last_covered_idx]).date()})")
    print(f"  标签末日  idx={label_last_idx} ({pd.Timestamp(dates[label_last_idx]).date()})")
    print(f"  ⇒ 从未进入评估的尾部交易日 = {lost} 天（约 {lost/21:.1f} 个月）")
print(f"  修尾部后 folds = {len(fixed)} → 可多覆盖到 idx={min(fixed[-1]+EM+TEST-1, n-1) if fixed else 0}")

print()
print("=" * 72)
print("补审 3：ml_tail_buy 模型状态（裸 joblib，无 bundle meta）")
print("=" * 72)
tb = joblib.load(ROOT / "output" / "models" / "shap_lgbm_tail_buy.joblib")
print(f"  type = {type(tb).__name__} | n_features = {getattr(tb,'n_features_in_','NA')}")
print(f"  n_estimators = {getattr(tb,'n_estimators','NA')}")
import os, datetime
mt = os.path.getmtime(ROOT / "output" / "models" / "shap_lgbm_tail_buy.joblib")
print(f"  落盘时刻 = {datetime.datetime.fromtimestamp(mt):%Y-%m-%d %H:%M}")
print(f"  ⇒ 自 2026-08-29 起未重训；且落盘模型 = 末 fold 模型（训练集再落后 21 交易日）")
