#!/bin/zsh
set -euo pipefail

ROOT='/Users/kaka/stock 0518/adaptive_factor_search'
cd "$ROOT"

PARTS_DIR='output/cache/backtest_v3_scored_panel_parts'
CACHE_FILE='output/cache/backtest_v3_scored_panel.parquet'
RUN_LOG='output/resume_scored_panel_cache.log'
STATUS_FILE='output/resume_scored_panel_cache.status'
CHUNK_DATES="${SCORING_CHUNK_DATES:-30}"
TARGET_PARTS="${TARGET_PARTS:-39}"
MAX_CYCLES="${MAX_CYCLES:-20}"
SLEEP_SECONDS="${SLEEP_SECONDS:-1}"

mkdir -p "$PARTS_DIR" output/cache

count_parts() {
  find "$PARTS_DIR" -maxdepth 1 -type f -name 'part_*.parquet' 2>/dev/null | wc -l | tr -d ' '
}

log() {
  printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$RUN_LOG"
}

printf 'started_at=%s\nchunk_dates=%s\ntarget_parts=%s\nmax_cycles=%s\n' \
  "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$CHUNK_DATES" "$TARGET_PARTS" "$MAX_CYCLES" > "$STATUS_FILE"

cycle=0
while true; do
  current_parts="$(count_parts)"
  if [[ -f "$CACHE_FILE" ]]; then
    log "combined cache already exists: $CACHE_FILE"
    printf 'exit_code=0\nfinished_at=%s\nreason=combined_cache_exists\nfinal_parts=%s\n' \
      "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$current_parts" >> "$STATUS_FILE"
    exit 0
  fi
  if (( current_parts >= TARGET_PARTS )); then
    log "all parts reached ($current_parts/$TARGET_PARTS); waiting for combined cache merge on next run"
    printf 'exit_code=0\nfinished_at=%s\nreason=target_parts_reached\nfinal_parts=%s\n' \
      "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$current_parts" >> "$STATUS_FILE"
    exit 0
  fi
  if (( cycle >= MAX_CYCLES )); then
    log "max cycles reached with $current_parts/$TARGET_PARTS parts"
    printf 'exit_code=2\nfinished_at=%s\nreason=max_cycles_reached\nfinal_parts=%s\n' \
      "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$current_parts" >> "$STATUS_FILE"
    exit 2
  fi

  cycle=$((cycle + 1))
  before_parts="$current_parts"
  log "cycle $cycle start: parts=$before_parts/$TARGET_PARTS"

  set +e
  SCORING_CHUNK_DATES="$CHUNK_DATES" CACHE_SCORED_PANEL_ONLY=1 ./.venv/bin/python backtest_v3_walk_forward.py >> "$RUN_LOG" 2>&1
  rc=$?
  set -e

  after_parts="$(count_parts)"
  log "cycle $cycle end: rc=$rc parts=$after_parts/$TARGET_PARTS"

  if [[ -f "$CACHE_FILE" ]]; then
    log "combined cache generated after cycle $cycle"
    printf 'exit_code=0\nfinished_at=%s\nreason=combined_cache_generated\nfinal_parts=%s\ncycles=%s\n' \
      "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$after_parts" "$cycle" >> "$STATUS_FILE"
    exit 0
  fi

  if (( after_parts > before_parts )); then
    printf 'last_progress_cycle=%s\nlast_parts=%s\n' "$cycle" "$after_parts" >> "$STATUS_FILE"
  elif (( rc == 0 )); then
    log "no new parts but command returned 0; stopping to avoid tight loop"
    printf 'exit_code=3\nfinished_at=%s\nreason=no_progress_rc0\nfinal_parts=%s\ncycles=%s\n' \
      "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$after_parts" "$cycle" >> "$STATUS_FILE"
    exit 3
  fi

  sleep "$SLEEP_SECONDS"
done
