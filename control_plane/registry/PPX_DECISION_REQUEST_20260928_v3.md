# 裁决请求 v3 · Polaris 侧车 / fork 数据层 / 登记尾（2026-09-28 19:5x CST）

主人常驻指令（逐字）：**「所有需要我裁决的先问过 perplexity，按它的意见进行」** ⇒ 本件由 Hermes 直接投递、按回执行事。
**回执格式请给**：`1甲、2乙、3甲…`（逐项一行），有异议的项请附一句理由。

---

## 0. 现状快照（已落地事实，非提议）

| 项 | 状态 |
|---|---|
| fork `a_stock.py` 两项整改 | **已施工**：① 名字解析区整体回 HEAD（该区与 HEAD 0 差异行）；② 撤 `MY_CUSTOM_ERROR` → `Error calculating {indicator} for {code}: {str(e)}`（`MY_CUSTOM_ERROR` 0 命中）；③ `_ohlcv_daily` 单一路由＝腾讯 HTTPS 日 K qfq，mootdx helper 保留但不参与路由；④ 顺带修 provenance 头 `# Data Source` 自称（`mootdx (TCP)` → `tencent fqkline (HTTPS, qfq/前复权)`，旧串 0 命中） |
| 文件全值 | `a_stock.py` **66,252 B / sha256 `8ba459bb6d8daea01ab0157d43ea842d790a7df39b922c9db2c099939e25e7b4`**；diff **+146 / −44**；hunk **23 → 9** |
| 验证 | 编译 3.13.12 / 3.14.3 双通过；fork 自有测试 **114 passed + 44 subtests, 0 failed**（另 1 件 `tests/test_google_api_key.py` 因 `langchain_core` 缺 `ContextOverflowError` 收集失败 ⇒ 已归因环境侧，非本次回归）；功能实测 801 行、末行 **2026-09-28 收 379.57** |
| 授权依据 | 主人 clarify 甲/甲/甲：① 撤 `MY_CUSTOM_ERROR`；② 名字解析区回 HEAD（`git show HEAD:` 逐区域替换，**不整份 checkout** —— 已严守）；③ 禁 mootdx 分支、统走腾讯 qfq |
| 登记件 | `POLARIS_LANGGRAPH_SIDECAR_OWNER_AUTHORIZATION_20260928.md` §18.3 已追加 → **29,085 B / `f9dff712bf6cc84808e0813bdee70144d792a4398e6326cef93ff284a180e124`**（只增不改） |
| 未 push | `main` 无 upstream，物理不可 push；四笔本地提交 `19a4ec21…` / `ac3b003d…` / `9e56a7aa…` / `5dc09de9…` 未变 |

**两条自我更正（推翻我自己先前的说法）**：
1. 「TDX 返回不复权」不准确 —— `mootdx/utils/__init__.py:120 to_data()` **支持 `adjust='qfq'/'hfq'`**。准确表述：**HEAD 的调用 `bars(category=4)` 未请求复权**，且本机 TDX 不可达。
2. `Amount` 净影响 = 0 —— HEAD `a_stock.py:321` 渲染行本身即 `df[["Date","Open","High","Low","Close","Volume"]]`（不含 Amount）⇒ HEAD 的 `"amount":"Amount"` 映射（`:300`）从未进入 vendor 文本。即 **diff 层成立、产出层不成立**。

**新发现两个缺陷（都非我引入，已复算取证）**：
- **P1 缓存新鲜度判据**（HEAD `:221–227`，diff 未触碰）：判据 = 「缓存 mtime 是今天即算新鲜」⇒ 今晨写的缓存被**整天复用**。实测缓存 `…/tradeagents astock/.tradingagents-data/cache/688766-astock-daily.csv` mtime **09-28 09:14:19**、末行 **2026-09-24**（688545 `09:07:49` / 688082 `09:07:45` 同构）⇒ `get_indicators('688766','rsi','2026-09-28',5)` 输出 **`2026-09-28: N/A: Not a trading day (weekend or holiday)`**，而 9/28 是交易日且已收盘（腾讯 379.57）。
- **P2 中文名解析**（回 HEAD 的代价）：`resolve_ticker('普冉股份')` **0.1s 抛 `ValueError: not enough values to unpack (expected 2, got 0)`**（`_build_name_code_map()` 在 TDX 不可达下返回 0 项，**不挂住**）；`resolve_ticker('688766')` 正常。

---

## 1～9 待裁项（各有推荐）

### 1. P1 缓存新鲜度缺陷怎么处置
- **甲（推荐）**：改判据为「**缓存末日 ≥ 最近已收盘交易日**」，并加「当日 15:05 后强制重取」。
- 乙：只登记不改，交数据侧 / 后续版本。
- 丙：每次调用按需增量补当日 bar（改动面更大）。

### 2. P2 中文名解析怎么办
- **甲（推荐）**：改离线名表（fork 内建名表，或自 B 仓 `universe.STOCK_NAME_MAP` 导出一份），腾讯 smartbox 兜底；摆脱 TDX 依赖。
- 乙：保持现状（调用方只传代码），**登记为已知限制**。
- 丙：TDX 优先 + 本地名表兜底。

### 3. fork 本次改动是否提交（现为工作区 modified，1 file）
- **甲（推荐）**：以「vendor fork patch」**单文件独立提交**，commit message 逐条写授权依据与实测数字。
- 乙：不提交，留工作区，待数据侧双签后一并提交。
- 丙：提交，并向 WorkBuddy 发第二份回执告知已施工。

### 4. 登记尾补正提交（§16 / §17–§17.11 / 清单 §10.23 / 请求件 §七 = 4 件未提交 modified）
- **甲（推荐）**：补一笔独立的「登记补正」提交（与包 1/2/3 分开，消息里注明属提交后续写）。
- 乙：并入下一笔。
- 丙：不提交。

### 5. 口径张力：「剩余 change_plan 项全部暂停」 vs 主人 ② 已授权并施工
我方口径：PPX 上轮裁「剩余 `change_plan` 全部暂停」，但主人其后已书面授权 n=9/10/11 并已施工提交（A-1a 剩余项现 = 0）。
- **甲（推荐）**：以**主人后续授权为准**，已交付不追溯撤销；PPX 该条记为「已被后续授权覆盖」。
- 乙：PPX 说法生效 ⇒ 需回滚三包（代价大、且与主人明示授权冲突）。
- 丙：只登记澄清，不改已交付物（与甲差别：不写「被覆盖」结论文）。

### 6. E5 三写入器候选处置（现状：候选 0 命中）
- **甲（推荐）**：原地不动 + 只登记（零命中，无紧迫面）。
- 乙：降为只报告（改代码，须独立授权）。
- 丙：物理隔离（须冻结签名卡 + 独立授权）。

### 7. 施工后的 `feedback/trading_agents_lens.py`（19,738 B / `39b95338…`，工作区 modified）是否提交
- **甲（推荐）**：单独一笔提交（P1+P2 已过探针 24/24）。
- 乙：待首次 E2E 验收通过后一并提交。
- 丙：不提交。

### 8. 正面 E2E 证据补救路径（今日 DEFCON1 + 东财不可达双阻断，CLI 级证据不可得）
- **甲（推荐）**：入参替身版 E2E（`e2e_full_with_input.py`，替身输入绕开「生产 Top10 为空」）结果作为**阶段性证据**，产物内显式标 `substitute_input: true`。
- 乙：等数据侧修好网络后重跑真链。
- 丙：用离线固定 bar 快照做 unit 级 E2E（无外呼）。

### 9. gate 4 歧义：`trading_agents_lens.py:174` 里 `ollama_debate` 字面仍会被 grep 命中（4 处消费者）
- **甲（推荐）**：加显式 `mode` 字段作判据、**保留**字面（消费者改判据）。
- 乙：改字面（治标，但 4 处消费者需同步）。
- 丙：只登记。

---

**边界声明**：本件为只读文本投递，不构成授权、不写入 WorkBuddy 仓库、不执行交易/持仓动作。主人常驻指令已给定：按其回执行事；与主人已明确裁定冲突的条目，按第 5 项口径处理并登记。
