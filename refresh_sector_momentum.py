#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
板块动量刷新 refresh_sector_momentum.py
=======================================
把 pm_decision_engine.py 里硬编码的 8/15 板块动量快照改为实时计算。

背景
----
`SECTOR_MOMENTUM` 原是硬编码常量，注释写着「westock 2026-08-15」。
到 9/3 已滞后 13 个交易日，却仍以「真实板块动量快照」的名义出现在日报里
——与本文档批评的「错误静默」同源：数字过期了，格式却完全正常。

影响范围（9/3 核实，需准确理解）
--------------------------------
- **主链 score_v3 不受影响**：`v3_stage.py` 用的是实时列 `sector_ret_20d`
  （`V3_SECTOR_MOMENTUM_LIVE_ENABLED=True`），本就是每天算的。
- **受影响的只有 pm_decision_engine 的展示层**：板块暴露表旁的「趋势」标注，
  以及 markdown 里的「真实板块动量快照」小节。它不参与权重计算
  （TARGET_WEIGHT 与 deviations 另有来源），但会误导人工判断。

数据源
------
`output/_backup/<最新日期>/input_data_with_factors.csv` 的 `sector_ret_20d` 列。
该列由主链按板块聚合生成，同一板块的股票取值相同，是最可靠的板块动量口径。
**只取 20 日**：60 日 / 52 周在本地数据中无对应列，
本脚本**不编造、不用旧值填充**，统一标注 `covered=false`。

用法
----
    python3 refresh_sector_momentum.py            # 写入 data/sector_momentum.json
    python3 refresh_sector_momentum.py --dry-run  # 只打印，不写文件
    python3 refresh_sector_momentum.py --stale-days 3   # 滞后告警阈值（默认 3）
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics as st
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKUP_DIR = ROOT / "output" / "_backup"
SECTOR_MAP = ROOT / "data" / "sector_map.json"
OUT_JSON = ROOT / "data" / "sector_momentum.json"

# 英文板块 code → 中文动量 key（与 pm_decision_engine._momentum_key 保持一致）
MOMENTUM_KEY = {
    "SEMI": "半导体",
    "OPTICAL": "光模块CPO",
    "AI_SERVER": "元件PCB",
    "EQUIP": "元件PCB",
    "DEFENSE": "医疗服务",
}

# 中文动量 key → trend 判定阈值（相对全池中位）
#   ≥ +5pp 强 / -5~+5pp 中性 / ≤ -5pp 转弱
STRONG_PP = 5.0
WEAK_PP = -5.0


def latest_factor_file() -> Path | None:
    """
    优先读 **源文件** data/input_data_with_factors.csv（主链 daily_core 每日覆盖，最新）。
    仅当源文件缺失时才回退 output/_backup/<日期>/ 副本。

    为什么优先源文件（2026-09-03 修正）：
    最初实现只读 _backup/ 目录，但 _backup 是 `backup_unique_data.py` 生成的，
    而它挂在**完整主链**的第 11 步。快速决策链 `run_daily_decision.sh` 跳过了完整主链，
    于是 _backup 不再更新 —— 板块动量会冻结在切换前的那一天，
    属于「修复本身引入的新失效」。改读源文件即可解耦。
    """
    src = ROOT / "data" / "input_data_with_factors.csv"
    if src.exists():
        return src
    if not BACKUP_DIR.exists():
        return None
    days = sorted(
        [d for d in BACKUP_DIR.iterdir() if d.is_dir() and (d / "input_data_with_factors.csv").exists()],
        key=lambda p: p.name,
        reverse=True,
    )
    return days[0] / "input_data_with_factors.csv" if days else None


def load_rows(path: Path) -> tuple[str, list[dict]]:
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    dates = sorted({r.get("trade_date", "") for r in rows if r.get("trade_date")})
    latest = dates[-1] if dates else ""
    return latest, [r for r in rows if r.get("trade_date") == latest]


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):  # AUDIT-OK: fnum 类型转换助手：返回 None，下游显式判空
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description="刷新板块动量快照")
    ap.add_argument("--dry-run", action="store_true", help="只打印不写文件")
    ap.add_argument("--stale-days", type=int, default=3, help="滞后告警阈值（交易日，默认 3）")
    args = ap.parse_args()

    src = latest_factor_file()
    if src is None:
        print("🔴 未找到因子文件（output/_backup/*/input_data_with_factors.csv）")
        return 2

    data_date, rows = load_rows(src)
    if not rows:
        print(f"🔴 因子文件为空：{src}")
        return 2

    # 全池基准
    pool = [fnum(r.get("sector_ret_20d")) for r in rows]
    pool = [v for v in pool if v is not None]
    if not pool:
        print("🔴 sector_ret_20d 列缺失或全为空 — 无法计算板块动量")
        return 2
    pool_median = st.median(pool)

    # 个股 → 板块
    smap = json.load(open(SECTOR_MAP, encoding="utf-8"))
    sec_of: dict[str, str] = {}
    for code, v in smap.items():
        if code == "_meta":
            continue
        sec = v if isinstance(v, str) else v.get("sector")
        if sec:
            sec_of[code] = sec

    by_code = {r.get("ts_code"): r for r in rows}

    # 英文板块 → 中文 key → 成员股
    members: dict[str, list[str]] = {}
    for code, sec in sec_of.items():
        key = MOMENTUM_KEY.get(sec)
        if not key:
            continue
        members.setdefault(key, []).append(code)

    result: dict[str, dict] = {}
    for key, codes in sorted(members.items()):
        vals = []
        for c in codes:
            v = fnum(by_code.get(c, {}).get("sector_ret_20d"))
            if v is not None:
                vals.append(v)
        if not vals:
            result[key] = {
                "zdf20": None, "covered": False, "n": 0,
                "trend": "未覆盖（成分股无数据）", "action": "—",
            }
            continue
        m = st.median(vals) if len(vals) > 1 else vals[0]
        rel = (m - pool_median) * 100
        if rel >= STRONG_PP:
            trend, action = "强于全池", "持有/可轮入"
        elif rel <= WEAK_PP:
            trend, action = "弱于全池", "减/不追"
        else:
            trend, action = "与全池相当", "持有"
        result[key] = {
            "zdf20": round(m * 100, 2),
            "rel_pool_pp": round(rel, 2),
            "covered": True,
            "n": len(vals),
            "trend": trend,
            "action": action,
        }

    # 未覆盖板块（原快照里有、但当前无 mapping）
    for key in ("半导体", "光模块CPO", "元件PCB", "医疗服务", "CRO", "贵金属", "小金属稀土"):
        if key not in result:
            result[key] = {
                "zdf20": None, "covered": False, "n": 0,
                "trend": "未覆盖（无成分股映射）", "action": "—",
            }

    payload = {
        "asof": datetime.now().strftime("%Y-%m-%d"),
        "data_date": data_date,
        "source": str(src.relative_to(ROOT)),
        "metric": "sector_ret_20d（板块成分股中位数，主链 v3_stage 口径）",
        "pool_median_pct": round(pool_median * 100, 2),
        "pool_n": len(pool),
        "uncovered_note": (
            "仅覆盖 20 日动量。60 日 / 52 周在本地数据中无对应列，"
            "本文件不填充旧值——需要时请用板块行情接口另行采集。"
        ),
        "sectors": result,
    }

    print("=" * 68)
    print("  板块动量刷新")
    print(f"  数据源 {src.parent.name}（数据日 {data_date}，n={len(rows)}）")
    print(f"  全池 sector_ret_20d 中位 {pool_median * 100:+.2f}%（n={len(pool)}）")
    print("=" * 68)
    print(f"  {'板块':<12}{'20日动量':>10}{'相对全池':>11}{'成分':>6}  趋势")
    print("  " + "-" * 62)
    for k, v in result.items():
        if v["covered"]:
            print(f"  {k:<12}{v['zdf20']:>+9.2f}%{v['rel_pool_pp']:>+10.2f}pp{v['n']:>6}  {v['trend']}")
        else:
            print(f"  {k:<12}{'—':>10}{'—':>11}{'—':>6}  {v['trend']}")

    # 滞后告警
    try:
        dd = datetime.strptime(data_date, "%Y-%m-%d")
        lag = (datetime.now() - dd).days
        if lag > args.stale_days:
            print(f"\n  ⚠ 数据日 {data_date} 距今 {lag} 天（阈值 {args.stale_days} 天）— 板块动量可能滞后")
    except ValueError as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原 `except ValueError: pass`。
        # 这里是**滞后告警本身**——date 解析不了时告警静默不响，
        # 等于"负责报警的警报器自己坏了还不吭声"，板块动量会悄悄冻在旧日期。
        print(f"\n  ⚠ 无法解析数据日 {data_date!r}（{exc}）→ "
              f"**滞后告警未生效**，请人工确认板块动量是否已更新到最新交易日")

    if args.dry_run:
        print("\n  --dry-run：未写入文件")
        return 0

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    json.dump(payload, open(OUT_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\n  ✓ 已写入 {OUT_JSON.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
