# E2E 验收门② 真跑结果分析（2026-09-28 · 只读定因 · 非裁定件）

**对照件**：`ACCEPTANCE_VERDICT_20260928.md`（跑器自出，判 **FAIL**）；跑器 `~/.hermes/cache/scratch/ta_full_run/run_e2e_full_acceptance.py`（162 行）。
**本轮运行**：pid 9314，驱动退出码 0，**墙钟 4537s（75.6 min）**，产物 `~/.hermes/cache/scratch/ta_full_run/e2e_full_20260928/`（**未写 repo 的 `output/`**）。

## 一、跑器判定（逐字）

| 门 | 通过 | 实测 |
|---|---|---|
| ① 顶层/行内 mode=full | ✅ | mode=full/full |
| ② full_graph.status=success | ❌ | status=ok |
| ③ 无 ollama_debate 回退 | ✅ | 字面/结构化双查 |
| ④ 墙钟 ≤ 1800s | ❌ | 4539s |
| ⑤ provenance 记降级 | ✅ | keys=[…, `data_route_degradations`, `elapsed_s`, `full_graph_status`, `llm`, …] |
| ⑥ 替身自证（四处同标） | ✅ | substitute_input=True scope=仅 Top10 输入（生产 Top10 因 DEFCON1 被清空） |

**总判定：FAIL（验收门② 仍 OPEN）**

## 二、实质证据：full 级真跑**已成立**（与门②的字面失败分开看）

1. **真图跑完并出结论**：`rows[0] = {ts_code: 688766.SH, name: 普冉股份, mode: "full", decision: "discuss", full_graph: {status: "ok", decision: "Hold"}}`
   ⇒ 生产路径真跑（非替身图），出 `Hold`；外层 `decision=discuss` 是图内辩论结论类别。
2. **非权威降级缺席（门③）**：`gate4.rows_with_authoritative_local_debate = []`、日志 `非权威块存在: False` ⇒ 没退回本地非权威辩论。
3. **数据路无降级**：`provenance.data_route_degradations = []`。
4. **透镜自判**：`VERDICT = FULL_SUCCESS`；`gate4.passed = true`（结构化判据）。
5. **替身自证四处同标（门⑥）**：json 顶层 / provenance / md 头 / stderr 均标 `substitute_input=true` + `substitute_scope` + `production_top10_empty_reason=DEFCON1（生产 Top10 被清空）`。
6. **产物留痕**：`trading_agents_lens.json`（2,818 B）、`trading_agents_lens.md`（618 B，`sha256 1053ea4b…274c` 已入 provenance.artifacts）、`preflight.txt`。

## 三、两个 ❌ 的定因（分开定性）

### ② `status=ok` vs 判据 `success` ⇒ **跑器规格字面缺陷**（我方）

- 实现侧成功值是 **`ok`**（`full_graph.status`）；**透镜自身的成功判据就是 `ok`**（故自判 `FULL_SUCCESS`）。
- 外层跑器 162 行内写死 `== "success"` ⇒ 判据与实现词汇不一致，**非图失败**。
- 纪律要求：**不静默改判据**（同于「不因一只涨停改门槛」）。改判据属**验收标准变更**，须主人/PPX 裁定；本件只定因、不动门。

### ④ 4537s ≫ 1800s ⇒ **真实超预算**（环境/路线属性）

- 单一标的 **75.6 分钟**；LLM 路线＝本地 `qwen3:14b`（`http://localhost:11434/v1`，10 GB / 100% GPU / 4k 上下文）。
- 这不是图的缺陷，而是**本地模型吞吐**决定；同一批 Top10（10 票）按此速率约 **12.6 小时**，生产不可行。
- 与「门③ 无 ollama_debate 回退」不冲突：③ 查的是**不许悄悄退回本地非权威辩论**；此处本地 14B 是**图自身的 LLM 后端**（provenance.llm 明载），两者是两件事。

## 四、待裁两项（已按常驻指令投 PPX）

- **R1（判据语义）**：门② 是否认实现成功值 `ok`（有透镜 `FULL_SUCCESS` + gate4 为证）？准 ⇒ 依「只增不改」追加判据 v2 行并重判 ② 为 ✅（**不改历史行**）。
- **R2（预算政策）**：门④ 1800s 对**本地 14B 路线**如何处置？(a) 本地路线豁免、单列「本地模型不适用 1800s」；(b) 抬到 5400s；(c) 维持 1800s ⇒ E2E 必须换云端 LLM（需主人配 key，助手**不碰凭证**）。

## 五、边界

- 本件为**只读定因 + 证据整理**，未改任何门、未改跑器、未重跑、未写 repo `output/`。
- 未启用 Jev；未做交易/持仓/评分/发布/生产调度动作。
- DEFCON1 与东财不可达属既有事实源状态，归属数据侧（WorkBuddy）。
