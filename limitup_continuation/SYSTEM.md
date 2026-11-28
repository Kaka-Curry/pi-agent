# 板后雷达（Banhou Radar）

**中文名**：板后雷达  
**代码名**：`limitup_continuation` / CLI `banhou_radar_daily`  
**定位**：**外挂审计轨**，不进 `score_v3` / 双账户主链，不自动下单。

## 做什么

1. **昨涨停 → 次日延续**：给昨日涨停股打分，盘前 TopN（偏科技主线）。
2. **明日涨停嗅探**：优先全 A 日线缓存（`market_daily`）；缓存不足回退因子池。
3. **主力行为学标签**：区分诱多出货 / 对倒放量 / 假突破 / 情绪高潮 vs 良性主升。
4. **日更日志**：预测 → 次日结算命中 → 累计弱点，供复盘改善（不改主引擎）。
5. **自我进化（审计环）**：`settlements` → `evolve_rules`（**按 kind 收紧展示**）→ `audit_rules.json`；原始预测仍全量记账。

## 每日复盘

写入 `daily_recap` 附录段：`{{banhou_radar_section}}`  

生产日流程 `run_v2_signal_daily.command`：
1. `[3f3]` `feedback/limitup_t1_lens.py --refresh-events` — 刷新涨停事件/T-1 技术面板  
2. `[3f4]` `python -m limitup_continuation.banhou_radar_daily` — 板后雷达日更  

成功后设置 `BANHOU_ALREADY_RUN=1`，供 `pipeline_dual_account_v13` 去重。  
`daily_core` 复盘仍会 best-effort 再调（失败则回退已有 `banhou_radar_latest.md`）。

## 自我进化环（audit-only）

```
predictions → 次日 settle → weaknesses.md
                ↓
         evolve_rules.py   （按 kind 收紧展示，不写主链）
                ↓
         audit_rules.json  （抬阈值 / 剔收割 / 暂停嗅探展示）
                ↓
     次日 Top 展示过滤（journal 仍记全量）
                ↓
     晋升门 eligible_for_human_review
                ↓
     propose_selection CLI 硬闸 → 仅人工可提案主链
```

## 命令

```bash
cd adaptive_factor_search
# 一句话全量（复盘+enrichment+持仓建议+双账户+板后雷达进化+Hermes简报）
python run_daily_all.py
# 只要板后雷达
python -m limitup_continuation.banhou_radar_daily
python -m limitup_continuation.market_daily --asof YYYY-MM-DD   # 补全A日线（嗅探扩覆盖）
python -m limitup_continuation.evolve_rules
python -m limitup_continuation.propose_selection               # 晋升门硬闸；--draft 仅写提案草稿
python -m limitup_continuation.propose_selection --kind prelimit --draft
python -m limitup_continuation.alert_premarket --asof YYYY-MM-DD
python -m limitup_continuation.main --benchmark csi300 --tech-only --recalibrate
```

## 产出

| 文件 | 含义 |
|------|------|
| `output/banhou_radar_latest.md` | 当日复盘段 |
| `output/journal/predictions_YYYYMMDD.csv` | 当日预测 |
| `output/journal/settlements.csv` | 历史结算 |
| `output/journal/weaknesses.md` | 滚动弱点 |
| `output/audit_rules.json` | 自进化审计过滤规则 |
| `output/journal/evolve_log.md` | 规则变更日志 |
| `output/prelimit_coverage.json` | 嗅探覆盖（market_daily / factor_pool） |
| `output/human_review_proposal.md` | 晋升门打开后的人工提案草稿（仍不进主链） |
| `output/premarket_alert_latest.*` | 盘前科技 TopN |

## 硬约束

- **audit-only**：禁止直接改 `SELECTION_ENGINE` / `score_v3`
- 命中率低是常态；目的是量化证伪与学习主力收割路径
- 进化只收紧外挂展示；晋升门未开不得进主链
- 提案入口只有 `propose_selection`：须 `eligible_for_human_review`，且仍不自动写引擎
