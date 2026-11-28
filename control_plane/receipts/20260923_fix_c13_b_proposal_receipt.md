- Task ID: 20260923-FIX-C13-B-PROPOSAL
# 回执 · 20260923_fix_c13_b_proposal

- 任务：`CREATE_FIRST_READ_ONLY_TASK_CARD_FOR_FIX_C13_B`
- 执行代理：**Hermes**（orchestrator：任务卡创建与只读方案编排）
- 任务模式：`PROPOSAL_ONLY` ｜ `execution_authorized = false`
- 项目根目录：`/Users/kaka/stock 0518/adaptive_factor_search`
- 回执生成时刻：2026-09-23 09:25 CST（CST = UTC+08:00）
- **本任务唯一落盘 = 任务卡 1 件 + 本回执 1 件。**

---

## 1. 已读取的输入文件列表

### 1.1 内容已通读（按任务书「必须先读」顺序）

| # | 文件 | 字节 | mtime | SHA-256 |
|--:|---|--:|---|---|
| 1 | `SYSTEM_ROLE_CONTRACT.md` | 4,369 | 2026-09-23 09:21:30 | `d5e1ef7c442ac652c93c2c30402e5e684dd795ce606f50915e6b0d7e4c7877ac` |
| 2 | `AGENTS.md` | 3,383 | 2026-09-23 09:20:19 | `84c7e63e56e1c5d601f4cf5e9d4ed216b8412b3d15b5efd65fd3fb4654271fee` |
| 3 | `output/audit/c12_c13_governance_audit_20260923.md` | 16,956 | 2026-09-23 09:06:55 | `7c5f58af7c4a4d3cda889ba703caa93098285221b76024e28a819c9dd9119971` |
| 4 | `control_plane/README.md`（控制面目录约定） | 598 | 2026-09-23 09:21 | — |
| 5 | `output/audit/c13_b_writer_provenance_proposal_20260923.md`（**既有同类方案，全文标题结构 + §H/§I/§J/§K 通读**） | 23,280 | 2026-09-23 09:09:19 | `10069ebe965fcb2f77b644e8a205c4000d10ab44512e9e502d973b52d47a9c4e` |

### 1.2 仅做只读取证（哈希 / 元数据，未改）

| # | 文件 | 字节 | mtime | SHA-256 |
|--:|---|--:|---|---|
| 6 | `daily_sanity_check.py` | 57,480 | 2026-09-20 10:42:18 | `2ba80f94b677697d6d8cf82fc37cb19196680ca4db8dca5adcc1d457258faa62` |
| 7 | `feedback/ml_rank_lens.py` | 14,471 | 2026-08-29 19:50:16 | `5a9db647985587e040a56ac31eb7ea2cc642a38bc6f97e66844b444f7f4211e3` |
| 8 | `triad_dispatch.py` | 11,253 | 2026-09-10 20:37:58 | `a108358fac2a25717d97d6e9f38f799bd79cba47bd475d6d8b63778211468677` |
| 9 | `refresh_audit_lenses.sh` | 11,156 | 2026-09-15 06:56:44 | `be2fd14b02b2880ae8a99ec08ab1b0a4f3301d59cc4b68cb493adce3bdea20ff` |
| 10 | `output/ml_rank_lens.json` | 7,484 | 2026-09-22 20:30:08 | `fc334e20021a3e517549bda47218285e7f07a5ee91d135684d158da1b0e69556` |
| 11 | `output/triad_board.json` | 1,332 | 2026-09-22 20:30:09 | `2fe383e2b1dc1cabefcf3f9c96a67113a49fb37ef83400bfe3db87d5597a36c3` |
| 12 | `output/audit_lens_last_run.json` | 1,386 | 2026-09-20 11:17:12 | `f402401b24fce9fe5d3c53feddc45b9107feffc71be62be475518a966b56e63d` |

> 上述 7 项「必须先读 + inputs 清单」文件在任务开始与结束时各取一次哈希，**前后完全一致**（见 §3.2）。

---

## 2. 新创建任务卡

| 项 | 值 |
|---|---|
| 路径 | `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/tasks/pending/20260923_fix_c13_b_proposal.json` |
| 字节 | **11,202** |
| SHA-256 | `233fdde7684608c53797df3a3867cc2db40e4f7cd7db2c3e31e19020d0d4dc89` |
| JSON 校验 | `json.load` 通过，顶层 31 键；`task_id=20260923_fix_c13_b_proposal`、`task_mode=PROPOSAL_ONLY`、`execution_authorized=false`、`inputs=7`、`required_deliverables=6`、`acceptance=4` |
| `expires_at` | `2026-09-24T23:59:59+08:00` |
| `rollback` | 删除该文件（无副作用） |

任务卡已按任务书要求写入全部字段，并额外承载三块编排信息（均为**编排职责内的补充，未改任务书口径**）：

1. **`upstream_artifacts`**：登记 PI Agent 于 09:09 已产出的 `output/audit/c13_b_writer_provenance_proposal_20260923.md`（23,280 B / `10069ebe…`），要求执行代理先读它、**只做互校/补缺**，禁止换一套命名另起等价方案、禁止重复落盘同义文档。
2. **`unknowns_to_preserve`**：`U-1`（2026-09-22 20:30:08/09 连写的具体调用者）**保持 `UNKNOWN`**，并写明「除非出现新证据」；同时登记上游 §J 其余 `U-2..U-6` 为 `UNKNOWN`、查证须另获读取授权。
3. **`boundary_conflict_policy`**：发现授权或职责冲突 → **STOP**，移入 `control_plane/tasks/awaiting_approval/`，不得自行扩权（列明 5 条触发条件）。

任务卡对执行代理的硬约束（逐条已内嵌）：PROPOSAL_ONLY → **只输出方案，禁止应用补丁**（`patch_application: FORBIDDEN`，所有 diff 必须标注 `UNAPPLIED`）；不得修改任何生产代码/脚本/调度/配置/数据/持仓/交易/评分/发布/审计结果；不得运行日链、刷新器、发布器或任何会写业务文件的命令；`prohibited_domains` 五项 + `prohibited_actions` 十二项；`must_keep_design_choices_as_pending_decision`（§I `D-1..D-5`、§H `H-1..H-7` 属 Kaka 裁定/授权项，执行代理不得代决）。

---

## 3. 未修改声明与越界写入核验

### 3.1 声明

本任务**未修改任何业务文件、代码文件、调度文件、持仓或交易文件**；**未**运行日链 / 刷新器 / 发布器 / Hermes 优化器或任何会写业务文件的命令；**未**执行交易；**未**改动评分数学、权重、选股闸门、PIT、发布策略、白名单、cron/launchd；**未**读取或输出任何密钥；**未**做 git 写操作；**未**对 2026-09-22 20:30:08/09 的写入来源作任何归因（保持 `UNKNOWN`）。

本任务写入集合 = 2 件，全部落在任务书允许路径内：

| # | 路径 | 允许路径 | 说明 |
|--:|---|---|---|
| 1 | `control_plane/tasks/pending/20260923_fix_c13_b_proposal.json` | `control_plane/tasks/pending/` ✅ | 任务卡 |
| 2 | `control_plane/receipts/20260923_fix_c13_b_proposal_receipt.md` | `control_plane/receipts/` ✅ | 本回执 |

### 3.2 窗口对账证据（非声明，为实测）

- 基线窗：`find . -type f -newermt '-45 minutes'`（排除 `.git` / `__pycache__` / `data_cache`）→ **22 条**，落盘 `~/.hermes/cache/scratch/fix_c13_b/perimeter_before.txt`。
- 运行窗：同命令 → 落盘 `perimeter_after.txt` /（含回执）`perimeter_final.txt`；`comm -13 before after` = **恰 1 条**（任务卡），含回执后 `comm -13 before final` = **恰 2 条**：
  `./control_plane/tasks/pending/20260923_fix_c13_b_proposal.json`、`./control_plane/receipts/20260923_fix_c13_b_proposal_receipt.md`
- 权威/输入文件哈希窗前后比对：`diff key_before.txt key_final.txt` = 无差异 → `ALL7_KEYS_UNCHANGED_OK`（7 件）。
- 输入 7 件全值哈希窗前后两次取值逐一致（§1.1 / §1.2 表内值即终值）。
- `git status --porcelain` 计数：写前 **130**，写后 **130**（未新增仓库级改动条目）。
- **越界写入 = 0。**

### 3.3 终态核验（任务卡 + 回执双落盘后）

| 项 | 实测 |
|---|---|
| 窗口内新增文件 | **恰 2 件**，均为本任务产物，均在允许路径内 |
| 任务卡 | `control_plane/tasks/pending/20260923_fix_c13_b_proposal.json` · 11,202 B · `233fdde7684608c53797df3a3867cc2db40e4f7cd7db2c3e31e19020d0d4dc89` |
| 回执 | `control_plane/receipts/20260923_fix_c13_b_proposal_receipt.md` · 字节/哈希自引用不计入本回执，终值由 Hermes 于终端返回 |
| `tasks/pending/` 队列 | 恰 1 件（本卡）+ `.gitkeep` |
| `tasks/awaiting_approval/` | **空** ⇒ 未触发 awaiting_approval |
| 7 件权威/输入哈希 | 窗前后逐一致（`ALL7_KEYS_UNCHANGED_OK`） |

同期另有他方活动（**非本任务**，如实登记）：B 侧自产文件在窗口内被刷新（`data/dual_account_holdings.json` `b4cbe170…`、`data/holdings.json` `de20039a…`、`data/sector_map.json`、`data/quotes_cache.json`、`data/guardian_targets.json`、`output/latest/*`、`output/sanity_check/*`、`output/audit/*`）——这些文件在**任务开始前**已处于该窗口，归属 B 侧既有自动化/上游同步，**不由本任务产生、也未由本任务触发**。附带发现：`output/latest/latest_score_manifest.json` 与 `output/sanity_check/*` 于 08:37–08:57 有更新（与 C12/C13 于 08:57 报 WARN 一致），可在后续任务中另行归因。

---

## 4. 阻塞与下一步所需授权

**未触发 `awaiting_approval`**：无需扩权、无职责/授权冲突，任务卡与回执均已在允许路径内落盘，四项验收全部满足：

| 验收项 | 结果 |
|---|---|
| 任务卡成功写入 pending | ✅ `control_plane/tasks/pending/20260923_fix_c13_b_proposal.json`（11,202 B） |
| 不改任何业务/代码/调度/数据文件 | ✅ 窗口对账越界写入 = 0；输入哈希未变；`git status` 计数未变 |
| 任务卡明确要求 Claude Code 仅输出方案，不应用补丁 | ✅ `task_mode=PROPOSAL_ONLY`、`patch_application=FORBIDDEN`、diff 必须标 `UNAPPLIED`、六件交付物均为方案类 |
| 任务卡明确保留 20:30:08/09 来源为 UNKNOWN | ✅ `unknowns_to_preserve[0]`：`U-1 status=UNKNOWN`，禁止归因、禁止据此改写入方，**除非新证据出现** |

**待 Kaka 的授权/裁定（阻塞项，非本任务阻塞）**：

1. 执行代理 `Claude Code` 的启动授权：本卡 `execution_authorized=false`，属 `PROPOSAL_ONLY`；即便产出方案也**不得应用补丁**。
2. 上游提案 §H 的写入动作 `H-1..H-7`：编辑主链/自检代码、引入 `KNOWN_WRITERS` 名单、改汇总产物结构、schema 形态选择、运行写入型 `daily_sanity_check.py`、授权一次刷新器/日链真实运行、是否纳入另两文件写入者。
3. 上游提案 §I 的设计选择 `D-1..D-5`：schema 挂载形态、范围外两文件覆盖方案、`writers[]` 存放位置、`triad_board.asof` 语义处置、C13 未知写入严重度。
4. 范围外两项**仍需单独授权**：`FIX-C13-A`（唯一写者裁定，涉调度与主链产出）、`FIX-C13-D`（透镜节奏对齐，涉调度），不得由本卡执行代理顺手纳入。
5. `U-1` 补证所需能力：`daily_core` 执行 wrapper 记录 pid + argv + 起止时刻——属**数据/运行侧证据采集**，按三方职责归 WorkBuddy 范围；Hermes 只登记缺口，不代为采集。

**编排层提示（供 PI Agent / Kaka 决策）**：`output/audit/c13_b_writer_provenance_proposal_20260923.md` 已由 PI Agent 于 09:09 产出，其 §A–§G 已覆盖「工程方案 / schema / 兼容策略 / unified diff 草案 / 测试计划 / 回滚」六件中的大部分。本卡已把它登记为上游冻结输入并要求增量互校，因此**如 Kaka 不另行追加要求，本卡可暂缓认领**，避免同一主题双份等价方案；是否认领、以谁为准，属编排裁决（PI Agent 提请 / Kaka 裁定），不在本任务内代决。

---

*回执生成方：Hermes（orchestrator）· 2026-09-23 09:25 CST · 本回执为本次唯一第二件落盘产物。*
