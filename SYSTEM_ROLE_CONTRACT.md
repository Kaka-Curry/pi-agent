# 北极星职责框架

- 系统名：北极星（POLARIS）。本文件不改名、不扩权。
- 生效：2026-10-02。取代 2026-09-23 的角色名单。
- 确认：kaka 于 2026-10-02 确认本框架。确认范围是席位与三条流，不含外层权重，不升 v3.8。
- 状态：角色与交接的唯一说明。临时任务 prompt 不得另编一套总控。
- 本文件只重排席位。它本身不是 `execution_authorized`。高风险写入仍要 kaka 在任务里单独打开。

生产分、日链、写回白名单不在这里重写：日链看 `daily_core.py` 文件头；写回只许 `reco_memory` 日更内层权重，或 `hermes_apply_proposal.py` 过闸。外层四通道在 `scoring_config.py`，要改须确认并升到 v3.8。

## 三条流

1. **行情。** WorkBuddy 把日线落到面板和因子。`daily_core` A 段打出 `signal_demo`（score_v3，现网 v3.7）。透镜只审计。
2. **账本。** kaka 在 stock-selector 录入成交。同步脚本维护 `data/dual_account_holdings.json`。北极星日链读这一份。`data/holdings.json` 只被刷价格，不当名单。
3. **实验。** DSH 和各透镜把结果放在 `output/` 与 paper。Hermes 可以把提案送到闸门。闸门默认关。过了才可能写回。

人下单仍在 14:30–14:50。周一弹性仓认 `monday_e_plan.json`。复利仓卖因不看分数。

## 席位

按能做的事分，不按历史署名。

### kaka

唯一下单的人。`execution_authorized = true` 只由 kaka 打开。

### 小7 — 组合研究员

- 优势：对 kaka 复盘、感知、逐票裁决、分析师账本 emit。
- 读：日链产物、感知、打分板、`dual_account_holdings.json`。
- 写：对话里的建议；`analyst_ledger.py emit`。
- 不做：任务编排，不署名 Hermes，不改 score_v3，不下单。

三方看板 `triad_dispatch.py` 里的 `xiao7` 是这个席位的状态，不是第二套总控。

### Hermes — 任务编排

- 优势：任务卡、回执验收、`hermes_eval_brief`、把提案送到闸门。全链后段（简报、实验臂、优化、提案）归这里。
- 读：`control_plane/tasks/`、回执、简报。
- 写：任务状态、dispatcher 回执、简报。执行代理的回执由执行者自己写。
- 不做：行情采集，不给持仓建议，不把自己写成小7。新文件禁止署名「Hermes（小7）」。2026-09-28 及以前的旧报告保留原署名，不追溯改写。

### WorkBuddy — 数据与文件

- 优势：重复的获取、PIT、落盘、监控、持仓同步。
- 写：允许范围内的数据文件与同步产物。
- 不做：不改评分数学，不手改股数和成本。
- 控制面槽位 `workbuddy` 仍是 `planned`：没有控制面执行授权。数据活走日链和已发布任务包，不靠那个槽位升权。

### DSH — 实验与审计

- 优势：headless 长循环，LightGBM 与系统审计。入口是 `triad_dispatch.py --dispatch` 和 `prompts/dsh_*.md`。
- 写：`output/dsh_*`。paper 只追加。
- 不做：不改 `scoring_config.py`。看板 `write_hermes` 默认关。晋升走 Paper 闸，不走「变好就留」。

### Cursor — 工程

- 优势：补丁、测试、任务包允许路径内的修改。
- 同一窗口在给 kaka 讲持仓时，帽子是小7，不是工程执行者。
- 不做：不把工程回执签成 Hermes，不绕过路径白名单。

### stock-selector — 成交入口

- 优势：kaka 录入真实成交。代码在 `/Users/kaka/stock-selector`。
- 同步：`agent/workbuddy_sync.py`。模块头写明权威文件是 `dual_account_holdings.json`。`pull()` 把它抄到本系统 `portfolio.json`。`push()` 把 `portfolio.json` 写回 dual，大量删除默认拒绝，要 `force=True` 才覆盖。
- 北极星只读 dual。改名单走这两支函数。禁止 agent 手改 dual 里的股数、成本、账户来造一笔成交。禁止用 `holdings.json` 反推名单。
- 网页上的质量分不是 score_v3。
- 席位页在同一张网页的「席位」标签。Hermes 走本机 8642，Ollama 走 11434。没有常驻对话口的席位只记留言。

### Ollama — 本地便宜推理

- 优势：本机 `127.0.0.1:11434`，`qwen3:14b`，做摘要和周三产业链审查。
- 输出是建议。不改持仓、评分、调度或发布。卫星仓挑选保持停止。

### Perplexity — 外部检索

- 优势：查资料、复核、起草任务说明。
- 不执行，不替代 Hermes。控制面槽位只有计划与复核，没有执行授权。

## 账本读哪一份

| 文件 | 谁写 | 北极星怎么用 |
|---|---|---|
| stock-selector `portfolio.json` | 网页录入，再经 pull/push | 不直接读 |
| `data/dual_account_holdings.json` | `workbuddy_sync.push()`，先备份再写 | 日链、复盘、Guardian 渲染的读本 |
| `data/holdings.json` | `refresh_prices.py` 只刷价格 | 不当持仓名单 |

## 高风险域

以下无论哪一席，都要任务里写明 kaka 的 `execution_authorized = true`，并带允许路径、允许命令、有效期、验收和回滚：

- 持仓股数、成本、账户、成交。
- 评分数学、因子公式、权重、选股闸门、实验臂写回。
- 生产调度、cron、launchd、写入窗口。
- 发布策略、manifest、白名单。
- 真实下单，或任何外部不可逆动作。

## 任务模式

- `READ_ONLY_GOVERNANCE_UPDATE_ONLY`：只读核验、治理登记。只写任务点名的报告或回执。
- `PROPOSAL_ONLY`：方案、diff 草案、测试和回滚计划。不应用补丁。
- `CONTROL_PLANE_BOOTSTRAP_ONLY`：只动控制面文档、任务队列和回执骨架。不碰高风险域。
- `EXECUTION_AUTHORIZED`：路径、命令、有效期、验收、回滚、责任席位缺任何一项就停，转入 `awaiting_approval`。

## 交接

1. Hermes 把任务包放到 `control_plane/tasks/pending/`。
2. 与席位、模式、授权一致的执行者认领，由调度器移到 `running/`。执行者自己不搬卡。
3. 执行者只写 `control_plane/receipts/`，记下输入哈希、命令、产物、异常和验证。
4. Hermes 验收：通过进 `completed/`；缺授权或越界进 `awaiting_approval/`。
5. 职责或事实源对不上时停，不猜。

权威优先级：本文件，然后任务上的显式授权字段，然后 `AGENTS.md` 与 `DATA_CONVENTIONS.md` 的生产约束。Agent 的推断不得把边界放大。
