# 北极星 ORG / 席位口径（记忆层）

- updated: 2026-11-06 11:08:35 Asia/Shanghai
- source: grok_bot_seed_20261106

## 真源

- 日链真源仓：`/Users/kaka/stock 0518/adaptive_factor_search`
- 控制面：`control_plane/`；记忆权威：`control_plane/memory/`
- 生产主分版本：**v4.0**（本窗未再切主）

## 席位（跨 bot）

| 席 | 职责摘要 |
|---|---|
| 主控 / 系统席 | 日链、门禁、挂载、宪法、记忆权威 |
| 研究（Codex） | 估值/财务/CL 旁路；不写 PRIMARY |
| 训练（DSH） | 面板/组头/GNN；PAPER_ONLY；不 AUTO_PROMOTE |
| 复盘 | 收盘解读；Mac offline 时缺口版 |
| Grok Bot 编排 | 跨席协调；周额度满则席停 |

## 硬禁区（冻结）

见 `system/freeze_flags.json` 与 `system/owner_decisions.jsonl`。
