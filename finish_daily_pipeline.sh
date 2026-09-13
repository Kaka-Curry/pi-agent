#!/bin/bash
# 等日线拉取进程结束 -> 补缺口 -> 生成 .day -> 跑全量评估
# 用法: bash finish_daily_pipeline.sh   (建议后台运行, 完成会通知)
set -u
cd "/Users/kaka/stock 0518/adaptive_factor_search"
LOG=/tmp/daily_pipeline.log
PY=/Users/kaka/miniconda3/bin/python3
TARGET=193

log(){ echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }

log "等待 script_fetch_pool_daily.py 拉取进程结束 ..."
while pgrep -f script_fetch_pool_daily.py >/dev/null 2>&1; do
  sleep 60
done
log "拉取进程已结束。"

# 缺口检测
cur=$($PY -c "import sqlite3;c=sqlite3.connect('data/minute_db/pool_daily.sqlite');print(c.execute('SELECT COUNT(DISTINCT ts_code) FROM bars_daily').fetchone()[0])")
log "当前 bars_daily 覆盖 $cur / $TARGET 只。"

if [ "$cur" -lt "$TARGET" ]; then
  log "存在缺口, 再跑一轮增量补拉 (限 40min) ..."
  timeout 2400 $PY script_fetch_pool_daily.py --sleep 31 >>"$LOG" 2>&1
  cur=$($PY -c "import sqlite3;c=sqlite3.connect('data/minute_db/pool_daily.sqlite');print(c.execute('SELECT COUNT(DISTINCT ts_code) FROM bars_daily').fetchone()[0])")
  log "补拉后覆盖 $cur / $TARGET 只。"
fi

log "生成 vipdoc .day ..."
$PY build_vipdoc.py --only day 2>&1 | tail -4 | tee -a "$LOG"

log "跑全量日线方向/涨停模型评估 ..."
$PY daily_model_ic.py 2>&1 | tee -a "$LOG"

log "全量评估完成。详见 output/daily_model_ic.json"
