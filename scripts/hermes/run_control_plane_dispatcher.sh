#!/usr/bin/env bash
set -euo pipefail

ROOT="/Users/kaka/stock 0518/adaptive_factor_search"
cd "$ROOT"

unset HERMES_YOLO_MODE
unset HERMES_ACCEPT_HOOKS

if [[ -x "/Users/kaka/miniconda3/bin/python" ]]; then
  exec "/Users/kaka/miniconda3/bin/python" control_plane/task_dispatcher.py
fi

exec python3 control_plane/task_dispatcher.py
