# Queue Intake Record

- Task ID: WB-SCOREHIST-FREEZE-RECONCILE
- Task: WB-SCOREHIST-FREEZE-RECONCILE
- Status: READY_FOR_OWNER_ACK
- Requested by: DSH (agent) —— 由 kaka 2026-10-06 指令「写个 workbuddy，让它来修」发起
- Approval class: **D**（判据口径变更 + 受守护数据文件相关写入）
- Route status: NOT_ROUTED（**刻意停留 inbox**）
- Assigned agent（建议）: **WorkBuddy — 数据与文件**
- Source of truth: `control_plane/active/WB-SCOREHIST-FREEZE-RECONCILE.md`
- ★ 投递载体（WorkBuddy 实际取活处）: `WORKBUDDY_FREEZE_RECONCILE_TASK_20261006.md`（项目根）
- Governance note: 本卡是「已发布任务包」形式的投递记录，**本身不授予执行权**。

## Objective（一行）

对账被声明为「冻结」的 score 历史来源 `data/rec_backfill_topN.csv`：
实测其为**滚动 500 日窗口**（会丢弃最旧交易日、历史字节已被改写），
与冻结声明 `mode="strict"` **相反** ⇒ 定位写入者、定性语义、清点下游引用，
并把「声明 vs 事实」对齐（改写入者，或把判据改成能如实描述滚动窗口）。

## 为什么刻意不放进 `ready/`

`SYSTEM_ROLE_CONTRACT.md` 规定：**控制面槽位 `workbuddy` 仍是 `planned`，没有控制面执行授权；
数据活走日链与已发布任务包，不靠那个槽位升权。**
⇒ 放 `inbox/` 是为了**避免被自动路由**到该槽位而触发一次越权执行。
阶段① 只读、可无人批准即做；阶段② 写入须 kaka 先批准 D2（见任务卡 §5）。

## 排队原因（非阻塞）

阶段①（A1 定位写入者 / A2 语义定性 / A3 下游引用清点）**无需批准，可立即开始**。
任务卡停留在此等待 **kaka 对 D2 口径选择的确认**后，才进入阶段② 写入。

## Notes

- 本卡由 DSH 在完成池哈希对账（Polaris `ce95cbf`）后、依 kaka 指令发起。
- 本卡**未**改动任何被守护的数据文件；`data/rec_backfill_topN.csv` 与
  `output/paper_ab_picks.csv` 均未被触碰。
- 卡内所有实测数字均附**可复现命令**，WorkBuddy 应独立复现后再采信（任务卡 §2）。
