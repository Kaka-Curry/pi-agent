#!/usr/bin/env bash
# Hermes 优化 agent（oneshot）：写 daily_review + 可选 proposal JSON
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"

if [[ -x "/Users/kaka/miniconda3/bin/python" ]]; then
  PYTHON="/Users/kaka/miniconda3/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON="$(command -v python3)"
else
  echo "错误：未找到 python3"
  exit 1
fi

if ! command -v hermes >/dev/null 2>&1; then
  echo "错误：未找到 hermes CLI"
  exit 1
fi

cd "${PROJECT_DIR}"
PROMPT="$("${PYTHON}" feedback/hermes_compose_optimizer_prompt.py)"

export HERMES_YOLO_MODE=1
export HERMES_ACCEPT_HOOKS=1

hermes -z "${PROMPT}" -t file --yolo --accept-hooks
