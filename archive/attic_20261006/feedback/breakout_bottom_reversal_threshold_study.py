# -*- coding: utf-8 -*-
"""
底部首次站上 MA20 形态 — 阈值与因子历史回测。

在「近5日首次站上 MA20」的宽松基底上，扫描：
  - bottom_dist_pct（距回看低点）
  - vol_ratio_20（量比）
  - ma20_bias_pct（刚站上 MA20 的偏离）
  - rev_potential 近似分 / 带标签 overlay

用法（adaptive_factor_search 目录）:
  python feedback/breakout_bottom_reversal_threshold_study.py
  python feedback/breakout_bottom_reversal_threshold_study.py --with-tags
  python feedback/breakout_bottom_reversal_threshold_study.py --horizons 5,10,20

输出:
  output/backtest/bottom_reversal_candidates.csv
  output/backtest/breakout_reversal_threshold_sweep.csv
  output/backtest/bottom_reversal_factor_quintile.csv
  output/backtest/bottom_reversal_threshold_study.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reversal_candidates_and_distribution import (
    DEFAULT_REV_CONFIG,
    compute_rev_potential,
    tag_config_from_scoring_config,
)
from scanner_breakout_setup import (
    BOTTOM_LOOKBACK,
    BOTTOM_MA20_CROSS_VOL_RATIO,
    BOTTOM_MA20_MAX_BIAS,
    BOTTOM_MAX_DIST_PCT,
    MIN_TRADING_DAYS,
    load_data,
)
from universe import CANDIDATE_TS_CODES, STOCK_NAME_MAP
from v3_action_guide import infer_price_position

INPUT_PATH = ROOT / "data" / "input_data.csv"
FACTOR_PATH = ROOT / "data" / "input_data_with_factors.csv"
OUTPUT_DIR = ROOT / "output" / "backtest"
CANDIDATES_CSV = OUTPUT_DIR / "bottom_reversal_candidates.csv"
SWEEP_CSV = OUTPUT_DIR / "bottom_reversal_threshold_sweep.csv"
QUINTILE_CSV = OUTPUT_DIR / "bottom_reversal_factor_quintile.csv"
REPORT_MD = OUTPUT_DIR / "bottom_reversal_threshold_study.md"

DEFAULT_HORIZONS = (5, 10, 20)
PRIMARY_H = 10

DIST_PCT_GRID = (0.08, 0.10, 0.12, 0.15, 0.18, 0.20, 0.25, 0.30)
VOL_RATIO_GRID = (1.0, 1.2, 1.5, 2.0, 2.5, 3.0)
MA20_BIAS_GRID = (0.03, 0.05, 0.08, 0.10, 0.12, 0.15)
REV_THRESH_GRID = (0.55, 0.60, 0.65, 0.70, 0.75, 0.80)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="底部反转阈值/因子回测")
    p.add_argument("--horizons", type=str, default=",".join(str(h) for h in DEFAULT_HORIZONS))
    p.add_argument("--exclude-last-days", type=int, default=20)
    p.add_argument("--with-tags", action="store_true")
    p.add_argument("--since", type=str, default=None)
    p.add_argument("--until", type=str, default=None)
    return p.parse_args(argv)


def _forward_returns(prices: pd.DataFrame, horizons: tuple[int, ...]) -> pd.DataFrame:
    out = prices.sort_values(["ts_code", "trade_date"]).copy()
    for h in horizons:
        out[f"fwd_ret_{h}d"] = out.groupby("ts_code", group_keys=False)["close"].transform(
            lambda s, hh=h: s.shift(-hh) / s - 1.0
        )
    return out[["ts_code", "trade_date"] + [f"fwd_ret_{h}d" for h in horizons]]


def build_relaxed_bottom_candidates(df: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict] = []
    for code, grp in df.groupby("ts_code"):
        grp = grp.sort_values("trade_date").reset_index(drop=True)
        if len(grp) < MIN_TRADING_DAYS:
            continue
        close = grp["close"].values
        vol = grp["vol"].values
        low = grp["low"].values
        dates = grp["trade_date"].values
        ma20 = pd.Series(close).rolling(20, min_periods=20).mean().values
        avg_vol_20 = pd.Series(vol).rolling(20, min_periods=10).mean().values
        vol_ratio_20 = vol / np.where(avg_vol_20 > 0, avg_vol_20, 1.0)
        above_ma20 = close > ma20
        for i in range(len(grp)):
            if i < MIN_TRADING_DAYS or np.isnan(ma20[i]):
                continue
            if not above_ma20[i]:
                continue
            if above_ma20[max(0, i - 5) : i].any():
                continue
            lookback_start = max(0, i - BOTTOM_LOOKBACK)
            window_low = float(np.min(low[lookback_start : i + 1]))
            bottom_dist_pct = (close[i] - window_low) / close[i] if close[i] > 0 else 1.0
            ma20_bias_pct = (close[i] - ma20[i]) / ma20[i] if ma20[i] > 0 else 0.0
            rows.append({
                "ts_code": code,
                "trade_date": dates[i],
                "close": float(close[i]),
                "vol_ratio_20": float(vol_ratio_20[i]),
                "bottom_low_60d": window_low,
                "bottom_dist_pct": float(bottom_dist_pct),
                "ma20_bias_pct": float(ma20_bias_pct),
                "pass_current_scanner": (
                    vol_ratio_20[i] >= BOTTOM_MA20_CROSS_VOL_RATIO
                    and ma20_bias_pct <= BOTTOM_MA20_MAX_BIAS
                    and bottom_dist_pct < BOTTOM_MAX_DIST_PCT
                ),
            })
    out = pd.DataFrame(rows)
    if not out.empty:
        out["trade_date"] = pd.to_datetime(out["trade_date"])
    return out


def _merge_factors(candidates: pd.DataFrame) -> pd.DataFrame:
    if not FACTOR_PATH.is_file() or candidates.empty:
        return candidates
    fac = pd.read_csv(FACTOR_PATH)
    fac["trade_date"] = pd.to_datetime(fac["trade_date"])
    pick = ["ts_code", "trade_date", "ret_5d", "ret_10d", "ret_60d", "bias_ma20",
            "vol_ratio_5_20", "close_loc", "upper_shadow_ratio", "volume_rhythm_score",
            "obv_slope_5d", "sector_ret_5d", "sector_ret_20d"]
    pick = [c for c in pick if c in fac.columns]
    out = candidates.merge(fac[pick], on=["ts_code", "trade_date"], how="left")
    tag_cfg = tag_config_from_scoring_config()
    rev_scores = []
    for _, row in out.iterrows():
        d = row.to_dict()
        if pd.isna(d.get("price_position")):
            pp = infer_price_position(d)
            if pp is not None:
                d["price_position"] = pp
        rev_scores.append(compute_rev_potential(d, tag_cfg))
    out["rev_approx_score"] = rev_scores
    rev_thr = float(tag_cfg.get("rev", DEFAULT_REV_CONFIG).get("REV_FLAG_THRESHOLD", 0.70))
    out["rev_approx_flag"] = out["rev_approx_score"] >= rev_thr
    return out


def _attach_tags(candidates: pd.DataFrame) -> pd.DataFrame:
    if candidates.empty:
        return candidates
    from scanner_action_hints import load_score_overlay
    dates = sorted(candidates["trade_date"].dropna().unique())
    overlays = []
    for i, td in enumerate(dates, 1):
        ov = load_score_overlay(pd.Timestamp(td))
        if not ov.empty:
            overlays.append(ov)
        if i % 30 == 0:
            print(f"   标签进度 {i}/{len(dates)}")
    if not overlays:
        return candidates
    tag_cols = ["rev_potential_score", "rev_potential_flag", "distribution_score",
                "factor_slow", "score_trend_60", "score_v3_reversal", "price_position", "crowding_score"]
    tags = pd.concat(overlays, ignore_index=True).drop_duplicates(["ts_code", "trade_date"])
    merge_cols = ["ts_code", "trade_date"] + [c for c in tag_cols if c in tags.columns]
    return candidates.merge(tags[merge_cols], on=["ts_code", "trade_date"], how="left")


def _summarize(sub: pd.DataFrame, h: int) -> dict:
    col = f"fwd_ret_{h}d"
    x = pd.to_numeric(sub[col], errors="coerce").dropna()
    if x.empty:
        return {"n": 0, "mean": np.nan, "hit_rate": np.nan}
    return {"n": int(len(x)), "mean": float(x.mean()), "hit_rate": float((x > 0).mean())}


def _pct(v: float) -> str:
    return "—" if pd.isna(v) else f"{v * 100:+.2f}%"


def _hit(v: float) -> str:
    return "—" if pd.isna(v) else f"{v * 100:.1f}%"


def sweep_univariate(df: pd.DataFrame, horizons: tuple[int, ...], min_n: int = 30) -> pd.DataFrame:
    rows = []
    h0 = PRIMARY_H

    def add(filter_name: str, mask: pd.Series) -> None:
        sub = df[mask]
        stats = _summarize(sub, h0)
        if stats["n"] < min_n:
            return
        row = {"filter": filter_name, "signals": stats["n"], f"mean_{h0}d": stats["mean"], f"hit_{h0}d": stats["hit_rate"]}
        for h in horizons:
            if h == h0:
                continue
            s = _summarize(sub, h)
            row[f"mean_{h}d"] = s["mean"]
            row[f"hit_{h}d"] = s["hit_rate"]
        rows.append(row)

    add("base:首次站MA20", pd.Series(True, index=df.index))
    add("current_scanner", df["pass_current_scanner"].fillna(False))
    for dmax in DIST_PCT_GRID:
        add(f"bottom_dist<={dmax:.0%}", df["bottom_dist_pct"] < dmax)
    for vmin in VOL_RATIO_GRID:
        add(f"vol_ratio>={vmin:.1f}x", df["vol_ratio_20"] >= vmin)
    for bmax in MA20_BIAS_GRID:
        add(f"ma20_bias<={bmax:.0%}", df["ma20_bias_pct"] <= bmax)
    rev_col = "rev_potential_score" if "rev_potential_score" in df.columns else "rev_approx_score"
    if rev_col in df.columns:
        for thr in REV_THRESH_GRID:
            add(f"{rev_col}>={thr:.2f}", pd.to_numeric(df[rev_col], errors="coerce") >= thr)
    rev_flag_col = "rev_potential_flag" if "rev_potential_flag" in df.columns else "rev_approx_flag"
    if rev_flag_col in df.columns:
        add(f"{rev_flag_col}=True", df[rev_flag_col].fillna(False).astype(bool))
    combo = (
        (df["bottom_dist_pct"] < BOTTOM_MAX_DIST_PCT)
        & (df["vol_ratio_20"] >= BOTTOM_MA20_CROSS_VOL_RATIO)
        & (df["ma20_bias_pct"] <= BOTTOM_MA20_MAX_BIAS)
    )
    add("combo:current_3", combo)
    if rev_col in df.columns:
        thr = float(DEFAULT_REV_CONFIG["REV_FLAG_THRESHOLD"])
        add("combo:current_3+rev_approx", combo & (pd.to_numeric(df["rev_approx_score"], errors="coerce") >= thr))
    if "rev_potential_flag" in df.columns:
        add("combo:current_3+rev_tag", combo & df["rev_potential_flag"].fillna(False).astype(bool))
    for dmax in (0.12, 0.15, 0.18, 0.20):
        for vmin in (1.2, 1.5, 2.0):
            mask = (df["bottom_dist_pct"] < dmax) & (df["vol_ratio_20"] >= vmin) & (df["ma20_bias_pct"] <= 0.08)
            add(f"grid:dist<{dmax:.0%}|vol>={vmin}|bias<=8%", mask)
    sweep = pd.DataFrame(rows)
    if not sweep.empty:
        sweep = sweep.sort_values(f"mean_{h0}d", ascending=False)
    return sweep


def factor_quintile_analysis(df: pd.DataFrame, factors: list[str], h: int = PRIMARY_H) -> pd.DataFrame:
    col = f"fwd_ret_{h}d"
    rows = []
    sub = df.dropna(subset=[col]).copy()
    for fac in factors:
        if fac not in sub.columns:
            continue
        x = pd.to_numeric(sub[fac], errors="coerce")
        valid = sub[x.notna()].copy()
        valid["_fac"] = x[x.notna()]
        if len(valid) < 50:
            continue
        try:
            valid["_q"] = pd.qcut(valid["_fac"], 5, duplicates="drop")
        except ValueError:
            continue
        for q, g in valid.groupby("_q", observed=True):
            stats = _summarize(g, h)
            rows.append({"factor": fac, "quintile": str(q), "n": stats["n"], f"mean_{h}d": stats["mean"], f"hit_{h}d": stats["hit_rate"]})
        ic = valid["_fac"].corr(valid[col], method="spearman")
        rows.append({"factor": fac, "quintile": "IC_spearman", "n": len(valid), f"mean_{h}d": ic, f"hit_{h}d": np.nan})
    return pd.DataFrame(rows)


def _format_report(candidates, sweep, quintile, horizons, with_tags) -> str:
    h = PRIMARY_H
    n_pass = int(candidates["pass_current_scanner"].sum())
    lines = [
        "# 底部反转形态 — 阈值 / 因子回测", "",
        f"- 基底：近5日首次站上 MA20 | 当前扫描：距低<{BOTTOM_MAX_DIST_PCT:.0%} 量比>={BOTTOM_MA20_CROSS_VOL_RATIO}x MA20偏离<={BOTTOM_MA20_MAX_BIAS:.0%}",
        f"- 候选 {len(candidates)} | 通过当前 {n_pass} | 标签 {'overlay' if with_tags else 'rev_approx'}", "",
        f"## Top 15 过滤（{h}日均）", "",
    ]
    if not sweep.empty:
        hdr = "| 条件 | n | " + " | ".join(f"{x}日均" for x in horizons) + " | " + " | ".join(f"{x}胜率" for x in horizons) + " |"
        sep = "| --- | ---: | " + " | ".join("---:" for _ in horizons) + " | " + " | ".join("---:" for _ in horizons) + " |"
        lines.extend([hdr, sep])
        for _, r in sweep.head(15).iterrows():
            means = " | ".join(_pct(r.get(f"mean_{x}d")) for x in horizons)
            hits = " | ".join(_hit(r.get(f"hit_{x}d")) for x in horizons)
            lines.append(f"| {r['filter']} | {int(r['signals'])} | {means} | {hits} |")
    lines.extend(["", "## IC（current_3 子集）", ""])
    ic_rows = quintile[quintile["quintile"] == "IC_spearman"].sort_values(f"mean_{h}d", ascending=False)
    if not ic_rows.empty:
        lines.extend(["| 因子 | n | IC |", "| --- | ---: | ---: |"])
        for _, r in ic_rows.head(12).iterrows():
            lines.append(f"| {r['factor']} | {int(r['n'])} | {r[f'mean_{h}d']:.3f} |")
    if not sweep.empty:
        best = sweep.iloc[0]
        cur = sweep[sweep["filter"] == "current_scanner"]
        lines.extend(["", "## 建议", ""])
        if not cur.empty:
            lines.append(f"- 当前三条件 {h}日均 {_pct(cur.iloc[0][f'mean_{h}d'])} n={int(cur.iloc[0]['signals'])}")
        lines.append(f"- 回测最优 `{best['filter']}` {_pct(best[f'mean_{h}d'])} 胜率 {_hit(best[f'hit_{h}d'])} n={int(best['signals'])}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    args = _parse_args(argv)
    horizons = tuple(int(x.strip()) for x in args.horizons.split(",") if x.strip())
    max_h = max(horizons) if horizons else 20
    print("📊 底部反转阈值/因子回测")
    df = load_data()
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    candidates = build_relaxed_bottom_candidates(df)
    if args.since:
        candidates = candidates[candidates["trade_date"] >= pd.Timestamp(args.since)]
    if args.until:
        candidates = candidates[candidates["trade_date"] <= pd.Timestamp(args.until)]
    prices = df.sort_values(["ts_code", "trade_date"])
    last_dates = sorted(prices["trade_date"].unique())
    cutoff = last_dates[max(0, len(last_dates) - max(args.exclude_last_days, max_h))]
    candidates = candidates[candidates["trade_date"] <= cutoff].copy()
    candidates = candidates.merge(_forward_returns(prices, horizons), on=["ts_code", "trade_date"], how="left")
    candidates["name"] = candidates["ts_code"].map(STOCK_NAME_MAP)
    candidates = _merge_factors(candidates)
    if args.with_tags:
        candidates = _attach_tags(candidates)
    sweep = sweep_univariate(candidates, horizons)
    combo = candidates[
        (candidates["bottom_dist_pct"] < BOTTOM_MAX_DIST_PCT)
        & (candidates["vol_ratio_20"] >= BOTTOM_MA20_CROSS_VOL_RATIO)
        & (candidates["ma20_bias_pct"] <= BOTTOM_MA20_MAX_BIAS)
    ]
    q_factors = [c for c in ["bottom_dist_pct", "vol_ratio_20", "ma20_bias_pct", "rev_approx_score",
        "rev_potential_score", "ret_5d", "ret_10d", "ret_60d", "bias_ma20", "vol_ratio_5_20",
        "close_loc", "volume_rhythm_score", "factor_slow", "score_trend_60", "score_v3_reversal"] if c in combo.columns]
    quintile = factor_quintile_analysis(combo, q_factors)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    candidates.to_csv(CANDIDATES_CSV, index=False, encoding="utf-8-sig")
    sweep.to_csv(SWEEP_CSV, index=False, encoding="utf-8-sig")
    quintile.to_csv(QUINTILE_CSV, index=False, encoding="utf-8-sig")
    REPORT_MD.write_text(_format_report(candidates, sweep, quintile, horizons, args.with_tags), encoding="utf-8")
    print(f"报告: {REPORT_MD}")


if __name__ == "__main__":
    main()
