# POLARIS A-1b `revision` 语义 · 独立只读复核件

- **artifact_kind**: VERIFICATION_REPORT（只读复核，非提案、非授权、非裁决）
- **asof**: 2026-09-29（周二）
- **复核人**: Hermes（监理 + 闸门）
- **复核对象**: `control_plane/registry/POLARIS-A1B-REVISION-IDENTITY-SEMANTICS-V1_DRAFT.json`
  - 30,382 B / `c768cbe4673eb6fceaf04e8df01c80477111ba9b0c29980f5a8f1fead5688253`
  - `status=DRAFT_PROPOSAL` / `task_mode=PROPOSAL_ONLY` / `draft_revision=3`（起草于 2026-09-27T21:05–21:40）
- **方法**: 不采信草案自述，对磁盘独立重算。①`control_plane/tasks/**/*.json` 全 18 卡逐卡键枚举与计数；②`control_plane/**/*.py` 全量正则扫描（35 文件）；③两契约件逐字节哈希；④`git log` 溯源漂移定因。
- **性质**: **只增不改**。本件不修改任何任务卡、不改契约、不写 registry 既有件、不含 `authorization` 块、不构成执行授权。

---

## §1 复核结论（一句话）

A-1b DRAFT 的 13 条 `discovered_facts` 中，**8 条与磁盘逐字一致**、**4 条已被 2026-09-28 的后续提交改写（漂移，方向均有利）**、**1 条为草案内部笔误（且与同卡另一条自相矛盾）**；另有 **2 条草案未登的新发现**，其中 1 条会直接影响 A-1b 的落地范围。

**净效果：A-1b 的实施面因漂移而缩小 1 项，但必须先把 4 条事实与 1 条笔误更正为新 revision 并登记 2 条新发现，否则 B-1/B-3 会据过期事实判读。**

---

## §2 逐条复核表

| Fact | 草案记 | 2026-09-29 实测 | 判 |
|---|---|---|---|
| **F-1** 顶层键 `revision` 缺失 | 18/18 键不存在（非 null） | **18/18 均无该键**（`'revision' in card == False`）；`null` 值 0 例 | ✅ |
| **F-2** 落地格式 `revision:int` + `task_payload_sha256` | —（裁定项） | 与 R-A1b-2 裁定一致，属设计非事实 | ✅ |
| **F-3** `supersedes` 存在于 6 卡 | 6 卡（5 字符串 + 1 显式 null），task 级后继 | **6 卡，5 字符串 / 1 null**；示例 `completed/20260923_control_plane_state_machine_implementation.json` = `"20260923_control_plane_consistency_gate_review"` | ✅ |
| **F-4** `revision_note` 存在于 6 卡 | 6 卡，范围说明文本 | **6 卡** | ✅ |
| **F-5** `authorization` 块仅 2 卡 | `awaiting_approval/POLARIS-ROLE-REALIGN-V1` + `ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1` | **恰为这 2 张，名称逐字一致** | ✅ |
| **F-6** `revision`/`payload_sha`/`supersedes` 代码消费者 = 0 行 | 0 命中 | **1 行命中**：`control_plane/runtime/check_lifecycle_canonicalization_readonly.py:273` → `'sha256': sha256_of(path), 'revision': card.get('revision'),` | ⚠️ **已漂移** |
| **F-7** 该工具 `apply_fix()` 改写授权性字段 | 148 行 / 5,360 B / `325df1280625e6cbac1c6b3b02f104ac15813101fc26d5c9cd20e26fb985ccd9` | **158 行 / 6,087 B / `76ea4a191e4b17ada00e81c49d30a66f9e4ce6f9d76cda68e119b56168f9165f`**；且**冻结已落地**（见 §3.2） | ⚠️ 快照过期 → **冲突已消解** |
| **F-8** 该工具已实际改写 4 卡 | 4 卡，均 `task_mode=EXECUTION_AUTHORIZED` / `execution_authorized=True` | **4/4 确认**：`20260923_control_plane_consistency_gate_review` / `_fix_c13_b_acceptance_review` / `_fix_c13_b_hermes_proposal` / `_fix_c13_b_proposal`；各 1 条 `metadata_corrections`，`tool` 字段均指向该脚本；**4 张均无 `authorization_write` 冻结标记 ⇒ 翻转发生在冻结前** | ✅ |
| **F-9** 同脚本第 20 行 `'IN_PROGRESS': 'running'` 为第三映射面 | 冲突待 A-1a 清 | **第 22 行已为 `'IN_PROGRESS': 'executing'`**，并附 A-1a 归一转注（`running` 降为 legacy wire token） | ✅ 已消解 |
| **F-10** schema 无 revision 字段；`authorization` 无版本绑定 | 7,550 B / `e65ca98693b07c898c642cbe01fb59d4b538395f7328c5d1e0845bbdcf92bd94` | **字节与哈希逐字一致**；`$defs.controllerAuthorization.required` = **10 项**（`controller_id`/`authorized_by`/`authorization_ref`/`authorized_at`/`approval_class`/`task_mode`/`execution_authorized`/`expires_at`/`acceptance`/`rollback`）→ **确无 revision 绑定** | ✅ |
| **F-11** 全 18 卡共有核心字段 < 12 | < 12，其余 60+ 键各自可选 | **恰 10 个**共有：`acceptance`/`allowed_paths`/`bucket`/`execution_agent`/`execution_authorized`/`id`/`objective`/`status`/`task_id`/`task_mode` | ✅ |
| **F-12** 唯一「已授权却仍在 `ready`」的卡 | `POLARIS-EXECUTION-AGENT-ENVELOPE-V1`（旁注「另 15 张同样为 True 的卡全在 `completed/`」） | **核心断言 ✅ 仍唯一**；**旁注 ❌ 与同卡 F-13 自相矛盾**（见 §3.3） | ⚠️ 核心真、旁注假 |
| **F-13** `execution_authorized` 全卡分布 | **True 10 / False 8**；6 张活跃卡中 **5 张 False**（executing 3 + awaiting_approval 2），仅 ready 卡 True | **True 13 / False 5**；6 张活跃卡中 **3 张 True**（3 张 executing 全为 True）+ ready 1 = 4 True，awaiting_approval 2 仍 False | ⚠️ **已漂移**（定因见 §3.4） |

**F-2 之外 12 条实测**：✅ 8 / ⚠️ 4（F-6、F-7、F-12 旁注、F-13）。

---

## §3 漂移与笔误逐条定因

### §3.1 F-6 —— 代码消费者 0 → **1**（只读消费者）

- 命中位置：`control_plane/runtime/check_lifecycle_canonicalization_readonly.py:273`
- 内容：`'sha256': sha256_of(path), 'revision': card.get('revision'),`
- 定因：该文件是 **A-1a 实施产物**（提交 `ac3b003`，2026-09-27），**晚于本草案起草时点**（同日 21:05）。
- 影响：`consumer_inventory.code_consumers_of_revision` 的正确值为 **1（只读、零写入）**；`verified_by` 的「0 命中」证据线已失效。**B-1 绑定消费者时必须把这个读面算进去**，否则会漏一个已存在的 `revision` 读取方。
- 定性：**只读消费，不构成写冲突**；不改 A-1b 的设计，只改清点数字。

### §3.2 F-7 —— 工具快照过期，但**冲突已被主人裁定实质消解**

- 草案记（起草时）：`148 行 / 5,360 B / 325df128…5ccd9` —— 「在**无 owner 授权记录**下把授权门事实从 false 翻成 true」。
- 实测（2026-09-29）：`158 行 / 6,087 B / 76ea4a19…9165f`；`git status` 对该文件 **clean**，漂移来自提交 **`e3bf47a`**（2026-09-28「治理：卡元数据只增回填 + autofix 禁写授权字段」，**主人 2026-09-28 裁定甲**）。
- 现版本 `apply_fix()` 已 **停止写入授权性字段**：
  - `preserved_authorization = {task_mode: before[…], execution_authorized: before[…]}`
  - `correction['fields_written'] = ['id','status','bucket','updated_at']`（**不含任何授权字段**）
  - `correction['authorization_write'] = 'forbidden_by_owner_decision_20260928'`
  - 即：**历史元数据纠正永远无法制造「已授权」声称**。
- ⇒ **R-A1b-1「乙：冻结该工具写入授权性字段的能力」已通过另一条路径（主人裁定甲 + `e3bf47a`）达成**。A-1b 的 `change_plan[7]`（第 7 项冻结改动）**可标记为「已由 e3bf47a 完成，A-1b 只做回归断言」**，实施面因此缩小。
- ⚠️ 遗留：F-7 记录的**哈希/行数已过期**，且草案按旧版本描述其行为 ⇒ 必须更正，否则后续任何「以哈希锁定冻结对象」的动作会锁错版本。

### §3.3 F-12 旁注 —— 草案自相矛盾（笔误）

- 同卡内：`F-12` 旁注称「另 **15 张**同样为 True 的卡全在 `completed/`」；而 `F-13` 称全卡 True **10**、其中 1 张在 `ready`。
- 10 − 1 = **9** ⇒ F-12 旁注应为「另 **9 张**」，**「15」是笔误**（且当 `executing` 3 张之后变 True 时，这个旁注口径还可能被继续外推成错值）。
- 实测：`completed` 中 True = **9**（与 F-13 的草案时值吻合）⇒ **F-12 的核心断言（envelope 是唯一「已授权却仍在 ready」的卡）成立，只有旁注数字错**。

### §3.4 F-13 —— 授权分布 True 10→13 / False 8→5（主人裁定所致）

- 定因：提交 **`e202a9b`**（2026-09-28 卡治理乙类）—— **主人逐字「追认授权」**，落在 `executing` 桶 3 张卡上 ⇒ 该 3 张 `execution_authorized` 由 False 变 True。
- 实测分布：True **13** = `completed` 9 + `executing` 3 + `ready` 1；False **5**。
- 影响：F-13 的**论旨（「活跃即已授权」是错误直觉）依然成立且被强化** —— 现在活跃卡里 **4 张 True / 2 张 False 并存**，正好证明授权与活跃是两个独立维度；但**具体分布数字必须按新值登记**，否则 A-1b 的准入推理会引用错误基数。

---

## §4 两条新增发现（草案未登记）

### N-1【**高**】契约层同时存在两个派发入口声明 ⇒ 与 A-1c 定裁冲突

- `control_plane/contracts/hermes_bridge_task.schema.json` 的 `x-control-plane.dispatch_entrypoint` = **`"task_dispatcher.dispatch_card"`**，且 `single_card_dispatch_only: true`。
- 但 **A-1c FINAL 卡已裁定 `control_plane/runtime/polaris_queue_runner.py` 为唯一受控 dispatcher path**（`task_dispatcher` 在 A-1c 卡中出现 **15** 次，`polaris_queue_runner` 出现 4 次）。
- ⇒ 契约文件里仍留着旧入口名。**A-1b 的 `change_plan[1]` 正要修改这同一个文件** —— 若落 A-1b 时不顺手对齐该字段，落地后契约层将**同时声明两个派发入口**，把 A-1c 的定裁在契约层抹掉。
- **处置建议**：把该字段对齐纳入 A-1b 的 `change_plan[1]`（同文件同次改动），**不单独开卡**；本件只登记，不擅自改契约。

### N-2【**中**】A-1b 自身的 `pending_owner_rulings` 是残块 ⇒ 会被误读为「仍缺 4 条裁决」

- `pending_owner_rulings` 仍列 R-A1b-1…R-A1b-4 四问；而**同文件的 `owner_rulings_incorporated` 已把这 4 条全部标为已裁定**（2026-09-27「按你的建议执行」：R-A1b-1 **乙** / R-A1b-2 不生成新 revision / R-A1b-3 采纳最小签发路径 / R-A1b-4 不做历史迁移）。
- ⇒ 同一文件内**两块互相矛盾**。任何按 `pending_owner_rulings` 判读的下游（含 B-3 的挂起条件与人工复核）都会误判「A-1b 还缺 4 条裁决」。
- 证据：起草期 `status_history` 第 3 条明载「吸收 owner 四条裁定（R-A1b-1 乙 / R-A1b-…）」 ⇒ 该块属**仅未清理的残留**，非新增待裁。
- **处置建议**：改为 `pending_owner_rulings: []` + 保留 `owner_rulings_incorporated` 为唯一权威；**这属于对 DRAFT 的更正，应随 A-1b 新 revision 一起走**，不单独改文件（只增不改）。

---

## §5 对 A-1b 落地的净影响

| 项 | 变化 |
|---|---|
| **实施面** | **缩小 1 项**：`change_plan[7]`（R-A1b-1 乙 的冻结改动）已由 `e3bf47a` 实质完成 ⇒ A-1b 只需补**回归断言**（保证该工具今后永不写授权字段），无需再动该工具 |
| **清点数字** | `consumer_inventory.code_consumers_of_revision` **0 → 1**（只读） |
| **需更正的事实** | F-6、F-7（含哈希/行数）、F-12（旁注数字）、F-13（分布）共 **4 条**；**证据线须重取**（哈希必须全值、禁前缀外推） |
| **需补登的发现** | **N-1**（须并入 `change_plan[1]`）、**N-2**（须清 `pending_owner_rulings`） |
| **不变的设计** | `revision_model` / `payload_hash` 子集口径 / 授权态字段移出 payload 子集（C-A1b-5 自纠）/ `legacy_handling`（缺失=HOLD、null=REJECT、不回填）/ `revision_authority.only_path` —— **均未被漂移触及** |
| **重新起草要求** | 上述更正须以 **`draft_revision` 4** 递增（沿用「同一起草遍内只递增不追溯」的口径；**不动任何历史卡**） |

---

## §6 剩余唯一门（需主人一句话）

A-1b 目前**不缺裁决**（4 条已裁定），缺的是**签发**：

1. **是否将 A-1b 转 `FINAL` + 授施工**（含 §5 的 4 条更正 + N-1/N-2 并入）。
2. 若授，**施工者**按既有边界：Cursor（10/2 前由 Hermes 代执行）。
3. 实施范围仅 5 项：schema 增 revision 三字段与 `authorized_revision`｜契约增 `revision_semantics` 块｜新增只读校验器 `check_task_revision_readonly.py`｜桥接写卡前校验（只对新卡）｜tests T-A1B-01…06 + **冻结回归断言**（新增项）。
4. **不做**：历史卡迁移、历史卡回填、对 4 张已翻转卡的改写（owner R-A1b-4 已定）。

---

## §7 证据与可复算指令

**哈希全值（本次实测）**

| 对象 | 字节 | sha256（全值） |
|---|---|---|
| A-1b DRAFT | 30,382 | `c768cbe4673eb6fceaf04e8df01c80477111ba9b0c29980f5a8f1fead5688253` |
| `runtime/queue_lifecycle_metadata_correction.py` | 6,087 | `76ea4a191e4b17ada00e81c49d30a66f9e4ce6f9d76cda68e119b56168f9165f` |
| `contracts/hermes_bridge_task.schema.json` | 7,550 | `e65ca98693b07c898c642cbe01fb59d4b538395f7328c5d1e0845bbdcf92bd94` |
| `contracts/task_lifecycle_contract.json` | 8,691 | `21536cb0c9b23ea0808e7bfef7c540bcdd54e838e095456d666189fd33a96575` |
| （草案内**过期**值，勿用）工具旧版 | 5,360 | `325df1280625e6cbac1c6b3b02f104ac15813101fc26d5c9cd20e26fb985ccd9` |

**卡分布（实测）**：`completed` 12 / `executing` 3 / `awaiting_approval` 2 / `ready` 1 / `pending` 0 / `running` 0 / `failed` 0 = **18**。

**可复算**：
```bash
cd "/Users/kaka/stock 0518/adaptive_factor_search"
python3 - <<'PY'
import json,pathlib,collections,hashlib
T=pathlib.Path("control_plane/tasks")
cards=[json.loads(p.read_text()) for p in T.rglob("*.json")]
print("n",len(cards))
print("has revision:",sum('revision' in c for c in cards))
print("supersedes:",sum('supersedes' in c for c in cards),"revision_note:",sum('revision_note' in c for c in cards))
print("authorization:",sum('authorization' in c for c in cards))
print("auth True:",sum(c.get('execution_authorized') is True for c in cards))
PY
git log --oneline -- control_plane/runtime/queue_lifecycle_metadata_correction.py
```

---

## §8 边界声明（本件做了什么 / 没做什么）

- **做了**：只读重算 13 条事实、4 条漂移定因、2 条新发现登记、1 份可复算证据表。
- **没做**：未改任何任务卡、未改契约（N-1 只登记不处置）、未改 registry 既有件、未动 `tasks/` 任何 lane、未提交、未 push、未启用任何新写能力、未自批扩权。
- **计数口径**：任务卡数＝`tasks/**/*.json` 实际文件数；哈希＝`sha256` 全值；行数＝文件行数；本件所有数字均可用 §7 指令重算。
