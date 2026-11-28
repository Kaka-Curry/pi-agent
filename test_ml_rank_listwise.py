# -*- coding: utf-8 -*-
"""Listwise 标签与分组：无生产调用。python test_ml_rank_listwise.py"""
import numpy as np
import pandas as pd

from feedback.ml_rank_listwise_ab import decide, sort_and_group, top_relevance


def test_top_relevance_marks_best_ten():
    fwd = np.linspace(0.20, -0.10, 30)
    day = pd.DataFrame({"fwd_5d": fwd})
    g = top_relevance(day)
    assert int((g == 4).sum()) == 10
    assert int((g == 2).sum()) == 10
    assert int((g == 0).sum()) == 10
    assert g[0] == 4
    assert g[-1] == 0


def test_group_sizes_match_days():
    df = pd.DataFrame(
        {
            "trade_date": pd.to_datetime(["2026-01-02"] * 3 + ["2026-01-05"] * 2),
            "ts_code": ["A", "C", "B", "D", "E"],
        }
    )
    out, group = sort_and_group(df)
    assert list(group) == [3, 2]
    assert list(out["ts_code"]) == ["A", "B", "C", "D", "E"]


def test_decide_needs_coverage_and_one_metric():
    fail = decide(0.03, 0.015, 0.035, 0.016, 1.0)
    assert not fail["passed"]
    ic = decide(0.03, 0.015, 0.041, 0.015, 1.0)
    assert ic["passed"]
    lift = decide(0.03, 0.015, 0.03, 0.021, 1.0)
    assert lift["passed"]
    nocov = decide(0.05, 0.03, 0.05, 0.03, 0.5)
    assert not nocov["passed"]


if __name__ == "__main__":
    test_top_relevance_marks_best_ten()
    test_group_sizes_match_days()
    test_decide_needs_coverage_and_one_metric()
    print("ok")
