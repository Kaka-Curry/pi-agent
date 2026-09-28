# PPX 决策请求（v4）— 侧车收尾 · 控制面挂账 · 验收门（2026-09-28 夜）

- 出具：Hermes（小7）｜性质：**决策请求**（非授权、非验收）
- 上位规则：主人常驻指令「所有需要我裁决的先问过 perplexity，按它的意见进行」
- 范围：**研究侧侧车（audit-only）+ 控制面登记口径**；**不含**交易执行、持仓、下单、发布、生产调度。
- 前序：v2 回执 `1甲2丙3甲4甲`、v3 回执 `1甲、2甲、3乙、4甲、5甲、6甲、7乙、8甲、9甲`（**九项已全部落地**，见 §0）。

---

## §0 事实面快照（只读实测，2026-09-28）

| 项 | 实测值 |
|---|---|
| 侧车 owner 授权件 | `status: ratified`（已签署）｜**39,522 B / sha256 `658e538f…9ff5`**；追认范围＝`feedback/trading_agents_lens.py` + fork `a_stock.py` 的 4 类数据可用性修复；`expires: first_e2e_acceptance_plus_7d` |
| v3 九项 | 3乙 声明件（4,201 B / `bcac75bb…4423`）｜4甲 两笔登记提交（`10610104…`/`671dfcde…`）｜5甲 §16.1｜6甲 E5 原地（12 卡复算 0 候选）｜7乙 透镜不提交｜8甲 替身四处同标｜9甲 结构化 gate4 + 复核器（4,769 B / `3d1d158a…1c763`） |
| **验收门②** | **仍 OPEN**。本轮 full 真跑被**主机关机中止**：shutdown 20:05 / reboot 20:02 与 20:06、`uptime` 6 min、pid 39428 消失、日志 `e2e_full_20260928.log` 7,001 B **截断在 20:01**（analyst 节点 0/7）。在盘 `output/trading_agents_lens.json` 仍是 **19:04:35** 那次 CLI 跑（mode=full、rows 0、无 gates 字段＝早于 8甲/9甲）。**归因＝主机断电，非代码缺陷。** |
| 新硬前置（已落码实测） | `run_e2e_full_acceptance.py`：3.14 解释器 **拒绝**、**电池态拒绝**（两者实测 rc=2）；起图前必设 `TA_SUBSTITUTE_INPUT=1`（8甲 四处同标）+ `TA_SOCKET_TIMEOUT=30`（第五层） |
| 解释器 | full 仅 **3.13.12**（`/Users/kaka/miniconda3/bin/python3`）；3.14+ 由透镜 `:400` fail-closed |
| 今日闸门 | `gate_mode=防御` / `crisis_level=DEFCON1` / `cash_floor=0.50` / `exposure_cap=0.30` ⇒ **生产 Top10 故意为空** |
| 数据源 | 东财 `push2` 经系统代理 `127.0.0.1:7888` 不可达（ProxyError）/ 绕代理 RemoteDisconnected；腾讯 200；财联社真 404 ⇒ **归属数据侧（WorkBuddy）** |
| 电源 | 实测 **24%、放电、剩约 1:03** ⇒ full 图（加载本地 `qwen3:14b`，20–45 min）**须接电源** |

---

## §一 未提交工作区 5 件怎么处置？

件：`control_plane/runtime/polaris_dashboard.py`、`control_plane/tasks/ready/POLARIS-EXECUTION-AGENT-ENVELOPE-V1.json`、`control_plane/runtime/check_canonical_artifacts_readonly.py`、`feedback/ml_rank_lens.py`、`feedback/prewave_setup_buys.py`（**未获提交授权，一行未动**）。

- **甲**：逐件分离——`control_plane/**` 三件（只读面板 / 卡 / 只读复核器）**单提交**；`feedback/**` 两件**留工作区**（与 7乙 一致）。
- **乙**：五件全部提交（含 `feedback/**`）。
- **丙**：五件全留工作区，暂不提交。
- 小7 建议：**甲**（与 7乙「透镜不提交」口径自洽，且控制面登记件本来就该入账）。

## §二 三件 B-1 交付物是否落盘入账？

- **甲**：落盘 `control_plane/registry/` 并登记（只增不改）。
- **乙**：只登记、不落盘（引用 scratch 路径）。
- **丙**：不落盘、不登记，作废弃。

## §三 卡治理挂账（三项缺口 · 是否立项）

1. `allowed_paths` **不含** `control_plane/tasks/`（卡自身不在可写路径内）；
2. 卡 `revision` 字段**全为 `None`**（无法做乐观并发）；
3. `execution_agent` **无受控词汇**（17 卡出现 5 种写法）；
4. `queue_lifecycle_metadata_correction.py` 内 `(?i)should_autofix` **58 命中**，全仓 `def should_autofix` **0 命中** ⇒ **授权性字段改动无 owner 授权**。

- **甲**：**先出规范、后施工**（受控词汇表 + `allowed_paths` 增补 + `revision` 生成规则 + 授权性字段写权限裁定），规范经主人签后才动代码。
- **乙**：只登记缺口，本轮不动。
- **丙**：移交 WorkBuddy（数据/工程侧）主签。

## §四 验收门② 的证据口径

- **甲**：**接受「替身入参版 `--mode full` 成功」**作为验收门② 证据，但产物与登记件**必须四处同标替身**与替身范围（8甲 已实现）。
- **乙**：**必须等生产 Top10 非空**（DEFCON1 解除）后重跑，替身版只作过程证据。
- **丙**：**双轨**——替身版先勾「技术门」，生产版补跑后勾「生产门」，两门都勾才视为验收完成。

## §五 fork 数据侧副签路由

声明件已出：`control_plane/registry/FORK_ASTOCK_PATCH_DECLARATION_20260928.md`（4,201 B / `bcac75bb…4423`）。

- **甲**：由主人具名转 WorkBuddy 签署（改 `a_stock.py` 属数据侧语义）。
- **乙**：我在控制面出「待副签」卡挂账，等对方主动回。
- **丙**：暂不推进，fork patch 继续留工作区。

## §六 今日 DEFCON1 的交易侧口径（非助手执行）

- **甲**：按「**新建暂停**」对待——不在 Top10 为空时新开，只减不增。
- **乙**：维持「**只减不增**」但允许既有形态买单（B 轨）按既有规则执行。
- **丙**：交由主人现场判断，助手只报事实。

## §七 边界声明

- 本件**不含**：交易执行、下单、持仓写入、出版发布、生产调度、`score_v3`、Top10 生成、控制面自动传播。
- 侧车**常驻 audit-only**，不参与 `score_v3` / Top10 / 下单 / 控制面 / 调度。
- 未动：`tests/**`、`data/**`、`output/**`、`control_plane/tasks/**`、`control_plane/receipts/**`；未 push；未改 launchd。
- 「跑不跑费电的 full 图」已由代码硬前置管住（电池态/3.14 一律拒绝），不再依赖人工记得。
