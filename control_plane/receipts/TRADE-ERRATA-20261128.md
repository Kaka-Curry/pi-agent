# 回执：2026-11-28 杰普特误录卖出作废

- 时间：2026-11-28
- 执行：codex（主控）
- 授权：kaka 指令「误录作废」，并要求账本补标注
- 结论：已作废，且**未改动 `trades.jsonl` 任何一个字节**

## 事实

`/Users/kaka/stock-selector/output/trades.jsonl` 中 688025.SH 杰普特当日有两行：

| 时间 | 动作 | 股数 | 价格 | 已实现盈亏 |
|---|---|---|---|---|
| 2026-11-28 07:52:34 | sell | 200 | 292.0 | +11,400 |
| 2026-11-28 09:05:23 | buy | 200 | 235.0 | — |

两行都在开盘前录入，均非真实成交，互为一对：台账上把持仓 200 → 0 → 200，
净持仓不变，但卖出行凭空造出 +11,400 已实现盈亏。真实持仓来自 2026-11-19
买入 200 股 @235.0，与 `portfolio.json`、`data/dual_account_holdings.json` 一致。

## 处置

1. 新增勘误 `stock-selector/output/trade_errata_20261128_杰普特误录.json`
   （schema `TRADE_ERRATA/v1`），按精确 `ts_window` 成对排除上述两行。
   - 必须成对：只剔卖出 → 净持仓 400 股（虚增）；只剔买回 → 0 股（持仓丢失）。
2. `adaptive_factor_search/data/realized_pnl_input.json` 移除被
   `sync_realized_sells()` 同步进来的假事件 `20261128_688025`，
   先备份到 `stock-selector/output/backups/20261128/realized_pnl_input.json.bak`，
   并在 `_misentry_errata` 留全量副本（沿用 2026-09-29 先例）。

## 验证

- `trades.jsonl` sha256 前后一致：`30c90cdc2922d960…`（687 行，零改动）
- 勘误命中：2 行；`trade_log()` 已不再返回 07:52 卖出
- 全量净持仓复算：688025.SH = **200 股**，与账本一致
- `realized_pnl_input.json` events：216 → 215，假事件已不存在
- 全局检索 `20261128_688025`：无残留引用

## 残余

- `src/decision_packet.py::_ledger_dating`、`src/decision_result.py` 的成交回溯
  仍直读原始台账、不消费勘误。对本例无实质影响（一对在回溯中相互抵消），
  但属于既有缺口；是否统一接入 `is_erratum()` 需按 C/D 类审批另开任务。
- `memory/episodic.jsonl` 保留该事件原文，未回溯改写（与既有勘误先例一致）。
- `data/realized_pnl.json` 为 2026-09-29 的旧派生件（68 事件），本就未包含本例，未重跑。
