# -*- coding: utf-8 -*-
"""
按序优化 ml_rank（audit-only，默认不覆盖模型）：
  1) 残差 / 原始收益标签
  2) 事件叠加分对齐后加特征
  3) 不天天满员 Top10
  4) 资金闸 + 简化 OQS 过滤（评估可实现名单）

用法：
  python feedback/ml_rank_optimize_seq.py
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

from enrichment_data import sector_bucket_for_code  # noqa: E402
from feedback.ml_rank_model import (  # noqa: E402
    DEFAULT_TRAIN_DAYS,
    FEATURE_COLS,
    LABEL_HORIZON,
    SCORE_ML_COL,
    attach_forward_label,
    fit_model,
    load_factor_panel,
    predict_scores,
    prepare_feature_matrix,
    _cs_rank,
    _topn_metrics,
)

INDUSTRY_MAP = ROOT / "data" / "all_a" / "industry_map.csv"
EVENT_CSV = ROOT / "output" / "event_overlay_scores.csv"
OUT_JSON = ROOT / "output" / "ml_rank_optimize_seq.json"
OUT_MD = ROOT / "output" / "ml_rank_optimize_seq.md"

EVENT_COLS = ["event_score", "event_score_norm", "event_count"]
TEST_DAYS = 63
EMBARGO = LABEL_HORIZON
MIN_START = 504
MIN_TRAIN_ROWS = 8000
FUND_20D_BLOCK = -5.0e4


def _industry_map() -> pd.Series:
    if not INDUSTRY_MAP.is_file():
        return pd.Series(dtype=str)
    ind = pd.read_csv(INDUSTRY_MAP, usecols=["ts_code", "industry"])
    return ind.drop_duplicates("ts_code").set_index("ts_code")["industry"].astype(str)


def apply_label(df: pd.DataFrame, mode: str) -> pd.DataFrame:
    out = attach_forward_label(df, LABEL_HORIZON)
    fwd = f"fwd_{LABEL_HORIZON}d"
    if mode == "rank":
        return out
    if mode == "raw_fwd":
        out["y_rank"] = pd.to_numeric(out[fwd], errors="coerce")
        return out
    if mode == "resid_bucket":
        out["_g"] = out["ts_code"].map(sector_bucket_for_code).fillna("electronic")
        sec = out.groupby(["trade_date", "_g"])[fwd].transform("mean")
        out["y_rank"] = (out[fwd] - sec).groupby(out["trade_date"]).transform(_cs_rank)
        return out.drop(columns=["_g"])
    if mode == "resid_industry":
        imap = _industry_map()
        out["_g"] = out["ts_code"].map(imap).fillna("other")
        cnt = out.groupby(["trade_date", "_g"])[fwd].transform("size")
        sec = out.groupby(["trade_date", "_g"])[fwd].transform("mean")
        resid = np.where(cnt >= 3, out[fwd] - sec, out[fwd])
        out["y_rank"] = pd.Series(resid, index=out.index).groupby(out["trade_date"]).transform(_cs_rank)
        return out.drop(columns=["_g"])
    raise ValueError(mode)


def merge_event(df: pd.DataFrame) -> pd.DataFrame:
    if not EVENT_CSV.is_file():
        return df
    ev = pd.read_csv(EVENT_CSV, usecols=lambda c: c in {"ts_code", "trade_date", *EVENT_COLS})
    ev["trade_date"] = pd.to_datetime(ev["trade_date"])
    ev["ts_code"] = ev["ts_code"].astype(str)
    out = df.merge(ev, on=["ts_code", "trade_date"], how="left")
    for c in EVENT_COLS:
        if c in out.columns:
            out[c] = pd.to_numeric(out[c], errors="coerce").fillna(0)
    return out


def build_panel(feats: list[str], label_mode: str, use_event: bool):
    raw = load_factor_panel()
    if use_event:
        raw = merge_event(raw)
    present = [c for c in feats if c in raw.columns]
    prep = prepare_feature_matrix(raw, present)
    labeled = apply_label(prep, label_mode)
    keep = ["trade_date", "ts_code", "close", "y_rank", f"fwd_{LABEL_HORIZON}d", *present]
    return labeled[keep].dropna(subset=["y_rank"]).reset_index(drop=True), present


def walk_collect(panel: pd.DataFrame, feats: list[str]) -> tuple[dict, pd.DataFrame]:
    dates = sorted(panel["trade_date"].unique())
    folds = []
    oos_parts = []
    i = MIN_START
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
        bundle = fit_model(train, feats, backend="lightgbm")
        pred = predict_scores(bundle, test)
        chunk = test[["trade_date", "ts_code", f"fwd_{LABEL_HORIZON}d", "y_rank"]].copy()
        chunk[SCORE_ML_COL] = pred.values
        oos_parts.append(chunk)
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
                "ic_mean": float(np.mean(ics)) if ics else np.nan,
                "top10_avg_5d": float(np.mean(avgs)) if avgs else np.nan,
                "top10_hit_5d": float(np.mean(hits)) if hits else np.nan,
            }
        )
    oos = pd.concat(oos_parts, ignore_index=True) if oos_parts else pd.DataFrame()
    stats = {
        "n_folds": len(folds),
        "oos_ic_mean": float(np.nanmean([f["ic_mean"] for f in folds])) if folds else np.nan,
        "oos_top10_avg_5d": float(np.nanmean([f["top10_avg_5d"] for f in folds])) if folds else np.nan,
        "oos_top10_hit_5d": float(np.nanmean([f["top10_hit_5d"] for f in folds])) if folds else np.nan,
        "pos_ic_folds": int(sum(1 for f in folds if f["ic_mean"] > 0)),
    }
    return stats, oos


def summarize(name: str, stats: dict) -> dict:
    return {"name": name, **stats}


def day_metrics(oos: pd.DataFrame, picker) -> dict:
    hits, avgs, ns = [], [], []
    days = 0
    for _, day in oos.groupby("trade_date"):
        top = picker(day)
        if top is None or top.empty:
            continue
        days += 1
        hits.append(float((top["fwd_5d"] > 0).mean()))
        avgs.append(float(top["fwd_5d"].mean()))
        ns.append(len(top))
    if not hits:
        return {"hit": np.nan, "avg": np.nan, "days": 0, "n": 0.0, "coverage": 0.0}
    n_all = oos["trade_date"].nunique()
    return {
        "hit": float(np.mean(hits)),
        "avg": float(np.mean(avgs)),
        "days": days,
        "n": float(np.mean(ns)),
        "coverage": float(days / n_all) if n_all else 0.0,
    }


def attach_exec_cols(oos: pd.DataFrame) -> pd.DataFrame:
    raw = pd.read_csv(
        ROOT / "data" / "input_data_with_factors.csv",
        usecols=lambda c: c in {
            "ts_code", "trade_date", "ret_5d", "bias_ma5", "bias_ma20",
            "vol_ratio_5_20", "net_mf_amount", "sector_ret_5d",
        },
    )
    raw["trade_date"] = pd.to_datetime(raw["trade_date"])
    raw["ts_code"] = raw["ts_code"].astype(str)
    for c in raw.columns:
        if c not in ("ts_code", "trade_date"):
            raw[c] = pd.to_numeric(raw[c], errors="coerce")
    raw = raw.sort_values(["ts_code", "trade_date"])
    raw["mf_20d"] = raw.groupby("ts_code")["net_mf_amount"].transform(
        lambda s: s.rolling(20, min_periods=5).sum()
    )
    out = oos.merge(
        raw[["ts_code", "trade_date", "ret_5d", "bias_ma5", "bias_ma20",
             "vol_ratio_5_20", "mf_20d", "sector_ret_5d"]],
        on=["ts_code", "trade_date"],
        how="left",
    )
    out["oqs_red"] = (
        (out["ret_5d"] > 0.15)
        & (out["bias_ma5"] > 0.08)
        & (out["vol_ratio_5_20"] > 1.8)
    )
    out["fund_block"] = out["mf_20d"] < FUND_20D_BLOCK
    return out


def main() -> int:
    warnings.filterwarnings("ignore")
    feats = list(FEATURE_COLS)
    rows = []
    oos_by = {}

    print("[1] labels ...", flush=True)
    for mode in ("rank", "resid_bucket", "resid_industry", "raw_fwd"):
        print(f"  label={mode}", flush=True)
        panel, present = build_panel(feats, mode, use_event=False)
        stats, oos = walk_collect(panel, present)
        rows.append(summarize(f"label:{mode}", stats))
        oos_by[mode] = oos
        print(
            f"    IC={stats['oos_ic_mean']:+.4f} hit={stats['oos_top10_hit_5d']:.1%} "
            f"avg={stats['oos_top10_avg_5d']:.2%}"
        )

    label_ranked = sorted(
        [r for r in rows if r["name"].startswith("label:")],
        key=lambda r: (r["oos_top10_hit_5d"], r["oos_top10_avg_5d"], r["oos_ic_mean"]),
        reverse=True,
    )
    best_label = label_ranked[0]["name"].split(":", 1)[1]
    print(f"[1] winner label={best_label}", flush=True)

    print("[2] event features ...", flush=True)
    ev_feats = feats + list(EVENT_COLS)
    panel_e, present_e = build_panel(ev_feats, best_label, use_event=True)
    stats_e, oos_e = walk_collect(panel_e, present_e)
    rows.append(summarize(f"event+{best_label}", stats_e))
    print(
        f"    IC={stats_e['oos_ic_mean']:+.4f} hit={stats_e['oos_top10_hit_5d']:.1%} "
        f"avg={stats_e['oos_top10_avg_5d']:.2%}"
    )
    use_event = (
        stats_e["oos_top10_hit_5d"] > label_ranked[0]["oos_top10_hit_5d"] + 1e-4
        or (
            abs(stats_e["oos_top10_hit_5d"] - label_ranked[0]["oos_top10_hit_5d"]) < 1e-4
            and stats_e["oos_top10_avg_5d"] > label_ranked[0]["oos_top10_avg_5d"]
        )
    )
    oos = oos_e if use_event else oos_by[best_label]
    print(f"[2] use_event={use_event}", flush=True)

    print("[3] skip-day / [4] exec filters ...", flush=True)
    oos = attach_exec_cols(oos)
    fwd = f"fwd_{LABEL_HORIZON}d"
    if "fwd_5d" not in oos.columns:
        oos["fwd_5d"] = oos[fwd]

    def top10(day):
        return day.nlargest(10, SCORE_ML_COL)

    def gate_spread(day):
        if day[SCORE_ML_COL].nlargest(10).mean() - day[SCORE_ML_COL].median() < 0.18:
            return None
        return top10(day)

    def gate_mainline(day):
        top = top10(day)
        pool = day["sector_ret_5d"].median()
        if pd.isna(pool) or top["sector_ret_5d"].mean() <= pool:
            return None
        return top

    def gate_not_hot_tape(day):
        if day["ret_5d"].median() > 0.06:
            return None
        return top10(day)

    def top10_exec(day):
        ok = day[~(day["fund_block"].fillna(False) | day["oqs_red"].fillna(False))]
        if len(ok) < 5:
            ok = day
        return ok.nlargest(10, SCORE_ML_COL)

    def top10_exec_and_mainline(day):
        if gate_mainline(day) is None:
            return None
        return top10_exec(day)

    gates = {
        "always_top10": day_metrics(oos, top10),
        "skip_weak_spread": day_metrics(oos, gate_spread),
        "skip_vs_mainline": day_metrics(oos, gate_mainline),
        "skip_hot_tape": day_metrics(oos, gate_not_hot_tape),
        "exec_fund_oqs": day_metrics(oos, top10_exec),
        "exec_and_mainline": day_metrics(oos, top10_exec_and_mainline),
    }
    for k, v in gates.items():
        print(
            f"    {k:24s} hit={v['hit']:.1%} avg={v['avg']:.2%} "
            f"days={v['days']} cov={v['coverage']:.0%} n={v['n']:.1f}"
        )

    payload = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "best_label": best_label,
        "use_event": use_event,
        "label_rows": rows,
        "gates": gates,
        "note": "evaluate hit/avg on raw fwd_5d; audit-only",
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# ml_rank 四步优化对照",
        "",
        f"- 生成：{payload['generated_at']}",
        f"- 标签胜出：`{best_label}`",
        f"- 事件特征：{'采用' if use_event else '不采用'}",
        "",
        "## 1–2 标签 / 事件",
        "",
        "| 实验 | IC | Hit5d | Top10 5d | IC>0折 |",
        "|------|-----|-------|----------|--------|",
    ]
    for r in rows:
        lines.append(
            f"| {r['name']} | {r['oos_ic_mean']:.4f} | {r['oos_top10_hit_5d']:.1%} | "
            f"{r['oos_top10_avg_5d']:.2%} | {r['pos_ic_folds']}/{r['n_folds']} |"
        )
    lines += [
        "",
        "## 3–4 隔日闸 / 执行过滤",
        "",
        "| 规则 | Hit5d | Top10 5d | 覆盖日 | 日均只数 |",
        "|------|-------|----------|--------|----------|",
    ]
    for k, v in gates.items():
        lines.append(
            f"| {k} | {v['hit']:.1%} | {v['avg']:.2%} | {v['coverage']:.0%} | {v['n']:.1f} |"
        )
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
