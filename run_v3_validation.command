#!/bin/bash
# v3 验证：v2/v3 对照回测 + Walk-Forward + Paper AB（生产已用 score_v3）
#
# 生产主分=score_v3（signal_demo.py）；本脚本跑对照与周报

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${SCRIPT_DIR}"

if [[ -x "/Users/kaka/miniconda3/bin/python" ]]; then
  PYTHON="/Users/kaka/miniconda3/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON="$(command -v python3)"
else
  echo "错误：未找到 python3"
  read -r -p "按回车键关闭…" _
  exit 1
fi

echo "=========================================="
echo "  v3 生产验证 / v2 对照"
echo "  项目: ${SCRIPT_DIR}"
echo "=========================================="
echo ""

echo "[1/4] signal_demo_v3.py …"
"${PYTHON}" signal_demo_v3.py
echo ""

echo "[2/4] compare_backtest_v2_v3.py …"
"${PYTHON}" compare_backtest_v2_v3.py
echo ""

echo "[3/4] backtest_v3_walk_forward.py …"
"${PYTHON}" backtest_v3_walk_forward.py
echo ""

echo "[4/4] paper_ab 刷新（baseline=score_v3）…"
"${PYTHON}" feedback/paper_ab_engine.py --refresh-returns
"${PYTHON}" feedback/paper_ab_engine.py --report
echo ""

OUT="${SCRIPT_DIR}/output"
for f in \
  "${OUT}/signal_demo_top10_v3.csv" \
  "${OUT}/backtest_compare_v2_v3_metrics.csv" \
  "${OUT}/backtest_v3_walk_forward.csv" \
  "${OUT}/backtest_v3_walk_forward_summary.md" \
  "${OUT}/paper_ab_weekly_report.md"; do
  [[ -f "$f" ]] && echo "  ✓ $f" || echo "  ✗ 缺失: $f"
done

[[ -f "${OUT}/backtest_v3_walk_forward_summary.md" ]] && open "${OUT}/backtest_v3_walk_forward_summary.md" 2>/dev/null || true
[[ -f "${OUT}/paper_ab_weekly_report.md" ]] && open "${OUT}/paper_ab_weekly_report.md" 2>/dev/null || true

echo ""
echo "完成。"
read -r -p "按回车键关闭…" _
