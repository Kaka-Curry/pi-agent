# POLARIS 入账候选冻结清单（只读 manifest）

> **status: EVIDENCE_ONLY**
> 生成：`2026-09-27`（本轮）｜执行人：Hermes（监理 + 闸门）
> 依据：Perplexity 2026-09-27 裁定 —— *"冻结并标注 15 件候选文件。生成只读 manifest：路径、sha256、size、分类、状态标签、是否建议入账；不执行提交，交 owner 最小入账裁定。"*
> 分类依据：Perplexity 明确 *"不建议你单方面入账"*，并给出三类建议（§2）。

## 只读保证

- 本清单由**一次只读扫描**生成：每个文件均以 `open('r','rb')` 读取字节流，仅用于计算 `sha256` / `size` / 行数；**无任何写入、无改名、无移动**。
- **未 `git add`、未 `commit`、未 `push`。**
- 哈希一律记录**全值 64 位十六进制**，禁凭前缀外推（可追溯性硬要求）。
- 本清单**不构成入账决定**，也不代表这些文件已被接受；`是否建议入账` 一列是**建议**，决定权在 owner。

---

## §1 冻结的 15 件候选

| # | 路径 | 类 | status 标签 | git | size(B) | 行数 | sha256 (全值) |
|---|---|---|---|---|---|---|---|
| 1 | `control_plane/check_canonical_artifacts_readonly.py` | 甲 | `ENFORCED_CANDIDATE`（只读守卫） | `??` | 9,548 | 213 | `df7c94291e15c630efb29b76fe9112e34cb8dea9bc760bd0739897141c58e9f8` |
| 2 | `control_plane/check_task_admission_readonly.py` | 乙 | `EVIDENCE_ONLY`（P6 只读仪器） | `??` | 12,106 | 255 | `bede423485a26708e08896e852932dab7fa9067e95670c03bb9d98b263ddceaa` |
| 3 | `control_plane/registry/POLARIS_A1_A2_CONTRACT_DIFF_PROPOSAL_20260927.md` | 丙 | `PROPOSAL_ONLY` | `??` | 13,615 | 325 | `851169f867ee640cf34e1ab0e6d7f676415ea4160cc96961352693b713c401e8` |
| 4 | `control_plane/registry/POLARIS-C1-SELF-RECORDING-FIELD-WHITELIST-V1_DRAFT.md` | 丙 | `PROPOSAL_ONLY`（DRAFT） | `??` | 8,820 | 186 | `576db75a7f5713e3a0e77c3096f2e1fa48ba8589e8341f71bec44ed58e9d4f82` |
| 5 | `control_plane/registry/POLARIS-LIFECYCLE-DURABILITY-AND-DISPATCH-IDEMPOTENCY-V1_DRAFT.md` | 丙 | `PROPOSAL_ONLY`（DRAFT，未落 `tasks/`） | `??` | 9,377 | 153 | `9013199e1710cd8f7ca5d99968ff3f54ec11d0ea566d09f44d1012376ed1feae` |
| 6 | `control_plane/registry/POLARIS_BLOCKER_REGISTER.md` | 乙 | `EVIDENCE_ONLY`（P3 登记，owner=WorkBuddy） | `??` | 5,688 | 89 | `7027e1b220911593d7dc86042ba108d836736244a7a5ffea612faae19c1c9af2` |
| 7 | `control_plane/reports/POLARIS_ADMISSION_FINDINGS_DECISION_MATRIX_20260927.md` | 丙 | `PROPOSAL_ONLY`（§2–§5 草案 / §6 定稿判据提案，**均待批**） | `??` | 13,707 | 235 | `92ac8d0e863dd8d65a8769df8aa434b1985db97dece9de325c3437e48b8eca5c` |
| 8 | `control_plane/reports/POLARIS_CONTRACT_DISK_CARD_RECONCILIATION_20260927.md` | 乙 | `EVIDENCE_ONLY`（P4 三方只读对照） | `??` | 8,360 | 106 | `0049e7cd038e583f0872cd20c709a87a23e1e24fc93fcbca0b6a1726c5f59d34` |
| 9 | `control_plane/reports/POLARIS_PHASE_CLOSURE_EVIDENCE_PACK_20260927.md` | 乙 | `EVIDENCE_ONLY`（含 §更正记录 A） | `??` | 20,632 | 336 | `89ba006c29f6ff0cb59acc4c1859db9c90becadb4b8795a13d7f31c62c49debc` |
| 10 | `control_plane/reports/POLARIS_STAGED_ROLLOUT_CHECKLIST_20260927.md` | 乙 | `EVIDENCE_ONLY`（真闭环清单） | `??` | 23,553 | 314 | `937a8bf09d76331115ad69a1f1a07c2174fb1c0463d38f52c932930b900ec1c3` |
| 11 | `control_plane/reports/task_admission_sweep_20260927T181721.json` | 乙 | `EVIDENCE_ONLY`（P6 sweep 冻结产物） | `??` | 15,600 | 419 | `bcbe2fbc0bbd61566bf6e97f2b81ad2ef489840daa1fcedb902addc300388d00` |
| 12 | `control_plane/runtime/polaris_dashboard.py` | 甲 | `ENFORCED_CANDIDATE`（P5 单点重定向入口） | ` M` | 111,948 | 1,966 | `a60c2ac264b40f15a9a32c21db8d1a3f79f2318ca1ecf631353f72876aee524a` |
| 13 | `tests/test_polaris_dynamic_read_model.py` | 甲 | `ENFORCED_CANDIDATE`（P5 测试） | ` M` | 6,531 | 122 | `fa9670b0f474faa22005915dc584d2c11c75fa670d57c993a0415d8557e4f88c` |
| 14 | `tests/test_polaris_artifact_publish_contract.py` | 甲 | `ENFORCED_CANDIDATE`（P5 回归守卫） | `??` | 6,596 | 133 | `eb8d2172a1680c33a14c9477d0b70116d0de423744a7de3216d7bd4e5fdad3d3` |
| **15** | `control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` | **卡** | **活跃卡改动（见 §4）** | ` M` | 30,756 | 445 | `dee7ca7b8c5f0ec65e481b0b8e91e05de3a9c90ac803fe666a35554d10e0272e` |

> 上表 `mtime_ns` 全值（用于冻结后校验，取扫描当时值）：
> 1 `1790505767864652546`｜2 `1790504239061745861`｜3 `1790506122005612313`｜4 `1790506221425129045`｜5 `1790505320480660487`｜6 `1790504267770248659`｜7 `1790506138676947375`｜8 `1790504257842705058`｜9 `1790505879401609906`｜10 `1790506257646171525`｜11 `1790504241313474186`｜12 `1790503905859974230`｜13 `1790503921418022820`｜14 `1790503979526974384`｜15 `1790504279643923819`

---

## §2 三类入账建议（沿用 Perplexity 的分类）

| 类 | 范围（Perplexity 原话） | 建议 | 本清单对应项 |
|---|---|---|---|
| **甲** | 「D-1 只读守卫及其最小测试证据」—— *可申请先行入账*：已跑通、无状态写入、直接提升控制面回归可靠性 | **建议先行入账** | #1（D-1 守卫）、#12–#14（P5 代码与测试；D-1 守护的正是这批产物） |
| **乙** | 「P6/P4/P3 的时间戳证据与 findings 报告」—— *可申请入账为 immutable evidence* | **建议入账为证据**，须标 `observation`，**不得被读作生效政策** | #2（P6 仪器）、#6（P3 登记）、#8（P4 报告）、#9、#10、#11 |
| **丙** | 「A-1/A-2 契约 diff、C-1 白名单 DRAFT、§6 未生效决策矩阵」—— *暂不入账，或仅在 owner 明示 "proposal archive" 后入账* | **暂不入账**（含未裁定方案，混入基线易被误当现行规则） | #3、#4、#5、#7 |

Perplexity 附加约束（逐字保留）：

- 若 owner 选择入账，提交信息与目录语义应明确区分 `evidence/`、`proposals/`、`enforced/`；
- **不要新增一套并行 registry 作为新权威**；优先复用已有治理目录结构；
- 用**文件头** `status: PROPOSAL_ONLY | EVIDENCE_ONLY | ENFORCED` 标识语义（本清单 §1 已按此标注）。

---

## §3 分类歧义 —— 须 owner 裁定（3 处）

清单不替 owner 消歧，逐条列出：

| 项 | 歧义 | 监理意见（非决定） |
|---|---|---|
| #2 `check_task_admission_readonly.py` | 它是**代码**（可执行仪器），但被 Perplexity 归在「P6 证据」类；且 B-1 的既定方向是**把它升格为唯一 admission engine** | 若按"证据"入账，它会以旧形态冻结，与 B-1 的升格路径冲突。建议**延后**：#2 随 B-1 一起定形后入账，本轮只冻结登记。 |
| #12–#14（P5 三件） | Perplexity 的「甲」只点名 "D-1 只读守卫及其最小测试证据"，未点名 P5 的 dashboard 与测试改动 | 监理认为 P5 属同一"代码-回归"族（D-1 守护的正是它们产出的 canonical artifacts），建议随甲入账；但**这是意见，不是决定**。 |
| #6 `POLARIS_BLOCKER_REGISTER.md` | 名为 register（治理物），内容为登记证据，owner=WorkBuddy | 建议按乙入账为证据，但**须标 `observation`**，明示它不具政策效力。 |

---

## §4 第 15 项：一张**活跃卡**的改动（须 owner 单独明示）

| 路径 | 性质 | sha256 | size |
|---|---|---|---|
| `control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` | **修改**：上轮（owner 明确授权）的卡内处置登记 —— `status_history` 5→6 条 + `interim_execution_record.follow_up` | `dee7ca7b8c5f0ec65e481b0b8e91e05de3a9c90ac803fe666a35554d10e0272e` | 30,756 B |

风险提示（不变）：

- 这是**通电中的活跃卡**（`status: ready` + `execution_agent: Cursor` + `authorization.expires_at = 2026-10-04T17:17:01+0800` 未过期）。
- 它的**内容**改动经上轮明确授权；但**是否随本批入账**须 owner 单独定 —— 监理不代为决定。
- Perplexity 本轮的必备不变量（裁点④）：*"任何 admission、lifecycle 对照或未来契约落地均不得移动、改写或重新派发已有 receipt 的活跃卡。"*

---

## §5 明确排除（**外部写入者，不入账**）

| 路径 | git | 写入者 | 时间 |
|---|---|---|---|
| `tests/test_factor_discovery_no_lookahead.py` | ` M` | 外部（非 Hermes） | 2026-09-27 18:38:10 |
| `tests/test_minute_no_lookahead.py` | `??` | 外部（非 Hermes） | 2026-09-27 18:19 |

> 两文件属**数据层**，按三方职责边界（2026-09-22 主人裁定）归 **WorkBuddy**。Hermes 不将其裹入本批入账。

---

## §6 本批「第二批」：本轮按 Perplexity 立即指令新生成的 3 件

为免清单自引用混乱，另列（**同样全未提交**）：

| 路径 | 性质 | 来源 |
|---|---|---|
| `control_plane/reports/POLARIS_ENTRY_CANDIDATE_MANIFEST_20260927.md` | 本清单（自引用，不作哈希登记） | 立即指令 ② |
| `control_plane/reports/POLARIS_FINDINGS_STABLE_MAPPING_20260927.md` | 29 findings 稳定映射校验 | 立即指令 ③ |
| `control_plane/registry/POLARIS-B1-UNIFIED-ADMISSION-GATE-PROPOSAL-V1_DRAFT.md` | B-1 任务卡提案 + 测试矩阵（`PROPOSAL_ONLY`） | 立即指令 ① |

---

## §7 冻结声明

1. 本清单登记 15 件候选 + 3 件本批新增，**全部未 `git add` / 未 `commit` / 未 `push`**。
2. 本轮**未**改动：`contracts/task_lifecycle_contract.json`、任何 `tasks/` 卡（除本清单只读扫描）、任何 lane 目录、`output/`、`data/`、评分与生产调度。
3. 本轮**未**执行：A-1/A-2 应用、C-1 实现、`tasks/` 落卡、自动派发通道接通。
4. 本文件哈希**不登记**（内容随本节变化，自引用不成立）。
5. 冻结校验口径 = 上表 `sha256` + `size` + `mtime_ns` **三元组全等**；任一不等即视为冻结被打破，须重新出清单。

---

## §更正记录 B（冻结复核：1 件自漂移 · 主动披露）

- **复核时点**：2026-09-27 晚（B-1 三指令完成、向 Perplexity 汇报后）。
- **复核口径**：§7.5 三元组（`sha256` + `size` + `mtime_ns`）。
- **复核结果**：**15 件中 14 件全等（14/15）；#10 不等。**

| # | 路径 | 冻结值（本清单 §1） | 复核现状 | 判定 |
|---|---|---|---|---|
| 10 | `control_plane/reports/POLARIS_STAGED_ROLLOUT_CHECKLIST_20260927.md` | `937a8bf09d76331115ad69a1f1a07c2174fb1c0463d38f52c932930b900ec1c3` / 23,553 B / 314 行 | `d3067168f6f9a0bfd57b33ac32b06e94ebf7bb1de5176d301c08500a70fcfe4b` / 25,946 B / 349 行 | **漂移（已披露，非静默）** |

- **根因**：§9「第二批交付物（B-1 三指令 · 追加登记）」系本清单**冻结之后**按 owner 指令**只追加**写入 —— 属 §7.2 已声明的「内容随本节变化」对象。**未回写旧值掩盖**，按 §7.5 如实登记为冻结被打破一项，并以本记录留存新值。
- **未受影响**：其余 14 件（#1–#9、#11–#15）三元组全等 ⇒ 契约（在 #15 之外单列）、卡 `dee7ca7b…`、P5 代码与测试、P6 sweep 产物、以及其余全部未提交交付物**本轮均未被改动**。
- **处理建议（待 owner 裁）**：(a) 承认该漂移为「只增不改」合规变更，以上新值作为 #10 现行登记值；或 (b) 下次出清单时重扫 15 件，以新清单整体替换冻结基线。
