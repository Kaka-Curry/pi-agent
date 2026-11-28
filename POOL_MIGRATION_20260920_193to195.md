# 池迁移记录：193 → 195（2026-09-20）

> **性质**：治理变更留痕（append-only 记录，不修改任何既有冻结产物）。
> **触发**：用户 2026-09-20 指示 —— `300661.SZ 圣邦股份` 与 `603156.SH 养元饮品` 不在池，加入池并下载相关数据。
> **授权**：用户明确确认「同意 193 → 194，并授权更新 `MANAGED_POOL_HASH` / `EXPECTED_MEMBER_COUNT`
> 与 8 处耦合点、以及 2 个只读 BIAS_WARNING 与新 hash 的一致性说明」。

---

## 1. 变更内容

| 项 | 变更前 | 变更后 |
|---|---|---|
| `universe.py::STOCK_NAME_MAP["300661.SZ"]` | 不存在 | `圣邦股份` |
| `CANDIDATE_STOCKS` 条目数 | 193 | **195**（两步：193→194→195） |
| `universe.py` md5 | `d68ea7bc304b2302ecad03a5abb0f9dd` | **`ede6b6f46678847149e94dfee989c6a2`**<br>（193→194 中间值 `82fb30ca468cbdb3ddf079b6ca399f2f`） |
| `STOCK_THEME_TAGS["300661.SZ"]` | — | `["模拟芯片", "半导体", "国产替代"]` |

**新增标的（两步）**

| 步 | 代码 | 名称 | 行业 | 板块 | 主题标签 |
|---|---|---|---|---|---|
| 1 | `300661.SZ` | 圣邦股份 | 半导体 | 创业板 | 模拟芯片 / 半导体 / 国产替代 |
| 2 | `603156.SH` | 养元饮品 | 软饮料 | 沪主板 | 软饮料 / 植物蛋白饮料 / 消费 |

迁移链：`193 --(+300661.SZ)--> 194 --(+603156.SH)--> 195`

---

## 2. 数据下载结果（已执行）

| 文件 | 变更前 | 变更后 |
|---|---|---|
| `data/input_data.csv` | 200,936 行 / 193 只 | **203,222 行 / 195 只** |
| `data/input_data_with_factors.csv` | 193 只 | **195 只** |
| `data/input_data_enriched.csv` | 193 只 | **195 只** |
| `output/pool_sync.json` | pool_size 193 | **pool_size 195**（两次 backfill 各 1 只 + 增量） |
| `300661.SZ` 覆盖 | — | **1,143 行 / 2022-01-04 ~ 2026-09-18**，最新收盘 125.13 |
| `603156.SH` 覆盖 | — | **1,143 行 / 2022-01-04 ~ 2026-09-18**，最新收盘 44.50 |

**执行入口**（均为项目 B 既有生产脚本，未改动）：
```bash
python script_0_download_daily.py          # 回补 1 只 + 增量 193 只
python script_0a_calculate_factors.py      # 重建因子面板 → 194 只
python add_technical_indicators.py         # 重建 enriched 面板 → 194 只
```

**未下载**：`300661.SZ` 在**项目 A** DataStore（全 A `daily`/`daily_basic`）中**此前已有全历史**
（`daily` 1,758 行 / 2017-06-06 ~ 2026-09-17）→ 网页取价不依赖本次下载。

---

## 3. 同步更新的 8 处硬耦合点

| # | 位置 | 变更 |
|---|---|---|
| 1 | `pool_snapshot.py::MANAGED_POOL_HASH` | → `ede6b6f46678847149e94dfee989c6a2`（附迁移注释） |
| 2 | `pool_snapshot.py::EXPECTED_MEMBER_COUNT` | `193` → **`195`** |
| 3 | `bias_warning.py` | **拆分 live / frozen**（见 §4） |
| 4 | `universe_guard.py` docstring | 受管值 → 新 hash |
| 5 | `test_ranking_snapshot.py` | 1 处 hash |
| 6 | `test_universe_beta_decompose.py` | 4 处 hash + 2 处退出码语义 |
| 7 | `test_ranking_pit_monitor.py` | 1 处 hash |
| 8 | `output/research/universe_beta_decompose_20260919/run_experiment.py` | `EXPECTED_POOL_HASH` → 新 hash（附迁移注释） |
| — | `test_pool_snapshot.py` | 5 处（193 硬编码 → 动态取 `EXPECTED_MEMBER_COUNT`；frozen hash 常量） |

**验证**

```
scripts/snapshot_pool.py status  → pool_hash=ede6b6f4…  expected_member_count=195  ✅
universe_guard.py --manifest …   → [通过] exit=0                                  ✅
pytest (项目 B 全量)              → 479 passed                                     ✅
```

---

## 4. 两份只读 `_BIAS_WARNING.md` 与新 hash 的一致性说明

### 4.1 冻结文件的处置：**不改写**

```
data/_BIAS_WARNING.md      mtime 2026-09-19 12:05   权限 444
output/_BIAS_WARNING.md    mtime 2026-09-19 12:05   权限 444
```

两份文件内嵌的是 **`pool_hash = d68ea7bc…`**（193 池口径）。
**按治理规则（冻结产物不得改写）与 D6=a，本次未改动它们一个字节。**

### 4.2 为什么保留旧 hash 是正确的

这两份警示的作用是：**冻结 `data/rec_backfill_topN.csv` 与 `output/paper_ab_picks.csv`
在 2026-09-19 那一时点的污染事实与池口径**。
它们记录的是**历史事实**，不是"当前池 hash"。若改写为新 hash，反而会把
「这些产物是在 **193 池** 口径下被污染」这一关键证据抹掉。

### 4.3 代码层的拆分（消除歧义）

`bias_warning.py` 现拆为两个**语义独立**的常量：

```python
POOL_HASH_LIVE           = "ede6b6f46678847149e94dfee989c6a2"  # 当前 universe.py md5（生成**新**警示时用）
POOL_HASH_FROZEN_WARNING = "d68ea7bc304b2302ecad03a5abb0f9dd"  # 2026-09-19 冻结警示里嵌入的历史 hash（**校验**用）
CURRENT_193_POOL_HASH    = POOL_HASH_LIVE                        # 向后兼容别名
```

- **生成**新警示 → 用 `POOL_HASH_LIVE`
- **校验**既有两份冻结警示 → 用 `POOL_HASH_FROZEN_WARNING`
- 两者**不可互换**（测试已钉住：`POOL_HASH_LIVE != POOL_HASH_FROZEN_WARNING`）

---

## 5. 冻结实验 `universe_beta_decompose_20260919` 的处置

| 文件 | 是否改动 |
|---|---|
| `summary.csv` / `report.md` / `README.md` / `*_daily.csv` / `figures/` | **未改动**（193 池下的历史结果） |
| `universe.json`（**guard 输入声明**） | `pool_hash` → 新 hash + `_migration_20260920` |
| `manifest.json` | `pool_hash_expected` → 新 hash + `_migration_20260920`；`pool_hash_before/after` 保留历史值 |
| `run_experiment.py` | `EXPECTED_POOL_HASH` → 新 hash（附迁移注释） |

> **该实验在新池口径下不可原地复跑**。若需复跑，按治理规则应使用**新的 `experiment_id`**，
> 不得覆盖本目录（规则：重启假设必须用新 `experiment_id`）。

---

## 6. 仍然保留旧 hash 的位置（**均为合法历史留痕，不应修改**）

| 位置 | 原因 |
|---|---|
| `data/_BIAS_WARNING.md`、`output/_BIAS_WARNING.md` | 2026-09-19 冻结警示（444） |
| `output/research/pool_pit/CHANGELOG.md` | append-only 历史日志（23 条快照记录） |
| `output/research/{universe_beta_decompose,rebalance_plan,rebalance_matrix,long_term_5plus2_audit}_*/manifest.json` | 冻结实验 manifest |
| `output/research/ranking_pit_monitor/{manifest.json,daily/RANKMON-20260918.json,*.md}` | 冻结监控报告 |
| `output/research/universe_beta_decompose_20260919/{report.md,README.md}` | 冻结报告（已加迁移旁注） |
| `pool_snapshot.py` / `bias_warning.py` / `universe_guard.py` 注释 | 迁移说明 |

---

## 7. ⚠️ 尚未反映新池的产物（需后续动作，本轮未动）

| 产物 | 现状 | 说明 |
|---|---|---|
| `data/pool_snapshots/POOLSNAP-20260918.parquet` | 仍 **193** 成员 | **不得回填**。新池将在下一个交易日快照（`scripts/snapshot_pool.py daily`）时体现为 **194**，链上 `prev_roster_hash` 自然衔接 |
| `data/ranking_snapshots/RANKSNAP-20260918.parquet` | 仍 **193** 成员 | 同上（`scripts/snapshot_ranking.py daily`） |
| 项目 A 网页 L0 显示 | 仍 **193** | 页面 L0 读自 POOLSNAP → 下一个 POOLSNAP 生成后自动变 194 |

> **链完整性不受影响**：`prev_roster_hash` 机制天然支持**前向**成员变更；
> `validate_chain` 对既有快照的校验仍通过（已实测）。

---

## 8. 影响面（诚实声明）

| 项 | 影响 |
|---|---|
| **生产打分池** | 193 → **195** → `score_v3` 会对 `300661.SZ`、`603156.SH` 打分，**二者进入生产排序** |
| **历史结论口径** | 既有实验（PE_REJECT / WASHOUT_REJECT / universe_beta_decompose 等）均以 **193 池**为口径，**其结论不因本次变更而失效，但不可与新 194 池结果混用** |
| **PIT 证据天数** | 仍为 **1**（`RANKSNAP-20260918`），未因本次变更增加 |
| **观察期** | 本次变更为观察期内的**结构性变更**，建议记录为观察期**事件**（不影响计数规则） |
| **冻结产物** | 零改写（`_BIAS_WARNING.md` ×2 与 `pool_pit/CHANGELOG.md` 均保留原字节） |

---

*本记录不构成投资建议、不做收益承诺、不生成交易指令。*
