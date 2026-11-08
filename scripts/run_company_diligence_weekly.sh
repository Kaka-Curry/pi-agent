#!/usr/bin/env bash
# Refresh the seven-tier company diligence and the six-stock unified report.
# Usage: scripts/run_company_diligence_weekly.sh [YYYY-MM-DD]
set -euo pipefail
ROOT="/Users/kaka/stock 0518/adaptive_factor_search"
PY="/Users/kaka/miniconda3/bin/python3"
ASOF="${1:-$(date +%Y-%m-%d)}"
STAMP="${ASOF//-/}"
OUTDIR="$ROOT/output/company_diligence_weekly_$STAMP"
cd "$ROOT"

TMP="$(mktemp)"
if [ -n "${POLARIS_DILIGENCE_POOL:-}" ]; then
  cp "$POLARIS_DILIGENCE_POOL" "$TMP"
else
  "$PY" - "$TMP" <<'PY'
import json, sys
from pathlib import Path
root = Path("/Users/kaka/stock 0518/adaptive_factor_search")
d = json.loads((root / "config/forensic_universe.json").read_text(encoding="utf-8"))
names = d.get("names") or {}
out = []
for code in d.get("codes") or []:
    code = str(code)
    if "." in code:
        full = code
    elif code.startswith("6"):
        full = code + ".SH"
    elif code.startswith(("4", "8", "92")):
        full = code + ".BJ"
    else:
        full = code + ".SZ"
    out.append(f"{full} {names.get(code) or code}")
Path(sys.argv[1]).write_text("\n".join(out) + "\n", encoding="utf-8")
PY
fi

"$PY" scripts/company_diligence.py --pool "$TMP" --out "$OUTDIR"
rm -f "$TMP"

"$PY" - "$OUTDIR" <<'PY'
import json, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
root = Path("/Users/kaka/stock 0518/adaptive_factor_search")
outdir = Path(sys.argv[1])
new_files = sorted(outdir.glob("pool_company_diligence_*.json"))
if not new_files:
    raise SystemExit("no company diligence output")
new = json.loads(new_files[-1].read_text(encoding="utf-8"))
latest_path = root / "output/company_diligence_latest.json"
base = json.loads(latest_path.read_text(encoding="utf-8")) if latest_path.exists() else {"items": []}
items = {str(x.get("code")): x for x in base.get("items") or []}
for x in new.get("items") or []:
    if x.get("code"):
        items[str(x["code"])] = x
payload = {
    "schema": "POLARIS_COMPANY_DILIGENCE/v1",
    "generated_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
    "as_of": new.get("as_of"),
    "n": len(items),
    "tier_counts": {k: sum(1 for x in items.values() if x.get("tier") == k) for k in "SABCDEX"},
    "tier_labels": new.get("tier_labels") or {},
    "items": [items[k] for k in sorted(items)],
}
latest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"n": payload["n"], "tier_counts": payload["tier_counts"]}, ensure_ascii=False))
PY

"$PY" scripts/build_six_stock_unified_report.py
