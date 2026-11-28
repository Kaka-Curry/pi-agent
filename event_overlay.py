# -*- coding: utf-8 -*-
"""
美股事件 → A股映射叠加层。

从 data/event_mapping.json 读取事件映射表，按 intensity × decay_factor
计算每个交易日的每股 event_score，作为 α 融合公式中的 event_overlay 项。

公式：final_score = α × score_v4 + (1-α) × model_score + β × event_overlay
本模块只负责 event_score 的计算与附着，不改动主分 score_v4 本身。

产物：
  output/event_overlay_scores.csv  — 全历史每日每股 event_score
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
EVENT_MAPPING_PATH = ROOT / "data" / "event_mapping.json"
OUTPUT_PATH = ROOT / "output" / "event_overlay_scores.csv"
FACTOR_PANEL_PATH = ROOT / "data" / "input_data_with_factors.csv"

# α 融合参数（默认值；可在 scoring_config 中覆盖）
EVENT_OVERLAY_ENABLED = True
EVENT_OVERLAY_BETA = 0.15          # event_overlay 在 final_score 中的权重
EVENT_OVERLAY_ALPHA = 0.70         # 主分 score_v4 权重
EVENT_OVERLAY_GAMMA = 0.15         # model_score 权重 (1 - alpha - beta)

# 归一化：event_score 原始范围约 [-6, +6]（多事件叠加），映射到 [-1, +1]
EVENT_OVERLAY_CLIP_MAX = 6.0


def load_event_mapping(path: Path | None = None) -> dict:
    """加载事件映射表 JSON。"""
    p = path or EVENT_MAPPING_PATH
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def get_trading_dates(panel_path: Path | None = None) -> list[str]:
    """从因子面板获取交易日列表（用于 decay 的交易日计数）。"""
    p = panel_path or FACTOR_PANEL_PATH
    df = pd.read_csv(p, usecols=["trade_date"])
    dates = sorted(df["trade_date"].unique())
    return [str(d) for d in dates]


def compute_event_score_for_date(
    target_date: str,
    events: list[dict],
    trading_dates: list[str],
) -> pd.DataFrame:
    """计算某一天所有股票的 event_score。

    对每个活跃事件（event_date <= target_date <= event_date + decay_days）：
      decay_factor = 1 - (days_since_event / decay_days)   # 线性衰减
      contribution = intensity * decay_factor

    同一股票多个事件叠加，取 sum。

    Returns:
        DataFrame[ts_code, event_score, event_count, event_details]
    """
    target_ts = pd.Timestamp(target_date)
    stock_scores: dict[str, dict] = {}

    for evt in events:
        evt_date = pd.Timestamp(evt["date"])
        if evt_date > target_ts:
            continue  # 事件还没发生

        for s in evt.get("stocks", []):
            ts_code = s["ts_code"]
            intensity = float(s.get("intensity", 0))
            decay_days = int(s.get("decay_days", 5))

            if decay_days <= 0:
                continue

            # 计算交易日偏移
            days_since = (target_ts - evt_date).days
            if days_since > decay_days * 1.5:  # 宽松一点，用日历日近似
                continue

            # 线性衰减
            decay_factor = max(0.0, 1.0 - days_since / decay_days)
            if decay_factor <= 0:
                continue

            contribution = intensity * decay_factor

            if ts_code not in stock_scores:
                stock_scores[ts_code] = {
                    "event_score": 0.0,
                    "event_count": 0,
                    "event_details": [],
                }

            stock_scores[ts_code]["event_score"] += contribution
            stock_scores[ts_code]["event_count"] += 1
            stock_scores[ts_code]["event_details"].append(
                f"{evt['event_id']}({intensity:+.0f}×{decay_factor:.2f})"
            )

    if not stock_scores:
        return pd.DataFrame(columns=["ts_code", "event_score", "event_count", "event_details"])

    rows = []
    for ts_code, info in stock_scores.items():
        rows.append({
            "ts_code": ts_code,
            "event_score": round(info["event_score"], 4),
            "event_count": info["event_count"],
            "event_details": "; ".join(info["event_details"]),
        })
    return pd.DataFrame(rows)


def compute_event_overlay_panel(
    target_dates: list[str] | None = None,
    trading_dates: list[str] | None = None,
    events: list[dict] | None = None,
    candidate_codes: list[str] | None = None,
) -> pd.DataFrame:
    """计算全历史 event_overlay 面板。

    Args:
        target_dates: 要计算的日期列表；None 则用因子面板的全部交易日
        trading_dates: 交易日历；None 则从因子面板获取
        events: 事件列表；None 则从 JSON 加载
        candidate_codes: 股票池；None 则不过滤

    Returns:
        DataFrame[trade_date, ts_code, event_score, event_count, event_details]
    """
    if trading_dates is None:
        trading_dates = get_trading_dates()
    if events is None:
        events = load_event_mapping()["events"]
    if target_dates is None:
        # 只计算事件覆盖范围内的日期
        all_evt_dates = [pd.Timestamp(e["date"]) for e in events]
        min_date = min(all_evt_dates) - pd.Timedelta(days=10)
        max_date = max(all_evt_dates) + pd.Timedelta(days=30)
        target_dates = [d for d in trading_dates if min_date <= pd.Timestamp(d) <= max_date]
        last = trading_dates[-1] if trading_dates else None
        if last and last not in target_dates:
            target_dates.append(last)

    parts = []
    for dt in target_dates:
        day_df = compute_event_score_for_date(dt, events, trading_dates)
        if day_df.empty:
            continue
        day_df.insert(0, "trade_date", dt)
        parts.append(day_df)

    if not parts:
        return pd.DataFrame(columns=["trade_date", "ts_code", "event_score", "event_count", "event_details"])

    panel = pd.concat(parts, ignore_index=True)

    # 如果指定了股票池，过滤
    if candidate_codes:
        panel = panel[panel["ts_code"].isin(candidate_codes)].reset_index(drop=True)

    # 归一化到 [-1, +1]
    panel["event_score_norm"] = np.clip(
        panel["event_score"] / EVENT_OVERLAY_CLIP_MAX, -1.0, 1.0
    )

    return panel


def attach_event_overlay(
    scores_df: pd.DataFrame,
    as_of_date: str | None = None,
    *,
    events: list[dict] | None = None,
    trading_dates: list[str] | None = None,
) -> pd.DataFrame:
    """在已打分面板上附着 event_score 列。

    Args:
        scores_df: 已有 score_v4 等列的 DataFrame
        as_of_date: 指定日期；None 则从 scores_df 的 trade_date 列推断
        events: 事件列表
        trading_dates: 交易日历

    Returns:
        原 DataFrame 附加 event_score, event_score_norm, event_count 列
    """
    if events is None:
        events = load_event_mapping()["events"]
    if trading_dates is None:
        trading_dates = get_trading_dates()

    out = scores_df.copy()

    if as_of_date is None:
        if "trade_date" in out.columns:
            dates = pd.to_datetime(out["trade_date"]).dt.strftime("%Y-%m-%d").unique()
            if len(dates) == 1:
                as_of_date = dates[0]
            else:
                # 多日面板：逐日计算
                parts = []
                for dt in dates:
                    day_mask = pd.to_datetime(out["trade_date"]).dt.strftime("%Y-%m-%d") == dt
                    day_df = out[day_mask].copy()
                    day_scores = compute_event_score_for_date(dt, events, trading_dates)
                    if not day_scores.empty:
                        day_df = day_df.merge(
                            day_scores[["ts_code", "event_score", "event_count"]],
                            on="ts_code", how="left"
                        )
                    else:
                        day_df["event_score"] = 0.0
                        day_df["event_count"] = 0
                    parts.append(day_df)
                out = pd.concat(parts, ignore_index=True)
                out["event_score"] = pd.to_numeric(out.get("event_score", 0), errors="coerce").fillna(0)
                out["event_score_norm"] = np.clip(
                    pd.to_numeric(out["event_score"], errors="coerce") / EVENT_OVERLAY_CLIP_MAX,
                    -1.0, 1.0
                )
                return out

    # 单日
    day_scores = compute_event_score_for_date(as_of_date, events, trading_dates)
    if not day_scores.empty:
        out = out.merge(
            day_scores[["ts_code", "event_score", "event_count", "event_details"]],
            on="ts_code", how="left"
        )
    else:
        out["event_score"] = 0.0
        out["event_count"] = 0
        out["event_details"] = ""

    out["event_score"] = pd.to_numeric(out.get("event_score", 0), errors="coerce").fillna(0)
    out["event_count"] = pd.to_numeric(out.get("event_count", 0), errors="coerce").fillna(0).astype(int)
    out["event_score_norm"] = np.clip(
        pd.to_numeric(out["event_score"], errors="coerce") / EVENT_OVERLAY_CLIP_MAX,
        -1.0, 1.0
    )
    return out


def alpha_fusion(
    primary_score: float | pd.Series,
    model_score: float | pd.Series,
    event_score: float | pd.Series,
    *,
    alpha: float = EVENT_OVERLAY_ALPHA,
    beta: float = EVENT_OVERLAY_BETA,
    gamma: float | None = None,
) -> float | pd.Series:
    """α 融合公式：final_score = α × score_v4 + γ × model_score + β × event_score

    Args:
        primary_score: 生产主分 score_v4 (0~1)
        model_score: ML 模型分数 (0~1)
        event_score: 事件叠加分 (已归一化到 [-1, +1])
        alpha: 主分权重
        beta: event_score 权重
        gamma: model_score 权重；None 则 = 1 - alpha - beta

    Returns:
        final_score (0~1)
    """
    if gamma is None:
        gamma = 1.0 - alpha - beta
    if gamma < 0:
        gamma = 0.0
    total = alpha + gamma + beta
    alpha, gamma, beta = alpha / total, gamma / total, beta / total
    return alpha * primary_score + gamma * model_score + beta * event_score


def save_event_overlay_panel(panel: pd.DataFrame, path: Path | None = None) -> Path:
    """保存 event_overlay 面板到 CSV。"""
    p = path or OUTPUT_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    panel.to_csv(p, index=False, encoding="utf-8-sig")
    return p


def main() -> int:
    """CLI：生成全历史 event_overlay 面板。"""
    print("Loading event mapping...")
    mapping = load_event_mapping()
    events = mapping["events"]
    print(f"  Events: {len(events)}")

    print("Loading trading calendar...")
    trading_dates = get_trading_dates()
    print(f"  Trading days: {len(trading_dates)}")

    print("Computing event overlay panel...")
    panel = compute_event_overlay_panel(trading_dates=trading_dates, events=events)
    last_td = str(trading_dates[-1]) if trading_dates else ""
    panel_max = str(panel["trade_date"].max()) if not panel.empty else ""
    if last_td and panel_max < last_td:
        # 信号日若已无未衰减事件，仍写零行，避免重训左连接把末日当成「缺文件」
        day_df = compute_event_score_for_date(last_td, events, trading_dates)
        if day_df.empty:
            prev = panel[panel["trade_date"].astype(str) == panel_max]["ts_code"].unique()
            day_df = pd.DataFrame({
                "ts_code": prev,
                "event_score": 0.0,
                "event_count": 0,
                "event_details": "",
            })
        day_df.insert(0, "trade_date", last_td)
        if "event_score_norm" not in day_df.columns:
            day_df["event_score_norm"] = np.clip(
                pd.to_numeric(day_df["event_score"], errors="coerce").fillna(0)
                / EVENT_OVERLAY_CLIP_MAX,
                -1.0,
                1.0,
            )
        panel = pd.concat([panel, day_df], ignore_index=True)
        print(f"  Aligned last trading date {last_td} (prior max {panel_max})")
    print(f"  Panel rows: {len(panel)}")
    print(f"  Date range: {panel['trade_date'].min()} ~ {panel['trade_date'].max()}")
    print(f"  Unique stocks: {panel['ts_code'].nunique()}")

    if not panel.empty:
        # 统计
        active_days = panel.groupby("trade_date").size()
        print(f"  Active event days: {len(active_days)}")
        print(f"  Max stocks on a day: {active_days.max()}")
        print(f"  Mean event_score: {panel['event_score'].mean():.3f}")
        print(f"  Score range: [{panel['event_score'].min():.1f}, {panel['event_score'].max():.1f}]")

        # Top 10 最强 event_score
        top10 = panel.nlargest(10, "event_score")[
            ["trade_date", "ts_code", "event_score", "event_count", "event_details"]
        ]
        print("\n  Top 10 strongest event_score:")
        for _, r in top10.iterrows():
            print(f"    {r['trade_date']} {r['ts_code']} score={r['event_score']:+.2f} ({r['event_details']})")

    path = save_event_overlay_panel(panel)
    print(f"\nSaved to: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
