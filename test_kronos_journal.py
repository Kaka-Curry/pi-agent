# -*- coding: utf-8 -*-
"""Kronos 账本：发出可证伪，到期结算。不写 score_v3。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from kronos_journal import (
    emit_rows,
    is_wild,
    load_journal,
    settle_journal,
    write_scoreboard,
)


class KronosJournalTests(unittest.TestCase):
    def test_wild_when_median_too_large(self):
        self.assertTrue(is_wild(0.20, [100, 110, 120], 100.0))
        self.assertFalse(is_wild(0.03, [100, 101, 102], 100.0))

    def test_wild_when_path_span_huge(self):
        self.assertTrue(is_wild(0.05, [100, 200, 50], 100.0))

    def test_emit_is_idempotent_same_day_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "j.json"
            r = {
                "ts_code": "688167.SH",
                "name": "炬光科技",
                "direction": "down",
                "fwd_median_ret": -0.04,
                "fwd_end_ret": -0.05,
                "last_close": 286.6,
                "pred_closes": [280, 275, 270, 268, 265],
                "source": "holding",
            }
            a = emit_rows([r], asof="20260911", path=path)
            b = emit_rows([r], asof="20260911", path=path)
            self.assertEqual(len(a["rows"]), 1)
            self.assertEqual(len(b["rows"]), 1)

    def test_settle_fills_t5_and_dir_hit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "j.json"
            emit_rows(
                [
                    {
                        "ts_code": "300760.SZ",
                        "name": "迈瑞医疗",
                        "direction": "up",
                        "fwd_median_ret": 0.03,
                        "fwd_end_ret": 0.04,
                        "last_close": 100.0,
                        "pred_closes": [101, 102, 103, 104, 105],
                        "source": "holding",
                    }
                ],
                asof="20260904",
                path=path,
            )
            dates = pd.bdate_range("2026-09-04", periods=8)
            bars = pd.DataFrame(
                {
                    "ts_code": ["300760.SZ"] * 8,
                    "trade_date": dates,
                    "close": [100, 101, 102, 103, 104, 108, 109, 110],
                }
            )
            j = settle_journal(bars, path=path)
            row = j["rows"][0]
            self.assertTrue(row["settled"])
            self.assertAlmostEqual(float(row["actual_ret"]), 0.08, places=4)
            self.assertTrue(row["dir_hit"])

    def test_scoreboard_marks_open_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpath = Path(tmp) / "j.json"
            md = Path(tmp) / "sb.md"
            emit_rows(
                [
                    {
                        "ts_code": "300776.SZ",
                        "name": "帝尔激光",
                        "direction": "down",
                        "fwd_median_ret": -0.05,
                        "last_close": 109.0,
                        "source": "holding",
                    }
                ],
                asof="20260911",
                path=jpath,
            )
            text = write_scoreboard(load_journal(jpath), md)
            self.assertIn("未到期", text)
            self.assertIn("帝尔激光", text)
            self.assertIn("不写回 score_v3", text)


if __name__ == "__main__":
    unittest.main()
