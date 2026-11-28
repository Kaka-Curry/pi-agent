# 北极星评分版本唯一口径

最后校准：2026-11-07

## 一句话

**生产管线是 v4.0；v3.7 是 legacy 回退；v3.8 是 paper 候选。**

不要把“生产部署状态”和“验证完成状态”混成一个标签。v4.0 已经部署到生产，但它的 20 日 paper 验证窗还没有跑满。

## 当前状态表

| 版本 | 部署状态 | 代码/列 | 当前用途 | 验证状态 |
|---|---|---|---|---|
| **v4.0** | `PRODUCTION_PRIMARY` | `scoring_v4.py`；写入 `score_v4`（PRIMARY），v3.7 保留在 `score_v3` / `score_v3_legacy` | 当前生产主分 | `VALIDATION_WINDOW`：截至 2026-11-06 为 4/20 个 paper 推荐日 |
| **v3.7** | `LEGACY_FALLBACK` | `scoring_v3.py` + live overlays；值在 `score_v3`，并镜像到 `score_v3_legacy` | 仅在 `POLARIS_PRIMARY_V4=0` 或 v4 日内闸门失败时回退 | 已完成历史生产；当前只作对照 |
| **v3.8** | `PAPER_ONLY` | `scoring_v38.py`；`score_v3_8_contrarian`；paper 臂 `experiment_v3_8_contrarian` | 组合型 paper 候选 | `PAPER_COLLECTING`：截至 2026-11-06 为 4 个推荐日、28 条 picks；未批准生产 |

## 固定命名

- `SCORE_PIPELINE_VERSION = "v4.0"`：当前生产管线版本。
- `PRIMARY_SCORE_COL = "score_v4"`：生产主分列。
- `score_v4`：v4.0 模型原始分。
- `score_v4`：生产主分列。
- `score_v3`：v3.7 legacy 分；`score_v3_legacy` 是同值别名。
- `score_v3_legacy`：v3.7 legacy 分的兼容别名（等于 `score_v3`）。
- `score_v3_8_contrarian`：v3.8 paper 候选分，永不覆盖 `score_v4`。
- `experiment_v4_dynamic`：v4.0 仍在运行的并行 paper 对照臂，不代表 v4 还是 paper-only。
- `paper.days` = 推荐日；`paper.matured_3d_days` = 已成熟 3 日标签日。两者不得混写。

## 生产切主与回滚

- Owner 于 **2026-11-01** 授权 v4.0 切主；2026-11-02 日链实日验收通过。
- 切主闸门：`score_v4` 覆盖率 ≥ 80%、估值可用、权重未过期。
- 回滚：`POLARIS_PRIMARY_V4=0` → `score_v4` 被写成 v3.7 legacy 值，`rank_today_v4` 同步重算。
- v4.0 的生产状态不等于“验证完成”：`all_years_positive=false`，2024 在 20bp 后仍为负；必须继续累计 paper 窗口并监控回滚条件。

## 研究因子进入生产的唯一路径

`研究登记 → research gate → paper 窗口 → 组合型 §7 检查 → Owner 批准 → 版本切主/回滚就绪`

v3.8 和 v4.0 都走这条路径，但当前结果不同：

- v3.8：`OBSERVATION_ONLY` / `PAPER_ONLY`，没有生产切主。
- v4.0：Owner 授权切主，状态 `PRODUCTION_PRIMARY`，验证窗继续累计。

## 写回规则

- `v4_active_weights.json` 必须同时写 `deployment_status=PRODUCTION_PRIMARY` 和 `validation_status=production_cutover_rollback_monitoring`。
- 任何显示“当前生产”的页面必须显示 v4.0；任何显示 v3.7 的地方必须标 `LEGACY_FALLBACK`；任何显示 v3.8 的地方必须标 `PAPER_ONLY`。
- 历史回执保留当时状态，不追改成现行口径；以本文件和新回执作为现状态来源。


## 机器回执（跨仓唯一桥）

`score_v4.0` 的跨仓同步不再靠“扫一行版本字符串”，而是靠：

```text
control_plane/runtime/score_version_receipt.json
contract = SCORE_VERSION_RECEIPT_V1
```

生成与校验：

```bash
python scripts/emit_score_v4_receipt.py
python scripts/emit_score_v4_receipt.py --verify control_plane/runtime/score_version_receipt.json
```

回执记录：

- `version / pipeline_version = v4.0`
- `primary_score_col = score_v4`，`value_source = score_v4`，`legacy_score_col = score_v3`
- `V3_W_* = 0.45 / 0.15 / 0.40 / 0`
- `v4_active_weights.json` 的动态权重
- `file_sha256`：评分运行文件逐文件哈希
- `source.commit / source.state`：代码提交与工作区是否干净
- `runtime_evidence`：`scores_all_*.csv` 的行数、版本、`score_v4` 覆盖、legacy `score_v3` 与 v4 的差异

状态语义：

| 状态 | 含义 | 下游行为 |
|---|---|---|
| `SYNCED` | 现场回执有效，runtime 文件哈希一致，工作区干净 | 生产自检绿灯 |
| `WORKTREE_UNCOMMITTED` | 内容校验通过，但回执从脏工作区生成 | 不得当作已同步 |
| `RECEIPT_PINNED` | 下游没有 PMT 现场，只校验仓内 pinned 回执的内部完整性 | 显示固定口径，不冒充 live |
| `UNVERIFIED` | 回执缺失、哈希不符、版本/权重/证据不一致 | 自检告警，不得绿灯 |

`stock-selector` 侧：

- 现场 Mac：读 PMT 实时回执并校验 `file_sha256` → `SYNCED`
- Cursor VM：读 `config/score_version_receipt_v4.json` pinned 快照 → `RECEIPT_PINNED`
- 两边都不再回到“未同步”这种无法区分“没回执”和“回执冲突”的状态

## 0.45 / 0.15 / 0.40 / 0 到底是什么

这组数字**不是 v4 的外层权重**，不要再这样称呼。

它们是 `score_v3` 组件内部的四通道权重：

```text
score_v3 = 0.45 * launch + 0.15 * reversal + 0.40 * rhythm + 0.00 * factor
```

`score_v3` 仍是 `score_v4` 的四个组件之一。当前 `v4_active_weights.json`：

| 组件 | v4 权重 |
|---|---:|
| `score_v2` | 6.48% |
| `score_v3` | 6.78% |
| `score_slow_ma20` | 43.23% |
| `score_slow_ao` | 43.51% |

所以 0.45/0.15/0.40/0 仍通过 `score_v3` 影响 v4，但影响量约 6.78%；同时它们是
`POLARIS_PRIMARY_V4=0` 或闸门失败时的 100% 回滚值。

真正决定 v4 的是 `output/v4_research/v4_active_weights.json` 的四组件权重，
不是这四个 v3 组件内部权重。

若要彻底删除这四个权重，必须同时完成：

1. 从 `V4_COMPONENTS` 移除 `score_v3`；
2. 重估剩余组件的 v4 权重并重新归一化；
3. 重新做 purge/walk-forward/成本/逐年验证；
4. 升版本（v4.1）并重发回执。

只删常量而不做 1–4，会静默改变 v4 模型，属于不可接受的“看起来瘦身、实际改模型”。
