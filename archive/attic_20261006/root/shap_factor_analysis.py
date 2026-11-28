# -*- coding: utf-8 -*-
"""
LightGBM Phase 1：SHAP 因子重要性分析。

使用 input_data_with_factors.csv 因子面板 + event_overlay_scores.csv 事件叠加分，
训练 LightGBM 模型，用 SHAP 值分析各因子对预测 5 日截面收益的贡献度。

产物：
  output/shap_factor_importance.csv     — 因子 SHAP 重要性排名
  output/shap_factor_importance.html   — 可视化报告
  output/models/shap_lgbm_model.joblib — 训练好的模型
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

from feedback.ml_rank_model import (
    FEATURE_COLS,
    INPUT_FACTORS,
    LABEL_HORIZON,
    attach_forward_label,
    load_factor_panel,
    prepare_feature_matrix,
)
from event_overlay import (
    EVENT_OVERLAY_CLIP_MAX,
    load_event_mapping,
    get_trading_dates,
    compute_event_overlay_panel,
    OUTPUT_PATH as EVENT_OVERLAY_CSV,
)

OUTPUT_DIR = ROOT / "output"
MODEL_DIR = OUTPUT_DIR / "models"
SHAP_CSV = OUTPUT_DIR / "shap_factor_importance.csv"
SHAP_HTML = OUTPUT_DIR / "shap_factor_importance.html"
SHAP_MODEL_PATH = MODEL_DIR / "shap_lgbm_model.joblib"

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

# 额外特征：事件叠加 + 量价交互
EXTRA_FEATURES = [
    "event_score",
    "event_score_norm",
    "event_count",
    "ret_5d_x_vol_ratio",     # 动量 × 量比
    "bias_ma20_x_close_loc",  # 乖离 × 价格位置
]


def build_enriched_panel() -> pd.DataFrame:
    """加载因子面板 + 事件叠加，合并为增强面板。"""
    print("Loading factor panel...")
    df = load_factor_panel()
    if df.empty:
        raise FileNotFoundError(f"因子面板为空: {INPUT_FACTORS}")
    print(f"  Factor panel: {len(df)} rows, {df['trade_date'].nunique()} days")

    print("Loading event overlay panel...")
    if EVENT_OVERLAY_CSV.is_file():
        evt = pd.read_csv(EVENT_OVERLAY_CSV)
        print(f"  Event overlay: {len(evt)} rows")
    else:
        print("  Event overlay not found, computing...")
        evt = compute_event_overlay_panel()
        evt.to_csv(EVENT_OVERLAY_CSV, index=False, encoding="utf-8-sig")
        print(f"  Computed & saved: {len(evt)} rows")

    # 合并
    df["trade_date_str"] = df["trade_date"].dt.strftime("%Y-%m-%d")
    evt["trade_date_str"] = evt["trade_date"].astype(str)

    df = df.merge(
        evt[["trade_date_str", "ts_code", "event_score", "event_score_norm", "event_count"]],
        on=["trade_date_str", "ts_code"],
        how="left",
    )
    df.drop(columns=["trade_date_str"], inplace=True)
    df["event_score"] = df["event_score"].fillna(0)
    df["event_score_norm"] = df["event_score_norm"].fillna(0)
    df["event_count"] = df["event_count"].fillna(0).astype(int)

    # 交互特征
    for a, b, name in [
        ("ret_5d", "vol_ratio_5_20", "ret_5d_x_vol_ratio"),
        ("bias_ma20", "close_loc", "bias_ma20_x_close_loc"),
    ]:
        if a in df.columns and b in df.columns:
            df[name] = pd.to_numeric(df[a], errors="coerce") * pd.to_numeric(df[b], errors="coerce")

    return df


def get_all_features(df: pd.DataFrame) -> list[str]:
    """获取所有可用特征列。"""
    base = [c for c in FEATURE_COLS if c in df.columns]
    extra = [c for c in EXTRA_FEATURES if c in df.columns]
    all_feats = base + extra
    return all_feats


def build_labeled_panel(df: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    """准备特征矩阵 + 前瞻标签。"""
    prep = prepare_feature_matrix(df, features)
    labeled = attach_forward_label(prep, LABEL_HORIZON)
    keep = ["trade_date", "ts_code", "close", "y_rank", f"fwd_{LABEL_HORIZON}d"] + features
    keep = [c for c in keep if c in labeled.columns]
    return labeled[keep].dropna(subset=["y_rank"]).reset_index(drop=True)


def walk_forward_shap(
    panel: pd.DataFrame,
    features: list[str],
    *,
    train_days: int = 504,
    test_days: int = 63,
    embargo: int = LABEL_HORIZON + 2,
) -> dict:
    """Walk-forward 训练 + SHAP 计算。

    在最后一折（最近数据）上计算 SHAP 值。
    """
    import lightgbm as lgb

    dates = sorted(panel["trade_date"].unique())
    if len(dates) < train_days + test_days + embargo + 20:
        raise ValueError(f"交易日不足: {len(dates)}")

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
            model.fit(
                train[features].to_numpy(dtype=float),
                train["y_rank"].to_numpy(dtype=float),
            )
        pred = model.predict(test[features].to_numpy(dtype=float))
        ic = float(pd.Series(pred).corr(test["y_rank"], method="spearman"))

        folds.append({
            "train_start": str(pd.Timestamp(train_dates[0]).date()),
            "train_end": str(pd.Timestamp(train_dates[-1]).date()),
            "test_start": str(pd.Timestamp(test_dates[0]).date()),
            "test_end": str(pd.Timestamp(test_dates[-1]).date()),
            "n_train": len(train),
            "n_test": len(test),
            "ic_spearman": ic,
        })
        i += test_days

    # 最终模型：用最近可用数据训练
    last_label_date = dates[-(embargo + 1)]
    last_idx = dates.index(last_label_date)
    final_dates = dates[max(0, last_idx - train_days + 1): last_idx + 1]
    final_train = panel[panel["trade_date"].isin(final_dates)]

    print(f"\nFinal model training: {len(final_train)} rows, {len(features)} features")
    print(f"  Train: {final_dates[0]} → {final_dates[-1]}")

    final_model = lgb.LGBMRegressor(**LGBM_PARAMS)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        final_model.fit(
            final_train[features].to_numpy(dtype=float),
            final_train["y_rank"].to_numpy(dtype=float),
        )

    # 保存模型
    import joblib
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({
        "model": final_model,
        "features": features,
        "train_start": str(pd.Timestamp(final_dates[0]).date()),
        "train_end": str(pd.Timestamp(final_dates[-1]).date()),
        "params": LGBM_PARAMS,
    }, SHAP_MODEL_PATH)
    print(f"  Model saved: {SHAP_MODEL_PATH}")

    # SHAP 计算
    print("\nComputing SHAP values...")
    try:
        import shap

        explainer = shap.TreeExplainer(final_model)
        # 采样以加速（SHAP 对大样本慢）
        sample_n = min(5000, len(final_train))
        sample = final_train.sample(n=sample_n, random_state=42)
        shap_values = explainer.shap_values(sample[features].to_numpy(dtype=float))
        shap_values = np.array(shap_values)
        if shap_values.ndim == 3:
            shap_values = shap_values[:, :, 0]

        # 平均绝对 SHAP 值 = 因子重要性
        mean_abs_shap = np.mean(np.abs(shap_values), axis=0)
        importance_df = pd.DataFrame({
            "feature": features,
            "mean_abs_shap": mean_abs_shap,
            "shap_std": np.std(np.abs(shap_values), axis=0),
        }).sort_values("mean_abs_shap", ascending=False).reset_index(drop=True)
        importance_df["rank"] = range(1, len(importance_df) + 1)
        importance_df["pct_contribution"] = importance_df["mean_abs_shap"] / importance_df["mean_abs_shap"].sum()

        print(f"\n  SHAP computed on {sample_n} samples")
        print(f"  Top 10 features by mean |SHAP|:")
        for _, r in importance_df.head(10).iterrows():
            bar = "█" * int(r["pct_contribution"] * 200)
            print(f"    {r['rank']:>2}. {r['feature']:<24s} {r['mean_abs_shap']:.4f} ({r['pct_contribution']:.1%}) {bar}")

        # 保存
        importance_df.to_csv(SHAP_CSV, index=False, encoding="utf-8-sig")
        print(f"\n  Saved: {SHAP_CSV}")

        # 生成 HTML 报告
        _generate_html_report(importance_df, folds, features, final_dates)

        return {
            "folds": folds,
            "importance": importance_df,
            "shap_values": shap_values,
            "sample_size": sample_n,
            "features": features,
        }
    except Exception as exc:
        print(f"  SHAP computation failed: {exc}")
        # 回退到 LightGBM 自带 feature importance
        imp = np.asarray(final_model.feature_importances_, dtype=float)
        importance_df = pd.DataFrame({
            "feature": features,
            "importance": imp,
        }).sort_values("importance", ascending=False).reset_index(drop=True)
        importance_df["rank"] = range(1, len(importance_df) + 1)
        importance_df["pct_contribution"] = importance_df["importance"] / importance_df["importance"].sum()
        importance_df.to_csv(SHAP_CSV, index=False, encoding="utf-8-sig")
        print(f"  Fallback importance saved: {SHAP_CSV}")
        _generate_html_report(importance_df, folds, features, final_dates)
        return {"folds": folds, "importance": importance_df, "features": features}


def _generate_html_report(
    importance_df: pd.DataFrame,
    folds: list[dict],
    features: list[str],
    train_dates: list,
) -> None:
    """生成 HTML 可视化报告。"""
    # 颜色
    top_color = "#FF4444"  # 涨红
    bar_bg = "#FFE0E0"
    fold_ic = [f["ic_spearman"] for f in folds] if folds else []
    avg_ic = float(np.nanmean(fold_ic)) if fold_ic else 0.0

    rows_html = ""
    for _, r in importance_df.iterrows():
        pct = float(r["pct_contribution"])
        bar_w = min(pct * 500, 100)
        is_event = "event" in str(r["feature"])
        is_interaction = "_x_" in str(r["feature"])
        tag = ""
        if is_event:
            tag = '<span class="tag tag-event">事件</span>'
        elif is_interaction:
            tag = '<span class="tag tag-interact">交互</span>'

        rows_html += f"""
        <tr>
            <td>{r['rank']}</td>
            <td>{r['feature']}{tag}</td>
            <td>{r['mean_abs_shap']:.4f}</td>
            <td>{pct:.1%}</td>
            <td><div class="bar" style="width:{bar_w}%"></div></td>
        </tr>"""

    folds_html = ""
    for f in folds:
        ic = f["ic_spearman"]
        color = "#FF4444" if ic > 0 else "#00AA00"
        folds_html += f"""
        <tr>
            <td>{f['train_start']}→{f['train_end']}</td>
            <td>{f['test_start']}→{f['test_end']}</td>
            <td>{f['n_train']}</td>
            <td>{f['n_test']}</td>
            <td style="color:{color};font-weight:600">{ic:+.4f}</td>
        </tr>"""

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>SHAP 因子重要性分析 — LightGBM Phase 1</title>
<style>
    body {{
        font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif;
        background: #f5f5f5;
        margin: 0;
        padding: 20px;
        color: #333;
    }}
    .container {{ max-width: 1000px; margin: 0 auto; }}
    h1 {{ font-size: 24px; margin-bottom: 5px; }}
    h2 {{ font-size: 18px; margin-top: 30px; border-bottom: 2px solid #FF4444; padding-bottom: 5px; }}
    .summary {{ display: flex; gap: 20px; margin: 15px 0; }}
    .card {{
        background: white; padding: 15px 20px; border-radius: 8px;
        box-shadow: 0 1px 3px rgba(0,0,0,0.1); flex: 1; text-align: center;
    }}
    .card .value {{ font-size: 28px; font-weight: 700; color: #FF4444; }}
    .card .label {{ font-size: 12px; color: #888; margin-top: 4px; }}
    table {{
        width: 100%; border-collapse: collapse; background: white;
        border-radius: 8px; overflow: hidden;
        box-shadow: 0 1px 3px rgba(0,0,0,0.1);
    }}
    th {{ background: #333; color: white; padding: 10px; text-align: left; font-size: 13px; }}
    td {{ padding: 8px 10px; border-bottom: 1px solid #eee; font-size: 13px; }}
    tr:hover {{ background: #fff5f5; }}
    .bar {{ height: 16px; background: {top_color}; border-radius: 3px; min-width: 2px; }}
    .tag {{
        font-size: 10px; padding: 1px 6px; border-radius: 3px; margin-left: 6px;
    }}
    .tag-event {{ background: #FFE0E0; color: #C00; }}
    .tag-interact {{ background: #E0E0FF; color: #00C; }}
    .note {{ font-size: 12px; color: #999; margin-top: 20px; }}
</style>
</head>
<body>
<div class="container">
    <h1>SHAP 因子重要性分析</h1>
    <p style="color:#888">LightGBM Phase 1 · 标签：5日截面收益分位 · 训练区间：{train_dates[0]} → {train_dates[-1]}</p>

    <div class="summary">
        <div class="card">
            <div class="value">{len(features)}</div>
            <div class="label">特征总数</div>
        </div>
        <div class="card">
            <div class="value">{len(folds)}</div>
            <div class="label">Walk-Forward 折数</div>
        </div>
        <div class="card">
            <div class="value" style="color:{'#FF4444' if avg_ic > 0 else '#00AA00'}">{avg_ic:+.4f}</div>
            <div class="label">OOS Spearman IC 均值</div>
        </div>
        <div class="card">
            <div class="value">{importance_df.iloc[0]['feature']}</div>
            <div class="label">最重要因子</div>
        </div>
    </div>

    <h2>因子重要性排名（SHAP mean |value|）</h2>
    <table>
        <thead>
            <tr>
                <th style="width:40px">#</th>
                <th>因子</th>
                <th style="width:100px">mean |SHAP|</th>
                <th style="width:80px">占比</th>
                <th style="width:300px">贡献度</th>
            </tr>
        </thead>
        <tbody>{rows_html}
        </tbody>
    </table>

    <h2>Walk-Forward 分折 IC</h2>
    <table>
        <thead>
            <tr>
                <th>训练区间</th>
                <th>测试区间</th>
                <th>训练行数</th>
                <th>测试行数</th>
                <th>Spearman IC</th>
            </tr>
        </thead>
        <tbody>{folds_html}
        </tbody>
    </table>

    <p class="note">
        生成时间：{pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')}<br>
        模型：LightGBM (n_estimators={LGBM_PARAMS['n_estimators']}, lr={LGBM_PARAMS['learning_rate']}, leaves={LGBM_PARAMS['num_leaves']})<br>
        SHAP 采样：5000 样本 · 涨红跌绿配色（中国股市惯例）
    </p>
</div>
</body>
</html>"""

    SHAP_HTML.write_text(html, encoding="utf-8")
    print(f"  HTML report: {SHAP_HTML}")


def main() -> int:
    print("=" * 60)
    print("LightGBM Phase 1: SHAP Factor Importance Analysis")
    print("=" * 60)

    # 1. 构建增强面板（因子 + 事件叠加）
    df = build_enriched_panel()

    # 2. 获取特征列
    features = get_all_features(df)
    print(f"\nFeatures ({len(features)}): {features}")

    # 3. 构建标签面板
    print("\nBuilding labeled panel...")
    panel = build_labeled_panel(df, features)
    print(f"  Labeled rows: {len(panel)}")
    print(f"  Date range: {panel['trade_date'].min()} ~ {panel['trade_date'].max()}")

    # 4. Walk-forward 训练 + SHAP
    result = walk_forward_shap(panel, features)

    # 5. 事件因子专项分析
    imp = result.get("importance")
    if imp is not None:
        event_feats = imp[imp["feature"].str.contains("event", na=False)]
        if not event_feats.empty:
            print("\n" + "=" * 60)
            print("事件叠加因子 SHAP 排名：")
            for _, r in event_feats.iterrows():
                print(f"  #{int(r['rank']):>2} {r['feature']:<20s} SHAP={r['mean_abs_shap']:.4f} ({r['pct_contribution']:.1%})")

    print("\n" + "=" * 60)
    print("Done. Outputs:")
    print(f"  SHAP CSV:  {SHAP_CSV}")
    print(f"  HTML:      {SHAP_HTML}")
    print(f"  Model:     {SHAP_MODEL_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
