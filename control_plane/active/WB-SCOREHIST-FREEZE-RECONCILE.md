# WB-SCOREHIST-FREEZE-RECONCILE — 冻结 score 来源「口径 vs 事实」对账

- Status: READY_FOR_OWNER_ACK
- Requested by: DSH (agent) —— 由 kaka 2026-10-06 指令「写个 workbuddy，让它来修」发起
- Created: 2026-10-06
- Owner（执行席）: **WorkBuddy — 数据与文件**
- 待 kaka 确认项: 阶段② 的口径选择（本卡 §5 的 D2）——**批准前不得进入阶段②**
- Scope class: 数据层口径对账 + 守卫判据对齐
- Approval ceiling: **D**（判据口径变更 + 受守护数据文件相关写入）
- Canonical repository: `/Users/kaka/stock 0518/adaptive_factor_search`
- ★ **交付通道（已实证，2026-10-06）**：根目录任务单 **`WORKBUDDY_FREEZE_RECONCILE_TASK_20261006.md`**。
  依据：`SYSTEM_ROLE_CONTRACT.md` 规定 WorkBuddy 无控制面执行授权，数据活走「**日链 + 已发布任务包**」；
  而 `control_plane/hermes_dispatcher_bridge.py` 的终点是 **Hermes**，且其路径白名单仅
  `control_plane/ tests/ docs/` —— **载不动需要写 `data/`、`output/` 的本任务**（会被拒）。
  ⇒ 本卡是**治理记录**，根目录任务单是**投递载体**。二者内容一致、互为引用。
  通道有效性证据：2026-09-20 的根目录任务单确实被执行过 ——
  `output/research/tech_route_evidence_proposal_20260920.json` 内 `generated_by = "workbuddy"`（该单 §9），
  `data/theme_tag_evidence.json::records` 31 条（该单 §8）。

## 0. 为什么是 WorkBuddy

`control_plane/registry/POLARIS_BLOCKER_REGISTER.md` 已把本项 owner 定为 WorkBuddy：
`output/`、`data/` 属 **B 侧数据层**，其他席位只登记缺口、不自行采集/修数据/改守卫阈值。
`SYSTEM_ROLE_CONTRACT.md` 同时规定：**控制面槽位 `workbuddy` 仍是 `planned`，没有控制面执行授权；
数据活走日链与已发布任务包。** ⇒ **本卡是「任务包」投递，本身不授予执行权**，
也不授权走那个槽位升权。阶段② 必须另有 kaka 的单独批准。

## 1. 系统目的（本任务只碰哪一层）

北极星是风险受控、可审计的 A 股中短线决策系统。本任务**只**涉及：

- **数据与事实层**：一个被声明为「冻结」的 score 历史来源，其真实语义与声明不符；
- **审计与学习层**：依赖该来源的结论的证据可靠性。

本任务**不**验证策略有效性、不判断选股优劣、不给出买卖建议。
它只回答一个问题：**「这份被当作冻结证据的文件，到底是不是冻结的？」**

## 2. 事实（已实测，WorkBuddy 须独立复现）

被守护来源之一 `data/rec_backfill_topN.csv`（另一个是 `output/paper_ab_picks.csv`）。

| 项 | 冻结记录（2026-09-19 写） | 当前实测 |
|---|---|---|
| size | 5,368,390 | **5,427,864** |
| mtime_ns | 1789306715240673585（≈2026-09-13） | **1790429046741559161（≈2026-09-26 21:24）** |
| md5 | `e7f520b586607794ad6e59747e7ab1d5` | **`9a05801e59c1886dea6086a96b297cdc`** |
| 声明语义 | `mode="strict"`（一次性回填） | —— |
| 日期跨度 | 2024-08-21 ~ 2026-09-11 / 500 日 | **2024-09-03 ~ 2026-09-24 / 500 个不同交易日** |
| 表头 | —— | `trade_date, raw_rank, ts_code, score_v3, fundamental_score_v3, score_eligible_new, …`（7 列） |

### ★ 核心证据：**不是纯追加**（两条独立判据）

1. **前缀判定**：当前文件**前 5,368,390 字节**的 md5 = `537af82e43d822eec6bf688b8635585b`
   ≠ 冻结值 `e7f520b5…` ⇒ 冻结区字节**已被改写**。
2. **日期位置判定（更强，不依赖前缀假设）**：该前缀内**已经包含 2026-09-17 的行**，
   而冻结内容的最后一天是 **2026-09-11**。若为纯追加，前缀只可能停在 09-11。
   ⇒ 只有**前面整段被删除、后续内容前移**才能造成这一现象。

两个判据合起来指向同一结论：**该件是「滚动 500 日窗口」，每日重建并丢弃最旧交易日**
（本次丢弃了 2024-08-21 ~ 2024-09-02 一段）。**它既不是 `strict`，也不是 `append_only`。**

### 复现命令（WorkBuddy 请**独立跑一遍**，不要引用我的数字）

```bash
cd "/Users/kaka/stock 0518/adaptive_factor_search" && .venv/bin/python - <<'PY'
import hashlib, csv, io, pathlib
p = pathlib.Path("data/rec_backfill_topN.csv"); FZ_SIZE, FZ_MD5 = 5_368_390, "e7f520b586607794ad6e59747e7ab1d5"
data = p.read_bytes()
h = hashlib.md5()
with open(p, "rb") as fh:
    n = FZ_SIZE
    while n:
        c = fh.read(min(1 << 20, n));  h.update(c); n -= len(c)
print("prefix_md5 =", h.hexdigest(), "| 冻结 =", FZ_MD5, "| 相同?", h.hexdigest() == FZ_MD5)
rows = list(csv.reader(io.StringIO(data.decode("utf-8", "replace"))))
di = rows[0].index("trade_date")
ds = [r[di] for r in rows[1:] if r and r[di]]
print("列 =", rows[0])
print("数据行 =", len(ds), "| 跨度 =", min(ds), "→", max(ds), "| 不同日数 =", len(set(ds)))
pre = [r[di] for r in csv.reader(io.StringIO(data[:FZ_SIZE].decode("utf-8", "replace"))) if r and r[di]]
print("前缀内最大日期 =", max(pre[1:]), "  ← 若为纯追加，这里应 ≤ 20260911")
PY
```

### 为什么这件事重要

- 该件被 `output/SCORE_HISTORY_EVIDENCE_WARNING.md` 冻结为「排序证据来源」之一；
  一旦它可被静默重写，**任何引用它的历史结论都失去可核验性**。
- 冻结字节**已不可恢复**：`data/` 未纳入 git（`git ls-files data/` = **0 项**），
  `data/recovery/rec_backfill_topN_regenerated_20260927/` 仅 33 KB smoke 残留（非原件）。
  ⇒ **2024-08-21 ~ 2024-09-02 那一段数据已销毁。**
- 直接后果：全仓测试**恒有 2 项失败**
  （`test_ranking_snapshot.py::test_score_history_originals_unchanged`、
  `::test_real_repo_production_files_untouched`），
  且 `POLARIS_BLOCKER_REGISTER.md` 已预言「恒有 2 条失败」并明文**禁止用改 `frozen_*` 值的方式消噪**。

## 3. Task objective

分两阶段。**阶段①（只读，可立即开始）**与
**阶段②（写入，需 kaka 批准，见 §5）**。

### 阶段① 只读取证（无需批准，WorkBuddy 现在就能做）

产出以下三项，全部附**可复现命令 + 原始输出**：

- **A1 写入者定位**：究竟哪个脚本/调度在重建该文件？给出脚本路径、调度配置、调用参数。
  禁止用推断代替证据（register 此前只到「建议由 WorkBuddy 确认写入者与调度」为止）。
  建议起点：`rec_backfill_topN` 的生成方与 `data/recovery/…_regenerated_20260927/` 的现场、
  `run.log`（当前 0 字节）、以及 2026-09-26 21:24 那次写入前后的调度日志。
- **A2 语义定性**：用 A1 的写入者源码**证明**它是滚动窗口还是追加式，并给出窗口长度来源
  （为何恒为 500 日）。
- **A3 下游引用清单**：列出所有把该件作为**证据/输入**的产物与结论（脚本、报告、预注册、
  研究卡），逐条标注 **有效 / 需降级 / 作废**。
  已知约束：`SCORE_HISTORY_EVIDENCE_WARNING.md` §4 已裁定该源与 `paper_ab_picks.csv`
  同日同股仅 **1.3%** 完全一致，且 **禁止裁定哪份更正确、禁止拼接择优**
  ⇒ 预计多数引用应判「不可作为排序证据」，但**必须逐条落实，不得整段放过**。

阶段① 结束时**必须停下**，把 A1/A2/A3 交 kaka 与 Hermes 复核，再决定 D2。

### 阶段② 口径落地（**需 kaka 先批准 D2**）

按 §5 的 D2 裁决执行，并满足 §6 验收条件。

## 4. Explicit non-goals

本任务**不得**：

- 为让测试转绿而修改 `frozen_*` 值、`FROZEN_SCORE_HISTORY`、守卫阈值或断言强度
  （`POLARIS_BLOCKER_REGISTER.md` 明文禁止；这正是本卡要修的那个坏习惯）。
- 删除或弱化 `test_ranking_snapshot.py` 的那 2 个用例。
- 回退或改动 `output/paper_ab_picks.csv` 已于 2026-09-29 落地的 prefix 锚点。
- 裁定 `rec_backfill_topN.csv` 与 `paper_ab_picks.csv` **哪份更正确**，或按日期/股票**拼接择优**。
- 改动**评分数学 / 权重 / 阈值**，不改 `scoring_config.py`，不升 v3.8。
- 触碰 **PIT 链** `output/research/pool_pit/chain.jsonl`（append-only）与池快照
  （2026-10-03 池哈希对账已由 DSH 以 `ce95cbf` 独立闭环，与本任务无关，不要动）。
- 下单、改持仓、改 `dual_account_holdings.json` 的股数/成本。
- 手改 `data/rec_backfill_topN.csv` 的现有数据行来「凑」指纹。
- 依赖控制面 `workbuddy` 槽位升权（该槽位仍是 `planned`）。

## 5. 待裁项 D2（WorkBuddy 出方案，**kaka 定裁**）

阶段① 结束后，从下列方向中给出**建议 + 代价**，由 kaka 选一：

- **D2-① 改写入者为真追加**：停止丢弃最旧交易日，使该件成为真正的历史序列；
  然后按 `paper_ab_picks.csv` 先例以 **prefix 指纹**重冻（原冻结记录保留不改，只新增
  `refrozen_*` 块并显式声明 `residual_gap`：锚点之前的字节不可追溯）。
  ⇒ 救得回未来、救不回已销毁的 2024-08-21~2024-09-02。
- **D2-② 承认滚动窗口，把判据改对**：为该件新增一个**名副其实**的 mode
  （例如 `rolling_window`），其断言必须**可复现且非平凡**，建议至少包含：
  表头逐字不变；窗口天数落在声明区间；**窗口内共享交易日逐行一致**（可比对的部分）；
  并**明文登记「窗口外交易日已销毁、不可交换」**。
  ⇒ 保留现状语义，代价是历史证据永久残缺。
- **D2-③ 两者并行**：先按 ② 如实登记现状（消除假声明），再按 ① 修写入者并重冻。

> ⚠️ **注意一条现存的硬约束冲突，须一并裁掉**：
> `output/SCORE_HISTORY_EVIDENCE_WARNING.md` 头部规定该文件
> 「**不得改写/删除/移动/重新生成**」下表两个原文件。
> 因此**任何**重建/改写入者的动作都触碰该禁令 ⇒ D2-① / D2-③ 必须由 kaka
> **显式**解除该禁令（或限定范围）后才可执行。不得默认视为已授权。

## 6. Success criteria（必须客观可判）

1. A1/A2/A3 三项产出**齐全**，且每条结论都附可复现命令与原始输出（不接受「已确认」式表述）。
2. 该件的**声明与事实一致**：要么它真的变成追加式并据实重冻，要么冻结判据改成能如实描述
   滚动窗口的判据。**不允许**继续保留一个与事实相反的 `strict` 声明。
3. `test_ranking_snapshot.py` 的 2 项**因判据正确而转绿**——而不是被删、被弱化、被改 `frozen_*`。
   全量测试从 `2 failed, 916 passed` 变为对应结果；若判据变为更严谨（例：新增共享区间逐行比对），
   用例数可增加，但**不得减少断言**。
4. 下游引用清单落盘，且 `output/SCORE_HISTORY_EVIDENCE_WARNING.md` 以 **append-only** 方式
   追加本次对账结论（不改写既有内容）。
5. 全过程留痕：改了哪些文件、依据是什么、如何回滚，一处不漏。

## 7. Mandatory stage gates

| 门 | 内容 | 未过则 |
|---|---|---|
| 门① | 阶段① 只读，**零写入**（除本卡允许的登记文件） | 不得进入阶段② |
| 门② | D2 已由 kaka 明确选定 | 不得改写入者 / 不得改判据 |
| 门③ | 若选 D2-① 或 D2-③：`SCORE_HISTORY_EVIDENCE_WARNING.md` 的「禁止重新生成」禁令已被显式解除 | 不得重建文件 |
| 门④ | 改动后全量测试实跑，且**断言未减少** | 不得宣称完成 |

## 8. Stop conditions（立即停下并上报）

- A1 发现写入者是**另一个受保护流程**（例如日链 `daily_core.py` 或某个已发布任务包）⇒
  改它属生产调度变更，**必须**回到 kaka 重新定级，不得自行改。
- A3 发现**有已发布结论依赖该件**且会因此失效 ⇒ 停下，先把失效面报清，不要顺手改结论。
- 任何一步需要写入 `/data/` 或 `output/` 中**被守护的文件**而尚无 kaka 批准 ⇒ 停下。

## 9. Evidence handover（DSH 侧已完成的证据，可直接复用）

| 证据 | 位置 |
|---|---|
| 池哈希对账（已闭环，仅作背景，**勿动**） | `control_plane/registry/POOL_HASH_RECONCILIATION_20261003.md` |
| 本次全量测试与两项独立根因更正 | `/Users/kaka/stock-selector/docs/Polaris全量测试_20261005.md`（§八 修复结果、**§九 本卡证据出处**） |
| blocker 原文与「不得做的事」 | `control_plane/registry/POLARIS_BLOCKER_REGISTER.md` |
| 冻结声明与被冻结来源 | `output/SCORE_HISTORY_EVIDENCE_WARNING.md` |
| 冻结实现（判据代码） | `bias_warning.py::FROZEN_SCORE_HISTORY` / `score_history_fingerprints()` |
| 失败用例 | `test_ranking_snapshot.py:129`、`:586` |

## 10. Rollback

- 阶段① 纯只读，无需回滚。
- 阶段② 的每一处改动都必须可单独回滚：判据代码走 git；`output/`、`data/` 未纳入 git
  ⇒ **改前先留字节级备份**（参照 `data/recovery/` 现有约定），并在回执中写明备份路径。
- `output/SCORE_HISTORY_EVIDENCE_WARNING.md` 只追加，回滚方式为「追加一条作废说明」，
  **不得删除已追加内容**。

## 11. Next allowed action

**阶段① A1（定位写入者）** —— 只读，可立即开始，无需批准。
完成 A1/A2/A3 后写回执并**停下**等 D2 定裁。
