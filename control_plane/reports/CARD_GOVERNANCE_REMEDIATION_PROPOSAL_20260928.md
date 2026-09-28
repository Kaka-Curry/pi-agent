# 卡治理缺口与整改提案（2026-09-28 夜 · 只读定因）

- **出具**：Hermes（小7）｜**性质**：**提案**（不改任何卡、不改授权语义）
- **依据**：`control_plane/runtime/queue_lifecycle_inventory.py` 的扫描函数**只读复算**（import 后调用 `scan_task`，**未调用 `main()`**），卡 mtime 09-27 15:25–15:48；随即按设计路径**重生成** `queue_lifecycle_inventory.json`（git 跟踪件，历史可回溯；diff **+172 −37**）
- **变动**：本件为**新增件**；除 inventory 重生成外**未写任何卡**

---

## §1 事实（重生成后 · 18 卡）

| 指标 | 旧 persisted 值（09-27T04:11Z） | **现实测值（09-28）** |
|---|---|---|
| task_count | 12 | **18** |
| tasks_with_issues | 3 | **9** |
| issue error/warn | 6 error | **4 error / 12 warn** |
| 状态分布 | — | AWAITING_APPROVAL 2｜COMPLETED 12｜IN_PROGRESS 3｜READY 1 |

> **净发现**：旧 inventory **陈旧**（12 卡 vs 现 18 卡；6 error vs 现 4 error）—— 早前把它当「现行缺陷清单」用是不成立的。现已重生成对齐。

### 4 条 error（全部可复核）

| # | 卡 | lane | status | bucket 字段 | task_mode | auth | issue code |
|---|---|---|---|---|---|---|---|
| E1 | `CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES` | awaiting_approval | awaiting_approval | **`pending`**（≠ awaiting_approval） | PROPOSAL_ONLY | False | `bucket_field_mismatch` |
| E2 | `20260926_polaris_control_panel_v1c_agent_slots` | executing | executing | executing | **PROPOSAL_ONLY** | **False** | `execution_state_without_auth` |
| E3 | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` | executing | executing | executing | **PROPOSAL_ONLY** | **False** | `execution_state_without_auth` |
| E4 | `POLARIS-P1-EXECUTOR-ADAPTERS-V0` | executing | executing | executing | **PROPOSAL_ONLY** | **False** | `execution_state_without_auth` |

契约依据：`queue_lifecycle_inventory.py:107-109` —— 归入 `READY / IN_PROGRESS / BLOCKED` 的卡**必须** `task_mode=EXECUTION_AUTHORIZED` **且** `execution_authorized=true`。

### 12 条 warn（性质：元数据不全，非语义冲突）
- `missing_id` ×8（无显式 `id`，靠文件名词干兜底）
- `completed_missing_receipt` ×3、`completed_missing_completed_at` ×3（`POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF` / `POLARIS-P0-POLICY-ENGINE-V0` / `POLARIS-P0-QUEUE-RUNNER-V0`）

### 另附：E1 卡的**派发侧拒绝理由**（与 E1 独立）
`status_authority='dispatcher.validation'`、`status_reason='prohibited_domains must include all protected production dom...'` ⇒ 该卡**被 dispatcher 校验拦下**：其 `prohibited_domains` 未覆盖全部受保护生产域。**这是内容缺陷，不是桶位缺陷。**

---

## §2 缺口分类（按可改性）

| 类别 | 明细 | 是否属「授权性字段」 | 助手可自行动手？ |
|---|---|---|---|
| G-A 桶位字段 | E1 的 `bucket: pending → awaiting_approval` | **否**（纯桶归一，不动授权语义） | 仍需主人授权（卡是治理对象） |
| G-B 执行态与授权 | E2/E3/E4 的 `task_mode` / `execution_authorized` | **是** | **禁止**自批（纪律：不得自行批准或扩权） |
| G-C 元数据完整性 | `missing_id` ×8、completed 缺收尾回执/完成时刻 ×6 | 否 | 可提补丁，待授权 |
| G-D 卡内容 | E1 的 `prohibited_domains` 覆盖不足 | 否（但影响准入） | 需主人确认受保护域清单后补 |
| G-E 治理脚本本身 | `queue_lifecycle_metadata_correction.py` 的 `apply_fix()` 会写 `task_mode='EXECUTION_AUTHORIZED'` + `execution_authorized=True` | **是（写授权性字段）** | **禁止**自改，只出补丁提案 |

### G-E 详录（澄清早前误记）
- `should_autofix()` **确有定义**（`:42`）与**唯一调用点**（`:114`）——早前会话记「无定义」**不成立**。
- 其安全档**仅** `bucket_from_path=='completed'` **且** 归一状态 `PENDING` **且** `execution_authorized is False`（`:61`），并要求 `PATH_TO_MODE['completed']=='COMPLETED'`（`:63`）；
- **主动拒绝**活跃语义卡：`active_semantics` 卡若 `execution_authorized is True` ⇒ `requires_manual_decision_active_semantics`（`:52-59`）；
- **现实测**：无任何卡落在此安全档（12 张 completed 均为 `COMPLETED` 状态）⇒ 该授权写路径**当前零候选、零触发**。
- **残留风险**：一旦历史卡回落到 `PENDING` 且未授权，脚本会**替主人写下「已授权执行」**——语义上越权，即使事后无人消费。

---

## §3 提案（P-1…P-4，均**未执行**）

| 编号 | 提案 | 触及字段 | 风险 |
|---|---|---|---|
| **P-1** | 修 **E1** 的 `bucket: pending → awaiting_approval` | 桶位（非授权） | 低；建议同时补 `id` |
| **P-2** | **三张 executing 卡二选一**：①`task_mode=PROPOSAL_ONLY` 且 `auth=False` 与 executing 态冲突 ⇒ 回归 `awaiting_approval`/`ready`（视为未获执行授权）；或 ②主人**显式授权**后置 `EXECUTION_AUTHORIZED`/`true`（此时卡片字段与 `status_reason` 里已记的「Explicit user authorization confirmed」一致） | **授权性** | 高；**必须主人裁定** |
| **P-3** | 收窄 G-E 脚本：`apply_fix()` **禁写**授权性字段（`task_mode`/`execution_authorized` 维持原值），并把归一动作写入独立审计行；仅 `status`/`bucket` 归一 | 脚本行为 | 中；需授权后才施工 |
| **P-4** | 补 G-C 元数据（`id` 8 张、completed 回执/完成时刻 3 张） | 元数据 | 低；仅追加字段 |

**受控词汇建议（待裁）**：`execution_agent` 收敛为 `{Hermes, Cursor, Claude Code, Perplexity}`（现 `Perplexity`/`perplexity` 并存）；`status` 统一小写（现 `COMPLETED` 与 `completed` 并存）。

---

## §4 不做的事（边界自陈）

- 不自批、不扩权：**P-2 的授权性字段不动**，P-3 也不自改。
- 不追溯回滚：按 5甲，登记 n=9/10/11 保留。
- 不创建/调用任何 apply 脚本；不写 B dual；不触 PIT 快照与 `chain.jsonl`；不改 cron/launchd。
- 本件**不构成投资建议**。
