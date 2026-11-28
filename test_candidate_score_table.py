# -*- coding: utf-8 -*-
"""候选复盘表：基本列 + overlay 不写 score_v3。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from candidate_score_table import (
    merge_scoreboard_cols,
    scoreboard_table,
    setup_flag,
    write_candidate_scoreboard_md,
)


class CandidateScoreTableTests(unittest.TestCase):
    def test_setup_flag_and_table_columns(self):
        df = pd.DataFrame(
            [
                {
                    "ts_code": "300408.SZ",
                    "name": "三环",
                    "close": 124.36,
                    "ret_1d": 0.02,
                    "ret_5d": 0.14,
                    "score_eligible_rank": True,
                    "score_v3": 0.710,
                    "ml_rank": 0.249,
                    "final_score": 0.717,
                    "v3_lead_chase": False,
                    "v3_accel_setup": False,
                    "v3_prewave_setup": True,
                    "v3_lead_setup": False,
                }
            ]
        )
        self.assertEqual(setup_flag(df.iloc[0]), "浪前")
        md = scoreboard_table(df)
        header = md.split("\n")[0]
        for col in ("收", "1d", "elig", "旗", "阶段", "v3", "ml", "final"):
            self.assertIn(col, header)
        self.assertIn("124.36", md)
        self.assertIn("是", md)
        self.assertIn("浪前", md)

    def test_merge_scoreboard_cols_fills_missing(self):
        left = pd.DataFrame([{"ts_code": "300408.SZ", "name": "三环"}])
        right = pd.DataFrame(
            [{"ts_code": "300408.SZ", "close": 10.0, "ret_1d": -0.01, "ml_rank": 0.5}]
        )
        out = merge_scoreboard_cols(left, right)
        self.assertEqual(float(out.iloc[0]["close"]), 10.0)
        self.assertEqual(float(out.iloc[0]["ml_rank"]), 0.5)

    def test_write_md_does_not_claim_production(self):
        df = pd.DataFrame(
            [
                {
                    "trade_date": "2026-09-11",
                    "ts_code": "300408.SZ",
                    "name": "三环",
                    "close": 124.36,
                    "ret_1d": 0.01,
                    "ret_5d": 0.10,
                    "score_eligible_rank": True,
                    "score_v3": 0.71,
                    "ml_rank": 0.25,
                    "final_score": 0.72,
                    "final_rank": 0.80,
                }
            ]
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "candidate_ml_20260911.md"
            out = write_candidate_scoreboard_md(df, "2026-09-11", path=path)
            text = out.read_text(encoding="utf-8")
        self.assertIn("不写回主分 score_v4", text)
        self.assertIn("overlay", text)
        self.assertIn("300408.SZ", text)
        self.assertIn("v3_rank", text)


if __name__ == "__main__":
    unittest.main()
