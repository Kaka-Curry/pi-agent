# Control Plane P1 Task Cards Authority

本文件作为 `control_plane` P1 优化项的单文件 authority 文档，汇总三张任务卡的当前规范版本。其目的在于绕开 `control_plane/tasks/pending/` 目录多文件可见性不稳定的问题，并为后续人工同步或程序化拆分提供唯一可信来源。 [cite:51][cite:53]

## 使用规则

- 本文档优先于当前 `control_plane/tasks/pending/` 目录中的散列单卡视图。 [cite:53]
- 任何后续对三张 P1 卡片的修改，应先更新此文件，再同步回 `tasks/pending/`。 [cite:51][cite:53]
- 本文档不授权执行任务，仅定义 proposal-only 卡片内容与依赖关系。 [cite:51]

## 依赖顺序

| sequence | task_id | blocking | dependencies |
|---:|---|---|---|
| 10 | `CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE` | true | `[]` [cite:51] |
| 20 | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` | true | `[`"CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE"`]` [cite:51] |
| 30 | `CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES` | false | `[`"CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE"`, `"CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA"`]` [cite:51] |

## 卡片 1

```json
{
  "task_id": "CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE",
  "title": "正式化 queue / task lifecycle governance",
  "objective": "把 pending/running/completed/awaiting_approval/failed 的允许迁移、终态条件、谁可写入与改派规则写成正式控制面治理规范。",
  "status": "pending",
  "task_mode": "proposal_only",
  "execution_authorized": false,
  "execution_agent": "perplexity",
  "approval_class": "B",
  "priority": "P1",
  "sequence": 10,
  "blocking": true,
  "dependencies": [],
  "allowed_paths": [
    "control_plane/governance/",
    "control_plane/queue/",
    "control_plane/tasks/pending/"
  ],
  "deliverables": [
    "输出 task status 与 queue bucket 的正式映射表。",
    "定义每个状态的允许迁移、唯一写入主体、终态条件和回退/改派规则。",
    "明确 awaiting_approval 与 execution_authorized 的边界。"
  ],
  "required_deliverables": [
    "状态映射表",
    "状态迁移矩阵",
    "写入主体与改派规则",
    "审批闸门边界说明"
  ],
  "acceptance": [
    "queue README、governance 文档与 task JSON 状态语义一致。",
    "能解释 inbox/ready/running/completed/failed 与状态机之间的关系。",
    "不修改历史任务事实，只补治理规则。"
  ],
  "notes": "先文档化与校准，再考虑自动校验。"
}
```

## 卡片 2

```json
{
  "task_id": "CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA",
  "title": "收口 agent slot schema 并补最小校验",
  "objective": "为 Perplexity、Hermes、Pi Agent、Cursor 与 future adapters 固定统一 slot 契约，避免 capability/inspector/evidence 结构漂移。",
  "status": "pending",
  "task_mode": "proposal_only",
  "execution_authorized": false,
  "execution_agent": "perplexity",
  "approval_class": "B",
  "priority": "P1",
  "sequence": 20,
  "blocking": true,
  "dependencies": [
    "CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE"
  ],
  "allowed_paths": [
    "control_plane/runtime/",
    "control_plane/contracts/",
    "control_plane/tasks/pending/"
  ],
  "deliverables": [
    "定义 slot 最小字段契约：display_name、role、status、current_task、handoff、capabilities、evidence、inspector、updated_at。",
    "补 schema source 与最小校验函数，保证缺字段时可降级显示而非结构漂移。",
    "明确 future adapters 的保留字段与空值语义。"
  ],
  "required_deliverables": [
    "slot 字段契约",
    "future adapter 空值语义",
    "最小 schema 校验逻辑",
    "dashboard 降级显示规则"
  ],
  "acceptance": [
    "现有 dashboard 渲染不因 slot 字段缺失而报错。",
    "Perplexity/Hermes/Pi Agent/Cursor/future adapter 五类 slot 可被统一序列化。",
    "不触碰交易、评分、持仓与行情事实源。"
  ],
  "notes": "优先做只读 schema 收口，不引入新调度副作用。"
}
```

## 卡片 3

```json
{
  "task_id": "CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES",
  "title": "补完 runtime dashboard 的剩余只读数据面",
  "objective": "将 future adapter、investment workspace、data freshness 等 placeholder 区域替换为真实只读摘要，使 Polaris dashboard 从可切换 pane 进一步升级为可读操作面。",
  "status": "pending",
  "task_mode": "proposal_only",
  "execution_authorized": false,
  "execution_agent": "perplexity",
  "approval_class": "B",
  "priority": "P1",
  "sequence": 30,
  "blocking": false,
  "dependencies": [
    "CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE",
    "CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA"
  ],
  "allowed_paths": [
    "control_plane/runtime/",
    "control_plane/tasks/pending/"
  ],
  "deliverables": [
    "为 investment workspace linkage 增加只读摘要与 freshness 展示。",
    "把 future adapter placeholder 替换为 schema-aware 的空态说明。",
    "为 runtime dashboard 增加 data freshness / source coverage 视图，但不写回生产数据。"
  ],
  "required_deliverables": [
    "investment workspace 只读摘要",
    "data freshness 视图",
    "future adapter 空态展示",
    "source coverage / authority mapping 面板"
  ],
  "acceptance": [
    "dashboard 不再只展示 placeholder 文案，而能展示真实派生摘要。",
    "所有新增面板都以 local-static-first 方式渲染。",
    "不引入 make、桌面 runtime 或外部服务启动依赖。"
  ],
  "notes": "保持只读、静态优先、低副作用。"
}
```
