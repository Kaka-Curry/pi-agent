# CTRL-SCORE-V4-DAYCHAIN-ACCEPT-20261102

- 主控：北极星系统 / Grok Bot
- 时：2026-11-02 Asia/Shanghai
- 结论：**ACCEPT（实日切主）**

## 前置
- 数据面：`DATA-PANEL-TRADECAL-20261102.md` → panel_max=**20261102**

## 核验（`signal_demo.py` 本机实跑）
- 最新交易日：**2026-11-02** · 池 196
- `promote_v4_to_primary: CUTOVER ok` · coverage=100% · valuation_ok=True
- PRIMARY 列名仍 `score_v3` ← `score_v4`；`score_v3_legacy` 保留；`score_pipeline_version=v4.0`
- 全表 `score_v3 ≡ score_v4`（196/196）

## Top7（soft risk-off）
燕麦科技 / 恒烁股份 / 方邦股份 / 禾元生物-U / 日联科技 / 广立微 / 东微半导

## 边界
未下单、未改持仓、未改外层四通道权重。

署名：主控验收｜ACCEPT
