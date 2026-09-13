# -*- coding: utf-8 -*-
"""
训练 / 评估自有 ML 排序模型（不写 PRIMARY）。

用法：
  python feedback/train_ml_rank_model.py
  python feedback/train_ml_rank_model.py --train-days 504 --test-days 63
  python feedback/train_ml_rank_model.py --backend lightgbm

输出：
  output/models/ml_rank_latest.joblib
  output/models/ml_rank_meta.json
  output/models/ml_rank_oos_predictions.csv
  output/ml_rank_walkforward_report.md
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from feedback.ml_rank_model import (  # noqa: E402
    META_PATH,
    MODEL_PATH,
    WF_REPORT_MD,
    feature_importance,
    load_bundle,
    walk_forward_train,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Walk-forward train ML rank model (audit-only)")
    parser.add_argument("--train-days", type=int, default=756)
    parser.add_argument("--test-days", type=int, default=63)
    parser.add_argument("--embargo", type=int, default=5)
    parser.add_argument("--backend", choices=("auto", "lightgbm", "hgb"), default="auto")
    parser.add_argument("--no-save", action="store_true", help="只评估不写模型文件")
    args = parser.parse_args()

    report = walk_forward_train(
        train_days=args.train_days,
        test_days=args.test_days,
        embargo=args.embargo,
        backend=args.backend,
        save_final=not args.no_save,
    )
    folds = report.get("folds") or []
    print(f"folds={len(folds)}")
    if folds:
        import numpy as np

        print(
            "OOS IC={:.4f} | Top10 5d={:.2%} | Hit5d={:.1%}".format(
                float(np.nanmean([f["ic_mean"] for f in folds])),
                float(np.nanmean([f["top10_avg_5d"] for f in folds])),
                float(np.nanmean([f["top10_hit_5d"] for f in folds])),
            )
        )
    fm = report.get("final_model") or {}
    print(f"final backend={fm.get('backend')} train={fm.get('train_start')}→{fm.get('train_end')}")
    print(f"model: {MODEL_PATH if not args.no_save else '(not saved)'}")
    print(f"meta:  {META_PATH if not args.no_save else '(not saved)'}")
    print(f"report:{WF_REPORT_MD}")

    bundle = None if args.no_save else load_bundle()
    imp = feature_importance(bundle, top_n=12)
    if imp:
        print("top features:")
        for name, val in imp:
            print(f"  {name:24s} {val:.4f}")

    summary_path = ROOT / "output" / "ml_rank_train_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "n_folds": report.get("n_folds"),
                "final_model": fm,
                "top_features": [{"name": n, "importance": v} for n, v in imp],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"summary:{summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
