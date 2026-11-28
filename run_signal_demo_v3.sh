#!/bin/bash
# v3 四榜日常化（2026-09-29 新增）
# 作用：跑研究脚本 → 把产物按**数据日期**归档到 output/_archive/dated/（已存在则不覆盖）。
# 只新增归档文件；不改 Polaris 任何评分/权重/持仓/调度。
set -u
P="/Users/kaka/stock 0518/adaptive_factor_search"
cd "$P" || exit 1
LOG="$P/output/signal_demo_v3_cron.log"
STAMP=$(date '+%Y-%m-%d %H:%M:%S')
echo "[$STAMP] ===== v3 四榜开始 =====" >> "$LOG"
"$P/.venv/bin/python" "$P/research/signal_demo_experiment_v3.py" >> "$LOG" 2>&1
echo "[$STAMP] 脚本退出码: $?" >> "$LOG"
SRC="$P/output/signal_demo_top10_experiment_v3.csv"
if [ ! -f "$SRC" ]; then echo "[$STAMP] ❌ 未产出 $SRC" >> "$LOG"; exit 1; fi
D=$(awk -F, 'NR==2{gsub(/-/,"",$1); print $1}' "$SRC")
DST="$P/output/_archive/dated/signal_demo_top10_${D}.csv"
if [ -f "$DST" ]; then
  echo "[$STAMP] 归档已存在，跳过（不可变）：$(basename "$DST")" >> "$LOG"
else
  cp -p "$SRC" "$DST" && echo "[$STAMP] ✅ 已归档 $(basename "$DST")" >> "$LOG"
fi
echo "[$STAMP] ===== 结束 =====" >> "$LOG"
