# -*- coding: utf-8 -*-
# FROZEN_BASELINE_DO_NOT_EDIT
"""v1 signal archive: v1 TopN CSV + signal-layer v1/v2 overlap JSON."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scoring import compare_topn_v1_v2, format_compare_topn_summary, get_latest_snapshot, score_cross_section, top_n_eligible
from scoring_config import LEGACY_ELIGIBLE_COL, LEGACY_RANK_COL, LEGACY_SCORE_COL
from universe import CANDIDATE_TS_CODES, attach_stock_names

INPUT_PATH = ROOT / "data" / "input_data_with_factors.csv"
OUTPUT_DIR = ROOT / "output"
OUTPUT_TOP10_V1 = OUTPUT_DIR / "signal_demo_top10_v1.csv"
OUTPUT_COMPARE = OUTPUT_DIR / "topn_v1_v2_compare.json"
TOP_N = 10


def main() -> None:
    print("[archive/v1] signal_v1_baseline.py")
    base = pd.read_csv(INPUT_PATH)
    base["trade_date"] = pd.to_datetime(base["trade_date"])
    base = base[base["ts_code"].isin(CANDIDATE_TS_CODES)]
    _, latest = get_latest_snapshot(base)
    scored = attach_stock_names(score_cross_section(latest))
    top_v1 = top_n_eligible(scored, TOP_N, LEGACY_SCORE_COL, LEGACY_ELIGIBLE_COL)
    cols = ["trade_date", "ts_code", "name", "close", LEGACY_SCORE_COL, LEGACY_RANK_COL, "factors_valid_count"]
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    top_v1[[c for c in cols if c in top_v1.columns]].to_csv(OUTPUT_TOP10_V1, index=False)
    info = compare_topn_v1_v2(scored, TOP_N)
    OUTPUT_COMPARE.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    print(format_compare_topn_summary(info))


if __name__ == "__main__":
    main()
