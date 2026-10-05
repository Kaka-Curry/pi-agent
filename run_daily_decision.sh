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
#    0. minute_catchup.sh      — 分钟线补跑（**仅落后时**触发；后台启动 cron_minute_fetch.sh，
#        不阻塞主链。2026-09-20 新增：09-18 因 cron 未触发导致 1min 断更 5 个交易日）
#    1. refresh_prices.py      — 账本价格对齐到最新收盘（先刷，保证 Guardian 用新价）
#    2. daily_core.py          — 行情/因子/打分（核心主分 score_v3）
#    2b. decision_queue.py --apply — 自动默认开关求值（登记表里已授权的条目在此置位；
#        无授权则 0 条、零副作用）。必须早于 step 3：step 3 会生成 monday_e_plan.json，
#        而该产物读这些开关
#    2c. pit_snapshot_daily.sh --stage=pool    — PIT 母池快照推进（POOLSNAP）。只增不改；
#        落后才跑（面板最新交易日 > 池链 tail 才生成）；周末/节假日自动跳过、**不写 .FAILED**
#    2d. pit_snapshot_daily.sh --stage=ranking — PIT 排名快照推进（RANKSNAP，目标日＝池链 tail）。
#        2026-09-21 Kaka 授权纳入主链：长期组合页 L1 的 rank/score 证据取自 RANKSNAP，
#        此前需手工跑 ⇒ 漏跑一天页面 rank/score 就**静默停在上一交易日**（看起来完全正常）
#    3. daily_core.py          — 复盘生成
#    4. refresh_sector_momentum.py — 板块动量实时化（读 data/input_data_with_factors.csv）
#    5. generate_position_action_plan.py — 持仓操作建议
#       （内部 ensure 象限矩阵 trend_fund_pipeline.py → 产出
#         trend_fund_matrix.csv / trend_fund_matrix_report.md / quadrant_thresholds.json）
#    6. holdings_guardian.py   — 持仓风控灯号
#    7. market_gate.py         — 市场择时闸门
#    7b. market_env_signal.py  — 选股 alpha 环境信号（换仓节奏，非仓位开关）
#    7c. adx_paper_ab.py       — ADX overlay 影子运行（只读观测，不改主链）
#        ⚠️ 本步用 **step_shadow** 调用（2026-09-30 起）：影子步骤失败只记 WARNS，
#           不进 FAILS、不阻断 8b 发布。见下方「步骤分级」。
#    7d. chokepoint_watch_daily.py — 卡点核心低位观察表（只读观测，不改主链）
#    7e. decision_queue.py     — 待决队列渲染（只读；auto_defaults 的置位在 2b）
#    8. daily_sanity_check.py  — C1–C11 十一项自检（仅 FAIL 退出码 1，WARN 不阻塞）
#    8b. publish_latest_score_snapshot.py — 最新快照只读发布（2026-09-22 新增）：
#        把当日四个最终产物（candidate_report / ranking_snapshot / score_snapshot / run_audit）
#        指针化到 output/latest/latest_score_manifest.json，消除人工复制。
#        仅当核心日跑成功（FAILS 为空）时执行；**不参与 FAILS、不改本链退出码**；
#        失败/陈旧/降级留痕 output/audit/daily_publish_<日期>.json。
#        run_audit 的 FAIL 按**降级白名单**裁决（白名单在 data/latest_snapshot_policy.json，
#        不在脚本里）：FAIL 全在白名单内 → DEGRADED 放行；任一不在 → FAILED 拒发。
#        停用：LATEST_SNAPSHOT_PUBLISH_ENABLED=0 ｜ 零容忍：LATEST_SNAPSHOT_STRICT=1
#        换策略：LATEST_SNAPSHOT_POLICY=/path/to/policy.json
#
#  步骤分级（2026-09-30 新增，修「影子步骤阻断生产发布」）：
#    · **核心步骤**（step）：失败 → 进 FAILS → 8b 发布闸门关闭（保守，正确）。
#    · **影子步骤**（step_shadow）：标注「只读观测 / audit-only / 影子运行」的透镜，
#      失败 → 只进 WARNS，**不阻断 8b**。
#    为什么必须分级：实测 2026-09-17 起 7c（ADX overlay 影子运行）每日必挂，
#    它虽只是 audit-only 透镜，却同样写进 FAILS ⇒ 8b 被判「核心步骤失败」而跳过 ⇒
#    `output/latest/` 从 2026-09-24 起**静默冻结 4 个交易日**，无人告警。
#    这违反「透镜/anchor-only 不得阻塞主链」原则，属门控粒度缺陷。
#    ⚠️ 只有 SHADOW_STEPS 里**显式声明**的步骤才允许用 step_shadow 调用；
#       否则立即 exit 2（防止有人把核心检查悄悄降级成影子 —— 那等于拆掉门禁）。
#
#  用法：
#    ./run_daily_decision.sh                            # 正常跑（含 step 0 分钟线补跑）
#    ./run_daily_decision.sh --no-download              # 跳过行情下载（数据已更新时）
#    ./run_daily_decision.sh --no-download --from-step=3
#    ./run_daily_decision.sh --from-step=1              # 跳过 step 0（不想让它检查分钟线时）
#        # 断点续跑：跳过 step 1/2，从 step 3 起（自检 step 8 仍照跑）
#        # 用途（2026-09-15 新增）：本链被外部超时/kill 打断后补救，
#        # 避免重跑已完成的慢步骤（step 2 财务池全刷实测 ~10min）。
#        # ⚠️ 被跳过的步骤其 /tmp/daily_decision_step_<n>.log **保持旧内容**，
#        #    排查时不能把「日志很旧」当成「本步失败」——要看本脚本横幅里的跳过标记。
#
#  同任务互斥（铁律 96，2026-09-15 新增）：
#    · 同时只允许 1 个实例；冲突时**拒绝启动**，退出码 3，不写任何产物；
#    · 僵尸锁（持有者进程已死，多为上次被外部 kill）自动接管并出声；
#    · 每次 RUN / REFUSED / STALE / FORCE 都记账到
#      output/.locks/daily_decision_attempts.log；
#    · 强制并行（仅在确知后果时）：FORCE_RUN=1 ./run_daily_decision.sh ...
#
#  退出码：0=全步成功且自检无 FAIL ｜ 1=有**核心**步失败或自检 FAIL ｜ 3=被互斥锁拒绝
#          （影子步骤失败只记 WARNS，**不改退出码、不阻断 8b**）
#
#  设计原则：任一步失败都继续记录，但最后自检出现 FAIL → 退出码 1，
#            让调用方（自动化任务）能感知并把告警推给用户。
#            ⚠️ WARN **不**阻塞（2026-09-14 C2 分级后）：audit-only 透镜的分类法
#            缺口只告警，不再让整条链判失败、触发对缺口毫无作用的重跑。
#            ⚠️ 同理（2026-09-30）：影子步骤失败也只告警 —— 但**必须打印出来**，
#            否则从「阻断发布」变成「静默失败」是更坏的交换。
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
FROM_STEP=0
#          ↑ 2026-09-20：新增 step 0（分钟线补跑）后，默认起点必须同步为 0，
#            否则默认跑会**静默跳过 step 0**（提交前已考虑：这是本脚本最忌讳的形态）。
ORIG_ARGS="$*"   # ← 必须在下面的 while/shift 之前抓走，否则 shift 完就变成空串
#               （互斥锁台账要记录「本次是带什么参数启动的」，空串会让事后归因失去信息）
# ⚠️ 必须用 `while shift`，**不能**用 `for ((i=0; i<${#_args[@]}; i++))` + `${_args[$i]}`：
#   数组下标语法是 shell 相关的 —— bash 从 0 起、**zsh 从 1 起**。本脚本 shebang 是 bash，
#   但 launchd / 定时器 / cron 常写成 `zsh script.sh` 直接调 ⇒ 在 zsh 下 `${_args[0]}`
#   未定义，配合 `set -u` 直接以 `parameter not set` 退出。
#   2026-09-15 实测：launchd（plist 里写 `/bin/zsh`）一挂上就报
#   `run_daily_decision.sh:97: _args[$i]: parameter not set`，整链根本没起来。
#   ⇒ 参数解析必须与解释器无关（铁律 100）。
while [[ $# -gt 0 ]]; do
  _a="$1"
  case "${_a}" in
    --no-download) DOWNLOAD_FLAG="--skip-download" ;;
    --from-step=*) FROM_STEP="${_a#*=}" ;;
    --from-step) if [[ $# -ge 2 ]]; then FROM_STEP="$2"; shift; fi ;;
    *) echo "⚠️ 未识别参数已忽略: ${_a}" ;;
  esac
  shift
done
# 步骤标签全集。用于校验 --from-step：**非本表取值一律硬报错**。
# ⚠️ 新增/删除步骤时必须同步这里；不同步的后果是「合法步骤被判非法」→ 直接退出码 2，
#    属**响亮失败**（可以，但不许反过来变成静默放行）。
KNOWN_STEPS="0 1 2 2a 2b 2c 2d 3 4 5 6 7 7b 7c 7d 7e 8 8b"
SHADOW_STEPS_DEFAULT="7c"

# ── 清单机器化（2026-10-06）：步骤号全表 + 影子白名单从 manifest 读，收口到一处。
#   manifest 缺失/解析失败 → 回退上方硬编码默认值（保证日链不因清单损坏而断）。
_CHAIN_MANIFEST="${PWD}/daily_chain_manifest.json"
SHADOW_STEPS="${SHADOW_STEPS_DEFAULT}"
if [[ -f "${_CHAIN_MANIFEST}" ]]; then
  _m=$( "${PY}" -c 'import json,sys
d=json.load(open(sys.argv[1]))
print(" ".join(d["known_steps"]))
print(" ".join(d["shadow_steps"]))' "${_CHAIN_MANIFEST}" 2>/dev/null )
  if [[ -n "${_m}" ]]; then
    _ks="$( echo "${_m}" | sed -n '1p' )"
    _ss="$( echo "${_m}" | sed -n '2p' )"
    [[ -n "${_ks}" ]] && KNOWN_STEPS="${_ks}"
    [[ -n "${_ss}" ]] && SHADOW_STEPS="${_ss}"
  fi
fi

# 把 "7e" 规整成可比较的键："0007e"；"7" -> "0007"（补零后字符串比较即可对齐）
_pad_step() {
  local s="$1" num suf
  num="${s//[!0-9]/}"
  suf="${s//[0-9]/}"
  printf '%04d%s' "${num:-0}" "${suf}"
}

_ok_step=0
for _s in ${KNOWN_STEPS}; do
  if [[ "${FROM_STEP}" == "${_s}" ]]; then _ok_step=1; fi
done
if [[ ${_ok_step} -eq 0 ]]; then
  # ★★ 2026-09-15 改：非法取值**必须硬报错**，不许「回退为 1（全部执行）」。
  #   实测事故：`--from-step=7e`（想只跑 7e+8）被静默回退成 1 ⇒ **整链从头跑了 134s**、
  #   重写当天全部产物，而调用方以为自己只跑了两步。之所以无人察觉，正因为
  #   「全部执行」本身是一个**看起来完全正常**的兜底（不是崩溃、不是空跑）。
  #   这正是铁律「兜底值不能看起来正常」的又一实例。
  echo "❌ --from-step 取值非法：${FROM_STEP:-（空）}"
  echo "   合法取值：${KNOWN_STEPS// /, }"
  echo "   拒绝回退为「全部执行」—— 打错一个字符就重跑整链会静默重写当天全部产物。"
  echo "   若确实要跑全链，请显式写 --from-step=0 或干脆不带该参数。"
  exit 2
fi
FROM_KEY="$(_pad_step "${FROM_STEP}")"

# ── 同任务互斥锁（铁律 96；2026-09-15 新增）──────────────────
# 背景（实测）：18:00 自动化因 agent 工具调用 10 分钟硬上限被切断（铁律 95），
# 触发自动重试 —— 当晚实测同一任务跑了 4~5 次，每次都从 step 1 重跑并**重写同一批产物**
# （signal_demo_all/top10、象限矩阵、财务池…），这正是「一修复数据就变」的现场来源，
# 也让排查时分不清「谁在什么时候写了什么」。
#
# 本锁语义：
#   · 同任务同时只允许 1 个实例；冲突时**拒绝启动**（exit 3）且不碰任何产物；
#   · 锁文件里的 PID 已不存在 ⇒ 判定僵尸锁（上次被 kill），**接管并出声**；
#   · 每次尝试（RUN / REFUSED / STALE / FORCE）都追加到 attempts 台账，便于事后归因。
#   强制并行：FORCE_RUN=1 ./run_daily_decision.sh ...
LOCK_DIR="${PWD}/output/.locks"
LOCK_FILE="${LOCK_DIR}/daily_decision.lock"
ATTEMPT_LOG="${LOCK_DIR}/daily_decision_attempts.log"
mkdir -p "${LOCK_DIR}" 2>/dev/null || true
_log_attempt() { printf '%s | %-9s | pid=%-6s | %s\n' \
  "$(date '+%F %T')" "$1" "$2" "$3" >> "${ATTEMPT_LOG}" 2>/dev/null || true; }

FORCE_RUN="${FORCE_RUN:-0}"
_locked=0
if [[ "${FORCE_RUN}" == "1" ]]; then
  echo "⚠️ FORCE_RUN=1 —— 跳过互斥锁检查（并行写同一批产物，谨慎使用）"
  _log_attempt "FORCE" "$$" "${ORIG_ARGS}"
else
  if [[ -f "${LOCK_FILE}" ]]; then
    _old_pid="$(head -1 "${LOCK_FILE}" 2>/dev/null | tr -dc '0-9')"
    _old_desc="$(sed -n '2p' "${LOCK_FILE}" 2>/dev/null)"
    # ⚠️ 必须排除 0/1：`kill -0 0` 表示「向当前进程组发信号 0」，恒成功
    #    ⇒ PID=0 会被误判成「锁持有者仍存活」，把互斥锁变成永久死锁。
    if [[ -n "${_old_pid}" && "${_old_pid}" -gt 1 ]] && kill -0 "${_old_pid}" 2>/dev/null; then
      _old_cmd="$(ps -p "${_old_pid}" -o command= 2>/dev/null | cut -c1-100)"
      echo "❌ 已有主链在跑，拒绝并发启动（exit 3）"
      echo "   PID ${_old_pid}  ${_old_desc}"
      echo "   ${_old_cmd}"
      echo "   本次不写任何产物。确需强制并行：FORCE_RUN=1 $0 ${ORIG_ARGS}"
      _log_attempt "REFUSED" "$$" "held_by=${_old_pid} args=${ORIG_ARGS}"
      exit 3
    fi
    echo "⚠️ 发现僵尸锁（PID ${_old_pid:-?} 已不存在）——接管继续"
    echo "   上次运行很可能是被外部 kill 的（见铁律 95：agent 工具调用 10 分钟上限）"
    _log_attempt "STALE" "$$" "dead_pid=${_old_pid:-?} args=${ORIG_ARGS}"
  fi
  printf '%s\n%s\n' "$$" "$(date '+%F %T') args=${ORIG_ARGS}" > "${LOCK_FILE}"
  _locked=1
  trap 'if [[ "${_locked}" == "1" ]]; then rm -f "${LOCK_FILE}" 2>/dev/null; fi' EXIT INT TERM
  _log_attempt "RUN" "$$" "${ORIG_ARGS}"
fi

START=$(date +%s)
FAILS=()   # 核心步骤失败 → 关 8b 发布闸门 + 本链退出码 1
WARNS=()   # 影子步骤失败 → 只告警，**不关闸门、不改退出码**（2026-09-30 新增）

# 允许用 step_shadow 调用的步骤白名单（空 = 一个都不许）。
# ⚠️ 这是**防降级护栏**：没有它，任何人改一行 `step` → `step_shadow` 就能把
#    核心检查静默降级成"只告警"，那等于拆掉门禁。未声明的步骤用 step_shadow
#    调用 → 立即 exit 2（响亮失败，不静默放行）。
# 现有成员：7c＝ADX overlay paper A/B（标注「影子运行 / 只读观测」，见 ADX_INCREMENTAL_2026-09-05.md）。
# SHADOW_STEPS 已在清单机器化段（KNOWN_STEPS 定义处）从 manifest 读取 + 硬编码回退，此处不再重复定义。

# 真正的执行体。kind ∈ {core, shadow}，只影响「失败往哪个数组里记」。
_run_step() {
  local kind="$1"; shift
  local n="$1"; shift
  local desc="$1"; shift
  local nkey
  nkey="$(_pad_step "${n}")"
  if [[ "${kind}" == "shadow" ]]; then
    case " ${SHADOW_STEPS} " in
      *" ${n} "*)
        # 影子步骤也必须能被 --from-step 精确跳过，语义与核心步骤一致
        ;;
      *)
        echo "❌ step_shadow 被用于未声明的步骤 [${n}]：${desc}"
        echo "   影子步骤只能来自 SHADOW_STEPS（现有：${SHADOW_STEPS:-（空）}）。"
        echo "   若确需把它降级为只告警，请先改 SHADOW_STEPS 并在本文件头部说明理由——"
        echo "   不许用一行改动把核心检查静默降级成透镜。"
        exit 2
        ;;
    esac
  fi
  # --from-step=N：断点续跑。用于本链被外部超时/kill 后补救，避免重跑已完成的慢步骤。
  # 用「补零 + 字母后缀」的键做比较，使 --from-step=7e 能精确只跑 7e 之后的步骤
  # （旧的纯数字比较下 7b/7c/7d/7e 全等价于 7，无法单独从 7e 起跑）。
  if [[ "${nkey}" < "${FROM_KEY}" ]]; then
    echo ""
    echo "──────────────────────────────────────────"
    echo "[$n] ${desc}  ⏭ 跳过（--from-step=${FROM_STEP}）"
    return 0
  fi
  local t0=$(date +%s)
  echo ""
  echo "──────────────────────────────────────────"
  echo "[$n] ${desc}"
  echo "──────────────────────────────────────────"
  if "$@" >"/tmp/daily_decision_step_${n}.log" 2>&1; then
    echo "  ✓ 完成（$(( $(date +%s) - t0 ))s）"
  else
    local rc=$?
    if [[ "${kind}" == "shadow" ]]; then
      # 只告警：不关 8b 闸门、不改退出码，但**必须出声**（否则等于换成静默失败）
      echo "  ⚠ 影子步骤失败（退出码 ${rc}）— audit-only，**不阻断发布**"
      echo "     日志 /tmp/daily_decision_step_${n}.log"
      WARNS+=("$n:${desc}")
    else
      echo "  ✗ 失败（退出码 ${rc}）— 日志 /tmp/daily_decision_step_${n}.log"
      FAILS+=("$n:${desc}")
    fi
    tail -5 "/tmp/daily_decision_step_${n}.log"
  fi
}

step() { _run_step core "$@"; }
step_shadow() { _run_step shadow "$@"; }

echo "=========================================="
echo "  每日决策链（快速版）"
echo "  启动: $(date '+%Y-%m-%d %H:%M:%S')"
echo "  Python: ${PY}"
echo "  断点续跑: --from-step=${FROM_STEP}"
echo "=========================================="

step 0 "分钟线补跑 minute_catchup.sh（落后才触发）" /bin/bash minute_catchup.sh
step 1 "账本价格对齐 refresh_prices.py" "${PY}" refresh_prices.py --sync-guardian
if [[ -n "${DOWNLOAD_FLAG}" ]]; then
  step 2 "行情/因子/打分 daily_core.py (skip-download)" "${PY}" daily_core.py --skip-download --skip-recap
else
  step 2 "行情/因子/打分 daily_core.py" "${PY}" daily_core.py --skip-recap
fi

# 2a: 全A面板推进（byday 增量拉取 → panel_long 重建），2026-09-30 事故后纳入主链。
#     **必须早于 2c/2d** —— PIT 快照的推进判据是「面板最新交易日 > 池链 tail」，
#     面板不新 ⇒ POOLSNAP/RANKSNAP 不推进 ⇒ 8b 发布以 V5_ROLE_FILE_MISSING 硬失败
#     （2026-09-30 事故：面板自 09-28 断更，output/latest/ 静默冻结 4+ 个交易日）。
#     **必须晚于 2** —— 行情日基准取 data/input_data.csv（主链 step 2 写入的事实）。
#     幂等：面板已对齐行情日则秒退；周末/节假日零成本；
#     紧急停用：PANEL_ADVANCE_DISABLED=1。
step 2a "全A面板推进 advance_all_a_panel.py（落后才跑）" "${PY}" advance_all_a_panel.py

# 2b: 自动默认开关求值。登记表 data/decision_registry.json 里 armed=true 且已到期的条目
#     在此置位（写 data/auto_defaults_state.json）。
#     **必须早于 step 3** —— step 3 的 `daily_core.py --recap-only` 会生成
#     `output/monday_e_plan.json`，而该产物要读这些开关；晚一天才生效等于没自动化。
#     无授权条目时执行 0 条、不改任何东西（可安全常驻）。
step 2b "自动默认开关求值 decision_queue.py --apply" "${PY}" decision_queue.py --apply

# 2c/2d: PIT 快照推进（POOLSNAP → RANKSNAP）—— 长期组合页 L1 的 rank/score 证据链。
#   2026-09-21 Kaka 授权纳入主链（此前需手工跑，漏跑即静默停留在上一交易日）。
#   ⚠️ 顺序不可颠倒：RANKSNAP 目标日**跟随池链 tail**，pool 必须先建；
#   ⚠️ 必须晚于 step 2：RANKSNAP 读 step 2 产出的 output/signal_demo_all.csv（score_v3）。
#   ⚠️ 幂等：已生成则跳过（快照只读、铁律拒覆盖）；周末/节假日自动秒退，不写 .FAILED。
step 2c "PIT 母池快照推进 POOLSNAP（落后才跑）" /bin/bash pit_snapshot_daily.sh --stage=pool
step 2d "PIT 排名快照推进 RANKSNAP（目标日＝池链 tail）" /bin/bash pit_snapshot_daily.sh --stage=ranking
step 3 "复盘生成 daily_core.py --recap-only" "${PY}" daily_core.py --recap-only
step 4 "板块动量刷新 refresh_sector_momentum.py" "${PY}" refresh_sector_momentum.py
step 5 "持仓操作建议 generate_position_action_plan.py" "${PY}" generate_position_action_plan.py
step 6 "持仓风控灯号 holdings_guardian.py" "${PY}" holdings_guardian.py
step 7 "市场择时闸门 market_gate.py" "${PY}" market_gate.py
step 7b "环境信号 market_env_signal.py（换仓节奏，1s）" "${PY}" market_env_signal.py
# 7c: ADX overlay 影子运行（**只读观测，不改主链**，见 ADX_INCREMENTAL_2026-09-05.md）
#     只跑最近 3 个交易日（新出的一天 + 2 天缓冲，防周末/数据延迟）；
#     log 是幂等累加的，重复跑同一天不会覆盖已成交记录。
#     ⚠️ 用 step_shadow：本步是 audit-only 透镜，失败**不得**阻断 8b 发布
#        （2026-09-30 修 —— 此前它每日失败却把 latest 冻结了 4 个交易日）。
if [[ -x ".venv/bin/python" ]]; then PY_PAPER=".venv/bin/python"; else PY_PAPER="${PY}"; fi
step_shadow 7c "ADX overlay paper A/B（影子运行，~20s）" "${PY_PAPER}" adx_paper_ab.py --days 3
# 7d: Chokepoint 卡点核心低位观察表（**只读观测，不改主链**，无 lightgbm 依赖）
#     复用 chokepoint_model.py 因子口径，对 Serenity 159 只重算低位买点信号
step 7d "卡点核心低位观察表 chokepoint_watch_daily.py（只读）" "${PY}" chokepoint_watch_daily.py

# 7e: 待决队列（只读渲染）。把「等你拍板」的条目收成一屏：今日自动了什么 /
#     到点未授权什么 / 还需你看什么 / 下一到期什么时候。产物 output/decision_queue_<日期>.md
#     **只渲染不置位**（置位在 step 2b）；本步不改任何决策输入。
step 7e "待决队列 decision_queue.py（只读渲染）" "${PY}" decision_queue.py

# ---- 自检（强制，失败即退出码 1）----
echo ""
echo "──────────────────────────────────────────"
echo "[8] 每日自检 daily_sanity_check.py"
echo "──────────────────────────────────────────"
"${PY}" daily_sanity_check.py
SANITY_EXIT=$?

# ---- 8b: 最新快照发布（只读指针化 · 消除人工复制候选/评分/排名文件）----
#  2026-09-22 新增（DAILY-SCORE-LATEST-MANIFEST-PUBLISHER-20260922）。
#  作用：把当日**已生成**的四个最终产物指针化到 output/latest/：
#        candidate_report / ranking_snapshot / score_snapshot / run_audit
#        → output/latest/latest_score_manifest.json（.tmp → fsync → rename 原子发布）
#  纪律（逐条对应任务书）：
#    · **只读输入**：不生成评分、不写回主链、不改历史日期快照、不产生交易指令、不调用 Hermes；
#    · **仅当核心日跑成功时执行**：FAILS 非空 → 跳过；latest 保持上一个 SUCCESS 不变；
#    · **不改本链退出码**：发布是辅助步骤，失败只告警 —— 否则「指针没更新」会被
#      升级成整链失败，掩盖真正的核心步故障（失败留痕见 output/audit/）；
#    · 失败/陈旧/降级一律写入 output/audit/daily_publish_<日期>.json（含输入文件哈希）；
#    · run_audit 的 FAIL 按**降级白名单**裁决（白名单在配置文件
#      data/latest_snapshot_policy.json，**不硬编码在脚本里**，可换 LATEST_SNAPSHOT_POLICY）：
#        FAIL id 全部 ∈ 白名单        → 允许发布，status=DEGRADED（caveat 列出 FAIL 明细）
#        存在任一不在白名单的 FAIL    → 拒绝发布，status=FAILED，latest 保留上一次成功快照
#        白名单不可读 / FAIL 无法枚举 → 拒绝发布（fail-closed，绝不静默放行）
#    · 要零容忍（忽略白名单，任何 FAIL 都拒发）：LATEST_SNAPSHOT_STRICT=1
#      要停用本步：LATEST_SNAPSHOT_PUBLISH_ENABLED=0
#  手动 dry-run（完全只读，不落盘）：
#    "${PY}" scripts/publish_latest_score_snapshot.py --as-of <日期> --dry-run
if [[ "$(_pad_step 8b)" < "${FROM_KEY}" ]]; then
  echo ""
  echo "──────────────────────────────────────────"
  echo "[8b] 最新快照发布  ⏭ 跳过（--from-step=${FROM_STEP}）"
elif [[ ${#FAILS[@]} -ne 0 ]]; then
  echo ""
  echo "──────────────────────────────────────────"
  echo "[8b] 最新快照发布  ⏭ 跳过（核心步骤失败：${FAILS[*]}）"
  echo "     纪律「仅当核心日跑成功时执行」；output/latest/ 保持上一个 SUCCESS 不变。"
  echo "     （影子步骤失败不计入本闸门；见顶部「步骤分级」）"
elif [[ "${LATEST_SNAPSHOT_PUBLISH_ENABLED:-1}" != "1" ]]; then
  echo ""
  echo "[8b] 最新快照发布  ⏭ 已停用（LATEST_SNAPSHOT_PUBLISH_ENABLED=${LATEST_SNAPSHOT_PUBLISH_ENABLED}）"
else
  echo ""
  echo "──────────────────────────────────────────"
  echo "[8b] 最新快照发布 publish_latest_score_snapshot.py（只读指针化）"
  echo "──────────────────────────────────────────"
  _SNAP_ARGS=(--as-of "$(date +%Y%m%d)")
  if [[ "${LATEST_SNAPSHOT_STRICT:-0}" == "1" ]]; then _SNAP_ARGS+=(--strict); fi
  if "${PY}" scripts/publish_latest_score_snapshot.py "${_SNAP_ARGS[@]}"; then
    echo "  ✓ 最新快照已发布 → output/latest/latest_score_manifest.json"
  else
    _SNAP_RC=$?
    echo "  ⚠ 未发布（退出码 ${_SNAP_RC}）—— output/latest/ 保持上一个 SUCCESS 不变"
    echo "     审计：output/audit/daily_publish_$(date +%Y%m%d).json"
    echo "     排查：${PY} scripts/publish_latest_score_snapshot.py --as-of $(date +%Y%m%d) --dry-run"
  fi
fi

TOTAL=$(( $(date +%s) - START ))
echo ""
echo "=========================================="
echo "  完成: $(date '+%Y-%m-%d %H:%M:%S')  总耗时 ${TOTAL}s"
if [[ ${#FAILS[@]} -gt 0 ]]; then
  echo "  ⚠ 失败步骤: ${FAILS[*]}"
fi
# 影子步骤失败：必须点名（否则「不阻断发布」就退化成「静默失败」，是更坏的交换）
if [[ ${#WARNS[@]} -gt 0 ]]; then
  echo "  ⚠ 影子步骤失败（audit-only，未阻断发布）: ${WARNS[*]}"
  echo "     处置：只看不修也行（透镜不进主链），但要确认它不是**永久**失败——"
  echo "     永久失败等于该透镜白跑，应修代码或从 SHADOW_STEPS 摘掉。"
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
# 象限摘要（趋势×财务）—— 切点口径 + A 象限 + L 标记（2026-09-15 新增）
# 由来：象限报告此前是 write-only（无消费方）⇒ 「不可见」换成了「可见但没人看」。
#       这里把它接到每日阅读路径上，让**切点口径与象限构成**每天出现在收尾摘要里。
if [[ -f output/quadrant_thresholds.json ]]; then
  "${PY}" - <<'PYEOF' 2>/dev/null || echo "  [象限] 摘要解析失败，详见 output/trend_fund_matrix_report.md"
import json
from pathlib import Path

import pandas as pd

thr = json.load(open("output/quadrant_thresholds.json", encoding="utf-8"))
src = thr.get("source")
src_txt = (
    f"池内分位 n={thr.get('n_pool', '?')} 数据日 {thr.get('as_of') or '—'}"
    if src == "pool_quantile"
    else "⚠️ 常量回退（池样本不足，两轴可能不对称）"
)
print(
    f"  象限: 趋势 {thr['trend_mid']:.2f}/{thr['trend_high']:.2f} · "
    f"业绩 {thr['fund_mid']:.0f}/{thr['fund_strong']:.0f} ｜ {src_txt}"
)
p = Path("output/trend_fund_matrix.csv")
if p.exists():
    df = pd.read_csv(p, encoding="utf-8-sig")
    df.columns = [c.lstrip("\ufeff") for c in df.columns]
    n = len(df)
    a = int((df["quadrant_label"] == "A_core_trend_fund").sum()) if "quadrant_label" in df.columns else 0
    turn = int(df["turnaround_flag"].astype(bool).sum()) if "turnaround_flag" in df.columns else 0
    print(f"        A 象限 {a}/{n} 只（{100 * a / n:.1f}%）｜L 强业绩·趋势转机 {turn} 只")
    if a:
        top = df[df["quadrant_label"] == "A_core_trend_fund"].head(5)
        names = "、".join(str(r.get("name") or r["ts_code"]) for _, r in top.iterrows())
        print(f"        A 前 5: {names}")
    print("        详见 output/trend_fund_matrix_report.md")
PYEOF
fi
if [[ ${SANITY_EXIT} -ne 0 ]]; then
  echo "  🔴 自检未通过（退出码 ${SANITY_EXIT}）— 报告不可用于决策"
else
  echo "  ✓ 自检通过"
fi
echo "=========================================="

exit $(( SANITY_EXIT ))
