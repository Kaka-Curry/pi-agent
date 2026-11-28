# POLARIS A-1C — WRITER INVENTORY（只读·证据件）

- **artifact_kind**: EVIDENCE_ONLY
- **stage**: A-1c（`POLARIS-A1C-DISPATCHER-PATH-AUTHORITY-V1`）acceptance #1 `writer_inventory`
- **produced_at**: 2026-09-27T20:38+08:00（真实时钟两次读取：`20:38:02` / `20:38:57`；本件落盘 mtime 20:38:5x）
- **produced_by**: Hermes（owner 2026-09-27T20:26:21+08:00 授权代 Cursor 执行，至 10/2）
- **scope**: 全仓 `control_plane/**/*.py` 静态扫描 + 逐点人工核对；**只读，未写任何被盘点文件**
- **method**: 以「能写任务卡/任务 lane 的原语」为探针（`shutil.move(` / `os.replace(` / `os.rename(` / `.rename(` / `sync_card_status(` / `write_text(` / `json.dump(` / `open(...,'w')`），并要求命中行 ±3 行窗口内出现 lane 记号（`tasks/`、`paths.pending|running|completed|failed|awaiting_approval`、`queue/`）；再对每个命中点读函数体确认「是否真的写」。`control_plane/backups/` **排除**在活体盘点外、单列 §4。
- **no-credential statement**: 本件未读取任何凭证类配置取值。

---

## §1 写作点全表（活体·实测）

| id | 文件:行（post-A-1c 实测） | 原语 | 目标 lane | 写入的状态字段 | 入口函数 | 调用者 / 可达性 | 授权前置 | 卡内编号 |
|----|--------------------------|------|-----------|----------------|----------|-----------------|----------|----------|
| W1 | `control_plane/task_dispatcher.py:806` | `shutil.move(str(card_path), str(running_file))` | `tasks/running/` | 物理移卡（lane 变更） | `dispatch_card()` step (3) | bridge `:1168` → `dispatch_entrypoint`；CLI `main()`→`dispatch_pending():765`（逐卡 `:759`） | **A-1c gate（已落）**：`:799` `decide_running_lane()` 裁定非 `permitted` 即拒绝 | **E1** |
| W2 | `control_plane/task_dispatcher.py:809` | `sync_card_status(running_file, STATUS_RUNNING, …)` | `tasks/running/` | `status="running"` + `status_history` | `dispatch_card()` step (3) | 同 W1 | 同 W1（同一 gate 之后，W1 被拒则不可达） | **E1** |
| W3 | `control_plane/task_dispatcher.py:570` | `shutil.move(str(card_path), str(archived_path))` | `tasks/completed|failed|awaiting_approval` | 物理移卡（lane 变更） | `archive_card()` | `dispatch_card()` step (1)/(2) fail-safe 归档 | **无前置**（**故意保留**：fail-safe 归档语义，A-1c 不封） | E1 同源 |
| W4 | `control_plane/task_dispatcher.py:563` | `sync_card_status(card_path, status, reason, authority)` | 同 W3 | `status` + `status_history` + `status_authority` | `archive_card()` | 同 W3 | 无（`(1)(2)` 归档） | E1 同源 |
| W5 | `control_plane/task_dispatcher.py:487` | `os.replace(str(temporary), str(card_path))` | 卡原址（原子改写） | 整卡 JSON 重写 | `sync_card_status()` 助手 | W2 / W4 共用 | 无（助手无闸，闸在调用点） | E1 同源 |
| W6 | `control_plane/hermes_dispatcher_bridge.py:1128` | `card_path.write_text(json.dumps(card…))` | `tasks/pending/`（**入口落卡**） | 卡 JSON 落盘 | bridge 入站 staging | 生产入口（bridge CLI） | **无**（staging 在派发之前；A-1c 范围只封 `running` 写入） | **E2** |
| W7 | `control_plane/runtime/polaris_queue_runner.py:85`（助手 `move()` 定义 `:65`） | `card['status']=status; card['bucket']=status; card.setdefault('status_history',[]).append(...)` + 落盘 | `tasks/executing/`（另可 `pending`/`blocked`/`awaiting_approval`，`:74`/`:83`） | `status`/`bucket`/`status_history`/`runner_lock` | `move()` | `polaris_queue_runner` 主流程 | 政策 `evaluate_task()` 决定（`auto_execute` 才写 `executing`） | **E3** |
| W8 | `control_plane/runtime/queue_lifecycle_inventory.py:18` | 归一化映射（无写入，产出归一化结果） | `'IN_PROGRESS': 'running'` | — | 归一化表 | 报告/清点消费 | — | **E4** |
| W9 | `control_plane/runtime/queue_lifecycle_metadata_correction.py:33`（`dump_json`）→ 实写在 `:82` `dump_json(task_path, after)` | `path.write_text(json.dumps(data…))` | 卡原址（`tasks/completed/`、`tasks/awaiting_approval/` 内） | `status`、`normalized_status`、**`task_mode`、`execution_authorized`** | `main()` | 独立运行脚本（**历史已实写 4 张卡** = C-A1b-3） | **无 owner 授权记录**（A-1b R-A1b-1「乙」拟冻结，尚未实施） | **E5** |
| W10 | `control_plane/runtime/queue_lifecycle_metadata_correction.py:20` | 归一化映射 | `'IN_PROGRESS': 'running'` | — | 归一化表 | 同 W9 | — | **E5** |
| W11 | `control_plane/runtime/polaris_bridge_service.py:139-141` | 归一化映射 | `'EXECUTING'/'RUNNING'/'IN_PROGRESS': 'executing'` | — | 归一化表 | bridge service 读模型 | — | **E6** |

**结论：活体可达的 task-state writer 身份 = 4 个**（`task_dispatcher`＝E1｜`hermes_dispatcher_bridge` staging＝E2｜`polaris_queue_runner`＝E3｜`queue_lifecycle_metadata_correction`＝E5）；**未发现 E1–E6 之外的第三个（第四个）writer 身份** ⇒ 卡内 `stop_conditions[0]`（「发现除 E1/E3 外的第三个可达 task-state writer」）**未触发**。

## §2 A-1c gate 落点（施工后实测）

- gate 实现：`control_plane/task_dispatcher.py` 新增 `decide_running_lane()` + `LaneDecision`（frozen dataclass）；调用点位于 **`dispatch_card()` step (3a)，即 W1 之前**（W1 `:806` / W2 `:809` 之前）。
- 拒绝语义：**fail-closed**——政策文件缺失 / 不可读 / 不可解析 / 无准入项 / 非许可值，均判 `blocked`；拒绝时**不写任何文件**（W1/W2 均不可达），返回既有 `DispatchOutcome(status=blocked)`，CLI 退出码 **4**。
- 保留语义：`(1)(2)` 的 fail-safe 归档（W3/W4）**未动** —— 最小且精确的隔离。
- 两条生产入口同封：bridge `:1168` 与 CLI `:765`/`:759` 均经 `dispatch_card()`。
- 政策件：`control_plane/policies/polaris_dispatch_lane_policy_v0.json`（3,476 B / 48 行 / `dd283e087234025d8eb747074c1bf656b3a3e429f2d497b74fb0a5f2c0b2135d`），`lanes.running.decision = "blocked"`；重开须 owner 具名决定（`reopen_requires` 四项）。

## §3 lane 词汇分歧（实测·三套并存）

| 来源 | 词汇 | 与契约关系 |
|------|------|-----------|
| `control_plane/contracts/task_lifecycle_contract.json`（`:9-15`） | `pending / running / completed / awaiting_approval / failed` | **契约 canonical_statuses（权威文本）**；**无 `executing`** |
| `control_plane/runtime/polaris_executor_adapters.py:8` | `('pending','executing','awaiting_approval','blocked','completed')` | **第三套**：含 `executing`/`blocked`，无 `running`/`failed` |
| `control_plane/queue/`（磁盘 `inbox/ready/running/blocked/done`，E2 `:156` `QUEUE_LANES`） | `inbox/ready/running/blocked/done` | **另一套 wire 词汇**；`queue/running/` 现为空目录 |
| `control_plane/tasks/`（磁盘） | `pending/executing/ready/running/completed/failed/awaiting_approval` | 磁盘上**同时存在** `executing/`（3 卡）与 `running/`（仅 `.gitkeep`）；`ready/` 为 `derived_scheduler_views` |
| 归一化表 | E4/E5 → `'IN_PROGRESS': 'running'`；E6 → `'IN_PROGRESS': 'executing'` | **同一输入、两个互斥目标**（停车条件⑦的实体） |

## §4 活体之外：`control_plane/backups/`（风险已估，未动）

5 个备份目录、共 96 文件为历史 pre-image。与本阶段相关的只有两处：

| 备份件 | 内容 | 风险 |
|--------|------|------|
| `backups/execution_agent_envelope_v1/hermes_dispatcher_bridge.py`（＋`role_realign_v1/` 同名 1 份） | **未加 gate 的 bridge 副本** | **低**：A-1c gate 位于 `control_plane/task_dispatcher.py`，而该文件**没有任何备份副本** ⇒ 仅恢复 bridge 副本**不能**解除封锁 |
| `backups/{execution_agent_envelope_v1,role_realign_v1}/tasks__*` | 4 张卡的 pre-image 副本 | 低：非活体 lane、非 receipt |

**未处置、未删除、未修改**——仅登记。是否处置须 owner 裁定（A-1c 授权范围不含备份目录）。

## §5 卡内四条验收对照（本体）

| n | id | 状态 | 依据 |
|---|----|------|------|
| 1 | `writer_inventory` | ✅ 完成 | 本件 §1–§3：11 个写作/归一点、4 个 writer 身份、E1–E6 全覆盖、无新增 writer 身份 |
| 2 | `target_authority` | ✅ 声明已落 | policy 件 `lanes.running.canonical_writer = control_plane/runtime/polaris_queue_runner.py`、`canonical_lane = "executing"`；FINAL 卡 `design_direction_only` 复述 D2。**注：声明非派发启用** |
| 3 | `legacy_path_isolation` | ✅ 实现 + 可证伪 | gate 于 W1/W2 之前；`tests/test_control_plane_legacy_running_lane_isolation.py`（17 项·absence-of-effect 断言）＋`tests/test_hermes_dispatcher_bridge.py::test_bridge_route_cannot_write_the_legacy_running_lane`（**真实 bridge 路线实测：rc=4、`status=blocked`、`status_authority=dispatcher.running_lane_gate`、`card_json_status=pending`、`tasks/running/` 空、`tasks/completed|failed|awaiting_approval/` 空、卡仍在 `tasks/pending/`、无 dispatcher receipt/log、无 agent receipt、agent 未被调用**） |
| 4 | `normalization_convergence` | ⛔ **未实施（超本卡授权范围）** | 实现它须改 `queue_lifecycle_inventory.py:18`、`queue_lifecycle_metadata_correction.py:20`、`polaris_bridge_service.py:139-141` 的**归一化语义**（E4/E5/E6 收敛到 `executing`）。这**不属于** owner 批准的 `authorization_required.allowed` 三项（那三项只含「封锁 running 写入路径 + 可证伪测试」），且 E5 另涉 C-A1b-3 未授权改写面。**已按不扩权原则停手，登记为待授权项**（见 FINAL 卡 `open_items`） |

## §6 施工后零写入复核（实测）

| 项 | 值 | 判定 |
|----|----|------|
| `control_plane/tasks/` 文件数 | 27（含 18 张 `.json` 卡） | 与施工前基线同 ✅ |
| `control_plane/receipts/` 文件数 | 66 | 与施工前基线同 ✅ |
| `control_plane/tasks/running/` | `['.gitkeep']` | 无 `*.json` ✅ INV-3 |
| `control_plane/tasks/executing/` | 3 卡（未动） | INV-2 ✅ |
| 契约 `control_plane/contracts/task_lifecycle_contract.json` | 3,848 B / `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` | **未动** ✅ |
| HEAD | `9c8a3899479e69f5d8b45bf2f1f3cb7a663ed1a3`（未 commit、未 push） | 未动 ✅ |
| `git status` 中 control_plane 面 | `M task_dispatcher.py`（本轮）＋ `M runtime/polaris_dashboard.py`、`M tasks/ready/…ENVELOPE-V1.json`（均 **18:1x**，**早于本轮基线**、非本轮所写） | ✅ |

## §7 本轮改动面（逐件·真实哈希）

| 文件 | bytes | lines | sha256 | 性质 |
|------|-------|-------|--------|------|
| `control_plane/task_dispatcher.py` | 31,930 | 932 | `5b0cec7a152f32c10524047f2428c2d3c163e538b18446fb04625f15f5176aeb` | gate 本体（+157/-0） |
| `control_plane/policies/polaris_dispatch_lane_policy_v0.json` | 3,476 | 48 | `dd283e087234025d8eb747074c1bf656b3a3e429f2d497b74fb0a5f2c0b2135d` | **新建**政策件 |
| `tests/test_control_plane_legacy_running_lane_isolation.py` | 16,106 | 375 | `eabf1526663998c0f529f41090930e9ce9fae4586f170989aedb0e6e8c181697` | **新建**可证伪隔离测试（17 项） |
| `tests/test_hermes_dispatcher_bridge.py` | 50,083 | 1,132 | `5fc7b2b06188ad3b3dd763e905d0acc00c951aa00460720feffe77f8f01cd09d` | ＋封锁路径测试（+82/-1） |
| `tests/test_control_plane_state_machine.py` | 23,120 | 581 | `1f6724689a72a58b7d505e68b0933ba96b340da37662ec203cc53a046b0c4ab4` | ＋兼容授权声明（+29/-0） |
| `tests/test_polaris_hermes_perplexity_bridge_e2e.py` | 42,007 | 965 | `9c2e4c8033d222719f9a1cb92e6602abb9da8bc8fbc3ac33673cda0ed3820f85` | ＋兼容授权声明（+26/-0） |

## §8 验证结果（全值）

- 全量 `tests/`：**360 passed / 0 failed**（25.31s；基线 341 → 360，+19）。
- 本阶段直接相关：`state_machine(36) + bridge(78) + e2e(41) + isolation(17)` = **172 项**，全绿。
- 增量的归因（+19）：本轮 **+18**（隔离 17 ＋ bridge 封锁路径 1）；余 1 项来自**本轮之外的外部写入者**（`tests/test_factor_discovery_no_lookahead.py` +924 行、未跟踪 `tests/test_minute_no_lookahead.py`）——已核 `git diff --numstat`。
- 三条 sandbox fixture 未因 gate 失效：以**显式兼容授权声明**继续走真实派发，**未给 gate 开例外**。

---

**边界声明**：本件为 A-1c `authorization_required.allowed` 第 1 项之交付；未派发任何任务、未接通 Cursor、未把任何卡改为 `executing`、未重派/迁移/修改三张活跃卡、未触及交易/持仓/评分/生产调度/发布/数据层。本件落 `control_plane/reports/`（**卡外·证据域**），**不入 `tasks/`**。
