#!/usr/bin/env bash
# 审计透镜周更刷新器（audit-only，永不阻塞主流程）
#
# 背景：run_daily_decision.sh 快速链（~90s）跳过了完整主链 run_v2_signal_daily.command
# 的 15 个审计透镜，这些产出会停止更新。但完整主链单次 ≈23 小时（主要是
# VeighNa 全量 CTA 回测），无法每日跑。本脚本只跑透镜本身，按周补更。
#
# 设计原则（对齐项目"让错误不静默"）：
#   1. 脚本缺失 ≠ 跳过。缺失必须显式报「缺失」，不能像主链那样
#      `|| EXIT=$?` 后打印一句没人看的警告就当成功。
#   2. 每个透镜带超时，卡住的透镜不会拖死整轮。
#   3. 任何单个透镜失败都不影响其它透镜，也不影响退出码语义：
#      退出码 0 = 本轮跑完（不代表全部成功）；详见末尾汇总表。
#   4. 默认不跑 VeighNa（20h+ 量级），需显式 LENS_VEIGHNA=1 开启。
#
# 用法：
#   bash refresh_audit_lenses.sh              # 跑默认启用的透镜
#   bash refresh_audit_lenses.sh --all        # 含默认关闭的（TradingAgents / VeighNa）
#   LENS_VEIGHNA=1 bash refresh_audit_lenses.sh
#
set -uo pipefail

cd "$(dirname "$0")" || exit 1

if [[ -x ".venv/bin/python" ]]; then
  PY=".venv/bin/python"
elif [[ -n "${PYTHON:-}" ]]; then
  PY="${PYTHON}"
else
  PY="python3"
fi

ALL=0
[[ "${1:-}" == "--all" ]] && ALL=1

LOG_DIR="/tmp/audit_lens_$(date +%Y%m%d_%H%M%S)"
mkdir -p "${LOG_DIR}"

# name|脚本路径|超时秒|默认是否启用(1/0)
LENSES=(
  "github_ai_trader|feedback/github_ai_trader_lens.py|600|1"
  "kronos_forecast|feedback/kronos_forecast_lens.py|900|1"
  "a_stock_ml|feedback/a_stock_ml_lens.py|600|1"
  "ml_rank|feedback/ml_rank_lens.py|900|1"
  "limitup_t1|feedback/limitup_t1_lens.py|1200|1"
  "banhou_radar|-m limitup_continuation.banhou_radar_daily|900|1"
  "trading_agents|feedback/trading_agents_lens.py|1800|0"
  "sell_counterfactual|feedback/sell_counterfactual_lens.py|600|1"
  "external_systems|external_systems_lens.py|600|1"
  "us_peer|feedback/us_peer_lens.py|900|1"
)

echo "=================================================================="
echo "  审计透镜周更刷新 · $(date '+%Y-%m-%d %H:%M:%S')"
echo "  解释器: ${PY}   模式: $([[ ${ALL} -eq 1 ]] && echo '全部' || echo '默认')"
echo "=================================================================="
echo

RESULTS=()
N_OK=0; N_FAIL=0; N_MISSING=0; N_SKIP=0

for entry in "${LENSES[@]}"; do
  IFS='|' read -r name script timeout enabled <<< "${entry}"

  # 脚本缺失检测：这是本脚本存在的理由之一
  if [[ "${script}" == -m\ * ]]; then
    mod="${script#-m }"
    probe="${mod//.//}"
    if [[ ! -f "${probe}.py" && ! -f "${probe}/__init__.py" ]]; then
      printf "  %-22s ⚠️ 模块缺失：%s\n" "${name}" "${mod}"
      RESULTS+=("${name}|缺失|模块不存在 ${mod}|0s")
      N_MISSING=$((N_MISSING+1))
      continue
    fi
  elif [[ ! -f "${script}" ]]; then
    printf "  %-22s ⚠️ 脚本缺失：%s\n" "${name}" "${script}"
    RESULTS+=("${name}|缺失|脚本不存在 ${script}|0s")
    N_MISSING=$((N_MISSING+1))
    continue
  fi

  if [[ "${enabled}" != "1" && "${ALL}" != "1" ]]; then
    printf "  %-22s ⊘ 默认关闭（--all 开启）\n" "${name}"
    RESULTS+=("${name}|跳过|默认关闭|0s")
    N_SKIP=$((N_SKIP+1))
    continue
  fi

  T0=$(date +%s)
  log="${LOG_DIR}/${name}.log"
  if [[ "${script}" == -m\ * ]]; then
    timeout "${timeout}" "${PY}" ${script} > "${log}" 2>&1
  else
    timeout "${timeout}" "${PY}" "${script}" > "${log}" 2>&1
  fi
  rc=$?
  T1=$(date +%s)
  dur=$((T1-T0))

  if [[ ${rc} -eq 0 ]]; then
    printf "  %-22s ✓ 完成（%ss）\n" "${name}" "${dur}"
    RESULTS+=("${name}|成功|-|${dur}s")
    N_OK=$((N_OK+1))
  elif [[ ${rc} -eq 124 ]]; then
    printf "  %-22s ⏱ 超时 >%ss（已终止，见 %s）\n" "${name}" "${timeout}" "${log}"
    RESULTS+=("${name}|超时|>${timeout}s|${dur}s")
    N_FAIL=$((N_FAIL+1))
  else
    printf "  %-22s ✗ 失败 rc=%s（%ss，见 %s）\n" "${name}" "${rc}" "${dur}" "${log}"
    RESULTS+=("${name}|失败|rc=${rc}|${dur}s")
    N_FAIL=$((N_FAIL+1))
  fi
done

echo
echo "=================================================================="
echo "  汇总：成功 ${N_OK} · 失败 ${N_FAIL} · 缺失 ${N_MISSING} · 跳过 ${N_SKIP}"
echo "=================================================================="
printf "  %-22s %-8s %-22s %s\n" "透镜" "状态" "说明" "耗时"
echo "  --------------------------------------------------------------"
for r in "${RESULTS[@]}"; do
  IFS='|' read -r name st note dur <<< "${r}"
  printf "  %-22s %-8s %-22s %s\n" "${name}" "${st}" "${note}" "${dur}"
done
echo
if [[ ${N_MISSING} -gt 0 ]]; then
  echo "  ⚠️ 有 ${N_MISSING} 个透镜脚本缺失 —— 主链对它们是「非阻塞跳过」，"
  echo "     所以整链会照常报成功。缺失不等于无风险，不等于无需关注。"
fi
if [[ ${N_FAIL} -gt 0 ]]; then
  echo "  ⚠️ 有 ${N_FAIL} 个透镜本轮失败，日志目录：${LOG_DIR}"
fi
echo "  日志目录：${LOG_DIR}"
echo
echo "  全部为 audit-only 透镜：不进 score_v3 主分，失败不影响交易决策链。"
exit 0
