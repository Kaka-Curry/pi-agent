# Universe 193 / 195 待对账状态（P4）

> 记录时间：**2026-09-20**　|　裁决：Kaka（保持 195 运行态 + 打待对账标记）
> 机器可读真值源：`data/universe_migration_status.json`（**以此为准**）
> 守护测试：`test_universe_migration_status.py`（5 条，防止标记静默失效）

---

## 1. 一句话

**运行池已是 195，PIT 记录仍是 193，两者未对账 —— 从此任何结论都必须标明用的是哪一层。**

| 层 | 数量 | 载体 | 可变性 |
|---|---|---|---|
| **PIT 基线**（记录事实） | **193** | `data/pool_snapshots/POOLSNAP-*.parquet`（23 份）、`data/ranking_snapshots/RANKSNAP-20260918.parquet`、`output/research/*_pit/chain.jsonl`、`roster_hash` | 🔒 **只读，禁止回填** |
| **候选运行池**（当前跑数） | **195** | `universe.py`（md5 `ede6b6f4…`）、`data/input_data*.csv`（203,222 行 / 195 只）、`pool_snapshot.py:EXPECTED_MEMBER_COUNT`、`bias_warning.py:POOL_HASH_LIVE` | 已改，待裁决 |

**PIT 链末条**：`POOLSNAP-20260918` / `as_of=20260918` / `n_members=193` /
`roster_hash=6ced72c85fcefdbbec976cc696a9ed335a0d1bbe7295cf018829ed1cb66f32b0`
`RANKSNAP-20260918` 同 `n_members` / 同 `roster_hash` / `file_md5=7a6b20233eaa8c301bd45a9d54be5e92`

## 2. 迁移链与新增成员

```
193 --(+300661.SZ)--> 194 --(+603156.SH)--> 195
```

| 步 | 代码 | 名称 | 行业 | 主题标签 |
|---|---|---|---|---|
| 1 | `300661.SZ` | 圣邦股份 | 半导体 | 模拟芯片 / 半导体 / 国产替代 |
| 2 | `603156.SH` | 养元饮品 | 软饮料 | 软饮料 / 植物蛋白饮料 / 消费 |

## 3. 为什么挂着「待对账」而不是「已批准」

1. 迁移发生在**观察期纪律（2026-09-19 起）**生效期间，而该纪律明文禁止改股票池 ⇒ 缺授权链。
2. `input_data*.csv` 已被重写（203,222 行 / 195 只），无法以「未落盘」为由自动回退到 193。
3. Kaka 2026-09-20 裁决：**保持 195**，把双层状态显式登记，等待对账。

## 4. 🔴 禁止项（写进标记文件，不只口头约定）

- **禁止回填/改写 PIT 快照与 `chain.jsonl`** 使其「追上」195 —— 属禁止回填项。
- **禁止在任何以 PIT 为口径的研究结论中混用 195 的运行池**（两期口径不可串）。
- **禁止把本文件当作「迁移已获批准」的凭据** —— 它记录的是**未对账**状态。
- **不得**用本标记去改变风控等级 / 优先级（优先级仍只由后端确定性规则生成）。

## 5. 何时需要对账（触发条件，有测试守护）

1. 193 / 195 被明确择一 → 把 flag 改为 `false` 并记录裁决。
2. PIT 链末条 `n_members` 不再是 193 → 必须重跑对账并复核标记。
3. 池被回退到 193 → 同上。

> 测试 `test_flag_is_self_consistent` 断言：两侧不等 ⇒ flag 必须 `true`；
> 两侧相等 ⇒ flag 必须 `false`（避免永远挂着）。

## 6. 展示口径

| 展示项 | 值 |
|---|---|
| `CURRENT_PIT_BASELINE` | **193** |
| `CANDIDATE_UNIVERSE_PENDING` | **195** |

- **B 侧标记：已落盘**（`data/universe_migration_status.json`）。
- **A 侧（`/Users/kaka/stock-selector` webapp）展示层：未接入** —— A 为生产仓库，
  当前**无写入授权**，需 Kaka 明确授权后接入（只读展示，不得参与风控）。
