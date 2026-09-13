# v1 frozen baseline (FROZEN_BASELINE)

v1 scoring (`score_trend_vol_risk` / `score_eligible`) archive only. Not maintained on the main pipeline.

## Production default (current)

See `scoring_config.py`: **PRIMARY_SCORE_COL = score_v3**（v2 仅对照；本目录 v1 已冻结）。

## v1 vs v2 comparison (single entry)

Root `compare_backtest_v1_v2.py` - backtest metrics / overlap / style / NAV.

## Scripts here

| Script | Outputs |
|--------|---------|
| signal_v1_baseline.py | output/signal_demo_top10_v1.csv, output/topn_v1_v2_compare.json |

Run from project root:

    python archive/v1/signal_v1_baseline.py

v1 math lives in scoring.py score_cross_section_v1 (FROZEN_BASELINE_DO_NOT_EDIT).
