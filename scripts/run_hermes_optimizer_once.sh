#!/usr/bin/env bash
# 手动跑一轮 Hermes 优化（brief 已在 daily 步骤 6 生成时可跳过重复 brief）
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ -x "/Users/kaka/miniconda3/bin/python" ]]; then
  PYTHON="/Users/kaka/miniconda3/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON="$(command -v python3)"
else
  echo "错误：未找到 python3"
  exit 1
fi

bash "${PROJECT_DIR}/scripts/hermes/run_optimizer_agent.sh"

echo ""
echo "==> apply --today"
cd "${PROJECT_DIR}"
"${PYTHON}" feedback/hermes_apply_proposal.py --today || true

echo ""
echo "==> 输出检查"
for f in output/hermes_daily_review.md output/hermes_proposals/*.json output/active_experiment_arm.json; do
  if [[ -e "$f" ]]; then
    echo "  OK: $f"
  fi
done
