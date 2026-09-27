# POLARIS A-1a · 停车报告（`awaiting_approval`）

- **artifact_kind**: `HALT_NOTICE`（`EVIDENCE_ONLY`）
- **card**: `POLARIS-A1A-EXECUTING-CANONICALIZATION-V1`（`3ebad542…293d`；`authorization.execution_authorized=true`）
- **执行人**: **Hermes**（owner 2026-09-27 逐字「说了cursor要到10/2 才可用，这之前你可以代为执行」；已记入卡 `execution_agent: Cursor→Hermes`）
- **时钟**: 2026-09-27T20:16:34+0800（真实系统时钟）
- **结论**: **`awaiting_approval` —— 施工现场已停，等待 owner 裁定后再动。**

## 1. 停的是什么、依据是什么

在 `change_plan[14]` 强制的**施工前全仓只读消费者清点**中，命中**未被本卡覆盖的活跃状态写入路径**，据卡内**停车条件⑧**（清点发现另一条写 `running` 的活跃路径 → 立即停止并报 `awaiting_approval`）与**停车条件⑦**（三方解释无法用单一模型表达 → 停），**停止施工**。

清点表全文：`control_plane/reports/POLARIS_A1A_CONSUMER_INVENTORY_20260927.md`（20,607 B / 185 行 / `0895e3ab…881d`）。

## 2. 触发证据（逐字·可复验）

```
control_plane/task_dispatcher.py
  :646     # (3) claim the card: pending -> running (dispatcher is the only writer here)
  :647     running_file = paths.running / card_path.name
  :649     shutil.move(str(card_path), str(running_file))
  :650     dispatch_sync = STATUS_RUNNING
  :652-657 sync_card_status(running_file, STATUS_RUNNING, "claimed by the control-plane dispatcher", AUTHORITY_DISPATCH)
  :56-62   CANONICAL_STATUSES = (pending, running, completed, awaiting_approval, failed)   <- 契约 canonical 集的来源

control_plane/hermes_dispatcher_bridge.py
  :717     "dispatch_entrypoint": "task_dispatcher.dispatch_card",
  :1168    outcome = dispatcher.dispatch_card(...)          <- 把它接成活路
  :156     QUEUE_LANES = ("inbox","ready","running","blocked","done")

control_plane/runtime/polaris_queue_runner.py
  :85      executing=move(card,path,'executing','eligible A/B task locked and dispatched')   <- 第二个派发者

control_plane/runtime/queue_lifecycle_inventory.py:18        'IN_PROGRESS': 'running'
control_plane/runtime/queue_lifecycle_metadata_correction.py:20  'IN_PROGRESS': 'running'
control_plane/runtime/polaris_bridge_service.py:141              'IN_PROGRESS': 'executing'   <- 与上两条直接矛盾
```

## 3. 为什么不「顺手多改一处」就继续

A-1a 的**前提**是「`running` 已无活跃写入者，可降为 legacy 只读」。
上述第 1 项**反证该前提**：活跃派发者 `dispatch_card()` 既写 `status="running"`，又把卡**物理移入 `tasks/running/`**。
若按现卡施工，契约会把 `running` 声明为 legacy 只读，**而活跃派发者仍在写它** —— 等于**用新的失真契约替换旧的失真契约**，正是 A-1a 要根治的缺陷本身。
按桥接边界与 Perplexity 明令护栏（*若会改写卡/receipt/runtime 产物/信封外文件 → 停并报 `awaiting_approval`*；**不得自行批准或扩权**），执行者**无权**自行决定是否把 `task_dispatcher.py` / `hermes_dispatcher_bridge.py` / `polaris_queue_runner.py` 纳入改动面。

## 4. 零写入声明（本报告撰写时点）

| 对象 | 状态 |
|---|---|
| `control_plane/contracts/task_lifecycle_contract.json` | **未动**（`0b873e86…b40e` / 3,848 B） |
| `control_plane/**` 代码（`.py`） | **未动**（本卡零施工写） |
| `control_plane/tasks/`（27 文件） | **未动**（写前指纹已存，写后比对见会话回报） |
| `control_plane/receipts/`（66 文件） | **未动**（同上） |
| `control_plane/task_dispatcher.py` 等 6 个 BLOCKING 文件 | **一个字节未动**（只读取证） |

> 本报告与清点表落在 `control_plane/reports/`。**该目录不在本卡 `allowed_paths`**（卡内施工写域＝`contracts/`、`runtime/`、`backups/`、`receipts/`、`tests/`）。二者属 **L5 证据层交付物**，非施工写；如需将证据层亦纳入授权路径，请 owner 书面指定。

## 5. 待 owner 裁定（A-1a 去路·三选一）

| 选项 | 内容 | 代价 |
|---|---|---|
| **甲** | **扩卡**：把 `task_dispatcher.py`、`hermes_dispatcher_bridge.py`、`polaris_queue_runner.py` 及两条矛盾归一化纳入 A-1a 改动面（须一并定「谁才是唯一受控 dispatcher path」） | 触 **L3b 派发层（现冻结）**，须先解冻或另开卡；改动面显著扩大 |
| **乙** | **收窄**：A-1a 限桥接层，三项遗留冲突**显式登记为 `unresolved`**（契约内落 `legacy_writers_unresolved` 字段 + 记入 BLOCKER 登记） | 契约生效后仍存在**已知活跃 `running` 写入者**，须承认「契约与代码不一致」继续存在，直到另卡处理 |
| **丙** | **先另开一张最小卡**（如 A-1c）专门裁定「唯一受控 dispatcher path」归属，A-1a 待其结论后再动 | 多一轮串行，但把最危险的那一步单独隔离 |

**助手建议：丙 → 乙。** 理由：本卡的风险点已收敛为**单一问题**——「谁是唯一受控 dispatcher path」。该问题不能由执行者自答（属 L3b 权属），但回答它只需要 owner/Perplexity 一句话，之后 A-1a/乙 即可安全落地：契约改桥接层 + 显式登记 `task_dispatcher` 为 legacy writer（带 `unresolved` 标记与复验日期）。**不主张「甲」在未解冻 L3b 时动手**。
