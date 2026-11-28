# -*- coding: utf-8 -*-
"""用已有四通道列比较外层线性权（不重打全截面）。默认只出报告，不写回生产。"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
COMP = ROOT / "output" / "v3_component_analysis.csv"
OUT = ROOT / "output" / "v3_outer_weight_grid.md"

CANDIDATES = [
    ("v33_0.35/0/0.45/0.20", 0.35, 0.00, 0.45, 0.20),
    ("v36_0.40/0.10/0.50/0", 0.40, 0.10, 0.50, 0.00),
    ("v37a_0.50/0.10/0.40/0", 0.50, 0.10, 0.40, 0.00),
    ("v37b_0.50/0.15/0.35/0", 0.50, 0.15, 0.35, 0.00),
    ("v37c_0.45/0.15/0.40/0", 0.45, 0.15, 0.40, 0.00),
    ("v37d_0.55/0.10/0.35/0", 0.55, 0.10, 0.35, 0.00),
    ("drop_factor_0.50/0/0.50/0", 0.50, 0.00, 0.50, 0.00),
    ("no_double_0.55/0/0.45/0", 0.55, 0.00, 0.45, 0.00),
    ("rev_heavy_0.35/0.25/0.40/0", 0.35, 0.25, 0.40, 0.00),
]


def _rank_ic(x: pd.Series, y: pd.Series) -> float:
    sub = pd.DataFrame({"x": x, "y": y}).dropna()
    if len(sub) < 30:
        return float("nan")
    return float(sub["x"].rank().corr(sub["y"].rank()))


def _decile_spread(score: pd.Series, fwd: pd.Series) -> float:
    sub = pd.DataFrame({"s": score, "y": fwd}).dropna()
    if len(sub) < 50:
        return float("nan")
    sub["d"] = pd.qcut(sub["s"], 10, labels=False, duplicates="drop")
    g = sub.groupby("d")["y"].mean()
    if g.empty:
        return float("nan")
    return float(g.iloc[-1] - g.iloc[0])


def _blend(df: pd.DataFrame, wl, wr, wv, wf) -> pd.Series:
    return (
        wl * df["score_v3_launch"]
        + wr * df["score_v3_reversal"]
        + wv * df["score_v3_rhythm"]
        + wf * df["score_v2_factor"]
    )


def _eval(df: pd.DataFrame, name: str, wl, wr, wv, wf) -> dict:
    s = _blend(df, wl, wr, wv, wf)
    return {
        "set": name,
        "wl": wl,
        "wr": wr,
        "wv": wv,
        "wf": wf,
        "ic5": _rank_ic(s, df["fwd_5d"]),
        "ic10": _rank_ic(s, df["fwd_10d"]) if "fwd_10d" in df.columns else np.nan,
        "spread5": _decile_spread(s, df["fwd_5d"]),
    }


def main() -> None:
    df = pd.read_csv(COMP)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    out = pd.DataFrame([_eval(df, *c) for c in CANDIDATES]).sort_values("ic5", ascending=False)
    cur = out[out["set"].str.contains("0.35/0/0.45/0.20|v33", regex=True)].iloc[0]
    lines = [
        "# 外层线性权网格（已有子分，不重打分）",
        "",
        f"- 样本 {df['trade_date'].min().date()} → {df['trade_date'].max().date()} · {df['trade_date'].nunique()} 日",
        f"- 现网对照 ic5={cur['ic5']:.4f} spread5={cur['spread5']:.4f}",
        "",
        "| 组合 | L / R / Rh / F | IC5 | IC10 | 5d顶底 |",
        "|---|---|---:|---:|---:|",
    ]
    for _, r in out.iterrows():
        lines.append(
            f"| {r['set']} | {r['wl']:.2f}/{r['wr']:.2f}/{r['wv']:.2f}/{r['wf']:.2f} | "
            f"{r['ic5']:.4f} | {r['ic10']:.4f} | {r['spread5']:+.4f} |"
        )
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(out.to_string(index=False))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
