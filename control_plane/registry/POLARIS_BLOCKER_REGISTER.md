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

---

## 附：2026-09-29 A-1b `revision` 语义独立复核（**候选**，尚未定为 blocker）

来源：`control_plane/reports/POLARIS_A1B_REVISION_VERIFICATION_20260929.md`（14,519 B / 只读复核件）。
方法：18 卡逐卡键枚举 + `control_plane/**/*.py` 全量扫描（35 文件）+ 两契约件逐字节哈希 + `git log` 定因。**本件只登记，不修复。**

| 候选 | 内容 | 定级 | 为何尚未登记为 blocker |
|---|---|---|---|
| CAND-08 | **契约层同时声明两个派发入口**：`contracts/hermes_bridge_task.schema.json` 的 `x-control-plane.dispatch_entrypoint = "task_dispatcher.dispatch_card"`，与 A-1c FINAL 定裁「`runtime/polaris_queue_runner.py` 为唯一受控 dispatcher path」冲突。**A-1b 的 `change_plan[1]` 正要修改同一文件** ⇒ 不对齐则会把 A-1c 定裁在契约层抹掉。 | **WARN→高** | 尚无双入口实际并存（现网只有 `polaris_queue_runner` 在跑）；属**落地 A-1b 时的同批对齐项**，建议并入 `change_plan[1]`，不单独开卡。 |
| CAND-09 | **A-1b DRAFT 自身 `pending_owner_rulings` 残块**：仍列 R-A1b-1…4 四问，而同文件 `owner_rulings_incorporated` 已标 4 条全部裁定（2026-09-27）。两块自相矛盾 ⇒ 下游（含 B-3 挂起条件）会误判「仍缺 4 条裁决」。 | **WARN** | 属草案内部残留，随 A-1b 新 revision 一并清理；不改既有件（只增不改）。 |

**同批事实更正（草案记值已过期，勿再引用）**

| 事实 | 草案记 | 2026-09-29 实测 | 定因 |
|---|---|---|---|
| F-6 代码消费者 | 0 命中 | **1 命中**（`runtime/check_lifecycle_canonicalization_readonly.py:273`，只读） | A-1a 产物后于起草时点 |
| F-7 工具快照 | 148 行 / 5,360 B / `325df128…5ccd9` | **158 行 / 6,087 B / `76ea4a19…9165f`**；且**冻结已落地**（`authorization_write='forbidden_by_owner_decision_20260928'`） | 提交 `e3bf47a`（主人 2026-09-28 裁定甲） |
| F-12 旁注 | 「另 15 张…在 completed/」 | **应为 9**（与同卡 F-13 的 True 10−1 自洽）| 草案内部笔误 |
| F-13 授权分布 | True 10 / False 8 | **True 13 / False 5**（completed 9 + executing 3 + ready 1）| 提交 `e202a9b`（主人逐字「追认授权」） |

**净影响**：A-1b 实施面**缩小 1 项**（`change_plan[7]` 冻结改动已由 `e3bf47a` 完成，A-1b 只需补回归断言）；清点数字须更正 1 处、事实须更正 4 条、新发现须并入 2 条。设计本体（`revision_model` / payload 子集口径 / `legacy_handling` / `revision_authority`）**未被漂移触及**。
