- Task ID: 20260923-CONTROL-PLANE-CONSISTENCY-GATE-REVIEW
# Agent 回执 · 控制面一致性门（READ_ONLY gate review）

| 字段 | 值 |
|---|---|
| task_id | `20260923_control_plane_consistency_gate_review` |
| status | **`awaiting_approval`** |
| task_mode | `READ_ONLY`（`execution_authorized = false`） |
| requested_by | Kaka |
| orchestrator / execution_agent | Hermes（本会话） |
| project_root | `/Users/kaka/stock 0518/adaptive_factor_search` |
| contract_ref | `SYSTEM_ROLE_CONTRACT.md` |
| 本会话唯一写入 | `control_plane/receipts/20260923_control_plane_consistency_gate_review_agent_receipt.md`（1 件） |
| 墙钟时间戳 | **未取得**（本会话工具面仅 read/search/write/patch，无 shell、无 `date`）——**不代填**；可佐证下界 = 本卡 `created_at = 2026-09-23T10:27:16+08:00` |

**status 判据（对应卡内 `acceptance[3]`）**：本卡在只读核验中发现 **状态语义冲突 11 项（X-1..X-11）、角色/授权语义冲突 3 项（Y-1..Y-3）**，且 **本卡自身即第 3 个同类冲突实例**（详见 §4.4、§4.5）。`acceptance[3]` 明写「若发现角色、授权、证据或状态语义冲突，必须 `awaiting_approval`」⇒ 强制取 `awaiting_approval`。**五件交付物（GATE-1..GATE-5）均已产出**（§4–§8），状态不由交付缺口决定，而由冲突强制条款决定。

---

## 0. 执行边界自陈（先读）

1. **单写约束**：任务注入的 `NON-NEGOTIABLE CONSTRAINTS` 与卡内 `allowed_paths`（仅 `control_plane/receipts/`）、`allowed_actions`（`read / analyze / write_receipt`）一致 ⇒ 本会话**只写本回执 1 件**，GATE-1..GATE-5 以内嵌章节交付。
2. **未执行任何命令**：虽有终端类工具名可用，本会话**未**运行 `shasum`、`find`、`git`、`pytest`、日链、刷新器、发布器、优化器、`apply`、`patch` —— 一律未运行（卡内 `prohibited_actions` 第 2 条）。
3. **未应用任何 diff**：本回执不含补丁；`FIX-C13-B` 相关 diff 的 UNAPPLIED 状态未被本会话触碰。
4. **UNKNOWN 保持**：`U-1`（2026-09-22 20:30:08/09 连写的具体调用者）与 `U-2..U-6` **全篇保持 `UNKNOWN`**；本会话**未作任何归因**、**未改写任何标签**。
5. **未读非声明输入的内容**：调度/自动化定义（`scripts/hermes/run_control_plane_dispatcher.sh`、cron/launchd 定义）属 `production_scheduling`，本会话**仅做文件名级存在性枚举**（§1.3 第 12 项），**未读其内容**，未做任何调度判断。
6. **对前序结论的引用纪律**：`feedback/ml_rank_lens.py`、`triad_dispatch.py`、`refresh_audit_lenses.sh`、`daily_sanity_check.py`、`output/audit/*.md` **不在本卡声明输入内**，本会话**未读**。故本回执引用前两份回执的 `N-n` / `G-n` / `K-n` 结论时，**一律标注为「前序回执所报，本会话未复核」**，不据其行号做任何新断言。

---

## 1. files read

### 1.1 本卡声明输入（10 件，全文通读）

| # | 路径 | 读取等级 |
|--:|---|---|
| 1 | `control_plane/task_dispatcher.py` | 全文（165 行） |
| 2 | `control_plane/README.md` | 全文（12 行） |
| 3 | `control_plane/tasks/completed/20260923_fix_c13_b_proposal.json` | 全文（224 行） |
| 4 | `control_plane/receipts/20260923_fix_c13_b_proposal_agent_receipt.md` | 全文（326 行） |
| 5 | `control_plane/tasks/completed/20260923_fix_c13_b_hermes_proposal.json` | 全文（215 行） |
| 6 | `control_plane/receipts/20260923_fix_c13_b_hermes_proposal_agent_receipt.md` | 全文（512 行） |
| 7 | `control_plane/tasks/completed/20260923_fix_c13_b_acceptance_review.json` | 全文（91 行） |
| 8 | `control_plane/receipts/20260923_fix_c13_b_acceptance_review_agent_receipt.md` | 全文（265 行） |
| 9 | `SYSTEM_ROLE_CONTRACT.md` | 全文（79 行） |
| 10 | `AGENTS.md` | 全文（49 行） |

### 1.2 为完成 GATE-1（状态权威源判定）而只读的控制面状态件（**主动披露**）

| # | 路径 | 用途 |
|--:|---|---|
| 11 | `control_plane/tasks/running/20260923_control_plane_consistency_gate_review.json` | 本卡在盘实况（`status="pending"`、位于 `running/`）→ 冲突 X-3/X-11 的直接证据；与派发 prompt 内嵌卡片逐字段一致 |
| 12 | `control_plane/receipts/20260923_fix_c13_b_proposal_dispatcher_receipt.md` | dispatcher 归档记录（`status=completed`，`2026-09-23T09:57:52+08:00`） |
| 13 | `control_plane/receipts/20260923_fix_c13_b_hermes_proposal_dispatcher_receipt.md` | dispatcher 归档记录（`status=completed`，`2026-09-23T10:19:16+08:00`） |
| 14 | `control_plane/receipts/20260923_fix_c13_b_acceptance_review_dispatcher_receipt.md` | dispatcher 归档记录（`status=completed`，`2026-09-23T10:24:51+08:00`） |
| 15 | `control_plane/receipts/20260923_fix_c13_b_proposal_receipt.md` | 09:25 编排回执（含 7 件输入哈希前后一致的**既有实测**结论；本会话未复核） |

### 1.3 只读枚举 / 检索（无内容写入）

| # | 动作 | 结果 |
|--:|---|---|
| 16 | `control_plane/` 全量文件级枚举 | 21 项：`README.md`、`task_dispatcher.py`、`receipts/` 11 项、`tasks/` 下 9 项（详见 §4.1） |
| 17 | `*control_plane*` 文件名级全局检索 | 5 项：`scripts/hermes/run_control_plane_dispatcher.sh`、本卡、`logs/control_plane_dispatcher.out.log`、`logs/control_plane_dispatcher.err.log`、`AGENTS.md.bak_20260923_control_plane_bootstrap`（**仅登记文件名，内容未读**） |
| 18 | `tasks/awaiting_approval/` 枚举 | **仅 `.gitkeep`**（空） |
| 19 | `tasks/failed/` | **未出现在文件级枚举中**；空目录不会被文件级枚举返回 ⇒ **本会话无法确认该目录是否存在**（标 `UNVERIFIED`，不计入结论） |

---

## 2. files written

| # | 路径 | 允许路径 | 说明 |
|--:|---|---|---|
| 1 | `control_plane/receipts/20260923_control_plane_consistency_gate_review_agent_receipt.md` | `control_plane/receipts/` ✅ | **本回执，本次唯一写入** |

**未由本会话产生、但会由 `task_dispatcher.py` 自身随后写入**（预先声明，避免窗口对账误判）：`control_plane/receipts/20260923_control_plane_consistency_gate_review_dispatcher_receipt.md`（该文件 L34-42）、`…_dispatcher.log`（L136-139），以及本卡从 `tasks/running/` → `tasks/completed/`（L142-146，条件为进程 rc=0 且本回执存在）。**本会话未移动任何任务卡**（本卡由 dispatcher 于派发时移入 `running/`）。

---

## 3. 受保护域声明（explicit）

> **本会话未修改任何受保护域的任何文件或状态，也未修改任何控制面历史。**

逐项声明：**未**修改 `holdings`（`data/holdings.json`、`data/dual_account_holdings.json`、`data/guardian_targets.json` 及任何上游事实**未读未写未改**）；**未**修改 `trading`（无任何交易/成交/账户动作）；**未**修改 `scoring_math`（评分数学 / 因子公式 / 权重 / 选股闸门 / PIT 回写 / 实验臂零改动）；**未**修改 `production_scheduling`（cron / launchd / 刷新频率 / 写入窗口零改动；调度定义**未读**）；**未**修改 `publish_policy`（发布策略 / manifest 降级规则 / 白名单 / 发布门禁零改动）。

**控制面历史**：**未**修改、移动、重命名、回填或删除任何**任务卡**、**agent 回执**、**dispatcher 回执/日志**、目录结构或 `.gitkeep`；**未**创建任何新卡或新目录；**未**执行 `git` 写操作；**未** apply/patch 任何提案或 diff；**未**运行测试、日链、刷新器、发布器、优化器；**未**读取或输出任何 api_key / token / 凭证值；**未**对 `U-1`/`U-2..U-6` 作任何归因或标签改写。

**越界写入核验**：写入集合 = 1 件（§2），落在 `allowed_paths` 内。**窗口前后文件清单对账（`find -newermt` / `comm -13` / `git status --porcelain`）本会话无法执行**（无 shell）⇒ 标注 `WINDOW_RECONCILE: NOT_PERFORMED_BY_AGENT`；本会话可给出的最强核验 = **读取集合唯一（§1）+ 写入 1 件（§2）+ 全目录文件级枚举（§1.3 第 16-18 项）**。

---

## 4. GATE-1 · 状态权威源判定

### 4.1 观测基线（本次只读枚举的实测结果）

任务文件（`control_plane/tasks/`）：

| 目录 | 内容 | 实测值 |
|---|---|---|
| `pending/` | 仅 `.gitkeep` | 空 |
| `running/` | `20260923_control_plane_consistency_gate_review.json` + `.gitkeep` | 本卡 |
| `awaiting_approval/` | 仅 `.gitkeep` | **空** |
| `completed/` | `20260923_fix_c13_b_proposal.json`、`20260923_fix_c13_b_hermes_proposal.json`、`20260923_fix_c13_b_acceptance_review.json` + `.gitkeep` | 3 卡 |
| `failed/` | 文件级枚举未返回 | `UNVERIFIED`（§1.3 第 19 项） |

回执（`control_plane/receipts/`）：4 份 agent 回执（含本回执）+ 1 份编排回执 + 3 份 dispatcher 回执 + 3 份 dispatcher 日志 + `.gitkeep`。

### 4.2 四源状态对照表（**核心证据**）

| task_id | ① 目录位置 | ② 卡 JSON `status` | ③ agent 回执 `status` | ④ dispatcher 回执 `status` | 一致性 |
|---|---|---|---|---|---|
| `20260923_fix_c13_b_proposal` | `completed/` | `pending` | `awaiting_approval`（回执 L4） | `completed`（09:57:52） | ❌ 四源**全不一致** |
| `20260923_fix_c13_b_hermes_proposal` | `completed/` | `pending` | `completed`（回执 L6） | `completed`（10:19:16） | ⚠️ ②③④ 中 ② 过期 |
| `20260923_fix_c13_b_acceptance_review` | `completed/` | `pending` | `awaiting_approval`（回执 L4） | `completed`（10:24:51） | ❌ 四源**全不一致** |
| `20260923_control_plane_consistency_gate_review`（本卡） | `running/` | `pending` | 本回执 = `awaiting_approval` | 尚未生成 | ③ 与 ①② 将冲突（§4.5） |

### 4.3 建议的权威优先级（**未应用建议，需 Kaka 裁定**）

现状 **无任何一处声明「谁是权威」**（`README.md` 只描述目录语义，`SYSTEM_ROLE_CONTRACT.md` §自动化交接只描述流程，`task_dispatcher.py` 从不读回执状态）⇒ 冲突不可避免。建议优先级（高 → 低）：

1. **验收产物（orchestrator 校验裁决）** —— 契约 §自动化交接 第 4 条把「通过则归档 `completed/`；需 Kaka 决策/授权缺失/越界风险则移至 `awaiting_approval/`」指派给 **Hermes 验收**。该裁决是**语义权威**。**现状：该步骤在实现中不存在**（见 §4.4 X-4）。
2. **agent 回执正文 `status`** —— 执行代理对自身会话结果的直接陈述；是当前**唯一承载语义**的字段。
3. **dispatcher 回执 `status`** —— 仅权威于**机械事实**（何时派发、进程退出码、是否发现回执文件），**不得**被解读为语义验收结论。
4. **卡 JSON `status`** —— 派发后的**过期字段**（dispatcher 从不回填，见 X-3）；仅可作「创建者意图/派发前状态」解读。
5. **目录位置** —— **派发结果的索引**，不承载语义；不得作为验收结论的唯一依据。

**冲突解析规则（建议）**：以 ③ 与 ① 冲突时 → 取 ③ 并**回填** ①②（现无回填机制）；① 与 ④ 冲突时 → 取 ④ 的机械事实 + ③ 的语义；任一冲突未收口时 → 卡进入 `awaiting_approval/` 并**保留全部历史**。

### 4.4 已观测冲突清单

**状态语义冲突**

| # | 冲突 | 证据（本次实测） | 后果 |
|---|---|---|---|
| **X-1** | 卡归档在 `completed/`，其 agent 回执 `status=awaiting_approval` | `tasks/completed/20260923_fix_c13_b_proposal.json` 存在 × `receipts/…_proposal_agent_receipt.md` L4 | 审计时「归档=已完成」与「回执=待审批」互斥，**无规则可依** |
| **X-2** | 同型冲突第 2 例 | `tasks/completed/20260923_fix_c13_b_acceptance_review.json` × `…_acceptance_review_agent_receipt.md` L4 | 冲突非偶发，是**结构性** |
| **X-3** | 卡 JSON `status` 恒为 `"pending"`：dispatcher 搬移文件但**从不回填字段** | `task_dispatcher.py` L44-46 / L112-113 只 `shutil.move`；三张已归档卡内 `status` 均为 `"pending"`；本卡在 `running/` 亦为 `"pending"` | 机器读卡片字段会得到**系统性错误结论** |
| **X-4** | dispatcher 回执 `status` 由「rc=0 ∧ 回执文件存在」机械推出，**不读回执内容** | `task_dispatcher.py` L142-146 | 语义为 `awaiting_approval` 的卡被自动归入 `completed/`（X-1/X-2 的**唯一根因**）；契约 §自动化交接 4 的验收步骤被**实现层略过** |
| **X-5** | `awaiting_approval/` 目录**恒空**，与其语义（README L7、契约 §自动化交接 4、两份回执的显式请求）矛盾 | `tasks/awaiting_approval/` 仅 `.gitkeep` | 「需 Kaka 决策」的卡无处可查，审批队列**事实上不存在** |
| **X-6** | 同主题两卡两回执同处 `completed/`，`supersedes` **无任何机制执行** | 卡 3/5 均在 `completed/`；`supersedes` 字段存在（卡 5 L213、卡 7 L89）；`task_dispatcher.py` 全文**无 `supersedes` 引用** | 权威验收基线不唯一（前序回执记为 K-13/K-15，本会话复核字段存在性成立） |

**README 与实现漂移**

| # | 冲突 | 证据 | 后果 |
|---|---|---|---|
| **X-7** | README L12「缺少**执行角色**、任务模式、授权状态、允许范围、验收或回滚 ⇒ 必须移入 `awaiting_approval/`」，而 `validate()` 仅校验 5 项：`task_mode` / `execution_authorized` / `prohibited_domains` / `task_id` / `objective` | `README.md` L11-12 × `task_dispatcher.py` L48-59 | **执行角色、允许范围、验收、回滚四类缺失完全不被拦截**；README 亦未列 `failed/`（实现会创建并使用，L15） |
| **X-8** | 执行代理一致性**无校验**：卡可声明 `execution_agent="Claude Code"` 而被 Hermes 执行且照常归档 | 卡 3 L6（`Claude Code`）× 实际派发（`task_dispatcher.py` L119-125 硬编码调用 `HERMES_BIN`）× `validate()` 无该字段 | 与契约 §角色（Claude Code/Cursor = 工程执行能力；Hermes = 唯一总控/校验回执与验收）**语义冲突**；首份回执已据此 STOP |
| **X-9** | `expires_at` 无校验：过期卡仍可派发 | `validate()`（L48-59）无 `expires_at` 分支 | 有效期形同虚设 |

**机械/命名缺陷**

| # | 冲突 | 证据 | 后果 |
|---|---|---|---|
| **X-10** | dispatcher 回执/日志**同名覆盖写**：`write_text`（非 append、无 run 序号） | `task_dispatcher.py` L34-42（回执）、L136-139（日志） | 同 task_id 被**重派发**即**销毁上一次的归档证据**，与「审计链」目标相反 |
| **X-11** | 任务卡文件名用**文件系统 stem**，而回执名用 **JSON `task_id`**；二者不一致时命名错位；`move_task` 先 `shutil.move` 后写回执，写失败则「已搬移但无回执」 | `task_dispatcher.py` L93-97（`task_id = pending_file.stem` 后由 JSON 覆盖）、L44-46 | 本次四张卡的 stem 与 `task_id` 一致 ⇒ **尚未触发**；属**潜在**缺陷 |

**角色/授权语义冲突**

| # | 冲突 | 证据 | 后果 |
|---|---|---|---|
| **Y-1** | `EXECUTION_AUTHORIZED`（契约 §任务模式第 4 项）**无法经现有 dispatcher 派发**：`validate()` 要求 `task_mode ∈ {READ_ONLY, PROPOSAL_ONLY}` 且 `execution_authorized is False` | `task_dispatcher.py` L18、L49-52 | FIX-C13-B 的**实施卡无可用执行通道**；若强行投递，会被移入 `awaiting_approval/` 且 detail 文案为「task_mode must be READ_ONLY or PROPOSAL_ONLY」（**误导性归因**：真实原因是模式闸门，非授权范围问题） |
| **Y-2** | 900s 进程超时会把**长任务**判为 `failed/` | `task_dispatcher.py` L134、L153-157 | 实施类任务的失败信号失真 |
| **Y-3** | 「执行者 = 验收者」：同一进程既跑 Hermes 又据 rc 归档，**无独立验收环节** | L118-151 × 契约 §角色（Hermes 校验回执与验收） | 前序回执记为 R-4 自审风险（本会话复核其机制成立） |

### 4.5 本卡自身即将成为第 3 例（诚实前置声明）

本卡现位于 `running/`。会话结束后，**只要进程 rc=0 且本回执存在**，`task_dispatcher.py`（L142-146）将把本卡移入 `completed/` —— **无论本回执 `status=awaiting_approval`**。⇒ 本卡会**重复它自己所举证的结构性缺陷**（X-1/X-2/X-4）。**不得**据此认为本卡已验收通过；如需把本卡真正置入 `awaiting_approval/`，须由 Kaka 或 orchestrator 依 §4.6 之一的路径**人工**处置（本会话**无此授权，且写入面仅限本回执**）。

### 4.6 不可接受状态组合（建议登记为硬约束）

| 编号 | 组合 | 判定 |
|---|---|---|
| A-1 | 卡在 `completed/` ∧ agent 回执 `status ∈ {awaiting_approval, failed}` | **不可接受**（即 X-1/X-2） |
| A-2 | 卡在 `completed/` ∧ agent 回执缺失 | **不可接受** |
| A-3 | dispatcher 回执 `status=completed` ∧ agent 回执缺失 | **不可接受** |
| A-4 | 卡在 `running/` ∧ 超过 `expires_at` 或超过进程超时后仍无 agent 回执与 dispatcher 终态回执 | **不可接受**（僵死卡） |
| A-5 | 卡 JSON `status` 与目录位置不派生自同一事件 | **不可接受**（即 X-3） |
| A-6 | 卡在 `failed/` ∧ agent 回执 `status=completed` | **不可接受** |
| A-7 | 任何目录出现 `execution_authorized=true` 的卡 ∧ 未经派发/授权链记录 | **不可接受**（授权语义污染） |
| A-8 | 存在 agent 回执/编排回执但无对应任务卡（孤儿回执） | **不可接受**（除本回执 §2 已预告的编排级回执外） |
| A-9 | 同主题多卡 ∧ 无 `supersedes` 或 `supersedes` 未被任何机制执行 | **不可接受**（验收基线不唯一） |
| A-10 | 卡声明 `execution_agent=A` ∧ 实际执行代理 `≠A` ∧ 无 Kaka 书面豁免 | **不可接受**（即 X-8） |

---

## 5. GATE-2 · 状态机草案（**全部为未应用建议**）

> 本节**仅供裁定**：**未写入任何文件、未创建该状态机、未修改 dispatcher**。契约只在 §任务模式 定义模式、在 §自动化交接 定义流程，**未定义状态机**；下述为补全建议。

### 5.1 状态与写者

| 状态 | 载体 | 谁**必须**写 | 谁**不得**写 |
|---|---|---|---|
| `pending` | 卡 JSON `status` + `tasks/pending/` | 卡创建者（orchestrator） | 执行代理 |
| `running` | 卡 JSON `status` + `tasks/running/` | **仅 dispatcher**（搬移+回填，**同一动作**） | 执行代理、人工 |
| `awaiting_approval` | 卡 JSON `status` + `tasks/awaiting_approval/` | dispatcher（校验失败/回执语义为待审批时）或 orchestrator（Kaka 决策后） | 执行代理 |
| `completed` | 卡 JSON `status` + `tasks/completed/` | dispatcher，**但仅在 orchestrator 验收裁决=pass 之后** | 执行代理 |
| `failed` | 卡 JSON `status` + `tasks/failed/` | dispatcher（机械失败）或 orchestrator（裁决失败） | 执行代理 |
| agent 回执 | `receipts/<task_id>_agent_receipt.md` | **仅执行代理**（每会话一次，**建议改为 run 唯一名，禁覆盖**） | dispatcher |
| dispatcher 回执/日志 | `receipts/<task_id>_dispatcher_receipt.md` / `.log` | **仅 dispatcher**（**建议加 run 时间戳后缀，禁覆盖**，修 X-10） | 执行代理 |
| 验收裁决 | **建议新增** `receipts/<task_id>_verification_receipt.md`（Hermes 写） | **仅 orchestrator**（Hermes） | 执行代理、dispatcher |

### 5.2 允许迁移（草案）

| # | 迁移 | 触发 | 写者 | 前置条件（建议） |
|--:|---|---|---|---|
| T1 | `pending` → `running` | 校验通过 | dispatcher | 现 5 项 + **新增**：`execution_agent` 非空且 = 实际派发目标；`expires_at` 未过期；`allowed_paths`/`acceptance`/`rollback` 非空 |
| T2 | `pending` → `awaiting_approval` | 校验失败 | dispatcher | 失败原因须**同时**写入 dispatcher 回执与卡 JSON（`status_reason`），并**区分「模式/授权闸门」与「字段缺失」**两类原因（修 Y-1 的误导性文案） |
| T3 | `pending` → `failed` | 卡 JSON 不可解析 | dispatcher | 保留原文件内容供审计（建议改名为 `*.invalid`，不得覆盖） |
| T4 | `running` → `completed` | rc=0 ∧ agent 回执存在 ∧ **回执 `status=completed`** ∧ **orchestrator 裁决=pass** | dispatcher（搬移）+ orchestrator（裁决，先写裁决回执） | 四条件**全部**成立；缺任一 ⇒ 不得进入 `completed/` |
| T5 | `running` → `awaiting_approval` | agent 回执 `status=awaiting_approval` **或** 存在任一 X/Y 类冲突 | dispatcher / orchestrator | **今日缺失**：现状会错误进入 T4（修 X-1/X-2/X-4） |
| T6 | `running` → `failed` | rc≠0 ∨ 超时 ∨ agent 回执缺失 | dispatcher | 保留 stdout/stderr 日志（建议 run 唯一名） |
| T7 | `awaiting_approval` → `completed` | **Kaka 显式书面批准** | orchestrator | 须记录决策 ID + 时间 + 依据；**不得**由代理自行推断批准 |
| T8 | `awaiting_approval` → `failed` | Kaka 驳回 ∨ `expires_at` 到期未决 | orchestrator | 到期处置须留痕（现状无 TTL 机制） |
| T9 | `awaiting_approval` →（新卡 `supersedes`） | orchestrator 重新界定范围 | orchestrator | **旧卡保留**在 `awaiting_approval/` 作审计证据，**严禁删除**；新卡 `supersedes` 必须被验收环节读取 |
| T10 | 终态封存 | — | — | `completed/` 与 `failed/` 为**终态**；重开只能经 T9 新卡 |

### 5.3 禁止迁移

`completed` → `running`／`pending`／`failed`（除 T9 新卡外）；`failed` → `completed`；任何 → `completed` 而无 agent 回执；任何 → `completed` 而未先写验收裁决；执行代理直接写任何状态字段或移动卡片；`running` → `completed` 时忽略回执 `status`（即现状 X-4）。

### 5.4 终态条件

- `completed` 终态成立 **iff**：dispatcher 回执 `status=completed` ∧ agent 回执存在 ∧ agent 回执 `status=completed` ∧ orchestrator 验收裁决=pass ∧ 卡 JSON `status` 已回填 `completed` ∧ 窗口对账记录已附（§6-E）。
- `failed` 终态成立 **iff**：dispatcher 回执 `status=failed` 且 detail 给出**可复现原因**（rc / 超时 / JSON 非法 / 回执缺失）。
- `awaiting_approval` **非终态**：必须带 `expires_at` 与「未决即降级」处置规则。

### 5.5 改派规则（草案）

1. `execution_agent` 不匹配 ⇒ **STOP**，转 `awaiting_approval`（契约 §自动化交接 5「授权不明确必须停止而非猜测」）。
2. 改派 = **新建卡 + `supersedes` 指向旧卡**（因 dispatcher 无法校验代理身份，且旧卡须留作证据）。
3. `supersedes` 链必须由**验收环节**读取并断言「新卡已覆盖旧卡的交付物范围」；现状**无任何代码读取该字段**（X-6）。
4. 允许 Hermes 兼执行与验收**仅当** Kaka 显式书面豁免并写明理由（对齐契约分工意图）。

---

## 6. GATE-3 · 实施前的可验证证据门槛

> 口径：下列各项必须在**实施卡内被真实执行并落盘回执**，才可认为 GATE-3 满足。**本会话未执行任何一项**（无 shell）——本节交付的是**门槛清单**，非执行结果。`A-` = 可由代理自动完成（须附原始输出）；`K-` = 必须 Kaka 书面确认/裁定。

| # | 门槛项 | 具体命令/断言（建议） | 证据形态 | 分类 |
|--:|---|---|---|---|
| A-1 | **输入哈希重算（前置）** | `shasum -a 256` 逐一比对 `FIX-C13-B` 卡 `inputs[].sha256`（7 件）+ 上游提案（1 件） | `PRE.sha256` + 逐条 diff 结论 | 自动 |
| A-2 | **输入哈希重算（后置）** | 同 A-1，变更后复算 | `POST.sha256` + 与 A-1 逐条一致结论 | 自动 |
| A-3 | **时间窗口对账（前置）** | `find . -type f -newermt '<T0>' -not -path '*/.git/*' \| sort` + `git status --porcelain \| wc -l` | 清单文件 + 计数基线 | 自动 |
| A-4 | **时间窗口对账（后置）** | 同 A-3，`comm -13 before after` 输出**恰好等于白名单新增集** | 差集清单（**必须为空集以外逐条可解释**） | 自动 |
| A-5 | **静态检查** | `python -m py_compile` × 4 个 py（含新增测试文件）；`bash -n refresh_audit_lenses.sh`；`python -c "import json;json.load(open(...))"` 校验产物/夹具 | 命令 + 输出 | 自动 |
| A-6 | **diff 合法性** | `git diff -U3 --check`（锚点 hunk 必须**重生成**为真实 `@@` 计数 —— 前序回执自陈其 hunk 为 `[锚点]` 档、**不是可 apply 的补丁**，本会话未复核该自陈） | 命令 + 输出 + `git diff` 全文留档 | 自动 |
| A-7 | **测试基线（必须先于变更）** | `python -m pytest -q`（`AGENTS.md` 载明 239 tests ≈ 4s） | 通过数基线 | 自动 |
| A-8 | **定向测试** | 任务卡 `DEL-5` 所列 T-1..T-10（前序回执另补 T-5..T-14）**全部**跑通；含**未知写入者 → `UNKNOWN_WRITER`**、**老产物无 provenance 回退逐字回归**、**写前读失败降级**三类硬契约 | 逐条命令 + 预期/实际 | 自动 |
| A-9 | **测试不回归** | 变更后复跑 A-7，通过数 **≥ 基线** | 对比输出 | 自动 |
| A-10 | **diff 审阅** | `git status --porcelain` 的**变更集合 ⊆ 白名单**（集合等式，非计数）；逐文件 diff 人工过目 | 清单 + 审阅结论 | 自动 |
| A-11 | **回滚断言** | 备份存在且 `shasum` 与 A-1 一致；**在副本树**中实际演练一次回滚并验证复原 | 演练日志 | 自动 |
| A-12 | **受保护基线断言** | `data/holdings.json`、`data/dual_account_holdings.json`、`output/latest/latest_score_manifest.json`、`output/sanity_check/sanity_20260922.json` 哈希**零变化**（触发器：任一变化即硬停止） | 前后哈希对照 | 自动 |
| A-13 | **产物键集断言** | 4 个目标 JSON：**旧键集合 ⊆ 新键集合**、旧键值逐字不变、仅新增 provenance 键 | 键集 diff | 自动 |
| A-14 | **静默失效断言** | 刷新器「退出 0 但 `audit_lens_last_run.json` 未更新」必须为 FAIL 契约（前序回执自陈此项为草案 T-6/T-13，本会话未复核） | 测试结果 | 自动 |
| K-1 | **`KNOWN_WRITERS` 策略值签署** | 名单内容、串格式、一文件是否允许多写入者 | Kaka 书面签署 | **Kaka** |
| K-2 | **schema 形态与键名锁定** | 嵌套 vs 扁平；`provenance` vs 改名（前序回执报该键名在本仓已被多处复用，**本会话未复核**） | Kaka 裁定 | **Kaka** |
| K-3 | **严重度门槛** | 未知写入者/自证不一致 = WARN 还是 FAIL；`written_at ↔ mtime` 容差数值；`win is None` 盲区是否显式登记 | Kaka 裁定 | **Kaka** |
| K-4 | **范围裁定** | 是否纳入 `a_stock_ml_lens.json` / `kronos_lens.json`（含是否授权读其源码） | Kaka 裁定 | **Kaka** |
| K-5 | **执行通道与分工** | 实施执行代理 ≠ 验收方（或显式豁免）；`EXECUTION_AUTHORIZED` 卡在 dispatcher 不兼容（Y-1/Y-2）下的通道选择 | Kaka 裁定 | **Kaka** |
| K-6 | **运行型动作授权** | 真实运行 `daily_sanity_check.py`（会写 `output/sanity_check/*`）与刷新器/日链（会写真实产物）——**须逐项单独授权** | Kaka 授权 | **Kaka** |
| K-7 | **`U-1` 分类** | 是否把 `U-1` 由 `UNKNOWN` 升级（需 `daily_core` wrapper 的 pid/argv/起止证据；按三方职责属 **WorkBuddy** 采集，Hermes 仅登记缺口） | Kaka/WorkBuddy | **Kaka** |

**GATE-3 结论**：A-1..A-14 均**可自动化**，但**当前无任一环节执行过**（前序两份回执均自陈 `NOT_EVIDENCED_BY_AGENT`，本会话同样无 shell 无法补证）⇒ **证据门槛未满足**，实施卡不得在此状态下授权。

---

## 7. GATE-4 · Kaka 最小决策表

> **本会话不裁定任何一项**；「推荐」仅为建议，未签署前**不得**被任何卡当作既成事实。来源列标注该决策点的**首次提出方**（本会话仅做最小化归并与补充，不改变其选项）。

| # | 决策点 | 选项 | 推荐（非裁定） | 来源 |
|--:|---|---|---|---|
| M-1 | **provenance schema 形态** | (a) 嵌套单键／(b) 扁平顶层 4 键 | (a)，但须先定 M-2 | 上游 §I D-1（前序 K-1） |
| M-2 | **键名** | (a) 沿用 `provenance`／(b) 改名 `writer_provenance`／(c) 键内加版本标记 | (b) 或 (c)：前序回执报该键名在本仓已被复用且语义不同（**本会话未复核**） | 前序 K-2/K-15（新增项） |
| M-3 | **`written_by` 标识与匹配** | (a) 仓库相对路径／(b) 模块名／(c) basename | (a) 精确串匹配；并明文禁止以结构相似性反推写入者 | 前序 K-3 |
| M-4 | **`written_at` 时区强制** | (a) 必填 TZ-aware／(b) 允许 naive | (a)；若采纳需一并授权 `daily_sanity_check.py` 的 `timezone` 导入 | 前序 K-4 |
| M-5 | **`writers[]` 位置与上限/去重** | (a) 仅各 JSON（10）／(b) 仅台账（50）／(c) 兼有 | 首版 (b)：**不引入写前读 I/O**，消掉一整类新失效面；若选 (c) 须分别写死上限与去重键 | 上游 D-3（前序 K-6） |
| M-6 | **范围外两文件** | (a) 仅台账间接覆盖／(b) 另开任务改造其写入者 | (a) + 在 C13 文本中**显式标注**该两项仍走窗口判定（否则易被误读为已修） | 上游 D-2（前序 K-5） |
| M-7 | **台账归属语义** | (a) 拆 `written_by` / `triggered_by`／(b) 单字段承载 | (a)：触发者 ≠ 直接写入者，单字段必污染归因 | 前序 K-7 |
| M-8 | **无 provenance 的回退分支** | (a) 逐字保留现行窗口判定／(b) 同时改造回退 | (a)，且**先固化变更前逐字基线快照**再回归 | 前序 K-9 |
| M-9 | **严重度与盲区登记** | 未知写入者：(a) WARN／(b) FAIL；`win=None` 盲区：(a) 登记 WARN 文本／(b) 不登记／(c) FAIL；`mtime` 容差数值待定 | (a)+(a)；本变更目的是可观测性，不宜改动门控语义 | 上游 D-5 + 前序 K-11/K-12 |
| M-10 | **`KNOWN_WRITERS` 签署** | (a) 仅两文件两条／(b) 含范围外两条（在 M-6(a) 下永不命中）／(c) 不设名单 | (a)；未签署前不得写入代码 | 上游 H-2（前序 K-13） |
| M-11 | **状态权威源（本卡 GATE-1）** | (a) 采纳 §4.3 的五级优先序（验收裁决 > agent 回执 > dispatcher 回执 > 卡 JSON > 目录）／(b) 改为「目录即真相」（则须反改回执语义）／(c) 采纳 §5 状态机并新增验收裁决回执与状态回填 | (a) 或 (c)；现状四源**互不约束**是 X-1..X-6 的根因 | **本卡 GATE-1** |
| M-12 | **控制面冲突处置** | (a) 由 Kaka/orchestrator **人工**把 `20260923_fix_c13_b_proposal`、`…_acceptance_review`（及结束后状态为 awaiting 的本卡）移入 `awaiting_approval/` 并回填 `status`／(b) 仅登记不改／(c) 另开工程卡修 `task_dispatcher.py`（读回执 status、校验 `execution_agent`/`expires_at`/`allowed_paths`、扩展 `ALLOWED_MODES`、run 唯一回执名、放宽 900s） | **(a) 立即 + (c) 另卡**；否则「归档位置」与「回执状态」长期互斥 | 前序 K-16 + 本卡 §4 |
| M-13 | **实施授权范围** | 执行者（≠ 验收方或显式豁免）、通道（手工 vs 修 dispatcher 后派发）、文件白名单、git 写例外（仅回滚命令）、是否要求先补证 A-1..A-4 | 先补证 → 再裁定 M-1..M-10 → 再授权 | 本卡 GATE-3/GATE-5 |
| M-14 | **`U-1` 是否升级** | (a) 保持 `UNKNOWN`／(b) 由 WorkBuddy 采集 `daily_core` wrapper 的 pid/argv/起止证据后重估 | 本会话不裁定；在证据到位前保持 `UNKNOWN` | 前序 §11/K-17 |

---

## 8. GATE-5 · 下一张实施卡的字段级模板（**未写入、未创建**）

> 下列为**字段骨架与取值约束**，**不是**一张卡；本会话**未**创建该文件、**未**写入 `tasks/` 任何目录。所有 `<…>` 为占位符。

```jsonc
{
  "schema_version": "control_plane.task_card/1.0",
  "task_id": "<YYYYMMDD>_fix_c13_b_implementation",
  "requested_by": "Kaka",
  "orchestrator": "Hermes",
  "execution_agent": "<工程执行代理；必须 ≠ 验收方，或附 Kaka 豁免编号>",
  "task_mode": "EXECUTION_AUTHORIZED",          // 注：现有 dispatcher 无法派发，见 gate_note ①
  "execution_authorized": true,                 // 显式值：必须为 true，且须经 M-13 授权
  "status": "pending",
  "created_at": "<ISO8601+08:00>",
  "expires_at": "<ISO8601+08:00>",
  "project_root": "/Users/kaka/stock 0518/adaptive_factor_search",
  "contract_ref": "SYSTEM_ROLE_CONTRACT.md",
  "authority_order": ["SYSTEM_ROLE_CONTRACT.md", "this_task_card", "AGENTS.md / DATA_CONVENTIONS.md / production gates"],
  "objective": "<与冻结目标一致：仅新增写入者自证，不改变业务行为>",
  "authorization_refs": {
    "kaka_decisions": ["M-1=?", "M-2=?", "…"],   // 每项须引用 Kaka 的书面裁定
    "evidence_prereq": "A-1..A-4 已执行并附输出"
  },
  "inputs": [ { "path": "<…>", "sha256": "<变更前实测值>", "bytes": 0, "role": "<…>" } ],
  "allowed_paths": [
    "feedback/ml_rank_lens.py", "triad_dispatch.py", "refresh_audit_lenses.sh",
    "daily_sanity_check.py", "test_c13_b_provenance.py",
    "output/audit/_bak_c13b_<ts>/", "control_plane/receipts/"
  ],
  "allowed_actions": ["read", "edit_whitelisted_files", "run_tests", "write_receipt", "backup"],
  "prohibited_domains": ["holdings", "trading", "scoring_math", "production_scheduling", "publish_policy"],
  "prohibited_actions": [
    "修改白名单外任何文件（含 data/**、output/*.json 生产产物、评分/闸门/调度/发布链）",
    "手改产物式回滚；为 2026-09-22 20:30:08/09 两份产物补写 provenance",
    "git 写操作（例外：仅回滚用的 git checkout -- <白名单> / git apply -R <留档补丁>，须逐条点名）",
    "在活树上直接运行 daily_sanity_check.py / refresh_audit_lenses.sh / 日链 / 发布器 / 优化器（除单独授权项）",
    "推断 UNKNOWN 事实或写入者；读取或输出密钥/凭证"
  ],
  "required_deliverables": [ { "id": "IMP-1", "name": "按裁定后的方案实施", "acceptance": "<逐文件锚点 + 不改变写出时机/既有键语义>" } ],
  "test_commands": [
    "cd \"/Users/kaka/stock 0518/adaptive_factor_search\"",
    "/Users/kaka/miniconda3/bin/python -m pytest -q                      # A-7 基线，必须先跑并留档",
    "/Users/kaka/miniconda3/bin/python -m pytest -q test_c13_b_provenance.py   # A-8 定向",
    "git diff -U3 --check                                               # A-6 diff 合法性",
    "python -m py_compile <4 py 文件> ; bash -n refresh_audit_lenses.sh # A-5 静态检查"
  ],
  "evidence_to_attach": ["PRE/POST.sha256", "窗口对账 before/after/差集", "pytest 输出", "git status --porcelain 清单", "回滚演练日志"],
  "rollback_conditions": [
    "任一 inputs[].sha256 与卡内声明不一致且非本次授权改动所致 ⇒ 停止",
    "受保护基线 4 件任一变化 ⇒ 停止",
    "pytest 通过数 < 基线 ⇒ 停止",
    "刷新器出现「退出 0 但产物未更新」⇒ 停止",
    "变更集合 ⊄ 白名单 ⇒ 停止",
    "任一 M-1..M-14 未签署却被实现为既成事实 ⇒ 停止"
  ],
  "rollback": "R1 git checkout -- <4 白名单文件> + rm -f test_c13_b_provenance.py；R2 从 output/audit/_bak_c13b_<ts>/ 还原；R3 git apply -R <留档补丁>",
  "acceptance": ["白名单内变更集合等式成立", "A-1..A-14 全部证据落盘", "旧键值逐字不变、仅新增 provenance", "回执含真实命令与输出"],
  "boundary_conflict_policy": { "on_conflict": "STOP，不自行扩权", "action": "转 awaiting_approval 并写明冲突点与所需授权" },
  "supersedes": "20260923_control_plane_consistency_gate_review",
  "gate_note": [
    "① 现有 task_dispatcher.validate() 仅接受 task_mode ∈ {READ_ONLY, PROPOSAL_ONLY} 且 execution_authorized 为 False ⇒ 本卡**无法经现有 dispatcher 派发**（会被移入 awaiting_approval/ 且原因文案误导）。选定通道前不得投递（对应 M-12/M-13、Y-1/Y-2）。",
    "② 执行者必须 ≠ 验收方（除非 Kaka 显式豁免），以避免自审（对应 Y-3）。",
    "③ 本模板为**未写入草案**；创建实施卡须 Kaka 显式授权。"
  ]
}
```

---

## 9. 未由本会话取得证据的验收项（`NOT_EVIDENCED_BY_AGENT`）

| 项 | 状态 | 原因 | 建议复核命令（由**有 shell 的代理**执行） |
|---|---|---|---|
| 输入文件哈希 `inputs[].sha256` 复算 | **未取证** | 无 shell | `cd "/Users/kaka/stock 0518/adaptive_factor_search" && shasum -a 256 control_plane/task_dispatcher.py control_plane/README.md control_plane/tasks/completed/20260923_fix_c13_b_proposal.json control_plane/receipts/20260923_fix_c13_b_proposal_agent_receipt.md control_plane/tasks/completed/20260923_fix_c13_b_hermes_proposal.json control_plane/receipts/20260923_fix_c13_b_hermes_proposal_agent_receipt.md control_plane/tasks/completed/20260923_fix_c13_b_acceptance_review.json control_plane/receipts/20260923_fix_c13_b_acceptance_review_agent_receipt.md SYSTEM_ROLE_CONTRACT.md AGENTS.md`（本卡 `inputs[]` 未声明哈希 ⇒ 亦需一并取基线） |
| 窗口前后越界写入对账 | **未取证** | 无 shell | `find "/Users/kaka/stock 0518/adaptive_factor_search" -type f -newermt '2026-09-23 10:27' -not -path '*/.git/*' \| sort`（预期仅本回执 + dispatcher 自身产物）；`git status --porcelain \| wc -l` |
| `tasks/failed/` 是否存在 | **未验证** | 空目录不出现在文件级枚举 | `ls -la "/Users/kaka/stock 0518/adaptive_factor_search/control_plane/tasks"` |
| 控制面自动驱动方式（cron/launchd/manual） | **未读** | `production_scheduling` 属禁止域 | 由有授权者在调度域内复核（本会话仅登记文件名存在） |
| 前序回执的行号级结论（`N-n`/`G-n`/`T-n`、键名碰撞、3 写入点等） | **未复核** | 相关源码/上游提案不在本卡声明输入内，本会话不扩读 | 由实施卡内的执行代理在真实修订上复核 |

---

## 10. 结论

- **GATE-1**：已给出四源对照与五级优先序建议（§4.2/§4.3），并列出 **11 项已观测状态语义冲突（X-1..X-11）+ 3 项角色/授权冲突（Y-1..Y-3）** 与 **10 项不可接受状态组合（A-1..A-10）**。根因两条：**① `task_dispatcher.py` 以「rc=0 ∧ 回执存在」机械判定 `completed`，从不读回执语义（L142-146）；② 卡 JSON `status` 从不回填、`awaiting_approval/` 恒空、`supersedes` 无机制执行。**
- **GATE-2**：已给出状态/写者矩阵、T1..T10 允许迁移、禁止迁移、终态条件与改派规则，**全部标注为未应用建议**；未修改、未创建任何实现。
- **GATE-3**：已给出 A-1..A-14（可自动）与 K-1..K-7（须 Kaka）共 21 项证据门槛；**当前无一执行**，证据门槛**未满足**。
- **GATE-4**：已给出 M-1..M-14 最小决策表（选项 + 推荐 + 来源），**未自行裁定任何一项**。
- **GATE-5**：已给出字段级实施卡模板（含文件白名单、禁止域、测试命令、回滚条件、验收标准、`execution_authorized: true` 显式值、gate_note ①②③），**未创建任何卡文件**。
- **受保护域零修改**：`holdings` / `trading` / `scoring_math` / `production_scheduling` / `publish_policy` **全部零改动**；未改任何生产代码、脚本、配置、数据、审计结果或**控制面历史**（任务卡/回执/目录结构/`.gitkeep` 均未被本会话触碰）；未 apply/patch 任何提案或 diff；未运行任何命令；未移动任何卡；未读密钥。**本会话唯一写入 = 本回执 1 件**，位于 `control_plane/receipts/`。
- **`U-1` 与 `U-2..U-6` 全篇保持 `UNKNOWN`，未作任何归因。**
- **status = `awaiting_approval`**（依据 `acceptance[3]` 强制条款）：冲突已实证且**未收口**；本卡会话结束后仍会被 dispatcher 自动归档为 `completed/`，**该归档不构成验收通过**（§4.5）。

*回执生成方：Hermes（经 `control_plane/task_dispatcher.py` 派发，本卡 READ_ONLY 执行代理）· 2026-09-23 · 本回执为本次唯一落盘产物。*
