# -*- coding: utf-8 -*-
"""CPO 产品主榜：cpo_product（breakout 公式）+ 核心10 / 观察5。

主输出 `signal_demo_cpo_primary.csv`（与 core_watch_15 同内容）。
辅助：`--experimental` 时额外写双轨 Top5+5、cpo_enriched 实验榜。
"""

from __future__ import annotations

import sys
from pathlib import Path
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import argparse
import os

import pandas as pd

from scoring import (
    EXPERIMENT_MODE_CPO_DUAL_LANE,
    EXPERIMENT_MODE_CPO_ENRICHED,
    assert_v2_input_factors,
    build_cpo_product_list,
    get_latest_snapshot,
    score_cpo_product_cross_section,
    top_n_cpo_dual_lane,
    top_n_cpo_core_watch,
    validate_score_v2,
)
from signal_demo import INPUT_PATH, calc_elastic_score
from universe import CANDIDATE_TS_CODES, attach_stock_names

OUT = "./output"

PRIMARY_COLS = [
    "trade_date",
    "ts_code",
    "name",
    "theme_tags",
    "list_channel",
    "score_v2",
    "rank_today_v2",
    "ret_5d",
    "ret_10d",
]


def _write(top: pd.DataFrame, path: str, cols: list[str]) -> None:
    os.makedirs(OUT, exist_ok=True)
    cols = [c for c in cols if c in top.columns]
    top[cols].to_csv(path, index=False)
    print(path)
    print(top[cols].to_string(index=False))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--experimental",
        action="store_true",
        help="额外输出双轨 Top5+5 与 cpo_enriched 实验榜",
    )
    args = ap.parse_args()

    if not os.path.exists(INPUT_PATH):
        print(f"缺少 {INPUT_PATH}")
        return

    base = pd.read_csv(INPUT_PATH)
    base["trade_date"] = pd.to_datetime(base["trade_date"])
    base = base[base["ts_code"].isin(CANDIDATE_TS_CODES)]
    assert_v2_input_factors(base)
    latest, snap = get_latest_snapshot(base)
    print(f"最新交易日 {latest.date()} | CPO 产品轨 cpo_product（breakout）+ 核心10/观察5")

    scored = attach_stock_names(score_cpo_product_cross_section(snap))
    scored["elastic_score"] = calc_elastic_score(scored)
    validate_score_v2(scored, label="cpo_product")
    product = build_cpo_product_list(scored)
    _write(product, f"{OUT}/signal_demo_cpo_core_watch_15.csv", PRIMARY_COLS)
    _write(product, f"{OUT}/signal_demo_cpo_primary.csv", PRIMARY_COLS)

    if not args.experimental:
        return

    from scoring import score_cross_section

    scored_lane = attach_stock_names(
        score_cross_section(snap, experiment_mode=EXPERIMENT_MODE_CPO_DUAL_LANE)
    )
    scored_lane["elastic_score"] = calc_elastic_score(scored_lane)
    dual = top_n_cpo_dual_lane(scored_lane)
    lane_cols = PRIMARY_COLS + ["elastic_score"]
    _write(dual, f"{OUT}/signal_demo_cpo_dual_lane_top10.csv", lane_cols)

    scored_enr = attach_stock_names(
        score_cross_section(snap, experiment_mode=EXPERIMENT_MODE_CPO_ENRICHED)
    )
    scored_enr["elastic_score"] = calc_elastic_score(scored_enr)
    validate_score_v2(scored_enr, label="cpo_enriched")
    core_watch_enr = top_n_cpo_core_watch(scored_enr)
    _write(
        core_watch_enr,
        f"{OUT}/signal_demo_cpo_enriched_core_watch_15.csv",
        PRIMARY_COLS,
    )


if __name__ == "__main__":
    main()
