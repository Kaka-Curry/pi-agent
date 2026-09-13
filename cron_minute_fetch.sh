#!/usr/bin/env bash
# 工作日收盘后例行（轻量，约 5 分钟）：
#   1) akshare 新浪拉近端分钟线（193 池，跳过近端已够的）
#   2) 重建通达信 vipdoc .lc1/.lc5/.day
# 注意：不含日线 tushare 拉取（那要 ~100min，走 update_vipdoc.sh 手动/每周）。
set -uo pipefail
cd "/Users/kaka/stock 0518/adaptive_factor_search" || exit 1
PY=/Users/kaka/miniconda3/bin/python3

echo "[cron_minute $(date '+%F %T')] start"
"$PY" script_fetch_pool_minute.py --source akshare --sleep 1.0 \
  || echo "  [warn] 分钟线拉取失败，已入库数据保留"
"$PY" build_vipdoc.py --no-verify \
  || echo "  [warn] build_vipdoc 失败"
echo "[cron_minute $(date '+%F %T')] done"
