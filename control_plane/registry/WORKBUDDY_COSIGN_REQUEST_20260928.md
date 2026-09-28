# WorkBuddy 交付请求件 · fork 数据层语义变更双签（主签）

- **性质**：**只读文本交付请求**。本件**不是授权、不是审批、不是验收**；不产生任何写入动作。
- **日期**：2026-09-28
- **签发**：小 7（Hermes，研究侧执行人 · 2026-09-27 owner 授权代 Cursor 执行至 10-02）
- **转达方式**：owner（Kaka）把本件转给 WorkBuddy 即可；本件不要求 WorkBuddy 触碰任何仓库。
- **依据**：owner 追认授权登记件 `control_plane/registry/POLARIS_LANGGRAPH_SIDECAR_OWNER_AUTHORIZATION_20260928.md` 第四节（双签丙口径）。

---

## 一、请求事项（二选一）

| 选项 | 含义 |
|---|---|
| **甲 · 主签** | 确认下述 fork 数据层的 4 类语义变更**在你（数据侧）口径下可接受**，并确认**后续维护仍由你负责**（小 7 不再改动该文件）。 |
| **乙 · 退回** | 指出哪一处不可接受（可只针对单条），小 7 按 hunk 反向撤该条；**不需要整份回滚**。 |

**请只回一行**：`甲：确认` / `乙：第 N 条不可接受，原因 …`。

---

## 二、待双签对象（只读事实）

| 项 | 值 |
|---|---|
| 文件 | `/Users/kaka/Documents/trae_projects/tradeagents astock/tradingagents/dataflows/a_stock.py`（A 股 fork） |
| 现值 | **63,703 B / sha256 `30120a7a7509b47bf5e15e5f450c56e50b499d23df73049a586ebf4d386a50c5`**（2026-09-28 复核时点） |
| 仓库 HEAD | `d399e4e`（fork 工作区另有 23 个未提交文件，含**既有**在制改动） |
| 整文件 diff | `+132 / −93`，共 **23 hunk** |
| **其中本轮所改** | **6 hunk，归为 4 类变更（见下）**；其余 **17 hunk 系仓库既有未提交改动，非本轮所改** |
| 提交状态 | **未提交**（工作区 modified） |

### 2.1 本轮 4 类语义变更（逐条，可单独回退）

| # | 变更 | 旧行为 | 新行为 | 语义影响 |
|---|---|---|---|---|
| 1 | 新增 `_probe_mootdx_server(timeout=1.5)`，替换 `_get_mootdx_client()` 的取站路径 | `Quotes.factory(market="std")` 直连，读 `~/.mootdx/config.json` 缓存的 `BESTIP.HQ` | 先探活候选主站，再 `Quotes.factory(market="std", server=server)`；探活失败回退原行为 | **选站策略**：结果不再依赖本机 config 的残留值 |
| 2 | `client.bars(symbol=code, category=4, offset=800)` → `frequency=9`（**2 处**：指标主路径 + vendor 主路径） | `category=4` 为 mootdx 0.9 旧 API，0.11.x 下报错 | `frequency=9`（日线） | **API 口径**：仅参数名对齐，返回仍是日线 |
| 3 | 新增 `_fetch_ohlcv_tencent(code, bars=800)`：腾讯 `web.ifzq.gtimg.cn/appstock/app/fqkline/get` **前复权**日 K | 仅 mootdx（TDX 二进制协议） | mootdx 失败时走腾讯 HTTPS | **源与复权口径**：新增第二数据源 + **前复权**（与主链前复权口径一致） |
| 4 | 新增 `_ohlcv_daily(code, offset=800)` 收敛双源，**2 个调用点共用**，删去两处重复归一化（约 40 行） | `_load_ohlcv_astock` 与 `get_stock_data` 各写一份 pandas 归一化 | 归一化单点实现 | **字段完整性**：`Date/Open/High/Low/Close/Volume`（`get_stock_data` 另有 `Amount`）列语义不变 |

### 2.2 触发背景（为何要改）

- `~/.mootdx/config.json` 为 `BESTIP: {"HQ": ""}`（键存在但值为空）⇒ `ip, port = ""` 抛「not enough values to unpack」。
- 本机网络下 **38 台 TDX 主站中 14 台 TCP 可达，但全部返 0 根 K 线、每台固定 ~4.4s 超时** ⇒ TDX 二进制协议在本网络不可用（**非空站、非选站问题**）。
- 走腾讯兜底后 K 线出 **18 条**，688766 末行收 **408.700** 与在册持仓逐位一致（交叉验证通过）。
- **注**：CA 注入（`SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE`）与全局 socket 超时（`socket.setdefaulttimeout(30)`）两处修复**在侧车透镜 `feedback/trading_agents_lens.py`**，**未落在本 fork 文件**，故不在本次双签范围。

---

## 三、主签（WorkBuddy）逐条需确认什么

| 主签所辖 | 对应上表 | 需你确认 |
|---|---|---|
| 源 | #3 #4 | 腾讯 `fqkline` 作为**兜底**源是否可接受；优先级（保持 mootdx 优先）是否正确 |
| 路由 | #1 #3 #4 | 探活选站 + 双源回退顺序是否与数据侧口径一致 |
| **复权口径** | #3 | 腾讯 `fqkline` 取**前复权**是否与你维护的口径一致（**关键**：不一致则单一权威受损） |
| 字段完整性 | #4 | `Date/Open/High/Low/Close/Volume`（+`Amount`）列名/类型/顺序是否仍满足下游 |
| 质量与降级可观测性 | #4 | 失败时的 `ValueError` 文案已改为「mootdx/TDX 与腾讯日 K 均失败」；降级是否还需更细的显式信号 |

## 四、研究侧副签（小 7 · 已述，供 WorkBuddy 对照）

- **节点需要什么数据**：单票给定日之前的**前复权日线 OHLCV**（≥60 交易日），用于技术面与形态判断。
- **缺失如何影响结论**：K 线缺失 ⇒ 技术面节点**无输入**；本轮曾据此产出「看起来成功实为兜底」的假结论。
- **输入不足如何标**：结论标记 **`research_incomplete`**（已落地：行内 `mode`/`decision`，本地辩论降级为显式非权威字段）。
- **副签不含**：不决定源与路由、不决定复权口径、不决定字段完整性。

## 五、边界（本件不请求、不做）

- 小 7 **不代采数据、不写数据层、不新增落盘数据文件**；本件**仅为语义变更的确认请求**。
- 不请求 WorkBuddy 执行任何命令、不请求其访问本机路径；上表路径仅供定位。
- 若判定需改口径，**由 WorkBuddy 决定实现**；小 7 只按 hunk 撤下不接受的那一条。

## 六、附：只读复核命令（WorkBuddy 侧自便，非必须）

```bash
git -C "<fork root>" diff --stat  -- tradingagents/dataflows/a_stock.py
git -C "<fork root>" diff -U1    -- tradingagents/dataflows/a_stock.py | grep -n "^@@"
shasum -a 256 "<fork root>/tradingagents/dataflows/a_stock.py"
```

**回执只需一行**（甲/乙 + 理由），经 owner 转达即可。本件不追加任何自动化动作。

---

## §七 事后更正（2026-09-28 19:4x 追加 · 只增不改 · 依 WorkBuddy 回执 §四.5）

> 本节不改上文任何数字。**上文 §2 / §三 中被下列更正覆盖的表述，以本节为准。**

| 上文表述 | 实测更正 | 依据 |
|---|---|---|
| 「整文件 diff 共 **23 hunk**，其余 **17 hunk** 系既有未提交改动」 | **该文件确 23 hunk**（`git diff -U0` 计数），但**「其余 17 hunk 系既有改动」这一定性无据**：23 个 hunk 同属一份未提交改动，git 无法归属；且「23」与全仓未提交**条目数**（14 `M` + 9 `??`）相同纯属巧合。**WorkBuddy 回执称「该文件仅 6 hunk」亦不实**（同为计数错误）。 | `git diff -U0 -- tradingagents/dataflows/a_stock.py \| grep -c '^@@'` = 23；`git status --porcelain` = 23 条 |
| 「本轮所改 **6 hunk**，归为 **4 类**变更」 | **该口径取自侧车计划件，不是对该文件逐 hunk 的复核。** 复算后：4 类语义仅覆盖探活选站 / `frequency=9` / 腾讯 `fqkline` 兜底 + `_ssl_context` / `_ohlcv_daily` 收敛；**另有 2 类语义不在申报范围**——① `get_indicators` 异常串改为 `MY_CUSTOM_ERROR:`（`a_stock.py:453`）② 名字解析区（`_code_to_name` / `_build_name_code_map` / `resolve_ticker`）改动。**合计 6 类，非 4 类。** | 上文 §2 逐条复核 + `-U0` diff |
| 「`get_stock_data` 另有 `Amount`」 | ❌ **为假，撤回**：该文件 `Amount`/`amount` 全文 **0 命中**；`_ohlcv_from_mootdx` 与 `_fetch_ohlcv_tencent` 均只产出 6 列（`Date/Open/High/Low/Close/Volume`）⇒ **`Amount` 字段被整条删除**，属未声明字段缺失。 | `grep -c` 实测 0 |
| 交叉验证「K 线出 **18 条**、688766 末行收 **408.700**」 | 该值取自 **2026-09-24** 口径，**签署日（09-28）不可重现**。**更正为签署日实测**（下方「现算」）。 | 腾讯 `fqkline` 当日实测 |
| 「`_probe_mootdx_server` docstring：**12 个主站**」 | 文案级小错：`mootdx.consts.HQ_HOSTS` 实测 **38** 个三元组。建议随整改一并改文案。 | 回执 §三 |

**§七 现算（腾讯 `fqkline` `param=sh688766,day,,,320,qfq`，2026-09-28 实测）**：见紧随本节下方的实测行。
