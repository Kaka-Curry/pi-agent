# POLARIS-LIFECYCLE-DURABILITY-AND-DISPATCH-IDEMPOTENCY-V1 —— 任务卡草案（未落卡 · 未执行）

- 起草者：`Hermes`（监理 + 闸门），依 Perplexity（总指挥）本轮规划「第 3 件事」产出
- 起草时间：`2026-09-27T19:28+08:00`
- **状态：草案 / DRAFT**
  - **未写入 `control_plane/tasks/` 任何 lane**
  - **不构成施工卡；不含 `authorization` 块**（正式落卡时须由 owner 另行签发授权文书）
  - **未执行任何代码改动**

**参考基线**：

| 交付物 | sha256 | 大小 |
|---|---|---|
| `control_plane/reports/POLARIS_PHASE_CLOSURE_EVIDENCE_PACK_20260927.md` | （本文件同批产出，全值以现场重取为准） | 18,482 B |
| `control_plane/reports/POLARIS_ADMISSION_FINDINGS_DECISION_MATRIX_20260927.md` | （同上） | 9,922 B |
| `control_plane/contracts/task_lifecycle_contract.json` | `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` | 3,848 B |
| `control_plane/hermes_dispatcher_bridge.py` | `8926e3d17b31b0812f0a1c18139527f71798ebb5cbe1c5b58cde2031c97831b0` | 48,737 B |

---

## §1 为什么**不能拆卡**（强耦合论证）

P1（派发幂等 / 反重放）与 P4（生命周期 canonicalization / durability semantics）**共享同一个前提**：*「派发路径认为一张卡处于什么状态、这个判断是否耐久」必须只有一个答案*。

- 若**先做 P1**：防重放需要以 `task_id + revision/content hash + dispatch identity` 作为幂等键——但当前 `revision` 全为 `None`，而 `executing` 在契约里**没有位置**，于是新 gate 必须按**旧语义**（`running`）去判断，会出现「**新 gate 按旧语义放行**」的危险窗口；
- 若**先做 P4**：契约承认 `executing` 后，若不立刻接上幂等键，同一张卡可在**语义已变、重放仍未防**的窗口内派发两次；
- ⇒ 两者之间存在**互相依赖的窗口**，拆分执行必然产生其中一个危险窗口。**故本卡不得拆分**，须作为单一 revision 交付。

---

## §2 六项强耦合内容

### A-1 契约状态词汇校正（canonicalization）

| 项 | 内容 |
|---|---|
| 目标 | 契约承认磁盘上**真实在用的活跃状态**；消除「契约说 `running`、磁盘写 `executing`」的二义 |
| 改动面 | `control_plane/contracts/task_lifecycle_contract.json`（`canonical_statuses`、`status_bucket_mapping`、`allowed_transitions`、`normalization_rules`、`derived_scheduler_views`） |
| 建议 | `executing` 成为**唯一** canonical 活跃状态；`running` 降为**只读兼容的历史值**；`ready` 明确为**派生调度视图**（非耐久状态） |
| 验收 | 契约 JSON 自洽（`canonical_statuses` ∩ `terminal_statuses` ∩ `derived_scheduler_views` 无矛盾）；sweep 复跑后 #21/#23/#25/#29 由 BLOCKER 消失或降级为**明确定义的** finding |
| 风险 | 若同时接受 `running` 与 `executing` 作可写 canonical → **双真相源**，禁止 |
| 依赖 | 无（本项是其余五项的前置） |

### A-2 `durable_status` 语义明确化

| 项 | 内容 |
|---|---|
| 目标 | 把「耐久性」从隐性暗示升级为**显式、有来源、有准入后果**的字段语义 |
| 现状 | `derived_scheduler_views.ready.durable_status = false`、`inbox = false`、`running/completed/failed = true` |
| 需产出 | ① 每个 `durable_status` 的**定义**（何为耐久：可否跨重启、可否被规范化工具改写、是否进入派发路径）；② 来源（字段来自哪份文件/哪个函数）；③ **准入后果**（`false` ⇒ `HOLD`，reason `non_durable_task_state`） |
| 验收 | 契约含显式定义段落；admission 判定对该字段有单一路径；测试断言覆盖 |
| 风险 | **涉及治理基础**（改变了「什么算耐久状态」的定义权）⇒ 须 owner 明示 |

### A-3 活跃任务保护断言

| 项 | 内容 |
|---|---|
| 目标 | 让「有 dispatcher receipt 的 `executing` 卡不可被规范化工具改写」成为**机器可验的断言**，而非约定 |
| 依据 | 证据包 §3：3 张 `executing` 卡均有 dispatcher receipt + `kaka.*` 授权链 |
| 改动面 | `tests/`（新增保护断言）；必要时 `control_plane/hermes_dispatcher_bridge.py` 的规范化入口前置检查 |
| 验收 | 对任一「活跃 + 有 receipt」的卡执行规范化，必须**拒绝**并给出稳定 reason code；正常卡不受影响 |
| 风险 | 若断言过宽 → 冻结正常流程；过窄 → 保护失效。须以 sweep 的 18 卡现状回归 |

### B-1 findings → 稳定 reason code + 决策

| 项 | 内容 |
|---|---|
| 目标 | 把 29 条 finding 映射为机器可执行决策（`DISPATCH` / `HOLD` / `REJECT` / `NO_DISPATCH_PATH`） |
| 输入 | `POLARIS_ADMISSION_FINDINGS_DECISION_MATRIX_20260927.md`（已产出草案） |
| 验收 | sweep 输出新增稳定 `reason_code` 字段；决策函数对 29 条有确定输出；幂等（同输入同输出） |
| 风险 | 不得自行升降级 severity；不得自动豁免 BLOCKER |

### B-2 派发入口必须过 sweep（禁止直接枚举 `tasks/ready/`）

| 项 | 内容 |
|---|---|
| 目标 | 堵住「把 `ready` 目录本身当派发授权」的路径 |
| 改动面 | 派发入口（`control_plane/` 内）；**不改** `tasks/` 内容 |
| 验收 | 静态检查 + 断言：任何派发路径无直接 `tasks/ready/` 枚举；绕过 sweep 的调用被拒 |
| 依赖 | B-1（需要 reason code 才能给出拒绝理由） |

### B-3 反重放幂等键

| 项 | 内容 |
|---|---|
| 目标 | 同一 (`task_id`, 内容, 派发身份) **不可派发两次** |
| 建议幂等键 | `task_id + revision/content hash + dispatch identity` |
| 前置阻塞 | 当前 `revision` 在 18 张卡上**全为 `None`** ⇒ 需先定义 revision 语义（属 A-1/A-2 范围）⇒ **这是本卡不可拆的最后一道论证** |
| 验收 | 重复派发被拒且 reason code 稳定；首次派发不受影响；键来源可追溯 |

---

## §3 与既有交付物的衔接

| 既有物 | 本卡如何使用 |
|---|---|
| `control_plane/reports/POLARIS_PHASE_CLOSURE_EVIDENCE_PACK_20260927.md` | 作为本卡的**事实基线**（P5 幂等、P6 只读、活跃卡、durable、P3 责任边界） |
| `control_plane/reports/POLARIS_ADMISSION_FINDINGS_DECISION_MATRIX_20260927.md` | 作为 B-1 的**输入草案** |
| `control_plane/check_task_admission_readonly.py` | 作为**判据唯一来源**继续复用；本卡**不新建第二份信封** |
| `control_plane/registry/POLARIS_BLOCKER_REGISTER.md`（BLOCKER-01，owner WorkBuddy） | 本卡**不处理**该缺口（数据层归 WorkBuddy），仅引用其边界 |
| `CLASS_B_SCOPE_ROOTS` = `['control_plane/', 'tests/', 'docs/']` | 本卡 `allowed_paths` **不越出**该信封 |

**建议卡字段（草案，供 owner 落卡时参考）**：

```
task_id:          POLARIS-LIFECYCLE-DURABILITY-AND-DISPATCH-IDEMPOTENCY-V1
task_mode:        implementation
execution_agent:  Cursor
approval_class:   A / B（受控范围内，不得 C/D）
allowed_paths:    ["control_plane/", "tests/"]        ← 信封内，不含 output/、/data/
prohibited_domains: 须包含全部禁改域（holdings / trading / scoring_math /
                    production_scheduling / publish_policy）
prohibited_actions: 不执行交易、持仓、评分、行情、发布、生产调度、外部网络、桌面 UI 自动化；
                    不删历史卡/回执/日志；不伪造审批/完成/验收
authorization:    【草案不填】正式落卡时由 owner 单独签发
```

---

## §4 停止条件与边界

**施工方（Cursor）遇到以下任一情况必须停止并输出 `awaiting_approval` 或 `blocked`**：

1. 契约缺失（无稳定状态语义）；
2. 授权无效 / 过期；
3. 路径越界（超出 `control_plane/`、`tests/`）；
4. 任务重复（同 id 跨 lane 冲突，如 `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` 现同时存在于 awaiting_approval / pending / executing）；
5. 状态冲突（如 §3.5 的 `.promoted` 残留遮蔽活跃卡）。

**本卡明确不做**：

- 不改 `canonical_statuses` 以外的投资/交易/评分语义；
- 不修 `output/`、`/data/` 漂移（数据层归 WorkBuddy）；
- 不为每张卡手工追加 `tasks/` 权限（按 Perplexity 指令，视为沉没成本）；
- 不把 `validation_report` 加入 `.gitignore`；
- 不建平行派发台账；
- 不把 `executing` 改名 `running`。

---

## §5 待主人裁点（与 Perplexity 清单对齐）

| # | 裁点 | 影响本卡 |
|---|---|---|
| 1 | 是否确认 `executing` 为**唯一** canonical 活跃状态，`running` 不再可写 | A-1 前置 |
| 2 | `durable_status=false` 的 `ready` 卡 → `awaiting_approval` / `blocked` / **保留状态但 admission 输出 `HOLD`** | A-2 |
| 3 | 旧 `running` 记录 → 只读兼容报告，还是纳入受控迁移 | A-1 |
| 4 | 4 条 BLOCKER 是否**一律阻断**通电，还是允许逐张签发豁免 | B-1 |
| 5 | 25 条 WARN 中哪些必须升为 `HOLD` | B-1 |
| 6 | `durable_status=false` 卡能否在 owner 单卡确认后**重入候选**（若可，须书面授权 + 新 `revision`） | B-2 |
| 7 | 是否接受 C 阶段「系统保留、不可转授的 task self-recording 通道」 | 本卡**不含**（独立议题） |

**在裁点 1–3 落定前，本卡不具备施工条件**（因 A-1/A-2 是其输入）。
