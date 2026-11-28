# 增量 IC 审计

- status: **insufficient_sample** | 需要 ≥20 个共同交易日
- 快照目录: `/Users/kaka/stock 0518/adaptive_factor_search/research/realtime_nn/experiments/signal_history`

## 覆盖

| 信号 | 天数 | 首日 | 末日 |
|---|---:|---|---|
| gnn_gat | 9 | 2026-01-30 | 2026-11-02 |
| gnn_rt | 3 | 2026-11-04 | 2026-11-06 |
| polaris_score_v3 | 22 | 2026-09-30 | 2026-11-06 |
| polaris_ml_pred | 21 | 2026-09-30 | 2026-11-06 |
| polaris_final_score | 21 | 2026-09-30 | 2026-11-06 |

## 同日信号相关

| 对 | 天数 | 平均 rank corr |
|---|---:|---:|
| gnn_gat × gnn_rt | 0 | None |
| gnn_gat × polaris_score_v3 | 0 | None |
| gnn_gat × polaris_ml_pred | 0 | None |
| gnn_gat × polaris_final_score | 0 | None |
| gnn_rt × polaris_score_v3 | 3 | 0.235 |
| gnn_rt × polaris_ml_pred | 3 | 0.345 |
| gnn_rt × polaris_final_score | 3 | 0.313 |
| polaris_score_v3 × polaris_ml_pred | 21 | -0.278 |
| polaris_score_v3 × polaris_final_score | 21 | 0.873 |
| polaris_ml_pred × polaris_final_score | 21 | 0.178 |

## IC（1/5/20 日）

| 信号 | 1d | 5d | 20d |
|---|---|---|---|
| gnn_gat | 0.1535 (9d) | 0.1002 (8d) | 0.1297 (8d) |
| gnn_rt | 0.0165 (2d) | — | — |
| polaris_score_v3 | 0.0578 (21d) | 0.1725 (18d) | 0.1753 (3d) |
| polaris_ml_pred | -0.0765 (20d) | -0.1534 (17d) | -0.1587 (3d) |
| polaris_final_score | 0.0221 (20d) | 0.1079 (17d) | 0.1122 (3d) |

## 残差 IC（控制同日其他信号）

| 信号 | 1d | 5d | 20d |
|---|---|---|---|
| gnn_gat | — | — | — |
| gnn_rt | -0.0056 (2d) | — | — |
| polaris_score_v3 | 0.041 (20d) | 0.08 (17d) | 0.0276 (3d) |
| polaris_ml_pred | 0.024 (20d) | 0.0372 (17d) | -0.0139 (3d) |
| polaris_final_score | -0.038 (20d) | -0.0638 (17d) | -0.0102 (3d) |

## 读法

- 状态 `insufficient_sample`：判定阈值是至少一对 GNN 信号有 ≥20 个共同交易日。
- GNN 共同日：`gnn_gat|gnn_rt`=0；`gnn_gat|polaris_score_v3`=0；`gnn_gat|polaris_ml_pred`=0；`gnn_gat|polaris_final_score`=0；`gnn_rt|polaris_score_v3`=3；`gnn_rt|polaris_ml_pred`=3；`gnn_rt|polaris_final_score`=3
- 共同日不足时不做融合、不做联合训练；先让每日快照自然累积。
- 残差 IC 只控制同日已有信号；`polaris_final_score` 是 v3 与 ML 的线性组合，其残差接近共线噪声，不作为独立证据。
