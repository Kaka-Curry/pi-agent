# POOL_HASH 对账与冻结加固 · 20261003

- **状态**：已裁决并落地（2026-10-05）
- **授权**：Kaka（2026-10-05 复核后授权重钉）
- **执行**：DSH (agent)
- **任务类别**：D（治理冻结口径变更）
- **关联**：`POOL_MIGRATION_20260920_193to195.md`、`control_plane/receipts/POLARIS-ROLE-REALIGN-V1_receipt.md`、`data/universe_migration_status.json`

---

## 1. 现象

全量测试 **910 collected / 886 passed / 24 failed**。24 个失败横跨 5 个文件，
但只有 **1 个根因**：

```
universe.py 的文件 md5 = 2611eea3595cd6cdae9288fba09731d3   （活值，mtime 2026-10-03 07:39:33）
pool_snapshot.MANAGED_POOL_HASH = ede6b6f46678847149e94dfee989c6a2 （钉值，2026-09-20 写入）
```

两者不等 ⇒ `assert_universe_hash` 抛错 ⇒ 所有依赖 `pool_snapshot` 的用例（含 fixture）连带失败。
表现为「24 个分散失败」，真因被埋。

## 2. 关键判据：这是**非成分**改动

不能只比 md5。真正决定「池有没有被换掉」的是**成分指纹**，不是文件字节：

| 指纹 | 层 | 值 |
|---|---|---|
| `roster_hash`（活） | 成分 | `a8e6744621180ae347419afe4b1b291487d64bde120338928c95e3057941f5e7` |
| `roster_hash`（PIT 链末条 `POOLSNAP-20260930`） | 成分 | `a8e6744621180ae347419afe4b1b291487d64bde120338928c95e3057941f5e7` ← **逐字相同** |
| `pool_hash`（活文件 md5） | 文件 | `2611eea3…` |
| `pool_hash`（钉值） | 文件 | `ede6b6f4…` |

独立复核对账（以 `POOLSNAP-20260918`（193）为基线）：

```
活成员 195 == 193 基线 ∪ {300661.SZ 圣邦股份, 603156.SH 养元饮品}
意外新增：无        意外删除：无
同成员简称差异：仅 300223.SZ 北京君正 → 君正股份
```

⇒ **成分零变化**。2026-10-03 那次改动只有：一处简称更正 + 一处注释。

**结论：这不是「池变了要不要盖章」，而是冻结点钉错了对象。**

## 3. 根因：冻结点设计缺陷

原设计把 `md5(universe.py)` 当作唯一的池冻结指纹，而 md5 对**任何**字节改动都敏感
（包括简称、注释、格式）。后果：

1. 一处行政性改字 → 24 个测试失败；
2. 失败分散在 5 个文件 → 真因难辨；
3. 产生「为了绿测试而重钉 hash」的压力 → 守卫的语义被逐步侵蚀（重钉一次，冻结就松一分）。

## 4. 处置：双层冻结

| 层 | 常量 | 吃什么 | 语义 | 变更处置 |
|---|---|---|---|---|
| **成分层（权威）** | `pool_snapshot.MANAGED_ROSTER_HASH` | 成员代码集合 | 抗行政性改字；**与 PIT 链末条 `roster_hash` 必须逐字相同** | 一变即为**真池变更** → 人工对账，**禁止**直接重钉 |
| **文件层（完整性）** | `pool_snapshot.MANAGED_POOL_HASH` | 整文件字节 | 字节敏感，防静默替换 | 每次改 `universe.py` 都对账后**显式重钉**，并附 roster 未变的证据 |

判定顺序（**不可颠倒**）：先看成分层是否变 → 未变=非成分改动，可重钉；变了=真池变更，走对账。

## 5. 重钉清单

**已重钉（活声明，必须指向当前值）**

| 文件 | 字段 |
|---|---|
| `pool_snapshot.py` | `MANAGED_POOL_HASH`（+ 新增 `MANAGED_ROSTER_HASH`） |
| `bias_warning.py` | `POOL_HASH_LIVE` |
| `data/universe_migration_status.json` | `candidate.universe_py_md5`（+ 新增 `hash_reconciliation_20261003`） |
| `universe_guard.py` | docstring 受管值 |
| `output/research/universe_beta_decompose_20260919/universe.json` | `pool_hash`（+ `_migration_20261003`） |
| `output/research/universe_beta_decompose_20260919/manifest.json` | `pool_hash_expected`（+ `_migration_20261003`） |
| `output/research/universe_beta_decompose_20260919/run_experiment.py` | `EXPECTED_POOL_HASH` + docstring |
| `data/theme_tag_evidence.json` | `_README` 中标注「当前」的值 |

> 实验目录三处属 **guard 输入声明**，不是结果出处。此做法沿用 pi agent 在
> `_migration_20260920.note` 里确立的机制：只更新声明使其可通过前置校验，
> **结果文件（summary/report/daily）一律不动**，属历史事实。

**刻意不改（改写即伪造审计痕迹）**

- 历史回执与迁移文档：`POOL_MIGRATION_20260920_193to195.md`、`WORKBUDDY_RESEARCH_TASK_L1_20260920.md`、
  `control_plane/receipts/POLARIS-ROLE-REALIGN-V1_receipt.md`、`control_plane/registry/POLARIS_BLOCKER_REGISTER.md`
- `output/research/pool_pit/chain.jsonl`（**append-only PIT 链**）与 `CHANGELOG.md`
- `output/logs/*`、`*.bak`、`scratch/*`
- `manifest.json::_migration_20260920.new_pool_hash` —— 历史审计事实

## 6. 测试层修正（防复发）

| 动作 | 说明 |
|---|---|
| 去掉 4 处硬编码 md5 | `test_ranking_snapshot.py`、`test_ranking_pit_monitor.py`、`test_universe_beta_decompose.py`×2 → 统一引用 `MANAGED_POOL_HASH` |
| 历史值改为**钉死字面量** | `test_universe_beta_decompose.py::test_manifest_hash_stable` 原先把**历史审计事实** `_migration_20260920.new_pool_hash` 也钉在活常量上 —— 那是错的：非成分改动会迫使历史记录「漂移」成新值，审计链失真。现钉死 `ede6b6f4…`（更强，防事后篡改），只有**最新一次**迁移块跟随活值。 |
| 新增单点守护 `test_pool_hash_freeze.py` | 8 个用例：两层各自自洽 + 与 PIT 链对齐 + 活常量跨模块一致 + 对账留痕 + **防字面量再扩散的回归守卫** |

## 7. 验证

```bash
.venv/bin/python -m pytest -q --tb=no -rf      # 期望：24 failed → 0 failed
.venv/bin/python -m pytest -q test_pool_hash_freeze.py
.venv/bin/python -c "import pool_snapshot as ps; print(ps.file_md5('universe.py')==ps.MANAGED_POOL_HASH)"
```

## 8. 回滚

```bash
git revert <本次提交>          # 改动集中在 8 个文件 + 1 个新测试 + 本记录
```

未触碰：PIT 链、评分数学/权重/阈值、`total_score`/`score_v3` 合并关系、台账原始行、买卖清单。
