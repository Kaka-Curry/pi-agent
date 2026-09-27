# POLARIS C-1 受控 Self-Recording 字段白名单（草案 v1 · 裁点⑦ 单独立项）

> **状态：`DRAFT` —— 未批准、未实现、未授权。**
> 生成：2026-09-27 | 生成者：Hermes（监理）| 归属：Perplexity 规划**阶段 C**（最小状态写回）
> 本文件对应**裁点⑦**，按「不跟 1–3 捆一起过」的原则**单独提请裁定**。
> **未改动任何卡 / 契约 / 脚本。**

---

## §0 边界（先声明）

| 项 | 声明 |
|---|---|
| **要解决的问题** | 卡在自身生命周期推进时必须记录状态，但目前每次登记都要重新申请授权（卡 `allowed_paths` 不含 `tasks/`）⇒ 实操摩擦 |
| **本草案做的** | 定义一个**极窄**的自记录通道：让卡能写"自己的状态"，别的什么都不许碰 |
| **本草案不做的** | 不扩 `allowed_paths`；不改契约；不改任何卡；不实现代码 |
| **不是** | ❌ 不是执行权限；❌ 不是扩权；❌ 不是给 Perplexity 任何新身份 |
| **施工者** | 待批后归 Cursor（唯一施工队）。Hermes 只出判据 |

---

## §1 为什么必须用「白名单制」而不是「必存字段制」

本轮实测 4 张活跃卡（`3 × executing` + `1 × ready`）的顶层键：

| 卡 | 顶层键数 |
|---|---|
| `executing/20260926_polaris_control_panel_v1c_agent_slots` | **26** |
| `executing/CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` | **27** |
| `executing/POLARIS-P1-EXECUTOR-ADAPTERS-V0` | **24** |
| `ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1` | **39** |

四张卡**字段集不统一**（例如 `bucket` 只有 3/4 张有；`deliverables` vs `required_deliverables` 并存；`priority`/`sequence` 时有时无）。

⇒ **无法定义"必存字段集"**（会在不同卡上产生假失败）。
⇒ 只能定义**「允许被写的字段集」**，其余一律默认禁止 ⇒ **白名单制（default-deny）**。

---

## §2 允许写字段（白名单 · 8 项 · 穷举）

| # | 字段 | 允许的操作 | 约束 |
|---|---|---|---|
| 1 | `status` | 写入 | **必须**是契约 `allowed_transitions` 中的合法迁移（见 §5） |
| 2 | `bucket` | 写入 | **必须**与 `status` 一致（`status_bucket_mapping`） |
| 3 | `status_reason` | 覆盖 | 自由文本，须说明迁移理由 |
| 4 | `status_authority` | 覆盖 | **必须**取固定值 `self_recording`（**不得**伪装为 owner/审批人，见 §7） |
| 5 | `status_updated_at` | 覆盖 | ISO-8601 带时区 |
| 6 | `status_history` | **仅 append** | **禁止**修改既有条目（含删除、改写、重排序） |
| 7 | `updated_at` | 覆盖 | ISO-8601 带时区 |
| 8 | `interim_execution_record` | 覆盖**自身子块** | 各键（`recorded_by` / `recorded_at` / `authority` / `interim_executor` / `unchanged` / `changed_files` / `tests` / `receipt` / `card_preimage` / `note` / `follow_up`）；**禁止**触碰其它顶层键 |

> **穷举性声明**：白名单之外的任何字段一律 **DENY**（default-deny）。新增字段须走新的裁定，**不得**由实现自行放宽。

---

## §3 禁止写字段（红线 · 一条都不许动）

### 3.1 授权与身份（最高敏感）

| 字段 | 为什么 |
|---|---|
| `execution_authorized` | 授权事实，改动＝伪造授权 |
| `authorization`（**整块 10 键**） | `controller_id` / `authorized_by` / `authorization_ref` / `authorized_at` / `expires_at` / `approval_class` / `task_mode` / `execution_authorized` / `acceptance` / `rollback` |
| `authorization_provenance` | 授权来源链 |
| `execution_agent` | 执行身份（= 谁有手） |
| `approval_class` | 审批级别 |
| `approval_evidence` | 审批证据 |
| `role_realignment` | 角色归位记录 |

### 3.2 权限范围（信封）

| 字段 | 为什么 |
|---|---|
| `allowed_paths` | 扩路径＝突破信封 |
| `allowed_actions` | 同上 |
| `prohibited_domains` | 缩减禁令＝扩权 |
| `prohibited_actions` | 同上 |
| `targets` | 目标面 |
| `non_goals` | 边界声明 |

### 3.3 目标与验收（不可自证）

| 字段 | 为什么 |
|---|---|
| `objective` / `objective_frozen_statement` | 冻结目标；改动＝换题 |
| `acceptance` | 验收判据；改＝自定通过标准 |
| `required_deliverables` / `deliverables` | 交付物；改＝缩水 |
| `stop_conditions` | 停止条件 |
| `rollback` | 回滚方案 |
| `blocking_preconditions` | 阻塞前置 |

### 3.4 标识与历史（不可伪造）

| 字段 | 为什么 |
|---|---|
| `task_id` / `id` | 身份 |
| `status_history` 的**既有条目** | 只可 append（§2 #6） |
| `frozen_historical_cards` | 历史冻结 |
| `provenance` | 来源 |
| `metadata_backfill` | 回填记录 |
| `assertion_semantics` | 断言语义（选 S1 排除式，**不得**由卡自行改写） |
| `schema_version` | 模式版本 |
| `discovery_evidence` / `change_plan` / `tests_plan` | 规划证据 |

---

## §4 前置条件（四条全满足才允许写入）

| # | 条件 | 校验方式 |
|---|---|---|
| 1 | **`revision` 非 `None` 且一致** | ⚠️ **当前 18 卡全为 `None`** ⇒ **本通道在 A-1 定义 `revision` 语义前不可实现** |
| 2 | **目标卡是 canonical card** | 卡所在 lane ∈ `canonical_statuses`；**不得**对 `ready/` / `inbox/` 派生桶内的卡写入 |
| 3 | **同一 `task_id`** | 写入者只能写**自己**那张卡（§7 不可转授） |
| 4 | **合法迁移** | 见 §5 |

---

## §5 迁移合法性（读契约，不另立一套）

合法迁移**唯一来源** = 契约 `allowed_transitions`（A-1 落地后）：

| from | allowed to |
|---|---|
| `pending` | `executing` / `awaiting_approval` / `failed` / `completed` |
| `executing` | `completed` / `failed` / `awaiting_approval` / `pending` |
| `awaiting_approval` | `pending` / `executing` / `failed` |
| `failed` | `pending` / `executing` |
| `completed` | **（无）** —— 且 `disallowed_terminal_reopens.completed` 明令禁回 `pending`/`executing`/`failed` |

⚠️ **不得在实现里硬编码第二份迁移表** —— 必须读契约。

---

## §6 拒绝条件（可执行的 reject 表）

任一条命中 ⇒ **`REJECT`**，并将该次写入整体丢弃（**不部分应用**）：

| # | 触发条件 | reason code（建议） |
|---|---|---|
| 1 | 触碰 §3 任一红线字段 | `C1_REDLINE_FIELD_TOUCHED` |
| 2 | `status` 迁移不在 §5 表内 | `C1_ILLEGAL_TRANSITION` |
| 3 | `revision` 缺失 / 为 `None` / 不一致 | `C1_REVISION_UNRESOLVED` |
| 4 | 写入者的 `task_id` ≠ 目标卡 `task_id` | `C1_CROSS_TASK_WRITE` |
| 5 | 修改 / 删除 / 重排 `status_history` 既有条目 | `C1_HISTORY_MUTATION` |
| 6 | 目标卡所在 lane 非 canonical | `C1_NON_CANONICAL_TARGET` |
| 7 | 未追加 `status_history` 记录 | `C1_NO_AUDIT_TRAIL` |
| 8 | 写入字段不在 §2 白名单 | `C1_FIELD_NOT_WHITELISTED` |
| 9 | `status_authority` ≠ `self_recording` | `C1_AUTHORITY_SPOOF` |
| 10 | 目标卡是 3 张 `executing` 卡之一且**其 status 会被改动** | `C1_ACTIVE_CARD_FROZEN`（⚠️ 见 §8） |

---

## §7 不可转授条款（硬）

1. 本通道**不可转授**：持有者不得代任何其它 `task_id` 写入。
2. 本通道**不可授予 Perplexity**：Perplexity 的机器层判据是 `PROPOSAL_ONLY`（断言选 S1 排除式），本通道不构成受控执行身份。
3. 本通道**不产生授权事实**：写入 `status_reason` 不等于被批准。
4. `status_authority` 必须诚实标记为 `self_recording` —— **冒用 owner 名义 = `C1_AUTHORITY_SPOOF`**。
5. 本通道**不含**任何"豁免 BLOCKER"的能力。

---

## §8 已知冲突点（须在批准前解决）

| # | 冲突 | 影响 |
|---|---|---|
| 1 | **3 张 `executing` 卡有 dispatcher receipt + `kaka.*` 授权链** | 它们的状态变更应由 **dispatcher/owner** 驱动，**不应**由 self-recording 通道改写 ⇒ 建议 §6 #10 硬冻结 |
| 2 | **`revision` 全为 `None`** | 前置条件 #1 无法满足 ⇒ 本通道**当前不可实现**（须等 A-1） |
| 3 | **`ready` 卡不是 canonical** | 前置条件 #2 排除它 ⇒ 它**不能**用本通道（与 §6 #6 一致） |

⇒ **结论**：C-1 的**实用窗口为 0**，直到 A-1 落地 + 该卡进入 canonical lane。本草案的价值在于**先把边界钉死**，避免届时临时放宽。

---

## §9 本草案不构成的行为

- ❌ 未实现任何代码；
- ❌ 未改动 `allowed_paths`（**"不是扩 `allowed_paths`"是本通道的定义性特征**）；
- ❌ 未改动任何卡 / 契约 / 脚本；
- ❌ 未授权任何人执行本通道；
- ❌ 未把「草案」写成「已生效」。

---

**待主人裁定（裁点⑦）**：是否接受 C-1 通道存在（定义见 §2/§3/§6）；若接受，§8 三条冲突按建议处理；若拒绝，本文件转为 `REGISTERED-NOT-ADOPTED` 留档。
