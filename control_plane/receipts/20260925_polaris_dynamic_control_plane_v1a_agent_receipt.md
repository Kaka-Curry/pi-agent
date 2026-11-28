# Agent 回执 · Polaris Dynamic Control Plane v1-A（PROPOSAL_ONLY）

- task_id: `20260925_polaris_dynamic_control_plane_v1a`
- status: awaiting_approval
- 任务模式 / 授权: `PROPOSAL_ONLY` ｜ `execution_authorized = false` ｜ `task_mode = PROPOSAL_ONLY`
- 回执性质: 方案交付 + 停止条件触发（理由见 §5，可解析字段见文首）
- 执行通道: 本次运行由 `control_plane/task_dispatcher.py::build_prompt` 下发（`hermes -z <prompt> -t file --safe-mode --in <repo>`），下发约束为「只读声明输入 + 仅写本回执」
- 时间说明: 本次会话无 shell/执行工具（可用工具仅 read_file / search_files / write_file / patch），**无法读取系统时钟**，故不臆造生成时间；本回执的权威时间戳以 dispatcher 归档时写入 `20260925_polaris_dynamic_control_plane_v1a_dispatcher_receipt.md` 的 `timestamp` 为准
- 能力限制自证: 同一原因导致 **a)** 无法运行 pytest / 语法检查，**b)** 无法重算声明的 sha256，**c)** 无任何端口监听、无联网

---

## 1. Files read（本次实际读取，绝对路径）

| # | 路径 | 取用内容 |
|---|---|---|
| 1 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/runtime/POLARIS_DYNAMIC_CONTROL_PLANE_SPEC_V1.md` | v1 架构分层、Non-Goals、6 个核心屏幕、v1-A~v1-D 分期、验收标准、推荐下一步（394 行 / 14998 B） |
| 2 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/CONTROL_PLANE_CHARTER.md` | 权责表、权限等级 A–D、状态机 6 阶段、停止条件（113 行 / 8080 B） |
| 3 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/runtime/polaris_desktop.py` | 现有本地桌面入口（101 行）；`ensure_static_html()` + pywebview，浏览器回退 |
| 4 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/runtime/polaris_dashboard.py` | 现有渲染与快照实现（744 行）；`snapshot()` / `standard_state_model()` / `render_page(static_mode)` / HTTP `main()` |
| 5 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/runtime/polaris_dashboard.static.html` | 现有静态基线；内嵌 `STATIC_SNAPSHOT`、`Read-only static snapshot` 等 3 处静态化标记 |
| 6 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/runtime/polaris_dashboard.health.json` | HTTP-first 失败证据（24 行）：`state=missing-meta`、`http_ok=false`、`http_error=dashboard auto-start timed out waiting for metadata` |
| 7 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/tasks/`（递归列举） | 权威任务状态：`pending/`(仅 .gitkeep)、`running/20260925_polaris_dynamic_control_plane_v1a.json`、`awaiting_approval/`(仅 .gitkeep)、`completed/`(6 张历史卡) |
| 8 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/tasks/running/20260925_polaris_dynamic_control_plane_v1a.json` | 本卡磁盘真身（174 行 / 8950 B）：`status=running`、`status_authority=dispatcher.dispatch`、`status_updated_at=2026-09-25T07:37:52+08:00`、4 条 `status_history` |
| 9 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/receipts/`（递归列举） | 34 个工件；含本卡既有 dispatcher 回执与 33 份历史 receipt/log |
| 10 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/receipts/20260925_polaris_dynamic_control_plane_v1a_dispatcher_receipt.md` | 现存**上一轮** validation 记录：`awaiting_approval` / `dispatcher.validation` / `agent_receipt_status_state=not_read` / 07:29:51 |
| 11 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/runtime/`（递归列举，31 个文件） | 运行态工件：`polaris_dashboard.{py,log,pid,health.json,static.html}`、`poll_dashboard_health.py`、`routes/`(8)、`handoffs/LATEST.md`、多份 POLARIS_*.md |
| 12 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/runtime/task_card_visibility_20260925_polaris_dynamic_control_plane_v1a.json` | 上一轮 sandbox 不可见事件与根因、哈希对照（visibility marker，2630 B） |
| 13 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/task_dispatcher.py` | 派发器实现（769 行）：`validate()`、`parse_receipt_status()`、`decide_archive_status()`、`archive_card()` |
| 14 | `/Users/kaka/stock 0518/adaptive_factor_search/SYSTEM_ROLE_CONTRACT.md` | §任务模式 4 类语义（L60-65） |
| 15 | `/Users/kaka/stock 0518/adaptive_factor_search/tests/`（列举） | 既有 3 个 pytest 文件，确认 `tests/` 为既有测试根，非业务域 |

只读检索（未改内容）：`control_plane/` 下 `PROPOSAL_ONLY` 全文命中 60 处、`*.py` 清单、`SYSTEM_ROLE_CONTRACT.md` 存在性。

---

## 2. Files written

- **唯一写入**：`/Users/kaka/stock 0518/adaptive_factor_search/control_plane/receipts/20260925_polaris_dynamic_control_plane_v1a_agent_receipt.md`（本文件）
- 写入次数 = 1。**未创建、未修改、未删除任何其他文件**；无补丁落盘（0 applied patch / 0 diff on disk）；未生成任何派生 runtime 工件；未触碰 `tests/`。

---

## 3. Findings（全部来自本次磁盘读取，附行号证据）

- **F-1｜`control_plane/tasks/` 对现有面板完全不可见。** `polaris_dashboard.py` 的聚合只读 `queue/`、`active/`、`receipts/`（L219-270、L481-525 的 `standard_state_model()`/`snapshot()`），全文无任何 `tasks/` 路径。后果：本卡自身（5 态状态机、`tasks/running/*.json`、`status_history`）在现有 Dashboard 上**不存在**。→ DRM-1 的存在理由。
- **F-2｜HTTP-first 假失败已实证。** `polaris_dashboard.health.json` 记 `state=missing-meta`、`http_ok=false`、`auto_start.error=dashboard auto-start timed out waiting for metadata`；而静态渲染路径（`--render-static` L668-676、`render_page(..., static_mode=True)` L590-613）**完全不依赖该服务**。把这种环境噪声当成 Polaris 核心状态失败，正是 DRM-2 要替换的诊断。→ DRM-2 的存在理由 + 现成证据文件。
- **F-3｜local-static-first 的渲染基础已具备，缺口只在健康模型与聚合。** 静态页已内嵌 `STATIC_SNAPSHOT`，`render_page` 在 static 模式下把 live `tick()` 替换为 `render(STATIC_SNAPSHOT)`，且若模板漂移会 `RuntimeError` 拒绝产出仍依赖 `/api/status` 的页面（L599-610）。这是一条**必须保留**的不变量。→ DRM-4 已部分满足。
- **F-4｜现有快照硬编码了旧任务。** `snapshot()` 绑定 `POLARIS_PROGRESS.md`、`active/POLARIS-NAMING-REGISTRY.md`、`queue/inbox/20260923-155805__POLARIS-NAMING-REGISTRY__INBOX.md` 与 `STAGES A–E`（L20-26、L481-490）；`evaluate_phase2()` 的 `explicit_targets` 亦硬编码 `['POLARIS-NAMING-REGISTRY','FIX-C13-B']`（L365）。与 `tasks/` 的真实生命周期脱节。
- **F-5｜外部命令依赖会污染受限环境下的健康判定。** `pid_health()` 调 `ps`（L399-405）、`outside_changes()` 调 `git status`（L135-140）。受限环境下二者皆不可用，读模型必须把失败降级为 `unknown` 探针，而**不得**升级为 Polaris 核心失败（DRM-2/DRM-4 交叉要求）。
- **F-6｜卡状态与目录证据分叉（本卡自身）。** 磁盘真身在 `tasks/running/`（`running` / `dispatcher.dispatch` / 07:37:52 / 174 行），而派发给本次会话的卡是 `pending` 阶段快照（3 条 `status_history`、`status_authority=kaka.authorization`）。结论：读模型必须**以目录为权威**、以卡内 `status_history` 作可追溯链，且**不得**回填/搬迁历史（本卡遵守 `prohibited_actions` 第 1、2 项，未动任何卡）。
- **F-7｜同 task_id 的 receipt 会被覆写，历史状态可能互相冲突。** `receipts/20260925_..._dispatcher_receipt.md` 现存 07:29:51 的 validation 拒绝记录，dispatcher 在本次运行结束后会原路径重写。→ 读模型必须可重入、不得把 receipt 缓存当权威（对应 spec 失败模式 "conflicting receipt states"）。
- **F-8｜状态目录可能缺失或为空。** 本次文件扫描中 `control_plane/tasks/failed/` 无任何文件（空目录不会出现在文件列举中）。→ 读模型必须容忍缺失/空目录（对应 "missing task files"）。注：`task_dispatcher.py::resolve_paths().ensure()` 会创建全部 5 个目录。
- **F-9｜v1-A 在现有派发通道内没有可执行通道（关键环境限制）。** `validate()`（L566-577）要求 `task_mode ∈ {READ_ONLY, PROPOSAL_ONLY}` 且 `execution_authorized is False`；不满足即移入 `awaiting_approval/`，detail 文案为 "task_mode must be READ_ONLY or PROPOSAL_ONLY"。`task_card_visibility_*.json` 记录了上一轮正是因此被判 `awaiting_approval`（拒绝原因文案有误导性：真实原因是模式闸门，而非越权）。→ 这既是 DRM-2 所需「已知环境限制」的真实素材，也是本回执 §5 判定的直接依据之一。
- **F-10｜输入完整性部分核对（诚实标注）。** spec 声明 `bytes=14998`；本次读取报 `file_size=14998`、`total_lines=394` → **字节数一致**。声明的 `sha256=94a38f9c…f4fb` **本次无法重算**（无执行工具），标注 **UNVERIFIED**，不得据此声称哈希已校验。
- **F-11｜回执字段会被机械解析（对后续卡/UI 的实现提示）。** `parse_receipt_status()`（L271-325）只承认 key 恰为 `status` 的行、忽略围栏代码块、要求值只命中**一个**规范状态；`decide_archive_status()`（L339-425）中 `completed` 仅在「回执声明 completed **且** agent exit 0」时可达。→ 该约束必须体现在 UI 的「回执状态 / 归档权威」展示里，否则操作者会误读回执的自述状态。
- **F-12｜`SYSTEM_ROLE_CONTRACT.md` 与本次下发约束的语义差。** 契约 §任务模式 L63：`PROPOSAL_ONLY` = 「可生成方案、diff 草案、测试和回滚计划；不得应用补丁」；而本次 dispatcher 下发约束更严：**只读输入 + 仅写回执**。二者不冲突（更严者胜），但意味着**测试文件与 diff 草案在本次运行中亦不可落盘**。

---

## 4. 本次会话的边界自证

- 只读操作：15 处文件读取/枚举（§1），全部为 repo 内控制面工件与治理文件。
- 写操作：仅 §2 一件。**0 次** patch/应用、**0** 次 git 写操作、**0** 次联网、**0** 次端口绑定、**0** 次 cron/launchd/LaunchAgent 相关命令、**0** 次业务脚本（日链/刷新器/发布器/优化器）调用、**0** 次读取或输出密钥/token/凭证。
- 未新增派生 runtime 工件（`polaris_read_model.json` 等一律**未创建**）。

---

## 5. 停止条件与判定依据（为何是 awaiting_approval 而非 completed）

本次下发的非协商约束要求：「You may inspect declared inputs and **write only the receipt**」，并规定「**If any requirement conflicts with these constraints, stop and use status awaiting_approval**」。本卡的 `required_deliverables` 与该约束**实质冲突**：

1. **DRM-1** 要求「**实现**可重复构建的聚合逻辑」；
2. **DRM-2** 要求「**替换或隔离** HTTP-first 诊断逻辑」；
3. **DRM-3** 要求 Dashboard 落地 4 个可用区域（须改 `polaris_dashboard.py` + 重生成 `polaris_dashboard.static.html`）；
4. **DRM-4** 要求核心渲染与测试不依赖 HTTP（可断言，但需代码改动才成立）；
5. **DRM-5** 要求**新增** `tests/test_polaris_dynamic_read_model.py` 并**跑通**离线测试与语法检查，回执列出「精确命令 + 结果」。

其中第 5 项在本次通道下**不可能满足**：既不许新增或修改任何文件，也无 shell 可运行 pytest/语法检查（见文首「能力限制自证」）。`acceptance` 第 2 条（「离线测试与必要语法检查必须通过」）因此**不可达成**。按卡内 `authority_order`，授权字段（`PROPOSAL_ONLY` / `execution_authorized=false`）优先于 deliverable 清单，故不构成越权；但「deliverable 已被真实交付」这一命题**不成立**。

因此：若声明 `completed`，dispatcher 会把本卡归档进 `tasks/completed/` 并把卡内 `status` 同步为 `completed`（`archive_card()` L507-563），从而在**文件权威层**留下「v1-A 已实现」的假记录——这与 charter 的停止条件「Conversation context and disk state disagree」「expected artifacts are missing」及 spec 的 "Failures should become visible artifacts" 直接相悖。故本回执声明 **awaiting_approval**（档案落 `tasks/awaiting_approval/`），由 Kaka 裁定后续通道与实施授权；**未实施 ≠ 失败**，故不声明 `failed`。

---

## 6. 方案（v1-A Dynamic Read Model 设计提案 — 全部 UNAPPLIED，未写入任何文件）

### 6.1 文件级改动清单（提案；仅候选，需 Kaka 批准）

| # | 目标 | 类型 | 要点 |
|---|---|---|---|
| P-1 | `control_plane/runtime/polaris_read_model.py` | 新增（聚合层） | 纯函数、只读、可重复构建；无网络/无端口/无硬 subprocess 依赖 |
| P-2 | `control_plane/runtime/polaris_health.py` | 新增（静态优先健康） | 见 §6.3 字段契约；`core_state` 只由本地文件事实决定 |
| P-3 | `control_plane/runtime/polaris_dashboard.py` | 修改 | 接 L-1 读模型；`PAGE` 拆为 4 面板；HTTP 服务降级为可选 `--serve`；**保留** L599-610 模板漂移守卫与 `--render-static` |
| P-4 | `control_plane/runtime/polaris_dashboard.static.html` | 再生（派生） | 由 `--render-static` 重建，可随时从权威文件重建 |
| P-5 | `control_plane/runtime/polaris_dashboard.health.json` | 改写或并列新档 | 现文件作为 HTTP-first 误报**证据**保留（重命名/留档方式需 Kaka 定，因其属 `allowed_paths`） |
| P-6 | `control_plane/runtime/polaris_desktop.py` | 最小改动 | `ensure_static_html()` 增加显式 `--refresh` 重建；不引入服务、不改刷新频率语义 |
| P-7 | `tests/test_polaris_dynamic_read_model.py` | 新增 | 见 §6.5；`tmp_path` fixture，不依赖联网/账户/端口 |
| P-8 | `control_plane/runtime/polaris_read_model.json`（派生） | 新增（可选） | UI 缓存；**必须**能由 P-1 从权威文件逐字节重建（除 `generated_at`） |

### 6.2 DRM-1 读模型数据契约（草案）

```json
{
  "schema": "polaris.read_model/1",
  "generated_at": "ISO8601",
  "authority": {
    "tasks_dir": "control_plane/tasks",
    "receipts_dir": "control_plane/receipts",
    "runtime_dir": "control_plane/runtime"
  },
  "task_counts": { "pending": 0, "running": 1, "awaiting_approval": 0, "completed": 6, "failed": 0 },
  "tasks": [
    { "task_id": "...", "dir_state": "running", "card_status": "running",
      "status_authority": "dispatcher.dispatch", "status_updated_at": "...",
      "status_history_len": 4, "objective": "...", "expires_at": "...",
      "approval_class": "B", "task_mode": "PROPOSAL_ONLY",
      "receipts": [ { "path": "control_plane/receipts/...", "kind": "agent|dispatcher|log",
                      "declared_status": "completed|awaiting_approval|failed|null",
                      "receipt_state": "declared|missing|unknown|conflict|not_read" } ],
      "anomalies": ["DIR_STATE_NE_CARD_STATUS", "RECEIPT_CONFLICT", "..."]
    }
  ],
  "agent_activity": [
    { "agent": "Hermes|WorkBuddy|PI Agent|Perplexity", "last_task_id": null,
      "last_artifact": null, "last_status": null, "next_input": null, "updated_at": null,
      "integration": "derived_from_files_only" }
  ],
  "runtime_health": { "...": "见 §6.3" },
  "environment_limits": [ { "id": "socket_bind", "detected": true, "evidence": "control_plane/runtime/polaris_dashboard.health.json" } ]
}
```

不变量（可直接作为测试断言）：**I-1** 除 `generated_at` 外，同一磁盘状态下两次构建字节一致（键序稳定、列表按 `task_id` 排序）；**I-2** 每张卡必来自 `tasks/{5 态}/` 的真实文件，绝不来自 UI 缓存；**I-3** 无 socket / 无 HTTP / 无联网；**I-4** `ps`/`git` 探针失败 → `unknown`，不得污染核心健康；**I-5** 缺失/畸形输入计入 `anomalies` 而非抛异常。

### 6.3 DRM-2 静态优先健康契约（关键验收点）

```json
{
  "core_state": "HEALTHY | DEGRADED | BLOCKED",
  "checks": [ { "id": "static_artifact|desktop_launcher|derived_metadata|read_model_rebuild",
                "area": "static", "state": "ok|warn|error|unknown", "detail": "..." } ],
  "static_artifact":     { "path": "control_plane/runtime/polaris_dashboard.static.html", "exists": true, "age_seconds": 0 },
  "desktop_launcher":    { "path": "control_plane/runtime/polaris_desktop.py", "exists": true, "pywebview_available": false },
  "derived_metadata":    { "path": "control_plane/runtime/polaris_read_model.json", "exists": true, "stale": false },
  "optional_live_service": { "enabled": false, "state": "not_attempted", "bind_result": null,
                             "note": "live service is optional and never a failure cause" },
  "environment_limits":  [ { "id": "socket_bind", "detected": true,
                             "evidence": "control_plane/runtime/polaris_dashboard.health.json",
                             "remediation": "use local static mode; no port binding required" } ]
}
```

判定规则：`core_state = worst(checks where area == "static")`；`optional_live_service.enabled=false` 或 `state in {not_attempted, unavailable}` **不得**使 `core_state` 变为 `BLOCKED`（这正是 DRM-2 的验收语句）。F-2 的 `health.json` 转为**环境限制证据**而非核心失败。

### 6.4 DRM-3 四区域 UI 布局（每块显式标注数据来源，满足 acceptance #4）

| 区域 | 回答的问题 | 数据来源（权威/派生） |
|---|---|---|
| **Overview** | 现在发生什么 | `task_counts` + 待批/失败卡（权威）+ 最近 receipt（权威）+ `core_state`（派生）+ 环境限制条 |
| **Task Board** | 有哪些工作、处在什么阶段 | `tasks/{5态}/*.json`（权威）：按 dir_state/agent/class/日期筛选、分组；含 `status_authority` 与 `status_history` 全链；可展开卡原始 JSON |
| **Agent Activity** | 四个 agent 在做什么 | 由 `receipts/` + 卡 `execution_agent/orchestrator` 派生；四块摘要（最近触碰卡 / 最近工件 / 最近状态或阻塞 / 下一输入 / 更新时间）+ **显式声明「无原生会话集成」**（遵守 acceptance #5） |
| **Runtime Operations** | Polaris 自身体检 | 静态工件新鲜度、launcher 可用性、派生 JSON 新鲜度、可选 live service、已知环境限制、最近健康检查失败（`polaris_dashboard.log`、`poll_dashboard_health.log`） |

Task detail：objective/`objective_frozen_statement`、`allowed_paths`、`prohibited_actions`、当前状态与权威、关联 receipt/dispatcher log、测试结果与验证注记、rollback 文本。

### 6.5 DRM-5 测试矩阵（新增 `tests/test_polaris_dynamic_read_model.py`，本次**未执行**）

- **T1** 任务计数：`tmp_path` 造 5 目录 + 若干卡 → `task_counts` 精确；空目录/缺失目录不抛异常。
- **T2** receipt 聚合：`*_agent_receipt.md` / `*_dispatcher_receipt.md` / `*.log` 正确 join 到 `task_id`；用 `task_dispatcher.parse_receipt_status` 的语义断言（缺 status / 多状态冲突 → `unknown`/`conflict`），覆盖 F-7。
- **T3** 静态优先健康：`monkeypatch socket.socket` 抛异常 → 仍产出 `core_state=HEALTHY`（证明零端口依赖）。
- **T4** 端口受限降级：`optional_live_service.state="not_attempted"` → `core_state` 不为 `BLOCKED`（DRM-2 验收语句）。
- **T5** 页面/数据生成：两次 `build_read_model()` 除 `generated_at` 外一致（I-1）；`render_page(static_mode=True)` 产物断言不含 `api/status`、含 4 个区域标题（I-3）。
- **T6** 缺卡/畸形输入：坏 JSON、缺 receipt → 计入 `anomalies`，不抛异常（I-5）。

拟用命令（**本轮 not_run**，无执行工具）：
```
python3 -m pytest tests/test_polaris_dynamic_read_model.py -q
python3 control_plane/runtime/polaris_dashboard.py --render-static
python3 -m py_compile control_plane/runtime/polaris_read_model.py control_plane/runtime/polaris_health.py control_plane/runtime/polaris_dashboard.py
```

### 6.6 明确不做（守住 `objective_frozen_statement`）

v1-B 命令控制台与意图路由、v1-C 真实 agent pane / 会话桥接 / 账户登录、v1-D RAG / 向量库 / 语义索引 / 联网检索、任何常驻 HTTP 服务作为核心功能、任何业务域写操作——**全部不在 v1-A 范围内，方案中亦不实现**。

---

## 7. 受保护域未修改（明文声明）

**本次会话未修改任何受保护域。** 具体地：

- `prohibited_domains` 七项 —— `holdings`（持仓）、`trading`（交易）、`scoring_math`（评分数学）、`production_scheduling`（生产调度）、`publish_policy`（发布策略）、`business_state_execution`（业务状态执行）、`agent_native_chat_accounts`（agent 原生会话/账户）—— **改动数均为 0**；
- 未修改任何业务生产代码、脚本、配置、数据、审计结果、持仓、交易、评分或发布策略；未调用日链、刷新器、发布器、Hermes 优化器或任何会写业务文件的命令；
- 未修改 `control_plane/tasks/` 下任何既有或历史任务卡（含本卡）；未移动、重命名、删除或回填任何既有任务卡或 receipt；
- 未修改 `SYSTEM_ROLE_CONTRACT.md`、`AGENTS.md`、生产合约或业务治理规则；
- 未修改 `scripts/hermes/`、LaunchAgent、cron、launchd、定时器、写入窗口或刷新频率；
- 未启动或依赖任何 HTTP 服务，未绑定任何本地端口，未联网，未读取或输出任何密钥/token/凭证，未执行任何 git 写操作。

---

## 8. Rollback（本卡不自行执行）

- 本次唯一产物为本回执。回滚 = 经 Kaka 明确批准后删除该回执文件；此外无文件需要恢复（P-1~P-8 全部未创建、未修改）。
- 原卡 `rollback` 段列出的 `polaris_dashboard.py`、`polaris_desktop.py`、`polaris_dashboard.static.html`、`polaris_dashboard.health.json` **本次均未被触碰**，`tests/test_polaris_dynamic_read_model.py` **未创建**。
- 若后续批准实施，应按 charter「Execution defaults」在实施前先建 baseline（含哈希），并在实施卡中写明恢复路径。

---

## 9. 需 Kaka 裁定的事项（本卡不得代决）

- **K-1｜执行通道**：v1-A 实施需 `EXECUTION_AUTHORIZED`，但现有 dispatcher 仅接收 `READ_ONLY`/`PROPOSAL_ONLY` 且要求 `execution_authorized=false`（F-9）。请裁定：人工执行，或先立一张 dispatcher 通道扩展卡，或改为 Kaka 本地手动运行。
- **K-2｜实施授权**：是否按 §6 实施 DRM-1~DRM-5（Class-B，路径限于 `allowed_paths`）。
- **K-3｜工件命名与去留**：派生工件 `polaris_read_model.json` / `polaris_health.json` 的命名，以及现存 `polaris_dashboard.health.json`（HTTP-first 误报证据）是改写还是留档。
- **K-4｜复归路径**：本卡归档至 `tasks/awaiting_approval/` 后，由谁、以何卡将其重新入队（本卡不得移动/回填任何卡）。
- **K-5｜哈希补验**：spec 声明的 `sha256` 本次未能重算（F-10），如需确证，请在具备执行权限的通道中补验。

---

## 10. 回执状态的可解析性说明

本回执**仅含一处** `status:` 声明（位于文首字段区），值为 `awaiting_approval`。文中出现的 `card_status`、`dir_state`、`declared_status`、`status_authority`、`status_history`、`status_updated_at`、`optional_live_service.state` 等键名均**不是** `status`，不会被 `parse_receipt_status()` 计为声明；含 JSON 的片段已置于围栏代码块内（解析器忽略围栏内容）。故本回执不会被判为 "conflicting"/"unrecognised"，并会按 `awaiting_approval` 归档至 `control_plane/tasks/awaiting_approval/`。
