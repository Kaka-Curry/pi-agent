# -*- coding: utf-8 -*-
"""
ml_rank Listwise / LambdaRank 对照（audit-only，不覆盖 ml_rank_latest，不写 PRIMARY）。

pointwise = 现行 LGBMRegressor(y_rank)
listwise  = LGBMRanker(lambdarank)，标签=当日 fwd_5d 名次：Top10=4、11–20=2、其余=0

用法：
  python feedback/ml_rank_listwise_ab.py

产出：
  output/ml_rank_listwise_ab.json
  output/ml_rank_listwise_ab.md
"""

from __future__ import annotations

import json
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from feedback.ml_rank_model import (  # noqa: E402
    DEFAULT_TRAIN_DAYS,
    LABEL_HORIZON,
    LGBM_PARAMS,
    SCORE_ML_COL,
    available_feature_cols,
    build_labeled_panel,
    fit_model,
    predict_scores,
    _cs_rank,
    _topn_metrics,
)

OUT_JSON = ROOT / "output" / "ml_rank_listwise_ab.json"
OUT_MD = ROOT / "output" / "ml_rank_listwise_ab.md"
TEST_DAYS = 63
EMBARGO = LABEL_HORIZON
MIN_TRAIN_ROWS = 8000
FWD = f"fwd_{LABEL_HORIZON}d"
IC_GATE = 0.04
TOP10_LIFT = 0.005


def top_relevance(day: pd.DataFrame, fwd_col: str = FWD, n_top: int = 10) -> np.ndarray:
    """当日前瞻收益名次：Top n=4，次 n=2，其余 0。"""
    r = pd.to_numeric(day[fwd_col], errors="coerce").rank(ascending=False, method="first")
    g = np.zeros(len(day), dtype=int)
    g = np.where(r <= n_top, 4, g)
    g = np.where((r > n_top) & (r <= n_top * 2), 2, g)
    return g.astype(int)


def sort_and_group(df: pd.DataFrame) -> tuple[pd.DataFrame, np.ndarray]:
    out = df.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)
    group = out.groupby("trade_date", sort=True).size().to_numpy(dtype=int)
    return out, group


def fit_lambdarank(train_df: pd.DataFrame, feature_cols: list[str]):
    import lightgbm as lgb

    sorted_df, group = sort_and_group(train_df)
    y = np.concatenate(
        [top_relevance(day) for _, day in sorted_df.groupby("trade_date", sort=True)]
    )
    x = sorted_df[feature_cols].to_numpy(dtype=float)
    params = {
        "n_estimators": int(LGBM_PARAMS["n_estimators"]),
        "learning_rate": float(LGBM_PARAMS["learning_rate"]),
        "num_leaves": int(LGBM_PARAMS["num_leaves"]),
        "min_child_samples": int(LGBM_PARAMS["min_child_samples"]),
        "subsample": float(LGBM_PARAMS["subsample"]),
        "subsample_freq": 1,
        "colsample_bytree": float(LGBM_PARAMS["colsample_bytree"]),
        "reg_lambda": float(LGBM_PARAMS["reg_lambda"]),
        "random_state": int(LGBM_PARAMS["random_state"]),
        "n_jobs": LGBM_PARAMS["n_jobs"],
        "verbosity": -1,
        "objective": "lambdarank",
        "metric": "ndcg",
        "eval_at": [10],
    }
    model = lgb.LGBMRanker(**params)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.fit(x, y, group=group)
    return model


def predict_ranker(model, feat_df: pd.DataFrame, feature_cols: list[str]) -> pd.Series:
    x = feat_df[feature_cols].to_numpy(dtype=float)
    pred = np.asarray(model.predict(x), dtype=float)
    s = pd.Series(pred, index=feat_df.index, name=SCORE_ML_COL)
    if "trade_date" in feat_df.columns:
        s = feat_df.assign(_p=s).groupby("trade_date")["_p"].transform(_cs_rank)
        s.name = SCORE_ML_COL
    return s


def _day_stats(chunk: pd.DataFrame) -> dict[str, float]:
    ics, avgs, hits = [], [], []
    n_days = 0
    n_emit = 0
    for _, day in chunk.groupby("trade_date"):
        n_days += 1
        ic = day[SCORE_ML_COL].corr(day["y_rank"], method="spearman")
        if pd.notna(ic):
            ics.append(float(ic))
        m = _topn_metrics(day, SCORE_ML_COL, FWD, 10)
        if pd.notna(m["avg"]):
            n_emit += 1
            avgs.append(m["avg"])
            hits.append(m["hit"])
    return {
        "ic_mean": float(np.mean(ics)) if ics else np.nan,
        "top10_avg_5d": float(np.mean(avgs)) if avgs else np.nan,
        "top10_hit_5d": float(np.mean(hits)) if hits else np.nan,
        "n_days": float(n_days),
        "n_emit": float(n_emit),
        "coverage": float(n_emit / n_days) if n_days else np.nan,
    }


def walk_pair(panel: pd.DataFrame, feats: list[str]) -> dict[str, Any]:
    dates = sorted(panel["trade_date"].unique())
    fold_start = min(DEFAULT_TRAIN_DAYS, 504)
    folds: list[dict[str, Any]] = []
    i = fold_start
    while i + EMBARGO + TEST_DAYS <= len(dates):
        train_end_idx = i - 1
        test_start_idx = i + EMBARGO
        test_end_idx = min(test_start_idx + TEST_DAYS - 1, len(dates) - 1)
        train_dates = dates[max(0, train_end_idx - DEFAULT_TRAIN_DAYS + 1) : train_end_idx + 1]
        test_dates = dates[test_start_idx : test_end_idx + 1]
        train = panel[panel["trade_date"].isin(train_dates)]
        test = panel[panel["trade_date"].isin(test_dates)]
        i += TEST_DAYS
        if len(train) < MIN_TRAIN_ROWS or test.empty:
            continue
        pw = fit_model(train, feats, backend="lightgbm")
        pred_pw = predict_scores(pw, test)
        chunk_pw = test[["trade_date", "ts_code", FWD, "y_rank"]].copy()
        chunk_pw[SCORE_ML_COL] = pred_pw.values
        st_pw = _day_stats(chunk_pw)

        ranker = fit_lambdarank(train, feats)
        pred_ls = predict_ranker(ranker, test, feats)
        chunk_ls = test[["trade_date", "ts_code", FWD, "y_rank"]].copy()
        chunk_ls[SCORE_ML_COL] = pred_ls.values
        st_ls = _day_stats(chunk_ls)

        folds.append(
            {
                "train_end": str(pd.Timestamp(train_dates[-1]).date()),
                "test_start": str(pd.Timestamp(test_dates[0]).date()),
                "test_end": str(pd.Timestamp(test_dates[-1]).date()),
                "pointwise": st_pw,
                "listwise": st_ls,
            }
        )
        print(
            f"  fold {len(folds)} {folds[-1]['test_start']}→{folds[-1]['test_end']} "
            f"pw IC={st_pw['ic_mean']:.4f} top={st_pw['top10_avg_5d']:.2%} "
            f"ls IC={st_ls['ic_mean']:.4f} top={st_ls['top10_avg_5d']:.2%}",
            flush=True,
        )
    return {"n_folds": len(folds), "folds": folds}


def _mean_key(folds: list[dict], arm: str, key: str) -> float:
    vals = [f[arm][key] for f in folds if pd.notna(f[arm].get(key))]
    return float(np.mean(vals)) if vals else float("nan")


def decide(pw_ic: float, pw_top: float, ls_ic: float, ls_top: float, ls_cov: float) -> dict[str, Any]:
    ic_ok = ls_ic >= IC_GATE
    lift_ok = (ls_top - pw_top) >= TOP10_LIFT
    cov_ok = ls_cov >= 0.999
    passed = cov_ok and (ic_ok or lift_ok)
    return {
        "passed": passed,
        "ic_ok": ic_ok,
        "lift_ok": lift_ok,
        "cov_ok": cov_ok,
        "reason": (
            "pass"
            if passed
            else (
                "coverage<100%"
                if not cov_ok
                else "IC<0.04 and Top10 lift<0.5pct"
            )
        ),
    }


def write_report(payload: dict[str, Any]) -> None:
    pw = payload["pointwise"]
    ls = payload["listwise"]
    d = payload["decision"]
    lines = [
        "# ml_rank Listwise / LambdaRank 对照（audit-only）",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- 协议：train {DEFAULT_TRAIN_DAYS} / test {TEST_DAYS} / embargo {EMBARGO}，与现行 ml_rank 相同",
        f"- 折数：{payload['n_folds']}",
        f"- 不覆盖 `ml_rank_latest.joblib`，不写 score_v3",
        "",
        "## 汇总",
        "",
        f"- pointwise IC **{pw['ic']:.4f}**｜Top10 5日 **{pw['top10_avg_5d']:.2%}**｜命中 **{pw['top10_hit_5d']:.1%}**｜覆盖 **{pw['coverage']:.1%}**",
        f"- listwise IC **{ls['ic']:.4f}**｜Top10 5日 **{ls['top10_avg_5d']:.2%}**｜命中 **{ls['top10_hit_5d']:.1%}**｜覆盖 **{ls['coverage']:.1%}**",
        f"- Top10 五日差（listwise − pointwise）：**{(ls['top10_avg_5d'] - pw['top10_avg_5d']):+.2%}**",
        f"- 判定：**{'过闸' if d['passed'] else '未过闸'}**（{d['reason']}）",
        "",
        "## 分折",
        "",
        "| 测试起 | 测试止 | pw IC | pw Top10 | ls IC | ls Top10 | ls 覆盖 |",
        "|--------|--------|-------|----------|-------|----------|---------|",
    ]
    for f in payload["folds"]:
        a, b = f["pointwise"], f["listwise"]
        lines.append(
            f"| {f['test_start']} | {f['test_end']} | {a['ic_mean']:.4f} | {a['top10_avg_5d']:.2%} | "
            f"{b['ic_mean']:.4f} | {b['top10_avg_5d']:.2%} | {b['coverage']:.1%} |"
        )
    lines += [
        "",
        "> 成功标准：listwise IC≥0.04 或 Top10 五日比 pointwise 高≥0.5pct，且覆盖日 100%。未过则旁路维持 pointwise。",
        "",
    ]
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    print("loading labeled panel…", flush=True)
    panel = build_labeled_panel()
    feats = available_feature_cols(panel)
    print(f"panel rows={len(panel)} dates={panel['trade_date'].nunique()} feats={len(feats)}", flush=True)
    raw = walk_pair(panel, feats)
    folds = raw["folds"]
    pw = {
        "ic": _mean_key(folds, "pointwise", "ic_mean"),
        "top10_avg_5d": _mean_key(folds, "pointwise", "top10_avg_5d"),
        "top10_hit_5d": _mean_key(folds, "pointwise", "top10_hit_5d"),
        "coverage": _mean_key(folds, "pointwise", "coverage"),
    }
    ls = {
        "ic": _mean_key(folds, "listwise", "ic_mean"),
        "top10_avg_5d": _mean_key(folds, "listwise", "top10_avg_5d"),
        "top10_hit_5d": _mean_key(folds, "listwise", "top10_hit_5d"),
        "coverage": _mean_key(folds, "listwise", "coverage"),
    }
    decision = decide(pw["ic"], pw["top10_avg_5d"], ls["ic"], ls["top10_avg_5d"], ls["coverage"])
    payload = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "n_folds": raw["n_folds"],
        "pointwise": pw,
        "listwise": ls,
        "decision": decision,
        "folds": folds,
        "note": "audit-only; does not overwrite ml_rank_latest or score_v3",
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_report(payload)
    print(json.dumps({"decision": decision, "pointwise": pw, "listwise": ls}, ensure_ascii=False, indent=2))
    print(f"wrote {OUT_MD}")
    return 0 if decision["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
