#!/usr/bin/env bash
# ============================================================
#  分钟线补跑（18:00 主链 step 0 · 2026-09-20 新增，Kaka 授权）
# ============================================================
#  由来（实测事故）：
#    · crontab `35 15 * * 1-5` 跑 cron_minute_fetch.sh —— 09-15/16/17 日志显示**精确按点触发**，
#      但 **09-18 未触发**（疑机器休眠）⇒ 1min 数据停在 09-11（缺 5 个交易日）、
#      15/30min 停在 09-17（缺 1 个）。
#    · 根因之二：脚本自述 `fetch_log` 一旦记 ok 会**永久跳过**该代码（15/30min 已加 --force 绕过，
#      **1min 步骤没有 --force**）⇒ 1min 是最脆弱的一环。
#
#  本步骤语义：
#    · **只在落后时触发**：分钟线最新日 < 行情面板最新日 ⇒ 才补跑；否则秒退（正常每交易日如此）。
#    · **后台启动**（nohup 脱离）：补跑一次可能 5~15 分钟，**不能**占用 18:00 链的
#      「agent 工具调用 10 分钟硬上限」（铁律 95 —— 18:00 链曾因超时被切断并重试 4~5 次）。
#    · **幂等**：已在跑则直接跳过，不叠加第二个实例。
#    · **非阻塞**：本步失败不改变主链退出码（主链退出码只由 step 8 自检决定），
#      但会以非 0 退出让 chain 把它记进「失败步骤」列表里被看见。
#
#  调用方：run_daily_decision.sh step 0（也可单独手工执行，无副作用）
# ============================================================
set -uo pipefail

cd "/Users/kaka/stock 0518/adaptive_factor_search" || exit 2

PY="${PY:-/Users/kaka/miniconda3/bin/python3}"
[[ -x "${PY}" ]] || PY="python3"

mkdir -p data/minute_db/logs
CATCHUP_LOG="data/minute_db/logs/minute_catchup.log"
MINUTE_LOG="data/minute_db/logs/cron_minute.log"

_log() { printf '%s | %s\n' "$(date '+%F %T')" "$*" | tee -a "${CATCHUP_LOG}"; }

# ── 1) 取「行情面板最新数据日」= data/all_a/byday 的最大日期文件名 ────────────
#    用 byday 文件名而非日历：它代表「数据真的到了哪天」，非交易日/未发布时不会误判。
TARGET="$("${PY}" - <<'PYEOF'
import glob, os
fs = sorted(glob.glob("data/all_a/byday/*.parquet"))
if not fs:
    raise SystemExit("NO_BYDAY")
print(os.path.basename(fs[-1]).replace(".parquet", "").replace("-", ""))
PYEOF
)" || { _log "❌ 读不到行情面板最新日（data/all_a/byday 为空或不可读）"; exit 2; }

if [[ -z "${TARGET}" || "${TARGET}" == "NO_BYDAY" ]]; then
  _log "❌ 行情面板最新日为空（byday 缺失）⇒ 无法判断是否落后，跳过本次补跑"
  exit 2
fi

# ── 2) 各分钟库最新日 ────────────────────────────────────────────────────────
BEHIND="$("${PY}" - "${TARGET}" <<'PYEOF'
import json, sqlite3, sys
target = sys.argv[1]
checks = [("pool_1min.sqlite", "bars_1min"), ("pool_min15.sqlite", "bars_min"),
          ("pool_min30.sqlite", "bars_min"), ("dyn_min15.sqlite", "bars_min")]
behind, latest = {}, {}
for dbf, tbl in checks:
    p = f"data/minute_db/{dbf}"
    try:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        mx = con.execute(f"select max(trade_date) from {tbl}").fetchone()[0]
        con.close()
    except Exception as exc:
        behind[dbf] = f"ERR:{type(exc).__name__}"
        continue
    mxn = str(mx).replace("-", "")
    latest[dbf] = mxn
    if mxn < target:
        behind[dbf] = mxn
print(json.dumps({"target": target, "latest": latest, "behind": behind}, ensure_ascii=False))
PYEOF
)" || { _log "❌ 分钟库检查失败（sqlite 不可读）"; exit 2; }

echo "  面板最新数据日 = ${TARGET}"
echo "  分钟库现状     = ${BEHIND}"

# ── 3) 决策 ─────────────────────────────────────────────────────────────────
IS_BEHIND="$("${PY}" -c "import json,sys; print(1 if json.loads(sys.argv[1])['behind'] else 0)" "${BEHIND}")"

if [[ "${IS_BEHIND}" != "1" ]]; then
  _log "✅ 无需补跑（分钟线已到 ${TARGET}）"
  echo "  ✅ 分钟线已齐，无需补跑"
  exit 0
fi

# 已在跑就不叠加实例（避免两个 fetch 同时写同一批 sqlite）
if pgrep -f "cron_minute_fetch.sh" >/dev/null 2>&1; then
  _log "⏭ 已有分钟线补跑在运行（cron_minute_fetch.sh），本次跳过"
  echo "  ⏭ 已有补跑在运行，跳过"
  exit 0
fi

# ── 4) 后台启动官方补跑脚本（唯一权威路径，不另起第二套命令）────────────────
_log "🚀 检测到分钟线落后 → 后台启动 cron_minute_fetch.sh（落后明细：${BEHIND}）"
nohup bash cron_minute_fetch.sh >> "${MINUTE_LOG}" 2>&1 &
_PID=$!
_log "   已后台启动 pid=${_PID}；进度见 ${MINUTE_LOG}"
echo "  🚀 已后台启动补跑 pid=${_PID}（不阻塞主链）"

# 给 3 秒确认它没有立刻失败（如脚本缺失/权限），但不等待完成
sleep 3
if kill -0 "${_PID}" 2>/dev/null; then
  echo "  ✓ 补跑进程存活（pid=${_PID}）"
  exit 0
else
  _log "❌ 补跑进程启动后立即退出，请查看 ${MINUTE_LOG}"
  exit 3
fi
