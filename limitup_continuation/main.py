#!/usr/bin/env python3
"""
昨日涨停延续研究入口。

  python -m limitup_continuation.main --benchmark csi300 --tech-only --recalibrate
  python -m limitup_continuation.alert_premarket --asof 2026-07-29
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from limitup_continuation.analyzer import run_analysis
from limitup_continuation.backtest import run_backtest
from limitup_continuation.calibrate_tech_weights import calibrate_tech_weights
from limitup_continuation.config import ResearchConfig
from limitup_continuation.data_loader import filter_universe, load_limit_events, load_ohlcv
from limitup_continuation.factor_engine import compute_event_factors
from limitup_continuation.label_engine import attach_labels
from limitup_continuation.report import write_reports
from limitup_continuation.scorer import apply_scores


def run(cfg: ResearchConfig, recalibrate: bool = False) -> dict:
    events = filter_universe(load_limit_events(cfg), cfg)
    ohlcv = load_ohlcv(cfg)
    print(f"events={len(events)} ohlcv_rows={len(ohlcv)} codes={ohlcv['ts_code'].nunique()}")

    factors = compute_event_factors(events, ohlcv, cfg)
    print(f"factor_rows={len(factors)}")
    panel = attach_labels(factors, ohlcv, cfg)
    print(
        f"labeled={len(panel)} fillable={(panel['fillable']==1).sum() if len(panel) else 0} "
        f"benchmark={cfg.excess_benchmark}"
    )

    # 先用当前权重打一次分，供校准读分项；校准后再重打
    panel = apply_scores(panel, cfg)

    if recalibrate:
        cal = calibrate_tech_weights(panel, cfg)
        print("--- tech weight calibration ---")
        print(f"  ics: {cal.get('component_ics')}")
        print(f"  weights: {cal.get('weights')}")
        print(f"  top30_excess_spread: {cal.get('top30_excess_spread')}")
        cfg.use_tech_weights = True
        cfg.weight_overrides = None
        panel = apply_scores(panel, cfg)

    if cfg.tech_only and "is_tech" in panel.columns:
        panel_bt = panel[panel["is_tech"] == 1].copy()
        print(f"tech_only panel={len(panel_bt)}")
    else:
        panel_bt = panel

    analysis = run_analysis(panel_bt, cfg)
    bt = run_backtest(panel_bt, ohlcv, cfg)
    paths = write_reports(panel, analysis, bt, cfg)

    # 超额摘要
    if "ret_excess_1d" in panel.columns and "fillable" in panel.columns:
        f = panel[panel["fillable"] == 1]
        print("--- excess vs benchmark ---")
        print(f"  mean ret_excess_1d: {f['ret_excess_1d'].mean():.4f}")
        print(f"  y_excess_1d rate: {f['y_excess_1d'].mean():.3f}")
        if (f.get("is_tech") == 1).any():
            t = f[f["is_tech"] == 1]
            print(f"  tech mean excess: {t['ret_excess_1d'].mean():.4f}")
            print(f"  tech y_excess rate: {t['y_excess_1d'].mean():.3f}")

    m = bt.get("metrics") or {}
    print("--- backtest ---")
    for k in ("n_trades", "winrate", "payoff", "ann_ret", "max_dd", "sharpe", "tech_winrate"):
        print(f"  {k}: {m.get(k)}")
    print("--- outputs ---")
    for k, v in paths.items():
        print(f"  {k}: {v}")
    return {"panel": panel, "analysis": analysis, "backtest": bt, "paths": paths}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="昨日涨停 → 次日延续 研究流水线")
    ap.add_argument("--start", default="2026-06-22")
    ap.add_argument("--end", default="2026-07-29")
    ap.add_argument("--score-pass", type=float, default=60.0)
    ap.add_argument("--hold-days", type=int, default=3)
    ap.add_argument("--max-positions", type=int, default=8)
    ap.add_argument("--weight", choices=["equal", "score"], default="equal")
    ap.add_argument(
        "--benchmark",
        choices=["csi300", "equal_weight_sample", "zero"],
        default="csi300",
    )
    ap.add_argument("--tech-only", action="store_true", help="回测/分析仅科技子集")
    ap.add_argument("--recalibrate", action="store_true", help="科技子集重标定权重并写入 tech_weights.json")
    ap.add_argument("--use-tech-weights", action="store_true", help="使用已保存的科技权重")
    args = ap.parse_args(argv)

    cfg = ResearchConfig(
        start=args.start,
        end=args.end,
        score_pass=args.score_pass,
        hold_days=args.hold_days,
        max_positions=args.max_positions,
        weight_mode=args.weight,
        excess_benchmark=args.benchmark,
        tech_only=args.tech_only,
        use_tech_weights=args.use_tech_weights or args.recalibrate,
    )
    run(cfg, recalibrate=args.recalibrate)


if __name__ == "__main__":
    main()
