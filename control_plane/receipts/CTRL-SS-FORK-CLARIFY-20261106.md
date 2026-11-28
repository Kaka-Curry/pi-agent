# CTRL-SS-FORK-CLARIFY-20261106

- as_of: 2026-11-06 11:12 Asia/Shanghai
- seat: grok_bot（只读釐清；禁盲合 / 禁 merge / 禁 push / 禁对本机 `install_launchd --apply`）
- machine: 8006dde4-b442-4af9-bce4-1742e80d57f9
- scope: 釐清 AFS / live SS / tip 工作树 三角关系；不改评分/权重/PRIMARY；不切 live

## 1) 谁在跑（launchd / live cwd）

### 角色分工（实测）

| 角色 | 路径 | launchd 指向 | live 进程 cwd |
|---|---|---|---|
| **日链真源（打分/crisis/brief/8h/8i）** | `/Users/kaka/stock 0518/adaptive_factor_search` | `com.kaka.daily-decision` + 多数 `com.kaka.polaris.*` + `vipdoc` | AFS |
| **SS 服务树（gateway/a2a/web/agent 日常）** | `/Users/kaka/stock-selector` | **≈49** 个 `com.kaka.stockselector.*`（含 gateway/a2a/web） | **确认 cwd=`/Users/kaka/stock-selector`** |
| **tip+#8 工作树（未挂 live）** | `/Users/kaka/stock-selector-run` | **0** | 无对应 KeepAlive |
| 旁路 | `tsp-graft` / hermes / wb_ab / tailscale | northstar-adapter / hermes / wb-ab / tailscaled | 非 SS 仓 |

### 关键 KeepAlive（抽样，cwd 已用 lsof 核）

- `com.kaka.stockselector.agent-gateway` → `…/stock-selector/scripts/agent_gateway.py`（pid 曾见 46635）
- `com.kaka.stockselector.a2a-server` → `…/stock-selector/scripts/a2a_server.py --poll-cloud --port 8081`（46657）
- `com.kaka.stockselector.web` → `…/stock-selector/scripts/run_web.py`（3056）
- `com.kaka.stockselector.pi-dispatch` / `review-bridge` → 同旧 SS
- `com.kaka.daily-decision` → `…/adaptive_factor_search/run_daily_decision.sh`（**不**进 SS 仓跑主分）

### AFS 日链是否「调用」SS？

**不 exec SS 代码做主分。** 只**只读硬编码路径**消费旧 SS 产物/缓存，例如：

- `holdings_reconciler.py` → `/Users/kaka/stock-selector/portfolio.json`
- `run_pool_valuation.py` → `…/output/fin_forensic*`
- `run_macro_discovery.py` / grid json → `…/research/macro_tech_regime/cache`
- `publish_latest_score_snapshot.py` → `…/data_cache/trade_cal`
- `refresh_prices.py` → `…/data_cache_compact/daily.parquet`
- `polaris_daily_brief.py` 设 `RESEARCH_ROOT=/Users/kaka/stock-selector`

结论：日链权威在 AFS；旧 SS 仍是 **服务入口 + 若干数据/研究旁路供给**。切 SS 树时必须保持这些路径可读（或同步改 AFS 指针，另票）。

## 2) 三棵树对照

| 树 | HEAD | vs `origin/main`（tip 标称 `17e164e`） | dirty | 鉴权 fail-closed / `hmac.compare_digest` | 含 PR#2–#7？ | 含 PR#8 提交？ |
|---|---|---|---|---|---|---|
| **live SS** `/Users/kaka/stock-selector` | `25bb18f`（orca 状态报告） | **behind 452 / ahead 492**（真分叉；merge-base≈`ca673b4`） | ≈**174** | **否**：`deploy/server/app.py` 的 `/api/chat` 斜杠命令入队**不校验 token**；`_tok` 用 `!=` 非 `compare_digest`；本机 `a2a_server.py` **无** Host/`Content-Type` 本机限制 | **否**（`a5c60dc` 非祖先） | 否 |
| **tip 工作树** `/Users/kaka/stock-selector-run` | `a934c7a`（detached；TickFlow freshness rollup） | **behind 0 / ahead 8**（= tip `17e164e` + PR#8 链） | ≈**8**（多为 `.venv`/`output`/`agent/memory` 未跟踪） | **是**：`deploy/server/app.py` fail-closed + `hmac.compare_digest`；chat 斜杠命令要 token；本机 a2a 有 `_LOCAL_HOSTS` + JSON Content-Type | **是**（`17e164e` 是祖先） | **是**（本地 8 commit；PR#8 仍 OPEN） |
| **AFS** `/Users/kaka/stock 0518/adaptive_factor_search` | `27c02f4`（memory 8i） | remote=`pi-agent`（非 stock-selector）；工作区很脏≈**417** | 日链/记忆层 | N/A（主分在本仓 `daily_core`；不跑 SS gateway） | N/A | N/A |

### GitHub tip 锚点

- `origin/main` @ `17e164e` = D11 rebalance cadence receipt（PR#2–#7 已合入主线）
- PR#8 仍 OPEN / MERGEABLE：`https://github.com/Kaka-Curry/stock-selector/pull/8`（数据链新鲜度；**未**消掉危险 `bootout`——另票 OPS-LAUNCHD-BOOTOUT）

### 鉴权差距（关键摘录）

- live 旧树 `deploy/server/app.py`：`_enqueue_from_chat` **直接入队**，注释写「需 token」但未实现（INC-20261103-001 仍适用若云端仍部署旧文件）。
- tip 树：未配置 `GATEWAY_TOKEN` → 全拒；比较用 `hmac.compare_digest`。
- `~/.polaris_gateway_token` mtime **2026-10-08 20:48**，未轮换。

## 3) 结论表

| 问题 | 结论 |
|---|---|
| **生产该用哪棵？** | **主分/日链继续 AFS**。SS **服务面**（gateway/a2a/web/agent）目标应迁到 **含 `17e164e`（+#8 审后）的检出**；当前 live 旧树**不应**再当「已合 tip 的生产代码」。`stock-selector-run` 可作**预切 staging**，但现 0 plist，未生产。 |
| **旧树是故意分叉还是漏切？** | **双轨漂移 = 故意本地演进 + 漏切 tip。** ① **故意/惯性分叉**：旧 `main` 相对 origin **ahead 492**（orca 研究链、席位台、入库脚本等本地提交，未回灌 GitHub tip）。② **漏切**：GitHub 已合的鉴权/PIT/D5–D9/D10/D11（PR#2–#7）**从未**成为 live gateway/a2a/web 的祖先；tip 被检出到 `stock-selector-run` 但 **launchd 未切**。 |
| **主风险** | 公网中继若仍跑旧 `app.py` → 无 fail-closed；本机 a2a 缺 Host/CT 护栏；AFS 仍读旧 SS 路径（切树时断供）；492 私有提交若盲 reset 会丢；`install_launchd` bootout 险仍在。 |
| **非结论** | 未证明云端服务器磁盘上的 `app.py` 版本（本票只读本机树）；未改任何 live 指向。 |

## 4) 最小安全切面计划（只写计划，不执行）

1. **冻结**：禁对本机 `install_launchd.sh --apply`；禁把旧 `25bb18f` blind-merge 进 tip；禁 push 未授权。
2. **保全 492**：在切面前 `git branch backup/live-ss-25bb18f-YYYYMMDD`（或已有 `backup/local-main-20261105-0855`）并列出「必须保留 vs 可弃」清单（orca/seat 等）。
3. **云端中继先于切本机服务（安全优先）**：在可控窗口把服务器 `deploy/server/app.py`(+chat.html) 换成 tip 的 fail-closed 版 → 设/确认 `GATEWAY_TOKEN` → **轮换** token → bot 配 `Authorization: Bearer`（票 OPS-GATEWAY-TOKEN-ROTATE）。在旧中继仍无鉴权时，不扩大暴露面。
4. **本机服务切 cwd（第二刀）**：挑低峰把 `agent-gateway` / `a2a-server` / `web`（及必要 agent 任务）的 WorkingDirectory/ProgramArguments 从 `stock-selector` 改到**已验证的 tip 检出**（或把 tip 内容原子替换进原路径但保留 data/output/venv 策略）。**逐个** `launchctl kickstart`，禁整包 bootout 式重装。
5. **AFS 只读指针**：切后核 `portfolio.json`、`fin_forensic*`、`macro_tech_regime/cache`、`data_cache*` 仍可达；必要时改 AFS 环境变量/常量（另票，不混本票）。
6. **PR#8**：审完再合；合前或并行消掉 `install_launchd.sh` 危险 `bootout`（OPS-LAUNCHD-BOOTOUT）。
7. **验收**：`tests/test_relay_auth.py`；本机 a2a 拒非 JSON/非本机 Host；gateway 轮询仍通；AFS `daily-decision` dry 读路径不破；记忆层 LATEST 记一刀。

**明确不做（本票/下一刀未授权前）**：不 merge 旧 ahead 492 进 main；不 AUTO_PROMOTE；不写 PRIMARY；不轮换 token（等可控窗口）；不对本机 apply install_launchd。

## 5) 产物 / 记忆

- 本回执：`control_plane/receipts/CTRL-SS-FORK-CLARIFY-20261106.md`
- 开票进展：append `control_plane/memory/ops/open_tickets.jsonl`
- LATEST：一行进度

## 6) 禁区自检

- WRITE_PRIMARY / 权重 / 下单：未碰
- 未 commit 无关脏文件（回执提交另见 git log）
- 未 push / 未 merge / 未 install_launchd --apply
