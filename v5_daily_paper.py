#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Score the latest PMT cross-section with the v5 paper model.

Writes output/v5_research/v5_paper_<asof>.csv and appends a paper ledger.
Never writes score_v4, holdings, orders or TickFlow.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

import v5_nonlinear_research as v5

ROOT = Path(__file__).resolve().parent
OUTDIR = ROOT / "output" / "v5_research"
MODEL = OUTDIR / "v5_gbm_models.joblib"
META = OUTDIR / "v5_model_meta.json"
DEFAULT_POOL = ROOT / "output" / "cache" / "v4_refit" / "20261106" / "pool_panel.parquet"
DEFAULT_FACTOR = ROOT / "output" / "cache" / "v4_refit" / "20261106" / "v4_factor_panel_pmt.parquet"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asof", required=True, help="YYYY-MM-DD or YYYYMMDD")
    parser.add_argument("--pool-panel", default=str(DEFAULT_POOL))
    parser.add_argument("--factor-panel", default=str(DEFAULT_FACTOR))
    args = parser.parse_args()
    asof = pd.Timestamp(args.asof)

    meta = json.loads(META.read_text(encoding="utf-8"))
    models = joblib.load(MODEL)
    panel, features = v5.build_panel(Path(args.pool_panel), Path(args.factor_panel))
    panel = v5.add_v4_fixed(panel)

    day = panel[panel["trade_date"].eq(asof)].copy()
    if day.empty:
        print(f"no panel rows for {asof.date()} (non-trading day?) — skip")
        return 0
    x = day[[f"f_{c}" for c in features]].to_numpy(dtype=float)
    day["score_v5_gbm"] = np.mean([m.predict(x) for m in models], axis=0)
    day["rank_v5_gbm"] = day["score_v5_gbm"].rank(pct=True)
    day["rank_v4_fixed"] = day.groupby("trade_date", sort=False)["score_v4_fixed"].rank(pct=True)
    threshold = float(meta["regime_threshold_disp_pct_70"])
    day["regime_gate"] = day["disp_pct"].gt(threshold)
    day["score_v5"] = np.where(
        day["regime_gate"], day["rank_v5_gbm"], day["rank_v4_fixed"]
    )
    day["model_version"] = meta["model_version"]
    paper_start = pd.Timestamp(meta.get("paper_window_start", "2026-11-09"))
    day["paper_window"] = "PAPER" if asof >= paper_start else "DRY_RUN"

    cols = [
        "trade_date", "ts_code", "name", "close", "score_v5", "score_v5_gbm",
        "score_v4_fixed", "rank_v5_gbm", "rank_v4_fixed", "regime_gate",
        "disp_pct", "model_version", "paper_window",
    ]
    out = day[[c for c in cols if c in day.columns]].sort_values("score_v5", ascending=False)
    path = OUTDIR / f"v5_paper_{asof.strftime('%Y%m%d')}.csv"
    out.to_csv(path, index=False, encoding="utf-8-sig")

    ledger = OUTDIR / "v5_paper_ledger.csv"
    out["trade_date"] = pd.to_datetime(out["trade_date"], format="mixed").dt.strftime("%Y-%m-%d")
    if ledger.exists():
        existing = pd.read_csv(ledger, encoding="utf-8-sig")
        existing["trade_date"] = pd.to_datetime(existing["trade_date"], format="mixed").dt.strftime("%Y-%m-%d")
        combined = pd.concat([existing, out], ignore_index=True).drop_duplicates(
            ["trade_date", "ts_code"], keep="last"
        )
    else:
        combined = out
    combined.to_csv(ledger, index=False, encoding="utf-8-sig")

    print(f"wrote {path} rows={len(out)}")
    print(out.head(12).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
