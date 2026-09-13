# v2 参数定稿说明

## 当前生产推荐（主链路默认）

| 参数 | 值 |
|------|-----|
| 短期回踩 | `V2_PULLBACK_SCORING_MODE = continuous`（±2%→1.0，12%→0.6，25%→0） |
| 波动惩罚中分位 | `vol_penalty_quantile_mid = 0.95` |
| 波动惩罚高分位 | `vol_penalty_quantile_hi = 0.99` |

配置位置：`scoring_config.py` → `scoring.py`（`calc_pullback_score` / `calc_vol_factor`）。连续 vs 离散回测见 `output/pullback_scoring_compare_report.md`。

主链路脚本（`signal_demo.py`、`run_real_world_signal.py`、`backtest_demo.py`、`backtest_market_timing.py`、`backtest_sensitivity_analysis.py`、`backtest_walk_forward.py`）均通过 `score_cross_section` / `score_panel_by_date` 自动使用上述默认，无需单独传参。

## 研究备选（不参与生产默认）

| 名称 | 说明 |
|------|------|
| `V2_ALT_VOLMID_090` | ±2% 回踩 + `vol_mid=0.90` |
| `V2_ALT_VOLMID_099` | ±2% 回踩 + `vol_mid=0.99` |
| `V2_ALT_PRODUCTION_LEGACY` | 定稿前分段 `production_bands` + `vol_mid=0.95` |

仅用于 `backtest_v2_param_sensitivity.py`、`backtest_v2_walk_forward_core_params.py` 等研究脚本。

## 结论摘要

- **全样本敏感性**（`output/backtest_v2_param_sensitivity.csv`）：`[-0.02,0.02]` 配合 `vol_mid=0.95` 的 Sharpe 与收益风险比居前。
- **Walk-Forward**（`output/backtest_v2_walk_forward_core_params.csv`）：同组在 S1→S2 样本外 Sharpe 下限优于 `vol_mid=0.90/0.99` 及旧 `production_bands`；S2→S3 各组均较强，需结合全样本与弱段稳定性综合判断。
- **定稿**：生产默认采用 **±2% 回踩 + vol_mid=0.95**；其余组合保留为命名备选，不写入主链路。
