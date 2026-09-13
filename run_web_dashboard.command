#!/bin/bash
# 股票 v3 本机看板（Streamlit）
#
# 双击运行；首次请先在本目录执行：
#   .venv/bin/pip install -r requirements-web.txt

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEFAULT_PROJECT="/Users/kaka/stock 0518/adaptive_factor_search"

if [[ -f "${SCRIPT_DIR}/web/app.py" ]]; then
  PROJECT_DIR="${SCRIPT_DIR}"
elif [[ -f "${DEFAULT_PROJECT}/web/app.py" ]]; then
  PROJECT_DIR="${DEFAULT_PROJECT}"
else
  echo "错误：找不到 adaptive_factor_search / web/app.py"
  read -r -p "按回车键关闭…" _
  exit 1
fi

cd "${PROJECT_DIR}"

if [[ -x "${PROJECT_DIR}/.venv/bin/streamlit" ]]; then
  STREAMLIT="${PROJECT_DIR}/.venv/bin/streamlit"
  PYTHON="${PROJECT_DIR}/.venv/bin/python"
elif command -v streamlit >/dev/null 2>&1; then
  STREAMLIT="$(command -v streamlit)"
  PYTHON="$(command -v python3)"
else
  echo "未找到 streamlit。正在尝试安装到 .venv …"
  if [[ ! -x "${PROJECT_DIR}/.venv/bin/pip" ]]; then
    echo "错误：无 .venv，请先创建虚拟环境并安装依赖。"
    read -r -p "按回车键关闭…" _
    exit 1
  fi
  "${PROJECT_DIR}/.venv/bin/pip" install -r requirements-web.txt
  STREAMLIT="${PROJECT_DIR}/.venv/bin/streamlit"
  PYTHON="${PROJECT_DIR}/.venv/bin/python"
fi

echo "=========================================="
echo "  股票 v3 · 本机 Web 看板"
echo "  项目: ${PROJECT_DIR}"
echo "  浏览器: http://localhost:8501"
echo "  关闭：在本窗口按 Ctrl+C"
echo "=========================================="
echo ""

# 稍延后自动打开浏览器（Streamlit 也会尝试打开）
(sleep 2 && open "http://localhost:8501" 2>/dev/null) &

exec "${STREAMLIT}" run web/app.py --server.headless false
