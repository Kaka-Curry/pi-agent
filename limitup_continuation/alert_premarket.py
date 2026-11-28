#!/usr/bin/env python3
"""
盘前 TopN 预警。CLI: python -m limitup_continuation.alert_premarket
写出: output/premarket_alert_{YYYYMMDD}.csv|.md 与 *_latest.*
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from limitup_continuation.config import ResearchConfig
from limitup_continuation.data_loader import filter_universe, load_limit_events, load_ohlcv
from limitup_continuation.factor_engine import compute_event_factors
from limitup_continuation.scorer import apply_scores, load_tech_weights

ALERT_COLS = [
    "event_date",
    "ts_code",
    "name",
    "industry",
    "is_tech",
    "limit_type",
    "score_total",
    "score_trend",
    "score_volume",
    "score_limit_quality",
    "score_sentiment",
    "score_risk_penalty",
    "vol_spike",
    "vol_ratio_5_20",
    "first_seal_min",
    "open_times",
    "seal_ratio",
    "limit_times",
    "ind_limit_n",
    "mkt_limit_n",
    "above_ma20",
    "above_ma60",
    "bias_ma20",
    "turnover_ratio",
    "amount",
    "regime",
]


def run_alert(asof: str | None, top: int, tech_only: bool, score_pass: float) -> pd.DataFrame:
    cfg = ResearchConfig(
        start="2026-01-01",
        end=asof or "2099-12-31",
        score_pass=score_pass,
        use_tech_weights=True,
        tech_boost=8.0,
    )
    events = filter_universe(load_limit_events(cfg), cfg)
    if events.empty:
        raise RuntimeError("无涨停事件")

    asof_ts = pd.Timestamp(asof) if asof else events["trade_date"].max()
    day = events[events["trade_date"] == asof_ts].copy()
    if day.empty:
        prev = events[events["trade_date"] <= asof_ts]
        if prev.empty:
            raise RuntimeError(f"asof={asof_ts.date()} 无涨停样本")
        asof_ts = prev["trade_date"].max()
        day = events[events["trade_date"] == asof_ts].copy()

    ohlcv = load_ohlcv(cfg)
    factors = compute_event_factors(day, ohlcv, cfg, show_progress=False)
    if factors.empty:
        raise RuntimeError("因子为空：检查 OHLCV 是否覆盖该日涨停股")

    scored = apply_scores(factors, cfg)
    scored = scored[scored["pass_filter"] == 1]
    if tech_only:
        scored = scored[scored["is_tech"] == 1]
    scored = scored.sort_values("score_total", ascending=False).head(top)

    out_cols = [c for c in ALERT_COLS if c in scored.columns]
    alert = scored[out_cols].copy()
    alert.insert(0, "generated_at", datetime.now().isoformat(timespec="seconds"))
    alert.insert(1, "asof", str(asof_ts.date()))
    alert.insert(2, "weights_source", "tech_weights.json" if load_tech_weights() else "tech_prior")

    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    stamp = asof_ts.strftime("%Y%m%d")
    csv_path = cfg.out_dir / f"premarket_alert_{stamp}.csv"
    md_path = cfg.out_dir / f"premarket_alert_{stamp}.md"
    alert.to_csv(csv_path, index=False)
    alert.to_csv(cfg.out_dir / "premarket_alert_latest.csv", index=False)

    lines = [
        f"# 盘前涨停延续预警 {asof_ts.date()}",
        "",
        f"> 过线≥{score_pass} ｜ top={top} ｜ tech_only={tech_only}",
        "",
        "| rank | code | name | industry | score | vol_spike | seal_min | opens |",
        "|-----:|------|------|----------|------:|----------:|---------:|------:|",
    ]
    for i, row in enumerate(alert.itertuples(index=False), 1):
        d = row._asdict() if hasattr(row, "_asdict") else dict(zip(alert.columns, row))
        lines.append(
            f"| {i} | {d.get('ts_code')} | {d.get('name')} | {d.get('industry')} | "
            f"{d.get('score_total')} | {d.get('vol_spike')} | {d.get('first_seal_min')} | {d.get('open_times')} |"
        )
    if alert.empty:
        lines += ["", "_无过线标的_"]
    text = "\n".join(lines) + "\n"
    md_path.write_text(text, encoding="utf-8")
    (cfg.out_dir / "premarket_alert_latest.md").write_text(text, encoding="utf-8")
    print(f"asof={asof_ts.date()} n={len(alert)}")
    print(f"wrote {csv_path}")
    print(f"wrote {md_path}")
    return alert


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="盘前昨涨停 TopN 预警")
    ap.add_argument("--asof", default=None)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--all-industries", action="store_true")
    ap.add_argument("--score-pass", type=float, default=60.0)
    args = ap.parse_args(argv)
    run_alert(args.asof, args.top, not args.all_industries, args.score_pass)


if __name__ == "__main__":
    main()
