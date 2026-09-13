#!/bin/bash
# 可选：用本机 Grok Build（→ Ollama）审查今日 Top10 / 持仓计划（不写回生产主分）
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${ROOT}/output"
export PATH="${HOME}/.grok/bin:${PATH}"
export OLLAMA_API_KEY="${OLLAMA_API_KEY:-ollama}"

if ! command -v grok >/dev/null 2>&1; then
  echo "未找到 grok，请先安装 Grok Build。"
  exit 1
fi

TOP10="${OUT}/signal_demo_top10.csv"
PLAN="${OUT}/tomorrow_position_action_plan.md"
DUAL="${OUT}/v3_dual_ranking_daily.md"
EXT="${OUT}/external_systems_lens.md"

PROMPT="你是量化研究助理（非投资建议）。只读下列文件并给出分歧/风险点（简体中文，分点，≤600字）：
1) ${TOP10}
2) ${PLAN}
3) ${DUAL}
4) ${EXT}
要求：对照 score_v3 主分与外部透镜交集；标出持仓与 Top10 冲突；不下买卖指令；结尾一句纪律提示。"

mkdir -p "${OUT}"
REPORT="${OUT}/grok_stock_review_$(date +%Y%m%d).md"
echo "Grok 审查中（本地 Ollama）…"
grok -p "${PROMPT}" -m ollama-qwen3 --max-turns 2 --permission-mode dontAsk --disable-web-search \
  --cwd "${ROOT}" > "${REPORT}"
echo "写入 ${REPORT}"
open "${REPORT}" 2>/dev/null || true
