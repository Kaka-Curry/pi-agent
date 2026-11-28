#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PIT 股票池快照 CLI（Universe 治理第 1 批）。

用法
----
    python scripts/snapshot_pool.py daily              # 建当日快照（默认今天）
    python scripts/snapshot_pool.py daily --as-of 20260919
    python scripts/snapshot_pool.py daily --dry-run
    python scripts/snapshot_pool.py import-legacy      # 一次性只读导入历史完整名单
    python scripts/snapshot_pool.py import-legacy --dry-run
    python scripts/snapshot_pool.py validate           # 只读校验 chain / hash / 成员数 / mtime
    python scripts/snapshot_pool.py status

只读保证
--------
本脚本**只读** `universe.py`，绝不回写。快照一旦写入：
  - 同日期再次写入 → 报错退出（禁止覆盖）
  - 文件设为只读（chmod 444；失败会记录）
  - 失败会落 `POOLSNAP-YYYYMMDD.FAILED` 占位文件并写入真实错误
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pool_snapshot import (  # noqa: E402
    EXPECTED_MEMBER_COUNT,
    NO_ROSTER_RANGE,
    PoolSnapshotError,
    SnapshotAlreadyExists,
    create_snapshot,
    default_paths,
    discover_legacy_rosters,
    import_legacy_snapshots,
    read_chain,
    universe_file_hash,
    validate_chain,
)


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_daily(args: argparse.Namespace) -> int:
    paths = default_paths(ROOT)
    from datetime import date

    as_of = args.as_of or date.today().strftime("%Y%m%d")
    if args.dry_run:
        _print(
            {
                "dry_run": True,
                "as_of": as_of,
                "target": str(paths.snapshot_file(as_of)),
                "exists": paths.snapshot_file(as_of).exists(),
                "pool_hash": universe_file_hash(ROOT),
                "expected_member_count": EXPECTED_MEMBER_COUNT,
            }
        )
        return 0
    try:
        rec = create_snapshot(as_of, paths, require_exact_date=not args.allow_stale_data)
    except SnapshotAlreadyExists as exc:
        print(f"[拒绝] {exc}", file=sys.stderr)
        return 2
    except PoolSnapshotError as exc:
        print(f"[失败] {type(exc).__name__}: {exc}", file=sys.stderr)
        print(f"已写入占位文件: {paths.failed_file(as_of)}", file=sys.stderr)
        return 1
    _print(rec)
    return 0


def cmd_import_legacy(args: argparse.Namespace) -> int:
    paths = default_paths(ROOT)
    if args.dry_run:
        rosters = discover_legacy_rosters(ROOT)
        _print(
            {
                "dry_run": True,
                "n_dates": len(rosters),
                "dates": {d: len(c) for d, c in sorted(rosters.items())},
                "excluded_range": list(NO_ROSTER_RANGE),
            }
        )
        return 0
    try:
        res = import_legacy_snapshots(paths)
    except PoolSnapshotError as exc:
        print(f"[失败] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    _print(res)
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    paths = default_paths(ROOT)
    res = validate_chain(paths, expected_count=None if args.allow_any_count else None)
    _print(res)
    if not res["ok"]:
        print(f"[校验失败] {len(res['issues'])} 项问题", file=sys.stderr)
        return 1
    print("[校验通过] chain / hash / 成员数 / mtime 全部一致")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    paths = default_paths(ROOT)
    chain = read_chain(paths)
    snap_files = sorted(paths.snapshot_dir.glob("*.parquet")) if paths.snapshot_dir.exists() else []
    failed = sorted(paths.snapshot_dir.glob("*.FAILED")) if paths.snapshot_dir.exists() else []
    last = chain[-1] if chain else None
    _print(
        {
            "pool_hash": universe_file_hash(ROOT),
            "expected_member_count": EXPECTED_MEMBER_COUNT,
            "snapshot_dir": str(paths.snapshot_dir),
            "n_snapshot_files": len(snap_files),
            "n_chain_entries": len(chain),
            "latest_snapshot_id": last.get("snapshot_id") if last else None,
            "latest_n_members": last.get("n_members") if last else None,
            "latest_roster_hash": last.get("roster_hash") if last else None,
            "failed_markers": [str(p) for p in failed],
            "chain_path": str(paths.chain_path),
            "changelog_path": str(paths.changelog_path),
        }
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PIT 股票池快照（只读生产池，不可变快照）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("daily", help="建当日快照")
    p.add_argument("--as-of", default=None, help="YYYYMMDD，默认今天（必须是面板交易日）")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument(
        "--allow-stale-data",
        action="store_true",
        help="显式允许 as_of 不是交易日（用较早行情）；默认拒绝，防止静默写成陈旧快照",
    )
    p.set_defaults(func=cmd_daily)

    p = sub.add_parser("import-legacy", help="一次性只读导入历史完整名单")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_import_legacy)

    p = sub.add_parser("validate", help="只读校验")
    p.add_argument("--allow-any-count", action="store_true", help="不校验 193（历史快照用）")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("status", help="打印当前状态")
    p.set_defaults(func=cmd_status)

    args = ap.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
