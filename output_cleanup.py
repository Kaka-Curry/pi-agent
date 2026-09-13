# -*- coding: utf-8 -*-
"""归档 output/ clutter；v3 每日链路结束后自动调用。"""

from __future__ import annotations

import argparse
import re
import shutil
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
ARCHIVE = OUTPUT / "_archive"
RECAP = OUTPUT / "recap"

KEEP_ROOT_NAMES = frozenset({
    "signal_demo_all.csv",
    "signal_demo_top10.csv",
    "signal_demo_ineligible.csv",
    "tomorrow_position_action_plan.md",
    "reco_memory_report.md",
    "reco_memory.json",
    "reco_performance_log.csv",
    "factor_weekly_feedback.csv",
    "stock_factor_profile.csv",
    "cta_strategy_best.csv",
    "score_v2_weights.json",
    "pool_sync.json",
    "pool_fundamentals_latest.csv",
    "trend_fund_matrix.csv",
    "active_experiment_arm.json",
    "paper_ab_daily.csv",
    "paper_ab_picks.csv",
    "paper_ab_miss_detail.csv",
    "ml_rank_lens.json",
    "ml_rank_lens.md",
    "ml_rank_walkforward_report.md",
    "ml_rank_train_summary.json",
    "triad_board.json",
    "triad_board.md",
    "fundamental_history_panel.csv",
    "hermes_eval_brief.md",
    "hermes_eval_brief.json",
    "experience_lens.md",
    "analyst_ledger_scoreboard.md",
    "ashare_perception.md",
    "macro_event_study.md",
    "macro_event_study.csv",
    "fibonacci_lens.md",
    "tv_hot_lens.md",
    "tv_hot_lens.json",
    "predeal_bury_lens.md",
    "predeal_bury_lens.json",
    "accel_setup_buys.md",
    "accel_setup_buys.json",
    "prewave_setup_buys.md",
    "prewave_setup_buys.json",
    "lead_setup_buys.md",
    "lead_setup_hit_report.md",
    "monday_e_plan.json",
    "monday_e_plan.md",
    "monday_top_weekly_backtest.csv",
    "monday_top_weekly_backtest.md",
    "max_return_logic_backtest.csv",
    "max_return_logic_backtest.md",
    "sell_counterfactual_lens.md",
    "sell_counterfactual_lens.json",
    "sold_pullback_calendar.md",
    "sold_pullback_calendar.json",
    "limitup_continuation_lens.md",
    "limitup_continuation_lens.json",
    "limitup_t1_lens.md",
    "limitup_t1_lens.json",
    "README.md",
})

ARCHIVE_ROOT_GLOBS = (
    "signal_demo_all_*.csv",
    "signal_demo_top10_*.csv",
    "signal_demo_ineligible_*.csv",
    "backtest_*",
    "paper_ab_*",
    "scanner_*",
    "expert_*",
    "hermes_*",
    "midterm_*",
    "friday_*",
    "satellite_*",
    "fund_*",
    "score_group_*",
    "score_vs_return_*",
    "weekly_checklist.md",
    "serenity_*.md",
    "arm_promotion_log.jsonl",
    "core_watch23_snapshot.csv",
    "long_hold_*",
    "combo_*",
    "core10_*",
    "core_watch22*",
    "core_watch23.md",
    "cpo_*",
    "daily_signal_*",
    "ipo_watch_*",
    "ma_pullback_*",
    "pool_fundamentals_report.md",
    "pullback_scoring_*",
    "rps_*",
    "score_improvement_*",
    "sensitivity_*",
    "single_factor_*",
    "storage_watchlist*",
    "tomorrow_position_briefing_*",
    "topn_*",
    "trend_fund_*",
    "v2_mainline_*",
    "vol_boost_*",
    "walk_forward_*",
    "breakout_long_*",
    "scoring_effectiveness_recap.md",
    "l1_inp_fundamentals.csv",
)

ARCHIVE_DIRS = ("chain_review", "hermes_proposals")


def _ensure_archive(sub: str = "") -> Path:
    dest = ARCHIVE / sub if sub else ARCHIVE
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def _move_to_archive(src: Path, sub: str = "") -> Path:
    if not src.exists() or src.is_dir():
        return src
    dest_root = _ensure_archive(sub)
    dest = dest_root / src.name
    if dest.exists():
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = dest_root / f"{src.stem}_{stamp}{src.suffix}"
    shutil.move(str(src), str(dest))
    return dest


def archive_recap_old(*, keep_days: int = 1) -> list[str]:
    moved: list[str] = []
    if not RECAP.exists():
        return moved
    dated: dict[str, list[Path]] = {}
    for p in RECAP.iterdir():
        if not p.is_file():
            continue
        m = re.match(r"^(daily_recap|scores_all|divergence_focus)_(\d{8})\.", p.name)
        if m:
            dated.setdefault(m.group(2), []).append(p)
    keep_dates = sorted(dated.keys(), reverse=True)[: max(1, keep_days)]
    keep_set = set(keep_dates)
    for date_key, paths in dated.items():
        if date_key in keep_set:
            continue
        for p in paths:
            dest = _move_to_archive(p, sub=f"recap/{date_key}")
            moved.append(f"{p.name} -> {dest.relative_to(OUTPUT)}")
    return moved


def archive_root_clutter() -> list[str]:
    moved: list[str] = []
    if not OUTPUT.exists():
        return moved
    for dirname in ARCHIVE_DIRS:
        src = OUTPUT / dirname
        if src.is_dir():
            dest = _ensure_archive("dirs") / dirname
            if dest.exists():
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                dest = _ensure_archive("dirs") / f"{dirname}_{stamp}"
            shutil.move(str(src), str(dest))
            moved.append(f"{dirname}/ -> {dest.relative_to(OUTPUT)}")
    for p in OUTPUT.iterdir():
        if p.name.startswith("_") or p.is_dir():
            continue
        if p.name in KEEP_ROOT_NAMES:
            continue
        if any(p.match(g) for g in ARCHIVE_ROOT_GLOBS):
            dest = _move_to_archive(p, sub="root")
            moved.append(f"{p.name} -> {dest.relative_to(OUTPUT)}")
            continue
        if p.name.startswith("signal_demo_") and p.suffix == ".csv":
            dest = _move_to_archive(p, sub="root")
            moved.append(f"{p.name} -> {dest.relative_to(OUTPUT)}")
    return moved


def archive_output_clutter(*, keep_recap_days: int = 1) -> dict[str, list[str]]:
    _ensure_archive()
    return {
        "root": archive_root_clutter(),
        "recap": archive_recap_old(keep_days=keep_recap_days),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="归档非 v3 每日必需 output 文件")
    parser.add_argument("--keep-recap-days", type=int, default=1)
    args = parser.parse_args()
    result = archive_output_clutter(keep_recap_days=args.keep_recap_days)
    n = len(result["root"]) + len(result["recap"])
    print(f"已归档 {n} 个文件 -> output/_archive/")
    for line in result["root"] + result["recap"]:
        print(f"  {line}")


if __name__ == "__main__":
    main()
