# E5 只读影响评估 · `queue_lifecycle_metadata_correction.py`

> **artifact_kind**: `EVIDENCE_ONLY`　|　**produced_at**: 2026-09-27T20:51:02+08:00（真实时钟读取）　|　**produced_by**: Hermes（小7）
> **authority**: owner 逐字指令「**E5 先做只读影响评估**」—— 真实到达时刻 `~/.hermes/logs/agent.log:11583` = **2026-09-27 20:48:22**（系统日志，非自设值）
> **登记**: `control_plane/registry/POLARIS_A1A_OWNER_AUTHORIZATION_20260927.md` §8.1-3

## §0 方法论与零写入声明

- **全只读**。**未执行该脚本本体，连 `--dry-run` 亦未运行** —— 理由：该脚本**每次运行都会写 `queue_lifecycle_metadata_correction.report.json` 产物件**（`:142`，与是否有候选无关）⇒ 执行即写入，超出只读授权。本报告的一切判定取自**源码逐行取证** + **在内存中复刻 `should_autofix()` 纯逻辑**（逐行等价，不落盘）。
- **零写入**：未改 E5 一字｜未改任何任务卡｜未改 receipt｜未改 inventory｜未动 backups｜未 commit。

## §1 标的身份

| 件 | 路径 | 体量 | sha256 |
|---|---|---|---|
| **E5 本体** | `control_plane/runtime/queue_lifecycle_metadata_correction.py` | 5,360 B / 149 行 | `325df1280625e6cbac1c6b3b02f104ac15813101fc26d5c9cd20e26fb985ccd9` |
| 只读输入（E4 产物） | `control_plane/runtime/queue_lifecycle_inventory.json` | 7,724 B | `c09d33383aff805a3f5e8ac11b11d8eb4e131b6be5e829facb6e2112da1f3068` |
| E5 运行产物件 | `control_plane/runtime/queue_lifecycle_metadata_correction.report.json` | 4,075 B | `eec682402d86de65a79078b0975be6101155895c9b57c585dc834a8ca1e1e1e0` |

运行产物件实测：`mode=apply`｜`generated_at=2026-09-26T13:19:43+00:00`｜`summary = candidate 4 / skipped 1 / applied 4`。

## §2 能力面（代码级，逐行取证）

| 项 | 取证 |
|---|---|
| **唯一任务卡写点** | `:82` `dump_json(task_path, after)`（经 `apply_fix()` `:62` 调用，`--apply` 时 `:125` 触发） |
| 被写卡字段（7 项） | `:66` `id`｜`:67` `status='COMPLETED'`｜`:68` `bucket='completed'`｜`:69` **`task_mode='EXECUTION_AUTHORIZED'`**｜`:70` **`execution_authorized=True`**｜`:71` `updated_at`｜`:79/:81` `metadata_corrections[]` 追加 |
| **授权性字段** | **2 个**：`task_mode`、`execution_authorized`（硬编码为「已授权」）⇒ 与 C-A1b-3 定性一致 |
| 运行产物写点 | `:142` `dump_json(REPORT_PATH, report)` —— **每次运行必写**（含 dry-run） |
| 触发入口 | `argparse` `:103` `--apply`；无该旗标＝dry-run（不改卡，**仍写产物件**） |
| 安全闸 `should_autofix()` | `:45` 仅当 error 码**恰为** `{'status_bucket_path_mismatch'}`｜`:53` 仅当 path 在 `tasks/completed/` ∧ `normalized_status=='PENDING'` ∧ `execution_authorized is False`｜`:56-57` `awaiting_approval` + `EXECUTION_AUTHORIZED` + `True` ⇒ **明确拒绝**（`requires_manual_decision_active_semantics`） |
| **lane 语义** | 只改卡内 `bucket` **字段值**，代码**无 move / rename / 目录写** ⇒ **不迁移任何 lane** |
| 调用依赖 | 候选集完全由 E4 的 `queue_lifecycle_inventory.json` 决定 |

## §3 历史写入实测（4 卡）

写入时刻（全部同一批）：**2026-09-26T13:19:43+00:00** ⇒ **2026-09-26 21:19:43 +0800**。

| task_id | 文件 | 体量 | sha256（现盘） | 现值（task_mode / execution_authorized） | corrections 时刻 | receipt 关联 |
|---|---|---|---|---|---|---|
| `20260923_control_plane_consistency_gate_review` | `20260923_control_plane_consistency_gate_review.json` | 5,626 B | `85829577fb8d1cf90aa9cd7db5fce7ead05937b73d62965dd435ce9f62de96fb` | EXECUTION_AUTHORIZED / `True` | 2026-09-26T13:19:43+00:00 | 4 件 / 44,788 B |
| `20260923_fix_c13_b_acceptance_review` | `20260923_fix_c13_b_acceptance_review.json` | 4,113 B | `b8cf5168a0518051add4d1bba678f3b1d840d3c27e362df5eb4c2a930a771305` | EXECUTION_AUTHORIZED / `True` | 2026-09-26T13:19:43+00:00 | 4 件 / 39,091 B |
| `20260923_fix_c13_b_hermes_proposal` | `20260923_fix_c13_b_hermes_proposal.json` | 12,222 B | `35a79a9345de3f990f6f619b5d7d2b3e0d1abe449a61ed36ee20fc7065f9d022` | EXECUTION_AUTHORIZED / `True` | 2026-09-26T13:19:43+00:00 | 4 件 / 44,603 B |
| `20260923_fix_c13_b_proposal` | `20260923_fix_c13_b_proposal.json` | 11,966 B | `fc728f85e7ceb5b3fd30895a56a825f1a5a7fe79e9fa9a18304b562715873ca4` | EXECUTION_AUTHORIZED / `True` | 2026-09-26T13:19:43+00:00 | 5 件 / 49,507 B |

**写入前 → 写入后（取自 E5 自留产物件 `applied_fixes`）**：

| task_id | 写入前 | 写入后 |
|---|---|---|
| `20260923_control_plane_consistency_gate_review` | `pending` / `bucket=None` / `READ_ONLY` / `authorized=False` | `COMPLETED` / `completed` / **`EXECUTION_AUTHORIZED`** / **`True`** |
| `20260923_fix_c13_b_acceptance_review` | `pending` / `bucket=None` / `READ_ONLY` / `authorized=False` | `COMPLETED` / `completed` / **`EXECUTION_AUTHORIZED`** / **`True`** |
| `20260923_fix_c13_b_hermes_proposal` | `pending` / `bucket=None` / **`PROPOSAL_ONLY`** / `authorized=False` | `COMPLETED` / `completed` / **`EXECUTION_AUTHORIZED`** / **`True`** |
| `20260923_fix_c13_b_proposal` | `pending` / `bucket=None` / **`PROPOSAL_ONLY`** / `authorized=False` | `COMPLETED` / `completed` / **`EXECUTION_AUTHORIZED`** / **`True`** |

**最重的一处**：2 张原 `task_mode=PROPOSAL_ONLY`（**提案件**）被翻成 `EXECUTION_AUTHORIZED` + `execution_authorized=True` —— 提案语义被赋予执行授权语义，且**无 owner 授权记录**。4 卡均另配 `__HISTORICAL_METADATA_CLOSEOUT.md` 回执。

## §4 可达性

- **调度器：无。** 实测 `crontab -l` 与 `~/Library/LaunchAgents` 均无涉及本脚本的条目。
- **引用命中 39 条**（`control_plane/`、`tests/` 内 `.py/.json/.md/.sh`），逐类：4 条为被写卡自记的 `metadata_corrections`｜2 条脚本自身｜1 条 receipt｜2 条 `polaris_dashboard.state.json`｜1 条 A-1c policy｜4 条 A-1B/A-1C 档案｜其余为文档/证据引用。**未发现 import 或 subprocess 调用该脚本的代码**（表述范围限上述目录与后缀）。
- ⇒ 当前是**人工 CLI 触发工具**，非自动调度；但**任何有 shell 权限者一条命令即可触发写入**；其「再写窗口」由 E4 inventory 的刷新时机决定。

## §5 是否还能再写（只读复刻判定）

以当前 inventory（12 卡｜`generated_at=2026-09-27T04:11:17+00:00`）**在内存中复刻 `should_autofix()`**：

- **会改的卡 = 0**（4 张已被它自己改完，profile 已空）
- **仍属 error 但被安全闸拒改 = 3**：`CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES`、`20260926_polaris_control_panel_v1c_agent_slots`、`CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA`（均 `non_target_error_mix`）

**结论**：**能力面未失效，只是当前数据窗口无靶。** 只要 E4 再次产出「`tasks/completed/` 下 `status=PENDING` 且 `execution_authorized=False`」的卡，`--apply` 会**再次**改写授权性字段。另：**产物件每跑必写**，与有无候选无关。

## §6 与 A-1a internal normalization 的区别（关键判据）

| 维度 | E5 | A-1a acceptance #4 |
|---|---|---|
| 作用对象 | on-disk **任务卡字段** + runtime 产物件 | 三文件内**状态词表语义**（`IN_PROGRESS`→`executing`） |
| 是否写授权性字段 | **是**（`task_mode` / `execution_authorized`） | 否 |
| 是否改目录 lane | 否（仅 `bucket` 字段值） | 否 |
| 与 A-1b 关系 | **直接冲撞**（无授权翻转授权态） | 间接（消费端词表对齐） |

⇒ **E5 的冻结/禁用不属 A-1a 子范围**，须**独立**授权。本轮**只**出只读评估。

## §7 风险定级与候选处置（三选，留 owner 裁 —— 本报告不擅自选）

- **风险 = 中**。可达但无调度；当前无靶。但：① 一句话即可改写授权性字段；② 其安全闸以 `execution_authorized is False` 为入口条件 ⇒ **恰好命中「尚未被授权」的卡**，方向与治理意图相反。
- **候选 A（不动）**：登记为 legacy 工具 + 文档警示。最小动作，但反方向闸门仍在。
- **候选 B（改「只报告」）**：去掉写卡能力，保留 dry-run 报告。属**施工**，须单独授权 + 卡。
- **候选 C（物理隔离/停用）**：改权限或移出 `runtime/`。侵入最大，不建议先做。
- 参考：Perplexity（总指挥）§10.14.3-3 主张先出本评估，再由 owner 判是否另设「E5 legacy metadata writer isolation」卡。

## §8 本轮未做

未执行脚本（含 `--dry-run`）｜未改 E5 一字｜未改 4 张卡｜未动 receipt｜未动 inventory｜未处置 backups｜未 commit｜未作任何冻结/禁用/权限变更。

（本件为只增不改交付物；后续修订另立 §或另立件。）
