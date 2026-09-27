# POLARIS A-1 / A-2 契约变更精确 diff 提案

> **状态：`PROPOSAL` —— 未应用。**
> 本文件只描述「若获批准，将逐行改成什么」，**不构成契约变更、不构成授权、不含施工**。
> 目标文件现状：`control_plane/contracts/task_lifecycle_contract.json`
> `sha256 = 0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` / 3,848 B / 136 行
> 生成：2026-09-27 | 生成者：Hermes（监理）| 依据：Perplexity 阶段 A 规划 + 本提案 §1 只读取证

---

## §0 边界（先声明，后展开）

| 项 | 声明 |
|---|---|
| **本提案做什么** | 给出 A-1 / A-2 的**行级精确变更**，供主人裁定 |
| **本提案不做什么** | 不改契约、不改任何卡、不改任何脚本、不 commit、不落 `tasks/` |
| **停止条件** | 若执行本提案会触碰活跃卡（3 张 `executing` + 1 张 `ready`）的状态/lane/`execution_agent`/授权 → **停并输出 `awaiting_approval`** |
| **裁定权** | 全部在主人。本提案的「监理推荐」是意见，**不是决定** |

---

## §1 本轮取证：3 个改变判断的事实

### 1.1 `running` 在全部 18 张卡上**零使用**，且 `tasks/running/` 是**空目录**

```
tasks/running/  total=1   json=0   other=1
    NON-JSON: .gitkeep  (0 B)
```

契约 `canonical_statuses` 列的 `running` 是唯一的"活跃"状态，而：

| 事实 | 值 |
|---|---|
| 使用 `status="running"` 的卡 | **0 张** |
| `tasks/running/` 内的卡 | **0 张**（仅 `.gitkeep`） |
| 使用 `status="executing"` 的卡 | **3 张**（全部有 dispatcher receipt + `kaka.*` 授权链） |
| `tasks/executing/` 内的非卡残留 | **0**（3 条目 = 3 卡，唯一干净的 lane） |

⇒ **契约里的活跃状态是死的，实现里的活跃状态是真的。**
⇒ **裁点③（旧 `running` 记录如何兼容）是空问题** —— 没有记录要兼容。风险从 ★★ 降为 ★（无对象）。

### 1.2 契约自己就用 `execution_authorized`，裁点⑧ 的答案已在文件里

契约**两处**把该键写为 `execution_authorized`：

- L86 `"execution_authorized": "human or governance approval authority"`（`write_authority`）
- L90 `"execution_authorized": "approval gate fact indicating whether execution is currently allowed"`（`approval_boundary`）

而 sweep 报的 WARN #22/#24/#26 是「活跃卡无 `authorization` 块」。

⇒ **不是"两套键名口径待统一"，是 sweep 脚本读错了键名。**
⇒ 裁点⑧ 的定性应从「**治理待裁**」改为「**脚本缺陷修复**」（改消费者，不改事实载体）。
⇒ 三张活跃卡用 `execution_authorized` 是**对契约一致**的，不是偏差。

### 1.3 `durable_status` 目前**没有任何代码消费者**

全仓检索 `durable_status`：仅出现在契约自身（5 处）与 4 份报告里，**无任何 `.py` 读取它**。

⇒ A-2 若单独落地，是**定义性文本**，不改变任何行为。
⇒ A-2 的"准入后果"必须等 **B-1**（findings → 派发门禁）建立消费者后才生效。**本提案如实标注，不制造"已生效"的错觉。**

### 1.4 契约 `canonical_statuses` 的全部消费者（影响面收敛）

| 消费者 | 位置 | 用法 |
|---|---|---|
| `control_plane/check_task_archive_consistency.py` | `:44` | `canonical_dirs = data.get("canonical_statuses") or list(DEFAULT_CANONICAL_DIRS)` —— **把状态列表当目录名用** |
| `control_plane/check_task_admission_readonly.py` | `:63-65` / `:118` / `:159` / `:194` | 读 `canonical_statuses` 做 `status_not_canonical` 判定 |

**全仓仅此 2 个消费者。** 无第三个硬编码副本。

---

## §2 A-1 精确 diff

> 目标：让契约承认**实现中真实存在的**活跃状态，并把不存在的状态退役。

### 2.1 逐处清单（契约中 `"running"` 共 **10 行 / 12 个 token**）

| # | 行 | 现状 | 改为 |
|---|---|---|---|
| 1 | L11 | `canonical_statuses` 成员 | `"executing"` |
| 2 | L23 | `status_bucket_mapping` 的**键** | `"executing"` |
| 3 | L23 | `status_bucket_mapping` 的**值** | `"executing"` |
| 4 | L37 | `derived_scheduler_views` 的键 | `"executing"` |
| 5 | L39 | `maps_to` 的值 | `"executing"` |
| 6 | L52 | `allowed_transitions.pending` 数组成员 | `"executing"` |
| 7 | L57 | `allowed_transitions` 的键 | `"executing"` |
| 8 | L65 | `allowed_transitions.awaiting_approval` 数组成员 | `"executing"` |
| 9 | L70 | `allowed_transitions.failed` 数组成员 | `"executing"` |
| 10 | L77 | `disallowed_terminal_reopens.completed` 数组成员 | `"executing"` |
| 11 | L101 | `checker_alignment.canonical_dirs` 成员 | `"executing"` |

### 2.2 变更后全文（受影响区块）

```json
  "canonical_statuses": [
    "pending",
    "executing",
    "completed",
    "awaiting_approval",
    "failed"
  ],
  "legacy_status_aliases": {
    "running": "executing"
  },
```

```json
  "status_bucket_mapping": {
    "pending": "pending",
    "executing": "executing",
    "completed": "completed",
    "awaiting_approval": "awaiting_approval",
    "failed": "failed"
  },
```

```json
  "derived_scheduler_views": {
    "inbox": {
      "durable_status": false,
      "maps_to": "pre-normalization intake"
    },
    "ready": {
      "durable_status": false,
      "maps_to": "dispatchable subset of pending"
    },
    "executing": {
      "durable_status": true,
      "maps_to": "executing"
    },
    "completed": {
      "durable_status": true,
      "maps_to": "completed"
    },
    "failed": {
      "durable_status": true,
      "maps_to": "failed"
    }
  },
```

```json
  "allowed_transitions": {
    "pending": [
      "executing",
      "awaiting_approval",
      "failed",
      "completed"
    ],
    "executing": [
      "completed",
      "failed",
      "awaiting_approval",
      "pending"
    ],
    "awaiting_approval": [
      "pending",
      "executing",
      "failed"
    ],
    "failed": [
      "pending",
      "executing"
    ],
    "completed": []
  },
```

```json
  "disallowed_terminal_reopens": {
    "completed": [
      "pending",
      "executing",
      "failed"
    ]
  },
```

```json
  "checker_alignment": {
    "canonical_dirs": [
      "pending",
      "executing",
      "completed",
      "awaiting_approval",
      "failed"
    ],
    "legacy_bucket_dirs": [
      "running"
    ],
    "derived_bucket_dirs": [
      "inbox",
      "ready"
    ],
    ...
  },
```

**`normalization_rules` 增补 2 条**：

```json
    "bucket directory name is a placement hint, not a status; task.status is the sole canonical lifecycle fact",
    "ready is a derived scheduler bucket, not a canonical status; a card physically placed in tasks/ready/ is a registered known deviation pending A-3 migration",
    "running is retired; it is retained only as a read-only alias and must not be written by any tool"
```

### 2.3 A-1 未处理的两项（**明确划出，不留暗账**）

| 项 | 为何不在 A-1 | 应归属 |
|---|---|---|
| **`ready` 是否升为 canonical** | 契约已明文 `ready.durable_status = false` + normalization rule「`ready` is a derived scheduler eligibility view over pending tasks」——**契约对"可否持久化"已有立场**。改它就是改治理基础，不是补词汇。 | 裁点②（建议：**保留非 canonical + 登记为已知例外**） |
| **5 张卡 `status="COMPLETED"` 大小写违规** | 与状态值域无关，是**数据卫生**问题；且它们全在归档 lane（`NO_DISPATCH_PATH`），不在活跃路径 | 独立小项，建议归 WorkBuddy/归档清理 |

### 2.4 `tasks/running/` 退役：两个选项

| 选项 | 动作 | 可逆性 | 监理倾向 |
|---|---|---|---|
| **(a) 物理移除** | 删除 `tasks/running/.gitkeep`（该目录将消失） | 需 git 恢复；**碰文件系统** | ❌ |
| **(b) 声明式保留** | 契约 `legacy_bucket_dirs: ["running"]`；目录与 `.gitkeep` **原样不动** | 纯文本，完全可逆 | ✅ **推荐** |

⇒ 推荐 (b)：`check_task_archive_consistency.py:44` 若见到 `legacy_bucket_dirs` 则不再把 `tasks/running/` 报为未知漂移，同时**不碰任何文件**。

---

## §3 A-2 精确 diff

> 目标：把 `durable_status` 从「一个布尔值」变成「有定义、有来源、有准入后果」的判据。
> ⚠️ 依 §1.3：**当前无消费者**，本节改变的是**定义**，不是行为。

**新增顶层块**（建议置于 `derived_scheduler_views` 之后）：

```json
  "durable_status_semantics": {
    "definition": "whether a value may be persisted as task.status and treated as a lifecycle fact across process restarts",
    "source_of_truth": "this file: derived_scheduler_views[*].durable_status",
    "normalization_tool_may_rewrite": false,
    "enters_dispatch_path": false,
    "admission_consequence": {
      "durable_status_true": "eligible for DISPATCH evaluation",
      "durable_status_false": "admission MUST output HOLD, reason = non_durable_task_state"
    },
    "bound_consumer": null,
    "binding_task": "B-1",
    "status_note": "as of 2026-09-27 no code reads durable_status; this block is definitional until B-1 binds a consumer"
  },
```

**各视图的 `durable_status_meaning` 补注**（可选，若主人希望每项自解释）：

| 视图 | `durable_status` | 含义（补注） |
|---|---|---|
| `inbox` | false | 规范化前的收取区，值不落 `task.status` |
| `ready` | false | 派发资格派生视图（`pending` 的子集），**不可持久化** |
| `executing` | true | 唯一可持久化的活跃状态 |
| `completed` | true | 可持久化终态 |
| `failed` | true | 可持久化终态 |

---

## §4 影响面

| 受影响对象 | 全值 sha256 | 是否需同步改 |
|---|---|---|
| `control_plane/contracts/task_lifecycle_contract.json` | `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` | **是（A-1/A-2 的唯一改动目标）** |
| `control_plane/check_task_archive_consistency.py` | `e688c7b3d64301960b47f9d31f3f76f588df30710e832e1b40b957391e2cfa90` | **需适配 `legacy_bucket_dirs` / `derived_bucket_dirs`**（否则 `tasks/running/`、`tasks/ready/` 可能报未知目录） |
| `control_plane/check_task_admission_readonly.py` | `bede423485a26708e08896e852932dab7fa9067e95670c03bb9d98b263ddceaa` | 自动受益（`executing` 进值域 ⇒ `STATE_VOCAB_MISSING` 消失） |
| 3 张 `executing` 卡 | `d67c930c475b1f3c032134b7c97dbb1809486143ee6b6ba59993ec86f4781ba3`（7,994 B）<br>`d1b4e310371eb9891ec22a92547026698f02e27b9bedbff4d8303c8e46d62dc6`（5,396 B）<br>`0083628c910bfb1b950c3d73c9a8274d383378c94b7783cb5e56fa53598f04f9`（4,411 B） | **否 —— 零改写**（A-1 承认现状，不迁移） |
| `ready` 卡 `POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` | `dee7ca7b8c5f0ec65e481b0b8e91e05de3a9c90ac803fe666a35554d10e0272e`（30,756 B） | **否 —— 零改写** |

**受影响卡张数：0。受影响脚本：1（`check_task_archive_consistency.py`）。**

---

## §5 验收判据

| # | 判据 | 期望 |
|---|---|---|
| 1 | 契约 JSON 自洽 | `canonical_statuses` ∩ `terminal_statuses` ∩ `derived_scheduler_views` 无矛盾；`running` 不再出现在任何可写位置 |
| 2 | `check_task_archive_consistency.py` 跑通 | 退出码 0；`tasks/running/` / `tasks/ready/` 不再报未知目录漂移 |
| 3 | **sweep 复跑** | BLOCKER `#21/#23/#25`（`executing`）**消失**；`#29`（`ready`）**仍在**直至裁点②落地 |
| 4 | 3 张活跃卡 | `status_history` 条数**逐个不变**；sha256 **不变**（零改写） |
| 5 | `ready` 卡 | sha256 **不变**（`dee7ca7b…`） |
| 6 | `tests/` | 零新增失败（基线：`320 passed / 0 failed`，命令见 D-1 守卫） |
| 7 | 5 张 `COMPLETED` | **仍为 WARN** —— A-1 不处理大小写（§2.3） |

---

## §6 回滚

**单一文件回滚**：恢复 `task_lifecycle_contract.json` 到
`0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e`。

- 无其它文件依赖本次变更（若 §4 的 `check_task_archive_consistency.py` 适配一并落地，则该文件需一并回滚）
- **零张卡被改写** ⇒ 无卡级回滚需求
- 回滚窗口：无限（契约是纯文本，无外部副作用）

---

## §7 与 8 项裁点的映射

| 裁点 | 本提案的对应处置 | 监理推荐 |
|---|---|---|
| ① `executing` 成唯一 canonical | **§2 全节** | 同意（3 张真实活跃卡 + dispatcher receipt 支撑） |
| ② `ready` + `durable_status=false` 如何处置 | §2.3 **明确划出**，建议保留非 canonical + 登记例外 | 同意「保留状态 + admission `HOLD`」，**不改卡本体** |
| ③ 旧 `running` 只读兼容 or 迁移 | §1.1 证明**零对象**；§2.4 给退役两选项 | 建议 **(b) 声明式保留**，不碰文件系统 |
| ⑧ `authorization` vs `execution_authorized` | §1.2 证明**契约已定义**，实为脚本缺陷 | 建议定性为**修脚本**（改消费者），在 A-3 之前完成 |
| ④⑤⑥ | 不在本提案（属 B 阶段/裁决程序） | 见清单 §3 |
| ⑦ C 阶段 self-recording | **不在本提案**，须单独立项 | 建议单独裁 |

---

## §8 本提案未做的事（防止误读）

- ❌ 未修改 `task_lifecycle_contract.json`（现哈希 `0b873e86…` 逐字节未动）
- ❌ 未修改任何一张卡（18 张全部原样）
- ❌ 未修改任何脚本
- ❌ 未 commit
- ❌ 未落 `tasks/`
- ❌ 未把「监理推荐」写成「已决定」

---

**待主人裁定项**：A-1 是否照 §2 落地 / A-2 是否照 §3 落地 / §2.4 取 (a) 还是 (b) / 裁点⑧ 是否按「脚本缺陷修复」处理。
