# 三方调度看板

> 生成：2026-09-22T20:30:09+08:00 ｜ 信号日：2026-09-22

## 闸门

- 晋升 ML 写回主分：`False`
- 切换 experiment arm：`False`
- 起草 Hermes：`False`（默认关）

## L1 / 模型 / Paper

- L1：BEAR ×0.5 ｜ trade_date=2026-09-22 ｜ sse=3952.1
- curated WF IC：3.97%（晋升线 4%）｜ fullmarket IC：1.02%
- 重训：2026-08-29T15:38:25.443896 ｜ train_end=2026-09-14
- ML∩生产 Top：0/10
- paper 近 10 日 pick_5d baseline：3.25%（n=5）
- paper ml_rank / v3+ml：作废（前视偏差，不展示）
- 最佳臂：experiment_v3 6.15% ｜ baseline 是否第一：False

## 拉伸目标

- 实盘月收益 20% 是拉伸层，不是本周 KPI。纸面 pick_5d ≠ 组合月收益。

## 本周 3 件事

1. 维持生产 baseline，不写 Hermes 提案
2. ML 继续透镜；WF IC 未到 0.04 晋升线
3. 周一收盘后刷新 L1 数据源并确认 paper_ab 三件套仍在 output/ 根目录

## 谁读谁写

- 小7：本看板 + 对 kaka 的持仓建议
- DSH：`prompts/dsh_ml_train_loop.md` / `prompts/dsh_system_optimize.md`
- WorkBuddy：`prompts/workbuddy_monitor.md`（只读本看板）
