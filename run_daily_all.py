#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一句话每日全量：复盘 + 相关脚本串跑。

Caller: 人工/定时 CLI（无仓库内其它调用方）
Glob: 无既有 run_daily*.py

用法：
  python run_daily_all.py
  python run_daily_all.py --skip-download
  python run_daily_all.py --with-hermes
  python run_daily_all.py --asof 2026-07-31

顺序（权威图见 daily_core.py 文件头）：
  1. daily_core A+B（打分 + 复盘；晚透镜：T-1/板后仅当落后，延续/卖出反事实每次）
  2. generate_position_action_plan
  3. pipeline_dual_account_v13
  4. hermes_eval_brief
  5. [可选 --with-hermes] Hermes 优化器
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = sys.executable


def _run(label: str, argv: list[str], *, critical: bool = True, extra_env: dict | None = None) -> bool:
    print("\n" + "=" * 60, flush=True)
    print(f"▶ {label}", flush=True)
    print(" ", " ".join(argv), flush=True)
    print("=" * 60, flush=True)
    t0 = time.time()
    env = {**os.environ, "PYTHONUNBUFFERED": "1", **(extra_env or {})}
    r = subprocess.run(argv, cwd=ROOT, env=env)
    dt = time.time() - t0
    if r.returncode != 0:
        msg = f"✗ {label} failed rc={r.returncode} ({dt:.0f}s)"
        if critical:
            print(msg, flush=True)
            raise SystemExit(r.returncode)
        print(f"{msg} — 继续（best-effort）", flush=True)
        return False
    print(f"✓ {label} ({dt:.0f}s)", flush=True)
    return True


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="一句话每日全量复盘")
    ap.add_argument("--skip-download", action="store_true", help="跳过拉行情")
    ap.add_argument("--no-enrichment", action="store_true", help="不跑 enrichment")
    ap.add_argument("--asof", default=None, help="双账户数据日 YYYY-MM-DD")
    ap.add_argument("--skip-dual", action="store_true", help="跳过双账户 pipeline")
    ap.add_argument("--skip-plan", action="store_true", help="跳过明日持仓建议")
    ap.add_argument("--skip-hermes-brief", action="store_true", help="跳过 Hermes 简报")
    ap.add_argument(
        "--with-hermes",
        action="store_true",
        help="再跑 Hermes 优化器（需 hermes CLI；失败不中断）",
    )
    args = ap.parse_args(argv)

    core = [PY, "daily_core.py"]
    if args.skip_download:
        core.append("--skip-download")
    if not args.no_enrichment:
        core.append("--with-enrichment")
    # daily_core 内已跑板后雷达；后续 dual 用环境变量去重
    _run("daily_core 复盘主链", core, critical=True)
    os.environ["BANHOU_ALREADY_RUN"] = "1"

    if not args.skip_plan:
        _run("明日持仓操作建议", [PY, "generate_position_action_plan.py"], critical=False)

    if not args.skip_dual:
        dual = [PY, "pipeline_dual_account_v13.py"]
        if args.asof:
            dual.append(args.asof)
        _run(
            "双账户 pipeline",
            dual,
            critical=False,
            extra_env={"BANHOU_ALREADY_RUN": "1"},
        )

    if not args.skip_hermes_brief:
        _run("Hermes 评估简报", [PY, "feedback/hermes_eval_brief.py"], critical=False)

    if args.with_hermes:
        sh = ROOT / "scripts" / "run_hermes_optimizer_once.sh"
        if sh.exists():
            _run("Hermes 优化器", ["bash", str(sh)], critical=False)
        else:
            print(f"⚠️ 未找到 {sh}，跳过 Hermes 优化器")

    print("\n" + "=" * 60)
    print("每日全量完成。关键产出：")
    print("  output/recap/daily_recap_latest.md")
    print("  limitup_continuation/output/banhou_radar_latest.md")
    print("  limitup_continuation/output/audit_rules.json")
    print("  output/tomorrow_position_action_plan.md")
    print("  output/guardian/dual_pipeline_abc_*.json")
    print("  output/hermes_eval_brief.md")
    print("=" * 60)


if __name__ == "__main__":
    main()
