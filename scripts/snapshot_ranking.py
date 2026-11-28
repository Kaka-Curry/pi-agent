#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PIT Ranking Snapshot CLI（排序证据治理第 1 批）。

用法
----
    python scripts/snapshot_ranking.py daily                 # 目标日 = PIT 池链最新 as_of
    python scripts/snapshot_ranking.py daily --as-of 20260918
    python scripts/snapshot_ranking.py daily --dry-run
    python scripts/snapshot_ranking.py validate              # 只读校验 chain/hash/mtime/rank
    python scripts/snapshot_ranking.py status
    python scripts/snapshot_ranking.py order                 # 打印推荐运行次序

推荐运行次序
------------
    行情/基本面更新
    → 数据完整性检查
    → POOLSNAP（scripts/snapshot_pool.py daily）
    → RANKSNAP（本脚本 daily）
    → daily_recap
    → paper / monitor
    → 项目 A Decision Card

铁律
----
- **只读** `output/signal_demo_all.csv`（生产入口 `signal_demo.py` 的产物）与 `POOLSNAP-*.parquet`。
- **不重实现打分**：缺字段/产物陈旧 → 失败退出并落 `.FAILED`，绝不伪造或简化 score_v3。
- 同日快照或 `.FAILED` 已存在 → 报错；禁止覆盖 / 补写 / 回填。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ranking_snapshot import (  # noqa: E402
    RankingSnapshotError,
    SnapshotAlreadyExists,
    create_ranking_snapshot,
    default_paths,
    latest_pool_snapshot_date,
    read_chain,
    validate_chain,
)

ORDER_TEXT = """推荐每日运行次序（顺序不可颠倒）：

  1. 行情/基本面更新
  2. 数据完整性检查
  3. POOLSNAP   python scripts/snapshot_pool.py daily
  4. RANKSNAP   python scripts/snapshot_ranking.py daily
  5. daily_recap
  6. paper / monitor
  7. 项目 A Decision Card

失败机制：
  POOLSNAP 缺失/无效            → RANKSNAP 失败，不绕过
  无法调用真实 score_v3         → RANKSNAP 失败，不得用旧 CSV 或简化打分代替
  当日非交易日 / 数据未更新      → RANKSNAP 失败并落 RANKSNAP-YYYYMMDD.FAILED
  hash / 成员 / rank 校验失败    → 不生成成功快照，非零退出
"""


def _p(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


def cmd_daily(args: argparse.Namespace) -> int:
    paths = default_paths(ROOT)
    as_of = args.as_of or latest_pool_snapshot_date(paths)
    if not as_of:
        print("[失败] 无法确定目标日：PIT 池链不存在或为空。请先运行 scripts/snapshot_pool.py",
              file=sys.stderr)
        return 1
    if args.dry_run:
        _p({
            "dry_run": True, "as_of": as_of,
            "target": str(paths.snapshot_file(as_of)),
            "exists": paths.snapshot_file(as_of).exists(),
            "failed_exists": paths.failed_file(as_of).exists(),
            "pool_snapshot": str(paths.pool_file(as_of)),
            "pool_snapshot_exists": paths.pool_file(as_of).exists(),
            "score_output": str(ROOT / "output" / "signal_demo_all.csv"),
            "score_output_exists": (ROOT / "output" / "signal_demo_all.csv").exists(),
        })
        return 0
    try:
        rec = create_ranking_snapshot(as_of, paths)
    except SnapshotAlreadyExists as exc:
        print(f"[拒绝] {exc}", file=sys.stderr)
        return 2
    except RankingSnapshotError as exc:
        print(f"[失败] {type(exc).__name__}: {exc}", file=sys.stderr)
        print(f"已写入留痕: {paths.failed_file(as_of)}", file=sys.stderr)
        return 1
    _p(rec)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    paths = default_paths(ROOT)
    res = validate_chain(paths)
    _p(res)
    if not res["ok"]:
        print(f"[校验失败] {len(res['issues'])} 项问题", file=sys.stderr)
        return 1
    print("[校验通过] chain / roster hash / pool 引用 / rank / mtime / 文件 hash 全部一致")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    paths = default_paths(ROOT)
    chain = read_chain(paths)
    snaps = sorted(paths.snapshot_dir.glob("*.parquet")) if paths.snapshot_dir.exists() else []
    failed = sorted(paths.snapshot_dir.glob("*.FAILED")) if paths.snapshot_dir.exists() else []
    last = chain[-1] if chain else None
    _p({
        "snapshot_dir": str(paths.snapshot_dir),
        "n_snapshot_files": len(snaps),
        "n_chain_entries": len(chain),
        "latest_snapshot_id": last.get("snapshot_id") if last else None,
        "latest_as_of": last.get("as_of") if last else None,
        "latest_n_members": last.get("n_members") if last else None,
        "latest_n_ranked": last.get("n_ranked") if last else None,
        "latest_evidence_status": last.get("evidence_status") if last else None,
        "latest_generated_lag_days": last.get("generated_lag_days") if last else None,
        "latest_pool_snapshot_date": latest_pool_snapshot_date(paths),
        "failed_markers": [str(p) for p in failed],
        "chain_path": str(paths.chain_path),
        "changelog_path": str(paths.changelog_path),
        "score_output": str(ROOT / "output" / "signal_demo_all.csv"),
        "score_output_exists": (ROOT / "output" / "signal_demo_all.csv").exists(),
        "accumulated_days": len({r.get("as_of") for r in chain}),
        "min_days_for_research": 250,
    })
    return 0


def cmd_order(args: argparse.Namespace) -> int:
    print(ORDER_TEXT)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PIT Ranking Snapshot（只读生产打分产物，不可变快照）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("daily", help="建当日 RANKSNAP")
    p.add_argument("--as-of", default=None, help="YYYYMMDD，默认 = PIT 池链最新 as_of")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_daily)

    p = sub.add_parser("validate", help="只读校验")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("status", help="当前状态")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("order", help="打印推荐运行次序")
    p.set_defaults(func=cmd_order)

    args = ap.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
