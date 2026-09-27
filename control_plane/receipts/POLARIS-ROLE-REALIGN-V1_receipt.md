# POLARIS-ROLE-REALIGN-V1 — 实施回执

- **task_id**: `POLARIS-ROLE-REALIGN-V1`
- **requested_by / authorized_by**: `kaka`（主人，2026-09-27 会话内「都批准」，批准只读审计清单 §6 全部五项最小动作）
- **executed_by**: `Hermes`（bridge 槽：监理 + 闸门实现与校验；本回执由 Hermes 出具）
- **execution_agent（施工身份登记）**: `Cursor`（Class-B 信封内唯一施工方；本卡 `granted: []`，**未新增任何授权**）
- **date**: 2026-09-27（CST）
- **scope**: `control_plane/` + `tests/` + `docs/`（Class-B 信封）；未触业务域、未触五个受保护域
- **approval_class**: `B`（≤ 上限）
- **status of this card**: `awaiting_approval` — 实施与取证已完成，**完成态交由主人裁决**；三项开放项已于 2026-09-27 由主人逐条裁决并落盘（见 §6）
- **receipt file**: `control_plane/receipts/POLARIS-ROLE-REALIGN-V1_receipt.md`（本文件不写自己的字节/哈希；终值由终端返回）

---

## §1 一句话结论

角色错配的**账本证据**与**它的修复**在同一天闭环：修前 16 张卡里 Perplexity 9 次持执行权（含全部 4 张开放卡）、**Cursor 0 次**；修后 4 张开放卡一律 `execution_agent=Cursor` + `task_mode=PROPOSAL_ONLY` + `execution_authorized=false`，槽位面板补上 `workbuddy`，`tests/` 全套 **204 项 0 失败**（此前 5 项既有失败全部归零，因为它们所在的表面正是角色设计本身）。

---

## §2 逐项落地（审计清单 §2/§3/§6）

| 编号 | 项 | 动作 | 落点 | 证据 |
|---|---|---|---|---|
| Q1 | C1 三副本 | **登记不动**（权威源 `tasks/executing/*.json`） | 本回执 §5 | 三副本仍在：`pending/*.json.promoted` 4,570 B / `executing/*.json` 5,396 B / `awaiting_approval/*.json.promoted` 4,233 B |
| Q2 | C2 双副本 | **登记不动** | 本回执 §5 | `executing/*.json` 7,994 B / `awaiting_approval/*.json.promoted` 7,121 B |
| Q3 | 时区契约 | 槽位面板与生成器统一 **UTC**（`+00:00`），不再吐 `+08:00` | `runtime/polaris_agent_slots.v1c.json`（`updated_at`/`source.derived_at`）、`runtime/polaris_dashboard.py` | 面板 5 槽 `updated_at` 全为 `2026-09-27T07:30:43+00:00`；`tests/test_polaris_agent_slots_v1c.py` 通过 |
| Q4 | 槽位集合 | **补 `workbuddy` 槽**（role `ops_adapter`）；`future_adapter` 由「starter 槽」改标为**保留词汇值** | `runtime/POLARIS_AGENT_SLOT_SCHEMA_V1C.md`、`runtime/polaris_agent_slots.v1c.json`、`tests/test_polaris_agent_slots_v1c.py` | 面板 `count=5`；`EXPECTED_STARTER_KEYS={perplexity,hermes,pi_agent,cursor,workbuddy}`；`ALLOWED_ROLES` 补 `ops_adapter` |
| Q5 | `current_task` 取卡规则 | 落地「`executing/` 中 status 非空且最新；`.promoted` 影子永不作为任何槽的当前任务」 | `runtime/polaris_dashboard.py::pick_current_task` | 读模型实测：`cursor` = `POLARIS-P1-EXECUTOR-ADAPTERS-V0`（executing 车道），`perplexity/hermes/pi_agent` = `null` |
| Q6 | schema 文件名口径 | 改测试字符串 `…_SCHEMA_V1C_DRAFT.md` → `…_SCHEMA_V1C.md`（文件即事实） | `tests/test_polaris_dynamic_read_model.py` | 该测试通过 |
| Q7/G7 | 政策漂移 | **主人裁决：改政策文本** → 政策重写为代码现实 + 记录裁决 + 附实测表，**G7 closed** | `queue/POLARIS_QUEUE_DISPATCH_POLICY.md`（5 处） | §3.1 八例实测表 |
| Q7/G8 | 模板缺键 | **复核结论：不成立（误诊）→ 零改动** | `hermes_dispatcher_bridge.py` `REQUEST_TEMPLATE` | 模板第 214 行本就含 `"execution_authorized": false`；`read_request(模板原样)` 解出全部 10 个 `AUTHORIZATION_REQUIRED_KEYS` 键（另加 `execution_agent`），`execution_authorized=False` / `task_mode=PROPOSAL_ONLY` / `approval_class=B`；`tests/test_hermes_dispatcher_bridge.py:892` 已断言 `$defs.controllerAuthorization.required == bridge.AUTHORIZATION_REQUIRED_KEYS`，信封子集 204/0 通过 |
| A1/A2 | 4 张开放卡执行位转 Cursor + 降 `PROPOSAL_ONLY` | 逐卡改 3 个字段并**追加 `role_realignment` 审计块**（保留 prior 原值） | 4 张卡 JSON | 4/4 = `Cursor` / `PROPOSAL_ONLY` / `false`；`lane_status_field_changed: false` |
| A3 | 补 `workbuddy` + `future_adapter` 去留 | 见 Q4 | 同 Q4 | 同上 |
| A4 | G7/G8 | G7 已按裁决修（见 Q7）；**G8 复核为误诊、零改动** | 政策 MD（5 处 patch） | 见 §3.1；G8 证据见 Q7/G8 行 |
| A5 | `execution_agent` 受控词汇 + 大小写归一 | 新增 `ALLOWED_EXECUTION_AGENTS = ("Hermes", "Cursor")` 并大小写不敏感校验；分组键 `casefold()` | `hermes_dispatcher_bridge.py`、`runtime/polaris_dashboard.py` | 桥 57 用例通过；面板 `Perplexity/perplexity` 不再分裂成两组 |

**权限方向声明**：本轮全部改动是**撤权与登记**。`role_realignment.granted = []`，没有任何一处为 Perplexity、Hermes、PI Agent 或 WorkBuddy 新增执行权；五个受保护域的分界未动一个字。

---

## §3 关键实测证据

### 3.1 G7：闸门实测 → 主人裁决 → 政策改写（G7 closed）

**第一轮探针**（用后即删，`tests/test_zz_g7_drift_probe.py`，已确认移除）：

```
PROBE mode=EXECUTION_AUTHORIZED authorized=True  rc=5 status=dry_run_ready failed=[]
PROBE mode=PROPOSAL_ONLY      authorized=False rc=5 status=dry_run_ready failed=[]
```

**第二轮八例探针**（`~/.hermes/cache/scratch/role_realign_probe/gate_probe.py`，仓外、只读、全程 scratch root）逐个喂 `evaluate_gate`，实测每类授权状态的裁决：

| 请求 | 闸门裁决 |
|---|---|
| Class-B + `EXECUTION_AUTHORIZED` + `authorized=True` + 未过期 + 信封内 | `dry_run_ready`（**放行**） |
| Class-B + `PROPOSAL_ONLY` + `authorized=False`，同信封 | `dry_run_ready`（放行） |
| `approval_class=C` | `REJECT`（`approval_ceiling`） |
| `authorized=False` 而 `task_mode=EXECUTION_AUTHORIZED`（不自洽） | `REJECT`（`execution_authorized_consistent`） |
| 缺授权块 | `REJECT`（`controller_authorization`） |
| 授权 `expires_at` 已过期 | `HOLD`（`expires_at`） |
| `allowed_paths` = `output/audit/` | `REJECT`（`scope.inside_class_b_envelope`） |
| `allowed_paths` = `control_plane/holdings/` | `REJECT`（`protected_domain`） |

即：**闸门不因 `task_mode` 本身拒绝，而因越界 / 越权 / 授权无效拒绝**；审批上限 B、五受保护域、三根信封、授权事前签发四条全部在生效。

**主人裁决（2026-09-27）：改政策文本** —— 承认 Class-B 信封内可 `EXECUTION_AUTHORIZED`（理由：Cursor 施工必须有执行模式，否则施工卡无处落地）。政策 §4 第 4 条、`REJECT` bullet、§Dispatch outcomes 与尾注已按此重写为**代码现实**，并附上表八例实测。

**改写中修掉了我自己第一版的错**：初稿把「缺授权 / 授权过期」一并写成 `REJECT`，实测过期是 `HOLD`（进 `queue/blocked/…__HOLD.md`，`status=awaiting_approval`，CLI 退出码 3）。政策文本已按实测把 `HOLD` 与 `REJECT` 分列 —— 否则这次「修漂移」立刻会埋下同类的下一处。

反向证据（信封确实在生效，不是空文）：`test_envelope_admits_every_permitted_root` 对 `control_plane/receipts/`、`tests/…`、`docs/…` 三根参数化放行；`output/audit/probe.md`、`tests_old/…`、`docs_archive/…` 仍被拒；`../data/holdings.json` 同时撞信封与受保护域。政策 MD 的 §Implementation status 已从「2026-09-24 记录：闸门仍只允许 `control_plane/`」改写为三根现实的取证说明（列到测试函数名）。

### 3.2 槽位面板终态（`runtime/polaris_agent_slots.v1c.json`）

| slot_id | role | status | current_task |
|---|---|---|---|
| `perplexity` | `controller` | `idle` | `null`（**不再挂执行车道卡**） |
| `hermes` | `bridge` | `idle` | `null` |
| `pi_agent` | `investment_adapter` | `idle` | `null` |
| `cursor` | `editor_adapter` | `active` | `POLARIS-P1-EXECUTOR-ADAPTERS-V0`（`tasks/executing/`） |
| `workbuddy` | `ops_adapter` | `unavailable` | `null` |

第 5 槽为新增；面板与 `contracts/agent_slot_schema_contract.json`（**未改动**，其 `roles` 已含 `ops_adapter`、`starters` 已含 `workbuddy`）现已一致 —— 即测试与文档此前是**滞后于契约**，本轮是把它们对齐到契约，不是扩词。

### 3.3 测试

```
PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider --junitxml=… tests/
→ 204 passed in 22.29s      （JUnit XML: tests=204 failures=0 errors=0 skipped=0）
```

即**信封子集全绿**：未本卡前 `role1.xml`、本卡后 `role2.xml`、三项裁决落盘后复跑 `role_align_tests_subset.xml`，三次均为 204 / 0 / 0。

**全仓收集（rootdir，含根目录测试模块 + `tests/`）—— 真实口径，勿以 204 代替**：

```
PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider --junitxml=…（不带路径参数）
→ tests=723 failures=2 errors=0 skipped=0
```

两种 `addopts` 形态独立复跑**同为 723 / 2 / 0**（`role_align_final.xml` 覆盖 `-o addopts=`、`role_align_canonical.xml` 用仓内 `pytest.ini`）——即 723 并非 `addopts` 覆盖的产物；全仓 723/2 与信封 204/0 的差异**只来自收集范围**（`tests/` vs rootdir）。

2 项失败**同一根因、且日期早于本卡**，都是「冻结指纹守卫」在如实报警，不是本卡引入的回归：

| 失败测试 | 被断言的冻结源 | 冻结基线（2026-09-19 记录） | 现值 | 漂移时间 |
|---|---|---|---|---|
| `test_score_history_originals_unchanged` | `data/rec_backfill_topN.csv` | 5,368,390 B / `e7f520b586607794ad6e59747e7ab1d5` | 5,427,864 B / `9a05801e59c1886dea6086a96b297cdc` | 2026-09-26 21:24:06（+59,474 B） |
| `test_real_repo_production_files_untouched` | `output/paper_ab_picks.csv` | 16,969,634 B / `e59253a0d8549991be279aa2e212aa09` | 17,170,127 B / `11a684dbd162a1d5206fe9291ab18315` | 2026-09-23 18:05:50 |

（该失败用例同时断言 `universe.py` md5 = `ede6b6f46678847149e94dfee989c6a2` —— **此断言通过**，失败点只在冻结两源的 `unchanged`。）

两源均在**信封外**（`data/`、`output/`），在 `git` 中**未跟踪**，mtime 早于本卡今日开工时刻；`bias_warning.py:210` 的 `FROZEN_SCORE_HISTORY` 于 2026-09-19 冻结后，生产链在 9/23 与 9/26 各重生成一次 → 守卫报警。**这是 BLOCKER-01 类（B 侧生产自产写）在测试层的可见面，与本卡编辑无关**：本卡只读写 `control_plane/` + `tests/`，未触碰 `data/`、`output/` 任何字节。

- 桥接链路 5 文件（E2E 35 + adapters 21 + policy 10 + dispatcher 57 + queue 6）= 129 项，全绿。
- 修前 5 项既有失败（时区 `+08:00`、槽位集合、`current_task` 取到 `.promoted` 影子、schema 文件名），本轮**全部转绿**；它们所在的 `test_polaris_agent_slots_v1c.py` / `test_polaris_dynamic_read_model.py` 就是角色设计的暴露面。

### 3.4 断言替换（不是删除）

`tests/test_polaris_dynamic_read_model.py` 里旧断言 `perplexity.current_task.task_id == '20260926_…v1c…'` 被替换为**更强**的归位不变量：

1. Perplexity 的 `current_task` 不得落在 `/executing/`；
2. `cursor` 槽 role 必须是 `editor_adapter`；
3. **任何**槽的 `current_task.path` 不得以 `.promoted` 结尾；
4. 只有 `cursor` 槽可以持有 `/executing/` 车道的卡；
5. `state['tasks']['items']` 中 v1c 卡的**每一份副本** `execution_agent` 必须是 `Cursor`。

（第 5 条把「多 lane 副本必须同口径」变成了机器可验的条件。）

---

## §4 改动清单（真值来自终端；哈希为全值）

| 文件 | 字节 | sha256 |
|---|---|---|
| `control_plane/runtime/polaris_agent_slots.v1c.json` | 9,105 | `aedc83268432f234d3256228e84193d4c811dadddbcfae6223b3daf29be4e114` |
| `control_plane/runtime/POLARIS_AGENT_SLOT_SCHEMA_V1C.md` | 6,420 | `d208d7b9f2fc05482a3e11746382b8135f6c55a7bd5e29464f1c8e631958f459` |
| `control_plane/runtime/polaris_dashboard.py` | 108,594 | `1c54fab20831c7fcdef519c82621cf79722cb09c5cf0eb12dd0dcdb4ed15ef06` |
| `control_plane/runtime/polaris_dashboard.validation_probe.py`（派生副本，同步同一补丁；仓内无引用） | 104,312 | `62fa3e02f15f234860f631126fcd5546f4246276451ea30f87e3faebd15ee48c` |
| `control_plane/hermes_dispatcher_bridge.py` | 48,737 | `8926e3d17b31b0812f0a1c18139527f71798ebb5cbe1c5b58cde2031c97831b0` |
| `control_plane/queue/POLARIS_QUEUE_DISPATCH_POLICY.md`（G7 裁决后终值；裁决前 5,297 B / `f777d1b9…a594b`） | 8,099 | `967570c917e067926ae0e9dfe7fc08c6765361b8d77954c5b147f9c455b5ab34` |
| `control_plane/tasks/executing/CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA.json`（C1，权威副本） | 5,396 | `d1b4e310371eb9891ec22a92547026698f02e27b9bedbff4d8303c8e46d62dc6` |
| `control_plane/tasks/executing/20260926_polaris_control_panel_v1c_agent_slots.json`（C2，权威副本） | 7,994 | `d67c930c475b1f3c032134b7c97dbb1809486143ee6b6ba59993ec86f4781ba3` |
| `control_plane/tasks/executing/POLARIS-P1-EXECUTOR-ADAPTERS-V0.json` | 4,411 | `0083628c910bfb1b950c3d73c9a8274d383378c94b7783cb5e56fa53598f04f9` |
| `control_plane/tasks/awaiting_approval/CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES.json` | 4,197 | `6df24e466cc17d672e5d04bb86eb19b8e51c02a8fe44823bda5a90f1d8340a90` |
| `control_plane/tasks/awaiting_approval/POLARIS-ROLE-REALIGN-V1.json`（本卡；G8 更正后终值。演进：裁决前 6,577 B / `c01a6fe9…54ed0e` → 四项裁决落盘 7,925 B / `810372c2…4dfdd00` → H1 提交 → G8 更正 9,251 B / `d718a4d9…800494b20` → 口径改齐 **9,392 B / `dcde25a328c8d032fb5ede6d28926304a646d5ee34822756dc346cb41eda2f56`**） | 9,392 | `dcde25a328c8d032fb5ede6d28926304a646d5ee34822756dc346cb41eda2f56` |
| `tests/test_polaris_agent_slots_v1c.py` | 5,543 | `d7c1c9b829acfee18f159f5833b66f4b329b77748eef27a647dbce11e8c841de` |
| `tests/test_polaris_dynamic_read_model.py` | 6,450 | `6bb449ff8bd6800d5a0b51e3826f85ce4d2c414f70c08d0f5a5cb9993cdf8ea7` |

**未被本卡改动**（只读核对）：`control_plane/contracts/agent_slot_schema_contract.json`（与 12:0x 前像逐字节相同）、`control_plane/policies/polaris_automation_policy_v0.json`、`control_plane/task_dispatcher.py`、`runtime/polaris_executor_adapters.py`、`runtime/polaris_queue_runner.py`、`runtime/polaris_bridge_service.py`、三份 `.promoted` 影子、任何 lane 目录归属。

**副作用（登记）**：`runtime/polaris_dashboard.validation_report.json` 被读模型测试重写（mtime 15:33:18）——已知测试副作用，非本卡编辑。

---

## §5 回滚

- 前像目录：`control_plane/backups/role_realign_v1/`，**13 份前像 + `MANIFEST_preimage.txt`**（含每份 sha256 与字节数，2026-09-27）。
- 覆盖清单（前像 → 现文件）：`runtime/polaris_agent_slots.v1c.json`、`runtime/POLARIS_AGENT_SLOT_SCHEMA_V1C.md`、`runtime/polaris_dashboard.py`、`runtime/polaris_dashboard.validation_probe.py`、`hermes_dispatcher_bridge.py`、`queue/POLARIS_QUEUE_DISPATCH_POLICY.md`、`contracts/agent_slot_schema_contract.json`（未改，作基准）、4 张卡、2 个测试文件。
- 回滚方式：按 MANIFEST 逐条 copy 回原位，再跑 `tests/` 全套应回到「199 passed / 5 failed」的修前基线。
- **回滚风险 —— 已按主人裁决处置（2026-09-27）**：本批文件此前全部为 `git status ??` 未跟踪 → `git checkout` **无效**，只能靠前像 + 反向 patch。**主人授权后已本地纳入版本控制**：
  - 提交 **H1 = `dc2564c2d00236247dadf604901cd7fb795391aa`**（`dc2564c`），**18 件 / 8,936 insertions / 全部为新增**（含本回执、本卡、桥接 runtime 三件与 `contracts/agent_slot_schema_contract.json`）；**未 push**。
  - 自此 `git checkout H1 -- <path>` 成为可用回滚；前像目录仍是「回到本卡之前」的回滚手段，两者并存、互不替代。
  - **范围诚实披露**：`control_plane/` 整棵树在本提交**之前从未进过 git**（本提交前 `git ls-files control_plane` = 0；提交后 = 16，即 18 件中除 2 件在 `tests/` 外全部落在此树）；本次**只提交上列 18 件**，树内其余内容（`backups/`、其余 `receipts/`、lane 文件、contracts 其余件）**仍未跟踪** —— 是否做整树 baseline 提交，属未决事项，交主人裁决。
- **`git status` 计数说明（非新增写入）**：`--porcelain` 行数 160 → 289 的变化，来自被折叠的 `?? control_plane/` 目录条目在 18 件转跟踪后展开为逐文件列举（实测：折叠口径 289 行 / `-uall` 467 行；未跟踪文件实数现在 390，提交前 408 —— 即只有 18 件由未跟踪转为已跟踪，无新增写入），**不是**本卡新写了文件。
- 本卡不移动 lane 文件，回滚**不需要**状态机动作；`.promoted` 影子全程未触。

---

## §6 未做 / 开放项（需主人裁决，我没有替你定）

1. **G7（治理）——已裁决并落盘（2026-09-27）**：主人选「改政策文本」，承认 Class-B 信封内可 `EXECUTION_AUTHORIZED`（审批上限仍 ≤B、五受保护域仍拦、授权仍须主人事前签发、路径仍限三根）。政策 MD 已重写为代码现实并附八例实测表；改写中修掉了初稿「过期 → `REJECT`」的错判（实测为 `HOLD`）。**G7 closed。**
2. **C1/C2 多 lane 影子 —— 已裁决：维持现状。** 权威源 `tasks/executing/*.json`；`.promoted` 影子留在仓内、仅登记为 stale remnant，未移动 / 未删除 / 未改名。下游按 glob 扫 `tasks/**` 者需自行排除非 `.json` 影子（登记为已知脏点）。
3. **未跟踪文件回滚风险 —— 已裁决：授权本地纳入版本控制。** 见 §5 末两条（本地 `add` + `commit`，**未 push**）。
4. **`polaris_dashboard.validation_probe.py`**：104,312 B 的派生副本，仓内无引用（grep 0 命中），已同步本轮补丁但没有活的调用方 —— 是清理还是保留，你定。
5. **本卡自身**：停在 `awaiting_approval`，`execution_agent=Cursor`、`granted=[]`。**完成态由你裁决**：我没有自行写入 `completed`。
6. **`workbuddy` 槽的 status 是 `unavailable`**：这是诚实取值（数据工程方在 Polaris 里没有活跃卡），不是报错；上位后由它的卡驱动为 `active`。

---

## §7 边界声明（本回执自证）

- 全程**只读写** `control_plane/` + `tests/`（信封内），**未**触碰 `holdings` / `trading` / `scoring_math` / `production_scheduling` / `publish_policy` 五域，**未**执行交易、持仓、行情、评分、发布或生产调度。
- **未**运行 `HOLDINGS_SYNC_MODE=event`、`HOLDINGS_SYNC_APPLY=on`、任何 B dual 写入或任何 apply 脚本；**未**动 cron/launchd；git **仅**按主人 2026-09-27 的明示授权做本地 `add` + `commit`（H1；未 push、未 reset / clean / rebase / checkout / filter-branch、未改写历史、未动分支），其余 git 操作全程只读（`status` / `diff` / `ls-files` / `rev-parse`）；**未**读取或输出任何密钥取值。
- **未**删除任何历史任务卡、回执或日志；**未**移动任何 lane 文件。
- `authorization` 由主人提供，Hermes 只校验；**本卡不签发、不改写授权**，`granted: []` 可为证。
