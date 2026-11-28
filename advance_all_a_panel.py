#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全A面板推进（byday 增量拉取 → panel_long 重建）—— 日链 step 2a。

为什么必须进链（2026-09-30 事故）：
  全A面板 `data/all_a/panel_long.parquet` 自 2026-09-28 起**静默断更**（byday 缺
  09-29/09-30）→ `pit_snapshot_daily.sh` 判定「面板日 ≤ 池链 tail」不推进
  → 缺 `data/ranking_snapshots/RANKSNAP-<d>.parquet`
  → `publish_latest_score_snapshot.py` 硬失败 `V5_ROLE_FILE_MISSING`
  → `output/latest/` **从 09-24 起冻结 4+ 个交易日**，而链每天"看起来正常跑完"。
  根因之一：面板拉取**不在任何定时链里**，只能靠人手动跑。

  同类教训与 C8（整份数据过期）/铁律 86·88 同源：**生产者不在链上 ⇒ 消费者静默用旧数据**。

设计要点：
  · **落后才跑**：面板日 < 行情日 才增量拉取 + 重建；已对齐则秒退（周末/节假日零成本）。
  · 行情日基准 = `data/input_data.csv` 的 max(trade_date)（主链事实），**不用系统日期**
    —— 拿系统日期会把周末/节假日判成"落后"而反复重建。
  · 判定逻辑 `decide()` 是纯函数，有 `test_advance_all_a_panel.py` 守护。
  · 判不出行情日时 → `unknown` → **跳过而非误刷**（宁可不动，也不在信息不足时重建面板）。
  · 拉取或重建失败 → 返回 1（响亮失败）。下游 PIT 快照/发布本来就依赖面板，
    与其让 8b 在最后抛一个 `V5_ROLE_FILE_MISSING`，不如在这里点名原因。

用法：
  python3 advance_all_a_panel.py            # 落后才跑（日链 step 2a）
  python3 advance_all_a_panel.py --force    # 强制重建
  python3 advance_all_a_panel.py --dry-run  # 只判定不执行
  PANEL_ADVANCE_DISABLED=1                  # 紧急停用（跳过）
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
INPUT = ROOT / "data" / "input_data.csv"


def _norm_ymd(v) -> str | None:
    """归一为 YYYYMMDD。必须按字符串解析：pd.to_datetime(20260930) 会当纳秒。"""
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.lower() in {"nan", "nat", "none"}:
        return None
    s = s.replace("-", "").replace("/", "").split(".")[0].split(" ")[0]
    return s[:8] if len(s) >= 8 and s[:8].isdigit() else None


def market_day() -> str | None:
    """最新行情数据日（主链行情表 max(trade_date)）。"""
    try:
        d = pd.read_csv(INPUT, usecols=["trade_date"])
        if d.empty:
            return None
        return _norm_ymd(pd.to_datetime(d["trade_date"]).max())
    except Exception as exc:
        print(f"[panel] ⚠️ 读行情日失败（{type(exc).__name__}: {exc}）")
        return None


def panel_day() -> str | None:
    """面板最新数据日。"""
    try:
        d = pd.read_parquet(PANEL, columns=["date"])
        if d.empty:
            return None
        return _norm_ymd(max(str(x) for x in d["date"]))
    except Exception as exc:
        print(f"[panel] ⚠️ 读面板日失败（{type(exc).__name__}: {exc}）")
        return None


def decide(md: str | None, pd_day: str | None) -> str:
    """纯函数：'skip' | 'run' | 'unknown'。

    unknown 只在「行情日判不出来」时返回 —— 此时**不误刷**（信息不足不动手）。
    """
    if not md:
        return "unknown"
    if not pd_day:
        return "run"  # 面板缺失或损坏 ⇒ 必须重建
    return "run" if pd_day < md else "skip"


def _run(label: str, argv: list[str]) -> int:
    print(f"\n>>> [panel] {label}: {' '.join(argv[1:])}")
    return subprocess.run(argv, cwd=ROOT).returncode


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="全A面板推进（落后才跑）")
    ap.add_argument("--force", action="store_true", help="忽略判定，强制重建")
    ap.add_argument("--dry-run", action="store_true", help="只判定不执行")
    args = ap.parse_args(argv)

    if os.environ.get("PANEL_ADVANCE_DISABLED", "0") == "1":
        print("[panel] PANEL_ADVANCE_DISABLED=1 → 跳过")
        return 0

    md, pdd = market_day(), panel_day()
    action = "run" if args.force else decide(md, pdd)
    print(f"[panel] 行情日={md or '?'} 面板日={pdd or '?'} → {action}")

    if action == "unknown":
        print("[panel] ⚠️ 行情日不可判定 → 本轮跳过（不误刷）。"
              "若持续如此请检查 data/input_data.csv")
        return 0
    if action == "skip":
        print("[panel] 面板已对齐行情日，无需推进")
        return 0
    if args.dry_run:
        print("[panel] --dry-run：不做任何改动")
        return 0

    py = sys.executable
    for label, argv_ in (
        ("byday 交易日历", [py, "fetch_all_a_tushare.py", "cal"]),
        ("byday 增量拉取", [py, "fetch_all_a_tushare.py", "full"]),
        ("panel_long 重建", [py, "build_all_a_panel.py"]),
    ):
        rc = _run(label, argv_)
        if rc != 0:
            print(f"\n❌ [panel] {label} 失败 rc={rc} → 中止；面板未推进到 {md}")
            return 1

    new_pdd = panel_day()
    print(f"\n[panel] 完成：面板日={new_pdd or '?'}（目标 {md}）")
    if md and (not new_pdd or new_pdd < md):
        print(
            f"❌ [panel] 面板仍未对齐行情日 {md}"
            f"（Tushare 当日 daily/daily_basic 可能尚未发布）。\n"
            f"   返回 1 —— 下游 PIT 快照会停在旧日，8b 发布会以 "
            f"V5_ROLE_FILE_MISSING 失败；20:00 兜底任务会再试一次。"
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
