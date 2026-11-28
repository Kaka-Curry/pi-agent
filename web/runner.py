# -*- coding: utf-8 -*-
"""本机子进程：跑 daily_core / 明日计划等，供 Streamlit 展示日志。"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable


def _stream(cmd: list[str], cwd: Path) -> Iterator[str]:
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        yield line.rstrip("\n")
    proc.wait()
    yield f"\n[exit code {proc.returncode}]"


def run_daily_full(*, skip_download: bool = False) -> Iterator[str]:
    cmd = [PYTHON, "daily_core.py"]
    if skip_download:
        cmd.append("--skip-download")
    yield from _stream(cmd, ROOT)


def run_dual_ranking() -> Iterator[str]:
    yield from _stream([PYTHON, "feedback/v3_dual_ranking_daily.py"], ROOT)


def run_position_plan() -> Iterator[str]:
    yield from _stream([PYTHON, "generate_position_action_plan.py"], ROOT)


def run_full_chain(*, skip_download: bool = False) -> Iterator[str]:
    """下载→因子→打分→复盘→明日计划（与桌面一键脚本一致的核心步骤）。"""
    yield from run_daily_full(skip_download=skip_download)
    yield ""
    yield "[step] feedback/v3_dual_ranking_daily.py"
    yield from run_dual_ranking()
    yield ""
    yield "[step] generate_position_action_plan.py"
    yield from run_position_plan()
