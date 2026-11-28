#!/usr/bin/env bash
# 注册 Hermes 每日优化 cron（Phase 1：评估 + 诊断，不自动改生产）
#
# 用法：
#   bash scripts/setup_hermes_daily_optimizer.sh
#   bash scripts/setup_hermes_daily_optimizer.sh --dry-run
#
# 前置：
#   - hermes CLI 在 PATH（~/.local/bin/hermes 或 ~/.hermes/bin/hermes）
#   - 日流程已跑通（signal_demo / paper_ab / reco_memory）
#   - Hermes gateway/cron 已启用（hermes setup）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYTHON="${PYTHON:-python3}"
if [[ -x "/Users/kaka/miniconda3/bin/python" ]]; then
  PYTHON="/Users/kaka/miniconda3/bin/python"
fi

EVAL_SCRIPT="${PROJECT_DIR}/feedback/hermes_eval_brief.py"
TASK_PROMPT="${PROJECT_DIR}/prompts/hermes_optimizer_task.md"
WRAPPER_TEMPLATE="${SCRIPT_DIR}/hermes/stock_v2_eval_brief.sh"
HERMES_SCRIPTS="${HOME}/.hermes/scripts"
WRAPPER_NAME="stock_v2_eval_brief.sh"
WRAPPER_PATH="${HERMES_SCRIPTS}/${WRAPPER_NAME}"
CRON_NAME="stock-v2-daily-optimizer"
CRON_EXPR="35 16 * * 1-5"
DRY_RUN=0

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
  esac
done

if ! command -v hermes >/dev/null 2>&1; then
  echo "错误：未找到 hermes CLI。请先安装并运行 hermes setup。"
  exit 1
fi

if [[ ! -f "${EVAL_SCRIPT}" ]]; then
  echo "错误：未找到 ${EVAL_SCRIPT}"
  exit 1
fi

if [[ ! -f "${WRAPPER_TEMPLATE}" ]]; then
  echo "错误：未找到 wrapper 模板 ${WRAPPER_TEMPLATE}"
  exit 1
fi

mkdir -p "${PROJECT_DIR}/output/hermes_proposals"
mkdir -p "${HERMES_SCRIPTS}"

# Hermes --script 只允许 ~/.hermes/scripts/ 下的相对文件名（不能是绝对路径）
sed \
  -e "s|__PROJECT_DIR__|${PROJECT_DIR}|g" \
  -e "s|__PYTHON__|${PYTHON}|g" \
  "${WRAPPER_TEMPLATE}" > "${WRAPPER_PATH}"
chmod +x "${WRAPPER_PATH}"

PROMPT_BODY="$(cat "${TASK_PROMPT}")"

echo "=========================================="
echo " Hermes 每日优化 cron（Phase 1）"
echo " 项目: ${PROJECT_DIR}"
echo " 表达式: ${CRON_EXPR}"
echo " pre-script: ${WRAPPER_PATH}"
echo " cron --script: ${WRAPPER_NAME}"
echo " 输出: output/hermes_daily_review.md"
echo "       output/hermes_proposals/YYYY-MM-DD.json"
echo "=========================================="
echo ""

if [[ "${DRY_RUN}" == "1" ]]; then
  echo "[dry-run] 将安装 wrapper 到: ${WRAPPER_PATH}"
  echo "[dry-run] 将执行："
  echo "  hermes cron create \"${CRON_EXPR}\" \\"
  echo "    \"<prompt from ${TASK_PROMPT}>\" \\"
  echo "    --name \"${CRON_NAME}\" \\"
  echo "    --script \"${WRAPPER_NAME}\" \\"
  echo "    --workdir \"${PROJECT_DIR}\" \\"
  echo "    --deliver local"
  echo ""
  echo "手动测试 pre-script："
  echo "  bash ${WRAPPER_PATH}"
  echo ""
  echo "手动测试 Hermes 单次："
  echo "  cd \"${PROJECT_DIR}\" && bash scripts/hermes/run_optimizer_agent.sh"
  exit 0
fi

hermes cron delete "${CRON_NAME}" 2>/dev/null || true

if ! hermes cron create "${CRON_EXPR}" \
  "${PROMPT_BODY}" \
  --name "${CRON_NAME}" \
  --script "${WRAPPER_NAME}" \
  --workdir "${PROJECT_DIR}" \
  --deliver local; then
  echo ""
  echo "错误：cron 注册失败。请确认 Hermes gateway 在运行，且 hermes cron list 可访问。"
  exit 1
fi

echo ""
echo "已注册 cron: ${CRON_NAME}"
echo ""
echo "建议："
echo "  1. 先手动跑 pre-script：bash ${WRAPPER_PATH}"
echo "  2. 再手动跑 Hermes：cd \"${PROJECT_DIR}\" && hermes run --prompt-file \"${TASK_PROMPT}\""
echo "  3. 确认 output/hermes_daily_review.md 生成后，再依赖 cron"
echo "  4. 提案文件需 Hermes 跑完才有：output/hermes_proposals/YYYY-MM-DD.json"
echo ""
hermes cron list 2>/dev/null || true
