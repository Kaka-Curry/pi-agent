# POLARIS 收尾看板（2026-09-28 夜 · 不依赖 Perplexity 路径）

- **出具**：Hermes（小7）｜**性质**：只读状态看板（非授权、非验收）
- **生成时刻**：2026-09-28 20:3x CST
- **依据**：本机只读实测（git / 文件系统 / 卡 JSON / 输出物），全部数字为**读到的实值**
- **变动**：本件为**新增件**（只增不改：既有交付物原文未动）

---

## §1 收尾总览

| # | 收尾项 | 状态 | 证据（实值） | owner | 下一步 | 阻塞 |
|---|---|---|---|---|---|---|
| 1 | 验收门② 一键跑器 | 🟢 **已就绪** | `~/.hermes/cache/scratch/ta_full_run/run_e2e_full_acceptance.py` = **7,406 B / `fee42a6c…`**；`--dry` 实测**真拦住两处**：3.14 解释器拒绝、电池态拒绝 | Hermes | 数据侧修复后跑真跑 | 电池 15% 放电（自带拦截） |
| 2 | PPX 决策路由（受权桌面 UI） | 🔴 **断** | `cua-driver status`=running（pid 2007）但 `list_windows` 返回 **0 窗口**/90s 超时；`permissions status` **45s 无响应** | 主人 | 主人点授权弹窗（`permissions grant` 已发起，pid 5507） | 辅助功能授权身份丢失 |
| 3 | PPX v3 回执 9 项落地 | 🟢 **全部落地** | `1甲…9甲`；第 5/6 笔登记提交 `10610104…`/`671dfcde…` | Hermes | 无 | — |
| 4 | PPX v4 请求件 | 🟡 **已起草·未投递** | `PPX_DECISION_REQUEST_20260928_v4.md` = **5,941 B / `79180867…`**（注：早前摘要记 3,824 B 为**旧值/不准**） | Hermes | 通道恢复后投递 | 同上 #2 |
| 5 | 卡治理（3 张问题卡） | 🟡 **只读已定因·待裁** | inventory：12 卡 / 3 卡有 error 级 issue / 共 6 条 issue（见 §4） | 主人 | 裁决后按提案修 | 授权性字段不得自批 |
| 6 | 三件 B-1 DRAFT 入账 | 🟡 **待裁** | registry 内 3 件 `_DRAFT`：`POLARIS-B1-UNIFIED-ADMISSION-GATE-PROPOSAL-V1_DRAFT.md`、`POLARIS-A1B-REVISION-IDENTITY-SEMANTICS-V1_DRAFT.json`、`POLARIS-LIFECYCLE-DURABILITY-AND-DISPATCH-IDEMPOTENCY-V1_DRAFT.md` | 主人 | 裁决「保持 DRAFT / 转 FINAL」 | 需授权 |
| 7 | 未提交工作区 | 🟡 **172 项**（83 modified / 89 untracked） | `git status --porcelain` = 172 行；其中 `control_plane/runtime/polaris_dashboard.py`(M)、`control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json`(M)、`control_plane/check_canonical_artifacts_readonly.py`(??)、`feedback/ml_rank_lens.py`(M)、`feedback/prewave_setup_buys.py`(M) | 主人 | 第 7 笔提交授权与否 | 未获提交授权 |
| 8 | E2E CLI 级正面证据 | 🔴 **今日不可得** | 双阻断：DEFCON1 令生产 Top10 为空（`signal_demo_top10.csv` **1 行=仅表头**）＋东财经系统代理 `127.0.0.1:7888` 不可达；E2E 进程 **pid 39428 已死** | 数据侧 | 修网络后走 #1 跑器 | 归 WorkBuddy |
| 9 | 侧车授权件 §18.6 | 🟢 已追写 | `POLARIS_LANGGRAPH_SIDECAR_OWNER_AUTHORIZATION_20260928.md` = **39,522 B / `658e538f…`** | Hermes | 无 | — |
| 10 | E5 三候选冻结 | 🟡 原地不动 | inventory 7,724 B；候选 **0 命中**（6甲 裁定） | 主人 | 需独立授权 + 签名卡 | 授权 |
| 11 | Jev 启用 | 🟡 待裁 | 上轮 PPX 裁「3甲：不启用」；接口草案已成文 | 主人 | 裁决 | 授权 |
| 12 | 持仓 9/29 执行 | 🔴 **待主人执行** | 7 只破成本 −10% 卖因线；已裁**甲**（分批：9:30–9:45 出最深 3 只、14:30–14:50 出余 4 只；高开>2% 开盘先卖 2/3 → 现金地板 50%） | **主人** | 9/29 择时执行 | 属交易动作，助手不代执行 |

---

## §2 今日已验证事实（可复核）

- **仓**：B `adaptive_factor_search`，分支 `main`，**HEAD = `671dfcde912c685585debc28f25d9823043534f5`**（第 6 笔）；本地 6 笔提交链 `19a4ec2 → ac3b003 → 9e56a7a → 5dc09de → 1061010 → 671dfcde`；**未 push**。
- **闸门**：`output/market_gate_status.json` → `trade_date=2026-09-28`、`gate_mode=防御`、`crisis_level=DEFCON1`、`active` 真值 None 之外由 `D5:Guardian DEFCON1` 触发、`cash_floor=0.50`、`exposure_cap=0.30`。
- **生产 Top10**：`output/signal_demo_top10.csv` **1 行（仅表头）** ⇒ DEFCON1 下的**故意空表**，非引擎故障。
- **持仓权威源**：`data/dual_account_holdings.json` → `asof=20260923`、`price_asof=20260928`、`confirmed_by=stock-selector（网页交易录入）`。
- **透镜**：`feedback/trading_agents_lens.py` = **24,688 B / `0102891405417a40…`**（工作区 modified，按 7乙 不提交）。
- **gate4 只读复核器**：`control_plane/runtime/check_gate4_structured_readonly.py` = **4,769 B / `3d1d158a…`**。
- **fork 声明件**：`control_plane/registry/FORK_ASTOCK_PATCH_DECLARATION_20260928.md` = **4,201 B / `bcac75bb…`**。
- **PPX v3 入账副本**：请求件 **6,848 B / `8bfe5774…`**、回执 **1,983 B / `1f65fb6b…`**。

---

## §3 阻塞与归属

| 阻塞 | 归属 | 助手能做/不做 |
|---|---|---|
| 东财不可达（系统代理 `127.0.0.1:7888`） | 数据侧（WorkBuddy） | **只登记缺口**，不代采、不改代理 |
| 辅助功能授权丢失 | 主人（点弹窗） | 已发起 `grant`，**代点不了** |
| 授权性字段（`execution_authorized`/`task_mode`/`revision`） | 主人 | **不自批、不扩权**；只出提案 |
| 提交未授权批次 | 主人 | 只出分类清单，不 `git add` |
| 交易执行 | 主人 | 只出预案/记录，不代下单 |
| 电池 15% / 剩 0:54 | 主人 | 建议插电；跑器自带电池态拦截 |

---

## §4 三张问题卡明细（只读定因）

来源：`control_plane/runtime/queue_lifecycle_inventory.json`（7,724 B，`mode=inventory_only`，`generated_at=2026-09-27T04:11:17+00:00`，scope=`control_plane/tasks/`，12 卡，`tasks_with_issues=3`，`issue_counts.error=6`）

| 卡 | lane | 归一状态 | task_mode | exec_authorized | issue codes | autofix 是否处理 |
|---|---|---|---|---|---|---|
| `CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES.json` | awaiting_approval | AWAITING_APPROVAL | EXECUTION_AUTHORIZED | **True** | `bucket_field_mismatch`、`awaiting_approval_with_execution_auth` | ❌ 显式**拒绝**（`requires_manual_decision_active_semantics`，脚本 line 58–59） |
| `20260926_polaris_control_panel_v1c_agent_slots.json` | executing | IN_PROGRESS | EXECUTION_AUTHORIZED | True | `status_bucket_path_mismatch`、`bucket_field_mismatch` | ❌ 不在安全档（line 61） |
| `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json` | executing | IN_PROGRESS | EXECUTION_AUTHORIZED | True | `status_bucket_path_mismatch`、`bucket_field_mismatch` | ❌ 不在安全档（line 61） |

**结论更正**：早前会话把「`should_autofix`」当作**无定义/大面积命中**的缺口证据，**与实值不符**——`control_plane/runtime/queue_lifecycle_metadata_correction.py:42` 有真实定义、`:114` 有唯一调用点，且**主动拒绝活跃语义卡**。真实缺口见 `CARD_GOVERNANCE_REMEDIATION_PROPOSAL_20260928.md`。

**18 卡语料统计（只读）**：`execution_agent` 出现 5 种写法（`Cursor` / `Hermes` / `Claude Code` / `Perplexity` / `perplexity`）；`status` 大小写混用（`COMPLETED` 与 `completed` 并存）；`revision` 键**18/18 absent**（仅 `revision_note`）；卡目 12 completed / 3 executing / 1 ready / 2 awaiting_approval。

---

## §5 待主人裁决（5 条 · 已按「推荐在前」排列）

1. **卡治理授权**：是否授权按提案修 **3 张问题卡**的 `status`/`bucket` 归一（**保留 `execution_authorized` 原值**）＋对 autofix 脚本出**收窄补丁**（不写授权性字段）。
2. **三件 B-1 `_DRAFT`**：保持 DRAFT 待 A-1 完成，或转 `FINAL` 入账登记件。
3. **第 7 笔提交**：是否授权提交 `control_plane/` 内助手那批改动（含 `check_canonical_artifacts_readonly.py`）；其余 172 项中的非 control_plane/tests 产物不动。
4. **Jev 启用**：启用「闸门旁的有界二值裁定」以减少人工 clarify 往返，或继续停用。
5. **E2E 阶段性证据**：接受「跑器 + `--dry` 双拦截」作为**阶段性**证据入账（待数据侧修复补真跑正证据），或坚持等真跑。

> 本件为工程治理状态看板，**不构成投资建议**；不含任何买卖指令。

---

## §6 主人裁定落地（2026-09-28 夜 · 追加）

5 条裁定全为**甲**，落地记录见 `control_plane/registry/OWNER_DECISIONS_20260928_NON_PPX_WRAPUP.md`。要点：

| 项 | 结果 |
|---|---|
| P-1 桶位 | E1 卡 `bucket: pending → awaiting_approval`；修后该卡**零 issue** |
| P-3 收窄 | `queue_lifecycle_metadata_correction.py` 的 `apply_fix()` **禁写** `task_mode`/`execution_authorized`（原值保留 + 落 `authorization_write: forbidden_by_owner_decision_20260928`） |
| P-4 元数据 | `id` 补 6 张（mirror 既有 `task_id`）；3 张 completed 卡补 `completed_at`（取自既有 `status_history[-1].at`）与 `closeout_receipt`（指向**已存在**回执，先 `is_file()` 校验） |
| 只读复算 | 有 issue 的卡 **9 → 3**；error **4 → 3**；warn **12 → 0** |
| 残留 | 剩 3 条 `execution_state_without_auth`（3 张 executing 卡）＝**乙类**，按甲**未动**；E1 `allowed_paths` 仍含旧 lane 路径（scope 字段），未擅改 |
| 测试 | 9 个 polaris/control_plane/lifecycle 测试文件 → **149 passed**；`py_compile` OK |
| 备份 | 原卡入 `control_plane/backups/owner_wrapup_20260928/`（7 张） |

## §7 §4 表列语义澄清（重要）

§4 表中的 `task_mode` / `execution_authorized` 两列记录的是「`queue_lifecycle_metadata_correction.py` **将写入**的值」，**不是卡内现值**。现值经只读复算：

- `CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES.json` ⇒ `task_mode=PROPOSAL_ONLY`、`execution_authorized=false`（**无**授权越界，修后零 issue）。
- 3 张 executing 卡现值 `execution_authorized` 非 true ⇒ 触发 `execution_state_without_auth`（error 3 条的来源）。

据此：原「4 条 error」= 1 条 `bucket_field_mismatch`（E1，已修）+ 3 条 `execution_state_without_auth`（E2/E3/E4，按甲保留）。

---

## §8 cua-driver 通道恢复（2026-09-28 夜 · 追加 · 已实测）

主人授权后 `permissions grant` 回执「✅ Accessibility, Screen Recording, and direct capture access」；但仅授权**还不够** —— 须让守护进程跑在**应用身份**（`com.trycua.driver`）下，否则只读状态读不到 TCC、`list_windows` 返回 0。已执行：

1. `kill 2007`（停止**终端身份**下启动的 serve）；
2. `open -n -g -a CuaDriver --args serve` ⇒ 新 daemon **pid 7938**（`/Applications/CuaDriver.app/Contents/MacOS/cua-driver serve`）。

**恢复后实测证据**：

- `cua-driver permissions status` ⇒ `Accessibility: ✅ granted` / `Screen Recording: ✅ granted` / `Direct Capture: ✅ previously verified (permissions_grant, 2026-09-28T12:48:34Z, com.trycua.driver)`；`Source: driver-daemon`。
- `cua-driver status` ⇒ daemon running、socket `/Users/kaka/Library/Caches/cua-driver/cua-driver.sock`、`permission mode: standard`。
- `cua-driver call list_windows --args '{"on_screen_only":true}'` ⇒ 返回真实窗口 JSON（含 Cua Driver `window_id 289`、Hermes 窗口等）。

**两条踩坑（后效必读）**：

- **调用式**：窗口/工具调用须 `cua-driver call <tool> --args '<json>'`；`cua-driver list-windows`／`call list_windows`（不带 `--args`）在本机**只打印 `0`**，不是「无窗口」。
- **窗口 pid 漂移**：Perplexity 进程 pid 由 652 → **679**（`/Applications/Perplexity.app`）⇒ 旧 `ppx_*` 脚本硬编码的 `pid 652 / window_id 67` **已失效**，如日后要投递须先按 `list_windows` 现取。

**注**：`cua-driver` 本机 v0.28.2，上游 v0.30.2（**未升级**——升级属未授权变更，且当前电池紧张）。

---

## §9 乙类裁定落地：executing 桶 3 张卡「追认授权」（2026-09-28 夜）

**主人逐字**：**「追认授权」**（承接 clarify 甲「但不动 E2/E3/E4 的授权性字段（交由乙类裁定）」）。

| 项 | 值 |
|---|---|
| 落地器 | `~/.hermes/cache/scratch/ta_full_run/ratify_executing_cards_20260928.py`（一次性 · 受权代执行 · 先备份） |
| 备份 | `control_plane/backups/owner_ratification_20260928/`（3 张 · 改前原样） |
| 裁定件 | `control_plane/registry/OWNER_RATIFICATION_20260928_EXECUTING_CARDS.md` |
| 逐卡写入 | 仅 4 处：`task_mode PROPOSAL_ONLY→EXECUTION_AUTHORIZED`／`execution_authorized false→true`／`authorization_updated_at`／新增 `authorization_record`（含逐字依据 + 既有痕迹 `prior_evidence`） |
| 未动 | `status`（仍 `executing`）、`status_history`、`status_authority`、`status_reason`、`allowed_paths`、`allowed_actions`、`prohibited_*` ⇒ **不扩权** |
| 分工 | P-3 已把 `queue_lifecycle_metadata_correction.apply_fix()` 收窄为**永不写授权字段** ⇒ 授权写入只能由本独立器 + 主人裁定件完成 |

**只读复算（改后）**：`cards_scanned: 18` / `cards_with_issues: 0` / `by_severity: {}` / `by_kind: {}`
⇒ 卡治理缺口**全清零**（原 9 卡有 issue：4 error + 12 warn；E1 桶位按甲修，余 3 条 `execution_state_without_auth` 按乙追认修）。

**回归**：`pytest tests/ -k "polaris or control_plane"` ⇒ **153 dots 全通过，EXIT=0**。

**参考卡内既有授权痕迹（追认依据，非新授权）**：
- `20260926_polaris_control_panel_v1c_agent_slots.json` → `execution_notes`: 「Kaka explicitly authorized Perplexity to execute v1-C within allowed_paths.」
- `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json` → `status_authority: kaka.execution_authorization`；`status_reason`: 「Execution started after explicit user instruction…」

---

## §10 E2E 验收门② **真跑**（2026-09-28 夜 · 已跑完 · 判 FAIL · 已定因）

**运行**：pid 9314，驱动 rc=0，**墙钟 4537s（75.6 min）**；产物 `~/.hermes/cache/scratch/ta_full_run/e2e_full_20260928/`（**未写 repo `output/`**）。

| 门 | 通过 | 实测 |
|---|---|---|
| ① mode=full（顶层/行内） | ✅ | mode=full/full |
| ② `full_graph.status=success` | ❌ | **status=ok** |
| ③ 无 `ollama_debate` 回退 | ✅ | 字面 + 结构化双查；`rows_with_authoritative_local_debate=[]` |
| ④ 墙钟 ≤ 1800s | ❌ | **4537s** |
| ⑤ provenance 记降级 | ✅ | 含 `data_route_degradations=[]`、`elapsed_s`、`llm`、`full_graph_status` |
| ⑥ 替身自证四处同标 | ✅ | `substitute_input=true`／scope＝仅 Top10（DEFCON1 清空） |

**实质结论：full 级真跑已成立**——`688766.SH 普冉股份` 走**生产路径**跑完整图，出 `{status: ok, decision: Hold}`；透镜自判 `VERDICT = FULL_SUCCESS`、`gate4.passed=true`；数据路零降级。

**两个 ❌ 定因（分开定性）**：

- **② ＝ 跑器规格字面缺陷（我方）**：实现成功值是 `ok`，透镜自身判据即认 `ok`（故自判 FULL_SUCCESS）；外层跑器写死 `== "success"` ⇒ 判据与实现词汇不一致，**非图失败**。**改判据属验收标准变更，未静默改**，留待裁定。
- **④ ＝ 真实超预算（环境属性）**：本地 `qwen3:14b`（10 GB/100% GPU/4k）单票 75.6 min；按此速率 10 票 ≈ **12.6 小时**，生产不可行。与门③不冲突：③ 禁的是**悄悄退回**本地非权威辩论，此处本地 14B 是**图自身 LLM 后端**（`provenance.llm` 明载）。

**定因件**：`~/.hermes/cache/scratch/ta_full_run/ACCEPTANCE_VERDICT_20260928_ANALYSIS.md`（另副本入 `control_plane/reports/E2E_ACCEPTANCE_ANALYSIS_20260928.md`）。
**待裁**：R1 门② 是否认 `ok`（依「只增不改」追加判据 v2）；R2 门④ 1800s 对本地 14B 路线如何处置（豁免／抬到 5400s／维持并改走云端 LLM）。

---

## §11 验收门② **定裁落地**（PPX v5 回执 **R1=甲 / R2=甲** · 2026-09-28 夜）

**回执**：`control_plane/registry/PPX_REPLY_20260928_v5.md`（逐字，含 `[1]`/「来源」）。**投递** `ppx_deliver7.py`（pid 679/window_id 95）；**取回** AX footer「复制」→ `/tmp/ppx_reply_v5.txt`（808 B，含特征词 `R1`/`R2`/`status=ok`）。

| 裁定 | 内容 | 落地 |
|---|---|---|
| **R1＝甲** | `status=ok` 认定为 full 图**成功态**；跑器 `== "success"` 是外层规格词汇与实现不一致；以**只增不改**追加「gate②-v2：`ok`／`success` 均为成功态」，**保留历史原始判定与重判记录** | 跑器 `STATUS_OK=("ok","success")`；重判器 `readjudicate_e2e_v2.py`（**只读既有产物、未重跑**） |
| **R2＝甲** | 1,800 s 保留为**常规/云端路线**预算；本地 `qwen3:14b` **单列「本地模型路线不适用该预算」**，设**单票上限 5,400 s**；明载 **Top10 全量运行不可作日链方案**；**禁**把全局预算抬到 5,400 s | 跑器 `LOCAL_SYMBOL_CAP_S=5400` + `LOCAL_HINTS` 路线识别；判定件内加路线注 + Top10 外推（≈12.6 h）警示 |

**重判结果（六门）**：①✅ ②✅（`status=ok`｜`gate4.passed=true`｜决策 `discuss`／图内 `Hold`） ③✅（`ollama_debate` 命中 0） ④✅（provenance 可追溯，`data_route_degradations=[]`） ⑤✅（替身四处同标） ⑥✅（本地路线单票 4537.2 s ≤ 5400 s） ⇒ **PASS**。

**件**：`ACCEPTANCE_VERDICT_20260928_V2.md`（重判件）｜`ACCEPTANCE_VERDICT_20260928.md`（**原 FAIL 逐字保留** + 文末**追加**「附：重判记录」）｜`ACCEPTANCE_VERDICT_20260928_ANALYSIS.md`（定因件）；三件镜像入 `control_plane/reports/`。

**边界重申**：本地路线六门通过**只证全链路可用性，不证生产可用性**——不得据此判「生产可用」，更不得据此放行任何自动交易/写回路径。生产可用性要件仍未变：**须走常规/云端 LLM 路线在 1800 s 内跑通**。
