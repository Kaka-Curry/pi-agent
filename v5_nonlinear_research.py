#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PMT v5 nonlinear candidate research.

Goal: test whether a nonlinear, regime-conditioned cross-sectional model beats
the current v4 dynamic linear blend under the same purged walk-forward, cost
and top-N rules.

Research only. Does not touch production scores.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

import v4_frozen_validation as frozen
import v4_walk_forward as wf

ROOT = Path(__file__).resolve().parent
POOL_PANEL = ROOT / "output" / "cache" / "backtest_v3_scored_panel.parquet"
FACTOR_PANEL = ROOT / "output" / "v4_research" / "v4_factor_panel_pmt.parquet"
OUTDIR = ROOT / "output" / "v5_research"
SEEDS = (7, 17, 27)
HORIZON = 10
TOP_N = 10
REBALANCE = 10
COST_BPS = 20.0

BASE_FACTORS = [
    "ma20_slope_5", "ma60_slope_20", "ao_5_34", "bias_ma60", "rev_60d",
    "bp", "ep", "grossprofit_margin_delta", "roe",
    "log_amount_20d", "vol_20d", "skew_60d", "sector_rel_ret_20d",
]
REGIME_COLS = ["disp_pct", "breadth_pct", "mkt_trend_pct", "mkt_vol_pct"]
COMPONENT_FEATURES = ["score_v2", "score_v3", "score_v4_ma20", "score_v4_ao"] + REGIME_COLS
INTERACTIONS = [
    ("ma20_slope_5", "disp_pct"),
    ("ao_5_34", "disp_pct"),
    ("bp", "breadth_pct"),
    ("rev_60d", "mkt_trend_pct"),
]


def _rank_pct(group: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    out = pd.DataFrame(index=group.index)
    for col in columns:
        out[col] = pd.to_numeric(group[col], errors="coerce").rank(pct=True)
    return out


def build_panel(
    pool_panel: Path = POOL_PANEL,
    factor_panel: Path = FACTOR_PANEL,
) -> pd.DataFrame:
    wf.HORIZON = HORIZON
    panel = wf.load_pool(pool_panel, factor_panel)
    panel["trade_date"] = pd.to_datetime(panel["trade_date"])
    panel["score_eligible_new"] = panel["score_eligible_new"].astype(bool)

    # Cross-sectional regime variables, known at t.
    daily = panel.groupby("trade_date", sort=True)
    trend_col = "ret_20d" if "ret_20d" in panel.columns else "rev_20d"
    regime = pd.DataFrame({
        "dispersion": daily["rev_20d"].std(),
        "breadth": daily["bias_ma20"].apply(lambda s: float((pd.to_numeric(s, errors="coerce") > 0).mean())),
        "mkt_trend": daily[trend_col].mean(),
        "mkt_vol": daily["vol_20d"].mean(),
    }).sort_index()
    for src, dst in (("dispersion", "disp_pct"), ("breadth", "breadth_pct"),
                     ("mkt_trend", "mkt_trend_pct"), ("mkt_vol", "mkt_vol_pct")):
        regime[dst] = regime[src].rolling(250, min_periods=60).apply(
            lambda x: float(pd.Series(x).rank(pct=True).iloc[-1]), raw=False
        )
    panel = panel.merge(regime[REGIME_COLS], left_on="trade_date", right_index=True, how="left")

    # Cross-sectional rank features + regime interactions.
    ranked_parts: list[pd.DataFrame] = []
    for _, group in panel.groupby("trade_date", sort=False):
        ranks = _rank_pct(group, BASE_FACTORS + REGIME_COLS)
        for left, right in INTERACTIONS:
            ranks[f"{left}_x_{right}"] = ranks[left] * ranks[right]
        ranked_parts.append(ranks)
    ranked = pd.concat(ranked_parts).sort_index()
    feature_cols = BASE_FACTORS + REGIME_COLS + [f"{l}_x_{r}" for l, r in INTERACTIONS]
    for col in feature_cols:
        panel[f"f_{col}"] = ranked[col]

    # Forward 10d cross-sectional rank target.
    target = panel.groupby("trade_date", sort=False)["fwd_ret_10d"].rank(pct=True)
    panel["target_rank_10d"] = target
    return panel, feature_cols


def _fit_predict(train: pd.DataFrame, test: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    train = train.dropna(subset=["target_rank_10d"]).copy()
    test = test.copy()
    x_train = train[[f"f_{c}" for c in features]].to_numpy(dtype=float)
    y_train = train["target_rank_10d"].to_numpy(dtype=float)
    x_test = test[[f"f_{c}" for c in features]].to_numpy(dtype=float)
    # Rank features are neutral at 0.5; Ridge cannot consume NaN.
    x_train_ridge = np.nan_to_num(x_train, nan=0.5)
    x_test_ridge = np.nan_to_num(x_test, nan=0.5)

    preds = np.zeros(len(test), dtype=float)
    for seed in SEEDS:
        model = HistGradientBoostingRegressor(
            max_iter=250,
            learning_rate=0.03,
            max_depth=3,
            min_samples_leaf=80,
            l2_regularization=1.0,
            random_state=seed,
            early_stopping=False,
        )
        model.fit(x_train, y_train)
        preds += model.predict(x_test)
    test["score_v5_gbm"] = preds / len(SEEDS)

    # Blend experts: nonlinear v5 and the robust v4 fixed baseline.
    test["rank_v5_gbm"] = test.groupby("trade_date", sort=False)["score_v5_gbm"].rank(pct=True)
    test["rank_v4_fixed"] = test.groupby("trade_date", sort=False)["score_v4_fixed"].rank(pct=True)
    for weight in (0.1, 0.2, 0.3, 0.5, 0.7):
        tag = int(round(weight * 100))
        test[f"score_v5_blend_{tag}"] = (
            weight * test["rank_v5_gbm"] + (1.0 - weight) * test["rank_v4_fixed"]
        )
    med_disp = float(train["disp_pct"].median())
    hard = (test["disp_pct"] > med_disp).astype(float)
    test["score_v5_regime"] = (
        hard * test["rank_v5_gbm"] + (1.0 - hard) * test["rank_v4_fixed"]
    )
    smooth = ((test["disp_pct"] - 0.40) / 0.20).clip(0.0, 1.0).fillna(0.0)
    test["score_v5_regime_smooth"] = (
        smooth * test["rank_v5_gbm"] + (1.0 - smooth) * test["rank_v4_fixed"]
    )
    for q in (0.6, 0.7):
        threshold = float(train["disp_pct"].quantile(q))
        gate = (test["disp_pct"] > threshold).astype(float)
        test[f"score_v5_regime_{int(q*100)}"] = (
            gate * test["rank_v5_gbm"] + (1.0 - gate) * test["rank_v4_fixed"]
        )
    capped = 0.30 * smooth
    test["score_v5_regime_soft_30"] = (
        capped * test["rank_v5_gbm"] + (1.0 - capped) * test["rank_v4_fixed"]
    )

    # Interpretable regime-switching Ridge: separate slopes below/above median dispersion.
    med = float(train["disp_pct"].median())
    for label, mask_train, mask_test in (
        ("low", train["disp_pct"] <= med, test["disp_pct"] <= med),
        ("high", train["disp_pct"] > med, test["disp_pct"] > med),
    ):
        if mask_train.sum() < 500 or mask_test.sum() == 0:
            test.loc[mask_test, "score_v5_ridge"] = np.nan
            continue
        ridge = Ridge(alpha=10.0)
        train_mask = mask_train.to_numpy()
        test_mask = mask_test.to_numpy()
        ridge.fit(
            x_train_ridge[train_mask],
            train.loc[mask_train, "target_rank_10d"].to_numpy(dtype=float),
        )
        test.loc[mask_test, "score_v5_ridge"] = ridge.predict(x_test_ridge[test_mask])
    return test


def add_component_ranks(panel: pd.DataFrame) -> pd.DataFrame:
    out = panel.copy()
    for col in COMPONENT_FEATURES:
        out[f"c_{col}"] = out.groupby("trade_date", sort=False)[col].rank(pct=True)
    return out


def _fit_component_predict(train: pd.DataFrame, test: pd.DataFrame) -> pd.DataFrame:
    """Nonlinear model on the four v4 components + regime (integration-friendly)."""
    cols = [f"c_{c}" for c in COMPONENT_FEATURES]
    x_train = np.nan_to_num(train[cols].to_numpy(dtype=float), nan=0.5)
    y_train = train["target_rank_10d"].to_numpy(dtype=float)
    x_test = np.nan_to_num(test[cols].to_numpy(dtype=float), nan=0.5)
    valid = np.isfinite(y_train)
    preds = np.zeros(len(test), dtype=float)
    for seed in SEEDS:
        model = HistGradientBoostingRegressor(
            max_iter=200, learning_rate=0.03, max_depth=2,
            min_samples_leaf=120, l2_regularization=1.0,
            random_state=seed, early_stopping=False,
        )
        model.fit(x_train[valid], y_train[valid])
        preds += model.predict(x_test)
    test["score_v5c_gbm"] = preds / len(SEEDS)
    test["rank_v5c_gbm"] = test.groupby("trade_date", sort=False)["score_v5c_gbm"].rank(pct=True)
    threshold = float(train["disp_pct"].quantile(0.70))
    gate = (test["disp_pct"] > threshold).astype(float)
    test["score_v5c_regime_70"] = (
        gate * test["rank_v5c_gbm"] + (1.0 - gate) * test["rank_v4_fixed"]
    )
    test["score_v5c_blend_30"] = (
        0.30 * test["rank_v5c_gbm"] + 0.70 * test["rank_v4_fixed"]
    )
    return test


def add_v4_fixed(panel: pd.DataFrame) -> pd.DataFrame:
    out = frozen._add_frozen_score(
        panel, frozen.CANDIDATES["v4_ma20_quality_value_amount"],
        core_weight=0.50, out_col="score_v4_ma20",
    )
    out = frozen._add_frozen_score(
        out, frozen.CANDIDATES["v4_ao_quality_value_amount"],
        core_weight=0.50, out_col="score_v4_ao",
    )
    for col in ("score_v2", "score_v3", "score_v4_ma20", "score_v4_ao"):
        out[f"rank_{col}"] = out.groupby("trade_date", sort=False)[col].rank(pct=True)
    out["score_v4_fixed"] = (
        0.0648 * out["rank_score_v2"]
        + 0.0678 * out["rank_score_v3"]
        + 0.4323 * out["rank_score_v4_ma20"]
        + 0.4351 * out["rank_score_v4_ao"]
    )
    return out


def main() -> int:
    OUTDIR.mkdir(parents=True, exist_ok=True)
    panel, features = build_panel()
    panel = add_v4_fixed(panel)
    panel = add_component_ranks(panel)

    rows: list[dict] = []
    for fold in wf.FOLDS:
        test_start = pd.Timestamp(fold.test_start)
        test_end = pd.Timestamp(fold.test_end)
        purge_end = wf.purge_cutoff(test_start)
        train = panel[
            panel["trade_date"].between(pd.Timestamp(fold.train_start), purge_end)
        ].copy()
        test = panel[panel["trade_date"].between(test_start, test_end)].copy()
        scored = _fit_predict(train, test, features)
        scored = _fit_component_predict(train, scored)
        for candidate, col in (
            ("v5_gbm", "score_v5_gbm"),
            ("v5_ridge_regime", "score_v5_ridge"),
            ("v5_blend_10", "score_v5_blend_10"),
            ("v5_blend_20", "score_v5_blend_20"),
            ("v5_blend_30", "score_v5_blend_30"),
            ("v5_blend_50", "score_v5_blend_50"),
            ("v5_blend_70", "score_v5_blend_70"),
            ("v5_regime", "score_v5_regime"),
            ("v5_regime_60", "score_v5_regime_60"),
            ("v5_regime_70", "score_v5_regime_70"),
            ("v5_regime_smooth", "score_v5_regime_smooth"),
            ("v5_regime_soft_30", "score_v5_regime_soft_30"),
            ("v5_components", "score_v5c_gbm"),
            ("v5_components_regime_70", "score_v5c_regime_70"),
            ("v5_components_blend_30", "score_v5c_blend_30"),
            ("v4_fixed", "score_v4_fixed"),
            ("v3_7", "score_v3"),
            ("v2", "score_v2"),
        ):
            if col not in scored.columns:
                continue
            subset = scored.dropna(subset=[col]).copy()
            if subset.empty:
                continue
            rows.append({
                "fold": fold.name,
                "candidate": candidate,
                **_metrics(subset, col),
            })
            print(fold.name, candidate, rows[-1]["ic_mean"], rows[-1]["net_excess_return"])

    result = pd.DataFrame(rows)
    summary = _summarize(result)
    result.to_csv(OUTDIR / "v5_walk_forward.csv", index=False, encoding="utf-8-sig")
    summary.to_csv(OUTDIR / "v5_summary.csv", index=False, encoding="utf-8-sig")

    v5_summary = summary[summary["candidate"].str.startswith("v5_")].copy()
    best = v5_summary.sort_values(["net_excess_mean", "net_excess_min"], ascending=False).iloc[0]
    baseline = summary[summary["candidate"] == "v4_fixed"].iloc[0]
    passed = (
        bool(best["all_folds_positive"])
        and float(best["net_excess_mean"]) > 0
        and float(best["net_excess_min"]) > 0
        and float(best["net_excess_mean"]) > float(baseline["net_excess_mean"])
        and float(best["turnover_mean"]) < 0.90
    )
    payload = {
        "status": "PAPER_CANDIDATE" if passed else "REJECTED",
        "best_candidate": str(best["candidate"]),
        "all_folds_positive": bool(best["all_folds_positive"]),
        "features": features,
        "folds": [f.name for f in wf.FOLDS],
        "horizon": HORIZON,
        "top_n": TOP_N,
        "rebalance": REBALANCE,
        "cost_bps": COST_BPS,
        "metrics": {k: (None if pd.isna(v) else float(v)) for k, v in best.items() if k != "candidate"},
        "baseline_v4_fixed": {
            "ic_mean": float(baseline["ic_mean"]),
            "net_excess_mean": float(baseline["net_excess_mean"]),
            "net_excess_min": float(baseline["net_excess_min"]),
            "net_sharpe_mean": float(baseline["net_sharpe_mean"]),
            "turnover_mean": float(baseline["turnover_mean"]),
            "all_folds_positive": bool(baseline["all_folds_positive"]),
        },
        "notes": [
            "research only; no production score changed",
            "GNN is not included because incremental audit is insufficient_sample",
            "the regime threshold grid was explored after the first pass; require a fresh paper window before production",
        ],
    }
    (OUTDIR / "v5_candidate.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# PMT v5 nonlinear candidate",
        "",
        f"- status: **{payload['status']}**",
        f"- best: `{payload['best_candidate']}`",
        f"- horizon: {HORIZON}d · Top{TOP_N} · rebalance {REBALANCE}d · cost {COST_BPS:.0f}bp",
        "",
        "## Summary",
        "",
        summary.to_markdown(index=False),
        "",
        "## Fold detail",
        "",
        result.to_markdown(index=False),
        "",
        "## Gate",
        "",
        f"- all folds positive: `{payload['all_folds_positive']}`",
        f"- net excess mean: `{best['net_excess_mean']:.2%}`",
        f"- net excess min: `{best['net_excess_min']:.2%}`",
        f"- IC mean: `{best['ic_mean']:.4f}`",
        "",
        "GNN is not a feature here: `research/realtime_nn/experiments/incremental_audit_20261107.md`",
        "reports `insufficient_sample` (GNN-RT 2–3 common days; need ≥20).",
    ]
    (OUTDIR / "v5_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("SUMMARY")
    print(summary.to_string(index=False))
    print("candidate", payload["status"], payload["best_candidate"])
    return 0


def _metrics(panel: pd.DataFrame, score_col: str) -> dict:
    wf.COST_ONE_WAY_BPS = COST_BPS
    ic = wf.score_ic(panel, score_col)
    result = wf.backtest(panel, score_col, TOP_N, REBALANCE)
    return {"top_n": TOP_N, "rebalance": REBALANCE, "cost_bps": COST_BPS, **ic, **result}


def _summarize(result: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for candidate, group in result.groupby("candidate"):
        rows.append({
            "candidate": candidate,
            "folds": int(group["fold"].nunique()),
            "ic_mean": float(group["ic_mean"].mean()),
            "ic_min": float(group["ic_mean"].min()),
            "net_excess_mean": float(group["net_excess_return"].mean()),
            "net_excess_min": float(group["net_excess_return"].min()),
            "net_sharpe_mean": float(group["net_sharpe"].mean()),
            "net_sharpe_min": float(group["net_sharpe"].min()),
            "turnover_mean": float(group["avg_turnover"].mean()),
            "mdd_max": float(group["net_max_drawdown"].max()),
            "all_folds_positive": bool(group["net_excess_return"].gt(0.0).all()),
        })
    return pd.DataFrame(rows).sort_values(["net_excess_min", "net_excess_mean"], ascending=False)


if __name__ == "__main__":
    raise SystemExit(main())
