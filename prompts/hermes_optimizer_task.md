# Hermes 每日优化任务（cron 用户 prompt）

阅读上方 **HERMES_EVAL_BRIEF**（由 pre-script 注入）。

系统规则全文：`/Users/kaka/stock 0518/adaptive_factor_search/prompts/hermes_optimizer_system.md` — 必须遵守其中的禁止事项与 JSON schema。

## 今日任务

1. 根据简报中的 **regime**、**近 2 日 reco 表现**、**paper_ab arm 对比**、**memory 矛盾点**，写诊断。
2. 输出 **`/Users/kaka/stock 0518/adaptive_factor_search/output/hermes_daily_review.md`**（中文，≤800 字）。
3. 若建议调整权重 / CTA / 实验轨，另写  
   **`/Users/kaka/stock 0518/adaptive_factor_search/output/hermes_proposals/YYYY-MM-DD.json`**  
   （`YYYY-MM-DD` = 今日日期）。
4. 若认为无需任何调整，review 最后一行写 **`[SILENT]`**。

## 注意

- Phase 2：`feedback/hermes_apply_proposal.py --today` 会在闸门通过后写入 `score_v2_weights.json` / `active_experiment_arm.json`；**你仍只写提案 JSON，不要直接改生产文件**。
- 数字必须来自简报；样本不足时 `confidence: low`（不会自动 apply）。
- 优先解决「baseline 与涨幅 Top10 重合低」而非「解释 score_v2 设计哲学」。
- 若建议调权重或切换 arm，必须填写 `rollback_if`。
