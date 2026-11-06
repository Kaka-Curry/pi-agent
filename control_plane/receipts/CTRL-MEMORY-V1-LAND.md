# CTRL-MEMORY-V1-LAND

- signed: Grok Bot 执行器｜Owner 授权 2026-11-06｜PRIMARY_UNTOUCHED
- generated_at: 2026-11-06 Asia/Shanghai
- aligned: 系统席权威落点 `control_plane/memory/`（勿另起 memory/polaris）

## 落地

| 项 | 值 |
|---|---|
| 权威根 | `control_plane/memory/` |
| schema | `schema/MEMORY_V1.md` |
| 日链步骤 | **8i**（在 **8c** 之后） |
| 脚本 | `scripts/polaris_memory_digest.py` |
| 开关 | `POLARIS_MEMORY_DIGEST_ENABLED` 默认 **1**（停用=0） |
| 调用 | `step_shadow` · fail-open |
| 单测 | `tests/test_polaris_memory_digest.py`（+ manifest 守卫仍绿） |

## 目录清单

- `LATEST.md`（digest 可覆盖）
- `schema/MEMORY_V1.md`
- `system/ORG.md`
- `system/freeze_flags.json`
- `system/owner_decisions.jsonl`（种子含估值默认开 / on-demand+DSH / 记忆授权）
- `journal/20261103.md` … `20261106.md`（近 3 日+当日；digest 节可追加）
- `ops/open_tickets.jsonl`（SS 分叉、GATEWAY_TOKEN、launchd bootout、额度教训、H20/GNN 冻结）
- `research/index.md`

## 隔离

- **未**改 `feedback/reco_memory.py`
- **未**写 PRIMARY / 生产权重 / 持仓 / 下单
- **未**改 brief 默认行为（注释留「下一步由系统席可选挂一行」）
- 未建 `memory/polaris` 第二套

## 日链改动

- `run_daily_decision.sh`：+8i；bak=`run_daily_decision.sh.bak-20261106-memory8i`
- `daily_chain_manifest.json`：known/shadow +`8i`；bak=`daily_chain_manifest.json.bak-20261106-memory8i`
- 执行序：… → 8e → 8h → 8c → **8i**

## 验证

- `pytest tests/test_polaris_memory_digest.py tests/test_daily_chain_manifest.py` → pass
- 示例：`python scripts/polaris_memory_digest.py --get gateway` 命中 `OPS-GATEWAY-TOKEN-ROTATE`

## 风险 / 下一步（系统席）

1. 工作树本就很脏——本回执只 add 记忆相关路径；其它脏文件未纳入
2. open tickets 仍待处置：SS 生产检出分叉、token 轮换、bootout
3. 可选：brief 驾驶舱加记忆一行覆盖率/开票数（需系统席另票）
4. 可选：跨席 `append` API 统一写入 JSONL（V1.1）

署名：Grok Bot｜MEMORY_V1｜PRIMARY_UNTOUCHED

## Git

- 记忆层文件已本地 commit（见 `feat(memory): land MEMORY_V1…`）
- `run_daily_decision.sh` / `daily_chain_manifest.json`：相对 git HEAD 含**此前已在本机日链运行、但未入仓**的 8d–8h 等演进；本次一并纳入以便 8i 可复现。相对挂载前 bak 的净增量仅为 +8i（约 +26/−8）。
- **未 push**；未 add 其它脏文件（AGENTS.md 等仍留工作区）

