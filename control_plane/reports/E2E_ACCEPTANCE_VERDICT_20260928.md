# 验收门② 判定（20260928）

- 墙钟：4539s（预算 1800s）｜驱动退出码 0
- 日志：`/Users/kaka/.hermes/cache/scratch/ta_full_run/e2e_acceptance_20260928.log`
- 产物：`/Users/kaka/.hermes/cache/scratch/ta_full_run/e2e_full_20260928`

| 门 | 通过 | 实测 |
|---|---|---|
| ① 顶层/行内 mode=full | ✅ | mode=full/full |
| ② full_graph.status=success | ❌ | status=ok |
| ③ 无 ollama_debate 回退 | ✅ | 字面/结构化双查 |
| ④ 墙钟 ≤ 1800s | ❌ | 4539s |
| ⑤ provenance 记降级 | ✅ | keys=['artifacts', 'data_route_degradations', 'elapsed_s', 'full_graph_status', 'interpreter', 'llm', 'production_top10_empty_reason', 'signal_date'] |
| ⑥ 替身自证（四处同标） | ✅ | substitute_input=True scope=仅 Top10 输入（生产 Top10 因 DEFCON1 被清空） |

**总判定：FAIL（验收门② 仍 OPEN）**
