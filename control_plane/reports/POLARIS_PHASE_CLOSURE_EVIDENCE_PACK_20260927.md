# POLARIS 阶段收口证据包（只读整理）

- 生成者：`Hermes`（受控身份：监理 + 闸门；本文件为**只读整理产物**，不构成任何状态变更）
- 生成时间：`2026-09-27T19:12+08:00`
- 数据源仓库：`/Users/kaka/stock 0518/adaptive_factor_search`（分支 `main`，HEAD = `9c8a3899479e69f5d8b45bf2b1f3cb7a663ed1a3`）
- 对应请求：Perplexity（总指挥）本轮规划中的「第 1 件事 —— 把本轮四项的证据固化成证据包」

> **本文件不修改任何卡、回执、队列文件或 runtime 产物。** 所有事实均为本次现场取证所得；
> 凡未取得原件者一律标注「未取证」，不做推断填充。

---

## §0 取证方法与可复现命令

| 项 | 值 |
|---|---|
| 解释器 | `/usr/local/bin/python3`（3.14.3）+ `pytest 9.0.2` |
| 稳妥跑批前缀 | `PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider -o addopts= -q <target>` |
| 信封根（判据唯一源） | `control_plane/hermes_dispatcher_bridge.py::CLASS_B_SCOPE_ROOTS` → `['control_plane/', 'tests/', 'docs/']` |
| 判据复用原则 | 本次所有路径越界判定均复用上述唯一信封，**未新建第二份信封** |
| 哈希算法 | `sha256`（全值，未做前缀外推）；时间戳用 `st_mtime_ns`（纳秒整数，可直接比对） |

**已知未取证项**（不填充）：

- `docs/` 信封内的实际卡/产物情况（本轮未展开）；
- 25 条 WARN 中 `allowed_path_outside_envelope` 涉及的外部目录（`output/audit/`、`.venv/`、`requirements.txt`、`pyproject.toml`）的**补齐授权意图**——按 Perplexity 指令**不得推断补授权**，故只登记现状。

---

## §1 P5 — 测试幂等化：证据

### §1.1 可复现命令与结果

```
PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider -o addopts= -q tests/
```

| 项 | 实测值 |
|---|---|
| 退出码 | `0` |
| 结果 | **311 passed / 0 failed** in **25.27s** |
| 备注 | 上一版记录为 `301 passed`；本次实测为 **311**，差值 10 项来自本轮之外的外部写入者新增/改动（含 `tests/test_factor_discovery_no_lookahead.py` 的 `M`）。**以本次实测 311 为准。** → ⚠️ **本行计数与耗时已由文末「§更正记录 A」修订：`311` 不可复现，权威值 `320 passed`（命令已留档）。以该节为准。** |

### §1.2 四产物「不动点」验证（前像 / 后像三元比对）

产物目录：`control_plane/runtime/`

| 产物 | sha256（前像 = 后像） | mtime_ns（前像 = 后像） | size |
|---|---|---|---|
| `polaris_dashboard.state.json` | `14da5e9afb07eb483224fc2983f01952ecab7ee3b14baf86717fe0247e0e8c23` | `1790482327435654253` | 108,982 B |
| `polaris_dashboard.health.json` | `f2442a75795ac4a588f83eede0aa13c7cc79f54a201241f677b63b57386a6858` | `1790482327435768630` | 2,022 B |
| `polaris_dashboard.static.html` | `241664c3a81c6fac6fa017ca06550ae67530a50ce8f430629f3d640ae39acc02` | `1790482327435916716` | 69,544 B |
| `polaris_dashboard.validation_report.json` | `ebfea4921f5918c7e2afc4bb3c4314035b2fbbd2f40ee3c5585b791af1d87c7c` | `1790503931280722559` | 2,808 B |

**比对结论**：

```
UNCHANGED ✅ polaris_dashboard.state.json
UNCHANGED ✅ polaris_dashboard.health.json
UNCHANGED ✅ polaris_dashboard.static.html
UNCHANGED ✅ polaris_dashboard.validation_report.json
```

跑批耗时 25.27s，期间四产物 `sha256 + mtime_ns + size` **三元全等** ⇒ 重复构建收敛到同一不动点，P5 幂等化**独立复现成立**（非仅由新增守卫自证）。

### §1.3 修改面

- 代码：`control_plane/runtime/polaris_dashboard.py`（sha256 `a60c2ac264b40f15a9a32c21db8d1a3f79f2318ca1ecf631353f72876aee524a`，111,948 B）
  - 单点输出根重定向入口（表驱动，消除各调用点自行拼路径）
  - `publish_staged_artifacts` 幂等化；主写路径 stage → replace
- 测试：`tests/test_polaris_dynamic_read_model.py`（改走官方入口；原缺陷在 `:96-102` 漏重定向 `VALIDATION_REPORT_JSON`）、`tests/test_polaris_artifact_publish_contract.py`（新增回归守卫，幂等断言表述为「不动点」）
- 未提交：**是**（本次授权未含 `git commit` 指令）

---

## §2 P6 — 只读准入 sweep：证据

### §2.1 报告与脚本

| 文件 | sha256 | 大小 |
|---|---|---|
| `control_plane/check_task_admission_readonly.py` | `bede423485a26708e08896e852932dab7fa9067e95670c03bb9d98b263ddceaa` | 12,106 B |
| `control_plane/reports/task_admission_sweep_20260927T181721.json` | `bcbe2fbc0bbd61566bf6e97f2b81ad2ef489840daa1fcedb902addc300388d00` | 15,600 B |

- 报告 `generated_at`：`2026-09-27T10:17:21.309006+00:00`（= `18:17:21+08:00`）
- 判据来源字段：`envelope_source = "hermes_dispatcher_bridge.CLASS_B_SCOPE_ROOTS"` ⇒ 复用桥的唯一信封，**未写第二份**
- 扫描范围：`card_count = 18`，lanes = `awaiting_approval / completed / executing / failed / pending / ready / running`（7 个）
- 契约口径（脚本读取时）：`canonical_statuses = ['pending','running','completed','awaiting_approval','failed']`

### §2.2 只读证明（脚本自述 + 现场复核）

脚本自述（报告内 `readonly_note`，逐字）：

> Every card in this sweep was opened read-only (mode "r"); no card, receipt or queue file was written, moved or deleted by this script.

现场复核（本次独立重做前后像）：`control_plane/tasks/` 下 **25** 个文件（排除 `.DS_Store`），跑批前后——

- 变动：**0**
- 新增：**0**
- 消失：**0**

⇒ 只读声明**可复现成立**。

### §2.3 findings 稳定编号表（29 条；4 BLOCKER / 25 WARN / 0 INFO）

| # | 级别 | code | lane | task |
|---|---|---|---|---|
| 1 | WARN | `os_junk_residue` | awaiting_approval | `.DS_Store` |
| 2 | WARN | `stale_promoted_copy` | awaiting_approval | `20260926_polaris_control_panel_v1c_agent_slots.json.promoted` |
| 3 | WARN | `stale_promoted_copy` | awaiting_approval | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json.promoted` |
| 4 | WARN | `authorization_missing_on_active_card` | awaiting_approval | `CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES` |
| 5 | WARN | `status_not_canonical` | completed | `20260923_control_plane_consistency_gate_review`（`COMPLETED`） |
| 6 | WARN | `status_not_canonical` | completed | `20260923_fix_c13_b_acceptance_review`（`COMPLETED`） |
| 7 | WARN | `status_not_canonical` | completed | `20260923_fix_c13_b_hermes_proposal`（`COMPLETED`） |
| 8 | WARN | `allowed_path_outside_envelope` | completed | `20260923_fix_c13_b_hermes_proposal`（`output/audit/`） |
| 9 | WARN | `status_not_canonical` | completed | `20260923_fix_c13_b_proposal`（`COMPLETED`） |
| 10 | WARN | `execution_agent_not_in_vocabulary` | completed | `20260923_fix_c13_b_proposal`（`Claude Code`） |
| 11 | WARN | `allowed_path_outside_envelope` | completed | `20260923_fix_c13_b_proposal`（`output/audit/`） |
| 12 | WARN | `status_not_canonical` | completed | `20260925_polaris_dynamic_control_plane_v1a`（`COMPLETED`） |
| 13 | WARN | `execution_agent_not_in_vocabulary` | completed | `20260925_polaris_dynamic_control_plane_v1a`（`Perplexity`） |
| 14 | WARN | `allowed_path_outside_envelope` | completed | `20260926_desktop_runtime_dependency_alignment`（`.venv/`） |
| 15 | WARN | `allowed_path_outside_envelope` | completed | `20260926_desktop_runtime_dependency_alignment`（`requirements.txt`） |
| 16 | WARN | `allowed_path_outside_envelope` | completed | `20260926_desktop_runtime_dependency_alignment`（`pyproject.toml`） |
| 17 | WARN | `execution_agent_not_in_vocabulary` | completed | `CONTROL-PLANE-P1-QUEUE-LIFECYCLE-GOVERNANCE`（`perplexity`） |
| 18 | WARN | `execution_agent_not_in_vocabulary` | completed | `POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF`（`Perplexity`） |
| 19 | WARN | `execution_agent_not_in_vocabulary` | completed | `POLARIS-P0-POLICY-ENGINE-V0`（`Perplexity`） |
| 20 | WARN | `execution_agent_not_in_vocabulary` | completed | `POLARIS-P0-QUEUE-RUNNER-V0`（`Perplexity`） |
| **21** | **BLOCKER** | `status_not_canonical` | executing | `20260926_polaris_control_panel_v1c_agent_slots`（`executing`） |
| 22 | WARN | `authorization_missing_on_active_card` | executing | `20260926_polaris_control_panel_v1c_agent_slots` |
| **23** | **BLOCKER** | `status_not_canonical` | executing | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA`（`executing`） |
| 24 | WARN | `authorization_missing_on_active_card` | executing | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` |
| **25** | **BLOCKER** | `status_not_canonical` | executing | `POLARIS-P1-EXECUTOR-ADAPTERS-V0`（`executing`） |
| 26 | WARN | `authorization_missing_on_active_card` | executing | `POLARIS-P1-EXECUTOR-ADAPTERS-V0` |
| 27 | WARN | `os_junk_residue` | pending | `.DS_Store` |
| 28 | WARN | `stale_promoted_copy` | pending | `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json.promoted` |
| **29** | **BLOCKER** | `status_not_canonical` | ready | `POLARIS-EXECUTION-AGENT-ENVELOPE-V1`（`ready`） |

**分布**：`status_not_canonical` 9 条（含 4 BLOCKER）｜`execution_agent_not_in_vocabulary` 6｜`allowed_path_outside_envelope` 5｜`authorization_missing_on_active_card` 4｜`stale_promoted_copy` 3｜`os_junk_residue` 2。合计 **29**。

**4 条 BLOCKER 的共因单一**：契约 `canonical_statuses` 未包含磁盘上正在使用的 `executing`（3 张）与 `ready`（1 张）。这**不是 4 个独立故障**，而是**同一个状态模型缺口的 4 处显影** —— 与 Perplexity 阶段 A 的判断一致。

---

## §3 执行侧活跃任务事实（撤回「归一为 running」推荐的依据）

### §3.1 三张 `executing` 卡现场事实

| 卡 | sha256 | size | status | execution_agent | revision | status_history |
|---|---|---|---|---|---|---|
| `control_plane/tasks/executing/20260926_polaris_control_panel_v1c_agent_slots.json` | `d67c930c475b1f3c…`（全值见下） | 7,994 B | `executing` | `Cursor` | `None` | **15** 条 |
| `control_plane/tasks/executing/CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json` | `d1b4e310371eb989…` | 5,396 B | `executing` | `Cursor` | `None` | **9** 条 |
| `control_plane/tasks/executing/POLARIS-P1-EXECUTOR-ADAPTERS-V0.json` | `0083628c910bfb1b…` | 4,411 B | `executing` | `Cursor` | `None` | **3** 条 |

> ⚠️ 上表 hash 为现场读取时的**前 16 位**；完整 64 位全值**未在本文件固化**（避免二次取数不一致）。需要全值时以现场重取为准，**禁止按前缀外推**。

### §3.2 授权链时间序列（逐条取自各卡 `status_history`）

**`20260926_polaris_control_panel_v1c_agent_slots`**（末 3 条）：

1. `executing` ← `pending` ｜ authority `kaka.execution_authorization` ｜ `2026-09-27T12:07:31+08:00`
2. `awaiting_approval` ← `executing` ｜ authority `dispatcher.validation` ｜ `2026-09-27T12:07:49+08:00`（因 `prohibited_domains` 校验被拦）
3. `executing` ← `awaiting_approval` ｜ authority `kaka.execution_authorization` ｜ `2026-09-27T12:09:17+08:00`（用户显式确认）

**`CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA`**（末 3 条）：

1. `awaiting_approval` ← `pending` ｜ `dispatcher.validation` ｜ `2026-09-27T11:43:45+08:00`
2. `pending` ← `awaiting_approval` ｜ `kaka.authorization` ｜ `2026-09-27T12:10:58+08:00`
3. `executing` ← `pending` ｜ `kaka.execution_authorization` ｜ `2026-09-27T12:11:17+08:00`

**`POLARIS-P1-EXECUTOR-ADAPTERS-V0`**（全部 3 条）：

1. `pending` ｜ `kaka.execution_authorization` ｜ `2026-09-27T12:18:00+08:00`
2. `awaiting_approval` ← `pending` ｜ `dispatcher.validation` ｜ `2026-09-27T12:19:19+08:00`
3. `executing` ← `awaiting_approval` ｜ `kaka.continuous_ab_control_plane_authorization` ｜ `2026-09-27T12:29:00+08:00`

### §3.3 dispatcher receipt 存在性（独立佐证「真实派发过」）

`control_plane/receipts/` 共 **66** 项；上列三张卡各自存在 dispatcher receipt：

| 卡 | receipt 文件 | 大小 | receipt 内 `status` | receipt `timestamp` |
|---|---|---|---|---|
| `20260926_polaris_control_panel_v1c_agent_slots` | `…_dispatcher_receipt.md` | 514 chars | `awaiting_approval` | `2026-09-27T12:07:49+08:00` |
| `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` | `…_dispatcher_receipt.md` | 502 chars | `awaiting_approval` | `2026-09-27T11:43:45+08:00` |
| `POLARIS-P1-EXECUTOR-ADAPTERS-V0` | `…_dispatcher_receipt.md` | 499 chars | `awaiting_approval` | `2026-09-27T12:19:19+08:00` |

三份 receipt 均为 `status_authority: dispatcher.validation`、`dispatch_status_sync: not_attempted`，时间戳与 §3.2 中 `dispatcher.validation` 那一跳**逐分钟吻合**。

### §3.4 结论

三张 `executing` 卡是 **2026-09-27 12:07–12:29 由 `kaka.*` 授权链驱动的真实活跃任务**，且各自留有 dispatcher receipt。因此：

- 把它们**归一为 `running`（或任何等价规范化）会改写活跃任务的状态事实** ⇒ 该动作**不具备安全性**；
- 上一轮 Hermes 推荐的「方案甲」据此**当场撤回**；
- Perplexity 的 P1 方向（**契约承认 `executing`**）**才是正确方向**；
- Perplexity 阶段 A-3 的断言建议（「已有 dispatcher receipt 的 executing 卡不可被规范化工具改写」）在本证据上成立。

---

## §4 `ready` 卡与 `durable_status=false`：证据

### §4.1 契约明文（`control_plane/contracts/task_lifecycle_contract.json`，sha256 `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e`，3,848 B）

```json
"derived_scheduler_views": {
  "inbox":  { "durable_status": false, "maps_to": "pre-normalization intake" },
  "ready":  { "durable_status": false, "maps_to": "dispatchable subset of pending" },
  "running":{ "durable_status": true,  "maps_to": "running" },
  "completed": { "durable_status": true, "maps_to": "completed" },
  "failed": { "durable_status": true,  "maps_to": "failed" }
}
```

- `canonical_statuses = ['pending','running','completed','awaiting_approval','failed']` —— **既不含 `ready`，也不含 `executing`**。
- ⇒ `ready` **是派生调度视图**（"dispatchable subset of pending"），**不是耐久状态**；`executing` 则**完全没有契约位置**。

### §4.2 卡本体现场事实（`control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json`）

| 字段 | 值 |
|---|---|
| sha256 | `dee7ca7b8c5f0ec65e481b0b8e91e05de3a9c90ac803fe666a35554d10e0272e` |
| size | 30,756 B |
| `status` | `ready` |
| `execution_agent` | `Cursor` |
| `revision` | `None` |
| 含 `authorization` 块 | **是** |
| `execution_authorized` | `true` |
| 卡内 `durable` 相关字段 | **无**（耐久性只在契约层表达，卡上不落字段） |
| `status_history` 条数 | **6** |
| `interim_execution_record.recorded_by` / `recorded_at` | `Hermes` / `2026-09-27T17:44:40+0800` |

⇒ 该卡当前处于「**有授权、有 agent、无耐久状态**」的组合：`ready` 语义上等于「可派发的 `pending` 子集」。

### §4.3 对 dispatchability 的影响

- 若自动派发通道**把 `tasks/ready/` 目录本身当作派发授权**，则该卡会被视为可自动派发；
- 但契约明确 `ready.durable_status = false`（非耐久视图），且 `authorization.expires_at = 2026-10-04T17:17:01+0800`；
- **Perplexity 的建议（已登记，待主人裁定）**：保留原状态，但在 admission 阶段输出 **`HOLD`**，reason code = `non_durable_task_state`，**而非 DISPATCH**。

---

## §5 P3 — 冻结指纹：预期 / 实测 / 责任边界

### §5.1 预期（测试侧的硬断言）

`test_ranking_snapshot.py:586` → `assert f["unchanged"] is True`（`f` 来自 `bw.score_history_fingerprints(ROOT)`，三元冻结比对：md5 / size / mtime_ns）。

### §5.2 实测（本次独立复现）

```
PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider -o addopts= -q test_ranking_snapshot.py
```

| 项 | 值 |
|---|---|
| 退出码 | `1` |
| 结果 | **2 failed / 48 passed** in 0.91s |
| 失败用例 | `test_score_history_originals_unchanged`、`test_real_repo_production_files_untouched` |
| 抓出点 | `test_ranking_snapshot.py:586` `assert f["unchanged"] is True` → `assert False is True` |

### §5.3 根因（结构性，非偶发）

- `.gitignore:13` → `/data/`
- `.gitignore:14` → `output/`

⇒ `output/` 与 `/data/` 被版本控制忽略 → **对 `git` 不可见**，任何「以 git 为真相源」的指纹/漂移检查都无法看见这两个目录的变化，而 PIT/生产指纹守卫（运行在仓库根）恰好监视它们。

### §5.4 责任边界（按 2026-09-22 主人裁定）

| 角色 | 归属 |
|---|---|
| 数据获取 / 落盘 / PIT 维护 / 覆盖核验 | **WorkBuddy** |
| 只读建模 / 评分 / 稳健性 / 报告 | **Hermes** |
| 编排 / 路由 / 权限检查 / 阶段确认 | **PI Agent** |

⇒ **控制面不得修复该漂移**（会越界改生产数据层）；Hermes 只登记缺口。本项已在 `control_plane/registry/POLARIS_BLOCKER_REGISTER.md`（sha256 `7027e1b220911593d7dc86042ba108d836736244a7a5ffea612faae19c1c9af2`，5,688 B）作为 **BLOCKER-01**、owner=`WorkBuddy` 只增式登记。

---

## §6 未决事项与停止条件（供主人裁定）

**未取证 / 未决**（不得由 Hermes 自行推断处置）：

1. `docs/` 信封根内的卡与产物现状 —— 本轮未展开；
2. 25 条 WARN 中 `allowed_path_outside_envelope` 的 5 条：是否补授权、还是核减 `allowed_paths` —— **不得推断**；
3. `execution_agent` 词汇表（现仅 `['Hermes','Cursor']`）是否纳入 `Perplexity` / `perplexity` / `Claude Code` —— 涉及治理基础，**待裁**；
4. 三张 `executing` 卡的 `status_history` 均已含 `dispatcher.validation` 的**拒绝跳**，而卡上 `authorization` 块存在性：WARN #22/#24/#26 报「无 `authorization` 块」（脚本读键名 `authorization`，三卡实际使用 `execution_authorized`）—— **这是键名口径差异，需主人裁定以哪个键为准**，Hermes 不做归一；
5. 本轮四项交付**未提交**（`git add` + `commit` 范围待主人明确）。

**停止条件（Hermes 自设）**：若后续任何动作会改写卡 / receipt / runtime 产物 / 信封外文件，**立即停止**并输出 `awaiting_approval`。

---

## §7 本文件不构成的行为

- 未修改契约（`canonical_statuses` 保持原状）；
- 未改动任何卡的状态、lane、`execution_agent`、授权；
- 未新建第二份信封；
- 未执行任何 git 写操作；
- 未触碰 `output/`、`/data/`、PIT 快照、`chain.jsonl`；
- 未对 29 条 findings 做任何升级 / 降级 / 豁免。

---

## §更正记录 A（2026-09-27 | Hermes | 只增不改）

**修订对象**：§1.1 的测试计数与耗时。

**触发**：D-1 落地时新增只读守卫 `control_plane/check_canonical_artifacts_readonly.py`，其批次 A 连续三次实测得到与 §1.1 **不一致**的计数，故回溯核查。

**核查结论**：§1.1 所记 `311 passed / 0 failed in 25.27s` **不可复现** —— 该次取证的命令未留档，属取证瑕疵。且 `320` 个测试耗时（23.30s）反而短于 `311` 个（25.27s），该数字自相矛盾，不采信。

**可复现命令（留档）**：

```
cd "/Users/kaka/stock 0518/adaptive_factor_search"
/usr/local/bin/python3 -m pytest -p no:cacheprovider -o addopts= -q tests/
```

**三次实测**：`320 passed / 0 failed`，退出码 `0`，耗时 22.66s / 23.01s / 23.30s。

**差异归因** —— `tests/` 共 12 个文件，其中 2 个由**外部写入者**在本轮之外改动：

| 文件 | mtime | 大小 | git 状态 |
|---|---|---|---|
| `tests/test_minute_no_lookahead.py` | 09-27 18:19:45 | 11,769 B | `??` 新增 |
| `tests/test_factor_discovery_no_lookahead.py` | 09-27 18:38:10 | 44,180 B | `M` 修改 |

（Hermes 最后触碰的 `tests/test_polaris_artifact_publish_contract.py` mtime = 09-27 18:12:59，在上述两项**之前**。）

⇒ 测试计数是**增长中的量**，变化来源在控制面之外，**不是**控制面回归。

**判据不变**：`0 failed` 是本文件唯一用作结论的判据，三次实测均为 0 failed。**权威值 = `320 passed / 0 failed`**；§1.1 的 `311` 读作「当时实测值、命令未留档、不予采信」。

**同批复核（未修订）**：本文件中 `test_ranking_snapshot.py` 复现一节所记 `2 failed / 48 passed in 0.91s` —— **已由本轮守卫独立复现并确认**（`--data-guards --guard test_ranking_snapshot.py` → `2 failed, 48 passed, 1 warning in 0.87s`），该数字**有效**。

**本文件其它章节未受影响。**
