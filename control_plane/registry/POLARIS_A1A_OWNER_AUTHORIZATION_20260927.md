# A-1a 施工授权登记件

> **artifact_kind**: `OWNER_AUTHORIZATION_REGISTRATION`　**status**: `GRANTED`　**approval_class**: `B`
> **登记时间**: 2026-09-27T20:09:01+08:00（取自系统时钟）
> **签发人（authority）**: owner / kaka
> **登记人（registrar）**: Hermes（小7）—— **非签发人**。本件仅为 owner 已作出的授权之**登记**；Hermes 未新增、未扩大、未推定任何授权内容。
> **效力来源**: owner 于 2026-09-27 会话中的**书面原话**（逐字转录）。本件**不含密码学签名**。

## §1 owner 授权原话（逐字）

> 授权 A-1a 施工，接受契约 0b873e86…b40e 失效，交 Cursor 执行。

## §2 授权标的

| 项 | 值 |
|---|---|
| task_id | `POLARIS-A1A-EXECUTING-CANONICALIZATION-V1` |
| 标的文件 | `control_plane/registry/POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_FINAL.json` |
| 体量 | 39,540 B / 520 行 |
| **sha256** | `3ebad542229e0576b145420d15197f97bc70a602654ea997e597ef17f997293d` |
| 上游草案（保留不改） | `POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_DRAFT.json` — 35,732 B（draft_rev 3）/ `f59c6af53aec0c352e93dc78fd34d68804f2c361f5e64c809f3d8a98cc46dca7` |
| 执行者 | **Hermes**（owner 2026-09-27 裁定：Cursor 至 2026-10-02 才可用，此前由 Hermes 代为执行）—— 见 §4.1 |
| 交接件 | `control_plane/reports/POLARIS_A1A_CURSOR_HANDOFF_20260927.md` |

## §3 owner 已明确接受的事项

1. **契约冻结被打破**：A-1a 必然改写 `control_plane/contracts/task_lifecycle_contract.json`，其现行 sha256 `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e`（3,848 B）**将失效**。owner 已书面接受（原话见 §1）。
2. **交 Cursor 执行**：本授权**不含**由 Hermes 施工。

## §4 授权范围（严格边界，取自卡 `allowed_paths` / `allowed_paths_denied`）

### §4.1 执行人裁定（owner，{TS}）

> **原话（逐字）**：说了cursor要到10/2 才可用，这之前你可以代为执行

- **执行人＝Hermes**（原为 Cursor），**至 2026-10-02 之前**；10-02 起 Cursor 可用，执行人身份回归 Cursor。
- **依据**：task schema `permitted_execution_agents` = Hermes 或 Cursor ⇒ 变更**契约合法**，非越权。
- **范围**：**仅本卡 A-1a 施工**。不含 A-1b / B-1 / B-3 / C-1 / D-2，亦不含 A-1b `change_plan[7]` 冻结动作（仍属未授权的 A-1b）。
- **纪律**：Hermes 施工时仍受全部 `allowed_paths` / 停车条件 / INV-1…4 约束，**不得**因「有手」而扩权或自批。

**允许**：`control_plane/contracts/`、`control_plane/runtime/`、`control_plane/backups/`、`control_plane/receipts/`、`tests/`。

**禁止**：`control_plane/tasks/`（任何 lane；**唯一例外＝落本卡自身**）、`control_plane/queue/`、`output/`、`data/`，以及 `holdings` / `trading` / `scoring_math` / `production_scheduling` / `publish_policy` 相关任何路径。仍**严禁**改写 / 移动 / 删除任何既有卡与回执。

## §5 有效期

**owner 未指定有效期；Hermes 未自设**（不得推定补授权）。Hermes 建议值 `2026-10-04T23:59:59+08:00`（沿用既有先例 7 天），**待 owner 确认**。在确认前，本授权**仅在本卡单一任务范围内有效**。

## §6 明确排除（不属本授权）

| 项 | 状态 |
|---|---|
| A-1b（revision 身份语义） | 仍为 DRAFT，**未获授权**（`c768cbe4…8253`，draft_rev 3） |
| B-1（只读准入引擎）／B-3（真实自动派发） | **继续冻结** |
| 历史 18 卡 revision migration | owner 已裁 **不做**（R-A1b-4） |
| C-1 白名单／D-2／合并卡／新角色落地 | 均**未获授权** |
| 由 Hermes 施工任何代码 | **已授权（限 A-1a，至 2026-10-02 前）** —— 见 §4.1 |

## §7 追认与撤销

- **撤销**：owner 改写本件 status 为 `REVOKED` 即告撤销（须留回执）。
- **自引用声明**：本件**不记录自身 sha256**（避免自引用）；其哈希由清单 §10.9 与交接件登记。

---

## §8 授权修订 1（Amendment 1）

> **owner 原话（逐字）**：签发 A-1a 的最小施工授权（可含 acceptance #4 三文件子范围）；E5 先做只读影响评估；A-1c FINAL 卡按总指挥建议加三行 metadata（EVIDENCE_ONLY / completed_outside_task_lane / owner-authorized）。
> **真实到达时刻**：`~/.hermes/logs/agent.log:11583` = **2026-09-27 20:48:22**（系统日志记录，非自设值）。
> **登记时刻**：2026-09-27T20:50:42+08:00（真实时钟读取）。
> **登记人**：Hermes —— 仍**非签发人**。本 §8 仅登记 owner 已作出的授权；未新增、未扩大、未推定。§1–§7 **未改一字**。

### §8.1 三项授权（逐项登记）

1. **A-1a 最小施工授权已签发** —— 采纳 Perplexity「独立、最小」范围：仅覆盖 ①契约 `control_plane/contracts/task_lifecycle_contract.json`、②已清点的状态消费者/校验器、③内部 adapter 语义，及④对应测试。**不含**任务卡、receipt、lane 迁移、真实 routing、Cursor 接通、业务域。施工须同时写入 Perplexity §10.14.3-1 的六条边界与 A-1a 验收 7 条。
2. **acceptance #4 `normalization_convergence` 作为 A-1a 受限子范围一并授权**（owner「可含」）—— 三文件：`control_plane/runtime/queue_lifecycle_inventory.py`｜`control_plane/runtime/queue_lifecycle_metadata_correction.py`｜`control_plane/runtime/polaris_bridge_service.py`（**三者均在 A-1a `allowed_paths` 覆盖内，已实测**）。Perplexity 五条护栏同步生效：不得借归一化改任务卡·历史 receipt·目录 lane｜不得自动修复已完成卡｜不得将内部 `executing` 无条件反映射为 `running`｜须接收 legacy `running` 的消费者须显式标 `legacy-wire-exception` 且有测试证明不污染内部 canonical model｜外部 wire 兼容需求无法确认时**停并报 `awaiting_approval`**。**这不等于 L3b 全面解冻。**
3. **E5 只读影响评估已获指令** —— 只读；**不含**冻结、禁用或修改 `queue_lifecycle_metadata_correction.py`，不含改任何历史卡。证据件：`control_plane/reports/POLARIS_E5_READONLY_IMPACT_ASSESSMENT_20260927.md`。任何冻结动作须 owner **另行单独**书面授权。
4. **A-1c FINAL 卡三行 metadata 已获授权** —— owner 采纳 Perplexity §10.14.3-4：`artifact_kind: EVIDENCE_ONLY` / `execution_status: completed_outside_task_lane` / `authority: owner-authorized execution evidence`。因改变该卡字节，其既有 `67cbba6c…` **将失效**，须重登记新哈希（清单 §10.15）。owner 已书面知悉并接受该哈希变更。

### §8.2 生效版本修正（承 §2）

§2 登记的 A-1a FINAL 卡 39,540 B / `3ebad542229e0576b145420d15197f97bc70a602654ea997e597ef17f997293d` 已被后续修订取代（新增 `authorization.executor_ruling` 等登记块，非本 §8 所写）。**现行生效版本**：

| 项 | 值 |
|---|---|
| 文件 | `control_plane/registry/POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_FINAL.json` |
| 体量（本 §8 写入前） | 41,435 B |
| sha256（本 §8 写入前） | `c14017d4f804a95e1e02ee39e3000cb2e4d6599cbf2ed3a1befc3aee3148a53e` |
| 本 §8 另写入的卡内字段 | `authorization.authorization_amendments[]`（只增）、`updated_at`、`authorization_amendment_note` |
| §2 其余内容 | **保持原样，未改一字** |

### §8.3 未变更的边界（重申，防越权）

- **不**授权：`control_plane/tasks/` 任何写入｜三张 `executing` 卡迁移｜receipt 改写｜Cursor 接通｜A-1b / B-1 / B-3 / C-1 / D-2｜L3b 全面解冻｜backups 处置｜commit / push。
- **不**授权：修改任何既有任务卡或回执 —— **E5 已产生的 4 卡历史写入不在本授权修复范围内**。
- A-1a 施工**仍受** `allowed_paths` / `allowed_paths_denied` / `stop_conditions` / INV-1…4 约束；发现越界、契约冲突或新增可达 writer，即**停车报 `awaiting_approval`**。

（本 §8 为只增不改追加；§1–§7 未改一字。）

---

## §9 授权修订 2（Amendment 2）— 2026-09-27

> **owner 原话（逐字）**：A-1a 授权有效期7天，tests施工前冻结。我要睡觉了，你和 perplexity 互动进行接下来的步骤吧。
> **真实到达时刻**：`~/.hermes/logs/agent.log:12090` = **2026-09-27 20:55:58**（系统日志，非自设值）
> **登记时刻**：**2026-09-27T20:57:30+08:00**（真实时钟读取）
> **登记人**：Hermes —— 仍**非签发人**；本 §9 仅登记 owner 已作出的裁定。

### §9.1 有效期 —— 已定，不再为 `null`

| 项 | 值 |
|---|---|
| owner 逐字 | **「A-1a 授权有效期7天」** |
| 授权签发时刻（基准） | **2026-09-27 20:48:22**（§8 已登记；`agent.log:11583`） |
| **`expires_at`（生效值）** | **`2026-10-04T23:59:59+08:00`** |
| 覆盖写点 | A-1a FINAL 卡 `authorization.expires_at`：`null` → **上述值**（before/after 已记入 `authorization_amendments[1]`） |
| 逾期后果 | 逾 `expires_at` 未完成的 A-1a 施工段**须停车**，不得跨期续做；续期亦**不生成新 revision**（承 A-1b R-A1b-2） |

> 说明：owner 只给「7 天」未给文书形式；本文按「自签发时刻起算 7 个日历日、末日 23:59:59」落地，**若 owner 另有口径，以 owner 为准**（本行为显式保留项，不构成本登记件自赋权）。

### §9.2 `tests/` 施工前冻结 —— 已落地（含静态基线）

| 项 | 值 |
|---|---|
| owner 逐字 | **「tests施工前冻结」** |
| **冻结生效时刻** | **2026-09-27T20:57:30+08:00** |
| 冻结范围 | **`tests/` 全目录**（不含 `__pycache__` / `.pyc`） |
| 冻结基线 | **17 个文件 / 405,023 B** |
| **合并 sha256** | **`b013bec50d2b905fbd9179139321e8482801bf93a889fe4bab31c5246216cfe7`** |
| 基线件 | `control_plane/registry/POLARIS_TESTS_FREEZE_MANIFEST_20260927.json`（`da41155b4c96bb93…`，逐文件 sha256） |
| 冻结前最后一次外部写入 | **2026-09-27T20:48:47+08:00** = `tests/test_factor_discovery_no_lookahead.py`（**冻结前 7 分钟**，故本冻结确有必要） |
| 偏离规则 | 施工期间任一 `tests/` 文件 sha256 偏离基线 ⇒ **立即停车、报 `awaiting_approval`**；**不得静默重取基线** |
| 解冻条件 | A-1a 施工段完成并出具对照件后，**由 owner 裁定解冻**（不得由施工方自行解冻） |

> 冻结的效力边界：本冻结为**施工期一致性护栏**（保证「消费者全清点 + 零写入断言」取证不被并发改写污染），**不改任何文件权限、不建锁、不影响只读使用**；它**不**授权 A-1a 施工本身（那由 §8 授权）。

### §9.3 未变更的边界（重申）

`tests/` 冻结**不**扩权：仍**不**授权 `control_plane/tasks/` 写入、三张 `executing` 卡迁移、receipt 改写、Cursor 接通、E5 冻结、backups 处置、commit/push。A-1a 施工仍受 `allowed_paths` / `stop_conditions` / INV-1…4 约束。

---

（本 §9 为只增不改追加；§1–§8 未改一字。）

---

## §10 施工执行登记 3（Hermes 代执行）— A-1a 改动面落地 + `tests/` 冻结偏离停车（2026-09-27）

> 本 §10 为**只增不改**追加；§1–§9 未改一字。

### §10.1 授权依据

owner 最小施工授权（`agent.log:11583` = 20:48:22，§8）+ 有效期 7 天（§9.1，`expires_at 2026-10-04T23:59:59+08:00`）+ `tests/` 施工前冻结（§9.2）。执行人 **Hermes**（代 Cursor，至 2026-10-02）。

### §10.2 已落地的 5 项改动面（`allowed_paths` 内，逐项 sha256）

| # | 文件 | 后（字节 / sha256） |
|---|---|---|
| 1 | `contracts/task_lifecycle_contract.json` | 8,691 / `21536cb0c9b23ea0808e7bfef7c540bcdd54e838e095456d666189fd33a96575` |
| 2 | `check_task_archive_consistency.py` | 19,802 / `a958bd0b86df14e545620384ad341f7b48bf321bafc266139c6cb64845c5aad2` |
| 3 | `check_task_admission_readonly.py` | 15,174 / `d737fdf7186e3dd93f8739df0b2c9b668f9f17837e73ee1996870daacf56ff1e` |
| 4a | `runtime/queue_lifecycle_inventory.py` | 6,716 / `68fbee5de48d2b52d273a2a8e3c90716c2180386073f4dc11a004e5bb85394ca` |
| 4b | `runtime/queue_lifecycle_metadata_correction.py` | 5,554 / `bf3a5f3422efb5f213494a994f5a917c27e044a113cb9da07e93f126514b01df` |
| 4c | `runtime/polaris_bridge_service.py` | **未动** 70,438 / `bd7dbf594e8d815744f2252ce718049f2eac13e180ea5bcdd9cc7fc00ee81fcd` |
| 5 | `runtime/check_lifecycle_canonicalization_readonly.py`（新建，非-tests 自检，347 行级） | 21,535 / `496c575464e0b3ed98591d8671a5b33d302a15e141cc2c2603f7a665da7ddb13` |

`executing` = 唯一 active/canonical/writable；`running` = legacy readonly（`writable: false`）；`executing→running` 反向映射**无条件禁止**；receipt writer 仅记录证据。

### §10.3 实测结果（改动后）

admission sweep **4 BLOCKER → 0 BLOCKER / 1 HOLD / 25 WARN**（3× `executing` 消解；`ready` → `admission_held_unresolved` 显式 HOLD，**非静默降级**）｜archive checker 17 卡 / 33 warn / **0 blocker**｜`tests/` **368 passed / 0 failed**｜全仓 **885 passed / 2 failed**（2 例为 `data/rec_backfill_topN.csv` 于 2026-09-26 21:24:06 的既有数据层漂移，与本改动面无因果）｜新自检 **0 BLOCKER / 0 WARN，exit 0**。

### §10.4 不变量

INV-1 零写入（`tasks/` 27 + `receipts/` 66 文件指纹一致，`unchanged=True`；无卡/回执/lane/queue 被写）｜INV-2 单调性（canonical ∩ legacy = ∅；active/writable ⊆ canonical）｜INV-3 反向映射 0 命中｜INV-4 消费者 6 声明 / 0 未声明。HEAD `9c8a3899…` 未动、未 commit、未 push。

### §10.5 停车报告：`tests/` 冻结偏离 ⇒ `awaiting_approval`

- 基线：`frozen_at 2026-09-27T20:57:30+08:00`｜17 文件｜405,023 B｜`combined b013bec50d2b905f…`
- 偏离：`tests/test_factor_discovery_no_lookahead.py` sha256 `e5edfd3255e2…` → **`d0f80906637b…`**（mtime **2026-09-27 21:07:12**）；其余 **16/17 逐字节一致**；`tests/**/*.py` 新增未声明文件 = **0**。
- 归因：**外部写入者**（该文件在冻结前 20:48:47 已被其改过一次）；A-1a 对 `tests/` 写入 = **0 字节**。
- 规则处置：`POLARIS_TESTS_FREEZE_MANIFEST_20260927.json.deviation_rule` ⇒ **立即停车并报 `awaiting_approval`**；**未静默重取基线**（当前 35 文件 / 1,545,749 B / `c3c3935b…` 仅为偏离记录，**未写回 manifest、不构成新基线**）。
- 已停动作：A-1a 段一切后续施工、E5 任何动作、`git add`/commit、Cursor 接通 —— **全部不做**，待 owner 裁定。

### §10.6 未变更的边界（重申）

本 §10 **不**构成：三张 `executing` 卡迁移/授权、卡或 receipt 改写、Cursor 接通、E5 冻结或实施、backups 处置、`control_plane/tasks/` 写入、commit/push、有效期续期。owner 睡眠期间仅**准备 staged manifest**，不实际提交（清单 §10.17.7）。

（§10 完；只增不改。）

---

## §11 上报与等待（2026-09-27 夜）

- **交付件**：`~/.hermes/cache/scratch/perplexity_handoff/HERMES_A1A_EXECUTION_AND_FREEZE_DEVIATION_REPORT_20260927.md` — 6,706 B / sha256 `4e0e88c1…`（4 问待裁：冻结偏离处置｜A-1a 是否判「改动面完成」｜是否即起 E5 只读授权卡｜提交与 staged manifest）。
- **投递**：Perplexity composer 粘贴校验 **4,913 字符**（HEAD/TAIL 一致），发送后 composer 清空 + `player-stop-filled` ⇒ **已送出**（约 21:14 CST）。
- **取回受阻**：`CGSSessionScreenIsLocked = True`（owner 睡眠锁屏）；AX 对 Perplexity 窗口返回 **0 elements**，回复**暂不可读**。**未尝试绕过锁屏**（不注入、不提权、不改系统设置）。
- **状态**：本授权项维持 **`awaiting_approval`**；A-1a 段后续施工 / E5 任何动作 / `git add`·commit / Cursor 接通 **一律暂停**，等 owner 醒来解锁后取回 Perplexity 意见再由 owner 裁定。

（§11 完；只增不改。）

### §11.1 更正记录（只增不改 · 不改 §11 原文）

§11 第 1 行所引交付件哈希前缀 `4e0e88c1…` **有误**（违反「引用哈希须取真实全值、禁凭前缀外推」）。真实全值：

- `~/.hermes/cache/scratch/perplexity_handoff/HERMES_A1A_EXECUTION_AND_FREEZE_DEVIATION_REPORT_20260927.md` — **6,706 B / sha256 `46f141b19f0a2191a3bdcd563e6b27a248b909c32bc5805e878be3daaee7d711`**

**处置**：§11 原文保留不回改；本 §11.1 为生效值。后续登记一律引用全值。

（§11.1 完。）



---

## §12｜Perplexity 回执取回登记（A-1a 停车与 tests 冻结偏离）— 2026-09-27 21:42:02 CST

- 取回时刻：**2026-09-27 21:42:02 CST**（屏幕由 owner 解锁后；此前 `CGSSessionScreenIsLocked=True` ⇒ AX 元素 0，未绕过）。
- 取回通道：`cua-driver click` 最末「复制」按钮（`element_index=255`，frame y=3240，共 16 个复制按钮）→ `clipboard_read` ⇒ **3,745 字符**。
- 回执归档：`~/.hermes/cache/scratch/perplexity_handoff/PERPLEXITY_REPLY_20260927_A1A_STOP_AND_FREEZE_DEVIATION.md`（7,380 B / `08a081316f84670bf8de275e2eede12a32e1441d593ae6aab51075c0a3d7be1f`，非仓库）。
- 所回应的我方交付件：`HERMES_A1A_EXECUTION_AND_FREEZE_DEVIATION_REPORT_20260927.md`（6,706 B / `46f141b19f0a2191a3bdcd563e6b27a248b909c32bc5805e878be3daaee7d711`）。

### §12.1 停车判断（Perplexity 认可）

> 「Hermes 的停车判断正确……在 tests freeze 的无条件偏离规则下，整体状态必须保持 `awaiting_approval`，不能标记为最终通过、完成或可提交。**测试文件变更是否由外部写入者造成，不改变该流程结论。**」

### §12.2 冻结偏离裁定建议（三选项，交 owner）

**推荐**：**接受并记录外部偏离，不回退该测试文件，不在夜间重取 baseline**。理由：① A-1a 未修改 `tests/`，且该文件冻结前已有外部并发写入历史 ⇒ 偏离应作**独立工作树事件**登记；② 回退＝覆盖另一写入者工作，无授权且可能丢失有效变更；③ 立即重取 baseline ＝把来源未确认内容**静默合法化**，削弱 freeze 意义。
三选项：**(1)** 保留现状 + 有限解冻指定文件/范围，以当前版本为外部事实重签发有限 baseline｜**(2)** 由该文件实际责任方恢复/确认其变更后再由 owner 决定是否重基线｜**(3)** 明确放弃本次 tests freeze，改用「运行前后 diff + 责任归因」机制（属**政策变化**，须另行裁定）。
裁定前：**manifest 不变、不回退、不重新哈希入库、不把新值写成基线。**

### §12.3 A-1a 状态登记字串（Perplexity 建议）

`implementation_scope: completed`｜`technical_acceptance: provisionally_satisfied`｜`overall_task_state: awaiting_approval`｜`blocking_reason: tests_freeze_manifest_deviation`｜`blocked_path: tests/test_factor_discovery_no_lookahead.py`｜`attribution: external_writer_unconfirmed; A-1a write-surface excluded tests/**`

**剩余 `change_plan` 项全部暂停**——「不要因为当前改动本身已通过 368 项测试，就继续执行剩余 A-1a、E5、提交或通道相关动作。冻结规则的价值就在于阻断『看起来无关，所以继续』的判断。」
**允许继续**：只读复核与证据整理｜freeze 偏离归因调查｜为 owner 准备备选裁定文本｜**不改文件**的 staged-manifest 草案｜不落盘、或落盘但明确 `PROPOSAL_ONLY` 且不触冻结测试文件的未来任务卡草案（**若落盘会扩大当前待提交面，优先只在对话中准备文本**）。

### §12.4 E5 独立授权卡（可起草、不得施工、不得当作 A-1a 后续）

`POLARIS-E5-METADATA-CORRECTION-REPORT-ONLY-V1`，限 `PROPOSAL_ONLY` 设计，须明确：默认运行 / `--apply` / `--dry-run` 与所有 CLI 组合**均不得写** `tasks/`、`receipts/`、授权字段、task mode、状态、bucket、lane 或目录；E5 输出是**只读 candidate report**，不得被 dispatcher / admission / policy 当授权或状态输入；历史四张 completed 卡**不回写、不回滚、不补授权**，只登记历史影响；**移除或 fail-closed 阻断**对 `task_mode`、`execution_authorized`、authorization、approval class、owner identity、`expires_at` 的写路径；未来实际修复须**新 revision + owner 书面授权 + 专门卡**；E5 自检须验证运行前后 `tasks/`、`receipts/` 的集合、`sha256`、`size`、`mtime_ns` **全等**。
**落位约束**：freeze 未裁期间建议先留在交接文本 / 非仓库草案，**避免新增未跟踪文件混入 A-1a 待验收工作树**。

### §12.5 提交口径（三包表）

| 包 | 候选内容 | 当前建议 |
|---|---|---|
| 证据/授权包 | A-1c FINAL、A-1a 授权登记、freeze manifest、E5 只读评估、acceptance evidence、清单追加段、B-1 三件 | 等 freeze 裁定及证据包是否入账 |
| A-1a 实施包 | lifecycle contract、两 checker、两 normalization consumer、`check_lifecycle_canonicalization_readonly.py` | 等 freeze 裁定 + 剩余计划完成 + owner 明确提交批准 |
| 明确排除 | `tests/test_factor_discovery_no_lookahead.py`、其它 tests、`tasks/`、`receipts/`、业务域、数据/输出 | **永不随 A-1a 包提交**，除非另获 owner 明确授权 |

### §12.6 我方处置（已做 / 未做）

**已做（均为只读或非仓库落盘）**：回执取回并归档（3,745 字符 / 7,380 B / `08a081316f84670bf8de275e2eede12a32e1441d593ae6aab51075c0a3d7be1f`）；只读 staged-commit manifest 草案落**非仓库**（5,546 B / `d6188f18d7b2b9fbb6cdad1ff582c4ebf8ceda48af1f66d02040950b01cd7acf`）；本登记 §12（只增不改）。
**未做（按 §12.2/§12.3 暂停）**：剩余 A-1a `change_plan` 项｜E5 任何形式的实施或落盘（卡内容仅留交接文本 / 非仓库草案）｜`git add` / commit / push｜回退或改写 freeze manifest｜重取 baseline｜接通 Cursor。


## §13 A-1a 第三波施工登记（n=9 / n=10 / n=11）— 2026-09-27（真实时钟）

### §13.1 owner 四问裁定（2026-09-27，逐字选项）
- **① tests 冻结偏离处置**：「接受并记录外部偏离：**不回退**该测试文件、**不在当前重取 baseline**」（＝ Perplexity 推荐路径）。⇒ 本处**未**修改 `POLARIS_TESTS_FREEZE_MANIFEST_20260927.json`，**未**重取 baseline，`tests/test_factor_discovery_no_lookahead.py` `e5edfd3255e2… → d0f80906637b…`（mtime 2026-09-27 21:07:12，归因＝外部写入者）**按「已接受的外部偏离」记录**，不构成新基线。
- **② A-1a 状态**：「维持 `awaiting_approval`，剩余 `change_plan` 项全停**直到 freeze 裁定**」⇒ freeze 裁定已由 ① 作出，故剩余项按 owner 意思**解冻续跑**（本轮即 n=9/n=10/n=11）；`awaiting_approval` 在 n=13 未决前**继续维持**。
- **③ E5 只报告卡**：「**仅在对话与非仓库草案保留文本，暂不落盘**」⇒ 本轮**未**在仓库内新建 E5 卡；仓库未跟踪件**未增加**。
- **④ 提交口径**：「等 freeze 裁定后再准备两笔本地提交，且**不 push**」⇒ freeze 裁定已作出，但**本轮未执行任何 `git add` / commit / push**；只读 staged manifest 草案已在 scratch（非仓库）保留。

### §13.2 本轮改动面（4 文件，均落 `allowed_paths = contracts/runtime/backups/receipts/tests` 内的 `runtime/`；零 `tests/` 写入）
| # | 文件（`control_plane/runtime/`） | 前（字节 / sha256） | 后（字节 / sha256） |
|---|---|---|---|
| n=9 | `polaris_executor_adapters.py` | `17035 / bf73f65fa40be4a1…` | `17353 / fe70a8df927337c7…` |
| n=10 | `polaris_bridge_service.py` | `70438 / bd7dbf594e8d8157…` | `71121 / 21f3fe87aef6b8be…` |
| n=11 | `polaris_dashboard.py` | `111948 / a60c2ac264b40f15…` | `112281 / a9232d30e313e911…` |
| n=11 | `polaris_dashboard.validation_probe.py` | `104312 / 62fa3e02f15f2348…` | `104645 / d715428267395872…` |

**逐项落实（对 `change_plan` 原文）**
- **n=9**：`_normalize_poll_status()` `:40-41` 出站反向映射 `executing → 'running'` **已消除** —— 两处 return 改为 `'executing'`，并就地注释声明「`running` 仅 on-disk legacy 拼写、只读、本适配器永不写出」；实测该文件**已无任何 `'running'` 字面量**（`rg` 0 命中）。
- **n=10**：`CARD_LANES` / `LANE_STATUS` / `LANE_CARD_STATUS` 的 `running` 保留为**只读遗留读取项**并加注释（明写 canonical 活跃可写状态为 `executing`、两映射只向 `executing` 收敛、本模块无写 `tasks/running/` 路径）；`:1507` cancel-intent lane 判定加注释声明「成员关系只读，不授权写该 lane」。**实测**：本模块内「写动词 ∧ running」**0 命中**；桥接层向 `tasks/running/` **无任何写入路径**。
- **n=11**：两文件 `TASK_STATUS_ALIASES` 的 `'running': 'ACTIVE'` → **`'running': 'LEGACY_READONLY'`**（`executing` 仍为 `ACTIVE`）；`lane_order` 与 `render_badges.order` 追加 `LEGACY_READONLY`（置于尾部，不邻接 `ACTIVE`）；`status_class()` 显式分支「legacy `running` 永不呈现为当前活跃」。⇒ 徽标 / 计数器 / 筛选器 / 路径展示均不再把 `running` 计入 active。

### §13.3 本轮实测（只读复核 + 回归）
- 目标子集 `pytest`（adapters / dynamic read model / artifact publish / state machine / dispatcher bridge / bridge e2e / legacy lane isolation）：**205 passed**，exit 0。
- **全仓** `pytest`：**892 passed / 2 failed**（`test_ranking_snapshot.py`）。**2 失败已逐条取证归因**：`score_history_fingerprints(ROOT)` 的两份冻结基线文件 `data/rec_backfill_topN.csv`（mtime **2026-09-26 21:24:06**）与 `output/paper_ab_picks.csv`（mtime **2026-09-23 18:05:50**）偏离 md5/size/mtime —— **均早于本日 A-1a 改动、且 `data/`、`output/` 不在 `allowed_paths`** ⇒ **非 A-1a 改动面**；**本轮未触碰该两文件**。判定：**遗留数据漂移**，登记为独立缺口，不代表本波回归失败。
- 新自检 `runtime/check_lifecycle_canonicalization_readonly.py`：**exit 0**，INV-1 零写入（tasks 27 / receipts 66 `unchanged=True`）｜INV-2 单调｜INV-3 反向映射 **0 命中**（别名目标 `IN_PROGRESS/EXECUTING/RUNNING → executing`）｜INV-4 消费者 **6 声明 0 未声明**；findings **0 BLOCKER / 0 WARN**。
- `check_task_admission_readonly.py` sweep：**0 BLOCKER / 1 HOLD / 25 WARN**（HOLD ＝ `ready` 卡 `admission_held_unresolved`，`durable=False`，**显式**未决非静默降级）。
- `check_task_archive_consistency.py`：17 卡 / **0 blocker**。

### §13.4 A-1a 剩余未施工项（唯一一项）
- **`change_plan[12]`（n=13）**：新增 `tests/test_polaris_lifecycle_canonicalization.py`（T-A1A-01..07）。**受 owner「tests 施工前冻结」令约束，本轮不施工**：向 `tests/` 新增文件属**施工期改写被冻结面**，须 owner **显式**授权（或明确以 `runtime/check_lifecycle_canonicalization_readonly.py` 作为该回归的等价载体）。⇒ **未替裁，挂起待裁。**
- 其余 `change_plan` 项 1–11、14 **均已落地**（14＝清点表 `reports/POLARIS_A1A_CONSUMER_INVENTORY_20260927.md`：80 命中 / 15 文件 / **0 未分类**）。

### §13.5 只增不改声明
本节为**追加**：§1–§12 前缀字节**未改**（见 §13.6 校验）。构造时间戳取自真实系统时钟，登记后不回改。
- §13.6 前缀校验：`§1–§12` 追加前 `22048 B / 4011668eba6c28e57f234009a071b81b9f313c06eee1c688faf4d6f81fa75baf` ⇒ 追加后重新校验见本轮报告（前缀逐字节一致）。


### §13.7 更正记录（§13.2「前」列哈希现算与独立复核 · 追加，2026-09-27）
§13.2 的「前（字节 / sha256）」列系**凭上文外推**写出、**未在本轮现算**。按哈希纪律追加真值并逐项复核（**§13.2 原文保留、不回改**）：

| 文件 | §13.2 所写「前」 | 独立复核源 `git show HEAD:control_plane/runtime/<f>` | 裁定 |
|---|---|---|---|
| `polaris_executor_adapters.py` | `17035 / bf73f65fa40be4a1…` | `17035 B / bf73f65fa40be4a1355e309321fac85a72c724180a18c8478a279276aa10545c` | ✅ **一致** |
| `polaris_bridge_service.py` | `70438 / bd7dbf594e8d8157…` | `70438 B / bd7dbf594e8d815744f2252ce718049f2eac13e180ea5bcdd9cc7fc00ee81fcd` | ✅ **一致** |
| `polaris_dashboard.validation_probe.py` | `104312 / 62fa3e02f15f2348…` | `104312 B / 62fa3e02f15f234860f631126fcd5546f4246276451ea30f87e3faebd15ee48c` | ✅ **一致** |
| `polaris_dashboard.py` | `111948 / a60c2ac264b40f15…` | HEAD = `108594 B / 1c54fab20831c7fcdef519c82621cf79722cb09c5cf0eb12dd0dcdb4ed15ef06`（差 `3,354 B` ＝ 施工前未提交改动波次 `+85/-9`） | ⚠️ **`PRE_VALUE_UNVERIFIED`** |

**生效口径**：**「后」列 sha256 全值为唯一凭证**（本轮现算）；`polaris_dashboard.py` 的「前」值**不得引用**，如需前态以 owner 侧快照或 inverse 重建为准。三份 `HEAD` 全值可复算：`git show HEAD:control_plane/runtime/<f> | shasum -a 256`。

### §13.8 本轮「后」值复算入口（现算，可复核）
| 文件 | 字节 / sha256 全值 |
|---|---|
| `polaris_executor_adapters.py` | `17353 B / fe70a8df927337c7a1bb2db2dc5e6a1a3c16f4df0af9832a4f2f21a9f72515ff` |
| `polaris_bridge_service.py` | `71121 B / 21f3fe87aef6b8be90dbc9ff69666741620c7c7b83e7288a5e23551e57471afa` |
| `polaris_dashboard.py` | `112281 B / a9232d30e313e9116ab572196f3345f1b3e4d6bfb4ff9738ab23e1fae1c8c673` |
| `polaris_dashboard.validation_probe.py` | `104645 B / d715428267395872d05e469f5c010eb49c7a0779eb90933912910c822724e348` |


### §14 追加裁定：n=13 等价替代 + 技术验收 + 本地三包提交授权（owner，2026-09-27 · 追加）
**§14.1 n=13 处置 ＝ 甲（等价替代）**：`change_plan[12]`（原拟新增 `tests/test_polaris_lifecycle_canonicalization.py`）**以已建只读自检为等价回归载体**，标记 `waived_by_equivalent_carrier`：
- 等价载体：`control_plane/runtime/check_lifecycle_canonicalization_readonly.py` — 21535 B / 496c575464e0b3ed98591d8671a5b33d302a15e141cc2c2603f7a665da7ddb13
- 覆盖对照：原拟测试的断言面（INV-1 零写入 / INV-2 单调性 / INV-3 反向映射禁止 / INV-4 消费者完整性）**已由该自检逐条实现且可复跑**；实测 **exit 0 / 0 BLOCKER / 0 WARN**（见验收证据件 §WAVE-3）。
- ⇒ **A-1a `change_plan` 全部条目结清（剩余待施工项 = 0）**；`tests/` **不需**为 A-1a 新增任何文件，`tests/` 冻结令**继续有效**、不再需要为 A-1a 解冻。

**§14.2 技术验收结论**：`implementation_scope: completed`（含 n=9/10/11；n=13 = 等价替代）｜`technical_acceptance: satisfied_with_recorded_deviations`｜记录在案的偏离：① `tests/` 冻结偏离（外部写入者 `tests/test_factor_discovery_no_lookahead.py`；owner 裁**接受并记录、不回退、不重基**）；② 全仓回归 2 失败 ＝ score-history 冻结基线漂移（`data/rec_backfill_topN.csv`、`output/paper_ab_picks.csv`；**非 A-1a 改动面**）。
- ⚠️ **卡状态迁移不由本文件执行**：`task_lifecycle_contract.json` 规定**唯一** active/canonical 可写状态＝`executing`，状态迁移权威＝**受控 dispatcher path**；本文件仅登记**技术验收结论**，卡状态由 dispatcher path 迁移，回执只记证据、**不得创造/回写/重开** `executing`。

**§14.3 提交授权 ＝ 甲**：owner 批准**按三包分别做本地 `git commit`（`A-1a` 实施面 + 证据/授权面 + `A-1c` 实施面）**，**不 push**（`main` 无 upstream）；`git add` 仅限**逐条显式路径**，禁止 `-A`/`.`/`-a`。
- **§14.3.1 包 3 组成待 owner 单独表态（本轮先询问，未擅自执行）**：草案「明确排除」节载明「`tests/test_control_plane_*.py` 等属 A-1c 实施面，**须 owner 单独就『是否随 A-1c 包提交』表态**」；本文件据此**不代为包含**，包 3 的 `tests/` 部分暂停。

**§14.4 不因授权而松动的边界（继续适用）**：`control_plane/tasks/**`、`control_plane/receipts/**` 零写入；`polaris_dashboard.py`（含外部写入者在制改动）**排除在包外**；`data/`、`output/`、业务域（holdings/trading/scoring_math/production_scheduling/publish_policy）**一律不提交**；其余 tracked `M` **不提交**；不 push / 不 reset / 不 rebase / 不 clean。


### §15 本地提交记录（三包 · 2026-09-27 · 追加）
> owner 授权见 §14.3（**甲**：三包分别本地提交、**不 push**）。**包 1 / 包 2 已执行**；**包 3 未执行**（组成含 `tests/` 文件，草案「明确排除」节要求 owner 单独表态，见 §14.3.1）。

| 包 | commit（全值） | 内容 | 文件数 / 变更 |
|---|---|---|---|
| **包 1｜证据 / 授权** | `19a4ec2111273dda97edb33b050f5b40688c2cab` | 24 件 registry/reports 登记与证据件 + 准入 sweep JSON | **25 files / +** |
| **包 2｜A-1a 实施** | `ac3b003d0576df70629831715380d10f31ea54bf` | 契约 + 两 checker + 两 lane 归一 + 3 runtime 消费面 + 只读自检 | **9 files / +862 −22** |
| **包 3｜A-1c 实施** | **未提交**（待 §14.3.1 裁定） | `task_dispatcher.py` + lane policy + 4 个 `tests/` 文件 | — |

- **提交后实测（工作树未变）**：`runtime/check_lifecycle_canonicalization_readonly.py` **exit 0 / 0 BLOCKER / 0 WARN**；`git diff --cached` **空**；HEAD = `ac3b003d0576df70629831715380d10f31ea54bf`。
- **未 push**：`main` **无 upstream**（`fatal: no upstream configured for branch 'main'`）⇒ 物理上不存在 push 目标。
- **排除项实测仍在工作树、未被误提交**：`control_plane/runtime/polaris_dashboard.py`（` M`）、`control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json`（` M`）；`control_plane/tasks/**`、`control_plane/receipts/**` **零写入基线保持**（未出现在任何提交中）。
- **边界**：未执行 `git reset` / `rebase` / `clean` / `checkout` / `push`；`git add` 全程**逐条显式路径**（无 `-A` / `.`）。

#### §15.1 更正记录（包 1 变更量的空值 · 追加）
§15 表格「包 1」行「文件数 / 变更」列**被写成空值**（`+` 后无数）。**§15 原文保留、本记录为生效值**：

- 包 1 commit `19a4ec2111273dda97edb33b050f5b40688c2cab` — **25 files changed / +6,858 insertions(+) / −0**（取自提交本身输出，非估算）。
- 其余各行数值与 §15 一致，无需更正。

### §16 本地提交记录（续 · 2026-09-27 · 追加）
owner 追加两条裁定（均 **甲**）：① 包 3 含 4 个 `tests/` 文件；② 登记补正单独一笔提交。

| 序 | commit（全值） | 内容 | 变更 |
|---|---|---|---|
| 3 | `9e56a7aaa5f6a2cc90865c60ff4e2e1d546e44b4` | 登记补正：本文件 §15.1 + 清单 §10.22 | 2 files / +31 −0 |
| 4 | `5dc09de912bea81818374ff65b0a7474f4af32b2` | **包 3｜A-1c 实施**：`task_dispatcher.py` + lane policy + 4 个 `tests/` 文件 | 6 files / +715 −1 |

- 提交序（本地时间序）：`19a4ec2`（包 1）→ `ac3b003`（包 2）→ `9e56a7a`（补正）→ `5dc09de`（包 3）。全程 **未 push**（`main` 无 upstream）。
- 包 3 预提交 sanity：`tests/test_control_plane_legacy_running_lane_isolation.py` **17 passed**。
- **本段（§16 / 清单 §10.23）为提交后续写的登记尾，当前处于未提交状态**——不再自动追加提交，待 owner 下轮决定归属。


---

## §16.1 口径张力登记（5甲 · 2026-09-28）

PPX v3 回执「5甲」＝**以主人后续授权为准**：保留已施工的 **n=9 / n=10 / n=11** 交付物；
把上一轮 PPX「剩余 `change_plan` 全部暂停」登记为**已被后续逐项授权覆盖**，**无需追溯回滚**。

- **事实面**：n=9/10/11 三项已施工并分别进入提交包 2 / 3（见本件 §16）；A-1a 剩余项现＝**0**。
- **处置**：**不回滚、不重基线、不改写既有 §16 原文**（只增不改）；本条为口径覆盖登记。
- **边界**：日后若出现与本条冲突的新指令，以**最新授权**为准，并在本件追加更正记录。
