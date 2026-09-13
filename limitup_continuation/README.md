# 板后雷达（Banhou Radar）

**中文名**：板后雷达 · **外挂审计轨**（不进 score_v3 / 双账户主链）

详见 [SYSTEM.md](SYSTEM.md)。

日更：`python -m limitup_continuation.banhou_radar_daily`

嗅探扩覆盖：`python -m limitup_continuation.market_daily`（全 A 日线缓存；失败回退因子池）

晋升门：`python -m limitup_continuation.propose_selection`（未 `eligible_for_human_review` 则拒绝；永不写 SELECTION_ENGINE）

与 `feedback/limitup_t1_lens.py` 不同：lens 研究「涨停前夜」；本包研究「昨涨停次日延续 + 明日嗅探 + 主力行为学」。

## 目录

```
limitup_continuation/
  config.py          # 口径、权重、科技主线关键词
  data_loader.py     # 事件/OHLCV（Tushare 缓存或 mock）
  market_daily.py    # 全A日线缓存（嗅探扩覆盖）
  evolve_rules.py    # journal 命中 → 按 kind 收紧展示
  propose_selection.py  # 晋升门硬闸（不写 SELECTION_ENGINE）
  banhou_radar_daily.py  # 日更 CLI
  factor_engine.py   # 价格/量能/封板/情绪/风险因子
  label_engine.py    # 3 类标签 + fillable
  scorer.py          # 100 分评分 + 情绪体制动态权重
  analyzer.py        # 分层/分组统计 + 箱线图
  backtest.py        # 事件驱动回测
  report.py          # CSV/JSON/Markdown
  main.py            # CLI
  output/            # 报表
  plots/             # 图
  mock/              # 无缓存时自动生成
```

## 快速跑

```bash
cd adaptive_factor_search
# 沪深300超额 + 科技子集回测 + 重标定权重
python -m limitup_continuation.main --benchmark csi300 --tech-only --recalibrate --score-pass 60

# 盘前 TopN 预警（默认科技过线）
python -m limitup_continuation.alert_premarket --asof 2026-07-29 --top 10
```

产出：
- `output/tech_weights.json` — 科技权重
- `output/premarket_alert_latest.csv|.md` — 盘前名单
- `output/event_panel.csv` — 含 `bm_ret_1d` / `ret_excess_1d` / `y_excess_1d`

依赖已有缓存：
- `output/guardian/limitup_t1_events.csv`
- `output/guardian/limitup_t1_ohlcv_cache.csv`
- `data/index_000300_daily_full.csv`（沪深300，缺 open 时用收盘同比）

## 评分（默认权重）

| 项 | 权重 | 要点 |
|----|------|------|
| 趋势 | 0.25 | MA多头、平台突破、乖离适中 |
| 量能 | 0.20 | 量比/放量/换手区间 |
| 涨停质量 | 0.25 | 早封、少开板、封成比 |
| 情绪 | 0.20 | 行业涨停数、高度、科技主线 |
| 风险扣分 | 0.10 | 高位/高连板/异常换手 |

科技主线额外 `+tech_boost`（默认 8 分）。过线默认 `score_pass=65`。

## 标签

1. `y_limit_next` — 次日是否再涨停
2. `y_excess_1d` — 次日是否跑赢同日样本等权
3. `y_maxret_hit` — 未来 H 日最大浮盈是否 ≥ 阈值

开盘即涨停 → `fillable=0`（不回测买入）。

## 生产接入

盘前：加载昨日涨停名单 → `compute_event_factors` → `apply_scores` → 过滤 `pass_filter & is_tech` 排序输出。
勿把标签列写入实盘特征。
