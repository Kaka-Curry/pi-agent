# -*- coding: utf-8 -*-
"""
轻量 5～10 日截面排序模型（audit / paper_ab 用，不写 PRIMARY）。

标签：当日截面 fwd_5d 分位数（0～1）
特征：因子面板列 + MACD/AO/Aroon + 中期价量（ret_120d 等）+ 当日截面分位标准化
训练窗：默认 756 交易日（约 3 年滚动；全历史扩窗 OOS 更差）
后端：LightGBM（缺省时回退 HistGradientBoosting）

产物：
  output/models/ml_rank_latest.joblib
  output/models/ml_rank_meta.json
"""

from __future__ import annotations

import json
import sqlite3
import warnings
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
INPUT_FACTORS = ROOT / "data" / "input_data_with_factors.csv"
ENRICHED_CSV = ROOT / "data" / "input_data_enriched.csv"
MODEL_DIR = ROOT / "output" / "models"
MODEL_PATH = MODEL_DIR / "ml_rank_latest.joblib"
META_PATH = MODEL_DIR / "ml_rank_meta.json"
OOS_PRED_CSV = MODEL_DIR / "ml_rank_oos_predictions.csv"
WF_REPORT_MD = ROOT / "output" / "ml_rank_walkforward_report.md"

LABEL_HORIZON = 5
DEFAULT_TRAIN_DAYS = 756  # 约 3 年；全历史扩窗 OOS 更差
SCORE_ML_COL = "score_ml"
SCORE_V3_ML_COL = "score_v3_ml"
V3_ML_W_V3 = 0.75
V3_ML_W_ML = 0.25

TECH_FEATURE_COLS = ["macd_trend", "ao", "aroon_osc"]
MID_FEATURE_COLS = ["ret_120d", "ma60_slope", "close_to_ma120", "ma20_to_ma60"]
SHAPE_FEATURE_COLS = ["lower_shadow", "amplitude", "max_ret20"]
FORECAST_FEATURE_COLS = ["fc_surprise", "fc_recent"]
INTRADAY_FEATURE_COLS = ["tail_ret", "tail_vol_share", "pm_ret"]

FEATURE_COLS = [
    "ret_1d",
    "ret_5d",
    "ret_10d",
    "ret_20d",
    "ret_60d",
    "bias_ma5",
    "bias_ma20",
    "bias_ma60",
    "vol_20d",
    "vol_60d",
    "vol_ratio_5_20",
    "vol_day_ratio",
    "volume_rhythm_score",
    "obv_slope_5d",
    "close_loc",
    "upper_shadow_ratio",
    "net_mf_amount",
    "buy_lg_amount",
    "sell_lg_amount",
    "rzye",
    "rzmre",
    "rzche",
    "hk_ratio",
    "hk_ratio_chg",
    "sector_ret_5d",
    "sector_ret_20d",
    "minute_am_ret",
    "minute_pm_ret",
    "minute_pm_vs_am",
    "minute_mom_open30",
    *TECH_FEATURE_COLS,
    *MID_FEATURE_COLS,
    *SHAPE_FEATURE_COLS,
    *FORECAST_FEATURE_COLS,
    *INTRADAY_FEATURE_COLS,
    "amihud",
    "amount_ratio",
    "turnover_rate",
]

LGBM_PARAMS = {
    "n_estimators": 280,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 40,
    "subsample": 0.85,
    "colsample_bytree": 0.85,
    "reg_lambda": 1.0,
    "random_state": 42,
    "n_jobs": -1,
    "verbosity": -1,
}


@dataclass
class MlBundle:
    backend: str
    model: Any
    feature_cols: list[str]
    label_horizon: int
    trained_at: str
    train_start: str
    train_end: str
    n_train_rows: int
    metrics: dict[str, float]


def available_feature_cols(df: pd.DataFrame) -> list[str]:
    return [c for c in FEATURE_COLS if c in df.columns]


def _cs_rank(s: pd.Series) -> pd.Series:
    return s.rank(method="average", pct=True)


def prepare_feature_matrix(df: pd.DataFrame, feature_cols: list[str] | None = None) -> pd.DataFrame:
    """按日截面分位标准化特征；缺失填 0.5。"""
    cols = feature_cols or available_feature_cols(df)
    out = df.copy()
    out["trade_date"] = pd.to_datetime(out["trade_date"])
    for c in cols:
        out[c] = pd.to_numeric(out[c], errors="coerce")
        out[c] = out.groupby("trade_date", sort=False)[c].transform(_cs_rank)
        out[c] = out[c].fillna(0.5)
    return out


def attach_forward_label(df: pd.DataFrame, horizon: int = LABEL_HORIZON) -> pd.DataFrame:
    out = df.sort_values(["ts_code", "trade_date"]).copy()
    out["close"] = pd.to_numeric(out["close"], errors="coerce")
    out[f"fwd_{horizon}d"] = (
        out.groupby("ts_code")["close"].shift(-horizon) / out["close"] - 1.0
    )
    out["y_rank"] = out.groupby("trade_date")[f"fwd_{horizon}d"].transform(_cs_rank)
    return out


def _derive_mid_features(df: pd.DataFrame) -> pd.DataFrame:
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


def _derive_intraday_features(df: pd.DataFrame) -> pd.DataFrame:
    """30分钟线日内因子：尾盘动量/尾盘量占比/下午收益。

    30min 最后一根柱(15:00)=14:30-15:00，正好是尾盘30分钟最强信号。
    数据 2025-08 起（~257 交易日）；更早日期为 NaN，由 prepare 填中性 0.5。
    """
    db = ROOT / "data" / "minute_db" / "pool_min30.sqlite"
    if not db.is_file():
        return df
    con = sqlite3.connect(str(db))
    m30 = pd.read_sql_query(
        "SELECT ts_code, trade_time, trade_date, open, high, low, close, vol, amount FROM bars_min",
        con)
    con.close()
    m30["trade_time"] = pd.to_datetime(m30["trade_time"])
    m30["hhmm"] = m30["trade_time"].dt.hour * 100 + m30["trade_time"].dt.minute
    rows = []
    for (code, date), g in m30.sort_values("trade_time").groupby(["ts_code", "trade_date"]):
        g = g.sort_values("trade_time")
        tot = g["vol"].sum()
        last = g.iloc[-1]  # 15:00 柱 = 14:30-15:00
        pm = g[g["hhmm"] > 1130]  # 下午 13:00-15:00
        rows.append({
            "ts_code": code,
            "trade_date": pd.to_datetime(date),
            "tail_ret": last["close"] / last["open"] - 1 if last["open"] else np.nan,
            "tail_vol_share": last["vol"] / tot if tot else np.nan,
            "pm_ret": pm["close"].iloc[-1] / pm["open"].iloc[0] - 1 if not pm.empty else np.nan,
        })
    intra = pd.DataFrame(rows)
    return df.merge(intra, on=["ts_code", "trade_date"], how="left")


def _derive_forecast_features(df: pd.DataFrame) -> pd.DataFrame:
    """业绩预告事件特征：fc_surprise(方向×幅度，60天) / fc_recent(近期有预告)。"""
    fc_path = ROOT / "data" / "forecast_pool.csv"
    if not fc_path.is_file():
        return df
    fc = pd.read_csv(fc_path, dtype={"ts_code": str})
    if fc.empty or "ann_date" not in fc.columns or "type" not in fc.columns:
        return df
    fc["ann_date"] = pd.to_datetime(fc["ann_date"].astype(str), format="%Y%m%d")
    pos = {"预增", "扭亏", "续盈", "略增"}
    neg = {"预减", "首亏", "续亏", "略减", "增亏"}
    fc["sign"] = fc["type"].map(lambda t: 1 if t in pos else (-1 if t in neg else 0))
    fc = fc[fc["sign"] != 0].copy()
    mag = pd.to_numeric(fc["p_change_min"], errors="coerce").fillna(0)
    fc["surprise"] = fc["sign"] * (mag.clip(-300, 300) / 300)
    fc = fc[["ts_code", "ann_date", "surprise"]].sort_values("ann_date")

    out = df.copy()
    out["trade_date"] = pd.to_datetime(out["trade_date"])

    results = []
    for code, grp in out.groupby("ts_code", sort=False):
        events = fc[fc["ts_code"] == code].sort_values("ann_date")
        if events.empty:
            results.append(grp.assign(fc_surprise=0.0, fc_recent=0.0))
            continue
        grp = grp.sort_values("trade_date").reset_index(drop=True)
        m = pd.merge_asof(
            grp[["trade_date"]], events[["ann_date", "surprise"]],
            left_on="trade_date", right_on="ann_date", direction="backward",
        )
        days = (grp["trade_date"] - m["ann_date"]).dt.days
        surprise = m["surprise"].where((days >= 0) & (days <= 60), 0.0).fillna(0.0)
        recent = ((days >= 0) & (days <= 60)).astype(float)
        results.append(grp.assign(fc_surprise=surprise.values, fc_recent=recent.values))
    return pd.concat(results, ignore_index=True)


def _derive_shape_features(df: pd.DataFrame) -> pd.DataFrame:
    """日内形态特征：下影线/振幅/MAX效应（2026-09-13 研究新增）。"""
    out = df.sort_values(["ts_code", "trade_date"]).copy()
    g = out.groupby("ts_code", sort=False)
    pc = g["close"].shift(1)
    rng = (out["high"] - out["low"]).replace(0, np.nan)
    out["lower_shadow"] = (out[["open", "close"]].min(axis=1) - out["low"]) / pc
    out["amplitude"] = rng / pc
    out["max_ret20"] = g["close"].transform(
        lambda s: s.pct_change().rolling(20).max())
    return out


def _derive_liquidity_features(df: pd.DataFrame) -> pd.DataFrame:
    """Amihud / 成交额比。单日也能算 amihud；amount_ratio 需要多日。"""
    out = df.sort_values(["ts_code", "trade_date"]).copy()
    amt = pd.to_numeric(out["amount"], errors="coerce") if "amount" in out.columns else None
    ret = pd.to_numeric(out["ret_1d"], errors="coerce") if "ret_1d" in out.columns else None
    if amt is not None and ret is not None:
        out["amihud"] = ret.abs() / amt.replace(0, np.nan)
    if amt is not None:
        amt20 = out.groupby("ts_code", sort=False)["amount"].transform(
            lambda s: pd.to_numeric(s, errors="coerce").rolling(20, min_periods=5).mean()
        )
        out["amount_ratio"] = amt / amt20.replace(0, np.nan)
    return out


def _merge_tech_features(df: pd.DataFrame) -> pd.DataFrame:
    if not ENRICHED_CSV.is_file():
        return df
    usecols = ["ts_code", "trade_date", *[c for c in TECH_FEATURE_COLS]]
    tech = pd.read_csv(ENRICHED_CSV, usecols=usecols)
    tech["trade_date"] = pd.to_datetime(tech["trade_date"])
    tech["ts_code"] = tech["ts_code"].astype(str)
    return df.merge(tech, on=["ts_code", "trade_date"], how="left")


def load_factor_panel(path: Path | None = None) -> pd.DataFrame:
    p = path or INPUT_FACTORS
    if not p.is_file():
        return pd.DataFrame()
    df = pd.read_csv(p)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)
    # 2026-09-03：原 `except Exception: pass` 静默 → 改用唯一实现（失败即报错）。
    # 本模块产出 ml_rank 透镜，用错宇宙会让排名结论失效却看不出异常。
    from universe import filter_candidate_pool

    df = filter_candidate_pool(df)
    df = _derive_mid_features(df)
    df = _derive_liquidity_features(df)
    df = _derive_shape_features(df)
    df = _derive_forecast_features(df)
    df = _derive_intraday_features(df)
    df = _merge_tech_features(df)
    df = fill_sector_momentum(df)
    return df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)


def _make_model(backend: str | None = None):
    if backend in (None, "auto", "lightgbm"):
        try:
            import lightgbm as lgb

            return "lightgbm", lgb.LGBMRegressor(**LGBM_PARAMS)
        except Exception:
            if backend == "lightgbm":
                raise
    from sklearn.ensemble import HistGradientBoostingRegressor

    return "hgb", HistGradientBoostingRegressor(
        max_depth=6,
        learning_rate=0.05,
        max_iter=280,
        min_samples_leaf=40,
        l2_regularization=1.0,
        random_state=42,
    )


def fit_model(
    train_df: pd.DataFrame,
    feature_cols: list[str],
    *,
    backend: str | None = "auto",
) -> MlBundle:
    x = train_df[feature_cols].to_numpy(dtype=float)
    y = train_df["y_rank"].to_numpy(dtype=float)
    name, model = _make_model(backend)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.fit(x, y)
    pred = np.asarray(model.predict(x), dtype=float)
    ic = float(pd.Series(pred).corr(pd.Series(y), method="spearman"))
    return MlBundle(
        backend=name,
        model=model,
        feature_cols=list(feature_cols),
        label_horizon=LABEL_HORIZON,
        trained_at=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        train_start=str(pd.Timestamp(train_df["trade_date"].min()).date()),
        train_end=str(pd.Timestamp(train_df["trade_date"].max()).date()),
        n_train_rows=int(len(train_df)),
        metrics={"train_spearman": ic},
    )


def predict_scores(bundle: MlBundle, feat_df: pd.DataFrame) -> pd.Series:
    cols = bundle.feature_cols
    x = feat_df[cols].to_numpy(dtype=float)
    pred = np.asarray(bundle.model.predict(x), dtype=float)
    s = pd.Series(pred, index=feat_df.index, name=SCORE_ML_COL)
    if "trade_date" in feat_df.columns:
        s = feat_df.assign(_p=s).groupby("trade_date")["_p"].transform(_cs_rank)
        s.name = SCORE_ML_COL
    return s


def save_bundle(bundle: MlBundle, model_path: Path = MODEL_PATH, meta_path: Path = META_PATH) -> None:
    import joblib

    model_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "backend": bundle.backend,
        "model": bundle.model,
        "feature_cols": bundle.feature_cols,
        "label_horizon": bundle.label_horizon,
        "trained_at": bundle.trained_at,
        "train_start": bundle.train_start,
        "train_end": bundle.train_end,
        "n_train_rows": bundle.n_train_rows,
        "metrics": bundle.metrics,
    }
    joblib.dump(payload, model_path)
    meta = {k: v for k, v in payload.items() if k != "model"}
    meta["model_path"] = str(model_path)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_bundle(model_path: Path = MODEL_PATH) -> MlBundle | None:
    import joblib

    if not model_path.is_file():
        return None
    try:
        payload = joblib.load(model_path)
    except Exception as exc:
        print(f"ml_rank load failed: {exc}")
        return None
    return MlBundle(
        backend=str(payload.get("backend") or "unknown"),
        model=payload["model"],
        feature_cols=list(payload.get("feature_cols") or FEATURE_COLS),
        label_horizon=int(payload.get("label_horizon") or LABEL_HORIZON),
        trained_at=str(payload.get("trained_at") or ""),
        train_start=str(payload.get("train_start") or ""),
        train_end=str(payload.get("train_end") or ""),
        n_train_rows=int(payload.get("n_train_rows") or 0),
        metrics=dict(payload.get("metrics") or {}),
    )


def build_labeled_panel(raw: pd.DataFrame | None = None) -> pd.DataFrame:
    df = raw if raw is not None else load_factor_panel()
    if df.empty:
        return df
    feats = available_feature_cols(df)
    prep = prepare_feature_matrix(df, feats)
    labeled = attach_forward_label(prep, LABEL_HORIZON)
    keep = ["trade_date", "ts_code", "close", "y_rank", f"fwd_{LABEL_HORIZON}d", *feats]
    if "name" in labeled.columns:
        keep.insert(2, "name")
    return labeled[keep].dropna(subset=["y_rank"]).reset_index(drop=True)


def _topn_metrics(day: pd.DataFrame, score_col: str, ret_col: str, n: int = 10) -> dict[str, float]:
    sub = day.dropna(subset=[score_col, ret_col])
    if len(sub) < n:
        return {"avg": np.nan, "hit": np.nan}
    top = sub.nlargest(n, score_col)
    rets = top[ret_col].astype(float)
    return {"avg": float(rets.mean()), "hit": float((rets > 0).mean())}


def walk_forward_train(
    *,
    train_days: int = DEFAULT_TRAIN_DAYS,
    test_days: int = 63,
    embargo: int = LABEL_HORIZON,
    min_train_rows: int = 8000,
    backend: str = "auto",
    save_final: bool = True,
) -> dict[str, Any]:
    """滚动训练：train_days 训练 / test_days OOS，间隔 embargo。"""
    panel = build_labeled_panel()
    if panel.empty:
        raise FileNotFoundError(f"缺少因子面板或标签为空: {INPUT_FACTORS}")

    feature_cols = available_feature_cols(panel)
    dates = sorted(panel["trade_date"].unique())
    fold_start = min(train_days, 504)
    if len(dates) < fold_start + test_days + embargo + 20:
        raise ValueError(f"交易日不足: {len(dates)} < {fold_start + test_days + embargo + 20}")

    folds: list[dict[str, Any]] = []
    oos_parts: list[pd.DataFrame] = []
    i = fold_start
    while i + embargo + test_days <= len(dates):
        train_end_idx = i - 1
        test_start_idx = i + embargo
        test_end_idx = min(test_start_idx + test_days - 1, len(dates) - 1)
        train_dates = dates[max(0, train_end_idx - train_days + 1) : train_end_idx + 1]
        test_dates = dates[test_start_idx : test_end_idx + 1]
        train = panel[panel["trade_date"].isin(train_dates)]
        test = panel[panel["trade_date"].isin(test_dates)]
        if len(train) < min_train_rows or test.empty:
            i += test_days
            continue
        bundle = fit_model(train, feature_cols, backend=backend)
        pred = predict_scores(bundle, test)
        chunk = test[["trade_date", "ts_code", f"fwd_{LABEL_HORIZON}d", "y_rank"]].copy()
        chunk[SCORE_ML_COL] = pred.values
        oos_parts.append(chunk)

        ics = []
        top_avgs = []
        top_hits = []
        for _, day in chunk.groupby("trade_date"):
            ic = day[SCORE_ML_COL].corr(day["y_rank"], method="spearman")
            if pd.notna(ic):
                ics.append(float(ic))
            m = _topn_metrics(day, SCORE_ML_COL, f"fwd_{LABEL_HORIZON}d", 10)
            if pd.notna(m["avg"]):
                top_avgs.append(m["avg"])
                top_hits.append(m["hit"])
        folds.append(
            {
                "train_start": str(pd.Timestamp(train_dates[0]).date()),
                "train_end": str(pd.Timestamp(train_dates[-1]).date()),
                "test_start": str(pd.Timestamp(test_dates[0]).date()),
                "test_end": str(pd.Timestamp(test_dates[-1]).date()),
                "n_train": int(len(train)),
                "n_test": int(len(test)),
                "ic_mean": float(np.mean(ics)) if ics else np.nan,
                "top10_avg_5d": float(np.mean(top_avgs)) if top_avgs else np.nan,
                "top10_hit_5d": float(np.mean(top_hits)) if top_hits else np.nan,
                "backend": bundle.backend,
            }
        )
        i += test_days

    oos = pd.concat(oos_parts, ignore_index=True) if oos_parts else pd.DataFrame()
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    if not oos.empty:
        oos.to_csv(OOS_PRED_CSV, index=False, encoding="utf-8-sig")

    # 最终模型用全部已有标签。labeled panel 已因 fwd_5d 丢掉最近 horizon 日，
    # 不必再二次禁运（否则训练止日会比可训末日再退 5 日）。
    final_end_idx = len(dates) - 1
    final_dates = dates[max(0, final_end_idx - train_days + 1) : final_end_idx + 1]
    final_train = panel[panel["trade_date"].isin(final_dates)]
    final_bundle = fit_model(final_train, feature_cols, backend=backend)
    if folds:
        final_bundle.metrics.update(
            {
                "oos_ic_mean": float(np.nanmean([f["ic_mean"] for f in folds])),
                "oos_top10_avg_5d": float(np.nanmean([f["top10_avg_5d"] for f in folds])),
                "oos_top10_hit_5d": float(np.nanmean([f["top10_hit_5d"] for f in folds])),
                "n_folds": float(len(folds)),
            }
        )
    if save_final:
        save_bundle(final_bundle)

    report = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "label_horizon": LABEL_HORIZON,
        "feature_cols": feature_cols,
        "train_days": train_days,
        "test_days": test_days,
        "embargo": embargo,
        "n_folds": len(folds),
        "folds": folds,
        "final_model": {
            "backend": final_bundle.backend,
            "train_start": final_bundle.train_start,
            "train_end": final_bundle.train_end,
            "n_train_rows": final_bundle.n_train_rows,
            "metrics": final_bundle.metrics,
            "model_path": str(MODEL_PATH) if save_final else None,
        },
    }
    _write_walkforward_md(report)
    return report


def _write_walkforward_md(report: dict[str, Any]) -> None:
    folds = report.get("folds") or []
    lines = [
        "# ML Rank Walk-Forward 报告（audit-only）",
        "",
        f"- 生成时间：{report.get('generated_at')}",
        f"- 标签：fwd_{report.get('label_horizon')}d 截面分位",
        f"- 训练窗/测试窗/禁运：{report.get('train_days')}/{report.get('test_days')}/{report.get('embargo')}",
        f"- 折数：{report.get('n_folds')}",
        f"- 特征数：{len(report.get('feature_cols') or [])}",
        "",
        "## 汇总",
        "",
    ]
    if folds:
        ic = float(np.nanmean([f["ic_mean"] for f in folds]))
        avg = float(np.nanmean([f["top10_avg_5d"] for f in folds]))
        hit = float(np.nanmean([f["top10_hit_5d"] for f in folds]))
        lines += [
            f"- OOS Spearman IC（均值）：**{ic:.4f}**",
            f"- OOS Top10 5日均收益：**{avg:.2%}**",
            f"- OOS Top10 5日胜率：**{hit:.1%}**",
            "",
            "## 分折",
            "",
            "| 训练止 | 测试起 | 测试止 | IC | Top10 5d | Hit5d |",
            "|--------|--------|--------|-----|----------|-------|",
        ]
        for f in folds:
            lines.append(
                f"| {f['train_end']} | {f['test_start']} | {f['test_end']} | "
                f"{f['ic_mean']:.4f} | {f['top10_avg_5d']:.2%} | {f['top10_hit_5d']:.1%} |"
            )
    else:
        lines.append("_无有效折。_")
    fm = report.get("final_model") or {}
    lines += [
        "",
        "## 最终模型（供 lens / paper_ab）",
        "",
        f"- backend：{fm.get('backend')}",
        f"- 训练区间：{fm.get('train_start')} → {fm.get('train_end')}",
        f"- 样本行数：{fm.get('n_train_rows')}",
        f"- 路径：`{fm.get('model_path')}`",
        "",
        "> 本模型为旁路透镜，不写回 score_v3 / PRIMARY。须经 paper_ab 验证后再考虑融合。",
        "",
    ]
    WF_REPORT_MD.write_text("\n".join(lines), encoding="utf-8")


def score_day_frame(day_df: pd.DataFrame, bundle: MlBundle | None = None) -> pd.DataFrame:
    """给单日（或多日）打分，写入 score_ml。"""
    b = bundle or load_bundle()
    out = day_df.copy()
    if b is None:
        out[SCORE_ML_COL] = np.nan
        return out
    feats = [c for c in b.feature_cols if c in out.columns]
    if len(feats) < max(8, len(b.feature_cols) // 2):
        out[SCORE_ML_COL] = np.nan
        return out
    prepared = prepare_feature_matrix(out, feats)
    for c in b.feature_cols:
        if c not in prepared.columns:
            prepared[c] = 0.5
    out[SCORE_ML_COL] = predict_scores(b, prepared).values
    return out


def fill_sector_momentum(df: pd.DataFrame) -> pd.DataFrame:
    """L2 板块动量。生产写入在 script_0a；此处给 ML 读盘兜底。"""
    from l2_sector_rotation import attach_sector_momentum

    return attach_sector_momentum(df)


def ensure_sector_ret_5d(
    day_scored: pd.DataFrame,
    prices: pd.DataFrame,
    reco_date: pd.Timestamp,
) -> pd.DataFrame:
    """score_v3 截面若丢掉 sector_ret_5d，从已写入的因子面板或 L2+ret_5d 补。"""
    out = day_scored.copy()
    out["ts_code"] = out["ts_code"].astype(str)
    if "sector_ret_5d" in out.columns and pd.to_numeric(out["sector_ret_5d"], errors="coerce").notna().any():
        return out
    day = pd.DataFrame()
    if prices is not None and not prices.empty:
        day = prices[prices["trade_date"] == pd.Timestamp(reco_date)].copy()
    if not day.empty and "sector_ret_5d" in day.columns:
        src = day[["ts_code", "sector_ret_5d"]].drop_duplicates("ts_code")
        src["ts_code"] = src["ts_code"].astype(str)
        src["sector_ret_5d"] = pd.to_numeric(src["sector_ret_5d"], errors="coerce")
        if src["sector_ret_5d"].notna().any():
            if "sector_ret_5d" in out.columns:
                out = out.drop(columns=["sector_ret_5d"])
            return out.merge(src, on="ts_code", how="left")
    snap = day if not day.empty and "ret_5d" in day.columns else out
    if snap.empty or "ret_5d" not in snap.columns:
        return out
    snap = snap.drop_duplicates("ts_code").copy()
    filled = fill_sector_momentum(snap)
    src = filled[["ts_code", "sector_ret_5d"]].drop_duplicates("ts_code")
    src["ts_code"] = src["ts_code"].astype(str)
    if "sector_ret_5d" in out.columns:
        out = out.drop(columns=["sector_ret_5d"])
    return out.merge(src, on="ts_code", how="left")


def mainline_emit(
    day: pd.DataFrame,
    *,
    score_col: str = SCORE_ML_COL,
    top_n: int = 10,
) -> tuple[bool, str | None, float | None, float | None]:
    """ML Top 板块 5 日均是否强于全池中位。弱则不满员（paper 空仓）。无前视。

    对齐 ml_rank_optimize_seq.gate_mainline：nan 或 Top≤池中位 → 跳过（False）。
    """
    if score_col not in day.columns or "sector_ret_5d" not in day.columns:
        return False, "missing_sector_or_score", None, None
    ranked = day.dropna(subset=[score_col]).nlargest(int(top_n), score_col)
    if ranked.empty:
        return False, "no_ml_scores", None, None
    top_m = float(pd.to_numeric(ranked["sector_ret_5d"], errors="coerce").mean())
    pool = float(pd.to_numeric(day["sector_ret_5d"], errors="coerce").median())
    if pd.isna(top_m) or pd.isna(pool):
        return False, "sector_nan", None if pd.isna(top_m) else top_m, None if pd.isna(pool) else pool
    ok = top_m > pool
    return ok, (None if ok else "ml_top_sector5_le_pool"), top_m, pool


def attach_score_ml(
    day_scored: pd.DataFrame,
    prices: pd.DataFrame,
    reco_date: pd.Timestamp,
    *,
    bundle: MlBundle | None = None,
) -> pd.DataFrame:
    """供 paper_ab：在已打分日截面上附着 score_ml / score_v3_ml。"""
    b = bundle if bundle is not None else load_bundle()
    out = day_scored.copy()
    if b is None:
        out[SCORE_ML_COL] = np.nan
        out[SCORE_V3_ML_COL] = np.nan
        return out

    day = prices[prices["trade_date"] == pd.Timestamp(reco_date)].copy()
    lo = pd.Timestamp(reco_date) - pd.Timedelta(days=45)
    chunk = prices[(prices["trade_date"] >= lo) & (prices["trade_date"] <= pd.Timestamp(reco_date))].copy()
    if not chunk.empty:
        chunk = _derive_liquidity_features(chunk)
        day = chunk[chunk["trade_date"] == pd.Timestamp(reco_date)].copy()
        if day.empty:
            day = chunk.iloc[0:0]
    if day.empty:
        day = out.copy()
        day["trade_date"] = pd.Timestamp(reco_date)
        day = _derive_liquidity_features(day)
    scored = score_day_frame(day, b)
    ml_map = pd.Series(
        scored[SCORE_ML_COL].to_numpy(),
        index=scored["ts_code"].astype(str),
        name=SCORE_ML_COL,
    )
    out[SCORE_ML_COL] = out["ts_code"].astype(str).map(ml_map)

    if "score_v3" in out.columns:
        v3 = pd.to_numeric(out["score_v3"], errors="coerce")
        v3_r = _cs_rank(v3)
        ml_r = pd.to_numeric(out[SCORE_ML_COL], errors="coerce")
        out[SCORE_V3_ML_COL] = V3_ML_W_V3 * v3_r.fillna(0.5) + V3_ML_W_ML * ml_r.fillna(0.5)
    else:
        out[SCORE_V3_ML_COL] = out[SCORE_ML_COL]
    return ensure_sector_ret_5d(out, prices, reco_date)


def feature_importance(bundle: MlBundle | None = None, top_n: int = 15) -> list[tuple[str, float]]:
    b = bundle or load_bundle()
    if b is None:
        return []
    model = b.model
    cols = b.feature_cols
    if hasattr(model, "feature_importances_"):
        imp = np.asarray(model.feature_importances_, dtype=float)
    elif hasattr(model, "feature_importance"):
        imp = np.asarray(model.feature_importance(importance_type="gain"), dtype=float)
    else:
        return []
    pairs = sorted(zip(cols, imp), key=lambda x: x[1], reverse=True)
    return [(c, float(v)) for c, v in pairs[:top_n]]
