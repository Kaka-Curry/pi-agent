# 每日复盘 · {{report_date}}

> 数据基准日：**{{as_of_date}}** | 生成时间：{{generated_at}}  
> 策略 v2：中期趋势 + 短期回踩 + 波动辅助 + RAM（`score_v2`）| 可评分池：**{{eligible_count}} / {{universe_count}}** 只


## 零、股票池同步（本次运行）

{{pool_sync_summary}}

> 配置源：`universe.py` 中的 `CANDIDATE_STOCKS`。**本地待下载**表示早已在池内、但 `data/input_data.csv` 尚无该股；**历史回补**表示本地条数不足。移出池的标的会从本地行情文件删除。

---

## 一、大盘择时

| 指标 | 数值 |
|------|------|
| 沪深300收盘 | {{hs300_close}} |
| 250日均线 | {{hs300_ma250}} |
| 择时结论 | **{{timing_verdict}}** |
| 仓位建议 | **{{position_advice}}** |

{{timing_note}}

---

{{strategy_c_section}}

{{divergence_section}}

---

## 二、回测复盘（样本内）

### 2.1 无择时（Top{{bt_demo_top_n}}，每{{bt_demo_freq}}日调仓）

| 指标 | 策略 | 基准 |
|------|------|------|
| 总收益 | {{bt_demo_ret_strategy}} | {{bt_demo_ret_benchmark}} |
| 年化收益 | {{bt_demo_annual_strategy}} | {{bt_demo_annual_benchmark}} |
| 最大回撤 | {{bt_demo_mdd_strategy}} | {{bt_demo_mdd_benchmark}} |
| 超额收益 | {{bt_demo_excess}} | — |

回测区间：{{bt_demo_range}} | 期末净值：策略 {{bt_demo_nav_strategy}} / 基准 {{bt_demo_nav_benchmark}}

### 2.2 年线择时（Top{{bt_timing_top_n}}，每{{bt_timing_freq}}日调仓）

| 指标 | 数值 |
|------|------|
| 总收益 | {{bt_timing_ret}} |
| 年化收益 | {{bt_timing_annual}} |
| 最大回撤 | {{bt_timing_mdd}} |
| 近5日净值 | {{bt_timing_nav_tail}} |

---

## 三、股票池全量打分（{{as_of_date}}）

> 完整数据：`output/recap/{{scores_csv_filename}}`（{{universe_count}} 只）

{{all_scores_table}}

---

## 四、Top {{top_n}}（仅可评分池）

{{top10_table}}

### v1 / v2 回测对照（compare_backtest_v1_v2）

{{topn_compare_summary}}

---

## 五、次新股观察（规则预判 · 非交易信号）

{{ipo_watch_section}}

---

## 六、因子反馈（研究层 · 不改动 score_v2）

{{factor_feedback_section}}

---

## 七、下个交易日计划

**基准日**：{{as_of_date}} → **下一交易日**：{{next_session_hint}}

| 动作 | 内容 |
|------|------|
| 总仓位 | {{position_advice}} |
| 买入/持有 | {{hold_list}} |

### 执行清单

1. {{check_1}}
2. {{check_2}}
3. {{check_3}}

---

## 八、数据质量

| 项目 | 状态 |
|------|------|
| 历史回补 | {{backfill_status}} |
| 不可评分标的数 | {{ineligible_count}} |
| 主要风险 | {{risk_notes}} |

```
{{ineligible_summary}}
```

---

## 九、备注

- 主评分要求四因子全部有效；历史不足 {{min_trading_days}} 日不参与 Top N。
- 报告文件：`output/recap/{{recap_filename}}`
- 全量打分 CSV：`output/recap/{{scores_csv_filename}}`
- 因子反馈（研究层）：`output/reco_performance_log.csv`、`output/factor_weekly_feedback.csv`、`output/stock_factor_profile.csv`
