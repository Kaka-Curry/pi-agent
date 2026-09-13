# -*- coding: utf-8 -*-
"""V3 四子分诊断：相关性、解释力、分桶收益。"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring import PRIMARY_ELIGIBLE_COL, score_panel_by_date
from universe import CANDIDATE_TS_CODES

INPUT = ROOT / "data" / "input_data_with_factors.csv"
OUT_CSV = ROOT / "output" / "v3_component_analysis.csv"
OUT_MD = ROOT / "output" / "v3_component_analysis_report.md"

COMPONENTS = [
    ("score_v3_launch", "launch"),
    ("score_v3_reversal", "reversal"),
    ("score_v3_rhythm", "volume_rhythm"),
    ("score_v2_factor", "factor"),
]
HORIZONS = (5, 10, 20)
N_DAYS = 120
DECILES = 10


def _forward_returns(prices: pd.DataFrame) -> pd.DataFrame:
    out = prices.sort_values(["ts_code", "trade_date"]).copy()
    for h in HORIZONS:
        out[f"fwd_{h}d"] = out.groupby("ts_code")["close"].shift(-h) / out["close"] - 1.0
    return out


def _load_scored_panel() -> pd.DataFrame:
    df = pd.read_csv(INPUT)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    scored = score_panel_by_date(df)
    keep = [
        "trade_date", "ts_code", "close", PRIMARY_ELIGIBLE_COL,
        "score_v3", "ret_1d", "ret_5d", "ret_20d", "ret_60d",
    ]
    keep += [c for c, _ in COMPONENTS]
    keep = [c for c in keep if c in scored.columns]
    panel = scored[keep].merge(
        _forward_returns(df[["ts_code", "trade_date", "close"]]),
        on=["ts_code", "trade_date"], how="left",
    )
    dates = sorted(panel["trade_date"].unique())[-N_DAYS:]
    panel = panel[panel["trade_date"].isin(dates)]
    elig = panel[panel[PRIMARY_ELIGIBLE_COL].astype(bool)].copy()
    for col, _ in COMPONENTS:
        elig[col] = pd.to_numeric(elig[col], errors="coerce")
    elig["score_v3"] = pd.to_numeric(elig["score_v3"], errors="coerce")
    return elig.dropna(subset=["score_v3"])


def _corr_matrix(df: pd.DataFrame) -> pd.DataFrame:
    cols = [c for c, _ in COMPONENTS] + ["score_v3"]
    return df[cols].corr(method="pearson")


def _ols_importance(df: pd.DataFrame, target: str) -> pd.DataFrame:
    feat_cols = [c for c, _ in COMPONENTS]
    sub = df[feat_cols + [target]].dropna()
    if len(sub) < 50:
        return pd.DataFrame()
    y = sub[target].to_numpy(dtype=float)
    x_raw = sub[feat_cols].to_numpy(dtype=float)
    x_std = (x_raw - x_raw.mean(axis=0)) / (x_raw.std(axis=0) + 1e-12)
    x = np.column_stack([np.ones(len(sub)), x_std])
    beta, _, _, _ = np.linalg.lstsq(x, y, rcond=None)
    names = ["intercept"] + [label for _, label in COMPONENTS]
    coef = pd.Series(beta, index=names, name=target)
    imp = coef.drop("intercept").abs()
    imp = (imp / imp.sum()).rename("rel_importance")
    return pd.DataFrame({"coef_std": coef.drop("intercept"), "rel_importance": imp})


def _rank_ic(df: pd.DataFrame, col: str, target: str) -> float:
    sub = df[[col, target]].dropna()
    if len(sub) < 30:
        return float("nan")
    rx = sub[col].rank(method="average")
    ry = sub[target].rank(method="average")
    return float(rx.corr(ry))


def _decile_table(df: pd.DataFrame, score_col: str, target: str) -> pd.DataFrame:
    sub = df[[score_col, target]].dropna()
    if sub.empty:
        return pd.DataFrame()
    sub = sub.copy()
    sub["decile"] = pd.qcut(sub[score_col], DECILES, labels=False, duplicates="drop") + 1
    return sub.groupby("decile", observed=True)[target].agg(["mean", "count"])


def _price_action_proxy(df: pd.DataFrame) -> pd.Series:
    l = pd.to_numeric(df["score_v3_launch"], errors="coerce")
    r = pd.to_numeric(df["score_v3_reversal"], errors="coerce")
    return ((l + r) / 2.0).clip(0.0, 1.0)


def _recommendations(corr: pd.DataFrame) -> list[str]:
    pairs = [
        ("score_v3_launch", "score_v3_reversal"),
        ("score_v3_launch", "score_v3_rhythm"),
        ("score_v3_launch", "score_v2_factor"),
        ("score_v3_reversal", "score_v3_rhythm"),
        ("score_v3_reversal", "score_v2_factor"),
        ("score_v3_rhythm", "score_v2_factor"),
    ]
    notes: list[str] = []
    high = [f"{a} vs {b}: {corr.loc[a,b]:.3f}" for a, b in pairs if abs(corr.loc[a, b]) >= 0.7]
    if high:
        notes.append("⚠️ |r|≥0.7：" + "；".join(high) + " → launch+factor 双计时须降权或合并，不是「重叠有限」")
    mid = [f"{a} vs {b}: {corr.loc[a,b]:.3f}" for a, b in pairs if 0.5 <= abs(corr.loc[a, b]) < 0.7]
    if mid:
        notes.append("中等相关 0.5–0.7：" + "；".join(mid))
    if not notes:
        notes.append("子分 |r|<0.5（已查 launch vs factor），信息重叠有限")
    return notes


def main() -> None:
    print("loading panel ...")
    df = _load_scored_panel()
    print(f"rows={len(df)} dates={df['trade_date'].nunique()}")

    corr = _corr_matrix(df)
    df["price_action"] = _price_action_proxy(df)

    ic_rows = []
    for col, label in COMPONENTS + [("score_v3", "score_v3"), ("price_action", "price_action")]:
        for h in HORIZONS:
            t = f"fwd_{h}d"
            sub = df[[col, t]].dropna()
            ic_rows.append({
                "feature": label, "horizon": t,
                "rank_ic": _rank_ic(df, col, t),
                "pearson": sub[col].corr(sub[t]) if len(sub) >= 30 else np.nan,
            })
    ic_df = pd.DataFrame(ic_rows)

    ols_parts = []
    for h in HORIZONS:
        t = f"fwd_{h}d"
        part = _ols_importance(df, t)
        if not part.empty:
            part["horizon"] = t
            ols_parts.append(part.reset_index().rename(columns={"index": "component"}))
    ols_df = pd.concat(ols_parts, ignore_index=True) if ols_parts else pd.DataFrame()

    decile_parts = []
    for col, label in COMPONENTS + [("score_v3", "score_v3")]:
        for h in HORIZONS:
            t = f"fwd_{h}d"
            tab = _decile_table(df, col, t)
            if tab.empty:
                continue
            tab = tab.reset_index()
            tab["feature"] = label
            tab["horizon"] = t
            decile_parts.append(tab)
    decile_df = pd.concat(decile_parts, ignore_index=True) if decile_parts else pd.DataFrame()

    summary = df[["trade_date", "ts_code"] + [c for c, _ in COMPONENTS] + ["score_v3", "price_action"] + [f"fwd_{h}d" for h in HORIZONS]]
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    summary.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")

    recs = _recommendations(corr)
    lines = [
        "# V3 子分诊断报告", "",
        f"- 样本：{len(df)} 行，{df['trade_date'].nunique()} 交易日",
        "", "## 1. 相关矩阵", "", corr.round(3).to_markdown(), "",
        "## 2. 结论", "",
    ]
    lines += [f"- {r}" for r in recs]
    lines += ["", "## 3. Rank IC", "", ic_df.round(4).to_markdown(index=False)]
    if not ols_df.empty:
        lines += ["", "## 4. OLS 相对重要性", "", ols_df.round(4).to_markdown(index=False)]
    v3_5 = decile_df[(decile_df["feature"] == "score_v3") & (decile_df["horizon"] == "fwd_5d")] if not decile_df.empty else pd.DataFrame()
    if not v3_5.empty:
        lines += ["", "## 5. score_v3 分桶 (5d)", "", v3_5[["decile", "mean", "count"]].round(4).to_markdown(index=False)]
        spread = v3_5.sort_values("decile")["mean"].iloc[-1] - v3_5.sort_values("decile")["mean"].iloc[0]
        lines += ["", f"- Top−Bottom decile spread (5d): {spread:+.4f}"]
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"report: {OUT_MD}")


if __name__ == "__main__":
    main()
