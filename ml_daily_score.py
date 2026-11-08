# -*- coding: utf-8 -*-
"""
ML 每日跑分模块：在 signal_demo 运行后自动附着 ML 预测分和融合分。

流程：
  1. 确保技术指标（MACD_Trend/AO/Aroon）已计算 → input_data_enriched.csv
  2. 确保事件叠加分已计算 → event_overlay_scores.csv
  3. 加载训练好的 LightGBM 模型
  4. 对当日截面做截面分位标准化 + 交互特征
  5. 生成 ml_pred（ML 预测排名）
  6. 计算 final_score = α × primary_rank(score_v4) + γ × ml_pred_rank
  7. 附着到 signal_demo_all.csv / signal_demo_top10.csv

可通过 scoring_config.py 的 ML_MODEL_FUSION_ENABLED 开关控制。
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring_config import (
    ML_MODEL_FUSION_ENABLED,
    ML_MODEL_ALPHA,
    ML_MODEL_GAMMA,
    ML_MODEL_ENRICHED_CSV,
    ML_MODEL_PATH,
    TECH_INDICATORS_ENABLED,
    TECH_INDICATOR_COLS,
    TECH_INDICATOR_ENRICHED_CSV,
    EVENT_OVERLAY_ENABLED,
    EVENT_OVERLAY_OUTPUT_PATH,
    EVENT_OVERLAY_MAPPING_PATH,
    PRIMARY_SCORE_COL,
    PRIMARY_RANK_COL,
    OVERBOUGHT_FILTER_ENABLED,
    OVERBOUGHT_5D_DANGER_THRESHOLD,
    OVERBOUGHT_5D_WARNING_THRESHOLD,
    OVERBOUGHT_10D_DANGER_THRESHOLD,
    REBALANCE_FREQ_MAX_WEEKLY,
    REBALANCE_TIMING_NOTE,
    L2_FACTOR_WARM,
)
from candidate_score_table import (
    _bool,
    _f,
    _pct,
    overbought_tag,
    setup_flag,
    write_candidate_scoreboard_md,
)
from phase_label import phase_zh
import logging

# ── 特征定义（与 phase2_analysis.py / paper_ab_v2.py 保持一致）──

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
TECH_FEATURES = ["macd_trend", "ao", "aroon_osc"]
EVENT_FEATURES = ["event_score", "event_score_norm", "event_count"]
INTERACTION_FEATURES = [
    "ret_5d_x_vol_ratio",
    "bias_ma20_x_close_loc",
    "macd_trend_x_aroon",
    "ao_x_vol_60d",
]

ALL_FEATURES = BASE_FEATURES + TECH_FEATURES + EVENT_FEATURES + INTERACTION_FEATURES


def _cs_rank(s: pd.Series) -> pd.Series:
    return s.rank(method="average", pct=True)


def _ensure_technical_indicators() -> Path:
    """确保 input_data_enriched.csv 存在且包含最新交易日数据。"""
    enriched_path = ROOT / TECH_INDICATOR_ENRICHED_CSV
    input_path = ROOT / "data" / "input_data_with_factors.csv"

    if not input_path.exists():
        print("[ML] input_data_with_factors.csv not found — skip")
        return enriched_path

    # 检查是否需要更新
    need_recompute = False
    if not enriched_path.exists():
        need_recompute = True
    else:
        try:
            enriched_df = pd.read_csv(enriched_path, usecols=["trade_date"])
            enriched_df["trade_date"] = pd.to_datetime(enriched_df["trade_date"])
            input_df = pd.read_csv(input_path, usecols=["trade_date"])
            input_df["trade_date"] = pd.to_datetime(input_df["trade_date"])
            if enriched_df["trade_date"].max() < input_df["trade_date"].max():
                need_recompute = True
            # 检查列是否存在
            enriched_cols = pd.read_csv(enriched_path, nrows=0).columns.tolist()
            for col in TECH_INDICATOR_COLS:
                if col not in enriched_cols:
                    need_recompute = True
                    break
        except Exception:
            need_recompute = True

    if need_recompute:
        print("[ML] Recomputing technical indicators...")
        from add_technical_indicators import main as run_add_tech
        run_add_tech()

    return enriched_path


def _ensure_event_overlay() -> Path:
    """确保 event_overlay_scores.csv 存在且包含最新交易日数据。"""
    evt_path = ROOT / EVENT_OVERLAY_OUTPUT_PATH
    signal_path = ROOT / "output" / "signal_demo_all.csv"

    need_recompute = False
    if not evt_path.exists():
        need_recompute = True
    else:
        try:
            evt_df = pd.read_csv(evt_path, usecols=["trade_date"])
            evt_df["trade_date"] = pd.to_datetime(evt_df["trade_date"].astype(str))
            if signal_path.exists():
                sig_df = pd.read_csv(signal_path, usecols=["trade_date"])
                sig_date = pd.to_datetime(sig_df["trade_date"].iloc[0])
                if evt_df["trade_date"].max() < sig_date:
                    need_recompute = True
        except Exception:
            need_recompute = True

    if need_recompute:
        print("[ML] Recomputing event overlay scores...")
        from event_overlay import compute_event_overlay_panel
        evt = compute_event_overlay_panel()
        evt_path.parent.mkdir(parents=True, exist_ok=True)
        evt.to_csv(evt_path, index=False, encoding="utf-8-sig")

    return evt_path


def _load_and_prepare_features() -> pd.DataFrame:
    """加载增强因子面板 + 事件叠加 + 交互特征，返回含 ALL_FEATURES 的 DataFrame。"""
    enriched_path = _ensure_technical_indicators()
    evt_path = _ensure_event_overlay()

    # 加载因子面板
    df = pd.read_csv(enriched_path)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)

    # 过滤到候选池
    from universe import filter_candidate_pool

    n_before = len(df)
    df = filter_candidate_pool(df)
    if len(df) < n_before:
        print(f"[ml_daily_score] 候选池过滤：{n_before} → {len(df)} 行")

    # 合并事件叠加分
    evt = pd.read_csv(evt_path)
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

    # 添加交互特征
    df["ret_5d_x_vol_ratio"] = pd.to_numeric(df["ret_5d"], errors="coerce") * pd.to_numeric(df["vol_ratio_5_20"], errors="coerce")
    df["bias_ma20_x_close_loc"] = pd.to_numeric(df["bias_ma20"], errors="coerce") * pd.to_numeric(df["close_loc"], errors="coerce")
    df["macd_trend_x_aroon"] = pd.to_numeric(df["macd_trend"], errors="coerce") * pd.to_numeric(df["aroon_osc"], errors="coerce") / 100.0
    df["ao_x_vol_60d"] = pd.to_numeric(df["ao"], errors="coerce") * pd.to_numeric(df["vol_60d"], errors="coerce")

    return df


def _cs_rank_normalize_latest_day(df: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    """对最新交易日做截面分位标准化。"""
    latest_date = df["trade_date"].max()
    latest = df[df["trade_date"] == latest_date].copy()

    for c in features:
        if c in latest.columns:
            latest[c] = pd.to_numeric(latest[c], errors="coerce")
            latest[c] = latest[c].rank(method="average", pct=True)
            latest[c] = latest[c].fillna(0.5)
        else:
            latest[c] = 0.5
            print(f"  [ML] Warning: feature '{c}' not in data — using 0.5")

    return latest


def _load_model() -> dict | None:
    """加载训练好的 LightGBM 模型。"""
    import joblib

    model_path = ROOT / ML_MODEL_PATH
    if model_path.is_file():
        bundle = joblib.load(model_path)
        return bundle

    # 回退到 v1 模型
    v1_path = ROOT / "output" / "models" / "shap_lgbm_model.joblib"
    if v1_path.is_file():
        print(f"[ML] v2 model not found, using v1: {v1_path}")
        bundle = joblib.load(v1_path)
        return bundle

    print(f"[ML] No trained model found at {model_path} — skip ML scoring")
    return None


def run_ml_daily_score(l1_snapshot=None, l2_snapshot=None) -> bool:
    """主入口：在 signal_demo 运行后附着 ML 预测分和融合分。

    参数：
        l1_snapshot: L1大盘择时快照(MarketTimingSnapshot)，可选。
                     传入时会在HTML报告中显示L1状态卡片和仓位建议。
        l2_snapshot: L2板块轮动快照(SectorRotationSnapshot)，可选。
                     传入时会在HTML报告中显示L2板块温度和因子。

    ⚠️ **铁律 92：不要把 None 当默认值用**。None ⇒ `l1_factor`/`l2_sector_factor`
    写 **NaN**（可见的「不知道」），而不是 1.0。1.0 是 BULL/WARM 的合法乘数，
    写进去会与「真的没有体制调制」无法区分 ⇒ 体制调制被静默抹平。
    独立入口请用 `main()`（它会显式加载落盘快照）；主链用
    `daily_core.py`（它现算并传快照）。任何新调用方都必须显式提供快照。
    """
    if not ML_MODEL_FUSION_ENABLED:
        print("[ML] ML_MODEL_FUSION_ENABLED=False — skip ML daily scoring")
        return False

    signal_path = ROOT / "output" / "signal_demo_all.csv"
    if not signal_path.exists():
        print("[ML] signal_demo_all.csv not found — skip")
        return False

    # 1. 加载 signal_demo_all.csv（当日截面）
    signal_df = pd.read_csv(signal_path)
    signal_df["trade_date"] = pd.to_datetime(signal_df["trade_date"].astype(str))
    latest_date = signal_df["trade_date"].max()
    signal_latest = signal_df[signal_df["trade_date"] == latest_date].copy()
    signal_latest["ts_code"] = signal_latest["ts_code"].astype(str)
    print(f"\n[ML] Latest signal date: {latest_date.date()}, {len(signal_latest)} stocks")

    # 删除可能残留的旧 ML 列（避免合并冲突）
    ml_attach_cols = ["ml_pred", "ml_rank", "final_score", "final_rank", "primary_rank", "v3_rank",
                      "overlay_conf", "h60_rank", "h60_pred"]
    for col in ml_attach_cols:
        if col in signal_latest.columns:
            signal_latest = signal_latest.drop(columns=[col])
    for col in ml_attach_cols:
        if col in signal_df.columns:
            signal_df = signal_df.drop(columns=[col])

    # 2. 加载模型
    model_bundle = _load_model()
    if model_bundle is None:
        return False
    model = model_bundle["model"]
    train_features = model_bundle.get("features", ALL_FEATURES)
    train_end = model_bundle.get("train_end", "unknown")
    print(f"[ML] Model loaded. Trained up to: {train_end}, features: {len(train_features)}")

    # 3. 准备特征
    df = _load_and_prepare_features()
    latest_features = _cs_rank_normalize_latest_day(df, train_features)
    latest_features = latest_features.sort_values("ts_code").reset_index(drop=True)
    signal_latest = signal_latest.sort_values("ts_code").reset_index(drop=True)

    # 4. 直接在 latest_features 上预测（避免列名冲突）
    #    然后把 ml_pred/ml_rank 合并回 signal_latest
    feature_matrix = latest_features[train_features].to_numpy(dtype=float)
    feature_matrix = np.nan_to_num(feature_matrix, nan=0.5)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ml_pred = model.predict(feature_matrix)
    latest_features["ml_pred"] = ml_pred
    latest_features["ml_rank"] = latest_features["ml_pred"].rank(method="average", pct=True)

    # 5. 合并预测结果回 signal_latest（只取需要的列，避免冲突）
    #    若 signal_demo_all.csv 缺 ret_5d/ret_10d（历史列裁剪），从增强面板补上，
    #    避免 HTML 报告 5日涨幅 全部显示 +0.0%
    ml_cols = ["ts_code", "ml_pred", "ml_rank"]
    for _c in ("ret_5d", "ret_10d"):
        if _c not in signal_latest.columns and _c in latest_features.columns:
            ml_cols.append(_c)
    ml_cols = latest_features[ml_cols].copy()
    merged = signal_latest.merge(ml_cols, on="ts_code", how="left")

    # 6. 计算 final_score = α × primary_rank(score_v4) + γ × ml_rank
    if PRIMARY_SCORE_COL in merged.columns:
        merged["primary_rank"] = pd.to_numeric(merged[PRIMARY_SCORE_COL], errors="coerce").rank(method="average", pct=True)
    else:
        merged["primary_rank"] = 0.5
    merged["v3_rank"] = merged["primary_rank"]  # deprecated alias

    merged["final_score"] = (
        ML_MODEL_ALPHA * merged["primary_rank"]
        + ML_MODEL_GAMMA * merged["ml_rank"]
    )
    merged["final_rank"] = merged["final_score"].rank(method="average", pct=True)

    # L1×L2 调制：adjusted_score = L1_position × L2_sector × final_score
    # ★ 铁律 92：快照缺失时**不得**退化为 1.0。
    #   1.0 恰是 BULL 的 position_factor 与 WARM 的板块因子 —— 是**语义完全合法的正常值**，
    #   事后无法与「真的没有体制调制」区分。2026-09-15 实测：独立入口（不传快照）把主链
    #   算好的 L1=0.5×L2 调制静默抹平，全池 193 只中 166 只排序改变、最大位移 34 位。
    #   因此缺失一律写 NaN（可见的「不知道」），并出声。
    if l1_snapshot is None:
        print(
            "[SILENT-FAIL] 未传入 L1 快照 ⇒ l1_factor 写 NaN（禁止用 1.0 冒充："
            "1.0 是 BULL 的合法乘数，写进去无法与真实值区分）"
        )
        l1_factor = np.nan
    else:
        l1_factor = float(l1_snapshot.position_factor)

    # 计算每只股票的L2板块因子
    if l2_snapshot is None:
        print(
            "[SILENT-FAIL] 未传入 L2 快照 ⇒ l2_sector_factor 写 NaN（禁止用 1.0 冒充："
            "板块倾斜 HOT+15%/COLD-30% 会被静默取消）"
        )
        merged["l2_sector_factor"] = np.nan
    else:
        try:
            from l2_sector_rotation import get_sector_factor, _build_sector_map, FACTOR_WARM
            sector_map = _build_sector_map()
            merged["l2_sector_factor"] = merged["ts_code"].map(
                lambda c: get_sector_factor(c, l2_snapshot)
            )
            _miss = merged["l2_sector_factor"].isna()
            if _miss.any():
                # 板块映射缺口（新增票未收录）——不是「中性」，须出声
                print(
                    f"[SILENT-FAIL] {int(_miss.sum())} 只未取到 L2 因子（板块映射缺口，"
                    f"成员未收录）⇒ 按 WARM={FACTOR_WARM} 计"
                )
                merged["l2_sector_factor"] = merged["l2_sector_factor"].fillna(FACTOR_WARM)
        except Exception as exc:
            logging.warning(
                "[SILENT-FAIL] L2 板块因子计算失败，写 NaN（板块倾斜不明，禁止用 1.0 冒充）: %s", exc
            )
            merged["l2_sector_factor"] = np.nan

    merged["l1_factor"] = l1_factor
    merged["adjusted_score"] = (
        l1_factor
        * merged["l2_sector_factor"]
        * merged["final_score"]
    )
    merged["adjusted_rank"] = merged["adjusted_score"].rank(method="average", pct=True)

    # (ii) H60+MID overlay 接入：给 H5 入选票加趋势置信（只加不减）
    try:
        from ml_overlay_h60mid import compute_overlay as _compute_overlay
        h5_top_n = 30
        h5_sel = set(merged.nlargest(h5_top_n, "final_rank")["ts_code"])
        _ov = _compute_overlay(latest_date, h5_sel, h5_top_n=h5_top_n)
        merged = merged.merge(_ov, on="ts_code", how="left")
        merged["overlay_conf"] = merged["overlay_conf"].fillna("OFF")
        merged["h60_rank"] = merged["h60_rank"].fillna(np.nan)
    except Exception as _e:
        print(f"[ML] overlay_conf skipped: {_e}")
        merged["overlay_conf"] = "OFF"
        merged["h60_rank"] = np.nan

    # 7. 附着到 signal_demo_all.csv
    # 只附着新列，不覆盖原有数据
    attach_cols = ["ml_pred", "ml_rank", "final_score", "final_rank",
                   "l1_factor", "l2_sector_factor", "adjusted_score", "adjusted_rank",
                   "overlay_conf", "h60_rank"]
    for col in attach_cols:
        if col not in signal_df.columns:
            if col == "overlay_conf":
                signal_df[col] = "OFF"  # 字符串列，避免写入字符串时报 dtype 错
            else:
                signal_df[col] = np.nan

    # 更新当日数据
    latest_idx = signal_df["trade_date"] == latest_date
    signal_latest_sorted = merged.set_index("ts_code")
    signal_codes = signal_df.loc[latest_idx, "ts_code"].values
    for col in attach_cols:
        signal_df.loc[latest_idx, col] = signal_df.loc[latest_idx, "ts_code"].map(
            merged.set_index("ts_code")[col]
        ).values

    signal_df.to_csv(signal_path, index=False, encoding="utf-8-sig")
    print(f"[ML] Attached {attach_cols} to signal_demo_all.csv")

    # 8. 同时更新 top10 CSV（用 final_rank 重新排序）
    top10_path = ROOT / "output" / "signal_demo_top10.csv"
    if top10_path.exists():
        top10 = pd.read_csv(top10_path)
        top10["trade_date"] = pd.to_datetime(top10["trade_date"].astype(str))
        top10_latest = top10[top10["trade_date"] == latest_date].copy()
        if not top10_latest.empty:
            # 附着 ML 列
            for col in attach_cols:
                top10_latest[col] = top10_latest["ts_code"].map(
                    merged.set_index("ts_code")[col]
                )
            # 保存回 top10
            top10 = top10[top10["trade_date"] != latest_date]
            top10 = pd.concat([top10, top10_latest], ignore_index=True)
            top10.to_csv(top10_path, index=False, encoding="utf-8-sig")
            print(f"[ML] Updated signal_demo_top10.csv with ML columns")

    # 确保 name 列存在（若 signal_demo 无 name 则从 universe 补）
    if "name" not in merged.columns or merged["name"].isna().all():
        try:
            from universe import STOCK_NAME_MAP
            merged["name"] = merged["ts_code"].map(STOCK_NAME_MAP).fillna("")
        except Exception as exc:
            logging.warning("[SILENT-FAIL] STOCK_NAME_MAP 导入失败，name 置空: %s", exc)
            merged["name"] = ""
    else:
        merged["name"] = merged["name"].fillna("")

    # 9. 输出 ML Top10 对比报告
    _print_ml_comparison(merged, latest_date)
    try:
        md_path = write_candidate_scoreboard_md(merged, latest_date)
        print(f"[ML] Candidate recap: {md_path}")
    except Exception as exc:
        print(f"[ML] Candidate recap skipped: {exc}")

    # 10. 生成每日 ML 对比 HTML（传入L1/L2快照）
    _generate_daily_ml_html(merged, latest_date, train_end, l1_snapshot=l1_snapshot, l2_snapshot=l2_snapshot)

    return True


def _fmt_candidate_line(i: int, r: pd.Series, *, kind: str) -> str:
    """控制台一行：收/1d/elig/旗 + v3/ml/final。"""
    elig = "Y" if _bool(r.get("score_eligible_rank")) else "N"
    flag = setup_flag(r)
    ob = overbought_tag(r.get("ret_5d")) if OVERBOUGHT_FILTER_ENABLED else ""
    ob_s = f" [{ob}]" if ob else ""
    close = _f(r.get("close"), 2)
    r1 = _pct(r.get("ret_1d"))
    v3 = _f(r.get(PRIMARY_SCORE_COL))
    ml = _f(r.get("ml_rank"))
    fin = _f(r.get("final_score"))
    code = str(r.get("ts_code", ""))
    name = str(r.get("name", "") or "")
    ph = phase_zh(code)
    if kind == "v3":
        head = f"v3={v3}  ml={ml}  final={fin}"
    elif kind == "ml":
        head = f"ml={ml}  v3={v3}  final={fin}"
    else:
        head = f"final={fin}  v3={v3}  ml={ml}"
    return (
        f"    {i:>2}. {code:<12s} {name:<8s} {ph:<8s}  {head}  "
        f"close={close}  1d={r1}  elig={elig}  {flag}{ob_s}"
    )


def _print_ml_comparison(df: pd.DataFrame, latest_date) -> None:
    """打印 ML vs score_v4 主分 Top10 对比。"""
    print(f"\n{'='*70}")
    print(f"ML Daily Score Report — {latest_date.date()}")
    print(f"{'='*70}")

    # score_v4 Top10
    v3_top = df.nlargest(10, PRIMARY_SCORE_COL) if PRIMARY_SCORE_COL in df.columns else pd.DataFrame()
    ml_top = df.nlargest(10, "ml_rank")
    final_top = df.nlargest(10, "final_rank")

    print(f"\n  score_v4 Top10:")
    if not v3_top.empty:
        for i, (_, r) in enumerate(v3_top.iterrows(), 1):
            print(_fmt_candidate_line(i, r, kind="v3"))

    print(f"\n  ML Model Top10:")
    for i, (_, r) in enumerate(ml_top.iterrows(), 1):
        print(_fmt_candidate_line(i, r, kind="ml"))

    print(f"\n  Final Score (α={ML_MODEL_ALPHA}×primary_rank + γ={ML_MODEL_GAMMA}×ml_rank) Top10:")
    for i, (_, r) in enumerate(final_top.iterrows(), 1):
        print(_fmt_candidate_line(i, r, kind="final"))

    # 重叠分析
    if not v3_top.empty:
        overlap = len(set(v3_top["ts_code"]) & set(ml_top["ts_code"]))
        overlap_final_v3 = len(set(final_top["ts_code"]) & set(v3_top["ts_code"]))
        overlap_final_ml = len(set(final_top["ts_code"]) & set(ml_top["ts_code"]))
        print(f"\n  Overlap: primary∩ml={overlap}/10  final∩primary={overlap_final_v3}/10  final∩ml={overlap_final_ml}/10")
        new_picks = set(ml_top["ts_code"]) - set(v3_top["ts_code"])
        if new_picks:
            print(f"  ML-only picks (not in primary Top10): {', '.join(sorted(new_picks))}")


def _get_overbought_tag(ret_5d: float, ret_10d: float = 0) -> str:
    """根据5日/10日涨幅返回超涨标记HTML。"""
    if not OVERBOUGHT_FILTER_ENABLED:
        return ""
    try:
        r5 = float(ret_5d) if pd.notna(ret_5d) else 0
        r10 = float(ret_10d) if pd.notna(ret_10d) else 0
    except (ValueError, TypeError):
        return ""
    if r5 > OVERBOUGHT_5D_DANGER_THRESHOLD or r10 > OVERBOUGHT_10D_DANGER_THRESHOLD:
        return '<span class="tag tag-danger">超涨</span>'
    if r5 > OVERBOUGHT_5D_WARNING_THRESHOLD:
        return '<span class="tag tag-warning">警戒</span>'
    return '<span class="tag tag-safe">安全</span>'


def _generate_l1_banner_html(l1_snap) -> str:
    """生成L1大盘择时状态卡片HTML。"""
    if l1_snap is None:
        return ""

    state_colors = {
        "BULL": ("#1D9E75", "#E1F5EE", "🟢"),
        "NEUTRAL": ("#BA7517", "#FAEEDA", "🟡"),
        "BEAR": ("#D85A30", "#FAECE7", "🟠"),
        "CRASH": ("#A32D2D", "#FCEBEB", "🔴"),
    }
    color, bg, emoji = state_colors.get(l1_snap.state, ("#5F5E5A", "#F1EFE8", "⚪"))

    # 指标条
    def _mini_bar(score, label):
        pct = max(0, min(100, score))
        bc = "#1D9E75" if pct >= 70 else "#BA7517" if pct >= 50 else "#D85A30" if pct >= 30 else "#A32D2D"
        return f"""<div style="flex:1;min-width:120px">
            <div style="display:flex;justify-content:space-between;font-size:11px;color:#666;margin-bottom:2px">
                <span>{label}</span><span style="font-weight:600;color:#333">{score:.0f}</span>
            </div>
            <div style="height:6px;background:#E8E8E8;border-radius:3px;overflow:hidden">
                <div style="height:100%;width:{pct}%;background:{bc};border-radius:3px"></div>
            </div>
        </div>"""

    warnings_html = ""
    if l1_snap.warnings:
        items = "".join(f"<li>{w}</li>" for w in l1_snap.warnings)
        warnings_html = f"""<div style="margin-top:8px;padding:8px 12px;background:#FCEBEB;border-radius:6px;border:1px solid #F09595">
            <ul style="margin:0;padding-left:18px;font-size:11px;color:#791F1F">{items}</ul>
        </div>"""

    return f"""
<div style="background:{bg};border:1px solid {color};border-radius:10px;padding:16px;margin:15px 0">
    <div style="display:flex;justify-content:space-between;align-items:center">
        <div>
            <span style="font-size:20px">{emoji}</span>
            <span style="font-size:20px;font-weight:700;color:{color};margin-left:4px">{l1_snap.state}</span>
            <span style="font-size:14px;color:#666;margin-left:8px">评分 {l1_snap.composite_score:.1f}/100</span>
        </div>
        <div style="text-align:right">
            <span style="font-size:20px;font-weight:700;color:{color}">仓位 {l1_snap.position_factor:.0%}</span>
        </div>
    </div>
    <div style="font-size:12px;color:#555;margin-top:6px">{l1_snap.position_advice}</div>
    <div style="display:flex;gap:12px;margin-top:12px">
        {_mini_bar(l1_snap.trend_score, "趋势30%")}
        {_mini_bar(l1_snap.volume_score, "量能25%")}
        {_mini_bar(l1_snap.breadth_score, "宽度25%")}
        {_mini_bar(l1_snap.leverage_score, "杠杆10%")}
        {_mini_bar(l1_snap.foreign_score, "外资10%")}
    </div>
    {warnings_html}
</div>"""


def _generate_l2_banner_html(l2_snap) -> str:
    """生成L2板块轮动状态卡片HTML。"""
    if l2_snap is None or not l2_snap.sectors:
        return ""

    label_colors = {
        "HOT": "#D85A30",
        "WARM": "#BA7517",
        "COOL": "#5F7FA8",
        "COLD": "#1D9E75",
    }

    rows = ""
    for s in l2_snap.sectors:
        color = label_colors.get(s.label, "#5F5E5A")
        ret_color = "#D85A30" if s.ret_5d > 0 else "#1D9E75" if s.ret_5d < 0 else "#5F5E5A"
        rows += f"""<div style="display:flex;align-items:center;gap:8px;padding:4px 0;border-bottom:1px solid #eee">
            <span style="display:inline-block;width:40px;text-align:center;padding:2px 4px;border-radius:3px;background:{color}20;color:{color};font-size:10px;font-weight:700">{s.label}</span>
            <span style="font-size:12px;font-weight:600;color:#333;min-width:60px">{s.name}</span>
            <span style="font-size:11px;color:#666">{s.member_count}只</span>
            <span style="font-size:11px;color:{ret_color};margin-left:auto">{s.ret_5d:+.2%}</span>
            <span style="font-size:11px;color:#888;margin-left:8px">×{s.factor:.2f}</span>
        </div>"""

    hot_str = ", ".join(l2_snap.hot_sectors) if l2_snap.hot_sectors else "无"
    cold_str = ", ".join(l2_snap.cold_sectors) if l2_snap.cold_sectors else "无"

    return f"""
<div style="background:white;border:1px solid #E0E0E0;border-radius:10px;padding:14px;margin:10px 0">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
        <span style="font-size:14px;font-weight:600;color:#333">L2 板块轮动</span>
        <span style="font-size:11px;color:#888">{l2_snap.trade_date}</span>
    </div>
    <div style="font-size:11px;color:#666;margin-bottom:8px">
        <span style="color:#D85A30;font-weight:600">HOT: {hot_str}</span>
        <span style="margin:0 8px">|</span>
        <span style="color:#1D9E75;font-weight:600">COLD: {cold_str}</span>
    </div>
    {rows}
</div>"""


def _generate_daily_ml_html(df: pd.DataFrame, latest_date, train_end: str, l1_snapshot=None, l2_snapshot=None) -> None:
    """生成每日 ML 对比 HTML 报告。"""
    output_dir = ROOT / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    v3_top = df.nlargest(10, PRIMARY_SCORE_COL) if PRIMARY_SCORE_COL in df.columns else pd.DataFrame()
    ml_top = df.nlargest(10, "ml_rank")
    final_top = df.nlargest(10, "final_rank")
    adjusted_top = df.nlargest(10, "adjusted_rank") if "adjusted_rank" in df.columns else final_top

    def _table_html(top_df: pd.DataFrame, title: str, sort_col: str) -> str:
        rows = ""
        for i, (_, r) in enumerate(top_df.iterrows(), 1):
            code = r["ts_code"]
            name = r.get("name", "") or ""
            v3_s = r.get(PRIMARY_SCORE_COL, 0)
            ml_r = r.get("ml_rank", 0)
            ml_p = r.get("ml_pred", 0)
            final_s = r.get("final_score", 0)
            final_r = r.get("final_rank", 0)
            ret5 = r.get("ret_5d", 0)
            ret10 = r.get("ret_10d", 0)
            ob_tag = _get_overbought_tag(ret5, ret10)
            try:
                ret5_pct = f"{float(ret5)*100:+.1f}%" if pd.notna(ret5) else "—"
            except (ValueError, TypeError):
                ret5_pct = "—"
            close = _f(r.get("close"), 2)
            r1 = _pct(r.get("ret_1d"))
            elig = "是" if _bool(r.get("score_eligible_rank")) else "否"
            flag = setup_flag(r)
            ph = phase_zh(str(code))
            rows += f"""<tr><td>{i}</td><td>{code}</td><td class="name">{name}</td>
            <td>{ph}</td><td>{close}</td><td>{r1}</td><td>{elig}</td><td>{flag}</td>
            <td>{v3_s:.3f}</td><td>{ml_r:.3f}</td><td>{ml_p:.4f}</td>
            <td>{final_s:.3f}</td><td>{final_r:.3f}</td>
            <td>{ret5_pct}</td><td>{ob_tag}</td></tr>"""
        return f"""<h2>{title}</h2>
        <table><thead><tr><th>#</th><th>代码</th><th>名称</th><th>阶段</th><th>收</th><th>1d</th><th>elig</th><th>旗</th><th>score_v3</th><th>ml_rank</th><th>ml_pred</th><th>final_score</th><th>final_rank</th><th>5日涨幅</th><th>超涨标记</th></tr></thead>
        <tbody>{rows}</tbody></table>"""

    def _adjusted_table_html(top_df: pd.DataFrame) -> str:
        """L1×L2调制后的Top10表格。"""
        rows = ""
        for i, (_, r) in enumerate(top_df.iterrows(), 1):
            code = r["ts_code"]
            name = r.get("name", "") or ""
            v3_s = r.get(PRIMARY_SCORE_COL, 0)
            ml_r = r.get("ml_rank", 0)
            final_s = r.get("final_score", 0)
            adj_s = r.get("adjusted_score", 0)
            adj_r = r.get("adjusted_rank", 0)
            l1_f = r.get("l1_factor", 1.0)
            l2_f = r.get("l2_sector_factor", 1.0)
            ret5 = r.get("ret_5d", 0)
            ob_tag = _get_overbought_tag(ret5, r.get("ret_10d", 0))
            try:
                ret5_pct = f"{float(ret5)*100:+.1f}%" if pd.notna(ret5) else "—"
            except (ValueError, TypeError):
                ret5_pct = "—"
            # L2因子颜色（NaN = 快照缺失，须显式显示为「未知」而非中性）
            if pd.isna(l2_f):
                l2_txt = '<span style="color:#FF4444">未知</span>'
                l1_txt = '<span style="color:#FF4444">N/A</span>'
            else:
                l2_color = "#D85A30" if l2_f > 1 else "#1D9E75" if l2_f < 1 else "#888"
                l2_txt = f'<span style="color:{l2_color}">×{l2_f:.2f}</span>'
                l1_txt = f"{l1_f:.0%}" if pd.notna(l1_f) else '<span style="color:#FF4444">N/A</span>'
            rows += f"""<tr><td>{i}</td><td>{code}</td><td class="name">{name}</td>
            <td>{v3_s:.3f}</td><td>{ml_r:.3f}</td><td>{final_s:.3f}</td>
            <td><b style="color:#FF4444">{adj_s:.3f}</b></td><td>{adj_r:.3f}</td>
            <td>{l1_txt}</td><td>{l2_txt}</td>
            <td>{ret5_pct}</td><td>{ob_tag}</td></tr>"""
        return f"""<h2>L1×L2 调制 Top10（最终推荐）</h2>
        <table><thead><tr><th>#</th><th>代码</th><th>名称</th><th>score_v3</th><th>ml_rank</th><th>final_score</th><th>adjusted_score</th><th>adjusted_rank</th><th>L1仓位</th><th>L2板块</th><th>5日涨幅</th><th>超涨</th></tr></thead>
        <tbody>{rows}</tbody></table>"""

    overlap_v3_ml = len(set(v3_top["ts_code"]) & set(ml_top["ts_code"])) if not v3_top.empty else 0
    overlap_f_v3 = len(set(final_top["ts_code"]) & set(v3_top["ts_code"])) if not v3_top.empty else 0
    overlap_f_ml = len(set(final_top["ts_code"]) & set(ml_top["ts_code"]))

    # 超涨统计
    danger_count = 0
    warning_count = 0
    for _, r in final_top.iterrows():
        r5 = float(r.get("ret_5d", 0) or 0)
        r10 = float(r.get("ret_10d", 0) or 0)
        if r5 > OVERBOUGHT_5D_DANGER_THRESHOLD or r10 > OVERBOUGHT_10D_DANGER_THRESHOLD:
            danger_count += 1
        elif r5 > OVERBOUGHT_5D_WARNING_THRESHOLD:
            warning_count += 1
    safe_count = 10 - danger_count - warning_count

    # L1大盘择时卡片
    l1_banner = _generate_l1_banner_html(l1_snapshot)

    # L2板块轮动卡片
    l2_banner = _generate_l2_banner_html(l2_snapshot)

    # L1仓位风险提示
    l1_alert = ""
    if l1_snapshot and l1_snapshot.state in ("BEAR", "CRASH"):
        l1_alert = f"""<div class="alert" style="background:#FCEBEB;border-color:#E24B4A">
<strong>⚠️ L1大盘风险提示：</strong>当前{l1_snapshot.state}状态，建议仓位≤{l1_snapshot.position_factor:.0%}。
今日Top10仅供参考，实际操作请优先减仓弱势标的，不追涨。
</div>"""
    elif l1_snapshot and l1_snapshot.state == "NEUTRAL":
        l1_alert = f"""<div class="alert">
<strong>L1大盘提示：</strong>当前NEUTRAL状态，建议仓位{l1_snapshot.position_factor:.0%}。可正常选股但新开仓需谨慎。
</div>"""

    _l1_info = f"{l1_snapshot.state}({l1_snapshot.composite_score:.1f})" if l1_snapshot else "N/A"

    html = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ML每日跑分 — {latest_date.date()}</title>
<style>
body {{ font-family:-apple-system,"PingFang SC",sans-serif; background:#f5f5f5; margin:0; padding:20px; color:#333; }}
.container {{ max-width:1100px; margin:0 auto; }}
h1 {{ font-size:24px; margin-bottom:5px; }}
h2 {{ font-size:18px; margin-top:30px; border-bottom:2px solid #FF4444; padding-bottom:5px; }}
.summary {{ display:grid; grid-template-columns:1fr 1fr 1fr 1fr; gap:15px; margin:15px 0; }}
.card {{ background:white; padding:15px 20px; border-radius:8px; box-shadow:0 1px 3px rgba(0,0,0,0.1); text-align:center; }}
.card .value {{ font-size:24px; font-weight:700; color:#FF4444; }}
.card .label {{ font-size:11px; color:#888; margin-top:4px; }}
table {{ width:100%; border-collapse:collapse; background:white; border-radius:8px; overflow:hidden; box-shadow:0 1px 3px rgba(0,0,0,0.1); margin-bottom:20px; }}
th {{ background:#333; color:white; padding:8px; text-align:left; font-size:12px; }}
td {{ padding:6px 10px; border-bottom:1px solid #eee; font-size:12px; }}
td.name {{ font-weight:600; color:#333; white-space:nowrap; }}
tr:hover {{ background:#fff5f5; }}
.formula {{ background:#f0f0f0; padding:10px 15px; border-radius:5px; font-family:monospace; margin:10px 0; font-size:13px; }}
.note {{ font-size:12px; color:#999; margin-top:20px; }}
.tag {{ display:inline-block; padding:1px 6px; border-radius:3px; font-size:11px; font-weight:600; }}
.tag-danger {{ background:#FFEBEB; color:#C62828; }}
.tag-warning {{ background:#FFF3E0; color:#E65100; }}
.tag-safe {{ background:#E8F5E9; color:#2E7D32; }}
.alert {{ background:#FFF3E0; border:1px solid #FFB74D; border-radius:8px; padding:12px 16px; margin:15px 0; font-size:13px; }}
.alert strong {{ color:#E65100; }}
</style></head><body><div class="container">
<h1>ML 每日跑分报告 — {latest_date.date()}</h1>
{l1_banner}
{l2_banner}
{l1_alert}
<div class="formula">final_score = {ML_MODEL_ALPHA} × primary_rank(score_v4) + {ML_MODEL_GAMMA} × ml_rank</div>
<div class="formula">模型训练截至: {train_end} · 特征数: {len(train_features)}</div>
<div class="summary">
<div class="card"><div class="value">{len(df)}</div><div class="label">当日股票数</div></div>
<div class="card"><div class="value">{overlap_v3_ml}/10</div><div class="label">v3 ∩ ML 重叠</div></div>
<div class="card"><div class="value">{overlap_f_v3}/10</div><div class="label">Final ∩ v3 重叠</div></div>
<div class="card"><div class="value">{overlap_f_ml}/10</div><div class="label">Final ∩ ML 重叠</div></div>
</div>
<div class="alert">
<strong>操作节奏提醒：</strong>{REBALANCE_TIMING_NOTE}<br>
建议调仓频率：一周最多{REBALANCE_FREQ_MAX_WEEKLY}次。每日跑分是监控信号，不是操作指令。<br>
Final Top10 超涨统计 — <span class="tag tag-danger">严重超涨 {danger_count}只</span> <span class="tag tag-warning">警戒 {warning_count}只</span> <span class="tag tag-safe">安全 {safe_count}只</span>
</div>
{_table_html(v3_top, "score_v4 Top10", PRIMARY_SCORE_COL)}
{_table_html(ml_top, "ML Model Top10", "ml_rank")}
{_table_html(final_top, "Final Score Top10 (α×primary_rank + γ×ml_rank)", "final_rank")}
{_adjusted_table_html(adjusted_top)}
{_overlay_html_block(df, latest_date)}
<p class="note">生成: {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')} · 涨红跌绿 · α={ML_MODEL_ALPHA} γ={ML_MODEL_GAMMA} · 超涨过滤: {'ON' if OVERBOUGHT_FILTER_ENABLED else 'OFF'} · L1: {_l1_info}</p>
</div></body></html>"""

    html_path = output_dir / f"ml_daily_score_{latest_date.strftime('%Y%m%d')}.html"
    html_path.write_text(html, encoding="utf-8")
    print(f"[ML] HTML report: {html_path}")


# 模块级变量（供 _generate_daily_ml_html 引用）
train_features = ALL_FEATURES


def _overlay_html_block(merged: pd.DataFrame, latest_date) -> str:
    """生成 (ii) H60+MID 趋势置信层区块。"""
    _conf = merged.get("overlay_conf", pd.Series(["OFF"] * len(merged)))
    n_strong = int((_conf == "STRONG").sum())
    n_h5only = int((_conf == "H5_ONLY").sum())
    strong = merged[merged.get("overlay_conf", "OFF") == "STRONG"].nlargest(15, "final_rank")
    rows = ""
    for _, r in strong.iterrows():
        rows += f"""<tr><td>{r['ts_code']}</td><td class="name">{r.get('name','')}</td>
        <td>{r.get('final_rank',0):.3f}</td><td>{r.get('h60_rank',0):.3f}</td></tr>"""
    if strong.empty:
        body = ('<div class="alert"><strong>本日 regime 关闭，或全部 H5 入选票未获 STRONG 确认'
                ' — overlay 不参与决策（只加不减）。</strong></div>')
    else:
        body = (f'<table><thead><tr><th>代码</th><th>名称</th><th>final_rank</th>'
                f'<th>h60_rank</th></tr></thead><tbody>{rows}</tbody></table>')
    return f"""<h2>(ii) H60+MID 趋势置信层</h2>
<div class="alert"><strong>只加不减：</strong>overlay 仅给 H5 入选票打
<span class="tag tag-danger">STRONG</span>（regime 上行 + H60 同向）/
<span class="tag tag-warning">H5_ONLY</span>（regime 上行但 H60 未确认）/
OFF（regime 关闭或不在 H5 入选）。不新增入选、不改阈值。
今日 STRONG={n_strong} · H5_ONLY={n_h5only}</div>
{body}"""


def _norm_date(s) -> str:
    """把 2026-09-14 / 20260914 / 2026/09/14 统一成 8 位数字，便于比较。"""
    return "".join(ch for ch in str(s) if ch.isdigit())[:8]


def _resolve_snapshots(as_of) -> tuple[object | None, object | None]:
    """独立入口专用：从**落盘快照**读回 L1/L2，并做数据日一致性校验。

    为什么必须这样：`run_ml_daily_score()` 的默认参数是 None，而 None 会让
    `l1_factor` / `l2_sector_factor` 落到「合法值」1.0，把主链算好的体制调制
    静默抹平（**铁律 92**）。独立入口自己 `assess_*()` 重算是错误做法 ——
    那会顺带重写快照、且可能与主链数据日不一致。

    返回 (l1 | None, l2 | None)；unusable 的那个为 None，并在 stdout 出声。
    """
    from l1_market_timing import load_snapshot as _l1_load
    from l2_sector_rotation import load_snapshot as _l2_load

    want = _norm_date(as_of)
    out: list = []
    for name, loader in (("L1", _l1_load), ("L2", _l2_load)):
        snap = loader()
        if snap is None:
            # loader 已经打过 [SILENT-FAIL]，这里补一句后果
            print(f"[SILENT-FAIL] {name} 快照不可用 ⇒ 本次不写 {name} 派生列")
            out.append(None)
            continue
        got = _norm_date(getattr(snap, "trade_date", ""))
        if not want or not got:
            print(
                f"[SILENT-FAIL] {name} 快照数据日无法比对"
                f"（快照={getattr(snap, 'trade_date', '')!r} / 信号={as_of!r}）⇒ 作废"
            )
            out.append(None)
            continue
        if got != want:
            print(
                f"[SILENT-FAIL] {name} 快照数据日 {got} ≠ 信号数据日 {want} ⇒ 作废"
                f"（跨日混用会把不同交易日的体制调制乘到当日票上）"
            )
            out.append(None)
            continue
        out.append(snap)
    return out[0], out[1]


def main() -> int:
    """独立运行入口（16:30 自动化步骤 7 等）。

    ★ 铁律 92：必须**显式**把 L1/L2 快照传进去。
    以前这里是无参 `run_ml_daily_score()` ⇒ l1_factor/l2_sector_factor 恒为 1.0，
    与主链（`daily_core.py:507-508` 传了快照）产出**同名不同值**的
    `signal_demo_all.csv` / `signal_demo_top10.csv`，每天 16:30→18:00 一次 1.74× 锯齿。
    """
    import argparse

    ap = argparse.ArgumentParser(description="ML 每日跑分（独立入口）")
    ap.add_argument(
        "--allow-missing-snapshots",
        action="store_true",
        help="快照不可用时仍继续（L1/L2 派生列写 NaN）。默认拒绝执行，避免静默抹平体制调制。",
    )
    args, _unknown = ap.parse_known_args()

    # 信号数据日 = 本入口要对齐的那一天
    signal_path = ROOT / "output" / "signal_demo_all.csv"
    as_of = ""
    if signal_path.exists():
        try:
            _s = pd.read_csv(signal_path, usecols=["trade_date"])
            as_of = _s["trade_date"].astype(str).max()
        except Exception as exc:
            print(f"[SILENT-FAIL] 无法读取信号数据日（{signal_path.name}）: {exc}")
    else:
        print(f"[SILENT-FAIL] 信号文件不存在: {signal_path}")

    l1_snap, l2_snap = _resolve_snapshots(as_of)
    print(
        f"[ML] 独立入口快照: 信号数据日={as_of or 'N/A'} | "
        f"L1={'OK' if l1_snap else 'MISSING'} | L2={'OK' if l2_snap else 'MISSING'}"
    )

    if (l1_snap is None or l2_snap is None) and not args.allow_missing_snapshots:
        print(
            "[SILENT-FAIL] 快照不齐 ⇒ 拒绝执行（不写任何 CSV）。\n"
            "    理由：本入口会原地重写 signal_demo_all.csv / signal_demo_top10.csv，"
            "用缺失快照写出的 adjusted_score 是「合法但错误」的数字，事后无法归因。\n"
            "    处理：先跑主链（run_daily_decision.sh）生成快照；"
            "确需强行跑请加 --allow-missing-snapshots（派生列将写 NaN）。"
        )
        return 1

    success = run_ml_daily_score(l1_snapshot=l1_snap, l2_snapshot=l2_snap)
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
