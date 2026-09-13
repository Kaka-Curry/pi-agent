# -*- coding: utf-8 -*-
"""V3 风控层审计：score_v3 vs score_v3_raw。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring import assert_v2_input_factors, score_panel_by_date
from scoring_config import (
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_SCORE_COL,
    V3_FACTOR_SLOW_COL,
    V3_FACTOR_SLOW_PROPOSED_MIN_QUANTILE,
    V3_FACTOR_SLOW_PROPOSED_SCORE_CAP,
    V3_FACTOR_SLOW_RAW_OLD_COL,
    V3_FACTOR_SLOW_RAW_PROPOSED_COL,
    V3_FACTOR_SLOW_RAW_SLOW_COL,
    V3_FACTOR_SLOW_V2_COL,
    V3_SCORE_RAW_COL,
    V3_CROWDING_SCORE_THRESHOLD,
    V3_USE_CROWDING_CAP,
    USE_JUNJUN_MACRO_FOR_REVERSAL,
    USE_JUNJUN_MACRO_PORTFOLIO_CAP,
)
from universe import CANDIDATE_TS_CODES
from v3_factor_filter import apply_v3_factor_filter
from v3_risk_controls import apply_crowding_cap

INPUT_FACTORS = ROOT / "data" / "input_data_with_factors.csv"
INDEX_CSV = ROOT / "data" / "index_000300_daily.csv"
OUT_MD = ROOT / "output" / "v3_risk_audit_report.md"
OUT_CSV = ROOT / "output" / "v3_risk_audit_daily.csv"
TOP_N = 10
EXTREME_INDEX_PCT = 3.0
EXTREME_POOL_PCT = 0.025
SLOW_GRID_QUANTILES = (0.30, 0.20, 0.15, 0.10)
SLOW_GRID_CAPS = (0.60, 0.55, 0.50)
OUT_GRID_CSV = ROOT / "output" / "v3_factor_slow_grid.csv"
WORST_K = 3
TOP10_5D_LOSS_TOL = 0.001  # 0.10%


def _load_prices() -> pd.DataFrame:
    df = pd.read_csv(INPUT_FACTORS)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df.sort_values(["ts_code", "trade_date"])


def _load_index_returns() -> pd.Series:
    if not INDEX_CSV.is_file():
        return pd.Series(dtype=float)
    idx = pd.read_csv(INDEX_CSV)
    idx["trade_date"] = pd.to_datetime(idx["trade_date"])
    if "pct_chg" in idx.columns:
        return (idx.set_index("trade_date")["pct_chg"] / 100.0).rename("index_ret_1d")
    idx = idx.sort_values("trade_date")
    idx["ret_1d"] = idx["close"].pct_change()
    return idx.set_index("trade_date")["ret_1d"]


def _pool_equal_weight_ret(prices: pd.DataFrame) -> pd.Series:
    sub = prices[prices["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    sub = sub.sort_values(["ts_code", "trade_date"])
    sub["ret_1d"] = sub.groupby("ts_code")["close"].pct_change()
    return sub.groupby("trade_date")["ret_1d"].mean().rename("pool_ret_1d")


def _forward_returns(prices: pd.DataFrame, horizon: int) -> pd.DataFrame:
    parts = []
    for code, g in prices.groupby("ts_code", sort=False):
        g = g.sort_values("trade_date").copy()
        g[f"fwd_ret_{horizon}d"] = g["close"].shift(-horizon) / g["close"] - 1.0
        parts.append(g[["trade_date", "ts_code", f"fwd_ret_{horizon}d"]])
    return pd.concat(parts, ignore_index=True)


def _forward_mdd(prices: pd.DataFrame, horizon: int) -> pd.DataFrame:
    col = f"fwd_mdd_{horizon}d"

    def path_mdd(closes: np.ndarray) -> float:
        if len(closes) < 2:
            return np.nan
        peak = closes[0]
        mdd = 0.0
        for c in closes[1:]:
            peak = max(peak, c)
            mdd = min(mdd, c / peak - 1.0)
        return float(mdd)

    rows = []
    for code, g in prices.groupby("ts_code", sort=False):
        g = g.sort_values("trade_date").reset_index(drop=True)
        closes = g["close"].astype(float).values
        mdds = []
        for i in range(len(g)):
            j = min(i + horizon, len(g) - 1)
            mdds.append(path_mdd(closes[i : j + 1]) if j > i else np.nan)
        g = g[["trade_date", "ts_code"]].copy()
        g[col] = mdds
        rows.append(g)
    return pd.concat(rows, ignore_index=True)


def _score_panel(recent_days: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    prices = _load_prices()
    df = prices[prices["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    assert_v2_input_factors(df)
    dates = sorted(df["trade_date"].unique())
    cut = dates[-recent_days:] if len(dates) > recent_days else dates
    df = df[df["trade_date"].isin(cut)]
    panel = score_panel_by_date(df)
    elig = PRIMARY_ELIGIBLE_COL if PRIMARY_ELIGIBLE_COL in panel.columns else "score_eligible_new"
    panel = panel[panel[elig].astype(bool)].copy()
    for h in (5, 10, 20):
        panel = panel.merge(_forward_returns(prices, h), on=["trade_date", "ts_code"], how="left")
        panel = panel.merge(_forward_mdd(prices, h), on=["trade_date", "ts_code"], how="left")
    return panel, prices


def _summarize(s: pd.Series) -> dict:
    x = pd.to_numeric(s, errors="coerce").dropna()
    if x.empty:
        return {"n": 0, "mean": np.nan, "hit": np.nan, "sharpe": np.nan}
    mean = float(x.mean())
    std = float(x.std(ddof=1)) if len(x) > 1 else np.nan
    sharpe = mean / std * np.sqrt(252 / 5) if std and std > 0 else np.nan
    return {"n": len(x), "mean": mean, "hit": float((x > 0).mean()), "sharpe": sharpe}


def _fp(v: float) -> str:
    return "—" if pd.isna(v) else f"{v * 100:+.2f}%"


def _fh(v: float) -> str:
    return "—" if pd.isna(v) else f"{v * 100:.1f}%"


def _fs(v: float) -> str:
    return "—" if pd.isna(v) else f"{v:.2f}"


def _top_bucket(panel: pd.DataFrame, score_col: str, pct: float) -> pd.DataFrame:
    parts = []
    for _, g in panel.groupby("trade_date", sort=True):
        ok = g.dropna(subset=[score_col])
        if ok.empty:
            continue
        thr = ok[score_col].quantile(1.0 - pct)
        parts.append(ok[ok[score_col] >= thr])
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def _top_n(panel: pd.DataFrame, score_col: str, n: int = TOP_N) -> pd.DataFrame:
    parts = []
    for _, g in panel.groupby("trade_date", sort=True):
        ok = g.dropna(subset=[score_col])
        if len(ok) < n:
            continue
        parts.append(ok.nlargest(n, score_col))
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def _extreme_dates(dates: set, index_ret: pd.Series, pool_ret: pd.Series) -> set:
    out = set()
    for d in dates:
        ts = pd.Timestamp(d)
        if ts in index_ret.index and abs(float(index_ret.loc[ts])) >= EXTREME_INDEX_PCT / 100.0:
            out.add(ts)
        elif ts in pool_ret.index and abs(float(pool_ret.loc[ts])) >= EXTREME_POOL_PCT:
            out.add(ts)
    return out



def _corr(a: pd.Series, b: pd.Series) -> float:
    x = pd.to_numeric(a, errors="coerce")
    y = pd.to_numeric(b, errors="coerce")
    ok = x.notna() & y.notna()
    if ok.sum() < 30:
        return float("nan")
    return float(x.loc[ok].corr(y.loc[ok]))


def _factor_slow_section(panel: pd.DataFrame, prices: pd.DataFrame) -> list[str]:
    if V3_FACTOR_SLOW_COL not in panel.columns or panel[V3_FACTOR_SLOW_COL].notna().sum() < 50:
        return ["", "## 5. factor_slow", "", "> factor_slow 未附着或样本不足", ""]

    sub = panel.dropna(subset=[V3_FACTOR_SLOW_COL]).copy()
    cl = _corr(sub[V3_FACTOR_SLOW_COL], sub.get("score_v3_launch"))
    cr = _corr(sub[V3_FACTOR_SLOW_COL], sub.get("score_v3_rhythm"))
    cf = _corr(sub[V3_FACTOR_SLOW_COL], sub.get("score_v2_factor"))
    lines = [
        "",
        "## 5. factor_slow（慢变量 vs launch/rhythm）",
        "",
        f"- corr(factor_slow, launch) = **{_fs(cl)}**（目标 < 0.30）",
        f"- corr(factor_slow, rhythm) = **{_fs(cr)}**（目标 < 0.30）",
        f"- corr(factor_slow, score_v2_factor) = **{_fs(cf)}**（对照旧 factor）",
        "",
        "### 5.1 factor_slow 分位桶（20d 左尾）",
        "",
        "| 分位桶 | n | 20d MDD 中位 | 20d 收益均值 | 5d 暴跌(≤-5%)占比 |",
        "|--------|---|--------------|--------------|------------------|",
    ]

    fwd1 = _forward_returns(prices, 1)
    sub = sub.merge(fwd1, on=["trade_date", "ts_code"], how="left")
    try:
        sub["fs_q"] = sub.groupby("trade_date")[V3_FACTOR_SLOW_COL].transform(
            lambda s: pd.qcut(s.rank(method="first"), 5, labels=False, duplicates="drop")
        )
    except ValueError:
        sub["fs_q"] = pd.NA

    for q in range(5):
        g = sub[sub["fs_q"] == q]
        if g.empty:
            continue
        mdd = g["fwd_mdd_20d"].median()
        ret = g["fwd_ret_20d"].mean()
        crash = (g["fwd_ret_1d"] <= -0.05).mean() if "fwd_ret_1d" in g.columns else np.nan
        label = f"Q{q + 1}（{'最差' if q == 0 else '最好' if q == 4 else '中'})"
        lines.append(
            f"| {label} | {len(g)} | {_fp(mdd)} | {_fp(ret)} | {_fh(crash) if not pd.isna(crash) else '—'} |"
        )
    return lines


def _filter_compare_section(panel: pd.DataFrame) -> list[str]:
    old_col = V3_FACTOR_SLOW_RAW_OLD_COL
    slow_col = V3_FACTOR_SLOW_RAW_SLOW_COL
    risk_slow = "score_v3_slow"
    if slow_col not in panel.columns or old_col not in panel.columns:
        return []

    rs_old = _top_n(panel, old_col)
    rs_slow = _top_n(panel, slow_col)
    rk_slow = _top_n(panel, risk_slow) if risk_slow in panel.columns else pd.DataFrame()

    lines = [
        "",
        "## 6. factor 过滤 A/B（old vs factor_slow，audit only）",
        "",
        "| 指标 | old_filter | slow_filter | slow+risk |",
        "|------|------------|-------------|-----------|",
    ]
    for h, col in ((5, "fwd_ret_5d"), (10, "fwd_ret_10d")):
        o, s = _summarize(rs_old[col]), _summarize(rs_slow[col])
        r = _summarize(rk_slow[col]) if not rk_slow.empty else {"mean": np.nan}
        lines.append(f"| Top10 {h}d收益 | {_fp(o['mean'])} | {_fp(s['mean'])} | {_fp(r['mean'])} |")

    overlaps = []
    for d, g in panel.groupby("trade_date"):
        if len(g) < TOP_N:
            continue
        a = set(g.nlargest(TOP_N, old_col)["ts_code"].astype(str))
        b = set(g.nlargest(TOP_N, slow_col)["ts_code"].astype(str))
        overlaps.append(len(a & b))
    if overlaps:
        lines.append(f"- Top10 平均重合（old vs slow raw）：**{np.mean(overlaps):.1f}**/10")

    if not rs_old.empty and not rs_slow.empty:
        mdd_o = rs_old["fwd_mdd_20d"].median()
        mdd_s = rs_slow["fwd_mdd_20d"].median()
        lines.append(f"- Top10 20d 中位 MDD：old {_fp(mdd_o)} vs slow {_fp(mdd_s)}")
    return lines


def _build_filtered_scores(
    panel: pd.DataFrame,
    factor_col: str,
    *,
    min_quantile: float,
    score_cap: float,
) -> pd.Series:
    parts: list[pd.Series] = []
    for _, g in panel.groupby("trade_date", sort=False):
        base = pd.to_numeric(g["score_v3_base"], errors="coerce")
        factor = pd.to_numeric(g[factor_col], errors="coerce")
        parts.append(
            apply_v3_factor_filter(
                g,
                base,
                factor,
                min_quantile=min_quantile,
                score_cap=score_cap,
                enabled=True,
            )
        )
    return pd.concat(parts).sort_index()


def _q1_q5_mdd_spread(panel: pd.DataFrame) -> float:
    if V3_FACTOR_SLOW_COL not in panel.columns:
        return float("nan")
    sub = panel.dropna(subset=[V3_FACTOR_SLOW_COL, "fwd_mdd_20d"]).copy()
    if sub.empty:
        return float("nan")
    try:
        sub["fs_q"] = sub.groupby("trade_date")[V3_FACTOR_SLOW_COL].transform(
            lambda s: pd.qcut(s.rank(method="first"), 5, labels=False, duplicates="drop")
        )
    except ValueError:
        return float("nan")
    q1 = sub.loc[sub["fs_q"] == 0, "fwd_mdd_20d"].median()
    q5 = sub.loc[sub["fs_q"] == 4, "fwd_mdd_20d"].median()
    if pd.isna(q1) or pd.isna(q5):
        return float("nan")
    return float(q1 - q5)


def _grid_row_metrics(
    panel: pd.DataFrame,
    score_col: str,
    extreme: set,
    prices: pd.DataFrame,
) -> dict:
    top = _top_n(panel, score_col)
    if top.empty:
        return {
            "top10_5d": np.nan,
            "top10_5d_hit": np.nan,
            "top10_10d": np.nan,
            "top10_10d_hit": np.nan,
            "ext_t1": np.nan,
            "ext_5d": np.nan,
            "ext_10d": np.nan,
            "ext_crash": np.nan,
            "top10_overlap": np.nan,
        }
    s5 = _summarize(top["fwd_ret_5d"])
    s10 = _summarize(top["fwd_ret_10d"])
    ext_top = top[top["trade_date"].isin(extreme)] if extreme else pd.DataFrame()
    ext_crash = np.nan
    if not ext_top.empty:
        fwd1 = _forward_returns(prices, 1)
        ext_m = ext_top.merge(fwd1, on=["trade_date", "ts_code"], how="left")
        ext_crash = float((ext_m["fwd_ret_1d"] <= -0.05).mean())
        ext_t1 = _summarize(ext_m["fwd_ret_1d"])["mean"]
        ext_5d = _summarize(ext_top["fwd_ret_5d"])["mean"]
        ext_10d = _summarize(ext_top["fwd_ret_10d"])["mean"]
    else:
        ext_t1 = ext_5d = ext_10d = np.nan
    return {
        "top10_5d": s5["mean"],
        "top10_5d_hit": s5["hit"],
        "top10_10d": s10["mean"],
        "top10_10d_hit": s10["hit"],
        "ext_t1": ext_t1,
        "ext_5d": ext_5d,
        "ext_10d": ext_10d,
        "ext_crash": ext_crash,
    }


def _slow_filter_grid_section(
    panel: pd.DataFrame,
    prices: pd.DataFrame,
    extreme: set,
) -> tuple[list[str], pd.DataFrame]:
    if V3_FACTOR_SLOW_COL not in panel.columns or "score_v3_base" not in panel.columns:
        return ["", "## 7. slow filter 参数栅格", "", "> factor_slow 未就绪", ""], pd.DataFrame()

    q1_q5 = _q1_q5_mdd_spread(panel)
    old_col = V3_FACTOR_SLOW_RAW_OLD_COL if V3_FACTOR_SLOW_RAW_OLD_COL in panel.columns else V3_SCORE_RAW_COL
    baseline = _grid_row_metrics(panel, old_col, extreme, prices)
    base_5d = baseline["top10_5d"]

    rows = []
    work = panel.copy()
    for min_q in SLOW_GRID_QUANTILES:
        for cap in SLOW_GRID_CAPS:
            col = f"_sf_{int(min_q * 100)}_{cap:.2f}"
            work[col] = _build_filtered_scores(work, V3_FACTOR_SLOW_COL, min_quantile=min_q, score_cap=cap)
            m = _grid_row_metrics(work, col, extreme, prices)
            overlaps = []
            for _, g in work.groupby("trade_date"):
                if len(g) < TOP_N:
                    continue
                a = set(g.nlargest(TOP_N, old_col)["ts_code"].astype(str))
                b = set(g.nlargest(TOP_N, col)["ts_code"].astype(str))
                overlaps.append(len(a & b))
            m["bottom_pct"] = min_q
            m["cap"] = cap
            m["delta_5d"] = m["top10_5d"] - base_5d if pd.notna(m["top10_5d"]) and pd.notna(base_5d) else np.nan
            m["overlap_old"] = float(np.mean(overlaps)) if overlaps else np.nan
            m["q1_q5_mdd_spread"] = q1_q5
            m["within_tol"] = (
                pd.notna(m["delta_5d"]) and abs(m["delta_5d"]) <= TOP10_5D_LOSS_TOL
            )
            rows.append(m)

    grid = pd.DataFrame(rows)
    if not grid.empty:
        OUT_GRID_CSV.parent.mkdir(parents=True, exist_ok=True)
        grid.to_csv(OUT_GRID_CSV, index=False, encoding="utf-8-sig")

    lines = [
        "",
        "## 7. slow filter 参数栅格（audit only，factor_slow）",
        "",
        f"- baseline（old filter Top10 5d）：**{_fp(base_5d)}**",
        f"- factor_slow Q1−Q5 20d MDD 差（全 eligible，与 cap 无关）：**{_fp(q1_q5)}**",
        f"- Top10 5d 容忍损失：≤ **{TOP10_5D_LOSS_TOL * 100:.2f}%**",
        "",
        "| bottom% | cap | Top10 5d | Δ5d | 5d胜率 | Top10 10d | 极端T+1 | 极端5d | 暴雷占比 | 重合 | ✓ |",
        "|---------|-----|----------|-----|--------|-----------|---------|--------|----------|------|---|",
    ]
    for _, r in grid.sort_values(["bottom_pct", "cap"], ascending=[False, True]).iterrows():
        ok = "Y" if r.get("within_tol") else ""
        lines.append(
            f"| {int(r['bottom_pct'] * 100)}% | {r['cap']:.2f} | {_fp(r['top10_5d'])} | {_fp(r['delta_5d'])} | "
            f"{_fh(r['top10_5d_hit'])} | {_fp(r['top10_10d'])} | {_fp(r['ext_t1'])} | {_fp(r['ext_5d'])} | "
            f"{_fh(r['ext_crash']) if not pd.isna(r['ext_crash']) else '—'} | "
            f"{r['overlap_old']:.1f}/10 | {ok} |"
        )

    strict = grid[grid["delta_5d"].abs() <= TOP10_5D_LOSS_TOL].copy()
    cand = strict[strict["overlap_old"] < 9.0].copy()
    if cand.empty:
        cand = grid[(grid["delta_5d"] <= 0.002) & (grid["overlap_old"] < 9.5)].copy()
    if cand.empty:
        cand = grid[grid["delta_5d"] <= 0.002].copy()
    if not cand.empty:
        cand = cand.sort_values(["overlap_old", "ext_crash", "delta_5d"], ascending=[True, True, True])
        best = cand.iloc[0]
        tol_note = "≤0.10%" if best.get("within_tol") else "≤0.20%（放宽）"
        lines.extend([
            "",
            f"**推荐候选档（Top10 5d 损失 {tol_note}，优先降低与 old Top10 重合）**："
            f" bottom **{int(best['bottom_pct'] * 100)}%** + cap **{best['cap']:.2f}** "
            f"→ Top10 5d {_fp(best['top10_5d'])}（Δ {_fp(best['delta_5d'])}），重合 {best['overlap_old']:.1f}/10，"
            f"极端暴雷 {_fh(best['ext_crash']) if not pd.isna(best['ext_crash']) else '—'}",
            "",
            "> 注：cap=0.60 时各 bottom% 几乎无差别；若要真正挡烂票，需 cap≤0.55（见 §8.3 踢出率）",
        ])
    else:
        lines.extend(["", "> 当前栅格内无组合满足 Top10 5d 损失阈值（含 0.20% 放宽）", ""])

    return lines, grid


def _q1_q5_mdd_spread_col(panel: pd.DataFrame, col: str) -> float:
    if col not in panel.columns:
        return float("nan")
    sub = panel.dropna(subset=[col, "fwd_mdd_20d"]).copy()
    if sub.empty:
        return float("nan")
    try:
        sub["fs_q"] = sub.groupby("trade_date")[col].transform(
            lambda s: pd.qcut(s.rank(method="first"), 5, labels=False, duplicates="drop")
        )
    except ValueError:
        return float("nan")
    q1 = sub.loc[sub["fs_q"] == 0, "fwd_mdd_20d"].median()
    q5 = sub.loc[sub["fs_q"] == 4, "fwd_mdd_20d"].median()
    if pd.isna(q1) or pd.isna(q5):
        return float("nan")
    return float(q1 - q5)


def _top10_mdd_quantiles(panel: pd.DataFrame, score_col: str) -> dict[str, float]:
    top = _top_n(panel, score_col)
    if top.empty or "fwd_mdd_20d" not in top.columns:
        return {"p10": np.nan, "p25": np.nan, "p50": np.nan}
    s = top["fwd_mdd_20d"].dropna()
    if s.empty:
        return {"p10": np.nan, "p25": np.nan, "p50": np.nan}
    return {"p10": float(s.quantile(0.10)), "p25": float(s.quantile(0.25)), "p50": float(s.quantile(0.50))}


def _slow_filter_proposed_year_section(
    panel: pd.DataFrame,
    prices: pd.DataFrame,
    extreme: set,
) -> list[str]:
    old_col = V3_FACTOR_SLOW_RAW_OLD_COL if V3_FACTOR_SLOW_RAW_OLD_COL in panel.columns else V3_SCORE_RAW_COL
    prop_col = V3_FACTOR_SLOW_RAW_PROPOSED_COL
    if prop_col not in panel.columns:
        return ["", "## 9. old_filter vs slow_filter_proposed（30%/0.50）", "", "> proposed 列未生成", ""]

    m_old = _grid_row_metrics(panel, old_col, extreme, prices)
    m_prop = _grid_row_metrics(panel, prop_col, extreme, prices)
    q1_v1 = _q1_q5_mdd_spread(panel)
    q1_v2 = _q1_q5_mdd_spread_col(panel, V3_FACTOR_SLOW_V2_COL) if V3_FACTOR_SLOW_V2_COL in panel.columns else np.nan

    overlaps = []
    for _, g in panel.groupby("trade_date"):
        if len(g) < TOP_N:
            continue
        a = set(g.nlargest(TOP_N, old_col)["ts_code"].astype(str))
        b = set(g.nlargest(TOP_N, prop_col)["ts_code"].astype(str))
        overlaps.append(len(a & b))
    ov = float(np.mean(overlaps)) if overlaps else np.nan

    mdd_old = _top10_mdd_quantiles(panel, old_col)
    mdd_prop = _top10_mdd_quantiles(panel, prop_col)

    lines = [
        "",
        "## 9. old_filter vs slow_filter_proposed（30%/0.50）",
        "",
        f"- 参数：bottom **{int(V3_FACTOR_SLOW_PROPOSED_MIN_QUANTILE * 100)}%** + cap **{V3_FACTOR_SLOW_PROPOSED_SCORE_CAP:.2f}**",
        f"- Top10 平均重合（old vs proposed）：**{ov:.1f}**/10" if not pd.isna(ov) else "- Top10 平均重合：—",
        f"- factor_slow Q1−Q5 20d MDD 差：**{_fp(q1_v1)}**",
    ]
    if pd.notna(q1_v2):
        lines.append(f"- factor_slow_v2 Q1−Q5 20d MDD 差：**{_fp(q1_v2)}**（含估值维度）")
    lines.extend([
        "",
        "| 指标 | old_filter | slow_proposed | Δ |",
        "|------|------------|---------------|---|",
        f"| Top10 5d | {_fp(m_old['top10_5d'])} | {_fp(m_prop['top10_5d'])} | {_fp(m_prop['top10_5d'] - m_old['top10_5d'] if pd.notna(m_prop['top10_5d']) and pd.notna(m_old['top10_5d']) else np.nan)} |",
        f"| Top10 5d 胜率 | {_fh(m_old['top10_5d_hit'])} | {_fh(m_prop['top10_5d_hit'])} | — |",
        f"| Top10 10d | {_fp(m_old['top10_10d'])} | {_fp(m_prop['top10_10d'])} | {_fp(m_prop['top10_10d'] - m_old['top10_10d'] if pd.notna(m_prop['top10_10d']) and pd.notna(m_old['top10_10d']) else np.nan)} |",
        f"| 极端日 T+1 | {_fp(m_old['ext_t1'])} | {_fp(m_prop['ext_t1'])} | — |",
        f"| 极端日 5d | {_fp(m_old['ext_5d'])} | {_fp(m_prop['ext_5d'])} | — |",
        f"| 极端暴雷占比 | {_fh(m_old['ext_crash']) if not pd.isna(m_old['ext_crash']) else '—'} | {_fh(m_prop['ext_crash']) if not pd.isna(m_prop['ext_crash']) else '—'} | — |",
        "",
        "### Top10 20d MDD 分位（左尾）",
        "",
        "| 分位 | old_filter | slow_proposed |",
        "|------|------------|---------------|",
        f"| p10 | {_fp(mdd_old['p10'])} | {_fp(mdd_prop['p10'])} |",
        f"| p25 | {_fp(mdd_old['p25'])} | {_fp(mdd_prop['p25'])} |",
        f"| p50 | {_fp(mdd_old['p50'])} | {_fp(mdd_prop['p50'])} |",
        "",
        "> paper 实验臂 `experiment_v3_slow_filter_proposed` 使用 `score_v3_slow_proposed` 排序。",
    ])
    return lines


def _top10_worst_penetration_section(panel: pd.DataFrame, prices: pd.DataFrame) -> list[str]:
    if V3_FACTOR_SLOW_COL not in panel.columns or "score_v3_base" not in panel.columns:
        return []

    old_col = V3_FACTOR_SLOW_RAW_OLD_COL if V3_FACTOR_SLOW_RAW_OLD_COL in panel.columns else V3_SCORE_RAW_COL
    slow_col = V3_FACTOR_SLOW_RAW_SLOW_COL if V3_FACTOR_SLOW_RAW_SLOW_COL in panel.columns else None

    worst_rows = []
    cap_hits = 0
    kick_out = 0
    n_days = 0

    for _, g in panel.groupby("trade_date", sort=False):
        ok = g.dropna(subset=[old_col, V3_FACTOR_SLOW_COL])
        if len(ok) < TOP_N:
            continue
        top_old = ok.nlargest(TOP_N, old_col)
        n_days += 1
        worst = top_old.nsmallest(WORST_K, V3_FACTOR_SLOW_COL)
        worst_rows.append(worst)
        if slow_col and slow_col in g.columns:
            top_slow = ok.nlargest(TOP_N, slow_col)
            slow_set = set(top_slow["ts_code"].astype(str))
            for code in worst["ts_code"].astype(str):
                if code not in slow_set:
                    kick_out += 1
        base = pd.to_numeric(g.loc[top_old.index, "score_v3_base"], errors="coerce")
        capped = apply_v3_factor_filter(
            g.loc[top_old.index],
            base,
            top_old[V3_FACTOR_SLOW_COL],
            min_quantile=0.30,
            score_cap=0.60,
            enabled=True,
        )
        cap_hits += int((capped < base - 1e-9).sum())

    if not worst_rows:
        return ["", "## 8. Top10 烂票穿透", "", "> 样本不足", ""]

    worst_all = pd.concat(worst_rows, ignore_index=True)
    top_all = _top_n(panel, old_col)

    def _avg(df, col):
        return float(pd.to_numeric(df[col], errors="coerce").mean())

    lines = [
        "",
        "## 8. Top10 烂票穿透（old Top10 中 factor_slow 最差 3 只）",
        "",
        "### 8.1 最差 3 只 vs 全 Top10",
        "",
        "| 组别 | 5d | 10d | 20d | 20d MDD 中位 | 20d MDD p10 |",
        "|------|----|-----|-----|--------------|-------------|",
    ]
    for label, df in (("最差3", worst_all), ("全Top10", top_all)):
        if df.empty:
            continue
        mdd = pd.to_numeric(df["fwd_mdd_20d"], errors="coerce")
        lines.append(
            f"| {label} | {_fp(_avg(df, 'fwd_ret_5d'))} | {_fp(_avg(df, 'fwd_ret_10d'))} | "
            f"{_fp(_avg(df, 'fwd_ret_20d'))} | {_fp(float(mdd.median()))} | {_fp(float(mdd.quantile(0.10)))} |"
        )

    deep = float((worst_all["fwd_mdd_20d"] <= -0.20).mean()) if worst_all["fwd_mdd_20d"].notna().any() else np.nan
    deep_top = float((top_all["fwd_mdd_20d"] <= -0.20).mean()) if top_all["fwd_mdd_20d"].notna().any() else np.nan
    lines.extend([
        "",
        "### 8.2 slow filter（30%/0.60）对烂票的处置",
        "",
        f"- 统计日数：**{n_days}**（每日 old Top10 取 factor_slow 最差 {WORST_K} 只）",
        f"- 烂票被 cap 次数（在 old Top10 内）：**{cap_hits}** / {n_days * WORST_K}",
        f"- 烂票被踢出 slow Top10 次数：**{kick_out}** / {n_days * WORST_K}",
        f"- 最差3 的 20d MDD≤−20% 占比：**{_fh(deep)}** vs 全 Top10 **{_fh(deep_top)}**",
        "",
        "### 8.3 栅格下烂票被踢出 Top10 频率（相对 old Top10 最差3）",
        "",
        "| bottom% | cap | 踢出次数 | 踢出率 |",
        "|---------|-----|----------|--------|",
    ])

    work = panel.copy()
    for min_q in SLOW_GRID_QUANTILES:
        for cap in SLOW_GRID_CAPS:
            col = f"_pen_{int(min_q * 100)}_{cap:.2f}"
            work[col] = _build_filtered_scores(work, V3_FACTOR_SLOW_COL, min_quantile=min_q, score_cap=cap)
            kicks = 0
            for _, g in work.groupby("trade_date", sort=False):
                ok = g.dropna(subset=[old_col, V3_FACTOR_SLOW_COL, col])
                if len(ok) < TOP_N:
                    continue
                top_old = ok.nlargest(TOP_N, old_col)
                worst = top_old.nsmallest(WORST_K, V3_FACTOR_SLOW_COL)
                top_new = ok.nlargest(TOP_N, col)
                new_set = set(top_new["ts_code"].astype(str))
                kicks += sum(1 for c in worst["ts_code"].astype(str) if c not in new_set)
            rate = kicks / max(n_days * WORST_K, 1)
            lines.append(f"| {int(min_q * 100)}% | {cap:.2f} | {kicks} | {_fh(rate)} |")

    return lines



def _bucket_table(panel: pd.DataFrame, col: str, fwd_cols: tuple[str, ...]) -> list[str]:
    sub = panel.dropna(subset=[col]).copy()
    if sub.empty:
        return ["> 样本不足", ""]
    try:
        sub["bucket"] = sub.groupby("trade_date")[col].transform(
            lambda s: pd.qcut(s.rank(method="first"), 5, labels=False, duplicates="drop")
        )
    except ValueError:
        return ["> 分桶失败", ""]
    lines = [
        "",
        f"| 分位桶 | n | " + " | ".join(f"{c.replace('fwd_ret_', '')}d均值" for c in fwd_cols) + " |",
        "|--------|---|" + "|".join(["---"] * len(fwd_cols)) + "|",
    ]
    for q in range(5):
        g = sub[sub["bucket"] == q]
        if g.empty:
            continue
        cells = [f"Q{q + 1}", str(len(g))]
        for c in fwd_cols:
            cells.append(_fp(float(g[c].mean())) if c in g.columns else "—")
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _fuzong_attention_section(panel: pd.DataFrame) -> list[str]:
    if "attention_score" not in panel.columns or panel["attention_score"].notna().sum() < 30:
        return ["", "## 9. 福总 attention / crowding（audit-only）", "", "> attention 层未附着或样本不足", ""]

    sub = panel.copy()
    lines = [
        "",
        "## 9. 福总 attention / crowding（audit-only）",
        "",
        f"- production crowding cap：**{'开启' if V3_USE_CROWDING_CAP else '关闭（默认）'}**",
        f"- crowding 阈值：**{V3_CROWDING_SCORE_THRESHOLD:.2f}**",
        "",
        "### 9.1 attention_score 分位桶",
    ]
    lines.extend(_bucket_table(sub, "attention_score", ("fwd_ret_5d", "fwd_ret_10d")))

    lines.extend(["", "### 9.2 crowding_score 分位桶", ""])
    crowd_sub = sub.dropna(subset=["crowding_score"]).copy()
    if not crowd_sub.empty:
        lines.extend(_bucket_table(crowd_sub, "crowding_score", ("fwd_ret_5d", "fwd_ret_10d")))
        if "fwd_mdd_10d" in crowd_sub.columns:
            lines.extend(["", "| 分位桶 | 10d MDD 中位 |", "|--------|--------------|"])
            try:
                crowd_sub["bucket"] = crowd_sub.groupby("trade_date")["crowding_score"].transform(
                    lambda s: pd.qcut(s.rank(method="first"), 5, labels=False, duplicates="drop")
                )
                for q in range(5):
                    g = crowd_sub[crowd_sub["bucket"] == q]
                    if g.empty:
                        continue
                    lines.append(f"| Q{q + 1} | {_fp(float(g['fwd_mdd_10d'].median()))} |")
            except ValueError:
                pass

    # crowding cap 模拟（production 默认关）
    sim_parts: list[pd.Series] = []
    sim_audit_parts: list[pd.DataFrame] = []
    score_col = PRIMARY_SCORE_COL if PRIMARY_SCORE_COL in sub.columns else V3_SCORE_RAW_COL
    for _, g in sub.groupby("trade_date", sort=False):
        base = pd.to_numeric(g[score_col], errors="coerce")
        _, audit_df = apply_crowding_cap(base, g, audit=True, simulate=True)
        sim_audit_parts.append(audit_df)
    if sim_audit_parts:
        sim_all = pd.concat(sim_audit_parts)
        sub = sub.copy()
        sub["crowding_cap_applied"] = sim_all["crowding_cap_applied"].values
        sub["score_before_crowding_cap"] = sim_all["score_before_crowding_cap"].values
        sub["score_after_crowding_cap"] = sim_all["score_after_crowding_cap"].values

        hit = sub[sub["crowding_cap_applied"].astype(bool)]
        miss = sub[~sub["crowding_cap_applied"].astype(bool)]
        top_hits = 0
        top_total = 0
        for _, g in sub.groupby("trade_date", sort=True):
            ok = g.dropna(subset=[score_col])
            if len(ok) < TOP_N:
                continue
            top = ok.nlargest(TOP_N, score_col)
            top_total += TOP_N
            top_hits += int(top["crowding_cap_applied"].astype(bool).sum())

        lines.extend([
            "",
            "### 9.3 crowding cap 模拟命中（experiment 模式，production 仍关闭）",
            "",
            f"- 命中样本：**{len(hit)}** / {len(sub)}（**{len(hit) / max(len(sub), 1):.1%}**）",
            f"- Top10 中命中：**{top_hits}** / {top_total}",
            f"- 命中组 5d 均值：**{_fp(_summarize(hit['fwd_ret_5d'])['mean'])}**",
            f"- 未命中组 5d 均值：**{_fp(_summarize(miss['fwd_ret_5d'])['mean'])}**",
        ])

    rot = sub[sub.get("high_low_rotation_flag", False).astype(bool)] if "high_low_rotation_flag" in sub.columns else pd.DataFrame()
    all5 = _summarize(sub["fwd_ret_5d"]) if "fwd_ret_5d" in sub.columns else {"mean": np.nan}
    rot5 = _summarize(rot["fwd_ret_5d"]) if not rot.empty else {"mean": np.nan}
    rot10 = _summarize(rot["fwd_ret_10d"]) if not rot.empty else {"mean": np.nan}
    lines.extend([
        "",
        "### 9.4 rotation 候选（high_low_rotation_flag）",
        "",
        f"- rotation 样本：**{len(rot)}** / {len(sub)}（**{len(rot) / max(len(sub), 1):.1%}**）",
        f"- rotation 5d 均值：**{_fp(rot5['mean'])}** vs 全样本 **{_fp(all5['mean'])}**",
        f"- rotation 10d 均值：**{_fp(rot10['mean'])}**",
    ])
    return lines


def _junjun_macro_section(panel: pd.DataFrame) -> list[str]:
    if "macro_regime_flag" not in panel.columns or panel["macro_regime_flag"].notna().sum() < 5:
        return ["", "## 10. Junjun 宏观 regime（audit-only overlay）", "", "> 宏观层未附着或样本不足", ""]

    sub = panel.copy()
    date_level = sub.groupby("trade_date", sort=False).first().reset_index()
    n_dates = len(date_level)

    macro_dist = date_level["macro_regime_flag"].value_counts(normalize=True)
    trade_dist = date_level["trading_regime"].value_counts(normalize=True)

    lines = [
        "",
        "## 10. Junjun 宏观 regime（audit-only overlay）",
        "",
        f"- reversal 宏观 overlay：**{'开启' if USE_JUNJUN_MACRO_FOR_REVERSAL else '关闭'}**",
        f"- 组合仓位 cap overlay：**{'开启' if USE_JUNJUN_MACRO_PORTFOLIO_CAP else '关闭'}**",
        f"- 统计交易日：**{n_dates}**",
        "",
        "### 10.1 macro_regime_flag 分布（按日）",
        "",
        "| regime | 占比 |",
        "|--------|------|",
    ]
    for flag in ("risk_on", "neutral", "risk_off"):
        pct = float(macro_dist.get(flag, 0.0))
        lines.append(f"| {flag} | {_fh(pct)} |")

    lines.extend([
        "",
        "### 10.2 trading_regime 分布（按日）",
        "",
        "| regime | 占比 |",
        "|--------|------|",
    ])
    for flag in ("trend", "neutral", "mean_reversion_friendly"):
        pct = float(trade_dist.get(flag, 0.0))
        lines.append(f"| {flag} | {_fh(pct)} |")

    lines.extend([
        "",
        "### 10.3 macro_regime_flag × Top10 5d/10d（按日 regime）",
        "",
        "| macro | 5d均值 | 10d均值 | 日数 |",
        "|-------|--------|---------|------|",
    ])
    for flag in ("risk_on", "neutral", "risk_off"):
        days = set(date_level.loc[date_level["macro_regime_flag"] == flag, "trade_date"])
        g = sub[sub["trade_date"].isin(days)]
        if g.empty:
            continue
        top = g.groupby("trade_date", sort=False).apply(
            lambda x: x.nlargest(TOP_N, PRIMARY_SCORE_COL), include_groups=False
        )
        r5 = _fp(_summarize(top["fwd_ret_5d"])["mean"] if "fwd_ret_5d" in top.columns else np.nan)
        r10 = _fp(_summarize(top["fwd_ret_10d"])["mean"] if "fwd_ret_10d" in top.columns else np.nan)
        lines.append(f"| {flag} | {r5} | {r10} | {len(days)} |")

    lines.extend([
        "",
        "### 10.4 trading_regime × reversal 表现（Top10）",
        "",
        "| trading | 5d均值 | 10d均值 | eff_rev中位 | 日数 |",
        "|---------|--------|---------|-------------|------|",
    ])
    for flag in ("trend", "neutral", "mean_reversion_friendly"):
        days = set(date_level.loc[date_level["trading_regime"] == flag, "trade_date"])
        g = sub[sub["trade_date"].isin(days)]
        if g.empty:
            continue
        top = g.groupby("trade_date", sort=False).apply(
            lambda x: x.nlargest(TOP_N, PRIMARY_SCORE_COL), include_groups=False
        )
        r5 = _fp(_summarize(top["fwd_ret_5d"])["mean"] if "fwd_ret_5d" in top.columns else np.nan)
        r10 = _fp(_summarize(top["fwd_ret_10d"])["mean"] if "fwd_ret_10d" in top.columns else np.nan)
        eff = float(g["effective_reversal_multiplier"].median()) if "effective_reversal_multiplier" in g.columns else np.nan
        lines.append(f"| {flag} | {r5} | {r10} | {_fp(eff)} | {len(days)} |")

    if "effective_reversal_multiplier" in sub.columns and sub["effective_reversal_multiplier"].notna().sum() >= 30:
        lines.extend(["", "### 10.5 effective_reversal_multiplier 分位桶", ""])
        lines.extend(_bucket_table(sub, "effective_reversal_multiplier", ("fwd_ret_5d", "fwd_ret_10d")))

    return lines

def run_audit(*, recent_days: int = 120) -> tuple[str, pd.DataFrame]:
    panel, prices = _score_panel(recent_days)
    if panel.empty or V3_SCORE_RAW_COL not in panel.columns:
        raise ValueError("无 eligible 或缺少 score_v3_raw")

    risk_col, raw_col = PRIMARY_SCORE_COL, V3_SCORE_RAW_COL
    index_ret = _load_index_returns()
    pool_ret = _pool_equal_weight_ret(prices)
    dates = set(panel["trade_date"].unique())
    extreme = _extreme_dates(dates, index_ret, pool_ret)

    lines = [
        "# V3 风控层审计（score_v3 vs score_v3_raw）",
        "",
        f"- 样本：近 **{recent_days}** 个交易日 eligible",
        f"- 区间：{panel['trade_date'].min().date()} ~ {panel['trade_date'].max().date()}",
        f"- 极端日：沪深300 |涨跌|≥{EXTREME_INDEX_PCT:.0f}% 或池等权 |ret|≥{EXTREME_POOL_PCT:.1%} → **{len(extreme)}** 天",
        "",
        "## 1. 5d / 10d（各用自身 score 选 Top 分位）",
        "",
        "| 分位 | 指标 | risk | raw | Δ |",
        "|------|------|------|-----|---|",
    ]

    rs10 = _top_n(panel, risk_col)
    ws10 = _top_n(panel, raw_col)

    for pct, plabel in ((0.20, "Top20%"), (0.10, "Top10%"), (None, "Top10固定")):
        rs = _top_bucket(panel, risk_col, 0.20 if pct == 0.20 else 0.10) if pct else rs10
        ws = _top_bucket(panel, raw_col, 0.20 if pct == 0.20 else 0.10) if pct else ws10
        for h, col in ((5, "fwd_ret_5d"), (10, "fwd_ret_10d")):
            r, w = _summarize(rs[col]), _summarize(ws[col])
            d = r["mean"] - w["mean"] if pd.notna(r["mean"]) and pd.notna(w["mean"]) else np.nan
            lines.append(f"| {plabel} | {h}d收益 | {_fp(r['mean'])} | {_fp(w['mean'])} | {_fp(d)} |")
            dh = r["hit"] - w["hit"] if pd.notna(r["hit"]) and pd.notna(w["hit"]) else np.nan
            lines.append(f"| {plabel} | {h}d胜率 | {_fh(r['hit'])} | {_fh(w['hit'])} | {_fh(dh) if not pd.isna(dh) else '—'} |")

    dr = _summarize(rs10.groupby("trade_date")["fwd_ret_5d"].mean())
    dw = _summarize(ws10.groupby("trade_date")["fwd_ret_5d"].mean())
    lines.extend([
        "",
        f"- Top10 **5d 日度组合均值**：risk {_fp(dr['mean'])} vs raw {_fp(dw['mean'])}",
        f"- 日度 Sharpe：risk {_fs(dr['sharpe'])} vs raw {_fs(dw['sharpe'])}",
        "",
        "## 2. 极端日 Top10",
        "",
    ])

    if not extreme:
        lines.append("_无极端日_")
        rs_e = ws_e = pd.DataFrame()
    else:
        p_ext = panel[panel["trade_date"].isin(extreme)]
        rs_e = _top_n(p_ext, risk_col)
        ws_e = _top_n(p_ext, raw_col)
        lines.extend(["| 指标 | risk | raw |", "|------|------|-----|"])
        fwd1 = _forward_returns(prices, 1).rename(columns={"fwd_ret_1d": "fwd_ret_1d"})
        for col, name in (("fwd_ret_1d", "T+1"), ("fwd_ret_5d", "5d"), ("fwd_ret_10d", "10d")):
            if col == "fwd_ret_1d":
                mr = rs_e.merge(fwd1, on=["trade_date", "ts_code"], how="left")
                mw = ws_e.merge(fwd1, on=["trade_date", "ts_code"], how="left")
                r, w = _summarize(mr[col]), _summarize(mw[col])
            else:
                r, w = _summarize(rs_e[col]), _summarize(ws_e[col])
            lines.append(f"| {name}均收益 | {_fp(r['mean'])} | {_fp(w['mean'])} |")
        overlaps = []
        for d in sorted(extreme):
            g = p_ext[p_ext["trade_date"] == d]
            if len(g) < TOP_N:
                continue
            a = set(g.nlargest(TOP_N, risk_col)["ts_code"].astype(str))
            b = set(g.nlargest(TOP_N, raw_col)["ts_code"].astype(str))
            overlaps.append(len(a & b))
        if overlaps:
            lines.append(f"- 极端日 Top10 平均重合：**{np.mean(overlaps):.1f}**/10")
        mr = rs_e.merge(fwd1, on=["trade_date", "ts_code"], how="left")
        mw = ws_e.merge(fwd1, on=["trade_date", "ts_code"], how="left")
        lines.append(
            f"- 次日暴跌(≤-5%)占比：risk {_fh(float((mr['fwd_ret_1d'] <= -0.05).mean()))} vs raw {_fh(float((mw['fwd_ret_1d'] <= -0.05).mean()))}"
        )

    lines.extend(["", "## 3. Top10 路径最大回撤分位", "", "| h | p | risk | raw |", "|---|---|------|-----|"])
    for h in (5, 10):
        col = f"fwd_mdd_{h}d"
        rs, ws = _top_n(panel, risk_col)[col], _top_n(panel, raw_col)[col]
        for p, pl in ((0.10, "p10"), (0.25, "p25"), (0.50, "p50")):
            rv = float(rs.quantile(p)) if rs.notna().any() else np.nan
            wv = float(ws.quantile(p)) if ws.notna().any() else np.nan
            lines.append(f"| {h}d | {pl} | {_fp(rv)} | {_fp(wv)} |")

    lines.extend(["", "## 4. 摘要", ""])
    if not rs10.empty:
        r5 = _summarize(rs10["fwd_ret_5d"])["mean"]
        w5 = _summarize(ws10["fwd_ret_5d"])["mean"]
        if pd.notna(r5) and pd.notna(w5):
            tag = "未明显伤害全样本 Top10 5d 均值" if r5 >= w5 - 0.002 else "Top10 5d 均值略缩，看极端日/回撤"
            lines.append(f"- 5d Top10：risk {_fp(r5)} vs raw {_fp(w5)} — {tag}")
    if not rs_e.empty:
        mdd_r = rs_e["fwd_mdd_5d"].median()
        mdd_w = ws_e["fwd_mdd_5d"].median()
        if pd.notna(mdd_r) and pd.notna(mdd_w):
            better = "左尾改善" if mdd_r > mdd_w else "左尾未改善"
            lines.append(f"- 极端日 Top10 5d 中位回撤：risk {_fp(mdd_r)} vs raw {_fp(mdd_w)}（{better}）")

    lines.extend(_factor_slow_section(panel, prices))
    lines.extend(_filter_compare_section(panel))
    grid_lines, _ = _slow_filter_grid_section(panel, prices, extreme)
    lines.extend(grid_lines)
    lines.extend(_top10_worst_penetration_section(panel, prices))
    lines.extend(_slow_filter_proposed_year_section(panel, prices, extreme))
    lines.extend(_fuzong_attention_section(panel))
    lines.extend(_junjun_macro_section(panel))

    daily_rows = []
    for d, g in panel.groupby("trade_date"):
        ts = pd.Timestamp(d)
        rs = g.nlargest(TOP_N, risk_col)
        ws = g.nlargest(TOP_N, raw_col)
        daily_rows.append({
            "trade_date": ts.strftime("%Y-%m-%d"),
            "is_extreme": ts in extreme,
            "top10_overlap": len(set(rs["ts_code"]) & set(ws["ts_code"])),
            "top10_risk_fwd5d": rs["fwd_ret_5d"].mean(),
            "top10_raw_fwd5d": ws["fwd_ret_5d"].mean(),
        })
    return "\n".join(lines), pd.DataFrame(daily_rows)


def write_audit_report(*, recent_days: int = 120) -> Path:
    md, df = run_audit(recent_days=recent_days)
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(md, encoding="utf-8")
    df.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    print(f"风控审计: {OUT_MD}")
    return OUT_MD


def audit_report_lines(*, recent_days: int = 120) -> list[str]:
    try:
        md, _ = run_audit(recent_days=recent_days)
        return ["", "---", "", md]
    except Exception as exc:
        return ["", "## V3 风控审计", "", f"> 失败: {exc}", ""]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=120)
    args = ap.parse_args()
    write_audit_report(recent_days=args.days)


if __name__ == "__main__":
    main()
