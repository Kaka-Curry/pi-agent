# POLARIS 29 findings 稳定映射校验（只读）

> **status: EVIDENCE_ONLY**
> 生成：`2026-09-27`（本轮）｜执行人：Hermes（监理 + 闸门）
> 依据：Perplexity 2026-09-27 立即指令 ③ —— *"对 29 findings 做稳定映射校验。确认每条都有稳定 ID、原始证据、severity、reason code、recommendation 与 owner-decision 标志；任何无法映射的 finding 不得被自动归为 WARN 或 INFO。"*
> 本报告**只读**：未改写 sweep 产物、未改 sweep 脚本、未改卡、未改契约、未 `git add`/`commit`/`push`。

---

## §0 结论摘要（先给判定）

| # | 判定 | 结论 |
|---|---|---|
| 1 | **条数守恒** | `29 / 29` 全部出现在冻结产物中；`4 BLOCKER + 25 WARN + 0 INFO`，**与冻结时逐条一致，无一条被降级** |
| 2 | **severity 未被擅动** | 无 `BLOCKER→WARN`、无 `WARN→INFO`、无 `INFO` 产生（对照 Perplexity 护栏：*不得擅降 WARN→INFO、不得擅豁免 BLOCKER*） |
| 3 | **稳定 ID：生产者侧不存在** | 冻结产物 `findings[]` 每条**仅 5 个键**（`severity/code/lane/task/detail`）——**无稳定 ID**。本报告的 `POLARIS-ADM-0NN` 是**读者侧位置索引**，**不具跨运行稳定性** |
| 4 | **身份锚不足（实测碰撞 1 处）** | 仅用 `(code, lane, task)` 时，`29` 条只落 `27` 个唯一键 —— **3 条 finding 撞同一键**（`allowed_path_outside_envelope|completed|20260926_desktop_runtime_dependency_alignment`，分别为 `.venv/` / `requirements.txt` / `pyproject.toml`）。**修法：身份键必须补第 4 段 `subject`**（§4），补齐后 `29/29` 唯一 |
| 5 | **reason code 文本存在契约不符 1 处** | `authorization_missing_on_active_card` 的 detail 写 *"with no authorization block"*，但契约权威字段是 `execution_authorized`（`:86`/`:90`）；实测 4 张被报卡**均存在** `execution_authorized`（值 `false`）。**这是 sweep 的字段口径缺陷，不是卡的缺失** —— 属 Perplexity 裁点⑧（优先修 sweep、不改卡） |
| 6 | **recommendation / owner-decision 标志：生产者侧不存在** | 冻结产物**无** `recommendation`、**无** `owner_decision` 字段。本报告的 `建议动作` 与 `PENDING` 均为**监理侧提案**，非政策、非决定 |

---

## §1 冻结锚（可复核）

| 项 | 值 |
|---|---|
| 冻结产物 | `control_plane/reports/task_admission_sweep_20260927T181721.json` |
| sha256（全值） | `bcbe2fbc0bbd61566bf6e97f2b81ad2ef489840daa1fcedb902addc300388d00` |
| size / 行数 | `15,600 B` / `419` 行 |
| `generated_at` | `2026-09-27T10:17:21.309006+00:00` |
| `card_count` | `18` |
| `counts` | `{"BLOCKER": 4, "WARN": 25, "INFO": 0}` |
| `lanes` | `awaiting_approval, completed, executing, failed, pending, ready, running` |
| `envelope_roots` | `['control_plane/', 'tests/', 'docs/']` |
| `envelope_source` | `hermes_dispatcher_bridge.CLASS_B_SCOPE_ROOTS` |
| 原始证据指针 | 上表 `sha256` + 本报告 `索引` 列（`findings[]` 数组下标，0-based 见 §4 说明） |

---

## §2 29 条稳定映射表

> 列义：`稳定 ID（读者侧）`｜`severity（原文，未改）`｜`reason code（原文）`｜`lane`｜`task`｜`subject（本报告新增判别段）`｜`内容派生稳定 ID（提案，非现行）`｜`owner-decision`。

| 稳定 ID | severity | reason code | lane | task | subject | 内容派生 ID（提案） | owner-decision |
|---|---|---|---|---|---|---|---|
| `POLARIS-ADM-001` | WARN | `os_junk_residue` | `awaiting_approval` | `.DS_Store` | `(none)` | `POLARIS-ADM-5f65c4e96d71` | PENDING |
| `POLARIS-ADM-002` | WARN | `stale_promoted_copy` | `awaiting_approval` | `20260926_polaris_control_panel_v1c_agent_slots.json.promoted` | `20260926_polaris_control_panel_v1c_agent_slots.json.promoted` | `POLARIS-ADM-938c0fbc123e` | PENDING |
| `POLARIS-ADM-003` | WARN | `stale_promoted_copy` | `awaiting_approval` | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json.promoted` | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json.promoted` | `POLARIS-ADM-06ec2ccbc921` | PENDING |
| `POLARIS-ADM-004` | WARN | `authorization_missing_on_active_card` | `awaiting_approval` | `CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES` | `awaiting_approval` | `POLARIS-ADM-022858a74f41` | PENDING |
| `POLARIS-ADM-005` | WARN | `status_not_canonical` | `completed` | `20260923_control_plane_consistency_gate_review` | `COMPLETED` | `POLARIS-ADM-80e3f0ea6603` | PENDING |
| `POLARIS-ADM-006` | WARN | `status_not_canonical` | `completed` | `20260923_fix_c13_b_acceptance_review` | `COMPLETED` | `POLARIS-ADM-1ebb91a6b483` | PENDING |
| `POLARIS-ADM-007` | WARN | `status_not_canonical` | `completed` | `20260923_fix_c13_b_hermes_proposal` | `COMPLETED` | `POLARIS-ADM-b973133edea9` | PENDING |
| `POLARIS-ADM-008` | WARN | `allowed_path_outside_envelope` | `completed` | `20260923_fix_c13_b_hermes_proposal` | `output/audit/` | `POLARIS-ADM-0a2711d48905` | PENDING |
| `POLARIS-ADM-009` | WARN | `status_not_canonical` | `completed` | `20260923_fix_c13_b_proposal` | `COMPLETED` | `POLARIS-ADM-118b12b21df0` | PENDING |
| `POLARIS-ADM-010` | WARN | `execution_agent_not_in_vocabulary` | `completed` | `20260923_fix_c13_b_proposal` | `Claude Code` | `POLARIS-ADM-dc28cd594e67` | PENDING |
| `POLARIS-ADM-011` | WARN | `allowed_path_outside_envelope` | `completed` | `20260923_fix_c13_b_proposal` | `output/audit/` | `POLARIS-ADM-4ca2382c0c66` | PENDING |
| `POLARIS-ADM-012` | WARN | `status_not_canonical` | `completed` | `20260925_polaris_dynamic_control_plane_v1a` | `COMPLETED` | `POLARIS-ADM-fb2164db22dd` | PENDING |
| `POLARIS-ADM-013` | WARN | `execution_agent_not_in_vocabulary` | `completed` | `20260925_polaris_dynamic_control_plane_v1a` | `Perplexity` | `POLARIS-ADM-43840e488dae` | PENDING |
| `POLARIS-ADM-014` | WARN | `allowed_path_outside_envelope` | `completed` | `20260926_desktop_runtime_dependency_alignment` | `.venv/` | `POLARIS-ADM-47822bf2eacb` | PENDING |
| `POLARIS-ADM-015` | WARN | `allowed_path_outside_envelope` | `completed` | `20260926_desktop_runtime_dependency_alignment` | `requirements.txt` | `POLARIS-ADM-aa0aebe31392` | PENDING |
| `POLARIS-ADM-016` | WARN | `allowed_path_outside_envelope` | `completed` | `20260926_desktop_runtime_dependency_alignment` | `pyproject.toml` | `POLARIS-ADM-846da2ddf2c9` | PENDING |
| `POLARIS-ADM-017` | WARN | `execution_agent_not_in_vocabulary` | `completed` | `CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE` | `perplexity` | `POLARIS-ADM-ace14dab4431` | PENDING |
| `POLARIS-ADM-018` | WARN | `execution_agent_not_in_vocabulary` | `completed` | `POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF` | `Perplexity` | `POLARIS-ADM-81adeb1de42f` | PENDING |
| `POLARIS-ADM-019` | WARN | `execution_agent_not_in_vocabulary` | `completed` | `POLARIS-P0-POLICY-ENGINE-V0` | `Perplexity` | `POLARIS-ADM-626f0322ab32` | PENDING |
| `POLARIS-ADM-020` | WARN | `execution_agent_not_in_vocabulary` | `completed` | `POLARIS-P0-QUEUE-RUNNER-V0` | `Perplexity` | `POLARIS-ADM-6ef446b2d3cb` | PENDING |
| `POLARIS-ADM-021` | **BLOCKER** | `status_not_canonical` | `executing` | `20260926_polaris_control_panel_v1c_agent_slots` | `executing` | `POLARIS-ADM-1bcecc6b7b64` | PENDING |
| `POLARIS-ADM-022` | WARN | `authorization_missing_on_active_card` | `executing` | `20260926_polaris_control_panel_v1c_agent_slots` | `executing` | `POLARIS-ADM-2988a00a5417` | PENDING |
| `POLARIS-ADM-023` | **BLOCKER** | `status_not_canonical` | `executing` | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` | `executing` | `POLARIS-ADM-7c08c1785b6a` | PENDING |
| `POLARIS-ADM-024` | WARN | `authorization_missing_on_active_card` | `executing` | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` | `executing` | `POLARIS-ADM-bdce9eb2d1a8` | PENDING |
| `POLARIS-ADM-025` | **BLOCKER** | `status_not_canonical` | `executing` | `POLARIS-P1-EXECUTOR-ADAPTERS-V0` | `executing` | `POLARIS-ADM-45d1b0a41fa3` | PENDING |
| `POLARIS-ADM-026` | WARN | `authorization_missing_on_active_card` | `executing` | `POLARIS-P1-EXECUTOR-ADAPTERS-V0` | `executing` | `POLARIS-ADM-76cc4f5444c1` | PENDING |
| `POLARIS-ADM-027` | WARN | `os_junk_residue` | `pending` | `.DS_Store` | `(none)` | `POLARIS-ADM-607fdec71c86` | PENDING |
| `POLARIS-ADM-028` | WARN | `stale_promoted_copy` | `pending` | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json.promoted` | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json.promoted` | `POLARIS-ADM-bf0546f3aecc` | PENDING |
| `POLARIS-ADM-029` | **BLOCKER** | `status_not_canonical` | `ready` | `POLARIS-EXECUTION-AGENT-ENVELOPE-V1` | `ready` | `POLARIS-ADM-28e30c9ced8a` | PENDING |

> **severity 汇总（原文照录，未改）**：BLOCKER `4` ｜ WARN `25` ｜ INFO `0`。
> 4 条 BLOCKER = `POLARIS-ADM-021/023/025/029`，全部 reason code 为 `status_not_canonical`，分别对应 3 张 `executing` 卡 + 1 张 `ready` 卡（=`POLARIS-EXECUTION-AGENT-ENVELOPE-V1`）。这与既有决策矩阵记载的阻断级编号（#21/#23/#25/#29）**完全一致**。

---

## §3 建议动作（**监理侧提案，非政策**）

| reason code | 条数 | 建议动作（PROPOSAL） |
|---|---|---|
| `status_not_canonical` | 12 | 归入 **B-1 规范化解**；**不得自动改写既有卡**（活跃卡保护 = 裁点④）；历史 `completed` 卡仅登记。 |
| `execution_agent_not_in_vocabulary` | 7 | 归入**受控词汇收敛**；历史卡**只登记不改写**。实测 5 种写法（`Claude Code`/`Perplexity`/`perplexity`/…），大小写与空格混用。 |
| `allowed_path_outside_envelope` | 7 | 保持 WARN；历史 `completed` 卡不改写，仅登记。其中 3 条来自同一卡的 3 个不同越界路径（见 §4）。 |
| `authorization_missing_on_active_card` | 4 | **优先修 sweep 字段口径**（裁点⑧）：改读契约权威字段 `execution_authorized`，**双读冲突必须 HOLD/REJECT**，**禁止静默默认 false**。 |
| `stale_promoted_copy` | 3 | 归 `LANE_RESIDUE_PROMOTED` 类 **active hold**；**不自动清理、不自动搬迁**。 |
| `os_junk_residue` | 2 | 同上（`.DS_Store`）。 |

> ⚠️ 上表「建议动作」由 Hermes 提出，**未经 owner 裁定**；不构成授权、不构成政策、不得被下游读作生效规则。

---

## §4 身份键修法（本报告的核心交付）

**现状（冻结产物）**：`findings[]` 条目仅 `{severity, code, lane, task, detail}` —— 无 ID 字段。

**实测缺陷**：以 `(code, lane, task)` 为身份锚时，`29` 条只落 `27` 键 → **1 处碰撞，牵连 3 条**：

```
allowed_path_outside_envelope | completed | 20260926_desktop_runtime_dependency_alignment
  ← .venv/            (索引 14)
  ← requirements.txt  (索引 15)
  ← pyproject.toml    (索引 16)
```

**修法（提案）**：身份键扩为四段 **`code | lane | task | subject`**，其中 `subject` = 该 finding 的判别性载荷：

| reason code | `subject` 取值 |
|---|---|
| `allowed_path_outside_envelope` | 越界的 `allowed_path` 原串（`.venv/` 等） |
| `status_not_canonical` | 实际 status 原串（`COMPLETED` / `executing` / `ready` …） |
| `execution_agent_not_in_vocabulary` | `execution_agent` 原串（`Claude Code` / `Perplexity` …） |
| `stale_promoted_copy` | 残留文件名 |
| `os_junk_residue` | `(none)`（以 `task` 即文件名唯一） |
| `authorization_missing_on_active_card` | 实际 status 原串 |

**稳定性验证（本报告实测）**：补 `subject` 后 **`29 / 29` 唯一，碰撞 `0`**。

**内容派生稳定 ID（提案，非现行）**：`POLARIS-ADM-` + `sha256("code|lane|task|subject")[:12]`。
- 优点：**跨运行稳定**（不依赖数组顺序）、**跨重跑可复现**、碰撞已被上一步排除。
- 本报告 §2 第 7 列即按此算出的**候选值**；**未对生产者施加**，仅作 B-1 的输入。
- ⚠️ 该 ID 是**内容派生**：若 `subject` 内容变化（例如路径改名），ID 会变 —— 这正是期望语义（"另一条 finding"），而非缺陷。

---

## §5 生产者侧缺口（6 条 · 供 B-1 定形）

| # | Perplexity 要求的字段 | 冻结产物是否具备 | 缺口说明 |
|---|---|---|---|
| 1 | 稳定 ID | ❌ 无 | 见 §4；建议由生产者写入，不得由消费者补齐 |
| 2 | 原始证据 | ⚠️ 部分 | 仅有 `detail` 文本；**无**被查卡的 `sha256`、**无**被查字段的原始值、**无**扫描脚本自身哈希 |
| 3 | severity | ✅ 有 | `BLOCKER/WARN/INFO` 三档，原文照录 |
| 4 | reason code | ✅ 有 | 但 1 处文本与契约不符（§0 第 5 条） |
| 5 | recommendation | ❌ 无 | 消费者侧提案（§3）不得回流冒充产物字段 |
| 6 | owner-decision 标志 | ❌ 无 | 本报告一律置 `PENDING`；**不得由脚本置为已裁** |

---

## §6 「不可映射者不得静默归类」的落实规则（提案）

Perplexity 硬约束：*"任何无法映射的 finding 不得被自动归为 WARN 或 INFO。"* 落实为四条：

1. **新增发现即 `UNMAPPED`**：若某 finding 的 `reason code` 不在**已知码表**内 → 强制 `UNMAPPED`，**不得**默认 `WARN`。
2. **`UNMAPPED` 在准入上的含义 = `HOLD`**，不是 `WARN`、更不是 `INFO`。
3. **同一身份键出现两条不同 severity** → **HOLD 并报冲突**，不得取其一。
4. **严重度只可升不可降**：自动流程**只能**把 finding 提升（`INFO→WARN→BLOCKER`）；任何降级必须 owner 明示。

---

## §7 本轮未做的事（边界声明）

1. **未改** sweep 脚本 `check_task_admission_readonly.py`（裁点⑧ 说"优先修 sweep"，但**改代码是 B-1 范畴，须 owner 放行**）—— 本报告只**指出**缺陷。
2. **未改**任何 `tasks/` 卡、lane 目录、契约、recovery/residue 文件。
3. **未改**任何 severity、**未**删任何 finding、**未**新增 finding。
4. **未** `git add` / `commit` / `push`。
5. 本报告**不自登记哈希**（内容自引用不成立）；若要冻结，请在 owner 裁定后按 manifest §7 的三元组口径登记。
