#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中线候选（光链 / 半导体）筛选器 —— 从当日 signal_demo_all.csv 派生子集。

═══ 为什么要有这个脚本（2026-09-17 立）═══
这段逻辑原先**只以「内联 python 片段」形式存在于 16:30 数据更新任务的 prompt 里**
（框架内没有任何 .py/.sh 生成它，grep midline_photonic_semi 在代码里为 0 命中）。
而那条任务实测在 17:53 跑完 —— **早于当日 signal_demo_all.csv 就绪**
（adjusted_score 由 ml_daily_score 算，主链 daily_core.py:505 内部调用它，
实测 9/16 的 signal_demo_all.csv 到 21:14 才落定）。

于是它**恒产出「文件名是今日、内容是昨日」的文件**，实测复现：
    midline_photonic_semi_20260916.csv -> 内含 trade_date 2026-09-15
    midline_photonic_semi_20260914.csv -> 内含 trade_date 2026-09-11
    midline_photonic_semi_20260909.csv -> 内含 trade_date 2026-09-08   （连续复现）
只有 9/15 那次（20:05 跑，意外晚于主链）内容日才是对的。

本脚本做两件事：
  1. 把逻辑从 prompt 搬进代码（可被 Grep、可被测试、不再依赖某条任务的记忆）；
  2. **文件名 = 数据日**（不是运行日），从根上消除「文件名与内容错位」；
     并在数据日落后时**显式报错退出**，而不是静默产出一份看起来正常的旧货。

═══ 用法 ═══
    ./.venv/bin/python midline_photonic_semi.py              # 严格模式：数据日必须==最近交易日
    ./.venv/bin/python midline_photonic_semi.py --allow-stale # 容忍滞后（仅用于补历史）
    ./.venv/bin/python midline_photonic_semi.py --top 10
退出码：0 正常 ｜ 2 数据日滞后（已产出文件但带 --allow-stale 时仍返回 2 以示警）｜ 1 真故障
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
SIGNAL_ALL = ROOT / "output" / "signal_demo_all.csv"
LIMIT_DAILY = ROOT / "data" / "market_limit_daily.csv"
OUT_DIR = ROOT / "output"

# 光链 / 半导体 关键词（沿用 2026-09-16 任务口径；命中 theme_tags 任一即入池）
KEYWORDS = [
    "半导", "光", "芯片", "CPO", "通信", "光电", "化合物半导体",
    "硅片", "晶圆", "刻蚀", "封测", "存储", "PCB", "算力",
]

# 排序基准优先级：adjusted_score（含 L1/L2 + ML 调整，权威）→ final_score → score_v3
SCORE_CANDIDATES = ["adjusted_score", "final_score", "score_v3"]


def _latest_trade_date() -> str | None:
    """最近交易日（YYYY-MM-DD），取自 market_limit_daily.csv。"""
    if not LIMIT_DAILY.exists():
        return None
    try:
        s = pd.read_csv(LIMIT_DAILY)["trade_date"].astype(str).max()
    except Exception:
        return None
    s = s.strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s or None


def main() -> int:
    ap = argparse.ArgumentParser(description="光链/半导体中线候选筛选")
    ap.add_argument("--allow-stale", action="store_true",
                    help="数据日落后于最近交易日时仍产出（会打 WARN，退出码仍为 2）")
    ap.add_argument("--top", type=int, default=5, help="stdout 打印 Top N（默认 5）")
    args = ap.parse_args()

    if not SIGNAL_ALL.exists():
        print(f"❌ 找不到 {SIGNAL_ALL}（主链未产出）")
        return 1

    d = pd.read_csv(SIGNAL_ALL)
    if d.empty or "trade_date" not in d.columns:
        print(f"❌ {SIGNAL_ALL.name} 为空或缺 trade_date 列")
        return 1

    dates = pd.to_datetime(d["trade_date"].astype(str), errors="coerce")
    data_date = str(dates.max().date())
    sub = d[dates == dates.max()].copy()

    expected = _latest_trade_date()
    stale = bool(expected and data_date != expected)
    if stale:
        print(f"⚠️  数据日滞后：signal_demo_all.csv 最新数据日 = {data_date}，"
              f"最近交易日 = {expected}（差 {pd.Timestamp(expected) - pd.Timestamp(data_date)}）")
        print("    ⇒ 文件已按『数据日』命名，不会被误当作当日候选。")
        if not args.allow_stale:
            print("    ⇒ 严格模式：不产出。请等主链 / ml_daily_score 跑完后再执行；"
                  "确需补历史请加 --allow-stale。")
            return 2

    # ── 关键词过滤：优先 theme_tags；缺失/全空则降级到 sector ──
    basis_col, degraded = "theme_tags", False
    if "theme_tags" not in sub.columns or sub["theme_tags"].fillna("").astype(str).str.strip().eq("").all():
        degraded = True
        for cand in ("sector", "industry", "sw_l1"):
            if cand in sub.columns and not sub[cand].fillna("").astype(str).str.strip().eq("").all():
                basis_col = cand
                break
        else:
            print(f"❌ theme_tags 缺失且无 sector/industry 可回退 —— 拒绝静默产出空文件")
            return 1
        print(f"⚠️  theme_tags 缺失或全空，已降级为按 `{basis_col}` 过滤")

    tag = sub[basis_col].fillna("").astype(str)
    sub = sub[tag.apply(lambda t: any(w in t for w in KEYWORDS))].copy()

    # ── 排序基准 ──
    score_col = next((c for c in SCORE_CANDIDATES if c in sub.columns), None)
    if score_col is None:
        print(f"❌ 排序列全缺：{SCORE_CANDIDATES} 一个都没有")
        return 1
    if score_col != "adjusted_score":
        print(f"⚠️  adjusted_score 缺失，排序降级为 `{score_col}`（口径与主链不同，报告中须点名）")
    sub = sub.sort_values(score_col, ascending=False)
    sub["score_basis"] = score_col
    sub["filter_basis"] = basis_col

    out = OUT_DIR / f"midline_photonic_semi_{data_date.replace('-', '')}.csv"
    sub.to_csv(out, index=False, encoding="utf-8-sig")

    size_kb = out.stat().st_size / 1024
    print(f"✅ {out.name}  {len(sub)} 只 / {len(sub.columns)} 列 / {size_kb:.0f} KB")
    print(f"   数据日={data_date}  排序={score_col}  过滤源={basis_col}"
          f"{'  (降级)' if degraded else ''}")
    if stale:
        print(f"   ⚠️ 数据日 != 最近交易日（{expected}）—— 本文件不是当日候选，勿用于当日决策")

    show = min(args.top, len(sub))
    if show:
        print(f"\n   Top{show}（非交易信号，仅供人工观察）：")
        for _, r in sub.head(show).iterrows():
            print(f"     {r['ts_code']} {str(r.get('name','')):<6} "
                  f"{score_col}={r[score_col]:.4f}  conf={r.get('overlay_conf', '-')}")
    return 2 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
