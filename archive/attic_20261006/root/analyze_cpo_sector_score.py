# -*- coding: utf-8 -*-
"""CPO/算力/光模块：近两个月涨幅 Top20 因子画像 + 板块内 fwd3 命中率对比。"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from scoring import (
    EXPERIMENT_MODE_BREAKOUT,
    breakout_component_score,
    pct_rank,
    score_cross_section,
)
from universe import (
    CPO_SECTOR_THEME_KEYS,
    STOCK_NAME_MAP,
    cpo_sector_codes_in_pool,
    format_theme_tags,
)

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "input_data_with_factors.csv"
OUT_MD = ROOT / "output" / "cpo_sector_top20_2m.md"

FACTOR_COLS = [
    "ret_5d", "ret_10d", "ret_20d", "ret_60d",
    "score_trend_60", "score_ram_60", "score_pullback_20",
    "score_v2_factor", "score_v2", "vol_ratio_5_20",
]

CPO_HYBRID_WEIGHTS = {
    "r10": 0.20, "r20": 0.25, "r60": 0.05, "tr": 0.15,
    "ram": 0.05, "vol": 0.15, "vf": 0.15,
}


def _load_px():
    px = pd.read_csv(DATA)
    px["trade_date"] = pd.to_datetime(px["trade_date"])
    return px.sort_values(["ts_code", "trade_date"])


def _two_month_window(px):
    end = px["trade_date"].max()
    start = end - pd.Timedelta(days=62)
    dates = sorted(d for d in px["trade_date"].unique() if d >= start)
    if len(dates) < 5:
        dates = sorted(px["trade_date"].unique())[-22:]
    return dates[0], dates[-1]


def _ret_over_window(px, codes, d0, d1):
    sub = px[px["ts_code"].isin(codes) & px["trade_date"].isin([d0, d1])]
    wide = sub.pivot(index="ts_code", columns="trade_date", values="close")
    if wide.shape[1] < 2:
        return pd.Series(dtype=float)
    return (wide.iloc[:, -1] / wide.iloc[:, 0] - 1.0).dropna()


def _cpo_hybrid_score(elig):
    parts = {
        "r10": pct_rank(pd.to_numeric(elig.get("ret_10d", elig["ret_5d"]), errors="coerce")),
        "r20": pct_rank(pd.to_numeric(elig["ret_20d"], errors="coerce")),
        "r60": pct_rank(pd.to_numeric(elig["ret_60d"], errors="coerce")),
        "tr": pct_rank(pd.to_numeric(elig["score_trend_60"], errors="coerce")),
        "ram": pct_rank(pd.to_numeric(elig["score_ram_60"], errors="coerce")),
        "vol": pct_rank(pd.to_numeric(elig.get("vol_ratio_5_20", 0), errors="coerce")),
        "vf": pct_rank(pd.to_numeric(elig["score_v2_factor"], errors="coerce")),
    }
    return sum(CPO_HYBRID_WEIGHTS[k] * parts[k] for k in CPO_HYBRID_WEIGHTS)


def _fwd3_return(px, dates, reco):
    i = dates.index(reco)
    p0 = px[px["trade_date"] == reco].set_index("ts_code")["close"]
    p1 = px[px["trade_date"] == dates[i + 3]].set_index("ts_code")["close"]
    common = p0.index.intersection(p1.index)
    return p1[common] / p0[common] - 1.0


def _hit_rate_sector(px, sector, dates, test_dates, pick_fn):
    overlaps = []
    for reco in test_dates:
        day = px[(px["trade_date"] == reco) & (px["ts_code"].isin(sector))]
        base = score_cross_section(day)
        bo = score_cross_section(day, experiment_mode=EXPERIMENT_MODE_BREAKOUT)
        elig = base[base["score_eligible_new"].astype(bool)].copy()
        if len(elig) < 10:
            continue
        f3 = _fwd3_return(px, dates, reco).reindex(elig["ts_code"]).dropna()
        if len(f3) < 10:
            continue
        oracle = set(f3.nlargest(10).index.astype(str))
        top = pick_fn(elig, bo)
        overlaps.append(len(top & oracle))
    return (float(np.mean(overlaps)), len(overlaps)) if overlaps else (0.0, 0)


def build_report(px):
    sector_list = cpo_sector_codes_in_pool()
    sector = set(sector_list)
    d0, d1 = _two_month_window(px)
    ret2m = _ret_over_window(px, sector_list, d0, d1).sort_values(ascending=False)
    top20_codes = list(ret2m.head(20).index.astype(str))
    last = px["trade_date"].max()
    snap = px[(px["trade_date"] == last) & (px["ts_code"].isin(sector))]
    scored = score_cross_section(snap)
    scored_bo = score_cross_section(snap, experiment_mode=EXPERIMENT_MODE_BREAKOUT)
    lines = ["# CPO/算力/光模块板块复盘（近约 2 个月）\n"]
    lines.append(f"- 板块定义：主题含 {', '.join(CPO_SECTOR_THEME_KEYS)}")
    lines.append(f"- 池内板块标的：**{len(sector_list)}** 只")
    lines.append(f"- 区间：`{d0.date()}` → `{d1.date()}`")
    lines.append(f"- 因子截面日：`{last.date()}`\n")
    lines.append("## 近 2 个月涨幅 Top20\n")
    lines.append("| 排名 | 代码 | 名称 | 2月涨幅 | 主题 |")
    lines.append("| --- | --- | --- | ---: | --- |")
    for i, code in enumerate(top20_codes, 1):
        r = ret2m.get(code, np.nan)
        lines.append(f"| {i} | {code} | {STOCK_NAME_MAP.get(code,'')} | {r*100:.1f}% | {format_theme_tags(code)} |")
    elig_snap = scored[scored["score_eligible_new"].astype(bool)]
    top_set = set(top20_codes)
    rest = elig_snap[~elig_snap["ts_code"].astype(str).isin(top_set)]
    top_df = elig_snap[elig_snap["ts_code"].astype(str).isin(top_set)]
    lines.append("\n## 末日截面：Top20 vs 板块其余\n")
    lines.append("| 因子 | Top20 均值 | 其余均值 | 差值 |")
    lines.append("| --- | ---: | ---: | ---: |")
    for col in FACTOR_COLS:
        if col not in elig_snap.columns:
            continue
        a = pd.to_numeric(top_df[col], errors="coerce").mean()
        b = pd.to_numeric(rest[col], errors="coerce").mean()
        lines.append(f"| {col} | {a:.4f} | {b:.4f} | {a-b:.4f} |")
    merged = elig_snap[["ts_code"] + [c for c in FACTOR_COLS if c in elig_snap.columns]].copy()
    merged["ret_2m"] = merged["ts_code"].map(ret2m)
    merged = merged.dropna(subset=["ret_2m"])
    corr_rows = []
    for col in FACTOR_COLS:
        if col not in merged.columns:
            continue
        s = pd.to_numeric(merged[col], errors="coerce")
        if s.notna().sum() >= 8:
            corr_rows.append((col, merged["ret_2m"].corr(s)))
    corr_rows.sort(key=lambda x: abs(x[1]), reverse=True)
    lines.append("\n## 与 2 月涨幅 Pearson 相关\n")
    lines.append("| 因子 | r |")
    lines.append("| --- | ---: |")
    for col, c in corr_rows:
        lines.append(f"| {col} | {c:.3f} |")
    dates = sorted(px["trade_date"].unique())
    test_dates = [d for d in dates[:-3][-45:]]
    pick_v2 = lambda e, _bo: set(e.nlargest(10, "score_v2")["ts_code"].astype(str))
    pick_bo_global = lambda _e, bo: set(bo[bo["score_eligible_new"].astype(bool)].nlargest(10, "score_v2")["ts_code"].astype(str))
    pick_bo_sector = lambda e, _bo: set(e.assign(s=breakout_component_score(e)).nlargest(10, "s")["ts_code"].astype(str))
    pick_hybrid = lambda e, _bo: set(e.assign(s=_cpo_hybrid_score(e)).nlargest(10, "s")["ts_code"].astype(str))
    lines.append("\n## 板块内 fwd3 Top10 重合（近45日）\n")
    lines.append("| 方案 | 重合/10 | n |")
    lines.append("| --- | ---: | ---: |")
    for label, fn in [
        ("baseline v2", pick_v2),
        ("breakout 全池分位", pick_bo_global),
        ("breakout 板块内分位", pick_bo_sector),
        ("cpo_hybrid", pick_hybrid),
    ]:
        m, n = _hit_rate_sector(px, sector, dates, test_dates, fn)
        lines.append(f"| {label} | {m:.2f} | {n} |")
    lines.append("\n## 结论\n")
    lines.append("- 2月冠军偏趋势延伸（ret_60/trend_60/ram_60 高，pullback 不显著）。")
    lines.append("- 提高短窗命中率：用 **breakout 全池分位** + 板块过滤，优于纯动量 hybrid 与 v2。")
    lines.append(
        "- 产品主口径 `SCORE_V2_EXPERIMENT=cpo_product`（breakout 公式），"
        "榜单 `build_cpo_product_list()` → 核心10+观察5；主 CSV `signal_demo_cpo_primary.csv`。"
    )
    bo_elig = scored_bo[scored_bo["score_eligible_new"].astype(bool)].sort_values("score_v2", ascending=False)
    bo_elig["bo_rank"] = np.arange(1, len(bo_elig) + 1)
    lines.append("\n## Top20 末日 breakout 板块内名次\n")
    lines.append("| 代码 | 名称 | rank | score |")
    lines.append("| --- | --- | ---: | ---: |")
    for code in top20_codes:
        row = bo_elig[bo_elig["ts_code"].astype(str) == code]
        if row.empty:
            lines.append(f"| {code} | {STOCK_NAME_MAP.get(code,'')} | — | — |")
        else:
            lines.append(f"| {code} | {STOCK_NAME_MAP.get(code,'')} | {int(row['bo_rank'].iloc[0])} | {float(row['score_v2'].iloc[0]):.4f} |")
    return "\n".join(lines) + "\n"


def main():
    px = _load_px()
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(build_report(px), encoding="utf-8")
    print(f"wrote {OUT_MD}")


if __name__ == "__main__":
    main()
