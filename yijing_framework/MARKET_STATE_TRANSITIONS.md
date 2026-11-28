# 市场状态转移图 — MARKET_STATE_TRANSITIONS.md

> "变化者，进退之象也。" — 《系辞传》
>
> 状态不是静止的标签，而是流动的河流。知道当前状态只是起点，知道状态正在往哪里变才是关键。

---

## 零、设计原则

1. **转移有方向**：不是所有状态之间都能直接转移，有合法路径
2. **转移有触发**：每次转移必须由明确的条件触发，不随机
3. **转移有速度**：有些转移是渐变（S7→S8），有些是突变（S5→S6→S7）
4. **转移可回溯**：每次状态变化记录日期、触发条件、后续验证

---

## 一、十态转移全景图

```
                        ┌─────────────────────────────────────────────────┐
                        │                                                 │
                        │   ┌──────┐                                      │
                        │   │ S8   │ ← D6 EXTREME_DOWN / D5 PANIC         │
                        │   │恐慌  │                                    │
                        │   └──┬───┘                                      │
                        │      │ 底部反转≥2信号                            │
                        │      ▼                                          │
                        │   ┌──────┐  D2 INFLOW + D3新HOT  ┌──────┐       │
                        │   │ S10  │ ──────────────────→  │ S1   │       │
                        │   │重建  │                      │初生  │       │
                        │   └──────┘                      └──┬───┘       │
                        │      ↑                             │ D2 INFLOW │
                        │      │ D6恢复                      │ D3 EXPAND │
                        │      │                             ▼          │
                        │   ┌──┴───┐                      ┌──────┐       │
                        │   │ S9   │ ← 无方向             │ S2   │       │
                        │   │混沌  │    ──────────→       │启动  │       │
                        │   └──────┘                      └──┬───┘       │
                        │      │                             │ D5 RISING │
                        │      │ D1 WARM + D2 INFLOW         │ D3 EXPAND │
                        │      │                             ▼          │
                        │      │    ┌──────┐            ┌──────┐       │
                        │      └──→│ S3   │←──────────│ S4   │       │
                        │          │扩散  │  D5 RISING │强盛  │       │
                        │          └──┬───┘            └──┬───┘       │
                        │             │ D5 CROWDED        │ D5 CROWDED │
                        │             ▼                   │ D6 WARNING │
                        │          ┌──────┐              │             │
                        │          │ S5   │←─────────────┘             │
                        │          │拥挤  │                            │
                        │          └──┬───┘                             │
                        │             │ 龙头跌停 / D2 OUTFLOW            │
                        │             ▼                                  │
                        │          ┌──────┐                             │
                        │          │ S6   │  D1 COLD + D2 OUTFLOW       │
                        │          │背离  │ ──────────────────→        │
                        │          └──┬───┘                             │
                        │             │ D4 DOWNTREND                     │
                        │             ▼                                  │
                        │          ┌──────┐                             │
                        │          │ S7   │  D5 PANIC / D6 EXTREME      │
                        │          │衰退  │ ──────────────────→  S8     │
                        │          └──────┘                             │
                        └─────────────────────────────────────────────────┘
```

---

## 二、合法转移路径与触发条件

### 2.1 完整转移矩阵

| From ↓ \ To → | S1初生 | S2启动 | S3扩散 | S4强盛 | S5拥挤 | S6背离 | S7衰退 | S8恐慌 | S9混沌 | S10重建 |
|---------------|-------|--------|--------|--------|--------|--------|--------|--------|--------|--------|
| **S1初生** | — | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ | ✅ | ✅ |
| **S2启动** | ✅ | — | ✅ | ❌ | ❌ | ❌ | ✅ | ❌ | ✅ | ❌ |
| **S3扩散** | ❌ | ✅ | — | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| **S4强盛** | ❌ | ❌ | ✅ | — | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| **S5拥挤** | ❌ | ❌ | ❌ | ✅ | — | ✅ | ✅ | ❌ | ❌ | ❌ |
| **S6背离** | ❌ | ❌ | ✅ | ❌ | ✅ | — | ✅ | ❌ | ✅ | ❌ |
| **S7衰退** | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | — | ✅ | ✅ | ❌ |
| **S8恐慌** | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ | — | ❌ | ✅ |
| **S9混沌** | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ | — | ✅ |
| **S10重建** | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | — |

### 2.2 关键转移路径详解

#### S8恐慌 → S10重建（底部确认）
```
触发条件：
  - 底部反转4信号触发≥2个
  - D5从PANIC回升至LOW（breadth>20%）
  - D6从EXTREME_DOWN恢复至SAFE（RSI>25）

验证信号：
  - 成交量从恐慌放量转为温和
  - 融资余额停止下降

历史参考：7/17 RSI=14 → 7/24 MA5拐头 → S8→S10转移

易经映射：坤卦上六"龙战于野"→复卦初九"不远复，无祗悔"
```

#### S10重建 → S1初生（信心恢复）
```
触发条件：
  - D2从OUTFLOW转为BALANCE或INFLOW
  - D3出现≥1个新HOT板块
  - D4从DOWNTREND转为MIXED
  - 连续2日breadth > 30%

风险：
  - 可能是"死猫跳"（假反弹）
  - 需3日确认：连续3日breadth>30%才算有效

易经映射：复卦六二"休复，吉"——休整后恢复
```

#### S1初生 → S2启动（趋势确立）
```
触发条件：
  - D1从COLD/NEUTRAL转为WARM（M2/利率改善）
  - D2明确转为INFLOW
  - D3从FOCUS转为EXPAND（HOT板块≥2新增）
  - D4转为UPTREND

历史参考：8/4 L1从BEAR→NEUTRAL → 8/5大涨 = S1→S2转移

易经映射：复卦六五"敦复，无悔"→同人卦"同人于野，亨"
```

#### S2启动 → S3扩散（全面走强）
```
触发条件：
  - D3 EXPAND（HOT≥3）
  - D5从LOW转为RISING
  - score_v3 top10中出现≥3只新面孔（非超涨老面孔）
  - 成交额>20日均量×1.3

易经映射：同人卦→益卦"利有攸往，利涉大川"
```

#### S3扩散 → S4强盛（顶峰）
```
触发条件：
  - 所有6维偏多（D1 WARM + D2 INFLOW + D3 EXPAND + D4 UP + D5 RISING + D6 SAFE）
  - L1 ≥ 70（BULL）
  - 赚钱效应明显（涨停>30只连续3日）

易经映射：益卦→乾卦"飞龙在天，利见大人"
```

#### S4强盛 → S5拥挤（阳极）
```
触发条件（满足任一即触发）：
  - D5变为CROWDED（breadth>85% 或 涨停>80）
  - D6变为WARNING（RSI>75 或 DEFCON D3）
  - 出现5日>30%的超涨标的>10只
  - 龙头股开始放量滞涨

预警信号：
  - 融资余额连增>5日（杠杆资金大量入场）
  - 出现"全民炒股"信号

易经映射：乾卦九五→上九"亢龙有悔"——盛极而衰
```

#### S5拥挤 → S6背离（分化）
```
触发条件：
  - 龙头股跌停 或 涨停→跌停的"天地板"出现
  - D5从CROWDED回落（breadth<75%）
  - D2开始转为OUTFLOW
  - D4变为MIXED（多数个股已跌，指数靠少数权重撑）

易经映射：大有卦→姤卦"系于金柅，柔道牵也"——阴气初生
```

#### S6背离 → S7衰退（趋势反转确认）
```
触发条件：
  - D1转为COLD 或 D2明确OUTFLOW
  - D3变为CONTRACT（板块大面积COOL）
  - D4转为DOWNTREND
  - L1从BULL降至NEUTRAL以下

易经映射：姤卦→否卦"否之匪人，不利君子贞"——天地不交
```

#### S7衰退 → S8恐慌（加速下跌）
```
触发条件：
  - D5变为PANIC（breadth<20% + 跌停>50）
  - D6变为EXTREME_DOWN（RSI<20）
  - DEFCON升至D1

易经映射：否卦→剥卦"剥床以肤，凶"——剥落到底
```

#### 退路转移（反弹路径）

##### S5拥挤 → S4强盛（假信号排除后继续）
```
触发条件：
  - D5从CROWDED回落至RISING（breadth回到60~85%）
  - 龙头股没有跌停
  - D2仍为INFLOW
  - 拥挤持续<3日（短暂的过热后市场消化）

注意：如果S5持续>3日，则不能回到S4，必须走向S6
```

##### S7衰退 → S1初生（V型反转）
```
触发条件：
  - D1突然转为WARM（政策利好/流动性释放）
  - D2突然转为INFLOW（资金大幅流入）
  - 底部反转信号触发≥2个
  - breadth从<30%回升至>40%（单日）

注意：S7→S1的V型反转较少见，通常走S7→S8→S10→S1
```

---

## 三、状态停留时间统计模型

### 3.1 各状态预期停留时间

| 状态 | 最短 | 中位数 | 最长 | 历史参考 |
|-----|------|--------|------|---------|
| S1初生 | 3日 | 7日 | 15日 | 7/15-7/24约7日 |
| S2启动 | 2日 | 5日 | 10日 | 8/4-8/7约3日 |
| S3扩散 | 5日 | 15日 | 30日 | 待回测 |
| S4强盛 | 3日 | 10日 | 20日 | 待回测 |
| S5拥挤 | 1日 | 3日 | 7日 | 待回测（通常很短） |
| S6背离 | 2日 | 5日 | 10日 | 待回测 |
| S7衰退 | 5日 | 15日 | 40日 | 待回测 |
| S8恐慌 | 1日 | 3日 | 7日 | 7/15-7/17约3日 |
| S9混沌 | 5日 | 15日 | 60日 | 待回测 |
| S10重建 | 3日 | 7日 | 15日 | 待回测 |

### 3.2 超时预警

```
状态超时预警规则：

S5拥挤 > 5日：
  → 异常！拥挤通常不超过3日，持续5日说明可能进入泡沫阶段
  → 强制减仓至0.3以下

S8恐慌 > 7日：
  → 异常！恐慌通常不超过3日，持续7日说明可能有系统性风险
  → 完全空仓等待

S9混沌 > 30日：
  → 异常！长期混沌说明市场缺乏方向，可能有大级别变盘
  → 降低操作频率，等待方向明确

S2启动 > 10日未进入S3：
  → 启动失败，可能回到S1或S9
  → 不加仓，观察
```

---

## 四、状态转移的速度分类

### 4.1 突变型（1~2日内完成转移）

| 转移 | 触发 | 速度 | 应对 |
|-----|------|------|------|
| S4→S5 | breadth突至>85% | 1日 | 当日即需减仓 |
| S5→S6 | 龙头跌停 | 1日 | 次日开盘即执行 |
| S7→S8 | DEFCON D1触发 | 1日 | 立即空仓 |
| S8→S10 | 底部反转信号 | 1~2日 | 试探建仓 |

### 4.2 渐变型（3~7日内完成转移）

| 转移 | 触发 | 速度 | 应对 |
|-----|------|------|------|
| S3→S4 | 各维度逐步偏多 | 3~5日 | 逐步加仓 |
| S6→S7 | 资金持续流出 | 3~5日 | 逐步减仓 |
| S1→S2 | 信心逐步恢复 | 3~7日 | 逐步建仓 |

### 4.3 缓慢型（可能数周）

| 转移 | 触发 | 速度 | 应对 |
|-----|------|------|------|
| S9→S2 | 从混沌中走出 | 1~4周 | 耐心等待 |
| S7→S8 | 衰退加速为恐慌 | 1~3周 | 持续防守 |
| S10→S1 | 信心缓慢恢复 | 1~2周 | 小仓位等待 |

---

## 五、转移概率矩阵（待回测填充）

> 以下为理论预估，必须用历史数据回测验证后才能进入生产

```
                To S1  S2   S3   S4   S5   S6   S7   S8   S9   S10
From S1   —    0.35  0.05  0    0    0    0.20 0.15 0.20 0.05
From S2  0.15  —    0.50  0    0    0    0.10 0    0.25 0
From S3   0    0.10  —    0.45 0.20 0.10 0    0    0    0
From S4   0    0    0.20  —    0.45 0.15 0    0    0    0
From S5   0    0    0    0.15  —    0.50 0.25 0    0    0
From S6   0    0    0.20 0    0.20  —    0.45 0    0.15 0
From S7  0.15 0    0    0    0    0    —    0.40 0.30 0
From S8   0    0    0    0    0    0    0    —    0    0.85
From S9  0.20 0.15 0    0    0    0    0.25 0.15 —    0.10
From S10 0.45 0.25 0    0    0    0    0    0.15 0    —
```

> 注意：以上概率是理论估计，标注"待回测"。回测后替换为实际值。

---

## 六、状态转移的易经哲学映射

### 6.1 阴阳消长的完整周期

```
完整周期（理想化）：

S8恐慌(纯阴) → S10重建(阴中含阳) → S1初生(一阳来复) 
  → S2启动(阳长阴消) → S3扩散(阳气渐盛) → S4强盛(纯阳) 
  → S5拥挤(阳中含阴) → S6背离(一阴来遇) → S7衰退(阴长阳消) 
  → S8恐慌(纯阴) → 循环

对应十二消息卦：
  S8 = ䷁ 坤(十月) — 纯阴
  S10 = ䷗ 复(十一月) — 一阳生
  S1 = ䷒ 临(十二月) — 二阳生
  S2 = ䷊ 泰(正月) — 三阳开泰
  S3 = ䷡ 大壮(二月) — 四阳生
  S4 = ䷪ 夬(三月) — 五阳生
  S5 = ䷀ 乾(四月) — 纯阳
  S6 = ䷫ 姤(五月) — 一阴生
  S7 = ䷠ 遁(六月) — 二阴生
  S8 = ䷋ 否(七月) — 三阴
```

### 6.2 物极必反的触发点

```
阳极必反（S4→S5→S6）：
  S4强盛 → 盛极 → S5拥挤(亢龙有悔) → S6背离(阴生)
  
  关键信号：当所有人都认为"这次不一样"时，就是物极必反的时刻

阴极必反（S8→S10→S1）：
  S8恐慌 → 极阴 → S10重建(潜龙勿用→见几而作) → S1初生(阳生)
  
  关键信号：当所有人都认为"这次要完了"时，就是阴极阳生的时刻
```

### 6.3 非理想路径（现实中的复杂性）

```
现实中的状态转移不是完美的循环，常见偏差：

1. 跳跃式：
   S8恐慌 → 直接跳到S2启动（V型反转，政策大刺激）
   S4强盛 → 直接跳到S7衰退（黑天鹅事件）

2. 徘徊式：
   S1初生 ↔ S9混沌 ↔ S10重建（反复试探底部，L型）
   S3扩散 ↔ S4强盛（多次冲击高点）

3. 假信号：
   S8→S10（假底部信号）→ 回到S8（二次探底）
   S5→S4（假拥挤信号）→ 继续S4（洗盘后继续涨）

4. 停滞式：
   S9混沌持续数月（无方向横盘）
   S7衰退持续数月（阴跌不止）

应对策略：
  - 跳跃式：不在跳跃途中追涨/杀跌，等稳定后操作
  - 徘徊式：降低操作频率，每次只小仓位试探
  - 假信号：3日确认规则（连续3日满足才确认转移）
  - 停滞式：空仓或极低仓位，等待方向明确
```

---

## 七、状态转移的监控与预警

### 7.1 每日状态转移检查清单

```python
def daily_state_transition_check(current_state, dimensions):
    """每日状态转移检查"""
    warnings = []
    
    # 检查是否满足转移条件
    legal_transitions = TRANSITION_MATRIX[current_state]
    for target_state, is_legal in legal_transitions.items():
        if not is_legal:
            continue
        
        conditions = TRANSITION_CONDITIONS[(current_state, target_state)]
        met = check_conditions(conditions, dimensions)
        
        if met:
            warnings.append({
                "type": "STATE_TRANSITION",
                "from": current_state,
                "to": target_state,
                "trigger": conditions,
                "action": get_action_for_state(target_state),
            })
    
    # 检查超时
    days_in_state = get_days_in_state(current_state)
    expected_range = STATE_DURATION[current_state]
    if days_in_state > expected_range["max"]:
        warnings.append({
            "type": "STATE_TIMEOUT",
            "state": current_state,
            "days": days_in_state,
            "expected_max": expected_range["max"],
        })
    
    return warnings
```

### 7.2 预警级别

```
黄色预警（准备行动）：
  - 状态转移条件满足1个（还差1~2个条件）
  - 当前状态已超时
  → 在报告中标注，不执行操作

橙色预警（即将行动）：
  - 状态转移条件满足2个以上
  - 或关键条件触发（如龙头跌停、DEFCON升级）
  → 在报告中标注+准备次日操作

红色预警（立即行动）：
  - 状态转移完全确认
  - 或DEFCON D1触发
  → 在报告中标注+当日执行操作
```

---

## 八、状态转移记录与复盘

### 8.1 转移记录格式

```python
# 每次状态转移记录到 yijing_framework/state_history.json
{
    "date": "2026-08-05",
    "from_state": "S8_PANIC",
    "to_state": "S10_REBUILD",
    "trigger_conditions": [
        "bottom_reversal_signals: 2 (MA5_turning, breadth_recovery)",
        "breadth: 18% → 28%",
        "RSI6: 14 → 32",
    ],
    "dimensions_snapshot": {
        "d1": "NEUTRAL",
        "d2": "BALANCE",
        "d3": "FOCUS",
        "d4": "MIXED",
        "d5": "LOW",
        "d6": "SAFE",
    },
    "next_5d_return": 0.038,  # 5日后收益
    "validation": "correct",  # correct / false_signal / partial
    "note": "L1从BEAR→NEUTRAL，提前1天抓住8/5大涨",
}
```

### 8.2 月度状态复盘

```python
def monthly_state_review(month):
    """月度状态转移复盘"""
    history = load_state_history(month)
    
    stats = {
        "total_transitions": len(history),
        "correct_transitions": sum(1 for h in history if h["validation"] == "correct"),
        "false_signals": sum(1 for h in history if h["validation"] == "false_signal"),
        "avg_next_5d_ret_by_state": {},
        "state_time_distribution": {},
    }
    
    # 按状态统计后续收益
    for state in ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9", "S10"]:
        state_records = [h for h in history if h["to_state"] == state]
        if state_records:
            avg_ret = np.mean([h["next_5d_return"] for h in state_records])
            stats["avg_next_5d_ret_by_state"][state] = avg_ret
    
    # 准确率
    accuracy = stats["correct_transitions"] / max(stats["total_transitions"], 1)
    
    return stats, accuracy
```

---

## 九、与现有系统的集成方案（实验轨）

### 9.1 不修改生产链，新增状态监控模块

```python
# yijing_framework/state_monitor.py (新建，实验轨)

class MarketStateMonitor:
    """市场状态监控器 — 实验轨，不影响生产链"""
    
    def __init__(self):
        self.current_state = None
        self.state_history = []
        self.dimensions = {}
    
    def daily_update(self, l1_data, l2_data, l3_data, margin_data, daily_df):
        """每日更新六维状态"""
        self.dimensions = {
            "d1": self._classify_d1(l1_data, margin_data),
            "d2": self._classify_d2(l1_data, margin_data),
            "d3": self._classify_d3(l2_data),
            "d4": self._classify_d4(l3_data),
            "d5": self._classify_d5(daily_df, l1_data),
            "d6": self._classify_d6(l1_data, daily_df),
        }
        
        new_state = self._classify_state(**self.dimensions)
        
        if new_state != self.current_state:
            self._record_transition(self.current_state, new_state)
            self.current_state = new_state
        
        return self.current_state, self.dimensions
    
    def get_warnings(self):
        """获取状态转移预警"""
        # 检查转移条件、超时等
        pass
```

### 9.2 Shadow模式运行

```
Shadow模式规则：
1. state_monitor.py 每日运行，但不影响任何交易决策
2. 状态判断结果记录到 state_history.json
3. 每月对比：状态预测的后续收益 vs 实际收益
4. 连续3个月准确率>60%后，考虑进入AB测试

不进入生产链的硬性约束：
  - 不修改 daily_core.py
  - 不修改 ml_daily_score.py
  - 不修改 scoring_config.py
  - 仅作为独立报告输出
```

---

*本文档定义状态转移规则，配合MARKET_STATE_MODEL.md使用。*
*最后更新：2026-08-09*
*版本：v1.0*
