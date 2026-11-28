# POLARIS B-1：统一准入判决引擎（任务卡提案 + 测试矩阵）

> **status: PROPOSAL_ONLY**
> 版本：`V1_DRAFT`｜起草：`2026-09-27`（本轮）｜起草人：Hermes（监理 + 闸门）
> 依据：Perplexity 2026-09-27 裁定 —— *"B-1：把只读 sweep 升格为唯一 admission decision engine；输出双维 `admission_eligibility` 与 `routing_outcome`。"*
> **本文件不落 `tasks/`**、**不改契约**、**不实现任何代码**、**未 `git add`/`commit`/`push`**。
> 落地形态为 `control_plane/registry/` 内的提案；是否升格为正式任务卡，须 owner 明示。

---

## §0 本提案的边界（先划死）

**Perplexity 本轮主线裁定**：下一阶段**只推进 B-1**。

| 事项 | 本轮裁定 | 本提案是否触碰 |
|---|---|---|
| B-1（统一准入判决） | **推进** | ✅ 本文件即其提案 |
| A-1 / A-2（契约 diff） | **不执行** | ❌ 不碰契约、不应用 diff |
| C-1（self-recording reservation） | **不实现**（裁点⑥：18 卡 `revision` 全 `None`，无安全锚点） | ❌ 仅在 §5 声明为**非目标** |
| 改卡 / 改 `tasks/` | **不执行** | ❌ 零写入 |
| 裁点① `executing` canonical 化 | **保留，仅作提案** | ✅ 仅作为 B-1 的**输入事实**引用 |
| 裁点② `ready` 定义 | **采纳 E-c**（契约 `:133` 已写死 `ready` 是派生视图） | ✅ 沿用，不另起定义 |
| 裁点③ `running` 迁移 | **撤销为实施项**，保留为**审计哨兵**（零对象不建工具） | ✅ 仅登记，不建迁移工具 |
| 裁点④ 活跃 `executing` 保护 | **B-1 必备不变量** | ✅ §4 硬编码为不变量 |
| 裁点⑤ dispatch 防重放 | **进入 B-1 核心** | ✅ §4 / §6 |
| 裁点⑧ sweep 字段口径 | **优先修 sweep、不改卡；双读冲突必须 HOLD/REJECT；禁止静默默认 false** | ✅ §3 / §6 |

---

## §1 问题陈述（为什么需要 B-1）

现状事实（均可复核，见 `POLARIS_FINDINGS_STABLE_MAPPING_20260927.md` 与 `task_admission_sweep_20260927T181721.json`）：

1. **准入判断今天没有单一权威**。`control_plane/` 内存在多个只读检查脚本（`check_task_archive_consistency.py`、`check_task_admission_readonly.py`、`check_canonical_artifacts_readonly.py`），各自读卡、各自出结论、**互不知情**。同一张卡可同时被判"目录一致"与"准入可疑"。
2. **severity 与准入后果脱钩**。sweep 出 `BLOCKER`/`WARN`，但**没有任何组件把 severity 翻译成"能不能派发"**。`WARN` 既可能无害，也可能是"派发即违规"。
3. **通道状态与安全结论被混为一谈**。一张卡可能"没有合法派发路径"（通道问题），也可能"有路径但不安全"（安全问题）—— 现状**无法区分**，极易把通道缺失读成安全通过。
4. **字段口径分裂**：契约权威字段是 `execution_authorized`（`:86`/`:90`），sweep 只读 `authorization` 字典 → 造成 4 条**假 WARN**（实测这 4 张卡均有 `execution_authorized`，值 `false`）。
5. **幂等键不可得**：18 张卡的 `revision` **全为 `None`** ⇒ 防重放所需的键**无法构成**；任何"自动生成一个"的做法都是**伪造**。

---

## §2 目标与非目标

### 目标（B-1）

- **G1** 把**只读** sweep 升格为**唯一** admission decision engine：所有准入结论**只由它产出**，其他脚本降为**输入采集器**或**纯报告**。
- **G2** 输出**双维**结论（§3），两维**互不覆盖**。
- **G3** severity → 准入后果的映射**显式化、可测试、不可静默降级**。
- **G4** 活跃卡保护与防重放作为**不可绕过的前置不变量**（§4）。
- **G5** 全程**只读**：引擎**不派发、不写卡、不搬 lane、不改 receipt**；它只**判定**。

### 非目标（明令不做）

- **N1** 不实现 C-1（self-recording reservation）。
- **N2** 不应用 A-1/A-2 契约 diff。
- **N3** 不自动修正历史卡（`status_not_canonical` / `execution_agent` 词汇 / 越界 `allowed_path` 一律**只登记**）。
- **N4** 不清理 lane 残留（`.DS_Store` / `.json.promoted`）。
- **N5** 不做自我记录（self-recording）：引擎**不写自己的状态**，避免"判定者记录自己"的循环。
- **N6** 不新增并行 registry 作为新权威（Perplexity 明令）。

---

## §3 接口（提案）

### §3.1 双维输出（逐字照录 Perplexity 要求）

```json
{
  "task": "<task_id>",
  "lane": "<lane>",
  "admission_eligibility": "eligible | hold | reject",
  "routing_outcome": "no_dispatch_path | dispatched | routing_failed",
  "reasons": [
    {
      "code": "<reason_code>",
      "severity": "BLOCKER | WARN | INFO",
      "subject": "<判别载荷>",
      "evidence": { "card_sha256": "...", "field": "...", "observed": "..." }
    }
  ],
  "invariants": { "active_card_protected": true, "idempotency_key_available": false },
  "owner_decision": "PENDING"
}
```

### §3.2 两维语义（**不得互相掩盖**）

| 维度 | 取值 | 语义 |
|---|---|---|
| `admission_eligibility` | `eligible` | 安全侧无阻断；**仅表示"可被准入"**，不表示"已派发" |
| | `hold` | 存在未决阻断（含**信息不足**）；**必须人工裁定** |
| | `reject` | 存在确定性违规（如 `card_unreadable`、授权已过期） |
| `routing_outcome` | `no_dispatch_path` | **通道状态**：无合法派发路径（无 dispatcher / 信封不含目标 / 无对应通道） |
| | `dispatched` | **判定**：存在合法路径且准入为 `eligible`（**判定 ≠ 实际执行**；实际执行由派发层出 receipt） |
| | `routing_failed` | 有路径，但派发前置校验失败 |

> **硬约束（Perplexity 逐字）**：**`NO_DISPATCH_PATH` 是通道状态，不得掩盖安全结论。**
> 落实为断言：`routing_outcome == "no_dispatch_path"` **不隐含** `admission_eligibility == "eligible"`；例如一张"无通道且授权过期"的卡必须输出 `no_dispatch_path` + `reject`，**不得**因为"反正派不出去"就降为 `eligible`。

### §3.3 判决函数（提案伪码，**未实现**）

```
decide(card):
    # 0) 可读性前置
    if not readable(card):                     return REJECT("card_unreadable")
    # 1) 不变量（§4）—— 优先于一切 severity 映射
    if is_active_with_receipt(card):           add_invariant("active_card_protected", HOLD)
    if revision is None:                        add_invariant("idempotency_key_available", HOLD)
    # 2) 字段双读（裁点⑧）—— 冲突即 HOLD，禁止静默默认 false
    gate = dual_read(card, "execution_authorized", "authorization", "expires_at")
    if gate.conflict:                          return HOLD("authorization_field_conflict")
    if gate.expired:                           return REJECT("authorization_expired")
    if gate.unparseable:                       return HOLD("authorization_expiry_unparseable")
    # 3) findings → 后果（§6 映射表）
    elig = map_findings_to_eligibility(findings)
    # 4) 通道维度（独立计算，不得反向覆盖 3)
    route = resolve_routing_path(card)
    return (elig, route)
```

---

## §4 不可绕过的前置不变量

| # | 不变量 | 依据 | 违反后果 |
|---|---|---|---|
| I1 | **活跃卡保护**：任何已出 receipt 的活跃卡（`executing` / `awaiting_approval` / `ready`）**不得移动、改写、重派发**；判决只能**读** | 裁点④ | 违反即 **HOLD**，并报 `active_card_protection_violated` |
| I2 | **幂等键可得性**：`revision` 缺失 ⇒ **不得伪造幂等键**；应输出 `hold` + `idempotency_key_unavailable` | 裁点⑤ | 违反即 **禁止派发**（`routing_failed`） |
| I3 | **双读不静默**：`execution_authorized` 与 `authorization` 双读**冲突必须 HOLD/REJECT** | 裁点⑧ | **禁止**静默默认 `false`；违反即测试失败 |
| I4 | **只读**：引擎**零写入**（不写卡、不写 lane、不写 receipt、不写自己的状态） | §2 G5/N5 | 违反即 **REJECT** + 测试失败 |
| I5 | **升不可降**：自动流程只能提升 severity（`INFO→WARN→BLOCKER`），**降级须 owner 明示** | §6 | 违反即测试失败 |

---

## §5 输入依赖与前置事实

| 依赖 | 现状 | 对 B-1 的影响 |
|---|---|---|
| 契约 `canonical_statuses` | `pending/running/completed/awaiting_approval/failed` | `executing` / `ready` **不在其中** → 12 条 `status_not_canonical` 由此而来（裁点①②③，仅提案） |
| 契约 `:133` `ready` 派生视图 | 已写死 | B-1 **沿用**，不另起定义（裁点②） |
| 契约 `:86`/`:90` `execution_authorized` | 已写死 | B-1 的权威字段（裁点⑧） |
| `revision` | 18/18 卡 = `None` | **防重放键不可得** → I2 生效 → C-1 **不得实现**（裁点⑥） |
| 信封根 | `control_plane/`, `tests/`, `docs/`（源 `hermes_dispatcher_bridge.CLASS_B_SCOPE_ROOTS`） | 越界判定口径 |
| 回归基线 | **`322 passed / 0 failed`**（`tests/` = batch A，2026-09-27 实测）| B-1 的**不得回退**基线。⚠️ 此前记录的 `320` **已被外部写入者覆盖**（`tests/test_factor_discovery_no_lookahead.py` 于 `18:38:10` 被改，该文件 `74` 项，落在 batch A 范围内，净 `+2`） |

---

## §6 severity → 准入后果 映射（提案 · 待 owner 批准）

| reason code | 活跃卡上 | 历史（`completed`）卡上 | 说明 |
|---|---|---|---|
| `status_not_canonical` | **HOLD** | 仅登记（不进准入） | 规范化解属 A-1 范畴，B-1 只判不放行 |
| `authorization_missing_on_active_card` | **HOLD** | — | ⚠️ 先修字段口径（I3），修后此码应大量消失 |
| `authorization_expired` | **REJECT** | — | 确定性违规 |
| `authorization_expiry_unparseable` | **HOLD** | — | **不得**视为未过期 |
| `execution_agent_not_in_vocabulary` | **HOLD** | 仅登记 | 受控词汇收敛 |
| `allowed_path_outside_envelope` | **HOLD** | 仅登记 | 活跃卡越界即阻断 |
| `allowed_paths_empty` | **HOLD** | — | **缺声明 ≠ 无限制** |
| `task_id_in_multiple_lanes` | **HOLD** | **HOLD** | 需 owner 指定权威副本 |
| `lane_status_drift` | **HOLD** | 仅登记 | 不自动搬迁 |
| `stale_promoted_copy` / `os_junk_residue` | **HOLD（lane 级）** | 同 | 归 `LANE_RESIDUE_PROMOTED`；**不自动清理** |
| `card_unreadable` | **REJECT** | **REJECT** | 不可解析卡不得进入派发 |
| **未知 reason code** | **HOLD + `UNMAPPED`** | 同 | **禁止默认 `WARN`、禁止默认 `INFO`** |
| 无 findings | `eligible` | `eligible` | 仅表示"无安全阻断" |
| 同一身份键出现两种 severity | **HOLD + 冲突** | 同 | **不得取其一** |

---

## §7 测试矩阵（**提案** · 未创建任何测试文件）

> 拟新增文件：`tests/test_polaris_admission_decision_engine.py`（**尚未创建**）。
> 现有相关套件（将作为回归面）：`tests/test_hermes_dispatcher_bridge.py`（46,044 B）、`tests/test_polaris_hermes_perplexity_bridge_e2e.py`（40,750 B）、`tests/test_polaris_dynamic_read_model.py`（6,531 B）、`tests/test_polaris_artifact_publish_contract.py`（6,596 B）。

### §7.1 双维正确性（核心）

| ID | 用例 | fixture | 期望 `admission_eligibility` | 期望 `routing_outcome` | 门 |
|---|---|---|---|---|---|
| T-B1-01 | 干净卡：无 findings、有合法通道 | 合成卡（全字段合规） | `eligible` | `dispatched` | 回归 |
| T-B1-02 | **通道缺失不得掩盖安全结论** | 合成卡：无 dispatcher **且** `authorization_expired` | **`reject`** | **`no_dispatch_path`** | **硬**（Perplexity 逐字） |
| T-B1-03 | 有通道但不安全 | 合成卡：有 dispatcher + 活跃卡 `status_not_canonical` | `hold` | `dispatched` | 硬 |
| T-B1-04 | 通道失败 | 合成卡：路径存在但信封不含目标 | `eligible` | `routing_failed` | 回归 |

### §7.2 不变量（硬门）

| ID | 用例 | fixture | 期望 | 门 |
|---|---|---|---|---|
| T-B1-05 | **活跃 `executing` 卡保护** | 实测 3 张 `executing` 卡（只读副本） | `admission_eligibility=hold` **且** 断言**零写入**（卡文件三元组不变） | 硬 |
| T-B1-06 | **缺 `revision` 不得伪造幂等键** | 卡 `revision=None` | `hold` + `idempotency_key_unavailable`；**断言引擎不生成任何键值** | 硬 |
| T-B1-07 | **双读冲突 → HOLD** | 卡：`execution_authorized=true` 但 `authorization.expires_at` 已过期 | `hold`（**不得**静默取 `true`） | 硬 |
| T-B1-08 | **禁止静默默认 false** | 卡：两字段**都缺** | `hold`（**不得**判 `false` 后放行）；断言 reasons 含 `authorization_missing_on_active_card` | 硬 |
| T-B1-09 | **只读不变量** | 全量 18 卡 | 运行前后 `tasks/` 全树 `sha256` 集合**全等** | 硬 |
| T-B1-10 | **不写自身状态** | 全量运行 | 仓库 `git status --porcelain` 中控制面文件**零新增/零修改** | 硬 |

### §7.3 severity 与未知码（硬门）

| ID | 用例 | fixture | 期望 | 门 |
|---|---|---|---|---|
| T-B1-11 | **未知 reason code → HOLD + UNMAPPED** | 注入 `code="brand_new_code"` | `hold`，reasons 含 `UNMAPPED`；**断言未落为 `WARN`/`INFO`** | 硬 |
| T-B1-12 | **升不可降** | 注入 `INFO` 级但映射表指向阻断的码 | 结果 severity **不得低于**阻断级 | 硬 |
| T-B1-13 | **同键两 severity → 冲突 HOLD** | 同 identity 两条不同 severity | `hold` + 冲突标记 | 硬 |
| T-B1-14 | **`NO_INFO_DEFAULT`** | 全部 findings 逐条遍历 | 断言**无**任何 finding 被静默归为 `INFO` | 硬 |

### §7.4 身份键稳定性（与指令③衔接）

| ID | 用例 | fixture | 期望 | 门 |
|---|---|---|---|---|
| T-B1-15 | **身份键四段唯一** | 冻结 sweep 的 29 findings | `29/29` 唯一；**特别断言 `.venv/`、`requirements.txt`、`pyproject.toml` 三条不再撞键** | 硬 |
| T-B1-16 | **内容派生 ID 可复现** | 同一输入跑两次 | 两次 ID 集合**全等** | 回归 |
| T-B1-17 | **顺序无关** | 打乱 `findings[]` 顺序 | ID 集合**不变**（证明不依赖数组下标） | 硬 |

### §7.5 退出/验收条件

| # | 条件 |
|---|---|
| A1 | 上述 T-B1-01…17 全绿 |
| A2 | 现有基线 **`322 passed / 0 failed`（`tests/`）不回退** —— 注意：此数已由 `320` 上移，来源为**外部写入者**改动（非本提案） |
| A3 | D-1 只读守卫（`check_canonical_artifacts_readonly.py`）继续 `UNCHANGED`，双跑幂等 |
| A4 | 引擎**零写入**：`tasks/` / lane / receipt 三元组全等（T-B1-09/10） |
| A5 | 所有判决**带 `owner_decision: PENDING`**，无一条被脚本置为已裁 |
| A6 | 报告显式区分 `判定` 与 `执行`，无 `dispatched` 被读作"已派发" |

---

## §8 风险与未决点（须 owner 裁定）

| # | 风险 | 说明 |
|---|---|---|
| R1 | **"唯一判决引擎"的排他性** | 若保留其它脚本的独立准入输出，G1 不成立；须 owner 明确哪个脚本降级为"采集器"。建议：`check_task_admission_readonly.py` 保留为**采集器**，判决逻辑上提（见 R2） |
| R2 | **`check_task_admission_readonly.py` 的归档位置** | 见 manifest §3 歧义①：它若先按"证据"冻结，会与 B-1 升格路径冲突。建议随 B-1 一起定形 |
| R3 | **未知码一律 HOLD 的代价** | 会放大 `hold` 数量（当前 29 findings 中若出现新码即 HOLD）。**这是有意保守**，但会让"可派发"变少，须 owner 知情 |
| R4 | **`executing` 卡的处置** | B-1 判 `hold` 后，3 张活跃卡在判决上均不可派发 —— 这是**既成事实的显式化**，不是 B-1 造成的中断；但需 owner 确认这是期望语义 |
| R5 | **接不接实际派发** | 本提案 G5 规定引擎**只判定**。若 owner 要求"判完即派"，那已越出 B-1 边界，须另立卡 |

---

## §9 交付声明

1. 本文件**未**落 `tasks/`、**未**改契约、**未**改任何卡、**未**创建任何测试文件、**未**改任何代码。
2. 本文件**未** `git add` / `commit` / `push`。
3. 本文件哈希**不自登记**（自引用不成立）。
4. 状态语义：`PROPOSAL_ONLY` —— **不得被下游读作现行规则**。
