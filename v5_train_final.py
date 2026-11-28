#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Train and persist the v5 paper model on the freshest PMT panel.

Paper-only. Does not touch score_v4 or any production order path.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

import v5_nonlinear_research as v5

ROOT = Path(__file__).resolve().parent
OUTDIR = ROOT / "output" / "v5_research"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", default="2026-11-06")
    args = parser.parse_args()
    stamp = str(args.as_of).replace("-", "")[:8]
    panel_dir = ROOT / "output" / "cache" / "v4_refit" / stamp
    pool_panel = panel_dir / "pool_panel.parquet"
    factor_panel = panel_dir / "v4_factor_panel_pmt.parquet"
    OUTDIR.mkdir(parents=True, exist_ok=True)
    panel, features = v5.build_panel(pool_panel, factor_panel)
    panel = v5.add_v4_fixed(panel)

    train = panel.dropna(subset=["target_rank_10d"]).copy()
    if train.empty:
        raise ValueError("no rows with a realized forward target")
    x = train[[f"f_{c}" for c in features]].to_numpy(dtype=float)
    y = train["target_rank_10d"].to_numpy(dtype=float)

    models = []
    for seed in v5.SEEDS:
        model = HistGradientBoostingRegressor(
            max_iter=250, learning_rate=0.03, max_depth=3,
            min_samples_leaf=80, l2_regularization=1.0,
            random_state=seed, early_stopping=False,
        )
        model.fit(x, y)
        models.append(model)
    joblib.dump(models, OUTDIR / "v5_gbm_models.joblib")

    threshold = float(train["disp_pct"].quantile(0.70))
    meta = {
        "model_version": "v5.0-paper",
        "status": "PAPER_ONLY",
        "target": "forward_10d_cross_sectional_rank",
        "horizon": v5.HORIZON,
        "top_n": v5.TOP_N,
        "rebalance": v5.REBALANCE,
        "cost_bps": v5.COST_BPS,
        "seeds": list(v5.SEEDS),
        "features": features,
        "regime_threshold_disp_pct_70": threshold,
        "train_rows": int(len(train)),
        "train_start": str(pd.Timestamp(train["trade_date"].min()).date()),
        "train_target_end": str(pd.Timestamp(train["trade_date"].max()).date()),
        "pool_panel": str(pool_panel),
        "factor_panel": str(factor_panel),
        "candidate": "v5_regime_70",
        "rule": "high dispersion (disp_pct > threshold): rank_v5_gbm; otherwise rank_v4_fixed",
        "warning": "paper only; threshold explored in research; needs fresh 20-day paper window",
    }
    (OUTDIR / "v5_model_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
