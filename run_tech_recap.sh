#!/bin/bash
# Polaris 技术指标复盘（2026-09-30 新增定时入口）
# 入口：.hermes/_cron_tech_recap.py（检查新数据 → 补算缺失指标日 → 次日验证 → 生成复盘）
set -u
P="/Users/kaka/stock 0518/adaptive_factor_search"
cd "$P" || exit 1
exec "$P/.venv/bin/python" "$P/.hermes/_cron_tech_recap.py" >> "$P/output/tech_recap_cron.log" 2>&1
