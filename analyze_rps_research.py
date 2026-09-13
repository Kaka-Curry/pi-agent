# -*- coding: utf-8 -*-
"""
RPS（相对强度）研究脚本 — 仅写 output/，不改 score_v2 主排序。

运行：cd adaptive_factor_search && python analyze_rps_research.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from scoring import calc_pullback_score, calc_ram_60, pct_rank
from universe import CANDIDATE_STOCKS

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
PANEL_PATH = ROOT / "data" / "input_data_with_factors.csv"
INDEX_PATH = ROOT / "data" / "index_000300_daily.csv"

N_DAYS = 120
RECENT_WINDOW = 20
FORWARD_HORIZONS = (1, 3, 5)
POOL_CODES = {c for c, _ in CANDIDATE_STOCKS}

OUT_CORR = OUTPUT_DIR / "rps_factor_corr.csv"
OUT_OVERLAP = OUTPUT_DIR / "rps_overlap_with_v2.csv"
OUT_TS = OUTPUT_DIR / "rps_group_perf_timeseries.csv"
OUT_INCR = OUTPUT_DIR / "rps_incremental_by_date.csv"
OUT_MD = OUTPUT_DIR / "rps_research_report.md"

RPS_FACTORS = [
    "score_rps_idx_20",
    "score_rps_idx_60",
    "score_rps_accel",
    "score_rps_composite",
    "score_rps_pool_60",
    "score_trend_60",
    "score_ram_60",
    "score_pullback_20",
]

COMPOSITE_WEIGHTS = {"idx_20": 0.35, "idx_60": 0.45, "accel": 0.20}


def _parse_dates(series: pd.Series) -> pd.Series:
    s = series.astype(str).str.strip()
    if s.str.match(r"^\d{8}$").any():
        return pd.to_datetime(s, format="%Y%m%d", errors="coerce")
    return pd.to_datetime(s, errors="coerce")


def _load_index_returns() -> pd.DataFrame:
    if not INDEX_PATH.exists():
        return pd.DataFrame(columns=["trade_date", "idx_ret_20d", "idx_ret_60d"])
    idx = pd.read_csv(INDEX_PATH, encoding="utf-8-sig")
    idx.columns = [c.lstrip("\ufeff") for c in idx.columns]
    idx["trade_date"] = _parse_dates(idx["trade_date"])
    idx = idx.sort_values("trade_date")
    idx["idx_ret_20d"] = idx["close"].pct_change(20)
    idx["idx_ret_60d"] = idx["close"].pct_change(60)
    return idx[["trade_date", "idx_ret_20d", "idx_ret_60d"]]


def _load_panel() -> pd.DataFrame:
    if not PANEL_PATH.exists():
        raise FileNotFoundError(f"未找到面板: {PANEL_PATH}")
    df = pd.read_csv(PANEL_PATH, encoding="utf-8-sig")
    df.columns = [c.lstrip("\ufeff") for c in df.columns]
    df["trade_date"] = _parse_dates(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)
    df = df[df["ts_code"].isin(POOL_CODES)].copy()
    df = df[df["trade_date"].notna()].copy()
    for c in ("close", "ret_20d", "ret_60d", "vol_20d", "vol_60d", "bias_ma20"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.sort_values(["ts_code", "trade_date"])
    df["ret_1d"] = df.groupby("ts_code")["close"].pct_change()
    for h in FORWARD_HORIZONS:
        df[f"fwd_ret_{h}d"] = df.groupby("ts_code")["close"].pct_change(-h).shift(-h)
    return df


def _assign_tertiles(scores: pd.Series) -> pd.Series:
    valid = scores.dropna()
    labels = pd.Series(index=scores.index, dtype=object)
    if valid.empty:
        return labels
    order = valid.sort_values(ascending=False).index.tolist()
    n = len(order)
    if n < 9:
        high_set = set(order[: min(3, n)])
        low_set = set(order[max(0, n - 3) :])
    else:
        t = n // 3
        high_set = set(order[:t])
        low_set = set(order[-t:])
    for idx in order:
        if idx in high_set:
            labels.loc[idx] = "high"
        elif idx in low_set:
            labels.loc[idx] = "low"
        else:
            labels.loc[idx] = "mid"
    return labels


def build_rps_features(df: pd.DataFrame, idx_ret: pd.DataFrame) -> pd.DataFrame:
    out = df.merge(idx_ret, on="trade_date", how="left")
    out["rps_vs_hs300_20"] = out["ret_20d"] - out["idx_ret_20d"]
    out["rps_vs_hs300_60"] = out["ret_60d"] - out["idx_ret_60d"]

    pieces: list[pd.DataFrame] = []
    for _, g in out.groupby("trade_date", sort=True):
        sub = g.copy()
        sub["score_rps_pool_60"] = pct_rank(sub["ret_60d"])
        sub["score_trend_60"] = pct_rank(sub["ret_60d"])
        sub["ram_60"] = calc_ram_60(sub["ret_60d"], sub["vol_60d"])
        sub["score_ram_60"] = pct_rank(sub["ram_60"]).fillna(0.0)

        if sub["rps_vs_hs300_20"].notna().sum() >= 5:
            sub["score_rps_idx_20"] = pct_rank(sub["rps_vs_hs300_20"])
        else:
            sub["score_rps_idx_20"] = np.nan
        if sub["rps_vs_hs300_60"].notna().sum() >= 5:
            sub["score_rps_idx_60"] = pct_rank(sub["rps_vs_hs300_60"])
        else:
            sub["score_rps_idx_60"] = np.nan

        sub["score_rps_accel"] = sub["score_rps_idx_20"] - sub["score_rps_idx_60"]
        sub["score_rps_accel_rank"] = pct_rank(sub["score_rps_accel"].fillna(0.0))

        w = COMPOSITE_WEIGHTS
        sub["score_rps_composite"] = (
            w["idx_20"] * sub["score_rps_idx_20"].fillna(0.5)
            + w["idx_60"] * sub["score_rps_idx_60"].fillna(0.5)
            + w["accel"] * sub["score_rps_accel_rank"].fillna(0.5)
        )
        if "bias_ma20" in sub.columns:
            sub["score_pullback_20"] = calc_pullback_score(sub["bias_ma20"])
        pieces.append(sub)

    return pd.concat(pieces, ignore_index=True)


def spearman_by_horizon(panel: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict] = []
    for fac in RPS_FACTORS:
        if fac not in panel.columns:
            continue
        for h in FORWARD_HORIZONS:
            col = f"fwd_ret_{h}d"
            sub = panel.dropna(subset=[fac, col])
            corr = float(sub[fac].corr(sub[col], method="spearman")) if len(sub) >= 30 else np.nan
            rows.append({"factor": fac, "horizon": f"{h}d", "spearman_corr": corr, "n_obs": len(sub)})
    return pd.DataFrame(rows)


def overlap_with_v2(panel: pd.DataFrame) -> pd.DataFrame:
    pairs = [
        ("score_rps_composite", "score_trend_60"),
        ("score_rps_composite", "score_ram_60"),
        ("score_rps_idx_60", "score_trend_60"),
        ("score_rps_accel", "score_trend_60"),
        ("score_rps_pool_60", "score_trend_60"),
    ]
    rows: list[dict] = []
    for a, b in pairs:
        sub = panel.dropna(subset=[a, b])
        if len(sub) < 20:
            continue
        rows.append(
            {
                "factor_a": a,
                "factor_b": b,
                "pearson_corr": float(sub[a].corr(sub[b])),
                "spearman_corr": float(sub[a].corr(sub[b], method="spearman")),
                "n_obs": len(sub),
            }
        )
    return pd.DataFrame(rows)


def build_group_timeseries(panel: pd.DataFrame, score_col: str, dates: list) -> pd.DataFrame:
    rows: list[dict] = []
    for dt in dates:
        day = panel[panel["trade_date"] == dt].dropna(subset=[score_col])
        if day.empty:
            continue
        day = day.copy()
        day["group"] = _assign_tertiles(day[score_col])
        rets = day.dropna(subset=["ret_1d"])

        def mean_ret(g: str) -> float:
            s = rets[rets["group"] == g]["ret_1d"]
            return float(s.mean()) if len(s) else np.nan

        rows.append(
            {
                "trade_date": dt,
                "score_col": score_col,
                "high_group_return": mean_ret("high"),
                "mid_group_return": mean_ret("mid"),
                "low_group_return": mean_ret("low"),
                "equal_weight_return": float(rets["ret_1d"].mean()) if len(rets) else np.nan,
                "n_stocks": len(day),
            }
        )
    ts = pd.DataFrame(rows)
    if ts.empty:
        return ts
    for col, nav in [
        ("high_group_return", "nav_high"),
        ("mid_group_return", "nav_mid"),
        ("low_group_return", "nav_low"),
        ("equal_weight_return", "nav_equal"),
    ]:
        ts[nav] = (1.0 + ts[col].fillna(0.0)).cumprod()
    return ts


def incremental_spread(panel: pd.DataFrame, dates: list) -> pd.DataFrame:
    rows: list[dict] = []
    for dt in dates:
        day = panel[panel["trade_date"] == dt].copy()
        day = day.dropna(subset=["score_trend_60", "score_rps_composite", "fwd_ret_3d"])
        if len(day) < 12:
            continue
        trend_hi = day["score_trend_60"] >= day["score_trend_60"].quantile(0.67)
        trend_lo = day["score_trend_60"] <= day["score_trend_60"].quantile(0.33)
        rps_hi = day["score_rps_composite"] >= day["score_rps_composite"].quantile(0.67)
        rps_lo = day["score_rps_composite"] <= day["score_rps_composite"].quantile(0.33)

        def spread(mask_hi, mask_lo):
            a = day.loc[mask_hi, "fwd_ret_3d"]
            b = day.loc[mask_lo, "fwd_ret_3d"]
            if len(a) < 2 or len(b) < 2:
                return np.nan
            return float(a.mean() - b.mean())

        rows.append(
            {
                "trade_date": dt,
                "rps_spread_within_high_trend": spread(trend_hi & rps_hi, trend_hi & rps_lo),
                "trend_spread_within_high_rps": spread(rps_hi & trend_hi, rps_hi & trend_lo),
            }
        )
    return pd.DataFrame(rows)


def _total_return(nav: pd.Series) -> float:
    return float(nav.iloc[-1] - 1.0) if len(nav) else float("nan")


def _fmt_pct(x: float) -> str:
    return f"{x * 100:.2f}%" if np.isfinite(x) else "N/A"


def build_report(
    *,
    corr: pd.DataFrame,
    overlap: pd.DataFrame,
    ts_rps: pd.DataFrame,
    ts_trend: pd.DataFrame,
    incr: pd.DataFrame,
    start: pd.Timestamp,
    end: pd.Timestamp,
    n_days: int,
    idx_coverage: float,
) -> str:
    def pick_corr(fac: str, h: str) -> float:
        row = corr[(corr["factor"] == fac) & (corr["horizon"] == h)]
        return float(row["spearman_corr"].iloc[0]) if len(row) else float("nan")

    rps3 = pick_corr("score_rps_composite", "3d")
    trend3 = pick_corr("score_trend_60", "3d")
    ram3 = pick_corr("score_ram_60", "3d")
    accel3 = pick_corr("score_rps_accel", "3d")

    ov = overlap[
        (overlap["factor_a"] == "score_rps_composite")
        & (overlap["factor_b"] == "score_trend_60")
    ]
    ov_trend = float(ov["spearman_corr"].iloc[0]) if len(ov) else float("nan")

    tr_rps = _total_return(ts_rps["nav_high"]) if not ts_rps.empty else float("nan")
    tr_trend = _total_return(ts_trend["nav_high"]) if not ts_trend.empty else float("nan")

    incr_recent = incr.tail(RECENT_WINDOW) if not incr.empty else incr
    mean_rps_incr = (
        float(incr_recent["rps_spread_within_high_trend"].mean())
        if not incr_recent.empty
        else float("nan")
    )

    # 同日所有股票共享 idx_ret_60d → score_rps_idx_60 与 score_trend_60 横截面秩相同
    idx60_same = overlap[
        (overlap["factor_a"] == "score_rps_idx_60")
        & (overlap["factor_b"] == "score_trend_60")
    ]
    idx60_redundant = (
        float(idx60_same["spearman_corr"].iloc[0]) > 0.99 if len(idx60_same) else False
    )
    redundant = np.isfinite(ov_trend) and ov_trend > 0.85
    accel_adds = np.isfinite(accel3) and np.isfinite(trend3) and accel3 > trend3 + 0.02
    incr_positive = np.isfinite(mean_rps_incr) and mean_rps_incr > 0.001

    if redundant and not accel_adds:
        verdict, reason, next_step = (
            "**暂不纳入 v2**",
            f"RPS 合成与 trend 重叠过高（Spearman≈{ov_trend:.2f}），池内动量已被 score_trend_60 覆盖。",
            "若要坚持强者恒强，用 score_rps_idx_60 **替代** 部分 trend 权重，而非新增第五分项。",
        )
    elif accel_adds and (incr_positive or rps3 > trend3 + 0.03):
        verdict, reason, next_step = (
            "**值得小规模试点**",
            f"相对沪深300 RPS 3日相关≈{rps3:.3f}，加速度≈{accel3:.3f}；高 trend 内高 RPS 近端 3 日均差≈{_fmt_pct(mean_rps_incr)}。",
            "试点：trend 拆为 pool_ret + rps_vs_hs300 + 小权重 accel，总动量权重仍约 0.35–0.40。",
        )
    elif idx_coverage < 0.9:
        verdict, reason, next_step = (
            "**数据不足**",
            f"沪深300 仅覆盖 {idx_coverage:.0%} 面板日。",
            "补全 index_000300_daily.csv 后重跑。",
        )
    else:
        idx_note = (
            "（注：rps_idx_60 与 trend 在数学上与池内 ret_60d 秩相同，因指数收益同日常数。）"
            if idx60_redundant
            else ""
        )
        verdict, reason, next_step = (
            "**观望：暂不纳入 v2**",
            f"3 日前瞻 Spearman 均接近 0（RPS {rps3:.3f} / trend {trend3:.3f} / ram {ram3:.3f}）；"
            f"合成 RPS 与 trend 重叠 {ov_trend:.2f}{idx_note} "
            "日频高分组收益高多为历史动量延续，不等于短期选股增量。",
            "维持防守权重；若坚持「强于大盘」，只考虑 **rps_idx_20 或 accel** 替代部分 trend，勿加第五分项。",
        )

    return f"""# RPS 因子研究结论（仅研究层）

> 脚本：`analyze_rps_research.py` — 未改主排序。

## 样本
- 面板：`input_data_with_factors.csv`（池 {len(POOL_CODES)} 只）
- 基准：`index_000300_daily.csv`，覆盖率 **{idx_coverage:.1%}**
- 区间：**{start.strftime('%Y-%m-%d')} ~ {end.strftime('%Y-%m-%d')}**（{n_days} 日）

## 前瞻 Spearman（3 日）
| 因子 | 相关 |
|------|------|
| score_rps_composite | {rps3:.3f} |
| score_trend_60 | {trend3:.3f} |
| score_ram_60 | {ram3:.3f} |
| score_rps_accel | {accel3:.3f} |

RPS vs trend 重叠：**{ov_trend:.3f}**（见 `rps_overlap_with_v2.csv`）

## 分组总收益（高分组）
| 依据 | 总收益 |
|------|--------|
| RPS composite | {_fmt_pct(tr_rps)} |
| trend_60 | {_fmt_pct(tr_trend)} |

## 结论
### {verdict}
{reason}

### 下一步
{next_step}

明细：`rps_factor_corr.csv`、`rps_group_perf_timeseries.csv`、`rps_incremental_by_date.csv`
"""


def main() -> None:
    print("analyze_rps_research.py")
    panel = build_rps_features(_load_panel(), _load_index_returns())
    all_dates = sorted(panel["trade_date"].dropna().unique())
    use_dates = all_dates[-N_DAYS:] if len(all_dates) > N_DAYS else all_dates
    sub = panel[panel["trade_date"].isin(use_dates)].copy()
    idx_cov = float(sub["idx_ret_60d"].notna().mean())

    corr = spearman_by_horizon(sub)
    overlap = overlap_with_v2(sub.dropna(subset=["score_rps_composite", "score_trend_60"]))
    ts_rps = build_group_timeseries(sub, "score_rps_composite", use_dates)
    ts_trend = build_group_timeseries(sub, "score_trend_60", use_dates)
    incr = incremental_spread(sub, use_dates)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    corr.to_csv(OUT_CORR, index=False, encoding="utf-8-sig")
    overlap.to_csv(OUT_OVERLAP, index=False, encoding="utf-8-sig")
    pd.concat([ts_rps, ts_trend], ignore_index=True).to_csv(OUT_TS, index=False, encoding="utf-8-sig")
    incr.to_csv(OUT_INCR, index=False, encoding="utf-8-sig")
    OUT_MD.write_text(
        build_report(
            corr=corr,
            overlap=overlap,
            ts_rps=ts_rps,
            ts_trend=ts_trend,
            incr=incr,
            start=pd.Timestamp(use_dates[0]),
            end=pd.Timestamp(use_dates[-1]),
            n_days=len(use_dates),
            idx_coverage=idx_cov,
        ),
        encoding="utf-8",
    )
    print(f"区间 {use_dates[0].date()} ~ {use_dates[-1].date()}, 指数覆盖 {idx_cov:.1%}")
    print(f"输出: {OUT_MD}")


if __name__ == "__main__":
    main()
