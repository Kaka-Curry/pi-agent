# -*- coding: utf-8 -*-
"""a_stock 阶段透镜：持仓要有中文名；结构核对不写 score_v3。"""
from __future__ import annotations

import unittest

import pandas as pd

from feedback.a_stock_ml_lens import (
    _phase_verdict,
    _stock_name,
    _structure_label,
    refine_phase,
)


class AStockMlLensTests(unittest.TestCase):
    def test_structure_decline_after_many_days_below(self):
        close = list(range(140, 80, -1))
        df = pd.DataFrame({"close": close})
        self.assertEqual(_structure_label(df), "退潮")

    def test_structure_break_one_day(self):
        close = [100.0] * 19 + [98.0]
        df = pd.DataFrame({"close": close})
        self.assertEqual(_structure_label(df), "刚破MA20")

    def test_verdict_main_rise_too_wide_for_accel(self):
        self.assertEqual(_phase_verdict("主升期", "加速"), "过宽")
        self.assertEqual(_phase_verdict("主升期", "刚破MA20"), "错")
        self.assertEqual(_phase_verdict("退潮期", "退潮"), "对")
        self.assertEqual(_phase_verdict("刚破MA20", "刚破MA20"), "对")
        self.assertEqual(_phase_verdict("加速期", "加速"), "对")

    def test_asof_cuts_bars_after_signal_date(self):
        from feedback.a_stock_ml_lens import _asof_daily

        df = pd.DataFrame(
            {
                "trade_date": pd.to_datetime(["2026-09-10", "2026-09-11", "2026-09-12"]),
                "close": [100.0, 101.0, 90.0],
            }
        )
        cut = _asof_daily(df, "20260911")
        self.assertEqual(len(cut), 2)
        self.assertEqual(float(cut["close"].iloc[-1]), 101.0)

    def test_refine_demotes_main_rise_on_break_ma20(self):
        out = refine_phase(
            engine_phase="MAIN_RISE",
            structure="刚破MA20",
            chase_allowed=True,
        )
        self.assertEqual(out["market_phase"], "DIVERGENCE")
        self.assertEqual(out["phase_zh"], "刚破MA20")
        self.assertFalse(out["chase_allowed"])
        self.assertEqual(out["overlay"], "break_ma20")

    def test_refine_mixed_demotes_main_rise(self):
        out = refine_phase(
            engine_phase="MAIN_RISE",
            structure="混杂",
            chase_allowed=True,
        )
        self.assertEqual(out["market_phase"], "UNKNOWN")
        self.assertEqual(out["phase_zh"], "未分类")
        self.assertFalse(out["chase_allowed"])
        self.assertEqual(out["overlay"], "mixed_demote")

    def test_refine_promotes_accel_when_bias_wide(self):
        out = refine_phase(
            engine_phase="MAIN_RISE",
            structure="加速",
            chase_allowed=True,
        )
        self.assertEqual(out["market_phase"], "ACCELERATION")
        self.assertEqual(out["phase_zh"], "加速期")
        self.assertFalse(out["chase_allowed"])
        self.assertEqual(out["overlay"], "bias_accel")

    def test_refine_unknown_forbids_chase(self):
        out = refine_phase(
            engine_phase="UNKNOWN",
            structure="混杂",
            chase_allowed=True,
        )
        self.assertEqual(out["market_phase"], "UNKNOWN")
        self.assertEqual(out["phase_zh"], "未分类")
        self.assertFalse(out["chase_allowed"])
        self.assertEqual(out["overlay"], "unknown_no_chase")

    def test_refine_structure_decline_overrides_engine(self):
        out = refine_phase(
            engine_phase="UNKNOWN",
            structure="退潮",
            chase_allowed=True,
        )
        self.assertEqual(out["market_phase"], "DECLINE")
        self.assertEqual(out["phase_zh"], "退潮期")
        self.assertFalse(out["chase_allowed"])

    def test_refine_keeps_true_main_rise(self):
        out = refine_phase(
            engine_phase="MAIN_RISE",
            structure="主升",
            chase_allowed=True,
        )
        self.assertEqual(out["market_phase"], "MAIN_RISE")
        self.assertEqual(out["phase_zh"], "主升期")
        self.assertTrue(out["chase_allowed"])
        self.assertIsNone(out["overlay"])

    def test_stock_name_keeps_holdings_name(self):
        self.assertEqual(_stock_name("688167.SH", "炬光科技"), "炬光科技")

    def test_scoreboard_entries_takes_three_tops(self):
        from feedback.a_stock_ml_lens import _scoreboard_entries

        df = pd.DataFrame(
            [
                {"ts_code": "300408.SZ", "name": "三环集团", "score_v3": 0.9, "ml_rank": 0.1, "final_rank": 0.5},
                {"ts_code": "603256.SH", "name": "宏和科技", "score_v3": 0.2, "ml_rank": 0.99, "final_rank": 0.8},
                {"ts_code": "301183.SZ", "name": "东田微", "score_v3": 0.8, "ml_rank": 0.5, "final_rank": 0.95},
            ]
        )
        got = {(c, src) for c, _, src in _scoreboard_entries(df, max_n=1)}
        self.assertIn(("300408.SZ", "v3"), got)
        self.assertIn(("603256.SH", "ml"), got)
        self.assertIn(("301183.SZ", "final"), got)

    def test_plan_entries_reads_monday_and_prewave(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from feedback.a_stock_ml_lens import _plan_entries

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            monday = root / "monday_e_plan.json"
            monday.write_text(
                '{"planned":{"aggressive":{"open":['
                '{"ts_code":"301486.SZ","name":"致尚科技"}'
                ']},"stable":{"open":['
                '{"ts_code":"301095.SZ","name":"广立微"}'
                ']}}}',
                encoding="utf-8",
            )
            prewave = root / "prewave_now_plan.json"
            prewave.write_text(
                '{"open":[{"ts_code":"300408.SZ","name":"三环集团"},'
                '{"ts_code":"301486.SZ","name":"重复致尚"}]}',
                encoding="utf-8",
            )
            got = _plan_entries([monday, prewave])
        codes = [c for c, _, _ in got]
        self.assertEqual(codes, ["301486.SZ", "301095.SZ", "300408.SZ"])
        self.assertEqual(got[0][1], "致尚科技")
        self.assertEqual(got[0][2], "plan")
        self.assertEqual(got[1][2], "plan")
        self.assertEqual(got[2][2], "prewave")


if __name__ == "__main__":
    unittest.main()
