# POLARIS A-1a · 施工前全仓只读消费者清点表

- **artifact_kind**: `CONSUMER_INVENTORY`（`EVIDENCE_ONLY`）
- **card**: `POLARIS-A1A-EXECUTING-CANONICALIZATION-V1`（`control_plane/registry/POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_FINAL.json`，`3ebad542…293d`）
- **依据**: `change_plan[14]`（Perplexity 复核 2026-09-27 要求「以只读消费者清点代替假定 9 处」）+ `acceptance[12]`
- **产出时钟**: 2026-09-27T20:16:25+0800（真实系统时钟）
- **扫描范围**: `control_plane/**/*.py` + `tests/**/*.py`（排除 `__pycache__`、`backups`）
- **命中总数**: **80**（15 文件）｜**已分类**: **80**｜**未分类**: **0** ✅
- **处置分布**: `changed` **54** ｜ `out-of-scope` **7** ｜ `not-a-state-reference` **1** ｜ **`BLOCKING` 18（6 文件）**

> 四类处置词汇取自 `change_plan[14]` 原文：`changed` / `legacy-boundary-exception` / `not-a-state-reference` / `out-of-scope`（本次 `legacy-boundary-exception` **0 命中**）。
> 第 5 类 **`BLOCKING-⑧⑦`** 非词典内类别，系本次清点**新命中**，**触发停车条件**（见 §3），**不计入验收通过**。

## 1. 处置词典（逐字取自卡）

| 处置 | 含义 |
|---|---|
| `changed` | A-1a 覆盖并须改（`change_plan` 有对应条目） |
| `legacy-boundary-exception` | 显式保留 `running` 作 legacy 只读边界（**本次 0 命中**） |
| `not-a-state-reference` | 同名但非状态语义 |
| `out-of-scope` | 状态相关但不属 A-1a 范围（须给理由） |

## 2. 清点表（逐项处置）

| 位置 | 现状 | 处置 | 依据 |
|---|---|---|---|

**`control_plane/check_task_admission_readonly.py`**

| `:45` | `ACTIVE_STATUSES = frozenset({'executing', 'ready', 'running', 'awaiting_approval'})` | `changed` | change_plan[12]（含 ACTIVE_STATUSES 自相矛盾处 :45） |
| `:63` | `def canonical_statuses() -> list[str]:` | `changed` | change_plan[12]（含 ACTIVE_STATUSES 自相矛盾处 :45） |
| `:65` | `return [str(item) for item in (payload.get('canonical_statuses') or [])]` | `changed` | change_plan[12]（含 ACTIVE_STATUSES 自相矛盾处 :45） |
| `:118` | `canonical = canonical_statuses()` | `changed` | change_plan[12]（含 ACTIVE_STATUSES 自相矛盾处 :45） |
| `:156` | `severity = 'BLOCKER' if str(status) in ACTIVE_STATUSES else 'WARN'` | `changed` | change_plan[12]（含 ACTIVE_STATUSES 自相矛盾处 :45） |
| `:159` | `f'status "{status}" is not in canonical_statuses {canonical}'` | `changed` | change_plan[12]（含 ACTIVE_STATUSES 自相矛盾处 :45） |
| `:177` | `if str(status) in ACTIVE_STATUSES:` | `changed` | change_plan[12]（含 ACTIVE_STATUSES 自相矛盾处 :45） |
| `:194` | `'canonical_statuses': canonical,` | `changed` | change_plan[12]（含 ACTIVE_STATUSES 自相矛盾处 :45） |
| `:215` | `lines.append(f'  canonical statuses: {report["canonical_statuses"]}')` | `changed` | change_plan[12]（含 ACTIVE_STATUSES 自相矛盾处 :45） |

**`control_plane/check_task_archive_consistency.py`**

| `:8` | `DEFAULT_CANONICAL_DIRS = ["pending", "running", "completed", "awaiting_approval", "failed"]` | `changed` | change_plan[7]/[8] |
| `:30` | `"status_bucket_mapping": dict(DEFAULT_STATUS_BUCKET_MAPPING),` | `changed` | change_plan[7]/[8] |
| `:40` | `"status_bucket_mapping": dict(DEFAULT_STATUS_BUCKET_MAPPING),` | `changed` | change_plan[7]/[8] |
| `:44` | `canonical_dirs = data.get("canonical_statuses") or list(DEFAULT_CANONICAL_DIRS)` | `changed` | change_plan[7]/[8] |
| `:46` | `status_bucket_mapping = data.get("status_bucket_mapping") or dict(DEFAULT_STATUS_BUCKET_MAPPING)` | `changed` | change_plan[7]/[8] |
| `:50` | `if not isinstance(status_bucket_mapping, dict):` | `changed` | change_plan[7]/[8] |
| `:51` | `status_bucket_mapping = dict(DEFAULT_STATUS_BUCKET_MAPPING)` | `changed` | change_plan[7]/[8] |
| `:53` | `status_bucket_mapping = {str(k): str(v) for k, v in status_bucket_mapping.items()}` | `changed` | change_plan[7]/[8] |
| `:62` | `"status_bucket_mapping": status_bucket_mapping,` | `changed` | change_plan[7]/[8] |
| `:173` | `status_bucket_mapping = contract["status_bucket_mapping"]` | `changed` | change_plan[7]/[8] |
| `:277` | `canonical_bucket = status_bucket_mapping.get(card_status, card_status)` | `changed` | change_plan[7]/[8] |

**`control_plane/hermes_dispatcher_bridge.py`**

| `:156` | `QUEUE_LANES = ("inbox", "ready", "running", "blocked", "done")` | `BLOCKING-⑧⑦` | :156 queue/ 门道集含 running；:590/:1094 读 tasks/running 做重复/冲突检测；且 :1168 调用 dispatch_card → **把它接上活路**。**不在 change_plan** |
| `:590` | `for lane in ("pending", "running"):` | `BLOCKING-⑧⑦` | :156 queue/ 门道集含 running；:590/:1094 读 tasks/running 做重复/冲突检测；且 :1168 调用 dispatch_card → **把它接上活路**。**不在 change_plan** |
| `:1094` | `for lane in ("pending", "running"):` | `BLOCKING-⑧⑦` | :156 queue/ 门道集含 running；:590/:1094 读 tasks/running 做重复/冲突检测；且 :1168 调用 dispatch_card → **把它接上活路**。**不在 change_plan** |

**`control_plane/runtime/polaris_bridge_service.py`**

| `:94` | `"executing",` | `changed` | change_plan[10] CARD_LANES / LANE_STATUS / LANE_CARD_STATUS |
| `:99` | `"running",` | `changed` | change_plan[10] CARD_LANES / LANE_STATUS / LANE_CARD_STATUS |
| `:109` | `"executing": "executing",` | `changed` | change_plan[10] CARD_LANES / LANE_STATUS / LANE_CARD_STATUS |
| `:110` | `"running": "executing",` | `changed` | change_plan[10] CARD_LANES / LANE_STATUS / LANE_CARD_STATUS |
| `:118` | `"executing": "executing",` | `changed` | change_plan[10] CARD_LANES / LANE_STATUS / LANE_CARD_STATUS |
| `:119` | `"running": "executing",` | `changed` | change_plan[10] CARD_LANES / LANE_STATUS / LANE_CARD_STATUS |
| `:127` | `"executing": "task card is executing",` | `changed` | change_plan[10] 同区（状态文案，随 10 一并改） |
| `:128` | `"running": "task card is executing",` | `changed` | change_plan[10] 同区（状态文案，随 10 一并改） |
| `:139` | `"EXECUTING": "executing",` | `out-of-scope` | **已与 target 一致**（EXECUTING/RUNNING/IN_PROGRESS→executing）；不在 change_plan loc 区间内，A-1a 无须改 |
| `:140` | `"RUNNING": "executing",` | `out-of-scope` | **已与 target 一致**（EXECUTING/RUNNING/IN_PROGRESS→executing）；不在 change_plan loc 区间内，A-1a 无须改 |
| `:141` | `"IN_PROGRESS": "executing",` | `out-of-scope` | **已与 target 一致**（EXECUTING/RUNNING/IN_PROGRESS→executing）；不在 change_plan loc 区间内，A-1a 无须改 |
| `:963` | `for lane in ("inbox", "ready", "running", "blocked", "done"):` | `out-of-scope` | queue/ 门道词汇（inbox/ready/running/blocked/done）＝on-disk 结构，非 tasks/ 状态 → 触停车⑨ 待界定 |
| `:1507` | `if lane in {"pending", "executing", "running", "failed"}:` | `not-a-state-reference` | cancel-intent 判定，非状态写入 |
| `:1553` | `"statuses": ["submitted", "executing", "completed", "awaiting_approval", "blocked", "failed", "u` | `out-of-scope` | 监视/报告面状态清单（含 submitted/unavailable/duplicate），非 canonical 判定 |

**`control_plane/runtime/polaris_dashboard.py`**

| `:75` | `'running': 'ACTIVE',` | `changed` | change_plan[11] |
| `:77` | `'executing': 'ACTIVE',` | `changed` | change_plan[11] |

**`control_plane/runtime/polaris_dashboard.validation_probe.py`**

| `:38` | `'running': 'ACTIVE',` | `changed` | change_plan[11] |
| `:40` | `'executing': 'ACTIVE',` | `changed` | change_plan[11] |

**`control_plane/runtime/polaris_executor_adapters.py`**

| `:8` | `TASK_LANES = ('pending','executing','awaiting_approval','blocked','completed')` | `changed` | change_plan[9]；:38-41 即 **executing→running 出站反向映射**（经核确在） |
| `:38` | `if lane == 'executing' or task_status == 'executing':` | `changed` | change_plan[9]；:38-41 即 **executing→running 出站反向映射**（经核确在） |
| `:40` | `return 'running', 'task is executing with receipt evidence present'` | `changed` | change_plan[9]；:38-41 即 **executing→running 出站反向映射**（经核确在） |
| `:41` | `return 'running', 'task is executing without receipt evidence yet'` | `changed` | change_plan[9]；:38-41 即 **executing→running 出站反向映射**（经核确在） |
| `:53` | `if lane in {'pending', 'executing'} or task_status in {'pending', 'executing'}:` | `changed` | change_plan[9]；:38-41 即 **executing→running 出站反向映射**（经核确在） |

**`control_plane/runtime/polaris_queue_runner.py`**

| `:61` | `for lane in ('pending','executing','completed','blocked','failed','awaiting_approval'):` | `BLOCKING-⑧⑦` | **第二个活跃派发者**：:85 move(...,'executing','eligible A/B task locked and dispatched') → 写 `executing`。与 task_dispatcher 互斥 ⇒ 违 Perplexity 收窄①「唯一受控 dispatcher path」。**不在 change_plan** |
| `:71` | `for path in (TASKS/'executing').glob('*.json'):` | `BLOCKING-⑧⑦` | **第二个活跃派发者**：:85 move(...,'executing','eligible A/B task locked and dispatched') → 写 `executing`。与 task_dispatcher 互斥 ⇒ 违 Perplexity 收窄①「唯一受控 dispatcher path」。**不在 change_plan** |
| `:85` | `executing=move(card,path,'executing','eligible A/B task locked and dispatched')` | `BLOCKING-⑧⑦` | **第二个活跃派发者**：:85 move(...,'executing','eligible A/B task locked and dispatched') → 写 `executing`。与 task_dispatcher 互斥 ⇒ 违 Perplexity 收窄①「唯一受控 dispatcher path」。**不在 change_plan** |

**`control_plane/runtime/queue_lifecycle_inventory.py`**

| `:18` | `'IN_PROGRESS': 'running',` | `BLOCKING-⑧⑦` | 'IN_PROGRESS':'running' —— 归一化**目标为 running**，与 polaris_bridge_service.py:141（→executing）**直接矛盾**。**不在 change_plan** |

**`control_plane/runtime/queue_lifecycle_metadata_correction.py`**

| `:20` | `'IN_PROGRESS': 'running',` | `BLOCKING-⑧⑦` | 同上矛盾；且该脚本同时无授权改授权性字段（C-A1b-3）。A-1a 未覆盖，A-1b change_plan[7] 只覆盖其授权写入能力 |

**`control_plane/task_dispatcher.py`**

| `:51` | `STATUS_RUNNING = "running"` | `BLOCKING-⑧⑦` | **写入 running 的活跃路径**：:646-657 dispatch_card `shutil.move`→tasks/running/ 且 sync_card_status(...,"running",…,"dispatcher.*")；:56-62 CANONICAL_STATUSES 即契约 canonical 集的来源。**不在 change_plan** |
| `:56` | `CANONICAL_STATUSES = (` | `BLOCKING-⑧⑦` | **写入 running 的活跃路径**：:646-657 dispatch_card `shutil.move`→tasks/running/ 且 sync_card_status(...,"running",…,"dispatcher.*")；:56-62 CANONICAL_STATUSES 即契约 canonical 集的来源。**不在 change_plan** |
| `:108` | `return self.tasks / "running"` | `BLOCKING-⑧⑦` | **写入 running 的活跃路径**：:646-657 dispatch_card `shutil.move`→tasks/running/ 且 sync_card_status(...,"running",…,"dispatcher.*")；:56-62 CANONICAL_STATUSES 即契约 canonical 集的来源。**不在 change_plan** |
| `:203` | `return self.state == RECEIPT_DECLARED and self.status in CANONICAL_STATUSES` | `BLOCKING-⑧⑦` | **写入 running 的活跃路径**：:646-657 dispatch_card `shutil.move`→tasks/running/ 且 sync_card_status(...,"running",…,"dispatcher.*")；:56-62 CANONICAL_STATUSES 即契约 canonical 集的来源。**不在 change_plan** |
| `:234` | `for status in CANONICAL_STATUSES:` | `BLOCKING-⑧⑦` | **写入 running 的活跃路径**：:646-657 dispatch_card `shutil.move`→tasks/running/ 且 sync_card_status(...,"running",…,"dispatcher.*")；:56-62 CANONICAL_STATUSES 即契约 canonical 集的来源。**不在 change_plan** |

**`tests/test_control_plane_state_machine.py`**

| `:107` | `self.running = self.tasks / "running"` | `BLOCKING-⑧⑦` | **把 running 写成语义断言**（:321/:462/:464 断言 history==["running","completed"]）⇒ 若契约降 running 为 legacy，这些断言即编码「已死状态仍在写」的矛盾 |
| `:294` | `for other in ("pending", "running", "completed", "awaiting_approval", "failed"):` | `BLOCKING-⑧⑦` | **把 running 写成语义断言**（:321/:462/:464 断言 history==["running","completed"]）⇒ 若契约降 running 为 legacy，这些断言即编码「已死状态仍在写」的矛盾 |
| `:321` | `assert [entry["status"] for entry in history] == ["running", "completed"]` | `BLOCKING-⑧⑦` | **把 running 写成语义断言**（:321/:462/:464 断言 history==["running","completed"]）⇒ 若契约降 running 为 legacy，这些断言即编码「已死状态仍在写」的矛盾 |
| `:462` | `assert [entry["status"] for entry in card["status_history"]] == ["running", "completed"]` | `BLOCKING-⑧⑦` | **把 running 写成语义断言**（:321/:462/:464 断言 history==["running","completed"]）⇒ 若契约降 running 为 legacy，这些断言即编码「已死状态仍在写」的矛盾 |
| `:464` | `assert card["status_history"][1]["previous_status"] == "running"` | `BLOCKING-⑧⑦` | **把 running 写成语义断言**（:321/:462/:464 断言 history==["running","completed"]）⇒ 若契约降 running 为 legacy，这些断言即编码「已死状态仍在写」的矛盾 |

**`tests/test_polaris_executor_adapters.py`**

| `:68` | `assert result['details']['task_lane'] in {'executing', 'completed'}` | `changed` | 被测对象＝change_plan[9] 适配器；lane 夹具随 9 同步 |
| `:69` | `assert result['details']['lanes_occupied'] == ['executing']` | `changed` | 被测对象＝change_plan[9] 适配器；lane 夹具随 9 同步 |
| `:91` | `for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):` | `changed` | 被测对象＝change_plan[9] 适配器；lane 夹具随 9 同步 |
| `:108` | `for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):` | `changed` | 被测对象＝change_plan[9] 适配器；lane 夹具随 9 同步 |
| `:128` | `for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):` | `changed` | 被测对象＝change_plan[9] 适配器；lane 夹具随 9 同步 |
| `:145` | `for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):` | `changed` | 被测对象＝change_plan[9] 适配器；lane 夹具随 9 同步 |
| `:166` | `for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):` | `changed` | 被测对象＝change_plan[9] 适配器；lane 夹具随 9 同步 |
| `:179` | `for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):` | `changed` | 被测对象＝change_plan[9] 适配器；lane 夹具随 9 同步 |
| `:197` | `for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):` | `changed` | 被测对象＝change_plan[9] 适配器；lane 夹具随 9 同步 |
| `:215` | `for lane in ('pending', 'executing', 'awaiting_approval', 'blocked', 'completed'):` | `changed` | 被测对象＝change_plan[9] 适配器；lane 夹具随 9 同步 |

**`tests/test_polaris_hermes_perplexity_bridge_e2e.py`**

| `:515` | `card = sandbox.write_card("executing", task_id, "executing")` | `changed` | 载体夹具；:812 OPEN_LANES 同含 running+executing → 随契约 canonical 集同步 |
| `:524` | `assert sandbox.lane("executing") == ["{0}.json".format(task_id)]` | `changed` | 载体夹具；:812 OPEN_LANES 同含 running+executing → 随契约 canonical 集同步 |
| `:643` | `sandbox.write_card("executing", task_id, "executing")` | `changed` | 载体夹具；:812 OPEN_LANES 同含 running+executing → 随契约 canonical 集同步 |
| `:653` | `assert conflict["lanes_occupied"] == ["awaiting_approval", "executing"]` | `changed` | 载体夹具；:812 OPEN_LANES 同含 running+executing → 随契约 canonical 集同步 |
| `:714` | `sandbox.write_card("executing", "E2E-CANCEL-RUNNING", "executing")` | `changed` | 载体夹具；:812 OPEN_LANES 同含 running+executing → 随契约 canonical 集同步 |
| `:797` | `"executing",` | `changed` | 载体夹具；:812 OPEN_LANES 同含 running+executing → 随契约 canonical 集同步 |
| `:812` | `OPEN_LANES = ("pending", "running", "executing", "awaiting_approval", "blocked", "failed")` | `changed` | 载体夹具；:812 OPEN_LANES 同含 running+executing → 随契约 canonical 集同步 |

**`tests/test_polaris_queue_runner.py`**

| `:10` | `for lane in ('pending','executing','completed','blocked','failed','awaiting_approval'): (tasks/l` | `out-of-scope` | 队列运行器夹具；所属写入者未纳入 A-1a（见 BLOCKING #3） |
| `:45` | `tasks,_=setup_workspace(tmp_path,monkeypatch); x=card('stale'); x['runner_lock']={'expires_at':'` | `out-of-scope` | 队列运行器夹具；所属写入者未纳入 A-1a（见 BLOCKING #3） |

## 3. 🔴 停车触发：`BLOCKING-⑧⑦` 18 命中 / 6 文件

清点发现**两条互斥的活跃状态写入路径**，且**全部不在 `change_plan` 覆盖面内**：

| # | 文件 | 写入目标 | 证据 | 停车条件 |
|---|---|---|---|---|
| 1 | `control_plane/task_dispatcher.py` | **`running`** | `:646` `# (3) claim the card: pending -> running (dispatcher is the only writer here)`；`:649` `shutil.move(card_path, tasks/running/)`；`:650-657` `sync_card_status(running_file, STATUS_RUNNING, "claimed by the control-plane dispatcher", AUTHORITY_DISPATCH)`；`:56-62` `CANONICAL_STATUSES` **即契约 canonical 集的来源** | **⑧** |
| 2 | `control_plane/hermes_dispatcher_bridge.py` | 读/路由 `running`，并**接上 #1** | `:156` `QUEUE_LANES=("inbox","ready","running","blocked","done")`；`:590`/`:1094` 遍历 `("pending","running")` 查重复/冲突；`:717` `"dispatch_entrypoint": "task_dispatcher.dispatch_card"`；`:1168` 调用它 | **⑧ + ⑨** |
| 3 | `control_plane/runtime/polaris_queue_runner.py` | **`executing`** | `:85` `move(card, path, 'executing', 'eligible A/B task locked and dispatched')` | **⑦**（两个派发者 ⇒ 违 Perplexity 收窄①「唯一受控 dispatcher path」） |
| 4 | `control_plane/runtime/queue_lifecycle_inventory.py` | **`running`** | `:18` `'IN_PROGRESS': 'running'` | **⑦** |
| 5 | `control_plane/runtime/queue_lifecycle_metadata_correction.py` | **`running`** | `:20` `'IN_PROGRESS': 'running'`（与 #3/#4 及 `polaris_bridge_service.py:141` `'IN_PROGRESS': 'executing'` **直接矛盾**） | **⑦** |
| 6 | `tests/test_control_plane_state_machine.py` | 断言 `running` | `:321`/`:462` `== ["running","completed"]`；`:464` `previous_status == "running"` | **⑦** |

### 3.1 为什么这是停车，而非「多一处改动面」

A-1a 的**成立前提**是：`running` 已无活跃写入者，故可在契约中降为 legacy 只读、把桥接层既成事实的 `executing` 升为 canonical。
第 1 项**直接反证该前提**：`task_dispatcher.dispatch_card()` 不只写 `status="running"`，还把卡**物理移入 `tasks/running/`**；而它正是桥接件自己声明的 `dispatch_entrypoint`，并在 `:1168` 被实际调用。

⇒ 若按现卡施工，契约将把 `running` 声明为 legacy 只读，**而活跃派发者仍在写它** —— 即**用一份新的失真契约替换旧的失真契约**，恰是 A-1a 要根治的那个缺陷。

### 3.2 三项停车条件逐条判定

| 条件 | 内容 | 判定 |
|---|---|---|
| **⑧** | 清点发现另一条写 `running` 的**活跃**路径 | ✅ **触发** —— `task_dispatcher.dispatch_card`（经 `hermes_dispatcher_bridge:1168` 接通） |
| **⑦** | 契约/代码/磁盘三方对 active state 的解释无法用**单一模型**表达 | ✅ **触发** —— **两个互斥写入者**（#1→`running`／#3→`executing`）+ **两个互斥归一化目标**（#5→`running`／`polaris_bridge_service.py:141`→`executing`） |
| **⑨** | wire compat 需变而协议未界定 | ⚠️ **疑触发** —— `queue/` 门道词汇（`hermes_dispatcher_bridge.py:156`）与 `tasks/running/` 目录均为 **on-disk 结构**；兼容策略未界定，**不得由执行者猜测** |

## 4. 结论

- **A-1a 施工现场已按停车条件⑧/⑦ 停止**：**未写契约、未改任何代码、未动 `tasks/` 与 `receipts/`**。
- 本清点表**已履行 `change_plan[14]` 的产出义务**（零未分类命中）；但 `acceptance[12]` 的**通过因 §3 未决而不主张成立**。
- 待 owner 裁定：**扩卡**（纳入 #1/#2/#3 与归一化矛盾）**或**改为「限桥接层 + 显式登记三项遗留冲突为 unresolved」。


## §校正记录 D（行号勘误 · 追加，2026-09-27）
> 本表**只追加**，不改动上文任何行。第三波施工（n=9/n=10/n=11）在 4 个 runtime 文件内**插入了注释行**，致 §2 清点表的**行号引用整体后移**（**命中内容与处置结论不变**）。以本表为**行号生效值**：

| 清点项（原行号见上文表） | 文件 | 现生效行号 |
|---|---|---|
| `adapters:_normalize_poll_status 出站(前 :40/:41)` | `polaris_executor_adapters.py` | `:44` |
| `adapters:def _normalize_poll_status` | `polaris_executor_adapters.py` | `:28` |
| `bridge:CARD_LANES 内 running 项(前 :99)` | `polaris_bridge_service.py` | `:105` |
| `bridge:cancel-intent lane 判定(前 :1507)` | `polaris_bridge_service.py` | `:1516` |
| `dashboard:TASK_STATUS_ALIASES running(前 :75)` | `polaris_dashboard.py` | `:77` |
| `dashboard:lane_order(前 :669)` | `polaris_dashboard.py` | `:672` |
| `probe:TASK_STATUS_ALIASES running(前 :38)` | `polaris_dashboard.validation_probe.py` | `:40` |

- `polaris_executor_adapters.py`：原 `:40/:41` 的 `return 'running', …` **已改为 `return 'executing', …` 并前置 4 行注释** ⇒ 出站反向映射**消除**，该文件**已无 `'running'` 字面量**。
- `polaris_dashboard.py` / `polaris_dashboard.validation_probe.py`：`:75`/`:38` 的 `'running': 'ACTIVE'` **已改为 `'running': 'LEGACY_READONLY'`**（`'executing': 'ACTIVE'` 未动）。
- `polaris_bridge_service.py`：`:99` 等 `running` 项**保留为只读遗留读取项**（注释已声明 canonical 为 `executing`、模块内无写 `tasks/running/` 路径）；原 `:1507` **仍在**，仅加 3 行注释。
