#!/bin/bash
# 生产主分 score_v3（PRIMARY_*）；文件名保留 v2 以兼容旧快捷方式
# 实用版 v3 每日流程（11 步 + 周三产业链审查）
#
# 权威顺序：daily_core.py 文件头（A 打分 / B 复盘 / C 本脚本=全链壳）
# 1. daily_core.py — 行情、因子、打分、推荐记忆、精简复盘（recap 已含延续/卖出反事实）
# 2. VeighNa CTA 回测（按新鲜度）→ cta_strategy_best.csv
# 3. generate_position_action_plan.py — 持仓建议（含 CTA + 记忆纪律）
# 4. ollama_satellite_picker.py — 卫星仓候选（需 Ollama）⚠️ 已停用：评估发现增量信息≈0
# 5. （仅周三）ollama_chain_reviewer.py --weekly-cpo
# 6. feedback/hermes_eval_brief.py — Hermes 评估简报
# 7. feedback/experiment_arm_promoter.py --apply — Phase 3 regime 自动切换实验轨
# 8. scripts/hermes/run_optimizer_agent.sh — Hermes 优化 agent
# 9. feedback/hermes_apply_proposal.py --today — Phase 2 闸门写入
# 10. （若 Phase 3 或 apply 成功）重跑 signal_demo + 持仓计划
# 11. 输出检查
#
# 环境变量：
#   RUN_VEIGHNA=0|1|auto
#   VEIGHNA_REFRESH_DAYS=3
#   SKIP_DOWNLOAD=1
#   SKIP_SATELLITE=1 — 跳过卫星仓（无 Ollama 时）
#   SKIP_SATELLITE=1 — 跳过卫星仓（默认=1，EXP-009 评估结论：增量信息≈0）
#   SKIP_CHAIN_REVIEW=1 — 跳过周三产业链审查
#   SKIP_HERMES_BRIEF=1 — 跳过 Hermes 评估简报
#   SKIP_ARM_PROMOTION=1 — 跳过 Phase 3 regime 晋升
#   PHASE3_ARM_PROMOTION=0 — 关闭 Phase 3 写入
#   SKIP_HERMES_AGENT=1 — 跳过 Hermes 优化 agent
#   SKIP_HERMES_APPLY=1 — 跳过提案闸门（HERMES_PHASE2=0 时 apply 也不写生产）
#   SKIP_RECO_MEMORY=1 — 跳过 reco_memory（score_v2_weights.json 不更新，用于可复现运行）
#   SKIP_ARCHIVE=1 — 跳过输出日期归档（默认归档到 output/_archive/dated/）
#   ARCHIVE_KEEP_DAYS=30 — 归档保留天数（默认 30 天后自动清理）
#   SKIP_EXTERNAL_SYSTEMS_LENS=1 — 跳过本机外部系统透镜（StockScanner / core / 运行时）
#   SKIP_KRONOS_LENS=1 — 跳过 Kronos 预测透镜
#   SKIP_ASTOCK_ML_LENS=1 — 跳过 a_stock 市场阶段透镜
#   SKIP_ML_RANK_LENS=1 — 跳过自有 ML 排序透镜
#   RUN_ML_RANK_TRAIN=1 — 日终前额外重训 ML（默认关，耗时）
#   SKIP_LIMITUP_T1_LENS=1 — 跳过涨停 T-1 技术数据采集透镜
#   SKIP_BANHOU_RADAR=1 — 跳过板后雷达（涨停延续/嗅探）
#   SKIP_LIMITUP_CONTINUATION_LENS=1 — 跳过涨停板延续信号透镜（audit-only）
#   SKIP_TRADING_AGENTS_LENS=1 — 跳过 TradingAgents 侧车透镜
#   SKIP_MARKET_GATE=1 — 跳过市场闸门刷新（output/market_gate_status.json）
#   SKIP_SELL_CF_LENS=1 — 跳过卖出反事实透镜
#   SKIP_BACKUP=1 — 跳过唯一数据资产备份（默认备份到 output/_backup/YYYY-MM-DD/，保留 30 天）

set -euo pipefail

# --- 代理绕过（必需，勿删）---
# Tushare Pro 使用明文 HTTP（http://api.tushare.pro）。本机若开启系统代理
# （Clash 类，127.0.0.1:7899），明文 HTTP 经代理转发时响应体会被污染：
# 正文开头混入上游状态行/响应头（"HTTP/1.1 200 OK..."），requests 解析 JSON 即报
#   Expecting value: line 1 column 1 (char 0)
# 导致行情下载全量失败。把 tushare 域名加入 no_proxy 强制直连。
TUSHARE_DIRECT_HOSTS="api.tushare.pro,api.waditu.com"
export NO_PROXY="${NO_PROXY:+${NO_PROXY},}${TUSHARE_DIRECT_HOSTS}"
export no_proxy="${no_proxy:+${no_proxy},}${TUSHARE_DIRECT_HOSTS}"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEFAULT_PROJECT="/Users/kaka/stock 0518/adaptive_factor_search"
STOCK_ROOT="/Users/kaka/stock 0518"

if [[ -f "${SCRIPT_DIR}/daily_core.py" ]]; then
  PROJECT_DIR="${SCRIPT_DIR}"
elif [[ -f "${DEFAULT_PROJECT}/daily_core.py" ]]; then
  PROJECT_DIR="${DEFAULT_PROJECT}"
else
  echo "错误：找不到 adaptive_factor_search 项目目录。"
  read -r -p "按回车键关闭…" _
  exit 1
fi

cd "${PROJECT_DIR}"
OUT_DIR="${PROJECT_DIR}/output"
VEIGHNA_SH="${STOCK_ROOT}/.claude/run_batch_backtest.sh"
VEIGHNA_BEST="${STOCK_ROOT}/.claude/output/strategy_best_per_symbol.csv"
RUN_VEIGHNA="${RUN_VEIGHNA:-auto}"
VEIGHNA_REFRESH_DAYS="${VEIGHNA_REFRESH_DAYS:-3}"
VEIGHNA_MAX_STALE_HOURS="${VEIGHNA_MAX_STALE_HOURS:-72}"
OLLAMA_TAGS_URL="http://localhost:11434/api/tags"
TOTAL_STEPS=11

if [[ -x "/Users/kaka/miniconda3/bin/python" ]]; then
  PYTHON="/Users/kaka/miniconda3/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON="$(command -v python3)"
else
  echo "错误：未找到 python3。"
  read -r -p "按回车键关闭…" _
  exit 1
fi

ollama_up() {
  curl -sf -m 5 "${OLLAMA_TAGS_URL}" >/dev/null 2>&1
}

file_age_days() {
  local f="$1"
  if [[ ! -f "$f" ]]; then
    echo "99999"
    return
  fi
  local now mtime
  now=$(date +%s)
  mtime=$(stat -f %m "$f" 2>/dev/null || stat -c %Y "$f" 2>/dev/null)
  echo $(( (now - mtime) / 86400 ))
}

file_age_hours() {
  local f="$1"
  if [[ ! -f "$f" ]]; then
    echo "999999"
    return
  fi
  local now mtime
  now=$(date +%s)
  mtime=$(stat -f %m "$f" 2>/dev/null || stat -c %Y "$f" 2>/dev/null)
  echo $(( (now - mtime) / 3600 ))
}

echo "=========================================="
echo "  v3 每日实用流程"
echo "  项目: ${PROJECT_DIR}"
echo "=========================================="
echo ""

echo "[1/${TOTAL_STEPS}] 行情 / 因子 / 打分（暂不写复盘）…"
if [[ "${SKIP_DOWNLOAD:-0}" == "1" ]]; then
  "${PYTHON}" daily_core.py --skip-download --skip-recap
else
  "${PYTHON}" daily_core.py --skip-recap
fi
echo ""

echo "[2/${TOTAL_STEPS}] VeighNa CTA …"
if [[ "${RUN_VEIGHNA}" == "0" ]]; then
  echo "  跳过回测（RUN_VEIGHNA=0），仅同步已有结果（若有）"
elif [[ ! -f "${VEIGHNA_SH}" ]]; then
  echo "  警告：未找到 ${VEIGHNA_SH}"
else
  AGE=$(file_age_days "${VEIGHNA_BEST}")
  AGE_H=$(file_age_hours "${VEIGHNA_BEST}")
  if [[ "${RUN_VEIGHNA}" == "1" ]]; then
    echo "  强制全量回测 …"
    bash "${VEIGHNA_SH}"
  elif [[ ! -f "${VEIGHNA_BEST}" || "${AGE}" -ge "${VEIGHNA_REFRESH_DAYS}" || "${AGE_H}" -ge "${VEIGHNA_MAX_STALE_HOURS}" ]]; then
    echo "  源表已 ${AGE} 天 / ${AGE_H} 小时未更新（阈值 ${VEIGHNA_REFRESH_DAYS}d / ${VEIGHNA_MAX_STALE_HOURS}h），运行回测 …"
    bash "${VEIGHNA_SH}" --max-age-days "${VEIGHNA_REFRESH_DAYS}"
  else
    echo "  源表 ${AGE} 天 / ${AGE_H} 小时内已更新，仅持仓增量回测 …"
    bash "${VEIGHNA_SH}" --holdings-only --max-age-days 3
  fi
fi
"${PYTHON}" sync_cta_strategies.py
echo ""
echo "  池内涨停反思（账本，不写 score_v3）…"
if [[ "${SKIP_LIMITUP_REFLECT:-0}" != "1" ]]; then
  "${PYTHON}" limitup_reflect.py --emit || echo "  警告：limitup_reflect 失败（不影响主链）"
fi
echo "  池内深跌反思≤-8%（账本，不写 score_v3）…"
if [[ "${SKIP_DEEP_DROP_REFLECT:-0}" != "1" ]]; then
  "${PYTHON}" deep_drop_reflect.py --emit || echo "  警告：deep_drop_reflect 失败（不影响主链）"
fi
echo "  生成复盘（含 VeighNa 段）…"
"${PYTHON}" daily_core.py --recap-only
echo ""

echo "[3/${TOTAL_STEPS}] 持仓操作建议 …"
"${PYTHON}" generate_position_action_plan.py
echo ""

echo "[3b] 主榜 vs 副榜差异面板 v3_dual_ranking_daily.py …"
"${PYTHON}" feedback/v3_dual_ranking_daily.py
echo ""

GITHUB_LENS_EXIT=0
echo "[3c] GitHub AI Trader 透镜 github_ai_trader_lens.py（非阻塞）…"
if [[ "${SKIP_GITHUB_AI_TRADER_LENS:-0}" == "1" ]]; then
  echo "  跳过（SKIP_GITHUB_AI_TRADER_LENS=1）"
else
  "${PYTHON}" feedback/github_ai_trader_lens.py || GITHUB_LENS_EXIT=$?
  if [[ ${GITHUB_LENS_EXIT} -ne 0 ]]; then
    echo "  警告：github_ai_trader_lens 失败（见上方日志，不影响主流程）"
  fi
fi
echo ""

EXT_LENS_EXIT=0
echo "[3d] 本机外部系统透镜 external_systems_lens.py（非阻塞）…"
if [[ "${SKIP_EXTERNAL_SYSTEMS_LENS:-0}" == "1" ]]; then
  echo "  跳过（SKIP_EXTERNAL_SYSTEMS_LENS=1）"
else
  "${PYTHON}" feedback/external_systems_lens.py || EXT_LENS_EXIT=$?
  if [[ ${EXT_LENS_EXIT} -ne 0 ]]; then
    echo "  警告：external_systems_lens 失败（见上方日志，不影响主流程）"
  fi
fi
echo ""

US_PEER_EXIT=0
echo "[3d2] A/美股映射透镜 us_peer_lens.py（非阻塞；默认刷新美股日线）…"
if [[ "${SKIP_US_PEER_LENS:-0}" == "1" ]]; then
  echo "  跳过（SKIP_US_PEER_LENS=1）"
else
  US_PEER_ARGS=()
  if [[ "${US_PEER_REFRESH:-1}" == "1" ]]; then
    US_PEER_ARGS+=(--refresh-us)
  fi
  "${PYTHON}" feedback/us_peer_lens.py "${US_PEER_ARGS[@]}" || US_PEER_EXIT=$?
  if [[ ${US_PEER_EXIT} -ne 0 ]]; then
    echo "  警告：us_peer_lens 失败（不影响主流程）"
  fi
fi
echo ""

KRONOS_EXIT=0
echo "[3e] Kronos 预测透镜 kronos_forecast_lens.py（非阻塞）…"
if [[ "${SKIP_KRONOS_LENS:-0}" == "1" ]]; then
  echo "  跳过（SKIP_KRONOS_LENS=1）"
else
  "${PYTHON}" feedback/kronos_forecast_lens.py || KRONOS_EXIT=$?
  if [[ ${KRONOS_EXIT} -ne 0 ]]; then
    echo "  警告：kronos_forecast_lens 失败（不影响主流程）"
  fi
fi
echo ""

ASTOCK_EXIT=0
echo "[3f] a_stock 阶段透镜 a_stock_ml_lens.py（非阻塞）…"
if [[ "${SKIP_ASTOCK_ML_LENS:-0}" == "1" ]]; then
  echo "  跳过（SKIP_ASTOCK_ML_LENS=1）"
else
  "${PYTHON}" feedback/a_stock_ml_lens.py || ASTOCK_EXIT=$?
  if [[ ${ASTOCK_EXIT} -ne 0 ]]; then
    echo "  警告：a_stock_ml_lens 失败（不影响主流程）"
  fi
fi
echo ""

ML_RANK_EXIT=0
echo "[3f2] 自有 ML 排序透镜 ml_rank_lens.py（非阻塞）…"
if [[ "${RUN_ML_RANK_TRAIN:-0}" == "1" ]]; then
  echo "  RUN_ML_RANK_TRAIN=1 → train_ml_rank_model.py …"
  "${PYTHON}" feedback/train_ml_rank_model.py || echo "  警告：ml_rank 训练失败（继续 lens）"
fi
if [[ "${SKIP_ML_RANK_LENS:-0}" == "1" ]]; then
  echo "  跳过（SKIP_ML_RANK_LENS=1）"
else
  "${PYTHON}" feedback/ml_rank_lens.py || ML_RANK_EXIT=$?
  if [[ ${ML_RANK_EXIT} -ne 0 ]]; then
    echo "  警告：ml_rank_lens 失败（不影响主流程；若缺模型请先 train_ml_rank_model.py）"
  fi
fi
echo ""

LIMITUP_T1_EXIT=0
echo "[3f3] 涨停 T-1 技术透镜 limitup_t1_lens.py --refresh-events（非阻塞）…"
if [[ "${SKIP_LIMITUP_T1_LENS:-0}" == "1" ]]; then
  echo "  跳过（SKIP_LIMITUP_T1_LENS=1）"
else
  "${PYTHON}" feedback/limitup_t1_lens.py --refresh-events || LIMITUP_T1_EXIT=$?
  if [[ ${LIMITUP_T1_EXIT} -ne 0 ]]; then
    echo "  警告：limitup_t1_lens 失败（不影响主流程）"
  fi
fi
echo ""

BANHOU_EXIT=0
echo "[3f4] 板后雷达 limitup_continuation.banhou_radar_daily（非阻塞）…"
if [[ "${SKIP_BANHOU_RADAR:-0}" == "1" ]]; then
  echo "  跳过（SKIP_BANHOU_RADAR=1）"
else
  "${PYTHON}" -m limitup_continuation.banhou_radar_daily || BANHOU_EXIT=$?
  if [[ ${BANHOU_EXIT} -ne 0 ]]; then
    echo "  警告：banhou_radar_daily 失败（不影响主流程）"
  else
    # 供后续 dual pipeline 去重，避免同日再跑一遍
    export BANHOU_ALREADY_RUN=1
  fi
fi
echo ""

TA_LENS_EXIT=0
echo "[3g] TradingAgents 侧车 trading_agents_lens.py（非阻塞，默认 Top3）…"
if [[ "${SKIP_TRADING_AGENTS_LENS:-0}" == "1" ]]; then
  echo "  跳过（SKIP_TRADING_AGENTS_LENS=1）"
else
  "${PYTHON}" feedback/trading_agents_lens.py --max-symbols 3 || TA_LENS_EXIT=$?
  if [[ ${TA_LENS_EXIT} -ne 0 ]]; then
    echo "  警告：trading_agents_lens 失败（不影响主流程）"
  fi
fi
echo ""

SAT_EXIT=0

GUARDIAN_EXIT=0
echo "[3h] Holdings Guardian holdings_guardian.py（非阻塞）…"
if [[ "${SKIP_HOLDINGS_GUARDIAN:-0}" == "1" ]]; then
  echo "  跳过（SKIP_HOLDINGS_GUARDIAN=1）"
else
  "${PYTHON}" holdings_guardian.py || GUARDIAN_EXIT=$?
  if [[ ${GUARDIAN_EXIT} -ne 0 ]]; then
    echo "  警告：holdings_guardian 失败（不影响主流程）"
  fi
fi
echo ""

GATE_EXIT=0
echo "[3h1] 市场闸门 market_gate.py（非阻塞）…"
if [[ "${SKIP_MARKET_GATE:-0}" == "1" ]]; then
  echo "  跳过（SKIP_MARKET_GATE=1）"
else
  "${PYTHON}" market_gate.py || GATE_EXIT=$?
  if [[ ${GATE_EXIT} -ne 0 ]]; then
    echo "  警告：market_gate 失败（不影响主流程）"
  fi
fi
echo ""

SELL_CF_EXIT=0
echo "[3h2] 卖出反事实 sell_counterfactual_lens.py（非阻塞）…"
if [[ "${SKIP_SELL_CF_LENS:-0}" == "1" ]]; then
  echo "  跳过（SKIP_SELL_CF_LENS=1）"
else
  "${PYTHON}" sell_counterfactual_lens.py || SELL_CF_EXIT=$?
  if [[ ${SELL_CF_EXIT} -ne 0 ]]; then
    echo "  警告：sell_counterfactual_lens 失败（不影响主流程）"
  fi
fi
echo ""

echo "[4/${TOTAL_STEPS}] 卫星仓 ollama_satellite_picker.py …（已停用）"
if [[ "${SKIP_SATELLITE:-1}" == "1" ]]; then
  echo "  跳过（SKIP_SATELLITE 默认=1，EXP-009 评估结论：增量信息≈0）"
  echo "  如需启用：SKIP_SATELLITE=0"
elif ollama_up; then
  "${PYTHON}" ollama_satellite_picker.py
  SAT_EXIT=$?
else
  echo "  警告：Ollama 未启动，跳过卫星仓（可先启动 Ollama 或设 SKIP_SATELLITE=1）"
fi
echo ""

CHAIN_EXIT=0
DOW=$(date +%u)
if [[ "${DOW}" == "3" && "${SKIP_CHAIN_REVIEW:-0}" != "1" ]]; then
  echo "[5/${TOTAL_STEPS}] 周三产业链审查 ollama_chain_reviewer.py --weekly-cpo …"
  if ollama_up; then
    "${PYTHON}" ollama_chain_reviewer.py --weekly-cpo
    CHAIN_EXIT=$?
  else
    echo "  警告：Ollama 未启动，跳过产业链审查（设 SKIP_CHAIN_REVIEW=1 可静默跳过）"
  fi
  echo ""
fi

HERMES_EXIT=0
echo "[6/${TOTAL_STEPS}] Hermes 评估简报 hermes_eval_brief.py …"
if [[ "${SKIP_HERMES_BRIEF:-0}" == "1" ]]; then
  echo "  跳过（SKIP_HERMES_BRIEF=1）"
else
  "${PYTHON}" feedback/hermes_eval_brief.py || HERMES_EXIT=$?
  if [[ ${HERMES_EXIT} -ne 0 ]]; then
    echo "  警告：hermes_eval_brief 失败（见上方日志）"
  fi
fi
echo ""

ARM_PROMOTE_EXIT=3
echo "[7/${TOTAL_STEPS}] Phase 3 regime 晋升 experiment_arm_promoter.py --apply …"
if [[ "${SKIP_ARM_PROMOTION:-0}" == "1" ]]; then
  echo "  跳过（SKIP_ARM_PROMOTION=1）"
else
  "${PYTHON}" feedback/experiment_arm_promoter.py --apply || ARM_PROMOTE_EXIT=$?
  case "${ARM_PROMOTE_EXIT}" in
    0) echo "  ✓ 实验轨已按 regime 切换" ;;
    3) echo "  — 本次无需切换实验轨" ;;
    *) echo "  警告：regime 晋升失败（exit=${ARM_PROMOTE_EXIT}）" ;;
  esac
fi
echo ""

HERMES_AGENT_EXIT=0
echo "[8/${TOTAL_STEPS}] Hermes 优化 agent …"
if [[ "${SKIP_HERMES_AGENT:-0}" == "1" ]]; then
  echo "  跳过（SKIP_HERMES_AGENT=1）"
elif ! command -v hermes >/dev/null 2>&1; then
  echo "  警告：未找到 hermes CLI，跳过 agent"
else
  bash "${PROJECT_DIR}/scripts/hermes/run_optimizer_agent.sh" || HERMES_AGENT_EXIT=$?
  if [[ ${HERMES_AGENT_EXIT} -ne 0 ]]; then
    echo "  警告：Hermes agent 失败（exit=${HERMES_AGENT_EXIT}）"
  fi
fi
echo ""

HERMES_APPLY_EXIT=3
echo "[9/${TOTAL_STEPS}] Hermes 提案闸门 hermes_apply_proposal.py --today …"
if [[ "${SKIP_HERMES_APPLY:-0}" == "1" ]]; then
  echo "  跳过（SKIP_HERMES_APPLY=1）"
else
  "${PYTHON}" feedback/hermes_apply_proposal.py --today || HERMES_APPLY_EXIT=$?
  case "${HERMES_APPLY_EXIT}" in
    0) echo "  ✓ 提案已写入生产（权重 / 实验轨）" ;;
    3) echo "  — 无提案、[SILENT] 或校验通过但未改生产" ;;
    *) echo "  警告：提案闸门失败（exit=${HERMES_APPLY_EXIT}）" ;;
  esac
fi
echo ""

RERUN_EXIT=0
if [[ "${ARM_PROMOTE_EXIT}" -eq 0 || "${HERMES_APPLY_EXIT}" -eq 0 ]]; then
  echo "[10/${TOTAL_STEPS}] 应用后重跑 signal_demo + 持仓计划 …"
  "${PYTHON}" signal_demo.py || RERUN_EXIT=$?
  if [[ ${RERUN_EXIT} -eq 0 ]]; then
    "${PYTHON}" generate_position_action_plan.py || RERUN_EXIT=$?
  fi
  if [[ ${RERUN_EXIT} -ne 0 ]]; then
    echo "  警告：重跑失败（exit=${RERUN_EXIT}）"
  fi
else
  echo "[10/${TOTAL_STEPS}] 跳过重跑（Phase 3 / Hermes 均无生产变更）"
fi
echo ""

echo "[11/${TOTAL_STEPS}] 输出检查 …"
RECAP_DIR="${OUT_DIR}/recap"
RECAP_MD="$(ls -t "${RECAP_DIR}"/daily_recap_*.md 2>/dev/null | head -1 || true)"
REPORT_POS="${OUT_DIR}/tomorrow_position_action_plan.md"
SAT_MD="$(ls -t "${OUT_DIR}"/satellite_candidates_*.md 2>/dev/null | head -1 || true)"
MEMORY_MD="${OUT_DIR}/reco_memory_report.md"
HERMES_BRIEF="${OUT_DIR}/hermes_eval_brief.md"
HERMES_REVIEW="${OUT_DIR}/hermes_daily_review.md"
ACTIVE_ARM="${OUT_DIR}/active_experiment_arm.json"

for f in \
  "${OUT_DIR}/signal_demo_all.csv" \
  "${OUT_DIR}/signal_demo_top10.csv" \
  "${OUT_DIR}/reco_performance_log.csv" \
  "${OUT_DIR}/reco_memory.json" \
  "${OUT_DIR}/cta_strategy_best.csv" \
  "${OUT_DIR}/v3_dual_ranking_daily.md" \
  "${OUT_DIR}/v3_dual_ranking_daily.csv" \
  "${OUT_DIR}/github_ai_trader_lens.json" \
  "${OUT_DIR}/github_ai_trader_lens.md" \
  "${OUT_DIR}/external_systems_lens.json" \
  "${OUT_DIR}/external_systems_lens.md" \
  "${OUT_DIR}/us_peer_lens.json" \
  "${OUT_DIR}/us_peer_lens.md" \
  "${OUT_DIR}/kronos_lens.json" \
  "${OUT_DIR}/kronos_lens.md" \
  "${OUT_DIR}/guardian/guardian_latest.md" \
  "${OUT_DIR}/a_stock_ml_lens.json" \
  "${OUT_DIR}/a_stock_ml_lens.md" \
  "${OUT_DIR}/ml_rank_lens.json" \
  "${OUT_DIR}/ml_rank_lens.md" \
  "${OUT_DIR}/limitup_t1_lens.json" \
  "${OUT_DIR}/limitup_t1_lens.md" \
  "${OUT_DIR}/trading_agents_lens.json" \
  "${OUT_DIR}/trading_agents_lens.md" \
  "${REPORT_POS}"; do
  [[ -f "$f" ]] && echo "  ✓ $f" || echo "  ✗ 缺失: $f"
done
BANHOU_MD="${PROJECT_DIR}/limitup_continuation/output/banhou_radar_latest.md"
[[ -f "${BANHOU_MD}" ]] && echo "  ✓ ${BANHOU_MD}" || echo "  ✗ 缺失: ${BANHOU_MD}"
[[ -n "${RECAP_MD}" ]] && echo "  ✓ ${RECAP_MD}"
[[ -f "${MEMORY_MD}" ]] && echo "  ✓ ${MEMORY_MD}"
[[ -f "${HERMES_BRIEF}" ]] && echo "  ✓ ${HERMES_BRIEF}"
[[ -f "${HERMES_REVIEW}" ]] && echo "  ✓ ${HERMES_REVIEW}"
[[ -f "${ACTIVE_ARM}" ]] && echo "  ✓ ${ACTIVE_ARM}"
[[ -n "${SAT_MD}" ]] && echo "  ✓ ${SAT_MD}"

# 只打开一份汇总复盘（Guardian/危机/Top10/持仓已并入）
RECAP_LATEST="${RECAP_DIR}/daily_recap_latest.md"
if [[ -f "${RECAP_LATEST}" ]]; then
  open "${RECAP_LATEST}" 2>/dev/null || true
elif [[ -n "${RECAP_MD}" ]]; then
  open "${RECAP_MD}" 2>/dev/null || true
fi
echo "唯一必读: ${RECAP_LATEST:-$RECAP_MD}"

echo ""
echo "  归档非每日 output …"
"${PYTHON}" output_cleanup.py --keep-recap-days "${KEEP_RECAP_DAYS:-1}" || true

echo ""
if [[ ${SAT_EXIT} -ne 0 || ${CHAIN_EXIT:-0} -ne 0 || ${HERMES_EXIT:-0} -ne 0 || ${HERMES_AGENT_EXIT:-0} -ne 0 || ${RERUN_EXIT:-0} -ne 0 ]]; then
  echo "完成（部分步骤有错误，见上方日志）。"
else
  echo "完成。"
fi
read -r -p "按回车键关闭…" _
