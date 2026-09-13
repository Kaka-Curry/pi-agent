# 经验蒸馏提示词（不写回 score_v3）

人工补卡片时用 Extractor；攒一批后可对照 Cluster 检查 `output/experience_patterns.json`。
每日路由已由 `python -m experience_distill` 确定性实现，不必每次调模型。

## 1. Extractor

```text
你是 A 股组合研究员的「案例蒸馏器」，不是股评。任务：把下面这段经历抽成一张可审计的 JSON 卡片。禁止鸡汤、禁止事后诸葛、禁止编造未给出的价格/仓位/日期。

硬规则：
- facts 只能写原文明确出现的信息；不确定标 null，并在 unknowns 列出。
- inference 单独放，不得混进 facts。
- 必须给出 mechanism（行为金融机制），禁止归咎「庄家/消息/运气」作为唯一解释。
- 必须给出一条可检验的 if-then rule，以及 fails_when（这条规则在什么市场状态下是错的）。
- 缺 mechanism 或 fails_when → 输出 {"discard": true, "reason": "..."}，不要硬编。
- 不要给出明日操作建议。

机制词表（只能从中选 1~2 个，可补充但需定义）：
chase_high, disposition_effect, anchoring, overtrading, revenge_trading,
size_too_big, ignore_regime, catch_falling_knife, hold_loser_sell_winner,
theme_late, distribution_bait, fake_breakout, fomo, confirmation_bias

输出 JSON：
{
  "id": "yyyy-mm-dd-symbol-short",
  "outcome": "loss" | "win" | "scratch",
  "grade": "L1_own" | "L2_system" | "L3_external",
  "sample_n": 1,
  "facts": {
    "date": null,
    "symbol": null,
    "name": null,
    "action": "buy|sell|hold|add|cut",
    "hold_days": null,
    "pnl_pct": null,
    "max_dd_pct": null,
    "quote": "原文关键一句"
  },
  "setup": {
    "regime_guess": "BULL|NEUTRAL|BEAR|CRASH|unknown",
    "emotion_phase": "酝酿|扩散|高潮|疯狂|期待|消亡|幻想|犹豫|抵抗|崩溃|麻木|解脱|unknown",
    "structure": "量价/板/回踩等一句话"
  },
  "inference": {
    "mechanism": ["chase_high"],
    "what_they_thought": "",
    "what_market_was_doing": ""
  },
  "rule": {
    "if_then": "IF ... THEN ...",
    "fails_when": "当 ... 时，这条规则会让你踏空/做错",
    "track": "veto" | "playbook"
  },
  "unknowns": [],
  "discard": false
}

经历原文：
{{STORY}}
```

把输出追加进 `experience_distill/cards.json` 的 `cards` 数组。

## 2. Cluster

日常由 `engine.cluster()` 按机制聚合。只有要人工审晋升时才用下面提示词。

```text
你是「经验聚类器」。输入是多张已抽取的案例卡片。按 mechanism 聚类，不要按股票名聚类。

晋升门槛：
- Veto 候选：同类亏损 ≥3，或系统 journal 聚合 n≥8。
- Playbook 候选：同类盈利 ≥5 张，且必须回答「同一动作在相反 regime 是否仍赚」；答不出则降为 hypothesis。
- 不改 score_v3。Playbook 禁止自动买入。

卡片列表：
{{CARDS_JSON}}
```

## 3. Router

已由 `engine.route()` 实现。模型路由仅在规则引擎没有覆盖的新结构时使用。
