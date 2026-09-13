# -*- coding: utf-8 -*-
"""崩盘前黄灯（audit-only）：L1 连降 + Top10 高位拥挤。

不写回 score_v3 / SELECTION_ENGINE。只拦新开（软风控）并在 L1/复盘里提示。
8/18 实证：L1 68→58 且 Top10 5 日中位 >15%，次日 Top10 均 -9.81%。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
TOP10_PATH = ROOT / "output" / "signal_demo_top10.csv"

DROP_MIN = 8.0
RET5_MEDIAN_MIN = 0.15


def detect_pre_crash_watch(
    *,
    l1_drop: float | None,
    top10_median_ret_5d: float | None,
    l1_state: str,
) -> tuple[bool, str]:
    """返回 (是否黄灯, 说明)。已 CRASH/BEAR 不再发前灯。"""
    if (l1_state or "").upper() in ("CRASH", "BEAR"):
        return False, ""
    if l1_drop is None or top10_median_ret_5d is None:
        return False, ""
    if l1_drop >= DROP_MIN and top10_median_ret_5d >= RET5_MEDIAN_MIN:
        reason = (
            f"PRE_CRASH_WATCH：L1连降{l1_drop:.1f}分"
            f"+Top10中位5日{top10_median_ret_5d:.1%}（高位拥挤）"
        )
        return True, reason
    return False, ""


def median_top10_ret_5d(path: Path | None = None) -> float | None:
    p = path or TOP10_PATH
    if not p.exists():
        return None
    df = pd.read_csv(p)
    if df.empty or "ret_5d" not in df.columns:
        return None
    s = pd.to_numeric(df["ret_5d"], errors="coerce").dropna()
    if s.empty:
        return None
    return float(s.median())
