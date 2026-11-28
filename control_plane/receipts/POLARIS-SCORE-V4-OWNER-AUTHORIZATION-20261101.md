# POLARIS-SCORE-V4-OWNER-AUTHORIZATION-20261101

- 主控席审计设计：`CTRL-SCORE-V4-CUTOVER-DESIGN-20261101.md`
- 时：2026-11-01 Asia/Shanghai
- 边界：不下单、不改持仓、不改 TickFlow 自动交易；可回滚

## Owner 授权（书面）

用户书面要求生产主分 **v3.7 → v4**（表述：「直接升级v4」）。  
本回执将该书面授权钉到控制面，作为 `SCORE_PIPELINE_VERSION=v4.0` 切主的 D 类上线依据。

## 授权范围

| 允许 | 禁止 |
|---|---|
| `SCORE_PIPELINE_VERSION` → `v4.0` | 下单 / 改持仓 / TickFlow 自动交易 |
| `signal_demo` 日内闸门通过后用 `score_v4` 覆盖 PRIMARY 列 `score_v3` | 改 monday 计划文件本身（它读 PRIMARY，自动跟） |
| 列名生态不变：`PRIMARY_SCORE_COL` 仍为 `score_v3` | 编造 paper 日或伪造 metrics |
| 候选 JSON `owner_approval.approved=true` | push / 开 PR（本机落地即可） |

## 设计引用

- `control_plane/receipts/CTRL-SCORE-V4-CUTOVER-DESIGN-20261101.md`

## 回滚条件

任一即可恢复 v3.7 live PRIMARY（列名仍 `score_v3`）：

1. 环境变量 `POLARIS_PRIMARY_V4=0`（或 `false` / `no`）→ **强制不切**
2. 日内闸门失败：`score_v4` 覆盖率 < 80%、`score_v4_valuation_ok` 非真、权重过期 / `score_v4` 全 NaN
3. Owner 撤回本授权
4. 候选 rollback：`连续10个paper日跑输v3.7；paper最大回撤超过15%；权重缺失/过期或前视；覆盖率<80%；Owner撤回`

对照列：`score_v3_legacy`（切主成功时备份的 v3.7 live）+ paper 臂 `experiment_v4_dynamic`。

## 明确风险（不隐瞒）

- **paper.days=0**：近端臂列曾空；未满原 20 paper 日闸门。生产可信度换的是「新主分 + 可回滚」，**不是**「已证四年全正 / paper 已过闸」。
- 回测 2023–2026 净超额约 +11.1%，**2024 −1.3%**，MD≈42%。
- 下一交易日若 DEFCON soft skip，推荐仍可能空——属风控，不造假日。

## 落地指针

- 落地回执：`control_plane/receipts/CTRL-SCORE-V4-CUTOVER-LAND-20261101.md`
- 候选：`research/candidates/SCORE-V4-0-DYNAMIC.json`
