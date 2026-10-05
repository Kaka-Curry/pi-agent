# 代码根顶层文件索引（只读 · 自动生成）

- 生成时间：**2026-09-14 20:57** ｜ 生成器：`~/WorkBuddy/2026-08-08-11-29-31/wb_build_file_index.py`
- 目录：`/Users/kaka/stock 0518/adaptive_factor_search` ｜ 顶层文件 **403** 个 ｜ 语料 2228 个可读文本文件
- 分类：**AUTO 38** ｜ **HERMES 4** ｜ **TEST 29** ｜ **REF 260** ｜ **ZERO 72**

## ⚠️ 本索引的边界（读之前先看这段）

1. **零引用 ≠ 可删。** 本机有 **4 套互不可见的调度面**：① WorkBuddy 自动化（云端） ② Hermes cron（`~/.hermes/cron/jobs.json`）③ macOS launchd（`~/Library/LaunchAgents/`） ④ 手工/历史习惯（**不可枚举**，本索引无法覆盖）。
2. **`ZERO` 只是「观察类」**，Kaka 2026-09-14 拍板：**只做索引，不搬文件、不删除**。
3. 顶层零引用 `.py` 合计仅约 **500 KB** ⇒ 冲着省空间动它们收益≈0。
4. `output/_backup/` 保留窗 = **30 天**（2026-09-14 拍板：**不缩窗**），由 `backup_unique_data.py::KEEP_DAYS` 控制。
5. 本文件是**索引**，不是权威生产链说明 —— 权威顺序见 `PROJECT_LAYOUT.md` / `daily_core.py` 文件头。
6. 本索引**不列入自身**，且生成时已把自身从引用语料中排除 —— 否则它含有的全部文件名会把「零引用」静默抹平成「被引用」（实测该坑：REF 260→332 / ZERO 72→1，且不报错）。

## 分类口径（优先级从高到低）

| 类 | 含义 | 处置纪律 |
|---|---|---|
| `AUTO` | 被 ACTIVE WorkBuddy 自动化 prompt 点名 | 保护 |
| `HERMES` | 被 Hermes cron 某 job 点名（`[on]/[off]` 为 job 开关状态） | 保护（含已关闭 job：休眠≠废弃） |
| `LAUNCHD` | 被 `~/Library/LaunchAgents/*.plist` 点名 | 保护 |
| `TEST` | 命中 `pytest.ini` 的 `python_files`，被 `testpaths=.` 收集 | **永久保护**（动了打坏 `pytest -q`） |
| `REF` | 在仓库语料里被其它文件引用 | 保护 |
| `ZERO` | 以上全无 | **仅观察**；处置须先过 4 套调度面 + 人工习惯 |

## 一 汇总

| 类 | 个数 | .py | 其他 | 体积合计 KB |
|---|---:|---:|---:|---:|
| `AUTO` | 38 | 34 | 4 | 585 |
| `HERMES` | 4 | 4 | 0 | 42 |
| `LAUNCHD` | 0 | 0 | 0 | 0 |
| `TEST` | 29 | 29 | 0 | 125 |
| `REF` | 260 | 240 | 20 | 3085 |
| `ZERO` | 72 | 62 | 10 | 607 |

## 二 全部顶层文件

| 文件 | 类 | KB | 末改 | 仓库引用数 | 调度面 | 摘要 |
|---|---|---:|---|---:|---|---|
| `attribute_picks.py` | AUTO | 27.1 | 2026-09-04 | 4 | — | attribute_picks.py —— 推荐的归因分析：赚在哪、亏在哪、哪里能改。 |
| `attribute_replay.py` | AUTO | 13.9 | 2026-09-04 | 1 | — | attribute_replay.py — 在**重放大样本**上检验候选优化（不是 14 天的小样本）。 |
| `backfill_recommendations.py` | AUTO | 41.9 | 2026-09-13 | 21 | — | backfill_recommendations.py — 历史推荐重放（把可验证样本从 14 天扩到 N 天）。 |
| `backtest_recommendations.py` | AUTO | 26.3 | 2026-09-14 | 8 | — | backtest_recommendations.py — 推荐→收益的样本外回测（选股系统的成绩单）。 |
| `build_all_a_panel.py` | AUTO | 2.4 | 2026-08-22 | 6 | — | build_all_a_panel.py — 合并全A日线(tushare byday parquet) -> 长表 + 收益矩阵。 |
| `build_vipdoc.py` | AUTO | 11.7 | 2026-09-13 | 6 | — | 193 池行情 -> 通达信 vipdoc 标准二进制 (.lc1 / .lc5 / .day). |
| `buy_gate_check.py` | AUTO | 10.8 | 2026-09-03 | 0 | — | 买入前公告闸门 buy_gate_check.py |
| `daily_sanity_check.py` | AUTO | 30.5 | 2026-09-14 | 7 | — | daily_sanity_check.py — 每日自检：让数据错误自己暴露，而不是等人工复盘发现。 |
| `fetch_all_a_tushare.py` | AUTO | 5.2 | 2026-08-15 | 6 | — | 全A日线面板拉取 —— tushare pro 按交易日批量(一次拿全市场)。 |
| `fetch_limit_flow_data.py` | AUTO | 4.4 | 2026-08-22 | 1 | — | 涨停潜质模型 · 数据采集脚本（阶段0） |
| `holdings_config.py` | AUTO | 4.4 | 2026-09-14 | 7 | — | 实盘持仓配置（generate_position_action_plan / 复盘 / 卫星仓共用）。 |
| `ml_daily_score.py` | AUTO | 35.0 | 2026-09-13 | 15 | — | ML 每日跑分模块：在 signal_demo 运行后自动附着 ML 预测分和融合分。 |
| `ml_limit_upside.py` | AUTO | 6.6 | 2026-08-19 | 4 | — | 涨停潜质模型（阶段1）—— 预测涨停基因池内次日涨停 |
| `ml_nextday_limitup.py` | AUTO | 9.2 | 2026-09-13 | 13 | — | 盘前涨停观察池模型（全市场底座·次日涨停预测） |
| `ml_nextday_limitup_pool_review.py` | AUTO | 12.6 | 2026-09-13 | 2 | — | 盘前涨停观察池 · 日复盘（胜率与有效性）  audit-only |
| `ml_overlay_h60mid.py` | AUTO | 12.7 | 2026-08-23 | 3 | — | (ii) H60+MID overlay —— ⛔ 已退役 / 不可部署（2026-08-23 C+D 决策） |
| `ml_tail_buy.py` | AUTO | 38.7 | 2026-09-14 | 4 | — | 尾盘买入·隔日开盘卖出 模型（T 日收盘决策·T+1 开盘了结） |
| `ml_tail_buy_1430.py` | AUTO | 24.6 | 2026-08-28 | 4 | — | 尾盘买入·隔日开盘卖出 模型 —— 14:30 实时快照推断版 |
| `ml_weight_scan.py` | AUTO | 13.1 | 2026-09-13 | 2 | — | ML overlay 融合权重扫描（2026-09-06）。 |
| `ml_weight_scan_full.py` | AUTO | 19.2 | 2026-09-13 | 2 | — | ML 融合权重扫描 —— **大样本版**（2026-09-13）。 |
| `mom_gate_check.py` | AUTO | 7.5 | 2026-09-01 | 1 | — | mom_gate_check.py — 买入前「动量追高禁令」硬闸 |
| `momentum_gate.py` | AUTO | 13.1 | 2026-08-15 | 5 | — | momentum_gate.py — §24.4 规则1「动量追高禁令」的可执行闸门 |
| `pm_decision_engine.py` | AUTO | 22.8 | 2026-09-03 | 8 | — | PM 决策引擎 v1 —— 真实持仓 × 真实板块动量 × 防御 regime → 当前姿态与调仓储备。 |
| `portfolio_real_pnl.py` | AUTO | 8.5 | 2026-09-03 | 6 | — | 真实持仓 P&L 核算 —— 把"实盘证伪"从框架变成数据（仅核算现有持仓，不开新仓）。 |
| `refresh_audit_lenses.sh` | AUTO | 5.1 | 2026-09-11 | 2 | — | 审计透镜周更刷新器（audit-only，永不阻塞主流程） |
| `refresh_prices.py` | AUTO | 16.2 | 2026-09-14 | 15 | — | refresh_prices.py — 用最新收盘价刷新持仓账本，消除「手工同步」类缺陷。 |
| `run_daily_decision.sh` | AUTO | 8.2 | 2026-09-13 | 11 | — | ============================================================ |
| `run_v2_signal_daily.command` | AUTO | 17.6 | 2026-09-12 | 19 | — | 生产主分 score_v3（PRIMARY_*）；文件名保留 v2 以兼容旧快捷方式 |
| `script_fetch_market_infra.py` | AUTO | 10.8 | 2026-08-22 | 5 | — | 补齐市场闸门基础设施数据（Tushare）： |
| `sell_counterfactual_lens.py` | AUTO | 7.2 | 2026-09-13 | 4 | — | 卖出反事实透镜（audit-only，不写回 score_v3）。 |
| `silent_failure_audit.py` | AUTO | 14.0 | 2026-09-13 | 2 | — | 静默失效审计（audit-only，不改任何文件）。 |
| `strategic_monitor.py` | AUTO | 6.5 | 2026-08-15 | 2 | — | 战略主题每日监控 v1 —— 评估 strategic_overlay.json 中各主题的战术触发条件。 |
| `tail_buy_ledger.py` | AUTO | 9.9 | 2026-09-14 | 0 | — | 尾盘买入法 (ml_tail_buy_1430.py) 信号台账 + 胜率/收益率复盘。 |
| `universe.py` | AUTO | 30.5 | 2026-09-13 | 138 | — | 股票池唯一配置源（代码 + 中文名称 + 主题标签 STOCK_THEME_TAGS）。 |
| `update_vipdoc.sh` | AUTO | 0.9 | 2026-09-13 | 2 | — | 收盘后例行: 拉取分钟线 + 拉取日线 + 生成 vipdoc .lc1/.lc5/.day |
| `wb_fetch_kl.py` | AUTO | 3.2 | 2026-09-14 | 1 | — | wb_fetch_kl.py —— 为持仓趋势哨兵准备日 K 线文件（前复权）。 |
| `wb_period_ab.py` | AUTO | 33.0 | 2026-09-14 | 1 | — | wb_period_ab.py — A/B 期系统收益对照计分板（2026-09-14 Kaka 指派）。 |
| `wb_trend_watch.py` | AUTO | 19.3 | 2026-09-14 | 7 | — | wb_trend_watch.py —— 持仓 7 只票「趋势走坏」哨兵（只读，不改任何持仓/主链） |
| `fund_report.py` | HERMES | 3.8 | 2026-08-01 | 0 | Hermes: 主力资金追踪[off] | 主力资金追踪报告 v2.0 — 从已存档CSV生成（tushare pro 口径） |
| `main_fund_tracker.py` | HERMES | 8.4 | 2026-08-08 | 0 | Hermes: 主力资金追踪[off] | 主力资金追踪 v2.0 — tushare pro 全批量模式（官方权威数据） |
| `scoring.py` | HERMES | 1.5 | 2026-09-13 | 167 | Hermes: stock-v2-daily-optimizer[off] | 横截面因子评分：统一入口（薄 shim）。实现分散在 scoring_* 模块。 |
| `scoring_config.py` | HERMES | 27.9 | 2026-09-13 | 191 | Hermes: stock-v2-daily-optimizer[off] | Scoring columns: v3 main pipeline, v2 legacy compare, v1 frozen baseline. |
| `test_analyst_ledger.py` | TEST | 11.0 | 2026-09-12 | 0 | — | 分析师账本：发出即可证伪、到期自动结算、不猜未到期。 |
| `test_audit_hardening.py` | TEST | 5.1 | 2026-09-12 | 2 | — | 2026-09-09 审计五项：ML 作废 / 新鲜度键 / 备份闸 / C10。 |
| `test_deep_drop_reflect.py` | TEST | 2.2 | 2026-09-12 | 0 | — | 深跌反思：≤−8%、前黄灯、同日不双计。不写 score_v3。 |
| `test_execution_abc.py` | TEST | 2.9 | 2026-09-06 | 0 | — | A/B/C 袖仓冲突规则。 |
| `test_fibonacci_lens.py` | TEST | 4.6 | 2026-08-31 | 0 | — | 斐波那契工具与透镜：回调位算术、区间标签、无 swing 时透镜留空。 |
| `test_flag_needle_conditions.py` | TEST | 2.8 | 2026-09-08 | 0 | — | 旗×条件切片：事先写死的特点，不写 score_v3。 |
| `test_flag_needle_lens.py` | TEST | 6.0 | 2026-09-07 | 0 | — | 旗 × 针对照：确认规则、当日合成、历史 5d 分层。不写 score_v3。 |
| `test_flag_needle_night.py` | TEST | 2.0 | 2026-09-08 | 0 | — | 过夜稳健切片：不写 score_v3。 |
| `test_flag_needle_tracker.py` | TEST | 4.3 | 2026-09-07 | 0 | — | 旗×针组合账本：追加去重、排除掩码、日期切分。不写 score_v3。 |
| `test_flag_needle_train.py` | TEST | 9.1 | 2026-09-08 | 0 | — | 旗×针×条件联合训练：样本内定榜。不写 score_v3。 |
| `test_fund_rd_exp_yoy.py` | TEST | 1.6 | 2026-09-10 | 0 | — | 研发费用同比：缺季不要 pad 成 0%，也不要刷 FutureWarning。 |
| `test_limitup_reflect.py` | TEST | 2.1 | 2026-09-12 | 0 | — | 池内涨停反思：卡住分类 / 先识别 / 档案累计。不写 score_v3。 |
| `test_lot_guard.py` | TEST | 2.3 | 2026-08-22 | 0 | — | lot_guard：最低单位禁止写减半；按代码也能拦住已清仓名。 |
| `test_macro_event_study.py` | TEST | 2.9 | 2026-09-12 | 0 | — | 宏观事件窗：对齐日、累计收益、不写权重。 |
| `test_market_gate_pct.py` | TEST | 1.9 | 2026-08-29 | 0 | — | market_gate 指数涨跌必须用收盘相对昨收，不能把 tushare 百分点当小数。 |
| `test_ml_rank_listwise.py` | TEST | 1.4 | 2026-08-29 | 0 | — | Listwise 标签与分组：无生产调用。python test_ml_rank_listwise.py |
| `test_ml_rank_mainline.py` | TEST | 4.7 | 2026-08-29 | 0 | — | 主线闸：sector 全空时从 L2+ret_5d 现算；弱于池中位则 skip。 |
| `test_monday_e_plan.py` | TEST | 7.1 | 2026-09-13 | 0 | — | 周一 E 执行缝：名单统一、过密豁免、长飞止损、涨停不补。 |
| `test_paper_ab_fill_labels.py` | TEST | 1.7 | 2026-09-05 | 0 | — | Unit tests for cheap paper_ab forward-return fill. No production writes. |
| `test_perception_brief.py` | TEST | 3.9 | 2026-09-12 | 0 | — | 感知简报：拼八族、不写权重、复盘段可读。 |
| `test_pre_crash_watch.py` | TEST | 1.8 | 2026-08-22 | 0 | — | pre_crash_watch 阈值：8/18 类情景应亮黄灯，已崩/拥挤不足不亮。 |
| `test_predeal_bury_cache.py` | TEST | 1.2 | 2026-09-05 | 0 | — | predeal_bury cache refresh rules. No production writes. |
| `test_score_pipeline_v34.py` | TEST | 1.1 | 2026-09-06 | 2 | — | v3.4 合同：版本戳 + 数学权重冻结。 |
| `test_scoring_golden.py` | TEST | 1.9 | 2026-09-13 | 1 | — | scoring 核心数学的黄金快照测试（防拆分/重构改变行为）。 |
| `test_scoring_live_overlays.py` | TEST | 2.7 | 2026-09-13 | 2 | — | v3.7 权重冻结 + apply_live_primary_overlays 顺序：数学 → MACD → 反弹。 |
| `test_sold_pullback_calendar.py` | TEST | 2.7 | 2026-09-10 | 0 | — | 清仓后缩量回踩日历：已清票 lead 亮了就记账。不是买单。不写 score_v3。 |
| `test_tv_hot_lens.py` | TEST | 6.6 | 2026-09-05 | 0 | — | TV 热门透镜一期+二期：公式与裁决。 |
| `test_v3_lead_overlay.py` | TEST | 18.0 | 2026-09-07 | 0 | — | v3.6：上涨前 / 洗盘 / 涨停次日。 |
| `test_wyckoff_spring.py` | TEST | 9.7 | 2026-09-10 | 1 | — | 威科夫三指标：配方事先写死。不写 score_v3，不进 B。 |
| `_pull_moneyflow.py` | REF | 2.2 | 2026-08-15 | 1 | — | 拉全A逐股主力净流入(moneyflow.net_mf_amount)做 §168 最终 rigor。per-stock 断点续拉。 |
| `_tmp_v3_analysis.py` | REF | 8.1 | 2026-07-22 | 1 | — | ===== 1. 读取7/21（昨日）的 scores_all ===== |
| `_verify_limitup_feats.py` | REF | 0.9 | 2026-09-13 | 1 | — |  |
| `add_technical_indicators.py` | REF | 5.3 | 2026-08-08 | 2 | — | 技术指标增强：MACD_Trend / AO / Aroon。 |
| `adx_overlay_test.py` | REF | 12.9 | 2026-09-05 | 2 | — | ADX 集中能否落地：Top10 内按 ADX 挑 k 只 vs Top10 等权，净收益是否真的更高？ |
| `adx_paper_ab.py` | REF | 22.0 | 2026-09-05 | 1 | — | ADX overlay —— paper A/B 影子运行（**不改主链**，纯观测）。 |
| `AGENTS.md` | REF | 3.0 | 2026-09-13 | 8 | — | Agent 规则（Cursor / DeepSeek Harness 共用） |
| `alpha_driver.py` | REF | 11.3 | 2026-09-05 | 2 | — | 选股 alpha 的环境依赖：能不能事前判断「明天这套选股还灵不灵」？ |
| `analysis_core11.py` | REF | 6.0 | 2026-06-20 | 1 | — |  |
| `analyst_ledger.json` | REF | 63.8 | 2026-09-14 | 1 | — |  |
| `analyst_ledger.py` | REF | 27.6 | 2026-09-13 | 6 | — | 小7 分析师账本：每份个股裁决都落一条可证伪记录，到期自动结算。 |
| `analyze_fund_v3_fusion_winrate.py` | REF | 16.2 | 2026-09-10 | 6 | — | 融合得分排名胜率快测（正式改动前验证）。 |
| `analyze_ma_pullback_bounce.py` | REF | 9.0 | 2026-09-13 | 1 | — | CPO / 光模块 / 设备池：回踩各均线后的继续上涨概率。用法: python analyze_ma_pullback_bounce.py |
| `analyze_rps_research.py` | REF | 15.0 | 2026-09-13 | 2 | — | RPS（相对强度）研究脚本 — 仅写 output/，不改 score_v2 主排序。 |
| `analyze_score_group_perf.py` | REF | 13.6 | 2026-05-25 | 1 | — | 高分 vs 低分 表现对比（按日分组等权收益，统计 score_v2 排名有效性）。 |
| `analyze_score_improvements.py` | REF | 13.2 | 2026-09-13 | 9 | — | 在自有推荐窗口（reco_performance_log）上回测 score_v2 改进方向： |
| `analyze_week.py` | REF | 6.6 | 2026-06-20 | 1 | — | 保持trade_date为字符串或统一格式 |
| `ASHARE_ANALYSIS_PROTOCOL.md` | REF | 10.0 | 2026-08-13 | 2 | — | A 股分析协议（Agent 硬约束 · v2） |
| `audit_v37_weights.py` | REF | 19.1 | 2026-09-06 | 1 | — | 审计 v3.7 外层权重（Cursor 2026-09-06 上线）是否过闸门。 |
| `backtest_council_weekly.py` | REF | 21.5 | 2026-08-13 | 1 | — | 理事会终选回测 + 候选池最优组合搜索 + 每周调仓分析。 |
| `backtest_demo.py` | REF | 4.9 | 2026-08-13 | 6 | — | 轻量级 Top N 组合回测脚本 |
| `backtest_engine.py` | REF | 7.6 | 2026-08-13 | 12 | — | TopN 等权回测引擎（score_col / eligible_col 可参数化）。 |
| `backtest_indicator_regimes.py` | REF | 14.7 | 2026-08-14 | 8 | — | 分环境指标有效性回测器（regime-aware indicator backtester） |
| `backtest_market_timing.py` | REF | 6.3 | 2026-08-13 | 3 | — | 带大盘择时功能的 Top N 组合回测脚本 |
| `backtest_pullback_scoring_compare.py` | REF | 7.7 | 2026-09-13 | 2 | — | 回踩打分：离散三档 vs 连续分段线性 — 同口径 Top5 / 5 日调仓回测对比。 |
| `backtest_sensitivity_analysis.py` | REF | 4.8 | 2026-05-23 | 2 | — | 参数敏感性分析（使用 scoring_config 主评分列）。 |
| `backtest_short_horizon_fusion.py` | REF | 7.4 | 2026-08-15 | 1 | — | A阶段 Stage2 (对齐 investment_master_playbook §167 前沿测试 + §168 短周期): |
| `backtest_short_horizon_fusion_7f.py` | REF | 5.7 | 2026-08-15 | 1 | — | §168 最终 rigor: 在 6 因子融合基础上补资金面 factor C (net_mf_amount), |
| `backtest_v2_param_sensitivity.py` | REF | 8.0 | 2026-05-23 | 2 | — | v2 参数敏感性（独立脚本，不改主链路 / 不改 v1）。 |
| `backtest_v2_walk_forward_core_params.py` | REF | 7.8 | 2026-08-13 | 1 | — | v2 核心参数 Walk-Forward（独立脚本）。 |
| `backtest_v3_walk_forward.py` | REF | 8.4 | 2026-08-13 | 1 | — | v2 (score_v2) vs v3 (score_v3) Walk-Forward：3 段 × 2 折样本外（S1→S2, S2→S3）。 |
| `backtest_walk_forward.py` | REF | 6.7 | 2026-05-23 | 3 | — | Walk-Forward Analysis (滚动样本外) 回测脚本 |
| `backup_unique_data.py` | REF | 5.4 | 2026-09-13 | 5 | — | 唯一数据资产自动备份。 |
| `benchmark_stat_mismatch_audit.py` | REF | 6.7 | 2026-09-13 | 1 | — | 基准统计量错配审计（2026-09-13）。 |
| `build_trend_fundamental_matrix.py` | REF | 8.7 | 2026-08-13 | 5 | — | 趋势 + 财务交叉视图：合并 v2 信号与财务体检，按象限打标签。 |
| `calc_alpha_beta.py` | REF | 5.1 | 2026-06-10 | 1 | — | 计算投资组合的Alpha和Beta |
| `calibrate_position_sizing.py` | REF | 4.8 | 2026-08-15 | 1 | — | 数据驱动的尺寸校准：用 12 只真实持仓的历史日收益，扫描 |
| `calibrate_technical_weights.py` | REF | 21.4 | 2026-08-13 | 1 | — | 技术面指标有效性回溯 → 调权 → 持仓最终决策。 |
| `candidate_score_table.py` | REF | 7.5 | 2026-09-11 | 6 | — | 候选复盘表：v3 / ml / final 基本列。audit-only，不写回 score_v3。 |
| `ch3_data.py` | REF | 10.6 | 2026-09-13 | 3 | — | CH-3 截面标注（audit-only）：壳、E/P、异常换手。不写回 score_v3。 |
| `ch3_lens.py` | REF | 7.4 | 2026-08-23 | 1 | — | CH-3 透镜（audit-only）：壳 / E/P / 异常换手，标持仓与 Top20。不写回 score_v3。 |
| `chokepoint_model.py` | REF | 15.1 | 2026-09-13 | 3 | — | Chokepoint Theory 全A模型（Serenity @aleabitoreddit 五步法落地） |
| `chokepoint_watch_daily.py` | REF | 8.0 | 2026-09-13 | 2 | — | Chokepoint 卡点核心 · 低位买点观察表（每日刷新） |
| `compare_backtest_v1_v2.py` | REF | 4.8 | 2026-05-23 | 15 | — | SOLE v1/v2 comparison entry for this project (backtest layer). |
| `compare_backtest_v2_v3.py` | REF | 4.3 | 2026-06-12 | 5 | — | v2 (score_v2) vs v3 (score_v3) 同框回测对比。 |
| `compute_realized_pnl.py` | REF | 9.8 | 2026-09-03 | 2 | — | compute_realized_pnl.py — 已实现盈亏核算（真实成交价 vs 收盘价估算分开记）。 |
| `cross_section_ic.py` | REF | 2.9 | 2026-08-15 | 1 | — | cross_section_ic.py — §160: 全A无偏宇宙重测 mainline(板块动量)跨截面预测力, 剥离成长beta。 |
| `cta_gate_audit.py` | REF | 13.4 | 2026-09-13 | 2 | — | CTA 准入闸门（cta_sharpe >= CTA_SHARPE_MIN_FOR_RANK）取证审计（2026-09-13）。 |
| `cta_gate_effectiveness.py` | REF | 10.1 | 2026-09-13 | 1 | — | CTA 准入闸门「有效性」记分卡（2026-09-13，只在项目 .venv 跑）。 |
| `cta_recalib_compare.py` | REF | 5.6 | 2026-09-13 | 1 | — | CTA 成本口径 + 聚合口径重算前后对比（2026-09-13）。 |
| `cta_walkforward_eval.py` | REF | 7.4 | 2026-09-13 | 1 | — | Stage 2/2：CTA 准入闸门的「去前视」评估（只在项目 .venv 跑）。 |
| `daily_core.py` | REF | 63.1 | 2026-09-13 | 32 | — | 每日核心链路。PRIMARY = score_v3。不要再平行发明第四条日链。 |
| `daily_ipo_watch_logger.py` | REF | 23.3 | 2026-09-13 | 2 | — | 次新股观察记录与回测脚本（非实盘信号引擎）。 |
| `daily_model_ic.py` | REF | 11.1 | 2026-09-13 | 2 | — | 193 池日线 · 最简方向/涨停模型框架 -> IC / 回测评估. |
| `daily_recap.py` | REF | 14.9 | 2026-06-04 | 5 | — | v2 主链路复盘。v1/v2 对照来自 compare_backtest_v1_v2.py 输出。 |
| `DATA_CONVENTIONS.md` | REF | 3.3 | 2026-09-13 | 3 | — | 数据口径约定（DATA CONVENTIONS） |
| `data_freshness.py` | REF | 17.1 | 2026-09-13 | 7 | — | 行情/扩面/指数新鲜度门槛。落后就打出来，日链据此补拉。 |
| `data_hygiene.py` | REF | 7.0 | 2026-08-15 | 6 | — | data_hygiene.py — 全A面板数据清洗地基（所有下游实证共用） |
| `decision_journal.py` | REF | 4.7 | 2026-09-03 | 2 | — | decision_journal.py — 决策日志（PM 成熟度核心缺口，此前为 0）。 |
| `deep_drop_reflect.py` | REF | 18.8 | 2026-09-12 | 2 | — | 池内深跌反思（≤−8% 或跌停）+ 提前预警标记（audit-only）。 |
| `deepseek_api_key.txt` | REF | 0.0 | 2026-06-04 | 2 | — |  |
| `defcon_audit.py` | REF | 12.0 | 2026-09-05 | 2 | — | 风控停手（DEFCON）闸门有效性审计 —— 逐规则拆解 + 阈值收紧扫描。 |
| `defcon_cache.py` | REF | 5.4 | 2026-09-03 | 6 | — | DEFCON 快照缓存：确保同一管线运行内所有模块使用同一 DEFCON 判定。 |
| `defense_hard_gates.py` | REF | 7.0 | 2026-08-13 | 2 | — | 防守硬闸门（P0）：Guardian / 择时 / market_gate → 可拒单约束。 |
| `detect_rebound_setup.py` | REF | 21.3 | 2026-08-14 | 8 | — | 反弹启动前技术指纹研究 + 当前候选扫描。 |
| `early_thrust_swap_lens.py` | REF | 17.0 | 2026-09-13 | 1 | — | 主升刚启动 vs 持仓卖因（audit-only，不写回 score_v3）。 |
| `earnings_calendar_v13.py` | REF | 7.5 | 2026-08-13 | 1 | — | 财报日历（SELECTION_ENGINE §7.1） |
| `enrichment_data.py` | REF | 6.3 | 2026-08-22 | 4 | — | 扩面数据：OBV/盘口代理、分钟动量、板块指数、资金流/融资/北向（合并用）。 |
| `entry_timing.py` | REF | 7.4 | 2026-09-05 | 1 | — | 入场时机扫描 —— Top10 盘后发布，第二天到底该什么时候买。 |
| `event_overlay.py` | REF | 12.7 | 2026-08-16 | 10 | — | 美股事件 → A股映射叠加层。 |
| `execution_abc.py` | REF | 4.3 | 2026-09-07 | 4 | — | A/B/C 并存执行合同。不写回 score_v3。 |
| `experiment_vol_boost_compare.py` | REF | 16.3 | 2026-09-13 | 2 | — | 量能子分实验扫参（不接入生产主链路）。 |
| `expert_panel.py` | REF | 21.3 | 2026-06-07 | 3 | — | 专家团队分析面板 (Stage 2) |
| `export_chokepoint_lowbuy_watch.py` | REF | 3.8 | 2026-09-13 | 1 | — | 导出 Chokepoint 卡点核心「低位买点」观察表（补中文名）。 |
| `factor_capacity_test.py` | REF | 12.4 | 2026-08-15 | 1 | — | factor_capacity_test.py — §166 因子容量/成本压力测试（决定 §165 结论能否真用） |
| `factor_lab.py` | REF | 11.9 | 2026-08-15 | 1 | — | factor_lab.py — §165 多因子截面实证实验室（真·全A 5733只 / 1118交易日） |
| `factor_tradeable_frontier.py` | REF | 15.5 | 2026-08-15 | 2 | — | factor_tradeable_frontier.py — §167 可落地前沿：纯多头 × 分层成本 × 容量交叉 |
| `fetch_pool_fundamentals.py` | REF | 15.1 | 2026-09-13 | 6 | — | 股票池财务数据抓取与基础分析（中报/季报窗口体检）。 |
| `fetch_quote_em.py` | REF | 9.4 | 2026-09-08 | 1 | — | fetch_quote_em.py — 东财行情取数器（分钟线 / 实时快照 / 日K） |
| `fetch_quote_tx.py` | REF | 19.6 | 2026-09-13 | 5 | — | fetch_quote_tx.py — 行情取数器（腾讯主源 / 新浪备源）：实时快照 + 分钟K + 日K |
| `fibonacci_lens.py` | REF | 14.7 | 2026-09-13 | 4 | — | 斐波那契回调/扩展透镜（audit-only，不写回 score_v3）。 |
| `finish_daily_pipeline.sh` | REF | 1.4 | 2026-09-13 | 1 | — | 等日线拉取进程结束 -> 补缺口 -> 生成 .day -> 跑全量评估 |
| `flag_needle_conditions.py` | REF | 11.6 | 2026-09-08 | 4 | — | 旗内事先写死的「特点」切片：趋势强度、柱相对交叉、量、乖离。 |
| `flag_needle_lens.py` | REF | 25.5 | 2026-09-07 | 7 | — | 旗 × 针：环节旗上的震荡确认对照（audit-only，不写回 score_v3）。 |
| `flag_needle_night.py` | REF | 43.3 | 2026-09-08 | 1 | — | 过夜旗×针训练心跳：事先写死的稳健切片，不写 score_v3。 |
| `flag_needle_tracker.py` | REF | 14.4 | 2026-09-07 | 7 | — | 旗×针组合账本：每日追加、5d 到期结算、旗内搜排除/买入组合。 |
| `flag_needle_train.py` | REF | 27.4 | 2026-09-08 | 4 | — | 旗×针组合 × 位置/趋势条件 联合训练。 |
| `fund_v3_daily.py` | REF | 5.6 | 2026-08-13 | 10 | — | fund_v3 生产链路：时点财务附着、短线过滤选股、仓位约束。 |
| `fundamental_floor.py` | REF | 17.2 | 2026-09-03 | 1 | — | 基本面地板 + PE/PB估值层（2026-08-11 创建） |
| `fundamental_scoring_v3.py` | REF | 5.5 | 2026-09-13 | 3 | — | 财务 v3 评分原型（正式接入前用于回测验证，非生产主链路）。 |
| `fuzong_attention_layer.py` | REF | 12.4 | 2026-09-03 | 1 | — | 福总 attention / crowding 层（audit-only）。 |
| `generate_comprehensive_review.py` | REF | 30.2 | 2026-08-15 | 2 | — | 生成完整复盘报告 — 自动补充池外标的数据 + 严格A股交易规则 |
| `generate_comprehensive_review_v3.py` | REF | 48.9 | 2026-08-15 | 1 | — | 生成完整复盘报告 v3 — 含3年财务持续性分析 + 明确操作决策 |
| `generate_position_action_plan.py` | REF | 60.2 | 2026-09-13 | 20 | — | 明日持仓操作建议（旁路层）：读取脚本内持仓 + score_v3 / v3_action_guide，生成 Markdown。 |
| `holdings_daily_focus.py` | REF | 15.7 | 2026-09-13 | 2 | — | 持仓聚焦复盘：持仓分析 + C策略 Top10 候选 + 净值跟踪。 |
| `holdings_guardian.py` | REF | 27.8 | 2026-09-03 | 12 | — | Holdings Guardian v1：盯理事会/目标持仓的危机叠加层（不改 score_v3）。 |
| `holdings_loader.py` | REF | 5.2 | 2026-09-13 | 11 | — | 持仓读写：Web 编辑 data/holdings.json；无文件时从 holdings_config 种子初始化。 |
| `holdings_trade_levels.py` | REF | 10.6 | 2026-09-13 | 2 | — | 持仓止盈止损价位与可执行操作建议（基于 MA20 / 成本 / 位置阶段）。 |
| `horizon_scan.py` | REF | 13.0 | 2026-09-05 | 1 | — | 持有周期扫描 —— 回答「推荐买入后该拿多久」。 |
| `indicator_incremental_test.py` | REF | 17.0 | 2026-09-05 | 5 | — | 新指标增量检验：多周期 MACD 与 ADX/+DI 是否给选股系统带来横截面增量？ |
| `indicator_scoreboard.py` | REF | 29.3 | 2026-09-13 | 10 | — | 指标有效性账本（regime-aware, dynamic） |
| `intraday_divergence.py` | REF | 18.7 | 2026-09-13 | 4 | — | 日内分化（6/3 式）：关注池 + 主线 6 的每日自动表。 |
| `investment_master_playbook.legacy_2026-08-13.md` | REF | 70.6 | 2026-08-15 | 1 | — | A股投资操作系统 · 融会贯通版（Master Playbook） |
| `investment_master_playbook.md` | REF | 16.3 | 2026-08-16 | 4 | — | A股投资操作系统 · 融合框架版（Master Playbook） |
| `junjun_macro_regime.py` | REF | 16.5 | 2026-09-03 | 1 | — | Junjun 宏观 regime 层（audit-first overlay）。 |
| `kronos_journal.py` | REF | 8.3 | 2026-09-11 | 2 | — | Kronos 账本：每日发出方向，T+5 收盘结算。audit-only，不写 score_v3。 |
| `l1_market_timing.py` | REF | 45.8 | 2026-09-13 | 10 | — | L1 大盘择时层 (Market Timing Layer) |
| `l2_sector_rotation.py` | REF | 20.6 | 2026-09-03 | 11 | — | L2 板块轮动层 (Sector Rotation Layer) |
| `lifecycle_overlay.py` | REF | 7.6 | 2026-09-10 | 8 | — | 产业生命周期 / 渗透率 overlay —— 佩雷斯框架的工程化接入层。 |
| `limitup_reflect.py` | REF | 16.9 | 2026-09-12 | 2 | — | 池内涨停反思 + 逐票档案（audit-only）。 |
| `live_primary_picks.py` | REF | 9.7 | 2026-09-06 | 14 | — | Live PRIMARY 选股共用路径：signal_demo 与 paper_ab baseline 必须走同一入口。 |
| `llm_secrets.py` | REF | 2.5 | 2026-08-13 | 2 | — | 本机 LLM API 密钥（勿提交 Git）。 |
| `long_portfolio_recap.py` | REF | 6.3 | 2026-09-03 | 5 | — | 软风控新开闸：供持仓日报 / 调仓计划复用。不写回 score_v3。 |
| `lot_guard.py` | REF | 9.4 | 2026-09-03 | 17 | — | A股交易单位合规单一事实源（lot guard）。 |
| `macro_event_study.py` | REF | 16.6 | 2026-09-12 | 1 | — | 宏观事件 × A股板块窗：历史统计。audit-only，不写 score_v3。 |
| `mainline_crosscycle_check.py` | REF | 5.6 | 2026-08-15 | 2 | — | mainline 跨周期分环境验证（补 M4 短板，2026-08-15） |
| `mainline_engine.py` | REF | 14.8 | 2026-08-13 | 2 | — | 主线引擎 (Mainline Engine) —— 4个可落地的改进方案 |
| `mainline_orthogonalize_check.py` | REF | 10.7 | 2026-08-15 | 2 | — | mainline 正交化 / 行业中性检验（2026-08-15，对齐 skill-factor-orthogonalize 方法论，本地无 Pandada |
| `mainline_orthogonalize_realindustry.py` | REF | 4.5 | 2026-08-15 | 1 | — | mainline_orthogonalize_realindustry.py — §17 增强：用 tushare 真实110行业重做 mainline 正 |
| `mainline_sector_rotation.py` | REF | 6.7 | 2026-08-15 | 3 | — | mainline 板块轮动表达改写验证（2026-08-15，落实 playbook §17.2） |
| `market_crisis_alert.py` | REF | 14.9 | 2026-09-05 | 9 | — | 股票池广度危机预警：覆盖「沪深300>年线 → 满仓」的盲区。 |
| `market_env_signal.py` | REF | 5.8 | 2026-09-05 | 2 | — | 选股 alpha 的环境信号（audit-only 透镜）。 |
| `market_gate.py` | REF | 25.0 | 2026-09-06 | 15 | — | 市场与资金闸门（selection-engine v1.3 · 流水线①） |
| `ml_h60mid_crosscheck_new3.py` | REF | 4.7 | 2026-09-13 | 1 | — | ③ 交叉验证：把净新增 3 因子并入 H60 overlay 特征集，看 IC 是否同样提升。 |
| `ml_horizon_test.py` | REF | 4.8 | 2026-08-16 | 1 | — | #1 实验：标签 horizon 重训，看 IC 是否跃升。 |
| `ml_midterm_feature_test.py` | REF | 6.5 | 2026-08-16 | 3 | — | MVP: 中期特征工程验证 IC 是否跃升。 |
| `ml_model_retrain.py` | REF | 14.3 | 2026-09-13 | 15 | — | ML 模型每周重训脚本。 |
| `ml_model_retrain_fullmarket.py` | REF | 9.1 | 2026-08-16 | 1 | — | 全市场 / 精选池 + 基本面特征 重训与 IC 对比 (B + C)。 |
| `ml_nextday_limitup_exec_board.py` | REF | 15.3 | 2026-09-13 | 2 | — | A + B 合并实验：收益导向策略的可成交性折损 & 打板池二次排序。audit-only，不改主链。 |
| `ml_nextday_limitup_feat_ablation.py` | REF | 6.6 | 2026-09-13 | 1 | — | 特征贡献消融实验：把 daily_model_ic 的 6 个极简因子接入 ml_nextday_limitup 框架， |
| `ml_nextday_limitup_ic.py` | REF | 6.2 | 2026-09-13 | 1 | — | 盘前涨停模型 · Rank-IC 与 IC t 值评估（audit-only） |
| `ml_nextday_limitup_regime_ablation.py` | REF | 7.9 | 2026-09-13 | 1 | — | regime 分层消融 v2（修正版）： |
| `ml_nextday_limitup_ret_cost.py` | REF | 6.8 | 2026-09-13 | 1 | — | reg_rank(收益导向) 多头腿的换手与成本敏感性 —— 决定 IC 翻正是否可交易。audit-only |
| `ml_nextday_limitup_ret_pool.py` | REF | 5.4 | 2026-09-13 | 1 | — | C: 收益导向(reg_rank)选股池 —— 用收益分对全市场打分，出次日选股池，与打板池并排对照。 |
| `ml_nextday_limitup_ret_target.py` | REF | 9.5 | 2026-09-13 | 1 | — | 收益导向版本：预测目标从"次日涨停(二分类)"改为"次日收益"，检验 Rank-IC 能否翻正。 |
| `ml_nextday_limitup_shap_check.py` | REF | 3.5 | 2026-09-13 | 1 | — | 净新增 3 因子 SHAP 方向校验（针对已落盘的 15 特征涨停模型）。 |
| `ml_quality_filter_test.py` | REF | 5.2 | 2026-08-16 | 2 | — | #2 实验：基本面 → 入选过滤器(OQS式质地闸门) |
| `ml_tail_buy_1430.py.bak_20260824` | REF | 22.5 | 2026-08-24 | 3 | — |  |
| `monday_b_fill.py` | REF | 7.1 | 2026-09-09 | 4 | — | 主升浪前执行缝：追涨硬否决 + 9/14 起 B 席自动写入。 |
| `monday_e_plan.py` | REF | 12.2 | 2026-09-12 | 9 | — | 周一 EXECUTION_E 执行源（不写回 score_v3）。 |
| `monday_e_session.py` | REF | 5.4 | 2026-09-06 | 1 | — | 周一 14:30 现场闸：r7 / 涨停不补 / 长飞 −10%。不写回 score_v3，不改持仓。 |
| `ollama_chain_reviewer.py` | REF | 10.3 | 2026-09-13 | 4 | — | 单只/批量产业链审查（LLM 版）：使用 prompts/chain_reviewer_system.md， |
| `ollama_client.py` | REF | 2.5 | 2026-08-13 | 1 | — | 本机 Ollama HTTP 客户端（共用）。 |
| `ollama_satellite_picker.py` | REF | 17.5 | 2026-09-13 | 2 | — | 卫星仓候选旁路：读取 signal_demo_all.csv，数值初筛 + 本地 Ollama (qwen3:14b) 排序解读。 |
| `ollama_signal_interpreter_v2.py` | REF | 26.5 | 2026-08-13 | 1 | — | v2 信号旁路解读：读取 signal_demo 输出，调用本机 Ollama (qwen3:14b) 生成中文 Markdown + 结构化 JSON。 |
| `output_cleanup.py` | REF | 6.2 | 2026-09-12 | 7 | — | 归档 output/ clutter；v3 每日链路结束后自动调用。 |
| `overheat_quality.py` | REF | 9.6 | 2026-08-13 | 1 | — | overheat_quality.py — 超涨质量评分（Overheat Quality Score, OQS） |
| `paper_ab_v2.py` | REF | 15.1 | 2026-09-03 | 2 | — | Paper AB v2: ML模型预测 vs score_v3 + event_score高β变体。 |
| `paper_friday_monday_gap.py` | REF | 3.3 | 2026-09-13 | 2 | — | 纸面缝：周五生产发出 → 下周一收盘（14:30 代理）。不写回 score_v3。 |
| `perception_brief.py` | REF | 11.9 | 2026-09-13 | 2 | — | A股感知简报：八族事件 × 持仓。audit-only，不写 score_v3。 |
| `phase2_analysis.py` | REF | 35.4 | 2026-09-03 | 1 | — | Phase 2 综合分析： |
| `phase_label.py` | REF | 1.5 | 2026-09-13 | 8 | — | 阶段标签查找：认最新 a_stock_ml_lens.json。audit-only，不写回 score_v3。 |
| `pipeline_dual_account_v13.py` | REF | 33.4 | 2026-08-16 | 7 | — | 双账户执行流水线（SELECTION_ENGINE v1.4） |
| `pipeline_v13.py` | REF | 20.0 | 2026-07-26 | 1 | — | 选股引擎v1.3 执行器 — ABC三表输出（pipeline_v13） |
| `pool_from_holdings.py` | REF | 3.2 | 2026-09-13 | 1 | — | 持仓中的 A 股代码若不在 universe.py，自动解析名称并写入股票池。 |
| `portfolio_rebalance.py` | REF | 19.5 | 2026-09-03 | 2 | — | 组合再平衡建议（基于 portfolio_risk breach 脚本化）。 |
| `portfolio_risk.py` | REF | 11.8 | 2026-09-03 | 12 | — | 组合风险监控（持仓相关性 / 集中度 / 主题暴露 / β / 纪律闸门校验）。 |
| `portfolio_risk_budget.py` | REF | 6.7 | 2026-09-03 | 1 | — | portfolio_risk_budget.py — ③ 组合风险预算（波动率目标 / 风险平价）。 |
| `position_layer.py` | REF | 13.2 | 2026-08-13 | 5 | — | 价格位置分层 + 主线检查 + 结构通过（selection-engine v1.3 · 流水线②→②.5→④结构） |
| `post_mortem.py` | REF | 2.4 | 2026-08-14 | 2 | — | post_mortem.py — 事后复盘（与 decision_journal.py 配套）。 |
| `pre_crash_watch.py` | REF | 1.5 | 2026-08-22 | 2 | — | 崩盘前黄灯（audit-only）：L1 连降 + Top10 高位拥挤。 |
| `predeal_bury_lens.py` | REF | 19.2 | 2026-09-05 | 2 | — | 股权事件前「埋弧」指纹透镜（audit-only，不写回 score_v3）。 |
| `probe_tdx_datasource.py` | REF | 13.1 | 2026-09-08 | 1 | — | probe_tdx_datasource.py — 通达信行情源可行性探测（只读，不碰主链） |
| `pytest.ini` | REF | 0.1 | 2026-09-13 | 2 | — | 统一测试配置：从项目根跑 `pytest -q` 即可。 |
| `r7_new_open_gate.py` | REF | 18.4 | 2026-09-13 | 2 | — | 14:30 新开 r7 确认闸（audit-only，不写回 score_v3）。 |
| `rebound_hold_v13.py` | REF | 6.8 | 2026-08-13 | 4 | — | 持股待涨 / 次日强势迹象（SELECTION_ENGINE v1.4 卖出侧） |
| `rebound_priority_boost.py` | REF | 9.0 | 2026-08-13 | 3 | — | 反弹优先加权：科技/半导体/光模块在「板块整体反弹日」涨停（或第一波大涨）的标的， |
| `recalibrate_diversified.py` | REF | 4.3 | 2026-08-15 | 1 | — | recalibrate_diversified.py — §161: 在全A真分散宇宙重测"单主题上限≤30%是否真的降低回撤"。 |
| `refresh_sector_momentum.py` | REF | 9.1 | 2026-09-13 | 5 | — | 板块动量刷新 refresh_sector_momentum.py |
| `regime_tech_v13.py` | REF | 25.7 | 2026-08-13 | 6 | — | 环境切换指标组（影子盘软层 · SELECTION_ENGINE §3.5） |
| `requirements-web.txt` | REF | 0.1 | 2026-09-13 | 4 | — |  |
| `reversal_candidates_and_distribution.py` | REF | 13.2 | 2026-09-13 | 2 | — | 反转候选 / 高位派发嫌疑标签（audit-only，不参与 score_v3 生产排序）。 |
| `risk_event_score.py` | REF | 16.0 | 2026-08-13 | 2 | — | 公告风控 / 风险事件因子（risk_event_score）。 |
| `robotics_watchlist.py` | REF | 4.8 | 2026-08-15 | 1 | — | 机器人/具身智能跟踪池 v1 —— 扫描全A，建立 ROBOTICS_NEW 战略观察池。 |
| `robustness_universe_check.py` | REF | 6.3 | 2026-08-14 | 2 | — | 去宇宙偏差 · 跨宇宙稳健性探针。 |
| `run_daily_all.py` | REF | 4.0 | 2026-09-05 | 8 | — | 一句话每日全量：复盘 + 相关脚本串跑。 |
| `run_overfit_check.py` | REF | 5.2 | 2026-08-15 | 1 | — | 过拟合检测桥接（run_overfit_check.py） |
| `run_real_world_signal.py` | REF | 8.3 | 2026-08-13 | 6 | — | 实盘信号生成脚本 |
| `run_v3_validation.command` | REF | 1.7 | 2026-06-12 | 1 | — | v3 验证：v2/v3 对照回测 + Walk-Forward + Paper AB（生产已用 score_v3） |
| `run_web_dashboard.command` | REF | 1.7 | 2026-09-13 | 2 | — | 股票 v3 本机看板（Streamlit） |
| `scanner_action_hints.py` | REF | 6.4 | 2026-09-13 | 5 | — | Merge scoring tags into scanner results and tiered pullback action hints (audi |
| `scanner_breakout_setup.py` | REF | 15.5 | 2026-06-13 | 5 | — | 起爆点扫描器 — 收盘后自动扫全池，识别三类起爆形态： |
| `scanner_dump_rally.py` | REF | 19.1 | 2026-09-13 | 4 | — | 砸后拉扫描：识别「盘中先砸 → 带量收回」形态，辅助抓大资金介入的第一时间窗口。 |
| `scanner_pullback_setup.py` | REF | 13.6 | 2026-06-13 | 3 | — | 主升浪回调扫描器 — 收盘后自动扫全池，识别三类回调买入机会： |
| `scanner_report_utils.py` | REF | 2.7 | 2026-06-13 | 2 | — | Shared console output for breakout / pullback scanners. |
| `scenario_payoff.py` | REF | 3.0 | 2026-08-15 | 1 | — | 半导体主升浪 vs 继续下跌 —— 两种组合的损益情景分析 |
| `scoring_common.py` | REF | 14.3 | 2026-09-13 | 10 | — | scoring 公共层：常量 + 全局状态 + 纯函数（pct_rank / mark_factor_eligibility 等）。 |
| `scoring_cpo.py` | REF | 7.8 | 2026-09-13 | 2 | — | CPO 板块 / 双轨 / 突破 专用横截面。 |
| `scoring_live.py` | REF | 6.5 | 2026-09-13 | 3 | — | score_v3 live 叠加：MACD 趋势 + 反弹加权 + 排名重算。 |
| `scoring_panel.py` | REF | 6.0 | 2026-09-13 | 4 | — | 按日面板打分 / 快照 / top_n_eligible。 |
| `scoring_v1.py` | REF | 2.9 | 2026-09-13 | 5 | — | v1 FROZEN 基线 + score_cross_section 入口。 |
| `scoring_v2build.py` | REF | 7.0 | 2026-09-13 | 4 | — | score_v2 构建与横截面应用（含 vol_boost 助手）。 |
| `scoring_v2weights.py` | REF | 22.4 | 2026-09-13 | 7 | — | v2 权重 / 市场姿态 / 实验模式 / CTA 融合。 |
| `scoring_v3.py` | REF | 13.2 | 2026-09-13 | 4 | — | score_v3 核心打分。 |
| `scoring_validate.py` | REF | 6.6 | 2026-09-13 | 2 | — | 评分校验 / 输入因子断言 / v1v2 对比。 |
| `script_0_download_daily.py` | REF | 5.8 | 2026-08-13 | 19 | — |  |
| `script_0a_calculate_factors.py` | REF | 4.2 | 2026-08-22 | 13 | — |  |
| `script_0b_fetch_enrichment.py` | REF | 12.0 | 2026-08-22 | 2 | — | 拉取扩面日频列 → data/enrichment_daily.csv（需 Tushare token）。 |
| `script_1_single_factor_test.py` | REF | 5.2 | 2026-05-18 | 1 | — | --- 1. 参数设置 --- |
| `script_fetch_focus_minute.py` | REF | 6.8 | 2026-08-13 | 34 | — | 拉取关注池 + 主线 6 的 1 分钟线，写入 data/minute_bars/YYYYMMDD/。 |
| `script_fetch_pool_daily.py` | REF | 5.3 | 2026-09-13 | 4 | — | 193 池个股多年日线拉取器 -> data/minute_db/pool_daily.sqlite (表 bars_daily). |
| `script_fetch_pool_min15_tushare.py` | REF | 6.1 | 2026-09-13 | 2 | — | script_fetch_pool_min15_tushare.py |
| `script_fetch_pool_minute.py` | REF | 17.4 | 2026-09-13 | 3 | — | 全池 1 分钟线 → CSV 镜像 + SQLite 库（可断点续跑）。 |
| `script_fetch_pool_minute_sina.py` | REF | 11.0 | 2026-09-13 | 5 | — | 193 池多周期分钟线（新浪源）→ SQLite。 |
| `SELECTION_ENGINE.md` | REF | 21.4 | 2026-09-06 | 12 | — | 选股引擎（冻结流水线 · v1.4） |
| `serenity_layer.py` | REF | 13.8 | 2026-09-13 | 3 | — | Serenity 结构评分层（audit-only）。 |
| `serenity_v13.py` | REF | 18.4 | 2026-07-26 | 3 | — | Serenity S1-S5 五因子评分（selection-engine v1.3 · 流水线③） |
| `signal_demo.py` | REF | 14.3 | 2026-09-13 | 33 | — | v3.7 主链路信号：数学 score_v3（0.45/0.15/0.40/0）+ MACD/阶段/反弹/板块5%/上涨前·洗盘/配额 → live PRI |
| `signal_demo_v3.py` | REF | 3.9 | 2026-06-12 | 2 | — | 可选：显式输出 v3 Top10 并与 score_v2 对照（生产主分已由 signal_demo.py 走 PRIMARY=score_v3）。 |
| `signal_ledger.json` | REF | 9.0 | 2026-08-14 | 3 | — |  |
| `signal_midterm_fund_v3.py` | REF | 6.9 | 2026-08-13 | 3 | — | 中期核心/波段仓：fund_v3 Top20% 等权组合（月/季重平衡口径）。 |
| `soft_risk_off.py` | REF | 8.1 | 2026-08-13 | 5 | — | Soft risk-off：当日可算的选股闸门（live ≡ paper）。 |
| `sold_pullback_calendar.py` | REF | 14.0 | 2026-09-10 | 3 | — | 清仓后缩量回踩日历（audit-only）。 |
| `sort_universe.py` | REF | 2.0 | 2026-05-24 | 1 | — | 按 ts_code 数字序号排序 universe.py 中的 CANDIDATE_STOCKS（去重保留首条）。 |
| `stability_check.py` | REF | 7.6 | 2026-07-26 | 5 | — | 企稳确认（selection-engine v1.3 · 流水线⑤） |
| `stoploss_scan.py` | REF | 7.9 | 2026-09-05 | 1 | — | 止损扫描 —— 持有期内设 -X% 止损，是改善还是帮倒忙？ |
| `storage_universe.py` | REF | 7.2 | 2026-08-14 | 4 | — | HBM / 存储链 A 股跟踪池（扩 universe 用） |
| `storage_watchlist.py` | REF | 23.7 | 2026-08-22 | 9 | — | 存储链观察名单：复盘段落与 Markdown 导出。 |
| `strategic_framework.md` | REF | 7.0 | 2026-08-15 | 2 | — | 战略框架 v1 —— 自上而下：科技主线为基底，overlay 调节战术（2026-08-15） |
| `strategy_c_guidance.py` | REF | 12.0 | 2026-09-03 | 4 | — | C 策略每日指引：主线+设备关注池 × score_eligible_rank × 10 日调仓 × 年线择时 × 分批建仓。 |
| `sync_cta_strategies.py` | REF | 5.4 | 2026-09-13 | 6 | — | 将 VeighNa 批量回测最优策略表同步到 adaptive_factor_search/output。 |
| `technicals_recap.py` | REF | 30.1 | 2026-09-03 | 10 | — | 技术指标每日复盘：对全池股票计算 TV 风格技术指标 → 记录信号 → 次日验证有效性。 |
| `ths_hot_lens.py` | REF | 18.3 | 2026-09-10 | 1 | — | ths_hot_lens.py — 同花顺「涨停复盘」audit-only 透镜 |
| `track_pattern_cases.py` | REF | 13.3 | 2026-08-13 | 4 | — | 案例库日更：跟踪 draft 手法案例，确认/失败后升格或归档。 |
| `trade_filters.py` | REF | 3.8 | 2026-08-13 | 4 | — | 短线可交易性过滤：跌停、一字涨停等。 |
| `train_regime_model.py` | REF | 13.5 | 2026-08-14 | 5 | — | 分环境指标融合模型（regime-aware LightGBM） |
| `trend_fund_pipeline.py` | REF | 9.1 | 2026-09-03 | 3 | — | 趋势×财务象限：每日确保 pool 财务 + trend_fund_matrix 完整，并做一致性校验。 |
| `triad_dispatch.py` | REF | 11.0 | 2026-09-10 | 6 | — | 三方调度看板：小7 / DSH / WorkBuddy 的共享状态。 |
| `turnover_scan.py` | REF | 10.5 | 2026-09-05 | 2 | — | 换手惩罚扫描 —— 排名接近时保留原持仓，能不能白省一笔成本。 |
| `turtle_sentiment_v13.py` | REF | 7.3 | 2026-08-13 | 3 | — | Phase 4 · 海龟 ATR + 市场情绪阶段（SELECTION_ENGINE §4） |
| `tushare_secrets.py` | REF | 1.4 | 2026-08-08 | 23 | — | Tushare Token 统一读取（勿硬编码到源码）。 |
| `tushare_token.txt` | REF | 0.1 | 2026-08-04 | 35 | — |  |
| `tv_hot_lens.py` | REF | 14.0 | 2026-09-05 | 4 | — | TV 热门透镜（audit-only，不写回 score_v3）。 |
| `unified_alpha_model.py` | REF | 26.0 | 2026-08-14 | 7 | — | 统一_alpha模型（周末整合版，2026-08-14） |
| `universe_debias.py` | REF | 12.6 | 2026-08-14 | 1 | — | 终极去偏差 · 全市场基准 + 宇宙内截面去偏探针。 |
| `universe_sync.py` | REF | 2.4 | 2026-08-13 | 4 | — | 股票池与本地行情文件的同步状态。 |
| `update_holdings_realtime.py` | REF | 3.0 | 2026-09-03 | 2 | — | 【已停用 · 2026-09-03】用 westock 真实报价刷新 data/holdings.json 的 last_price。 |
| `us_mapping.py` | REF | 6.0 | 2026-09-11 | 5 | — | A股 ↔ 美股静态映射解析器（Identity / Comps / Theme）。 |
| `us_peer_stats.py` | REF | 10.9 | 2026-09-12 | 4 | — | A股 ↔ 美股锚：收益、RS、走势相关性（只读，不写 score_v3）。 |
| `us_prices.py` | REF | 8.2 | 2026-09-11 | 4 | — | 美股日线拉取与缓存（东财为主，供 A/美股 RS 使用）。 |
| `v3_action_guide.py` | REF | 25.9 | 2026-09-13 | 9 | — | score_v3 → 中短期持股动作/仓位指引（核心池 vs 交易池）。 |
| `v3_factor_filter.py` | REF | 1.4 | 2026-06-13 | 4 | — | V3 factor 过滤层：慢变量否决/限高，而非与 launch 线性叠加。 |
| `v3_factor_slow.py` | REF | 14.0 | 2026-09-03 | 3 | — | V3 慢变量 factor_slow：财务质量/成长/杠杆/现金流，不含短期价量。 |
| `v3_lead_overlay.py` | REF | 9.5 | 2026-09-07 | 12 | — | v3.6 缩量回踩 / 洗盘 / 涨停后；升势放量与主升浪前只打标不加分。外层权在 scoring_config。 |
| `V3_PARAMETER_NOTES.md` | REF | 4.3 | 2026-09-06 | 3 | — |  |
| `v3_regime.py` | REF | 1.8 | 2026-08-08 | 1 | — | V3 reversal regime：截面均值回归友好度 → reversal 权重乘子。 |
| `v3_risk_controls.py` | REF | 5.4 | 2026-08-13 | 4 | — | V3 风控护栏：惯性封顶 + 暴跌冷却（score_v3 后处理层）。 |
| `v3_stage.py` | REF | 12.4 | 2026-09-13 | 7 | — | v3.2 阶段分 + CONT 配额 + v3.3/v3.4 板块动量 5%（v3.4 数学不变）。 |
| `verify_carry_hysteresis.py` | REF | 9.6 | 2026-09-05 | 1 | — | verify_carry_hysteresis.py — 滞回落地的 live / 回测一致性对拍。 |
| `volume_factors.py` | REF | 3.9 | 2026-08-13 | 8 | — | 日频量能节奏因子：缩量回调 + 止跌 + 放量突破（5 日窗口）。 |
| `WATCH_POOL.txt` | REF | 1.6 | 2026-09-14 | 1 | — | 尾盘观察池 · 形态买点候选 (回踩企稳 / 底部放量突破) |
| `wb_fetch_kline.py` | REF | 5.2 | 2026-09-09 | 5 | — | wb_fetch_kline.py —— 为 wb_trend_watch.py 取数的兜底通道（只读，不碰持仓/主链） |
| `wb_holdings_levels.py` | REF | 17.7 | 2026-09-08 | 1 | — | wb_holdings_levels.py —— 持仓 7 只票的技术位梳理（只读分析，不改任何持仓/主链） |
| `wb_probe_scoring_net.py` | REF | 2.5 | 2026-09-14 | 1 | — | 探针：生产打分链 `score_panel_by_date` 是否会发起外网连接？（只读诊断 · 2026-09-14） |
| `wb_v37_longrun_audit.py` | REF | 8.7 | 2026-09-14 | 1 | — | v3.7 vs v3.1 长期样本复审计（WorkBuddy 只读审计 · 2026-09-14） |
| `weekly_long_portfolio_check.py` | REF | 22.7 | 2026-09-05 | 5 | — | 长期组合每周例行检查：权重漂移 / 回撤风险 / 轻量事件 → 最多1–2次调仓建议。 |
| `weekly_report_20260618.txt` | REF | 0.3 | 2026-06-20 | 1 | — |  |
| `weighting_scan.py` | REF | 10.3 | 2026-09-05 | 2 | — | 组合加权扫描：等权是否浪费了 score_v3 的信息？ |
| `wyckoff_spring.py` | REF | 23.4 | 2026-09-10 | 2 | — | 威科夫三指标实验：相对量、箱体宽度、弹簧。 |
| `yangning_camp_rs.py` | REF | 11.2 | 2026-09-13 | 2 | — | 杨宁「阵营资金流 + 位置纪律」透镜 — audit-only 回测检验 |
| `.gitignore` | ZERO | 0.6 | 2026-09-13 | 0 | — | 密钥与令牌 |
| `.hermes-verify-outputs-20260625.py` | ZERO | 0.0 | 2026-06-25 | 0 | — |  |
| `.hermes-verify-outputs-v2-20260625.py` | ZERO | 0.0 | 2026-06-25 | 0 | — |  |
| `.hermes_verify_proposal.py` | ZERO | 0.0 | 2026-07-30 | 0 | — |  |
| `_fix_ledger.py` | ZERO | 0.8 | 2026-08-14 | 0 | — |  |
| `adx_carry_interaction.py` | ZERO | 4.2 | 2026-09-13 | 0 | — | adx_carry_interaction.py — ADX overlay 与换手滞回的交互检验。 |
| `analyze_cpo_sector_score.py` | ZERO | 8.3 | 2026-08-13 | 0 | — | CPO/算力/光模块：近两个月涨幅 Top20 因子画像 + 板块内 fwd3 命中率对比。 |
| `analyze_fund_v3_usage_modes.py` | ZERO | 14.6 | 2026-08-13 | 0 | — | fund_v3 使用方式验证：约束/过滤器 + 中期 horizon，而非短线线性融合。 |
| `audit_limit_upside_metrics.py` | ZERO | 23.9 | 2026-09-06 | 0 | — | 审计: ml_limit_upside 的 Top10 命中率 100% vs AUC 0.648 矛盾 |
| `audit_nextday_limitup_metrics.py` | ZERO | 15.9 | 2026-09-06 | 0 | — | 审计: ml_nextday_limitup（盘前涨停观察池）可交易性复核 |
| `backtest_board_specific_weights.py` | ZERO | 14.3 | 2026-08-08 | 0 | — | 分板块 score_v3 权重轻量级回测对比。 |
| `backtest_dual_account_rules.py` | ZERO | 29.8 | 2026-08-13 | 0 | — | Natural-person dual-account rule backtest (SELECTION_ENGINE v1.3 hold_hard; ma |
| `backtest_sector_tilt.py` | ZERO | 6.3 | 2026-08-15 | 0 | — | KPI7: 板块 beta 倾斜净贡献验证（用真实面板 panel_long.parquet） |
| `backtest_state_adaptive.py` | ZERO | 36.0 | 2026-08-09 | 0 | — | 状态自适应策略回测 |
| `compare_v3_yesterday_today.py` | ZERO | 13.8 | 2026-08-13 | 0 | — | A/B 回测：HEAD（v3_old） vs 工作区（v3_new） vs v3_new + MACD（score_v3_macd）。 |
| `cron_minute_fetch.sh` | ZERO | 1.1 | 2026-09-13 | 0 | — | 工作日收盘后例行（轻量，约 8 分钟）： |
| `debug_fina.py` | ZERO | 1.0 | 2026-08-08 | 0 | — | 调试tushare fina_indicator字段 |
| `debug_fina2.py` | ZERO | 2.4 | 2026-08-08 | 0 | — | 调试income API字段 |
| `deepseek_api_key.example.txt` | ZERO | 0.2 | 2026-09-13 | 0 | — | 默认模型：deepseek-v4-pro（可用环境变量 DEEPSEEK_MODEL 覆盖） |
| `embed_real_regime.py` | ZERO | 3.0 | 2026-08-14 | 0 | — | embed_real_regime.py — ⑤ 用 westock 真实市场画像驱动 regime + 风险预算。 |
| `experiment_log.py` | ZERO | 3.9 | 2026-08-08 | 0 | — | 实验信号标记规范（EXP-008）。 |
| `expert_backtest.py` | ZERO | 11.9 | 2026-06-07 | 0 | — | 专家团队回测验证 |
| `fetch_all_a_universe.py` | ZERO | 5.4 | 2026-08-15 | 0 | — | fetch_all_a_universe.py — 用 akshare 拉全 A 研究宇宙（数据驱动扩大研究宇宙，与可投宇宙187分离）。 |
| `fetch_dongwei_finance.py` | ZERO | 5.1 | 2026-08-08 | 0 | — | 获取东威科技(688700.SH)完整财务数据 |
| `fetch_forecast_express.py` | ZERO | 2.9 | 2026-09-13 | 0 | — | 拉取业绩预告(forecast) + 业绩快报(express) 到 data/。 |
| `fetch_index.py` | ZERO | 1.5 | 2026-08-01 | 0 | — | 拉取大盘指数近10日数据 + 全市场成交额/涨跌家数 (tushare) |
| `fundamental_quality_filter.py` | ZERO | 3.1 | 2026-08-16 | 0 | — | fundamental_quality_filter.py — OQS式质地入选闸门 (实验 #2 产出) |
| `ic_weighting_test.py` | ZERO | 3.9 | 2026-09-13 | 0 | — | 因子 IC 加权 vs 等权组合 的对比。 |
| `intraday_15m_factor_ic.py` | ZERO | 5.4 | 2026-09-13 | 0 | — | 15分钟线日内因子 IC 检验（134 交易日，2026-03~09）。 |
| `intraday_15m_validate.py` | ZERO | 4.8 | 2026-09-13 | 0 | — | tail_ret 等日内因子验证：分月稳定性 + 分层收益（市场中性多空）。 |
| `intraday_factor_ic.py` | ZERO | 6.8 | 2026-09-13 | 0 | — | 日内因子提取 + IC 检验。 |
| `intraday_ml_test.py` | ZERO | 3.9 | 2026-09-13 | 0 | — | tail_ret 等日内因子加入 LightGBM 的增量测试（短窗口 train/test）。 |
| `intraday_perstock_analysis.py` | ZERO | 5.4 | 2026-09-13 | 0 | — | 每只股票的"主力画像"诊断：tail_ret 效果是否因股而异 + 异常检测。 |
| `intraday_shape_composite.py` | ZERO | 5.3 | 2026-09-13 | 0 | — | 日内形态复合因子：合成 + IC + 正交性检验。 |
| `jq_fetch_minute.py` | ZERO | 5.8 | 2026-09-13 | 0 | — | 聚宽 jqdatasdk 拉 1 分钟线 → pool_1min.sqlite（深历史）。 |
| `kronos_backtest.py` | ZERO | 11.6 | 2026-09-06 | 0 | — | Kronos 透镜有效性回填检验（audit-only 结论，不改主链）。 |
| `lambdarank_test.py` | ZERO | 4.1 | 2026-09-13 | 0 | — | LambdaRank（排序学习） vs 回归 的 OOS IC 对比。 |
| `limit_upside_model_plan.md` | ZERO | 6.6 | 2026-08-18 | 0 | — | 涨停潜质模型 · 数据补全 + 进化方案（2026-08-18） |
| `ollama_position_briefing.py` | ZERO | 21.3 | 2026-08-13 | 0 | — | 明日操作简报（LLM 版）：读取规则层持仓建议 + 象限矩阵，调用本机 Ollama 生成执行清单式 Markdown。 |
| `predict_limit_pool_latest.py` | ZERO | 3.7 | 2026-08-22 | 0 | — | 独立预测：用已训好的涨停潜质模型给最新交易日候选打分（预测下一交易日接力）。 |
| `probe_tdx_bars.py` | ZERO | 3.0 | 2026-09-13 | 0 | — | 最小探针：mootdx get_security_bars 是否可取得 1min/日K，以及能翻到多深。 |
| `PROJECT_LAYOUT.md` | ZERO | 3.1 | 2026-09-13 | 0 | — | Project layout: platform-v4 / PRIMARY = score_v3 |
| `refresh_stock_basic.py` | ZERO | 3.1 | 2026-08-23 | 0 | — | 补全 data/stock_basic_L.csv 的中文名。 |
| `run_dsh_web.command` | ZERO | 0.9 | 2026-08-16 | 0 | — | DeepSeek Harness Web UI（本机 http://127.0.0.1:3080） |
| `script_backfill_technicals.py` | ZERO | 5.3 | 2026-08-13 | 0 | — | 批量回填 technicals_YYYYMMDD.csv（优化：OHLC 只读一次）。 |
| `script_ffill_hk_ratio.py` | ZERO | 6.3 | 2026-08-13 | 0 | — | 个股北向持股 (hk_hold) 为季末快照：日频接口在非季末日只返回港股。 |
| `sector_fund_flow.py` | ZERO | 7.4 | 2026-08-08 | 0 | — | 板块资金月度走势分析 v1.1 (8/2) — 断点续跑版 |
| `seed_decision_journal.py` | ZERO | 3.8 | 2026-08-15 | 0 | — | 首批决策日志种子 —— 预建可复盘素材（8/19 post_mortem 用真实行情复盘）。 |
| `select_portfolio_graph_loop.py` | ZERO | 25.0 | 2026-08-13 | 0 | — | Graph Engineering + Loop Engineering 选股引擎 |
| `shap_factor_analysis.py` | ZERO | 16.4 | 2026-08-08 | 0 | — | LightGBM Phase 1：SHAP 因子重要性分析。 |
| `shape_factor_library.py` | ZERO | 5.2 | 2026-09-13 | 0 | — | 被市场认证的形态因子库 + 全量 IC 检验。 |
| `short_horizon_alpha.py` | ZERO | 9.3 | 2026-08-15 | 0 | — | §168 短周期 alpha 实证：买入后 T+1~T+5 大涨的可预测性 |
| `signal_weight_fix.py` | ZERO | 5.1 | 2026-08-14 | 0 | — | signal_weight_fix.py — 基于对 indicator_backtest.json 的诚实重读，重算 regime 权重。 |
| `SYSTEM_OPTIMIZATION_2026-09-05.md` | ZERO | 25.8 | 2026-09-05 | 0 | — | 选股系统优化扫描报告 |
| `tail_buy_gate_split.py` | ZERO | 5.0 | 2026-09-14 | 0 | — | 尾盘法 · 闸门空仓日 vs 放行日 拆分分析。 |
| `tail_ret_hold_predict.py` | ZERO | 4.0 | 2026-09-13 | 0 | — | tail_ret 明日持仓预测：用最新交易日的尾盘 30 分钟信号预测下一交易日。 |
| `test_a_stock_ml_lens.py` | ZERO | 6.1 | 2026-09-12 | 0 | — | a_stock 阶段透镜：持仓要有中文名；结构核对不写 score_v3。 |
| `test_candidate_score_table.py` | ZERO | 2.8 | 2026-09-11 | 0 | — | 候选复盘表：基本列 + overlay 不写 score_v3。 |
| `test_kronos_journal.py` | ZERO | 3.4 | 2026-09-11 | 0 | — | Kronos 账本：发出可证伪，到期结算。不写 score_v3。 |
| `tools_fetch_index_lens.py` | ZERO | 2.1 | 2026-09-13 | 0 | — | 把 westock data_kline 的指数日线原始结果落盘为 data/index_lens/*.csv |
| `top20_highlight_rules.py` | ZERO | 15.1 | 2026-07-21 | 0 | — | V3 Top20 高亮规则引擎 |
| `ts_lbtk_data.py` | ZERO | 2.3 | 2026-08-08 | 0 | — | 罗博特科 深度分析数据拉取 (8/2) |
| `V2_PARAMETER_NOTES.md` | ZERO | 1.7 | 2026-09-13 | 0 | — | v2 参数定稿说明 |
| `validate_regime_tech.py` | ZERO | 13.6 | 2026-08-13 | 0 | — | 环境切换指标组 · 验证（v1.2） |
| `validate_regime_tech_stability.py` | ZERO | 23.0 | 2026-08-13 | 0 | — | 稳定性反复验证（v1.3 影子盘） |
| `verify_phase1.py` | ZERO | 6.9 | 2026-07-26 | 0 | — | Phase 1 综合验证：全流水线 ①→②→②.5→⑤（结构）跑通验证。 |
| `wb_holdings_update_20260914.py` | ZERO | 8.0 | 2026-09-14 | 0 | — | 2026-09-14 Kaka 回写持仓 —— 重建 data/holdings.json 与 data/dual_account_holdings.jso |
| `wb_patch_prices_20260914.py` | ZERO | 6.0 | 2026-09-14 | 0 | — | wb_patch_prices_20260914.py —— 把 2026-09-14 收盘价写回全部账本文件。 |
| `weights_lookahead_fix.py` | ZERO | 11.1 | 2026-09-05 | 0 | — | score_v2 权重前视 —— 根治验证（2026-09-05）。 |
| `weights_lookahead_scan.py` | ZERO | 10.5 | 2026-09-13 | 0 | — | score_v2 权重前视偏差 —— 量级扫描（2026-09-05）。 |
| `光模块产业链拓扑图.html` | ZERO | 33.5 | 2026-06-19 | 0 | — |  |
| `系统架构分析_完整版.md` | ZERO | 33.9 | 2026-06-20 | 0 | — | 自适应因子搜索 — 股票评分系统完整架构分析 |

## 三 外部调度面点名（索引生成时的快照）

| 脚本 | 调度面 |
|---|---|
| `fund_report.py` | Hermes: 主力资金追踪[off] |
| `main_fund_tracker.py` | Hermes: 主力资金追踪[off] |
| `scoring.py` | Hermes: stock-v2-daily-optimizer[off] |
| `scoring_config.py` | Hermes: stock-v2-daily-optimizer[off] |

## 四 `ZERO` 观察清单（**不是删除候选**）

### .py（62 个，合计 500 KB）

- `.hermes-verify-outputs-20260625.py` — 2026-06-25 — (无摘要)
- `.hermes-verify-outputs-v2-20260625.py` — 2026-06-25 — (无摘要)
- `.hermes_verify_proposal.py` — 2026-07-30 — (无摘要)
- `_fix_ledger.py` — 2026-08-14 — (无摘要)
- `adx_carry_interaction.py` — 2026-09-13 — adx_carry_interaction.py — ADX overlay 与换手滞回的交互检验。
- `analyze_cpo_sector_score.py` — 2026-08-13 — CPO/算力/光模块：近两个月涨幅 Top20 因子画像 + 板块内 fwd3 命中率对比。
- `analyze_fund_v3_usage_modes.py` — 2026-08-13 — fund_v3 使用方式验证：约束/过滤器 + 中期 horizon，而非短线线性融合。
- `audit_limit_upside_metrics.py` — 2026-09-06 — 审计: ml_limit_upside 的 Top10 命中率 100% vs AUC 0.648 矛盾
- `audit_nextday_limitup_metrics.py` — 2026-09-06 — 审计: ml_nextday_limitup（盘前涨停观察池）可交易性复核
- `backtest_board_specific_weights.py` — 2026-08-08 — 分板块 score_v3 权重轻量级回测对比。
- `backtest_dual_account_rules.py` — 2026-08-13 — Natural-person dual-account rule backtest (SELECTION_ENGINE v1.3 hold_hard; ma
- `backtest_sector_tilt.py` — 2026-08-15 — KPI7: 板块 beta 倾斜净贡献验证（用真实面板 panel_long.parquet）
- `backtest_state_adaptive.py` — 2026-08-09 — 状态自适应策略回测
- `compare_v3_yesterday_today.py` — 2026-08-13 — A/B 回测：HEAD（v3_old） vs 工作区（v3_new） vs v3_new + MACD（score_v3_macd）。
- `debug_fina.py` — 2026-08-08 — 调试tushare fina_indicator字段
- `debug_fina2.py` — 2026-08-08 — 调试income API字段
- `embed_real_regime.py` — 2026-08-14 — embed_real_regime.py — ⑤ 用 westock 真实市场画像驱动 regime + 风险预算。
- `experiment_log.py` — 2026-08-08 — 实验信号标记规范（EXP-008）。
- `expert_backtest.py` — 2026-06-07 — 专家团队回测验证
- `fetch_all_a_universe.py` — 2026-08-15 — fetch_all_a_universe.py — 用 akshare 拉全 A 研究宇宙（数据驱动扩大研究宇宙，与可投宇宙187分离）。
- `fetch_dongwei_finance.py` — 2026-08-08 — 获取东威科技(688700.SH)完整财务数据
- `fetch_forecast_express.py` — 2026-09-13 — 拉取业绩预告(forecast) + 业绩快报(express) 到 data/。
- `fetch_index.py` — 2026-08-01 — 拉取大盘指数近10日数据 + 全市场成交额/涨跌家数 (tushare)
- `fundamental_quality_filter.py` — 2026-08-16 — fundamental_quality_filter.py — OQS式质地入选闸门 (实验 #2 产出)
- `ic_weighting_test.py` — 2026-09-13 — 因子 IC 加权 vs 等权组合 的对比。
- `intraday_15m_factor_ic.py` — 2026-09-13 — 15分钟线日内因子 IC 检验（134 交易日，2026-03~09）。
- `intraday_15m_validate.py` — 2026-09-13 — tail_ret 等日内因子验证：分月稳定性 + 分层收益（市场中性多空）。
- `intraday_factor_ic.py` — 2026-09-13 — 日内因子提取 + IC 检验。
- `intraday_ml_test.py` — 2026-09-13 — tail_ret 等日内因子加入 LightGBM 的增量测试（短窗口 train/test）。
- `intraday_perstock_analysis.py` — 2026-09-13 — 每只股票的"主力画像"诊断：tail_ret 效果是否因股而异 + 异常检测。
- `intraday_shape_composite.py` — 2026-09-13 — 日内形态复合因子：合成 + IC + 正交性检验。
- `jq_fetch_minute.py` — 2026-09-13 — 聚宽 jqdatasdk 拉 1 分钟线 → pool_1min.sqlite（深历史）。
- `kronos_backtest.py` — 2026-09-06 — Kronos 透镜有效性回填检验（audit-only 结论，不改主链）。
- `lambdarank_test.py` — 2026-09-13 — LambdaRank（排序学习） vs 回归 的 OOS IC 对比。
- `ollama_position_briefing.py` — 2026-08-13 — 明日操作简报（LLM 版）：读取规则层持仓建议 + 象限矩阵，调用本机 Ollama 生成执行清单式 Markdown。
- `predict_limit_pool_latest.py` — 2026-08-22 — 独立预测：用已训好的涨停潜质模型给最新交易日候选打分（预测下一交易日接力）。
- `probe_tdx_bars.py` — 2026-09-13 — 最小探针：mootdx get_security_bars 是否可取得 1min/日K，以及能翻到多深。
- `refresh_stock_basic.py` — 2026-08-23 — 补全 data/stock_basic_L.csv 的中文名。
- `script_backfill_technicals.py` — 2026-08-13 — 批量回填 technicals_YYYYMMDD.csv（优化：OHLC 只读一次）。
- `script_ffill_hk_ratio.py` — 2026-08-13 — 个股北向持股 (hk_hold) 为季末快照：日频接口在非季末日只返回港股。
- `sector_fund_flow.py` — 2026-08-08 — 板块资金月度走势分析 v1.1 (8/2) — 断点续跑版
- `seed_decision_journal.py` — 2026-08-15 — 首批决策日志种子 —— 预建可复盘素材（8/19 post_mortem 用真实行情复盘）。
- `select_portfolio_graph_loop.py` — 2026-08-13 — Graph Engineering + Loop Engineering 选股引擎
- `shap_factor_analysis.py` — 2026-08-08 — LightGBM Phase 1：SHAP 因子重要性分析。
- `shape_factor_library.py` — 2026-09-13 — 被市场认证的形态因子库 + 全量 IC 检验。
- `short_horizon_alpha.py` — 2026-08-15 — §168 短周期 alpha 实证：买入后 T+1~T+5 大涨的可预测性
- `signal_weight_fix.py` — 2026-08-14 — signal_weight_fix.py — 基于对 indicator_backtest.json 的诚实重读，重算 regime 权重。
- `tail_buy_gate_split.py` — 2026-09-14 — 尾盘法 · 闸门空仓日 vs 放行日 拆分分析。
- `tail_ret_hold_predict.py` — 2026-09-13 — tail_ret 明日持仓预测：用最新交易日的尾盘 30 分钟信号预测下一交易日。
- `test_a_stock_ml_lens.py` — 2026-09-12 — a_stock 阶段透镜：持仓要有中文名；结构核对不写 score_v3。
- `test_candidate_score_table.py` — 2026-09-11 — 候选复盘表：基本列 + overlay 不写 score_v3。
- `test_kronos_journal.py` — 2026-09-11 — Kronos 账本：发出可证伪，到期结算。不写 score_v3。
- `tools_fetch_index_lens.py` — 2026-09-13 — 把 westock data_kline 的指数日线原始结果落盘为 data/index_lens/*.csv
- `top20_highlight_rules.py` — 2026-07-21 — V3 Top20 高亮规则引擎
- `ts_lbtk_data.py` — 2026-08-08 — 罗博特科 深度分析数据拉取 (8/2)
- `validate_regime_tech.py` — 2026-08-13 — 环境切换指标组 · 验证（v1.2）
- `validate_regime_tech_stability.py` — 2026-08-13 — 稳定性反复验证（v1.3 影子盘）
- `verify_phase1.py` — 2026-07-26 — Phase 1 综合验证：全流水线 ①→②→②.5→⑤（结构）跑通验证。
- `wb_holdings_update_20260914.py` — 2026-09-14 — 2026-09-14 Kaka 回写持仓 —— 重建 data/holdings.json 与 data/dual_account_holdings.jso
- `wb_patch_prices_20260914.py` — 2026-09-14 — wb_patch_prices_20260914.py —— 把 2026-09-14 收盘价写回全部账本文件。
- `weights_lookahead_fix.py` — 2026-09-05 — score_v2 权重前视 —— 根治验证（2026-09-05）。
- `weights_lookahead_scan.py` — 2026-09-13 — score_v2 权重前视偏差 —— 量级扫描（2026-09-05）。

### .md（5 个，合计 71 KB）

- `limit_upside_model_plan.md` — 2026-08-18 — 涨停潜质模型 · 数据补全 + 进化方案（2026-08-18）
- `PROJECT_LAYOUT.md` — 2026-09-13 — Project layout: platform-v4 / PRIMARY = score_v3
- `SYSTEM_OPTIMIZATION_2026-09-05.md` — 2026-09-05 — 选股系统优化扫描报告
- `V2_PARAMETER_NOTES.md` — 2026-09-13 — v2 参数定稿说明
- `系统架构分析_完整版.md` — 2026-06-20 — 自适应因子搜索 — 股票评分系统完整架构分析

### (none)（1 个，合计 1 KB）

- `.gitignore` — 2026-09-13 — 密钥与令牌

### .sh（1 个，合计 1 KB）

- `cron_minute_fetch.sh` — 2026-09-13 — 工作日收盘后例行（轻量，约 8 分钟）：

### .txt（1 个，合计 0 KB）

- `deepseek_api_key.example.txt` — 2026-09-13 — 默认模型：deepseek-v4-pro（可用环境变量 DEEPSEEK_MODEL 覆盖）

### .command（1 个，合计 1 KB）

- `run_dsh_web.command` — 2026-08-16 — DeepSeek Harness Web UI（本机 http://127.0.0.1:3080）

### .html（1 个，合计 34 KB）

- `光模块产业链拓扑图.html` — 2026-06-19 — (无摘要)


## 五 相邻代码树（跨树依赖核查）

本机还有 3 棵与本目录**并列**的代码树，由 launchd / Hermes 驱动。索引的 `ZERO` 判断是否可信，取决于它们**是否反向依赖**本目录：

| 相邻树 | 路径 | 引用本目录？ | 核查依据 |
|---|---|---|---|
| Obsidian 自动化 | `/Users/kaka/Obsidian/CursorMemory/_automation` | ✅ 无引用 | 人工 grep 全文（含 .sh/.py/.plist），0 命中 |
| 涨停扫描（Harness） | `/Users/kaka/Documents/Harness/limitup_analysis` | ✅ 无引用 | 人工 grep 全文，0 命中（独立树：自带 data/ logs/ outputs/） |
| Hermes agent | `/Users/kaka/.hermes` | ⚠️ 有引用（非代码依赖） | `cron/jobs.json` 的 job 命令 `cd "…/adaptive_factor_search" && python3 xxx.py` 点名代码根脚本 —— 属**调度面**（见 §三）；`hermes-agent/` 为框架本体，树过大未逐文件扫 |

> 上表为 **2026-09-14 人工核查的静态记录**（默认路径不动态复扫，因 `~/.hermes` 树过大、全扫 >5 min）。要复现：加 `--neighbors`。

**结论**：3 棵树中**无代码级反依赖** ⇒ 本索引的 `ZERO` 判断不受跨树 import 影响；唯一跨树耦合是 Hermes 的 **job 命令**（调度面，已并入 §三）。

## 六 维护

```bash
# 刷新索引（新增/删除顶层文件后请重跑）
python3 ~/WorkBuddy/2026-08-08-11-29-31/wb_build_file_index.py
# 只检查漂移，不写文件
python3 ~/WorkBuddy/2026-08-08-11-29-31/wb_build_file_index.py --check
```

> 索引只覆盖**代码根顶层**。子目录脚本（`feedback/`、`research/`、`limitup_continuation/` 等）见 `PROJECT_LAYOUT.md`，本索引不重复。

