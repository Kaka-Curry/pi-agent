# 验收门② 判定 **v2（重判）**（20260928 夜）

- 性质：**重判件**。原始判定 `ACCEPTANCE_VERDICT_20260928.md` **逐字保留**（其 FAIL 为历史事实，未改一字）。
- 依据：PPX v5 回执 **R1=甲 / R2=甲**（`PPX_REPLY_20260928_v5.md` 逐字存档）。
- 方法：**只读既有产物重算**，未重跑；判据变更仅两处（②词表 / ④路线分档），其余判据不变。
- 产物：`/Users/kaka/.hermes/cache/scratch/ta_full_run/e2e_full_20260928/trading_agents_lens.json`｜来源运行：pid 9314，驱动 rc=0｜墙钟：图内 4537.2s（跑器计时 4539s）

| 门 | 通过 | 实测 |
|---|---|---|
| ① 顶层/行内 mode=full | ✅ | mode=full/full |
| ② full_graph.status ∈ {ok, success}（gate②-v2） | ✅ | status=ok｜透镜自身 gate4.passed=True｜决策=discuss｜gate4 采样 {"688766.SH": "ok"} |
| ③ 无 ollama_debate 回退（字面/结构化双查） | ✅ | 命中数=0｜非权威本地辩论块=False |
| ④ provenance 记降级可追溯 | ✅ | data_route_degradations=[]｜keys=['artifacts', 'data_route_degradations', 'elapsed_s', 'full_graph_status', 'interpreter', 'llm', 'production_top10_empty_reason', 'signal_date', 'socket_timeout_s'] |
| ⑤ 替身自证（四处同标） | ✅ | substitute_input=True｜scope=仅 Top10 输入（生产 Top10 因 DEFCON1 被清空） |
| ⑥ 墙钟·本地路线单票 ≤ 5400s（常规 1800s 不适用） | ✅ | 4537.2s / 1 票 = 4537.2s·票⁻¹｜路线=本地模型 {'endpoint': 'http://localhost:11434/v1', 'model': 'qwen3:14b', 'ollama_up': True} |

## 判据变更（只增不改）
1. **gate②-v2**：`full_graph.status ∈ {ok, success}` 均为**成功态**。理由：实现侧成功值为 `ok`（同产物 `gate4.passed=true`、行级 `full_graph.status=ok`、且输出完整决策 `Hold`）；原判据 `== "success"` 是**外层规格词汇与实现不一致**，把成功图误判为失败。
2. **gate④-v2**：预算**按路线分档**——常规/云端路线仍 **1800 s**（未动）；本地模型路线**不适用该预算**，改按**单票上限 5400 s**，并在判定件内明载「Top10 全量以本地模型跑 full 图不可作日链方案」。禁把全局预算抬到 5400 s（会掩盖路线差异、误导生产可用性判断）。

> **路线注**：本次为本地模型路线，⑥ 的通过**只证明全链路可用性**，**不证明生产可用性**。

**重判结论：PASS（验收门② 可勾）**
