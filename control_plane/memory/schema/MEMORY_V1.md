# 北极星记忆层 MEMORY_V1

权威根：`control_plane/memory/`（日链真源仓 adaptive_factor_search）。

## 隔离

- **勿碰** `feedback/reco_memory.py`（推荐胜率反馈，另一套）。
- **禁止**写 `score_v3` / `score_v4` / **PRIMARY** / 生产权重 / 持仓 / 下单。
- 本层只做跨席只读事实与 Owner/主控决议归档；日链钩子 **fail-open**。

## 目录

| 路径 | 角色 | 写入 |
|---|---|---|
| `LATEST.md` | 最新一屏摘要（可覆盖） | digest / 主控 |
| `system/` | ORG 口径、Owner 拍板、冻结旗 | 主控 / Owner 授权席 |
| `journal/YYYYMMDD.md` | 按日事件 | digest 追加/刷新当日节 |
| `ops/open_tickets.jsonl` | 未闭环工单（append-only） | 各席 |
| `research/index.md` | 研究旁路指针 | 研究席 / digest |
| `schema/MEMORY_V1.md` | 本契约 | 主控 |

## JSONL 事实行（ops / system 拍板）

每行一个 JSON 对象，字段：

```json
{
  "ts": "2026-11-06 11:07:00 Asia/Shanghai",
  "source_seat": "grok_bot|system|research|train|review|owner",
  "kind": "decision|freeze|ticket|lesson|pointer|event",
  "summary": "一句话",
  "refs": ["path_or_receipt_id"],
  "tags": ["valuation", "quota"],
  "status": "open|done|frozen|info"
}
```

- `ts` 必须带 `Asia/Shanghai` 或可解析偏移。
- `journal/*.md` 为人读；机器指针可嵌在 front matter 或文末 `## facts` 列表。
- `LATEST.md` 由 `scripts/polaris_memory_digest.py` 从 system + 当日 journal + open tickets 合成；失败不影响日链。

## 日链

- 步骤 **8i**：`scripts/polaris_memory_digest.py`（`step_shadow`）
- 开关：`POLARIS_MEMORY_DIGEST_ENABLED` 默认 **1**；停用=0
- 挂点：在 **8c** 驾驶舱之后
- 下一步（系统席）：可选把 digest 摘要一行挂进 brief（本回执不改 brief 默认行为）

## 与他仓关系

- `~/stock-selector/agent/memory`：选股 agent 模块，**非**本记忆权威。
- `.workbuddy/memory`：标注 NOT_AUTHORITATIVE，不接写。
- 父目录 `stock 0518/memory/portfolio_history`：持仓快照，不冲突。
