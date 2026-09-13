# -*- coding: utf-8 -*-
"""Shared console output for breakout / pullback scanners."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from scanner_action_hints import format_tag_badge
from universe import STOCK_NAME_MAP


def _bottom_metrics_badge(row: pd.Series) -> str:
    st = str(row.get("signal_type") or "")
    if "底部" not in st or "MA20" not in st:
        return ""
    parts = []
    if pd.notna(row.get("bottom_dist_pct")):
        parts.append(f"距低+{float(row['bottom_dist_pct']) * 100:.1f}%")
    if pd.notna(row.get("vol_ratio_20")):
        parts.append(f"量比{float(row['vol_ratio_20']):.2f}x")
    if pd.notna(row.get("vol_ratio_5_20")):
        parts.append(f"5/20 {float(row['vol_ratio_5_20']):.2f}x")
    if pd.notna(row.get("ma20_bias_pct")):
        parts.append(f"MA20+{float(row['ma20_bias_pct']) * 100:.1f}%")
    return " · ".join(parts)


def _subset_for_signal(
    results: pd.DataFrame, stype: str, *, match_contains: bool
) -> pd.DataFrame:
    if match_contains:
        return results[results["signal_type"].str.contains(stype, regex=False)]
    return results[results["signal_type"] == stype]


def print_scan_outputs(
    results: pd.DataFrame,
    *,
    csv_path: Path,
    md_path: Path,
    signal_order: list[str] | None = None,
    match_contains: bool = False,
) -> None:
    """Print markdown file links and list stocks under each signal type."""
    csv_abs = csv_path.resolve()
    md_abs = md_path.resolve()
    print(f"   CSV: [{csv_abs.name}]({csv_abs}) ({len(results)} 条)")
    print(f"   报告: [scanner report]({md_abs})")

    ordered: list[str] = []
    if signal_order:
        ordered.extend(signal_order)
    for st in results["signal_type"].unique():
        if st not in ordered:
            ordered.append(st)

    for stype in ordered:
        subset = _subset_for_signal(results, stype, match_contains=match_contains)
        if subset.empty:
            continue
        print(f"   📊 {stype}: {len(subset)} 只")
        for _, row in subset.iterrows():
            code = row["ts_code"]
            name = STOCK_NAME_MAP.get(code, "")
            label = f"{code} {name}".strip() if name else code
            bottom = _bottom_metrics_badge(row)
            tags = format_tag_badge(row)
            hint = str(row.get("pullback_action_hint") or "").strip()
            extra = []
            if bottom:
                extra.append(bottom)
            if tags != "—":
                extra.append(f"[{tags}]")
            if hint:
                extra.append(hint)
            if extra:
                print(f"      · {label}  {' '.join(extra)}")
            else:
                print(f"      · {label}")
