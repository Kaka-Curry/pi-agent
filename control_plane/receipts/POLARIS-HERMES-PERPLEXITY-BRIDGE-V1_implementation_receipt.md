# POLARIS-HERMES-PERPLEXITY-BRIDGE-V1 实施回执

- **任务**: 在受限边界内打通 Polaris Control Plane ↔ Perplexity 的「受限任务桥接链路」（Phase A 服务层 / Phase B 最小收紧 / Phase C 测试与回执）
- **仓库**: `/Users/kaka/stock 0518/adaptive_factor_search`
- **回执撰写日**: 2026-09-27（证据采集时刻 `2026-09-27T15:02:30+0800`）
- **git**: 分支 `main`，HEAD `bc379b2`；`git status --porcelain` = **160**
- **服务版本**: `service_version = 1.0.0`，契约 `control_plane.bridge_service/1.0`
- **状态**: `completed`（本回执即交付物；测试验收见 §7，未验证项见 §9）

---

## 1. 边界合规声明

- 本回合全部读写仅落在 `control_plane/` 与 `tests/`。
- **未**触碰 `holdings` / `trading` / `scoring_math` / `production_scheduling` / `publish_policy` 任何路径。
- **未**执行交易、持仓、评分、行情、发布、生产调度、外部网络调用或桌面 UI 自动化。
- **未**删除任何历史任务卡、回执或日志；**未**移动/重命名/删除任何任务卡。
- `authorization` 块全程**只校验、不创建、不篡改**：`submit_task` 在授权缺失时直接拒绝（实测：`blocked` + `request_missing_required_fields`，且 `queue/inbox/` 无新增文件）。
- 未修改业务逻辑以绕过审批；未伪造审批、执行完成或验收通过。
- git 仅只读（无 commit/push/reset/clean/rebase/checkout/filter-branch）。扫描排除 `.venv` `__pycache__` `data_cache` `.git` `node_modules`。

---

## 2. 交付物与真值（sha256 全值 / 行数 / 字节）

| 件 | 类别 | 行数 | 字节 | sha256 |
|---|---|---|---|---|
| `control_plane/runtime/polaris_bridge_service.py` | 新增（Phase A，本回合再补 3 处） | 1631 | 68,895 | `1035e1b4324b87e5ac77e224299bb3b635c45df3c26b73c2ce9e4e3ea0dbb71c` |
| `control_plane/contracts/polaris_bridge_service_v0.json` | 新增（Phase A 契约） | 191 | 12,403 | `45fd0f736a4a623b79ec6f7f5fd1655450feb81c771194d2fe74a5731040e2a6` |
| `tests/test_polaris_hermes_perplexity_bridge_e2e.py` | 新增（主 E2E，35 用例） | 779 | 33,331 | `61b1bb09a32c2e665c832615f7e4f5e215913a6340ebbeb21cd19afc6bea7810` |
| `control_plane/runtime/polaris_executor_adapters.py` | 受授权改动（2026-09-27T12:39 验收件） | 274 | 17,035 | `bf73f65fa40be4a1355e309321fac85a72c724180a18c8478a279276aa10545c` |
| `control_plane/runtime/polaris_queue_runner.py` | 受授权改动（同上） | 102 | 7,089 | `78cadb32fe8f8eb04f8b2a8a541636f72fa479ed95d2f530a87e9a68e60a56cb` |
| `tests/test_polaris_executor_adapters.py` | 断言更新（5 处） | 265 | 15,742 | `552159c463be9fdbfc710a57a6d3ebb791722fb6704839990f6738d175cb2ab5` |
| `tests/test_polaris_queue_runner.py` | 断言更新（1 处）+ 新增 2 用例 | 46 | 3,792 | `c55493147af4fd58e4f46396bfa448bd2b74d0247db0f5102857fa656faadb03` |

> 本回执不记录自身哈希/字节（自引用禁写）。上表哈希采集于 `2026-09-27T15:02:30+0800`，采集后未再编辑这 7 个文件。

---

## 3. Phase A —— 纯新增服务层（策略零复制）

`polaris_bridge_service.py` 按路径加载 `control_plane/hermes_dispatcher_bridge.py`，**复用其常量与 `evaluate_gate`** 作为唯一闸门事实源，服务层只做「收单 → 校验 → 受限派发 → 回执 → 状态查询」。

- 5 op 接口：`submit_task` / `poll_status` / `fetch_result` / `cancel` / `describe_capabilities`（实测 `--op caps` 返回上述 5 项）。
- CLI：`--op {submit,poll,fetch,cancel,caps}`，JSON 出参字段 `{status, ok, reason, reason_code, details, operation, status_authority, service_version, service_contract}`。
- 退出码映射（源码 `_exit_code_for`，行 1577–1587）：`completed/submitted/duplicate_submission/unavailable/missing → 0`；`blocked → 2`；`awaiting_approval → 3`；`failed → 4`。实测：`--op fetch` 对未归档卡 → `RC=3`；`--op poll` 未知任务 → `unavailable, RC=0`；`--op caps` → `RC=0`。
- 契约 `polaris_bridge_service_v0.json`：字段表 + 6 态映射 + 37 reason code + 完成态证据规则 + lane 冲突规则。

---

## 4. Phase B —— 最小收紧（逐条，主人已授权，改动仅限每处列明）

### 4.1 `control_plane/runtime/polaris_executor_adapters.py`（3 处）

| # | 位置 | 改动 | 理由 |
|---|---|---|---|
| B1 | 文件头常量块 | 展开/补全 `ROOT` / `BRIDGE_SCRIPT` / `QUEUE_INBOX` / `QUEUE_READY` / `RECEIPTS` 路径常量 | 服务委托与回执读取需要统一路径来源，避免各处硬编码 |
| B2 | `PerplexityLocalAdapter`（G5） | 由「`not implemented in v0`」改为实现 `poll_status` / `fetch_result` / `cancel`，走**同一只读读取器**（与服务层同判定） | 关闭 G5；三方适配器不得各持一套完成态口径 |
| B3 | `HermesAdapter.poll_status` | 改为**只读**：读卡 lane + 由完成证据精化，不再无证据判 `completed` | 关闭「无证据自报完成」路径 |
| B4 | `describe_capabilities` | `operations` 补全为 5 op | 能力自述与实现一致 |

### 4.2 `control_plane/runtime/polaris_queue_runner.py`（3 处）

| # | 改动 | 理由 |
|---|---|---|
| B5 | 新增 `bridge_service()` 惰性加载器（按本目录路径加载服务层）+ `spec is None or spec.loader is None` 空值守卫 | runner 需要服务层作完成态裁决，但不引入硬 import 依赖 |
| B6 | 默认执行器由 `(lambda _: {'status': 'completed'})` 改为 `no_channel_executor` | **无通道 = 无产出**，原默认执行器会无条件自报完成，属伪造完成 |
| B7 | 终止状态校验：执行器返回的 `status` 不在 `TERMINAL` 内 → 归 `failed` | 绝不信任自报终态 |

### 4.3 `control_plane/runtime/polaris_bridge_service.py`（本回合追加 3 处）

| # | 改动 | 理由 |
|---|---|---|
| B8 | `evaluate_completion(…, *, require_archived_card=True)`：把「lane=completed + card_status=completed」两项证据改为**可选**（默认仍需，归档决策用；报告场景可关） | 报告场景需区分「未归档」与「证据矛盾」，不能一律判未完成 |
| B9 | 新增 `completion_gate(task_id, root)`：作为「卡可否移入 completed lane」的唯一裁决入口，供 queue runner 调用 | 完成态裁决单一入口，runner 不自行判完成 |
| B10 | `load_bridge` / `_bridge_script`：给定 `root` 缺 `hermes_dispatcher_bridge.py` 时按代码位置回退（`resolve().parents[1]`），`_BRIDGE_CACHE` 命中逻辑相应调整 | 使沙盒/隔离根亦可加载闸门（修本回合 `load_bridge` raise） |

---

## 5. 测试断言更新（6 处，逐条）

> 更新依据：旧断言把「回执文件存在」等同于「任务完成」，与架构规格中「仅当交付物齐全、验收通过、回执完整、进程无异常才可写 completed」冲突。**未删除任何测试**，仅改名为可证伪语义。

| # | 文件 | 旧断言 | 新断言 | 实测依据 |
|---|---|---|---|---|
| T1 | adapters | `HermesAdapter.submit_task` 返回 `submitted` + `mode == 'receipt_first_bridge_stub'` | `ok is False`、`status == 'blocked'`、`reason_code == 'request_missing_required_fields'`，reason 含 `expected_receipt_path` | 旧断言要求「服务伪造 submitted」，与幂等/授权校验冲突 |
| T2 | adapters | `fetch_result('CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA')` == `completed` | `awaiting_approval` + `completion_evidence_contradicted` + `missing_evidence ⊇ {card_in_completed_lane, card_status_completed, agent_receipt}` + `conflict_detected is True` + `lanes_occupied == ['executing']` | 实测：该卡 dispatcher 回执自身声明 `AWAITING_APPROVAL`，`agent_receipts` 为空，存在 2 个 `.promoted` 影子副本 → 判完成即为伪证 |
| T3 | adapters | 孤立样本 pending 卡无回执 → `missing` | → `submitted` + `task_lane == 'pending'` | 无回执应报真实 lane，不再一律 `missing` |
| T4 | adapters | 孤立样本 completed lane 卡缺 agent 回执 → `completed` | → `awaiting_approval` + `completion_evidence_incomplete` + `missing_evidence ⊇ {agent_receipt}` | 完成态需 agent 回执；lane 位置不足以证明完成 |
| T5 | runner | `pending` 卡 → 直接 `completed` 归档 | `awaiting_approval` 归档，且不落 `pending/` | 默认执行器改为 `no_channel_executor` 后无完成证据 |
| T6 | runner | （新增 1 处断言） | 有证据（dispatcher + agent 回执均 `Status: COMPLETED`）才落 `completed/` | 证明收紧后完成路径未被堵死 |

新增 2 用例（runner）：`test_runner_downgrades_executor_completed_claim_without_evidence`（执行器自报 completed 无证据 → 降级 + 事件 `completion_claim_rejected`）、`test_runner_archives_task_only_when_completion_evidence_is_present`。

---

## 6. 状态迁移（改前 → 改后）

| 场景 | 改前 | 改后 |
|---|---|---|
| runner 默认执行器（无通道） | 无条件 `completed` | `awaiting_approval`（无证据不复写完成） |
| 执行器自报 `completed` 但无证据 | 直接归档 `completed/` | 降级 `awaiting_approval` + 事件 `completion_claim_rejected` |
| dispatcher + agent 回执均声明 COMPLETED | — | 归档 `completed/`（唯一放行路径） |
| `fetch_result` 卡在 `executing` 且有影子副本 | `completed` | `awaiting_approval` / `completion_evidence_contradicted` |
| `fetch_result` pending 卡无回执 | `missing` | `submitted`（报真实 lane） |
| `poll_status` completed lane 缺 agent 回执 | `completed` | `awaiting_approval` / `completion_evidence_incomplete` |
| `submit_task` 请求缺必填字段 | stub `submitted`（`receipt_first_bridge_stub`） | `blocked` / `request_missing_required_fields`，不落盘、不造授权 |
| CLI `--op fetch` 未归档卡 | — | `RC=3`（`awaiting_approval`），`status_authority = bridge.service.completion_evidence` |
| CLI `--op poll` 同卡 | — | `executing`（按 lane 如实，不越级声称完成） |
| CLI `--op cancel` | — | `unavailable`（v0 仍 fail-closed，无副作用） |

---

## 7. 测试执行记录（命令 + 结果真值）

解释器：`/usr/local/bin/python3`（python.org 3.14.3 + pytest 9.0.2）。统一前缀：`PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -q -p no:cacheprovider`。计数取自 `--junitxml`（本仓 `pytest.ini` 设 `addopts = -q`，终端摘要行不打印，故以 JUnit XML 为准）。

| # | 范围 | 命令（省略统一前缀） | 结果 |
|---|---|---|---|
| R1 | **原 92 项基线回归**（adapters/queue_runner/policy_engine/dispatcher_bridge） | `--junitxml=$S/base.xml tests/test_polaris_executor_adapters.py tests/test_polaris_queue_runner.py tests/test_polaris_policy_engine.py tests/test_hermes_dispatcher_bridge.py` | **94 passed / 0 failed / 0 error / 0 skipped**（= 原 92 项全绿 + 本回合新增 2 项 runner 用例；92 项原件计数未变：adapters 21 + policy 10 + dispatcher 57 + queue 4） |
| R2 | 桥接链路 5 文件 | 上述 4 文件 + `tests/test_polaris_hermes_perplexity_bridge_e2e.py` | **129 passed / 0 failed**（35 + 94） |
| R3 | **全套 `tests/`** | `--junitxml=$S/full.xml tests/` | **204 tests: 199 passed / 5 failed / 0 error / 0 skipped**；5 项失败全部落在 §9.1 既有失败（与桥接链路无关） |
| R4 | 真实服务 CLI 冒烟（只读） | `--op caps` / `--op poll --task-id …` / `--op fetch --task-id …` / `--op cancel --task-id …` | 退出码 `0 / 0 / 3 / 0`；无仓库写入（porcelain 前后均 160） |

`$S = $HOME/.hermes/cache/scratch`（JUnit XML 落在 scratch，未污染仓库）。

---

## 8. 已知缺陷登记（**不修**，仅登记）

### 8.1 既有失败 5 项（非本回合引入，证据见下）
`tests/test_polaris_agent_slots_v1c.py`（4 项）+ `tests/test_polaris_dynamic_read_model.py::…::test_agent_slots_shape_and_canonical_entries`（1 项）。失败面为 v1-C agent-slots 数据面（`+00:00` vs `+08:00` 时区、契约 adapter 集合缺 `future_adapter`、`current_task.task_id` 指向 `POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF`）。
**归属证据**：① 两文件 `grep` 对 `polaris_executor_adapters` / `polaris_queue_runner` / `polaris_bridge_service` **零命中**，不可能受本回合改动影响；② 其数据源 `control_plane/runtime/polaris_agent_slots.v1c.json` mtime `2026-09-27 12:10:26`，早于本回合 Phase B 编辑（`14:57:12` / `14:58:19`）。

### 8.2 G7 政策漂移（**不改政策文本**）
`control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md`：§Implementation status 仍称闸门仅允许 `control_plane/`（代码实为三根 Class-B）；§4 称该域「不得授权 `EXECUTION_AUTHORIZED`」（代码对全模式一视同仁）。**待人工裁定**。

### 8.3 G8 模板缺键
`REQUEST_TEMPLATE` 授权块缺 `execution_authorized`，而 `AUTHORIZATION_REQUIRED_KEYS` 要求该键 → 照模板抄写的请求可能过不了自身闸门。**待人工裁定**。

### 8.4 C1/C2 多 lane 副本（按主人裁定**维持现状不动**）
- C1 `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA`：权威副本 `tasks/executing/CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json`；影子 `tasks/pending/CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json.promoted`、`tasks/awaiting_approval/CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json.promoted`（实测服务返回 `shadow_copies` 恰此两条）。
- C2 `20260926_polaris_control_panel_v1c_agent_slots`：`awaiting_approval/*.json.promoted` + `executing/*.json`。
- 服务对影子副本一律记 `conflict_detected = True` 并**永不据此判 completed**（只报 `awaiting_approval`），符合裁定。

### 8.5 测试副作用（**未消除**）
运行 `tests/test_polaris_dynamic_read_model.py` 会重写仓库内 `control_plane/runtime/polaris_dashboard.validation_report.json`（未跟踪；`generated_at 2026-09-27T15:03:28+08:00`）。mtime 变更试验：跑该文件前 `1790492517` → 跑后 `1790492608`（changed=YES）。`git status --porcelain` 由 159 变 160 的归属**未能确证**即此文件，登记为未结。

---

## 9. 未验证项 / 未做项

1. **合法请求的真实落盘未演练**：为避免写真实 `queue/inbox/`，本回合未对真实仓库提交完整合规请求；该路径由 E2E 沙盒覆盖（35 passed）。
2. **`--dispatch` 未演练**：真实 agent 外呼（`timeout 900`）需要显式 `--hermes-bin`，测试永不使用；本回合亦未调用。
3. **`cancel` 未实现真实撤销**：v0 保持 fail-closed（返回 `unavailable`）。
4. **G7/G8、C1/C2、§8.5 副作用**：均只登记，未改动。
5. **完整 `polaris_bridge_service.py` / 契约 JSON / E2E 全文**：未逐行复核，验收以实测行为（§7 R2/R4）+ 哈希（§2）为准。

---

## 10. 风险 / 回滚 / 人工审批点

**残余风险**
- 完成态口径收紧后，历史「有回执即完成」的调用方若依赖旧语义会得到 `awaiting_approval`（fail-closed，方向安全，但可能阻塞既有自动化）。
- `submit_task` 落盘 `queue/inbox/` 是写操作：写安全依赖幂等（同 `task_id` 已存在即拒、绝不覆盖）+ 确认无守护进程自动消费 inbox。

**回滚**
- 可**直接删除**的纯新增件：`polaris_bridge_service.py`、`polaris_bridge_service_v0.json`、`test_polaris_hermes_perplexity_bridge_e2e.py`、本回执。
- ⚠️ **`polaris_executor_adapters.py` 与 `polaris_queue_runner.py` 均为 git 未跟踪（`??`）**，且全仓 `find` 未发现任何前像备份副本 → **`git checkout` 无法恢复**，回滚只能用 §4 逐条反向 patch。**建议**：下轮开始前先对这两件做前像备份。

**须人工审批的最小动作**
1. 修改 `hermes_dispatcher_bridge.py` 的任何策略常量或闸门逻辑。
2. G7 政策文本修正；G8 模板补 `execution_authorized` 键。
3. C1/C2 任意 lane 文件移动或清理 `*.promoted` 影子。
4. 启用 `--dispatch` 真实 agent 外呼（含传 `hermes_bin`）。
5. 消除 §8.5 测试副作用（改测试或改 dashboard 生成路径）。
6. 修 §8.1 的 5 项既有失败（属 v1-C agent-slots 数据面，需先裁定 C2 卡归属）。

---

## 11. 本回合执行的只读/写动作清单

1. 读 `polaris_bridge_service.py`（多段）、`polaris_executor_adapters.py`、`polaris_queue_runner.py`、两测试文件、`test_polaris_hermes_perplexity_bridge_e2e.py`。
2. 写（patch）：§3/§4/§5 所列文件与位置。
3. 跑测试：§7 R1–R4。
4. 采哈希/字节/行数：§2（采集时刻 `2026-09-27T15:02:30+0800`）。
5. 未发生：任何任务卡移动、回执覆盖、业务域读写、网络调用、密钥读取。
