# -*- coding: utf-8 -*-
"""CPO 双轨榜：算力 Top5 + 光模块 Top5（实验轨 cpo_dual_lane）。"""

from __future__ import annotations

import os

import pandas as pd

from scoring import (
    EXPERIMENT_MODE_CPO_DUAL_LANE,
    assert_v2_input_factors,
    get_latest_snapshot,
    score_cross_section,
    top_n_cpo_dual_lane,
    validate_score_v2,
)
from signal_demo import INPUT_PATH, calc_elastic_score
from universe import CANDIDATE_TS_CODES, attach_stock_names

OUTPUT_DIR = "./output"
OUTPUT_TOP = os.path.join(OUTPUT_DIR, "signal_demo_cpo_dual_lane_top10.csv")
OUTPUT_ALL = os.path.join(OUTPUT_DIR, "signal_demo_cpo_dual_lane_all.csv")


def main() -> None:
    if not os.path.exists(INPUT_PATH):
        print(f"错误：{INPUT_PATH} 不存在")
        return
    base = pd.read_csv(INPUT_PATH)
    base["trade_date"] = pd.to_datetime(base["trade_date"])
    base = base[base["ts_code"].isin(CANDIDATE_TS_CODES)]
    assert_v2_input_factors(base)
    latest, snap = get_latest_snapshot(base)
    print(f"最新交易日 {latest.date()} | CPO 双轨 cpo_dual_lane")
    scored = attach_stock_names(
        score_cross_section(snap, experiment_mode=EXPERIMENT_MODE_CPO_DUAL_LANE)
    )
    scored["elastic_score"] = calc_elastic_score(scored)
    validate_score_v2(scored, label="cpo_dual_lane")
    top = top_n_cpo_dual_lane(scored)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    scored.to_csv(OUTPUT_ALL, index=False)
    cols = [
        "trade_date", "ts_code", "name", "theme_tags", "list_channel",
        "score_v2", "rank_today_v2", "ret_5d", "ret_10d", "ret_20d", "elastic_score",
    ]
    cols = [c for c in cols if c in top.columns]
    top[cols].to_csv(OUTPUT_TOP, index=False)
    print(f"全量: {OUTPUT_ALL}")
    print(f"Top10: {OUTPUT_TOP}")
    print(top[cols].to_string(index=False))


if __name__ == "__main__":
    main()
import sys
from pathlib import Path
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


from __future__ import annotations

import sys
from pathlib import Path
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

