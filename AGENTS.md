# Agent 规则（Cursor / DeepSeek Harness 共用）

本目录是 A 股生产主链 `adaptive_factor_search`。PRIMARY = **score_v3**（管线 **v3.7**，2026-09-06）。
日链权威顺序：`daily_core.py` 文件头（A 打分 / B 复盘 / C 决策壳）。不要再平行发明第四条。

## 角色

席位以 `SYSTEM_ROLE_CONTRACT.md`（2026-10-02）为准。

- 本文件的默认读者是 DSH / 工程修补会话：做审计和运维修补，不给买卖指令。
- 对 kaka 讲持仓的会话是小7（组合研究员），建议可以给，下单不代做。
- 不要把本会话签成 Hermes，也不要写成「Hermes（小7）」。

## 禁止

- 再改打分数学（已拆散到 `scoring_v3.py`/`scoring_v2weights.py`/`scoring_v2build.py`/`scoring_v1.py`/`scoring_cpo.py`；`scoring.py` 只是 shim）、`scoring_config.py` 四通道权重、因子公式、`SELECTION_ENGINE.md` 闸门、universe 权重（v3.7 已落地 0.45/0.15/0.40/0；再动须确认并升到 v3.8）
- 把 ML Top、板后嗅探、口头加权写回主分
- 未经 `feedback/hermes_apply_proposal.py` 闸门改 `score_v2_weights.json` / `active_experiment_arm.json`（写回只许 reco_memory 日更或本闸；复盘先读 `output/analyst_ledger_scoreboard.md`）
- 在建议里写「减半」；卖出股数必须先过 `lot_guard.py`
- 打印 API key、完整持仓金额

## 允许

- 读 `output/`、`data/`、`prompts/`、`feedback/`、`SYSTEMS.md`
- 写 `output/dsh_*.md` / `output/dsh_*.json`
- 在批准下修补运维脚本（paper_ab 接线、日期对齐、持仓 JSON 同步）
- 跑只读或 append 类命令（如 `python feedback/paper_ab_engine.py --append-day`）

## 持仓事实源

北极星认 `data/dual_account_holdings.json`。名单只经 stock-selector `agent/workbuddy_sync.py` 的 `pull` / `push` 改（`push` 大量删除默认拒绝）。`data/holdings.json` 只刷价格，不当名单。禁止手改 dual 的股数、成本、账户。角色与交接以 `SYSTEM_ROLE_CONTRACT.md` 为准。

## 数据口径

读/写行情数据前先看 `DATA_CONVENTIONS.md`。核心：规范单位 = 股/元 + 不复权；`input_data.csv` 仍是 手/千元，`bars_daily`/`bars_1min` 是 股/元，跨表先统一单位再比。

## 测试纪律

改打分数学 / 迁移 `pkg/` / 拆大文件前，先跑 `/Users/kaka/miniconda3/bin/python3 -m pytest -q`（239 个测试，约 4 秒）。全绿再动。测试读归档快照（如 `monday_e_overrides_20260907.json`），不要读实时 `monday_e_overrides.json`，否则断言会随周更新过期。

## scoring 模块结构（2026-09-13 拆分后）

`scoring.py` 是 18 行薄 shim，实现分散在：`scoring_common.py`（常量/状态/纯函数）→ `scoring_v2weights.py` → `scoring_v3.py` → `scoring_v2build.py` → `scoring_v1.py` → `scoring_panel.py` → `scoring_cpo.py` → `scoring_validate.py` + `scoring_live.py`。改数学前先定位在哪个模块，并跑黄金测试 `test_scoring_golden.py` 验证哈希不变。

## 数字纪律

结论必须引用实际读到的文件；未知标「数据未覆盖」。不要编造日期或收益。

## 三方调度

- 契约：`prompts/triad_contract.md`。看板：`output/triad_board.md`（由 `triad_dispatch.py` 写）。
- 小7 = 调度/闸门；DSH = 审计与 ML 实验（写 `output/dsh_*.md`）；WorkBuddy = 盘中事件巡检（不改主链）。
- 实盘月收益 20% 是拉伸目标，不是本周晋升条件。ML 写回主分须 WF IC≥0.04 且 paper 臂连续跑赢 baseline。
