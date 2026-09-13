# -*- coding: utf-8 -*-
"""scoring 核心数学的黄金快照测试（防拆分/重构改变行为）。

背景：scoring.py 的核心入口（score_cross_section / score_v3）此前零直接测试。
本测试在固定快照输入（tests/fixtures/scoring_snapshot.csv，2026-09-11 全截面 193 只）
上跑 score_cross_section，对关键输出列做 md5 哈希断言。

任何数学/权重/列变化都会让哈希失配 → 拆分 scoring.py 前先让它绿，拆完再跑必须仍绿。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from scoring import score_cross_section, set_weights_override

FIXTURE = Path(__file__).resolve().parent / "tests" / "fixtures" / "scoring_snapshot.csv"

# 冻结权重：消除 output/score_v2_weights.json 每日变化带来的外部依赖
_FROZEN_WEIGHTS = {"trend": 0.2, "pullback": 0.15, "vol": 0.35, "ram": 0.3}

_GOLDEN_HASH = "f058efec3eaad42391f164967fd6e9aa"

_KEY_COLS = [
    "score_v2",
    "rank_today_v2",
    "score_v3",
    "rank_today_v3",
    "score_v3_base",
    "score_v3_1d",
    "score_v2_factor",
]


def _hash_columns(df: pd.DataFrame, cols: list[str]) -> str:
    sub = df[[c for c in cols if c in df.columns]]
    return hashlib.md5(
        pd.util.hash_pandas_object(sub, index=True).values.tobytes()
    ).hexdigest()


def _run() -> pd.DataFrame:
    set_weights_override(_FROZEN_WEIGHTS)
    df = pd.read_csv(FIXTURE, dtype={"ts_code": str})
    return score_cross_section(df)


def test_score_cross_section_golden_hash():
    out = _run()
    assert _hash_columns(out, _KEY_COLS) == _GOLDEN_HASH


def test_score_v3_fully_scored():
    out = _run()
    assert out["score_v3"].notna().sum() == len(out)
    assert out["score_v2"].notna().sum() == len(out)


def test_score_v3_in_0_1_range():
    out = _run()
    assert (out["score_v3"].dropna() >= 0).all()
    assert (out["score_v3"].dropna() <= 1).all()
