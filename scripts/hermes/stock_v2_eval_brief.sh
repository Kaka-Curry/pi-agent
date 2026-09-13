#!/usr/bin/env bash
# Hermes pre-script: inject HERMES_EVAL_BRIEF into the optimizer cron job.
# Installed to ~/.hermes/scripts/ by setup_hermes_daily_optimizer.sh — do not run from repo path.
set -euo pipefail

PROJECT_DIR="__PROJECT_DIR__"
PYTHON="__PYTHON__"

cd "${PROJECT_DIR}"
exec "${PYTHON}" feedback/hermes_eval_brief.py --hermes
