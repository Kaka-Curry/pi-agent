#!/bin/zsh
set -euo pipefail
cd "$(dirname "$0")/.."
pytest -q --tb=short \
  test_universe_migration_status.py \
  test_universe_beta_decompose.py \
  test_pool_snapshot.py \
  test_ranking_pit_monitor.py
