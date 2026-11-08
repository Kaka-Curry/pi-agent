#!/usr/bin/env bash
# Refresh the v5 factor panel and score the latest PMT cross-section as a paper arm.
# Usage: scripts/run_v5_paper_daily.sh [YYYY-MM-DD]
set -euo pipefail
ROOT="/Users/kaka/stock 0518/adaptive_factor_search"
PY="/Users/kaka/miniconda3/bin/python3"
ASOF="${1:-$(date +%Y-%m-%d)}"
STAMP="${ASOF//-/}"
PANEL_DIR="$ROOT/output/cache/v4_refit/$STAMP"
cd "$ROOT"

"$PY" v4_refresh_panel.py --as-of "$ASOF" >/dev/null
if [ ! -f output/v5_research/v5_gbm_models.joblib ] || find output/v5_research/v5_gbm_models.joblib -mtime +7 | grep -q .; then
  "$PY" v5_train_final.py --as-of "$ASOF"
fi
"$PY" v5_daily_paper.py --asof "$ASOF" \
  --pool-panel "$PANEL_DIR/pool_panel.parquet" \
  --factor-panel "$PANEL_DIR/v4_factor_panel_pmt.parquet"
