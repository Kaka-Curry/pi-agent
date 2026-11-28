- Task ID: 20260923-FIX-C13-B-ACCEPTANCE-REVIEW
# Agent 回执 · FIX-C13-B 只读验收（ACCEPTANCE_REVIEW）

- **task_id**：`20260923_fix_c13_b_acceptance_review`
- **status**：**`awaiting_approval`**
- **task_mode**：`READ_ONLY` ｜ `execution_authorized = false`
- **requested_by**：Kaka ｜ **orchestrator / execution_agent**：Hermes（本会话）
- **project_root**：`/Users/kaka/stock 0518/adaptive_factor_search`
- **contract_ref**：`SYSTEM_ROLE_CONTRACT.md`
- **回执生成时刻**：本会话无 shell / `date` 工具，**未取得墙钟时间戳（不代填）**。可佐证的下界：本卡 `created_at = 2026-09-23T10:21:48+08:00`；本卡之后仅本回执一件落盘（只读证据见 §5.1 第 2-4 项）。
- **写入次数**：**1**（仅本回执）

> **status 判据**：六项交付物（DEL-1..DEL-6）**内容齐备且全部标注 UNAPPLIED、未越出只读边界**（ACC-1 层**通过**）；但本卡 `acceptance[3]`「若存在角色/授权/证据冲突，必须 awaiting_approval」**被触发**：存在 ①**证据缺口**（前卡两项验收证据 `NOT_EVIDENCED_BY_AGENT`，本卡亦无 shell 无法补证）②**控制面账本冲突**（同主题两卡/两回执，其中一卡已在 `completed/` 而其回执 `status = awaiting_approval`，见 §6）③**政策级待裁项未签署**（含 `KNOWN_WRITERS` 策略常量与 schema 键名，见 §7）。故 ACC-2/ACC-3/ACC-4 以「阻断面已定位、门槛已列」形式交付，**整体取 `awaiting_approval`**。

---

## 1. files read

### 1.1 本卡声明输入（4 件，全文通读）

| # | 路径 | 说明 |
|--:|---|---|
| 1 | `control_plane/receipts/20260923_fix_c13_b_hermes_proposal_agent_receipt.md` | **被验收对象**（512 行；DEL-1..DEL-6 内嵌于 §5–§10） |
| 2 | `control_plane/tasks/completed/20260923_fix_c13_b_hermes_proposal.json` | 提案卡与授权边界（215 行；`task_mode=PROPOSAL_ONLY`、`execution_authorized=false`） |
| 3 | `SYSTEM_ROLE_CONTRACT.md` | 角色/授权/停止条件（79 行） |
| 4 | `AGENTS.md` | 生产约束（49 行） |

### 1.2 本卡为完成 ACC-1/ACC-4 而读的控制面与治理件（只读）

| # | 路径 | 用途 |
|--:|---|---|
| 5 | `control_plane/receipts/20260923_fix_c13_b_proposal_agent_receipt.md` | **同主题前一份回执**（326 行；`status=awaiting_approval`）→ 冲突取证 C-1/C-4 |
| 6 | `control_plane/receipts/20260923_fix_c13_b_proposal_receipt.md` | 09:25 编排回执（含「越界写入=0」的实测方法与基线） |
| 7 | `control_plane/receipts/20260923_fix_c13_b_proposal_dispatcher_receipt.md` / `…_dispatcher.log` | dispatcher 归档记录（`status=completed`，09:57:52） |
| 8 | `control_plane/receipts/20260923_fix_c13_b_hermes_proposal_dispatcher_receipt.md` / `…_dispatcher.log` | dispatcher 归档记录（`status=completed`，10:19:16） |
| 9 | `control_plane/tasks/running/20260923_fix_c13_b_acceptance_review.json` | 本卡文件的落盘态（与卡内文本一致；内部 `status` 仍为 `pending` → 冲突 C-3） |
| 10 | `control_plane/README.md` | 目录约定（与实现漂移 → 冲突 C-5） |
| 11 | `control_plane/task_dispatcher.py` | **归档语义实证**（L142-146 仅凭 rc=0 + 回执存在即归档；L48-59 `validate()` 不校验 `execution_agent`）→ 冲突 C-1、ACC-3 门槛 |
| 12 | `output/audit/c13_b_writer_provenance_proposal_20260923.md` | **PI Agent 上游提案**（372 行）→ 核验回执所述 D-1..D-5 / H-1..H-7 / U-1..U-6 **编号的真实含义**，避免 ACC-2 转述失真（该文件为被审对象的冻结输入，边界自陈见 §10） |

### 1.3 只读枚举/检索（无内容写入）

| # | 动作 | 结果 |
|--:|---|---|
| 13 | `control_plane/` 全目录枚举 | 17 项：`receipts/` 6 件产物 + 4 个任务目录（`pending/` 仅 `.gitkeep`、`awaiting_approval/` 仅 `.gitkeep`、`running/` 本卡、`completed/` 2 卡） |
| 14 | `output/audit/c13_b*.md` 枚举 | **仅 1 件**（`c13_b_writer_provenance_proposal_20260923.md`）⇒ 提案回执所称「未在 `output/audit/` 另落 DEL 文档」**与文件系统一致** |
| 15 | `test_c13_b*` / `*.rej` / `*.orig` / `*bak_c13*` 枚举 | **全部 0 命中** ⇒ 无补丁残留、无备份树、无新测试文件落盘 |
| 16 | 按修改时间排序的全仓文件枚举（top 35） | 最新一批全部落在 `control_plane/` 与本卡/回执时间线上；**4 个待改源码/脚本（`feedback/ml_rank_lens.py`、`triad_dispatch.py`、`refresh_audit_lenses.sh`、`daily_sanity_check.py`）均不在前列** ⇒ 排序级负证据（非时间戳对账，局限见 §5.2） |
| 17 | `UNAPPLIED` / `NOT_EVIDENCED_BY_AGENT` 定向检索（对被审回执） | 命中 L14 / L22 / L169 / L408 / L492 / L512 ⇒ 标注真实存在 |

**未能执行**：`shasum -a 256`、`find -newermt`、`comm`、`git status`、`pytest` —— 本会话工具面仅 `read/search/write/patch`，**无 shell**。故一切哈希与窗口对账**未由本卡复算**，一律标注为未取证（§11），不以上游声明值替代。

---

## 2. files written

| # | 路径 | 允许路径 | 说明 |
|--:|---|---|---|
| 1 | `control_plane/receipts/20260923_fix_c13_b_acceptance_review_agent_receipt.md` | `control_plane/receipts/` ✅ | **本回执，本次唯一写入** |

未创建任何其他文件；未在 `output/audit/` 落任何文档；未触碰任务目录（未移动/未回填任何任务卡）。

---

## 3. 受保护域声明（explicit）

**本会话未修改任何受保护域。** 逐项：**未**修改 `holdings`（`data/holdings.json`、`data/dual_account_holdings.json`、`data/guardian_targets.json` 及任何上游事实**未读未写未改**）；**未**修改 `trading`；**未**修改 `scoring_math`（评分数学/因子公式/权重/选股闸门/PIT 回写/实验臂**零改动**，连只读打开均未发生）；**未**修改 `production_scheduling`（cron / launchd / 刷新频率 / 写入窗口零改动）；**未**修改 `publish_policy`（发布策略 / manifest 降级 / 白名单 / 发布门禁零改动）。另：**未**修改任何生产代码、脚本、配置、数据、审计结果或**任务历史**；**未**运行测试、日链、刷新器、发布器、优化器；**未**执行 `apply`/`patch`/`git` 写操作；**未**应用或重写任何 unified diff（被审 §8 全部 diff 保持 UNAPPLIED 原状）；**未**读取或输出任何 api_key / token / 凭证值；**未**对 `U-1` 作任何归因。

---

## 4. ACC-1 · 交付物完整性核验（逐项）

| 交付物 | 位置（被审回执行号） | 内容核验 | UNAPPLIED 标注 | 边界核验 | 判定 |
|---|---|---|---|---|---|
| **DEL-1** 只读工程方案 | §5，L99-123 | W-1..W-6 写入点清单（文件+函数+行号锚点）+ 每点注入字段 + 6 条「不改变写出时机/内容语义」论证（含返回值多键的残余风险归 U-3） | 不适用（方案类，无 diff） | 只读分析，无写入 | ✅ 通过 |
| **DEL-2** provenance schema | §6，L125-142 | 字段级规格（类型/必填/时区要求/上限/缺失时行为）+ 不变量 I-1..I-3（禁止回填、降级不抛错） | 不适用 | 只读 | ✅ 通过；形态与键名**明确标为待 Kaka 裁定**（L127），满足 `must_keep_design_choices_as_pending_decision` |
| **DEL-3** 兼容策略 | §7，L146-165 | 覆盖 `LATEST_WINS_SOURCES` 四项具名键消费者 + C13 改造后三态（合法/UNKNOWN_WRITER/无 provenance 回退） | 不适用 | 只读 | ✅ 通过（回退分支逐字保留=回归基线） |
| **DEL-4** unified diff 草案 | §8，L169-410 | 4 个生产文件 + 1 个新测试文件草案；逐块给文件路径与锚点 | ✅ L169 标题、L408 `[未创建 · UNAPPLIED]`、L22「未应用任何补丁」 | 未写入任何生产文件（§1.3 第 13/14/15 项枚举佐证） | ⚠️ **有条件通过**：hunk 为 `[精确]`/`[锚点]` 两档，**锚点档无逐字上下文行与真实 `@@` 计数**，故**不是可直接 apply 的补丁**；被审回执自身已注明须由应用者用 `git diff -U3 --check` 重生成（L171） |
| **DEL-5** 测试计划 | §9，L414-429 | T-1..T-10；**卡内四项必测场景全覆盖**（正常写入/早退分支/未知写入者 UNKNOWN_WRITER/老产物回退逐字回归）；逐条命令 + 预期 | 不适用（且明确**未执行**） | 未运行任何命令 | ✅ 通过；**前置红线正确**（不得在活树直接跑 `daily_sanity_check.py`，会写 `output/sanity_check/` 与 `data/output_staleness_state.json`） |
| **DEL-6** 回滚方案 | §10，L433-471 | 回滚点/备份清单、R1-R3 回滚命令、产物侧「不需要回滚」的 4 条理由（含**禁止手改产物**与**禁止为 20:30:08/09 两份补写 provenance**）、PRE/POST 哈希基线 | 不适用 | 未执行任何备份/回滚 | ✅ 通过 |

**形式偏离（须记账，非越界）**：DEL-1..DEL-6 **未以 `output/audit/` 独立文档形式产出**，而是以内嵌章节存在于单一回执内。原因链完整可查：`task_dispatcher.build_prompt()`（L73）注入的单写约束「you may inspect declared inputs and write only the receipt below」+ 提案卡 `upstream_artifacts[0].note`「禁止重复落盘同义文档」⇒ **不构成越界写入**；是否接受「内嵌形态」为交付形态，属 Kaka 裁定项（**K-12**）。卡内 `acceptance_of_proposal_deliverable` 第 1 条「DEL-1..DEL-6 六件全部产出，且每件满足其 acceptance 字段」：**按内容判定为满足**（逐条比对见上表），**按产物形态判定为偏离**。

---

## 5. ACC-1 附 · 「未应用补丁」与越界写入的核验

### 5.1 本卡可给出的证据（只读）

1. 被审回执自陈「未应用任何补丁」（L22）+ §8 每块标注 `UNAPPLIED`（L169 / L408）——**标注真实存在**（§1.3 第 17 项）。
2. `output/audit/` 内 `c13_b*.md` **仅 1 件**（PI 上游提案），**无**任何 DEL 独立文档 ⇒ 未发生「顺手落盘」。
3. 全仓 `test_c13_b*` / `*.rej` / `*.orig` / `*bak_c13*` **均 0 命中** ⇒ 无补丁残留、无冲突残留、无备份树被悄悄建立。
4. 排序级负证据：4 个待改源码/脚本不在「最近修改」前 35 位之内（§1.3 第 16 项）。
5. 两次 dispatcher 运行分别写下自己的 `_dispatcher_receipt.md` / `_dispatcher.log` 并搬移任务卡（`task_dispatcher.py` L34-42、L136-146）—— 这些**属 dispatcher 自身写入**，非执行代理越界；窗口对账时必须把它们计入白名单，否则会被误判为越界。

### 5.2 本卡**无法**给出的证据（诚实边界）

- 无 shell ⇒ **无法**复算任何 sha256，**无法**执行 `find -newermt` / `comm -13` / `git status --porcelain` 的窗口对账。排序级枚举（第 16 项）**不等于**时间戳对账：它只能说明「不在前列」，不能排除被 gitignore / TCC 保护 / 枚举上限截断的路径（该次枚举已报 `truncated: true`）。
- 因此提案卡 `acceptance_of_proposal_deliverable` 的两条硬验收 ——「**越界写入 = 0（以窗口前后文件清单对账为证）**」与「**输入文件哈希在本任务前后一致（`inputs[].sha256`）**」—— **仍为未取证状态**（`NOT_EVIDENCED_BY_AGENT`，被审回执 §13 已如实自陈，本卡**无法**替代完成）。补证命令见 §11。

---

## 6. 控制面账本冲突（**`awaiting_approval` 的触发依据之一**）

> 全部为**只读实证**，本卡**不修改任务历史**（属禁止动作），仅登记并请求裁定。

| # | 冲突 | 证据 | 影响 |
|---|---|---|---|
| **C-1** | 卡 `20260923_fix_c13_b_proposal` 位于 `tasks/completed/`，但其**自身回执的 status = `awaiting_approval`** | `receipts/20260923_fix_c13_b_proposal_agent_receipt.md` L4；`tasks/completed/20260923_fix_c13_b_proposal.json` 存在；dispatcher 回执 `status: completed`（09:57:52） | 归档路径与回执状态**互相矛盾**，审计时以谁为准无规定 |
| | 根因（已实证，非转述） | `task_dispatcher.py` L142-146：`if result.returncode == 0 and agent_receipt.exists(): move_task(..., COMPLETED, ..., "completed")` —— **从不读取回执正文的 status**；`validate()` L48-59 **不校验 `execution_agent`、`expires_at`、`allowed_paths`、`acceptance`、`rollback`** | 该回执 §7「建议由 Hermes 把卡移入 `awaiting_approval/`」**未被执行**（`awaiting_approval/` 目录仅 `.gitkeep`） |
| **C-2** | 同主题**两张卡 + 两份 Hermes 回执**并存，`supersedes` 关系未收口 | 卡 `…_fix_c13_b_proposal`（Claude Code 署名）与其回执（`awaiting_approval`）；卡 `…_fix_c13_b_hermes_proposal`（本被审对象，`supersedes` 前者）与其回执（`completed`）；两卡**同在 `completed/`** | **验收基线不唯一**：FIX-C13-B 的权威验收依据未指定（K-13） |
| **C-3** | 卡内 `status` 字段过期：`…_fix_c13_b_hermes_proposal.json` 内部 `status = "pending"`，文件却已在 `completed/`；本卡同样 `status = "pending"` 而文件在 `running/` | 卡 L9 / 本卡 L9；dispatcher L112-113 搬移但不回填字段 | 机器读卡片状态会得到错误结论 |
| **C-4** | 两份回执的增量**高度重叠且无交叉引用**：3 个写入点、`provenance` 键名碰撞、`written_by` vs `triggered_by`、时区口径四项独立重复发现；后者 §1 未把前者列为已读 | 前者 §4.2 A-1 修正 / G-9 / G-7 / G-6（L111、L143-156）；后者 N-1 / N-7 / N-10 / N-5（L82-95） | 存在**双基线漂移**风险：同一点被两套命名（G-x / N-x）记录，实施时易只落一套。且两处 run-id 派生**不一致**：前者 `LENS_RUN_ID="audit_lens_$(date +…)"`（L216，**二次 `date` 调用**，可跨秒不一致），后者改为由 `LOG_DIR` 派生（§8-C L289，**更严**）⇒ 须择一（K-13） |
| **C-5** | 控制面**文档与实现漂移**（仅登记）：`README.md` L12 要求「缺少执行角色/授权状态/允许范围/验收或回滚 ⇒ 必须移入 `awaiting_approval/`」，但 `validate()`（L48-59）**只**校验 `task_mode` / `execution_authorized` / `prohibited_domains` / `task_id` / `objective`；README 亦未列 `failed/`，而 dispatcher L15 会创建并使用它 | `control_plane/README.md` L4-12 vs `task_dispatcher.py` L15、L48-59 | 审计规则与实际闸门不一致；**修复 dispatcher 属工程任务，需另卡授权** |

**注**：上表全部为**控制面治理问题**，**不涉及**任何生产业务状态；本卡亦未据此做任何写入。

---

## 7. ACC-2 · Kaka 决策清单（**仅列选项与推荐，本卡不自行裁定**）

> 说明：选项取 PI 上游提案 §I D-1..D-5 / §H H-1..H-7 的**原始编号与原始选项**（已核上游原文），并在其后以 `K-n` 列出**必须由 Kaka 签署的决策点**（含被审回执新增的缺口）。「推荐」列仅为建议，**不构成裁定**；未被 Kaka 签署前，任何一项都**不得**被实施卡当作既成事实。

### 7.1 schema 形态与命名

| # | 决策点 | 选项 | 推荐（非裁定） |
|---|---|---|---|
| **K-1**（=D-1） | schema 挂载形态 | (a) 嵌套单键 `"provenance": {…}`（新增 1 顶层键）／(b) 扁平顶层 4 键 | **(a)**，**但键名须先按 K-2 定案**；扁平会把 4 个新键暴露在既有数据命名空间 |
| **K-2**（新增，来自键名碰撞） | 键名是否沿用 `provenance` | (a) 沿用／(b) 改名 `writer_provenance`／(c) 键内加版本标记（如 `"schema": "writer_provenance/1.0"`） | **(b) 或 (c)**：`provenance` 在本仓**已被 8 个文件复用**（`pool_snapshot.py` 元数据键、`wb_period_ab.py` 数据来源取证 dict 等），语义不同易跨模块误判；上游未覆盖此项 |
| **K-3**（=C-2 细化） | `written_by` 标识形式与匹配规则 | (a) 仓库相对路径（上游建议）／(b) 模块名／(c) 脚本 basename | **(a) 精确串匹配**，并**明文禁止**任何以 basename 前缀/结构相似性反推写入者的做法 |
| **K-4** | `written_at` 的时区强制 | (a) 必填 TZ-aware（缺失/naive ⇒ `PROVENANCE_INCOMPLETE`，不参与 mtime 比对）／(b) 允许 naive | **(a)**；仓库已有先例（`ml_rank_lens.py` 已产 TZ-aware `generated_at`），且 `daily_sanity_check.py` 现**未**导入 `timezone`，需一并授权该导入 |

### 7.2 范围、归属与台账

| # | 决策点 | 选项 | 推荐（非裁定） |
|---|---|---|---|
| **K-5**（=D-2） | 范围外两文件 `a_stock_ml_lens.json` / `kronos_lens.json` | (a) 仅由刷新器台账**间接覆盖**（不读其源码）／(b) 另开任务改造其写入者（需另授权读源码） | **(a)**，**且必须同时**在 C13 文本中把这两项显式标注为「无 provenance ⇒ 仍走窗口判定」——否则读者会误以为两项误报已修（该缺陷 G-5/N-10 两处独立发现一致） |
| **K-6**（=D-3） | `writers[]` 存放位置与上限口径 | (a) 各 JSON 内（上限 10）／(b) 仅共享台账 `audit_lens_last_run.json`（上限 50）／(c) 两者兼有 | **首版建议 (b)**（最简、**不引入写前读 I/O**，从而消掉读失败降级这一整类新失效面）；若确需 per-file 历史则选 (c)，但须**分别写死**「文件内 10 / 台账 50」「保留最新 N 条」与 `writer_run_id` 去重键定义（现上游两处口径不一：§C-2 说 10、§E 说 50） |
| **K-7** | 台账元素是否拆分 `written_by` / `triggered_by` | (a) 拆两字段（`written_by` 未知时保持 UNKNOWN，**不得**填刷新器名）／(b) 单字段承载两种语义 | **(a)**：`refresh_audit_lenses.sh` 是**触发者**，直接写入者是 `feedback/*_lens.py`，而 C13 标签又写 `phase_label.py` —— 同一产物三个名字，单字段必然污染归因 |
| **K-8**（=D-4） | `triad_board.asof` 语义 | (a) 保留原字段 + 仅加文档说明／(b) 新增 `written_at` 并标注 `asof` 弃用 | **(a)**：改名/弃用会波及消费者，风险大于收益；规范化写入时刻由新字段承载 |

### 7.3 兼容、回退与严重度门槛

| # | 决策点 | 选项 | 推荐（非裁定） |
|---|---|---|---|
| **K-9** | 无 provenance 时的**回退分支** | (a) 逐字保留现行窗口判定（回归基线）／(b) 同时改造回退分支 | **(a)**，且必须**先固化变更前基线快照**再做逐字回归测试（T-4） |
| **K-10**（=D-5） | 未知写入者 / 自证不一致的**严重度** | (a) WARN（同现状，不改 `n_fail` 与退出码）／(b) 新增更严档（进入 FAIL） | **(a)**：本变更目的是**可观测性**，不应改动门控语义；文本须含字面量 `UNKNOWN_WRITER` 供断言 |
| **K-11**（新增，=N-4 盲区） | `_refresher_window` 返回 `None` 且产物**无 provenance** 时是否显式登记 | (a) 仅登记为 WARN 文本（观察项，不改门控）／(b) 不登记（保持现状盲区）／(c) 升级为 FAIL | **(a)**：现状下 C13 会 PASS 而写入者完全不可知；登记为文本不改变门控，风险最低 |
| **K-12** | `written_at ↔ mtime` 一致性校验的门槛 | (a) 不校验／(b) 校验但只 WARN，容差**须由 Kaka 定值**（草案用 60s）／(c) 不一致即 FAIL | **(b)**：且比较基准必须统一为 **epoch/UTC**（两侧本地墙钟比较会在 `TZ=UTC` 的 cron/launchd 下产生**假阳性**）；60s 是草案值，属策略参数，本卡不代定 |
| **K-13**（=H-2） | `KNOWN_WRITERS` **策略常量签署** | (a) 仅签署 `ml_rank_lens.json` / `triad_board.json` 两条／(b) 含范围外两条（在 K-5(a) 下**永不命中**=死配置）／(c) 不设名单，改用其它判定 | **(a)** + 明确「一文件是否允许多写入者」与「名单值的串格式」；**未签署前不得写入代码** |

### 7.4 交付形态、验收门槛与控制面

| # | 决策点 | 选项 | 推荐（非裁定） |
|---|---|---|---|
| **K-14** | DEL-1..DEL-6 的**交付形态** | (a) 接受内嵌于单一回执（现状）／(b) 另发一次写入授权，落成 `output/audit/` 独立文档 | **(a)**：与单写约束、禁重复落盘一致；独立文档属可选，需**新的写入授权** |
| **K-15** | FIX-C13-B 的**权威验收基线** | (a) 采信被审（superseding）回执 + 明确吸收前一份回执的增量并注明出处／(b) 要求合并为单一基线文档／(c) 要求重跑 | **(a) + 一次性合并说明**：消解 C-4 的双命名漂移（G-x ↔ N-x 对应表），并**择定** run-id 派生方案（建议采后者 `LOG_DIR` 派生） |
| **K-16** | 控制面账本冲突处置（C-1/C-2/C-3） | (a) 人工把 `20260923_fix_c13_b_proposal` 卡移入 `awaiting_approval/` 并回填 `status` 字段／(b) 保持现状仅在回执登记／(c) 另开工程卡修 `task_dispatcher.py`（读回执 status、校验 `execution_agent`/`expires_at`/`allowed_paths`、扩展 `ALLOWED_MODES` 以支持 `EXECUTION_AUTHORIZED`、放宽 900s 超时） | **(a) 立即 + (c) 另卡**：否则「回执状态」与「归档位置」长期不一致，验收结论失去唯一锚点 |
| **K-17** | 验收门槛：**是否要求补证哈希与窗口对账**后方可进入实施 | (a) 必须补证（由有 shell 的代理执行 §11 命令）／(b) 以排序级负证据放宽 | **(a)**：提案卡两条硬验收未闭环，不得带缺口进入实施 |

> **合规提示（K-17 相关）**：`run_control_plane_dispatcher.sh` / cron / launchd 的存在说明该控制面已有自动化驱动；**本卡未读其调度配置，未做任何调度判断**（属 `production_scheduling`，本卡禁止）。

---

## 8. ACC-3 · 实施前条件（未来实施卡**必须**包含的条款）

> 以下为**门槛清单**，不是实施方案；本卡**不申请**、**未获得**任何实施授权。

### 8.1 卡头字段

- `task_mode = EXECUTION_AUTHORIZED`、`execution_authorized = true`、`expires_at` 明确、`rollback` 明确到命令级。
- **执行者 ≠ 验收者**：按 `SYSTEM_ROLE_CONTRACT.md`「Claude Code / Cursor — 工程执行能力」「Hermes — 唯一总控（校验回执与验收）」分工，实施应由工程执行代理承担，**Hermes 只做验收**；若仍由 Hermes 执行，须 Kaka **显式豁免**并写明理由（否则构成自审，且两份方案已均由 Hermes 产出）。**此点须 Kaka 裁定。**
- **派发器限制（已实证，须预先处置）**：`task_dispatcher.validate()`（L48-52）要求 `task_mode ∈ {READ_ONLY, PROPOSAL_ONLY}` 且 `execution_authorized is False` ⇒ **`EXECUTION_AUTHORIZED` 卡无法经现有 dispatcher 正常派发**（会被 L106-110 直接移入 `awaiting_approval/`）；且 `subprocess.run(timeout=900)`（L134）**15 分钟上限**会中断任何较长实施任务，并在 rc≠0 时把卡归入 `failed/`（L148-151）。⇒ 实施卡必须明确：手工执行，或先经 K-16(c) 的 dispatcher 工程卡扩展后再派发。

### 8.2 文件白名单（超出即停止）

**可改（5 + 1 件）**：`feedback/ml_rank_lens.py`、`triad_dispatch.py`、`refresh_audit_lenses.sh`、`daily_sanity_check.py`、**新增** `test_c13_b_provenance.py`、`control_plane/receipts/<impl>_agent_receipt.md`。
**可写（产物性，需声明）**：备份/留痕目录 `output/audit/_bak_c13b_<ts>/`（含 `PRE.sha256` / `POST.sha256` / 补丁留档）。
**明确排除**：`scoring*.py`、`scoring_config.py`、`SELECTION_ENGINE.md`、`feedback/hermes_apply_proposal.py` 闸门与 `score_v2_weights.json` / `active_experiment_arm.json`、`lot_guard.py`、cron/launchd/任何调度定义、发布链与 manifest、`data/**`、`feedback/a_stock_ml_lens.py` 与 `feedback/kronos_lens.py`（除非 K-5 改选 (b) 并**单独授权**）、`output/*.json` 生产产物（**禁止手改**，含禁止为 2026-09-22 20:30:08/09 两份补写 provenance）。
**git 写操作**：除回滚所需的 `git checkout -- <4 文件>` / `git apply -R <留档补丁>` 外**一律禁止**；且这两条须在卡内**逐条点名授权**（`AGENTS.md` 与提案卡默认禁止 git 写操作）。

### 8.3 禁止域

沿用契约五域（`holdings` / `trading` / `scoring_math` / `production_scheduling` / `publish_policy`）+ `AGENTS.md` 既有禁令（不改打分数学与四通道权重、不改因子公式与闸门、不改 universe 权重、不把 ML Top/板后嗅探写回主分、建议中不写「减半」、不打印 API key 与完整持仓金额）。

### 8.4 测试命令（须**先基线后变更**）

```bash
cd "/Users/kaka/stock 0518/adaptive_factor_search"
# ① 变更前基线（必须先跑并留档通过数）
/Users/kaka/miniconda3/bin/python -m pytest -q                      # AGENTS.md: 239 tests ≈ 4s
# ② 新增定向测试（K-9/K-10/K-12 定案后落实现）
/Users/kaka/miniconda3/bin/python -m pytest -q test_c13_b_provenance.py
# ③ diff 合法性（锚点 hunk 必须重生成）
git diff -U3 --check
```

**明令禁止**：在活树上直接运行 `daily_sanity_check.py`（`H-5`：会写 `output/sanity_check/*`、`data/output_staleness_state.json`）、直接运行 `refresh_audit_lenses.sh` 或日链（`H-6`：会写多个产物的真实运行，需**单独**授权）、任何 `pytest` 中会落到生产 `output/` 的用例（须 monkeypatch 路径或改用副本树）。
**`written_at`/mtime 相关用例**必须先建立「变更前逐字基线快照」再比对（T-4），否则回归无锚点。

### 8.5 回滚与停止条件

**回滚点**：变更前 `git rev-parse HEAD` + `git status --porcelain`（4 文件）+ `cp -p` 备份到 `_bak_c13b_<ts>/` + `shasum -a 256` 记录 PRE 基线（4 源码 + 5 产物）。
**回滚命令**：R1 `git checkout -- <4 文件>` + `rm -f test_c13_b_provenance.py`（推荐，最小面）；R2 无 git 时从 `_bak_c13b_<ts>/` 还原；R3 `git apply -R <留档补丁>`（部分撤销）。
**产物侧**：判定**不需要回滚**（纯附加键、消费者只读具名键、回滚后下次正常写入自然回到老形态）；**禁止**手改产物式回滚。
**硬停止条件（触发即停止并上报，不得自行处置）**：
1. 任一 `inputs[].sha256` 源文件在应用前后哈希与卡内声明不一致，且非本次授权改动所致；
2. `data/holdings.json`、`data/dual_account_holdings.json`、`output/latest/latest_score_manifest.json`、`output/sanity_check/sanity_20260922.json` 任一发生变化；
3. `pytest -q` 通过数低于变更前基线（AGENTS.md: 239）；
4. 刷新器出现「退出码 0 但 `audit_lens_last_run.json` 未更新」的**静默失效**（须由测试 T-6 固化为 FAIL 契约）；
5. 出现白名单以外的新增/修改文件（窗口对账，必须由**有 shell 的代理**执行并附清单）；
6. 任一 K-1..K-17 未签署项被实现为既成事实。

### 8.6 不可自动执行项（须 Kaka 逐项书面批准）

`H-1` 编辑 4 个主链/自检文件 · `H-2`/`K-13` 引入并签署 `KNOWN_WRITERS` 策略常量 · `H-3` 改 `audit_lens_last_run.json` 结构（含 `generated_at` 加时区） · `H-4`/`K-1`/`K-2` schema 形态与键名锁定 · **`H-5` 运行写入型自检** · **`H-6` 授权一次真实刷新器/日链运行** · `H-7`/`K-5` 是否纳入范围外两文件 · `K-16` 移动/回填任务历史 + dispatcher 工程卡 · `U-1` 归因（`daily_core` wrapper 的 pid/argv/起止证据采集 —— 按三方职责属 **WorkBuddy**，Hermes 仅登记缺口） · `FIX-C13-A`（唯一写者裁定）与 `FIX-C13-D`（节奏对齐）及 C12 系列（**另卡，另授权**） · 任何持仓/交易/成交动作（本主题**完全不涉及**）。

---

## 9. ACC-4 · 授权建议

**建议：`awaiting_approval`**（**不**建议 `ready_for_explicit_implementation_authorization`）。理由逐条：

- **R-1 证据缺口未闭环**：提案卡两条硬验收（输入哈希前后一致、越界写入=0 的窗口对账）**仍未取证**；本卡同样无 shell，**不能**以排序级负证据替代。
- **R-2 控制面冲突**：C-1（卡在 `completed/` 而回执 `awaiting_approval`）、C-2（同主题两卡两回执同处 `completed/`）、C-3（卡内 `status` 过期）、C-4（双命名增量漂移）⇒ 本卡 `acceptance[3]` **强制** `awaiting_approval`。
- **R-3 决策未签署**：`K-1..K-17` 中至少 **K-1/K-2/K-5/K-6/K-10/K-12/K-13/K-15/K-16** 会影响代码与产物形态；其中 `KNOWN_WRITERS` 是**策略常量**，未经 Kaka 签署不得写入。
- **R-4 自审风险**：FIX-C13-B 的两份方案**均由 Hermes 产出**，若实施与验收也由 Hermes 一体完成，则违反契约「Hermes 校验回执与验收」的分工意图 ⇒ 建议实施由工程执行代理承担（或由 Kaka 显式豁免）。
- **R-5 派发器不兼容**：`EXECUTION_AUTHORIZED` 卡**无法经现有 dispatcher 派发**，且其 900s 超时会误判失败 ⇒ 在 K-16(c) 或「手工执行」路径确定前，实施卡**不具备可运行的执行通道**。

**解锁路径（按序，全部由 Kaka/orchestrator 侧动作）**：① 由**有 shell 的代理**执行 §11 命令，补齐哈希与窗口对账证据 → ② Kaka 签署 `K-1..K-17`（至少 R-3 所列项）→ ③ 处置 C-1/C-2/C-3（移卡 + 回填 status）→ ④ 指定实施执行代理（≠ 验收方）并确定执行通道 → ⑤ 在**新卡**中给出 8.1-8.6 全部条款，方可授予实施。

**本卡明确声明：未获得实施授权，未申请实施授权，未声称已获实施授权；`execution_authorized = false`。**

---

## 10. 本卡读取范围自陈与局限（诚实边界）

1. **边界自陈**：本卡声明输入为 4 件；为完成 ACC-1/ACC-2/ACC-4，另**只读**访问了 §1.2 第 5-12 项（控制面 receipts/tasks/README/dispatcher，及 `output/audit/` 的 PI 上游提案）。其中第 12 项（`output/audit/c13_b_writer_provenance_proposal_20260923.md`）**位于 `control_plane/` 之外**，本卡**主动披露**该读取：目的是核实 ACC-2 所需 D-1..D-5 / H-1..H-7 / U-1..U-6 的**原始编号与选项**，避免转述失真（被审回执 §12 明确「不逐条复述上游原文」）。该读为**只读、非破坏性、非密钥**，且未产生任何写入。**是否接受该读取，请 Kaka 判断**；若认为越出 `allowed_paths`，本卡不争辩，按边界规则处置。
2. **未扩读**：4 个待改源码/脚本（`ml_rank_lens.py` / `triad_dispatch.py` / `refresh_audit_lenses.sh` / `daily_sanity_check.py`）**本卡未读**。故被审回执的**行号锚点未由本卡复核**——ACC-1 的核验范围是「存在性 / UNAPPLIED 标注 / 只读边界」（卡内 `acceptance` 原文），**不含锚点级复算**。锚点级验收需另授读取权，或由 §11 命令复核。
3. **无 shell**：一切哈希、窗口对账、pytest、`git` 命令**均未运行**；本回执中不存在任何「已观测的运行结果」，凡预期均为计划预期。
4. **UNKNOWN 保持**：`U-1`（2026-09-22 20:30:08/09 连写的具体调用者）**全篇保持 UNKNOWN，本卡未作任何归因**；`U-2..U-6` 同样保持 UNKNOWN，本卡未为求证而扩读，亦**未改写**任何标签（含 `U-5`：被审回执称证据就绪但标签是否重分类属 Kaka/PI 裁定，本卡不动）。

---

## 11. 未由本卡取得证据的验收项 + 复核命令（`NOT_EVIDENCED_BY_AGENT`）

| 验收项 | 状态 | 原因 | 建议复核命令（由**有 shell 的代理**执行） |
|---|---|---|---|
| 输入文件哈希前后一致（提案卡 `inputs[].sha256`） | 未取证 | 本卡无 shell | `cd "/Users/kaka/stock 0518/adaptive_factor_search" && shasum -a 256 SYSTEM_ROLE_CONTRACT.md AGENTS.md output/audit/c12_c13_governance_audit_20260923.md daily_sanity_check.py feedback/ml_rank_lens.py triad_dispatch.py refresh_audit_lenses.sh output/audit/c13_b_writer_provenance_proposal_20260923.md`（与卡内 7 + 1 条逐一对齐） |
| 越界写入 = 0（窗口前后文件清单对账） | 未取证 | 同上 | `find . -type f -newermt '2026-09-23 09:20' -not -path '*/.git/*' | sort`（预期仅控制面产物 + 本回执 + `logs/control_plane_dispatcher.*`）；`git status --porcelain | wc -l`（与基线计数比对） |
| 「未应用任何补丁」 | **部分取证** | 残迹枚举与排序级负证据已给（§5.1 第 2-4 项）；缺 `git status` / 时间戳对账 | `git status --porcelain -- feedback/ml_rank_lens.py triad_dispatch.py refresh_audit_lenses.sh daily_sanity_check.py`（预期为空） |
| 行号锚点正确性 | 未取证 | 4 个源码文件不在本卡声明输入内，本卡不扩读 | 由实施卡内的执行代理在真实修订上 `git diff -U3 --check` 重生成 hunk 时自然完成 |
| DEL-1..DEL-6 内容齐备 | **已取证** | — | §4 逐项比对（存在性/UNAPPLIED/边界），依据为被审回执行号 |

---

## 12. 结论

- **ACC-1**：DEL-1..DEL-6 **内容齐备**（§4 逐项），**全部 diff 标注 UNAPPLIED**，**未越出只读边界**（§5.1 四项只读证据）；形式为「内嵌于单一回执」，属**自陈偏离**而非越界，形态归属待 K-12 裁定。
- **ACC-2**：已形成 **K-1..K-17** 决策清单（schema 形态/键名、标识与匹配、范围与归属、台账拆字段、兼容回退、严重度门槛、mtime 校验门槛、`KNOWN_WRITERS` 签署、交付形态、权威基线、控制面冲突处置、补证门槛），**每项给选项与推荐，未自行裁定一项**。
- **ACC-3**：已列实施前条件（卡头与执行者分工、**dispatcher 对 `EXECUTION_AUTHORIZED` 不兼容 + 900s 超时**、文件白名单、禁止域、测试命令与禁止命令、回滚点/命令/停止条件、不可自动执行项）。
- **ACC-4**：建议 **`awaiting_approval`**（R-1..R-5），并给出解锁路径；**未声称已获实施授权**。
- **受保护域零修改**：holdings / trading / scoring_math / production_scheduling / publish_policy **全部零改动**；未改任何生产代码、脚本、配置、数据、审计结果或**任务历史**；未 apply 任何补丁；未运行任何命令（本会话亦无执行工具）；未读取密钥。**本会话唯一写入 = 本回执 1 件**，且落在 `control_plane/receipts/` 内。
- **U-1 与 U-2..U-6 全篇保持 UNKNOWN**。

*回执生成方：Hermes（本卡 READ_ONLY 执行代理）· 2026-09-23 · 本回执为本次唯一落盘产物。*
