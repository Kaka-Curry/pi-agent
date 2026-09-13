# A股 ↔ 美股映射系统（v0.2）

## 定位

- **静态三层**：Identity / Comps / Theme → `data/us_ashare_mapping.json` + `us_mapping.py`
- **美股日线**：`us_prices.py`（东财 search+kline → `data/us_daily_cache.csv`）
- **事件层（已有）**：`data/event_mapping.json` + `event_overlay.py`
- **透镜**：`feedback/us_peer_lens.py` → `output/us_peer_lens.{json,md}`
- **纪律**：audit-only，**不写回** `score_v3`

## 相对强弱

`RS_Nd = A_Nd收益 - 主美股锚_Nd收益`（默认 5d / 20d 交易日）

## 日流程挂载

- 全链：`run_v2_signal_daily.command` → `[3d2] us_peer_lens.py --refresh-us`（可用 `SKIP_US_PEER_LENS=1` / `US_PEER_REFRESH=0`）
- 周更：`refresh_audit_lenses.sh` 默认启用 `us_peer`

## 用法

```bash
cd "/Users/kaka/stock 0518/adaptive_factor_search"
.venv/bin/python us_prices.py --from-mapping
.venv/bin/python us_mapping.py 300308.SZ
.venv/bin/python feedback/us_peer_lens.py --refresh-us
```

## 个股详情 / Action Plan

- 公共统计：`us_peer_stats.py`（RS + corr20/corr60 + β）
- 看板：`web/stock_detail_ui.py` →「美股映射」页签（归一化走势对比）
- 计划：`generate_position_action_plan.py` 持仓逐只小节写入映射与相关性
