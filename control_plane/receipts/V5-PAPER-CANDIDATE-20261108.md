# V5-PAPER-CANDIDATE-20261108

- 类型：研究 → paper 候选
- 状态：`PAPER_ONLY`（不改 `score_v4` 主分）
- 机器候选：`output/v5_research/v5_candidate.json`
- 报告：`output/v5_research/v5_report.md`
- 模型：`output/v5_research/v5_gbm_models.joblib`
- 每日 paper：`scripts/run_v5_paper_daily.sh YYYY-MM-DD`
- 每日评估：`scripts/run_v5_paper_eval.sh`
- launchd：`com.kaka.polaris.v5-paper`（21:40）、`com.kaka.polaris.v5-paper-eval`（22:10）
- 干净 paper 窗口：**2026-11-09 起**；2026-11-06 仅 `DRY_RUN`

## 候选

`v5_regime_70`：

```text
disp_pct > 0.824  -> score_v5 = rank(GBM)
disp_pct <= 0.824 -> score_v5 = rank(v4_fixed)
```

GBM：3 seeds HistGradientBoosting，21 个 rank 特征（13 因子 + 4 regime + 4 交互），
目标为未来 10 日横截面 rank。

## 三折 purged walk-forward（Top10 / 10 日 / 20bp）

| 模型 | IC mean | 净超额均值 | 最差折 | Sharpe mean | 结论 |
|---|---:|---:|---:|---:|---|
| `v4_fixed` | 0.0040 | 37.46% | +1.46% | 2.04 | 稳健基线 |
| `v5_regime_70` | 0.0002 | 43.30% | +7.46% | 2.76 | 过净超额门槛，IC≈0 |
| `v5_gbm` | 0.0305 | 5.73% | -12.21% | 2.36 | IC/Sharpe 高，2026 折失败 |
| `v3.7` | -0.0102 | 20.20% | +4.42% | 1.64 | 旧基线 |

## GNN 证据

- `GNN-GRAPH`：9 个交易日，IC 0.1535；与 Polaris 共同交易日 0。
- `GNN-RT`：2–3 个交易日，IC 0.0165；共同交易日 3，低于 20 日门槛。
- `GNN valuation`：IC 0.0524、t=3.22，但 2022 为负、周期画像无效，只读透镜。

结论：GNN 暂不进入 v5 主模型；不是否定 GNN，而是增量证据不足。

## 决策

- 进入 paper，不改主分、不改持仓、不下单。
- 20 个推荐日后复核：全年/全折净超额、IC 是否高于 v4、换手/回撤/容量、GNN 共同日是否达 20。
- 只有四项都过，才允许 v5 切主；否则保留 v4。

## 为什么现在不能直接切主

1. 70% 分位阈值是在第一轮结果之后加入的，存在多重检验偏差。
2. 最好的净超额变体 IC≈0，收益更像 regime/top-tail，而非稳定排序能力。
3. 只有 3 折 walk-forward，2026 折是唯一接近实盘的样本。
4. v5 依赖每日刷新的 13 因子面板；`v4_refresh_panel.py` 已能补到 2026-11-06。
5. GNN 增量样本不足，不能把研究当成已验证。

## 未改动

- `score_v4` 主分、`V3_W_*`、持仓、下单、TickFlow 交易链路。
- 外层 v4 权重与回执不变。
