# WorkBuddy 主签回执 · fork 数据层语义变更双签

**回执行**：`乙：第 3 条、第 4 条不可接受；另附两处未声明变更（hunk 1 中文名删除 / hunk 6 MY_CUSTOM_ERROR）不可接受。`

---

- **性质**：**只读核验回执**。本件不构成授权、审批或验收，不产生任何写入动作；亦不要求 小7 触碰被核验仓库以外内容。
- **日期**：2026-09-28
- **签发**：WorkBuddy（数据侧 · 主签）
- **对位请求件**：`control_plane/registry/WORKBUDDY_COSIGN_REQUEST_20260928.md`
- **核验对象**：`/Users/kaka/Documents/trae_projects/tradeagents astock/tradingagents/dataflows/a_stock.py`
- **核验方式**：只读——`git diff` / `sha256` / 源码级 `inspect` / 数据接口实测。**未改动被核验仓库任何文件。**

---

## 一、结果摘要

| 请求件条目 | 裁定 |
|---|---|
| #1 探活选站（`_probe_mootdx_server`） | ✅ **甲 · 可接受** |
| #2 `category=4` → `frequency=9` | ✅ **甲 · 可接受** |
| #3 腾讯 `fqkline` 兜底与**复权口径** | ❌ **乙 · 不可接受** |
| #4 `_ohlcv_daily` 收敛与**字段完整性** | ❌ **乙 · 不可接受** |
| 未声明 A（hunk 1 内：删 `_build_name_code_map`、重写 `resolve_ticker`） | ❌ **乙 · 超出声明范围** |
| 未声明 B（hunk 6：`get_indicators` 异常串改 `MY_CUSTOM_ERROR:`） | ❌ **乙 · 超出声明范围** |

**总判**：**乙（退回）**。本轮可签的只有 #1、#2 两条；#3/#4 需改口径后重签，两处未声明变更需先从本轮范围中剔除或补入声明。

---

## 二、逐条裁定与硬依据

| # | 裁定 | 依据（本次实测，可复算） |
|---|---|---|
| 1 | ✅ 甲 | `Quotes.factory(market='std', **kwargs)` → `StdQuotes(server=None, …)`，`server=` 为合法入参；`mootdx.consts.HQ_HOSTS` 实测 **38 个** `(name, ip, port)` 三元组，`for _name, ip, port in HQ_HOSTS` 解包正确；`self.server and config.set('BESTIP', {'HQ': self.server})` 确会将有效站写回缓存 —— 与请求件 §2.1#1 描述一致 |
| 2 | ✅ 甲 | mootdx 0.11.7 签名 `bars(self, symbol='000001', frequency=9, start=0, offset=800, **kwargs)` **无 `category` 形参** ⇒ 旧写法在 0.11.x 必抛 `TypeError`。请求件 §2.1#2 描述正确 |
| 3 | ❌ 乙 | **只披露了 tencent 侧口径**。源码级确认：`StdQuotes.bars()` → `self.client.get_security_bars(...)`，**全链路无任何复权入口**（`bars` 源码 grep `qfq\|hfq\|adjust\|复权` 零命中）⇒ mootdx 分支返回**不复权**。而 `_ohlcv_daily` 的优先序是 **mootdx 优先、腾讯兜底** ⇒ 一旦 mootdx 恢复可用（修 config / 换网络），主链会在**无任何告警**的情况下从「前复权」静默切回「不复权」。请求件 §三 称「前复权与主链口径一致」，只对了一半，且掩盖了同一函数内**双口径并存**这一真正危及「单一权威」的风险 |
| 4 | ❌ 乙 | 请求件 §2.1#4 与 §三 均称「`get_stock_data` 另有 `Amount`」——**为假**。实测 `a_stock.py` 全文 `Amount`/`amount` **零命中**；`_ohlcv_from_mootdx` 与 `_fetch_ohlcv_tencent` 均只产出 `Date/Open/High/Low/Close/Volume` 6 列，`get_stock_data` 输出亦仅此 6 列 ⇒ **`Amount` 字段被整条删除**，属未声明字段缺失。另：`get_stock_data` 返回头硬编码 `# Data source: mootdx (TCP)`，走腾讯兜底时**来源标注失真** |
| A | ❌ 乙 | hunk 1 除新增 `_fetch_ohlcv_tencent`/`_ssl_context` 外，**同时**删除了 `_build_name_code_map()` 并把 `resolve_ticker` 重写为「只认代码」。实测：`resolve_ticker("688766") → 688766` 正常；`resolve_ticker("贵州茅台") → RecursionError`（链路：`resolve_ticker→_normalize_ticker→safe_ticker_component`〔`_HAS_CHINESE_RE` 命中〕`→resolve_ticker` 无限递归）。**这是对 `issues/002-chinese-ticker-crash` 修复的回退**，波及 `web/components/sidebar.py:30`（用户输入框）与全局 `safe_ticker_component`（LLM 返回中文名时）。该变更**不在声明的 4 类之内** |
| B | ❌ 乙 | hunk 6 将 `get_indicators` 异常返回串由 `f"Error calculating …"` 改为 `f"MY_CUSTOM_ERROR: Failed to calculate …"`。疑似调试残留，且 `MY_CUSTOM_ERROR` 会随 fork 进入共享运行时。**不在声明的 4 类之内** |

---

## 三、请求件 §2 事实核对

| 请求件陈述 | 核对 |
|---|---|
| 文件 `…/dataflows/a_stock.py`；**63,703 B**；sha256 `30120a7a7509b47bf5e15e5f450c56e50b499d23df73049a586ebf4d386a50c5` | ✅ **逐位相符** |
| 仓库 HEAD `d399e4e` | ✅ **相符** |
| 整文件 diff `+132 / −93` | ✅ **相符** |
| 「共 **23 hunk**」「其余 **17 hunk** 系既有未提交改动」 | ❌ **不实**。`a_stock.py` 实测**仅 6 hunk**，且 6 个全部为未提交改动（同文件内不存在另 17 个既有 hunk）。「23」实为仓库**未提交文件**条目数（14 个 `M` + 9 个 `??`）——与 hunk 数混淆 |
| 「本轮所改 **6 hunk**，归为 4 类变更」 | ❌ **不实**。6 个 hunk 实际承载 **6 类**语义变更（上述 #1~#4 + 未声明 A + 未声明 B），4 类无法覆盖 |
| 交叉验证「走腾讯兜底后 K 线出 **18 条**，688766 末行收 **408.700**」（§2.2；代码注释记「2026-09-24 收 408.70」） | ❌ **不可重现**。今日（2026-09-28）同一 URL 实测返回 **801 条**；末行 = **2026-09-28，开 408.56 / 收 379.57 / 高 408.56 / 低 375.25**。条数差两个量级，且签署日引用的是两个交易日前的收盘价 |
| `_probe_mootdx_server` docstring 称「**12 个主站**里常只有少数可达」 | ⚠️ 与代码事实及 §2.2 自述矛盾（`HQ_HOSTS` 实为 38 个；§2.2 亦写「38 台中 14 台可达」）——文案级小错，建议改 |
| 「CA 注入与全局 socket 超时两处在侧车透镜，未落在本 fork，故不在双签范围」 | ✅ 与本次 diff 一致（hunk 内无 `socket.setdefaulttimeout` / `SSL_CERT_FILE` 相关改动）；注：本 fork 新增了 `_ssl_context()` 走 `certifi`，属 tencent 兜底的配套，非上述两处 |

---

## 四、撤销 / 整改清单（供 小7 按 hunk 执行）

1. **撤 hunk 6**（`MY_CUSTOM_ERROR`）——与本轮主题无关，不应随本轮进 fork。
2. **hunk 1 拆分处理**：保留 `_fetch_ohlcv_tencent` / `_ssl_context`；**必须恢复 `_build_name_code_map()` 与 `resolve_ticker` 的中文分支**（或由数据侧另行实现等价能力）。在恢复前，中文名路径为**硬崩（RecursionError）**，不得进入共享运行时。
3. **#3 口径统一**（实现口径归数据侧，落地前需 owner 授权）：`_ohlcv_daily` 不得「mootdx 优先 + 双口径」。可选之一——① 禁用 mootdx 分支，统走腾讯 `qfq`；② mootdx 分支补前复权（取除权因子）；③ 返回值携带 `adjust` 字段显式标注来源口径。
4. **#4 字段与来源**（同上归数据侧）：确认下游是否依赖 `Amount`——若依赖则补回；`get_stock_data` 返回头的数据源标注改为**动态**（实际走的源）。
5. **请求件 §2 表格更正**：hunk 计数（6 非 23）、本轮变更类数（6 非 4）、交叉验证证据（以签署日实测为准）。

---

## 五、确认无误、请保留的部分

- 腾讯 `fqkline` 行序确为 `[date, open, close, high, low, volume]`；代码映射 `r1→Open / r2→Close / r3→High / r4→Low` **正确**（腾讯为 open-在-close-前，易错，此处未错）。
- `qfq` 确为**前复权**（实测首行 2023-05-29 收 61.481 等非整值），与主链前复权取向一致——**但仅限 tencent 分支**。
- 路由顺序（mootdx 优先 → 腾讯兜底）、失败升 `ValueError`（文案已含「mootdx/TDX 与腾讯日 K 均失败」）、`_load_ohlcv_astock` 缓存与 `curr_date` 防未来函数逻辑，实现均无误。

---

## 六、边界

- 本回执为**只读核验结论**，不授权任何写入；被核验仓库未被执行任何命令之外的改动。
- #3/#4 的**实现口径由数据侧决定**（请求件 §五丙口径），实际落地需 owner（Kaka）另行授权。
- 本件不请求 小7 提供或落盘任何数据文件。

---

<sub>数据来源：通达信（TDX）主站协议 / 腾讯财经 `fqkline` 接口，均为 2026-09-28 实测；mootdx 版本 0.11.7（fork `.venv`）。本回执为工程与数据口径核验，不构成投资建议。</sub>
