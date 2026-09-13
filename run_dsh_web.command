#!/bin/bash
# DeepSeek Harness Web UI（本机 http://127.0.0.1:3080）
# 双击桌面「启动 DSH.command」，或本文件。不依赖 Cursor。
set -euo pipefail

export PATH="/Users/kaka/.npm-global/bin:/Users/kaka/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:${PATH:-}"
export NODE_USE_ENV_PROXY=1
export DSH_HOME="${DSH_HOME:-$HOME/.dsh}"

PROJECT="/Users/kaka/stock 0518/adaptive_factor_search"
cd "$PROJECT"

if ! command -v dsh >/dev/null 2>&1; then
  echo "未找到 dsh。先执行："
  echo "  npm install -g @deepseek-ai/dsh --registry https://registry.npmjs.org"
  read -r -p "按回车键关闭…" _
  exit 1
fi

if lsof -nP -iTCP:3080 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "DSH 已在运行：http://127.0.0.1:3080"
  open "http://127.0.0.1:3080"
  exit 0
fi

echo "启动 DSH Web UI → http://127.0.0.1:3080"
(sleep 3; open "http://127.0.0.1:3080") &
exec dsh web
