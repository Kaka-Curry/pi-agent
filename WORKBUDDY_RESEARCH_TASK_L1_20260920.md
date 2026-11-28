# WorkBuddy 检索任务单 · L1 战略观察对象独立基本面底稿（**v3 / 规则化 L1**）

> 下达：Kaka　|　整理：pi agent（2026-09-20；v3 适配 L1 规则化）　|　执行：WorkBuddy
> 关联：`config/longhold_watchlist.json`（**l1_rules = L1 规则**；l1_v0 已降为审计参考）
> 　　　`docs/LONGHOLD_WATCHLIST_L1_L2.md`（三层语义 + 规则口径）　|　L1 页面：`http://127.0.0.1:8000/#tab-longhold`
> 目标：把 L1 页面里现在**只有中性标签、没有内容**的「独立基本面审计」补成有出处的底稿。

---

## 0. 为什么做这件事（一句话）

L1（**规则算出的 ~19 只**）是**研究观察层**，页面上的 rank / score_v3 只说明「近期技术状态」，**不能当长期持有依据**。
本任务把这批标的（含 13 只真实持仓）**缺少的带出处长期基本面底稿**补出来。

**关键认知**：L1 不是手写名单，而是**每日重算**的规则输出 ⇒ 底稿必须**绑定 as_of**；
且「L1 ∩ L2 = 2」说明**算出来的票与我的持仓大部分不重合** —— 这本身就是本任务要研究的内容，
但**严禁**写成调仓/换股建议。

**这不是**买入名单、不是推荐、不是交易池。

---

## 1. 硬约束（违反即作废，逐条自检）

| # | 约束 |
|---|---|
| 1 | **只读**：不得写入 `config/longhold_watchlist.json`、`config/roles.json`、`data/portfolio.json`、`data/dual_account_holdings.json`、`data/holdings.json` |
| 2 | **不得触碰**：PIT 快照（POOLSNAP/RANKSNAP）、`output/research/*_pit/chain.jsonl`、`universe.py`、任何回填文件 |
| 3 | **不得代替人工**：`promotion_gate6.approvals` 只能由 Kaka 填；不得出现「已批准 / 建议纳入 L1 / 建议晋升 / 建议归槽」 |
| 4 | **禁止交易措辞**：不得出现 买入/卖出/加仓/减仓/清仓/目标价/仓位建议 |
| 5 | **禁止禁用数据源**：`rec_backfill_topN.csv`、`rec_backfill_picks.csv`、`rec_backfill.json`、`paper_ab_picks.csv`、`replay_attribution.json` |
| 6 | **不得编造**：每条事实必须带 `as_of`（日期）+ 出处 URL/文件名；查不到就写 `UNKNOWN` + `reason`，**不得推测补位** |
| 7 | **不得改优先级/风险等级**：搜索结果只是资料，不参与风控、不改变 trend_state / promotion_status |
| 8 | 结果**只增不删**：新版本另存，不覆盖上一版 |

---

## 2. 标的范围：**规则产出的 L1 ∪ 实际持仓**（★ 2026-09-20 改为规则化）

> **L1 不再是手写名单**，而是由确定性规则每日算出（`config/longhold_watchlist.json::l1_rules` →
> `agent/l1_selector.py`）。规则 = 槽位关键词命中 → 准入（在 L0 内 + 有 PIT rank）→
> 槽内按 score_v3 取 top-K + 滞后。**计算不读持仓**。
> ⇒ 名单会变，因此**底稿必须绑定 as_of**，名单变化时**增量补写，不得覆盖旧版**。

**请覆盖的集合 = L1 ∪ L2**（当前 19 ∪ 13，交集 2 ⇒ 共 **30 只**）

来源（只读）：
- L1：`GET http://127.0.0.1:8000/api/longhold/watchlist` 的 `l1_entries`（含 `slot` / `slot_rank` / `selected_reason`）
- L2：`data/dual_account_holdings.json`（13 只）

### 2.1 当前 L1（**as_of 2026-09-20，规则产出，会变——仅供本版对齐**）

| 槽位 | K | 规则选中（括号为当日 PIT rank） |
|---|---|---|
| A1 AI光互连/CPO | 3 | 光迅科技(2)、长光华芯(5)、太辰光(6) |
| A2 半导体设备 | 3 | 精测电子(3)、拓荆科技(9)、华兴源创(13)✅持仓 |
| A3 半导体材料耗材 | 3 | 华海诚科(4)、广钢气体(8)、中船特气(11) |
| A4 存储/模拟/芯片设计 | 3 | 普冉股份(1)、北京君正(33)、恒烁股份(36) |
| A5 AI基建/先进制造 | 3 | 香农芯创(25)、**大族激光(28)**✅持仓、深科技(42) |
| S1 医疗健康 | 3 | 津药药业(14)、凯莱英(65)、三生国健(95) |
| S2 消费/高股息/防御 | 2 | 莲花控股(92)（该槽母池内几乎无标的） |

### 2.2 13 只实际持仓（**必须逐只做 F12 核对**）

进取：大族激光 10.28%、江波龙 17.91%、长飞光纤 11.74%、德科立 11.35%、大普微 10.33%、
深南电路 9.92%、光库科技 7.67%、养元饮品 6.89%、天通股份 6.82%、华兴源创 3.89%、东威科技 3.36%
稳健：长芯博创 66.41%、智立方 36.45%

> ★ **只有 2 只持仓同时在规则 L1 内**（大族激光、华兴源创）。其余 11 只不在——这是**有信息量的事实**，
> 请写进报告（在“人工判断点”一节），但**不得写任何调仓/换股/买入卖出建议**。

---

## 3. 每只票要填的 14 个字段（逐字段给 as_of + 出处）

### F1–F11：原有基本面字段

| # | 字段 | 内容要求 | 缺失时 |
|---|---|---|---|
| F1 | `business_mix` | 主营与收入结构（最新年报+中报），分产品/分地区占比 | `UNKNOWN` |
| F2 | `customers` | 前五大客户占比、关联交易、集中度趋势 | `UNKNOWN` |
| F3 | `supply_chain` | 上游关键料、单点供应商、海外依赖、自给率 | `UNKNOWN` |
| F4 | `competitors` | **直接竞品名单**（含代码）与份额对比 —— 项目内**无法自动判定** | `UNKNOWN` |
| F5 | `capacity` | 产能、扩产项目、投产时间表、认证/送样/客户导入进度 | `UNKNOWN` |
| F6 | `earnings` | 最新业绩预告/快报/月度经营数据（注明归母/扣非） | `UNKNOWN` |
| F7 | `ownership` | 股东结构、**解禁时间表**、质押、减持计划 | `UNKNOWN` |
| F8 | `contracts` | 重大合同/订单（金额、期限、对手方） | `UNKNOWN` |
| F9 | `dividend` | **S1/S2 必填**：股息率、分红率、派息连续性、分红政策原文 | `UNKNOWN` |
| F10 | `risks` | 诉讼、监管问询、安全生产、环保、退市/ST 风险 | `UNKNOWN` |
| F11 | `sources` | 每条事实出处 `{url|file, title, date}` | — |

### F12–F14：**v2 新增**（专治本次核对暴露的问题；v3 继续适用）

| # | 字段 | 填写要求 | 为什么必须 |
|---|---|---|---|
| **F12** | `holding_facts` | **13 只持仓逐只核对**：建仓日、成本价来源、当前权重、**账户归属**（进取/稳健）。非持仓写 `NOT_HELD`。 | 已发现两处**槽位/账户错配**：`603156 养元饮品` 槽位 S2 却在**进取**账户；`300548 长芯博创` 槽位 A1 却在**稳健**账户。**★ Kaka 2026-09-20 已裁决「先不动」**（他本人会逐步调仓）：你**只记录事实**，**禁止**建议改槽位 / 改账户 / 调仓 / 换股，也禁止据此写任何动作或优先级 |
| **F13** | `slot_rationale` | 逐只写「为什么归这个槽位」的一句话依据（按**收入结构**，不是按行情/概念） | 规则靠主题标签归槽，而标签**不可靠**；`002008 大族激光` 靠人工覆盖才归 A5，需证据支撑；每个 L1 成员都需要一份可复核的归槽依据 |
| **F14** | `business_reality` | 对**标签可疑**的标的，用年报口径确认业务实质：`301666 大普微`、`601869 长飞光纤`、`002008 大族激光`、`600330 天通股份`、`300604 长川科技`（**无标签**） | 现标签与业务实质不符（例：大普微被标为「光模块/CPO/硅光」），若以此归槽会系统性错误 |

**出处优先级**：交易所公告/年报中报（PDF）＞ 公司官网/投资者关系 ＞ 券商研报 ＞ 权威行业媒体。
**禁止**用论坛、股吧、自媒体摘要作为唯一出处。

---

## 4. 交付物（两个文件，都在项目根）

### 4.1 机器可读：`output/research/l1_fundamental_dossier_20260920.json`

```json
{
  "schema": "L1_FUNDAMENTAL_DOSSIER/v3",
  "l1_rule": "L1_RULE/v1（规则产出，非手写名单）",
  "l1_as_of": "20260918",
  "generated_at": "2026-09-20",
  "generated_by": "workbuddy",
  "l1_config": "config/longhold_watchlist.json (v3, L1=20)",
  "read_only_note": "研究底稿；不构成买卖建议；不改任何配置/持仓/PIT",
  "tickers": [
    {
      "ts_code": "002281.SZ",
      "name": "光迅科技",
      "slot": "A1_AI光互连_CPO龙头",
      "role": "CANDIDATE_LONGHOLD",
      "is_held": false,
      "in_l0_pit_pool_193": true,
      "fields": {
        "business_mix": {"value": "…", "as_of": "2026-06-30", "sources": [{"url": "…", "title": "…", "date": "…"}]},
        "customers":    {"value": "…", "as_of": "…", "sources": []},
        "supply_chain": {"value": "…", "as_of": "…", "sources": []},
        "competitors":  {"value": [{"ts_code": "…", "name": "…", "note": "…"}], "as_of": "…", "sources": []},
        "capacity":     {"value": "…", "as_of": "…", "sources": []},
        "earnings":     {"value": "…", "as_of": "…", "sources": []},
        "ownership":    {"value": "…", "as_of": "…", "sources": []},
        "contracts":    {"value": "…", "as_of": "…", "sources": []},
        "dividend":     {"value": "… | NOT_APPLICABLE", "as_of": "…", "sources": []},
        "risks":        {"value": "…", "as_of": "…", "sources": []},
        "holding_facts": {
          "value": {"is_held": true, "account": "aggressive | stable | NOT_HELD",
                    "weight_pct": 9.92, "cost_price": "…", "entry_date": "…", "cost_source": "…"},
          "as_of": "…", "sources": []
        },
        "slot_rationale": {"value": "归 A1 依据：2025 年报光模块收入占比 …%", "as_of": "…", "sources": []},
        "business_reality": {"value": "仅标签可疑的标的必填；否则 NOT_REQUIRED", "as_of": "…", "sources": []}
      },
      "unknown_fields": ["…"],
      "unresolved_questions": ["…"]
    }
  ]
}
```

### 4.2 人读：`output/research/l1_fundamental_dossier_20260920.md`

每只票一节：**槽位 → 待回答的核心问题 → 已知事实（带出处）→ UNKNOWN 清单 → 需 Kaka 人工判断的点**
（人工判断点必须单列，例如：账户/槽位错配如何处置）

---

## 5. 验收自检（交回前逐条打勾）

- [ ] **L1 ∪ L2 共 30 只全部有记录**（当前 L1 19 + L2 13 − 交集 2；以实际拉取的 `l1_entries` 为准）
- [ ] 每只票 F1–F11 都有条目，缺失项**显式写 `UNKNOWN`**（不是留空）
- [ ] **13 只持仓的 `holding_facts` 全部填了**（若填写多于/少于 13 只，说明与 L2 不符 → 必须报告）
- [ ] **全部 L1 成员的 `slot_rationale` 已填**（依据收入结构，不引用行情/概念热度）
- [ ] **标签可疑/缺失的 `business_reality` 已填**（至少：大普微、长飞光纤、大族激光、天通股份、长川科技）
- [ ] 报告里写明本版绑定的 **as_of**（L1 名单与快照日期）
- [ ] 每条事实带 `as_of` 日期，且 `sources` 非空（除 UNKNOWN 项）
- [ ] 全文**无**买入/卖出/加仓/减仓/清仓/目标价/仓位建议
- [ ] 全文**无**「已批准 / 建议纳入 L1 / 建议晋升 / 建议归槽」类表述
- [ ] 未写入任何配置文件、未触碰 PIT/快照/持仓/universe
- [ ] 未引用第 1 节列出的任何禁用数据源
- [ ] `S2 养元饮品` 的 `dividend` 字段已尽力填全（该槽唯一硬判据）
- [ ] 末尾附「本次未能取得的资料 + 原因 + 建议的下一步查法」
- [ ] **账户/槽位错配只记录、不提建议**（已裁决先不动；不得出现修改槽位/账户/持仓的任何建议）

---

## 6. ⚠️ 不必做的事（数据已自动更新，别重复劳动）

| 数据 | 覆盖它的自动化 | 时间 |
|---|---|---|
| 全 A 日线增量 + 面板重建（`panel_all_a` / `panel_long` / `byday`） | `automation-1787365089149`（**唯一日度拉取方**；`automation-1786757915591` 已于 2026-09-20 改为**只读校验**，不再重复拉） | 每交易日 16:30 |
| 池内日线多年 + vipdoc `.lc1/.lc5/.day` | `update_vipdoc.sh`（`automation 6cddf9a7`） | 每交易日 15:30 |
| 分钟线 1/15/30min + 动态候选域 | `cron_minute_fetch.sh`（crontab `35 15 * * 1-5`）+ **主链 step 0 `minute_catchup.sh` 兜底**（2026-09-20 新增） | 每交易日 |
| 每日决策链 | `automation-1788000123742` / launchd `com.kaka.daily-decision`（`run_daily_decision.sh --no-download`） | 每交易日 18:00 |

> 已修复的缺口（2026-09-20）：`cron_minute_fetch.sh` 在 **09-18 未触发** ⇒ 1min 停在 09-11、15/30min 停在 09-17；**已手工补跑至 2026-09-18**，并在主链 step 0 加了自动兜底。不必重复。

---

## 8. 子任务 B · 主题标签核验（**2026-09-20 新增**，优先级高）

### 8.1 背景（必读，为什么不能直接改标签）

L1 里 19 个成员中有 **14 个**的归槽来源是 `SLOT_SOURCE_TAG_UNVERIFIED` ——
意思是「**只能靠主题标签归槽，而标签没有证据**」，不是「标签一定错」。

🔴 **不能直接改 `universe.py::STOCK_THEME_TAGS`**：`pool_snapshot.py::MANAGED_POOL_HASH`
冻结了 md5(`universe.py`)（当前 `ede6b6f46678847149e94dfee989c6a2`），**改一个字符即触发**
`UniverseHashMismatch`，会炸掉池快照 / 观察期日链 / 既有实验复现。

✅ 正确做法：把**证据与核验结论**写进旁挂层 → `B/data/theme_tag_evidence.json`
（**只增、带生效日、PIT 过滤**）；回写 universe.py 留到观察期结束后一次性人工复核。

### 8.2 你的任务

对下面 **19 只**逐只检索**原始出处**，给出可核验的结论；**不要**写任何代码、不要改 universe.py、
不要建议调仓/换股/改槽位。

| # | 代码 | 名称 | 当前标签 | 待证事项 |
|---|---|---|---|---|
| 1 | `301666.SZ` | 大普微 | 光模块、CPO、硅光 | **行业=IT设备、业务为企业级 SSD**（疑错标）→ 需年报主营业务构成 |
| 2 | `002008.SZ` | 大族激光 | 激光设备、**CPO**、长期核心 | 激光设备商是否真有 CPO 相关收入（占比多少） |
| 3 | `601869.SH` | 长飞光纤 | **隔离器旋片**、CPO、光纤 | 「隔离器旋片」是否属实；光纤主业与光模块受益度 |
| 4 | `600330.SH` | 天通股份 | 磁性材料、电子 | 是否漏标「半导体材料 / 设备」（收入占比） |
| 5 | `600186.SH` | 莲花控股 | 消费、非主线观察 | S2 槽唯一候选，主营构成本身（食品？） |
| 6 | `002281.SZ` | 光迅科技 | 光模块一线、CPO核心 | 营业收入中光模块占比 |
| 7 | `688048.SH` | 长光华芯 | 光芯片、CPO | 光芯片下游是否以光模块为主 |
| 8 | `300570.SZ` | 太辰光 | 光器件、CPO | 光器件（连接器/隔离器）收入占比 |
| 9 | `300567.SZ` | 精测电子 | 测试设备、面板、CPO链 | 半导体 vs 面板检测设备收入结构 |
| 10 | `688072.SH` | 拓荆科技 | 半导体设备、薄膜 | 薄膜沉积设备主营（无争议则标 VERIFIED） |
| 11 | `688001.SH` | 华兴源创 | 测试设备、面板、CPO链 | 半导体 vs 面板检测收入结构 |
| 12 | `688535.SH` | 华海诚科 | 封装材料、HBM | 环氧塑封料与 HBM 相关产品的实际收入/进展 |
| 13 | `688548.SH` | 广钢气体 | 电子特气、半导体材料、耗材、国产替代 | 电子大宗气体 vs 特气收入占比 |
| 14 | `688146.SH` | 中船特气 | 电子特气、WF6、国产替代 | 主营特气品种与收入占比 |
| 15 | `688766.SH` | 普冉股份 | 存储、NOR、利基 | NOR Flash/EEPROM 收入占比 |
| 16 | `300223.SZ` | 北京君正 | 存储、DRAM、MCU | 存储 vs MCU 收入结构 |
| 17 | `688416.SH` | 恒烁股份 | 存储、NOR | NOR Flash 主营 |
| 18 | `600488.SH` | 津药药业 | 医药、非主线观察 | 主营药品/原料药结构 |
| 19 | `688336.SH` | 三生国健 | 医药、创新药、非主线观察 | 主营生物药结构与在研管线 |

### 8.3 交付格式（直接写进 `B/data/theme_tag_evidence.json` 的 `records`）

```json
{
  "ts_code": "301666.SZ",
  "tag": "光模块",
  "verdict": "REJECTED",
  "reason": "主营业务为企业级 SSD，非光模块",
  "evidence": "《2025 年年度报告》主营业务分产品构成：企业级 SSD 收入 x.xx 亿元、占比 xx%（页码/链接）",
  "verified_by": "workbuddy→pending_user_confirm",
  "verified_at": "2026-09-20",
  "effective_from": "20260920"
}
```

- `verdict` 只能是 `VERIFIED` / `REJECTED` / `ADDED`
- `effective_from` 必须 `YYYYMMDD`，**且不得早于你检索到该信息之日**（否则就是前视）
- **证据必填**：无原始出处的结论一律不写；拿不到就写 `UNKNOWN` 并说明原因
- `verified_by` 先写 `workbuddy→pending_user_confirm`，**最终由 Kaka 确认后才算生效**

### 8.4 验收

- [ ] 19 只逐只给出结论或 `UNKNOWN` + 原因（不得留空）
- [ ] 每条结论都有**原始出处**（年报/公告/招股书，含期间与原文要点）
- [ ] 未修改 `universe.py` / 未改任何既有文件 / 未改 PIT / 未改持仓
- [ ] 未提出任何调仓、换股、改槽位建议
- [ ] 回话：只报「多少只已核验 / 多少 UNKNOWN / 最值得注意的 3 条」

---

## 9. 子任务 C · 技术路线证据抓取（**2026-09-20 新增**，有时限：2026-10-31）

### 9.1 背景

A 侧新建了「技术路线标签层 v1」：
`config/tech_route_taxonomy_v1.json`（14 条固定枚举路线）+ `config/tech_route_company_evidence_v1.json`（12 条公司证据）。
目前这 **12 条全部是 `TAG_UNVERIFIED`（待核验）、`evidence_locator` 全空**。

🔴 **宽限期至 2026-10-31**：到期后仍无真实证据的成员**必须退出 L1**。本任务就是补证据。

### 9.2 你的任务

逐只检索**年报 / 中报 / 交易所公告**，为下列 12 只找到「主营业务分产品收入构成」等**可定位**的依据：

| 序号 | 代码 | 名称 | 声明的技术路线 | 待证事项 |
|---|---|---|---|---|
| 1 | `002281.SZ` | 光迅科技 | AI_NETWORKING | 光模块/光器件收入占比与主要客户 |
| 2 | `300308.SZ` | 中际旭创 | AI_NETWORKING | 光模块收入占比与主要客户 |
| 3 | `300394.SZ` | 天孚通信 | AI_NETWORKING | 光引擎/光器件收入占比 |
| 4 | `300570.SZ` | 太辰光 | AI_NETWORKING | 光器件（连接器/隔离器）收入占比 |
| 5 | `300620.SZ` | 光库科技 | AI_NETWORKING | 光器件收入占比 |
| 6 | `688535.SH` | 华海诚科 | ADVANCED_PACKAGING | 封装材料收入占比、HBM/先进封装相关产品 |
| 7 | `301308.SZ` | 江波龙 | AI_MEMORY | 企业级 SSD / 存储模组收入占比 |
| 8 | `002916.SZ` | 深南电路 | DATACENTER_BUILDOUT + AI_NETWORKING | 高多层板 / 服务器 PCB 收入占比 |
| 9 | `300760.SZ` | 迈瑞医疗 | HEALTHCARE_CORE | 医疗器械核心业务（**S1 不要求 AI 路线**） |
| 10 | `603156.SH` | 养元饮品 | CONSUMER_CASHFLOW | 主营构成 + 股息率/分红连续性 |
| 11 | `002008.SZ` | 大族激光 | **无** | 判断：补齐路线 还是 确认为 LEGACY_THEME_ONLY（A5 人工 override 不变） |
| 12 | `688700.SH` | 东威科技 | **无** | 同上 |

### 9.3 🔴 输出：**只写一个提案文件**（不要改 A 的任何文件）

路径（**仅此一个文件**）：
`/Users/kaka/stock 0518/adaptive_factor_search/output/research/tech_route_evidence_proposal_20260920.json`

格式：

```json
{
  "schema": "TECH_ROUTE_EVIDENCE_PROPOSAL/v1",
  "generated_at": "2026-09-20",
  "generated_by": "workbuddy",
  "source_config": "stock-selector/config/tech_route_company_evidence_v1.json",
  "read_only_note": "本文件是**提案**；不直接生效。最终由 Kaka 确认后由 pi agent 写入 A 侧配置。",
  "records": [
    {
      "ts_code": "002281.SZ",
      "name": "光迅科技",
      "tech_routes": ["AI_NETWORKING"],
      "evidence_source_type": "ANNUAL_REPORT",
      "evidence_locator": "《2025 年年度报告》第四节·主营业务分产品：光模块收入 x.xx 亿元、占比 xx%（页码或 PDF 链接）",
      "evidence_as_of": "20260429",
      "valid_from": "20260920",
      "proposed_evidence_level": "PRIMARY_DISCLOSURE",
      "proposed_reason": "年报口径主营业务构成直接支持 AI_NETWORKING",
      "notes": "仅事实描述，不得出现投资结论",
      "reviewer": "workbuddy→pending_user_confirm",
      "reviewed_at": "2026-09-20"
    }
  ],
  "unresolved": [{"ts_code": "...", "reason": "未找到可定位的年报口径依据"}]
}
```

`proposed_evidence_level` 只能是：`PRIMARY_DISCLOSURE` / `SECONDARY_RESEARCH` / `CONFLICT` / `NONE`。

### 9.4 硬约束（违反即失败）

- **不得修改 `evidence_level`** —— 只能提 `proposed_evidence_level`（升级必须由 Kaka 确认）。
- **不得修改 A 仓任何文件**（`/Users/kaka/stock-selector/**` 一律只读）。
- **只允许写 9.3 指定的那一个提案文件**；不得改 B 的其它任何文件。
- 不得运行 git；不得删除/移动文件；不得碰 PIT 快照 / chain / 持仓 / 交易。
- **不得用常识、新闻热度、模型记忆、单日行情当证据**；必须有可定位出处（年报/中报/公告，含期间与原文要点）。
- 找不到就写进 `unresolved` + 原因，**不得伪造 locator / 来源 / 日期**。
- 禁止出现：AGI受益、AGI核心、必然受益、未来龙头、主升浪、确定上涨。
- 不得写任何调仓/换股/买卖建议。

### 9.5 验收

- [ ] 12 只逐只给出 `proposed_evidence_level` 或进 `unresolved`（不得留空）
- [ ] 每条 `records` 的 `evidence_locator` 可定位（含文件/期间/页码或链接）
- [ ] 未修改 A 任何文件；未修改 `evidence_level`；未改 B 其它文件
- [ ] 无禁用叙事词、无投资结论
- [ ] 回话：只报「12 只中多少条拿到 PRIMARY 级证据 / 多少条 unresolved（含原因）/ 最值得注意的 3 条」

---

## 9b. 子任务 C-2 · 技术路线证据**核验轮**（2026-09-20，第二轮）

### 9b.1 为什么再跑一轮

第一轮提案（`tech_route_evidence_proposal_20260920.json`）产出 12 条，其中 9 条提为 `PRIMARY_DISCLOSURE`，
但**它自己的 notes 自述**多数是「媒体/券商转述、PDF 未打开、页码未核对」——
按本层标准（`PRIMARY_DISCLOSURE` = **年报/公告原文可定位**）**不成立**。
另外 2 条（002008 / 688700）因**读不到 taxonomy** 而无法判定路线。

本轮的差异：
- ✅ **可以读 A 侧配置**（已授权只读挂载）：
  `/Users/kaka/stock-selector/config/tech_route_taxonomy_v1.json`（14 条路线的 eligible_slots）
  `/Users/kaka/stock-selector/config/tech_route_company_evidence_v1.json`（现有记录）
- 🔴 **证据标准收紧（必须遵守）**：
  1. 只有当你能**打开原文并给出可定位坐标**（巨潮/交易所年报 PDF 的**页码**，或公告**编号+日期**，
     并摘录支持性**原文句子**）时，才可提 `PRIMARY_DISCLOSURE`；
  2. 若数字只来自**媒体/券商/第三方转述**、或 PDF 打不开、或给不出页码 ⇒
     **只能提 `SECONDARY_RESEARCH`**（并在 notes 里明说原因）；
  3. 一条都不要“看上去像”就升 PRIMARY。宁低不高。

### 9b.2 必须重点复核的对象

| 类别 | 标的 | 要求 |
|---|---|---|
| 一疑为“转述”的 6 条 | `002281` `300308` `002916` `300760` `603156` `300570` | 必须**打开原文**：拿到页码 → 可提 PRIMARY；否则降 SECONDARY |
| 边界 3 条 | `300394` `300620` `688535` | 补齐页码；按标准定级 |
| 无路线 2 条 | `002008` `688700` | **用 taxonomy** 判定能否对应既有路线；不能就明写 `tech_routes: []` + `proposed_evidence_level: NONE`（002008 可用 `CONFLICT`）+ 建议 LEGACY_THEME_ONLY |
| 已列 unresolved | `301308` | 尝试打开年报「主营业务分产品」表；拿到页码则可升 PRIMARY |

### 9b.3 输出（**新文件，不要覆盖第一版**）

`/Users/kaka/stock 0518/adaptive_factor_search/output/research/tech_route_evidence_proposal_20260920b.json`

schema 与 §9.3 一致；`records[]` 额外要求两个字段：
- `page_locator_kind`：`PDF_PAGE` / `ANNOUNCEMENT_ID` / `NONE`
- `sourcing`：`PRIMARY_TEXT`（你确实读到原文） / `SECONDARY_TRANSCRIPTION`（媒体/券商/第三方） / `UNAVAILABLE`

### 9b.4 硬约束（同 §9.4，另加）

- **不可能改 A 任何文件**（只读挂载请勿写）；**只写 9b.3 一个文件**；不得改 B 其它文件。
- 不得改 `evidence_level`（只提 `proposed_*`）；不得运行 git；不得碰 PIT/chain/持仓/交易。
- 禁止禁用叙事词（AGI受益/AGI核心/必然受益/未来龙头/主升浪/确定上涨）；不得写投资结论。
- 验证：回话只报「有几条拿了 PDF_PAGE/ANNOUNCEMENT_ID 且 sourcing=PRIMARY_TEXT」「有几条降为 SECONDARY 及原因」。

---

## 10. 交付方式

1. 两个文件写入 `output/research/`：`l1_fundamental_dossier_<as_of>.{json,md}`（**带 as_of**，不覆盖旧版）
2. 回话格式：**只报** ① L1∪L2 各多少只完成 ② `UNKNOWN` 字段总数与**按字段分组**分布 ③ `holding_facts` 是否与 L2（13 只）完全一致 ④ 最有价值的 3 条发现 ⑤ 需要 Kaka 人工判断的点（尤其：为何持仓与规则 L1 不重合）
3. **不要**顺手修改任何配置、不要提交 git、不要触及其他任务的文件；
   **不要**根据“持仓不在 L1”写出任何调仓/换股/买入卖出建议

---

*本任务单仅供研究底稿整理使用。不构成投资建议，不做收益承诺，不生成交易指令。*
