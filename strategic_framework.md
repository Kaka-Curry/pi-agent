# 战略框架 v1 —— 自上而下：科技主线为基底，overlay 调节战术（2026-08-15）

> 本文件是 §23。机器可读版：`data/strategic_overlay.json`（PM 引擎直接消费）。
> 一切 conviction 来自**真实数据**，未知项以量化风控对冲，不以下注。（铁律见 playbook §21）

---

## 0. 一句话战略

**科技（半导体/光通信/AI算力）是战略基底，长期不丢；但战术上因"狂热末端+动量转弱+估值透支"暂时压低 gross、把超配的半导体降至纪律上限内，并用防御（贵金属/稀土/医疗）作缓冲。政策、日本材料管制、存储周期、黄仁勋/马斯克布局——这五个输入不是"新方向"，而是**对同一科技基底的 conviction 加固**与**节奏提示**。**

---

## 1. 战略层（Strategic Layer）—— 主题地图与 conviction 分级

### 1.1 主题 → 板块映射与 conviction

| 主题 | conviction | 方向 | 映射板块 | 真实数据证据（摘要） |
|---|---|---|---|---|
| 国家十五五/集成电路扶持 | **HIGH** | + | SEMI/OPTICAL/AI_SERVER/EQUIP/ROBOTICS | 集成电路列六大新兴支柱之首；大基金三期3440亿投卡脖子；税收优惠连6年；天津/浙江/江苏/四川/广州出细则 |
| 日本关键材料管制 | **HIGH** | +（国产替代拐点） | SEMI材料/DEFENSE(稀土) | 2025-11 ArF/EUV管制→2026-02扩至37类→2026-06四大日企停高端新单；高端光刻胶Q1同比-95% |
| 存储超级周期 | **HIGH结构 / MED节奏** | +（趋势跟随） | SEMI(设备/HBM链) | DRAM 2026Q1 +93~98% QoQ，NAND +85~90%；HBM缺口50~60%排至2027Q1；宇瞻Q2净利+19.87倍 |
| 黄仁勋 GTC2026 | MED-HIGH | +（确认方向） | OPTICAL/AI_SERVER/SEMI/ROBOTICS | Vera Rubin量产；Vera CPU；RTX Spark+联发科N1X；Nemotron3 Ultra开源；Cosmos3+Isaac GROOT人形(31自由度) |
| 马斯克 2026 | MED-HIGH | +（机器人/算力） | ROBOTICS_NEW/AI_SERVER | Optimus弗里蒙特100万·得州1000万台；Terafab $16.8B；xAI并入SpaceX；capex $25B(3x) |
| 中东局势 | MED（对冲） | +防御 / 中性偏负科技 | DEFENSE(贵金属/能源) | 霍尔木兹冲突；Brent $93.85(曾破$100)；黄金$4151；航运绕好望角+4周 |

### 1.2 综合板块 conviction（战略核心权重）

战略核心权重（忽略 regime，长期中性配置）= `strategic_core_weight`：

```
SEMI 25% · OPTICAL 20% · AI_SERVER 15% · EQUIP 8% · DEFENSE 12% · ROBOTICS_NEW 5% · CASH 15%
```

- **SEMI HIGH**：政策+国产替代+存储扩产+NV链 四重结构性+。战术因动量最弱暂避追高。
- **OPTICAL MED-HIGH**：NV Vera Rubin 1.6T/3.2T CPO 需求确认 + 板块反弹；持有+移动止盈。
- **AI_SERVER MED**：国产GPU+NV生态+AI PC 双线；与 SEMI 高相关。
- **EQUIP MED**：设备国产替代+扩产，同质 SEMI。
- **DEFENSE MED**：中东避险+稀土反制+医疗超跌反弹；缓冲属性，非科技主线。
- **ROBOTICS_NEW LOW-MED(WATCH)**：NV GROOT + Musk Optimus 共振=2026最强战略共识；当前无持仓，先建跟踪池。

---

## 2. 战术层（Tactical Layer）—— 战略如何落到 PM 引擎

### 2.1 战略核心 vs 战术目标（regime 调节）

PM 引擎（§19）当前战术目标（regime=MANIC_END，狂热末端）：

```
SEMI 18% · OPTICAL 17% · AI_SERVER 13% · EQUIP 7% · DEFENSE 10% · 现金 35%
```

**关键 reconcilation**：战略核心 SEMI=25%，战术目标 SEMI=18%。**这 7pp 之差 = 风险预算暂扣，不是 conviction 放弃。**
当以下任一发生 → 半导体回升至战略核心 25%（仍受 30% 单主题上限约束）：
- 半导体板块 20日主力净流出转正（当前最弱，westock 2026-08-15）；
- regime 脱离 MANIC_END（估值分位<90% 或 出现恐慌性错杀）；
- 日本管制下国产光刻胶验证/中标公告兑现。

### 2.2 战术纪律（strategic overlay 不得覆盖）

| 纪律 | 值 | 来源 |
|---|---|---|
| 组合 gross 上限 | 65% | regime MANIC_END |
| 单主题上限 | 30% | 集中度/流动性闸门（§161 证伪其降回撤作用，但保留为纪律） |
| 现金缓冲 | 35% | 同上 |
| 移动止盈 | 强制 | 存储/光模块 52周+89%~194% 透支，用户提示暴涨暴跌 |

### 2.3 各主题战术触发（数据驱动，非喊单）

- **policy**：地方专项细则落地 + 大基金三期出资公告 → SEMI材料/设备加配时点。
- **japan_materials_control**：国产光刻胶中标/验证通过 + 稀土反制表态 → SEMI材料/稀土加配。
- **storage_cycle**：DRAM/NAND 现货价周度拐头 + 龙头指引下调 → SEMI存储链移动止盈（非清仓）。
- **nvidia_jensen**：Vera Rubin 出货 + GROOT 量产里程碑 → OPTICAL/机器人加配。
- **musk_layout**：Optimus 周产披露 + Terafab 动工 → 机器人链建仓。
- **middle_east**：Brent 破$100 且升级 → DEFENSE 加配；缓和则减。

---

## 3. 诚实边界（数据没说什么）

1. **大佬发言≠买卖点**：黄仁勋/马斯克布局确认 AI capex 超级周期方向，但估值已 52周+89%~194% 透支。战略上加固科技基底 conviction，战术上**不追高**。
2. **日本管制是双刃**：国产替代拐点（结构+）vs 近端供给扰动冲击 fabs（战术谨慎）。二者并存。
3. **存储周期未反转但波动剧烈**：数据确认趋势至2027，用户提示"暴涨暴跌"→ 必须移动止盈，不能"持有不动"。
4. **中东不可预测**：仅作组合缓冲，不构成科技加仓理由；若缓和则避险溢价回吐。
5. **机器人链当前无持仓、映射弱**：先建 `ROBOTICS_NEW` 跟踪池（独立于 storage_universe），不急于开仓。
6. **全A动量信号弱**（§160 RankIC -0.067，ICIR -0.466，胜率32.5%；§161 单行业上限对 MDD 无改善）→ 选股 alpha 信号不可靠，主线上仍只做**板块轮动 beta + 环境择时 + 风险预算**。

---

## 4. 与系统其他模块的集成

- **PM 引擎（§19, `pm_decision_engine.py`）**：加载 `strategic_overlay.json`，输出新增 `strategic_core_weight` 与每板块 `strategic_conviction`，并与战术目标做 reconcilation（见 2.1）。
- **每日盘后监控（automation 16:05）**：新增战略主题监测步骤——复盘各主题触发条件状态（policy/japan/storage/nvidia/musk/middle_east），输出"触发/未触发"看板。
- **全A数据（§22）**：主题触发所需的产业数据（DRAM价、光刻胶进口、稀土价格、Brent）纳入每日更新与监控。
- **storage_universe / ROBOTICS_NEW 池**：存储链已在跟踪；机器人链新建跟踪池（NV GROOT + Musk Optimimus A股映射）。

---

## 5. 下一步（已立项）

- #164：strategic_overlay.json 接入 `pm_decision_engine.py` 作为轮动 overlay（本文件 §4）。
- #165：战略主题纳入每日自动监控（automation 步骤）。
- 新建 `robotics_watchlist.py`：扫描具身智能/人形机器人 A股映射（电机/减速器/传感器/控制器）。
- 主题触发数据接入：DRAM/NAND 现货价、高端光刻胶进口量、稀土价格、Brent——接每日管线。
