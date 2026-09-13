#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mom_gate_check.py — 买入前「动量追高禁令」硬闸
================================================
为什么要有这个脚本
------------------
2026-08-31 与 2026-09-01 连续两次建仓都买在了全池 20 日动量的极高分位：
  - 8/31 买入：长飞光纤 95.3 分位、东材科技 92.2 分位
  - 9/1  买入：腾景科技 99.0 分位（全池 193 只第 1 名）
而系统里早有实证规则（momentum_gate.json，全 A 5733 只）：
  「≥30亿 流动性域 mom_20d 前 10%（D10）实测净超额 −31.3%/年，t = −2.98」
  → 动作：减仓 / 移动止盈候选（**禁止以此为加仓理由**）

现有的 momentum_gate.py 只扫**持仓**，不扫**候选票**。本脚本补上买入前的那一道。

用法
----
  # 查单只/多只候选
  python mom_gate_check.py 688195.SH 601869.SH 300857.SZ

  # 从文件读候选（每行一个代码，# 开头为注释）
  python mom_gate_check.py --pool WATCH_POOL.txt

  # 指定数据日（默认用最新可用日）
  python mom_gate_check.py 688195.SH --asof 2026-08-31

  # 输出 JSON（供其它脚本消费）
  python mom_gate_check.py 688195.SH --json

退出码
------
  0 = 全部通过（无 D10）
  1 = 至少一只落在 D10 → 可作为硬闸阻断买入
  2 = 数据缺失 / 用法错误

判定阈值
--------
  D10-BLOCK : 20日动量分位 ≥ 90%（实证 t=−2.98，禁止作为加仓理由）
  WARN      : 分位 ≥ 75%
  OK        : 分位 < 75%
  ⚠️ 本规则只做**减仓/禁止买入**方向的约束，**不产生任何买入信号**。
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FACTOR_CANDIDATES = [
    ROOT / "output" / "input_data_with_factors.csv",
    ROOT / "output" / "_backup",  # 目录，下面按日期找最新
]

D10_PCT = 90.0
WARN_PCT = 75.0


def find_factor_file(asof: str | None = None) -> Path:
    """定位因子文件。asof 给定时从 _backup/<YYYY-MM-DD>/ 取，否则取最新。"""
    if asof:
        p = ROOT / "output" / "_backup" / asof / "input_data_with_factors.csv"
        if p.exists():
            return p
        raise SystemExit(f"[mom_gate] 找不到 {asof} 的因子文件: {p}")
    p = FACTOR_CANDIDATES[0]
    if p.exists():
        return p
    bdir = FACTOR_CANDIDATES[1]
    if bdir.is_dir():
        days = sorted(d.name for d in bdir.iterdir()
                      if d.is_dir() and (d / "input_data_with_factors.csv").exists())
        if days:
            return bdir / days[-1] / "input_data_with_factors.csv"
    raise SystemExit("[mom_gate] 找不到任何 input_data_with_factors.csv")


def _fl(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def latest_trade_date(path: Path) -> str:
    with open(path, encoding="utf-8-sig") as f:
        return max(r["trade_date"] for r in csv.DictReader(f))


def load_pool(path: Path, day: str | None = None):
    """返回 (当日全部记录, 全池 ret_20d 排序表, 数据日)"""
    rows = []
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            rows.append(r)
    if day is None:
        day = max(r["trade_date"] for r in rows)
    cur = [r for r in rows if r["trade_date"] == day]
    pool = sorted(x for x in (_fl(r.get("ret_20d")) for r in cur) if x is not None)
    return cur, pool, day


def check(codes: list[str], asof: str | None = None, top_n: int = 0):
    fpath = find_factor_file(asof)
    cur, pool, day = load_pool(fpath)
    if not pool:
        raise SystemExit(f"[mom_gate] {day} 无 ret_20d 数据")

    def pct(x):
        return None if x is None else bisect.bisect_left(pool, x) / len(pool) * 100.0

    by_code = {r["ts_code"]: r for r in cur}
    results = []
    for c in codes:
        r = by_code.get(c)
        if r is None:
            results.append({"ts_code": c, "name": "", "found": False,
                            "verdict": "NO_DATA", "note": f"{day} 无该标的行情"})
            continue
        r20, r5, bias = _fl(r.get("ret_20d")), _fl(r.get("ret_5d")), _fl(r.get("bias_ma20"))
        p = pct(r20)
        if p is None:
            verdict = "NO_DATA"
        elif p >= D10_PCT:
            verdict = "D10-BLOCK"
        elif p >= WARN_PCT:
            verdict = "WARN"
        else:
            verdict = "OK"
        results.append({
            "ts_code": c, "name": r.get("name", ""), "found": True,
            "close": _fl(r.get("close")), "ret_20d": r20, "ret_5d": r5,
            "bias_ma20": bias, "pct_20d": p, "verdict": verdict,
        })
    results.sort(key=lambda x: (x.get("pct_20d") or -1), reverse=True)
    return results, day, len(pool), fpath


def main():
    ap = argparse.ArgumentParser(description="买入前动量追高禁令检查")
    ap.add_argument("codes", nargs="*", help="待检查的 ts_code")
    ap.add_argument("--pool", help="候选池文件（每行一个代码，# 注释）")
    ap.add_argument("--asof", default=None, help="数据日 YYYY-MM-DD，默认最新")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    codes = list(args.codes)
    if args.pool:
        for line in Path(args.pool).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                codes.append(line.split()[0])
    if not codes:
        ap.error("至少给一个代码，或用 --pool 指定候选池文件")

    res, day, npool, fpath = check(codes, args.asof)

    if args.json:
        print(json.dumps({"data_date": day, "pool_n": npool,
                          "thresholds": {"d10": D10_PCT, "warn": WARN_PCT},
                          "results": res}, ensure_ascii=False, indent=2))
    else:
        print(f"\n动量追高禁令检查 · 数据日 {day} · 全池 {npool} 只 · 源文件 {fpath.name}")
        print(f"阈值：D10-BLOCK ≥{D10_PCT:.0f}% 分位 ｜ WARN ≥{WARN_PCT:.0f}% ｜ OK 其余\n")
        print(f"{'代码':<11}{'名称':<10}{'收盘':>9}{'20日':>8}{'分位':>8}{'5日':>8}{'bias20':>8}  判定")
        print("-" * 82)
        icon = {"D10-BLOCK": "🔴 D10-BLOCK", "WARN": "🟡 WARN", "OK": "🟢 OK", "NO_DATA": "⚪ NO_DATA"}
        for r in res:
            if not r["found"]:
                print(f"{r['ts_code']:<11}{'—':<10}{'':>9}{'':>8}{'':>8}{'':>8}{'':>8}  ⚪ {r['note']}")
                continue
            print(f"{r['ts_code']:<11}{r['name']:<10}{r['close'] or 0:>9.2f}"
                  f"{(r['ret_20d'] or 0)*100:>7.1f}%{(r['pct_20d'] or 0):>7.1f}%"
                  f"{(r['ret_5d'] or 0)*100:>7.1f}%{(r['bias_ma20'] or 0)*100:>7.1f}%"
                  f"  {icon[r['verdict']]}")
        blocked = [r["ts_code"] for r in res if r["verdict"] == "D10-BLOCK"]
        warned = [r["ts_code"] for r in res if r["verdict"] == "WARN"]
        print()
        if blocked:
            print(f"⛔ D10 阻断 {len(blocked)} 只：{', '.join(blocked)}")
            print("   证据：≥30亿域 mom_20d D10 实测净超额 −31.3%/年 (t=−2.98)")
            print("   动作：禁止作为加仓/建仓理由（卖出不受本闸约束）")
        if warned:
            print(f"🟡 偏高预警 {len(warned)} 只：{', '.join(warned)}")
        if not blocked and not warned:
            print("✅ 全部通过动量闸门（本闸只做禁止买入，不产生买入信号）")

    return 1 if any(r["verdict"] == "D10-BLOCK" for r in res) else 0


if __name__ == "__main__":
    sys.exit(main())
