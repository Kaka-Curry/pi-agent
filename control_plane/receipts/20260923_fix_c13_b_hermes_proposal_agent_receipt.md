- Task ID: 20260923-FIX-C13-B-HERMES-PROPOSAL
# Agent 回执 · FIX-C13-B 写入者自证（PROPOSAL_ONLY）

| 字段 | 值 |
|---|---|
| task_id | `20260923_fix_c13_b_hermes_proposal` |
| status | **completed** |
| task_mode | PROPOSAL_ONLY（`execution_authorized=false`） |
| execution_agent | Hermes（本会话） · requested_by: Kaka · orchestrator: Hermes |
| created_at / expires_at | 2026-09-23T10:14:41+08:00 / 2026-09-24T23:59:59+08:00 |
| contract_ref | SYSTEM_ROLE_CONTRACT.md |
| receipt path | `control_plane/receipts/20260923_fix_c13_b_hermes_proposal_agent_receipt.md` |
| 写入次数 | **1**（仅本回执） |

**status 判据**：六件交付物（DEL-1..DEL-6）全部产出（见 §5-§10），无越界写入，无边界冲突触发项，未运行任何生产/调度/发布/交易命令，未修改任何受保护域。两项「证据方法学」缺口（sha256 重算、窗口对账）在 §13 显式标注为 **NOT_EVIDENCED_BY_AGENT** 并给出复核命令 —— 属工具能力局限，非授权或职责冲突，故不转 `awaiting_approval`。

---

## 0. 本会话执行边界（先读）

1. **单写约束来自 dispatcher 注入**：本会话收到的 `NON-NEGOTIABLE CONSTRAINTS` 原文为「You may inspect declared inputs and write only the receipt below.」——与任务卡 `allowed_actions` 一致（`read / analyze / propose / write_receipt`）。因此本次**只写本回执**，DEL-1..DEL-6 以「自包含章节」形式内嵌（§5-§10），**未在 `output/audit/` 另落文件**。这也同时满足上游 `note` 的禁令（禁止重复落盘同义文档）。若 Kaka 要求 DEL 以独立文件形式存在于 `output/audit/`，内容是可直接复制的，但那需要一次**独立的写入授权**。
2. **无 shell**：本会话未暴露终端/执行工具，故 sha256 重算、窗口对账、pytest、`git` 命令**均未执行**。所有「预期输出」都是**计划中的预期**，不是已观测结果（见 §9、§13）。
3. **未应用任何补丁**：§8 全部 diff 标注 `UNAPPLIED`，且未被写入任何生产文件。
4. **U-1 全篇保持 UNKNOWN**（§11）。

---

## 1. files read（声明哈希 + 我的验证等级）

| 路径 | 声明 sha256 | 声明 bytes | 本会话验证 |
|---|---|---|---|
| SYSTEM_ROLE_CONTRACT.md | d5e1ef7c…87ac | 4369 | 直读（全文） |
| AGENTS.md | 84c7e63e…1fee | 3383 | 直读（全文） |
| output/audit/c12_c13_governance_audit_20260923.md | 7c5f58af…9971 | 16956 | 直读（全文） |
| daily_sanity_check.py | 2ba80f94…aa62 | 57480 | 直读（L1-140、L760-959、L960-1019、L1093-1166）+ 多次 grep 命中；`read_file` 回报 `file_size=57480`，**与声明 bytes 逐字节一致** |
| feedback/ml_rank_lens.py | 5a9db647…11e3 | 14471 | 直读（全文）+ grep 锚点命中 |
| triad_dispatch.py | a108358f…8677 | 11253 | 直读（全文）+ grep 锚点命中 |
| refresh_audit_lenses.sh | be2fd14b…20ff | 11156 | 直读（全文）+ grep 锚点命中 |
| output/audit/c13_b_writer_provenance_proposal_20260923.md（上游冻结输入） | 10069ebe…9c4e | 23280 | 直读（全文，372 行） |
| control_plane/task_dispatcher.py | —（非声明输入） | — | 直读（全文，用于确认单写约束来源） |
| daily_core.py | —（非声明输入） | — | 仅 grep L541-550 连写结构（对应 U-1 既有证据） |
| output/ml_rank_lens.json / output/triad_board.json / output/audit_lens_last_run.json | — | — | 直读（现网产物，用于「无 provenance」与 TZ 现状取证） |
| （grep 面）`provenance` in `*.py` | — | — | 19 命中 / 8 文件（键名冲突取证，见 N-7） |

**未能重算哈希**：无 shell ⇒ 声明 sha256 未独立复验（§13 给出命令）。**文件枚举受限**：`search_files(target='files')` 在本会话被 OS 拒绝（`Operation not permitted`），故未能列出测试目录清单。

---

## 2. files written

| 路径 | 说明 |
|---|---|
| `control_plane/receipts/20260923_fix_c13_b_hermes_proposal_agent_receipt.md` | 本回执（唯一写入） |

---

## 3. 受保护域声明（明确）

**本会话未修改任何受保护域**：未修改 `holdings`（含 `data/holdings.json`、`data/dual_account_holdings.json`、双账户派生副本）、`trading`、`scoring_math`（评分数学/因子公式/权重/选股闸门/PIT 写回/实验臂）、`production_scheduling`（cron/launchd/写入窗口/刷新频率）、`publish_policy`（发布策略/manifest 降级/白名单/发布门禁）。未修改任何生产代码、脚本、配置、数据或审计结果文件；未运行日链、刷新器、发布器、Hermes 优化器或任何写业务文件的命令；未执行 git 写操作；未读取或输出任何密钥/凭证值。

---

## 4. 上游互校（把上游当冻结输入，不另起命名）

### 4.A 我独立确认（同源证据，非转述）

| # | 事实 | 证据（本次 grep/直读，file:line） |
|---|---|---|
| A-1 | C13 四元消费者清单 = a_stock_ml_lens.json / kronos_lens.json / ml_rank_lens.json / triad_board.json | daily_sanity_check.py L769 `LATEST_WINS_SOURCES = [`，L770-773 四条，L872 `for name, consumer in LATEST_WINS_SOURCES:` |
| A-2 | `_refresher_window` 只看 `generated_at` 前 19 字符 + `log_dir` 尾段 | daily_sanity_check.py L793 `def _refresher_window`；现网值 `generated_at="2026-09-20T11:17:12"`、`log_dir="/tmp/audit_lens_20260920_111534"` |
| A-3 | 第二写者判定要求 `win is not None`，用**本地 naive** mtime 字符串比较 | L883 `if win is not None:` / L884 `mtime = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%dT%H:%M:%S")` |
| A-4 | ml_rank_lens.py 写入点 | L234 / L255 / L362 `OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")` |
| A-5 | ml_rank_lens.py 已产出 **TZ-aware** `generated_at`（仓库内先例） | L224 `generated = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")` |
| A-6 | triad_board.json 单一写入点 = `write_board()`，`main()` 无条件调用 | triad_dispatch.py L289 `def write_board()`、L25 `BOARD_JSON = OUTPUT / "triad_board.json"`、L338 `    write_board()`；`_now()` 已带 +08:00（L27 CST、L36-37） |
| A-7 | 刷新器 `writer_run_id` 的自然来源是 `LOG_DIR` | refresh_audit_lenses.sh L77 `LOG_DIR="/tmp/audit_lens_$(date +%Y%m%d_%H%M%S)"`；现网 log_dir 与该格式一致 |
| A-8 | 现网三产物均**无** provenance/writers 键 | 直读 ml_rank_lens.json、triad_board.json（9 个顶层键，`asof="2026-09-22T20:30:09+08:00"`）、audit_lens_last_run.json（`generated_at` 为 naive，无 `writers`） |
| A-9 | `_refresher_window` 失效 ⇒ 无第二写者判定 | L793-804 返回 `None` 的路径存在；消费侧 L883 直接跳过 → C13 可能 PASS（新缺口 N-4） |

### 4.B 我对上游/任务卡口径的修正（均为本次直接证据）

| # | 上游/任务卡口径 | 修正 | 证据 |
|---|---|---|---|
| N-1 | 任务卡 `role` 写「两个写入点：主线 + 早退分支」 | ml_rank_lens.py 实为**三个**写入点：L234（`model_status="no_factor_panel"`，L229，payload 无 `signal_date`）、L255（`missing_model`，L247，有 `signal_date` L246）、L362（`ok`，L341，`signal_date` L340）—— **早退分支是两条**。任何只改两处的方案会漏掉无信号日那条，**该分支写入的文件恰好是"最老/最脏"产物** | grep L227/L229/L234/L244/L247/L255/L338/L341/L362 + 直读 |
| N-2 | 按上游 §E 口径，刷新器侧用 `os.environ.get("LENS_WRITER_RUN_ID")` 注入 run id | **该 heredoc 未导入 `os`**（L210 `import datetime, json, pathlib, sys`）⇒ 照此实现将抛 `NameError`；而落盘语句 L237 在 `doc` 构造**之后**，失败即**不写** `audit_lens_last_run.json`；更危险的是退出码只看 `N_FAIL/N_MISSING`（L241/242-243 仅打印 `[SILENT-FAIL]`，L248 `if [[ ${N_FAIL} -gt 0 \|\| ${N_MISSING} -gt 0 ]]` → L251/L254/L257）⇒ **"绿色但窗口滞留"的静默失效**，正是本项目铁律禁止的失效类。修法：heredoc 补 `import os`（§8-E2），并让所有新增逻辑 try/except 降级 | grep L210/L212/L237/L241/L242/L248/L251/L254/L257 |
| N-3 | `os` 可用性 | `feedback/ml_rank_lens.py` **未导入 os**（L16-26：argparse/json/sys/datetime/pathlib/typing/numpy/pandas）⇒ 需显式加（§8-A1）；`triad_dispatch.py` 已导入 `os`（L14）⇒ 无需新增 | grep `^import` |
| N-6 | 上游 §E 新增的 `mismatch` 列表 | 在 `check_latest_wins_sources` 作用域内**未声明**即使用 ⇒ 运行期 `NameError`（必须补声明）；另 `mismatch` 已被 C14 使用（L962 `checked = 0`…L963 区块，同文件 L963 `mismatch: list[str] = []`），同文件异义 → 本草案改名 `prov_mismatch` | grep L869/L870/L871 与 L962-963 |
| N-10 | 上游把 `a_stock_ml_lens.json`/`kronos_lens.json` 的 `written_by` 记为 `refresh_audit_lenses.sh` | 刷新器是**触发者**，直接写入者是镜头脚本：`kronos_lens.json ← feedback/kronos_forecast_lens.py`（L83）、`a_stock_ml_lens.json ← feedback/a_stock_ml_lens.py`（L84）；而 C13 的消费者标签又写「阶段标签 phase_label.py」（L770）——**同一产物三个名字**。若 D-2 选 (a)（只有刷新器自产文件带 provenance），这两行 `KNOWN_WRITERS` 永不被查询（死配置），两处"第二写者"告警也不会消失 ⇒ ledger 必须区分 `written_by`（直接写入者，未验证则为 UNKNOWN）与 `triggered_by` | grep L770-773（daily_sanity_check）、L82-95（refresher LENSES） |

### 4.C 我新增的缺口（不在上游 §J 内，需各自的裁定或登记）

| # | 缺口 | 证据 | 影响 |
|---|---|---|---|
| N-4 | **C13 在 `win is None` 时是盲区**：刷新窗口算不出（文件缺失/损坏/log_dir 不匹配）时，第二写者判定被 L883 直接跳过，C13 可 PASS 而写入者完全不可知 | L793-804（返回 None 的路径）+ L883 | provenance 恰好能补上「合法写入者」这一半（不再依赖 win），但**无 provenance 的老产物的回退分支仍是盲区**；建议显式登记（是 WARN 还是 INFO 属 D-x 待裁定，本卡不代决） |
| N-5 | **时区不对称**：`written_at[:19]` 是写入者的本地墙钟，L884 的 mtime 是**判定机本地**墙钟；若写入进程在 `TZ=UTC` 下运行（cron/launchd 常见），同一次写入会被判成 `written_at ≠ mtime`（假阳性） | L884（naive）+ 现网 `audit_lens_last_run.json.generated_at` 为 naive（L230 `datetime.datetime.now()`）；对照 ml_rank_lens.py L224 已 TZ-aware | 必须按 **epoch 秒**或统一 UTC 比较（§8-D5 已加 `timezone` 导入，注意 daily_sanity_check.py L64 现为 `from datetime import datetime`，**无 timezone**） |
| N-7 | **键名 `provenance` 在仓库内已被复用**（19 命中 / 8 文件）：`pool_snapshot.py`（L96 元数据键名清单 + `PROVENANCE_PRODUCTION/LEGACY` 常量）、`wb_period_ab.py`（数据源取证字典）、`factor_lab.py`、`factor_tradeable_frontier.py`、`test_pool_snapshot.py` | grep `provenance` in `*.py` | 语义不同但**同名**：跨模块读日志/产物易误判；建议把「键名形态」（`provenance` vs `writer_provenance` vs 扁平）并入 D-1 待裁项，**不得由执行代理直接选定** |
| N-11 | 控制面观察（非本卡范围）：本卡现位于 `tasks/running/`，而卡内 `rollback`/`acceptance[0]` 的路径字符串仍写 `pending`；dispatcher 只要 rc=0 且回执存在即归档为 `completed`，**不读回执 status 字段**；`task_dispatcher.validate()` 不校验 `execution_agent`、不校验 `expires_at` | control_plane/task_dispatcher.py 直读 | 仅登记：回执 status 与卡片归档路径可能不一致，审计时以回执正文为准 |

---

## 5. DEL-1 · 只读工程方案（写入点清单 + 注入字段 + 不改变行为的论证）

### 5.1 写入点清单（文件 + 函数 + 行号锚点，锚点均为本次 grep 命中）

| # | 文件 | 函数 | 落盘调用（锚点） | payload 构造 | 需注入 |
|---|---|---|---|---|---|
| W-1 | feedback/ml_rank_lens.py | `run()` 早退① | L234 `OUT_JSON.write_text(...)`（伴 L235 `OUT_MD.write_text`） | L227-236，`model_status="no_factor_panel"`（L229），**无 `signal_date`** | `provenance{written_by, written_at, writer_run_id, source_asof=None}` |
| W-2 | feedback/ml_rank_lens.py | `run()` 早退② | L255（伴 L256） | L244-257，`missing_model`（L247），`signal_date` L246 | `provenance{…, source_asof=payload.get("signal_date")}` |
| W-3 | feedback/ml_rank_lens.py | `run()` 主线 | L362（伴 L363） | L338-368，`ok`（L341），`signal_date` L340 | 同 W-2 |
| W-4 | triad_dispatch.py | `build_board()` 组装 / `write_board()` 落盘 | L289 `def write_board()`（JSON 落盘 L292-294） | board 字面量 L186-227，`asof` L187、`signal_date` L188 | `provenance{written_by="triad_dispatch.py", source_asof=signal_date}`（一次注入，覆盖唯一写入点） |
| W-5 | refresh_audit_lenses.sh | 汇总 heredoc（`<<'PYEOF'` 内） | L237 `pathlib.Path(out).write_text(...)` | `doc = {…}` L229-236 | ledger `writers[]` 追加 + `generated_at` 改 TZ-aware + `LENS_WRITER_RUN_ID` 导出（`writer_run_id` 自然来源 = L77 `LOG_DIR`） |
| W-6 | daily_sanity_check.py | `check_latest_wins_sources()`（L851） | **无写入**（纯消费者改造） | — | 判定分支 + 常量 `KNOWN_WRITERS` |

> 范围外两文件（a_stock_ml_lens.json / kronos_lens.json）的结构**保持 UNKNOWN**（§11）。

### 5.2 「不改变写出时机 / 不改变内容语义」的论证

1. **写入调用零改动**：所有注入都发生在**既有 `write_text` 调用之前**（dict 字面量内联，或 payload 构造完成后 `payload["provenance"] = …`），`write_text` 的**次数、顺序、目标路径、`encoding`、`indent` 全部不变**（W-4 的 `write_board()` 本体不做任何修改）。
2. **既有键零改名、零移动、零语义变化**：新增键是**纯附加**；`generated_at/signal_date/asof/model_status/…` 原样保留（唯一例外是 W-5 的 `generated_at` 追加时区后缀 —— 见 §7 兼容性论证：C13 只取 `[:19]`，字符前缀不变）。
3. **MD 渲染不受影响**：`_render_md` 按具名键经 `payload.get(...)` 取值（ml_rank_lens.py L152 定义、L158 `payload.get('model_status')` 为例），新增键不可见；`render_md`（triad_dispatch.py L234）同理只读具名键。
4. **返回值风险已标注**：三个 `return payload`（ml_rank_lens.py L236/L257/L368）返回的 dict 会**多一个键**。若存在对 payload **严格枚举键**的调用者，属行为差异 ⇒ 归入 **U-3（消费者调用图未验证）**，需另获读取授权后核查；本方案不据此改任何调用方。
5. **刷新器侧的时序不变但失败面扩大**：W-5 只在 `doc` 内加字段，落盘位置/次数不变；但**任何新增代码的异常都会跳过 L237**（N-2）⇒ 强制约束：**新增逻辑必须全程 try/except 降级，永不阻断落盘**。
6. **消费者侧零行为变化（回退分支）**：无 provenance 的产物走**与今天逐字相同**的分支（L883-886 原样保留为 `elif`），新增列表在无 provenance 且无窗口时不产生新条目（除非采纳 N-4 的显式登记，属待裁项）。

---

## 6. DEL-2 · provenance schema（字段级规格）

**形态选择（嵌套 vs 扁平）与键名 = 待 Kaka 裁定（D-1），本回执不当作既成事实。** 下列规格对两种形态同构适用。

| 字段 | 类型 | 必填 | 时区要求 | 上限 | 缺失时行为（本方案主张，待裁） |
|---|---|---|---|---|---|
| `provenance` | object | 有写入者时应写 | — | — | **缺失 = "无自证"**：不得报错、不得推断写入者；消费者回退到旧判定（L883-886） |
| `written_by` | str | 是 | — | ≤120 字符 | 缺失/空串 ⇒ 记 `UNKNOWN_WRITER`（**不得**用文件名前缀或结构相似性反推） |
| `written_at` | str，ISO-8601 | 是 | **必须带 UTC 偏移**（禁止 naive；先例：ml_rank_lens.py L224 已 TZ-aware） | 25 字符（`YYYY-MM-DDTHH:MM:SS+08:00`） | 缺失 / naive / 不可解析 ⇒ **不参与 mtime 比对**，记 `PROVENANCE_INCOMPLETE`；不得让该字段缺失导致判定崩溃 |
| `writer_run_id` | str | 是 | — | ≤120 字符；建议 = 调度/刷新 run id（刷新器自然来源 = L77 `LOG_DIR`） | 缺失 ⇒ 由 `written_by + written_at` 合成并标记 `synthesized=true` |
| `writers[]` | list[object]，每项 `{written_by, written_at, writer_run_id, source_asof}` | 否（见 D-3） | 同 `written_at` | **保留最近 10 条**（FIFO 截断；写入方与刷新器一致，上限为常量而非魔法数字） | 缺失 ⇒ 视为长度 1 的当前记录 |
| `source_asof` | str，`YYYY-MM-DD` | 否 | — | 10 字符 | 缺失 ⇒ `""`（W-1 分支无 `signal_date`，只能为空） |

**不变量（Invariants）**

- I-1 `provenance` 永不成为旧键已载事实的**唯一载体**（`signal_date`/`asof` 原地保留，便于老消费者与新老产物并列比对）。
- I-2 任何 provenance 字段的缺失/损坏 ⇒ **降级，不抛错、不改变退出码**。
- I-3 **禁止回填**：不得向既有产物（尤其 2026-09-22 20:30:08/09 那两份）补写 provenance —— 那等于把 U-1 从 UNKNOWN 变成"已确认事实"（§11）。

---

## 7. DEL-3 · 兼容策略

### 7.1 具名键消费者（LATEST_WINS_SOURCES 四项全覆盖）

| 产物 | 消费者标签（L770-773） | 现读取键 | 新增字段影响 | 证据 |
|---|---|---|---|---|
| a_stock_ml_lens.json | 阶段标签 phase_label.py | `signal_date`（L878-882 新鲜度） | 无（本卡不改该文件） | L770 |
| kronos_lens.json | Kronos 预测透镜 | 同上 | 无（本卡不改该文件） | L771 |
| ml_rank_lens.json | ML 排名透镜 | `signal_date` + mtime | **零影响**：新增键不参与 L878-886 任何比较 | L772 + L227-368 |
| triad_board.json | 三剑客 | 同上 | **零影响** | L773 + L186-227 |

### 7.2 C13 判定分支（改造后三态）

| 态 | 条件 | 判定 | 输出 |
|---|---|---|---|
| ① 有 provenance 且写入者合法 | `provenance.written_by ∈ KNOWN_WRITERS[name]` | **合法写入**（不再依赖刷新窗口；可额外做 `written_at ↔ mtime` 一致性检查，失败记 `prov_mismatch`） | 不产生 `second` |
| ② 有 provenance 但写入者不在名单 | `written_by ∉ KNOWN_WRITERS[name]`（含空串） | **`UNKNOWN_WRITER`** | `unknown` 列表（日志文本须含字面量 `UNKNOWN_WRITER`，供测试断言） |
| ③ 无 provenance（老产物/范围外文件） | 无 `provenance` 键 | **回退**：逐字沿用今日逻辑 L883-886（`win` 窗口 + mtime）；`win is None` 时的现状盲区见 N-4（显式登记与否 = 待裁） | 与今天行为**完全一致**（回归基线） |

**其它兼容约束**：① `audit_lens_last_run.json` 新增 `writers` 后，`_refresher_window` 仍只读 `generated_at`/`log_dir`（L793-804），且 `generated_at` 追加时区后缀后 `[:19]` 前缀不变 ⇒ 窗口计算不变；② 新增字段对**枚举式消费者**的残余风险归 **U-3**（未验证，不扩读）；③ 不做任何 `git`/产品格式版本号变更。

---

## 8. DEL-4 · unified diff 草案 —— **UNAPPLIED（未应用、未落盘到任何生产文件）**

标注约定：`[精确]` = 上下文行逐字取自本次 grep/直读，`@@` 计数已核；`[锚点]` = 仅锚点行逐字可证，`@@` 计数须由应用者在真实修订上用 `git diff -U3 --check` 重新生成（因插入点周围文本未在本会话取得逐字证据）。**全部内容禁止在本卡内应用。**

### 8-A `feedback/ml_rank_lens.py`

```diff
--- a/feedback/ml_rank_lens.py
+++ b/feedback/ml_rank_lens.py
@@ -16,10 +16,11 @@          [精确]
 from __future__ import annotations
 
 import argparse
 import json
+import os
 import sys
 from datetime import datetime, timezone
 from pathlib import Path
 from typing import Any
 
 import numpy as np
```

```diff
@@ 锚点：在 L220 `def run(*, top_n: int = 10) -> dict[str, Any]:` 之前插入    [锚点]
+def _prior_writers(path: Path) -> list[dict[str, Any]]:
+    """读旧产物的 provenance.writers；任何异常一律降级为空列表（绝不阻断落盘）。"""
+    try:
+        raw = json.loads(path.read_text(encoding="utf-8"))
+    except (OSError, ValueError, TypeError):
+        return []
+    prov = raw.get("provenance") if isinstance(raw, dict) else None
+    hist = (prov or {}).get("writers") if isinstance(prov, dict) else None
+    return [w for w in hist if isinstance(w, dict)] if isinstance(hist, list) else []
+
+
+def _writer_provenance(*, written_by: str, source_asof: str | None,
+                       file_path: Path, keep: int = 10) -> dict[str, Any]:
+    """FIX-C13-B 草案：写入者自证。纯附加字段；调用点必须在既有 write_text 之前。"""
+    rec = {
+        "written_by": written_by,
+        "written_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
+        "writer_run_id": os.environ.get("LENS_WRITER_RUN_ID") or "",
+        "source_asof": str(source_asof or ""),
+    }
+    if not rec["writer_run_id"]:      # 缺失 → 合成并显式标记（schema I-2：降级不抛错）
+        rec["writer_run_id"] = f"{written_by}:{rec['written_at']}"
+        rec["synthesized"] = True
+    hist = _prior_writers(file_path)          # 仅在采纳 D-3(c)「文件内 writers[]」时需要
+    if not hist or hist[-1].get("writer_run_id") != rec["writer_run_id"]:
+        hist.append(rec)
+    return {**rec, "writers": hist[-keep:]}
+
+
 def run(*, top_n: int = 10) -> dict[str, Any]:
```

```diff
@@ 锚点：在 L234 `OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")` 之前   [锚点]
+        payload["provenance"] = _writer_provenance(          # W-1：该分支无 signal_date（L227-236）
+            written_by="feedback/ml_rank_lens.py", source_asof=None, file_path=OUT_JSON,
+        )
```
```diff
@@ 锚点：在 L255 `OUT_JSON.write_text(...)` 之前（L244-257 分支）   [锚点]
+        payload["provenance"] = _writer_provenance(
+            written_by="feedback/ml_rank_lens.py",
+            source_asof=payload.get("signal_date"), file_path=OUT_JSON,   # L246
+        )
```
```diff
@@ 锚点：在 L362 `OUT_JSON.write_text(...)` 之前（L338-368 主线）   [锚点]
+    payload["provenance"] = _writer_provenance(
+        written_by="feedback/ml_rank_lens.py",
+        source_asof=payload.get("signal_date"), file_path=OUT_JSON,       # L340
+    )
```
> 不变式：三处均在 `write_text` **之前**；`write_text` 行本身**不被修改**（无 `-` 行）；无新增文件 I/O 除非采纳 D-3(c)。

### 8-B `triad_dispatch.py`

```diff
--- a/triad_dispatch.py
+++ b/triad_dispatch.py
@@ 锚点：在 L151 `def build_board() -> dict:` 之前插入（L36-37 `_now()` 已带 +08:00；`os` 已在 L14 导入）   [锚点]
+def _writer_provenance(*, written_by: str, source_asof: "str | None") -> dict:
+    """FIX-C13-B 草案：附加字段，不改变写出时机。"""
+    stamped = _now().isoformat(timespec="seconds")
+    run_id = os.environ.get("LENS_WRITER_RUN_ID") or f"{written_by}:{stamped}"
+    return {
+        "written_by": written_by,
+        "written_at": stamped,
+        "writer_run_id": run_id,
+        "source_asof": str(source_asof or ""),
+    }
+
+
 def build_board() -> dict:
```

```diff
--- a/triad_dispatch.py
+++ b/triad_dispatch.py
@@ -186,3 +186,6 @@          [精确]
     board = {
         "asof": _now().isoformat(timespec="seconds"),
         "signal_date": signal_date,
+        "provenance": _writer_provenance(
+            written_by="triad_dispatch.py", source_asof=signal_date
+        ),
```
> `write_board()`（L289）与其落盘行（L292-294）**零改动** ⇒ 写出时机/次数/路径逐字不变。`render_md`（L234）只读具名键 ⇒ MD 不变。

### 8-C `refresh_audit_lenses.sh`

```diff
--- a/refresh_audit_lenses.sh
+++ b/refresh_audit_lenses.sh
@@ -77,1 +77,3 @@          [精确]
 LOG_DIR="/tmp/audit_lens_$(date +%Y%m%d_%H%M%S)"
+LENS_WRITER_RUN_ID="audit_lens_$(basename "${LOG_DIR}" | sed 's/^audit_lens_//')"
+export LENS_WRITER_RUN_ID
```
> 由**同一个** `LOG_DIR` 派生，避免第二次 `date` 跨秒不一致（`writer_run_id` 自然来源 = L77，与现网 log_dir 格式一致）。

```diff
@@ -210,3 +210,3 @@          [精确]
-import datetime, json, pathlib, sys
+import datetime, json, os, pathlib, sys
 
 tsv, logdir, out, pybin, n_ok, n_fail, n_missing, n_skip = sys.argv[1:9]
```
> **必需项**（N-2）：缺 `import os` 即 `NameError` ⇒ L237 不落盘 ⇒ 窗口滞留但退出码仍 0。

```diff
@@ 锚点：在 L228 `attention = [r["lens"] for r in rows if r["status"] in ("失败", "超时", "缺失")]` 之前定义（必须在使用点之前、同一 heredoc 内）   [锚点]
+def _append_writers(path, run_id, triggered_by="refresh_audit_lenses.sh", limit=50):
+    """ledger 追加；任何异常都必须降级返回旧值（绝不允许阻断 L237 的落盘）。"""
+    try:
+        doc = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
+        prev = doc.get("writers") if isinstance(doc, dict) else None
+        rows = [w for w in prev if isinstance(w, dict)] if isinstance(prev, list) else []
+    except (OSError, ValueError, TypeError):
+        rows = []
+    rows.append({
+        "written_by": triggered_by,        # 触发者；直接写入者按镜头脚本映射（见 N-10，待裁）
+        "written_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
+        "writer_run_id": run_id or "",
+        "log_dir": logdir,
+    })
+    return rows[-limit:]
+
+
 attention = [r["lens"] for r in rows if r["status"] in ("失败", "超时", "缺失")]
```

```diff
@@ -230,1 +230,1 @@          [精确]
-    "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
+    "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
```
```diff
@@ -235,1 +235,2 @@          [精确]
     "lenses": rows,
+    "writers": _append_writers(out, os.environ.get("LENS_WRITER_RUN_ID"), limit=50),
```
> L237 落盘语句**零改动**；`generated_at` 仅**追加偏移后缀**（`[:19]` 前缀不变 ⇒ `_refresher_window` 结果不变，§7.2①）。

### 8-D `daily_sanity_check.py`

```diff
@@ -64,1 +64,1 @@          [精确]
-from datetime import datetime
+from datetime import datetime, timezone
```
> 现状**无 `timezone`**；N-5 的 UTC 归一比较必须有它（否则 `NameError`）。

```diff
@@ -773,3 +773,11 @@          [精确]
     ("triad_board.json", "三剑客"),
 ]
+
+# FIX-C13-B 草案：合法写入者名单（**策略常量，需 Kaka 签署 = H-2**）。
+# 只对有 provenance 的产物生效；无 provenance 的老产物走原窗口判定（§7.2 态③）。
+KNOWN_WRITERS: dict[str, set[str]] = {
+    "ml_rank_lens.json": {"feedback/ml_rank_lens.py"},
+    "triad_board.json": {"triad_dispatch.py"},
+}
+# 待裁：是否加入范围外两文件（其直接写入者见 N-10，结构 U-2 未验证）
```
```diff
@@ -870,1 +870,3 @@          [精确]
     nostamp: list[str] = []
+    unknown_list: list[str] = []
+    prov_mismatch: list[str] = []
```
> 名字避开 C14 已用的 `mismatch`（L963，见 N-6）。

```diff
@@ -883,1 +883,1 @@          [精确]
-        if win is not None:
+        elif win is not None:
```
```diff
@@ 锚点：在 L883 之前插入 provenance 分支   [锚点]
+        prov = d.get("provenance") if isinstance(d, dict) else None
+        if isinstance(prov, dict) and prov:
+            wb = str(prov.get("written_by") or "")
+            if wb not in KNOWN_WRITERS.get(name, set()):
+                unknown_list.append(f"{name}(written_by={wb or 'EMPTY'} ⇒ UNKNOWN_WRITER)")
+            wa = str(prov.get("written_at") or "")
+            if not wa:
+                prov_mismatch.append(f"{name}(written_at 缺失 ⇒ PROVENANCE_INCOMPLETE)")
+            else:
+                try:
+                    wdt = datetime.fromisoformat(wa)
+                    if wdt.tzinfo is None:
+                        raise ValueError("naive written_at")
+                    mdt = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
+                    diff = abs((wdt - mdt).total_seconds())        # N-5：统一 epoch/UTC 比较
+                    if diff > 60:
+                        prov_mismatch.append(f"{name}(written_at {wa} 与 mtime 相差 {int(diff)}s)")
+                except ValueError:
+                    prov_mismatch.append(f"{name}(written_at 不可解析/naive：{wa})")
```
```diff
@@ -895,1 +895,4 @@          [精确]
         det.append("无 signal_date（无从判定新鲜度）：" + "，".join(nostamp))
+    if unknown_list:
+        det.append("未知写入者（UNKNOWN_WRITER）：" + "，".join(unknown_list))
+    if prov_mismatch:
+        det.append("写入者自证与落盘时间不一致：" + "，".join(prov_mismatch))
```
> 纯消费者改造：**无任何写入**；`main()` 的退出码语义不变（`return 1 if ck.n_fail else 0`，L1133/L1162）。N-4 的 `win is None` 显式登记**未写入草案**，留待裁定。

### 8-E 新增测试文件（草案，未创建）

```diff
--- /dev/null
+++ b/test_c13_b_provenance.py            [未创建 · UNAPPLIED]
（内容见 §9；根目录测试命名与现有 test_pool_snapshot.py 同级）
```

---

## 9. DEL-5 · 测试计划（**未执行**；命令可执行，预期输出为计划预期）

**前置红线**：不得在活树上直接跑 `daily_sanity_check.py`。`main()`（L1093）在任何分支都会落盘 `output/sanity_check/`（L75 `SANITY_DIR`、L124 `persist_result`、L137/L146 `sanity_{day}.json`、L150 `history.csv`；见 L1120-1128 注释「任何分支（含 --json）都必须留下带日期的记录」）。测试必须**导入模块 + monkeypatch 路径**（或整树拷贝到 `/tmp`），且 `ml_rank_lens` 侧须 monkeypatch `OUTPUT/OUT_JSON/OUT_MD`（L49）。→ 这些"会写业务目录"的动作属 **H-5 授权项**。

| # | 场景（覆盖卡内要求） | 命令 | 预期 |
|---|---|---|---|
| T-1 | **正常 provenance 写入**（W-3 主线） | `cd "<root>" && python -m pytest -q test_c13_b_provenance.py::test_w3_main_normal` | `1 passed`；断言：`p["provenance"]["written_by"]=="feedback/ml_rank_lens.py"`、`written_at` 带偏移、`writer_run_id` 非空、**旧键集合 ⊆ 新键集合**、`write_text` 调用次数不变 |
| T-2 | **早退分支写入**（W-1 + W-2；覆盖任务卡漏掉的第三条） | `python -m pytest -q test_c13_b_provenance.py -k early_exit` | `2 passed`；W-1 断言 `source_asof==""`、`model_status=="no_factor_panel"`（L229）；W-2 断言 `source_asof` = `signal_date`（L246） |
| T-3 | **未知写入者 ⇒ UNKNOWN_WRITER** | `python -m pytest -q test_c13_b_provenance.py::test_unknown_writer` | `1 passed`；C13 明细含字面量 `UNKNOWN_WRITER`，该项状态为 WARN（非 PASS）；`ck.n_fail` 不变 |
| T-4 | **老产物无 provenance 回退** | `python -m pytest -q test_c13_b_provenance.py::test_legacy_fallback` | `1 passed`；明细字符串与改造前**逐字相同**（用改造前的现网产物作 fixture 固定基线） |
| T-5 | 时区假阳性回归（N-5） | `python -m pytest -q test_c13_b_provenance.py::test_written_at_utc_offset` | `1 passed`；`written_at` 带 `+00:00`、mtime 为本地时，**不得**产生 `prov_mismatch` |
| T-6 | 刷新器落盘不可静默（N-2） | `python -m pytest -q test_c13_b_provenance.py::test_refresher_summary_never_silent` | 令 `_append_writers` 抛异常 ⇒ 断言 `audit_lens_last_run.json` **仍被更新**（降级）或脚本**非 0 退出**；二者皆为可接受契约，**"退出 0 且文件未更新"必须 fail** |
| T-7 | `win is None` 盲区（N-4） | `python -m pytest -q test_c13_b_provenance.py::test_window_none` | 记录现状：老产物**不产生** `second`（盲区可见化）；改造后行为取决于 N-4 裁定 |
| T-8 | 产物契约守卫 | `python -m pytest -q test_c13_b_provenance.py -k schema` | 断言 `provenance` 各字段类型/上限（`written_by ≤120`、`writers ≤10`）、缺失字段**不抛异常**（I-2） |
| T-9 | 全量回归（必须先记录基线） | `python -m pytest -q`（AGENTS.md：239 tests） | 通过数与**应用前基线一致**；先跑一次记录基线 |
| T-10 | 端到端（授权后） | `bash refresh_audit_lenses.sh` → 读 `output/audit_lens_last_run.json` | 新增 `writers[]` 且 `generated_at` 带偏移；C13 对 ml_rank/triad 不再报"第二写者"；`audit_lens_*` 窗口推进 |

---

## 10. DEL-6 · 回滚方案

**回滚点与备份清单（在未来的**授权应用卡**内执行；本卡不执行）**

```bash
ROOT="/Users/kaka/stock 0518/adaptive_factor_search"; cd "$ROOT"
# ① 代码基线：修订号 + 工作区洁净度（5 个将被触碰的文件）
git rev-parse HEAD; git status --porcelain -- feedback/ml_rank_lens.py triad_dispatch.py \
  refresh_audit_lenses.sh daily_sanity_check.py
# ② 备份（含 future 新测试文件的位置）
BK="$ROOT/output/audit/_bak_c13b_$(date +%Y%m%d_%H%M%S)"; mkdir -p "$BK"
cp -p feedback/ml_rank_lens.py triad_dispatch.py refresh_audit_lenses.sh daily_sanity_check.py "$BK"/
# ③ 写前哈希基线（4 个输入文件应与任务卡 inputs[].sha256 逐一相等）
shasum -a 256 feedback/ml_rank_lens.py triad_dispatch.py refresh_audit_lenses.sh daily_sanity_check.py | tee "$BK/PRE.sha256"
# ④ 产物基线（用于事后比对，不做内容改写）
shasum -a 256 output/ml_rank_lens.json output/triad_board.json output/audit_lens_last_run.json | tee "$BK/PRE.products.sha256"
```

**回滚命令（按优先序）**

```bash
# R1 仅代码回退（推荐，最小面）
git diff -- feedback/ml_rank_lens.py triad_dispatch.py refresh_audit_lenses.sh daily_sanity_check.py > "$BK/FIXC13B.patch"  # 留档
git checkout -- feedback/ml_rank_lens.py triad_dispatch.py refresh_audit_lenses.sh daily_sanity_check.py
rm -f test_c13_b_provenance.py
# R2 无 git 时：从备份恢复
cp -p "$BK"/ml_rank_lens.py "$BK"/triad_dispatch.py "$BK"/refresh_audit_lenses.sh "$BK"/daily_sanity_check.py .
# R3 逐文件反向补丁（若只想撤部分文件）
git apply -R "$BK/FIXC13B.patch"
```

**产物侧是否需要回滚？判定：不需要（并禁止"手改产物"式回滚）**

1. 新增键是**纯附加**，四个具名消费者只读 `signal_date`/`generated_at`/`log_dir`（L878-886、L793-804）⇒ 历史产物带不带 `provenance` 都不影响判定结果；
2. 代码回退后，产物会在**下一次正常写入**时自然回到老形态（写入方不再注入），无需手工改写；
3. 手工改写 `output/*.json` 属于「改生产产物」= 本卡禁止动作，且会破坏 `_refresher_window` 与 C13 的比对基准；
4. **绝对禁止**：为 2026-09-22 20:30:08/09 的两份产物补写 provenance —— 那是把 U-1 从 UNKNOWN 变成"已确认事实"（§11，卡内禁止项）。

**验收哈希基线**：应用前以 ③/PRE.sha256 为基线；应用后重跑 ③ → 输出 `POST.sha256`，并核验 `output/ml_rank_lens.json` 等产物的**旧键值逐个不变**（仅新增 `provenance`）。若任一**输入文件**在应用前后的哈希与任务卡 `inputs[].sha256` 不一致且非本次授权改动所致 ⇒ 停止并上报。

---

## 11. UNKNOWN 保持（照卡内 required_wording）

- **U-1（2026-09-22 20:30:08/09 的 ml_rank_lens.json + triad_board.json 连写的具体调用者）：UNKNOWN。** 本回执**未做归因、未据此修改任何写入方**。既有结构性证据（`daily_core.py` L541-550 的连写特征，本次仅 grep 复核结构、未取新证据）**不足以**升级为结论；所需新证据仍为 `daily_core` 执行 wrapper 的 pid + argv + 起止时刻记录。
- **U-2..U-6：UNKNOWN。** 本回执未对范围外两文件的写入点结构、全部消费者调用图、`output_cleanup.py` 白名单、刷新器失败路径落盘顺序、`SKIP_TRIAD_BOARD` 设计意图做**扩读查证**（除 U-5 的一个**只读观察**：L205-206 只在 `SUMMARY_PY` 为空时跳过汇总，L248-257 的退出码只由 `N_FAIL/N_MISSING` 决定 —— 该观察取自**声明输入** refresh_audit_lenses.sh，未扩读；**标签仍保持 UNKNOWN**，是否重分类由 Kaka/PI 裁定，本回执不改标签）。
- §8-E5 的 `written_by` 对范围外两文件**不给值**（其直接写入者映射取自刷新器 LENSES L83-84 的调用关系，属"触发关系证据"，不等于"写入点已确认"）。

---

## 12. 需 Kaka 裁定 / 授权项（只复述与列影响，**不代决**）

- §I 的 **D-1..D-5** 与 §H 的 **H-1..H-7** 共 12 项为 Kaka 裁定/授权项。为避免转述失真，本回执**不逐条复述上游原文**（原文见 `output/audit/c13_b_writer_provenance_proposal_20260923.md`），只就与本卡新增缺口直接相关的项标注影响：
  - **形态/键名（D-1 相关）**：新增 N-7（`provenance` 键名已被 pool_snapshot/wb_period_ab 等 8 文件复用）→ 建议把"键名"并入 D-1 选项。
  - **writers[] 位置（D-3 相关）**：若选"文件内 `writers[]`"，§8-A 的 `_prior_writers` 变为必需（引入一次前置读，必须 try/except 降级）；若选"仅刷新器 ledger"，则 `_prior_writers` **不需要**，W-1..W-3 零新增 I/O。
  - **归属语义（D-2 相关）**：ledger 需区分 `written_by`（直接写入者）与 `triggered_by`（触发者），否则 N-10 的死配置与假告警无法消除。
  - **`KNOWN_WRITERS` 常量（H-2 相关）**：§8-D 的名单是**策略值**，需 Kaka 签署；未签署前不得应用。
  - **运行自检/刷新器（H-5 相关）**：§9 的 T-1..T-10 会触碰 `output/sanity_check/` 与刷新器产物 ⇒ 需 H-5 授权后再执行。

## 13. 未由本会话取得证据的验收项（**NOT_EVIDENCED_BY_AGENT**）+ 复核命令

| 卡内验收项 | 状态 | 原因 | 建议复核命令（由 orchestrator/WorkBuddy 执行） |
|---|---|---|---|
| 输入文件哈希前后一致（`inputs[].sha256`） | 未取证 | 本会话无 shell，无法重算 | `cd "<root>" && shasum -a 256 SYSTEM_ROLE_CONTRACT.md AGENTS.md output/audit/c12_c13_governance_audit_20260923.md daily_sanity_check.py feedback/ml_rank_lens.py triad_dispatch.py refresh_audit_lenses.sh`（与卡内 7 条逐一对齐） |
| 越界写入 = 0（窗口前后文件清单对账） | 未取证 | 同上 | `find "<root>" -newermt '2026-09-23 10:14' -type f -not -path '*/.git/*' \| sort`（预期仅本回执 + 控制面自身状态文件）；`git status --porcelain` |
| 声明事实的行号锚点 | 已取证 | — | 本文所有锚点均为本次 grep 命中行号（可复跑 §4 各行的 pattern） |
| DEL-1..DEL-6 产出形态 | 部分偏离 | dispatcher 单写约束 | 如需独立文件落到 `output/audit/`，需一次独立写入授权 |

## 14. 阻塞与下一步所需授权

**无阻塞。** 下一步（按序）：

1. **orchestrator**：跑 §13 的两条复核命令，确认输入哈希不变 + 越界写入为 0（本轮回执是本会话唯一写入）。
2. **Kaka 裁定**：D-1（形态/键名，含 N-7）→ D-2（归属语义，含 N-10）→ D-3（`writers[]` 位置）→ `KNOWN_WRITERS` 签署（H-2）→ N-4（`win is None` 是否显式登记）。
3. **授权后**才谈应用：本卡 `patch_application: FORBIDDEN`，§8 的 diff 必须在一个**新的、显式授权**的应用卡内、于备份 + 哈希基线之后执行（§10）。
4. `FIX-C13-A` / `FIX-C13-D` 不在本卡范围，本回执**未纳入**。

## 15. 结论

DEL-1..DEL-6 全部产出（§5-§10，逐文件 diff 已标 `UNAPPLIED`）。相对上游的增量是**证据级修正与缺口补全**：ml_rank_lens.py 实为 3 个写入点（N-1）、刷新器 heredoc 缺 `import os` 会产生"绿色但窗口滞留"的静默失效（N-2）、C13 在 `win is None` 时存在判定盲区（N-4）、时区不对称会导致假阳性（N-5）、`provenance` 键名已被仓库复用（N-7）、ledger 归属需区分 written_by/triggered_by（N-10）。命名与形态沿用上游，未另起一套等价方案，未重复落盘同义文档。U-1 与 U-2..U-6 全篇保持 UNKNOWN。受保护域零修改，本会话唯一写入即本回执。
