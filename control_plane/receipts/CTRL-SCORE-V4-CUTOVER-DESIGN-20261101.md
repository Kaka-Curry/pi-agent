# CTRL-SCORE-V4-CUTOVER-DESIGN-20261101

- 主控：北极星系统
- 时：2026-11-01 Asia/Shanghai
- **Owner 授权**：用户书面要求生产主分 v3.7→v4（「直接升级v4」）
- 边界：不下单、不改持仓；可回滚

## 现状（事实）

| 项 | 值 |
|---|---|
| 生产钉 | `SCORE_PIPELINE_VERSION=v3.7`，`PRIMARY_SCORE_COL=score_v3` |
| v4 实现 | `scoring_v4.py` 动态四分项；权重 `output/v4_research/v4_active_weights.json`（refit 2026-10-08，valid_until 2027-01-01） |
| v4 状态 | 原 `paper_only`；回测 2023–2026 净超额约 +11.1%，**2024 −1.3%**，MD≈42% |
| paper 日 | 近端臂列曾空；10-29/30 DEFCON skip；**未满 20 paper 日原闸门** |
| 日链 | `signal_demo` 已 fail-open 附着 `score_v4` 到 all 面板，**不改 PRIMARY** |

## 升级策略（可回滚切主）

**不改列名生态**：消费者继续读 `PRIMARY_SCORE_COL=score_v3`。  
在 `signal_demo` live 叠层完成且 `attach_live_v4_score` 成功后：

1. 把当前 PRIMARY（v3.7 live）备份到 `score_v3_legacy`（若无）
2. 若闸门通过：用 `score_v4` **覆盖** `score_v3`，重算 `rank_today_v3`
3. 写 `score_pipeline_version=v4.0`；`SCORE_PIPELINE_VERSION` 常量改为 `"v4.0"`
4. 闸门失败则保持 v3.7，打 warning，日链不中断

### 切主闸门（日内）

全部满足才覆盖 PRIMARY：

- `score_v4` 非空覆盖率 ≥ 80%（相对当日池）
- `score_v4_valuation_ok` 为真（或允许原因白名单，默认要求 ok）
- 权重文件存在且未过 `valid_until`+grace（沿用 `scoring_v4._weights_are_stale`）
- 环境开关 `POLARIS_PRIMARY_V4=1`（默认切主后常开；`0` 强制回 v3.7）

### 回滚

- `POLARIS_PRIMARY_V4=0` 或权重/覆盖率失败 → PRIMARY 保持/恢复 v3.7 live
- paper 对照：`score_v3_legacy` + 原 `experiment_v4_dynamic` 账本继续，便于 10 日跑输审计

## 最小触点

1. `scoring_config.py`：`SCORE_PIPELINE_VERSION="v4.0"` + 注释 Owner 授权日
2. `signal_demo.py`：v4 附着后增加 `promote_v4_to_primary()`（含闸门与 legacy 备份）
3. `research/candidates/SCORE-V4-0-DYNAMIC.json`：`approved=true`，`approved_by=owner`，附授权引用
4. `control_plane/receipts/POLARIS-SCORE-V4-OWNER-AUTHORIZATION-20261101.md`（本授权回执）
5. 测试：新建 `tests/test_primary_v4_cutover.py`（覆盖率失败不切；成功则 PRIMARY==score_v4）
6. **不改**：持仓同步、下单、TickFlow 自动交易；monday 计划仍读 PRIMARY（自动跟）

## 验收

- 干跑最近交易日：池内 `score_v4` 非空；切主后 PRIMARY 与 `score_v4` 一致；`score_v3_legacy` 保留
- `pytest` 切主相关 +既有 v4/signal_demo 列测试
- `daily_sanity_check` 目标 0 FAIL（WARN 可保留）
- 回执：`CTRL-SCORE-V4-CUTOVER-LAND-20261101.md`

## 明确风险（不隐瞒）

- paper 日不足；2024 年度为负；高回撤 → 生产可信度换的是「新主分 + 可回滚」，不是「已证四年全正」
- 下一交易日若再 DEFCON soft skip，推荐仍可能空——属风控，不造假日

## 实施序

1. 写授权回执 + 本设计（本文件）
2. 落地配置/信号切主 + 单测
3. 干跑验收 → 训练席对齐 void/校准读版本号
4. 通知研究/训练；财报 B01 批并行不阻塞
