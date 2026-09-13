# 市场六维状态模型 — MARKET_STATE_MODEL.md

> "八卦成列，象在其中矣。" — 《系辞传》
>
> 市场不是一个数字，而是六个维度的叠加态。每个维度都有自己的阴阳消长，合在一起才构成完整的市场画像。

---

## 零、设计原则

1. **有限状态**：每个维度只定义有限个可验证状态（3~5个），不搞连续值的微调
2. **可观测**：每个状态必须有明确的数据支撑，不可"凭感觉"
3. **可回测**：状态定义必须在历史数据上可回放验证
4. **缺省容错**：数据缺失时有明确的fallback路径
5. **不重叠**：同一维度下，任一时间点只能处于一个状态

---

## 一、六维总览

| 维度 | 八卦映射 | 核心问题 | 当前系统映射 | 数据来源 |
|-----|---------|---------|-------------|---------|
| D1 宏观与流动性 | ☰ 天 | 大环境是松是紧？ | L1 trend_score + 宏观Regime | 货币政策、SHIBOR、M2 |
| D2 资金结构 | ☷ 地 | 资金在流入还是流出？ | L1 volume + leverage + foreign | 两融数据、成交量、成交额 |
| D3 行业扩散 | ☴ 风 | 热点在扩散还是收敛？ | L2 板块轮动 | 16子板块得分 |
| D4 个股趋势 | ☵ 水 | 个股整体在涨还是跌？ | L3 score_v3 + ML | signal_demo_all.csv |
| D5 市场共识与拥挤 | ☲ 火 | 大家是不是都看多了？ | 超涨过滤 + breadth | 涨停数、breadth、5日涨幅 |
| D6 风险与极端 | ☳ 雷 | 有没有极端信号？ | L1 DEFCON + 底部反转 | RSI极端、量价背离 |

---

## 二、D1 — 宏观与流动性

### 2.1 可观测数据

| 指标 | 数据源 | 频率 | 当前可用性 |
|-----|-------|------|-----------|
| SHIBOR隔夜/7天 | tushare `shibor` | 日 | ✅ |
| 10年期国债收益率 | tushare `cb_daily`(国债期货) | 日 | ✅ |
| M2同比增速 | tushare `cn_m` | 月 | ✅(滞后1月) |
| 社融存量同比 | tushare `cn_m` | 月 | ✅(滞后1月) |
| DR007(银行间7天回购) | tushare `repo` | 日 | ✅ |
| 北向资金净流入 | ~~tushare hsgt~~ → 已用两融替代 | 日 | ⚠️ 两融替代 |
| 融资余额环比 | margin_daily.csv | 日 | ✅ |
| 上证指数MA60/MA120 | tushare `index_daily` | 日 | ✅ |
| 上证PE分位数 | tushare `daily_basic` | 日 | ✅ |

### 2.2 三态定义

| 状态 | 名称 | 进入条件 | 离开条件 | 策略含义 |
|-----|------|---------|---------|---------|
| D1-WARM | 宽松 | M2同比>8% + DR007<2.0% + 融资余额环比>0 | 任一反转 | 天时有利，可积极 |
| D1-NEUTRAL | 中性 | 不满足WARM也不满足COLD | 变为WARM或COLD | 天时一般，正常操作 |
| D1-COLD | 收紧 | M2同比<7% 或 DR007>2.5% + 融资余额环比<0连续5日 | 流动性改善信号 | 天时不利，防守 |

### 2.3 数据缺失处理

```
M2/社融缺失（月初未公布）：
  → 使用上月数据 + DR007日频数据作为高频替代
  → DR007<1.8% ≈ 宽松信号, >2.5% ≈ 收紧信号

SHIBOR缺失：
  → 使用DR007替代（两者相关性>0.9）

全部宏观数据缺失：
  → D1状态降级为NEUTRAL + 标记"数据不足"
  → 不进入WARM/COLD判定
```

### 2.4 当前系统映射

```python
# L1 l1_market_timing.py 中已有:
# trend_score (30%) 包含 MA5/MA20/MA60 趋势
# 但缺少独立的宏观流动性维度

# 建议新增（实验轨）:
# macro_score = weighted_avg(
#     m2_growth_normalized,    # M2同比标准化
#     dr007_inverse_normalized, # DR007逆向标准化(低=宽松)
#     margin_balance_trend,    # 融资余额5日环比
#     pe_percentile_inverse    # PE分位逆向(低估值=有利)
# )
```

---

## 三、D2 — 资金结构

### 3.1 可观测数据

| 指标 | 数据源 | 频率 | 当前可用性 |
|-----|-------|------|-----------|
| 上证/深成成交额 | tushare `index_daily` | 日 | ✅ |
| 成交额20日均值/中位数 | 计算 | 日 | ✅ |
| 融资余额(亿) | margin_daily.csv | 日 | ✅ |
| 融资净买入(亿) | margin_daily.csv rz_net_yi | 日 | ✅ |
| 融券余额(亿) | margin_daily.csv rq_yi | 日 | ✅ |
| 两融余额(亿) | rz_yi + rq_yi | 日 | ✅ |
| 板块成交额占比 | L2板块数据 | 日 | ✅ |
| 大单/小单净流入 | ~~tushare moneyflow~~ | 日 | ⚠️ 积分限制 |

### 3.2 三态定义

| 状态 | 名称 | 进入条件 | 离开条件 | 策略含义 |
|-----|------|---------|---------|---------|
| D2-INFLOW | 资金流入 | 成交额>20日均量×1.3 + 融资净买入>0连续3日 + 融资余额环比>0 | 量能萎缩或融资净买入转负 | 资金面健康，可加仓 |
| D2-BALANCE | 资金平衡 | 不满足INFLOW也不满足OUTFLOW | 变为INFLOW或OUTFLOW | 资金面中性，正常操作 |
| D2-OUTFLOW | 资金流出 | 成交额<20日均量×0.7 + 融资净买入<0连续3日 | 量能恢复或融资净买入转正 | 资金面恶化，防守 |

### 3.3 异常数据处理

```python
# 已知问题：8/7深交所数据滞后导致融资余额骤降50%+
# 已有过滤: df["rz_yi"]/prev > 0.5
# 扩展规则:

def validate_margin_data(row, prev_row):
    """两融数据异常检测"""
    if prev_row is None:
        return True
    # 融资余额单日变化超过30%视为异常
    if abs(row["rz_yi"] / prev_row["rz_yi"] - 1) > 0.3:
        return False  # 标记异常，不用于状态判断
    # 融券余额单日变化超过50%视为异常
    if abs(row["rq_yi"] / prev_row["rq_yi"] - 1) > 0.5:
        return False
    return True
```

### 3.4 当前系统映射

```python
# L1 已有:
# volume_score (25%) — 成交量相对强弱
# leverage_score (10%) — 融资净买入5日累计
# foreign_score (10%) — 融资余额5日环比(替代北向)

# 这些已经覆盖了D2的核心指标
# D2状态可以直接从L1的volume_score + leverage_score + foreign_score推导
```

---

## 四、D3 — 行业扩散

### 4.1 可观测数据

| 指标 | 数据源 | 频率 | 当前可用性 |
|-----|-------|------|-----------|
| 16子板块得分 | L2 l2_sector_rotation.py | 日 | ✅ |
| HOT板块数量 | L2结果 | 日 | ✅ |
| 板块内上涨股票占比 | L2 breadth | 日 | ✅ |
| 板块成交额占比变化 | L2 | 日 | ✅ |
| 板块换手率 | L2 | 日 | ✅ |
| 新进入HOT的板块数 | L2日变化 | 日 | ✅ |

### 4.2 三态定义

| 状态 | 名称 | 进入条件 | 离开条件 | 策略含义 |
|-----|------|---------|---------|---------|
| D3-EXPAND | 扩散 | HOT板块≥3 + 新进HOT≥1 + 板块内上涨占比>60%的板块≥5 | HOT板块降至<2 | 板块轮动健康，可做扩散策略 |
| D3-CONTRACT | 收敛 | COLD板块≥5 + 无新进HOT连续3日 | 出现新HOT板块 | 板块大面积走弱，防守 |
| D3-FOCUS | 聚焦 | HOT板块1~2 + COLD板块≤3 | 变为EXPAND或CONTRACT | 只有少数板块强，做龙头不扩散 |

### 4.3 板块扩散的易经映射

```
风(☴)的特性是"渐入"——从一点扩散到整体

扩散的健康路径：
  1个HOT(龙头板块) → 2~3个HOT(扩散) → 5+板块WARM(全面回暖)
  
扩散的不健康路径（阳极信号）：
  突然5+板块同时HOT → 所有人都看多了 → 物极必反前兆

收敛的路径：
  HOT减少 → WARM降为COOL → COOL降为COLD → 全面COLD(阴极)
  
阴极信号：
  所有板块COLD连续3日 → 冰点 → 潜龙勿用
```

### 4.4 当前系统映射

```python
# L2 l2_sector_rotation.py 已有:
# 16子板块各自得分 + 4档(HOT/WARM/COOL/COLD)
# D3状态直接从L2结果聚合计算

def derive_d3_state(l2_results):
    hot_count = sum(1 for s in l2_results.values() if s["tier"] == "HOT")
    cold_count = sum(1 for s in l2_results.values() if s["tier"] == "COLD")
    new_hot = ...  # 需要对比昨日L2结果
    
    if hot_count >= 3 and new_hot >= 1:
        return "EXPAND"
    elif cold_count >= 5:
        return "CONTRACT"
    elif 1 <= hot_count <= 2:
        return "FOCUS"
    else:
        return "FOCUS"  # 默认
```

---

## 五、D4 — 个股趋势

### 5.1 可观测数据

| 指标 | 数据源 | 频率 | 当前可用性 |
|-----|-------|------|-----------|
| score_v3 top10/top50占比 | signal_demo_all.csv | 日 | ✅ |
| ML rank top10/top50占比 | signal_demo_all.csv | 日 | ✅ |
| signal池上涨股票占比 | signal_demo_all.csv | 日 | ✅ |
| MACD金叉数量(信号池) | signal_demo_all.csv | 日 | ✅ |
| RSI中位数(信号池) | signal_demo_all.csv | 日 | ✅ |
| bias_ma60中位数 | signal_demo_all.csv | 日 | ✅ |

### 5.2 三态定义

| 状态 | 名称 | 进入条件 | 离开条件 | 策略含义 |
|-----|------|---------|---------|---------|
| D4-UPTREND | 个股上升 | 信号池上涨占比>60% + MACD金叉>30只 + RSI中位数>50 | 上涨占比降至<40% | 个股层面多头主导 |
| D4-DOWNTREND | 个股下跌 | 信号池上涨占比<30% + MACD死叉>80只 + RSI中位数<40 | 上涨占比回升>40% | 个股层面空头主导 |
| D4-MIXED | 个股分化 | 不满足UP也不满足DOWN | 变为UP或DOWN | 个股分化，需精选 |

### 5.3 当前系统映射

```python
# L3 fusion 已有:
# score_v3_rank + ml_rank → adjusted_score
# D4状态从signal_demo_all.csv聚合计算

def derive_d4_state(signal_df):
    up_ratio = (signal_df["ret_1d"] > 0).mean()
    macd_golden = (signal_df.get("macd", 0) > 0).sum()
    rsi_median = signal_df.get("rsi_6", 50).median()
    
    if up_ratio > 0.6 and macd_golden > 30 and rsi_median > 50:
        return "UPTREND"
    elif up_ratio < 0.3 and macd_golden < 20 and rsi_median < 40:
        return "DOWNTREND"
    else:
        return "MIXED"
```

---

## 六、D5 — 市场共识与拥挤度

### 6.1 可观测数据

| 指标 | 数据源 | 频率 | 当前可用性 |
|-----|-------|------|-----------|
| 全市场breadth(上涨占比) | tushare `daily` | 日 | ✅ |
| 涨停数量 | tushare `daily`(pct_chg>9.8%) | 日 | ✅ |
| 跌停数量 | tushare `daily`(pct_chg<-9.8%) | 日 | ✅ |
| 5日涨幅>30%的股票数 | 计算 | 日 | ✅ |
| 5日涨幅>15%的股票数 | 计算 | 日 | ✅ |
| 封板率(涨停/曾涨停) | ~~tushare limit~~ | 日 | ⚠️ 需积分 |
| 次日涨停溢价率 | 计算 | 日 | ⚠️ 需历史数据 |

### 6.2 四态定义

| 状态 | 名称 | 进入条件 | 离开条件 | 策略含义 | 仓位上限 |
|-----|------|---------|---------|---------|---------|
| D5-LOW | 低共识 | breadth 40~60% + 涨停<20 + 5日>30%的<5只 | 变为其他 | 无人关注，适合布局 | 1.0 |
| D5-RISING | 共识上升 | breadth>60%+涨停20~50+5日>15%的10~30只 | breadth回落<55%或进入CROWDED | 共识正在形成，顺势加仓 | 0.8 |
| D5-CROWDED | 拥挤 | breadth>85%+涨停>80+5日>30%的>15只 | breadth回落<75%或涨停骤降 | 过于拥挤，准备撤退 | 0.5 |
| D5-PANIC | 恐慌 | breadth<20%+跌停>50+5日<-15%的>30只 | breadth回升>25% | 恐慌抛售，等底部信号 | 0.3 |

### 6.3 拥挤度的易经映射

```
火(☲)的特性是"明"但"烈"——共识高时一切清晰，但也是最危险的时刻

D5-LOW = 阴平（坤卦"含章可贞"）—— 无人关注时布局
D5-RISING = 阳长（复卦"一阳来复"）—— 共识形成时顺势
D5-CROWDED = 阳极（大有卦"亢龙有悔"）—— 所有人看多时撤退
D5-PANIC = 阴极（剥卦"剥床以肤"）—— 恐慌时等待底部信号
```

### 6.4 当前系统映射

```python
# 已有: OVERBOUGHT_FILTER (5日>30%=严重超涨)
# 已有: L1 breadth_score
# D5状态从这些已有指标聚合

def derive_d5_state(daily_df, l1_data):
    breadth = l1_data.get("breadth", 50)  # 上涨股票占比
    limit_up = (daily_df["pct_chg"] > 9.8).sum()
    limit_down = (daily_df["pct_chg"] < -9.8).sum()
    overbought_30 = (daily_df["ret_5d"] > 0.30).sum()
    overbought_15 = (daily_df["ret_5d"] > 0.15).sum()
    
    if breadth < 20 and limit_down > 50:
        return "PANIC"
    elif breadth > 85 and limit_up > 80 and overbought_30 > 15:
        return "CROWDED"
    elif breadth > 60 and limit_up > 20 and overbought_15 > 10:
        return "RISING"
    else:
        return "LOW"
```

---

## 七、D6 — 风险与极端状态

### 7.1 可观测数据

| 指标 | 数据源 | 频率 | 当前可用性 |
|-----|-------|------|-----------|
| 上证RSI(6) | tushare `index_daily` | 日 | ✅ |
| 上证RSI(14) | 计算 | 日 | ✅ |
| 量价背离信号 | L1底部反转 | 日 | ✅ |
| MA5拐头信号 | L1底部反转 | 日 | ✅ |
| 宽度恢复信号 | L1底部反转 | 日 | ✅ |
| DEFCON级别 | L1 DEFCON | 日 | ✅ |
| VIX等效指标(波动率) | 计算 | 日 | ✅ |
| 连续跌停天数 | tushare daily | 日 | ✅ |

### 7.2 四态定义

| 状态 | 名称 | 进入条件 | 离开条件 | 策略含义 |
|-----|------|---------|---------|---------|
| D6-SAFE | 安全 | RSI(14) 30~70 + 无DEFCON + 无极端信号 | RSI出界或DEFCON触发 | 正常操作，无极端风险 |
| D6-WARNING | 预警 | RSI(14)>75 或 DEFCON=D3 或 量价背离触发 | RSI回落或DEFCON解除 | 警惕变盘，减仓30% |
| D6-EXTREME_UP | 极端超涨 | RSI(14)>80+breadth>85%+涨停>100 或 DEFCON=D2 | RSI回落<70 | 强制减仓至0.5以下 |
| D6-EXTREME_DOWN | 极端超跌 | RSI(14)<20+breadth<15%+跌停>50 或 DEFCON=D1 | 底部反转信号触发≥2个 | 等待底部确认后试探建仓 |

### 7.3 极端状态的易经映射

```
雷(☳)的特性是"动"和"惊"——极端状态是市场的惊雷

D6-EXTREME_UP = 亢龙有悔
  → 不是获利机会，是撤退信号
  → 历史数据：每次breadth>90%连续3日后，5日内回撤概率>70%

D6-EXTREME_DOWN = 潜龙勿用→见几而作
  → 不是恐慌时刻，是布局时刻
  → 但不是立刻买，是等4信号确认
  → 历史数据：RSI<15时买入，5日后正收益概率>65%
```

### 7.4 当前系统映射

```python
# L1 已有:
# DEFCON D1~D5
# _detect_bottom_reversal() 4信号
# RSI在L1 trend_score中隐含

# D6状态从L1 DEFCON + RSI + 底部反转信号聚合

def derive_d6_state(l1_data, rsi_14, breadth):
    defcon = l1_data.get("defcon", "D5")
    bottom_signals = l1_data.get("bottom_reversal_count", 0)
    
    if defcon == "D1" or (rsi_14 < 20 and breadth < 15):
        return "EXTREME_DOWN"
    elif rsi_14 > 80 and breadth > 85:
        return "EXTREME_UP"
    elif defcon == "D3" or rsi_14 > 75 or bottom_signals >= 1:
        return "WARNING"
    else:
        return "SAFE"
```

---

## 八、六维合成 — 十态市场状态模型

### 8.1 从六维到十态

六个维度的状态组合可以产生大量排列，但实际中有意义的组合是有限的。蒸馏为10个可验证的市场状态：

| # | 状态名 | 易经映射 | D1 | D2 | D3 | D4 | D5 | D6 | L1对应 | 仓位上限 |
|---|-------|---------|-----|-----|-----|-----|-----|-----|--------|---------|
| S1 | 初生 | ䷗复 | COLD→NEUTRAL | OUTFLOW→BALANCE | CONTRACT→FOCUS | DOWNTREND→MIXED | PANIC→LOW | EXTREME_DOWN→SAFE | BEAR→NEUTRAL | 0.3 |
| S2 | 启动 | ䷌同人 | NEUTRAL→WARM | BALANCE→INFLOW | FOCUS→EXPAND | MIXED→UPTREND | LOW→RISING | SAFE | NEUTRAL→BULL | 0.5 |
| S3 | 扩散 | ䷩益 | WARM | INFLOW | EXPAND | UPTREND | RISING | SAFE | BULL | 0.7 |
| S4 | 强盛 | ䷀乾 | WARM | INFLOW | EXPAND | UPTREND | RISING | SAFE | BULL | 1.0 |
| S5 | 拥挤 | ䷍大有 | WARM | INFLOW | EXPAND(过多) | UPTREND | CROWDED | WARNING | BULL(顶) | 0.5 |
| S6 | 背离 | ䷫姤 | NEUTRAL | BALANCE→OUTFLOW | FOCUS(龙头独走) | MIXED | CROWDED→LOW | WARNING→EXTREME_UP | BULL→NEUTRAL | 0.5 |
| S7 | 衰退 | ䷨损 | NEUTRAL→COLD | OUTFLOW | CONTRACT | DOWNTREND | LOW | SAFE→WARNING | NEUTRAL→BEAR | 0.3 |
| S8 | 恐慌 | ䷋否 | COLD | OUTFLOW | CONTRACT | DOWNTREND | PANIC | EXTREME_DOWN | CRASH | 0.3 |
| S9 | 混沌 | ䷖剥 | NEUTRAL | BALANCE | FOCUS | MIXED | LOW | WARNING | NEUTRAL | 0.5 |
| S10 | 重建 | ䷗复(再) | COLD→NEUTRAL | OUTFLOW→BALANCE | CONTRACT→FOCUS | DOWNTREND→MIXED | PANIC→LOW | EXTREME_DOWN→SAFE | BEAR→NEUTRAL | 0.3 |

### 8.2 状态优先级（当多维度冲突时）

```
状态优先级（高→低）：
1. D6 EXTREME_DOWN → 强制S8恐慌（不管其他维度）
2. D6 EXTREME_UP → 强制S5拥挤（不管其他维度）
3. D5 PANIC → 强制S8恐慌
4. D5 CROWDED → 强制S5拥挤
5. D1 COLD + D2 OUTFLOW → 强制S7衰退或S8恐慌
6. D1 WARM + D2 INFLOW + D3 EXPAND + D4 UPTREND → S3/S4
7. 其他组合 → 按最接近的状态匹配
```

### 8.3 状态判定算法（伪代码）

```python
def classify_market_state(d1, d2, d3, d4, d5, d6):
    """六维状态 → 十态之一"""
    
    # 极端优先
    if d6 == "EXTREME_DOWN" or d5 == "PANIC":
        return "S8_PANIC"
    if d6 == "EXTREME_UP" or d5 == "CROWDED":
        return "S5_CROWDED"
    
    # 资金+宏观判断大势
    if d1 in ("WARM",) and d2 == "INFLOW":
        if d3 == "EXPAND" and d4 == "UPTREND":
            if d5 == "RISING" and d6 == "SAFE":
                return "S4_STRONG"  # 强盛
            else:
                return "S3_DIFFUSE"  # 扩散
        elif d3 == "FOCUS" and d4 == "UPTREND":
            return "S2_LAUNCH"  # 启动
        else:
            return "S2_LAUNCH"  # 资金向好但扩散不够
    
    if d1 == "COLD" and d2 == "OUTFLOW":
        if d4 == "DOWNTREND" and d5 in ("LOW", "PANIC"):
            return "S7_DECLINE"  # 衰退
        else:
            return "S7_DECLINE"
    
    if d1 == "COLD" and d2 == "BALANCE":
        if d3 == "CONTRACT" and d4 == "DOWNTREND":
            return "S7_DECLINE"
    
    if d1 == "NEUTRAL" and d2 == "BALANCE":
        if d3 == "FOCUS" and d4 == "MIXED":
            return "S9_CHAOS"  # 混沌
        elif d3 == "EXPAND" and d4 == "UPTREND":
            return "S2_LAUNCH"
        else:
            return "S9_CHAOS"
    
    # 从极端恢复
    if d6 == "SAFE" and d5 == "LOW":
        if d2 == "BALANCE" and d3 == "FOCUS":
            return "S10_REBUILD"  # 重建
        elif d2 == "INFLOW" and d3 == "FOCUS":
            return "S1_BIRTH"  # 初生
    
    # 从顶部背离
    if d6 == "WARNING" and d5 in ("CROWDED", "LOW"):
        if d2 == "OUTFLOW":
            return "S6_DIVERGENCE"  # 背离
    
    # 默认
    return "S9_CHAOS"
```

### 8.4 每个状态的完整定义卡

#### S1 初生（复卦）
```
状态特征：市场从恐慌中苏醒，底部信号开始出现但尚未确认
进入条件：
  - D5从PANIC回升至LOW
  - D6从EXTREME_DOWN恢复至SAFE
  - 底部反转信号触发1~2个
离开条件：
  - D2变为INFLOW + D3出现新HOT → S2启动
  - D5再次跌至PANIC → S8恐慌
可用策略：低位反转（试探10~20%仓位）
禁用策略：顺势、涨停延续、追涨
仓位上限：0.3
最大风险：底部假突破（反弹后继续下跌）
观察指标：底部反转4信号、breadth回升速度、融资余额是否企稳
历史验证：7/15-7/24底部区域 → RSI=14触发→7/24 MA5拐头确认
```

#### S2 启动（同人卦）
```
状态特征：龙头股率先突破，板块开始扩散，量能温和放大
进入条件：
  - D1从COLD转为NEUTRAL/WARM
  - D2转为INFLOW
  - D3出现1~2个新HOT板块
  - D4转为UPTREND或MIXED偏上
离开条件：
  - D3 HOT≥3 + D5变为RISING → S3扩散
  - D2转回OUTFLOW → S1或S9
可用策略：突破、低位反转（加仓至30~50%）
禁用策略：涨停延续（热度不够）、满仓
仓位上限：0.5
最大风险：假启动（量能不持续，反弹夭折）
观察指标：成交额是否持续放大、HOT板块是否增加、score_v3 top10新面孔数
历史验证：8/4-8/5 L1从BEAR→NEUTRAL → 8/5大涨
```

#### S3 扩散（益卦）
```
状态特征：板块轮动健康扩散，涨停增多，赚钱效应明显
进入条件：
  - D1 WARM + D2 INFLOW
  - D3 EXPAND(HOT≥3)
  - D4 UPTREND
  - D5 RISING
离开条件：
  - D5变为CROWDED → S4强盛→S5拥挤
  - D2转为OUTFLOW → S6背离
可用策略：顺势、板块扩散、突破
禁用策略：空仓、过度防守
仓位上限：0.7
最大风险：扩散过快导致拥挤（阳极信号）
观察指标：HOT板块数变化、breadth趋势、涨停数趋势
历史验证：2024年9月底~10月（若数据可回溯）
```

#### S4 强盛（乾卦）
```
状态特征：多头全面主导，趋势强劲，赚钱效应最佳
进入条件：
  - D1 WARM + D2 INFLOW
  - D3 EXPAND + D4 UPTREND + D5 RISING + D6 SAFE
  - 所有维度偏多
离开条件：
  - D5变为CROWDED → S5拥挤
  - D2转为BALANCE/OUTFLOW → S6背离
  - D6变为WARNING → S5拥挤
可用策略：顺势、涨停延续、板块扩散
禁用策略：逆势做空、空仓（除非D6变WARNING）
仓位上限：1.0
最大风险：亢龙有悔——盛极而衰的拐点难以精确判断
观察指标：breadth是否接近85%、涨停数是否异常增多、融资余额连增天数
历史验证：需要回测确认A股历次BULL期
```

#### S5 拥挤（大有卦）
```
状态特征：市场过度乐观，涨停遍地，融资暴增，亢龙有悔前兆
进入条件：
  - D5 CROWDED 或 D6 EXTREME_UP 或 D6 WARNING
  - breadth>85% 或 涨停>80
离开条件：
  - 龙头跌停 + breadth回落 → S6背离
  - D2 OUTFLOW + D4 DOWNTREND → S7衰退
可用策略：止盈减仓、防守
禁用策略：新建仓、加仓、追涨停
仓位上限：0.5
最大风险：见顶回落速度快，来不及减仓
观察指标：龙头股是否开始滞涨、涨停→跌停的"天地板"、融资余额是否见顶
历史验证：2015年6月、2024年10月8日（若数据可回溯）
```

#### S6 背离（姤卦）
```
状态特征：指数还在涨但内部已分化，龙头独走跟风不涨，量价背离
进入条件：
  - D5从CROWDED回落至LOW 或 D6 WARNING
  - D2转为OUTFLOW（资金开始撤）
  - D4变为MIXED（个股分化）
离开条件：
  - D1转COLD + D2 OUTFLOW持续 → S7衰退
  - D5回升至RISING + D2 INFLOW → 回到S4
可用策略：减仓防守、止盈
禁用策略：追涨、加仓
仓位上限：0.5
最大风险：被指数表面的上涨迷惑，实际多数股票已在下跌
观察指标：涨跌家数比、龙头vs跟风股涨幅差、量价关系
历史验证：需要回测确认历次顶背离
```

#### S7 衰退（损卦）
```
状态特征：趋势明确向下，成交萎缩，板块大面积走弱
进入条件：
  - D1 COLD 或 D2 OUTFLOW
  - D3 CONTRACT + D4 DOWNTREND + D5 LOW
离开条件：
  - D5 PANIC + D6 EXTREME_DOWN → S8恐慌
  - D1回升 + D2转INFLOW → S1初生
可用策略：防守、空仓
禁用策略：顺势做多、抄底
仓位上限：0.3
最大风险：在衰退中不断抄底导致深套
观察指标：breadth是否继续恶化、融资余额是否加速下降
历史验证：2024年5~7月阴跌期
```

#### S8 恐慌（否卦）
```
状态特征：暴跌、跌停遍地、恐慌抛售、RSI极端超卖
进入条件：
  - D6 EXTREME_DOWN 或 D5 PANIC
  - DEFCON D1
离开条件：
  - 底部反转信号≥2个 + breadth回升>25% → S1初生
  - D6恢复至SAFE → S10重建
可用策略：空仓等待（不动是最好的操作）
禁用策略：抄底（未确认底部前）、加仓、杠杆
仓位上限：0.3
最大风险：在恐慌中割肉在最差价位
观察指标：底部反转4信号、breadth回升、融资余额企稳
历史验证：7/15-7/17暴跌，RSI=14极端超卖
```

#### S9 混沌（剥卦）
```
状态特征：无明确方向，上下震荡，量能萎缩，板块无热点
进入条件：
  - D1 NEUTRAL + D2 BALANCE + D3 FOCUS + D4 MIXED + D5 LOW + D6 SAFE
离开条件：
  - D1 WARM + D2 INFLOW → S2启动
  - D1 COLD + D2 OUTFLOW → S7衰退
  - D6变化 → 对应极端状态
可用策略：空仓观察、小仓位试探
禁用策略：重仓、追涨杀跌
仓位上限：0.5
最大风险：在震荡中频繁操作导致磨损
观察指标：成交额是否破位、是否有新热点出现
历史验证：2024年4~5月横盘期
```

#### S10 重建（复卦再现）
```
状态特征：恐慌后的修复期，底部信号确认但信心尚未恢复
进入条件：
  - D6从EXTREME_DOWN恢复至SAFE
  - D5从PANIC恢复至LOW
  - D2从OUTFLOW转为BALANCE
离开条件：
  - D2 INFLOW + D3新HOT → S1初生→S2启动
  - D2再次OUTFLOW → S8恐慌（二次探底）
可用策略：低位反转（试探建仓10~20%）
禁用策略：满仓、追涨
仓位上限：0.3
最大风险：二次探底（V型失败变W型或L型）
观察指标：是否有二次下跌、breadth是否稳定在25%以上
历史验证：7/24-8/4底部区域 → MA5拐头 → 8/5反弹确认
```

---

## 九、数据缺失时的整体降级策略

```
数据缺失降级矩阵：

缺失维度 | 降级处理 | 状态影响
---------|---------|--------
D1(宏观) | 用D2资金结构替代 | 状态判定降级为3态(好/中/差)
D2(资金) | 用D4个股趋势替代 | 资金面不明，仓位上限×0.8
D3(板块) | 用D5 breadth替代 | 板块维度缺失，禁用扩散策略
D4(个股) | 用D3板块替代 | 个股层面不确定，禁用顺势策略
D5(共识) | 用D2+D4推算 | 共识维度推算，标记"推算"
D6(风险) | 用RSI极端值替代 | 风险维度缺失，强制仓位上限×0.7

多维度缺失（≥3个）：
  → 状态降级为混沌(S9)
  → 仓位上限强制0.3
  → 标记"数据不足，建议空仓"
```

---

## 十、历史验证方法

每个状态需要在历史数据上验证：

```python
def backtest_market_states(start_date, end_date):
    """回测市场状态分类"""
    results = []
    for date in trading_days(start_date, end_date):
        d1 = classify_d1(date)
        d2 = classify_d2(date)
        d3 = classify_d3(date)
        d4 = classify_d4(date)
        d5 = classify_d5(date)
        d6 = classify_d6(date)
        state = classify_market_state(d1, d2, d3, d4, d5, d6)
        
        # 记录状态 + 次日收益
        next_ret = get_index_return(date + 1)
        results.append({
            "date": date,
            "state": state,
            "d1": d1, "d2": d2, "d3": d3, "d4": d4, "d5": d5, "d6": d6,
            "next_ret": next_ret,
        })
    
    # 分析每个状态的后续收益分布
    for state in ["S1", "S2", ..., "S10"]:
        state_results = [r for r in results if r["state"] == state]
        if state_results:
            avg_ret = np.mean([r["next_ret"] for r in state_results])
            win_rate = np.mean([r["next_ret"] > 0 for r in state_results])
            print(f"{state}: count={len(state_results)}, avg_ret={avg_ret:.2f}%, win_rate={win_rate:.1%}")
    
    return results
```

验证标准：
1. 每个状态在回测期内至少出现10次
2. 不同状态的后续收益应有显著差异（t-test p<0.05）
3. 状态转移应符合逻辑（S8恐慌→S1初生 而非 S8→S4强盛）

---

*本文档定义市场状态模型，配合MARKET_STATE_TRANSITIONS.md使用。*
*最后更新：2026-08-09*
*版本：v1.0*
