#!/usr/bin/env bash
# 工作日收盘后例行（约 5~6 分钟）：
#   1) akshare 新浪拉近端 1 分钟线（193 池，滚动 ~8 天）
#   2) 新浪拉 15 分钟线（193 池，滚动 ~121 天，upsert 累积 → 慢慢攒深历史）
#   3) 新浪拉 30 分钟线（193 池）
#   4) 【动态候选域】15 分钟线（Tier A∪B lock-in 并集，~850 只）→ 独立库 dyn_min15.sqlite
#   5) 重建通达信 vipdoc .lc1/.lc5/.day
# 注意：不含日线 tushare 拉取（那要 ~100min，走 update_vipdoc.sh 手动/每周）；
#       15min 深历史(2025-09 之前)走 script_fetch_pool_min15_tushare.py 单独补。
#       动态候选域 watchlist 由「候选域筛选与15min采集域日更」自动化（工作日 17:00）生成；
#       本步用最近一份 watchlist_*.txt。动态域与池内库物理隔离，异常只需删 dyn_min15.sqlite。
set -uo pipefail
cd "/Users/kaka/stock 0518/adaptive_factor_search" || exit 1
PY=/Users/kaka/miniconda3/bin/python3
WL_DIR="/Users/kaka/WorkBuddy/2026-09-15-20-41-33/output/candidates"

echo "[cron_minute $(date '+%F %T')] start"
"$PY" script_fetch_pool_minute.py --source akshare --sleep 1.0 \
  || echo "  [warn] 1分钟线拉取失败，已入库数据保留"
# 注意：15/30min 必须 --force。腾讯/新浪单次只回近端固定根数，历史靠 upsert 累积；
#       而 fetch_log 一旦记 ok 就会永久跳过该代码（2026-09-16 发现池内数据因此自 09-11 断更）。
"$PY" script_fetch_pool_minute_sina.py --period 15 --sleep 0.2 --force \
  || echo "  [warn] 15分钟线拉取失败，已入库数据保留"
"$PY" script_fetch_pool_minute_sina.py --period 30 --sleep 0.2 --force \
  || echo "  [warn] 30分钟线拉取失败，已入库数据保留"

# 4) 动态候选域 15min（audit-only 观察域；每日全量重拉，腾讯单次只回近端 800 根）
WL="$(ls -t "$WL_DIR"/watchlist_*.txt 2>/dev/null | head -1 || true)"
if [ -n "${WL:-}" ]; then
  echo "  [dyn] 采集域 = $WL ($(wc -l < "$WL" | tr -d ' ') 只)"
  "$PY" script_fetch_pool_minute_sina.py --period 15 \
    --watchlist "$WL" --db dyn_min15.sqlite --force --sleep 0.1 \
    || echo "  [warn] 动态域 15min 拉取失败，已入库数据保留"
else
  echo "  [warn] 未找到 watchlist_*.txt，跳过动态域采集"
fi

"$PY" build_vipdoc.py --no-verify \
  || echo "  [warn] build_vipdoc 失败"
echo "[cron_minute $(date '+%F %T')] done"
