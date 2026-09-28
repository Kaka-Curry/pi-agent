# FORK A股 补丁声明件 · a_stock.py · 2026-09-28

> **性质**：**声明件**（declaration），非授权件、非回执件。用途＝把 fork
> `tradingagents/dataflows/a_stock.py` 当前工作区改动**逐项声明**给数据侧（WorkBuddy），
> 供其副签（co-sign）。**本件不写入 fork 仓库**，落在本仓 `control_plane/registry/`。

## §0 依据与边界

- 授权链：主人裁「甲」三项（①撤 `MY_CUSTOM_ERROR` ②名字解析区回 HEAD ③禁 mootdx 分支统走腾讯 qfq）
  ＋ Perplexity 第三轮回执 **1甲 / 2甲**（P1 缓存新鲜度、P2 名表兜底）。
- 数据侧既有回执（逐字）：「**乙：第 3 条、第 4 条不可接受；另附两处未声明变更
  （hunk 1 中文名删除 / hunk 6 MY_CUSTOM_ERROR）不可接受。**」
- 边界：只声明、不提交、不 push、不整份 `checkout`；不代数据侧定性。

## §1 文件事实面（2026-09-28 实测 · 只读）

| 项 | 值 |
|---|---|
| fork 仓库 | `/Users/kaka/Documents/trae_projects/tradeagents astock` |
| fork HEAD（短） | `d399e4e` |
| 目标文件 | `tradingagents/dataflows/a_stock.py` |
| 体量 | **72,311 B** |
| sha256（现值） | `c9712224697750460ff33aecc44ffc72246867afd68338d9b477d9bd6540fde4` |
| 与 HEAD 差异 | **+324 −70** |
| hunk 数 | **21** |
| 提交状态 | **未提交**（工作区 modified） |
| 工作区总况 | **14 modified ＋ 9 untracked**（其中 13 个 modified 与 9 个 untracked 与本补丁无关） |

> 说明：请求件 §0 记载的 `66,252 B / 8ba459bb…e25e7b4 / +146 −44 / 9 hunk` 为 **1甲/2甲 落地前**快照，
> 现已被本表取代（**旧值禁止续用**）。

## §2 声明清单（逐项 · 与授权链对位）

| # | 变更 | 授权依据 | 状态 | 数据侧前次态度 |
|---|---|---|---|---|
| 1 | 名字解析区（`_build_name_code_map` / `resolve_ticker`）整体回 HEAD 内容，撤回「中文名删除」 | 主人裁甲② | 已落 | hunk 1 曾判**不可接受** ⇒ 已按裁定撤回 |
| 2 | 撤 `MY_CUSTOM_ERROR` → `Error calculating {indicator} for {code}: …` | 主人裁甲① | 已落 | hunk 6 曾判**不可接受** ⇒ 已按裁定撤回 |
| 3 | `_ohlcv_daily` 单一权威＝腾讯 `fqkline`（HTTPS・qfq/前复权）；mootdx **不入路由**（helper 函数保留） | 主人裁甲③ | 已落 | 第 3 条曾判不可接受 ⇒ 按裁定改口径 |
| 4 | provenance 头：`# Data source: mootdx (TCP)` → `# Data source: tencent fqkline (HTTPS, qfq/前复权)` | 随 #3 一致性更正（自我误标修正） | 已落 | 第 4 条曾判不可接受 |
| 5 | **P1** 缓存新鲜度：`mtime.date()==today` → `_cache_is_fresh()` 末日判据 ＋ `POST_CLOSE_HHMM=(15,5)` 收盘后强制复取 | PPX v3 回执 **1甲** | 已落 | **新增声明（此前未提交给数据侧）** |
| 6 | **P2** 名表：离线名表（env `TRADINGAGENTS_ASTOCK_NAME_TABLE`）为主 ＋ 腾讯 `smartbox` 兜底 ＋ 两路皆断显式报「解析不可用」 | PPX v3 回执 **2甲** | 已落 | **新增声明（此前未提交给数据侧）** |

**结论**：数据侧原判不可接受的 4 处（第 3、4 条＋hunk 1＋hunk 6）**均已按主人裁定整改**；
本次新增 **#5 / #6** 两个变更类，须由数据侧并入副签范围。

## §3 核验源（本机实测 · 2026-09-28）

- 通达信（TDX）主站协议：38 台候选中 14 台 TCP 可达，**全部返回 0 根 K 线** ⇒ 本机不可用。
- 腾讯财经 `fqkline` 接口：**HTTP 200**，返回含 `attrs={'adjust':'qfq','source':'tencent_fqkline'}`。
- `mootdx` 版本 **0.11.7**（`to_data()` 支持 `adjust='qfq'/'hfq'`、`vol→volume`、原始含 `amount`）。
- 说明：mootdx 支持复权一事**不改变**本补丁口径 —— 按主人裁定，路由一律走腾讯 qfq（单一权威）。

## §4 声明件自述

- 本件为**新增件**（只增不改原则不影响新件）；不写入 fork 仓库、不改 fork 任何文件。
- 本件**不构成**投资建议、不构成授权；不替代数据侧回执。
- 待办：数据侧副签后，按 **3乙** 口径以**单文件 vendor-fork patch** 提交（不与 fork 其它 22 项无关改动混提）。

