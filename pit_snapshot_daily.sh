#!/usr/bin/env bash
# ============================================================
#  每日 PIT 快照推进（POOLSNAP → RANKSNAP）
#  18:00 主链 step 2c/2d（--stage=pool / --stage=ranking）
#  20:00 launchd 兜底（--stage=both）
#  2026-09-21 Kaka 授权
# ============================================================
#  用法：
#    bash pit_snapshot_daily.sh --stage=pool      # 只推进 POOLSNAP（链 step 2c）
#    bash pit_snapshot_daily.sh --stage=ranking   # 只推进 RANKSNAP（链 step 2d）
#    bash pit_snapshot_daily.sh --stage=both      # 顺序跑两者（20:00 兜底任务用）
#
#  由来：长期组合页（L1/L2）的 rank/score 证据链取自 RANKSNAP；此前需**手工**跑
#    `scripts/snapshot_pool.py daily` + `scripts/snapshot_ranking.py daily`，
#    漏跑一天 ⇒ 页面 rank/score 静默停在上一交易日（看起来完全正常＝静默故障形态）。
#
#  ── 硬约束（每条都有事故/铁律支撑）──────────────────────────────
#  0. **前置依赖：全A面板必须新鲜**（2026-09-30 新增，见下）。面板是本脚本
#     「落后才跑」判据的**唯一依据** —— 面板断更 ⇒ PANEL_DATE 停旧日
#     ⇒ POOLSNAP/RANKSNAP 永不推进 ⇒ 8b 发布 V5_ROLE_FILE_MISSING 硬失败
#     ⇒ output/latest/ **静默冻结**（ 2026-09-24~09-30 实测冻结 4+ 个交易日）。
#     本脚本在取锁后先调 `advance_all_a_panel.py`（幂等：已对齐则秒退），
#     失败即 exit 1（面板不新时判据不可信，不得推进 PIT）；停用：PANEL_ADVANCE_DISABLED=1。
#  1. **落后才跑**：仅当「行情面板最新交易日」>「池链 tail.as_of」才推进 POOLSNAP。
#     ⚠️ 不能直接 `snapshot_pool.py daily`：它默认 as_of=today()，周末/节假日会因
#        「不是面板交易日」而**写入 .FAILED 占位文件**并退出 1 ⇒ 每个周末堆一个假失败。
#        故这里显式传**面板交易日**，且日期源与 pool_snapshot 的 require_exact_date
#        校验同源（data/all_a/panel_long.parquet），否则一样会写 .FAILED。
#
#  2. **.FAILED 是永久性的 ⇒ 绝不「早跑试试看」**：
#     `ranking_snapshot.py` 铁律 3/4 —— 同日快照**或 .FAILED** 已存在即禁止补写/回填。
#     所以若在「当日 score_v3 尚未产出」时触发一次，就会留下 .FAILED，
#     **当日快照被永久毒化**（主链稍后再跑也只会拿到「已存在」而放弃）。
#     ⇒ ranking 阶段**必须**先验「output/signal_demo_all.csv 的 trade_date == 目标日」。
#     （20:00 兜底正处在主链 step 2 可能尚未产出当日 score 的时间窗内，此闸门是必需的。）
#
#  3. **幂等 + 失败可见**：已存在 ⇒ 合法跳过（exit 0）；退出码 2 仅作**并发竞态**处理；
#     但历史 .FAILED 留痕**必须**如实报失败（exit 1），不得被「退出码 2 = 跳过」掩盖。
#
#  4. **只增不改**：不删除、不重写任何既有快照或 chain 行；RANKSNAP 目标日**跟随池链 tail**
#     ⇒ 顺序不可颠倒（pool 必须先于 ranking），且 ranking 会预检对应 POOLSNAP 存在。
#
#  互斥：`output/.locks/pit_snapshot_daily.lock.d/`（mkdir 原子占位；持有者死亡则接管）。
#        ⚠️ 不用 `pgrep -f 脚本名`：会被父进程命令行里出现的同名子串误判
#        （实测：`bash -lc "...pit_snapshot_daily.sh..."` 的父 shell 就被当成第二个实例，
#         把两个阶段全误跳过了）。
#
#  退出码：0=成功或合法跳过 ｜ 1=真失败（需人工看日志）｜ 2=环境不可判定
#  留痕：output/research/pool_pit/pit_snapshot_daily.log（每次决策都记账）
# ============================================================
set -uo pipefail

ROOT="/Users/kaka/stock 0518/adaptive_factor_search"
cd "${ROOT}" || exit 2

PY="${PY:-/Users/kaka/miniconda3/bin/python3}"
[[ -x "${PY}" ]] || PY="python3"

STAGE="both"
for _a in "$@"; do
  case "${_a}" in
    --stage=*)    STAGE="${_a#*=}" ;;
    pool|ranking|both) STAGE="${_a}" ;;
    *) echo "⚠️ 未识别参数已忽略: ${_a}" ;;
  esac
done
case "${STAGE}" in
  pool|ranking|both) ;;
  *) echo "❌ --stage 非法：${STAGE}（合法：pool | ranking | both）"; exit 2 ;;
esac

LOG="output/research/pool_pit/pit_snapshot_daily.log"
mkdir -p "$(dirname "${LOG}")" 2>/dev/null || true
_log() { printf '%s | %-7s | %s\n' "$(date '+%F %T')" "$1" "$2" | tee -a "${LOG}"; }

# ── 互斥锁（mkdir 原子；持有者已死则接管）────────────────────────────────────
LOCK_DIR="${PWD}/output/.locks/pit_snapshot_daily.lock.d"
mkdir -p "${PWD}/output/.locks" 2>/dev/null || true
if ! mkdir "${LOCK_DIR}" 2>/dev/null; then
  _old_pid="$(cat "${LOCK_DIR}/pid" 2>/dev/null | tr -dc '0-9')"
  if [[ -n "${_old_pid}" && "${_old_pid}" -gt 1 ]] && kill -0 "${_old_pid}" 2>/dev/null; then
    _log "${STAGE}" "⏭ 已有同类实例在运行（pid ${_old_pid}），跳过（不叠加第二次写入）"
    exit 0
  fi
  _log "${STAGE}" "⚠️ 发现僵尸锁（pid ${_old_pid:-?} 已不存在）——接管继续"
  rm -rf "${LOCK_DIR}" 2>/dev/null || true
  mkdir "${LOCK_DIR}" 2>/dev/null || { _log "${STAGE}" "❌ 无法取得锁，放弃"; exit 2; }
fi
printf '%s\n' "$$" > "${LOCK_DIR}/pid" 2>/dev/null || true
trap 'rm -rf "${LOCK_DIR}" 2>/dev/null || true' EXIT INT TERM

# ── 第 5 条约束（2026-09-30 新增）：本脚本的前置依赖 = 全A面板必须新鲜 ──────────
# 面板（data/all_a/panel_long.parquet）是本脚本「落后才跑」判据的**唯一依据**：
#   面板断更 ⇒ PANEL_DATE 停在旧日 ⇒ POOLSNAP/RANKSNAP 永不推进
#   ⇒ 缺 data/ranking_snapshots/RANKSNAP-<d>.parquet
#   ⇒ publish_latest_score_snapshot.py 硬失败 V5_ROLE_FILE_MISSING
#   ⇒ output/latest/ **静默冻结**（2026-09-24~09-30 实测冻结 4+ 个交易日，无人告警）。
# 主链 step 2a 已覆盖 18:00；此处覆盖 20:00 launchd 兜底（plist 直调本脚本）。
# 幂等：面板已对齐行情日 → 秒退；行情日判不出 → 跳过（不误刷、不写 .FAILED）。
# 失败即 exit 1：面板不新时「落后才跑」判据本身不可信，宁可响亮失败也不静默停旧日。
# 紧急停用：PANEL_ADVANCE_DISABLED=1
if [[ "${PANEL_ADVANCE_DISABLED:-0}" != "1" ]]; then
  _log "${STAGE}" "↺ 前置依赖：推进全A面板（落后才跑）"
  if ! "${PY}" advance_all_a_panel.py 2>&1 | tee -a "${LOG}"; then
    _log "${STAGE}" "❌ 全A面板推进失败（见上）⇒ 快照判据不可信，中止；面板不新时不得推进 PIT"
    exit 1
  fi
fi

# ── 环境探测：面板最新交易日 + 池链 tail ──────────────────────────────────────
INFO="$("${PY}" - <<'PYEOF'
import json, pathlib
root = pathlib.Path("/Users/kaka/stock 0518/adaptive_factor_search")
import pyarrow.parquet as pq
panel = pq.read_table(root / "data" / "all_a" / "panel_long.parquet", columns=["date"])
panel_date = str(panel.column("date").to_pandas().max()).replace("-", "")
chain = root / "output" / "research" / "pool_pit" / "chain.jsonl"
rows = ([json.loads(l) for l in chain.read_text(encoding="utf-8").splitlines() if l.strip()]
        if chain.exists() else [])
tail = str(rows[-1]["as_of"]) if rows else ""
print(json.dumps({"panel_date": panel_date, "tail": tail, "n_chain": len(rows)}))
PYEOF
)" || { _log "${STAGE}" "❌ 读不到面板/链（panel_long.parquet 或 chain.jsonl 不可读）"; exit 2; }

PANEL_DATE="$("${PY}" -c "import json,sys; print(json.loads(sys.argv[1])['panel_date'])" "${INFO}" 2>/dev/null || true)"
TAIL_DATE="$("${PY}" -c "import json,sys; print(json.loads(sys.argv[1])['tail'])" "${INFO}" 2>/dev/null || true)"
if [[ -z "${PANEL_DATE}" ]]; then
  _log "${STAGE}" "❌ 面板最新交易日为空 ⇒ 无法判定是否落后，跳过（不猜、不写 .FAILED）"
  exit 2
fi

# ══ pool 阶段：生成 POOLSNAP-<面板最新交易日> ═════════════════════════════════
stage_pool() {
  if [[ -n "${TAIL_DATE}" && ! "${PANEL_DATE}" > "${TAIL_DATE}" ]]; then
    _log pool "✅ 无需推进（面板 ${PANEL_DATE} ≤ 池链 tail ${TAIL_DATE}）"
    return 0
  fi
  if [[ -f "data/pool_snapshots/POOLSNAP-${PANEL_DATE}.parquet" ]]; then
    _log pool "✅ 无需推进（POOLSNAP-${PANEL_DATE} 已存在；池链尚未追平，等主链 2c）"
    return 0
  fi
  if [[ -f "data/pool_snapshots/POOLSNAP-${PANEL_DATE}.FAILED" ]]; then
    _log pool "❌ POOLSNAP-${PANEL_DATE}.FAILED 已存在（永久留痕，禁止补写）⇒ 必须人工处理，本步不重试"
    return 1
  fi
  _log pool "🚀 面板 ${PANEL_DATE} > 池链 tail ${TAIL_DATE:-（空链）} → 生成 POOLSNAP-${PANEL_DATE}"
  "${PY}" scripts/snapshot_pool.py daily --as-of "${PANEL_DATE}" 2>&1 | tee -a "${LOG}"
  local rc="${PIPESTATUS[0]}"
  if [[ "${rc}" -eq 0 ]]; then
    _log pool "✓ POOLSNAP-${PANEL_DATE} 已生成"; return 0
  elif [[ "${rc}" -eq 2 ]]; then
    _log pool "⏭ POOLSNAP-${PANEL_DATE} 已存在（并发竞态）→ 合法跳过"; return 0
  fi
  _log pool "❌ POOLSNAP-${PANEL_DATE} 失败（退出码 ${rc}，可能已落 .FAILED）— 详见 ${LOG}"
  return 1
}

# ══ ranking 阶段：生成 RANKSNAP-<池链 tail> ═══════════════════════════════════
stage_ranking() {
  # ★ 2026-10-05 修（D 类，kaka 授权）：重新探测池链 tail。
  #   此前 stage_ranking 用脚本开头的旧 TAIL_DATE，导致 --stage=both 时
  #   stage_pool 刚推进池链、ranking 却仍按旧 tail 判「已存在」而跳过
  #   ⇒ RANKSNAP 漏排（09-23/25/29 缺日的根因）。改为运行时重读 pool_pit/chain.jsonl，
  #   使 ranking 始终跟随 stage_pool 推进后的最新 tail。幂等：单跑 --stage=ranking 时 chain 未变，行为不变。
  TAIL_DATE="$("${PY}" - <<'PYEOF'
import json, pathlib
chain = pathlib.Path("/Users/kaka/stock 0518/adaptive_factor_search/output/research/pool_pit/chain.jsonl")
rows = ([json.loads(l) for l in chain.read_text(encoding="utf-8").splitlines() if l.strip()]
        if chain.exists() else [])
print(str(rows[-1]["as_of"]) if rows else "")
PYEOF
)"
  if [[ -z "${TAIL_DATE}" ]]; then
    _log ranking "❌ 池链为空 ⇒ RANKSNAP 无可跟随目标日（应先跑 --stage=pool）"
    return 2
  fi
  if [[ -f "data/ranking_snapshots/RANKSNAP-${TAIL_DATE}.parquet" ]]; then
    _log ranking "✅ 无需推进（RANKSNAP-${TAIL_DATE} 已存在；池链 tail=${TAIL_DATE}）"
    return 0
  fi
  if [[ -f "data/ranking_snapshots/RANKSNAP-${TAIL_DATE}.FAILED" ]]; then
    _log ranking "❌ RANKSNAP-${TAIL_DATE}.FAILED 已存在（永久留痕，禁止补写）⇒ 必须人工处理，本步不重试"
    return 1
  fi
  if [[ ! -f "data/pool_snapshots/POOLSNAP-${TAIL_DATE}.parquet" ]]; then
    _log ranking "❌ 池链 tail=${TAIL_DATE} 但 POOLSNAP-${TAIL_DATE}.parquet 缺失（链/文件不一致）→ 不生成错日快照"
    return 1
  fi
  # ★ 约束 2：score 产物必须**就是目标日**，否则一次盲跑即永久毒化当日快照
  local score_state
  score_state="$("${PY}" - "${TAIL_DATE}" <<'PYEOF'
import pathlib, sys
tail = sys.argv[1]
p = pathlib.Path("/Users/kaka/stock 0518/adaptive_factor_search/output/signal_demo_all.csv")
if not p.exists():
    print("MISSING"); raise SystemExit(0)
try:
    import pandas as pd
    df = pd.read_csv(p, usecols=["trade_date"])
except Exception as exc:                      # noqa: BLE001
    print(f"READ_ERROR:{type(exc).__name__}"); raise SystemExit(0)
dates = {str(x).replace("-", "").strip() for x in df["trade_date"].astype(str).unique()}
print("READY" if dates == {tail} else "STALE:" + ",".join(sorted(dates)))
PYEOF
)" || score_state="UNKNOWN"

  if [[ "${score_state}" != "READY" ]]; then
    # 合法跳过（**不是**失败）：此刻主链 step 2 尚未产出当日 score_v3。
    # 绝不能强行跑 —— 会落 .FAILED 并**永久毒化**当日快照（见脚本头 约束 2）。
    _log ranking "⚠️ 跳过：当日 score_v3 尚未就绪（trade_date=${score_state#STALE:}，目标 ${TAIL_DATE}）"
    _log ranking "   ⇒ 等主链 step 2d（step 2 之后必已就绪）或下一次兜底；**不写 .FAILED**"
    return 0
  fi
  _log ranking "🚀 生成 RANKSNAP-${TAIL_DATE}（目标日＝池链 tail，score_v3 已就绪）"
  "${PY}" scripts/snapshot_ranking.py daily 2>&1 | tee -a "${LOG}"
  local rc="${PIPESTATUS[0]}"
  if [[ "${rc}" -eq 0 ]]; then
    _log ranking "✓ RANKSNAP-${TAIL_DATE} 已生成"; return 0
  elif [[ "${rc}" -eq 2 ]]; then
    _log ranking "⏭ RANKSNAP-${TAIL_DATE} 已存在（并发竞态）→ 合法跳过"; return 0
  fi
  _log ranking "❌ RANKSNAP-${TAIL_DATE} 失败（退出码 ${rc}，可能已落 .FAILED）— 详见 ${LOG}"
  return 1
}

# ══ 调度 ═════════════════════════════════════════════════════════════════════
case "${STAGE}" in
  pool)    stage_pool;    exit $? ;;
  ranking) stage_ranking; exit $? ;;
  both)
    # 顺序执行，共享同一把锁与同一份环境探测（顺序不可颠倒：RANKSNAP 跟随池链 tail）
    stage_pool;    rc_pool=$?
    stage_ranking; rc_rank=$?
    if [[ ${rc_pool} -ne 0 || ${rc_rank} -ne 0 ]]; then exit 1; fi
    exit 0 ;;
esac
