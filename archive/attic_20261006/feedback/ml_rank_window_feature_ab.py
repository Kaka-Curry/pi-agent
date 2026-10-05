# -*- coding: utf-8 -*-
"""
ml_rank 历史窗 × 特征包 walk-forward 对照（不写 PRIMARY，默认不覆盖模型）。

同一组 9 个 OOS 窗口（与现行 504 日协议对齐），比较：
  窗：roll504 / roll756 / expand（从样本起点训到折末日）
  特征：base29 / no_minute / +tech / +mid / +tech+mid

用法：
  python feedback/ml_rank_window_feature_ab.py
"""

from __future__ import annotations

import json
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from feedback.ml_rank_model import (  # noqa: E402
    FEATURE_COLS,
    LABEL_HORIZON,
    SCORE_ML_COL,
    attach_forward_label,
    fit_model,
    load_factor_panel,
    predict_scores,
    prepare_feature_matrix,
    _topn_metrics,
)

ENRICHED = ROOT / "data" / "input_data_enriched.csv"
OUT_JSON = ROOT / "output" / "ml_rank_window_feature_ab.json"
OUT_MD = ROOT / "output" / "ml_rank_window_feature_ab.md"

TECH_COLS = ["macd_trend", "ao", "aroon_osc"]
MID_COLS = ["ret_120d", "ma60_slope", "close_to_ma120", "ma20_to_ma60"]
MINUTE_COLS = ["minute_am_ret", "minute_pm_ret", "minute_pm_vs_am", "minute_mom_open30"]
PANEL_EXTRA = ["rzche"]

TEST_DAYS = 63
EMBARGO = LABEL_HORIZON
MIN_START = 504
MIN_TRAIN_ROWS = 8000


def _derive_mid(df: pd.DataFrame) -> pd.DataFrame:
    out = df.sort_values(["ts_code", "trade_date"]).copy()
    g = out.groupby("ts_code", sort=False)
    out["ret_120d"] = g["close"].pct_change(120)
    ma120 = g["close"].transform(lambda s: s.rolling(120, min_periods=60).mean())
    out["close_to_ma120"] = out["close"] / ma120 - 1.0
    if "ma60" in out.columns:
        out["ma60_slope"] = g["ma60"].pct_change(20)
    else:
        ma60 = g["close"].transform(lambda s: s.rolling(60, min_periods=30).mean())
        out["ma60_slope"] = ma60.pct_change(20)
    if "ma20" in out.columns and "ma60" in out.columns:
        out["ma20_to_ma60"] = out["ma20"] / out["ma60"] - 1.0
    else:
        out["ma20_to_ma60"] = np.nan
    return out


def _merge_tech(df: pd.DataFrame) -> pd.DataFrame:
    if not ENRICHED.is_file():
        return df
    tech = pd.read_csv(ENRICHED, usecols=["ts_code", "trade_date", *TECH_COLS])
    tech["trade_date"] = pd.to_datetime(tech["trade_date"])
    tech["ts_code"] = tech["ts_code"].astype(str)
    return df.merge(tech, on=["ts_code", "trade_date"], how="left")


def feature_pack(name: str) -> list[str]:
    base = list(FEATURE_COLS)
    if name == "base29":
        return base
    if name == "no_minute":
        return [c for c in base if c not in MINUTE_COLS]
    if name == "base_tech":
        return base + TECH_COLS
    if name == "base_mid":
        return base + MID_COLS + [c for c in PANEL_EXTRA if c not in base]
    if name == "base_tech_mid":
        return base + TECH_COLS + MID_COLS + [c for c in PANEL_EXTRA if c not in base]
    raise ValueError(name)


def build_panel(feats: list[str]):
    raw = load_factor_panel()
    need_mid = any(c in feats for c in MID_COLS)
    need_tech = any(c in feats for c in TECH_COLS)
    if need_mid:
        raw = _derive_mid(raw)
    if need_tech:
        raw = _merge_tech(raw)
    present = [c for c in feats if c in raw.columns]
    prep = prepare_feature_matrix(raw, present)
    labeled = attach_forward_label(prep, LABEL_HORIZON)
    keep = ["trade_date", "ts_code", "close", "y_rank", f"fwd_{LABEL_HORIZON}d", *present]
    return labeled[keep].dropna(subset=["y_rank"]).reset_index(drop=True), present


def walk_one(panel: pd.DataFrame, feats: list[str], *, train_days: int, expanding: bool) -> dict:
    dates = sorted(panel["trade_date"].unique())
    folds = []
    i = MIN_START
    while i + EMBARGO + TEST_DAYS <= len(dates):
        train_end_idx = i - 1
        test_start_idx = i + EMBARGO
        test_end_idx = min(test_start_idx + TEST_DAYS - 1, len(dates) - 1)
        if expanding:
            train_dates = dates[: train_end_idx + 1]
        else:
            train_dates = dates[max(0, train_end_idx - train_days + 1) : train_end_idx + 1]
        test_dates = dates[test_start_idx : test_end_idx + 1]
        train = panel[panel["trade_date"].isin(train_dates)]
        test = panel[panel["trade_date"].isin(test_dates)]
        i += TEST_DAYS
        if len(train) < MIN_TRAIN_ROWS or test.empty:
            continue
        bundle = fit_model(train, feats, backend="lightgbm")
        pred = predict_scores(bundle, test)
        chunk = test[["trade_date", "ts_code", f"fwd_{LABEL_HORIZON}d", "y_rank"]].copy()
        chunk[SCORE_ML_COL] = pred.values
        ics, avgs, hits = [], [], []
        for _, day in chunk.groupby("trade_date"):
            ic = day[SCORE_ML_COL].corr(day["y_rank"], method="spearman")
            if pd.notna(ic):
                ics.append(float(ic))
            m = _topn_metrics(day, SCORE_ML_COL, f"fwd_{LABEL_HORIZON}d", 10)
            if pd.notna(m["avg"]):
                avgs.append(m["avg"])
                hits.append(m["hit"])
        folds.append(
            {
                "train_start": str(pd.Timestamp(train_dates[0]).date()),
                "train_end": str(pd.Timestamp(train_dates[-1]).date()),
                "test_start": str(pd.Timestamp(test_dates[0]).date()),
                "test_end": str(pd.Timestamp(test_dates[-1]).date()),
                "n_train": int(len(train)),
                "ic_mean": float(np.mean(ics)) if ics else np.nan,
                "top10_avg_5d": float(np.mean(avgs)) if avgs else np.nan,
                "top10_hit_5d": float(np.mean(hits)) if hits else np.nan,
            }
        )
    return {
        "n_folds": len(folds),
        "oos_ic_mean": float(np.nanmean([f["ic_mean"] for f in folds])) if folds else np.nan,
        "oos_top10_avg_5d": float(np.nanmean([f["top10_avg_5d"] for f in folds])) if folds else np.nan,
        "oos_top10_hit_5d": float(np.nanmean([f["top10_hit_5d"] for f in folds])) if folds else np.nan,
        "pos_ic_folds": int(sum(1 for f in folds if f["ic_mean"] > 0)),
        "folds": folds,
    }


def main() -> int:
    warnings.filterwarnings("ignore")
    windows = [
        ("roll504", 504, False),
        ("roll756", 756, False),
        ("expand", 504, True),
    ]
    packs = ["base29", "no_minute", "base_tech", "base_mid", "base_tech_mid"]
    rows = []
    cache = {}
    for pack in packs:
        feats = feature_pack(pack)
        key = tuple(feats)
        if key not in cache:
            print(f"[AB] build panel {pack} feats={len(feats)}")
            cache[key] = build_panel(feats)
        panel, present = cache[key]
        for wname, tdays, expanding in windows:
            print(f"[AB] {wname} × {pack} ...", flush=True)
            stats = walk_one(panel, present, train_days=tdays, expanding=expanding)
            row = {
                "window": wname,
                "pack": pack,
                "n_features": len(present),
                "n_folds": stats["n_folds"],
                "oos_ic_mean": stats["oos_ic_mean"],
                "oos_top10_avg_5d": stats["oos_top10_avg_5d"],
                "oos_top10_hit_5d": stats["oos_top10_hit_5d"],
                "pos_ic_folds": stats["pos_ic_folds"],
            }
            rows.append(row)
            print(
                f"    IC={row['oos_ic_mean']:+.4f} hit={row['oos_top10_hit_5d']:.1%} "
                f"avg5d={row['oos_top10_avg_5d']:.2%} folds={row['n_folds']}"
            )

    base = next(r for r in rows if r["window"] == "roll504" and r["pack"] == "base29")
    ranked = sorted(
        rows,
        key=lambda r: (r["oos_top10_hit_5d"], r["oos_ic_mean"], r["oos_top10_avg_5d"]),
        reverse=True,
    )
    winner = ranked[0]
    payload = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "baseline": base,
        "winner": winner,
        "rows": rows,
        "note": "same 9 OOS windows as current 504 protocol; audit-only",
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# ml_rank 历史窗 × 特征包对照",
        "",
        f"- 生成：{payload['generated_at']}",
        f"- 基线 roll504×base29：IC {base['oos_ic_mean']:.4f} / Hit {base['oos_top10_hit_5d']:.1%}",
        f"- 胜出：{winner['window']} × {winner['pack']}  IC {winner['oos_ic_mean']:.4f} / Hit {winner['oos_top10_hit_5d']:.1%}",
        "",
        "| 窗 | 特征包 | 特征数 | 折 | IC | Top10 5d | Hit5d | IC>0折 |",
        "|----|--------|--------|----|-----|----------|-------|--------|",
    ]
    for r in rows:
        lines.append(
            f"| {r['window']} | {r['pack']} | {r['n_features']} | {r['n_folds']} | "
            f"{r['oos_ic_mean']:.4f} | {r['oos_top10_avg_5d']:.2%} | "
            f"{r['oos_top10_hit_5d']:.1%} | {r['pos_ic_folds']} |"
        )
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")
    print(f"WINNER {winner['window']} × {winner['pack']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
