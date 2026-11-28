# Owner Decisions — 2026-09-28 Non-Perplexity Wrap-Up（主人裁定入账）

- **出具**：Hermes（小7）｜**性质**：**主人裁定记录 + 落地证据**（不新增授权、不扩权）
- **裁定时刻**：2026-09-28（桌面 clarify，5 问 5 答，**逐字回执见 §2**）
- **方向前提（主人逐字）**：**「好，稍后就插电源，授权cua-driver, 改走「不依赖 Perplexity」的路径先把系统收尾推完」**
  ⇒ 本轮收尾**不以 PPX 投递/取回为前置**；需主人裁决的事项**由主人直接裁**（PPX 常驻指令仅在需要时报递）。
- **边界**：本件只记录主人已作出的裁定与其落地结果；**不含**任何交易动作、不含任何新授权推定。

---

## §1 裁定总表

| # | 事项 | 主人裁定 | 落地状态 |
|---|---|---|---|
| D-1 | 卡治理（4 条 error） | **甲**：授权按提案修 —— **P-1** 修 E1 桶位（`pending` → `awaiting_approval`）＋ **P-3** 收窄 autofix **禁写授权性字段** ＋ **P-4** 补 `id`（6 张）与 completed 元数据（`completed_at` / `closeout_receipt`，3 张）；**不动 E2/E3/E4 的授权性字段**（交乙类裁定） | ✅ 本件 §3 |
| D-2 | 三件 B-1 交付物（registry 内 `_DRAFT`） | **甲**：保持 `_DRAFT` 不改名，**本次只登记**（等 A-1 系列完成再转正） | ✅ 仅登记（本件） |
| D-3 | 第 7 笔提交 | **甲**：授权提交 `control_plane/` 内助手那批（含 `check_canonical_artifacts_readonly.py`、`polaris_dashboard.py`、ENVELOPE 卡、regenerated inventory）；**不含** `feedback/` 下两件透镜 | ✅ 见本件 §4 提交回执 |
| D-4 | Jev 启用 | **甲**：继续不启用（维持上轮 PPX「3甲」），先把收尾做完 | ✅ 未启用（无任何 Jev 配置/调用落地） |
| D-5 | E2E 阶段性证据 | **甲**：接受「验收门②跑器 + `--dry` 双拦截实测」作为**阶段性**证据入账；真跑正证据待数据侧修复后补 | ✅ 本件 §5 |

---

## §2 逐字回执（主人原话）

> 「甲：授权按提案修——P-1 修 E1 桶位（pending→awaiting_approval）+ P-3 收窄 autofix 禁写授权性字段 + P-4 补⟪截断⟫」
> 「甲：保持 _DRAFT 不改名（等 A-1 系列完成再转正），本次只登记」
> 「甲：授权提交 control_plane/ 内我那批（含 check_canonical_artifacts_readonly.py、polaris_dashboard.py、ENVELOPE 卡、regenerated inventory；**不含** feedback/ 下两件透镜）」
> 「甲：继续不启用（维持上轮 3甲），先把收尾做完」
> 「甲：接受跑器 + `--dry` 双拦截（3.14 拒绝 / 电池态拒绝）作为**阶段性**证据入账，真跑正证据待数据侧修复后补」

（第 1 条回复在 UI 侧被截断，其可核语义与选项原文一致：**P-1 + P-3 + P-4，且不动 E2/E3/E4 授权性字段**。）

---

## §3 D-1 落地证据（卡治理）

**执行器**：`~/.hermes/cache/scratch/ta_full_run/apply_card_governance_20260928.py`（工作区外，不落仓）

**备份**：原卡先复制入 `control_plane/backups/owner_wrapup_20260928/`（7 张，逐卡同名替换 `/`→`__`）。

**动作账（10 项，`skipped: []`、`aborted: []`）**：

| 卡 | 动作 | 前 → 后 |
|---|---|---|
| `awaiting_approval/CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES.json` | **P-1** `bucket` | `pending` → `awaiting_approval` |
| `awaiting_approval/POLARIS-ROLE-REALIGN-V1.json` | **P-4a** `id` | 缺 → `POLARIS-ROLE-REALIGN-V1`（mirror 既有 `task_id`） |
| `completed/POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF.json` | **P-4a** `id` | 缺 → 同名 |
| `completed/POLARIS-P0-POLICY-ENGINE-V0.json` | **P-4a** `id` | 缺 → 同名 |
| `completed/POLARIS-P0-QUEUE-RUNNER-V0.json` | **P-4a** `id` | 缺 → 同名 |
| `executing/POLARIS-P1-EXECUTOR-ADAPTERS-V0.json` | **P-4a** `id` | 缺 → 同名 |
| `ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` | **P-4a** `id` | 缺 → 同名 |
| `completed/POLARIS-HERMES-ADAPTER-V1-NONINTERACTIVE-PROOF.json` | **P-4b** 完成元数据 | `completed_at=2026-09-27T12:40:28+08:00`；`closeout_receipt=…_closure_receipt.md` |
| `completed/POLARIS-P0-POLICY-ENGINE-V0.json` | **P-4b** 完成元数据 | `completed_at=2026-09-27T12:22:00+08:00`；`closeout_receipt=…_implementation_receipt.md` |
| `completed/POLARIS-P0-QUEUE-RUNNER-V0.json` | **P-4b** 完成元数据 | `completed_at=2026-09-27T12:25:00+08:00`；`closeout_receipt=…_implementation_receipt.md` |

**取证纪律（值全部来自既有事实，无编造）**：
- `completed_at` 逐字取自卡内既有 `status_history[-1].at`（与 `status_updated_at` 一致），来源写入 `metadata_backfill.completion_metadata_backfill_20260928.completed_at_source`。
- `closeout_receipt` 指向**已存在**的回执文件（先 `is_file()` 校验；`polaris_bridge_service.py:634-651` 会把该字段当 declared artifact 核验存在性，路径不实会记 `declared_artifact_missing`）。
- `id` = mirror 既有 `task_id`（扫描器的 fallback 本就取 stem，故不引入新事实）。
- **未触碰**：`status_history`、`status_authority`、`status_reason`、`acceptance`、`allowed_paths`。

**P-3 收窄补丁**：`control_plane/runtime/queue_lifecycle_metadata_correction.py` `apply_fix()` 删去原本写入的
`after['task_mode']='EXECUTION_AUTHORIZED'` / `after['execution_authorized']=True`；改为**原值保留**并在 correction 记录里落：
`authorization_write: forbidden_by_owner_decision_20260928`、`authorization_fields_preserved: {task_mode, execution_authorized}`、`fields_written: [id, status, bucket, updated_at]`。
⇒ 该工具今后**不可能**为历史卡「制造」授权声明。

**验证（只读复算，`probe_card_issues_readonly.py`；未调用 `main()` 之外任何写路径）**：

| 指标 | 修前 | 修后 |
|---|---|---|
| 有 issue 的卡 | 9 | **3** |
| error | 4 | **3** |
| warn | 12 | **0** |
| 剩 3 条 error 的 code | — | `execution_state_without_auth`（3 张 executing 卡，**按甲不动**） |

- E1 卡修后**零 issue**（`bucket_field_mismatch` 消失；其 `task_mode` 实为 `PROPOSAL_ONLY`、`execution_authorized=false` ⇒ 也未触发 `awaiting_approval_with_execution_auth`）。
- `python3 -m py_compile control_plane/runtime/queue_lifecycle_metadata_correction.py` → **COMPILE_OK**。
- 相关测试：`tests/` 中 9 个 polaris/control_plane/lifecycle 测试文件 → **149 passed**（rc 0）。
- `queue_lifecycle_inventory.json` 已重生成：`task_count 18` / `tasks_with_issues 3` / `issue_counts {error: 3}` / `normalized_status_counts {AWAITING_APPROVAL: 2, COMPLETED: 12, IN_PROGRESS: 3, READY: 1}`。

**已知残留（本轮不动，登记待裁）**：
1. 3 张 executing 卡的 `execution_state_without_auth` ⇒ 属**乙类**（是否追认其授权）——需主人单独裁定。
2. E1 卡 `allowed_paths` 仍含旧 lane 路径 `control_plane/tasks/pending/`（scope 字段＝授权相邻），未擅改。

---

## §4 D-3 提交回执（第 7 笔）

见本件落盘后追加的提交行（`git log -1` 全值）。**范围**：仅 `control_plane/` 内助手产出，**不含** `feedback/ml_rank_lens.py` 与 `feedback/prewave_setup_buys.py`，**不 push**。

**第 7 笔提交（已执行）**：

- `e3bf47aa0cf1023c823b27dee14be71b127da14b`（短 `e3bf47a`，`2026-09-28 20:46:28 +0800`）— 22 files changed, **+2,114 −72**
- 提交前校验：`git diff --cached --name-only | grep -v '^control_plane/'` → **(none outside control_plane)**
- 含件：`check_canonical_artifacts_readonly.py`、`polaris_dashboard.py`、`POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json`（ENVELOPE 卡）、`queue_lifecycle_inventory.json`（regenerated）、6 张卡元数据回填、`queue_lifecycle_metadata_correction.py`（P-3）、7 张原卡备份、本件、`POLARIS_WRAPUP_BOARD_20260928.md`、`CARD_GOVERNANCE_REMEDIATION_PROPOSAL_20260928.md`、sidecar 授权件 §18.6。
- **未含**：`feedback/` 下两件透镜、`tests/` 改动物、其余非 `control_plane/` 改动。**未 push**（`main` 无 upstream）。

---

## §5 D-5 E2E 阶段性证据（入账）

- 跑器：`~/.hermes/cache/scratch/ta_full_run/run_e2e_full_acceptance.py`（162 行；`--mode full` + 六门自动判定；必设 `TA_SUBSTITUTE_INPUT=1` 以满足「入参替身四处同标」）。
- 实测拦截：`--dry` 下 **3.14 解释器拒绝**、**电池态拒绝**均真拦住（未静默放行）。
- 仍然不可得：**CLI 级真跑正证据**——双阻断（① 今日 DEFCON1 令生产 Top10 为空；② 东财经系统代理 `127.0.0.1:7888` 不可达）。归属数据侧（WorkBuddy）。
- 主人裁定：接受上述为**阶段性**证据；真跑正证据待数据侧修复后补。

---

## §6 未获授权 / 未动清单（明示）

- `feedback/ml_rank_lens.py`、`feedback/prewave_setup_buys.py`（工作区 modified，**未提交**）。
- `tests/test_factor_discovery_no_lookahead.py`（外部写入者 21:07:12 改动，`e5edfd3255e2…` → `d0f80906637b…`；主人已裁「接受并记录、不回退、不重基线」）——**不在本次提交范围**。
- 其余 172 项非 `control_plane/` 改动一律**未提交、未动**。
- 未执行任何交易、持仓写入、评分写回、发布或生产调度动作。

---

## §7 乙类裁定（授权性字段）落地：executing 桶 3 张卡「追认授权」

**主人逐字**：**「追认授权」**

背景：clarify 甲只覆盖 P-1/P-3/P-4，并把 E2/E3/E4 的**授权性字段**留出（原文逐字：「**但不动 E2/E3/E4 的授权性字段（交由乙类裁定）**」）。甲类落地后扫描器仍报 3 条 error `execution_state_without_auth`（卡在 `executing` 桶但 `execution_authorized=false`）。主人本轮答「追认授权」⇒ 乙类＝**追认**，非改桶位。

| 项 | 值 |
|---|---|
| 落地器 | `~/.hermes/cache/scratch/ta_full_run/ratify_executing_cards_20260928.py` |
| 备份 | `control_plane/backups/owner_ratification_20260928/`（3 张，改前原样） |
| 裁定件 | `control_plane/registry/OWNER_RATIFICATION_20260928_EXECUTING_CARDS.md` |
| 逐卡写入（仅 4 处） | `task_mode`: `PROPOSAL_ONLY` → `EXECUTION_AUTHORIZED`；`execution_authorized`: `false` → `true`；`authorization_updated_at`；新增 `authorization_record`（`basis_verbatim`=「追认授权」／`decision_class`=乙类／`prior_evidence`=卡内既有授权痕迹／`scope`=不扩权声明） |
| **未动** | `status`（仍 `executing`）、`status_history`、`status_authority`、`status_reason`、`allowed_paths`、`allowed_actions`、`prohibited_domains`、`prohibited_actions`、`acceptance` |
| 对象 | `20260926_polaris_control_panel_v1c_agent_slots.json`／`CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json`／`POLARIS-P1-EXECUTOR-ADAPTERS-V0.json` |
| 追认依据（卡内既有） | ①`execution_notes`:「Kaka explicitly authorized Perplexity to execute v1-C within allowed_paths.」②`status_authority: kaka.execution_authorization` + `status_reason`:「Execution started after explicit user instruction…」 |

**防呆分工**：P-3 已把 `queue_lifecycle_metadata_correction.apply_fix()` 收窄为**永不写授权性字段**（落 `authorization_write: forbidden_by_owner_decision_20260928`）⇒ 该工具今后造不出授权声明；本次授权写入由**独立一次性落地器 + 主人裁定件**完成。

**效果（只读复算）**：`cards_scanned 18` / `cards_with_issues 0` / `by_severity {}` / `by_kind {}` ⇒ **卡治理缺口全清零**（甲类后 3、error 3、warn 0 ⇒ 乙类后 0）。
**回归**：`pytest tests/ -k "polaris or control_plane"` ⇒ 全通过（EXIT=0）。

**边界**：属授权记录动作，非交易／持仓／评分／发布／生产调度；未启用 Jev（D-4 未启用）。
