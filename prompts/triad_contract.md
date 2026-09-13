# 三方调度契约（小7 / DSH / WorkBuddy）

> 权威入口：本文件。共享状态：`output/triad_board.json` + `output/triad_board.md`。  
> 调度器：`triad_dispatch.py`。PRIMARY = **score_v3**。透镜不写回主分。

## 目标分层（不要把口号当 KPI）

| 层 | 指标 | 当前口径 | 用途 |
|---|---|---|---|
| 拉伸 | 实盘月收益 ≥ 20% | 双账户真实市值，不是 paper pick | 愿景，**不是**本周晋升条件 |
| 中间 | 连续 2 个自然月实盘 ≥ 8% | 同上 | 才讨论加仓/扩池 |
| 纸面 | 近 20 个 reco 日 baseline pick_5d ≥ 8% 且 hit_5d ≥ 70% | `paper_ab_daily.csv` | 训练/选股是否还活着 |
| 模型 | walk-forward IC ≥ 0.04 且 paper `ml_rank`/`v3+ml` 连续 20 日跑赢 baseline | `ml_retrain_log.json` + paper_ab | **才允许**起草 Hermes 融合提案 |

20%/月 ≈ 年化 240%。A 股可交易日约 20 天，等价于日均约 0.9% 且几乎不能回撤。paper 近 10 日 pick_5d 9.09%（n=4）**不是**组合月收益；实盘浮盈快照约 +2.7%（8/15 核算，含已清仓旧票）。路径是：**少追高、拿住健康主升、L1 控仓、只晋升过闸的模型**，不是再加一个 agent。

## 角色

| 角色 | 谁 | 做什么 | 不做什么 |
|---|---|---|---|
| 调度 / 闸门 | 小7（Cursor） | 定优先级、批补丁、写契约、对 kaka 给持仓建议 | 不把透镜写回主分；不主动 commit |
| 审计 / 训练实验 | DeepSeek Harness | 周末/收盘后跑只读命令，写 `output/dsh_*.md`，设计 ML 实验 | 不改 scoring / SELECTION_ENGINE；不 apply Hermes |
| 巡检 / 事件 | WorkBuddy | 交易时段巡检持仓事件、westock 提醒、写 automation memory | 不改主链代码；周末空转只记一笔 |

## 共享产物（单一事实源）

| 文件 | 谁写 | 谁读 |
|---|---|---|
| `output/triad_board.json` / `.md` | `triad_dispatch.py`（日链末尾 + 手动） | 三方 |
| `output/dsh_system_optimize.md` | DSH 系统优化官 | 小7 决定是否落地 |
| `output/dsh_ml_train_loop.md` | DSH 训练环 | 小7 决定是否重训/提案 |
| `output/ml_retrain_log.json` | `ml_model_retrain.py` | 三方 |
| `output/paper_ab_daily.csv` | `paper_ab_engine.py --append-day` | 三方 |
| `.workbuddy/automations/*/memory.md` | WorkBuddy | 小7 复盘时读 |

## 晋升闸门（硬）

1. 改 `scoring.py` / `scoring_config.py` / 因子公式 / `SELECTION_ENGINE.md` / universe 权重 → **禁止**，须 kaka 确认 + 升版本。
2. ML / 板后 / 外部透镜写回主分 → **禁止**，除非过本契约「模型」层 + Hermes 闸门 + kaka 确认。
3. `score_v2_weights.json` / `active_experiment_arm.json` → 只经 `feedback/hermes_apply_proposal.py`。
4. 卖出股数必须过 `lot_guard.py`；对话里禁止写「减半」。
5. 周末不跑 `run_daily_all.py` 全量下载。

## 节奏

| 何时 | 谁 | 动作 |
|---|---|---|
| 交易日 09:00–14:30 每 30 分 | WorkBuddy | 事件巡检；无触发则静默 |
| 交易日 14:30–14:50 | 小7 + kaka | 执行窗；建议必须过买入五道关 |
| 交易日收盘后 | 日链 | 信号 → ML 跑分 → paper_ab append → `triad_dispatch.py --board-only` |
| 周一（或数据超 7 日） | 日链 / 手动 | `train_ml_rank_model.py`；SHAP 冻结除非 `ML_SHAP_RETRAIN=1` |
| 周末或收盘后空窗 | DSH | `dsh_system_optimize` 或 `dsh_ml_train_loop`（只读 + 写报告） |
| 周日 | 小7 | 读 board + DSH 报告，定下周 3 件事 |

## 本周默认 3 件事（除非 board 改写）

1. 维持生产 baseline；不写 Hermes 提案（近 10 日无 arm 优于 baseline）。
2. ML 继续透镜；今日 curated WF IC 已到 0.021，未到 0.04 晋升线。
3. 周一收盘后刷新 L1 数据源（`script_fetch_market_infra.py`）并确认 paper_ab 三件套仍在 `output/` 根目录。
