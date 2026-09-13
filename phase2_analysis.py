# -*- coding: utf-8 -*-
"""
Phase 2 综合分析：
  1. SHAP 重跑（含 MACD_Trend / AO / Aroon_Osc）
  2. Phase 2 残差分析：LightGBM 预测 vs score_v3
  3. Paper AB 验证：final_score vs 纯 score_v3 对比 5日 Top10 收益

产物：
  output/shap_factor_importance_v2.csv     — 含技术指标的 SHAP 排名
  output/shap_factor_importance_v2.html   — 可视化报告
  output/phase2_residual_analysis.csv      — 残差排名
  output/phase2_residual_analysis.html     — 残差报告
  output/paper_ab_validation.csv           — AB 日级对比
  output/paper_ab_validation.html          — AB 验证报告
"""

from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ENRICHED_CSV = ROOT / "data" / "input_data_enriched.csv"
EVENT_OVERLAY_CSV = ROOT / "output" / "event_overlay_scores.csv"
ARCHIVE_DIR = ROOT / "output" / "_archive" / "recap"
OUTPUT_DIR = ROOT / "output"
MODEL_DIR = OUTPUT_DIR / "models"

LABEL_HORIZON = 5
ALPHA_V3 = 0.70
BETA_EVENT = 0.15
GAMMA_ML = 0.15

LGBM_PARAMS = {
    "n_estimators": 400,
    "learning_rate": 0.03,
    "num_leaves": 31,
    "min_child_samples": 50,
    "subsample": 0.80,
    "colsample_bytree": 0.80,
    "reg_lambda": 2.0,
    "reg_alpha": 0.5,
    "random_state": 42,
    "n_jobs": -1,
    "verbosity": -1,
}

# 原有特征
BASE_FEATURES = [
    "ret_1d", "ret_5d", "ret_10d", "ret_20d", "ret_60d",
    "bias_ma5", "bias_ma20", "bias_ma60",
    "vol_20d", "vol_60d", "vol_ratio_5_20", "vol_day_ratio", "volume_rhythm_score",
    "obv_slope_5d", "close_loc", "upper_shadow_ratio",
    "net_mf_amount", "buy_lg_amount", "sell_lg_amount",
    "rzye", "rzmre", "hk_ratio", "hk_ratio_chg",
    "sector_ret_5d", "sector_ret_20d",
    "minute_am_ret", "minute_pm_ret", "minute_pm_vs_am", "minute_mom_open30",
]

# 新增技术指标
TECH_INDICATORS = ["macd_trend", "ao", "aroon_osc"]

# 事件特征
EVENT_FEATURES = ["event_score", "event_score_norm", "event_count"]

# 交互特征
INTERACTION_FEATURES = [
    "ret_5d_x_vol_ratio",
    "bias_ma20_x_close_loc",
    "macd_trend_x_aroon",   # MACD × Aroon 交互
    "ao_x_vol_60d",         # AO × 波动率 交互
]


def load_enriched_panel() -> pd.DataFrame:
    """加载增强因子面板（含技术指标）。"""
    print("Loading enriched factor panel...")
    df = pd.read_csv(ENRICHED_CSV)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)
    # 2026-09-03：原 `except Exception: pass` 静默 → 改用唯一实现（失败即报错）
    from universe import filter_candidate_pool

    df = filter_candidate_pool(df)
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    print(f"  {len(df)} rows, {df['ts_code'].nunique()} stocks, "
          f"{df['trade_date'].nunique()} days")
    return df


def merge_event_overlay(df: pd.DataFrame) -> pd.DataFrame:
    """合并事件叠加分。"""
    print("Merging event overlay...")
    if not EVENT_OVERLAY_CSV.is_file():
        from event_overlay import compute_event_overlay_panel
        evt = compute_event_overlay_panel()
        evt.to_csv(EVENT_OVERLAY_CSV, index=False, encoding="utf-8-sig")
    else:
        evt = pd.read_csv(EVENT_OVERLAY_CSV)

    evt["trade_date_str"] = evt["trade_date"].astype(str)
    df["trade_date_str"] = df["trade_date"].dt.strftime("%Y-%m-%d")

    df = df.merge(
        evt[["trade_date_str", "ts_code", "event_score", "event_score_norm", "event_count"]],
        on=["trade_date_str", "ts_code"], how="left"
    )
    df.drop(columns=["trade_date_str"], inplace=True)
    for c in ["event_score", "event_score_norm", "event_count"]:
        df[c] = df[c].fillna(0)
    df["event_count"] = df["event_count"].astype(int)
    print(f"  Merged. Event-active rows: {(df['event_score'] != 0).sum()}")
    return df


def add_interaction_features(df: pd.DataFrame) -> pd.DataFrame:
    """添加交互特征。"""
    df["ret_5d_x_vol_ratio"] = pd.to_numeric(df["ret_5d"], errors="coerce") * pd.to_numeric(df["vol_ratio_5_20"], errors="coerce")
    df["bias_ma20_x_close_loc"] = pd.to_numeric(df["bias_ma20"], errors="coerce") * pd.to_numeric(df["close_loc"], errors="coerce")
    df["macd_trend_x_aroon"] = pd.to_numeric(df["macd_trend"], errors="coerce") * pd.to_numeric(df["aroon_osc"], errors="coerce") / 100.0
    df["ao_x_vol_60d"] = pd.to_numeric(df["ao"], errors="coerce") * pd.to_numeric(df["vol_60d"], errors="coerce")
    return df


def _cs_rank(s: pd.Series) -> pd.Series:
    return s.rank(method="average", pct=True)


def cs_rank_normalize(df: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    """按日截面分位标准化。"""
    out = df.copy()
    for c in features:
        if c in out.columns:
            out[c] = pd.to_numeric(out[c], errors="coerce")
            out[c] = out.groupby("trade_date")[c].transform(_cs_rank)
            out[c] = out[c].fillna(0.5)
    return out


def attach_forward_label(df: pd.DataFrame, horizon: int = LABEL_HORIZON) -> pd.DataFrame:
    """添加前瞻标签。"""
    out = df.sort_values(["ts_code", "trade_date"]).copy()
    out["close"] = pd.to_numeric(out["close"], errors="coerce")
    out[f"fwd_{horizon}d"] = (
        out.groupby("ts_code")["close"].shift(-horizon) / out["close"] - 1.0
    )
    out["y_rank"] = out.groupby("trade_date")[f"fwd_{horizon}d"].transform(_cs_rank)
    return out


def load_historical_score_v3() -> pd.DataFrame:
    """从归档的 scores_all_*.csv 加载历史 score_v3。"""
    print("\nLoading historical score_v3 from archives...")
    parts = []
    files = sorted(ARCHIVE_DIR.glob("*/scores_all_*.csv"))
    print(f"  Found {len(files)} archived files")

    for f in files:
        try:
            day_df = pd.read_csv(f, encoding="utf-8-sig")
            if "score_v3" not in day_df.columns or "ts_code" not in day_df.columns:
                continue
            day_df = day_df[["ts_code", "score_v3", "rank_today_v3"]].copy()
            day_df["ts_code"] = day_df["ts_code"].astype(str)
            # 从文件名提取日期
            fname = f.stem
            date_str = fname.replace("scores_all_", "")
            # 去掉可能的时间戳后缀
            if len(date_str) > 10:
                date_str = date_str[:10]
            day_df["trade_date"] = pd.to_datetime(date_str)
            parts.append(day_df)
        except Exception as e:
            print(f"  Skip {f.name}: {e}")
            continue

    if not parts:
        print("  No score_v3 data found!")
        return pd.DataFrame()

    panel = pd.concat(parts, ignore_index=True)
    panel = panel.drop_duplicates(subset=["trade_date", "ts_code"], keep="last")
    panel["score_v3"] = pd.to_numeric(panel["score_v3"], errors="coerce")
    panel["rank_today_v3"] = pd.to_numeric(panel["rank_today_v3"], errors="coerce")
    panel = panel.dropna(subset=["score_v3"])
    print(f"  Loaded: {len(panel)} rows, {panel['trade_date'].nunique()} days, "
          f"{panel['ts_code'].nunique()} stocks")
    print(f"  Date range: {panel['trade_date'].min().date()} ~ {panel['trade_date'].max().date()}")
    return panel


# ==========================================================================
# Part 1: SHAP with new indicators
# ==========================================================================

def run_shap_analysis(panel: pd.DataFrame, features: list[str]) -> dict:
    """Walk-forward SHAP 分析。"""
    import lightgbm as lgb
    import shap
    import joblib

    print(f"\n{'='*60}")
    print(f"Part 1: SHAP Analysis ({len(features)} features)")
    print(f"{'='*60}")

    dates = sorted(panel["trade_date"].unique())
    train_days = 504
    test_days = 63
    embargo = LABEL_HORIZON + 2

    folds = []
    i = train_days
    while i + embargo + test_days <= len(dates):
        train_end_idx = i - 1
        test_start_idx = i + embargo
        test_end_idx = min(test_start_idx + test_days - 1, len(dates) - 1)
        train_dates = dates[max(0, train_end_idx - train_days + 1): train_end_idx + 1]
        test_dates = dates[test_start_idx: test_end_idx + 1]
        train = panel[panel["trade_date"].isin(train_dates)]
        test = panel[panel["trade_date"].isin(test_dates)]
        if len(train) < 5000 or test.empty:
            i += test_days
            continue
        model = lgb.LGBMRegressor(**LGBM_PARAMS)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.fit(train[features].to_numpy(dtype=float), train["y_rank"].to_numpy(dtype=float))
        pred = model.predict(test[features].to_numpy(dtype=float))
        ic = float(pd.Series(pred).corr(test["y_rank"], method="spearman"))
        folds.append({
            "train_start": str(pd.Timestamp(train_dates[0]).date()),
            "train_end": str(pd.Timestamp(train_dates[-1]).date()),
            "test_start": str(pd.Timestamp(test_dates[0]).date()),
            "test_end": str(pd.Timestamp(test_dates[-1]).date()),
            "n_train": len(train), "n_test": len(test),
            "ic_spearman": ic,
        })
        i += test_days

    # Final model
    last_label_date = dates[-(embargo + 1)]
    last_idx = dates.index(last_label_date)
    final_dates = dates[max(0, last_idx - train_days + 1): last_idx + 1]
    final_train = panel[panel["trade_date"].isin(final_dates)]
    print(f"\nFinal model: {len(final_train)} rows, {len(features)} features")
    print(f"  Train: {final_dates[0]} -> {final_dates[-1]}")

    final_model = lgb.LGBMRegressor(**LGBM_PARAMS)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        final_model.fit(final_train[features].to_numpy(dtype=float), final_train["y_rank"].to_numpy(dtype=float))

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": final_model, "features": features,
                 "train_start": str(pd.Timestamp(final_dates[0]).date()),
                 "train_end": str(pd.Timestamp(final_dates[-1]).date()),
                 "params": LGBM_PARAMS}, MODEL_DIR / "shap_lgbm_model_v2.joblib")

    # SHAP
    print("\nComputing SHAP values...")
    explainer = shap.TreeExplainer(final_model)
    sample_n = min(5000, len(final_train))
    sample = final_train.sample(n=sample_n, random_state=42)
    shap_values = np.array(explainer.shap_values(sample[features].to_numpy(dtype=float)))
    if shap_values.ndim == 3:
        shap_values = shap_values[:, :, 0]

    mean_abs_shap = np.mean(np.abs(shap_values), axis=0)
    importance_df = pd.DataFrame({
        "feature": features,
        "mean_abs_shap": mean_abs_shap,
        "shap_std": np.std(np.abs(shap_values), axis=0),
    }).sort_values("mean_abs_shap", ascending=False).reset_index(drop=True)
    importance_df["rank"] = range(1, len(importance_df) + 1)
    importance_df["pct_contribution"] = importance_df["mean_abs_shap"] / importance_df["mean_abs_shap"].sum()

    shap_csv = OUTPUT_DIR / "shap_factor_importance_v2.csv"
    importance_df.to_csv(shap_csv, index=False, encoding="utf-8-sig")
    print(f"\n  Top 12:")
    for _, r in importance_df.head(12).iterrows():
        bar = "\u2588" * int(r["pct_contribution"] * 200)
        tag = ""
        if "macd" in r["feature"] or "ao" == r["feature"] or "aroon" in r["feature"]:
            tag = " \u2190 NEW"
        elif "event" in r["feature"]:
            tag = " (event)"
        elif "_x_" in r["feature"]:
            tag = " (interaction)"
        print(f"    {r['rank']:>2}. {r['feature']:<24s} {r['mean_abs_shap']:.4f} ({r['pct_contribution']:.1%}){bar}{tag}")

    avg_ic = float(np.nanmean([f["ic_spearman"] for f in folds])) if folds else 0.0
    _generate_shap_html(importance_df, folds, features, final_dates, avg_ic)
    print(f"\n  CSV: {shap_csv}")

    return {"folds": folds, "importance": importance_df, "features": features, "avg_ic": avg_ic}


def _generate_shap_html(imp_df, folds, features, train_dates, avg_ic):
    """生成 SHAP HTML 报告。"""
    rows = ""
    for _, r in imp_df.iterrows():
        pct = float(r["pct_contribution"])
        bar_w = min(pct * 500, 100)
        is_tech = r["feature"] in TECHCH_INDICATORS
        is_event = "event" in str(r["feature"])
        is_inter = "_x_" in str(r["feature"])
        tag = ""
        if is_tech: tag = '<span class="tag tag-tech">技术指标</span>'
        elif is_event: tag = '<span class="tag tag-event">事件</span>'
        elif is_inter: tag = '<span class="tag tag-interact">交互</span>'
        rows += f"""<tr><td>{r['rank']}</td><td>{r['feature']}{tag}</td>
        <td>{r['mean_abs_shap']:.4f}</td><td>{pct:.1%}</td>
        <td><div class="bar" style="width:{bar_w}%"></div></td></tr>"""

    folds_html = ""
    for f in folds:
        ic = f["ic_spearman"]
        color = "#FF4444" if ic > 0 else "#00AA00"
        folds_html += f"""<tr><td>{f['train_start']}->{f['train_end']}</td>
        <td>{f['test_start']}->{f['test_end']}</td>
        <td>{f['n_train']}</td><td>{f['n_test']}</td>
        <td style="color:{color};font-weight:600">{ic:+.4f}</td></tr>"""

    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>SHAP v2 因子重要性（含技术指标）</title>
<style>
body {{ font-family: -apple-system,"PingFang SC",sans-serif; background:#f5f5f5; margin:0; padding:20px; color:#333; }}
.container {{ max-width:1000px; margin:0 auto; }}
h1 {{ font-size:24px; margin-bottom:5px; }}
h2 {{ font-size:18px; margin-top:30px; border-bottom:2px solid #FF4444; padding-bottom:5px; }}
.summary {{ display:flex; gap:20px; margin:15px 0; }}
.card {{ background:white; padding:15px 20px; border-radius:8px; box-shadow:0 1px 3px rgba(0,0,0,0.1); flex:1; text-align:center; }}
.card .value {{ font-size:28px; font-weight:700; color:#FF4444; }}
.card .label {{ font-size:12px; color:#888; margin-top:4px; }}
table {{ width:100%; border-collapse:collapse; background:white; border-radius:8px; overflow:hidden; box-shadow:0 1px 3px rgba(0,0,0,0.1); }}
th {{ background:#333; color:white; padding:10px; text-align:left; font-size:13px; }}
td {{ padding:8px 10px; border-bottom:1px solid #eee; font-size:13px; }}
tr:hover {{ background:#fff5f5; }}
.bar {{ height:16px; background:#FF4444; border-radius:3px; min-width:2px; }}
.tag {{ font-size:10px; padding:1px 6px; border-radius:3px; margin-left:6px; }}
.tag-tech {{ background:#E0FFE0; color:#060; }}
.tag-event {{ background:#FFE0E0; color:#C00; }}
.tag-interact {{ background:#E0E0FF; color:#00C; }}
.note {{ font-size:12px; color:#999; margin-top:20px; }}
</style></head><body><div class="container">
<h1>SHAP v2 因子重要性（含 MACD/AO/Aroon）</h1>
<p style="color:#888">LightGBM Phase 1+ · {len(features)}特征 · 训练: {train_dates[0]} -> {train_dates[-1]}</p>
<div class="summary">
<div class="card"><div class="value">{len(features)}</div><div class="label">特征总数</div></div>
<div class="card"><div class="value">{len(folds)}</div><div class="label">Walk-Forward折数</div></div>
<div class="card"><div class="value" style="color:{'#FF4444' if avg_ic>0 else '#00AA00'}">{avg_ic:+.4f}</div><div class="label">OOS IC均值</div></div>
<div class="card"><div class="value">{imp_df.iloc[0]['feature']}</div><div class="label">最重要因子</div></div>
</div>
<h2>因子重要性排名</h2>
<table><thead><tr><th>#</th><th>因子</th><th>mean|SHAP|</th><th>占比</th><th>贡献度</th></tr></thead>
<tbody>{rows}</tbody></table>
<h2>Walk-Forward IC</h2>
<table><thead><tr><th>训练区间</th><th>测试区间</th><th>训练行</th><th>测试行</th><th>IC</th></tr></thead>
<tbody>{folds_html}</tbody></table>
<p class="note">生成: {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')} · 涨红跌绿</p>
</div></body></html>"""
    (OUTPUT_DIR / "shap_factor_importance_v2.html").write_text(html, encoding="utf-8")
    print(f"  HTML: {OUTPUT_DIR / 'shap_factor_importance_v2.html'}")


# 修正拼写（全局变量）
TECHCH_INDICATORS = TECH_INDICATORS


# ==========================================================================
# Part 2: Residual Analysis
# ==========================================================================

def run_residual_analysis(panel: pd.DataFrame, features: list[str], score_v3_panel: pd.DataFrame) -> dict:
    """Phase 2: LightGBM 残差 vs score_v3。"""
    import lightgbm as lgb
    import joblib

    print(f"\n{'='*60}")
    print("Part 2: Residual Analysis (LightGBM vs score_v3)")
    print(f"{'='*60}")

    # 合并 score_v3
    merged = panel.merge(
        score_v3_panel[["trade_date", "ts_code", "score_v3", "rank_today_v3"]],
        on=["trade_date", "ts_code"], how="inner"
    )
    merged = merged.dropna(subset=["score_v3", "y_rank"])
    print(f"  Merged rows with score_v3: {len(merged)}")
    if merged.empty:
        print("  No overlapping data — skip residual analysis")
        return {}

    # 加载最终模型或重新训练
    model_path = MODEL_DIR / "shap_lgbm_model_v2.joblib"
    if model_path.is_file():
        bundle = joblib.load(model_path)
        model = bundle["model"]
        train_features = bundle["features"]
    else:
        # 在有 score_v3 的子集上训练
        dates = sorted(merged["trade_date"].unique())
        embargo = LABEL_HORIZON + 2
        last_label_date = dates[-(embargo + 1)]
        last_idx = dates.index(last_label_date)
        train_dates = dates[:last_idx + 1]
        train = merged[merged["trade_date"].isin(train_dates)]
        model = lgb.LGBMRegressor(**LGBM_PARAMS)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.fit(train[features].to_numpy(dtype=float), train["y_rank"].to_numpy(dtype=float))
        train_features = features

    # 预测
    merged["ml_pred"] = model.predict(merged[train_features].to_numpy(dtype=float))
    merged["ml_rank"] = merged.groupby("trade_date")["ml_pred"].transform(_cs_rank)
    merged["v3_rank"] = merged.groupby("trade_date")["score_v3"].transform(_cs_rank)

    # 残差 = ML预测排名 - score_v3排名
    # 正残差 = ML认为好但 score_v3 低估 → undervalued
    # 负残差 = ML认为差但 score_v3 高估 → overvalued
    merged["residual"] = merged["ml_rank"] - merged["v3_rank"]

    # 按股票平均残差
    stock_residual = merged.groupby("ts_code").agg(
        avg_residual=("residual", "mean"),
        std_residual=("residual", "std"),
        n_days=("residual", "count"),
        avg_ml_rank=("ml_rank", "mean"),
        avg_v3_rank=("v3_rank", "mean"),
        avg_fwd_5d=(f"fwd_{LABEL_HORIZON}d", "mean"),
    ).reset_index()
    stock_residual = stock_residual[stock_residual["n_days"] >= 3].sort_values("avg_residual", ascending=False)

    # 验证：高残差股是否真的被低估？
    top_undervalued = stock_residual.head(20)
    top_overvalued = stock_residual.tail(20)
    print(f"\n  Top 10 Undervalued by score_v3 (ML thinks higher):")
    for _, r in top_undervalued.head(10).iterrows():
        print(f"    {r['ts_code']:<12s} residual={r['avg_residual']:+.3f} "
              f"v3_rank={r['avg_v3_rank']:.2f} ml_rank={r['avg_ml_rank']:.2f} "
              f"fwd_5d={r['avg_fwd_5d']:+.2%}")
    print(f"\n  Top 10 Overvalued by score_v3 (ML thinks lower):")
    for _, r in top_overvalued.tail(10).iterrows():
        print(f"    {r['ts_code']:<12s} residual={r['avg_residual']:+.3f} "
              f"v3_rank={r['avg_v3_rank']:.2f} ml_rank={r['avg_ml_rank']:.2f} "
              f"fwd_5d={r['avg_fwd_5d']:+.2%}")

    # 残差分组的实际收益验证
    bins = [-1.01, -0.3, -0.1, 0.1, 0.3, 1.01]
    labels = ["大幅高估", "小幅高估", "中性", "小幅低估", "大幅低估"]
    merged["residual_bucket"] = pd.cut(merged["residual"], bins=bins, labels=labels, include_lowest=True)
    bucket_stats = merged.groupby("residual_bucket", observed=True).agg(
        n=("y_rank", "count"),
        avg_fwd_5d=(f"fwd_{LABEL_HORIZON}d", "mean"),
        avg_y_rank=("y_rank", "mean"),
        hit_rate=(f"fwd_{LABEL_HORIZON}d", lambda x: (x > 0).mean()),
    ).reset_index()
    print(f"\n  Residual bucket validation:")
    for _, r in bucket_stats.iterrows():
        print(f"    {r['residual_bucket']:<10s} n={r['n']:>5d} avg_5d={r['avg_fwd_5d']:+.2%} "
              f"hit={r['hit_rate']:.1%} y_rank={r['avg_y_rank']:.3f}")

    # Save
    res_csv = OUTPUT_DIR / "phase2_residual_analysis.csv"
    stock_residual.to_csv(res_csv, index=False, encoding="utf-8-sig")
    bucket_stats.to_csv(OUTPUT_DIR / "phase2_residual_bucket.csv", index=False, encoding="utf-8-sig")
    print(f"\n  Saved: {res_csv}")

    _generate_residual_html(stock_residual, bucket_stats, merged)
    return {"stock_residual": stock_residual, "bucket_stats": bucket_stats}


def _generate_residual_html(stock_res, bucket_stats, merged):
    """生成残差分析 HTML。"""
    undervalued_rows = ""
    for _, r in stock_res.head(15).iterrows():
        undervalued_rows += f"""<tr><td>{r['ts_code']}</td><td style="color:#FF4444">{r['avg_residual']:+.3f}</td>
        <td>{r['avg_v3_rank']:.2f}</td><td>{r['avg_ml_rank']:.2f}</td>
        <td>{r['n_days']:.0f}</td><td style="color:{'#FF4444' if r['avg_fwd_5d']>0 else '#00AA00'}">{r['avg_fwd_5d']:+.2%}</td></tr>"""

    overvalued_rows = ""
    for _, r in stock_res.tail(15).iloc[::-1].iterrows():
        overvalued_rows += f"""<tr><td>{r['ts_code']}</td><td style="color:#00AA00">{r['avg_residual']:+.3f}</td>
        <td>{r['avg_v3_rank']:.2f}</td><td>{r['avg_ml_rank']:.2f}</td>
        <td>{r['n_days']:.0f}</td><td style="color:{'#FF4444' if r['avg_fwd_5d']>0 else '#00AA00'}">{r['avg_fwd_5d']:+.2%}</td></tr>"""

    bucket_rows = ""
    for _, r in bucket_stats.iterrows():
        color = "#FF4444" if r["avg_fwd_5d"] > 0 else "#00AA00"
        bucket_rows += f"""<tr><td>{r['residual_bucket']}</td><td>{r['n']}</td>
        <td style="color:{color};font-weight:600">{r['avg_fwd_5d']:+.2%}</td>
        <td>{r['hit_rate']:.1%}</td><td>{r['avg_y_rank']:.3f}</td></tr>"""

    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Phase 2 残差分析</title>
<style>
body {{ font-family:-apple-system,"PingFang SC",sans-serif; background:#f5f5f5; margin:0; padding:20px; color:#333; }}
.container {{ max-width:1000px; margin:0 auto; }}
h1 {{ font-size:24px; margin-bottom:5px; }}
h2 {{ font-size:18px; margin-top:30px; border-bottom:2px solid #FF4444; padding-bottom:5px; }}
table {{ width:100%; border-collapse:collapse; background:white; border-radius:8px; overflow:hidden; box-shadow:0 1px 3px rgba(0,0,0,0.1); margin-bottom:20px; }}
th {{ background:#333; color:white; padding:10px; text-align:left; font-size:13px; }}
td {{ padding:8px 10px; border-bottom:1px solid #eee; font-size:13px; }}
tr:hover {{ background:#fff5f5; }}
.note {{ font-size:12px; color:#999; margin-top:20px; }}
</style></head><body><div class="container">
<h1>Phase 2: LightGBM 残差分析</h1>
<p style="color:#888">残差 = ML预测排名 - score_v3排名 · 正=score_v3低估 · 负=score_v3高估</p>
<h2>残差分组验证</h2>
<table><thead><tr><th>分组</th><th>样本数</th><th>5日均收益</th><th>胜率</th><th>y_rank均值</th></tr></thead>
<tbody>{bucket_rows}</tbody></table>
<h2>Top 15 被 score_v3 低估（ML认为更高）</h2>
<table><thead><tr><th>股票</th><th>平均残差</th><th>v3排名</th><th>ML排名</th><th>天数</th><th>5日均收益</th></tr></thead>
<tbody>{undervalued_rows}</tbody></table>
<h2>Top 15 被 score_v3 高估（ML认为更低）</h2>
<table><thead><tr><th>股票</th><th>平均残差</th><th>v3排名</th><th>ML排名</th><th>天数</th><th>5日均收益</th></tr></thead>
<tbody>{overvalued_rows}</tbody></table>
<p class="note">生成: {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')} · 涨红跌绿</p>
</div></body></html>"""
    (OUTPUT_DIR / "phase2_residual_analysis.html").write_text(html, encoding="utf-8")
    print(f"  HTML: {OUTPUT_DIR / 'phase2_residual_analysis.html'}")


# ==========================================================================
# Part 3: Paper AB Validation
# ==========================================================================

def run_paper_ab(panel: pd.DataFrame, score_v3_panel: pd.DataFrame) -> dict:
    """Paper AB: final_score vs score_v3, 对比 5日 Top10 收益。"""
    print(f"\n{'='*60}")
    print("Part 3: Paper AB Validation")
    print(f"{'='*60}")

    # 合并
    merged = panel.merge(
        score_v3_panel[["trade_date", "ts_code", "score_v3", "rank_today_v3"]],
        on=["trade_date", "ts_code"], how="inner"
    )
    merged = merged.dropna(subset=["score_v3", f"fwd_{LABEL_HORIZON}d"])
    print(f"  Merged rows: {len(merged)}, days: {merged['trade_date'].nunique()}")

    if merged.empty:
        print("  No overlapping data — skip AB validation")
        return {}

    # 标准化
    merged["v3_rank"] = merged.groupby("trade_date")["score_v3"].transform(_cs_rank)
    merged["event_score_norm"] = merged["event_score"] / 6.0
    merged["event_score_norm"] = merged["event_score_norm"].clip(-1, 1)

    # Group A: final_score = α × v3_rank + β × event_score_norm
    # event_score_norm 范围 [-1,1]，需要映射到 [0,1] 以匹配 v3_rank
    event_pos = (merged["event_score_norm"] + 1) / 2  # [-1,1] → [0,1]
    merged["final_score_A"] = ALPHA_V3 * merged["v3_rank"] + BETA_EVENT * event_pos + GAMMA_ML * merged["v3_rank"]
    # 简化：最终 rank
    merged["final_rank_A"] = merged.groupby("trade_date")["final_score_A"].transform(_cs_rank)

    # Group B: 纯 v3_rank
    merged["final_rank_B"] = merged["v3_rank"]

    # 逐日 Top10
    day_results = []
    for dt, day in merged.groupby("trade_date"):
        n_stocks = len(day)
        if n_stocks < 10:
            continue
        top_n = min(10, n_stocks)

        # Group A Top10
        top_a = day.nlargest(top_n, "final_rank_A")
        ret_a = top_a[f"fwd_{LABEL_HORIZON}d"].astype(float)
        hit_a = (ret_a > 0).mean()

        # Group B Top10
        top_b = day.nlargest(top_n, "final_rank_B")
        ret_b = top_b[f"fwd_{LABEL_HORIZON}d"].astype(float)
        hit_b = (ret_b > 0).mean()

        # 交集
        overlap = len(set(top_a["ts_code"]) & set(top_b["ts_code"]))

        # 全市场基线
        baseline = day[f"fwd_{LABEL_HORIZON}d"].astype(float).mean()

        day_results.append({
            "trade_date": dt,
            "n_stocks": n_stocks,
            "top_n": top_n,
            "A_avg_5d": float(ret_a.mean()),
            "A_hit_5d": float(hit_a),
            "B_avg_5d": float(ret_b.mean()),
            "B_hit_5d": float(hit_b),
            "diff_5d": float(ret_a.mean() - ret_b.mean()),
            "baseline_5d": float(baseline),
            "A_excess": float(ret_a.mean() - baseline),
            "B_excess": float(ret_b.mean() - baseline),
            "overlap": overlap,
            "new_picks": top_n - overlap,
        })

    ab_df = pd.DataFrame(day_results)
    if ab_df.empty:
        print("  No valid days for AB comparison")
        return {}

    # 统计
    n_days = len(ab_df)
    a_avg = ab_df["A_avg_5d"].mean()
    b_avg = ab_df["B_avg_5d"].mean()
    a_hit = ab_df["A_hit_5d"].mean()
    b_hit = ab_df["B_hit_5d"].mean()
    a_excess = ab_df["A_excess"].mean()
    b_excess = ab_df["B_excess"].mean()
    diff = ab_df["diff_5d"].mean()
    win_days = (ab_df["diff_5d"] > 0).sum()
    avg_overlap = ab_df["overlap"].mean()
    avg_new_picks = ab_df["new_picks"].mean()

    print(f"\n  Paper AB Results ({n_days} days):")
    print(f"    Group A (final_score):  avg_5d={a_avg:+.2%}  hit={a_hit:.1%}  excess={a_excess:+.2%}")
    print(f"    Group B (pure score_v3): avg_5d={b_avg:+.2%}  hit={b_hit:.1%}  excess={b_excess:+.2%}")
    print(f"    Difference (A-B):       {diff:+.2%}/day")
    print(f"    A win days:              {win_days}/{n_days} ({win_days/n_days:.1%})")
    print(f"    Avg overlap:            {avg_overlap:.1f}/10 ({avg_overlap/10:.0%})")
    print(f"    Avg new picks by A:     {avg_new_picks:.1f}/10")

    # 判定
    passed = diff > 0 and win_days / n_days >= 0.55
    print(f"\n  VERDICT: {'PASS \u2713' if passed else 'FAIL \u2717'}")
    if passed:
        print(f"  event_score fusion shows positive incremental value.")
    else:
        print(f"  event_score fusion does not show sufficient improvement.")

    # Save
    ab_csv = OUTPUT_DIR / "paper_ab_validation.csv"
    ab_df.to_csv(ab_csv, index=False, encoding="utf-8-sig")
    print(f"  CSV: {ab_csv}")

    _generate_ab_html(ab_df, passed, n_days)
    return {"ab_df": ab_df, "passed": passed, "diff": diff, "win_rate": win_days / n_days}


def _generate_ab_html(ab_df, passed, n_days):
    """生成 AB 验证 HTML。"""
    a_avg = ab_df["A_avg_5d"].mean()
    b_avg = ab_df["B_avg_5d"].mean()
    a_hit = ab_df["A_hit_5d"].mean()
    b_hit = ab_df["B_hit_5d"].mean()
    a_excess = ab_df["A_excess"].mean()
    b_excess = ab_df["B_excess"].mean()
    diff = ab_df["diff_5d"].mean()
    win_days = (ab_df["diff_5d"] > 0).sum()
    avg_overlap = ab_df["overlap"].mean()

    verdict_color = "#FF4444" if passed else "#00AA00"
    verdict_text = "PASS \u2713" if passed else "FAIL \u2717"

    # 日级对比图（简化为表格）
    day_rows = ""
    for _, r in ab_df.iterrows():
        diff_val = r["diff_5d"]
        diff_color = "#FF4444" if diff_val > 0 else "#00AA00"
        day_rows += f"""<tr><td>{pd.Timestamp(r['trade_date']).date()}</td>
        <td>{r['n_stocks']}</td>
        <td style="color:{'#FF4444' if r['A_avg_5d']>0 else '#00AA00'}">{r['A_avg_5d']:+.2%}</td>
        <td>{r['A_hit_5d']:.0%}</td>
        <td style="color:{'#FF4444' if r['B_avg_5d']>0 else '#00AA00'}">{r['B_avg_5d']:+.2%}</td>
        <td>{r['B_hit_5d']:.0%}</td>
        <td style="color:{diff_color};font-weight:600">{diff_val:+.2%}</td>
        <td>{r['overlap']:.0f}/10</td></tr>"""

    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Paper AB 验证</title>
<style>
body {{ font-family:-apple-system,"PingFang SC",sans-serif; background:#f5f5f5; margin:0; padding:20px; color:#333; }}
.container {{ max-width:1100px; margin:0 auto; }}
h1 {{ font-size:24px; margin-bottom:5px; }}
h2 {{ font-size:18px; margin-top:30px; border-bottom:2px solid #FF4444; padding-bottom:5px; }}
.summary {{ display:grid; grid-template-columns:1fr 1fr 1fr; gap:15px; margin:15px 0; }}
.card {{ background:white; padding:15px 20px; border-radius:8px; box-shadow:0 1px 3px rgba(0,0,0,0.1); text-align:center; }}
.card .value {{ font-size:28px; font-weight:700; }}
.card .label {{ font-size:12px; color:#888; margin-top:4px; }}
.verdict {{ background:{verdict_color}; color:white; padding:15px; border-radius:8px; text-align:center; font-size:20px; font-weight:700; margin:15px 0; }}
table {{ width:100%; border-collapse:collapse; background:white; border-radius:8px; overflow:hidden; box-shadow:0 1px 3px rgba(0,0,0,0.1); }}
th {{ background:#333; color:white; padding:10px; text-align:left; font-size:12px; }}
td {{ padding:6px 8px; border-bottom:1px solid #eee; font-size:12px; }}
tr:hover {{ background:#fff5f5; }}
.note {{ font-size:12px; color:#999; margin-top:20px; }}
.formula {{ background:#f0f0f0; padding:10px 15px; border-radius:5px; font-family:monospace; margin:10px 0; font-size:13px; }}
</style></head><body><div class="container">
<h1>Paper AB 验证</h1>
<div class="formula">A: final_score = {ALPHA_V3}\u00d7score_v3 + {BETA_EVENT}\u00d7event_score + {GAMMA_ML}\u00d7score_v3 | B: pure score_v3</div>
<div class="summary">
<div class="card"><div class="value" style="color:#FF4444">{a_avg:+.2%}</div><div class="label">A组 Top10 5日均收益</div></div>
<div class="card"><div class="value" style="color:#00AA00">{b_avg:+.2%}</div><div class="label">B组 Top10 5日均收益</div></div>
<div class="card"><div class="value" style="color:{'#FF4444' if diff>0 else '#00AA00'}">{diff:+.2%}</div><div class="label">A-B 差异/天</div></div>
<div class="card"><div class="value">{a_hit:.1%}</div><div class="label">A组胜率</div></div>
<div class="card"><div class="value">{b_hit:.1%}</div><div class="label">B组胜率</div></div>
<div class="card"><div class="value">{win_days}/{n_days}</div><div class="label">A胜天数</div></div>
<div class="card"><div class="value">{a_excess:+.2%}</div><div class="label">A超额(vs全市场)</div></div>
<div class="card"><div class="value">{b_excess:+.2%}</div><div class="label">B超额(vs全市场)</div></div>
<div class="card"><div class="value">{avg_overlap:.1f}/10</div><div class="label">平均重叠</div></div>
</div>
<div class="verdict">{verdict_text}</div>
<h2>日级对比明细</h2>
<table><thead><tr><th>日期</th><th>股票数</th><th>A 5d</th><th>A Hit</th><th>B 5d</th><th>B Hit</th><th>A-B</th><th>重叠</th></tr></thead>
<tbody>{day_rows}</tbody></table>
<p class="note">生成: {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')} · 涨红跌绿</p>
</div></body></html>"""
    (OUTPUT_DIR / "paper_ab_validation.html").write_text(html, encoding="utf-8")
    print(f"  HTML: {OUTPUT_DIR / 'paper_ab_validation.html'}")


# ==========================================================================
# Main
# ==========================================================================

def main() -> int:
    print("=" * 60)
    print("Phase 2 Comprehensive Analysis")
    print("  1. SHAP with MACD/AO/Aroon")
    print("  2. Residual Analysis")
    print("  3. Paper AB Validation")
    print("=" * 60)

    # 1. 加载增强面板
    df = load_enriched_panel()

    # 2. 合并事件叠加
    df = merge_event_overlay(df)

    # 3. 添加交互特征
    df = add_interaction_features(df)

    # 4. 截面标准化 + 前瞻标签
    all_features = BASE_FEATURES + TECH_INDICATORS + EVENT_FEATURES + INTERACTION_FEATURES
    all_features = [f for f in all_features if f in df.columns]
    print(f"\nFeatures ({len(all_features)}): {all_features}")

    df = cs_rank_normalize(df, all_features)
    df = attach_forward_label(df, LABEL_HORIZON)
    panel = df.dropna(subset=["y_rank"]).reset_index(drop=True)
    print(f"Labeled panel: {len(panel)} rows")
    print(f"Date range: {panel['trade_date'].min().date()} ~ {panel['trade_date'].max().date()}")

    # Part 1: SHAP
    shap_result = run_shap_analysis(panel, all_features)

    # 加载历史 score_v3
    score_v3_panel = load_historical_score_v3()

    # Part 2: Residual
    residual_result = {}
    if not score_v3_panel.empty:
        residual_result = run_residual_analysis(panel, all_features, score_v3_panel)

    # Part 3: Paper AB
    ab_result = {}
    if not score_v3_panel.empty:
        ab_result = run_paper_ab(panel, score_v3_panel)

    # 汇总
    print(f"\n{'='*60}")
    print("SUMMARY")
    print(f"{'='*60}")
    if shap_result:
        imp = shap_result.get("importance")
        if imp is not None:
            for col in ["macd_trend", "ao", "aroon_osc"]:
                row = imp[imp["feature"] == col]
                if not row.empty:
                    r = row.iloc[0]
                    print(f"  {col}: rank #{int(r['rank'])}, SHAP={r['mean_abs_shap']:.4f} ({r['pct_contribution']:.1%})")
    if residual_result and "bucket_stats" in residual_result:
        bs = residual_result["bucket_stats"]
        if not bs.empty:
            low = bs[bs["residual_bucket"] == "大幅低估"]
            high = bs[bs["residual_bucket"] == "大幅高估"]
            if not low.empty:
                print(f"  大幅低估组: avg_5d={low.iloc[0]['avg_fwd_5d']:+.2%}")
            if not high.empty:
                print(f"  大幅高估组: avg_5d={high.iloc[0]['avg_fwd_5d']:+.2%}")
    if ab_result:
        print(f"  AB verdict: {'PASS' if ab_result.get('passed') else 'FAIL'}")
        print(f"  AB diff/day: {ab_result.get('diff', 0):+.2%}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
