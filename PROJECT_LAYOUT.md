# Project layout: platform-v4 / PRIMARY = score_v3

## Production pipeline (score_v3)

权威顺序写在 `daily_core.py` 文件头。不要再平行发明第四条日链。

- A 打分：`daily_core.run_pipeline`（行情 → 因子 → `signal_demo` → paper_ab fill）
- B 复盘：`daily_core.build_and_write_recap`（晚透镜 → recap）
- C 决策壳：
  - 快链 `run_daily_decision.sh` = A+B + 计划 / Guardian / 闸门 / 自检
  - 全链 `run_v2_signal_daily.command` = A + CTA + B + 慢透镜 + Hermes
  - 一句话 `run_daily_all.py` = A+B + 计划 + 双账户 + Hermes 简报
- `universe.py`, `scoring_config.py`（`PRIMARY_* = score_v3`）
- `scoring.py` → 薄 shim（实现已拆分：`scoring_common/v2weights/v3/v2build/v1/panel/cpo/validate/live`）
  - 主入口 `score_cross_section`（scoring_v1.py）→ `apply_score_v3_columns`（scoring_v3.py）+ `apply_live_primary_overlays`（scoring_live.py）
- `generate_position_action_plan.py`, `web/app.py`
- `feedback/hermes_*.py`（提案闸门，不直接改主分）

## Audit lenses（不写回主分）

- `feedback/external_systems_lens.py` — Scanner / core / 运行时
- `feedback/limitup_t1_lens.py` — 涨停板 T-1 技术共性（audit-only）
- `feedback/kronos_forecast_lens.py` — Kronos 预测
- `feedback/a_stock_ml_lens.py` — a_stock 市场阶段
- `feedback/ml_rank_model.py` / `train_ml_rank_model.py` / `ml_rank_lens.py` — 自有 LightGBM 5日排序（audit；paper 臂 `experiment_ml_rank` always / `experiment_ml_rank_gated` / `experiment_v3_ml`）
- `feedback/limitup_t1_lens.py` — 涨停 T-1 技术共性采集（`--refresh-events`；日流程 `[3f3]`）
- `limitup_continuation/banhou_radar_daily.py` — 板后雷达（延续/嗅探；日流程 `[3f4]`）
- `feedback/trading_agents_lens.py` — TradingAgents 风格辩论
- `feedback/github_ai_trader_lens.py` — AI-Trader 启发分类
- `feedback/v3_dual_ranking_daily.py` — 主副榜
- `fibonacci_lens.py` — 持仓 / eligible Top 斐波那契回调带与扩展（audit-only；复用 `indicators/fibonacci_utils.py`）
- `tv_hot_lens.py` — TV 热门透镜一期+二期（挤压/ST/WT/VIX/ADX/布林+RSI/日周MACD + 简易MSB/订单块/带量S/R；结构只标 WATCH；audit-only；复用 `indicators/tv_hot_utils.py`）

- `feedback/us_peer_lens.py` — A/美股静态可比映射（持仓/Top10；audit-only；`data/us_ashare_mapping.json` + `us_mapping.py`；事件层仍用 `event_mapping.json`）

## Research（非生产）

- `research/` — 实验 signal / CPO；仅 `RUN_RESEARCH=1`

## Frozen v1

- `archive/v1/` — v1 基线（非 PRIMARY）

## Docs

- 仓库根 `SYSTEMS.md` — 本机系统地图
- `V3_PARAMETER_NOTES.md` — v3 参数（以 `scoring_config.py` 为准）
- `DATA_CONVENTIONS.md` — 数据口径权威文档（单位/日期格式/复权）

## pkg/ 分层（2026-09-13 起）

- `pkg/data/loader.py` — 统一读入口（`load_raw_daily` / `load_factor_panel` / `load_pool_daily` / `load_pool_minute`），单位按 DATA_CONVENTIONS.md 归一
- 新代码优先进 pkg/，根目录只留薄 CLI 入口；老脚本按接触频率渐进迁移，不一次性大重构

## 数据源（2026-10-02）

不另开一条日链。读这些路径，不要再复制一份。

- `data/all_a/panel_long.parquet` — 全 A 日线。`backtest_recommendations.py`、`wb_period_ab.py` 用它算 T+1 开盘到 T+N 收盘。
- `data/input_data_with_factors.csv` — 池内因子面板，打分主输入。`data/input_data.csv` 是未加因子的池内日线。
- `data/minute_db/`（以及 `minute_bars*`）— 分钟库。日线面板新于分钟库时，以日线面板为准；不要删分钟库来腾地方。
- `data/dual_account_holdings.json` — 持仓权威。`holdings.json`、`guardian_targets.json` 是派生账，留在原地。
- `output/_archive/dated/signal_demo_top10_*.csv` — 当日归档榜，不可变。A/B 记分板只读这里。
- `output/_backup/` — 唯一数据资产的 30 天快照。`backup_unique_data.py` 的 `KEEP_DAYS = 30` 不缩。
- `output/cache/` — `backtest_v3_walk_forward.py` 的断点，不是垃圾。

## 根目录与 attic（2026-10-02）

根目录脚本不按零引用删除。launchd、Hermes、日链按路径点名，搬走会断。

一次性脚本放进 `archive/attic_*`，不要再堆在根上。2026-10-02 已收入 `archive/attic_20261002/`：

- `scripts/` — 日期写死的审计与持仓回写。仍留在根上的哨兵：`wb_period_ab.py`、`wb_trend_watch.py`、`wb_fetch_kl.py`、`wb_fetch_kline.py`、`wb_holdings_levels.py`、`wb_render_portfolio.py`
- `data_baks/` — 每个活文件只在 `data/` 留最新一份备份；更早的备份在这里。`dual_account_holdings.json` 本身没动
- `output/_tmp_quad_study.csv` — 临时表
- `control_plane_backups/20260923-185328__POLARIS-BASELINE/` — 章程快照。`control_plane/active/` 仍是现行控制面

`FILE_INDEX.md` 停在 2026-09-14（顶层 403 个文件）。它是当时的索引，不再当文件清单。现行布局以本文件和 `daily_core.py` 文件头为准。
