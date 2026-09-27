# POLARIS Admission Findings 决策矩阵（§2–§5 草案 / §6 定稿判据提案 · **均待主人批准**）

- 生成者：`Hermes`（监理 + 闸门）
- 生成时间：`2026-09-27T19:20+08:00`
- 输入：`control_plane/reports/task_admission_sweep_20260927T181721.json`
  （sha256 `bcbe2fbc0bbd61566bf6e97f2b81ad2ef489840daa1fcedb902addc300388d00`，15,600 B，18 卡 / 29 findings）
- 目的：把 P6 的 29 条 finding 映射为**稳定 reason code + 派发决策**，供阶段 B（派发前门禁）落地

> **本矩阵是草案，不是门禁实现。** 未修改任何卡、契约或脚本。
> **严格遵守三条禁令**：① 不推断补授权；② 不擅降 WARN → INFO；③ 不擅豁免 BLOCKER。
> 所有 `severity` 与 sweep 报告**逐条一致**，未做任何升降。

---

## §0 决策词汇（草案，待裁）

| 决策 | 含义 |
|---|---|
| `REJECT` | 拒绝派发。出现在派发路径上必须中止，并由 owner 处置 |
| `HOLD` | 暂停派发，等待 owner 明示。**不等于拒绝**，但不允许自动放行 |
| `DISPATCH` | 允许进入派发路径 |
| `NO_DISPATCH_PATH` | 该卡**不在任何派发路径上**（终态归档），本次仅登记；**注：这不改变其 `severity=WARN`，也非降级** |

## §1 reason code 映射（草案）

| finding `code`（现状） | 建议 reason code（稳定） | 判据来源 |
|---|---|---|
| `status_not_canonical`（`executing` / `ready`） | `STATE_VOCAB_MISSING` | 契约 `canonical_statuses` |
| `status_not_canonical`（`COMPLETED` 大小写） | `STATE_CASE_MISMATCH` | 契约 `canonical_statuses` |
| `execution_agent_not_in_vocabulary` | `AGENT_VOCAB_MISSING` | `hermes_dispatcher_bridge.ALLOWED_EXECUTION_AGENTS` |
| `allowed_path_outside_envelope` | `PATH_OUTSIDE_ENVELOPE` | `CLASS_B_SCOPE_ROOTS`（唯一信封） |
| `authorization_missing_on_active_card` | `AUTH_BLOCK_ABSENT` | 卡 `authorization` 键 |
| `stale_promoted_copy` | `LANE_RESIDUE_PROMOTED` | lane 内 `.promoted` 残留 |
| `os_junk_residue` | `LANE_RESIDUE_OS` | lane 内 `.DS_Store` |

---

## §2 BLOCKER（4 条 · 全部要求主人裁定，Hermes 不豁免）

| # | lane | task | 观测事实 | 证据路径 | reason code（建议） | 建议决策 | 需主人裁 | 修复 owner |
|---|---|---|---|---|---|---|---|---|
| **21** | executing | `20260926_polaris_control_panel_v1c_agent_slots` | `status="executing"` 不在 `canonical_statuses` | `control_plane/tasks/executing/20260926_polaris_control_panel_v1c_agent_slots.json` | `STATE_VOCAB_MISSING` | `HOLD`（**不得规范化改写**） | **Y** | 契约 owner（主链） |
| **23** | executing | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` | 同上 | `…/executing/CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json` | `STATE_VOCAB_MISSING` | `HOLD`（不得规范化改写） | **Y** | 契约 owner |
| **25** | executing | `POLARIS-P1-EXECUTOR-ADAPTERS-V0` | 同上 | `…/executing/POLARIS-P1-EXECUTOR-ADAPTERS-V0.json` | `STATE_VOCAB_MISSING` | `HOLD`（不得规范化改写） | **Y** | 契约 owner |
| **29** | ready | `POLARIS-EXECUTION-AGENT-ENVELOPE-V1` | `status="ready"` 不在 `canonical_statuses`；契约 `ready.durable_status=false` | `control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` | `STATE_VOCAB_MISSING` | `HOLD`，reason 附加 `non_durable_task_state` | **Y** | 契约 owner |

**共性**：4 条 BLOCKER 是**同一个状态模型缺口的 4 处显影**（契约缺 `executing` 与 `ready`），不是 4 个独立故障。
**Perplexity 的建议（已登记，待裁）**：#21/#23/#25 → 契约承认 `executing` 为唯一 canonical 活跃状态；#29 → 保留 `ready`，admission 输出 `HOLD`（`non_durable_task_state`）。

---

## §3 WARN（25 条 · 按 code 分组）

### §3.1 `STATE_CASE_MISMATCH`（5 条 · 全部在 completed 归档）

| # | task | 观测事实 | 建议决策 | 需裁 |
|---|---|---|---|---|
| 5 | `20260923_control_plane_consistency_gate_review` | `status="COMPLETED"`（大小写不合规） | `NO_DISPATCH_PATH` | N（可随契约词汇一并处置） |
| 6 | `20260923_fix_c13_b_acceptance_review` | 同上 | `NO_DISPATCH_PATH` | N |
| 7 | `20260923_fix_c13_b_hermes_proposal` | 同上 | `NO_DISPATCH_PATH` | N |
| 9 | `20260923_fix_c13_b_proposal` | 同上 | `NO_DISPATCH_PATH` | N |
| 12 | `20260925_polaris_dynamic_control_plane_v1a` | 同上 | `NO_DISPATCH_PATH` | N |

> 注：这 5 条曾因比较不敏感而被**重复算作漂移**；`check_task_admission_readonly.py` 的 `lane_status_drift` 已改为**大小写不敏感比较**，本报告已是修准后的口径。

### §3.2 `AGENT_VOCAB_MISSING`（6 条 · 全部在 completed 归档）

| # | task | 观测值 | 建议决策 | 需裁 |
|---|---|---|---|---|
| 10 | `20260923_fix_c13_b_proposal` | `Claude Code` | `NO_DISPATCH_PATH` | **Y**（词汇表是否纳入） |
| 13 | `20260925_polaris_dynamic_control_plane_v1a` | `Perplexity` | `NO_DISPATCH_PATH` | **Y** |
| 17 | `CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE` | `perplexity`（小写） | `NO_DISPATCH_PATH` | **Y** |
| 18 | `POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF` | `Perplexity` | `NO_DISPATCH_PATH` | **Y** |
| 19 | `POLARIS-P0-POLICY-ENGINE-V0` | `Perplexity` | `NO_DISPATCH_PATH` | **Y** |
| 20 | `POLARIS-P0-QUEUE-RUNNER-V0` | `Perplexity` | `NO_DISPATCH_PATH` | **Y** |

> ⚠️ **治理敏感**：纳入 `Perplexity` 作 `execution_agent` 属**扩权**范畴，且与「Perplexity 永远 `PROPOSAL_ONLY`、不具受控执行身份」的机器层判据冲突 → **必须主人明示**，Hermes 不得自行归一。
> 另一路线：把这 6 张**历史**卡的 `execution_agent` 视为「记录字段」而非「执行身份声明」，**只读兼容**，不动词汇表。

### §3.3 `PATH_OUTSIDE_ENVELOPE`（5 条 · 全部在 completed 归档）

| # | task | 越界路径 | 建议决策 | 需裁 |
|---|---|---|---|---|
| 8 | `20260923_fix_c13_b_hermes_proposal` | `output/audit/` | `NO_DISPATCH_PATH` | **Y**（是否补授权 / 还是核减路径） |
| 11 | `20260923_fix_c13_b_proposal` | `output/audit/` | `NO_DISPATCH_PATH` | **Y** |
| 14 | `20260926_desktop_runtime_dependency_alignment` | `.venv/` | `NO_DISPATCH_PATH` | **Y** |
| 15 | `20260926_desktop_runtime_dependency_alignment` | `requirements.txt` | `NO_DISPATCH_PATH` | **Y** |
| 16 | `20260926_desktop_runtime_dependency_alignment` | `pyproject.toml` | `NO_DISPATCH_PATH` | **Y** |

> **按指令不推断补授权**：这 5 条只登记现状。尤其 #14–#16（`.venv/`、`requirements.txt`、`pyproject.toml`）如**在派发路径上被复用**，即为信封突破；当前均为历史卡，故 `NO_DISPATCH_PATH`。

### §3.4 `AUTH_BLOCK_ABSENT`（4 条 · 拆两类）

**(a) 活跃卡（3 条，与 BLOCKER 同卡）**

| # | lane | task | 观测事实 | 建议决策 | 需裁 |
|---|---|---|---|---|---|
| 22 | executing | `20260926_polaris_control_panel_v1c_agent_slots` | 脚本报「无 `authorization` 块」 | `HOLD` | **Y** |
| 24 | executing | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` | 同上 | `HOLD` | **Y** |
| 26 | executing | `POLARIS-P1-EXECUTOR-ADAPTERS-V0` | 同上 | `HOLD` | **Y** |

> ⚠️ **口径差异（重要，勿自行归一）**：这三张卡实际使用键 **`execution_authorized`**，并带 `kaka.*` 授权链（见证据包 §3.2）；检测脚本读的是键名 `authorization`。这属于**键名口径差异**，不是"无授权"。
> 待裁：以 `authorization` 还是 `execution_authorized` 为**唯一授权键**。

**(b) 待审卡（1 条）**

| # | lane | task | 观测事实 | 建议决策 | 需裁 |
|---|---|---|---|---|---|
| 4 | awaiting_approval | `CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES` | `awaiting_approval` 且无授权块 | `HOLD`（重入检查会拒） | **Y** |

### §3.5 `LANE_RESIDUE_PROMOTED`（3 条）

| # | lane | 残留 | 建议决策 | 需裁 |
|---|---|---|---|---|
| 2 | awaiting_approval | `20260926_polaris_control_panel_v1c_agent_slots.json.promoted` | `HOLD`（残留物遮蔽同 id 活跃卡，须先厘清） | **Y** |
| 3 | awaiting_approval | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json.promoted` | `HOLD`（同上） | **Y** |
| 28 | pending | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json.promoted` | `HOLD` | **Y** |

> 注意：#2/#3/#28 遮蔽的 task id 与 §2 的 #23（BLOCKER，`executing`）**同名** → 同一 task id 同时存在于 3 个 lane，**是状态冲突**，须一并裁定（`revision` 全为 `None`，无法靠版本区分）。

### §3.6 `LANE_RESIDUE_OS`（2 条）

| # | lane | 残留 | 建议决策 | 需裁 |
|---|---|---|---|---|
| 1 | awaiting_approval | `.DS_Store` | `NO_DISPATCH_PATH`（Finder 元数据，非卡内容） | N |
| 27 | pending | `.DS_Store` | `NO_DISPATCH_PATH` | N |

---

## §4 汇总与阶段 B 落地建议（草案）

| 维度 | 数 |
|---|---|
| 阻断级（`REJECT`/`HOLD` on active path） | **8**（#21,#23,#25,#29 + #22,#24,#26 + #4） |
| 归档级（`NO_DISPATCH_PATH`，仅登记） | **17** |
| 残留物（`HOLD` 待厘清 / 无害） | **5**（#2,#3,#28 待厘清；#1,#27 无害） |
| 需主人裁定 | **1 组共 7 个裁点**（见 §2 共性、§3.2 词汇、§3.3 路径、§3.4 键名、§3.5 同名冲突） |

**建议门禁形态**（阶段 B，待批后由 Cursor 施工）：

1. 派发入口**必须先调用** sweep，**禁止直接枚举 `tasks/ready/`**；
2. `BLOCKER` → 一律 `REJECT`（**不设自动豁免**；豁免须 owner 新 `revision` + 书面授权）；
3. `HOLD` → 不自动放行，输出 reason code 交 owner；
4. `NO_DISPATCH_PATH` → 仅记账，不进入派发判定；
5. 反重放幂等键 = `task_id + revision/content hash + dispatch identity`。

---

## §5 本文件不构成的行为

- 未升级 / 未降级任何 finding（`severity` 与 sweep 报告逐条一致）；
- 未豁免任何 BLOCKER；
- 未推断补授权、未改动任何卡或契约；
- 未实现门禁代码（本文件仅为映射草案）。

---

## §6 定稿判据（按裁点 ④⑤⑥ 落成 · **待主人批准后生效**）

> 本节把 §2–§4 的「建议」升为**机器可执行判据**，供阶段 B 门禁直接实现。
> **仍未批准、仍未实现、仍未改任何文件。**「定稿」= 判据形状已收敛到可实现，不等于「已生效」。

### §6.1 决策函数（定稿候选）

```
dispatch_decision(finding) :=
    if finding.severity == BLOCKER                  → REJECT      # 不设自动豁免
    elif finding.on_active_dispatch_path:
        if finding.code ∈ ACTIVE_HOLD_CODES         → HOLD
        else                                        → DISPATCH
    else                                            → NO_DISPATCH_PATH
```

### §6.2 `ACTIVE_HOLD_CODES`（定稿候选 · 对应裁点⑤）

**只有活跃派发路径上的 finding 升 `HOLD`**：

| reason code | 命中 | 理由 |
|---|---|---|
| `AUTH_BLOCK_ABSENT` | #22 / #24 / #26（3 张 `executing`） | 授权键口径未定前，不得自动放行 |
| `LANE_RESIDUE_PROMOTED` | #2 / #3 / #28 | 残留物遮蔽同 id 活跃卡 ⇒ 身份冲突未厘清前不得放行 |

**明确不升 `HOLD`**（保持 `NO_DISPATCH_PATH`，**不升不降**）：

| 组 | 条数 | 位置 |
|---|---|---|
| §3.1 `STATE_CASE_MISMATCH` | 5 | 归档 lane |
| §3.2 `AGENT_VOCAB_MISSING` | 6 | 归档 lane |
| §3.3 `PATH_OUTSIDE_ENVELOPE` | 5 | 归档 lane |
| §3.6 `LANE_RESIDUE_OS` | 2 | Finder 元数据 |

⇒ 归档级共 **17** 条保持 `NO_DISPATCH_PATH`（总数校验：4 BLOCKER + 8 活跃 HOLD/REJECT + 17 归档 = 29 ✓）

### §6.3 豁免程序（定稿候选 · 对应裁点④）

**BLOCKER 一律 `REJECT`，不设自动豁免。** 人工豁免须**三件齐**，缺一仍 `REJECT`：

| # | 要件 | 形式要求 |
|---|---|---|
| 1 | **新 `revision`** | 非 `None`；格式待 A-1 定义（当前 18 卡全为 `None`） |
| 2 | **书面授权** | 授权人 + 时间戳 + **具体范围**（不可笼统写"准予"） |
| 3 | **登记** | 写入 `control_plane/registry/POLARIS_BLOCKER_REGISTER.md` 豁免表 |

⚠️ 本条**明确不设"口头例外"路径** —— 否则实操中会退化为无程序。

### §6.4 重入判据（定稿候选 · 对应裁点⑥）

`durable_status=false` 的卡（当前 1 张：`ready`）申请**重入候选**须：

1. owner **单卡**书面确认（**不得批量**）；
2. 新 `revision`；
3. 经 §6.1 决策函数判定 ≠ `REJECT`。

**前置阻塞**：`revision` 语义未定义（B-3 的硬依赖）⇒ **本条在 A-1 落地前不可实现**。

### §6.5 裁点⑧ 的定稿定性修正（**本轮新证据**）

| 项 | 内容 |
|---|---|
| **原定性** | 「`authorization` vs `execution_authorized` 键名口径差异」→ 列为治理裁点⑧ |
| **新证据** | 契约 `task_lifecycle_contract.json` **L86 与 L90 两处**均写 `execution_authorized`（分别在 `write_authority` 与 `approval_boundary`） ⇒ **键名由契约定义，不存在两套口径** |
| **修正定性** | sweep 脚本读 `authorization` 属**消费者缺陷**，不是治理分歧 |
| **修正处置** | 改**脚本**（改读 `execution_authorized`，可双读兼容），**不改卡**（卡侧与契约一致） |
| **仍待主人确认** | 是否接受此定性；接受后归入施工项（Hermes 不改脚本） |

### §6.6 本节不构成的行为

- 未实现门禁代码；
- 未改动任何卡 / 契约 / 脚本；
- 未把「定稿候选」写成「已生效」；
- 未豁免任何 BLOCKER。

---

**本节待主人裁定项**：§6.1 决策函数是否照此定 / §6.2 的 `HOLD` 集合是否照此定 / §6.3 豁免三件齐是否照此定 / §6.5 裁点⑧ 是否按「脚本缺陷」处理。
