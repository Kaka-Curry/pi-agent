- Task ID: 20260923-FIX-C13-B-PROPOSAL
# Agent 回执 · 20260923_fix_c13_b_proposal

- **task_id**：`20260923_fix_c13_b_proposal`
- **status**：`awaiting_approval`
  - 会话层（本回执对应的受限动作：读输入 + 写本回执）**全部约束满足**；
  - 卡层验收（`acceptance_of_proposal_deliverable`：DEL-1..DEL-6 由 `execution_agent = Claude Code` 产出）**未达成** ⇒ 整体取 `awaiting_approval`。
  - 触发依据：任务卡 `execution_agent = "Claude Code"` 且卡内 note 明写「**Hermes 不代跑该卡**」，而实际调用链是 `control_plane/task_dispatcher.py`（`L119-125`）以 `hermes -z <prompt> --safe-mode` 调用 **Hermes** 执行；`validate()`（`L48-59`）**不校验 `execution_agent`** ⇒ 角色/执行代理不匹配，属 `SYSTEM_ROLE_CONTRACT.md`「授权不明确必须停止而非猜测」的 STOP 情形。
- 执行代理（实际）：**Hermes**（经 task_dispatcher 派发）
- 任务模式：`PROPOSAL_ONLY` ｜ `execution_authorized = false`
- 项目根：`/Users/kaka/stock 0518/adaptive_factor_search`
- 回执生成时刻：2026-09-23（CST = UTC+08:00）
- **本会话唯一落盘 = 本回执 1 件。未应用任何补丁；所有 diff 均为 UNAPPLIED 草案。**

---

## 1. files read（已读文件 + 哈希核对状态）

> **哈希能力声明（必读）**：本会话**无 shell/终端工具**（可用工具仅 read/search/write/patch），**无法执行 `shasum`/`git`/`find`**。故下表哈希列 = **任务卡/上游文档声明的值**，逐项标注**我方实际核到的层级**：`BYTES_OK` = 读到的字节数与声明**完全一致**；`READ_FULL` = 全文通读；`GREP` = 仅定向检索。**哈希未由本会话重算 ⇒ 不得视为已独立验证。**

### 1.1 任务卡 inputs[] 七件

| # | 路径 | 声明 bytes | 实读 bytes | 声明 sha256（未重算） | 核对 |
|--:|---|--:|--:|---|---|
| 1 | `SYSTEM_ROLE_CONTRACT.md` | 4,369 | 4,369 ✅ | `d5e1ef7c442ac652c93c2c30402e5e684dd795ce606f50915e6b0d7e4c7877ac` | BYTES_OK · READ_FULL |
| 2 | `AGENTS.md` | 3,383 | 3,383 ✅ | `84c7e63e56e1c5d601f4cf5e9d4ed216b8412b3d15b5efd65fd3fb4654271fee` | BYTES_OK · READ_FULL |
| 3 | `output/audit/c12_c13_governance_audit_20260923.md` | 16,956 | 16,956 ✅（211 行） | `7c5f58af7c4a4d3cda889ba703caa93098285221b76024e28a819c9dd9119971` | BYTES_OK · READ_FULL |
| 4 | `daily_sanity_check.py` | 57,480 | 57,480 ✅（1,166 行） | `2ba80f94b677697d6d8cf82fc37cb19196680ca4db8dca5adcc1d457258faa62` | BYTES_OK · READ `L760-919` + GREP |
| 5 | `feedback/ml_rank_lens.py` | 14,471 | 14,471 ✅（386 行） | `5a9db647985587e040a56ac31eb7ea2cc642a38bc6f97e66844b444f7f4211e3` | BYTES_OK · READ_FULL |
| 6 | `triad_dispatch.py` | 11,253 | 11,253 ✅（345 行） | `a108358fac2a25717d97d6e9f38f799bd79cba47bd475d6d8b63778211468677` | BYTES_OK · READ_FULL |
| 7 | `refresh_audit_lenses.sh` | 11,156 | 11,156 ✅（257 行） | `be2fd14b02b2880ae8a99ec08ab1b0a4f3301d59cc4b68cb493adce3bdea20ff` | BYTES_OK · READ_FULL |

### 1.2 upstream_artifacts[] 一件

| # | 路径 | 声明 bytes/lines | 实读 | 声明 sha256（未重算） | 核对 |
|--:|---|--:|--:|---|---|
| 8 | `output/audit/c13_b_writer_provenance_proposal_20260923.md` | 23,280 / 372 行 | 23,280 ✅ / 372 行 ✅ | `10069ebe965fcb2f77b644e8a205c4000d10ab44512e9e502d973b52d47a9c4e` | BYTES_OK · **READ_FULL（§A–§K 全通读）** |

### 1.3 控制面既有状态（只读）

| # | 路径 | bytes | 用途 |
|--:|---|--:|---|
| 9 | `control_plane/tasks/running/20260923_fix_c13_b_proposal.json` | 11,202 ✅ | 任务卡**当前实际位置**（被 dispatcher `L112-113` 从 `pending/` 移入）；字节数与先前回执声明的 `233fdde7…` 卡（11,202 B）**一致** |
| 10 | `control_plane/receipts/20260923_fix_c13_b_proposal_receipt.md` | 10,566 | Hermes/PI 侧既有编排回执（122 行） |
| 11 | `control_plane/README.md` | 598 | 目录约定（§「任务缺角色/模式/授权/验收/回滚 → 移入 awaiting_approval」） |
| 12 | `control_plane/task_dispatcher.py` | 5,427 | 派发器（`ALLOWED_MODES`/`validate`/`build_prompt`/移动语义） |
| 13 | `control_plane/tasks/{pending,awaiting_approval,completed}/` | — | 目录枚举：**均只有 `.gitkeep`**（`pending/` 空、`awaiting_approval/` 空） |

### 1.4 产物侧事实取证（只读；用于验证 §A-5/§A-12/§C-3）

| # | 路径 | bytes | 结论 |
|--:|---|--:|---|
| 14 | `output/audit_lens_last_run.json` | 1,386 ✅ | `generated_at="2026-09-20T11:17:12"`（**无时区**）、`log_dir="/tmp/audit_lens_20260920_111534"` ⇒ 支持 §A-5/§A-14；⇒ `generated_at[:19]` 加时区后**不变** |
| 15 | `output/ml_rank_lens.json` | 7,484 ✅（317 行） | 顶层**无 provenance 类键**（`generated_at/signal_date/model_status/backend/…`）⇒ 支持 §A-12 |
| 16 | `output/triad_board.json` | 1,332 ✅（51 行） | 顶层 9 键（`asof/signal_date/l1/ml/paper/targets/gates/roles/this_week`）**无 provenance**；`asof="2026-09-22T20:30:09+08:00"` ⇒ 支持 §A-3/§A-12 |

### 1.5 窄口径定向检索（仅键名碰撞核查，非扩读）

| # | 路径 | 命中 | 用途 |
|--:|---|---|---|
| 17 | 全仓 `provenance\|written_by\|writer_run_id\|KNOWN_WRITERS` | 30 命中 / 8 文件 | 见 **G-9 命名碰撞** |
| 18 | `pool_snapshot.py` | `L93-99` 元数据键列表含 `"provenance"`；`L387`/`L612` 值为**字符串**常量 | 同上 |
| 19 | `wb_period_ab.py` | `L739` `"provenance": {**prov, "provenance_excluded": …}`（**dict，语义=数据来源取证**） | 同上 |

**未读（严格遵守任务卡「不得顺手扩读」）**：`feedback/a_stock_ml_lens.py`、`feedback/kronos_lens.py`（对应 §J **U-2**）、`output_cleanup.py`（**U-4**）、全仓消费者调用图（**U-3**）、`daily_core.py` 执行 wrapper 证据（**U-1**）。以上在本回执中**一律保持 UNKNOWN**。

---

## 2. files written（写入集合）

| # | 路径 | 允许路径 | 说明 |
|--:|---|---|---|
| 1 | `control_plane/receipts/20260923_fix_c13_b_proposal_agent_receipt.md` | `control_plane/receipts/` ✅ | **本回执，本次唯一写入** |

**未由本会话产生、但随后会由 `task_dispatcher.py` 自身写入**（预先声明，避免窗口对账误判）：`control_plane/receipts/20260923_fix_c13_b_proposal_dispatcher_receipt.md`（`L34-42`）、`…_dispatcher.log`（`L136-139`）、以及卡文件从 `tasks/running/` → `tasks/completed/`（`L142-146`，条件：本进程 rc=0 且本回执存在）。

**未写入 `output/audit/`**：本会话**未**新落盘方案文档，理由是任务卡 `upstream_artifacts[0].note` 明令「**禁止重复落盘同义文档**」；增量互校结论全部内嵌于本回执。

---

## 3. 受保护域声明（explicit）

> **本会话未修改任何受保护域的任何文件或状态。**

逐项声明：**未**修改持仓 / 交易 / 成交 / 成本 / 股数 / 账户归属（`data/holdings.json`、`data/dual_account_holdings.json`、`data/guardian_targets.json` 及其上游事实**均未被读写改写**）；**未**改评分数学 / 因子公式 / 权重 / 选股闸门 / PIT / 实验臂；**未**改 `cron` / `launchd` / 刷新频率 / 写入窗口；**未**改发布策略 / manifest 降级规则 / 白名单 / 发布门禁；**未**对 4 个 input 源码/脚本做任何编辑；**未**执行 `git` 写操作；**未**读取或输出任何 api_key / token / 凭证值；**未**应用任何补丁（`patch_application: FORBIDDEN` 遵守，§5 全部 diff 标注 **UNAPPLIED**）。

**未运行的命令**：日链（`daily_core.py`）、刷新器（`refresh_audit_lenses.sh`）、发布器、`daily_sanity_check.py`、pytest、Hermes 优化器——**一律未运行**（本会话亦无执行工具）。

**越界写入核验**：写入集合 = 1 件（§2），且落在 `allowed_paths` 内。**窗口对账（`find -newermt` / `comm -13` / `git status --porcelain` 计数）本会话无法执行**（无 shell 工具）⇒ 标注 `WINDOW_RECONCILE: NOT_PERFORMED_BY_AGENT`，建议由 Hermes/编排层用既有方法复核（命令：`find . -type f -newermt '-60 minutes' | grep -v -e .git -e __pycache__`、`git status --porcelain | wc -l`）。**本会话可提供的最强核验 = 读取记录（§1）唯一且写入 1 件（§2）。**

---

## 4. 与上游提案（`c13_b_writer_provenance_proposal_20260923.md`）的互校结论

### 4.1 复核为**成立**的上游事实（我方独立读源确认）

| 上游事实 | 我方证据 | 结论 |
|---|---|---|
| A-4 `LOG_DIR` 天然运行标识 | `refresh_audit_lenses.sh` **`L77`** `LOG_DIR="/tmp/audit_lens_$(date +%Y%m%d_%H%M%S)"` | ✅ 成立 |
| A-5 汇总 `generated_at` 无时区 | 同文件 **`L230`** `datetime.datetime.now().isoformat(timespec="seconds")`；实测 `output/audit_lens_last_run.json:2` = `"2026-09-20T11:17:12"` | ✅ 成立 |
| A-6 窗口推导 | `daily_sanity_check.py::_refresher_window` **`L793-804`**（end=`generated_at[:19]` `L799`；start=`log_dir.rsplit("_",2)` `L800-804`） | ✅ 成立（上游记 `L793-805`，微差 1 行） |
| A-7 受检 4 项 | `LATEST_WINS_SOURCES` **`L769-774`** 恰 4 项（`a_stock_ml_lens/kronos_lens/ml_rank_lens/triad_board`） | ✅ 成立 |
| A-8 现行判定 | `check_latest_wins_sources` **`L851-906`**：`signal_date` 判过期 `L878-882`；mtime 越窗判第二写者 `L883-886`；覆盖 0 告警 `L887-890`；PASS `L898-901`；WARN `L903-906` | ✅ 成立 |
| A-14 `[:19]` 取值 | `L799` 实测 | ✅ 成立 |
| C-3 改时区不破坏窗口 | `[:19]` 截断逻辑（`L799`）+ 实测值形如 `2026-09-20T11:17:12` ⇒ 变为 `…+08:00` 后前 19 字符不变 | ✅ **成立**（本次变更的关键兼容前提已证） |
| A-2/A-3 `triad_board` | `triad_dispatch.py::write_board` **`L289-297`**（JSON 写于 `L292-294`）；`build_board` `L151-231`，`asof` = `_now().isoformat(...)` **`L187`** | ✅ 成立（上游记 `L289-296`，微差） |

### 4.2 **修正**上游事实（发现错误，需并入执行代理的 delta）

| 上游 | 问题 | 我方证据 |
|---|---|---|
| **A-1**「`ml_rank_lens.json` … **两个写入点**：主线 L362-363、早退分支 L244-257」 | ❌ **不完整：实为 3 个写入点**。漏掉 `prices.empty` 分支 | `feedback/ml_rank_lens.py`：`OUT_JSON.write_text` 命中 **`L234`**（在 `if prices.empty:` 内，payload `L227-233`）、**`L255`**（`bundle is None`）、**`L362`**（主线）。且 **`L227-233` 的 payload 连 `signal_date` 键都没有** ⇒ 该状态产物在 C13 会落 `nostamp`（「无 signal_date」）分支（`daily_sanity_check.py:879-880`） |

---

## 5. 增量交付（DEL-1…DEL-6 的**缺口补齐**；非替换上游方案）

> 口径：上游 §A–§G 已覆盖六件骨架，**本回执只做互校、找缺口、补测试与回滚细节**（符合任务卡 note：「禁止换一套命名另起等价方案」）。以下 **G-1…G-10 为新增发现**，均附证据；**全部 diff 为 UNAPPLIED 草案，未写入任何生产文件**。

### DEL-1（增量）写入点全清单 + 「不改写出时机」论证

| # | 文件 | 函数 / 分支 | 行号锚点（写入语句） | 上游是否覆盖 | 需注入字段 |
|--:|---|---|---|---|---|
| W-1 | `feedback/ml_rank_lens.py` | `run()` → `prices.empty`（**no_factor_panel**） | **`L234`**（payload 组装 `L227-233`） | ❌ **漏**（G-1） | `written_by/written_at/writer_run_id/source_asof/writers[]`；**`source_asof` 取值待裁定**（该分支无 `signal_date`，见 D-2 扩展） |
| W-2 | 同 | `run()` → `bundle is None`（**missing_model**，早退） | **`L255`**（payload `L244-253`） | ✅ §B M-1 | 同上，`source_asof = payload["signal_date"]` |
| W-3 | 同 | `run()` → 主线 | **`L362`**（payload `L338-360`） | ⚠️ §B 提到、**§E diff 未出现**（G-2） | 同上 |
| W-4 | `triad_dispatch.py` | `build_board()` 产物 → `write_board()` | **`L292-294`**（dict 构造 `L186-227`） | ✅ M-2 | 同 W-2（`source_asof = signal_date`，**非** `asof`） |
| W-5 | `refresh_audit_lenses.sh` | 汇总 heredoc | **`L237`**（doc 构造 `L229-236`；`generated_at` `L230`） | ✅ M-3（但 `_append_writers` 未定义，G-3） | `writers[]` 台账 + `generated_at` 带时区；**须区分 `written_by`（直接写入者，未知）与 `triggered_by`（刷新器）**（G-7） |
| W-6 | `daily_sanity_check.py` | `check_latest_wins_sources` | **无产物写入**（`L851-906` 只读判定 + `ck.add`） | ✅ M-4 | 只增 `KNOWN_WRITERS` 与 provenance 优先分支 |

**「不改变写出时机/内容语义」论证（含新增必要条件）**

1. 5 个写入语句（`W-1..W-5`）的**位置、条件、调用顺序全部不变**——增量仅在 `json.dumps(payload)` **之前**向 `payload` 字典追加键（上游 §E 亦同形）。已证：三处 `OUT_JSON.write_text` 与 `OUT_MD.write_text` 成对出现（`L234/235`、`L255/256`、`L362/363`），MD 渲染只读具名字段（`_render_md` 全篇 `payload.get(...)`），**追加键不影响 MD 与 JSON 的既有键**。
2. `triad_dispatch.write_board()` `L292-294` 的写语句与其前 `OUTPUT.mkdir`（`L290`）不动；`asof`（`L187`）原字段保留。
3. `refresh_audit_lenses.sh` 的**退出码语义不受影响**：`exit 0/1` 位于汇总落盘**之后**（`L248-257`）⇒ 新增 `writers[]` 不改变调度可见的成败信号。
4. **新增必要条件（我方补充，上游未列）**：`writers[]` 追加式要求写前**读取旧产物**。该读**必须失败降级**——旧文件缺失/损坏时 **`writers` 退化为 `[本次记录]` 并照常写**，**不得**因读失败而不写、抛异常或改变返回码。这是「不改变写出时机」的**硬边界**，须写入执行代理的实现与测试（见 T-13）。
5. 上游 A-9（`SKIP_TRIAD_BOARD` 全仓无设置点）与我方读到的 `triad_dispatch.main()`（`L329-341` 恒调 `write_board()`）一致 ⇒ 日链必然写 `triad_board.json`，与本次变更无关。

### DEL-2（增量）schema 规格与**新增待裁定项**

上游 §C-2 字段规格（`written_by`/`written_at`/`writer_run_id`/`writers`/`source_asof`/`signal_date`）**复核无异议**，补三条：

1. **挂载形态仍为待 Kaka 裁定**（§I **D-1** 嵌套 vs 扁平）——**本回执不视为既成事实**，仅复述选项与影响：嵌套=新增 1 键、检测简单；扁平=4 个顶层键、与既有 `generated_at` 同级，但**顶层键名更易与既有约定碰撞**（见 G-9）。
2. **G-9 命名碰撞（新增，上游未列）**：键名 `provenance` **在本仓已被占用**——
   - `pool_snapshot.py:93-99`：`"provenance"` 是池快照元数据键列表成员，`L387`/`L612` 处值为**字符串**常量（`PROVENANCE_PRODUCTION`）；
   - `wb_period_ab.py:739`：`"provenance"` 值为 **dict** 且语义是**数据来源取证**（含 `provenance_excluded`）。
   ⇒ 与本方案「**写入者**自证」语义**不同**。对 4 个目标 JSON 无功能破坏（不同文件），但会造成**同名异义**（跨产物工具、人读、未来 schema 收敛时易混）。
   ⇒ **建议把「键名是否改为 `writer_provenance` / 命名空间化」并入 §I D-1 一并由 Kaka 裁定**；本回执**不代决**。
3. **截断口径不一致（G-8）**：§C-2 说文件内 `writers[]` 上限 **10**，§E 用 `hist[-10:]`，而刷新器台账 §E 写「上限 **50**」（§I **D-3 (c)** 两者兼有）。⇒ 需在 schema 中**分别**明确「文件内 10 / 台账 50」并用同一可测语义（保留**最新** N 条）；`writer_run_id` 去重键（§E `L196`）也应写成明确定义，而非仅示例代码。

### DEL-3（增量）消费者兼容 + C13 分支的**两处实质缺口**

上游 §D 的 4 个具名键消费者（`phase_label.py` → `a_stock_ml_lens.json`；Kronos 透镜 → `kronos_lens.json`；ML 排名消费方 → `ml_rank_lens.json`；`triad` 系列 → `triad_board.json`）兼容结论（新增键对老消费者零影响）**复核无异议**。补齐：

- **G-5（重要）`KNOWN_WRITERS` 两条为惰性条目 ⇒ 误报不会消失**：在 §I **D-2 选项 (a)**（范围外两文件不改造，§B M-5 排除）下，`a_stock_ml_lens.json` / `kronos_lens.json` **永远不带 `provenance`** ⇒ C13 永远走**回退分支**（窗口判定）⇒ 这两项的「第二写者」误报**保留**。故 §D-1 表中「日链写入（窗口外，合法）→ ✅ 不再报第二写者」的收益**只覆盖 `ml_rank_lens.json` / `triad_board.json` 两项**；`KNOWN_WRITERS` 里对应的两条 `refresh_audit_lenses.sh` 是**永远不会被命中的死配置**。⇒ 建议：要么在 D-2 改选选项 (b)，要么在 C13 文本中对该两项**显式降级为「未知写入者（无 provenance）」并标注成因**，避免读者以为已修好。
- **G-7 台账语义冲突**：§C-2 定义 `written_by` = 直接写入者；但刷新器台账在选项 (a) 下要登记的是**触发者**。若用同一字段承载两种含义，会与 §C-2 冲突并污染未来归因。⇒ 台账元素需**拆两字段**：`written_by`（直接写入者，未知时保持 `null`/`UNKNOWN`，**不得**填刷新器名）与 `triggered_by`（`refresh_audit_lenses.sh`）。
- **G-6 时区口径（`written_at` vs mtime）**：§E `L253-256` 用 `written_at[:19]`（写入方**本地时区**字符串）对比 `datetime.fromtimestamp(st_mtime)`（**本机本地**时区）。同机同 TZ 通常一致，但跨 TZ/容器/UTC 环境会**系统性误报 `PROVENANCE_MTIME_MISMATCH`**。⇒ 明确单一基准（建议两侧统一转 UTC 后比较），并写入测试（T-10）。
- 回退分支**保留**：无 `provenance` 的老产物行为**逐字保持现状**（`L883-886` 原逻辑）——**必须**保留，且需有回归测试（T-8）作为**变更前的基线快照**。

### DEL-4（增量）可应用的 diff 草案（**UNAPPLIED**；上游 §E 不可直接应用）

**上游 §E 不可应用的原因（G-3/G-4，全部为实测）**：① diff 用 `@@` 占位、**无行号与上下文行**，不是合法 unified diff；② `ml_rank_lens` 只给 1 个写入点（漏 `L234` 与 `L362`，**G-1/G-2**）；③ 引用**未定义符号**：`_load_prior()`（ml_rank_lens，未定义）、`_provenance()`（`triad_dispatch` diff 引用但 helper 只加在 ml_rank_lens diff 内）、`_append_writers()`（刷新器 heredoc，未定义）、`unknown` / `mismatch` 两个 list（`daily_sanity_check.py` 现有 list 只有 `stale/second/nostamp`，`L868-870`）。

**执行代理需按下列锚点补全 hunk（示意为 UNAPPLIED 草案，行号锚点为实测）：**

```diff
--- a/feedback/ml_rank_lens.py        (14,471 B; anchors L26 / L227-236 / L244-257 / L338-368)
+++ b/feedback/ml_rank_lens.py
@@ (L26 附近，新增 helper)
+def _load_prior_writers(path: "Path") -> list[dict]:
+    """读旧产物里的 writers[]；任何失败都必须降级为空列表（绝不改变写出时机）。"""
+    try:
+        return list((json.loads(path.read_text(encoding="utf-8")) or {}).get("provenance", {}).get("writers") or [])
+    except (OSError, json.JSONDecodeError, AttributeError, TypeError):
+        return []
+
+def _provenance(*, source_asof: str | None, file_path: "Path") -> dict:
+    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")   # 带时区
+    run_id = os.environ.get("LENS_WRITER_RUN_ID") or f"ml_rank_lens_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
+    rec = {"written_by": "feedback/ml_rank_lens.py", "written_at": now,
+           "writer_run_id": run_id, "source_asof": str(source_asof or "")}
+    hist = _load_prior_writers(file_path)
+    if not hist or hist[-1].get("writer_run_id") != run_id:
+        hist = hist + [rec]
+    return {**rec, "writers": hist[-10:]}
@@ (L227-236  W-1  no_factor_panel)  ← 上游漏掉，必须补
+        payload["provenance"] = _provenance(source_asof=None, file_path=OUT_JSON)
         OUT_JSON.write_text(...)        # L234 位置/条件不变
@@ (L244-257  W-2  missing_model)
+        payload["provenance"] = _provenance(source_asof=payload.get("signal_date"), file_path=OUT_JSON)
         OUT_JSON.write_text(...)        # L255 位置/条件不变
@@ (L338-368  W-3  主线)  ← §E 未给出，必须补
+    payload["provenance"] = _provenance(source_asof=payload["signal_date"], file_path=OUT_JSON)
     OUT_JSON.write_text(...)            # L362 位置/条件不变
```

```diff
--- a/triad_dispatch.py             (11,253 B; anchors L23-27 / L186-227 / L289-297)
+++ b/triad_dispatch.py
@@ (L23-27 附近: 新增 os → 已 import os (L14)；新增 helper 于 L150 之前，避免“引用未定义”)
+def _writer_provenance(*, source_asof: str | None) -> dict:
+    run_id = os.environ.get("LENS_WRITER_RUN_ID") or f"triad_board_{_now().strftime('%Y%m%d_%H%M%S')}"
+    return {"written_by": "triad_dispatch.py",
+            "written_at": _now().isoformat(timespec="seconds"),      # _now() 已带 CST(+08:00), L27/L36-37
+            "writer_run_id": run_id, "source_asof": str(source_asof or "")}
@@ (L186-191, 紧跟 "asof" 之后)
         "asof": _now().isoformat(timespec="seconds"),   # 原字段保留（D-4 待裁定）
         "signal_date": signal_date,
+        "provenance": _writer_provenance(source_asof=signal_date),
     # L289-297 write_board() 写入语句不动
```

```diff
--- a/refresh_audit_lenses.sh        (11,156 B; anchors L77 / L208-240 / L248-257)
+++ b/refresh_audit_lenses.sh
@@ (L77 之后)
+LENS_RUN_ID="audit_lens_$(date +%Y%m%d_%H%M%S)"      # 与 LOG_DIR 同一时刻来源
+export LENS_WRITER_RUN_ID="${LENS_RUN_ID}"           # 供各透镜子进程自证
@@ (L229-236 heredoc 内)
-    "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
+    "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),  # [:19] 兼容 (L799 已证)
+    "writers": _append_writers(out, run_id=os.environ.get("LENS_WRITER_RUN_ID"),
+                               files=["a_stock_ml_lens.json","kronos_lens.json","ml_rank_lens.json"],
+                               limit=50)   # _append_writers 必须在本 heredoc 内定义（上游缺失，G-3）
+                                           # 元素须区分 written_by(直接写入者,未知→null) 与 triggered_by(刷新手) (G-7)
# L248-257 退出码块不动（落盘之后）
```

```diff
--- a/daily_sanity_check.py         (57,480 B; anchors L767-774 / L851-906)
+++ b/daily_sanity_check.py
@@ (L767 后)
+KNOWN_WRITERS = {                        # 策略常量，须 Kaka 签署（H-2）；G-5：后两条在 D-2(a) 下为惰性
+    "ml_rank_lens.json":    {"feedback/ml_rank_lens.py"},
+    "triad_board.json":     {"triad_dispatch.py"},
+    "a_stock_ml_lens.json": {"refresh_audit_lenses.sh"},
+    "kronos_lens.json":     {"refresh_audit_lenses.sh"},
+}
@@ (L868-870: 新增两个 list，上游 §E 引用但未声明，G-3)
     stale: list[str] = []
     second: list[str] = []
     nostamp: list[str] = []
+    unknown: list[str] = []
+    mismatch: list[str] = []
@@ (L883 之前: provenance 优先分支；唯一时区基准见 G-6)
+        prov = (d.get("provenance") or {}) if isinstance(d, dict) else {}
+        if prov:
+            wb = str(prov.get("written_by") or "")
+            if wb not in KNOWN_WRITERS.get(name, set()):
+                unknown.append(f"{name}(written_by={wb or 'EMPTY'})")
+        elif win is not None:
             ... 原 L883-886 窗口判定逐字保留（老产物行为不变）...
@@ (L891-906: det 汇总须把 unknown / mismatch 并入文本)
```

> 上述 4 块**均为草案**，**未应用、未写入任何生产文件**；行号锚点已实测，hunk 上下文行由执行代理补全后才是合法 unified diff。

### DEL-5（增量）测试计划（上游 T-1..T-4 保留 + 新增 T-5..T-13；**未执行**）

> **执行纪律**：授权后应在**项目副本树**（scratch 目录）内跑写型测试，避免污染生产 `output/`；`daily_sanity_check.py` 本身是写型（会写 `output/sanity_check/*` 与 `data/output_staleness_state.json`，即 §H **H-5**），须单独授权。

| # | 场景 | 造法（只读/单测） | 可执行命令（授权后） | 预期输出 |
|--:|---|---|---|---|
| T-1..T-4 | 刷新器写入 / 日链写入 / 未知写入 / 老产物回退 | 上游 §F 原样保留 | — | — |
| **T-5** | **W-1 `no_factor_panel` 分支**（上游漏测） | monkeypatch `load_factor_panel()` 返回空 DataFrame | `python -m pytest test_c13_b_provenance.py -q -k no_factor_panel` | `ml_rank_lens.json` **仍**被写出（条件不变）且含 `provenance`；`source_asof` 按 D-2 裁定取值（无 `signal_date`） |
| **T-6** | W-2 `missing_model` 早退分支 | monkeypatch `load_bundle()` → `None` | `... -q -k missing_model` | `model_status="missing_model"` + `provenance.writer_run_id` 存在；进程 rc=2 不变（`ml_rank_lens.py:376-378`） |
| **T-7** | 未知写入者 → `UNKNOWN_WRITER` | 单测把 `written_by` 改 `rogue.sh` | `... -q -k unknown_writer` | C13 = WARN，文本含 `written_by=rogue.sh`；**不**出现旧措辞「第二写者」 |
| **T-8** | 老产物回退**逐字回归** | 用当前 4 个 JSON 原样（无 provenance） | `... -q -k legacy_fallback` | C13 文本与变更前**逐字一致**（先固化基线快照再比） |
| **T-9** | **G-5 惰性条目守卫** | `a_stock_ml_lens.json` 无 provenance 且 mtime 越窗 | `... -q -k inert_known_writer` | 断言**仍报**窗口越界（把已知限制固化为测试，防误以为已修） |
| **T-10** | **G-6 时区口径** | 将 `written_at` 设为同一时刻的 `+00:00` 表示 | `... -q -k provenance_mtime_tz` | 按 D-3 裁定：统一 UTC 后**不应**误报 `PROVENANCE_MTIME_MISMATCH` |
| **T-11** | `writers[]` 截断 | 连续 11 次注入 | `... -q -k writers_cap` | 文件内 `len(writers) == 10` 且保留**最新** 10 条（台账侧验证上限 50） |
| **T-12** | `_refresher_window` 回归（**可不跑刷新器**） | 直接把 `generated_at` 换成带 `+08:00` 的值喂给纯函数 | `python -c "from daily_sanity_check import _refresher_window as f; print(f({'generated_at':'2026-09-20T11:17:12+08:00','log_dir':'/tmp/audit_lens_20260920_111534'}))"` | 输出与改前一致：`('2026-09-20T11:15:34', '2026-09-20T11:17:12')` |
| **T-13** | **写前读失败降级**（DEL-1 第 4 条） | 把旧 `ml_rank_lens.json` 写成非法 JSON 后运行 | `... -q -k prior_read_failure` | 进程**仍写出**文件、`writers=[本次]`、rc 不变；**无异常逃逸** |
| T-14 | 既有测试不回归 | — | `/Users/kaka/miniconda3/bin/python -m pytest -q`（AGENTS.md：239 个测试 ≈4s） | 全绿（守卫「不改打分数学」） |

### DEL-6（增量）回滚方案

**回滚点（变更前必须建立）**

```bash
# 代码侧（4 件）
cp feedback/ml_rank_lens.py   feedback/ml_rank_lens.py.bak_<ts>
cp triad_dispatch.py          triad_dispatch.py.bak_<ts>
cp refresh_audit_lenses.sh    refresh_audit_lenses.sh.bak_<ts>
cp daily_sanity_check.py      daily_sanity_check.py.bak_<ts>
# 产物侧（5 件，供比对/必要时还原）
cp output/ml_rank_lens.json output/triad_board.json output/audit_lens_last_run.json \
   output/a_stock_ml_lens.json output/kronos_lens.json  <backup_dir>/
```

- **回滚命令**：`cp *.bak_<ts> <原名>`；或 `git checkout -- <4 文件>`（**本会话未做任何 git 操作**）。
- **产物侧是否需要回滚？—— 判定：不需要。理由**：① `provenance` 为**附加键**，老消费者按具名键取值（§D，已证 `_render_md`/`render_md` 只读具名字段）；② `audit_lens_last_run.json` 的 `writers[]` 为追加式残留；③ 其 `generated_at` 即使已带 `+08:00`，回滚后的 `_refresher_window` 仍取 `[:19]`（`L799` 已证）⇒ **行为不变**。⇒ **产物回滚只用于「想把文件恢复成无 provenance 的干净态」这一可选诉求**。
- **写前/写后哈希基线**：上游 §A 末与 §G-3 已列（4 源码 + 5 JSON + 4 验收基线）。**本会话无法计算哈希**（无 shell 工具）⇒ 建议授权执行时由执行代理或 WorkBuddy 用 `shasum -a 256` 记录；**验收基线必须不变**：`data/holdings.json`、`data/dual_account_holdings.json`、`output/latest/latest_score_manifest.json`、`output/sanity_check/sanity_20260922.json`。

---

## 6. UNKNOWN 逐字保持（未作任何归因）

- **U-1**：2026-09-22 20:30:08/09 的 `ml_rank_lens.json` + `triad_board.json` 连写，其**具体调用者仍为 `UNKNOWN`**。本回执**未归因**、**未据此修改任何写入方**。现有证据仍为：结构上符合 `daily_core.run_pipeline()` 连写特征（L541→L546，相隔约 1s）；但 workbuddy.db `automation_runs` 该时段无运行、`daily_decision_attempts.log` 无 20:30 档、`launchd_daily_decision.out` 未覆盖该时刻。补证所需：`daily_core` 执行 wrapper 的 **pid + argv + 起止时刻**（**除非出现新证据，否则保持 UNKNOWN**）。
- **U-2 / U-3 / U-4 / U-6**（范围外两文件写入点结构、全量消费者调用图、`output_cleanup.py` 白名单、`SKIP_TRIAD_BOARD` 设计意图）：**全部保持 `UNKNOWN`**；本会话**未**为求证而扩读（§1.5 仅做键名碰撞检索）。
- **U-5（= 上游审计 §五 U-2）「刷新器失败路径是否跳过 `audit_lens_last_run.json` 落盘」**：**证据就绪，但不代替裁定**。`refresh_audit_lenses.sh` 是**本卡声明输入**，读它不构成扩读：汇总落盘在 `L208-240`，**其后的唯一 `exit` 在 `L248-257`**，循环内只有 `continue`（`L118/L124/L131`）⇒ **失败/超时/缺失都不跳过汇总落盘**；唯一跳过情形是 `SUMMARY_PY` 解析失败（`L205-206`），且彼时会打印显式 `[SILENT-FAIL]`。⇒ 建议由 Kaka/PI 确认后把该项从 `UNKNOWN` 改为「已证（不跳过）」，**本回执不自行改写卡片状态**。

---

## 7. 阻塞与下一步所需授权

**未自行扩权**；未触碰 `prohibited_domains`；未越出 `allowed_paths`。本回执取 `awaiting_approval` 的**三项理由**：

1. **执行代理不匹配（主因）**：卡指定 `execution_agent = Claude Code` 且 note 写「Hermes 不代跑该卡」，实际由 `task_dispatcher.py` 以 Hermes 执行，`validate()`（`L48-59`）**不校验** `execution_agent`。⇒ 需 Kaka/PI 裁定：由 Claude Code 重跑并产出 `output/audit/` 下的 DEL-1..DEL-6；或**采信上游 PI 方案 + 本回执增量**作为交付。
2. **DEL-1..DEL-6 未按卡产出**：本会话只交付「互校 + 缺口 + 增量草案」（内嵌本回执），**未**产出六件独立文档（遵守「禁止重复落盘同义文档」）。故 `acceptance_of_proposal_deliverable` **第 1 条未达成**。
3. **全部待 Kaka 的裁定/授权项**（执行代理**只可复述**，不得代决）：
   - §H 写入动作 **H-1..H-7**：编辑 4 个主链/自检文件、引入 `KNOWN_WRITERS` 名单、改汇总产物结构、schema 形态、运行写型 `daily_sanity_check.py`、授权一次真实运行、是否纳入另两文件；
   - §I 设计选择 **D-1..D-5** + **本回执新增 D-1 扩展（G-9 键名碰撞）**、**D-2 扩展（无 `signal_date` 时 `source_asof` 取值）**、**D-3 扩展（截断/去重口径）**；
   - **FIX-C13-A**（唯一写者裁定）与 **FIX-C13-D**（节奏对齐）、**FIX-C12-A/B** —— 均**不在本卡范围**，不得由执行代理顺手纳入；
   - **U-1 补证能力**：`daily_core` 执行 wrapper 的 pid/argv/起止记录属**数据/运行侧证据采集**，按三方职责归 **WorkBuddy**；Hermes 只登记缺口。

**编排层提请（非本会话可决）**：`task_dispatcher.py` 只看「rc=0 且回执文件存在」（`L142-151`）就会把本卡归入 `completed/`——**它不读回执内的 status**。⇒ 若 Kaka 认可以上理由，建议由 Hermes 按 `boundary_conflict_policy` 把卡移入 `control_plane/tasks/awaiting_approval/`，**勿以自动归档掩盖 DEL 未产出**。附带待修（不在本卡范围）：卡内 `rollback` 与 `acceptance[0]` 指向 `tasks/pending/…`，而卡已被 dispatcher 移到 `tasks/running/…` ⇒ **路径字符串已过期**。

---

## 8. 结论

- 本会话严格在 `PROPOSAL_ONLY` 内完成：**读声明输入 + 写 1 件回执**；**0 补丁应用**、**0 生产文件改动**、**0 受保护域改动**；全部 diff **UNAPPLIED**；`U-1` 全篇 **UNKNOWN**。
- 增量价值：修正上游 **A-1**（写入点 2→**3**）、发现 **G-1/G-2**（漏 `L234`/`L362`，其中 `L234` 分支**连 `signal_date` 都无**）、**G-3**（4 处未定义符号）、**G-4**（§E 非合法 unified diff）、**G-5**（`KNOWN_WRITERS` 两条惰性 ⇒ 两项误报**不会消失**）、**G-6**（mtime 对比跨时区不安全）、**G-7**（台账 `written_by` 语义冲突）、**G-8**（截断口径不一）、**G-9**（`provenance` 键名**已被占用**）；并补齐 **T-5..T-14** 测试、**写前读失败降级**这一硬边界、以及带锚点的可应用 diff 骨架。
- **状态：`awaiting_approval`** —— 会话层无阻塞，卡层待 Kaka 就「执行代理归谁」与 §H/§I 各项授权后继续。

*回执生成方：Hermes（经 `control_plane/task_dispatcher.py` 派发）· 2026-09-23 · 本回执为本次唯一落盘产物。*
