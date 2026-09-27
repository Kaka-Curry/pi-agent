# POLARIS BLOCKER REGISTER

只增式登记。**本文件只记录，不修复**：每条 blocker 的证据、根因、界内界外的处置边界与 owner。
登记不等于授权处置；各条的"不修理由"是刻意的，不因登记而失效。

---

## BLOCKER-01 — B 侧自产文件被持续写入，冻结指纹守卫报警并外溢到测试层

- **登记日期**：2026-09-27
- **登记人**：Hermes（监理）
- **状态**：**未解除（OPEN）**
- **定级**：BLOCKER（原因见"影响"）

### 现象

`adaptive_factor_search`（B 仓）根目录测试全量跑批实测：

```
2 failed, 818 passed, 4 warnings in 33.29s        # 2026-09-27 实测（PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -m pytest -p no:cacheprovider -o addopts= -q）
FAILED test_ranking_snapshot.py::test_score_history_originals_unchanged
FAILED test_ranking_snapshot.py::test_real_repo_production_files_untouched
```

注：失败文件 `test_ranking_snapshot.py` 位于**仓库根**，不在 `tests/` 下 —— 因此统计"控制面信封测试"（`tests/`）时会**看不见**这 2 条失败。

### 根因（已实测确证）

1. 该守卫以**冻结三元组**判定：`test_ranking_snapshot.py:586` 处

   ```python
   for f in bw.score_history_fingerprints(ROOT):
       assert f["unchanged"] is True
   ```

   比对项为 `md5/frozen_md5`、`size/frozen_size`、`mtime_ns/frozen_mtime_ns`（同族断言见 `:130-132`）。

2. 被守护的路径**被 gitignore**，因此漂移对 git 不可见：

   ```
   .gitignore:14  output/        → output/tail_buy_ledger.csv
   .gitignore:14  output/        → output/paper_ab_picks.csv
   .gitignore:13  /data/         → data/rec_backfill_topN.csv
   ```

3. ⇒ **`git status` 报干净，不等于被守护的产物没有变**。这是本条最易被误判之处：两次实测中 `git status --porcelain output/ data/` 均为**空**，而指纹守卫仍然失败。

### 证据（实测值）

| 文件 | 字节 | sha256（前 16） | mtime(epoch) |
|---|---|---|---|
| `output/tail_buy_ledger.csv` | 48,784 | `fa98ca314aaa64d7` | 1790293277 |
| `output/tail_buy_scoreboard.md` | 3,553 | `4f209a347a22fbd8` | 1790293277 |
| `data/rec_backfill_topN.csv` | 5,427,864 | `c69485b4d74c2b1d` | 1790429047 |
| `output/paper_ab_picks.csv` | 17,170,127 | `72e475d296e74e36` | 1790157950 |

对照：同一测试内 `universe.py` 的 md5 断言**通过**（`ede6b6f46678847149e94dfee989c6a2`）—— 说明并非全仓失真，而是**产物目录**在动。

### 影响

1. 全仓测试恒有 2 条失败，**非任何单卡回归**。任何按"全仓是否全绿"判断工作质量的流程都会误判。
2. 汇报纪律已被迫分化：**"控制面 `tests/` 结果"与"业务数据指纹前置失败"必须分开陈述**，不得混为一谈。
3. 该写入是**活的**（非一次性历史偏移），会持续生产噪声。

### 不修理由（刻意）

`output/`、`data/` 属于 **B 侧数据层**。按主人 2026-09-22 三方职责裁定：**WorkBuddy = 数据获取 / 补齐 / 落盘 / PIT 维护**；**Hermes = 只读建模、评分、稳健性、报告，不碰数据工程**。因此 Hermes 只登记缺口与采集计划，**不自行采集、不修数据、不改守卫阈值、不冻结快照**。

### Owner 与建议动作

- **Owner**：WorkBuddy
- **建议**：由 WorkBuddy 确认 `output/tail_buy_*.{csv,md}` 等产物的写入者与调度，并把"产物目录可漂移"与"冻结指纹守卫"的口径对齐（要么守卫改判据，要么写入落盘时留痕）—— **两条都属数据工程侧，Hermes 不实施**。
- **不得做的事**（防止用错误方式"消噪"）：不得为让测试转绿而更新 `frozen_*` 值、不得修改守卫阈值、不得改动被守护的数据文件。

---

## 附：本轮只读 sweep 新发现（**候选**，尚未定为 blocker）

来源：`control_plane/reports/task_admission_sweep_20260927T181721.json`（15,600 B / `bcbe2fbc0bbd61566bf6e97f2b81ad2ef489840daa1fcedb902addc300388d00`），三方对照见 `control_plane/reports/POLARIS_CONTRACT_DISK_CARD_RECONCILIATION_20260927.md`。

| 候选 | 内容 | 条数 | sweep 定级 | 为何尚未登记为 blocker |
|---|---|---|---|---|
| CAND-01 | `executing` 不在契约 `canonical_statuses`（3 张活跃卡） | 3 | BLOCKER | 需先选口径（见 P4 报告 §5 甲/乙/丙）；处置须由这 3 张卡的 owner 实施，Hermes 不改他人卡事实。 |
| CAND-02 | `ready` 被持久化，与契约 `derived_scheduler_views.ready.durable_status=false` 冲突（1 张卡：`POLARIS-EXECUTION-AGENT-ENVELOPE-V1`） | 1 | BLOCKER | 主人 2026-09-27 已明示知悉并接受（保持 `ready` + 不迁 lane + 只追加处置登记）；属**已知并接受的偏差**，非未知故障。 |
| CAND-03 | `COMPLETED` 大小写不合 canonical | 5 | WARN | 纯拼写，语义无歧义；未观测到任何消费方因此误判。 |
| CAND-04 | 活跃卡缺 `authorization` 块 | 4 | WARN | 均为授权制度建立前入 lane 的历史卡，非当前派发行为。 |
| CAND-05 | `execution_agent` 越受控词汇（`Claude Code`/`Perplexity`/`perplexity`） | 6 | WARN | 全部在 `completed/`；受控词汇由本卡（2026-09-27）引入，不追溯历史卡。 |
| CAND-06 | `allowed_paths` 越信封（`output/audit/`、`.venv/`、`requirements.txt`、`pyproject.toml`） | 5 | WARN | 信封为后置治理模型，历史卡按旧口径授权。 |
| CAND-07 | lane 内非卡残留：`.json.promoted`×3、`.DS_Store`×2 | 5 | WARN | `.promoted` 为提升后未清原件（`CONTROL-PLANE-P1-AGENT-SLOT-SCHEMA` 同名存在于 3 个 lane）；清理属归档治理，须先定口径。 |
