# -*- coding: utf-8 -*-
"""宏观事件窗：对齐日、累计收益、不写权重。"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from macro_event_study import (
    back_return,
    first_session,
    fwd_return,
    run,
    write_outputs,
)


def _panel():
    rows = []
    dates = [f"2022010{i}" for i in range(3, 8)] + ["20220110", "20220111"]
    for d in dates:
        rows.append({"ts_code": "B.SH", "date": d, "ret_1d": 0.01, "industry": "银行"})
        rows.append({"ts_code": "G.SZ", "date": d, "ret_1d": -0.01, "industry": "半导体"})
        rows.append({"ts_code": "U.SZ", "date": d, "ret_1d": 0.0, "industry": "食品"})
    return pd.DataFrame(rows)


def _cal(tmp: Path) -> Path:
    cal = {
        "_meta": {"panel": "tmp", "window": "test"},
        "themes": {"BANKS": ["银行"], "GROWTH": ["半导体"], "AGRI": ["食品"]},
        "family_book": {"FED_HIKE": {"long": "BANKS", "short": "GROWTH"}},
        "events": [
            {
                "id": "t_hike",
                "us_date": "2022-01-03",
                "family": "FED_HIKE",
                "react": "next",
                "title": "测试加息",
            }
        ],
    }
    p = tmp / "cal.json"
    p.write_text(json.dumps(cal), encoding="utf-8")
    return p


def test_first_session_next_skips_event_day():
    dates = ["20220103", "20220104", "20220105"]
    assert first_session(dates, "2022-01-03", "next") == "20220104"
    assert first_session(dates, "2022-01-03", "same") == "20220103"


def test_fwd_return_compounds():
    s = pd.Series([0.01, 0.01, 0.01], index=["20220104", "20220105", "20220106"])
    got = fwd_return(s, "20220104", 2)
    assert got is not None
    assert abs(got - (1.01 * 1.01 - 1)) < 1e-12


def test_back_return_excludes_t0():
    s = pd.Series([-0.02, -0.02, 0.05], index=["20220104", "20220105", "20220106"])
    got = back_return(s, "20220106", 2)
    assert got is not None
    assert abs(got - (0.98 * 0.98 - 1)) < 1e-12


def test_outlier_does_not_explode_uni(tmp_path):
    p = _panel()
    p.loc[p["ts_code"] == "U.SZ", "ret_1d"] = 2004.0
    result = run(calendar_path=_cal(tmp_path), panel=p)
    uni5 = result["rows"][0]["uni_5d"]
    assert uni5 is not None and abs(uni5) < 0.5


def test_hike_spread_positive(tmp_path):
    result = run(calendar_path=_cal(tmp_path), panel=_panel())
    assert result["writes_score_v3"] is False
    assert len(result["rows"]) == 1
    r = result["rows"][0]
    assert r["t0"] == "2022-01-04"
    assert r["spread_5d"] is not None and r["spread_5d"] > 0
    assert r["hit_5d"] == 1
    md, csv = write_outputs(result, tmp_path / "a.md", tmp_path / "a.csv")
    text = md.read_text(encoding="utf-8")
    assert "FED_HIKE" in text
    assert "不确定窗" in text
    assert csv.exists()
    src = Path(__file__).with_name("macro_event_study.py").read_text(encoding="utf-8")
    assert "SCORE_WEIGHTS_JSON" not in src
