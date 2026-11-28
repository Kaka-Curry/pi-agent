# POLARIS 契约 · 磁盘 · 卡 — 三方只读对照报告

**性质**：只读。本报告不改动任何卡、契约或 lane，也不构成对契约的修改授权。所列差异只呈证据与候选口径，落定须 owner 裁定。
**出具**：Hermes（监理 + 闸门角色）｜ **日期**：2026-09-27｜ **授权依据**：主人 2026-09-27 会话内授权四项之「P4 契约-磁盘-卡三方只读对照报告」。

## §0 输入与可核验标识

| 方 | 来源 | 实测 |
|---|---|---|
| 契约 | `control_plane/contracts/task_lifecycle_contract.json` | 3,848 B / sha256 `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` |
| 磁盘 | `control_plane/tasks/` 7 个 lane 目录实况 | 18 张卡 + 6 个非卡残留 |
| 卡 | 18 张卡 JSON 实体的 `status` / `execution_agent` / `authorization` / `allowed_paths` | 逐卡见 §3 |
| sweep 原始产物 | `control_plane/reports/task_admission_sweep_20260927T181721.json` | 15,600 B / sha256 `bcbe2fbc0bbd61566bf6e97f2b81ad2ef489840daa1fcedb902addc300388d00` |

复核命令：`python3 control_plane/check_task_admission_readonly.py [--json] [--write-report]`（脚本只读性质见 §6）。

## §1 契约怎么说

- `canonical_statuses` = **`pending` / `running` / `completed` / `awaiting_approval` / `failed`** —— 全小写，**不含 `executing`，不含 `ready`**。
- `normalization_rules` 明文：*"ready is a derived scheduler eligibility view over pending tasks"*。
- `derived_scheduler_views.ready.durable_status` = **`false`** —— 即 `ready` 是**派生视图**，**不允许作为持久状态存在**。

## §2 磁盘是什么

| lane 目录 | 卡数 | 非卡文件 |
|---|---|---|
| `awaiting_approval/` | 2 | `.DS_Store`、2 × `.json.promoted` |
| `completed/` | 12 | — |
| `executing/` | 3 | — |
| `failed/` | 0 | — |
| `pending/` | 0 | `.DS_Store`、1 × `.json.promoted` |
| `ready/` | 1 | — |
| `running/` | 0 | — |

`tasks/running/` 与 `tasks/failed/` **存在但为空**：契约给 `running` 留了位置，运行中的卡却全部落在 `executing/`（见 §4 第 1 行）。

## §3 卡是什么（18 张）

| task_id | lane | 卡内 `status` | `execution_agent` | `authorization` |
|---|---|---|---|---|
| CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES | awaiting_approval | `awaiting_approval` | Cursor | 无 |
| POLARIS-ROLE-REALIGN-V1 | awaiting_approval | `awaiting_approval` | Cursor | 有（至 2026-10-04T23:59:59） |
| 20260923_control_plane_consistency_gate_review | completed | **`COMPLETED`** | Hermes | 无 |
| 20260923_control_plane_runtime_acceptance_review | completed | `completed` | Hermes | 无 |
| 20260923_control_plane_state_machine_implementation | completed | `completed` | Hermes | 无 |
| 20260923_fix_c13_b_acceptance_review | completed | **`COMPLETED`** | Hermes | 无 |
| 20260923_fix_c13_b_hermes_proposal | completed | **`COMPLETED`** | Hermes | 无 |
| 20260923_fix_c13_b_proposal | completed | **`COMPLETED`** | **`Claude Code`** | 无 |
| 20260925_polaris_dynamic_control_plane_v1a | completed | **`COMPLETED`** | **`Perplexity`** | 无 |
| 20260926_desktop_runtime_dependency_alignment | completed | `completed` | Hermes | 无 |
| CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE | completed | `completed` | **`perplexity`** | 无 |
| POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PRO… | completed | `completed` | **`Perplexity`** | 无 |
| POLARIS-P0-POLICY-ENGINE-V0 | completed | `completed` | **`Perplexity`** | 无 |
| POLARIS-P0-QUEUE-RUNNER-V0 | completed | `completed` | **`Perplexity`** | 无 |
| 20260926_polaris_control_panel_v1c_agent_slots | executing | **`executing`** | Cursor | 无 |
| CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA | executing | **`executing`** | Cursor | 无 |
| POLARIS-P1-EXECUTOR-ADAPTERS-V0 | executing | **`executing`** | Cursor | 无 |
| POLARIS-EXECUTION-AGENT-ENVELOPE-V1 | ready | **`ready`** | Cursor | 有（至 2026-10-04T17:17:01） |

## §4 差异矩阵（29 条）

| # | 差异 | 契约 | 磁盘/卡 | 条数 | 定级 | 定性 |
|---|---|---|---|---|---|---|
| 1 | `executing` 不在 canonical | 无此值 | 3 张卡 | 3 | **BLOCKER** | 活跃卡带非契约状态；重判 admission 会被待审视图拒。活体矛盾。 |
| 2 | `ready` 不在 canonical 且声明非持久 | 派生视图、`durable_status=false` | 1 张实体卡 | 1 | **BLOCKER** | 契约禁止持久化的值被持久化。**本卡即 POLARIS-EXECUTION-AGENT-ENVELOPE-V1**（主人知悉并接受，见 §5）。 |
| 3 | `COMPLETED` 大写 | canonical 全小写 | 5 张卡 | 5 | WARN | 纯大小写。语义无歧义，机械消费者若做精确比较会漏判。 |
| 4 | 活跃卡无 `authorization` 块 | 派发须授权 | 3 张 executing + 1 张 awaiting_approval | 4 | WARN | 历史卡在授权制度建立前入 lane；非当前派发行为。 |
| 5 | `execution_agent` 不在受控词汇 | `Hermes` / `Cursor` | `Claude Code`×1、`Perplexity`×4、`perplexity`×1 | 6 | WARN | 全部在 `completed/`，为历史卡。**受控词汇是 2026-09-27 本卡引入的**，不追溯。 |
| 6 | `allowed_paths` 在信封外 | `control_plane/`、`tests/`、`docs/` | `output/audit/`×2、`.venv/`、`requirements.txt`、`pyproject.toml` | 5 | WARN | 信封是后置治理模型；历史卡按旧口径授权。 |
| 7 | 非卡残留 | —— | `.DS_Store`×2、`.json.promoted`×3 | 5 | WARN | `.promoted` 是提升后未清的原件（`CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` 同时存在于 3 个 lane 目录）；`.DS_Store` 为 Finder 元数据。 |

## §5 D-2 / P1 裁定建议

**外部提案（Perplexity）**：把契约 `canonical_statuses` 改为含 `executing`。
**监理意见**：**不同意照字面实施**。理由：

1. **提案只覆盖一半**。磁盘上不合 canonical 的值有**两个**——`executing`（3 张）与 `ready`（1 张）。只加 `executing` 会让那 1 张 `ready` 卡继续不合规。
2. **提案与契约的既有声明直接冲突**。契约不是"忘了写 `executing`"，而是**明确写了 `ready` 是派生视图且 `durable_status=false`**——即契约对"哪个状态可以持久化"已有立场。加 `executing` 尚可说是补漏；若同时要让 `ready` 合法，就必须改 `durable_status`，那是改治理基础而非补词汇。
3. **单看卡内文字，真矛盾在另一侧**：3 张 `executing` 卡的 `task_mode` 与目标态指向"正在被 Cursor 执行"，而契约给这个语义留的词是 `running`（`tasks/running/` 存在且为空）。**更可能是 lane/词表分叉，而非契约缺词。**

**候选口径**（均超出本轮授权，仅呈选项）：

| 口径 | 动作 | 代价 | 风险 |
|---|---|---|---|
| **甲（监理推荐先做）** | 把 3 张 `executing` 卡的 `status` 归一为 `running`，lane 一并归位 | 零契约改动 | 须由这 3 张卡的 owner / Cursor 执行，Hermes 不改他人卡的事实 |
| 乙 | canonical 增 `executing`；同时定 `ready` 可否持久化 | 改治理基础 | 必须与 `durable_status=false` 一并处理，否则自相矛盾 |
| 丙 | 不动，只登记为已知偏差 | 零 | 每次 sweep 都复报，审计信号被噪声淹没 |

⚠️ 无论选哪条，都**不是本报告可自行实施的**：改契约 = 改治理基础，改他人卡 = 改任务事实。本报告到此为止。

## §6 只读证明

`check_task_admission_readonly.py` 以只读方式工作，可复核：

- 所有卡一律 `open(path, 'r')`；脚本无任何卡写入路径。
- 跑批前后对 `control_plane/tasks/` 全部 27 个文件取 `sha256 + mtime_ns` 快照，**逐条全等**。
- 跑批前后 `git status --porcelain` 对 `control_plane/` 全等。
- 脚本唯一的写动作是 `--write-report` 指向的 `control_plane/reports/` 新文件，且以**排他创建（`x` 模式）**写出，不覆盖任何既有文件。
- 判据来源单一：信封根**借用** `hermes_dispatcher_bridge.CLASS_B_SCOPE_ROOTS`，报告内记明来源 —— 不在此另立第二份信封（D-5 教训）。

## §7 未纳入本轮（越权项，须先出提案待批）

- 卡 `allowed_paths` 不含 `control_plane/tasks/` 的治理缺口（补根 = 改卡模型 = 扩权）。
- P2 窄写口（在桥层另立判据会重蹈第二份权威，与 D-5 相反）。
- 契约词汇表落定本身（§5 的甲/乙/丙）。
- 卡本体处置（改状态/lane/身份）。
