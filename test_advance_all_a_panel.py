# -*- coding: utf-8 -*-
"""守卫：全A面板推进已接入定时链（2026-09-30 事故后新增）。

事故：全A面板 `data/all_a/panel_long.parquet` 自 2026-09-28 起**静默断更**
（byday 缺 09-29/09-30，`fetch_all_a_tushare.py` 撞系统代理报 JSONDecodeError，
而该脚本不在任何定时链里）⇒ `pit_snapshot_daily.sh` 的「面板 > 池链 tail」判据永远
不成立 ⇒ POOLSNAP/RANKSNAP 不推进 ⇒ 8b 发布硬失败 V5_ROLE_FILE_MISSING
⇒ `output/latest/` 从 2026-09-24 起**静默冻结 4+ 个交易日**。

本测试钉住三件事：
  1. 判定逻辑（纯函数）正确，尤其「判不出行情日 ⇒ 不误刷」；
  2. 两个入口都接了：主链 step 2a + 20:00 兜底（pit_snapshot_daily.sh 前置）；
  3. 面板推进步骤排在 PIT 快照（2c/2d）**之前**。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
CHAIN = ROOT / "run_daily_decision.sh"
PIT = ROOT / "pit_snapshot_daily.sh"
DRIVER = ROOT / "advance_all_a_panel.py"


def test_driver_exists_and_syntax_ok():
    assert DRIVER.exists(), "advance_all_a_panel.py 缺失"
    import py_compile

    py_compile.compile(str(DRIVER), doraise=True)


def test_decide_rules():
    from advance_all_a_panel import decide

    assert decide("20260930", "20260930") == "skip"     # 已对齐
    assert decide("20260930", "20260928") == "run"      # 面板落后
    assert decide("20260930", None) == "run"            # 面板缺失/损坏 ⇒ 必须重建
    # 行情日判不出 ⇒ 不误刷（信息不足时不动手）
    assert decide(None, "20260928") == "unknown"
    assert decide(None, None) == "unknown"
    # 面板超前（不应发生）也不重建 —— 不倒退
    assert decide("20260930", "20261001") == "skip"


def test_norm_ymd_parses_int_and_iso():
    from advance_all_a_panel import _norm_ymd

    assert _norm_ymd(20260930) == "20260930"          # 整数不得被当纳秒
    assert _norm_ymd("2026-09-30") == "20260930"
    assert _norm_ymd("2026-09-30 00:00:00") == "20260930"
    assert _norm_ymd(None) is None
    assert _norm_ymd(float("nan")) is None


def test_chain_declares_step_2a_before_pit_steps():
    src = CHAIN.read_text(encoding="utf-8")
    known = set(re.search(r'KNOWN_STEPS="([^"]+)"', src).group(1).split())
    assert "2a" in known, "step 2a 未同步到 KNOWN_STEPS"
    assert "advance_all_a_panel.py" in src, "主链未调用 advance_all_a_panel.py"
    assert src.index("step 2a") < src.index("step 2c"), (
        "面板推进必须早于 PIT 快照（快照判据依赖面板新鲜）"
    )


def test_pit_script_advances_panel_first():
    """20:00 兜底（launchd 直调 pit_snapshot_daily.sh）也必须先推面板。

    plist 有守护测试要求直调本脚本（禁止包 shell 字符串），所以兜底只能在脚本内部接。
    """
    src = PIT.read_text(encoding="utf-8")
    assert "advance_all_a_panel.py" in src, "pit_snapshot_daily.sh 未接面板推进（20:00 兜底会失效）"
    assert "PANEL_ADVANCE_DISABLED" in src, "应提供停用开关"
    # 必须在读面板环境探测（写 panel_long 之后才探测）之前调用
    assert src.index("advance_all_a_panel.py") < src.index("PANEL_DATE=\"$("), (
        "面板推进必须早于环境探测，否则探测到的仍是旧面板日"
    )


def test_pit_script_syntax_ok():
    import subprocess

    r = subprocess.run(["/bin/bash", "-n", str(PIT)], capture_output=True, text=True)
    assert r.returncode == 0, f"pit_snapshot_daily.sh 语法错误: {r.stderr}"
