> **Pipeline**：`SCORE_PIPELINE_VERSION = v3.7`（2026-09-06）。外层 0.45/0.15/0.40/0；上涨前 +0.16；形态席占发出末席。
>
> live PRIMARY = 数学 score_v3 → MACD 混合 → 阶段/CONT → 门控反弹 → 板块 5% → 配额。paper `baseline` 与 signal_demo 对齐。
>
> **权威配置**：以 `scoring_config.py` 为准。本文若与代码冲突，以代码为准。

# v3 参数说明（生产主分 · v3.7）

## 定位

- **生产主分**（`PRIMARY_SCORE_COL = score_v3`）面向 **5～10 日** 截面排序（`V3_TARGET_HORIZON`）；日常 Top 走 `signal_demo.py`。
- **研究最优持有** `V3_HOLD_HORIZON = T+4`（SYSTEM_OPTIMIZATION 2026-09-05）。实盘仍走 EXECUTION_E 周一换（约 T+5），**不**把研究持有静默改成交易时钟。
- **执行合同** `V3_EXECUTION_CONTRACT = friday_close_to_monday_1430`。9/7 买卖只认 `output/monday_e_plan.json`。**EXECUTION_ABC** 从 2026-09-14 live：C 复利 / A 弹性周换 / B 形态，不写回 score_v3。
- **不是** ≥3 个月长期持仓引擎；长期池见 `data/long_portfolio_targets.json`。
- **次日对照分** `score_v3_1d` 供 paper AB `experiment_v3_1d`。
- **v2**（`score_v2`）保留供 walk-forward / 历史对照。

## 公式（v3.7 数学分）

```
score_v3_launch   = breakout（0.55×factor + 0.30×短动量 + 0.15×vol_ratio）
score_v3_reversal = 低位反转（生产权重 0.10，接洗盘）
score_v3_rhythm   = volume_rhythm_component_score
score_v3_math =
  0.45 × score_v3_launch
+ 0.15 × score_v3_reversal
+ 0.40 × score_v3_rhythm
+ 0.00 × score_v2_factor
→ 因子弱尾过滤
→ 风控管线（惯性/暴跌 cap）
```

v3.1 对照权重 0.30/0.15/0.40/0.15 仍在 `V3_1_*`。

### Live overlays（仍写入 `score_v3`）

```
score_v3_macd = 0.75 × score_v3_math + 0.25 × pct_rank(MACD_Trend)
→ 阶段 CONT 袖套 + 配额
→ rebound_priority_boost（BULL 日跳过）
→ 0.95 × 分 + 0.05 × cs rank(sector_ret_20d)
```

然后：缩量回踩 +0.16 / 洗盘 +0.10 / 形态席占发出末席 / 当日涨停 −0.12 / 涨停次日 −0.10（拆 rebound 与 carry）→ carry δ=0.03 → `soft_risk_off` → TopN（DEFCON3=7）。

`v3_accel_setup`（升势放量）只打标，**不加 adj、不写回 score_v3**。买单见 `output/accel_setup_buys.md`。那是浪中（20 日已涨 >8%）。

`v3_prewave_setup`（主升浪前 v2）只打标，**不加 adj、不写回 score_v3**。买单见 `output/prewave_setup_buys.md`。活旗：20 日 <8% + 60 日回撤≥15% + 近 3 日大单净流入。第三门 `v3_prewave_hard` = v2 + 大单连入≥3（板块门熊年是负的，不用）。过第三门当周可晋 C（C 手数 / C 卖因 / 最多 3；不挤已有 C）。v1 缩量安静已证伪，对照列 `v3_prewave_quiet`。不改周一三只。

## 配置位置（生产默认 · v3.4）

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `SCORE_PIPELINE_VERSION` | **v3.7** | launch/reversal 再抬；factor 仍 0 |
| `V3_W_LAUNCH` | **0.45** | 起爆/突破 |
| `V3_W_REVERSAL` | **0.15** | 洗盘/低位 |
| `V3_W_VOLUME_RHYTHM` | **0.40** | 量价节奏 |
| `V3_W_FACTOR` | **0.00** | 已并入 launch，外层不再双计 |
| `V3_HOLD_HORIZON` | **T+4** | 研究最优持有；不覆盖 EXECUTION_E |
| `V3_EXECUTION_CONTRACT` | friday_close_to_monday_1430 | 周五收盘 → 下周一 14:30 |
| `V3_CTA_BLEND_ENABLED` | False | CTA 不并入生产 v3 |
| `V3_BOARD_SPECIFIC_WEIGHTS_ENABLED` | False | EXP-007 未晋升 |
| `FUND_V3_SHORT_FILTER_ENABLED` | **False** | 短滤关闭 |
| `SOFT_RISK_OFF_ENABLED` | True | 危机/弱广度软风控 |
| `SOFT_RISK_OFF_TOP_N_DEFCON3` | **7** | DEFCON3 缩 Top |

实现：`scoring.py` → `apply_score_v3_columns` / `apply_live_primary_overlays`；选股：`live_primary_picks.py` + `soft_risk_off.py`；周一买卖：`monday_e_plan.py`。

## 晋升闸（v3.8 才谈再改权）

triad_contract：paper 近 20 日 pick_5d≥8% 且 hit≥70%。未过则禁止改 launch/rhythm/CTA/193 池。LOW_ALPHA 只做预期管理，不是跳过换仓开关。

## Paper AB 验收

```bash
cd adaptive_factor_search
python feedback/paper_ab_engine.py --backfill 25
python feedback/paper_ab_engine.py --all
python paper_friday_monday_gap.py
```

主看 **已到期** 5～10 日 pick_avg / hit；周五→周一缝单独计量。周末看周五 1d/5d 仍 NaN 是标签未到期，不是引擎坏了。
