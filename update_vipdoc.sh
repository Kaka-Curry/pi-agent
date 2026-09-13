#!/usr/bin/env bash
# 收盘后例行: 拉取分钟线 + 拉取日线 + 生成 vipdoc .lc1/.lc5/.day
# 幂等, 各步容错(任一源失败不阻断后续). 日线受 tushare 限频约 60-100min.
set -uo pipefail
cd "/Users/kaka/stock 0518/adaptive_factor_search" || exit 1
PY=/Users/kaka/miniconda3/bin/python3

echo "[update_vipdoc $(date '+%F %T')] start"
echo "[1/3] 分钟线 akshare 近端拉取"
"$PY" script_fetch_pool_minute.py --source akshare --sleep 1.0 \
  || echo "  [warn] 分钟线拉取失败(源/限频), 跳过, 已入库数据保留"

echo "[2/3] 日线 tushare 多年拉取 (限频, 可能 60-100min)"
"$PY" script_fetch_pool_daily.py --sleep 31 \
  || echo "  [warn] 日线拉取中断, 后续重跑本脚本可增量补齐"

echo "[3/3] 生成 vipdoc .lc1/.lc5/.day"
"$PY" build_vipdoc.py \
  || echo "  [warn] build 失败, 检查 vipdoc_index.json"

echo "[update_vipdoc $(date '+%F %T')] done"
