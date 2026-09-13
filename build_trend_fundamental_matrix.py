# -*- coding: utf-8 -*-
"""
趋势 + 财务交叉视图：合并 v2 信号与财务体检，按象限打标签。

依赖输入（需先跑 signal_demo / daily_recap 与 fetch_pool_fundamentals）：
  - output/signal_demo_all.csv
  - output/pool_fundamentals_latest.csv

运行：
  cd adaptive_factor_search
  python build_trend_fundamental_matrix.py

输出：
  - output/trend_fund_matrix.csv
  - output/trend_fund_matrix_report.md
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from scoring_config import PRIMARY_SCORE_COL

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
SIGNAL_CSV = OUTPUT_DIR / "signal_demo_all.csv"
FUND_CSV = OUTPUT_DIR / "pool_fundamentals_latest.csv"
OUT_CSV = OUTPUT_DIR / "trend_fund_matrix.csv"
OUT_MD = OUTPUT_DIR / "trend_fund_matrix_report.md"

# --- 趋势强度（score_v2，0~1）---
SCORE_V2_HIGH = 0.70
SCORE_V2_MID = 0.50

# --- 业绩支撑（fundamental_score，0~100）---
FUND_STRONG = 80
FUND_MID = 50

QUADRANT_LABELS = {
    "A_core_trend_fund": "高趋势 + 高业绩 → 核心/主仓候选",
    "B_trend_strong_fund_mid": "高趋势 + 中等业绩 → 主仓/交易仓中间区",
    "C_trend_strong_fund_weak": "高趋势 + 弱业绩 → 警戒，宜短线/卫星仓",
    "D_trend_mid_fund_strong": "中趋势 + 高业绩 → 长线观察，等趋势",
    "E_trend_low_fund_strong": "低趋势 + 高业绩 → 长线雷达，不急于出手",
    "F_trend_low_fund_weak": "低趋势 + 弱业绩 → 当前周期基本不碰",
    "G_other": "其他组合（中趋势×中等/弱业绩、低趋势×中等业绩）",
}


def trend_side(score_v2: float) -> str:
    if pd.isna(score_v2):
        return "unknown"
    if score_v2 >= SCORE_V2_HIGH:
        return "high_trend"
    if score_v2 >= SCORE_V2_MID:
        return "mid_trend"
    return "low_trend"


def fund_side(fundamental_score: float) -> str:
    if pd.isna(fundamental_score):
        return "unknown"
    if fundamental_score >= FUND_STRONG:
        return "strong_fund"
    if fundamental_score >= FUND_MID:
        return "mid_fund"
    return "weak_fund"


def assign_quadrant(score_v2: float, fundamental_score: float) -> str:
    """根据 score_v2 与 fundamental_score 返回象限标签 A~F（未覆盖组合为 G_other）。"""
    t = trend_side(score_v2)
    f = fund_side(fundamental_score)
    if t == "high_trend" and f == "strong_fund":
        return "A_core_trend_fund"
    if t == "high_trend" and f == "mid_fund":
        return "B_trend_strong_fund_mid"
    if t == "high_trend" and f == "weak_fund":
        return "C_trend_strong_fund_weak"
    if t == "mid_trend" and f == "strong_fund":
        return "D_trend_mid_fund_strong"
    if t == "low_trend" and f == "strong_fund":
        return "E_trend_low_fund_strong"
    if t == "low_trend" and f == "weak_fund":
        return "F_trend_low_fund_weak"
    return "G_other"


def load_inputs():
    if not SIGNAL_CSV.exists():
        raise FileNotFoundError(f"缺少 {SIGNAL_CSV}，请先运行 signal_demo / daily_recap")
    if not FUND_CSV.exists():
        raise FileNotFoundError(f"缺少 {FUND_CSV}，请先运行 fetch_pool_fundamentals.py")

    sig = pd.read_csv(SIGNAL_CSV)
    fund = pd.read_csv(FUND_CSV, encoding="utf-8-sig")
    fund.columns = [c.lstrip("\ufeff") for c in fund.columns]

    sig_codes = set(sig["ts_code"].astype(str))
    fund_codes = set(fund["ts_code"].astype(str))
    only_sig = sig_codes - fund_codes
    only_fund = fund_codes - sig_codes
    if only_sig:
        print(f"warning: 仅在 signal 中、财务缺失（合并忽略）: {sorted(only_sig)}")
    if only_fund:
        print(f"warning: 仅在财务中、signal 缺失（合并忽略）: {sorted(only_fund)}")

    return sig, fund


def _trend_score_series(sig: pd.DataFrame) -> pd.Series:
    """趋势轴：优先 score_v3（生产主分），回退 score_v2。"""
    v3 = pd.to_numeric(sig.get(PRIMARY_SCORE_COL), errors="coerce")
    v2 = pd.to_numeric(sig.get("score_v2"), errors="coerce")
    if v3 is not None and not v3.isna().all():
        return v3.fillna(v2)
    return v2


def build_matrix(sig: pd.DataFrame, fund: pd.DataFrame) -> pd.DataFrame:
    sig = sig.copy()
    sig["_trend_score"] = _trend_score_series(sig)
    sig_cols = [
        "ts_code",
        "name",
        "_trend_score",
        "score_v2",
        "score_trend_60",
        "score_pullback_20",
        "vol_factor",
        "elastic_score",
        "ret_60d",
        "rank_today_v2",
        "trade_date",
    ]
    sig_cols = [c for c in sig_cols if c in sig.columns]
    fund_cols = [
        "ts_code",
        "fundamental_score",
        "revenue_yoy",
        "netprofit_yoy",
        "roe",
        "grossprofit_margin",
        "ocf_to_profit",
        "debt_to_assets",
        "latest_report_period",
    ]
    fund_cols = [c for c in fund_cols if c in fund.columns]

    merged = sig[sig_cols].merge(fund[fund_cols], on="ts_code", how="inner")
    merged = merged.rename(columns={"_trend_score": "trend_score"})
    merged["trend_side"] = merged["trend_score"].map(trend_side)
    merged["fund_side"] = merged["fundamental_score"].map(fund_side)
    merged["quadrant_label"] = merged.apply(
        lambda r: assign_quadrant(r["trend_score"], r["fundamental_score"]),
        axis=1,
    )
    merged = merged.sort_values(["quadrant_label", "trend_score"], ascending=[True, False])
    return merged


def _fmt_row(r) -> str:
    name = r.get("name", "")
    return (
        f"- **{r['ts_code']} {name}** | score_v2 **{r['score_v2']:.3f}** "
        f"| fundamental **{r['fundamental_score']:.1f}**"
    )


def build_markdown(df: pd.DataFrame) -> str:
    n = len(df)
    trade_date = df["trade_date"].iloc[0] if "trade_date" in df.columns and n else ""
    if trade_date and str(trade_date) != "nan":
        date_str = str(trade_date)[:10]
    else:
        date_str = pd.Timestamp.now().strftime("%Y-%m-%d")

    counts = df["quadrant_label"].value_counts()
    n_a = int(counts.get("A_core_trend_fund", 0))
    n_c = int(counts.get("C_trend_strong_fund_weak", 0))
    pct_a = 100.0 * n_a / n if n else 0
    pct_c = 100.0 * n_c / n if n else 0

    lines = [
        f"# 趋势 + 财务 象限视图（{date_str}）",
        "",
        "> 趋势：score_v2 | 业绩：fundamental_score（收紧版规则）",
        "",
        "## 总览",
        "",
        f"- 合并后共 **{n}** 只股票（inner join）。",
        f"- **A_core_trend_fund**（高趋势+高业绩）：**{n_a}** 只（{pct_a:.1f}%）→ 真龙/核心候选。",
        f"- **C_trend_strong_fund_weak**（高趋势+弱业绩）：**{n_c}** 只（{pct_c:.1f}%）→ 概念强于业绩的警戒区。",
        "",
        "### 各象限数量",
        "",
        "| 象限 | 数量 | 说明 |",
        "| --- | ---: | --- |",
    ]
    for key, desc in QUADRANT_LABELS.items():
        cnt = int(counts.get(key, 0))
        lines.append(f"| {key} | {cnt} | {desc} |")

    lines.extend(["", "## A 象限：高趋势 + 高业绩（核心候选）", ""])
    a_df = df[df["quadrant_label"] == "A_core_trend_fund"].head(15)
    if a_df.empty:
        lines.append("- （暂无）")
    else:
        for _, r in a_df.iterrows():
            lines.append(_fmt_row(r))

    lines.extend(["", "## C 象限：高趋势 + 低业绩（警戒仓）", ""])
    c_df = df[df["quadrant_label"] == "C_trend_strong_fund_weak"]
    if c_df.empty:
        lines.append("- （暂无）")
    else:
        for _, r in c_df.iterrows():
            lines.append(_fmt_row(r))

    lines.extend(["", "## D/E 象限：中/低趋势 + 高业绩（长线观察）", ""])
    de_df = df[df["quadrant_label"].isin(["D_trend_mid_fund_strong", "E_trend_low_fund_strong"])]
    de_df = de_df.sort_values("fundamental_score", ascending=False).head(10)
    if de_df.empty:
        lines.append("- （暂无）")
    else:
        for _, r in de_df.iterrows():
            lines.append(_fmt_row(r) + f" | `{r['quadrant_label']}`")

    lines.extend(["", "## B 象限：高趋势 + 中等业绩（中间区）", ""])
    b_df = df[df["quadrant_label"] == "B_trend_strong_fund_mid"].head(10)
    if b_df.empty:
        lines.append("- （暂无）")
    else:
        for _, r in b_df.iterrows():
            lines.append(_fmt_row(r))

    return "\n".join(lines) + "\n"


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    sig, fund = load_inputs()
    df = build_matrix(sig, fund)
    df.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    OUT_MD.write_text(build_markdown(df), encoding="utf-8")

    print(f"CSV: {OUT_CSV}")
    print(f"Markdown: {OUT_MD}")
    print(f"合并 {len(df)} 行")
    for label in QUADRANT_LABELS:
        cnt = int((df["quadrant_label"] == label).sum())
        if cnt:
            print(f"  {label}: {cnt}")


if __name__ == "__main__":
    main()
