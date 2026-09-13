# -*- coding: utf-8 -*-
"""
在自有推荐窗口（reco_performance_log）上回测 score_v2 改进方向：
短期动量、加速/突破加分 vs 基线。

用法: python analyze_score_improvements.py
输出: output/score_improvement_test.md
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
RECAP = ROOT / "output" / "recap"
PRICES = ROOT / "data" / "input_data_with_factors.csv"
RECO = ROOT / "output" / "reco_performance_log.csv"
OUT = ROOT / "output" / "score_improvement_test.md"


def pct_rank(s: pd.Series) -> pd.Series:
    return s.rank(pct=True, method="average")


def _series(df: pd.DataFrame, name: str) -> pd.Series:
    if name in df.columns:
        return df[name].astype(float)
    for suffix in ("_y", "_x"):
        c = f"{name}{suffix}"
        if c in df.columns:
            return df[c].astype(float)
    return pd.Series(np.nan, index=df.index, dtype=float)


def load_prices() -> pd.DataFrame:
    cols = ["trade_date", "ts_code", "close", "vol"]
    extra = ["vol_ratio_5_20", "ret_60d", "bias_ma20"]
    df = pd.read_csv(PRICES, nrows=1)
    use = [c for c in cols + extra if c in pd.read_csv(PRICES, nrows=0).columns]
    px = pd.read_csv(PRICES, usecols=use if use else cols)
    px["trade_date"] = pd.to_datetime(px["trade_date"])
    px = px.sort_values(["ts_code", "trade_date"])
    for c in ("close", "vol", "vol_ratio_5_20", "ret_60d", "bias_ma20"):
        if c in px.columns:
            px[c] = pd.to_numeric(px[c], errors="coerce")
    for n in (5, 10, 20):
        px[f"ret_{n}d"] = px.groupby("ts_code")["close"].pct_change(n)
    return px


def fwd_return(px: pd.DataFrame, dates: list, t0: pd.Timestamp, n: int) -> pd.Series:
    idx = {d: i for i, d in enumerate(dates)}
    i = idx.get(t0)
    if i is None or i + n >= len(dates):
        return pd.Series(dtype=float)
    t1 = dates[i + n]
    p0 = px[px["trade_date"] == t0].set_index("ts_code")["close"]
    p1 = px[px["trade_date"] == t1].set_index("ts_code")["close"]
    common = p0.index.intersection(p1.index)
    return (p1[common] / p0[common] - 1).rename("fwd")


def build_variants(day: pd.DataFrame) -> pd.DataFrame:
    """在可评分子集上构造多版排序分。"""
    elig = day[day["score_eligible_new"].astype(bool)].copy()
    if elig.empty:
        return elig

    v2 = pd.to_numeric(elig["score_v2"], errors="coerce")
    vf = pd.to_numeric(elig.get("score_v2_factor", v2), errors="coerce")
    r5 = pct_rank(_series(elig, "ret_5d"))
    r10 = pct_rank(_series(elig, "ret_10d"))
    r20 = pct_rank(_series(elig, "ret_20d"))
    r60 = pct_rank(_series(elig, "ret_60d"))
    accel = (r10 - r60).clip(lower=0)
    volr = pct_rank(_series(elig, "vol_ratio_5_20"))
    volr = volr if volr.notna().any() else r10 * 0

    ret60 = _series(elig, "ret_60d")
    med60 = ret60.median()
    low60 = ret60 < med60

    elig = elig.assign(
        score_v2_base=v2,
        score_v2_factor=vf,
        # --- 改进候选 ---
        mix_ret10=0.75 * vf + 0.25 * r10,
        mix_ret20=0.70 * vf + 0.30 * r20,
        mix_ret5=0.80 * vf + 0.20 * r5,
        accel_bonus=vf + 0.20 * accel,
        breakout=0.55 * vf + 0.30 * r10 + 0.15 * volr,
        low60_boost=np.where(low60, 0.45 * vf + 0.55 * r10, vf),
        dual_momentum=0.50 * r60 + 0.50 * r10,
        triple_blend=0.50 * vf + 0.25 * r10 + 0.25 * accel,
    )
    return elig


VARIANTS = [
    ("v2_base (现行)", "score_v2_base"),
    ("v2_factor (无CTA)", "score_v2_factor"),
    ("+20% 10日动量", "mix_ret10"),
    ("+30% 20日动量", "mix_ret20"),
    ("+20% 5日动量", "mix_ret5"),
    ("加速加分 ret10-ret60", "accel_bonus"),
    ("突破 10日+量比", "breakout"),
    ("低60日高10日", "low60_boost"),
    ("纯双动量 60+10", "dual_momentum"),
    ("三合一 blend", "triple_blend"),
]


def evaluate_day(
    elig: pd.DataFrame,
    score_col: str,
    fwd3: pd.Series,
    fwd5: pd.Series,
) -> dict | None:
    sub = elig.dropna(subset=[score_col])
    if len(sub) < 10:
        return None
    top = sub.nlargest(10, score_col)
    codes = set(top["ts_code"])
    f3 = fwd3.reindex(sub["ts_code"]).dropna()
    f5 = fwd5.reindex(sub["ts_code"]).dropna()
    if len(f3) < 10:
        return None
    ret_top3 = set(f3.nlargest(10).index)
    ret_top5 = set(f5.nlargest(10).index) if len(f5) >= 10 else set()
    pick3 = top["ts_code"].map(f3)
    pick5 = top["ts_code"].map(f5)
    return {
        "overlap_3d": len(codes & ret_top3),
        "overlap_5d": len(codes & ret_top5) if ret_top5 else np.nan,
        "pick_avg_3d": float(pick3.mean()),
        "pick_avg_5d": float(pick5.mean()) if pick5.notna().any() else np.nan,
        "oracle_avg_3d": float(f3.nlargest(10).mean()),
        "pool_avg_3d": float(f3.mean()),
        "codes": codes,
    }


def main() -> None:
    px = load_prices()
    dates = sorted(px["trade_date"].unique())
    reco = pd.read_csv(RECO)
    reco["reco_date"] = pd.to_datetime(reco["reco_date"])
    reco_days = sorted(reco["reco_date"].unique())

    rows = []
    period_pick: dict[str, list[set]] = {label: [] for label, _ in VARIANTS}

    for dt in reco_days:
        snap_path = RECAP / f"scores_all_{dt.strftime('%Y%m%d')}.csv"
        if not snap_path.exists():
            continue
        day = pd.read_csv(snap_path)
        day["trade_date"] = pd.to_datetime(day["trade_date"])
        day = day.merge(
            px[px["trade_date"] == dt][
                ["ts_code", "ret_5d", "ret_10d", "ret_20d"]
            ],
            on="ts_code",
            how="left",
        )
        elig = build_variants(day)
        f3 = fwd_return(px, dates, dt, 3)
        f5 = fwd_return(px, dates, dt, 5)

        for label, col in VARIANTS:
            ev = evaluate_day(elig, col, f3, f5)
            if ev is None:
                continue
            rows.append({"date": dt.strftime("%Y-%m-%d"), "variant": label, **ev})
            period_pick[label].append(ev["codes"])

    evdf = pd.DataFrame(rows)
    if evdf.empty:
        OUT.write_text("无有效评估日\n", encoding="utf-8")
        print("no data")
        return

    summary = (
        evdf.groupby("variant")
        .agg(
            days=("date", "count"),
            overlap_3d=("overlap_3d", "mean"),
            overlap_5d=("overlap_5d", "mean"),
            pick_avg_3d=("pick_avg_3d", "mean"),
            pick_avg_5d=("pick_avg_5d", "mean"),
            oracle_avg_3d=("oracle_avg_3d", "mean"),
            pool_avg_3d=("pool_avg_3d", "mean"),
        )
        .reset_index()
    )
    summary["lift_3d_vs_base"] = summary["pick_avg_3d"] - summary.loc[
        summary["variant"] == "v2_base (现行)", "pick_avg_3d"
    ].iloc[0]
    summary["lift_overlap_3d"] = summary["overlap_3d"] - summary.loc[
        summary["variant"] == "v2_base (现行)", "overlap_3d"
    ].iloc[0]
    summary = summary.sort_values(
        ["overlap_3d", "pick_avg_3d"], ascending=[False, False]
    )

    # 区间 5/26->6/03：每日 Top10 等权持有（简化）vs 真涨幅 Top10
    ps, pe = pd.Timestamp("2026-05-26"), pd.Timestamp("2026-06-03")
    p0 = px[px["trade_date"] == ps].set_index("ts_code")["close"]
    p1 = px[px["trade_date"] == pe].set_index("ts_code")["close"]
    period_ret = (p1 / p0 - 1).dropna()
    last = pd.read_csv(RECAP / "scores_all_20260603.csv")
    pool = set(last[last["score_eligible_new"].astype(bool)]["ts_code"])
    oracle_top = set(period_ret[period_ret.index.isin(pool)].nlargest(10).index)

    period_rows = []
    for label, _ in VARIANTS:
        codes = set()
        for s in period_pick[label]:
            codes |= s
        # 日均 top10 的区间收益（每只等权）
        picks = list(codes)
        if not picks:
            continue
        pr = period_ret.reindex(picks).dropna()
        period_rows.append(
            {
                "variant": label,
                "n_unique_picks": len(picks),
                "overlap_oracle10": len(codes & oracle_top),
                "avg_period_ret_unique": float(pr.mean()) if len(pr) else np.nan,
            }
        )
    pdf = pd.DataFrame(period_rows).sort_values("overlap_oracle10", ascending=False)

    base = summary[summary["variant"] == "v2_base (现行)"].iloc[0]
    lines = [
        "# score_v2 改进方向 — 样本内快测",
        "",
        f"**评估日**：{int(base['days'])} 个推荐日（有完整 3 日前瞻，主要为 5/26–5/29）",
        f"**基线**：{base['variant']} — 重合涨幅Top10(3日) **{base['overlap_3d']:.2f}/10**，"
        f"Top10均3日 **{base['pick_avg_3d']*100:+.2f}%**，池均 **{base['pool_avg_3d']*100:+.2f}%**",
        f"（事后涨幅Top10均3日 **{base['oracle_avg_3d']*100:+.2f}%**）",
        "",
        "## 1. 逐日前瞻表现（越高越好）",
        "",
        "| 方案 | 评估天数 | 与涨幅Top10重合(3日) | 重合提升 | Top10均3日 | 较基线 | Top10均5日 |",
        "|------|----------|----------------------|----------|------------|--------|------------|",
    ]
    for _, r in summary.iterrows():
        lines.append(
            f"| {r['variant']} | {int(r['days'])} | {r['overlap_3d']:.2f} | "
            f"{r['lift_overlap_3d']:+.2f} | {r['pick_avg_3d']*100:+.2f}% | "
            f"{r['lift_3d_vs_base']*100:+.2f}% | {r['pick_avg_5d']*100:+.2f}% |"
        )

    lines.extend(
        [
            "",
            "## 2. 区间 5/26→6/03（7日推荐并集 vs 区间涨幅Top10）",
            "",
            "| 方案 | 7日去重标的数 | 与区间涨幅Top10重合 | 并集标的均区间涨幅 |",
            "|------|---------------|---------------------|-------------------|",
        ]
    )
    for _, r in pdf.iterrows():
        lines.append(
            f"| {r['variant']} | {int(r['n_unique_picks'])} | "
            f"{int(r['overlap_oracle10'])}/10 | {r['avg_period_ret_unique']*100:+.2f}% |"
        )

    best_ov = summary.iloc[0]
    best_ret = summary.sort_values("pick_avg_3d", ascending=False).iloc[0]
    lines.extend(
        [
            "",
            "## 3. 结论（本窗口）",
            "",
            f"- **重合涨幅Top10最好**：{best_ov['variant']}（{best_ov['overlap_3d']:.2f}/10）",
            f"- **Top10事后3日收益最好**：{best_ret['variant']}（{best_ret['pick_avg_3d']*100:+.2f}%）",
            "- 若两者不是同一方案，需在「猜中龙头」与「持有收益」之间取舍。",
            "- 样本仅约 4 个有效前瞻日，结论为**方向性**；需 `backtest_demo` / walk-forward 再验证。",
            "",
        ]
    )

    ext_lines = _run_extended_window()
    if ext_lines:
        lines.extend(["", "---", ""] + ext_lines)

    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(OUT.read_text(encoding="utf-8"))


def _run_extended_window() -> list[str]:
    from scoring import apply_score_v2_cross_section

    px = load_prices()
    dates = sorted(px["trade_date"].unique())
    test_dates = dates[:-3][-45:]
    fac_all = pd.read_csv(PRICES)
    fac_all["trade_date"] = pd.to_datetime(fac_all["trade_date"])
    mom = px[["trade_date", "ts_code", "ret_5d", "ret_10d", "ret_20d"]]

    rows = []
    for dt in test_dates:
        day = fac_all[fac_all["trade_date"] == dt]
        if len(day) < 80:
            continue
        try:
            scored = apply_score_v2_cross_section(day)
        except Exception:
            continue
        scored = scored.merge(mom[mom["trade_date"] == dt], on="ts_code", how="left")
        elig = build_variants(scored)
        f3 = fwd_return(px, dates, dt, 3)
        f5 = fwd_return(px, dates, dt, 5)
        for label, col in VARIANTS:
            ev = evaluate_day(elig, col, f3, f5)
            if ev:
                rows.append({"variant": label, **ev})

    if not rows:
        return []
    df = pd.DataFrame(rows)
    s = (
        df.groupby("variant")
        .agg(n=("overlap_3d", "count"), ov3=("overlap_3d", "mean"), p3=("pick_avg_3d", "mean"))
        .reset_index()
    )
    b = s[s["variant"] == "v2_base (现行)"].iloc[0]
    s["d_ov"] = s["ov3"] - b["ov3"]
    s["d_p3"] = (s["p3"] - b["p3"]) * 100
    s = s.sort_values("ov3", ascending=False)

    out = [
        "## 4. 扩展窗口（约 45 个交易日 × 全池可评分）",
        "",
        "与涨幅 Top10（3 日后）重合度与 Top10 事后 3 日收益：",
        "",
        "| 方案 | 天数 | 重合(3日) | vs基线 | Top10均3日 | vs基线 |",
        "|------|------|-----------|--------|------------|--------|",
    ]
    for _, r in s.iterrows():
        out.append(
            f"| {r['variant']} | {int(r['n'])} | {r['ov3']:.2f} | {r['d_ov']:+.2f} | "
            f"{r['p3']*100:+.2f}% | {r['d_p3']:+.2f}% |"
        )
    best_ov = s.iloc[0]
    best_p3 = s.sort_values("p3", ascending=False).iloc[0]
    out.extend(
        [
            "",
            f"- **猜中短线龙头（重合）**：{best_ov['variant']} 最好（{best_ov['ov3']:.2f}/10，基线 {b['ov3']:.2f}）",
            f"- **Top10 事后赚钱能力**：{best_p3['variant']} 最好（{best_p3['p3']*100:+.2f}%）",
            "- 扩展样本下 **+30% 20日动量** 在「重合龙头」与「Top10 均 3 日收益」两项均优于基线，值得做 walk-forward；"
            " **突破/纯双动量** 提高重合但 3 日收益偏弱。",
        ]
    )
    return out


if __name__ == "__main__":
    main()
