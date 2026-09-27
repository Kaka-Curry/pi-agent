# POLARIS-EXECUTION-AGENT-ENVELOPE-V1 — 执行回执

- **task_id**：`POLARIS-EXECUTION-AGENT-ENVELOPE-V1`
- **status**（卡内字段，未改）：`ready`｜**bucket**：`ready`｜**sequence**：41｜**priority**：P1｜**risk_class/approval_class**：B
- **authorization_ref**：`control_plane/queue/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1__READY.md`（5,343 B，`488d0af45d9e135233afd00b225ecd13d54d93c72838988ca08b0e03778d1ada`）
- **authorization.expires_at**：`2026-10-04T17:17:01+0800`｜**task_mode**：`EXECUTION_AUTHORIZED`｜**execution_authorized**：`true`
- **执行者声明**：卡内 `execution_agent` 原为 `Cursor`。主人于 2026-09-27 会话内逐字指令 **「cursor需要10/2后才可用，你先代替它执行」** → 本轮由 **Hermes 代行施工**（对「Cursor＝唯一施工者」的主人显式例外，仅限本卡、至 Cursor 2026-10-02 可用前）。**未 commit、未 push、未执行任何 apply / HOLDINGS_SYNC / 交易 / 持仓 / 评分 / 发布动作。**
- **本次施工时段**：① 主施工 2026-09-27 17:20–17:35 (+0800)；② 第二批（D-5 并入本卡）17:36–17:52 (+0800)
- **第二批施工依据（主人逐字）**：**「A：并入本卡（我下一轮按信封信封内施工，随后补 T6 断言）」** → §5.1 的 D-5 **解除挂起、并入本卡**落地，随后补 **T6**。**仍未 commit、未 push、未越界、未触碰受保护域。**

---

## §0 范围与越界自证

卡内 `allowed_paths`（逐字）：`control_plane/contracts/`、`control_plane/runtime/`、`control_plane/backups/`、`control_plane/receipts/`、`tests/`。

| 动作 | 落点 | 是否在 allowed_paths 内 |
|---|---|---|
| 契约文本 3 处 + 新增机读字段 | `control_plane/contracts/` | ✅ |
| 运行时常量更名 + 引用点 | `control_plane/runtime/` | ✅ |
| 前像备份 + MANIFEST | `control_plane/backups/execution_agent_envelope_v1/` | ✅ |
| 本回执 | `control_plane/receipts/` | ✅ |
| T1–T5 断言 | `tests/` | ✅ |
| 卡文件字段改写 / lane 迁移 | `control_plane/tasks/…` | ❌ **不在 allowed_paths** |

> **卡文件与 lane 一律未动**（`tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` 仍为 21,281 B / `dc52507183b9d26671546d4bb69910c24e1e36c097981e1f0d3b526ef55d6671`，与施工前逐字节相同）。原因：`control_plane/tasks/` **不在本卡 allowed_paths 的五根之中** → 依 stop_condition #3（路径越界即停）与桥接边界（不得自行扩大权限），卡状态流转、`execution_agent` 口径改写、lane 迁移**须主人另行授权**。相关请示见 §5.2。

未触碰受保护域（`holdings` / `trading` / `scoring_math` / `production_scheduling` / `publish_policy`）；未改 `hermes_dispatcher_bridge.py`（它是 B 语义的既有权威源，见 §3）；未改 `SINGLE_AUTHORITY.md`；未碰 PIT 快照与 `chain.jsonl`。

---

## §1 已落地改动（6 项，逐条 old→new 原文取证）

以下 `old`/`new` 取自 `diff -u` 前像↔现况的逐字输出，非记忆复述。

### ① `control_plane/contracts/polaris_bridge_service_v0.json`（新增机读字段，插在 `authorization_rules` 之前）

```diff
       "execution_authorized",
       "execution_agent"
     ],
+    "permitted_execution_agents": [
+      "Hermes",
+      "Cursor"
+    ],
     "authorization_rules": [
```

### ② 同文件 `authorization_rules` 末条（原第 85 行）

```diff
-      "execution_agent, when present, must be Hermes"
+      "execution_agent, when present, must be one of permitted_execution_agents (Hermes, Cursor); a planning-only identity such as perplexity is never a permitted execution_agent, at any casing and in any task_mode"
```

### ③ 同文件 `reason_codes`（原第 154 行）

```diff
-    "execution_agent_not_hermes": "execution_agent is not Hermes",
+    "execution_agent_not_permitted": "execution_agent is not in permitted_execution_agents (Hermes, Cursor)",
```

### ④ `control_plane/runtime/polaris_bridge_service.py`（原第 157 行）

```diff
-REASON_EXECUTION_AGENT_NOT_HERMES = "execution_agent_not_hermes"
+REASON_EXECUTION_AGENT_NOT_PERMITTED = "execution_agent_not_permitted"
```

### ⑤ 同文件（原第 199 行，`CHECK_REASON_CODES` 映射）

```diff
-    "execution_agent": REASON_EXECUTION_AGENT_NOT_HERMES,
+    "execution_agent": REASON_EXECUTION_AGENT_NOT_PERMITTED,
```

### ⑥ `control_plane/contracts/hermes_bridge_task.schema.json`（原第 147 行）

```diff
-          "description": "Agent the card is addressed to. The bridge only hands cards to Hermes."
+          "description": "Agent the card is addressed to. The bridge only hands cards to a permitted execution_agent (Hermes or Cursor, see permitted_execution_agents); a planning-only identity such as perplexity is never permitted, at any casing and in any task_mode."
```

> 契约 JSON 与 schema JSON 交付后仍为合法 JSON（`json.load` 双双通过）。更名未留旧串：`grep -c` 实测，现况 `execution_agent_not_hermes` 在契约与运行时两文件内出现次数均为 **0**。该字符串在仓内仅存于三类位置：① 本卡 + 授权文书 + 前像备份（历史留档），② **我新写的两处反向守卫断言**（`tests/test_hermes_dispatcher_bridge.py:684`、`tests/test_polaris_hermes_perplexity_bridge_e2e.py:775`，语义为「旧键必须不存在」），③ 本回执。**无任何继承消费方**（stop_condition #2 未触发）。

---

## §2 T1–T5 断言（新增 22 例，全部转绿）

复现命令（信封内统一口径，带防残留开关）：

```
PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider tests/ -rN
```

### 实测转录（一次跑齐 T1/T2/T5 + T3/T4，逐字复制终端输出）

```
$ cd "/Users/kaka/stock 0518/adaptive_factor_search"
$ PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider \
    tests/test_hermes_dispatcher_bridge.py tests/test_polaris_hermes_perplexity_bridge_e2e.py \
    -o addopts= -v -k "controlled_executor_vocabulary or permitted_executor_identity or \
    planning_only_identity or exclusion_is_reported or perplexity_is_absent or no_open_card or contract_lists"

platform darwin -- Python 3.14.3, pytest-9.0.2, pluggy-1.6.0 -- /usr/local/bin/python3
rootdir: /Users/kaka/stock 0518/adaptive_factor_search
configfile: pytest.ini
plugins: anyio-4.12.1, mock-3.15.1, Faker-40.15.0, cov-7.1.0, xdist-3.8.0, langsmith-0.7.32, asyncio-1.3.0, requests-mock-1.12.1
asyncio: mode=Mode.STRICT, debug=False, asyncio_default_fixture_loop_scope=None, asyncio_default_test_loop_scope=function
collecting ... collected 114 items / 91 deselected / 23 selected

tests/test_hermes_dispatcher_bridge.py::test_the_controlled_executor_vocabulary_is_exactly_hermes_and_cursor PASSED [  4%]
tests/test_hermes_dispatcher_bridge.py::test_permitted_executor_identity_is_dispatched_in_every_task_mode[Hermes] PASSED [  8%]
tests/test_hermes_dispatcher_bridge.py::test_permitted_executor_identity_is_dispatched_in_every_task_mode[Cursor] PASSED [ 13%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[PROPOSAL_ONLY-Perplexity] PASSED [ 17%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[PROPOSAL_ONLY-perplexity] PASSED [ 21%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[PROPOSAL_ONLY-PERPLEXITY] PASSED [ 26%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[PROPOSAL_ONLY-Perplexity Pro] PASSED [ 30%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[PROPOSAL_ONLY-Claude Code] PASSED [ 34%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[EXECUTION_AUTHORIZED-Perplexity] PASSED [ 39%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[EXECUTION_AUTHORIZED-perplexity] PASSED [ 43%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[EXECUTION_AUTHORIZED-PERPLEXITY] PASSED [ 47%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[EXECUTION_AUTHORIZED-Perplexity Pro] PASSED [ 52%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[EXECUTION_AUTHORIZED-Claude Code] PASSED [ 56%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[READ_ONLY-Perplexity] PASSED [ 60%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[READ_ONLY-perplexity] PASSED [ 65%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[READ_ONLY-PERPLEXITY] PASSED [ 69%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[READ_ONLY-Perplexity Pro] PASSED [ 73%]
tests/test_hermes_dispatcher_bridge.py::test_planning_only_identity_is_never_a_permitted_execution_agent[READ_ONLY-Claude Code] PASSED [ 78%]
tests/test_hermes_dispatcher_bridge.py::test_the_exclusion_is_reported_under_the_renamed_reason_code PASSED [ 82%]
tests/test_hermes_dispatcher_bridge.py::test_perplexity_is_absent_from_every_machine_readable_whitelist PASSED [ 86%]
tests/test_polaris_hermes_perplexity_bridge_e2e.py::test_contract_lists_match_the_bridge_and_the_service_module PASSED [ 91%]
tests/test_polaris_hermes_perplexity_bridge_e2e.py::test_no_open_card_addresses_a_non_permitted_executor PASSED [ 95%]
tests/test_polaris_hermes_perplexity_bridge_e2e.py::test_a_planning_only_identity_holds_no_executor_slot_on_the_live_board PASSED [100%]

====================== 23 passed, 91 deselected in 1.07s =======================
```

> 23 selected = **20 例在 `tests/test_hermes_dispatcher_bridge.py`**（T2×3 + T1×15 + T1b×1 + T5×1）+ **3 例在 `tests/test_polaris_hermes_perplexity_bridge_e2e.py`**（T4×1 + T3×2）。这与 §7 的「本卡新增 22 例」之差 = 1：T4 追加进 e2e **既有**的函数 `test_contract_lists_match_the_bridge_and_the_service_module`（函数不新增、只加断言），故集合数 23 > 新增函数例数 22。

### 各条断言的实质（引自测试源码行号，非记忆复述）

| 断言 | 落点 | 断言实质（逐条） |
|---|---|---|
| **T2** | `…bridge.py:624`、`:631` | `tuple(bridge.ALLOWED_EXECUTION_AGENTS) == CONTROLLED_EXECUTION_AGENTS`；且 `Hermes`／`Cursor` 在 `EXECUTION_AUTHORIZED` + 授权齐备下 `rc == 5`、`status == "dry_run_ready"`、`failed_checks == []`、`scope_check["ok"] is True`、**`agent_invocations() == []`**（无 agent 被真实唤起） |
| **T1** | `…bridge.py:651` | 5 个 planning-only 身份 × 3 种 `task_mode` 全组合：`rc == 2`、**`failed_checks == ["execution_agent"]`**（仅此一项失败）、`agent_invocations() == []`。docstring 明载语义：planning-only 身份**只能是提案的来源**（`requested_by` / provenance），**永不是派发的受件人**——即便卡本身是 `PROPOSAL_ONLY` |
| **T1b** | `…bridge.py:672` | `service.CHECK_REASON_CODES["execution_agent"] == "execution_agent_not_permitted"`、`service.REASON_EXECUTION_AGENT_NOT_PERMITTED == "execution_agent_not_permitted"`、**`not hasattr(service, "REASON_EXECUTION_AGENT_NOT_HERMES")`**（旧常量不得存活）、契约 `reason_codes` 含新键且**不含旧键**。⚠️ 注意：`GateCheck` 只有 `name/ok/detail` 三字段、**无 `reason_code`**，故断言必须走服务端 `CHECK_REASON_CODES` 映射，不能断言检查对象上的字段 |
| **T5** | `…bridge.py:689` | 归一后集合必须恰为 `{"hermes","cursor"}`；契约 `request_contract.permitted_execution_agents` 归一后须与之**相等**（不只是不含 perplexity）；schema 描述所载受控集同判。任何未来扩权都必须**显式改这条测试**，痕迹留在 diff |
| **T4** | `…bridge_e2e.py`（追加进既有 `test_contract_lists_match_the_bridge_and_the_service_module`） | 契约 `permitted_execution_agents`（归一、集合化）== 桥 `ALLOWED_EXECUTION_AGENTS`；`set(service.CHECK_REASON_CODES.values()) ⊆ 契约 reason_codes 键集`；旧键 `execution_agent_not_hermes` 必须不存在。**任何一侧单边改动即红**（防 D-1 复发） |
| **T3** | `…bridge_e2e.py:843` | `test_no_open_card_addresses_a_non_permitted_executor`：先断言 `cards` 非空（**不允许对着空集把不变量判成通过**），再双查：① `execution_agent` 归一后不在受控集的卡 → `offenders`；② provenance 命中 planning-only 身份的卡，若 `task_mode != "PROPOSAL_ONLY"` 或 `execution_authorized is not False` → `unsigned_proposals`。两条都须为空，**现况反例 0** |
| **T5（仓库面）** | `…bridge_e2e.py:870` | `test_a_planning_only_identity_holds_no_executor_slot_on_the_live_board`：在**真实未闭合卡**上遍历三个可能的身份字段（`execution_agent` / `agent` / `executor`），任一含 `perplexity` 即失败——即「设计者身份不得占据任何执行位」不是只写在常量里，而是在现场卡面上也成立 |

### §2.1 与卡内 `tests_plan[].file` 的偏差（如实登记）

| 断言 | 卡内指定文件 | 实际落点 | 说明 |
|---|---|---|---|
| T1 / T1b / T2 / T5 | `tests/test_hermes_dispatcher_bridge.py` | 同卡内指定 ✅ | — |
| T3 | `tests/test_polaris_hermes_perplexity_bridge_e2e.py` | 同卡内指定 ✅ | — |
| **T4** | `tests/test_hermes_dispatcher_bridge.py` | **`…bridge_e2e.py`**（追加进其内既有的 `test_contract_lists_match_the_bridge_and_the_service_module`） | 契约↔代码一致性测试**本来就住在 e2e 文件**，同处已有 `load_bridge()`/契约读取器与一致性断言；另起一份会构成第二权威读取逻辑，违背 T4「防第二权威源」的本意 |
| **T5** | `…bridge_e2e.py` | **`tests/test_hermes_dispatcher_bridge.py`** | 白名单锁死同时要判桥常量与契约字段，置于桥测试文件可复用其 `json`/`CONTRACTS` 与 fixture；断言内容与强度不变 |

两处偏差均**只换位置、不换断言语义**，且都在 `tests/` 信封根内。若主人要求逐字对齐卡内 `tests_plan[].file`，这是一次纯搬迁（无逻辑改动），须先授权改 `tests/` 之下文件命名/位置——本卡已做到零越界，故留待主人裁决而非自决。

---

## §3 逐文件 sha256 前后像对照

> 「现况」列为**第二批施工收口后**（17:52）全值；「前像」列恒为施工前留档。5 件的现况 sha256 与 §9 逐一相等。

前像存于 `control_plane/backups/execution_agent_envelope_v1/`，清单 `MANIFEST_preimage.txt`（1,141 B，`ba01d8b284c889981408773c9a52c110eeb2776b8ae113b4493b30e2bdf6e624`）。

| 文件 | 前像 字节 | 前像 sha256 | 现况 字节 | 现况 sha256 |
|---|---|---|---|---|
| `control_plane/contracts/polaris_bridge_service_v0.json` | 12,403 | `45fd0f736a4a623b79ec6f7f5fd1655450feb81c771194d2fe74a5731040e2a6` | 12,849 | `e8a6b83993ad5520bf0f79906ff2e80a68016eebd49916ef0586aa25a6c07314` |
| `control_plane/contracts/hermes_bridge_task.schema.json` | 7,378 | `8370359bd80fc78117d2f6b60782da9481a93e69b2f732c3861a18c494f71ab2` | 7,550 | `e65ca98693b07c898c642cbe01fb59d4b538395f7328c5d1e0845bbdcf92bd94` |
| `control_plane/runtime/polaris_bridge_service.py` | 68,895 | `1035e1b4324b87e5ac77e224299bb3b635c45df3c26b73c2ce9e4e3ea0dbb71c` | 70,438 | `bd7dbf594e8d815744f2252ce718049f2eac13e180ea5bcdd9cc7fc00ee81fcd` |
| `tests/test_hermes_dispatcher_bridge.py` | 40,962 | `abdb18fdf5e604d5f9e7ec932460fd5b3790bd4db510ff4f804d7b4be2428139` | 46,044 | `b2dbd05145083c3f9813e6b3a2631f525c16ca04a6f8101af9eb319100d179cc` |
| `tests/test_polaris_hermes_perplexity_bridge_e2e.py` | 33,331 | `61b1bb09a32c2e665c832615f7e4f5e215913a6340ebbeb21cd19afc6bea7810` | 40,750 | `eb31233d8a2b7186bb6eb4f4893c3b81c490621054d2b0dd9c9995cd346009c3` |

**明确未改**（sha 与施工前逐字节一致，前像备份仅作留档）：

| 文件 | 字节 | sha256 | 未改理由 |
|---|---|---|---|
| `control_plane/hermes_dispatcher_bridge.py` | 48,737 | `8926e3d17b31b0812f0a1c18139527f71798ebb5cbe1c5b58cde2031c97831b0` | 它**本来就是 B 语义的权威源**（`:82 ALLOWED_EXECUTION_AGENTS = ("Hermes","Cursor")`、`:485` 大小写不敏感）——落后的只有契约/schema 文本。T4 在不改它的前提下转绿，即 stop_condition #5 未触发 |
| `control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json` | 21,281 | `dc52507183b9d26671546d4bb69910c24e1e36c097981e1f0d3b526ef55d6671` | 不在 allowed_paths（§0） |
| `control_plane/queue/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1__READY.md` | 5,343 | `488d0af45d9e135233afd00b225ecd13d54d93c72838988ca08b0e03778d1ada` | 授权文书是 owner 签发物，Hermes 不篡改 |

---

## §4 每条 stop_condition 的核查结果

| # | 条件（摘要） | 核查方式 | 结果 |
|---|---|---|---|
| #1 | 未闭合卡中存在 `execution_agent` 归为 perplexity 且（`task_mode != PROPOSAL_ONLY` 或 `execution_authorized is not False`）→ 停 | T3 上线后按未闭合 lane 全量扫（跳过影子副本）；另以只读脚本单列反例 | **未触发**：反例 **0**。5 张 perplexity 卡全部位于 `tasks/completed/` 历史桶，按 `non_goals` 冻结不改写 |
| #2 | 除契约 `:158` 与代码 `:157`/`:199` 外，任何其它消费方引用旧串 `execution_agent_not_hermes` → 停 | 全仓 `grep -rl`，9 个命中文件逐一定性 | **未触发**：9 命中 = 本卡 + 授权文书 + 4 件前像备份 + **2 处我新写的反向守卫断言**（`tests/…bridge.py:684`、`…bridge_e2e.py:775`）+ 本回执；**无任何继承消费方**。T4 已把「旧键必须不存在」钉成常驻断言 |
| #3 | 任何路径越出五根 → 停 | 施工后逐文件核对落点（§0 表） | **未触发**：全部落点在五根内；**并因此拒绝**对 `control_plane/tasks/`（卡自身）的任何写操作（见 §5.2） |
| #4 | 触及受保护域、需要提升 approval_class、**或需要扩大授权** → 停 | 勘察中命中：放宽 `runtime/polaris_bridge_service.py:757 _mode_scope_violation` 属**权限语义扩大** | 🟢 **已触发 → 经主人裁 A 解除并落地**（§10）：5 处同族文本 + 1 处判据常量 + 1 处机读输出面**全部对齐三根信封**；Hermes 未自决——先挂起，后按主人逐字裁定施工 |
| #5 | 改契约后 T4 无法在不动 `hermes_dispatcher_bridge.py` 前提下转绿 → 停 | 实跑 T4 | **未触发**：T4 绿，且无须改 `hermes_dispatcher_bridge.py`（§3） |

---

## §5 挂起项与请示（须主人裁决，本卡内不自决）

### §5.1 🟢 D-5：信封范围「政策 / 契约 / 代码」三方不一致 —— **已由主人裁 A 解除，落地见 §10**

事实链（均为实测，非推断）：

1. `runtime/polaris_bridge_service.py:757` 的 `_mode_scope_violation` **只放行 `control_plane/`** —— `EXECUTION_AUTHORIZED` 下声明 `tests/` 或 `docs/` 会被判 `mode_scope_violation`。
2. 契约文本与代码**一致**，且也写着只限 `control_plane/`：
   - `control_plane/contracts/polaris_bridge_service_v0.json`：`"mode_scope_violation": "EXECUTION_AUTHORIZED request declares a path outside control_plane/"`（**第二批已改**为三根口径，见 §10.3 / 契约 `:160`）
   - 同文件 `scope_rules` 首条则写着 Class-B 信封是 `control_plane/, tests/, docs/`（**对 READ_ONLY / PROPOSAL_ONLY 生效**）——两条并存，表面读起来像自相矛盾。
3. `G7` 已落地的**政策文本**却主张「Class-B tasks **in any task mode**. `EXECUTION_AUTHORIZED` **is admissible** inside the envelope」——**代码从未落地该主张**。
4. 同族「只限 `control_plane/`」文本仓内共 **5 处**，且全部与代码一致、与 G7 政策文本冲突：
   - 代码判据源头：`runtime/polaris_bridge_service.py:241` `CLASS_B_ROOT_FOR_EXECUTION = "control_plane/"` + `:757-765` `_mode_scope_violation`（`startswith(CLASS_B_ROOT_FOR_EXECUTION)`）
   - 代码模块 docstring `:22-26`：`An ``EXECUTION_AUTHORIZED`` request is additionally confined to ``control_plane/``. The Class-B repository envelope's ``tests/`` and ``docs/`` roots remain available to A/B ``PROPOSAL_ONLY`` / ``READ_ONLY`` requests only`
   - 代码拒绝消息 `:833`：`"EXECUTION_AUTHORIZED requests are confined to control_plane/: {0}"`
   - 契约 `:95` `scope_rules` 第 4 条：`EXECUTION_AUTHORIZED requests are confined to control_plane/ (queue dispatch policy limits the Class-B envelope to PROPOSAL_ONLY / READ_ONLY)`
   - 机读输出面 `:1538`：`"execution_authorized_scope": CLASS_B_ROOT_FOR_EXECUTION`（改常量会连带改掉它，属同一处语义）

⇒ 按卡内项 3（「对齐 G7 三根信封」）改契约 `:95`，会**制造一处新的「文档声称 / 代码拒绝」分叉**（正是 D-1 的成因类型）；真正修好需要放宽代码 `:757` —— 那是**扩大权限语义**，撞 stop_condition #4。

**本卡处理（两阶段）**：① 主施工时按 stop_condition #4 **一律挂起未改**；② 主人 2026-09-27 裁 **A＝并入本卡** 后，上述同族文本与判据**全部落地**（逐条 old→new 见 §10.3）。当时提交的三条选项留档如下（**已选 A**）：

- **选项 A**：并入本卡（＝把 `:757` 从 `control_plane/` 放宽为三根 `control_plane/ | tests/ | docs/`，同步改上述 5 处文本（含 `:241` 常量））。代价：**这是扩权**，需主人显式授权，且 approval_class 可能要从 B 抬到 C（抬级本身也撞 stop_condition #4，故必须由 owner 决定）。
- **选项 B**：单列一张新卡（例如 `POLARIS-EXECUTION-MODE-ENVELOPE-V1`），本卡就此收口。
- **选项 C**：反向修订 G7 政策文本，使其与代码一致（回收「any task mode」的主张），本卡不动。

> 未做任何一侧的单边改动；T3/T4 亦不含任何「假定已放宽」的断言，因此无论主人选哪条，本卡 22 例断言都不会失真。

### §5.2 🟠 卡自身状态（不在 allowed_paths，须授权）

> **处置结果（2026-09-27，见 §11）**：主人授权我写 `control_plane/tasks/`，并选定 **①**——只追加 `status_history` 登记 + 执行结果登记块；**`execution_agent` 保持 `Cursor`**、**卡留在 `tasks/ready/`**（上述三问中的 1、2 均裁为「不改」）。以下原文保留为裁决前的事实留档。

现况：卡仍躺在 `tasks/ready/`，且是**「通电」态**（`task_mode=EXECUTION_AUTHORIZED` + `execution_agent=Cursor` + `execution_authorized=true` + 授权未过期）。今天无自动派发通道（`polaris_queue_runner.py:39` 默认 `no_channel_executor`），故现在是静默的；一旦接通通道，这张卡会被直接派给 **Cursor**。

请主人裁决（三件，可分别裁）：

1. 是否把 `execution_agent` 改写为 `Hermes` 并在 `status_history` 追加「主人指令代行（Cursor 至 10/2 不可用）」？
2. 是否把卡迁到 `tasks/awaiting_approval/`（因 §5.1 未裁，等主人批复）并在 `status` 上如实标注？
3. 是否在卡内登记本轮执行结果（§1/§2/§3 的哈希与证据）？

以上任一都需要**授权我写 `control_plane/tasks/`**（本卡 allowed_paths 不含该根）。在此之前，本回执是唯一承载执行结果的文件。

---

## §6 旁证与异常登记（本轮实测发现，非本卡改动）

1. 🟠 **并发第三方正在写 `tests/`（信封根）**：另一条工作流（因子发现层：`pkg/factor/*`、`pkg/discovery/*`、`run_factor_discovery.py`、`output/factor_discovery/discovery_20260927_1720/1725.*`、`output/research/topdown_design_review_20260927.md`）在我施工窗口内新增了 `tests/test_factor_discovery_no_lookahead.py`（16,246 B，`fb15038673a7a99b26624a6d33468bce8c8c41d7f012e6de85cc52f379db9e87`，mtime 先为 17:22、回执成文期间又刷到 **17:30**，例数由 **44 增至 46** —— 该文件在我写回执的过程中仍在生长）。该文件非本卡产物，也未被我改动。**影响**：`tests/` 不再是单写者域，任何以「测试计数」为验收项的卡都会随第三方增删而漂移（本卡 §7 已用文件归属做算术归因以消除歧义）。
2. 🟠 **`control_plane/runtime/polaris_dashboard.validation_report.json` 非幂等**：同一测试 `tests/test_polaris_dynamic_read_model.py` 连跑两次产出不同内容（`f7e787a7df409f7f8a41bcd0d3f62970ddbb62e22bfc0b41950332cd2f074c17` → `cbb5feb89a1a8c3bfe60964a28435c26ff0fcc3d43fb9a37d347c980b2565561`）。根因已在文件内确证：顶层字段 `generated_at` = `2026-09-27T17:26:35+08:00`（时间戳）。**即：跑一次 `tests/` 就会非确定性地改写 `control_plane/` 内一个文件。** 该文件未被 git 跟踪（`git ls-files` 查无），与 BLOCKER-01 的冻结指纹守卫同属「跑测污染可见面」一类。
3. 🟢 **本轮跑测零新增残留**：`find control_plane tests -name '*.pyc' -newermt '2026-09-27 17:00'` → **空**。现存 `__pycache__`（`control_plane/runtime/`、`control_plane/`、`tests/`，含 `cpython-311/313/314` 各代）mtime 均落在 **09-24 至 09-27 15:27** 之间，为**继承物**（含并发工作流与更早会话所留），非本轮产物 —— 与验收项 5 的强制开关（`PYTHONDONTWRITEBYTECODE=1 -p no:cacheprovider`）实效一致。仓库根的 `.pytest_cache/` 位于两信封根之外（且非我这两条命令所写），仅登记不处置。
4. 🟠 **`control_plane/` 未跟踪条目现为 134**（施工前记录为 132）：整树仍未 baseline 提交，`git add/commit` 需主人单独授权（沿用 H1/H2/H3 的授权边界，本轮**未做任何 git 写操作**）。

---

## §7 测试计数与复现

```  # ← 17:26 采集时点（第三方当时 44 例）
$ PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider tests/ -rN
........................................................................ [ 53%]
........................................................................ [ 80%]
......................................................                   [100%]
270 passed in 21.41s
```

计数归因（三条独立取证，互相闭合）：

| 口径 | 采集数 | 依据 |
|---|---|---|
| 卡内验收基线（2026-09-27 早前实测） | **204** | 卡 `acceptance[2]` 逐字 |
| 排除第三方新文件后现况 | **226** | `--ignore=tests/test_factor_discovery_no_lookahead.py` → `226 tests collected` |
| 本卡新增断言 | **+22** |（T4 的断言**追加进 e2e 既有函数**，不新增函数、不新增 collected 用例 → 计入 0；故 22 = 桥文件 5 个新函数展开 20 例 + e2e 2 个新函数 2 例） 与卡 `tests_plan` 对应的 5 个新测试函数定义 + 参数化展开：`…vocabulary…`×1 + `…permitted_executor_identity…`×2 + `…planning_only_identity…`×15 + `…exclusion_is_reported…`×1 + `…absent_from_every_machine_readable_whitelist`×1（桥文件）+ `test_no_open_card_addresses_a_non_permitted_executor`×1 + `test_a_planning_only_identity_holds_no_executor_slot_on_the_live_board`×1（e2e）＝ 22；两个被改测试文件的 `def test_` 计数由 36→41、30→32，逐名核对前像确认新函数仅上述 7 个 |
| 第三方并发新增 | **+44**（17:26 采集时） | `tests/test_factor_discovery_no_lookahead.py`（§6.1） |
| 现况合计（17:26 采集） | **270** | 204 + 22 + 44 = 270 ✅ |
| 同一文件 17:30 再被写入 → 现况（17:45 采集） | **272** | 226 + 46 = 272；**我的 226 桶（＝204 + 22）两次采集逐字不变** |

| 第二批（T6，本卡新增） | **+4** | 4 个新测试函数，各 1 例（§10.4 逐名）；T6 断言不追加进既有函数，故 4 定义 = 4 例 |
| 现况合计（17:52 采集） | **276** | 272 + 4（T6）= 276 ✅；**本轮 `tests/` 无第三方并发写入** |

> **归因的稳定性**：本卡的「+22」以 **node-id 清单 + 文件归属 + 前像/现况 `def test_` 计数差**三重锁定（§7 表 + §2 转录），**不依赖 `tests/` 的总数**。第三方每写一次，总数就漂一次（270 → 272），而 226 桶两次采集分毫未动 —— 这正是 §6.1 所指「测试计数不能作为验收项」的实证。

**结论**：信封内 `tests/` **276 passed / 0 failed**（17:52 收口时点，含 T6 的 +4；exit 0），此前 272 / 270 两时点亦均 0 failed，无回归；卡内验收项 3（「基线维持 204/0」）的**「0 failed」成立**，「204」这一**数字**因第三方并发新增 44 例而不再逐字复现——已在 §6.1 归因清楚，非本卡或引擎缺陷。全仓口径（含信封外）沿用既有基线 **723 tests / 2 failures**，2 例失败仍是信封外冻结指纹守卫 `bias_warning.py:210`（`data/rec_backfill_topN.csv`、`output/paper_ab_picks.csv` 漂移）＝ BLOCKER-01 类，与本卡改动无关；本轮**未**触碰信封外任何文件。

---

## §8 回滚指引

1. 前像逐文件备份在 `control_plane/backups/execution_agent_envelope_v1/`，`MANIFEST_preimage.txt`（1,141 B / `ba01d8b284c889981408773c9a52c110eeb2776b8ae113b4493b30e2bdf6e624`）载明每件的字节数与 sha256。
2. 回滚＝按 MANIFEST 的逐文件前像**反向 patch**，或直接以同名前像覆盖现况文件。
3. **更名必须成对回退**：`REASON_EXECUTION_AGENT_NOT_PERMITTED` ↔ `REASON_EXECUTION_AGENT_NOT_HERMES` 与契约键 `execution_agent_not_permitted` ↔ `execution_agent_not_hermes` 同时改回，否则 T1b/T4 会红（这正是设计的红灯）。
4. **回滚须同时回退 22 例断言**，否则 T1/T2/T3/T4/T5 会以「语义已回退」为由失败。
5. 本卡未移动任何 lane 文件（§0），故回滚**不需要**状态机动作。

---

## §9 交付清单（本卡产物）

| # | 文件 | 字节 | sha256 |
|---|---|---|---|
| 1 | `control_plane/contracts/polaris_bridge_service_v0.json` | 12,849 | `e8a6b83993ad5520bf0f79906ff2e80a68016eebd49916ef0586aa25a6c07314` |
| 2 | `control_plane/contracts/hermes_bridge_task.schema.json` | 7,550 | `e65ca98693b07c898c642cbe01fb59d4b538395f7328c5d1e0845bbdcf92bd94` |
| 3 | `control_plane/runtime/polaris_bridge_service.py` | 70,438 | `bd7dbf594e8d815744f2252ce718049f2eac13e180ea5bcdd9cc7fc00ee81fcd` |
| 4 | `tests/test_hermes_dispatcher_bridge.py` | 46,044 | `b2dbd05145083c3f9813e6b3a2631f525c16ca04a6f8101af9eb319100d179cc` |
| 5 | `tests/test_polaris_hermes_perplexity_bridge_e2e.py` | 40,750 | `eb31233d8a2b7186bb6eb4f4893c3b81c490621054d2b0dd9c9995cd346009c3` |
| 6 | `control_plane/backups/execution_agent_envelope_v1/`（8 件前像 + MANIFEST） | — | MANIFEST `ba01d8b2…f6e624` |
| 7 | 本回执 `control_plane/receipts/POLARIS-EXECUTION-AGENT-ENVELOPE-V1_receipt.md` | 见盘 | 见盘（不自引用） |

**总判定**：卡内 8 处改动点 **8 处全部落地**（原第 8 处「信封范围对齐」经主人裁 A 后并入本卡施工，见 §10）＋ **T6 已补（4 例 / 5 断言转绿）**；`tests/` **276 passed / 0 failed**（17:52 收口）无回归；同族口径**全仓零残留**（§10.6）；未 commit、未 push、未越界、未触碰受保护域、**未改动卡文件**。


---

## §10 第二批施工：D-5 信封对齐并入本卡（主人裁 A）+ T6

### §10.1 授权依据（主人逐字）

> A：并入本卡（我下一轮按信封信封内施工，随后补 T6 断言）

据此，主施工时按 stop_condition #4 挂起的 D-5（放宽 `_mode_scope_violation`）**并入本卡**，落点全部在卡 `allowed_paths` 五根内（`control_plane/runtime/`、`control_plane/contracts/`、`tests/`）。**仍未 commit、未 push、未改卡文件。**

### §10.2 问题实质（实测）

`EXECUTION_AUTHORIZED` 下声明 `tests/` 或 `docs/` 被判 `mode_scope_violation`；而 G7 政策文本主张「Class-B tasks **in any task mode** … admissible inside the envelope」→ **政策 / 契约 / 代码三方不一致**；且契约自身 `scope_rules` 首条（三根）与第 4 条（仅 `control_plane/`）**同文件内自相矛盾**。契约 `:91` 那句是**从代码抄来的转录**，所以「对齐 G7」等于必须同时动代码——这正是主施工时触 #4 挂起的原因。

### §10.3 落地：**不写第二份信封**（决定性设计选择）

放宽**不是**把服务里的根换成 `("control_plane/", "tests/", "docs/")` —— 那会在这个文件里再造**第二份信封副本**（本仓反复出现的缺陷类型：文档/实现各持一份，然后互相分叉）。改为**向门禁取**：`hermes_dispatcher_bridge._scope_envelope_root()`（`:383`，分隔符锚定）＋ `CLASS_B_SCOPE_ROOTS` 本就是门禁 `scope.inside_class_b_envelope` 判据的源头，服务**直接调用它**：这一层因此**永远不可能比它所委托的门禁更弱、也不可能与它分叉**——与 `polaris_bridge_service.py:27` 自述口径「the dispatch gate is *reused*, never re-implemented」一致。

| # | 落点 | old → new |
|---|---|---|
| D5-1 | `runtime/polaris_bridge_service.py`（原 `:241`） | 删常量 `CLASS_B_ROOT_FOR_EXECUTION = "control_plane/"` → 注释：*"Execution mode has no scope root of its own: the Class-B repository envelope … this module deliberately keeps no copy of it -- see `_mode_scope_violation()`."*（现 `:245-247`） |
| D5-2 | 同文件 `_mode_scope_violation`（原 `:757-765`） | 签名由二参 → 三参 `(authorization, declared, bridge)`；判据由 `path.startswith(CLASS_B_ROOT_FOR_EXECUTION)` → `getattr(bridge, "_scope_envelope_root")(path) is None`；docstring 重写为「信封是桥的，不是第二份副本」（现 `:763-777`） |
| D5-3 | 同文件模块 docstring（原 `:22-26`） | `An ``EXECUTION_AUTHORIZED`` request is additionally confined to ``control_plane/``. The Class-B repository envelope's ``tests/`` and ``docs/`` roots remain available to A/B ``PROPOSAL_ONLY`` / ``READ_ONLY`` requests only` → `…is confined to the Class-B repository envelope — ``control_plane/``, ``tests/`` or ``docs/`` — exactly as every other task mode is, and to the same predicate the gate uses` |
| D5-4 | 同文件拒绝消息（原 `:833`） | `"EXECUTION_AUTHORIZED requests are confined to control_plane/: {0}"` → 三根由 `bridge.CLASS_B_SCOPE_ROOTS` **现读**：`confined to the Class-B envelope ({roots}): {paths}` |
| D5-5 | 同文件调用点（原 `:846` 邻域） | `load_bridge(base)` 前置一行并以 `bridge=` 传入，避免同一次 precheck 重复加载桥模块 |
| D5-6 | 同文件能力面（原 `:1538`） | `"execution_authorized_scope": CLASS_B_ROOT_FOR_EXECUTION` → `"execution_authorized_scope": _envelope_roots(base)`（读桥；桥不可载时 `None`）（现 `:1563`）＋ 新增 `_envelope_roots()`（现 `:780`） |
| D5-7 | 契约 `scope_rules` 第 4 条（原 `:91`/`:95`） | `EXECUTION_AUTHORIZED requests are confined to control_plane/ (queue dispatch policy limits the Class-B envelope to PROPOSAL_ONLY / READ_ONLY)` → `…are confined to the Class-B repository envelope (control_plane/, tests/, docs/) exactly as every other task mode is; the mode itself is never the reason a request is refused (queue dispatch policy §4; owner ruling G7, 2026-09-27)` |
| D5-8 | 契约 `reason_codes.mode_scope_violation`（原 `:160`） | `…declares a path outside control_plane/` → `…declares a path outside the Class-B repository envelope (control_plane/, tests/, docs/)` |

**顺带修掉的两处实测缺陷**（同族，已并入本卡）：

1. **`../tests/x` 归一化旁路**：原判据先做 `str(path).replace("\\","/").lstrip("./")` —— `lstrip` 是**字符集剥离**而非前缀剥离，`../tests/x.py` 会被剥成 `tests/x.py` 而**判为合法**；桥的判据是分隔符锚定的 `startswith`，会正确拒绝它。现改为原样直传（docstring 已写明这段历史），该旁路消失，并由 T6 第 3 例常驻钉死。
2. **能力面自相矛盾**：同一 `gates` 字典里 `class_b_envelope` 报三根、`execution_authorized_scope` 报一根（读两个不同来源）。现两者同源（读桥），由 T6 第 4 例常驻钉死。

### §10.4 T6（4 个新测试函数 / 5 条断言，全绿）

落在 `tests/test_polaris_hermes_perplexity_bridge_e2e.py`（该文件已同时承载 T3/T4，与既有 `sandbox` fixture 同一环境）：

| # | 函数（行号） | 钉死的事实 |
|---|---|---|
| T6-1 | `test_execution_mode_scope_is_the_bridge_envelope_not_a_second_copy`（`:894`） | ① 服务**不得**再持有同名根常量（`assert not hasattr(service, "CLASS_B_ROOT_FOR_EXECUTION")`）；② 对 8 条探针路径（`control_plane/` `tests/` `docs/` 内 + `output/` 外 + `tests_old/` `docs_archive/` `tests`（裸名）`data/`）逐条要求 `_mode_scope_violation` 的判定**与桥的 `_scope_envelope_root` 完全一致** |
| T6-2 | `test_non_execution_modes_are_never_scope_refused_by_the_service_layer`（`:917`） | `READ_ONLY` / `PROPOSAL_ONLY` 下 `data/x.csv` 均不被服务层以模式为由拒绝（模式本身永不是拒绝理由） |
| T6-3 | `test_a_traversing_or_dot_prefixed_path_is_never_treated_as_inside_the_envelope`（`:923`） | `./tests/x.py`、`../tests/x.py`、`../control_plane/x.json` 三条**一律判越界**（钉死 `lstrip` 旁路） |
| T6-4 | `test_the_scope_capability_cannot_contradict_the_envelope_it_reports`（`:932`） | `gates.execution_authorized_scope == gates.class_b_envelope == list(load_bridge().CLASS_B_SCOPE_ROOTS) == ["control_plane/", "tests/", "docs/"]`（钉死能力面自相矛盾） |

**同时改写的既有旧口径断言**（原编码「放宽前」的语义，不改则与 B 语义冲突）：

| # | 落点 | old → new |
|---|---|---|
| T6-5 | e2e 原 `:445` `test_execution_authorized_requests_are_confined_to_the_control_plane` | 改名 `…_are_confined_to_the_class_b_envelope`（现 `:453`）：`tests/` 与 `docs/` 的 `EXECUTION_AUTHORIZED` 请求**必须被接受**（`status=submitted`），只有信封外（`output/audit/`）才 `blocked` + `mode_scope_violation` + 消息含 `Class-B envelope`，且**拒绝前后 inbox 条目不变**（`before == after`） |
| T6-6 | e2e 原 `:726` 能力面断言 | `assert gates["execution_authorized_scope"] == ["control_plane/", "tests/", "docs/"]` ＋ 与 `class_b_envelope` 相等（现 `:736-737`） |

### §10.5 实测转录（逐字复制终端输出）

```  # T6 四例单选
$ PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider -o addopts= -q \
    tests/test_polaris_hermes_perplexity_bridge_e2e.py \
    -k "bridge_envelope_not_a_second_copy or never_scope_refused or traversing_or_dot_prefixed or cannot_contradict_the_envelope" -v
platform darwin -- Python 3.14.3, pytest-9.0.2, pluggy-1.6.0
rootdir: /Users/kaka/stock 0518/adaptive_factor_search
configfile: pytest.ini
plugins: anyio-4.12.1, mock-3.15.1, Faker-40.15.0, cov-7.1.0, xdist-3.8.0, langsmith-0.7.32, asyncio-1.3.0, requests-mock-1.12.1
collected 41 items / 37 deselected / 4 selected

tests/test_polaris_hermes_perplexity_bridge_e2e.py ....                  [100%]

======================= 4 passed, 37 deselected in 0.08s =======================
```

```  # 两个被改文件分别全跑
$ … -q tests/test_hermes_dispatcher_bridge.py
77 passed in 12.98s
$ … -q tests/test_polaris_hermes_perplexity_bridge_e2e.py
41 passed in 1.24s
```

```  # 信封内全套（收口时点 17:52）
$ PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider -o addopts= -q tests/
........................................................................ [ 26%]
........................................................................ [ 52%]
........................................................................ [ 78%]
............................................................             [100%]
276 passed in 23.00s
EXIT=0
```

> 途中出现过一次**我自己的断言错误**并被修正：T6-5 首版末句写 `assert sandbox.inbox_items() == []`，而同一测试已先行提交了两个**应当被接受**的 `tests/`／`docs/` 请求 → 该断言必然为假（跑出 2 failed）。改为「拒绝前后 inbox 条目数不变」后转绿。此处登记，因为它正是 D-5 的**自证效应**：放宽一旦真的生效，旧口径断言就会红。

### §10.6 残留检查（全仓，排除 `backups/`）

| 旧口径串 | 现命中 | 定性 |
|---|---|---|
| `CLASS_B_ROOT_FOR_EXECUTION` | 3 | 回执历史叙述 ×2（§5.1 事实链）＋ **T6-1 的反向守卫字面量**（`assert not hasattr(...)`）——**无任何活代码持有** |
| `confined to control_plane/` | 3 | 回执历史叙述 ×2 ＋ **卡文件 `tasks/ready/…json:77` 的 `old→new` 记录**（卡不在 allowed_paths，逐字留档，不改） |
| `declares a path outside control_plane/` | 2 | 回执历史叙述 ×1 ＋ **契约 `:160` 已改为三根口径**（计 1 次是回执引用旧文）——活文本为零 |
| `lstrip("./")` | 1 | `service:769` 的 **docstring 缺陷说明**（刻意留痕），非代码 |
| `execution_authorized_scope` | 6 | 服务 `:1563`（新读桥）＋ e2e `:736-737`（已对齐）＋ e2e `:934/:936`（T6-4）——**均为新口径** |

**结论：环境外无活代码/活文本残留**；所有命中项都可归约为「历史留档」「反向守卫」「缺陷说明」三类。

### §10.7 本批未改动项（沿用主施工结论）

- **卡文件未动**：`control_plane/tasks/` 不在 `allowed_paths` → 卡仍 `status=ready` 且仍为**「通电」**态（`EXECUTION_AUTHORIZED` + `execution_agent=Cursor` + `execution_authorized=true`）⇒ §5.2 的三项请示**仍然有效、仍需主人裁**。
- **字节码副产物**：`tests/__pycache__`（17:37:44）与 `control_plane/runtime/__pycache__`（17:37:23）在本批跑测中再生；二者均被 `.gitignore:26 __pycache__/` 覆盖，不入库、不影响信封提交面。
- **未 commit、未 push**（`HEAD` 仍 `af3bcca`）；未触碰任何受保护域；未运行任何 apply / HOLDINGS_SYNC / 交易 / 持仓 / 评分 / 发布动作；未改 `hermes_dispatcher_bridge.py`（它是既有权威源，本轮只**读取**它）。

---

## §11 主人授权后的原地登记（写 `control_plane/tasks/` ＝ 权限外，经主人显式授权）

### §11.1 授权依据（主人逐字）

| 时点 | 主人原话 | 落点 |
|---|---|---|
| 授权（宽口径） | 「授权」 | 对上一条报告末尾「仍待主人裁」两件的授权 |
| 卡处置口径 | 「①推荐：只写 `status_history` + 本轮执行结果登记（哈希/证据/代行者说明），`execution_agent` 保持 `Cursor` 不变、卡留在 `tasks/ready/`」 | 本卡（`control_plane/tasks/`） |
| 入账口径 | 「①推荐：`control_plane/` + `tests/` 的**全部未跟踪与改动**（信封内 baseline，本轮一并首次入账），一次提交、**不 push**」 | 本地 commit |

### §11.2 本次扩权的事实（不改写历史）

本卡 `allowed_paths` 只有 5 根（`control_plane/contracts/`、`control_plane/runtime/`、`control_plane/backups/`、`control_plane/receipts/`、`tests/`）——**不含 `control_plane/tasks/`**。因此 §5.2 原文写的「任一都需要授权我写 `control_plane/tasks/`」在本次由主人授权**解除**；本节即该授权下的动作记账。卡自身字节**只在主人选定口径内**改动：追加历史 + 执行登记块，其余字段逐条未动。

### §11.3 卡改动（前像 / 后像，实测）

| | 字节 | sha256 |
|---|---|---|
| 前像（= `MANIFEST_preimage.txt:7` 已备） | 21,281 | `dc52507183b9d26671546d4bb69910c24e1e36c097981e1f0d3b526ef55d6671` |
| 后像 | 25,076 | `4c1bc419ba4fcdf6133324b60e70d89c4864c8e52bff3fc1a1a35bbb57d1a49e` |

路径：`control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json`（**lane 未迁、文件名未改**）。
前像副本：`control_plane/backups/execution_agent_envelope_v1/tasks__ready__POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json`；`MANIFEST_preimage.txt` 已追加后像行（第 12 行）标注为「owner-authorized in-place registration」。

**改了什么（3 处，全部追加式）**：

1. `status_history` 追加第 **5** 条（形状沿用卡内既有 `at/from/to/by/note`，`ready → ready`），note 摘要本轮两个批次的收口与实测结论。
2. 新增顶层键 `interim_execution_record`：`recorded_by` / `recorded_at` / `authority` / `interim_executor` / `unchanged` / `changed_files`（6 条，逐条真实 sha256 + 字节）/ `tests`（四个口径 + 解释器 + 旗标）/ `receipt`（路径 + 证据节号）/ `card_preimage` / `note`。
3. `updated_at` → `2026-09-27T17:44:40+0800`。

**未改（逐条核对，回读实测）**：`status=ready`、`bucket=ready`、`task_mode=EXECUTION_AUTHORIZED`、`execution_authorized=true`、**`execution_agent=Cursor`**、`approval_class=B`、`allowed_paths`（5 根原样）、`non_goals`(7)、`stop_conditions`(5)、`change_plan`(8)、`tests_plan`(5)、`acceptance`(6)、`authorization`（含 `authorization_ref`、`expires_at=2026-10-04T17:17:01+0800`）、`authorization_provenance`。

**写入方式自证**：`json.loads` → 仅 append/dict-insert → `json.dumps(ensure_ascii=False, indent=2)` + `"\n"`，与**改写前**原文件字节 round-trip 完全一致（先验证后写入），写回后再次 round-trip 亦一致（幂等）。故本卡无格式重排噪声，diff 仅限上述 3 处。

### §11.4 本地入账（不 push）

- 范围：`control_plane/` + `tests/`（信封内）的全部未跟踪与改动，一次提交。
- 明确**不** push、**不** rebase/reset/clean/checkout，**不**触达信封外路径。
- **本节不记录提交哈希**：提交发生在本文写入之后，写入提交哈希会立刻过期（与「回执不自引用哈希」同一原因）；提交哈希见会话内交付报告，可用 `git log -1 --format=%H` 复核。

### §11.5 与 §10.7 的关系

§10.7 末条「未 commit、未 push（`HEAD` 仍 `af3bcca`）」在**它写下时成立**，原文保留；本批经主人授权后入账，该条以本节为准。

### §11.6 仍未解（本批未动）

- **卡仍是「通电」态**：`EXECUTION_AUTHORIZED` + `execution_agent=Cursor` + `authorization` 未过期，躺在 `tasks/ready/`。今天无自动派发通道故静默；**一旦接通通道，本卡会被直接派给 Cursor**。主人本次裁①＝「保持现状」，即该风险**已知并接受**，不是遗漏。
- 卡 `allowed_paths` 不含 `control_plane/tasks/` 一事，暴露的是**卡模型自身**的缺口（授权范围里没有承载「卡自己」的根）：本卡之后任何卡的状态登记都需逐次授权。**登记为治理缺口**，本批不提修法（须主人裁）。
