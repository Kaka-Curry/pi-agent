# -*- coding: utf-8 -*-
"""paper_ab walk-forward 闸门（Phase 2 / Phase 3 共用）。"""

from __future__ import annotations

import pandas as pd

from feedback.paper_ab_engine import DAILY_CSV, ML_RANK_ARMS, _overlap_col, _pick_avg_col

GATE_WINDOW_DAYS = 10
GATE_MIN_VALID_DAYS = 5
GATE_OVERLAP_TOL = 0.25
GATE_PICK_TOL = 0.005
DEMOTE_WINDOW_DAYS = 5
DEMOTE_MIN_VALID_DAYS = 3
DEMOTE_PICK_TOL = 0.005


def load_paper_window(window_days: int = GATE_WINDOW_DAYS) -> pd.DataFrame:
    if not DAILY_CSV.exists():
        return pd.DataFrame()
    df = pd.read_csv(DAILY_CSV)
    if df.empty or "reco_date" not in df.columns:
        return pd.DataFrame()
    df["reco_date"] = pd.to_datetime(df["reco_date"])
    return df.sort_values("reco_date").tail(window_days)


def arm_window_metrics(arm: str, df: pd.DataFrame) -> dict | None:
    if df.empty:
        return None
    ov_col = _overlap_col(arm)
    pk_col = _pick_avg_col(arm)
    if pk_col not in df.columns or "pick_avg_3d_baseline" not in df.columns:
        return None
    valid = df[df[pk_col].notna() & df["pick_avg_3d_baseline"].notna()].copy()
    if valid.empty:
        return None
    bl_overlap = float(valid["overlap_oracle3_baseline"].mean())
    bl_pick = float(valid["pick_avg_3d_baseline"].mean())
    arm_overlap = float(valid[ov_col].mean()) if ov_col in valid.columns else bl_overlap
    arm_pick = float(valid[pk_col].mean())
    return {
        "valid_days": int(len(valid)),
        "baseline_overlap_avg": round(bl_overlap, 4),
        "baseline_pick_avg_3d": round(bl_pick, 6),
        "arm_overlap_avg": round(arm_overlap, 4),
        "arm_pick_avg_3d": round(arm_pick, 6),
    }


def gate_arm(
    arm: str,
    df: pd.DataFrame | None = None,
    *,
    metric: str = "auto",
    min_valid_days: int = GATE_MIN_VALID_DAYS,
) -> tuple[list[str], dict]:
    """验收 arm 是否优于 baseline。metric: overlap | pick | auto。"""
    errors: list[str] = []
    metrics: dict = {"gate_arm": arm, "metric": metric}

    if arm == "baseline":
        return errors, metrics

    if arm in ML_RANK_ARMS:
        errors.append(
            f"{arm} 历史 paper 数字含前视偏差（单一模型回填 train_end 之前的日期），"
            "已作废；walk-forward 逐日重训回填前不得晋升"
        )
        metrics["lookahead_void"] = True
        return errors, metrics

    window = df if df is not None else load_paper_window()
    if window.empty:
        errors.append("paper_ab_daily.csv 缺失或为空")
        return errors, metrics

    stats = arm_window_metrics(arm, window)
    if stats is None:
        errors.append(f"paper_ab 无法计算 {arm} 窗口指标")
        return errors, metrics

    metrics.update(stats)
    if stats["valid_days"] < min_valid_days:
        errors.append(f"walk-forward 有效日 {stats['valid_days']} < {min_valid_days}")
        return errors, metrics

    bl_overlap = stats["baseline_overlap_avg"]
    bl_pick = stats["baseline_pick_avg_3d"]
    arm_overlap = stats["arm_overlap_avg"]
    arm_pick = stats["arm_pick_avg_3d"]

    if metric == "overlap":
        if arm_overlap + GATE_OVERLAP_TOL < bl_overlap:
            errors.append(
                f"overlap 未达标：{arm} {arm_overlap:.2f} vs baseline {bl_overlap:.2f}"
            )
    elif metric == "pick":
        if arm_pick + GATE_PICK_TOL < bl_pick:
            errors.append(
                f"pick_avg_3d 未达标：{arm} {arm_pick:.4f} vs baseline {bl_pick:.4f}"
            )
    else:
        overlap_ok = arm_overlap + GATE_OVERLAP_TOL >= bl_overlap
        pick_ok = arm_pick + GATE_PICK_TOL >= bl_pick
        if not overlap_ok and not pick_ok:
            errors.append("arm 在窗口内未优于 baseline（重合与 pick_avg 均未改善）")

    return errors, metrics


def should_demote_arm(
    arm: str,
    df: pd.DataFrame | None = None,
) -> tuple[bool, dict]:
    """生产 arm 近窗 pick_avg 持续弱于 baseline → 应回 baseline。"""
    if arm == "baseline":
        return False, {"demote": False, "reason": "already baseline"}

    window = df if df is not None else load_paper_window(DEMOTE_WINDOW_DAYS)
    stats = arm_window_metrics(arm, window)
    if stats is None:
        return False, {"demote": False, "reason": "insufficient data"}

    if stats["valid_days"] < DEMOTE_MIN_VALID_DAYS:
        return False, {**stats, "demote": False, "reason": "too few valid days"}

    under = stats["arm_pick_avg_3d"] + DEMOTE_PICK_TOL < stats["baseline_pick_avg_3d"]
    return under, {
        **stats,
        "demote": under,
        "reason": "pick_avg_3d below baseline" if under else "hold",
    }
