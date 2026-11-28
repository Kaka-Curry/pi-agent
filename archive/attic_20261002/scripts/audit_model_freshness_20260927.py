# -*- coding: utf-8 -*-
"""
模型新鲜度审计（只读，不写任何生产模型文件）— 2026-09-27

动机：P2-8「信号时滞」的暴露面审计。回答三个问题：
  1. 主链 ML 融合层（shap_lgbm_model_v2，gamma=0.35）的**当前**时滞与 OOS IC 是多少？
  2. 同一套 walk-forward 协议在「修掉尾部截断」后，IC 是否会变？
  3. 各模型相对最新交易日（20260924）的时滞天数排序。

只读保证：不调用 joblib.dump，不触碰 output/models/*.joblib。
"""
from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lightgbm as lgb  # noqa: E402
import ml_model_retrain as M  # noqa: E402


def main() -> int:
    report: dict = {"generated_at": pd.Timestamp.now().isoformat(), "readonly": True}

    print("=" * 70)
    print("模型新鲜度审计（只读）")
    print("=" * 70)

    # ── 1. 加载面板 ───────────────────────────────────────────────
    panel, features = M.load_and_prepare_panel()
    dates = sorted(panel["trade_date"].unique())
    print(f"\n面板: {len(panel)} 行 | {panel['ts_code'].nunique()} 股 | {len(dates)} 交易日")
    print(f"标签有效期: {pd.Timestamp(dates[0]).date()} → {pd.Timestamp(dates[-1]).date()}")

    embargo = M.LABEL_HORIZON + 2   # 7
    test_days = 63
    train_days = M.TRAIN_DAYS        # 504
    report["panel"] = {
        "rows": int(len(panel)),
        "stocks": int(panel["ts_code"].nunique()),
        "n_dates": len(dates),
        "first": str(pd.Timestamp(dates[0]).date()),
        "last": str(pd.Timestamp(dates[-1]).date()),
        "n_features": len(features),
    }

    # ── 2. 部署模型的元信息 & 时滞 ─────────────────────────────────
    dep = M.joblib.load(M.MODEL_PATH) if hasattr(M, "joblib") else None
    if dep is None:
        import joblib
        dep = joblib.load(M.MODEL_PATH)
    dep_train_end = pd.Timestamp(dep.get("train_end"))
    dep_retrain_time = pd.Timestamp(dep.get("retrain_time"))
    lag_days = len([d for d in dates if pd.Timestamp(d) > dep_train_end])
    last_date = pd.Timestamp(dates[-1])
    report["deployed"] = {
        "path": str(M.MODEL_PATH.relative_to(ROOT)),
        "train_start": str(dep.get("train_start")),
        "train_end": str(dep.get("train_end")),
        "retrain_time": str(dep.get("retrain_time")),
        "stored_wf_ic": dep.get("walk_forward_ic"),
        "stored_n_folds": dep.get("n_folds"),
        "label_last_date": str(last_date.date()),
        "stale_trading_days": lag_days,
        "stale_calendar_days": int((pd.Timestamp.now() - dep_retrain_time).days),
    }
    print(f"\n[部署模型] {M.MODEL_PATH.name}")
    print(f"  训练数据截止: {dep_train_end.date()} | 重训时刻: {dep_retrain_time.date()}")
    print(f"  面板标签末日: {last_date.date()}")
    print(f"  ⇒ 训练数据时滞: {lag_days} 个交易日 | 模型年龄: {report['deployed']['stale_calendar_days']} 自然日")
    print(f"  入库时 walk-forward IC: {dep.get('walk_forward_ic'):+.4f} ({dep.get('n_folds')} folds)")

    # ── 3. 部署模型在「最近一个完整 OOS 窗口」的真实 IC ─────────────
    # 取最近的完整 OOS 窗口（不用于训练该模型），衡量其当下的有效性
    oos_start_idx = len(dates) - test_days - embargo
    oos_dates = dates[oos_start_idx: len(dates) - embargo]
    oos = panel[panel["trade_date"].isin(oos_dates)].dropna(subset=features + ["y_rank"])
    if len(oos) > 100:
        pred = dep["model"].predict(oos[features].to_numpy(dtype=float))
        ic_now = float(pd.Series(pred).corr(oos["y_rank"], method="spearman"))
        print(f"\n[最新 OOS 窗口] {pd.Timestamp(oos_dates[0]).date()} → {pd.Timestamp(oos_dates[-1]).date()}"
              f" | n={len(oos)}")
        print(f"  部署模型 IC(现役) = {ic_now:+.4f}")
        report["deployed"]["ic_on_latest_oos_window"] = ic_now
        report["deployed"]["latest_oos_window"] = [
            str(pd.Timestamp(oos_dates[0]).date()), str(pd.Timestamp(oos_dates[-1]).date())
        ]

    # ── 4. 旧口径 vs 修尾部截断口径 的 walk-forward 对照 ──────────
    def run_wf(fix_tail: bool):
        folds = []
        i = train_days
        upper = len(dates) if fix_tail else len(dates) - test_days + 1
        while i + embargo <= len(dates) - 1 and i < upper:
            train_end_idx = i - 1
            test_start_idx = i + embargo
            # 标签有效末日 = len(dates)-1；测试窗不得越过
            test_end_idx = min(test_start_idx + test_days - 1, len(dates) - 1)
            train_dates = dates[max(0, train_end_idx - train_days + 1): train_end_idx + 1]
            test_dates = dates[test_start_idx: test_end_idx + 1]
            if not train_dates or not test_dates:
                i += test_days
                continue
            train = panel[panel["trade_date"].isin(train_dates)]
            test = panel[panel["trade_date"].isin(test_dates)]
            if len(train) < 5000 or test.empty:
                i += test_days
                continue
            mdl = lgb.LGBMRegressor(**M.LGBM_PARAMS)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                mdl.fit(train[features].to_numpy(dtype=float),
                        train["y_rank"].to_numpy(dtype=float))
            pr = mdl.predict(test[features].to_numpy(dtype=float))
            ic = float(pd.Series(pr).corr(test["y_rank"], method="spearman"))
            folds.append({
                "train_end": str(pd.Timestamp(train_dates[-1]).date()),
                "test_end": str(pd.Timestamp(test_dates[-1]).date()),
                "ic": ic,
            })
            i += test_days
        return folds

    print("\n[对照] 重跑 walk-forward（旧口径，含尾部截断）...")
    folds_old = run_wf(fix_tail=False)
    avg_old = float(np.nanmean([f["ic"] for f in folds_old])) if folds_old else 0.0
    print(f"[对照] 重跑 walk-forward（修尾部截断）...")
    folds_new = run_wf(fix_tail=True)
    avg_new = float(np.nanmean([f["ic"] for f in folds_new])) if folds_new else 0.0

    report["walkforward_compare"] = {
        "old_scheme": {
            "n_folds": len(folds_old), "avg_ic": avg_old,
            "last_test_end": folds_old[-1]["test_end"] if folds_old else None,
        },
        "fixed_scheme": {
            "n_folds": len(folds_new), "avg_ic": avg_new,
            "last_test_end": folds_new[-1]["test_end"] if folds_new else None,
            "folds": folds_new,
        },
    }
    print(f"\n=== walk-forward 对照（同一协议，仅 fold 上界不同）===")
    print(f"  旧口径: {len(folds_old):2d} folds | avg IC {avg_old:+.4f} | 末折测试止于 {folds_old[-1]['test_end'] if folds_old else 'NA'}")
    print(f"  修尾部: {len(folds_new):2d} folds | avg IC {avg_new:+.4f} | 末折测试止于 {folds_new[-1]['test_end'] if folds_new else 'NA'}")
    print(f"  ⇒ 尾部交易日损失: {len([d for d in dates if str(pd.Timestamp(d).date()) > (folds_old[-1]['test_end'] if folds_old else '1990-01-01')])} 天未进评估")
    if folds_new:
        print("\n  各折明细（修尾部口径）:")
        for f in folds_new:
            print(f"    train≤{f['train_end']} | test→{f['test_end']} | IC={f['ic']:+.4f}")

    out = ROOT / "output" / "audit_model_freshness_20260927.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[审计报告] → {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
