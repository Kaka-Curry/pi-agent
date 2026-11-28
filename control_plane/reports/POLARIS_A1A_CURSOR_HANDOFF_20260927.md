# POLARIS A-1a → Cursor 交接件

> **artifact_kind**: `CURSOR_HANDOFF`　**status**: `ISSUED`　**issued_at**: 2026-09-27T20:10:28+08:00（取自系统时钟）
> **from**: Hermes（小7）—— 只读核验 / 监理；**本件不是授权**，授权只能由 owner 给出
> **to**: Cursor（唯一施工方）
> **authority（授权出处）**: `control_plane/registry/POLARIS_A1A_OWNER_AUTHORIZATION_20260927.md`（3,241 B / `17adc3fefeb6a6483339eca9ff1eaa41eb7b522efc0e5de6b19ec0169bd12a9b`）
> **owner 原话（逐字）**: 「授权 A-1a 施工，接受契约 0b873e86…b40e 失效，交 Cursor 执行。」
> **标的施工卡（可落卡最终版）**: `control_plane/registry/POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_FINAL.json` —— 39,540 B / 520 行 / **`3ebad542229e0576b145420d15197f97bc70a602654ea997e597ef17f997293d`**
> **上游草案（保留不改）**: `POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_DRAFT.json` / `f59c6af53aec0c352e93dc78fd34d68804f2c361f5e64c809f3d8a98cc46dca7`

## §0 一页摘要

把**桥接层早已存在的事实**写进契约：线上 3 张活跃卡 `status=executing`，而契约 `canonical_statuses` 里**没有** `executing`（只有 `running`）。A-1a = 让 `executing` 成为契约内**唯一 active 且可写**状态、`running` 降为 legacy readonly，从而消掉 sweep 29 findings 中 4 条 BLOCKER 里的 3 条。**不是改个名，是把事实入宪。**

**开工前唯一必做的前置**：全仓只读消费者清点（`change_plan[14]`）→ 产出清点表 → 每个命中必须落到四类处置之一，**未分类命中阻止验收**（INV-4 / T-A1A-10）。

## §1 施工前必做（硬序，不得跳步）

**Step 0 — 复核硬事实**（若任一不符 ⇒ 停并报 `blocked`，不要凭本件继续）：

| 事实 | 本件记录值 | 你要先自证 |
|---|---|---|
| 契约现行 sha256 | `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e`（3,848 B / 136 行） | `shasum -a 256 control_plane/contracts/task_lifecycle_contract.json` |
| 3 张活跃 `executing` 卡 | 均 `revision=None`、均有 dispatcher receipt | 逐张列 path + sha256 + 字节数 |
| `tasks/running/` | 仅 `.gitkeep`（零对象） | `ls -a` |
| 回归基线 | `tests/` **≥ 322 passed / 0 failed** | 跑一遍 |
| 目标卡草案 | `f59c6af53aec0c352e93dc78fd34d68804f2c361f5e64c809f3d8a98cc46dca7` | 核 SHA |

**Step 1 — 全仓只读消费者清点（`change_plan[14]`）**：只读、不改码；产出消费者清点表（建议 `control_plane/reports/`），每命中标注四类处置之一：`changed` / `legacy-boundary-exception` / `not-a-state-reference` / `out-of-scope`。
**Step 2 — 未分类命中 ⇒ 阻止验收**，并把清点结果回报 Hermes。

> 已知两处消费者（Hermes 实测，供你交叉验证，**不构成你的清点替代物**）：`control_plane/check_task_archive_consistency.py:44`、`control_plane/check_task_admission_readonly.py:63-65`。`durable_status` 零代码消费者。

## §2 变更面（**唯一权威 = 卡内 `change_plan` 原文，禁以本件转述替代**）

| # | 文件 | 位置 |
|---|---|---|
| 1 | `control_plane/contracts/task_lifecycle_contract.json` | `line 9-15 (canonical_statuses)` |
| 2 | `control_plane/contracts/task_lifecycle_contract.json` | `line 21-27 (status_bucket_mapping)` |
| 3 | `control_plane/contracts/task_lifecycle_contract.json` | `line 37-40 (derived_scheduler_views.running)` |
| 4 | `control_plane/contracts/task_lifecycle_contract.json` | `line 50-73 (allowed_transitions) + line 74-80 (disallowed_terminal_reopens)` |
| 5 | `control_plane/contracts/task_lifecycle_contract.json` | `line 81-88 (write_authority) + line 130-135 (normalization_rules)` |
| 6 | `control_plane/contracts/task_lifecycle_contract.json` | `line 98-129 (checker_alignment; canonical_dirs 见 :99-105, audited_issue_types 见 :111)` |
| 7 | `control_plane/check_task_archive_consistency.py` | `line 8 (DEFAULT_CANONICAL_DIRS)` |
| 8 | `control_plane/check_task_archive_consistency.py` | `line 171-191 (遍历 state_dir)` |
| 9 | `control_plane/runtime/polaris_executor_adapters.py` | `line 38-41 (_normalize_poll_status)` |
| 10 | `control_plane/runtime/polaris_bridge_service.py` | `line 89-100 (CARD_LANES) + line 107-124 (LANE_STATUS / LANE_CARD_STATUS)` |
| 11 | `control_plane/runtime/polaris_dashboard.py + control_plane/runtime/polaris_dashboard.validation_probe.py` | `line 75-77 (状态→显示态映射)` |
| 12 | `control_plane/check_task_admission_readonly.py` | `line 45 (ACTIVE_STATUSES, 已实测) + line 159 (报错文案, 已实测)` |
| 13 | `tests/test_polaris_lifecycle_canonicalization.py` | `新增` |
| 14 | `control_plane/**（全仓只读清点，不改码）` | `跨文件：grep 全部字符串常量 "running"、状态枚举、目录映射、ACTIVE 集合、status_bucket_mapping、状态迁移表、fixture factory、测试 helper、reporting/monitoring、队列展示、archive consistency、runtime validation` |

**`old` / `new` 全文一律读卡**（`3ebad542229e0576b145420d15197f97bc70a602654ea997e597ef17f997293d`）。若本件与卡冲突，**以卡为准**并立即回报 Hermes。

## §3 契约精确锚点（Hermes 逐行实测，`0b873e86…` 版本）

| 行 | 键 | 现行值（节选） | A-1a 相关 |
|---|---|---|---|
| `:2` | `contract_version` | `"2026-09-26"` | 须 bump（新契约版本） |
| `:9-15` | `canonical_statuses` | `pending, running, completed, awaiting_approval, failed` | **靶心**：`running`→`executing` |
| `:16-20` | `terminal_statuses` | `completed, awaiting_approval, failed` | 不动 |
| `:21-27` | `status_bucket_mapping` | `"running": "running"` (`:23`) | 须随 canonical 改 |
| `:28-49` | `derived_scheduler_views` | `inbox` / **`ready` (`:33-36`, `durable_status:false`)** / `running`(`:37-40`) / `completed` / `failed` | `ready` = R1 的 HOLD 依据；`running` 视图须降为 legacy |
| `:50-73` | `allowed_transitions` | `"running": [completed, failed, awaiting_approval, pending]` (`:57-62`) | 键须改 `executing` |
| `:74-80` | `disallowed_terminal_reopens` | `completed → [pending, running, failed]` | `running` 引用须改 |
| `:81-88` | `write_authority` | `status_authority: "dispatcher or receipt writer"` (`:83`) | ⚠️ 须按 Perplexity 收窄①：**受控 dispatcher path 为唯一状态迁移权威；receipt writer 只记证据，不得创造/回写/重开** |
| `:89-97` | `approval_boundary` | 3 条 rules | 不动（除非卡另有要求） |
| `:98-129` | `checker_alignment` | `canonical_dirs` 含 `running` (`:101`) | 须随 canonical 改 |
| `:130-135` | `normalization_rules` | `:131` status 为 canonical fact；`:133` **`ready` 是 derived eligibility view over pending** | 须补 `executing` 唯一可写 / `running` legacy readonly / `ready` 过渡期 HOLD |

> Hermes 另已实测：**没有任何代码或测试把契约 sha256 写死**（`.venv` 内噪音除外）；D-1 `check_canonical_artifacts_readonly.py` 是**自基线**（跑前跑后自比对），**不会**因契约改写而变红。故 A-1a 改契约**不产生隐藏的红灯依赖**。仅 5 份**文档**记录了旧 hash（属其成文时点的证据，无需改）。

## §4 落卡（顺序、例外与警示）

| 项 | 值 |
|---|---|
| 落位 | `control_plane/tasks/pending/POLARIS-A1A-EXECUTING-CANONICALIZATION-V1.json` |
| 落位时 status / bucket | `pending` / `pending` |
| 顺序 | ① 先改契约 → ② 契约**新 hash** 登记回执 → ③ 再落本卡；开工时置 `executing`（**须在契约已含 `executing` 之后**） |
| 唯一例外 | `allowed_paths_denied` 明列 `control_plane/tasks/（任何 lane）`；**落本卡自身是该禁令的唯一例外**，**不得**成为改写既有卡的先例 |
| 落位警示 | **不要**落 `tasks/ready/`：`ready` `durable_status:false`、不在 `canonical_statuses`（`:33-36`），落 ready lane 会**新增一条 BLOCKER 实例**。如 owner 指定 ready lane，须先取得其**书面**接受 |

## §5 测试 / 验收 / 回执

| 测试 | 文件 | 断言 |
|---|---|---|
| T-A1A-01 | `tests/test_polaris_lifecycle_canonicalization.py` | 负例：新任务/新迁移把 status 或 lane 写成 "running" ⇒ 契约校验或常驻测试失败（executing 是唯一可写 active） |
| T-A1A-02 | `tests/test_polaris_lifecycle_canonicalization.py` | 人工 fixture 在 tasks/running/ 放 *.json ⇒ 被显式报告为 lifecycle_inconsistency / legacy_status_card_in_running_lane，绝不静默接受为 active state |
| T-A1A-03 | `tests/test_polaris_lifecycle_canonicalization.py` | 三张活跃 executing 卡的 path + sha256 + 字节数 + receipt 引用在本卡变更前后全等（见 frozen_historical_cards） |
| T-A1A-04 | `tests/test_polaris_lifecycle_canonicalization.py` | 同一 fixture 在契约、目录校验、准入引擎三处判出**同一个** active state（三方解释一致）；任一不一致即失败 |
| T-A1A-05 | `tests/test_polaris_lifecycle_canonicalization.py` | 互斥断言：executing ∉ legacy_readonly_statuses 且 running ∉ canonical_statuses 可写集；running 不得出现在任何 allowed_transitions 的出边中 |
| T-A1A-06 | `tests/test_polaris_lifecycle_canonicalization.py` | 回归基线不回退：tests/ ≥ 322 passed / 0 failed |
| T-A1A-07 | `tests/test_polaris_lifecycle_canonicalization.py` | R1 落地：status=ready 的卡经准入引擎判定为 HOLD 且 reason=ready_status_unresolved_by_a1a；不出现在 active 集；契约 canonical_statuses 中无 'ready' 条目 |
| T-A1A-08 | `tests/test_polaris_lifecycle_canonicalization.py` | INV-1：跑完全部 A-1a 检查器/准入仪器/一致性测试后，tasks/ 与 receipts/ 的文件集合 + sha256 + size + mtime_ns 快照与跑前全等 |
| T-A1A-09 | `tests/test_polaris_lifecycle_canonicalization.py` | INV-2：构造既有 HOLD 与 REJECT 卡，A-1a 前后结论不变；仅「executing 不在 canonical statuses」这一 blocker 被消除，无其它 severity 下降 |
| T-A1A-10 | `tests/test_polaris_lifecycle_canonicalization.py` | INV-4：消费者清点表所有命中均有四类处置之一；注入一条未分类命中时验收失败 |

**验收（14 条，全文读卡）**：
1. change_plan 1-13 逐条落地，回执对每条给出 old→new 原文取证（不得只写「已改」）
2. T-A1A-01..06 全绿
3. tests/ 基线 ≥ 322 passed / 0 failed，不回退
4. 三张活跃 executing 卡变更前后 sha256/字节/receipt 引用全等：d67c930c475b1f3c032134b7c97dbb1809486143ee6b6ba59993ec86f4781ba3 / d1b4e310371eb9891ec22a92547026698f02e27b9bedbff4d8303c8e46d62dc6 / 0083628c910bfb1b950c3d73c9a8274d383378c94b7783cb5e56fa53598f04f9
5. 契约新 hash 登记在回执中，且 owner 对「契约冻结被打破」已书面确认（原 hash 0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e / 3,848 B）
6. 未改动 tasks/ 内任何卡、未新增/移动 lane、未动任何 receipt
7. A-1a 与 A-1b 边界清楚：回执须显式声明本卡**未**引入 revision 语义、**未**回填历史 revision
8. R1 落地可验：契约 canonical_statuses 未新增 'ready'；准入引擎对 ready 卡输出 HOLD + admission_eligibility_reason=ready_status_unresolved_by_a1a（T-A1A-07 全绿）
9. R2 边界可验：本卡**未**实现 revision schema、**未**产生任何 revision 值；回执须显式声明 revision 格式已定为「递增整数 + task_payload_sha256 并存」并归属 A-1b
10. R3 登记可验：回执含契约新旧 sha256 双值 + owner 书面确认引用（原文「确认。A-1a 必然改写契约，0b873e86…b40e 将失效 —— 须 owner 书面确认后 Cursor 才可动手」）
11. INV-1..4 四条不变量全部以可证伪测试落地（T-A1A-08/09/10 + 边界 adapter fixture）
12. 只读消费者清点表已产出，每个命中均有四类处置之一，无未分类命中
13. 契约 status_transition_authority 措辞未把状态修改能力授予 receipt writer；bridge/dispatcher 未被表述为 owner 授权来源
14. ready 的 HOLD 规则在契约注释与测试中明确标注为 A-1a 过渡期规则，未绑定 B-1 长期设计

**回执路径**：`control_plane/receipts/POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_receipt.md`
回执**必须**登记：契约 **旧 → 新 sha256 双值**、`change_plan 1-13` 逐条 `old→new` **原文取证**（不得只写「已改」）、消费者清点表、全部测试实跑输出。

## §6 不变量（违反 = 施工失败）

**INV-1 零写入不变量（验证/准入工具）** — 所有 A-1a 检查器、admission 仪器与状态一致性测试，运行前后 `tasks/` 与 `receipts/` 的**文件集合、sha256、size、mtime_ns 全部相同**。
**INV-2 单调性不变量** — A-1a **不得**把任何既有 REJECT 或 HOLD 自动降级为 eligible；只允许消除「`executing` 不在 canonical statuses」这一**特定语义 blocker**，其他 blocker 的 severity 与结论不得被间接降低。
**INV-3 反向映射禁止** — 内部模型与对外报告不得把 canonical `executing` 无条件转换为 `running`；若存在显式 legacy wire adapter，须被**隔离、显式命名**，并有单独 fixture 证明其不污染内部 canonical state。
**INV-4 消费者完整性** — 消费者清点表中每个命中必须有处置：`changed` / `legacy-boundary-exception` / `not-a-state-reference` / `out-of-scope`。**任何未分类命中阻止验收。**

## §7 停车条件（9 条，逐字取自卡；命中即停）

1. 发现任何现有 active card 因 schema 变更无法读取 → 停（输出 blocked）
2. 任何实现要求修改既有 card / receipt 或迁移 lane → 停（输出 blocked）
3. revision 语义需要替历史卡自动补值 → 停（属 A-1b 且被明令禁止）
4. 需要连接 Cursor、启用派发或写业务域 → 停（输出 awaiting_approval）
5. 若 `ready` 卡归属必须由本卡裁定而 owner 尚未裁定 → 停并 HOLD（见 owner_rulings_pending R1）
6. 若契约 hash 变更未被 owner 在批准时书面确认 → 停（契约冻结将被打破，须显式确认）
7. 若发现契约/代码/磁盘三方对 active state 的解释无法用单一模型表达 → 停并回报，不得静默默认
8. 若消费者清点发现**另一个写入 `running` 的活跃路径** → 立即停止并报 awaiting_approval
9. 若发现外部接口的 wire compatibility 需要改变、而其消费者/协议未清楚界定 → 停止并报 awaiting_approval，**不得在 A-1a 中猜测协议兼容策略**

## §8 明确禁止

- `control_plane/contracts/`
- `control_plane/runtime/`
- `control_plane/backups/`
- `control_plane/receipts/`
- `tests/`

**允许**（`allowed_paths`）↑　**禁止**（`allowed_paths_denied`）↓
- control_plane/tasks/ (任何 lane；本卡不得新增、移动、改写任何卡)
- control_plane/queue/
- output/
- data/
- holdings / trading / scoring_math / production_scheduling / publish_policy 相关任何路径

另：**严禁**改写 / 移动 / 删除任何**既有卡与回执**；**严禁**由 Hermes 施工；**严禁**借 A-1a 夹带 A-1b / B-1 / B-3 / C-1 / D-2 任何内容。

## §9 收尾与回报

1. 回执落 `control_plane/receipts/POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_receipt.md`，登记契约新旧 hash 双值与逐条取证。
2. 回报 Hermes 一次（只读核验）：Hermes 将复核 ① 契约新 hash ② `tasks/` + `receipts/` 指纹（除本卡落位外）③ 测试实跑 ④ INV-1 零写入 ⑤ 清点表完整性，**通过后**才由 owner 决定下一步（A-1b 是否签发）。
3. **Hermes 不施工、不代批、不改卡。**

## §10 自引用与更正记录

- 本件**不记录自身 sha256**（避免自引用）；其哈希由清单 §10.9 登记。
- **§更正记录 C（时间戳）**：A-1a DRAFT（`f59c6af53aec0c352e93dc78fd34d68804f2c361f5e64c809f3d8a98cc46dca7`）内 `updated_at`/`status_history` 含**起草期构造、未取自系统时钟**的时间戳（`2026-09-27T20:40:00+08:00`，大于当时时钟）。**草案原文不改**（保其已登记 hash 有效）；本 FINAL 卡与授权登记件已改用实际时钟（2026-09-27T20:10:28+08:00），并在卡 `status_history[].at_correction` 与 `timestamp_correction_note` 显式披露。

## §11 执行人变更（owner 裁定 · 2026-09-27）

> **原话（逐字）**：说了cursor要到10/2 才可用，这之前你可以代为执行

- 本交接件的**执行方由 Cursor 改为 Hermes**（至 2026-10-02 之前）。上文 §0/§1–§10 的**施工内容、顺序、不变量、停车条件一字未改**，仍然有效。
- **§8「严禁由 Hermes 施工」被本裁定取代**（原文保留，作 superseded 存档）。依据：task schema `permitted_execution_agents` = Hermes 或 Cursor。
- **§2 契约锚点表、§5 承诺**不变。10-02 起 Cursor 若接手，以 **Hermes 已出具的回执**为准，不重跑施工。
- 本件 §0 描述「交付 Cursor」的措辞按本裁定读作「交付执行人（Hermes）」。
