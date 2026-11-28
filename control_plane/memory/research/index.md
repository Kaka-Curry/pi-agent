# 研究旁路指针（记忆层）

- updated: 2026-11-06 11:08:35 Asia/Shanghai
- source: grok_bot_seed_20261106

| 旁路 | 状态 | 指针 |
|---|---|---|
| 估值全池 / 8h | 挂载；`VALUATION_POOL_ENABLED` 默认 1；fail-open；不写主分 | `output/valuation/_pool_*` · `output/pool_valuation_latest.csv` · `CTRL-VALUATION-8H-MOUNT-20261103` |
| GROUP sleeve paper | PAPER_ONLY 影子 | `feedback/group_sleeve_paper_shadow.py` · `output/group_sleeve_paper_*.csv` |
| DISC / MACRO gate paper | PAPER_ONLY | `feedback/disc_paper_shadow.py` · `feedback/macro_gate_paper_shadow.py` |
| CL 1105 | ADVISORY_ONLY；无当日 weights pt | `output/continuous_learning/cl_report_20261105.md` · `RESEARCH-CL-CATCHUP-20261105` |
| GNN live | append 近端；`production_ready=false` | `output/dsh_gnn_polaris_flow_*.json` · `TRAIN-GNN-LIVE-APPEND-20261105` |
| H20 | **冻结** | 训练席回执 |

勿把旁路覆盖率/IC 当生产信号。
