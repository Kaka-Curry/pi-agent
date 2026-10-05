#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PIT Ranking Snapshot 只读健康监控 CLI（排序证据治理第 2 批）。

用法
----
    python scripts/monitor_ranking_pit.py daily                  # 目标日 = 最新 RANKSNAP
    python scripts/monitor_ranking_pit.py daily --as-of 20260918
    python scripts/monitor_ranking_pit.py validate               # 只读校验，无写入
    python scripts/monitor_ranking_pit.py status

铁律
----
- **只读**。不创建 / 修改 / 删除 / 回填 POOLSNAP / RANKSNAP，不碰两条 chain.jsonl。
- 唯一写入目录：`output/research/ranking_pit_monitor/`（append-only）。
- 同日日报已存在 → 拒绝覆盖。
- 引用日无快照 → 输出报告 + CRITICAL alert，**但不创建也不修复** RANKSNAP。
- 不编辑任何 cron / launchd / systemd / shell profile。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ranking_pit_monitor import (  # noqa: E402
    MonitorError,
    ReportExists,
    collect,
    default_paths,
    render_markdown,
    status,
    validate_only,
    write_report,
)


def _p(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


def cmd_daily(args: argparse.Namespace) -> int:
    try:
        rep = collect(ROOT, args.as_of)
    except MonitorError as exc:
        print(f"[失败] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    paths = default_paths(ROOT)
    md = paths.report_md(rep["as_of"])
    if args.dry_run:
        _p({"dry_run": True, "as_of": rep["as_of"], "would_write": [str(md), str(paths.report_json(rep["as_of"]))],
            "severity_counts": rep["severity_counts"],
            "alerts": [f"{a['severity']}:{a['category']}" for a in rep["alerts"]]})
        return 0
    try:
        out = write_report(rep, paths)
    except ReportExists as exc:
        print(f"[拒绝] {exc}", file=sys.stderr)
        return 2
    sev = rep["severity_counts"]
    print(f"[完成] as_of={rep['as_of']} | CRITICAL={sev.get('CRITICAL', 0)} "
          f"WARN={sev.get('WARN', 0)} INFO={sev.get('INFO', 0)}")
    _p(out)
    print(f"\n只读声明：未创建/修改/删除/回填任何 POOLSNAP 或 RANKSNAP。")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    res = validate_only(ROOT)
    _p(res)
    if not res["ok"]:
        print(f"[校验失败] {len(res['issues'])} 项问题", file=sys.stderr)
        return 1
    print("[校验通过] 快照 / 链 / 成员 / roster hash / 文件 hash 一致（无写入）")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    _p(status(ROOT))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PIT Ranking Snapshot 只读健康监控")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("daily", help="生成当日只读监控日报")
    p.add_argument("--as-of", default=None, help="YYYYMMDD；默认 = 最新 RANKSNAP")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_daily)

    p = sub.add_parser("validate", help="只读校验（无写入）")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("status", help="只读状态")
    p.set_defaults(func=cmd_status)

    args = ap.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
