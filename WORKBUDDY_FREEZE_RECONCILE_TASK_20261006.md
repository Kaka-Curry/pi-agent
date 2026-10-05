# WorkBuddy 任务单 · 冻结 score 来源「口径 vs 事实」对账（**WB-SCOREHIST-FREEZE-RECONCILE**）

> 下达：Kaka（2026-10-06 指令「写个 workbuddy，让它来修」）　|　整理：DSH (agent)　|　执行：WorkBuddy
> 关联：`control_plane/active/WB-SCOREHIST-FREEZE-RECONCILE.md`（完整治理依据与门禁，**必读**）
> 　　　`control_plane/queue/inbox/20261006-073643__WB-SCOREHIST-FREEZE-RECONCILE__INBOX.md`（队列投递记录）
> 　　　`output/SCORE_HISTORY_EVIDENCE_WARNING.md`（冻结声明原文）　|　`bias_warning.py::FROZEN_SCORE_HISTORY`（判据代码）
> 　　　`control_plane/registry/POLARIS_BLOCKER_REGISTER.md`（本项的 owner 与「不得做的事」）
> 目标：一份被声明为**冻结**的 score 历史来源，实测其真实语义与声明**相反**。
> 　　　把「声明」与「事实」对齐，并清点因此失去可核验性的下游引用。

---

## 0. 为什么做这件事（一句话）

全仓测试**恒有 2 项失败**（`test_ranking_snapshot.py::test_score_history_originals_unchanged`、
`::test_real_repo_production_files_untouched`），原因是 `data/rec_backfill_topN.csv`
被冻结为 `mode="strict"`（**一次性回填、字节级不可变**），但它**其实是滚动 500 日窗口**，
会每日丢弃最旧交易日 —— 声明与事实相反。

**关键认知**：这不是「测试红了要修绿」。真正的问题是——
**一份被当作历史证据的文件，实际每天都在变，而且已经在销毁旧数据。**
所以**禁止**用「更新 `frozen_*` 值」的方式消噪（`POLARIS_BLOCKER_REGISTER.md` 明文禁止），
那等于给一个正在漂移的证据源盖章。

**这不是**选股任务、不是调参任务、不是评分改进任务。它只回答一句话：
**「这份被当作冻结证据的文件，到底是不是冻结的？」**

---

## 1. 硬约束（违反即作废，逐条自检）

| # | 约束 |
|---|---|
| 1 | **阶段① 只读**：不得写入任何数据文件（`data/`、`output/` 下的既有文件一律不改），只写本单 §4 指定的**新**交付文件 |
| 2 | 🔴 **禁止用改指纹的方式消噪**：不得修改 `frozen_size` / `frozen_mtime_ns` / `frozen_md5` / `FROZEN_SCORE_HISTORY`、不得放宽 `bias_warning.py::score_history_fingerprints()` 的判据、不得删除或弱化 `test_ranking_snapshot.py` 的那 2 个用例（**这是本项存在的头号禁令**） |
| 3 | 🔴 **禁止禁用/删除数据源**：`data/rec_backfill_topN.csv`、`data/rec_backfill_picks.csv`、`data/rec_backfill.json`、`output/paper_ab_picks.csv`、`replay_attribution.json` —— 沿用 2026-09-20 任务单 §1 第 5 条。**不得**用「把它拉黑」来交差 |
| 4 | **不得手改** `data/rec_backfill_topN.csv` 的现有数据行来「凑」指纹 |
| 5 | **不得裁定** `rec_backfill_topN.csv` 与 `output/paper_ab_picks.csv` **哪份更正确**，也**不得**按日期/股票**拼接择优**（`SCORE_HISTORY_EVIDENCE_WARNING.md` §4） |
| 6 | **不得触碰**：PIT 链 `output/research/pool_pit/chain.jsonl`（append-only）、池快照 POOLSNAP/RANKSNAP、`universe.py`。注：`universe.py` 现由 `pool_snapshot.MANAGED_POOL_HASH` 冻结为 **`2611eea3595cd6cdae9288fba09731d3`**，**改一个字符即触发** `UniverseHashMismatch`，会炸掉池快照与观察期日链 |
| 7 | **不得改评分**：不碰 `scoring_config.py`、不改权重/阈值、不升 v3.8、不合并 `total_score` 与 `score_v3` |
| 8 | **不得下单/改持仓**：不出现买入/卖出/加仓/减仓/清仓/目标价/仓位建议；不手改 `dual_account_holdings.json` 的股数与成本 |
| 9 | **阶段② 未获批准不得开始**：见 §7，口径变更需 Kaka 先定裁 |
| 10 | 结果**只增不删**：`output/SCORE_HISTORY_EVIDENCE_WARNING.md` 只能**追加**，不得改写既有内容 |

---

## 2. 事实与判据（已实测；**请你独立复现后再采信**）

### 2.1 冻结声明 vs 当前实测

| 项 | 冻结记录（2026-09-19 写入） | 当前实测 |
|---|---|---|
| size | 5,368,390 | **5,427,864** |
| mtime_ns | 1789306715240673585（≈2026-09-13） | **1790429046741559161（≈2026-09-26 21:24）** |
| md5 | `e7f520b586607794ad6e59747e7ab1d5` | **`9a05801e59c1886dea6086a96b297cdc`** |
| 声明语义 | `mode="strict"`（一次性回填） | —— |
| 日期跨度 | 2024-08-21 ~ 2026-09-11 / 500 日 | **2024-09-03 ~ 2026-09-24 / 500 个不同交易日** |

### 2.2 ★ 两条独立判据：**不是纯追加**

1. **前缀判定**：当前文件**前 5,368,390 字节**的 md5 = `537af82e43d822eec6bf688b8635585b`
   ≠ 冻结值 `e7f520b5…` ⇒ 冻结区字节**已被改写**。
2. **日期位置判定（更强）**：该前缀内**已经含有 2026-09-17 的行**，而冻结内容最后一天是 **2026-09-11**。
   若为纯追加，前缀只可能停在 09-11。
   ⇒ 只有**前面整段被删除、后续内容前移**才能造成此现象。

⇒ 该件是**滚动 500 日窗口**：每日重建并丢弃最旧交易日（本次丢弃了 2024-08-21 ~ 2024-09-02）。
**它既不是 `strict`，也不是 `append_only`。**

### 2.3 请独立复现（逐字跑，**不要引用上面的数字**）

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

### 2.4 为什么严重

- 该件被 `output/SCORE_HISTORY_EVIDENCE_WARNING.md` 冻结为「排序证据来源」之一；
  一旦它可被静默重写，**任何引用它的历史结论都失去可核验性**。
- 冻结字节**已不可恢复**：`data/` 未纳入 git（`git ls-files data/` = **0 项**），
  `data/recovery/rec_backfill_topN_regenerated_20260927/` 仅 33 KB smoke 残留（非原件）。
  ⇒ **2024-08-21 ~ 2024-09-02 那一段数据已销毁。**
- `POLARIS_BLOCKER_REGISTER.md` 早已预言「全仓测试**恒有 2 条失败**」并禁止改指纹消噪 —— 本次结果与之逐条吻合。

---

## 3. 你的任务

> ⚠️ 你很可能会**有选择地执行**（2026-09-20 那单的 §4 交付物至今缺失，只有 §8/§9 落地）。
> 所以本单把**阶段① 定为唯一必须完成项**，阶段② 未获批准不得开始、也不算你未完成。

### 阶段① 只读取证（**本单必须完成项**，无需批准，现在就能做）

三项产出，全部附**可复现命令 + 原始输出**：

- **A1 写入者定位** —— 到底哪个脚本/调度在重建该文件？给出脚本路径、调度配置、调用参数、
  以及 2026-09-26 21:24 那次写入的来源。
  **禁止用推断代替证据**（blocker register 此前只到「建议由 WorkBuddy 确认写入者与调度」为止）。
  建议起点：搜索 `rec_backfill_topN` 的生成方；`data/recovery/…_regenerated_20260927/` 现场（含 0 字节 `run.log`）；
  该时间点前后的调度日志。
- **A2 语义定性** —— 用 A1 的写入者**源码**证明它是滚动窗口还是追加式，并说明**窗口长度为何是 500 日**
  （硬编码？配置？滚动天数常量？）。
- **A3 下游引用清单** —— 列出所有把该件作为**证据/输入**的产物、报告、脚本、研究卡、预注册，
  逐条标注 **有效 / 需降级 / 作废**。
  已知约束：`SCORE_HISTORY_EVIDENCE_WARNING.md` §4 已裁定该源与 `paper_ab_picks.csv`
  同日同股仅 **1.3%** 完全一致，且禁止裁定谁更正确、禁止拼接 ⇒ 预计多数应判「不可作为排序证据」，
  但**必须逐条落实，不得整段放过**。

### 阶段② 口径落地（**需 Kaka 先定裁 §7 的 D2**；未获批不得开始）

---

## 4. 交付物（两个文件，都在 `output/research/`）

### 4.1 机器可读：`output/research/score_source_freeze_reconcile_20261006.json`

至少包含（**字段草图，非可直接解析的 JSON**）：

```
schema            : "SCORE_SOURCE_FREEZE_RECONCILE/v1"
as_of             : 实测日期（ISO）
subject           :
  path            : "data/rec_backfill_topN.csv"
  frozen          : {size, mtime_ns, md5, declared_mode}
  observed        : {size, mtime_ns, md5, n_rows, n_distinct_days, date_min, date_max}
  verdict         : "ROLLING_WINDOW" | "APPEND_ONLY" | "UNDETERMINED"
  evidence        : [ {kind, command, output, interpretation}, ... ]
writer            :
  script_path     : 
  scheduler       : 
  invocation      : 
  window_length   : {value: 500, source: "..." }
  evidence        : [ ... ]
downstream_citations : [
  { path, kind, uses_as, verdict: "VALID"|"DEGRADE"|"VOID", reason } ...
]
unresolved        : [ ... ]   # 查不到的，写 UNKNOWN + reason，不得推测补位
proposed_d2       : "D2-1" | "D2-2" | "D2-3"
d2_rationale      : 
d2_cost           : 
```

### 4.2 人读：`output/research/score_source_freeze_reconcile_20261006.md`

写清：结论、判据、写入者是谁、被销毁的区间、下游影响面、你的 D2 建议与代价。
**不得**出现交易措辞、不得出现「已批准 / 建议晋升」类表述。

---

## 5. 验收自检（交回前逐条打勾）

- [ ] 已**独立复现** §2.3 的命令，并把**原始输出**贴进交付物（不引用本单数字）
- [ ] A1 给出写入者的**脚本路径 + 调度配置 + 调用参数**（不是「可能是某个脚本」）
- [ ] A2 用源码证明语义，并说明窗口 500 日的来源
- [ ] A3 的下游清单**逐条**给了 `VALID / DEGRADE / VOID`，无「整段放过」
- [ ] 查不到的项显式写 `UNKNOWN` + `reason`，**未推测补位**
- [ ] 全文**无**买入/卖出/加仓/减仓/清仓/目标价/仓位建议
- [ ] 全文**无**「已批准 / 建议晋升 / 建议纳入」类表述
- [ ] **未**修改任何 `frozen_*` 值、**未**改动 `bias_warning.py` 判据、**未**动那 2 个测试用例
- [ ] **未**禁用/删除任何数据源（含 §1 第 3 条那五个）
- [ ] **未**写入 `data/`、`output/` 下的既有文件（只新增 §4 的两个文件）
- [ ] **未**触碰 PIT 链、池快照、`universe.py`、评分配置、持仓
- [ ] 末尾附「本次未查到的 + 原因 + 建议的下一步查法」

---

## 6. ⚠️ 不必做的事 / 禁止的做法

| 别做 | 为什么 |
|---|---|
| 把 `frozen_*` 改成实测值让测试变绿 | `POLARIS_BLOCKER_REGISTER.md` 明文禁止；这等于给漂移的证据源盖章，是本项存在的头号禁令 |
| 把 `mode` 从 `strict` 直接改成 `append_only` | **事实错误**：它不满足 append-only（前缀已被改写）。写错判据比不写更糟 |
| 把该数据源拉黑/删掉 | §1 第 3 条明文禁止；数据有它的正常用途，问题在**声明**而不在文件存在 |
| 重建该文件来「修好」它 | 🔴 触碰 `SCORE_HISTORY_EVIDENCE_WARNING.md`「不得改写/删除/移动/重新生成」的禁令 ⇒ **需 Kaka 显式解除**（见 §7） |
| 顺手去动池哈希 / `universe.py` | 池哈希已于 2026-10-05 由 DSH 以 `ce95cbf` 独立闭环，**与本单无关，勿动** |
| 顺手改评分、调参、给选股结论 | 不属本单范围 |

---

## 7. 需要 Kaka 定裁的一项：**D2**

你给出建议 + 代价，**Kaka 选一**；未选之前不得进入阶段②。

- **D2-① 改写入者为真追加**：停止丢弃最旧交易日，使之成为真正的历史序列；然后按
  `output/paper_ab_picks.csv` 先例以 **prefix 指纹**重冻（原冻结记录**保留不改**，只新增 `refrozen_*` 块，
  并显式声明 `residual_gap`：锚点之前的字节不可追溯）。
  ⇒ 救得回未来，**救不回**已销毁的 2024-08-21~2024-09-02。
- **D2-② 承认滚动窗口，把判据改对**：新增一个**名副其实**的 mode（如 `rolling_window`），其断言必须
  **可复现且非平凡**：建议至少含 表头逐字不变 / 窗口天数落在声明区间 / **窗口内共享交易日逐行一致** /
  并**明文登记「窗口外交易日已销毁、不可交换」**。⇒ 保留现状语义，代价是历史证据永久残缺。
- **D2-③ 两者并行**：先按 ② 如实登记现状（消除假声明），再按 ① 修写入者并重冻。

> 🔴 **一并裁掉的硬约束冲突**：`output/SCORE_HISTORY_EVIDENCE_WARNING.md` 头部规定这两个原文件
> 「**不得改写/删除/移动/重新生成**」。因此**任何**重建或改写入者的动作都触碰该禁令
> ⇒ **D2-① / D2-③ 需 Kaka 显式解除（或限定范围）后方可执行**。不得默认视为已授权。

---

## 8. 完成后的可见结果（验收锚点）

- 该件的**声明与事实一致**（要么真成了追加式并据实重冻，要么冻结判据能如实描述滚动窗口）；
- `test_ranking_snapshot.py` 的那 2 项**因判据正确而转绿**（不是被删/弱化/改指纹）；
  全量测试从 `2 failed, 916 passed` 变为对应结果，**断言数不得减少**；
- 下游引用清单落盘，并以 **append-only** 方式追加进 `output/SCORE_HISTORY_EVIDENCE_WARNING.md`。

---

## 9. 你的第一步

**阶段① A1（定位写入者）** —— 只读，无需批准，现在就能开始。
A1/A2/A3 完成后写交付物并**停下**等 D2 定裁，不要自行进入阶段②。
