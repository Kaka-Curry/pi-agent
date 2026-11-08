#!/usr/bin/env bash
# Evaluate v5 paper vs v4 and refresh the GNN incremental audit.
set -euo pipefail
ROOT="/Users/kaka/stock 0518/adaptive_factor_search"
PY="/Users/kaka/miniconda3/bin/python3"
cd "$ROOT"
"$PY" v5_paper_evaluate.py
"$PY" research/realtime_nn/incremental_audit.py >/dev/null
"$PY" - <<'PY'
import json
from pathlib import Path
root = Path("/Users/kaka/stock 0518/adaptive_factor_search")
eval_path = root / "output/v5_research/v5_paper_eval.json"
audit_path = sorted((root / "research/realtime_nn/experiments").glob("incremental_audit_*.json"))[-1]
e = json.loads(eval_path.read_text(encoding="utf-8"))
a = json.loads(audit_path.read_text(encoding="utf-8"))
print(f"v5_paper status={e['status']} matured={e['n_matured_dates']}/{e['required_matured_dates']} "
      f"mean_excess={e['mean_excess_v5_minus_v4']} t={e['t_stat']}")
print(f"gnn_audit status={a.get('status')} gnn_gat_days={a.get('coverage',{}).get('gnn_gat',{}).get('days')} "
      f"gnn_rt_days={a.get('coverage',{}).get('gnn_rt',{}).get('days')}")
PY
