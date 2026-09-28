# POLARIS 分阶段落地清单（草案 · 待批）

- 起草者：`Hermes`（监理 + 闸门），依主人 `2026-09-27` 选择产出
- 起草时间：`2026-09-27T19:40+08:00`
- **状态：草案 / 待批**
  - **本清单不修改契约、不改任何卡、不落 `tasks/`、不执行任何代码改动**
  - 清单内各项**将来**可能触及契约（A-1/A-2 必然触及），故**逐项标注不可逆性**，由主人逐项放行
- 输入：Perplexity（总指挥）本轮规划 A/B/C/D + 7 项裁点；证据基线见
  `control_plane/reports/POLARIS_PHASE_CLOSURE_EVIDENCE_PACK_20260927.md`

> **表格约定**：`可逆性` ★=纯增量可回退 / ★★=需改既有文件但可用备份回退 / ★★★=改治理基础或契约，影响后续所有判定。

---

## §1 总览

| ID | 项 | 阶段 | 前置 | 可逆性 | 建议 owner | 状态 |
|---|---|---|---|---|---|---|
| **A-1** | 契约状态词汇校正（`executing` 成为唯一 canonical 活跃状态） | A | 裁点①③ | ★★★ | 契约 owner（施工：Cursor／代执行） | **待批** |
| **A-2** | `durable_status` 语义明确化 + 准入后果 | A | 裁点② | ★★★ | 同上 | **待批** |
| **A-3** | 活跃任务保护断言（有 receipt 的 `executing` 卡不可被规范化改写） | A | A-1 | ★★ | 施工方 | **待批** |
| **B-1** | findings → 稳定 reason code + `DISPATCH/HOLD/REJECT` | B | A-1/A-2 | ★★ | 施工方 | **待批** |
| **B-2** | 派发入口必须过 sweep（禁直接枚举 `tasks/ready/`） | B | B-1 | ★★ | 施工方 | **待批** |
| **B-3** | 反重放幂等键（`task_id + revision/content hash + dispatch identity`） | B | **A-1 定义 `revision` 语义** | ★★★ | 施工方 | **待批（强阻塞）** |
| **C-1** | 受控 self-recording reservation（最小状态写回） | C | 裁点⑦（单独裁） | ★★★ | 施工方 | **待批（独立议题）** |
| **D-1** | P5/P3 沉淀为常驻回归断言 | D | — | ★ | 施工方 | **✅ 已执行（2026-09-27）— 见 §2 执行结果** |
| **E-1** | （**本清单新增**）`authorization` vs `execution_authorized` 键名口径归一 | — | 裁点⑧ | ★★ | 契约 owner | **待批（本轮取证发现）** |

---

## §2 逐项明细

### A-1 契约状态词汇校正

| 维度 | 内容 |
|---|---|
| **目标** | 让契约承认磁盘上**真实在用**的活跃状态，消除「契约写 `running`、磁盘写 `executing`」的双真相源 |
| **改动面** | `control_plane/contracts/task_lifecycle_contract.json`：`canonical_statuses`、`status_bucket_mapping`、`allowed_transitions`、`normalization_rules`、`derived_scheduler_views` |
| **验收判据** | ① 契约 JSON 自洽：`canonical_statuses` ∩ `terminal_statuses` ∩ `derived_scheduler_views` 无矛盾；② **sweep 复跑**：#21/#23/#25/#29 四条 BLOCKER（`STATE_VOCAB_MISSING`）**消失或转为明确定义的 finding**；③ 3 张活跃卡的 `status_history` **零改写**（证据包 §3 的 15/9/3 条计数不变）；④ 既有 `tests/` 跑批**不新增失败**（基线：311 passed） |
| **风险** | 若同时接受 `running` 与 `executing` 都可写 ⇒ **双真相源**，比现状更糟。必须二者取一 |
| **副风险**（监理提示） | `ready` 亦不在 `canonical_statuses`；若只补 `executing` 不处置 `ready`，则 BLOCKER #29 仍在 → A-1 必须**同时给出 `ready` 的归属**（派生视图 or canonical） |
| **不可逆性** | ★★★（影响此后所有 admission / normalization 判定） |
| **前置** | 裁点①、③ |

### A-2 `durable_status` 语义明确化

| 维度 | 内容 |
|---|---|
| **目标** | 把耐久性从隐性暗示升级为**显式定义 + 来源 + 准入后果** |
| **现状（逐字）** | `inbox: false`（pre-normalization intake）｜`ready: false`（dispatchable subset of pending）｜`running/completed/failed: true` |
| **改动面** | 契约新增定义段落 + 来源字段；admission 判定接入该字段 |
| **需产出** | ① 每个取值的**定义**（可否跨重启 / 可否被规范化改写 / 是否进派发路径）；② **来源**（字段来自哪份文件、哪个函数）；③ **准入后果**（`false` ⇒ `HOLD`，reason `non_durable_task_state`） |
| **验收判据** | ① 契约含显式定义段；② admission 对该字段有**单一路径**（无第二处判断）；③ 新增断言覆盖 5 个视图键 |
| **风险** | **改的是"什么算耐久状态"的定义权** ⇒ 治理基础。定错方向会让「所有 `ready` 卡永久 HOLD」或「非耐久卡被误派发」 |
| **不可逆性** | ★★★ |
| **前置** | 裁点② |

### A-3 活跃任务保护断言

| 维度 | 内容 |
|---|---|
| **目标** | 让「有 dispatcher receipt 的 `executing` 卡不可被规范化工具改写」成为**机器可验**的断言 |
| **依据（实测）** | 3 张 `executing` 卡**均有 dispatcher receipt**，授权链 `kaka.*` 精确到分钟（证据包 §3.2 / §3.3） |
| **改动面** | `tests/`（新增断言）；必要时 `hermes_dispatcher_bridge.py` 规范化入口前置检查 |
| **验收判据** | ① 对「活跃 + 有 receipt」的卡执行规范化 ⇒ **必拒** 且给出稳定 reason code；② 对普通卡无影响；③ **以 sweep 的 18 卡现状回归**，不得误伤 |
| **风险** | 断言过宽 → 冻结正常流程；过窄 → 保护失效。边界须以 18 卡现状钉死 |
| **不可逆性** | ★★ |
| **前置** | A-1（需要 `executing` 有契约身份，否则"活跃"无法判定） |

### B-1 findings → reason code + 决策

| 维度 | 内容 |
|---|---|
| **目标** | 29 条 finding → 机器可执行决策 |
| **输入** | `control_plane/reports/POLARIS_ADMISSION_FINDINGS_DECISION_MATRIX_20260927.md`（已产出草案，severity 未升未降未豁免） |
| **改动面** | `check_task_admission_readonly.py` 输出新增稳定 `reason_code` / `decision` 字段 |
| **验收判据** | ① 对 29 条有**确定**输出；② **幂等**（同输入同输出）；③ sweep 只读性质不变（搬前后像比对法复验） |
| **风险** | 决策函数若内嵌升降级逻辑 ⇒ 违反治理。severity 必须**照抄**，决策必须**独立**表达 |
| **不可逆性** | ★★ |
| **前置** | A-1/A-2（状态语义不定，决策函数无法定） |

### B-2 派发入口必须过 sweep

| 维度 | 内容 |
|---|---|
| **目标** | 堵住「把 `tasks/ready/` 目录本身当派发授权」的路径 |
| **改动面** | `control_plane/` 内派发入口；**不改** `tasks/` 内容 |
| **验收判据** | ① 静态检查：任何派发路径**无**直接 `tasks/ready/` 枚举；② 绕过 sweep 的调用被拒并给 reason code |
| **风险** | 若例外未清干净，等于留了旁路 |
| **不可逆性** | ★★ |
| **前置** | B-1 |

### B-3 反重放幂等键 ⚠️ **本清单认定的强阻塞项**

| 维度 | 内容 |
|---|---|
| **目标** | 同一 (`task_id`, 内容, 派发身份) 不可派发两次 |
| **建议键** | `task_id + revision/content hash + dispatch identity` |
| **🔴 硬发现** | **`revision` 在全部 18 张卡上均为 `None`** ⇒ 幂等键三分量**有一个根本还不存在** |
| **由此得出的强制顺序** | **A-1 必须先定义 `revision` 语义**，B-3 才可能成立。这是「P4 与 P1 不可拆卡」从**设计主张**升级为**事实依赖**的地方 |
| **验收判据** | ① 重复派发被拒、reason code 稳定；② 首次派发不受影响；③ 键三来源可追溯（键值能定位到具体文件/字段） |
| **风险** | 若 `revision` 语义定义粗糙（如用 mtime），会出现"内容没变但 mtime 变了"导致的假重放拦截 |
| **不可逆性** | ★★★ |
| **前置** | **A-1（强）** |

### C-1 受控 self-recording reservation（**建议单独裁，不与其他项捆绑**）

| 维度 | 内容 |
|---|---|
| **目标** | 给系统一个**最小、不可转授**的写回口，让卡能自我登记状态，避免"每次都要再要一次授权" |
| **范围** | 仅同一 `task_id` 的 canonical card；字段白名单；**禁改**授权人/期限/审批级/allowed paths/execution agent/其他 task_id；须验合法迁移 + `revision` 一致 |
| **Perplexity 立场** | 建议**接受** |
| **监理意见** | 方向合理，但它是**唯一新增写能力**的项 ⇒ 与「写回白名单」治理正面相交，**不宜与 A/B 同批** |
| **验收判据** | ① 尝试改写白名单外字段 ⇒ 拒；② 尝试写其他 `task_id` ⇒ 拒；③ 尝试改授权/agent ⇒ 拒；④ 白名单内写入成功且 `revision` 递增 |
| **风险** | 若白名单过宽 ⇒ 变成事实上的扩权 |
| **不可逆性** | ★★★ |
| **前置** | 裁点⑦（单独） |

### D-1 P5/P3 沉淀为常驻回归断言

| 维度 | 内容 |
|---|---|
| **目标** | 反复跑信封测试后 canonical runtime 产物零变化；分清「控制面测试失败」与「外部数据指纹守卫失败」 |
| **现状（实测）** | P5：四产物三元全等 UNCHANGED ✅；P3：`test_ranking_snapshot.py` 2 failed（仓库根，非控制面） |
| **验收判据** | ① 断言区分两类失败并给出不同标识；② 连续 N 次跑批四产物不变；③ 失败信息能直接指出归属（控制面 / 数据层） |
| **风险** | 低。纯增量 |
| **不可逆性** | ★ |
| **前置** | 无 —— **可先行** |

**执行结果（2026-09-27 | Hermes 手工执行）**：

新增只读守卫 **`control_plane/check_canonical_artifacts_readonly.py`**（只读，不写任何文件）。

```
# 控制面批次 ×2 —— 验证「反复跑批四产物不变」
/usr/local/bin/python3 control_plane/check_canonical_artifacts_readonly.py --repeat 2
# → 320 passed ×2（22.66s / 23.01s）；四产物 sha256+mtime_ns+size 全等 UNCHANGED
# → RESULT: PASS，exit 0

# 演示归属分流（控制面 + 一个已知失败的数据守卫）
/usr/local/bin/python3 control_plane/check_canonical_artifacts_readonly.py \
    --data-guards --guard test_ranking_snapshot.py
# → 控制面 320 passed；数据守卫 2 failed, 48 passed（0.87s）
# → RESULT: PASS (control plane) — reported for other owners，exit 0
```

| 验收判据 | 结果 |
|---|---|
| ① 两类失败给不同标识 | ✅ 三码分立：`CONTROL_PLANE_REGRESSION` / `EXTERNAL_DATA_FINGERPRINT_GUARD` / `CANONICAL_ARTIFACT_MUTATION`。**数据层失败报告但不决定退码** —— 否则守卫长期常红＝没人看 |
| ② 连续 N 次跑批四产物不变 | ✅ `--repeat 2`（本轮）+ `--repeat 2`（前一次）共 4 次跑批，三元全等 |
| ③ 失败信息直接指出归属 | ✅ 每个码后附 `owner:` 行 |

**副产物**：本次执行发现证据包 §1.1 所记 `311 passed` **不可复现**（当时命令未留档）。已按**只增不改**在证据包追加「§更正记录 A」，权威值改为 **`320 passed / 0 failed`**（命令已留档）。

**未做**：未 commit；未改契约；未改任何卡；未动 `authorization` / `execution_authorized` 键名（E-1 仍待批）。

### E-1 `authorization` vs `execution_authorized` 键名口径归一（**本清单新增裁点**）

| 维度 | 内容 |
|---|---|
| **出处** | 本次取证新发现（证据包 §6.4；决策矩阵 §3.4(a)） |
| **事实** | sweep 报 WARN #22/#24/#26「活跃卡无 `authorization` 块」，但三张卡实际使用键 **`execution_authorized`**，且带 `kaka.*` 授权链 ⇒ **不是"无授权"，是键名口径差异** |
| **为何重要** | 若 A-3 / B-1 依赖 `authorization` 键判定授权有效性，则**三张真实活跃卡会被误判为未授权** ⇒ 保护断言反而把它们锁死或误放行 |
| **选项** | (a) 以 `authorization` 为唯一键，卡侧补齐；(b) 以 `execution_authorized` 为唯一键，脚本改读；(c) 双键兼容 + 明确优先级 |
| **监理意见** | 倾向 **(b) 或 (c)**，理由：卡是**授权事实的载体**，脚本是**判据消费者**——改消费者比改事实安全（改卡=碰活跃任务） |
| **不可逆性** | ★★ |
| **前置** | 需在 A-3 施工**之前**定，否则 A-3 判据建立在错的键上 |

---

## §3 七项裁点清单（+ 1 项新增）—— 逐点摊开

> 每点列出：Perplexity 建议 / **监理意见** / 影响面 / 不可逆性。**监理意见是意见，不是决定。**

| # | 裁点 | Perplexity 建议 | 监理意见 | 影响面 | 不可逆 |
|---|---|---|---|---|---|
| ① | `executing` 是否成**唯一** canonical 活跃状态，`running` 不再可写 | 是（`running` 仅历史不兼容值） | **同意**。有 3 张真实活跃卡 + dispatcher receipt 支撑；但**须同时处置 `ready`**，否则 #29 BLOCKER 残留 | 契约 + 全部 admission 判定 | ★★★ |
| ② | `durable_status=false` 的 `ready` 卡 → `awaiting_approval` / `blocked` / 保留但无 dispatchability | **保留原状态，admission 输出 `HOLD`**（reason `non_durable_task_state`） | **同意保留 + HOLD**。改状态会**触碰活跃卡本体**（`POLARIS-EXECUTION-AGENT-ENVELOPE-V1` 现为 `ready` + `Cursor` + 授权未过期），风险高于收益 | admission 输出；不动卡 | ★★★ |
| ③ | 旧 `running` 记录 → 只读兼容 or 受控迁移 | 未明确排序 | 倾向**只读兼容**。迁移收益低、且涉及改写历史卡（不可逆），除非有明确下游需求 | 历史记录 | ★★ |
| ④ | 4 条 BLOCKER 是否**一律阻断**通电，还是允许逐张签发豁免 | 一律阻断（不设自动豁免） | **同意一律阻断**，但建议**显式写明豁免程序**（owner 新 `revision` + 书面授权 + 登记），否则实际操作中会退化成"口头例外" | 派发门禁 | ★★ |
| ⑤ | 25 条 WARN 中哪些必须升 `HOLD` | 未逐条指定 | 建议**只有活跃路径上的升 HOLD**：#22/#24/#26（键名口径）+ #2/#3/#28（残留遮蔽活跃卡 id）。**归档 17 条保持 `NO_DISPATCH_PATH`**（不升不降） | 门禁粒度 | ★★ |
| ⑥ | 非耐久卡能否在 owner 单卡确认后**重入候选** | 可以，但须**书面授权 + 新 `revision`** | **同意**。前提是 `revision` 语义先定义（同 B-3 阻塞） | 重入路径 | ★★ |
| ⑦ | 是否接受 C 阶段「系统保留、不可转授的 task self-recording 通道」 | 建议接受 | **建议单独裁**，勿与 A/B 同批 —— 它是唯一新增写能力项，与写回白名单治理正面相交 | 写权限 | ★★★ |
| **⑧** | **（新增）**`authorization` vs `execution_authorized` 以哪个为唯一授权键 | 未涉及 | 倾向改**脚本消费者**而非改卡；**须在 A-3 之前定** | A-3 判据正确性 | ★★ |

### §3.1 本轮取证新增证据（**3 条，改写了其中 4 个裁点的定性**）

| # | 新证据 | 改写了哪个裁点 |
|---|---|---|
| **E-a** | `tasks/running/` 是**空目录**（仅 `.gitkeep`，0 张卡）；全 18 卡中 `status="running"` **零使用** | **③** —— 「旧 `running` 记录如何兼容」实为**空问题**（无对象可兼容/迁移）。不可逆性由 ★★ 降为 ★ |
| **E-b** | 契约 `task_lifecycle_contract.json` **L86 与 L90 两处**均写 `execution_authorized`（`write_authority` / `approval_boundary`）⇒ **键名由契约自己定义** | **⑧** —— 从「治理口径待裁」改为「**脚本消费者缺陷**」；建议归施工项（改脚本，不改卡）。**仍须主人确认此定性** |
| **E-c** | 契约 **L133** normalization rule 已明文：*"`ready` is a derived scheduler eligibility view over pending tasks"* | **②** —— 「`ready` 如何处置」的答案**契约里已存在**；建议维持非 canonical + admission `HOLD`，**不动卡本体** |

> **E-d（补充）**：`durable_status` 在全仓**没有任何代码消费者**（仅出现在契约与报告中）⇒ A-2 单独落地是**定义性文本**，其"准入后果"须等 B-1 建消费者。本清单如实标注，不制造"已生效"错觉。

---

## §4 执行顺序（含并行度）

```
[可立即做·低风险]  D-1 …………………………………… 不依赖任何裁点
                          │
[裁点①②③⑧ 必须先行] ────┤
                          ▼
        A-1 ──► A-2 ──► A-3 ─────────────┐
         │                                 │
         └──► (定义 revision 语义) ──► B-3 │
                                           ▼
                          B-1 ──► B-2 ──► [门禁成形]
                                           
[裁点⑦ 单独] ─────────────────────► C-1（不得与前批捆绑）
```

**串行硬约束**（不可并行）：

1. **A-1 → B-3**：`revision` 语义未定义前，幂等键不成立（本清单 §2 B-3 硬发现）；
2. **E-1 → A-3**：授权键未定前，保护断言的判据可能建立在错的键上；
3. **A-1 必须同时处置 `ready`**，否则 BLOCKER #29 残留。

**可并行**：D-1 与任何项；A-2 与 A-1 的草案阶段。

---

## §5 停止条件（监理自设，不对主人构成限制）

若执行过程中出现以下任一情况，**停止并输出 `awaiting_approval` / `blocked`**：

1. 会改写**活跃卡**（3 张 `executing` + `ready` 卡）的状态、lane、`execution_agent` 或授权；
2. 需越过信封（`control_plane/`、`tests/`、`docs/`）；
3. 需碰 `output/`、`/data/`、PIT 快照、`chain.jsonl`（数据层归 WorkBuddy）；
4. 需改 `.gitignore` 以隐藏漂移；
5. 出现同 `task_id` 跨 lane 冲突（如 `CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` 现居 3 个 lane）；
6. 裁点未落定而施工项依赖它。

---

## §6 待批清单 —— 逐项执行状态（更新至 2026-09-27）

| 序号 | 请求放行事项 | 状态 | 产出 |
|---|---|---|---|
| 1 | **D-1 可先行** | ✅ **已放行并完成** | `control_plane/check_canonical_artifacts_readonly.py`（214 行 / `df7c9429…`）；`--repeat 2` exit 0 / PASS；见 §2 执行结果 |
| 2 | **裁点 ① ② ③ ⑧** | 🟡 **提案已出，契约未动** | `registry/POLARIS_A1_A2_CONTRACT_DIFF_PROPOSAL_20260927.md`（13,615 B）—— 含 10 行逐处 diff + 影响面（2 消费者）+ 验收判据 + 回滚 |
| 3 | **裁点 ④ ⑤ ⑥** | 🟡 **判据已定稿，未生效** | `reports/POLARIS_ADMISSION_FINDINGS_DECISION_MATRIX_20260927.md` **§6**（新增 84 行）—— 决策函数 / `ACTIVE_HOLD_CODES` / 豁免三件齐 / 重入判据 |
| 4 | **裁点 ⑦** | 🟡 **草案已出，未实现** | `registry/POLARIS-C1-SELF-RECORDING-FIELD-WHITELIST-V1_DRAFT.md`（8,820 B）—— 白名单 8 项 / 红线 4 组 / 拒绝条件 10 条 / 不可转授 5 条 |
| 5 | **本轮交付物是否入账** | ⏳ **仍待主人一句确认** | 见 §8 清单（15 个文件）。**未擅自 `git add`/`commit`** —— 因 git 只读纪律禁 `reset`，此项不可单方面回退 |

> ⚠️ 第 5 项**未执行的原因**：本次无任何裁点落地，也没有新的明确授权；`git commit` 是唯一**不可单方面回退**的动作（纪律禁 `git reset`）。故留待主人放行，**不代替主人决定**。

---

## §7 本清单不构成的行为

- 未修改契约（`canonical_statuses` 原状）；
- 未改动任何卡的状态 / lane / agent / 授权；
- 未落任何 `tasks/` 卡；
- 未执行任何代码改动；
- 未对 29 条 finding 做升降级或豁免；
- 未替主人做任何一项裁点决定（含监理意见处，均标注为"意见"）。

---

## §8 本轮新增交付物（**全未提交** · 15 个文件）

> 生成于 `2026-09-27` 19:12–19:5x。**全部未 `git add`、未 `commit`、未 `push`。**
> ⚠️ 本文件因**自引用**（内容随本节变化）**不作哈希登记**，其余文件哈希如下。

### §8.1 建议入账范围（15 个 · 与上次授权的 `control_plane/` + `tests/` 一致）

| # | 路径 | 性质 | sha256 |
|---|---|---|---|
| 1 | `control_plane/check_canonical_artifacts_readonly.py` | 新增（D-1 守卫） | `df7c94291e15c630efb29b76fe9112e34cb8dea9bc760bd0739897141c58e9f8` |
| 2 | `control_plane/check_task_admission_readonly.py` | 新增（P6 只读 sweep） | — |
| 3 | `control_plane/registry/POLARIS_A1_A2_CONTRACT_DIFF_PROPOSAL_20260927.md` | 新增（A-1/A-2 diff 提案） | `851169f867ee640cf34e1ab0e6d7f676415ea4160cc96961352693b713c401e8` |
| 4 | `control_plane/registry/POLARIS-C1-SELF-RECORDING-FIELD-WHITELIST-V1_DRAFT.md` | 新增（C-1 白名单草案） | `576db75a7f5713e3a0e77c3096f2e1fa48ba8589e8341f71bec44ed58e9d4f82` |
| 5 | `control_plane/registry/POLARIS-LIFECYCLE-DURABILITY-AND-DISPATCH-IDEMPOTENCY-V1_DRAFT.md` | 新增（合并卡草案，**未落 `tasks/`**） | — |
| 6 | `control_plane/registry/POLARIS_BLOCKER_REGISTER.md` | 新增（P3 登记，owner=WorkBuddy） | — |
| 7 | `control_plane/reports/POLARIS_ADMISSION_FINDINGS_DECISION_MATRIX_20260927.md` | 新增 + **§6 定稿判据** | `92ac8d0e863dd8d65a8769df8aa434b1985db97dece9de325c3437e48b8eca5c`* |
| 8 | `control_plane/reports/POLARIS_CONTRACT_DISK_CARD_RECONCILIATION_20260927.md` | 新增（P4 三方对照） | — |
| 9 | `control_plane/reports/POLARIS_PHASE_CLOSURE_EVIDENCE_PACK_20260927.md` | 新增 + **§更正记录 A** | `89ba006c29f6ff0cb59acc4c1859db9c90becadb4b8795a13d7f31c62c49debc` |
| 10 | `control_plane/reports/POLARIS_STAGED_ROLLOUT_CHECKLIST_20260927.md` | 新增（**本文件**） | 自引用，略 |
| 11 | `control_plane/reports/task_admission_sweep_20260927T181721.json` | 新增（P6 sweep 产物） | — |
| 12 | `control_plane/runtime/polaris_dashboard.py` | **修改**（P5） | — |
| 13 | `tests/test_polaris_dynamic_read_model.py` | **修改**（P5） | — |
| 14 | `tests/test_polaris_artifact_publish_contract.py` | 新增（P5 回归守卫） | — |

\* 矩阵哈希为**追加 §6 之后**的值；若再编辑会变。

### §8.2 第 15 项：一张**活跃卡**的改动（须主人单独明示）

| 路径 | 性质 | sha256 |
|---|---|---|
| `control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` | **修改**（上轮授权过的卡内处置登记：`status_history` 5→6 条 + `interim_execution_record.follow_up`） | `dee7ca7b8c5f0ec65e481b0b8e91e05de3a9c90ac803fe666a35554d10e0272e` / 30,756 B |

> ⚠️ 这张是**通电中的活跃卡**（`ready` + `Cursor` + 授权未过期）。它的改动**经上轮明确授权**，但**是否随本批入账**须主人单独定 —— 监理不代为决定。

### §8.3 明确排除（**外部写入者，不入账**）

| 路径 | 写入者 | 时间 |
|---|---|---|
| `tests/test_factor_discovery_no_lookahead.py`（M） | 外部（非 Hermes） | 09-27 18:38:10 |
| `tests/test_minute_no_lookahead.py`（??） | 外部（非 Hermes） | 09-27 18:19 |

> 这两个文件属**数据层**归 WorkBuddy；Hermes 不将其裹入本批入账。

### §8.4 硬约束复核（本轮结束时）

| 对象 | 期望 | 实测 |
|---|---|---|
| `contracts/task_lifecycle_contract.json` | 未动 | ✅ `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` / 3,848 B |
| `tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` | 未被本轮改动 | ✅ `dee7ca7b…` / 30,756 B（本轮零写入） |
| 3 张 `executing` 卡 | 未被本轮改动 | ✅ 本轮零写入 |
| D-1 脚本副作用 | 不落任何文件 | ✅ `git status` 无新增条目 |
| 新落 `tasks/` 卡 | 0 | ✅ 0 |
| `git push` | 禁止 | ✅ 未执行 |

---

## §9 第二批交付物（B-1 三指令 · **追加登记** · 全未提交）

> 追加时间：`2026-09-27`（本轮）｜**只追加，不改 §1–§8 原文**。
> 来源：Perplexity 2026-09-27 立即指令 ①/②/③。

| # | 文件 | 指令 | 状态标签 | 规模 | 入账建议 |
|---|---|---|---|---|---|
| 16 | `reports/POLARIS_ENTRY_CANDIDATE_MANIFEST_20260927.md` | ② | `EVIDENCE_ONLY` | 113 行 / 9,897 B | 可入账（immutable evidence） |
| 17 | `reports/POLARIS_FINDINGS_STABLE_MAPPING_20260927.md` | ③ | `EVIDENCE_ONLY` | 159 行 / 13,992 B | 可入账（immutable evidence） |
| 18 | `registry/POLARIS-B1-UNIFIED-ADMISSION-GATE-PROPOSAL-V1_DRAFT.md` | ① | `PROPOSAL_ONLY` | 241 行 / 15,868 B | **暂不入账**（未裁定方案，易被误当现行规则） |

**§9.1 校验证据（本轮实测）**

| 项 | 结果 |
|---|---|
| 指令② 哈希自校验 | ✅ `15/15` 与冻结扫描实值全等（无外推）；三元核验 `checked 15 bad 0` |
| 指令③ 映射 | ✅ `29/29` 在**四段身份键**（`code\|lane\|task\|subject`）下唯一；未加 `subject` 时 **3 条撞键** |
| 指令① 测试矩阵 | ✅ 提案内 `T-B1-01…17` + 验收 `A1–A6`；**未创建任何测试文件** |
| 契约 / 卡 逐字节 | ✅ 契约 `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` / 3,848 B；卡 `dee7ca7b…272e` / 30,756 B —— **与冻结值全等** |
| 15 件候选哈希 | ✅ 复核 `unchanged 15/15` |
| `git` 暂存区 | ✅ 空（**未 `git add` / 未 `commit`**）；HEAD 仍 `9c8a3899479e69f5d8b45bf2b1f3cb7a663ed1a3` |
| D-1 只读守卫 | ✅ `RESULT: PASS`；canonical artifacts `UNCHANGED`（sha256 + mtime_ns + size 全等） |
| `tasks/` / lane / receipt | ✅ 零写入 |

**§9.2 ⚠️ 基线数字更正（外部写入者所致，非本轮）**

| 口径 | 旧记录 | **现测（本轮权威）** | 根因 |
|---|---|---|---|
| batch A 控制面套件（`tests/`） | `320 passed` | **`322 passed / 0 failed`** | 外部写入者于 `18:38:10` 改动 `tests/test_factor_discovery_no_lookahead.py`（该文件 `74` 项，落在 batch A 范围内，净 `+2`） |
| 全仓收集 | `818 + 2 failed` | **`841 tests collected`** | 含 `--data-guards` 范围的根目录 `test_*.py` |

> 口径以**本轮实测为准**：`322`（batch A 门）／`841`（全仓收集）。`320` 已过期，不得再引用。

---

## §10 A-1a 施工卡 DRAFT（2026-09-27 · 依赖序下一格 · 只出 DRAFT）

**§10.1 交付物**

| 项 | 值 |
|---|---|
| 路径 | `control_plane/registry/POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_DRAFT.json` |
| 性质 | `artifact_kind=TASK_CARD_DRAFT` / `status=DRAFT_PROPOSAL` / `task_mode=PROPOSAL_ONLY` |
| 体量 | 21,685 B / sha256 `aa9584515183aeff592460d72fe3f524df24b9b9cfbd2aa19fd9a5ca5ab9dfee` |
| 落位 | **`registry/`（提案层）** —— **未落 `tasks/`**、**不可被 dispatcher 派发**、**不构成执行授权** |
| `authorization` 块 | **无**（施工卡不得含 `authorization`；授权待 owner 另签，见卡内 `authorization_pending`） |
| 定位 | 依赖序 `A-1a → A-1b → B-1 → B-3` 的**第一格**；**B-1 完整实现的唯一解阻器** |

**§10.2 靶心（实测取证，非推断）**

| 事实 | 取证 |
|---|---|
| 契约 `canonical_statuses` **不含 `executing`** | 契约 `:9-15` = `pending/running/completed/awaiting_approval/failed` |
| 线上有 **3 张** `status=executing` 的活跃卡 | `tasks/executing/` 三张；均 `revision=None`、`execution_authorized=False`，各有 dispatcher receipt |
| admission sweep 的 **4 条 BLOCKER 中 3 条**直指此分叉 | `status "executing" is not in canonical_statuses` ×3；第 4 条为 `status "ready"`（取决 §10.4 R1） |
| 桥接层事实上已视 `executing` 为 canonical | `polaris_bridge_service.py:109-110` / `:118-119` 把 `running` 映为 `executing`；`:139-141` 把 `EXECUTING/RUNNING/IN_PROGRESS` 归一到 `executing` |
| 适配器**反向错位** | `polaris_executor_adapters.py:38-41` 把 `executing` 对外映成 `'running'`（与契约方向相反） |
| 准入仪器自相矛盾 | `check_task_admission_readonly.py:43-44` 注释称 non-terminal 卡须有 live authorization，`:45` 却把派生视图 `ready` 与遗留 `running` 并列 ACTIVE |
| 遗留 lane **零对象** | `tasks/running/` 仅 `.gitkeep` ⇒ 无需迁移（「零对象不建工具」成立） |
| 桥接层**无**写 running lane 的路径 | 全文件 grep 写操作对 running lane 命中 `= 0`；`:1507` 是 cancel-intent 判定，非写路径 |

**§10.3 范围与纪律**

- 13 项改动面（契约 6 / 校验器 2 / 运行时 3 / 准入仪器 1 / 新增测试 1）+ **T-A1A-01…06** 六条常驻回归 + 验收 7 条。
- **明确排除 A-1b**（revision schema / payload hash / 历史回填）；卡内 `non_goals` 逐条写死。
- **6 条停止条件**：现有 active 卡因 schema 不可读 → 停；要求改既有卡/receipt 或迁移 lane → 停；需替历史卡补 revision → 停；需接 Cursor/派发/写业务域 → 停；`ready` 归属未裁而须本卡裁定 → HOLD；契约 hash 变更未获 owner 书面确认 → 停。
- **冻结不变量**：三张活跃 executing 卡变更前后 `path + sha256 + bytes + receipt` 全等 —— `d67c930c…1ba3`(7,994 B) ／ `d1b4e310…2dc6`(5,396 B) ／ `0083628c…04f9`(4,411 B)。
- **本卡不实施**：起草全程**未改契约、未落卡、未动 `tasks/`、未接派发**。

**§10.4 待 owner 裁定 3 项**

| ID | 待裁 | Hermes 建议 |
|---|---|---|
| R1 | 现存 1 张 `status=ready` 卡是否随 A-1a 一并承认 canonical 归属？ | **乙：交 B-1**（`ready` 半属 L3a 准入判定；A-1a 裁定前一律 HOLD + 显式 `unresolved`） |
| R2 | `revision` 格式（A-1b 前置） | 采纳 Perplexity 推荐：**递增整数 + `task_payload_sha256` 并存** |
| R3 | **契约冻结被打破的书面确认** | 确认；要求回执登记新旧 hash 双值（旧 `0b873e86…b40e` / 3,848 B） |

> ⚠️ 本次追加使本清单由 `349` 行变为 `395` 行，冻结候选 **#10 哈希随之再变**（追加前值 `d3067168f6f9a0bfd57b33ac32b06e94ebf7bb1de5176d301c08500a70fcfe4b`；**本行写入后哈希再变，故不在此自引用新值** —— 按既有纪律「回执自引用禁写」，以扫描实值为准）。该自漂移**已在 `POLARIS_ENTRY_CANDIDATE_MANIFEST_20260927.md` §更正记录 B 声明**为受维护活文档，本次不重复披露、不新增并行登记。

**§10.5 owner 裁定已吸收 → 卡升 `draft_rev 2`（2026-09-27）**

owner 逐条裁定 R1/R2/R3，卡已更新（**仍在 `registry/`、仍未落 `tasks/`、契约仍未动**）：

| ID | owner 裁定（逐字要点） | 落地 |
|---|---|---|
| **R1** | 「乙：交 B-1 —— ready 半属 L3a 准入判定；A-1a 裁定前一律 HOLD + 显式 unresolved」 | A-1a **不认领** `ready` canonical 归属；契约不为 `ready` 新增条目；准入引擎对 `ready` 卡一律 `HOLD` + `admission_eligibility_reason=ready_status_unresolved_by_a1a`；**sweep 第 4 条 BLOCKER 不因 A-1a 消解**，移交 B-1。新增 **T-A1A-07** |
| **R2** | 「采纳 Perplexity 推荐：递增整数 + `task_payload_sha256` 并存」 | 格式定案，**归属 A-1b**；A-1a **不实现** revision schema、不产生 revision 值；`self_signing_forbidden = [Cursor, Hermes, Perplexity]` |
| **R3** | 「确认。A-1a 必然改写契约，`0b873e86…b40e` 将失效 —— 须 owner 书面确认后 Cursor 才可动手」 | 契约冻结打破**已获 owner 书面确认**；回执**必须**登记新旧 sha256 双值。⚠️ 该确认 **≠ 执行授权**，施工授权仍须另签 |

| 卡版本 | 体量 | sha256 |
|---|---|---|
| draft_rev 1 | 21,685 B | `aa9584515183aeff592460d72fe3f524df24b9b9cfbd2aa19fd9a5ca5ab9dfee` |
| **draft_rev 2（现行）** | **26,512 B** | **`5c09300847c46139ff26e670bc0f97cb5865bbbebeb508621675a469c1972a9f`** |

> 卡内已登记 `supersedes_draft_sha256`（指向 rev 1）与 `status_history` 追加条，可追溯；`tests_plan` 6 → **7** 条，`acceptance` 7 → **10** 条。本次追加使本清单 `395` → `412` 行进位（哈希再变，同 §10.4 footer 口径，不自引用）。

**§10.6 Perplexity 复核已回 → 卡升 `draft_rev 3`（2026-09-27）**

复核归档：`~/.hermes/cache/scratch/perplexity_handoff/PERPLEXITY_REPLY_20260927_A1A_REVIEW.md`（4,862 字符正文 + `EVIDENCE_ONLY` 文件头）

**复核裁定**：认可 draft_rev 2 主方向；**再收窄一处** + **补消费者清点** + **新增 4 条不变量与 1 条停止条件**。

| 复核要求 | 落地 |
|---|---|
| **再收窄①**：原「dispatcher or receipt writer may write executing」会把状态修改能力误授 receipt writer | 改为 **状态迁移权威**：唯一主体＝经有效任务授权与桥接验证后的**受控 dispatcher path**；**receipt writer 只能记录与已发生迁移一致的证据，不得创造/回写/重开 `executing`**；bridge/dispatcher 是执行路径、**不是 owner 授权来源** |
| **再收窄②**：`ready` HOLD 规则须限为过渡期 | 契约注释 + 测试明确标注：**A-1a 过渡期规则**，不决定 `ready` 的最终定义、不预绑 B-1 长期状态机设计 |
| **错位面补全**：以只读消费者清点代替「假定 9 处」 | 新增 `change_plan[14]`：施工**前**全仓只读清点，产出**清点表**，每命中须有四类处置之一（`changed`/`legacy-boundary-exception`/`not-a-state-reference`/`out-of-scope`），**未分类命中阻止验收** |
| **新增 4 条不变量** | **INV-1** 零写入（检查器/准入仪器跑前后 `tasks/`+`receipts/` 集合·sha256·size·mtime_ns 全等）｜**INV-2** 单调性（不得把既有 `HOLD`/`REJECT` 降为 `eligible`；只许消除「`executing` 不在 canonical」这一特定 blocker）｜**INV-3** 反向映射禁止（boundary adapter 须隔离命名 + `canonical_status=executing`/`wire_status=running` 分列）｜**INV-4** 消费者完整性 |
| **新增停止条件** | 停止条件 **7 → 9**：⑧ 清点发现**另一个写 `running` 的活跃路径** → 停报 `awaiting_approval`；⑨ 外部接口 wire compatibility 需变而消费者/协议未界定 → 停，**不得猜协议兼容策略** |
| **解阻判据明确化** | 新增 `deblocking_role`：**A-1a ＝ B-1「可读可判」解阻器**；**A-1b ＝ B-1「可安全给出 eligible/接入派发」解阻器**；含五步顺序（①A-1a 收窄+授权后实施 → ②**并行起草 A-1b DRAFT** → ③A-1a 完成后实现 B-1 只读 engine → ④A-1b 完成后才评估正向 eligible → ⑤B-3 继续冻结） |
| **文件与入账** | 新增 `file_placement_ruling`：DRAFT 继续 `PROPOSAL_ONLY` 保留，**不得与生效契约混放、不得被运行时工具读取为配置**；归档件加 `EVIDENCE_ONLY` 头；18 未跟踪文件维持**不单方面提交**、建议两笔（证据/提案包 vs 实施包）、不 reset 不 push |

| 卡版本 | 体量 | sha256 |
|---|---|---|
| draft_rev 1 | 21,685 B | `aa9584515183aeff592460d72fe3f524df24b9b9cfbd2aa19fd9a5ca5ab9dfee` |
| draft_rev 2 | 26,512 B | `5c09300847c46139ff26e670bc0f97cb5865bbbebeb508621675a469c1972a9f` |
| **draft_rev 3（现行）** | **35,732 B** | **`f59c6af53aec0c352e93dc78fd34d68804f2c361f5e64c809f3d8a98cc46dca7`** |

> rev 3：`change_plan` 13 → **14**、`tests_plan` 7 → **10**（T-A1A-08/09/10）、`acceptance` 10 → **14**、`stop_conditions` 7 → **9**、新增 `invariants` **4** 条。仍为 `DRAFT_PROPOSAL`、仍在 `registry/`、**未落 `tasks/`、未动契约、无 `authorization` 块**。

---

## §10.7 A-1b DRAFT（revision 身份语义）—— 并行起草登记（2026-09-27）

> 触发：主人裁定「**两者可以并行**」⇒ 按 Perplexity 建议顺序**第 ② 步**并行起草 A-1b DRAFT（不动契约、不落 `tasks/`、不占用授权）。
> 本段为**只增**追加；追加前本文件 436 行 / 35,197 B / `1baa3e7a93021b43de7c8c8bdc48396229b430c5e486e8da2b2b1aabd0d38f16`（**不自引用追加后值**，口径沿用 §更正记录 B）。

| 项 | 值 |
|---|---|
| 文件 | `control_plane/registry/POLARIS-A1B-REVISION-IDENTITY-SEMANTICS-V1_DRAFT.json` |
| 体量 | 22,667 B / 402 行 |
| draft_rev | **2**（rev 1 未对外发出即递增） |
| sha256 | `f727ff0c1d7a3ef10f12b9faef331ebd55b50ba6bfc0307eb365a71ba693c774` |
| 版本 | rev 1 = 22,667 B / `995407fcfbdf5a3248f35bb34ca8dbc61fad0fe7d865e8ddfb5531d6e42722d4`；**rev 2（现行）= 24,237 B / `f727ff0c1d7a3ef10f12b9faef331ebd55b50ba6bfc0307eb365a71ba693c774`** |
| status | `DRAFT_PROPOSAL` / `PROPOSAL_ONLY` / `execution_authorized=false` / **无 `authorization` 块** |
| 落位 | `registry/`（提案层）；**不在 `tasks/` 任何 lane**；不可被 dispatcher 派发；不得被运行时工具读为配置 |

**本卡定案（吸收 owner R2 + Perplexity §A-1b）**：`revision`＝单调递增整数（**非**运行次数、**非** receipt 序号）｜`task_payload_sha256` 并存｜`supersedes_revision` 血缘（与既有 `supersedes` **不互推**）｜payload 子集固定，**同一版本内状态迁移不触发重算**｜缺失＝`HOLD: revision_missing`；显式 null/非法＝`REJECT: revision_invalid`｜**不回填 · 不猜测 · 不自动构造**｜签发权威＝owner 路径，**Cursor / Hermes / Perplexity 禁自签**｜**owner 未定义签发路径前校验器不得上线**（deadlock_guard）。

**新发现冲突 4 项（1 项须 owner 裁）**

| ID | 性质 | 事实（实测） | 处置 |
|---|---|---|---|
| C-A1b-1 | 命名冲突 | `revision_note` 已存在于 **6 张**卡，语义＝范围说明，**不是** revision 号 | 保留原名原语义；schema 内显式声明二者无关；不重命名历史卡 |
| C-A1b-2 | 语义冲突 | `supersedes` 已存在于 **6 张**卡（5 字符串 + 1 显式 null），语义＝**task 级后继**，非 revision 血缘 | 保留原语义；血缘另立 `supersedes_revision`；规定不互推 |
| **C-A1b-3** | **授权完整性冲突（最硬）** | `runtime/queue_lifecycle_metadata_correction.py`（148 行 / 5,360 B / `325df1280625e6cbac1c6b3b02f104ac15813101fc26d5c9cd20e26fb985ccd9`）**会改写授权性字段**：`apply_fix()` 置 `task_mode`→`EXECUTION_AUTHORIZED`、`execution_authorized`→`True`；**已实际改写 4 张卡**（`metadata_corrections[0].tool` 4/4 指向该脚本；均在 `completed/`） | **只登记不处置**（不得自行升降级）：owner 二选一 —— 甲「收编进 revision 纪律（改写授权性字段须新 revision + 重算 payload hash + 授权绑定，且仅限非活跃、无 receipt 卡）」／乙「冻结其写授权性字段能力，改为只报告」。**裁定前不得声称 revision 语义已闭合** |
| C-A1b-4 | 范围重叠 | 同脚本第 20 行仍含 `'IN_PROGRESS': 'running'` ⇒ `running` 第**三**个映射面 | 归 A-1a `change_plan[14]` 消费者清点；本卡只登记以免漏清 |

**同一遍内追加的 2 条实测事实**：**F-12** `ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` 是**唯一**「已 `EXECUTION_AUTHORIZED` + `execution_authorized=True` 却仍在 `ready` lane」的卡 ⇒ **授权门事实与派发事实分离**，该卡无 `revision` ⇒ 在 A-1b 下必然 `HOLD: revision_missing`（**即使已授权**）＝**授权 ≠ 可派发身份**；**F-13** `execution_authorized` 全 18 卡 = **True 10 / False 8**，6 张活跃卡中 6 张里 **5 张为 False**（3 executing + 2 awaiting_approval），仅 `ready` 卡为 True ⇒ **不得据活跃度推断授权**。

**待 owner 裁定 4 项**：**R-A1b-1** C-A1b-3 甲/乙（不裁则 B-3 无法启动）｜**R-A1b-2** `authorization.expires_at`/`authorized_at` 续期是否须新 revision（immutable 表 ambiguous 项）｜**R-A1b-3** owner 签发路径本体（谁签/签在哪/如何绑定 revision/如何撤销）｜**R-A1b-4** 是否允许对历史卡做一次受控、带 receipt 的 revision migration（默认否）。

**取证（真实值，非推断）**：**18/18** 卡**顶层键 `revision` 不存在**（非 null）｜`authorization` 块**仅 2 张**（`awaiting_approval/POLARIS-ROLE-REALIGN-V1`、`ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1`）｜`control_plane/**/*.py` 提及 `revision`/`payload_sha`/`supersedes` ＝ **0 行** ⇒ **零代码消费者**，落地前后**行为不变**（与 A-2 同性质，不制造「已生效」错觉）。

**冻结复核**：contract `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` / 3,848 B（**A-1a 将改写 ⇒ A-1b 的契约改动须叠在 A-1a 之后，以其新哈希为基线**）｜task schema `e65ca98693b07c898c642cbe01fb59d4b538395f7328c5d1e0845bbdcf92bd94`｜`tasks/` 27 文件 · `receipts/` 66 文件**零改写**（集合·sha256·size·mtime_ns）｜暂存区空 · HEAD `9c8a3899479e69f5d8b45bf2f1f3cb7a663ed1a3` 未动｜D-1 `RESULT: PASS`。

**依赖序**：`A-1a → A-1b → B-1 → B-3`。**起草可并行**（本段即并行起草产物）；**实施序不可颠倒**。A-1b 落地后才评估 B-1 正向 `eligible`；**B-3 继续冻结**。

**自漂移声明**：冻结候选 #10 的漂移因**同一原因**（清单自身 §9→§10→§10.5→§10.6→§10.7 追加）继续存在；§更正记录 B 仍是该漂移的唯一解释，本次**不修改 §更正记录 B**（只增不改）。

---

## §10.8 owner 四条裁定（A-1b）—— 已入账（2026-09-27）

> 触发：主人「**按你的建议执行**」⇒ 采纳 §10.7 表格四条建议为 **owner 裁定**（裁定人＝owner/kaka）。
> 本段为**只增**追加；追加前本文件 476 行 / 40,934 B / `51619a3053405c8cec3cceffa1f84f867837cafc9903e99baeb39b21dbbcb6c9`（**不自引用追加后值**）。

| ID | owner 裁定 | 落地位置 |
|---|---|---|
| **R-A1b-1** | **乙 —— 冻结** `queue_lifecycle_metadata_correction.py` 写入授权性字段的能力，改为**只报告** | A-1b `conflicts_discovered[C-A1b-3]` handling 定案为乙；`change_plan[7]` 新增冻结改动；`stop_conditions` 加「不得由 Hermes 自行实施冻结」 |
| **R-A1b-2** | `authorization.expires_at`/`authorized_at` 变更（同一授权续期）**不生成新 revision** | 两者移入 `may_change_within_revision`，且**不在 payload 子集内**；续期仍须 owner 亲签 + 追加 `authorization_history` |
| **R-A1b-3** | **采纳** Hermes 提议的最小签发路径 | `revision_authority.only_path` 由「待 owner 定义」改写为具体规格：owner 唯一签发、载体＝卡 `authorization` 块、必填 `authorized_revision`、签名件存 `receipts/<task_id>_authorization_<revision>.md`、可撤销、派发前强制校验 `authorized_revision == revision` |
| **R-A1b-4** | **不做**历史卡 revision migration | `legacy_handling.migration` 定案为「不做」；历史卡一律 `HOLD: revision_missing`，不受理回填/补写/批量迁移 |

**起草期内自纠：C-A1b-5 循环依赖缺陷（设计缺陷，非外部事件）**

rev 2 曾把 `authorization.*` 与顶层 `task_mode`/`execution_authorized` 放进 payload 子集 ⇒ **签名授权＝改写卡＝改变 `task_payload_sha256` ⇒ 要求新 revision ⇒ 再签 ⇒ 无限循环**（自相矛盾）。rev 3 修正：**授权态字段全部移出 payload 子集**（7 项，另立 `authority_state_fields`），改用**外置签名件 + `authorized_revision` 绑定**（`authorization_binding_reference_model`）；卡上 `execution_authorized` **降为 advisory/legacy**，派发前强制 `gate_rule`（签名件存在 ∧ `authorized_revision == revision` ∧ 未过期）。

**这条修正正是选「乙：冻结」而非「甲：收编」的工程理由**：一旦强制 `gate_rule`，该工具即便把 `execution_authorized` 翻成 True，**也无法凭空生成匹配的签名件 ⇒ 翻转归于无效（inert）**。即：冻结只需停止写，绑定让**已发生的写失去效力**，且**无需改写任何历史卡**（4 张被翻转卡维持原样，在 B-1 下统一 `HOLD`）。

| 卡版本 | 体量 | sha256 |
|---|---|---|
| draft_rev 1 | 22,667 B | `995407fcfbdf5a3248f35bb34ca8dbc61fad0fe7d865e8ddfb5531d6e42722d4` |
| draft_rev 2 | 24,237 B | `f727ff0c1d7a3ef10f12b9faef331ebd55b50ba6bfc0307eb365a71ba693c774` |
| **draft_rev 3（现行）** | **30,382 B** | **`c768cbe4673eb6fceaf04e8df01c80477111ba9b0c29980f5a8f1fead5688253`** |

> rev 3：`change_plan` 6 → **8**、`stop_conditions` 7 → **9**、`conflicts_discovered` 4 → **5**、新增 `owner_rulings_incorporated` **4** 条与 `authorization_binding_reference_model`；payload 子集 29 → **22** 项（授权态 7 项移出）。仍为 `DRAFT_PROPOSAL` / `PROPOSAL_ONLY` / **未落 `tasks/`、契约未动、无 `authorization` 块**。

**待裁剩余 3 项（未在本次裁定内）**：`priority`、`risk_class`/`protected_domains`、`requested_by`/`orchestrator` 是否属身份字段（`immutable_field_table.ambiguous_pending_owner`，fail-closed 默认按「变更即为新 revision」）。

**冻结复核**：contract `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` / 3,848 B 未动｜`tasks/` 27 文件 · `receipts/` 66 文件**零改写**｜暂存区空 · HEAD `9c8a3899479e69f5d8b45bf2f1f3cb7a663ed1a3` 未动｜D-1 `RESULT: PASS`。

**自漂移声明**：冻结候选 #10 的漂移因**同一原因**（清单自身 §9→§10→…→§10.8 追加）继续存在；§更正记录 B 仍是该漂移的唯一解释，本次**不修改 §更正记录 B**（只增不改）。

---

## §10.9 owner 授权 A-1a 施工 —— 可落卡最终版 + Cursor 交接件登记（2026-09-27T20:10:43+08:00）

> 本段为**只增**追加；追加前本文件 510 行 / 45,106 B / `70c90dd1c4cf14d44a7dc7f5e30638090c1001416f90749b2f907c1f3da60dc7`（**不自引用追加后值**，遵循「回执自引用禁写」）。

### §10.9.1 owner 授权（逐字节录）

> **授权 A-1a 施工，接受契约 0b873e86…b40e 失效，交 Cursor 执行。**（owner，2026-09-27）

**授权登记件**：`control_plane/registry/POLARIS_A1A_OWNER_AUTHORIZATION_20260927.md` —— 3,241 B / 53 行 / `17adc3fefeb6a6483339eca9ff1eaa41eb7b522efc0e5de6b19ec0169bd12a9b`
- 登记人为 **Hermes（非签发人）**；未新增 / 未扩大 / 未推定任何授权内容。
- owner **未指定有效期**；Hermes **未自设**（不得推定补授权）。建议值 `2026-10-04T23:59:59+08:00`（沿用先例 7 天），**待 owner 确认**。

### §10.9.2 可落卡最终版

| 项 | 值 |
|---|---|
| 文件 | `control_plane/registry/POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_FINAL.json` |
| 体量 | 39,540 B / 520 行 |
| sha256 | `3ebad542229e0576b145420d15197f97bc70a602654ea997e597ef17f997293d` |
| `artifact_kind` / `status` / `bucket` | `TASK_CARD_FINAL` / `pending` / `pending` |
| `task_mode` / `execution_authorized` | `EXECUTION_AUTHORIZED` / `true` |
| `authorization` 块 | **已含**（DRAFT 阶段「施工卡不得含 authorization 块」随授权到达而解除） |
| 上游草案（**原文不改**） | `..._DRAFT.json` —— 35,732 B / 479 行 / `f59c6af53aec0c352e93dc78fd34d68804f2c361f5e64c809f3d8a98cc46dca7` |
| 内容规模 | 14 改动面 · T-A1A-01…10 · 14 验收 · 9 停止 · INV-1…4 |

**落位裁定**（写入卡 `landing`）：落 `control_plane/tasks/pending/`、`status=pending`——因 `ready` **不在** `canonical_statuses`（契约 `:33-36`，`durable_status:false`），落 ready lane 会**新增一条 BLOCKER 实例**。草案原注曾写 `tasks/ready/`；如 owner 指定 ready lane，须先**书面**接受该后果。落本卡自身是 `allowed_paths_denied`（`tasks/` 任何 lane）的**唯一例外**。

### §10.9.3 Cursor 交接件

`control_plane/reports/POLARIS_A1A_CURSOR_HANDOFF_20260927.md` —— 16,281 B / 162 行 / `59890b9de93bbe8fae5109b66922dc64430b353ca1a351f424e9710e071e7444`

含：施工前硬序（Step 0 复核 → Step 1 全仓只读消费者清点）、契约**逐行实测锚点表**、落卡顺序与警示、测试/验收/回执要求、INV-1…4、9 条停车条件、明确禁止、收尾回报路径。**变更面唯一权威 = 卡内 `change_plan` 原文，交接件不转述**。

### §10.9.4 契约失效（owner 已书面接受）

契约 `control_plane/contracts/task_lifecycle_contract.json` 现行 `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e` / 3,848 B / 136 行 ⇒ A-1a 落地后**必然失效**，owner 已书面接受；回执须登记**旧→新 hash 双值**。

**Hermes 实测（消除隐藏依赖）**：**无任何代码或测试把契约 sha256 写死**（`.venv` 内噪音除外）；D-1 `check_canonical_artifacts_readonly.py` 为**自基线**（跑前跑后自比对），**不会**因契约改写变红。仅 5 份**文档**记录旧 hash（属成文时点证据，无需改）。

### §10.9.5 零写入复核（本段追加前实测）

| 对象 | 值 | 状态 |
|---|---|---|
| 契约 | `0b873e86…b40e` / 3,848 B | **未动** |
| A-1a DRAFT | f59c6af53aec0c352e93dc78fd34d68804f2c361f5e64c809f3d8a98cc46dca7 | **未动** |
| A-1b DRAFT | c768cbe4673eb6fceaf04e8df01c80477111ba9b0c29980f5a8f1fead5688253 | **未动** |
| `tasks/` | 27 文件 | **未动**（**A-1a FINAL 在 `registry/`，未落 `tasks/`**） |
| `receipts/` | 66 文件 | **未动**（无 A-1a 回执 —— 施工尚未发生） |
| 暂存区 / HEAD | 空 / `9c8a389` | **未动** |

### §10.9.6 明确排除（不属本次授权）

A-1b（仍 DRAFT，未获授权）｜B-1 / B-3（继续冻结）｜历史 18 卡 revision migration（owner 已裁：不做）｜C-1 / D-2 / 合并卡 / 新角色落地｜**由 Hermes 施工任何代码**。

**Perplexity 解阻器判据（逐字）**：「**A-1a 是 B-1 的可读可判解阻器；A-1b 是 B-1 的可安全给出 eligible / 接入派发的解阻器。**」

**自漂移声明**：冻结候选 #10 的漂移因**同一原因**（清单自身 §9→§10→…→§10.9 追加）继续存在；§更正记录 B 仍是该漂移的唯一解释，本次**不修改 §更正记录 B**（只增不改）。

**A-1a FINAL 的存放纪律**：位于 `registry/`（提案层），**不得**被运行时工具读为配置、**不得**与生效契约混放；落地动作属 Cursor 施工范围。

---

## §更正记录 C（时间戳构造值 —— 自纠，2026-09-27T20:10:43+08:00）

> **性质**：**起草期缺陷**，非外部写入者所致。本段为**只增**追加，不改任何已出具交付物原文。

### C.1 缺陷事实

Hermes 在起草 A-1a / A-1b 两份草案时，部分时间戳**未取自系统时钟**（构造值，且大于当时时钟）：

| 文件 | 构造值 | 出现处 |
|---|---|---|
| A-1a DRAFT（`f59c6af53aec0c35…`） | `2026-09-27T20:40:00+08:00` ×2 | `updated_at`、`status_history[]` |
| A-1b DRAFT（`c768cbe4673eb6fc…`） | `2026-09-27T21:05:00+08:00` ×2、`2026-09-27T21:20:00+08:00`、`2026-09-27T21:40:00+08:00` | `created_at`/`updated_at`、`status_history[]` |

**发现方式**：A-1a FINAL 起草时用 `datetime.now()` 与 `date` **双源核验**（两源一致 = `2026-09-27T20:10:43+08:00`）并全件扫「> 当前时钟」的时间戳，共命中上述项。

### C.2 处置（含为何不改草案）

1. **两份 DRAFT 原文一律不改** —— 其哈希（`f59c6af53aec0c35…` / `c768cbe4673eb6fc…`）已登记于本清单 §10.6 / §10.7 / §10.8，且 A-1a DRAFT 的哈希已作为 Perplexity 复核标的。改文本会使**已登记值失效**，代价大于收益。
2. **A-1a FINAL 与授权登记件的所有时间戳改用实际时钟**（`2026-09-27T20:10:43+08:00`），并在卡内 `status_history[].at_correction` + `timestamp_correction_note` **显式披露**，保留 `at_original_draft_value` 原值以便追溯。
3. **A-1b 待其升 FINAL（或获授权）时一并更正**；在 A-1b 仍是 DRAFT 期间，其上列时间戳**一律视为无效**，不得被引用为事实。
4. **同轮内自纠**：A-1a FINAL 曾先写出一版（38,817 B / `9340ef241b5d242ba43e4bae8606e4c4c6af1e529027a70c45e1a088bc936a91`），随后即为更正时间戳而重写；该中间版**从未对外发出**，权威值 = `3ebad542229e0576b145420d15197f97bc70a602654ea997e597ef17f997293d`（39,540 B）。授权登记件同轮亦重写过一次（同理，未对外发出）。

### C.3 规则固化（纠错写规则，不堆透镜）

- **时间戳只许取自系统时钟**（`date` 与 `datetime.now()` 双源一致）；**禁止凭上下文/先例构造时间戳**。交付前须扫「> 当前时钟」的时间戳。
- 该规则与既有「回执自引用禁写」「引用哈希必须取真实全值」同属**可追溯性硬要求**族。


---

## §10.11 A-1a 施工前消费者清点 → **触发停车条件⑧/⑦，施工现场已停**

| 项 | 值 |
|---|---|
| 时钟 | 2026-09-27T20:16:41+0800（真实系统时钟） |
| 动作 | owner 授权后、Hermes 代 Cursor 执行 A-1a；先做 `change_plan[14]` 强制的**全仓只读消费者清点** |
| 清点范围 | `control_plane/**/*.py` + `tests/**/*.py`（排除 `__pycache__` / `backups`） |
| 命中 | **80 处 / 15 文件**；**已分类 80 / 未分类 0** ✅ |
| 处置分布 | `changed` 54 ｜ `out-of-scope` 7 ｜ `not-a-state-reference` 1 ｜ **`BLOCKING` 18（6 文件）** |
| 判定 | **停车条件⑧ ✅触发**（发现另一条写 `running` 的活跃路径）＋ **⑦ ✅触发**（两个互斥写入者）＋ **⑨ ⚠️疑触发**（`queue/` 门道词汇＝on-disk 结构，兼容策略未界定） |
| 结果 | **`awaiting_approval`**；**未写契约、未改代码、未动 `tasks/` 与 `receipts/`** |
| 交付物 | `control_plane/reports/POLARIS_A1A_CONSUMER_INVENTORY_20260927.md`（20,607 B / 185 行 / `0895e3ab158cd5466c70748cc41841433f74e86325b691ef1cd9bf0a75f4881d`）<br>`control_plane/reports/POLARIS_A1A_HALT_NOTICE_20260927.md`（5,453 B / 66 行 / `4d6fa75f7f993aba7f1b94ef6e58528a85b38e553e5b36bdb28089e22e6ad242`） |

### 核心发现（新·未在 change_plan 覆盖面内）

1. **`control_plane/task_dispatcher.py`** —— 活跃写入者：`:649` 把卡 `shutil.move` 进 `tasks/running/`，`:652-657` `sync_card_status(..., STATUS_RUNNING, "claimed by the control-plane dispatcher", AUTHORITY_DISPATCH)`；且 `:56-62` `CANONICAL_STATUSES` **正是契约 `canonical_statuses` 的来源**。
2. **`control_plane/hermes_dispatcher_bridge.py`** —— `:717` 声明 `dispatch_entrypoint = task_dispatcher.dispatch_card`，`:1168` 实际调用 ⇒ **#1 是活路**；`:156` 另有 `queue/` 门道词汇含 `running`。
3. **`control_plane/runtime/polaris_queue_runner.py`** —— **第二个派发者**：`:85` `move(card, path, 'executing', 'eligible A/B task locked and dispatched')`。与 #1 互斥 ⇒ 违 Perplexity 收窄①「唯一受控 dispatcher path」。
4. **归一化互相矛盾**：`queue_lifecycle_inventory.py:18` 与 `queue_lifecycle_metadata_correction.py:20` 均 `'IN_PROGRESS': 'running'`，而 `polaris_bridge_service.py:141` `'IN_PROGRESS': 'executing'`。

### 为何必须停

A-1a 前提＝「`running` 已无活跃写入者，可降 legacy 只读」。**#1 直接反证该前提**。若按现卡施工，契约将把 `running` 声明为 legacy 只读、而活跃派发者仍在写它 —— **以新的失真契约替换旧的失真契约**，正是本卡要根治的缺陷。执行者无权自行扩卡（属 **L3b 派发层**，现冻结）。

### 待 owner 裁定（甲/乙/丙）

- **甲 扩卡**：纳入 #1/#2/#3 与归一化矛盾 → 触 L3b（冻结），须先解冻或另开卡。
- **乙 收窄**：A-1a 限桥接层 + 三项遗留冲突显式登记 `unresolved`（须承认契约与代码不一致继续存在）。
- **丙 先另开最小卡**裁定「唯一受控 dispatcher path」归属，A-1a 待其结论。
- **助手建议：丙 → 乙**（不主张甲在未解冻 L3b 时动手）。

> 本清单**只增不改**：本节为追加，未改动 §1–§10.10 任何字节。


---

## §10.12 A-1a 停车处置 + A-1c 前置确立（Perplexity 裁定已入）

- **登记时钟（真实系统时钟）**：2026-09-27T20:24:34+0800
- **登记人**：Hermes（执行/监理；owner 2026-09-27「说了cursor要到10/2 才可用，这之前你可以代为执行」⇒ 代 Cursor，限已授权范围）
- **性质**：只增不改追加。**契约未动、`control_plane/**` 代码未动、`tasks/` 与 `receipts/` 零写入。**

### 10.12.1 A-1a 施工状态 = STOPPED（awaiting_approval）

A-1a 施工前消费者清点（`change_plan[14]`）命中 **80 处 / 15 文件**（处置：`changed` 54 ｜ `out-of-scope` 7 ｜ `not-a-state-reference` 1 ｜ **`BLOCKING` 18（6 文件）**；未分类 0）。
**停车条件判定**：⑧ ✅触发 ｜ ⑦ ✅触发 ｜ ⑨ ⚠️疑触发。

- `reports/POLARIS_A1A_CONSUMER_INVENTORY_20260927.md` — 20,607 B / 185 行 / `0895e3ab…881d`
- `reports/POLARIS_A1A_HALT_NOTICE_20260927.md` — 5,453 B / 66 行 / `4d6fa75f…f242`

**决定性证据**：`task_dispatcher.py:646-657` 为活跃写 `running` 路径（`# (3) claim the card: pending -> running (dispatcher is the only writer here)` + `shutil.move` 进 `tasks/running/` + `status="running"`），且 `hermes_dispatcher_bridge.py:717` 声明其 `dispatch_entrypoint = task_dispatcher.dispatch_card`、`:1168` 实际调用；同时 `polaris_queue_runner.py:85` 写 `executing` ⇒ **两条互斥的活跃状态写入者**。二者均**不在 A-1a `change_plan` 覆盖面内**。归一化目标亦互相矛盾：`queue_lifecycle_inventory.py:18` / `queue_lifecycle_metadata_correction.py:20` → `running`，而 `polaris_bridge_service.py:139-141` → `executing`。

### 10.12.2 Perplexity 裁定（总指挥 · PROPOSAL_ONLY）已归档

`perplexity_handoff/PERPLEXITY_REPLY_20260927_A1C_DISPATCHER_PATH.md` — 9,020 B / `376f7e4e…`（含 `EVIDENCE_ONLY` 头；非 owner 授权、非可执行指令）

| 裁点 | 裁定 |
|---|---|
| D1 / D2 / D3 | **D2**（目标架构裁定，**非施工授权**）：以 `polaris_queue_runner` / `executing` 为目标 canonical path |
| D1 | 不选——会改写既有 `executing` 事实与 dispatcher receipt 的证据关联 |
| D3 | 不做——两条旧 path 未隔离前新建第三条＝第三个事实源，不得称「唯一」 |
| **A-1a 与 A-1c 顺序** | **A-1c 先行，成为 A-1a 的真实前置。**不同意「先乙收窄落地 A-1a」 |
| L3b | 不整体解冻；仅可由 owner 签发**最小·受限·停写优先**的 A-1c 授权卡 |
| queue 词汇 | 暂定为 on-disk **wire contract / compatibility boundary**；语义拆 `canonical_status` + `transport_lane`（**仅设计方向**） |
| 三张 `executing` 卡 | **当前不允许迁移**；将来若走 D1 须另立带完整迁移计划的授权卡 |

### 10.12.3 助手自纠：原建议「先乙收窄 + 另卡只读冻结」的前半句被否证

助手原建议为「丙 → 乙」（先裁归属，再以乙收窄落地 A-1a + 另卡只读冻结 `dispatch_card`）。
Perplexity 否证前半句：先让 A-1a 改契约并把 `task_dispatcher` 只登记 `unresolved`，会造出**「L1 契约宣布 `running` legacy readonly、而写 `running` 的活路仍可达」**的中间态——**正是停条件⑦⑧本身**，并使 A-1a 自身的消费者一致性验收失真。**「显式登记 unresolved」适合证据/风险台账，不足以作为 canonicalization 的实现前提。** 后半句（另卡停写）获同意。
⇒ **修正后的计划**：**A-1c → A-1a → A-1b → B-1**。

### 10.12.4 A-1c 最小卡（rev 2）已出，等待 owner 书面授权

`registry/POLARIS-A1C-DISPATCHER-PATH-AUTHORITY-V1_DRAFT.json` — **12,507 B / 251 行 / `d7937279…`**（`DRAFT_PROPOSAL` / `PROPOSAL_ONLY` / `authorization: null`）

- **验收四目标**：writer inventory ｜ target authority(D2) ｜ legacy-path isolation ｜ normalization convergence
- **不变量 INV-1…5**：单 writer ｜ 不改事实 ｜ 旧路不写 ｜ 零派发 ｜ 兼容隔离
- **停止条件 5 条**（含「发现除 E1/E3 外的第三个可达 task-state writer」）
- **`authorization_required`**：申请范围＝**只许停写封锁 + 可证伪测试**；**明列禁止**派发新任务 / 接通 Cursor / 改卡为 `executing` / 重派迁移既有卡 / 扩大到交易·持仓·评分·生产调度·发布策略·数据层
- 停写仍是对**运行时行为**的改动，**不得当作普通审计**；若须改 `task_dispatcher.py` 或 bridge 路由配置，**须 owner 对本卡明确书面授权**

### 10.12.5 待 owner 裁定（A-1c 授权卡）

1. 是否签发 **D2** 为目标架构裁定？
2. 是否签发 A-1c 的**最小·受限·停写优先**授权（范围见 `authorization_required`）？
3. 若同意，执行人为 **Hermes（代 Cursor，至 2026-10-02）** 还是等 Cursor？

---

（本 §10.12 为只增不改追加；上文 §10.1–§10.11 与 §更正记录 A/B/C 未改。）

---

## §10.13 A-1c 施工完成登记（2026-09-27 · Hermes 代执行）

### 10.13.1 授权

- **owner 逐字**：「授权 A-1c 施工，按你卡内 authorization_required 范围，交 Hermes 代执行（至 10/2）」
- **真实到达时刻**：`2026-09-27T20:26:21+08:00`，取证自运行时日志 `~/.hermes/logs/agent.log:10343`（**非自设值**）
- **执行人**：Hermes（owner 另逐字：「说了cursor要到10/2 才可用，这之前你可以代为执行」）；`execution_agent` 由 Cursor 改 Hermes，依 task schema `permitted_execution_agents` = Hermes 或 Cursor，**契约合法**
- **有效期**：原文「（至 10/2）」按其字面限定**代执行窗口**；Hermes **同时读作本授权有效期上界**（最保守读法）⇒ 待 owner 确认（见 10.13.7）
- **范围**：**仅限** `authorization_required.allowed` 三项；不含 A-1b / B-1 / B-3 / C-1 / D-2，不含 E4/E5/E6 归一化收敛，不含 A-1b `change_plan[7]` 冻结动作实施
- **先记录后施工**：授权于 20:26:21 到达，施工自 20:31:10 起落盘 ⇒ 未先施工后补记

### 10.13.2 施工面（6 处，均在授权写域内）

| # | 文件 | 动作 | diff | 结果 sha256 | 大小/行 |
|---|------|------|------|-------------|---------|
| 1 | `control_plane/task_dispatcher.py` | `LaneDecision`(frozen dataclass) + `decide_running_lane()` fail-closed gate，置于 `dispatch_card()` 写 `running` **之前**；docstring 第 7 条 | +157/−0 | `5b0cec7a152f32c10524047f2428c2d3c163e538b18446fb04625f15f5176aeb` | 31,930 B / 932 行 |
| 2 | `control_plane/policies/polaris_dispatch_lane_policy_v0.json` | **新建**生产政策件（D2 声明） | new | `dd283e087234025d8eb747074c1bf656b3a3e429f2d497b74fb0a5f2c0b2135d` | 3,476 B / 48 行 |
| 3 | `tests/test_control_plane_legacy_running_lane_isolation.py` | **新建**可证伪隔离测试（17 项，absence-of-effect 式） | new | `eabf1526663998c0f529f41090930e9ce9fae4586f170989aedb0e6e8c181697` | 16,106 B / 375 行 |
| 4 | `tests/test_hermes_dispatcher_bridge.py` | ＋`test_bridge_route_cannot_write_the_legacy_running_lane` ＋ `blocked_sandbox` fixture（用出厂政策）；余者加显式兼容授权声明 | +82/−1 | `5fc7b2b06188ad3b3dd763e905d0acc00c951aa00460720feffe77f8f01cd09d` | 50,083 B / 1,132 行 |
| 5 | `tests/test_control_plane_state_machine.py` | 加显式兼容授权声明（**不为 gate 开例外**） | +29/−0 | `1f6724689a72a58b7d505e68b0933ba96b340da37662ec203cc53a046b0c4ab4` | 23,120 B / 581 行 |
| 6 | `tests/test_polaris_hermes_perplexity_bridge_e2e.py` | 加显式兼容授权声明 | +26/−0 | `9c2e4c8033d222719f9a1cb92e6602abb9da8bc8fbc3ac33673cda0ed3820f85` | 42,007 B / 965 行 |

**gate 语义**：fail-closed；政策件缺失／不可读／不可解析／无 `lanes.running` 项／`decision` 非许可值／`permitted` 而缺 `authorized_by`·`authorized_at` ⇒ 一律拒绝写 `running`。**保留** step (1)/(2) 的 fail-safe 归档语义。**一处 gate 同封两条生产入口**：bridge `:1168`、CLI `main()`→`dispatch_pending`（`:765`/`:759`）。拒绝输出：`status=blocked` / `status_authority=dispatcher.running_lane_gate` / 卡仍 `pending` / CLI exit 4。

### 10.13.3 验证（实测全值）

- **全仓**：`360 passed / 0 failed`（两次实测 24.21s、25.31s）；基线 341 ⇒ **+19**
- **受影响四面**：state_machine **36** ｜ bridge **78** ｜ e2e **41** ｜ 新隔离测试 **17 collected / 17 passed** ⇒ **172 passed / 0 failed**
- **真实 bridge 路线封锁证据**：exit 4 / `status=blocked` / 卡仍 `pending`（仍在 `tasks/pending/`）/ `tasks/running/` 为空 / 无 dispatcher receipt 与 log / 无 agent receipt / agent 未被调用
- **+19 归因**：本卡新增 18（隔离 17 ＋ bridge 封锁路径 1）；余 1 项来自本卡之外的工作树改动（`tests/test_factor_discovery_no_lookahead.py` +924/−6、未跟踪 `tests/test_minute_no_lookahead.py`），已核 `git diff --numstat`

### 10.13.4 不变量与停止条件

- **INV-1** 单 writer：writer 身份 4 个（E1 `task_dispatcher` 写 `running`｜E2 bridge staging｜E3 `polaris_queue_runner` 写 `executing`｜E5 `queue_lifecycle_metadata_correction`），**全部已在 E 列表内，无新增身份** ⇒ 收敛本身属 A-1a
- **INV-2** 不改事实：`tasks/` 27 文件（18 卡）、`receipts/` 66 文件与基线同；`tasks/executing/` 3 卡未动；契约 `0b873e86…b40e` / 3,848 B **未动**
- **INV-3** 旧路不写：✅ 已实现 + 已证伪测试（新隔离测试 17 项 ＋ bridge 封锁路径实测）
- **INV-4** 零派发：✅ 全部测试在 tmp-root sandbox、fake agent 驱动；未接 Cursor、未接路由
- **INV-5** 兼容隔离：✅ 部分（`running` 仅作 legacy 表达，不可进内部 canonical 迁移）；余项＝E4/E5/E6 归一化互斥未收敛
- **停止条件 5 条逐条评估 ⇒ 全部未触发**（writer 身份无新增／隔离不需触卡·回执·业务域／queue lane 已清点／D2 无冲突／生产 `tasks/pending/` 零可派发卡、`tasks/running/` 仅 `.gitkeep` ⇒ gate 可证伪地惰性，无在途任务受影响）

### 10.13.5 acceptance 对表

| # | 目标 | 状态 |
|---|------|------|
| 1 | writer inventory | **satisfied** — `POLARIS_A1C_WRITER_INVENTORY_20260927.md`（12,760 B / 102 行 / `b54756ddfbc37b41464bff95ed2b2e413292b48d857b7b09c09dd3c0ed97cc48`） |
| 2 | target authority（D2 声明） | **satisfied_as_declaration** — 政策件 `canonical_lane=executing` / `canonical_writer=polaris_queue_runner.py`；**声明≠派发启用**，L3b 仍冻结、三张活跃卡不许迁移 |
| 3 | legacy path isolation | **satisfied** |
| 4 | normalization convergence | **NOT_STARTED_OUT_OF_SCOPE** — 须改写 E4/E5/E6 归一化语义（E4/E5 `'IN_PROGRESS'→'running'` vs E6 `'IN_PROGRESS'→'executing'`），**不在** owner 批准三项之内，且 E5 涉 C-A1b-3 未授权改写面 ⇒ **按不扩权原则主动停手** |

### 10.13.6 交付物

| 件 | 路径 | 大小/行 | sha256 |
|---|------|---------|--------|
| FINAL 卡 | `control_plane/registry/POLARIS-A1C-DISPATCHER-PATH-AUTHORITY-V1_FINAL.json` | 25,806 B / 425 行 | `67cbba6c024946c2732bbeba97a9e5c930274fb6ecfcf5ed9778fb5da0f4fd2e` |
| writer inventory | `control_plane/reports/POLARIS_A1C_WRITER_INVENTORY_20260927.md` | 12,760 B / 102 行 | `b54756dd…cc48` |
| DRAFT（未改） | `control_plane/registry/POLARIS-A1C-DISPATCHER-PATH-AUTHORITY-V1_DRAFT.json` | 12,507 B / 251 行 | `d7937279968a74d69dd4fb78d2119941a136866675c6518b2f7bf0a93de017aa` |

**FINAL 卡未落 `tasks/`**（在 `registry/`）；`allowed_paths` 不含 `control_plane/tasks/`、不含 `registry/`、不含 `reports/` ⇒ 落位待裁。
**DRAFT 行号更正**：DRAFT `evidence[E1].lines` 记的是 pre-A-1c 行号（`:646-657`）；施工后实测写点位移至 `:806`（`shutil.move` 进 `tasks/running/`）与 `:809`（`sync_card_status(..., STATUS_RUNNING, ...)`）。按只增不改原则 **DRAFT 未回改**。

### 10.13.7 待 owner 裁定（本轮新增 5 项）

1. **A1C-OPEN-1**：是否签发「归一化收敛」最小授权（写域 `queue_lifecycle_inventory.py` / `queue_lifecycle_metadata_correction.py` / `polaris_bridge_service.py`）？
2. **A1C-OPEN-2**：E5 `queue_lifecycle_metadata_correction.py` 无 owner 授权即改写授权性字段（`task_mode`→`EXECUTION_AUTHORIZED`、`execution_authorized`→`True`），历史已实写 4 卡（均在 `completed/`）——A-1b R-A1b-1「乙」冻结动作仍**未获授权**
3. **A1C-OPEN-3**：`revision=null` 与有效期读法（Hermes 读作 `2026-10-02`，源自原文「至 10/2」）
4. **A1C-OPEN-4**：落位 lane（`tasks/pending/` 还是 `tasks/ready/`——后者须书面接受 +1 BLOCKER）
5. **A1C-OPEN-5**：`control_plane/backups/` 内有 2 份未加 gate 的 `hermes_dispatcher_bridge.py` pre-image；但 gate 所在的 `task_dispatcher.py` **无任何备份副本** ⇒ 仅恢复 bridge 副本不能解封（风险判低）；是否处置待裁

### 10.13.8 顺序影响

**A-1c 已完成 ⇒ A-1a 的真实前置已满足**（`running` 已无可达写入路径，可证伪）。依赖序现为：**A-1c ✅ → A-1a → A-1b → B-1**。A-1a 施工仍**未启动**、契约未动、三张 `executing` 卡未迁移。

---

（本 §10.13 为只增不改追加；上文 §10.1–§10.12 与 §更正记录 A/B/C 未改一字。）

---

## §10.14 A-1c 回报 Perplexity 与总指挥复核裁定（2026-09-27）

### 10.14.1 投递与取回（实测）

| 件 | 路径 | 大小/行 | sha256 |
|---|------|---------|--------|
| 回报件（Hermes→Perplexity） | `~/.hermes/cache/scratch/perplexity_handoff/HERMES_A1C_COMPLETION_REPORT_20260927.md` | 10,215 B | `172499e4fbe0046ac7df4ee8258fcf100e08ef314b6c69dfaa17ca351ba7d43d` |
| 回复件（Perplexity→Hermes） | `~/.hermes/cache/scratch/perplexity_handoff/PERPLEXITY_REPLY_20260927_A1C_REVIEW_AND_NEXT_STAGE.md` | 7,773 B / 106 行 | `0d10790eda53586b9d37187f9e327ef595e7f5ef7b7081a7c60a8660e57426f7` |

- **投递**：Perplexity 窗口 pid=49909 / wid=3571；composer 校验 `value_len=7079`，HEAD/TAIL 与回报件逐字一致
- **发送铁证**：发送后 composer 清空（`value_len=0`）＋ `player-stop-filled` 在场；取回用「复制」按钮（`clipboard_read` 4,291 字符）
- **真实时钟**：投递 `2026-09-27T20:44+08:00`；取回 `2026-09-27T20:46:43+08:00`（生成中轮询 110s）

### 10.14.2 总指挥复核裁定（逐条）

**A-1c 复核 ⇒ 通过。** 逐条认可：gate 置于写 `tasks/running/` 与 `status=running` 之前且六类故障全拒绝｜bridge 与 CLI 两入口同受一 gate（优于只封一个调用点）｜真实 bridge 负向证据证明是**停写隔离而非模拟遮蔽**｜三张 `executing` 卡·任务与 receipt 集合·契约文件均未改写（合 INV-2/INV-4）｜**对归一化互斥点主动停手是正确的**（不能因「看起来只改三处」而顺手施工）。

**措辞严格化（须采纳）**：A-1c 证明的是「旧 `running` 写路径**在当前受 gate 覆盖的入口上**被隔离」，**不是**「仓库内永远不存在其它未来可达 writer」。⇒ 后续应把「所有 runtime 可达 writer 已进入 inventory 且非目标 writer 均 fail-closed」作为**持续回归不变量**，而非一次性永久结论。

**关键边界（明示）**：A-1c 完成 **解除 A-1a 的「存在可达 running writer」前置阻塞**，但 **A-1c 完成、owner 先前接受契约哈希将变化，都不自动构成 A-1a 的执行授权**。Perplexity **不能签发执行授权**（`PROPOSAL_ONLY`）。

### 10.14.3 下一阶段排序（总指挥建议）

1. **A-1a：可进入授权申请，不直接开工。** 建议 owner 签发**独立、最小**施工授权，范围**仅**覆盖契约·已清点状态消费者/校验器·内部 adapter 语义及对应测试；**不含**任务卡、receipt、lane 迁移、真实 routing、Cursor 接通、业务域。授权卡内应明确：`executing` 唯一 active·canonical·可写内部状态｜`running` 为 legacy readonly 检测/兼容输入，禁止作为内部状态写入·迁移目标·active 集成员｜`tasks/running/` 仅允许 `.gitkeep`，JSON 卡触发报告或拒绝、不自动迁移｜三张既有 `executing` 卡及 receipt 引用·hash·路径·字节数前后不变｜对 `ready` 只实施过渡 HOLD（`ready_status_unresolved_by_a1a`）、不定义长期归属｜所有 checker 与 admission 仪器零写入，`tasks/`·`receipts/` 集合·sha256·size·`mtime_ns` 必须不变。
   **A-1a 验收条件 7 条**：契约不再把 `running` 作可写 canonical 且明确 `executing` 唯一性｜新建/迁移到 `running` 的 fixture 均失败或产 legacy readonly 诊断｜`running/*.json` fixture 不被静默接受｜活跃卡冻结证明通过｜全量消费者清点无未处置命中｜**A-1c 的 legacy writer gate 测试继续全部通过**｜默认测试不改写 canonical runtime 工件。
2. **归一化收敛（acceptance #4）：应与 A-1a 合并授权**，作为 A-1a 的**明确受限子范围**，不另发微型授权。三文件：`queue_lifecycle_inventory.py` / `queue_lifecycle_metadata_correction.py` / `polaris_bridge_service.py`。目标限：内部语义将 `IN_PROGRESS`·`RUNNING` 等历史输入归一为 `executing`；确需外部/on-disk wire 兼容的 `running` 表达**仅允许存在于显式命名的 boundary adapter 内**。**护栏 5 条**：不得借归一化改任务卡·历史 receipt·目录 lane｜不得自动修复已完成卡｜不得将内部 `executing` 无条件反向映射为 `running`｜必须接收 legacy `running` 的消费者须显式标 `legacy-wire-exception` 并有测试证明不污染内部 canonical model｜外部协议消费者或 wire 兼容需求无法确认时**停并报 `awaiting_approval`**。**这不等于 L3b 全面解冻。**
3. **E5：不签发自动冻结动作。** `queue_lifecycle_metadata_correction.py` 已对 4 张 completed 卡产生历史写入 ⇒ 可能是独立「历史修复/元数据矫正」能力面，即便目标只是停写仍可能影响已完成卡或证据关联。**正确下一步＝先做只读 E5 影响评估**：列 4 张 completed 卡的 task_id·当前 hash·receipt 关联·历史变更类型·调用来源；证其当前可达性·运行频率·触发入口·是否可能再写；判定其写 task state / 仅写 metadata / 是否移动 lane；明确它与 A-1a internal normalization 的区别。证据形成后 owner 才判断是否另设「E5 legacy metadata writer isolation」卡。**任何冻结/禁用/修改该脚本须 owner 单独书面授权。**
4. **A-1c 卡落位：不推荐放入 `tasks/pending/` 或 `tasks/ready/`。** 理由：已是完成的施工事实，且 `allowed_paths` 不含 `control_plane/tasks/`；强落 lane 会造出与自身 scope 不一致、可能被 admission 误判的卡。推荐：FINAL 卡保持 `control_plane/registry/`，并标 `artifact_kind: EVIDENCE_ONLY` / `execution_status: completed_outside_task_lane` / `authority: owner-authorized execution evidence`；证据/报告继续置 `control_plane/reports/`；若控制面规定「所有已实施工作必须有 `tasks/completed/` 权威卡」，须由 owner 另签**仅登记既成事实**的 task-recording 授权，**不可用现有 A-1c scope 反向补写**。
5. **Backups：现在不处置。** 风险低（pre-image 是 bridge 副本、gate 位于 `task_dispatcher.py`，恢复 bridge 不能解 gate）；删除/迁移/重写会永久改变历史取证面。只做**只读登记**：记路径·hash·是否含旧 `running` 路由，标 `legacy_pre_gate_artifact`；保留期限·访问边界·脱敏/清理留待未来 baseline/retention 政策任务。**任何删除·迁移·内容覆盖·Git 入账策略须 owner 授权。**

**建议任务序列（总指挥）**：① 申请并签发 **A-1a 最小施工卡**（含归一化子范围）→ 完成后再声明内部 `executing` canonical；② **只读 E5 影响评估提案/证据包**，不冻结、不改历史卡；③ 起草 **A-1b revision 语义卡**（限新卡规则·payload hash·immutable field 表·历史缺 revision 的 HOLD；不回填 18 卡）；④ A-1a 完成后实施 **B-1 只读 decision engine 与测试**；A-1b 完成前**不开放 `eligible`→routing/dispatch 正向路径**。

### 10.14.4 本轮未采纳/未执行（避免隐性扩权）

- **未**按 10.14.3-4 给 FINAL 卡加那三个 metadata 字段 —— 理由：会改动 §10.13 已登记的结果哈希（`67cbba6c…`），本卡按**只增不改 + 哈希链完整**优先，**该建议登记为待选项**，是否加由 owner 裁（加则须重登记哈希）
- **未**启动 A-1a 授权申请（**前置≠授权**）；**未**动契约；**未**做 E5 只读影响评估（属下一阶段，须先得 owner 指令）；**未**处置 backups；**未**把任何卡落入 `tasks/`

---

（本 §10.14 为只增不改追加；上文 §10.1–§10.13 与 §更正记录 A/B/C 未改一字。）

---

## §10.15 owner 三项裁定执行登记（2026-09-27）

> owner 逐字：**「签发 A-1a 的最小施工授权（可含 acceptance #4 三文件子范围）；E5 先做只读影响评估；A-1c FINAL 卡按总指挥建议加三行 metadata（EVIDENCE_ONLY / completed_outside_task_lane / owner-authorized）。」**
> 真实到达时刻：`~/.hermes/logs/agent.log:11583` = **2026-09-27 20:48:22**｜登记真实时钟：**2026-09-27T20:51:19+08:00**

### 10.15.1 ① A-1a 最小施工授权 —— 已签发并登记

- 授权登记件 `registry/POLARIS_A1A_OWNER_AUTHORIZATION_20260927.md` **追加 §8**（只增不改；§1–§7 未改一字）— 8,094 B / `f44a8e51efd858e8edec9bdc2ed0d262d83a9513dd72ada61a56385351fc5967`
- A-1a FINAL 卡 `registry/POLARIS-A1A-EXECUTING-CANONICALIZATION-V1_FINAL.json` **只增** `authorization.authorization_amendments[]` + `authorization_amendment_note` + `updated_at` — `c14017d4…` → `923d74c03d4b7fbfb3a6b9371970048af14878259f91cc4eab9c1618fd88e0c6`（**43,545 B**）；§8.2 已登记「现行生效版本」并声明 §2 旧值（39,540 B / `3ebad542…`）不改。
- **范围**：A-1a 施工（最小，承 Perplexity §10.14.3-1 六条边界 + 验收 7 条）＋ **acceptance #4 三文件子范围**（`runtime/queue_lifecycle_inventory.py`｜`runtime/queue_lifecycle_metadata_correction.py`｜`runtime/polaris_bridge_service.py`，三者均在 `allowed_paths` 内，已实测）＋ Perplexity 五条护栏。**施工尚未开始**（登记先于施工）。

### 10.15.2 ② E5 只读影响评估 —— 已出

- 证据件 `reports/POLARIS_E5_READONLY_IMPACT_ASSESSMENT_20260927.md` — **8,837 B / 96 行 / `e2f5c087093783871b8aa6b9d04b117f16415a3d505eff20926c617767d0fa1b`**（`EVIDENCE_ONLY`）
- 方法：**未执行脚本本体，连 `--dry-run` 亦未跑**（该脚本 `:142` **每次运行必写产物件** ⇒ 执行即写入，超只读授权）；候选判定以内存复刻 `should_autofix()` 纯逻辑完成。
- 要点：唯一任务卡写点 `:82`；被写 7 字段含 **2 个授权性字段**（`task_mode='EXECUTION_AUTHORIZED'`、`execution_authorized=True`）｜历史写入 **4 卡**（`2026-09-26T13:19:43Z`），其中 **2 张原 `PROPOSAL_ONLY` 被翻成 `EXECUTION_AUTHORIZED`**｜调度器 **无**（无 cron/launchd）、未见程序化调用者 ⇒ 人工 CLI 工具｜当前 inventory 下再跑 `--apply` **候选 = 0**（能力面未失效，只是无靶）｜只改 `bucket` 字段值、**不迁移 lane**｜与 A-1a #4 属**不同面**（E5 写卡授权性字段 vs #4 改词表语义）⇒ **E5 冻结须独立授权**。
- **未做**：未冻结/禁用/修改 E5，未改 4 卡，未动 receipt/inventory，未处置 backups。

### 10.15.3 ③ A-1c FINAL 卡三行 metadata —— 已加

- `registry/POLARIS-A1C-DISPATCHER-PATH-AUTHORITY-V1_FINAL.json`：`artifact_kind` `TASK_CARD`→**`EVIDENCE_ONLY`**，新增 **`execution_status: completed_outside_task_lane`**、**`authority: owner-authorized execution evidence`**，并新增 `metadata_amendment` 记录 before/after。
- 哈希变更：`67cbba6c024946c2732bbeba97a9e5c930274fb6ecfcf5ed9778fb5da0f4fd2e`（25,806 B，§10.13 已登记）→ **`3bed441f37db394ffe15f87b103f589dc288591f32a3fae3536072731fc0bb8d`**（**27,579 B**）。**§10.13 不回改**，以本 §10.15.3 重登记；**owner 已书面知悉并接受该哈希变更**。
- 安全性复检：`artifact_kind` 在 `control_plane/`＋`tests/` 的 `.py` 中**消费者 = 0**（实测）⇒ 改值不打红任何校验器。
- 卡仍在 `control_plane/registry/`，**未落入任何 lane**；未改 `authorization` / `status` / 既有字段一字。

### 10.15.4 本轮零写入/不变式复检

契约 `task_lifecycle_contract.json` 仍 **3,848 B / `0b873e8678c73841f47ed10219e6fe0b6810e28706f46d504f716206ce5bb40e`（未动）**｜`task_dispatcher.py` `5b0cec7a…`、`polaris_dispatch_lane_policy_v0.json` `dd283e08…` **未动**｜`tasks/` 27 文件、`receipts/` 66 文件、`tasks/running/` 仅 `.gitkeep` **均与基线同**｜HEAD `9c8a3899…` **未 commit、未 push**。**未开工 A-1a 施工**、**未改任何既有卡或回执**、**未接 Cursor**、**未处置 backups**。

---

（本 §10.15 为只增不改追加；上文 §10.1–§10.14 与 §更正记录 A/B/C 未改一字。）

---

## §10.16 A-1a 授权有效期与 tests/ 冻结落地（2026-09-27）

> owner 逐字：**「A-1a 授权有效期7天，tests施工前冻结。我要睡觉了，你和 perplexity 互动进行接下来的步骤吧。」**
> 到达时刻：`~/.hermes/logs/agent.log:12090` = **2026-09-27 20:55:58**｜登记真实时钟：**2026-09-27T20:57:30+08:00**

1. **授权有效期已定**：A-1a FINAL 卡 `authorization.expires_at` `null` → **`2026-10-04T23:59:59+08:00`**（基准＝§8 签发起算 7 日）；明细见授权登记件 **§9.1**。
2. **`tests/` 施工前冻结已落地**：生效时刻 **2026-09-27T20:57:30+08:00**；基线＝**17 文件 / 405,023 B / 合并 `b013bec50d2b905fbd9179139321e8482801bf93a889fe4bab31c5246216cfe7`**；基线件 `registry/POLARIS_TESTS_FREEZE_MANIFEST_20260927.json`（`da41155b4c96bb93…`，逐文件 sha256）；**偏离即停车报 `awaiting_approval`，不得静默重取基线；解冻须 owner 裁定**。冻结前最后一次外部写入 = `tests/test_factor_discovery_no_lookahead.py` @ **20:48:47**（冻结前 7 分钟）⇒ 本冻结具实证必要性。明细见授权登记件 **§9.2**。
3. **执法边界**：冻结为施工期一致性护栏，**不改权限、不建锁、不影响只读使用**，且**不构成 A-1a 施工授权**（施工授权在 §8）。§10.15 与 §10.16 各为只增追加；**§10.13 登记的 A-1c 卡旧哈希 `67cbba6c…` 仍不回改**。

**本轮新增/更新件**：授权登记件（`643e195d2e51d655…`）｜A-1a FINAL 卡（`715be8282018a2e3…`）｜冻结基线清单（`da41155b4c96bb93…`）｜E5 只读影响评估（`e2f5c087…`）｜A-1c FINAL 卡（`3bed441f…`）。

---

（本 §10.16 为只增不改追加。）

---

## §10.17 Perplexity（总指挥）A-1a 开工裁定与边界复核（2026-09-27 夜）

> 往来件：发出 `perplexity_handoff/HERMES_A1A_AUTH_AND_TESTS_FREEZE_REPORT_20260927.md`（8,325 B / 66 行 / `d1bf0016…`）→ 取回 `perplexity_handoff/PERPLEXITY_REPLY_20260927_A1A_GO_AND_SCOPE_BOUNDARIES.md`（**6,888 B / 3856 字符 / `46c0ad0da0e8c9beaa59ef15b7a84651063403f280787924d7ce4584cb3fa81e`**）
> 投递铁证：粘贴校验 5,184 字符（HEAD/TAIL 与报告件一致）；发送铁证＝composer 清空（`value_len=0`）+ `player-stop-filled` 在场｜登记真实时钟：**2026-09-27T21:02:18+08:00**

### 10.17.1 裁定：**A-1a 现在可以开工** ✅

原话：「**建议：A-1a 现在可以开工。**」以授权、A-1c 的 fail-closed 隔离、三张活跃卡冻结、`tests/` 冻结为前提，**当前没有此前设定而尚未满足的阻塞前置**。附加硬约束：必须严守「任何冻结测试文件哈希偏离即停车」，且**不得以测试需要为由重新取基线或扩大范围**。

### 10.17.2 ⚠️ 范围更正（**约束性·优先于本清单前文**）

> 「**重要冲突**：你说 A-1a 包含「对应测试」，而 owner 又明确要求「tests 施工前冻结」。…应以最新、较具体的 owner 指令为准：**A-1a 可改 contracts/control-plane 授权文件，但不能修改 `tests/` 内任何文件。**」

⇒ **本清单及 A-1a 卡中「④对应测试」一项，解释为：只可运行既有测试 + 在非 `tests/` 处新增控制面自检**；**新增或改动任何 `tests/` 内文件均须先停车、报 `awaiting_approval`、请求 owner 明确解冻指定文件/范围**。此前「tests/ 在 allowed_paths 内」的写法**不因此撤销**（卡未改），但**执行口径以本条为准**。

### 10.17.3 最小范围（逐项确认）

1. `contracts/task_lifecycle_contract.json`：收敛内部 lifecycle 语义，使 **`executing` 成为唯一 active/canonical/writable internal status**；`running` 降为 **legacy readonly 检测输入**，不得再作内部写入目标。
2. `check_task_archive_consistency.py` ＋ `check_task_admission_readonly.py`：**只**修改其对 canonical / legacy / derived dispatch view 的解释，使其与契约一致。
3. 授权中已列的**内部 normalization 三文件**：仅将历史输入（如 `IN_PROGRESS`）的**内部归一化结果**统一为 `executing`，并隔离 legacy wire 表达。
4. 对应测试：**仅限**授权已列举且在冻结 manifest 中的文件；**按 10.17.2，实际不可修改**。
5. 只读消费者 inventory 与验收报告：可生成证据，**不得**写任务卡、receipt、lane 或 runtime canonical 产物。

### 10.17.4 三张 `executing` 卡（逐字）

「**不得迁移、不得改字段、不得补 revision、不得补 authorization、不得改路径。**A-1a 只让契约与消费者承认它们已存在的状态事实。」可另出**只读、追加式** `EVIDENCE_ONLY` 证据报告（路径/sha256/大小/receipt 引用/观察时间），**不得修改卡本体**，且该报告**不得被 runtime 或 admission 作为状态权威读取**。

### 10.17.5 #4 词表目标（逐字确认）

内部归一化**统一为 `executing`**；`IN_PROGRESS` / `RUNNING` 等 legacy 输入在内部 canonical model 归一到 `executing`；`running` 仅可作 `legacy-wire-exception` / legacy readonly input；**不允许无条件反向映射 `executing → running`**；确需输出 legacy `running` 时须局限在**明确命名的 boundary adapter**，且同时保留内部 canonical 值，**不得回写任务卡/receipt/目录 lane/active set**；如兼容策略须变更外部协议、队列目录、外部消费者或运行时路由 ⇒ **立即停止并报 `awaiting_approval`**。

### 10.17.6 E5 处置（逐字要点）

支持候选 B「**改只报告**」，但**必须另立独立授权卡**：`POLARIS-E5-METADATA-CORRECTION-REPORT-ONLY-V1`。最小目标：默认模式与显式 `--apply` 均不得改变卡授权字段/任务模式/状态/bucket/lane/receipt/目录；只输出只读候选报告（目标卡、触发规则、拟议变化、受影响字段、风险级别、对应 owner 决策要求）；未来修复须走新 revision + owner 授权 + 专门施工任务；**移除或 fail-closed 禁止**一切涉 `task_mode`/`execution_authorized`/authorization block/approval class/owner identity/`expires_at` 的写路径；**不修改已受影响的四张 completed 卡**（仅登记证据）。验收 4 条：任意合法 CLI 参数下 `tasks/`＋`receipts/` 的文件集合/sha256/size/`mtime_ns` 不变｜`--apply` 必须明确拒绝或等效只报告、退出码与报告可审计｜静态/动态测试证明无写授权性字段的代码路径｜E5 报告不被 dispatcher/admission/runtime 当授权输入。**⇒ 属施工，须 owner 单独书面授权；本轮只保留评估与提案。**

### 10.17.7 落位与入账（逐字要点）

- 继续「**两笔、本地、原子、不单方面提交、不 reset、不 push**」；**owner 睡眠期间只准备 staged manifest，不实际 `git add` / commit**（owner 未明确授权提交）。
- **第一笔「证据与授权记录包」**：B-1 `PROPOSAL_ONLY` 草案、B-1 manifest 与 findings mapping、A-1c FINAL 卡 + writer inventory、A-1a DRAFT + 授权 amendment / 有效期登记、E5 只读评估、tests freeze manifest、清单仅追加章节、（如新增）三张活跃卡的只读冻结证据报告。要求：不含运行代码/契约生效改动/测试文件改动/task·receipt 变化；每份文件含 `artifact_kind`·`status`、生成时间、适用 commit、输入证据 hash、`authority`、`enforcement_status`；`reports/` 仅 L5 证据层，`registry/` 仅 PROPOSAL_ONLY 或登记资料，**均不得被 dispatcher/admission/脚本当运行时配置读取**。
- **第二笔「A-1a 实施包」**：**仅**在 A-1a 验收完成、tests freeze 未偏离、且 **owner 明确批准提交**后，含 lifecycle contract、archive/admission checker、已授权三 normalization consumer、必要的非 tests 控制面验证/报告；**不含**任何任务卡/receipt/runtime canonical 产物/业务域文件；**测试文件不得纳入，除非 owner 书面解冻并列明具体路径与新 freeze manifest**。
- **禁止**：证据包与实施包混成一次提交｜A-1c FINAL 放进 `tasks/pending/` 或 `tasks/ready/`｜把 E5 评估当 E5 停写实施｜更新 tests freeze baseline 以容纳新变更｜因 7 天窗口临近而跨期施工（**到期即停车并报告，续期须 owner 决定**）。

---

（本 §10.17 为只增不改追加。）

### 10.18 A-1a 改动面落地与召回证据（2026-09-27 · 只增不改追加）

- **证据件**：`control_plane/reports/POLARIS_A1A_ACCEPTANCE_EVIDENCE_20260927.md` — 12460 B / 1b4206c43a9786445c5db2d86bb010d87ec93006b627b6f4bc35fec6914a8ce4
- **改动面 5 项**（`allowed_paths` 内）：契约 `21536cb0…a96575`｜archive checker `a958bd0b…`｜admission checker `d737fdf7…`｜`queue_lifecycle_inventory.py` `68fbee5d…`｜`queue_lifecycle_metadata_correction.py` `bf3a5f34…`｜新自检 `496c5754…`（`polaris_bridge_service.py` 未动）。
- **实测**：admission sweep **4 BLOCKER → 0 BLOCKER / 1 HOLD / 25 WARN**；archive 17 卡 / 0 blocker；`tests/` 368 passed；全仓 885 passed / 2 failed（`data/rec_backfill_topN.csv` 既有漂移，2026-09-26 21:24:06）；自检 INV-1…4 全绿 / exit 0。
- **`ready` 过渡处置**：`held_statuses.ready` = HOLD + 显式 `unresolved`（finding_code `admission_held_unresolved`，`durable: false`，限 A-1a 过渡期）⇒ **不静默降级、不改 B-1 边界**。
- 🔴 **停车**：`tests/` 冻结偏离 1 处（`tests/test_factor_discovery_no_lookahead.py` `e5edfd3255e2…` → `d0f80906637b…`，mtime 21:07:12，外部写入者）⇒ 按 manifest `deviation_rule` 报 **`awaiting_approval`**；**未静默重取基线**。A-1a 段后续施工、E5、commit、Cursor 接通 **全部暂停**。
- **登记**：`registry/POLARIS_A1A_OWNER_AUTHORIZATION_20260927.md` §10（只增不改）。
- **待 owner**：冻结偏离处置（接受并记录 / 令回退 / 明示重取基线）｜冻结物理方式｜E5 独立授权卡（§10.17.6）｜两笔提交（§10.17.7）｜D-2 口径。

（本 §10.18 为只增不改追加。）

### 10.19 上报状态与锁屏阻碍（2026-09-27 夜 · 只增不改追加）

- Perplexity 上报件已投递（粘贴 4,913 字符校验、composer 清空 + `player-stop-filled`，约 21:14）；4 问待裁见 §10.18 关联件。
- 回复取回受阻：`CGSSessionScreenIsLocked = True` ⇒ Perplexity 窗口 AX **0 elements**，**回复待 owner 解锁后取回**；未尝试绕过锁屏。
- 期间维持：A-1a 段暂停、E5 无动作、无 `git add`/commit、不接通 Cursor；`tests/` 冻结偏离（`d0f80906637b…`）**待 owner 裁定**，**未重取基线**。
- 登记：`registry/POLARIS_A1A_OWNER_AUTHORIZATION_20260927.md` §11。

（本 §10.19 为只增不改追加。）



## §10.20｜Perplexity 回执取回 + freeze 偏离裁定建议登记 — 2026-09-27 21:42:02 CST

- **回执已取回**：`PERPLEXITY_REPLY_20260927_A1A_STOP_AND_FREEZE_DEVIATION.md`（3,745 字符 / 7,380 B / `08a081316f84670bf8de275e2eede12a32e1441d593ae6aab51075c0a3d7be1f`，非仓库）；取回通道＝最末「复制」按钮（`element_index=255`）→ `clipboard_read`（解锁后）。
- **Perplexity 结论**：① 停车判断**正确**，A-1a 整体保持 `awaiting_approval`（外部写入者归因不改变结论）；② 冻结偏离**推荐「接受并记录、不回退、不夜间重取 baseline」**，另备两个选项；裁定前 manifest 不变、不回退、不得把新值写成基线；③ 剩余 `change_plan` 项**全部暂停**，仅允许只读复核 / 归因调查 / 备选裁定文本 / 非改文件的 staged-manifest 草案；④ E5 `REPORT_ONLY` 卡**可起草不得施工**，且优先后留文本、避免新增未跟踪文件；⑤ 提交分**三包**（证据/授权 · A-1a 实施 · 明确排除），实施包**应含**只读自检并附「默认不写盘 / 输出走 stdout 或非权威位」两条约束。
- **本轮动作**：只读 staged-commit manifest 草案 `POLARIS_STAGED_COMMIT_MANIFEST_DRAFT_20260927.md`（5,546 B / `d6188f18d7b2b9fbb6cdad1ff582c4ebf8ceda48af1f66d02040950b01cd7acf`，**非仓库**）；授权登记件 §12；本条。
- **未动作**：`git add` / commit / push、回退、重基线、E5 落盘、接通 Cursor（守 §10.17.7 + 本轮 freeze 停车）。
- **待 owner 四问**：① freeze 偏离三选项择一；② A-1a 是否维持「技术改动完成 / 整体 awaiting approval」；③ 是否批准起草并落盘 E5 `PROPOSAL_ONLY` 卡（或仅留文本）；④ freeze 裁定后是否批准**两笔**本地提交，且 A-1a 实施包含只读自检。


## §10.21 A-1a 第三波施工（n=9/n=10/n=11）＋ 校准项（2026-09-27 · 追加）
- **§10.21.1 owner 四问裁定**：① tests 冻结偏离＝**接受并记录、不回退、不重基**；② 维持 `awaiting_approval` 至剩余项处理完；③ E5 只报告卡＝**仅非仓库文本**、不落盘；④ 提交＝**等 freeze 裁定后**备两笔本地提交、**不 push**（freeze 裁定已作出，但本轮仍**未** `git add`/commit/push）。
- **§10.21.2 改动面（4 文件，`runtime/` 内、零 `tests/` 写入）**：`polaris_executor_adapters.py` `17035→17353 B`（出站反向映射 `executing→running` **消除**，`:40/:41` 改 `return 'executing'` 并加只读注释；文件内 `'running'` 字面量 **0**）｜`polaris_bridge_service.py` `70438→71121 B`（`CARD_LANES`/两映射 `running` 保留只读遗留项 + 注释；`:1507` cancel-intent 加注释；「写动词 ∧ running」**0 命中**）｜`polaris_dashboard.py` `→112281 B`、`polaris_dashboard.validation_probe.py` `104312→104645 B`（`'running': 'ACTIVE' → 'LEGACY_READONLY'`；`lane_order`/`render_badges.order` 追加 `LEGACY_READONLY`；`status_class()` 显式分支）。
- **§10.21.3 实测**：目标子集 **205 passed**；**全仓 892 passed / 2 failed**（2 失败＝`data/rec_backfill_topN.csv` 09-26 21:24 + `output/paper_ab_picks.csv` 09-23 18:05 两份冻结基线漂移，**非改动面**）；新自检 INV-1…4 **exit 0 / 0 BLOCKER / 0 WARN**；admission sweep **0 BLOCKER / 1 HOLD / 25 WARN**；archive **17 卡 0 blocker**。
- **§10.21.4 唯一剩余项**：`change_plan[12]`（n=13 新增 `tests/test_polaris_lifecycle_canonicalization.py`）**受 `tests/` 冻结令约束未施工**，待 owner 裁（授权写入该冻结面，或以 `runtime/check_lifecycle_canonicalization_readonly.py` 作等价回归载体）。
- **§10.21.5 凭证**：4 文件「后」值全值见授权登记件 §13.8；行号勘误见清点表 §校正记录 D。


## §10.22 owner 两条裁定落地 + 本地提交执行（2026-09-27 · 追加）
- **§10.22.1 n=13 处置（裁定 甲）**：`change_plan[12]` 以 `control_plane/runtime/check_lifecycle_canonicalization_readonly.py`（`21,535 B / 496c575464e0b3ed98591d8671a5b33d302a15e141cc2c2603f7a665da7ddb13`）为**等价回归载体**，标记 `waived_by_equivalent_carrier` ⇒ **A-1a `change_plan` 剩余待施工项 = 0**；`tests/` 冻结令**未被改写、也不再需要为 A-1a 解冻**。
- **§10.22.2 技术验收结论**：`technical_acceptance: satisfied_with_recorded_deviations`（偏离：① tests 冻结偏离＝外部写入者，**已裁接受并记录、不回退、不重基**；② 全仓 2 失败＝`data/`、`output/` 内 score-history 冻结基线漂移，**非改动面**）。**卡状态迁移不由我方执行**（唯一权威＝受控 dispatcher path）；本清单只登记结论。
- **§10.22.3 本地提交（裁定 甲：三包、不 push）**：
  - 包 1｜证据/授权 → `19a4ec2111273dda97edb33b050f5b40688c2cab`（25 files / +6,858 −0）
  - 包 2｜A-1a 实施 → `ac3b003d0576df70629831715380d10f31ea54bf`（9 files / +862 −22）
  - 包 3｜A-1c 实施 → **未提交**：组成含 4 个 `tests/` 文件，草案「明确排除」节要求 owner 单独表态 ⇒ 待裁后即执行。
  - 提交后：`git diff --cached` 空、自检 exit 0、工作树内容未变；`main` **无 upstream**（未 push、也无法 push）；`tasks/**`、`receipts/**`、`polaris_dashboard.py`（外部写入者在制改动）、`data/`、`output/` 均**未入任何提交**。

## §10.23 本地提交收口（2026-09-27 · 追加）
owner 追加裁定（均甲）：包 3 含 4 个 `tests/` 文件；登记补正单独一笔。
- 三包 + 补正 = **4 笔本地提交**：`19a4ec2`（包 1 证据/授权，25 files/+6,858）→ `ac3b003`（包 2 A-1a 实施，9 files/+862−22）→ `9e56a7a`（登记补正，2 files/+31）→ `5dc09de`（**包 3 A-1c 实施，6 files/+715−1**）。
- 全程 **未 push**（`main` 无 upstream）；未 reset/rebase/clean/checkout；`git add` 逐条显式路径。
- **未入任何提交**：`polaris_dashboard.py`（外部写入者在制改动）、`control_plane/tasks/**`（信封卡 ` M` 保持基线）、`control_plane/receipts/**`、`data/**`、`output/**`、以及 `tests/test_factor_discovery_no_lookahead.py`（tests 冻结偏离项）。
- **本段为提交后续写，当前未提交**（与授权登记件 §16 同批），待 owner 决定。

## §10.24 登记尾独立提交（第 5 笔 · 2026-09-28 · 按 PPX 回执 4甲）
PPX v3 回执「4甲」＝登记尾**独立提交**（不与施工混提）。
- **纳入本笔**（全部 `control_plane/**`，无 `feedback/**`、无 `tests/**`、无 `data/**`、无 `output/**`）：
  - `control_plane/registry/POLARIS_A1A_OWNER_AUTHORIZATION_20260927.md`（§16 追加；`23a593df4f4714a8878cf5618befea0eec3eac641639fdcd565fde83bf7fac59`）
  - `control_plane/reports/POLARIS_STAGED_ROLLOUT_CHECKLIST_20260927.md`（§10.24 追加；提交前值 `932834745333d9480a681c047ee6aff1947608113af3e0086a86080cd30909c1`）
  - `control_plane/registry/POLARIS_LANGGRAPH_SIDECAR_OWNER_AUTHORIZATION_20260928.md`（§17/§17.8–§17.11/§18.3/§18.4；提交前值 `f9dff712bf6cc84808e0813bdee70144d792a4398e6326cef93ff284a180e124`）
  - `control_plane/registry/WORKBUDDY_COSIGN_REQUEST_20260928.md`（§七 追加；`7c4f3e2065b556fd8aa151954a437334ea8deb09e61824b9a4475fde72f03407`）
  - `control_plane/registry/WORKBUDDY_COSIGN_RECEIPT_20260928.md`（WorkBuddy 主签回执入账；`6668b211db3ef5fb45dee0b101f628442ce0ab562e32fef4de97b0624a451a46`）
  - `control_plane/registry/PPX_DECISION_REQUEST_20260928_v3.md`（逐字复制自 scratch；`8bfe577420c02f12f9ae2460461c878dbd25baa51d842a6111c60aa62c661f62`）
  - `control_plane/registry/PPX_REPLY_20260928_v3.md`（逐字复制；`1f65fb6bf543529bf502dfa506e75deaa3fc1c9b9498cb565418d9b6da86d43b`）
  - `control_plane/runtime/check_gate4_structured_readonly.py`（9甲 只读复核器；`3d1d158ae118459a13acf250e3fee1ab5b558d104b71aacf64f62997ee1fc763`）
- **排除（按 7乙）**：`feedback/trading_agents_lens.py`（1甲/2甲/8甲/9甲 改动保持工作区 modified，**不进本轮提交**）。
- 未 push（`main` 无 upstream）；`git add` 仅逐条显式路径；未 reset/rebase/clean/checkout。


## §10.25 6甲 落地：E5 三写入器候选原地不动（2026-09-28）

PPX v3 回执「6甲」＝**原地不动 ＋ 仅登记**。**零写入**：未改 E5 脚本、未改任何任务卡、
未运行 E5 本体（含 `--dry-run` —— 该脚本每次运行都会落 `queue_lifecycle_metadata_correction.report.json`，与候选无关）。

**只读复算**（依据现盘 `control_plane/runtime/queue_lifecycle_inventory.json`：7,724 B /
`c09d33383aff805a3f5e8ac11b11d8eb4e131b6be5e829facb6e2112da1f3068` / `generated_at 2026-09-27T04:11:17+00:00`）：

- 卡数 **12**（COMPLETED 9 / IN_PROGRESS 2 / AWAITING_APPROVAL 1；`execution_authorized` True 9 / False 3）。
- 按 `queue_lifecycle_metadata_correction.py:42-61` 的 `should_autofix()` 逐卡判定 ⇒ **候选 0 命中**。理由分类：
  - 2 卡（`20260926_polaris_control_panel_v1c_agent_slots`、`CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA`）＝
    `non_target_error_mix`（error 码集合 ＝ `{status_bucket_path_mismatch, bucket_field_mismatch}`，
    ≠ `:47` 要求的单元素目标集）；
  - 1 卡（`CONTROL-PLANE-P1-RUNTIME-DASHBOARD-DATA-SURFACES`）＝ 非目标码
    （`bucket_field_mismatch` ＋ `awaiting_approval_with_execution_auth`）。
- **触发条件**：日后若出现 error 码**恰为** `{'status_bucket_path_mismatch'}` 且满足 `:55` 三条件之卡，
  该候选**须独立立项 ＋ 冻结签名 ＋ 另行申请授权**，不得沿用本裁决自动执行。

### §10.25.1 第 6 笔登记尾提交（2026-09-28）
- 纳入：本 §10.25 ＋ 授权件 §16.1（5甲）＋ 侧车授权件 §18.5（3乙）＋ 新增声明件
  `control_plane/registry/FORK_ASTOCK_PATCH_DECLARATION_20260928.md`。
- 边界：全部 `control_plane/**`；**不含 `feedback/**`**（按 7乙 透镜改动留工作区）；未 push、未整份 `checkout`。
