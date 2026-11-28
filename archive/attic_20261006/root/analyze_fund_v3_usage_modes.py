# -*- coding: utf-8 -*-
"""
fund_v3 使用方式验证：约束/过滤器 + 中期 horizon，而非短线线性融合。

（1）短周期 3/5/10 日：技术主导，fund_v3 硬过滤 / soft 约束
（2）中周期 20/60/120 日：fund_v3 季度/月度选股分层回测
（3）尾部风险：过滤 vs 基线 vs 旧融合 的极端亏损分布

运行：
  cd adaptive_factor_search
  python analyze_fund_v3_usage_modes.py

输出：
  output/fund_v3_usage_modes_report.md
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from analyze_fund_v3_fusion_winrate import (
    EVAL_DAYS,
    FUND_V3_TOTAL_MAX,
    MIN_POOL,
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_SCORE_COL,
    TOP_N,
    attach_forward_returns,
    bottleneck_bonus_map,
    build_fusion_scores,
    build_pit_fundamental_panel,
    enrich_fundamental_features,
    fetch_fundamental_history,
    fmt_pct,
    load_price_panel,
    prepare_scored_panel,
    score_fundamentals_cross_section,
)

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
OUT_MD = OUTPUT_DIR / "fund_v3_usage_modes_report.md"

SHORT_FWD = (3, 5, 10)
MID_FWD = (20, 60, 120)
PREPOOL_NS = (50, 100)
FILTER_PCTS = (0.10, 0.15, 0.20)
MID_REBALANCE = ("monthly", "quarterly")
MID_TOP_PCT = 0.20
MID_MIN_NAMES = 8


def _fund_v3_norm(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce") / FUND_V3_TOTAL_MAX


def select_tech_topn_filtered(
    day: pd.DataFrame,
    *,
    prepool_n: int,
    filter_bottom_pct: float,
    top_n: int = TOP_N,
    soft_tiebreak: bool = False,
) -> pd.DataFrame | None:
    """技术 Top prepool → 剔除 fund_v3 底部 x% → 再按技术取 TopN。"""
    elig = day[day[PRIMARY_ELIGIBLE_COL].astype(bool)].copy()
    elig = elig.dropna(subset=[PRIMARY_SCORE_COL, "fundamental_score_v3"])
    if len(elig) < MIN_POOL:
        return None

    elig["fund_v3_norm"] = _fund_v3_norm(elig["fundamental_score_v3"])
    pool = elig.nlargest(min(prepool_n, len(elig)), PRIMARY_SCORE_COL)
    if pool.empty:
        return None

    thr = pool["fund_v3_norm"].quantile(filter_bottom_pct)
    kept = pool[pool["fund_v3_norm"] > thr]
    if len(kept) < top_n:
        kept = pool.nlargest(top_n, PRIMARY_SCORE_COL)

    if soft_tiebreak:
        kept = kept.sort_values(
            [PRIMARY_SCORE_COL, "fund_v3_norm"],
            ascending=[False, False],
        )
    return kept.head(top_n)


def select_tech_baseline(day: pd.DataFrame, top_n: int = TOP_N) -> pd.DataFrame | None:
    elig = day[day[PRIMARY_ELIGIBLE_COL].astype(bool)].dropna(subset=[PRIMARY_SCORE_COL])
    if len(elig) < MIN_POOL:
        return None
    return elig.nlargest(top_n, PRIMARY_SCORE_COL)


def select_fusion(day: pd.DataFrame, score_col: str, top_n: int = TOP_N) -> pd.DataFrame | None:
    elig = day[day[PRIMARY_ELIGIBLE_COL].astype(bool)].dropna(subset=[score_col])
    if len(elig) < MIN_POOL:
        return None
    return elig.nlargest(top_n, score_col)


def portfolio_stats(top: pd.DataFrame, fwd_cols: list[str]) -> dict:
    row: dict = {"n_names": len(top)}
    for col in fwd_cols:
        rets = top[col].dropna()
        if len(rets) == 0:
            row[f"avg_{col}"] = np.nan
            row[f"win_{col}"] = np.nan
            row[f"worst_{col}"] = np.nan
            row[f"p05_{col}"] = np.nan
        else:
            row[f"avg_{col}"] = float(rets.mean())
            row[f"win_{col}"] = float((rets > 0).mean())
            row[f"worst_{col}"] = float(rets.min())
            row[f"p05_{col}"] = float(rets.quantile(0.05))
    return row


def rebalance_dates(trade_dates: list[pd.Timestamp], mode: str) -> list[pd.Timestamp]:
    s = pd.Series(trade_dates, dtype="datetime64[ns]")
    df = pd.DataFrame({"trade_date": s})
    if mode == "monthly":
        df["key"] = df["trade_date"].dt.to_period("M")
    elif mode == "quarterly":
        df["key"] = df["trade_date"].dt.to_period("Q")
    else:
        raise ValueError(mode)
    return df.groupby("key")["trade_date"].max().tolist()


def select_fund_v3_quintile(day: pd.DataFrame, top_pct: float = MID_TOP_PCT) -> pd.DataFrame | None:
    elig = day.dropna(subset=["fundamental_score_v3"])
    if len(elig) < MID_MIN_NAMES * 2:
        return None
    elig = elig.copy()
    elig["fund_v3_norm"] = _fund_v3_norm(elig["fundamental_score_v3"])
    n_top = max(MID_MIN_NAMES, int(np.ceil(len(elig) * top_pct)))
    return elig.nlargest(n_top, "fund_v3_norm")


def quintile_spread(day: pd.DataFrame, fwd_col: str) -> float | None:
    elig = day.dropna(subset=["fundamental_score_v3", fwd_col]).copy()
    if len(elig) < 20:
        return None
    elig["fund_v3_norm"] = _fund_v3_norm(elig["fundamental_score_v3"])
    try:
        elig["q"] = pd.qcut(elig["fund_v3_norm"], 5, labels=False, duplicates="drop")
    except ValueError:
        return None
    means = elig.groupby("q")[fwd_col].mean()
    if len(means) < 2:
        return None
    return float(means.iloc[-1] - means.iloc[0])


def summarize_variant(rows: list[dict], variant: str, fwd_days: tuple[int, ...]) -> dict:
    df = pd.DataFrame([r for r in rows if r.get("variant") == variant])
    if df.empty:
        return {"variant": variant}
    out: dict = {"variant": variant, "days": len(df)}
    for n in fwd_days:
        col = f"fwd_ret_{n}d"
        out[f"win_{n}d"] = df[f"win_{col}"].mean()
        out[f"avg_{n}d"] = df[f"avg_{col}"].mean()
        if f"worst_{col}" in df.columns:
            out[f"worst_p05_{n}d"] = df[f"p05_{col}"].mean()
            out[f"worst_min_{n}d"] = df[f"worst_{col}"].mean()
    return out


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    prices = load_price_panel()
    scored = prepare_scored_panel(prices)
    all_dates = sorted(scored["trade_date"].dropna().unique())
    max_fwd = max(*SHORT_FWD, *MID_FWD)
    eval_dates = all_dates[-EVAL_DAYS - max_fwd : -max_fwd]
    if len(eval_dates) < 40:
        raise RuntimeError("评估交易日不足")

    hist = enrich_fundamental_features(fetch_fundamental_history())
    pit = build_pit_fundamental_panel(hist, list(eval_dates))
    fund_scored = score_fundamentals_cross_section(pit, bottleneck_bonus_map())
    merge_cols = ["trade_date", "ts_code", "fundamental_score_v3", "fundamental_score_legacy"]
    panel = scored.merge(fund_scored[merge_cols], on=["trade_date", "ts_code"], how="left")
    panel = attach_forward_returns(panel, prices, fwd_days=(*SHORT_FWD, *MID_FWD))
    panel = build_fusion_scores(panel)

    short_fwd_cols = [f"fwd_ret_{n}d" for n in SHORT_FWD]
    mid_fwd_cols = [f"fwd_ret_{n}d" for n in MID_FWD]

    short_variants: list[tuple[str, object]] = [
        ("score_v2 技术基线", lambda d: select_tech_baseline(d)),
        ("融合 35/65+瓶颈(对照)", lambda d: select_fusion(d, "score_fusion_with_bn")),
        ("融合 40/60(对照)", lambda d: select_fusion(d, "score_fusion_40_60")),
    ]
    for pre in PREPOOL_NS:
        for fp in FILTER_PCTS:
            pct_label = int(fp * 100)
            short_variants.append(
                (
                    f"技术Top{pre}→剔v3底{pct_label}%→Top10",
                    lambda d, p=pre, f=fp: select_tech_topn_filtered(
                        d, prepool_n=p, filter_bottom_pct=f
                    ),
                )
            )
            short_variants.append(
                (
                    f"技术Top{pre}→剔v3底{pct_label}%→soft",
                    lambda d, p=pre, f=fp: select_tech_topn_filtered(
                        d, prepool_n=p, filter_bottom_pct=f, soft_tiebreak=True
                    ),
                )
            )

    short_rows: list[dict] = []
    for dt in eval_dates:
        day = panel[panel["trade_date"] == dt]
        for label, fn in short_variants:
            top = fn(day)
            if top is None or len(top) == 0:
                continue
            stats = portfolio_stats(top, short_fwd_cols)
            short_rows.append({"trade_date": dt, "variant": label, **stats})

    short_summary = [summarize_variant(short_rows, v[0], SHORT_FWD) for v in short_variants]
    short_df = pd.DataFrame(short_summary).dropna(subset=["win_3d"], how="all")

    base = short_df[short_df["variant"] == "score_v2 技术基线"].iloc[0]
    fusion_ref = short_df[short_df["variant"] == "融合 35/65+瓶颈(对照)"]
    fusion_ref_row = fusion_ref.iloc[0] if not fusion_ref.empty else None

    mid_rows: list[dict] = []
    ic_rows: list[dict] = []
    for mode in MID_REBALANCE:
        rb_dates = [d for d in rebalance_dates(list(eval_dates), mode) if d in set(eval_dates)]
        for dt in rb_dates:
            day = panel[panel["trade_date"] == dt]
            top = select_fund_v3_quintile(day)
            if top is None:
                continue
            stats = portfolio_stats(top, mid_fwd_cols)
            mid_rows.append(
                {
                    "trade_date": dt,
                    "variant": f"fund_v3 Top{int(MID_TOP_PCT * 100)}% ({mode})",
                    **stats,
                }
            )
            for n in MID_FWD:
                col = f"fwd_ret_{n}d"
                spread = quintile_spread(day, col)
                if spread is not None:
                    ic_rows.append(
                        {
                            "trade_date": dt,
                            "rebalance": mode,
                            "horizon": n,
                            "q5_q1_spread": spread,
                        }
                    )

    mid_summary = []
    for mode in MID_REBALANCE:
        label = f"fund_v3 Top{int(MID_TOP_PCT * 100)}% ({mode})"
        mid_summary.append(summarize_variant(mid_rows, label, MID_FWD))
    mid_df = pd.DataFrame(mid_summary)

    ic_df = pd.DataFrame(ic_rows)
    ic_table = pd.DataFrame()
    if not ic_df.empty:
        ic_table = (
            ic_df.groupby(["rebalance", "horizon"])["q5_q1_spread"]
            .agg(["mean", "std", "count"])
            .reset_index()
        )

    lines = [
        "# fund_v3 使用方式验证（过滤/约束 + 中期 horizon）",
        "",
        "## 设计原则",
        "",
        "- **短周期**：技术 `score_v2` 主导排序；`fund_v3` 仅作硬过滤或 soft 约束",
        "- **中周期**：`fund_v3` 单独选股，月度/季度重平衡，持有 20/60/120 交易日",
        "- **对照**：保留短线线性融合结果，用于对比「硬平均」vs「过滤」",
        "",
        f"- **评估窗口**：{len(eval_dates)} 个交易日（{eval_dates[0].date()} → {eval_dates[-1].date()}）",
        f"- **行情最新交易日**：{all_dates[-1].date()}",
        "",
        "## 一、短周期 Top10（技术主导 + v3 过滤）",
        "",
        "| 方案 | 评估日 | 3日胜率 | 5日胜率 | 10日胜率 | 均3日 | vs基线均3日 | 最差单票P05(3日) | 最差单票均值(3日) |",
        "|------|--------|---------|---------|----------|-------|-------------|------------------|-------------------|",
    ]

    for _, r in short_df.sort_values("win_3d", ascending=False).iterrows():
        lift = r["avg_3d"] - base["avg_3d"] if np.isfinite(r["avg_3d"]) else np.nan
        lines.append(
            f"| {r['variant']} | {int(r['days'])} | {fmt_pct(r['win_3d'])} | {fmt_pct(r['win_5d'])} | "
            f"{fmt_pct(r['win_10d'])} | {fmt_pct(r['avg_3d'])} | {fmt_pct(lift)} | "
            f"{fmt_pct(r.get('worst_p05_3d', np.nan))} | {fmt_pct(r.get('worst_min_3d', np.nan))} |"
        )

    best_filter = short_df[short_df["variant"].str.contains("技术Top", na=False)].sort_values(
        "win_3d", ascending=False
    )
    best_filter_row = best_filter.iloc[0] if not best_filter.empty else None

    lines.extend(["", "### 短周期解读", ""])
    lines.append(
        f"- 技术基线：3日胜率 {fmt_pct(base['win_3d'])}，均3日 {fmt_pct(base['avg_3d'])}，"
        f"最差单票均值 {fmt_pct(base.get('worst_min_3d', np.nan))}"
    )
    if fusion_ref_row is not None:
        lines.append(
            f"- 融合35/65对照：胜率 {fmt_pct(fusion_ref_row['win_3d'])}，均3日 {fmt_pct(fusion_ref_row['avg_3d'])}"
        )
    if best_filter_row is not None:
        lines.append(
            f"- 最佳过滤：**{best_filter_row['variant']}** — 胜率 {fmt_pct(best_filter_row['win_3d'])}，"
            f"均3日 {fmt_pct(best_filter_row['avg_3d'])}，最差单票 {fmt_pct(best_filter_row.get('worst_min_3d', np.nan))}"
        )

    lines.extend(
        [
            "",
            "## 二、中周期 fund_v3 分层（Top20% 等权）",
            "",
            "| 方案 | 重平衡次数 | 20日胜率 | 60日胜率 | 120日胜率 | 均20日 | 均60日 | 均120日 |",
            "|------|------------|----------|----------|-----------|--------|--------|---------|",
        ]
    )
    for _, r in mid_df.iterrows():
        lines.append(
            f"| {r['variant']} | {int(r['days'])} | {fmt_pct(r['win_20d'])} | {fmt_pct(r['win_60d'])} | "
            f"{fmt_pct(r['win_120d'])} | {fmt_pct(r['avg_20d'])} | {fmt_pct(r['avg_60d'])} | "
            f"{fmt_pct(r['avg_120d'])} |"
        )

    if not ic_table.empty:
        lines.extend(
            [
                "",
                "### v3 五分组 spread（Q5−Q1 前瞻收益）",
                "",
                "| 重平衡 | 持有(日) | 平均spread | 标准差 | 样本数 |",
                "|--------|----------|------------|--------|--------|",
            ]
        )
        for _, r in ic_table.iterrows():
            lines.append(
                f"| {r['rebalance']} | {int(r['horizon'])} | {fmt_pct(r['mean'])} | "
                f"{fmt_pct(r['std'])} | {int(r['count'])} |"
            )

    lines.extend(
        [
            "",
            "## 三、建议落地（短线）",
            "",
            "1. 按 `score_v2` 取 Top50/100 → 剔除 `fund_v3` 底部 10–15% → 按技术分取 Top10",
            "2. 不做 30/70、35/65 线性加权",
            "3. 极低 v3 可设半仓上限，而非在公式里稀释技术信号",
            "",
            "## 四、建议落地（中期核心仓）",
            "",
            "1. 月/季按 `fund_v3` Top20% 等权",
            "2. 持有 1–3 个月，与技术短线仓分层",
            "",
        ]
    )

    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告: {OUT_MD}")
    print("\n--- 短周期 Top5 by win_3d ---")
    print(
        short_df.sort_values("win_3d", ascending=False)[
            ["variant", "win_3d", "avg_3d", "worst_min_3d"]
        ]
        .head(5)
        .to_string(index=False)
    )
    if not mid_df.empty:
        print("\n--- 中周期 ---")
        print(mid_df[["variant", "win_60d", "avg_60d", "win_120d", "avg_120d"]].to_string(index=False))


if __name__ == "__main__":
    main()
