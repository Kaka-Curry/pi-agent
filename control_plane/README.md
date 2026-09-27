# Control Plane

本目录用于多代理任务的机器可读交接与审计，不承载持仓、交易、评分或发布业务数据。

## 目录

- `tasks/pending/`：等待调度的任务卡。**调度器唯一扫描的目录**。
- `tasks/running/`：已被调度器认领、正在执行的任务卡。
- `tasks/awaiting_approval/`：停在 Kaka 审批闸门的任务卡（非终态）。
- `tasks/completed/`：已验收任务卡。**只有 agent 回执显式声明 `status: completed` 才可能进入**。
- `tasks/failed/`：机械失败，或 agent 回执显式声明 `status: failed` 的任务卡。
- `receipts/`：`<task_id>_agent_receipt.md`（执行代理写）、`<task_id>_dispatcher_receipt.md` 与 `<task_id>_dispatcher.log`（调度器写）。

所有任务必须遵守根目录的 `SYSTEM_ROLE_CONTRACT.md` 与 `AGENTS.md`。

## 五种状态

| 状态 | 目录 | 载体 | 写者 | 终态 |
|---|---|---|---|---|
| `pending` | `tasks/pending/` | 任务卡 JSON `status` | 卡创建者（orchestrator） | 否 |
| `running` | `tasks/running/` | 任务卡 JSON `status` | 调度器（认领时搬移与回填同一操作） | 否 |
| `awaiting_approval` | `tasks/awaiting_approval/` | 任务卡 JSON `status` | 调度器（回执语义或校验失败）或 Kaka/orchestrator（裁决后） | 否 |
| `completed` | `tasks/completed/` | 任务卡 JSON `status` | 调度器，且**仅当** agent 回执显式 `status: completed` 且 agent 进程退出码为 0 | 是 |
| `failed` | `tasks/failed/` | 任务卡 JSON `status` | 调度器（机械失败，或回执显式 `status: failed`） | 是 |

执行代理只写 `receipts/<task_id>_agent_receipt.md`，**不得**写状态字段、不得搬移任务卡。
调度器只写状态字段、目录位置与 `receipts/<task_id>_dispatcher_*`。

## 状态权威顺序（高 → 低）

1. **agent 回执的显式 `status`**：语义权威、一等输入，决定归档方向。
2. **机械事实**：agent 退出码、回执文件是否存在、是否超时。仅在语义缺失或与语义冲突时用于判定 `failed`。
3. **调度器回执 `status`**：只权威于机械事实（何时派发、退出码、是否发现回执文件），**不得**被读作验收结论。
4. **任务卡 JSON `status`**：归档时由调度器回填，与目录位置派生自同一事件；派发前的值只代表创建者意图。
5. **目录位置**：状态索引，不承载语义；单看目录不能证明验收通过。

冲突处置：语义（1）与机械（2）冲突时**不自动归档为 completed**（例如回执称 completed 而进程 rc≠0）；无法收口一律进 `tasks/awaiting_approval/`，并保留全部证据。

## agent 回执 status 的解析规则（`parse_receipt_status`）

- 只承认键名**恰好**为 `status` 的声明：`status: X`、`- **status**：X`、`| status | X |`（大小写不敏感）。
- `status_reason:`、`card status:`、`| 字段 | status |` 等键名不匹配的行不计入。
- 代码围栏（``` 或 ~~~）内的内容一律忽略 —— 回执常引用任务卡 JSON 或模板里的 `status`。
- 单个声明行内出现多个状态词（如 `status: completed, awaiting_approval, or failed`）视为**矛盾**。
- 多行声明不一致视为**矛盾**；非规范值（如 `status: done`）视为**未知**。
- `backticks`、`**粗体**`、引号、括号、列表符号与 `>` 引用前缀均被剥离后再判定。

## 未知 / 缺失 / 矛盾 status 的处置

| 回执情形 | 归档去向 | 理由 |
|---|---|---|
| 显式 `status: completed` 且退出码 0 | `tasks/completed/` | 进入 completed 的唯一路径 |
| 显式 `status: completed` 但退出码 ≠ 0 | `tasks/awaiting_approval/` | 语义与机械冲突，须人工裁决 |
| 显式 `status: awaiting_approval` | `tasks/awaiting_approval/` | 语义直达审批闸门 |
| 显式 `status: failed` | `tasks/failed/` | 语义失败 |
| 显式非终态（`pending`/`running`） | `tasks/awaiting_approval/` | 非终态不得作终态归档 |
| **缺失 `status` 声明** | `tasks/awaiting_approval/` | 绝不 completed |
| **无法识别的 `status` 值** | `tasks/awaiting_approval/` | 绝不 completed |
| **同一回执内 status 互相矛盾** | `tasks/awaiting_approval/` | 绝不 completed |
| 回执文件不存在 | `tasks/failed/` | 必需产物缺失，机械失败 |
| 超时／派发异常 | `tasks/failed/` | 机械失败 |
| 任务卡 JSON 解析失败 | `tasks/failed/` | 无法回填 status，原文件原样归档留证 |
| 派发前校验失败 | `tasks/awaiting_approval/` | 授权/模式闸门 |

**原则：fail safe，绝不 fail open。** 任何不确定情形都不会被自动判为 `completed`。
结构上另设硬护栏：`archive_card()` 拒绝任何非 `agent_receipt.status` 权威的 `completed` 归档。

## 归档时的任务卡 JSON 同步

归档 = 「回填 JSON」+「搬移文件」，同一操作内完成：

- `status`：目标状态，与目录位置一致。
- `status_authority`：`agent_receipt.status` / `dispatcher.validation` / `dispatcher.mechanics` / `dispatcher.dispatch`。
- `status_reason`：一句话理由（与调度器回执 `detail` 同源）。
- `status_updated_at`：ISO8601 带时区。
- `status_history`：追加式轨迹，保留 `previous_status`，历史不覆盖。
- 写入方式：同目录临时文件 + `os.replace` 原子替换，不遗留 `.tmp`。

调度器回执字段（`receipts/<task_id>_dispatcher_receipt.md`）：`status`、`status_authority`、
`agent_receipt_status_state`、`agent_receipt_status`、`agent_returncode`、`task_card_json_status`、
`task_card_json_status_synced`、`dispatch_status_sync`、`timestamp`、`detail`。

## 不做历史迁移

调度器**只**扫描 `tasks/pending/*.json`。`running/`、`completed/`、`failed/`、`awaiting_approval/`
中的既有任务卡不会被重读、重新归档或改写 —— 历史迁移是独立且需单独授权的操作，不在本状态机职责内。
因此旧卡可能存在「目录位置与回执 status 不一致」的历史遗留态，处置须由 Kaka 显式授权（另卡）。

## 派发前闸门与已登记缺口

`validate()` 当前只拦截五项：`task_mode ∈ {READ_ONLY, PROPOSAL_ONLY}`、`execution_authorized is False`、
`prohibited_domains` 覆盖五个受保护域、`task_id`、`objective`；不通过即移入 `tasks/awaiting_approval/`。

**已登记缺口（本状态机未修，需另卡授权）**：`execution_agent` 与实际执行代理的一致性校验、
`expires_at` 有效期、`allowed_paths` / `acceptance` / `rollback` 缺失拦截，以及 `EXECUTION_AUTHORIZED`
模式的派发通道。原一致性门登记的 X-7/X-8/X-9 与 Y-1/Y-2 未随本卡修复，修复前不得假定其已生效。

## 测试

```bash
python -m pytest -q tests/test_control_plane_state_machine.py
```

测试使用临时目录（`tmp_path`）与伪 agent 可执行文件，通过 `CONTROL_PLANE_ROOT`、
`CONTROL_PLANE_WORKDIR`、`HERMES_BIN` 重定向调度器：不触碰沙盒内的真实 `control_plane/`、
不调用真实 Hermes、不需要网络。
