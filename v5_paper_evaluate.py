#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evaluate the v5 paper ledger once forward 10d returns mature.

Paper-only. Uses the same pool/factor panel as the paper scorer.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

import v4_walk_forward as wf

ROOT = Path(__file__).resolve().parent
OUTDIR = ROOT / "output" / "v5_research"
LEDGER = OUTDIR / "v5_paper_ledger.csv"
DEFAULT_POOL = ROOT / "output" / "cache" / "v4_refit" / "20261106" / "pool_panel.parquet"
DEFAULT_FACTOR = ROOT / "output" / "cache" / "v4_refit" / "20261106" / "v4_factor_panel_pmt.parquet"
REQUIRED_DATES = 20


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pool-panel", default=str(DEFAULT_POOL))
    parser.add_argument("--factor-panel", default=str(DEFAULT_FACTOR))
    parser.add_argument("--include-dry-run", action="store_true")
    args = parser.parse_args()

    if not LEDGER.exists():
        raise SystemExit(f"missing ledger: {LEDGER}")
    ledger = pd.read_csv(LEDGER, encoding="utf-8-sig")
    ledger["trade_date"] = pd.to_datetime(ledger["trade_date"], format="mixed")
    if not args.include_dry_run:
        ledger = ledger[ledger.get("paper_window", "PAPER").eq("PAPER")]

    wf.HORIZON = 10
    panel = wf.load_pool(Path(args.pool_panel), Path(args.factor_panel))
    fwd = panel[["ts_code", "trade_date", "fwd_ret_10d"]].copy()
    fwd["trade_date"] = pd.to_datetime(fwd["trade_date"])
    merged = ledger.merge(fwd, on=["ts_code", "trade_date"], how="left")

    rows = []
    for date, group in merged.groupby("trade_date", sort=True):
        matured = group.dropna(subset=["fwd_ret_10d"])
        if len(matured) < 20 or matured["score_v5"].notna().sum() < 20:
            continue
        v5_top = matured.nlargest(10, "score_v5")["fwd_ret_10d"].mean()
        v4_top = matured.nlargest(10, "score_v4_fixed")["fwd_ret_10d"].mean()
        ic_v5 = matured["score_v5"].rank().corr(matured["fwd_ret_10d"].rank())
        ic_v4 = matured["score_v4_fixed"].rank().corr(matured["fwd_ret_10d"].rank())
        rows.append({
            "trade_date": str(pd.Timestamp(date).date()),
            "n": int(len(matured)),
            "v5_top10_ret": float(v5_top),
            "v4_top10_ret": float(v4_top),
            "excess": float(v5_top - v4_top),
            "ic_v5": float(ic_v5) if pd.notna(ic_v5) else None,
            "ic_v4": float(ic_v4) if pd.notna(ic_v4) else None,
            "regime_gate": bool(matured["regime_gate"].astype(str).str.lower().eq("true").any()),
        })

    detail = pd.DataFrame(rows)
    n = len(detail)
    if n:
        diff = detail["excess"].to_numpy(dtype=float)
        mean_diff = float(np.mean(diff))
        t_stat = float(stats.ttest_1samp(diff, 0.0).statistic) if n > 1 else None
        win_rate = float((diff > 0).mean())
        mean_ic_v5 = float(detail["ic_v5"].mean())
        mean_ic_v4 = float(detail["ic_v4"].mean())
    else:
        mean_diff = t_stat = win_rate = mean_ic_v5 = mean_ic_v4 = None

    if n < REQUIRED_DATES:
        status = "COLLECTING"
    elif mean_diff is not None and mean_diff > 0 and t_stat is not None and t_stat >= 1.96:
        status = "PASS"
    else:
        status = "FAIL"

    payload = {
        "status": status,
        "required_matured_dates": REQUIRED_DATES,
        "n_paper_dates": int(ledger["trade_date"].nunique()) if len(ledger) else 0,
        "n_matured_dates": n,
        "mean_excess_v5_minus_v4": mean_diff,
        "t_stat": t_stat,
        "win_rate": win_rate,
        "mean_ic_v5": mean_ic_v5,
        "mean_ic_v4": mean_ic_v4,
        "rule": "v5 passes only if >=20 matured dates, mean excess > 0 and one-sided t >= 1.96",
        "detail": rows,
    }
    (OUTDIR / "v5_paper_eval.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not detail.empty:
        detail.to_csv(OUTDIR / "v5_paper_eval.csv", index=False, encoding="utf-8-sig")

    lines = [
        "# V5 paper evaluation",
        "",
        f"- status: **{status}**",
        f"- paper dates: {payload['n_paper_dates']} · matured: {n} / {REQUIRED_DATES}",
        f"- mean excess (v5-v4): {mean_diff if mean_diff is None else f'{mean_diff:.2%}'}",
        f"- t-stat: {t_stat}",
        f"- win rate: {win_rate if win_rate is None else f'{win_rate:.1%}'}",
        f"- mean IC: v5 {mean_ic_v5} · v4 {mean_ic_v4}",
        "",
        "Gate: >=20 matured dates, mean excess > 0, one-sided t >= 1.96.",
    ]
    if not detail.empty:
        lines += ["", detail.to_markdown(index=False)]
    (OUTDIR / "v5_paper_eval.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    audit_files = sorted((ROOT / "research" / "realtime_nn" / "experiments").glob("incremental_audit_*.json"))
    audit = json.loads(audit_files[-1].read_text(encoding="utf-8")) if audit_files else {}
    coverage = audit.get("coverage") or {}
    status_lines = [
        "# V5 status",
        "",
        f"- generated: {pd.Timestamp.now():%Y-%m-%d %H:%M}",
        f"- paper window: 2026-11-09 起（2026-11-06 是 DRY_RUN）",
        f"- paper status: **{status}**",
        f"- matured: {n} / {REQUIRED_DATES}",
        f"- mean excess (v5-v4): {mean_diff if mean_diff is None else f'{mean_diff:.2%}'}",
        f"- t-stat: {t_stat}",
        f"- GNN audit: **{audit.get('status', 'ABSENT')}**",
        f"- GNN-GRAPH days: {coverage.get('gnn_gat', {}).get('days', 0)}",
        f"- GNN-RT days: {coverage.get('gnn_rt', {}).get('days', 0)}",
        "",
        "## 下一步",
        "",
        "- 每个交易日 21:40 自动出 v5 paper 分",
        "- 每个交易日 22:10 自动评估；满 20 个成熟日后再决定是否切主",
        "- GNN 共同日满 20 后再做残差 IC 与融合",
    ]
    (OUTDIR / "v5_status.md").write_text("\n".join(status_lines) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
