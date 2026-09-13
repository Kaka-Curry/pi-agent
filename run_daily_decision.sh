#!/bin/bash
# ============================================================
#  每日决策链（快速版）— 只跑决策必需步骤，末尾强制自检
# ============================================================
#  背景：run_v2_signal_daily.command 默认会跑 15 个非审计透镜
#        （TradingAgents 侧车 / Kronos 预测 / 涨停T-1采集 / 板后雷达
#         / VeighNa 全量 CTA 回测 …），实测单次 ~23 小时，
#        导致 08:00 排期永远拿不到当日数据 → 信号滞后一天。
#
#  本脚本只保留决策最小集。慢审计仍跳过；延续透镜 / 卖出反事实
#  在 daily_core recap 里跑（本地读文件，跳过会静默过期）。
#  完整主链：run_v2_signal_daily.command。权威顺序：daily_core.py 文件头。
#
#  流程：
#    1. refresh_prices.py      — 账本价格对齐到最新收盘（先刷，保证 Guardian 用新价）
#    2. daily_core.py          — 行情/因子/打分（核心主分 score_v3）
#    3. daily_core.py          — 复盘生成
#    4. refresh_sector_momentum.py — 板块动量实时化（读 data/input_data_with_factors.csv）
#    5. generate_position_action_plan.py — 持仓操作建议
#    6. holdings_guardian.py   — 持仓风控灯号
#    7. market_gate.py         — 市场择时闸门
#    7b. market_env_signal.py  — 选股 alpha 环境信号（换仓节奏，非仓位开关）
#    7c. adx_paper_ab.py       — ADX overlay 影子运行（只读观测，不改主链）
#    8. daily_sanity_check.py  — 6 项自检（失败退出码 1）
#
#  用法：
#    ./run_daily_decision.sh              # 正常跑
#    ./run_daily_decision.sh --no-download # 跳过行情下载（数据已更新时）
#
#  设计原则：任一步失败都继续记录，但最后自检失败 → 退出码 1，
#            让调用方（自动化任务）能感知并把告警推给用户。
# ============================================================

set -uo pipefail   # 不用 -e：单步失败不中断，统一在末尾汇总

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${SCRIPT_DIR}" || exit 1

PROJECT_DIR="/Users/kaka/stock 0518/adaptive_factor_search"
[[ -f "${PROJECT_DIR}/daily_core.py" ]] && cd "${PROJECT_DIR}"

if [[ -x "/Users/kaka/miniconda3/bin/python" ]]; then
  PY="/Users/kaka/miniconda3/bin/python"
else
  PY="python3"
fi

# 跳过全部审计/实验类组件（与 run_v2_signal_daily.command 的环境变量同名）
export SKIP_SATELLITE=1
export SKIP_CHAIN_REVIEW=1
export SKIP_HERMES_BRIEF=1
export SKIP_ARM_PROMOTION=1
export PHASE3_ARM_PROMOTION=0
export SKIP_HERMES_AGENT=1
export SKIP_HERMES_APPLY=1
export HERMES_PHASE2=0
export RUN_VEIGHNA=0                    # 不做 CTA 回测（耗时小时级）
export SKIP_GITHUB_AI_TRADER_LENS=1
export SKIP_EXTERNAL_SYSTEMS_LENS=1
export SKIP_KRONOS_LENS=1
export SKIP_ASTOCK_ML_LENS=1
export SKIP_ML_RANK_LENS=1
export RUN_ML_RANK_TRAIN=0
export SKIP_LIMITUP_T1_LENS=1
export SKIP_BANHOU_RADAR=1
# 延续 / 卖出反事实：recap 里跑，不要跳过（跳过会静默停在旧日）
export SKIP_LIMITUP_CONTINUATION_LENS=0
export SKIP_TRADING_AGENTS_LENS=1
export SKIP_SELL_CF_LENS=0
export SKIP_MARKET_GATE=0               # 择时闸门是决策必需，保留
export SKIP_HOLDINGS_GUARDIAN=0         # Guardian 是决策必需，保留

DOWNLOAD_FLAG=""
[[ "${1:-}" == "--no-download" ]] && DOWNLOAD_FLAG="--skip-download"

START=$(date +%s)
FAILS=()
step() {
  local n="$1"; shift
  local desc="$1"; shift
  local t0=$(date +%s)
  echo ""
  echo "──────────────────────────────────────────"
  echo "[$n] ${desc}"
  echo "──────────────────────────────────────────"
  if "$@" >"/tmp/daily_decision_step_${n}.log" 2>&1; then
    echo "  ✓ 完成（$(( $(date +%s) - t0 ))s）"
  else
    echo "  ✗ 失败（退出码 $?）— 日志 /tmp/daily_decision_step_${n}.log"
    FAILS+=("$n:${desc}")
    tail -5 "/tmp/daily_decision_step_${n}.log"
  fi
}

echo "=========================================="
echo "  每日决策链（快速版）"
echo "  启动: $(date '+%Y-%m-%d %H:%M:%S')"
echo "  Python: ${PY}"
echo "=========================================="

step 1 "账本价格对齐 refresh_prices.py" "${PY}" refresh_prices.py --sync-guardian
if [[ -n "${DOWNLOAD_FLAG}" ]]; then
  step 2 "行情/因子/打分 daily_core.py (skip-download)" "${PY}" daily_core.py --skip-download --skip-recap
else
  step 2 "行情/因子/打分 daily_core.py" "${PY}" daily_core.py --skip-recap
fi
step 3 "复盘生成 daily_core.py --recap-only" "${PY}" daily_core.py --recap-only
step 4 "板块动量刷新 refresh_sector_momentum.py" "${PY}" refresh_sector_momentum.py
step 5 "持仓操作建议 generate_position_action_plan.py" "${PY}" generate_position_action_plan.py
step 6 "持仓风控灯号 holdings_guardian.py" "${PY}" holdings_guardian.py
step 7 "市场择时闸门 market_gate.py" "${PY}" market_gate.py
step 7b "环境信号 market_env_signal.py（换仓节奏，1s）" "${PY}" market_env_signal.py
# 7c: ADX overlay 影子运行（**只读观测，不改主链**，见 ADX_INCREMENTAL_2026-09-05.md）
#     只跑最近 3 个交易日（新出的一天 + 2 天缓冲，防周末/数据延迟）；
#     log 是幂等累加的，重复跑同一天不会覆盖已成交记录。
if [[ -x ".venv/bin/python" ]]; then PY_PAPER=".venv/bin/python"; else PY_PAPER="${PY}"; fi
step 7c "ADX overlay paper A/B（影子运行，~20s）" "${PY_PAPER}" adx_paper_ab.py --days 3

# ---- 自检（强制，失败即退出码 1）----
echo ""
echo "──────────────────────────────────────────"
echo "[8] 每日自检 daily_sanity_check.py"
echo "──────────────────────────────────────────"
"${PY}" daily_sanity_check.py
SANITY_EXIT=$?

TOTAL=$(( $(date +%s) - START ))
echo ""
echo "=========================================="
echo "  完成: $(date '+%Y-%m-%d %H:%M:%S')  总耗时 ${TOTAL}s"
if [[ ${#FAILS[@]} -gt 0 ]]; then
  echo "  ⚠ 失败步骤: ${FAILS[*]}"
fi
# 环境信号摘要（换仓节奏，非仓位开关）——透镜失败不阻塞，但要点名
if [[ -f output/market_env_signal.json ]]; then
  "${PY}" - <<'PYEOF' 2>/dev/null || echo "  [环境信号] 摘要解析失败，详见 output/market_env_signal.json"
import json
d = json.load(open("output/market_env_signal.json", encoding="utf-8"))
env = d.get("env") or "?"
adv = d.get("advice") or "?"
vol = d.get("p_vol20")
vol_s = f"{vol:.2%}" if isinstance(vol, (int, float)) else "?"
print(f"  环境信号: {env}  p_vol20={vol_s}  → {adv}")
PYEOF
fi
# ADX overlay paper A/B 摘要（影子运行，未过门槛前不进主链）
if [[ -f data/adx_paper_ab_summary.json ]]; then
  "${PY}" - <<'PYEOF' 2>/dev/null || echo "  [ADX paper] 摘要解析失败，详见 output/adx_paper_ab.md"
import json
d = json.load(open("data/adx_paper_ab_summary.json", encoding="utf-8"))
if d.get("note"):
    print(f"  ADX paper: {d['note']}")
else:
    b, a = d["base"], d["adx"]
    s = d.get("sample", {})
    print(f"  ADX paper: base {b['mean_excess_bp']:+.0f}bp | "
          f"adx {a['mean_excess_bp']:+.0f}bp | 净差 {d['delta_net_bp']:+.0f}bp/期 ｜ "
          f"期数 {s.get('n_period_total','?')}（独立 {s.get('n_period_independent','?')}）")
    print(f"             判定门槛 = 独立样本≥8期 且 净>0 且 留一>0。"
          f"未达标**不改主链**，详见 output/adx_paper_ab.md")
PYEOF
fi
if [[ ${SANITY_EXIT} -ne 0 ]]; then
  echo "  🔴 自检未通过（退出码 ${SANITY_EXIT}）— 报告不可用于决策"
else
  echo "  ✓ 自检通过"
fi
echo "=========================================="

exit $(( SANITY_EXIT ))
