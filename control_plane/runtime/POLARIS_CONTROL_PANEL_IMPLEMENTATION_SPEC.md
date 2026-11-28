# Polaris 总控制面板实现规范

## 文档目标

本文档定义可落地于 `control_plane/runtime/` 的 Polaris 总控制面板实现方案，覆盖五个部分：

1. 总控制面板具体架构草图
2. 后端状态轮询与文件监听逻辑
3. 各 agent 权限边界与职责划分
4. UI 布局与前端数据流方案
5. 现有 Hermes bridge 接入总控制面板 intake 接口方案

控制面板的定位是统一观察面与受控 intake 面，而不是新的执行器。它不替代 task card、dispatcher、receipt、Pi Agent 权威事实面或人工审批。

## 设计原则

### 核心原则

- 状态优先：先回答系统当前是否健康、卡在哪、谁在执行。
- 文件即事实：`control_plane/` 下的 queue、active、receipts、runtime 是第一状态源。
- 边界清晰：控制面板可观察全部 agent，但不能抹平权限边界。
- 监听与轮询混合：监听负责及时性，轮询负责恢复和对账。
- intake 先 dry-run：总控制面板首期只做结构化 intake 与 Hermes bridge dry-run admission。

### 非目标

- 不直接交易。
- 不修改 Pi Agent 的持仓、买卖和组合事实。
- 不绕过 Hermes bridge / dispatcher 直接启动真实执行。
- 不让 dashboard 自动批准 Class-B 及以上任务。
- 不写入 `control_plane/` 之外的路径。

## 一、总体架构

### 分层结构

```text
Polaris Control Panel
├─ Frontend UI
│  ├─ System overview
│  ├─ Queue / receipt timeline
│  ├─ Agent topology
│  ├─ Approval and alerts
│  ├─ PIT-CORE decision chain
│  └─ Structured intake
├─ Dashboard API / Aggregator
│  ├─ Snapshot builder
│  ├─ Polling scheduler
│  ├─ File-watch event bus
│  ├─ Intake validator
│  └─ Hermes bridge adapter
├─ Control-plane source of truth
│  ├─ control_plane/queue/
│  ├─ control_plane/active/
│  ├─ control_plane/receipts/
│  └─ control_plane/runtime/
└─ Execution surfaces
   ├─ Chief / Orchestrator
   ├─ Hermes
   ├─ Pi Agent
   ├─ WorkBuddy
   └─ PIT-CORE skill pipeline
