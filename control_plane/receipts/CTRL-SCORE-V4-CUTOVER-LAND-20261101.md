# CTRL-SCORE-V4-CUTOVER-LAND-20261101

- 执行席：北极星研究（Codex）/ Grok Bot 执行器
- 机：Mac `8006dde4-b442-4af9-bce4-1742e80d57f9`
- 仓：`/Users/kaka/stock 0518/adaptive_factor_search`
- 时：2026-11-01 Asia/Shanghai
- 依据：Owner 书面「直接升级v4」+ `CTRL-SCORE-V4-CUTOVER-DESIGN-20261101.md` + `POLARIS-SCORE-V4-OWNER-AUTHORIZATION-20261101.md`

## 结果：成功（本机落地，未 push / 未开 PR）

## 改动文件

| 文件 | 变更 |
|---|---|
| `scoring_config.py` | `SCORE_PIPELINE_VERSION="v4.0"`；注释钉 Owner 授权日 2026-11-01 与 `POLARIS_PRIMARY_V4=0` 回滚；**保持** `PRIMARY_SCORE_COL="score_v3"` |
| `scoring_v4.py` | 新增 `promote_v4_to_primary()` + `_env_primary_v4_enabled()`；模块说明改为可切主 |
| `signal_demo.py` | `attach_live_v4_score` 成功后调用 `promote_v4_to_primary`；`output_cols_all` 加 `score_v3_legacy`；注释改为默认切主 / env 强制不切 |
| `tests/test_primary_v4_cutover.py` | **新建**：覆盖率失败 / 闸门成功 / env=0 / falsey 别名 / valuation 失败 |
| `tests/test_signal_demo_paper_score_columns.py` | 断言切主接线与 `POLARIS_PRIMARY_V4` 注释 |
| `research/candidates/SCORE-V4-0-DYNAMIC.json` | `owner_approval.approved=true`，`approved_by=owner`，`authorization_receipt` / `design_receipt`，`status=APPROVED`；**保留** `paper.days=0` 与 rollback_condition |
| `control_plane/receipts/POLARIS-SCORE-V4-OWNER-AUTHORIZATION-20261101.md` | 授权回执 |
| `control_plane/receipts/CTRL-SCORE-V4-CUTOVER-LAND-20261101.md` | 本落地回执 |
| 版本钉测试（随常量）：`test_score_pipeline_v34.py`、`test_scoring_live_overlays.py`、`test_v3_lead_overlay.py`、`tests/test_refresh_promotion_evidence.py`、`tests/test_factor_feedback_v3_align.py` | `SCORE_PIPELINE_VERSION` 断言 `v3.7`→`v4.0` |

**未改**：monday 计划文件、持仓、下单路径、TickFlow、财报 B01 产物。

## 切主闸门（日内，全部满足才覆盖 PRIMARY）

1. `POLARIS_PRIMARY_V4` 默认 `"1"`（切主）；`0` / `false` / `no` → **不切**
2. `score_v4` 非空覆盖率 ≥ 80%（相对当日 `df_scored` 行数）
3. `score_v4_valuation_ok` 首行/标量为真
4. 权重未过期（`valid_until`+grace；`score_v4` 全 NaN 视为失败）

切主动作：若无则写 `score_v3_legacy` ← 当前 PRIMARY；`score_v3` ← `score_v4`；重算 `rank_today_v3`（有分样本降序 `rank(method=first)`）；`score_pipeline_version=v4.0`。

## 如何回滚

```bash
export POLARIS_PRIMARY_V4=0   # 强制 PRIMARY 保持 v3.7 live（列名仍 score_v3）
```

或等日内闸门失败（覆盖率/估值/权重）→ 自动不切。对照用 `score_v3_legacy` + paper 臂 `experiment_v4_dynamic`。

## pytest 摘要

```text
PYTHONPATH=. ./.venv/bin/pytest -q \
  tests/test_primary_v4_cutover.py \
  tests/test_signal_demo_paper_score_columns.py \
  tests/test_score_v4_candidate.py \
  test_scoring_live_overlays.py \
  test_score_pipeline_v34.py \
  test_v3_lead_overlay.py \
  tests/test_refresh_promotion_evidence.py \
  tests/test_factor_feedback_v3_align.py
# → 全部通过（含 test_primary_v4_cutover 8 例）
```

`tests/test_primary_v4_cutover.py` 专项：覆盖率失败不切；成功则 PRIMARY==score_v4 且 legacy 保留旧值；`POLARIS_PRIMARY_V4=0` 即使有分也不切。

## 干跑

无单独小脚本干跑本机当日面板。**待下一交易日 `signal_demo` 实跑**验收：池内 `score_v4` 非空、切主后 PRIMARY 与 `score_v4` 一致、`score_v3_legacy` 保留。

## 风险留痕

- **paper.days=0** 事实保留在候选 JSON；未满原 20 paper 日闸门。
- 2024 年度回测为负、高回撤 → 换的是可回滚新主分，不是四年全正证明。
- `research_loop/paper_gate.py` 内硬编码 `PRODUCTION_SCORE="v3.7"` **未改**（非本次最小触点；与 `SCORE_PIPELINE_VERSION` 暂不一致，如需对齐另开任务）。

## 边界确认

- **未下单**
- **未改持仓**
- **未改 TickFlow 自动交易**
- **未 push / 未开 PR**

## 主控补钉（同日）

- `research_loop/paper_gate.py`：`PRODUCTION_SCORE` 改为跟随 `SCORE_PIPELINE_VERSION`（现 `v4.0`）
- `tests/test_paper_gate.py` 断言同步；`control_plane/state/paper_ab_ml_arms_void.json` 的 `production_score` → `v4.0`
- `PYTHONPATH=. pytest tests/test_paper_gate.py tests/test_primary_v4_cutover.py` → 通过
