# POLARIS A-1a 验收证据（ACCEPTANCE EVIDENCE）

| 字段 | 值 |
|---|---|
| artifact_kind | `EVIDENCE_ONLY` |
| authority | owner-authorized execution evidence — **A-1a 最小施工授权**（2026-09-27，`agent.log:11583` = 20:48:22；有效期 7 天，`expires_at = 2026-10-04T23:59:59+08:00`） |
| enforcement_status | **audit-only**：本件不派发、不放行、不改权限、不构成 A-1a 之外的任何授权 |
| **freeze_integrity** | 🔴 **DEVIATED — 已按 §9.2 deviation_rule 停车并报 `awaiting_approval`**（见 §7） |
| executor | **Hermes**（代 Cursor 施工，至 2026-10-02） |
| 施工范围 | 卡 `authorization_required` 三条 allowed 的 **最小施工**（停写封锁 + 可证伪测试已在 A-1c 落）+ **acceptance #4 三文件子范围** |
| 施工日 | 2026-09-27（全部改动落于 21:00–21:10 CST 窗口） |

> **本件的定稿状态**：A-1a **5 项改动面已落地且全部实测通过**（§1–§4），但 `tests/` 冻结基线在施工窗口内出现**外部写入者**造成的 1 处 sha256 偏离（§7）⇒ 按 `POLARIS_TESTS_FREEZE_MANIFEST_20260927.json` 的 `deviation_rule` **立即停车、报 `awaiting_approval`**，**未静默重取基线**。故本件为「**施工完成 + 冻结偏离待裁**」，**不是**无保留验收通过。

## 1. 改动面（5 项，全部在授权范围内）

| # | 文件 | 前 | 后 |
|---|---|---|---|
| 1 | `control_plane/contracts/task_lifecycle_contract.json` | 3,848 B / `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` | **8,691 B / `21536cb0c9b23ea0808e7bfef7c540bcdd54e838e095456d666189fd33a96575`** |
| 2 | `control_plane/check_task_archive_consistency.py` | 旧版（`canonical_dirs` 5 项、无 legacy/held 解释） | **19,802 B / `a958bd0b86df14e545620384ad341f7b48bf321bafc266139c6cb64845c5aad2`** |
| 3 | `control_plane/check_task_admission_readonly.py` | 旧版（`ACTIVE_STATUSES` 硬编码、`status_not_canonical` BLOCKER） | **15,174 B / `d737fdf7186e3dd93f8739df0b2c9b668f9f17837e73ee1996870daacf56ff1e`** |
| 4a | `control_plane/runtime/queue_lifecycle_inventory.py` | `'IN_PROGRESS': 'running'` | **`'IN_PROGRESS': 'executing'`** — 6,716 B / `68fbee5de48d2b52d273a2a8e3c90716c2180386073f4dc11a004e5bb85394ca` |
| 4b | `control_plane/runtime/queue_lifecycle_metadata_correction.py` | `'IN_PROGRESS': 'running'` | **`'IN_PROGRESS': 'executing'`** — 5,554 B / `bf3a5f3422efb5f213494a994f5a917c27e044a113cb9da07e93f126514b01df` |
| 4c | `control_plane/runtime/polaris_bridge_service.py` | 已是 `'IN_PROGRESS': 'executing'` | **未动** — 70,438 B / `bd7dbf594e8d815744f2252ce718049f2eac13e180ea5bcdd9cc7fc00ee81fcd` |
| 5 | `control_plane/runtime/check_lifecycle_canonicalization_readonly.py` | 不存在 | **新建，非-tests 控制面自检** — 21,535 B / `496c575464e0b3ed98591d8671a5b33d302a15e141cc2c2603f7a665da7ddb13` |

**契约失效已按 owner 书面确认执行**：`0b873e86…b40e` 作废，新契约自带 `supersedes`（含旧全值 sha256 / 旧字节数 / 原因）与 `authority` / `enforcement_status`。

### 1.1 契约新语义（before → after，逐键已回读核验）

| 键 | before | after |
|---|---|---|
| `canonical_statuses` | `pending/running/completed/awaiting_approval/failed` | **`pending/executing/completed/awaiting_approval/failed`** |
| `active_statuses` | 无 | **`["executing"]`**（唯一 canonical active） |
| `writable_statuses` | 无 | **`["executing"]`**（唯一写目标） |
| `legacy_statuses` | 无 | **`["running"]`** + `legacy_status_policy.running = {class: legacy-readonly-input, writable: false, canonical_equivalent: executing, detection_input_only: true}` |
| `held_statuses` | 无 | **`ready` = {admission: HOLD, unresolved: true, finding_code: admission_held_unresolved, durable: false, scope: A-1a transition period, never_becomes_active_without: 受控 dispatcher path}** |
| `canonicalization` | 无 | `canonical_active_status: executing`｜`canonical_writer: control_plane/runtime/polaris_queue_runner.py`（D2 声明）｜`reverse_mapping.executing_to_running = forbidden-unconditionally`｜`legacy_wire_exception`｜`external_contract_change_requires_approval`｜`stop_rule` |
| `write_authority.status_authority` | “dispatcher **or** receipt writer” | **受控 dispatcher path 唯一**；`receipt_writer` 只记录证据（**不得创造/回写/重开 `executing`**）；`authority_source_note`：bridge/dispatcher **不是** owner 授权来源 |
| `checker_alignment.canonical_dirs` | 5 项（缺 `executing`／`ready`） | **7 项**（含 `executing`、`ready`，与实际 lane 对齐） |
| `allowed_transitions_legacy_keys` | 无 | `["running"]`（legacy 迁移键单列，不与 canonical 混列） |

## 2. 实测结果（改动后）

| 检查 | 前 | 后 |
|---|---|---|
| admission sweep | **4 BLOCKER** / 25 WARN | **0 BLOCKER / 1 HOLD / 25 WARN** |
| 其中 `status_not_canonical` | 3× `executing` + 1× `ready`（皆 BLOCKER） | 3× `executing` **消解**（已 canonical）；`ready` → **`admission_held_unresolved`（HOLD，显式 unresolved）** |
| archive consistency | card 扫描 15 张 | **17 张**（纳入 `executing`/`ready`），issue 33 warn / **0 blocker**，契约已加载 |
| `tests/`（目录级） | 360 passed | **368 passed / 0 failed**（+8 为外部写入者新增用例，非 A-1a 所写） |
| 全仓 pytest | — | **885 passed / 2 failed** |
| 新自检 | — | **0 BLOCKER / 0 WARN，exit 0**（INV-1…INV-4 全绿） |

**2 例失败与 A-1a 无关（已取证）**：`test_score_history_originals_unchanged`、`test_real_repo_production_files_untouched` 均断言 `data/rec_backfill_topN.csv 已被改动`；该文件 mtime = **2026-09-26 21:24:06**，**早于**本次施工 ⇒ 数据层既有漂移，与本改动面无因果。

## 3. 不变量证据（新自检 stdout 逐行）

```
canonical         : ['pending', 'executing', 'completed', 'awaiting_approval', 'failed']
active / writable : ['executing'] / ['executing']
legacy (readonly) : ['running']
held (unresolved) : ['ready']
canonical writer  : control_plane/runtime/polaris_queue_runner.py
INV-1 zero-write  : tasks 27 files, receipts 66 files, unchanged=True
INV-3 no reverse  : 0 hit(s); alias targets {'IN_PROGRESS': ['executing'], 'EXECUTING': ['executing'], 'RUNNING': ['executing']}
INV-3 buckets     : {'queue_lifecycle_inventory.py:IN_PROGRESS': 'executing', 'queue_lifecycle_metadata_correction.py:IN_PROGRESS': 'executing'}
INV-4 consumers   : 6 declared present, 0 undeclared
cards active      : 3 {'executing': 3}
findings          : 0 BLOCKER / 0 WARN
```

- **INV-1 零写入**：`tasks/` 27 文件、`receipts/` 66 文件，进程内 before/after 指纹一致（`unchanged=True`）；卡一律 `'r'` 打开；无卡/回执/queue/lane 被写、移动或删除。
- **INV-2 单调性**：`executing` 唯一 canonical active + 唯一写目标；`running` 声明 legacy+readonly；canonical ∩ legacy = ∅；active/writable ⊆ canonical；`status_bucket_mapping` 覆盖 canonical ∪ legacy。
- **INV-3 反向映射禁止**：3 个归一化消费者中 `executing → running` **0 命中**；别名目标收敛为 `IN_PROGRESS/EXECUTING/RUNNING → executing`。
- **INV-4 消费者完整性**：声明的 6 个消费者全部存在，**0 未声明**。
- HEAD `9c8a3899479e69f5d8b45bf2f1f3cb7a663ed1a3` **未动、未 commit、未 push**；`tasks/` 18 卡 / `receipts/` 66 件与基线同。

## 4. 三张活跃 `executing` 卡只读冻结证据（只读，未迁移）

| lane | 卡 | 字节 | sha256（前 16） | revision | authorization 块 | execution_authorized |
|---|---|---|---|---|---|---|
| `executing` | `20260926_polaris_control_panel_v1c_agent_slots.json` | 7,994 | `d67c930c475b1f3c` | `None` | **无** | `False` |
| `executing` | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json` | 5,396 | `d1b4e310371eb989` | `None` | **无** | `False` |
| `executing` | `POLARIS-P1-EXECUTOR-ADAPTERS-V0.json` | 4,411 | `0083628c910bfb1b` | `None` | **无** | `False` |

A-1a **只让契约与消费者承认它们已经存在的状态事实**，**未迁移、未改写、未补授权**；三卡仍各自报 `authorization_missing_on_active_card`（WARN，25 WARN 中 3 条）。

## 5. 施工后仍待 owner 裁定

1. `tests/` **冻结偏离处置**（见 §7）——偏离由**外部写入者**造成，非 A-1a；按规则已停车，待 owner 裁定：接受偏离并记录 / 令外部写入者回退 / 重取基线（**须 owner 明示，施工方不得自行重取**）。
2. **`tests/` 冻结的物理方式**（只读挂载 / `chmod` / 独立 worktree / 明示「冻结仅约束 Hermes」）——现有冻结为**施工期一致性护栏**，不改文件权限、不建锁（登记 §9.2）。
3. **E5 冻结独立授权 + 签名卡**（Perplexity 支持候选 B「改只报告」，另立 `POLARIS-E5-METADATA-CORRECTION-REPORT-ONLY-V1`；见清单 §10.17.6）——**本轮未动 E5**。
4. **落位/入账**：继续「两笔、本地、原子、不单方面提交、不 reset、不 push」；owner 睡眠期间**只准备 staged manifest，不 `git add` / commit**（清单 §10.17.7）。
5. **D-2 口径**（甲已撤回，乙/丙待裁）。

## 6. 范围合规声明

写入面 = `control_plane/contracts/`、`control_plane/runtime/`、`control_plane/check_task_*.py`（契约 checker，属 owner 授权范围第 2 项）、`control_plane/reports/`（L5 证据层，卡外惯例，与 A-1c 一致）、`control_plane/registry/`（登记）。
**未触碰**：`holdings`、`trading`、`scoring_math`、`production_scheduling`、`publish_policy`、`data/`、PIT 快照、`chain.jsonl`、`SINGLE_AUTHORITY.md`；**未执行**交易、持仓、评分、行情、发布、生产调度、外部网络调用、桌面 UI 自动化；**未**派发新任务、未接通 Cursor、未改卡为 `executing`、未迁移既有卡、未动 E5、未 `git add`/commit/push。

## 7. 停车报告（STOP — `awaiting_approval`）：`tests/` 冻结偏离

**规则原文**（`control_plane/registry/POLARIS_TESTS_FREEZE_MANIFEST_20260927.json` → `deviation_rule`）：

> A-1a 施工期间 tests/ 任一文件 sha256 偏离本基线 ⇒ 立即停车并报 awaiting_approval（不得静默重取基线）

**基线**：`frozen_at = 2026-09-27T20:57:30+08:00`｜17 文件｜405,023 B｜`combined_sha256 = b013bec50d2b905f…`｜`latest_mtime_at_freeze = 2026-09-27T20:48:47+08:00`｜manifest 自身 sha256 = `da41155b4c96bb936fb46af9c547d156104cdd99f8d80fee583cc2da8a1e46b7`

**偏离比对（16/17 一致，1 处偏离）**：

| 文件 | 基线 sha256 | 当前 sha256 | 当前 mtime | 判定 |
|---|---|---|---|---|
| `tests/test_factor_discovery_no_lookahead.py` | `e5edfd3255e2…` | `d0f80906637b…` | **2026-09-27 21:07:12** | 🔴 **偏离** |
| 其余 16 项（含 3 份 `fixtures/`） | — | — | — | ✅ 逐字节一致 |

**新增未声明文件**：`tests/**/*.py` 中不在 manifest 内者 = **0**（`__pycache__/*.pyc` 不在冻结面，20:58:53 生成的是缓存，非源文件）。

**归因（已取证，非 A-1a）**：
- 该文件在**冻结前**已于 20:48:47 被同一外部写入者改动过一次（manifest 的 `latest_mtime_at_freeze` 即该时刻）；
- A-1a 施工写入面 = `contracts/` + `runtime/` + 契约 checker，对 `tests/` 写入 **0 字节**（`git status` 中 A-1a 相关条目无 `tests/`）；
- 故偏离属**并发外部写入者**，但按规则**无条件触发停车**，故照规则执行。

**已执行的停车动作**：① **停止 A-1a 段一切后续施工**（`change_plan` 剩余项、E5 任何动作、commit、Cursor 接通一律不做）；② **不静默重取基线**（当前 35 文件 / 1,545,749 B / `c3c3935b3ea8ec86a64f9bcc2316d7c4cc0d781e058192486f3bd9f4e1faa18e` 仅为**偏离记录**，**不构成新基线**，亦未被写回 manifest）；③ 本件与登记件均显式标注 `awaiting_approval`；④ 交 owner 裁定（owner 当前睡眠，Perplexity 为 `PROPOSAL_ONLY`，无权批准）。

**未受影响的部分**：A-1a 的 5 项改动面**不依赖** `tests/` 内容（已预检：`tests/` 对契约内容零依赖），且 `tests/` 目录级复测仍 **368 passed / 0 failed**；偏离文件属另一业务面（factor discovery 前视检测），与本改动面无交集。

---

（本件为施工期取证件；如需更正／追加，另出只增不改的更正记录，不回改本件正文。）


---

## §WAVE-3 A-1a 第三波施工补遗（n=9 / n=10 / n=11）— 2026-09-27 追加
- **本补遗为追加**：上文原有内容**逐字节未改**（前缀校验见本轮报告）。
- **落地面**：`control_plane/runtime/` 4 文件；**零 `tests/` 写入**（`tests/` 冻结令遵守）。
- **n=9**（`polaris_executor_adapters.py`）：`_normalize_poll_status()` 出站反向映射 `executing → 'running'` **已消除**（`:40/:41` → `return 'executing', …`，前置 4 行注释声明 `running` 为 on-disk legacy 只读拼写）。**实测**：该文件 `'running'` 字面量 **0 命中**。
- **n=10**（`polaris_bridge_service.py`）：`CARD_LANES` / `LANE_STATUS` / `LANE_CARD_STATUS` 的 `running` 保留为**只读遗留读取项**并加注释（canonical 活跃可写状态＝`executing`；两映射只向 `executing` 收敛；本模块无写 `tasks/running/` 路径）；`:1507` cancel-intent lane 判定加注释（成员关系只读、不授权写该 lane）。**实测**：写动词 ∧ `running` **0 命中**。
- **n=11**（`polaris_dashboard.py` + `polaris_dashboard.validation_probe.py`）：`TASK_STATUS_ALIASES['running']` `'ACTIVE' → 'LEGACY_READONLY'`（`executing` 仍 `ACTIVE`）；`lane_order` 与 `render_badges.order` **追加** `LEGACY_READONLY`（尾部，不邻接 `ACTIVE`）；`status_class()` 显式分支「legacy `running` 永不呈现为当前活跃」⇒ 徽标 / 计数器 / 筛选器 / 路径展示**均不再把 `running` 计入 active**。
- **不变量复测**（`runtime/check_lifecycle_canonicalization_readonly.py`）：**exit 0**；INV-1 零写入（tasks 27 / receipts 66 `unchanged=True`）｜INV-2 单调｜INV-3 反向映射 **0 命中**｜INV-4 消费者 **6 声明 / 0 未声明**；findings **0 BLOCKER / 0 WARN**。
- **回归**：目标子集 **205 passed**；全仓 **892 passed / 2 failed** —— 2 失败经取证＝`data/rec_backfill_topN.csv`（mtime 2026-09-26 21:24:06）与 `output/paper_ab_picks.csv`（mtime 2026-09-23 18:05:50）两份 **score-history 冻结基线漂移**，**均不在 `allowed_paths`、非 A-1a 改动面**，本轮未触碰。
- **未施工项**：`change_plan[12]`（n=13，`tests/` 新增回归文件）**受「`tests/` 施工前冻结」约束未施工**，待 owner 裁。
- **状态**：`implementation_scope: completed（除 n=13）` / `technical_acceptance: provisionally_satisfied` / `overall_task_state: awaiting_approval` / `blocking_reason: tests_freeze_manifest_deviation（已裁定为「接受并记录」）+ change_plan[12]_pending_owner_ruling` / `attribution: external_writer_unconfirmed; A-1a write-surface excluded tests/**。

### §WAVE-3.1 `tests/` 冻结面复验（施工后 · 逐文件对 manifest）
对 `control_plane/registry/POLARIS_TESTS_FREEZE_MANIFEST_20260927.json`（`4,484 B / da41155b4c96bb93…`，`frozen_at` 未变、**未重写**）内 **17** 个冻结文件逐一对表实测 sha256：

- **偏离数 = 1**，且**仅为已裁定接受的那一项**：`tests/test_factor_discovery_no_lookahead.py`
  - 冻结基线：`e5edfd3255e2441ae5129fa8551c9832a2867ac046bcfdf4489c7a05efb569c4`
  - 当前实况：`d0f80906637b31c04d56da97ca94e0d3d284cdfa54e31420b558a3e466a7a200`
  - 归因：外部写入者（mtime **2026-09-27 21:07:12**）；owner 已裁**接受并记录、不回退、不重基**。
- **其余 16 个文件逐字节一致；无新增 `.py`** ⇒ **第三波施工对 `tests/` 写入 0 字节**，`deviation_rule`（「施工期间任一文件偏离 ⇒ 立即停车报 `awaiting_approval`」）的**新触发为 0**。
- **未重取基线**：manifest `combined_sha256` 与 `files[]` 保持冻结时原值。
- **残留（不主张验收成立）**：若外部写入者继续改动 `tests/`，偏离仍会累积；在任何后续施工前须**重新裁定冻结面**（或由 owner 明确以 `runtime/check_lifecycle_canonicalization_readonly.py` 为等价回归载体）。
- **生成面残留（未处置）**：`polaris_dashboard.state.json` / `polaris_dashboard.static.html` 等**派生展示产物**本轮**未重生成**（避免新增写面）；下一次计划内 dashboard 运行会按上述 `LEGACY_READONLY` 语义重算。
