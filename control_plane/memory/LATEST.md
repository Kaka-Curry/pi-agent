# 北极星记忆 · LATEST
- updated: 2026-11-06 11:18:05 Asia/Shanghai
- schema: MEMORY_V1
- as_of: 20261106
- journal: `control_plane/memory/journal/20261106.md`

## 一句话
- (no brief md for 20261106; digest still ran)
- 风险指针: ?

## 冻结旗
- `WRITE_PRIMARY` = `False`
- `PLACE_ORDERS` = `False`
- `AUTO_PROMOTE_WEIGHTS` = `0`
- `AUTO_PROMOTE_DRY_RUN` = `True`
- `SOFT_RANK_RAISE_PRIMARY` = `False`
- `H20_TRAINING` = `frozen`
- `GROUP_HEAD` = `PAPER_ONLY`
- `GNN_LIVE_PRODUCTION_READY` = `False`
- `VALUATION_POOL_WRITES_PRIMARY` = `False`
- `MEMORY_WRITES_SCORES_OR_WEIGHTS` = `False`

## 开票 / 冻结项
- [OPS-SS-FORK-20261106] **已釐清**（CTRL-SS-FORK-CLARIFY-20261106）：live SS=`25bb18f` 跑 gateway/a2a/web（ahead492/behind452）；tip=`stock-selector-run@a934c7a` 含 17e164e+#8 但 0 plist；日链 AFS；判定=故意本地演进+漏切 tip；**未切 live**
- [OPS-GATEWAY-TOKEN-ROTATE] GATEWAY_TOKEN mtime≈2026-10-08 未轮换；合入鉴权后需换发 + bot Bearer
- [OPS-LAUNCHD-BOOTOUT] **closed**（CTRL-LAUNCHD-NO-BOOTOUT / PR#9 `ae7d969`）：main 已无危险 bootout；live 旧树补丁保留到 CUTOVER；禁 `--apply`
- [FREEZE-H20-GNN] H20 因面板修订不可复现已冻结；组头 PAPER_ONLY；GNN live production_ready=false

## 旁路指针
- valuation: pool_valuation_latest.csv mtime=2026-11-05 20:12
- gnn: dsh_gnn_polaris_flow_20261105.json production_ready=?
- research index: `control_plane/memory/research/index.md`

## 隔离
- 本文件由 digest 覆盖生成；不写 PRIMARY / 权重 / 持仓
- 勿碰 `feedback/reco_memory.py`
