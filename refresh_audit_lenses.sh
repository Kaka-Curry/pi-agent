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
#   3. 任何单个透镜失败都不影响其它透镜。
#      ★ 退出码（2026-09-15 修订）：0 = 全部成功；1 = 有失败 / 超时 / 缺失。
#        原设计「一律 exit 0」在接进调度后会变成**静默失效**（调度器只看退出码 ⇒ 失败也记成功，
#        与铁律 74 同一病灶）。如需旧语义（永不阻塞）显式设 LENS_TOLERANT=1。
#        每轮同时落盘 output/audit_lens_last_run.json（逐透镜状态 + 失败透镜的日志尾部，
#        避免 /tmp 被清理后失去归因线索）。
#   4. 默认不跑 VeighNa（20h+ 量级），需显式 LENS_VEIGHNA=1 开启。
#
# 用法：
#   bash refresh_audit_lenses.sh              # 跑默认启用的透镜
#   bash refresh_audit_lenses.sh --all        # 含默认关闭的（TradingAgents / VeighNa）
#   LENS_VEIGHNA=1 bash refresh_audit_lenses.sh
#
set -uo pipefail

cd "$(dirname "$0")" || exit 1

# 2026-09-15 修正（根因）：原顺序优先 .venv，但 .venv **缺 torch / structlog / xgboost**
#   ⇒ kronos_forecast（缺 torch）与 a_stock_ml（缺 structlog/xgboost）**静默失败**；
#   ⇒ 连带 phase_label（认 output/a_stock_ml_lens.json）对所有票返回「未标注」
#   ⇒ 复盘/透镜里的「主升期 / 加速期 / 退潮期」阶段标签整列消失（9/11 起）。
# 现与主链 run_daily_decision.sh 对齐：优先 miniconda（torch 2.11.0 齐全），其次 .venv。
if [[ -n "${PYTHON:-}" ]]; then
  PY="${PYTHON}"
elif [[ -x "/Users/kaka/miniconda3/bin/python" ]]; then
  PY="/Users/kaka/miniconda3/bin/python"
elif [[ -x ".venv/bin/python" ]]; then
  PY=".venv/bin/python"
else
  PY="python3"
fi

# 跑前显式探测：解释器缺关键依赖时立刻点名，不让透镜静默失败。
_NO_DEP=0
for _m in torch structlog xgboost; do
  if ! "${PY}" -c "import ${_m}" >/dev/null 2>&1; then
    echo "  ⚠️ 解释器 ${PY} 缺 ${_m} —— 依赖它的透镜会失败（kronos_forecast / a_stock_ml）"
    _NO_DEP=1
  fi
done
if [[ ${_NO_DEP} -eq 1 ]]; then
  echo "     torch/structlog/xgboost 仅装在 /Users/kaka/miniconda3/bin/python。"
  echo "     覆盖方式：PYTHON=/path/to/python bash refresh_audit_lenses.sh"
  echo "     若强行继续，仅 github_ai_trader / banhou_radar / limitup_t1 / us_peer 等无依赖透镜可用。"
  echo
fi

ALL=0
[[ "${1:-}" == "--all" ]] && ALL=1

# timeout 未必在精简 PATH 里：本机装在 /opt/homebrew/bin，但自动化 / 沙箱的 PATH 可能是
# 不含 homebrew 的最小集合 ⇒ 若不解析就直接调用，会变成「timeout: command not found」
# ⇒ **所有透镜瞬间失败**（2026-09-15 演练实测）。这里显式解析，找不到就退回无超时并告警。
TIMEOUT_BIN=""
for _c in timeout gtimeout /opt/homebrew/bin/timeout /usr/local/bin/timeout; do
  if command -v "${_c}" >/dev/null 2>&1; then
    TIMEOUT_BIN="${_c}"
    break
  fi
done
if [[ -z "${TIMEOUT_BIN}" ]]; then
  echo "  ⚠️ 找不到 timeout / gtimeout ⇒ 本轮**没有超时保护**，卡住的透镜会拖住整轮（PATH=${PATH}）"
  echo
fi

LOG_DIR="/tmp/audit_lens_$(date +%Y%m%d_%H%M%S)"
mkdir -p "${LOG_DIR}"

# FIX-C13-B：本轮运行的稳定标识（= LOG_DIR 后缀）。导出给每个透镜子进程，
# 让它们在自己产物里写 provenance.writer_run_id 时能归到**同一次运行**；
# 子进程读不到时各自以脚本名 + 时间戳兜底，不会因此失败。
LENS_RUN_TS="$(basename "${LOG_DIR}" | sed 's/^audit_lens_//')"
export LENS_WRITER_RUN_ID="audit_lens_${LENS_RUN_TS}"

# name|脚本路径|超时秒|默认是否启用(1/0)
LENSES=(
  "github_ai_trader|feedback/github_ai_trader_lens.py|600|1"
  "kronos_forecast|feedback/kronos_forecast_lens.py|900|1"
  "a_stock_ml|feedback/a_stock_ml_lens.py|600|1"
  "ml_rank|feedback/ml_rank_lens.py|900|1"
  "limitup_t1|feedback/limitup_t1_lens.py|1200|1"
  "banhou_radar|-m limitup_continuation.banhou_radar_daily|900|1"
  "trading_agents|feedback/trading_agents_lens.py|1800|0"
  # ⚠️ 2026-09-15 修正：以下两条路径**写错**，导致这两个透镜从未被刷新过、
  #    每轮只报「脚本不存在」（对照 run_v2_signal_daily.command 的真实路径）：
  #      external_systems → 在 feedback/ 下，不在代码根
  #      sell_counterfactual → 在**代码根**，不在 feedback/ 下
  "sell_counterfactual|sell_counterfactual_lens.py|600|1"
  "external_systems|feedback/external_systems_lens.py|600|1"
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
  # 组装命令：有 timeout 就套上；没有就直接跑（上面已显式告警）。
  CMD=()
  [[ -n "${TIMEOUT_BIN}" ]] && CMD+=("${TIMEOUT_BIN}" "${timeout}")
  CMD+=("${PY}")
  if [[ "${script}" == -m\ * ]]; then
    CMD+=(${script})          # "-m mod" 需要按空格拆成两个词
  else
    CMD+=("${script}")
  fi
  "${CMD[@]}" > "${log}" 2>&1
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

# ---------------------------------------------------------------- 落盘 + 退出码
# 汇总落盘：让「本轮到底哪个透镜坏了、报什么错」在 /tmp 被清理后仍可追溯。
mkdir -p output
SUMMARY_TSV="${LOG_DIR}/_summary.tsv"
: > "${SUMMARY_TSV}"
for r in "${RESULTS[@]}"; do
  printf '%s\n' "${r}" >> "${SUMMARY_TSV}"
done

# 汇总落盘用的解释器**独立解析**：不能用透镜那个 ${PY}（若它坏了/不存在，
# 恰恰是最需要留档的时候，用同一个解释器会把证据一起丢掉 —— 2026-09-15 演练踩到）。
SUMMARY_PY=""
if [[ -x "/Users/kaka/miniconda3/bin/python" ]]; then
  SUMMARY_PY="/Users/kaka/miniconda3/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  SUMMARY_PY="$(command -v python3)"
fi

if [[ -z "${SUMMARY_PY}" ]]; then
  echo "  ⚠️ [SILENT-FAIL] 找不到可用的 python 来解释汇总 —— 本轮结果只存在于上面的 stdout，请手工留档"
else
  "${SUMMARY_PY}" - "${SUMMARY_TSV}" "${LOG_DIR}" "output/audit_lens_last_run.json" \
         "${PY}" "${N_OK}" "${N_FAIL}" "${N_MISSING}" "${N_SKIP}" <<'PYEOF'
import datetime, json, os, pathlib, sys

tsv, logdir, out, pybin, n_ok, n_fail, n_missing, n_skip = sys.argv[1:9]
rows = []
for line in pathlib.Path(tsv).read_text(encoding="utf-8").splitlines():
    if not line.strip():
        continue
    parts = (line.split("|") + ["", "", "", ""])[:4]
    name, status, note, dur = parts
    row = {"lens": name, "status": status, "note": note, "duration": dur}
    if status in ("失败", "超时"):          # 失败留证据；成功/跳过不留
        lp = pathlib.Path(logdir) / f"{name}.log"
        if lp.exists():
            row["log_tail"] = "\n".join(
                lp.read_text(encoding="utf-8", errors="replace").splitlines()[-12:]
            )
    rows.append(row)

attention = [r["lens"] for r in rows if r["status"] in ("失败", "超时", "缺失")]
# 落盘时刻：**带时区**（FIX-C13-B）。daily_sanity_check._refresher_window 取
# str(...)[:19]，带时区后前 19 字符仍是本地 'YYYY-MM-DDTHH:MM:SS' ⇒ 窗口判定不受影响。
now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")

LEDGER_MAX = 50                     # 共享台账上限（追加式，保留最新 50 条）
# 本轮刷新器**实际写出**的透镜产物（FIX-C13-B：为尚未改造写入者的两个文件做间接归属）
LEDGER_FILES = ["a_stock_ml_lens.json", "kronos_lens.json", "ml_rank_lens.json"]


def _append_writers(path, *, run_id, files, written_at, cap=LEDGER_MAX):
    """共享写入者台账：追加式，同一次运行不重复登记，只保留最新 cap 条。"""
    prev = []
    p = pathlib.Path(path)
    if p.is_file():
        try:
            old = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            old = None
        if isinstance(old, dict) and isinstance(old.get("writers"), list):
            prev = [w for w in old["writers"] if isinstance(w, dict)]
    rec = {
        "written_by": "refresh_audit_lenses.sh",
        "written_at": written_at,
        "writer_run_id": run_id,
        "files": list(files),
    }
    if not prev or prev[-1].get("writer_run_id") != run_id:
        prev.append(rec)
    return prev[-cap:]


doc = {
    "generated_at": now,
    "python": pybin,
    "counts": {"ok": int(n_ok), "fail": int(n_fail), "missing": int(n_missing), "skip": int(n_skip)},
    "attention": attention,
    "log_dir": logdir,
    "lenses": rows,
    "writers": _append_writers(
        out,
        run_id=os.environ.get("LENS_WRITER_RUN_ID") or "",
        files=LEDGER_FILES,
        written_at=now,
    ),
}
pathlib.Path(out).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"  已落盘 {out}")
print(f"  需关注：{attention if attention else '无（本轮全部成功）'}")
PYEOF
_json_rc=$?
if [[ ${_json_rc} -ne 0 ]]; then
  echo "  ⚠️ [SILENT-FAIL] 汇总落盘失败（rc=${_json_rc}）—— 本轮结果只能靠上面的 stdout，请手工留档"
fi
fi

echo
if [[ ${N_FAIL} -gt 0 || ${N_MISSING} -gt 0 ]]; then
  if [[ "${LENS_TOLERANT:-0}" == "1" ]]; then
    echo "  LENS_TOLERANT=1 ⇒ 退出码保持 0（本轮仍有 ${N_FAIL} 失败 / ${N_MISSING} 缺失）"
    exit 0
  fi
  echo "  ⛔ 退出码 1：本轮 ${N_FAIL} 个失败 / ${N_MISSING} 个缺失（2026-09-15 起不再一律返回 0）"
  exit 1
fi
echo "  ✅ 退出码 0：本轮透镜全部成功"
exit 0
