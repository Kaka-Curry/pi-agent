# -*- coding: utf-8 -*-
"""
Hermes 每日评估简报：短期实战指标 + regime + paper_ab 对照。

不修改 score_v2 主链路。供 Hermes cron --script 注入上下文，或人工复盘。

运行：
  python feedback/hermes_eval_brief.py
  python feedback/hermes_eval_brief.py --hermes   # 写文件 + stdout 输出（给 Hermes --script）
  python feedback/hermes_eval_brief.py --window 10

输出：
  output/hermes_eval_brief.json
  output/hermes_eval_brief.md
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from feedback.factor_feedback_engine import (
    attach_forward_returns,
    load_reco_logs,
    _load_prices,
)
from feedback.paper_ab_engine import (
    ARMS,
    ARM_LABELS,
    DAILY_CSV,
    PAPER_ONLY_ARMS,
    PRIMARY_5D_ARMS,
    _overlap_col,
    _pick_avg_col,
    _pick_avg_5d_col,
    _pick_hit_5d_col,
)
from feedback.production_experiment_arm import PRODUCTION_ARMS, load_active_arm_record
from feedback.reco_memory import load_memory

OUTPUT_DIR = ROOT / "output"
BRIEF_JSON = OUTPUT_DIR / "hermes_eval_brief.json"
BRIEF_MD = OUTPUT_DIR / "hermes_eval_brief.md"
SIGNAL_ALL = OUTPUT_DIR / "signal_demo_all.csv"
SIGNAL_TOP10 = OUTPUT_DIR / "signal_demo_top10.csv"
SCORE_WEIGHTS_JSON = OUTPUT_DIR / "score_v2_weights.json"

DEFAULT_WINDOW = 10
RECENT_DAYS = 2
ALLOWED_ARMS = list(PRODUCTION_ARMS)


def _pct(x: float | None, digits: int = 2) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    return f"{x * 100:.{digits}f}%"


def _num(x: float | None, digits: int = 2) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    return f"{x:.{digits}f}"


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _load_paper_daily() -> pd.DataFrame:
    if not DAILY_CSV.exists():
        return pd.DataFrame()
    df = pd.read_csv(DAILY_CSV)
    if "reco_date" in df.columns:
        df["reco_date"] = pd.to_datetime(df["reco_date"])
    return df


def _daily_reco_stats(log: pd.DataFrame) -> list[dict]:
    if log.empty or "reco_date" not in log.columns:
        return []
    df = log.copy()
    df["reco_date"] = pd.to_datetime(df["reco_date"])
    for c in ("ret_1d", "ret_3d", "ret_5d", "hit_1d", "hit_3d", "hit_5d"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")

    rows: list[dict] = []
    for rd, g in df.groupby("reco_date"):
        row = {
            "reco_date": rd.strftime("%Y-%m-%d"),
            "n": len(g),
            "hit_rate_1d": float(g["hit_1d"].mean()) if g["hit_1d"].notna().any() else None,
            "hit_rate_3d": float(g["hit_3d"].mean()) if g["hit_3d"].notna().any() else None,
            "hit_rate_5d": float(g["hit_5d"].mean()) if g["hit_5d"].notna().any() else None,
            "mean_ret_1d": float(g["ret_1d"].mean()) if g["ret_1d"].notna().any() else None,
            "mean_ret_3d": float(g["ret_3d"].mean()) if g["ret_3d"].notna().any() else None,
            "mean_ret_5d": float(g["ret_5d"].mean()) if g["ret_5d"].notna().any() else None,
        }
        rows.append(row)
    return sorted(rows, key=lambda r: r["reco_date"])


def _summarize_reco_window(daily_stats: list[dict], window: int) -> dict:
    if not daily_stats:
        return {"window_days": window, "n_days": 0}
    tail = daily_stats[-window:]
    hr3 = [r["hit_rate_3d"] for r in tail if r.get("hit_rate_3d") is not None]
    mr3 = [r["mean_ret_3d"] for r in tail if r.get("mean_ret_3d") is not None]
    hr1 = [r["hit_rate_1d"] for r in tail if r.get("hit_rate_1d") is not None]
    return {
        "window_days": window,
        "n_days": len(tail),
        "window_start": tail[0]["reco_date"],
        "window_end": tail[-1]["reco_date"],
        "hit_rate_3d_avg": float(np.mean(hr3)) if hr3 else None,
        "mean_ret_3d_avg": float(np.mean(mr3)) if mr3 else None,
        "hit_rate_1d_avg": float(np.mean(hr1)) if hr1 else None,
        "daily": tail,
    }


def _paper_ab_summary(paper: pd.DataFrame, window: int) -> dict:
    if paper.empty:
        return {"window_days": window, "n_days": 0, "arms": [], "primary_5d": []}

    sub = paper.sort_values("reco_date").tail(window)
    sub5 = sub.dropna(subset=["pick_avg_5d_baseline"], how="any")
    if sub5.empty:
        sub5 = sub
    sub3 = sub.dropna(subset=["pick_avg_3d_baseline"], how="any")
    if sub3.empty:
        sub3 = sub

    arms_out: list[dict] = []
    b_ov = float(sub3["overlap_oracle3_baseline"].mean()) if "overlap_oracle3_baseline" in sub3.columns else None
    b_p3 = float(sub3["pick_avg_3d_baseline"].mean()) if "pick_avg_3d_baseline" in sub3.columns else None
    b_p5 = float(sub5["pick_avg_5d_baseline"].mean()) if "pick_avg_5d_baseline" in sub5.columns else None
    b_h5 = (
        float(sub5["pick_hit_5d_baseline"].mean())
        if "pick_hit_5d_baseline" in sub5.columns and sub5["pick_hit_5d_baseline"].notna().any()
        else None
    )

    for arm in ARMS:
        ov_col = _overlap_col(arm)
        p3_col = _pick_avg_col(arm)
        p5_col = _pick_avg_5d_col(arm)
        h5_col = _pick_hit_5d_col(arm)
        ov = float(sub3[ov_col].mean()) if ov_col in sub3.columns and sub3[ov_col].notna().any() else None
        p3 = float(sub3[p3_col].mean()) if p3_col in sub3.columns and sub3[p3_col].notna().any() else None
        p5 = float(sub5[p5_col].mean()) if p5_col in sub5.columns and sub5[p5_col].notna().any() else None
        h5 = float(sub5[h5_col].mean()) if h5_col in sub5.columns and sub5[h5_col].notna().any() else None
        arms_out.append(
            {
                "arm": arm,
                "label": ARM_LABELS.get(arm, arm),
                "overlap_oracle3_avg": ov,
                "pick_avg_3d_avg": p3,
                "pick_avg_5d_avg": p5,
                "pick_hit_5d_avg": h5,
                "overlap_vs_baseline": (ov - b_ov) if ov is not None and b_ov is not None and arm != "baseline" else 0.0,
                "pick_avg_3d_vs_baseline": (p3 - b_p3) if p3 is not None and b_p3 is not None and arm != "baseline" else 0.0,
                "pick_avg_5d_vs_baseline": (p5 - b_p5) if p5 is not None and b_p5 is not None and arm != "baseline" else 0.0,
            }
        )

    primary_5d: list[dict] = []
    for arm in PRIMARY_5D_ARMS:
        match = next((a for a in arms_out if a["arm"] == arm), None)
        if match:
            primary_5d.append(match)

    promo = [a for a in arms_out if a["arm"] not in PAPER_ONLY_ARMS]
    ranked_overlap = sorted(
        [a for a in promo if a["overlap_oracle3_avg"] is not None],
        key=lambda x: x["overlap_oracle3_avg"],
        reverse=True,
    )
    ranked_pick3 = sorted(
        [a for a in promo if a["pick_avg_3d_avg"] is not None],
        key=lambda x: x["pick_avg_3d_avg"],
        reverse=True,
    )
    ranked_pick5 = sorted(
        [a for a in promo if a["pick_avg_5d_avg"] is not None],
        key=lambda x: x["pick_avg_5d_avg"],
        reverse=True,
    )

    return {
        "window_days": window,
        "n_days": len(sub),
        "window_start": sub["reco_date"].min().strftime("%Y-%m-%d") if len(sub) else None,
        "window_end": sub["reco_date"].max().strftime("%Y-%m-%d") if len(sub) else None,
        "baseline_overlap_avg": b_ov,
        "baseline_pick_avg_3d": b_p3,
        "baseline_pick_avg_5d": b_p5,
        "baseline_pick_hit_5d": b_h5,
        "arms": arms_out,
        "primary_5d": primary_5d,
        "best_overlap_arm": ranked_overlap[0] if ranked_overlap else None,
        "best_pick_avg_arm": ranked_pick3[0] if ranked_pick3 else None,
        "best_pick_avg_5d_arm": ranked_pick5[0] if ranked_pick5 else None,
    }


def _detect_regime(signal_all: pd.DataFrame, prices: pd.DataFrame) -> dict:
    if signal_all.empty:
        return {"label": "unknown", "reason": "无 signal_demo_all.csv"}

    latest = signal_all.copy()
    if "trade_date" in latest.columns:
        latest["trade_date"] = pd.to_datetime(latest["trade_date"])
        t0 = latest["trade_date"].max()
        latest = latest[latest["trade_date"] == t0]

    elig_col = "score_eligible_new" if "score_eligible_new" in latest.columns else "score_eligible"
    elig = latest[latest[elig_col].astype(bool)].copy() if elig_col in latest.columns else latest

    if not prices.empty and "trade_date" in prices.columns:
        prices = prices.copy()
        prices["trade_date"] = pd.to_datetime(prices["trade_date"])
        t0 = pd.to_datetime(latest["trade_date"].iloc[0]) if "trade_date" in latest.columns else prices["trade_date"].max()
        for n in (5, 10, 20):
            col = f"ret_{n}d"
            if col not in prices.columns:
                g = prices.sort_values(["ts_code", "trade_date"]).groupby("ts_code")["close"]
                prices[col] = g.pct_change(n)
        mom = prices[prices["trade_date"] == t0][["ts_code", "ret_5d", "ret_10d", "ret_20d"]]
        elig = elig.merge(mom, on="ts_code", how="left")

    for c in ("ret_5d", "ret_10d", "ret_60d", "vol_20d", "score_trend_60"):
        if c in elig.columns:
            elig[c] = pd.to_numeric(elig[c], errors="coerce")

    pool_ret5 = float(elig["ret_5d"].mean()) if "ret_5d" in elig.columns and elig["ret_5d"].notna().any() else None
    pool_ret10 = float(elig["ret_10d"].mean()) if "ret_10d" in elig.columns and elig["ret_10d"].notna().any() else None
    pool_ret60 = float(elig["ret_60d"].mean()) if "ret_60d" in elig.columns and elig["ret_60d"].notna().any() else None
    pool_vol = float(elig["vol_20d"].median()) if "vol_20d" in elig.columns and elig["vol_20d"].notna().any() else None

    top_ret60 = top_ret10 = None
    if SIGNAL_TOP10.exists():
        top = pd.read_csv(SIGNAL_TOP10)
        if not top.empty:
            if "ret_60d" not in top.columns and not signal_all.empty:
                sa = signal_all.copy()
                if "trade_date" in sa.columns:
                    sa["trade_date"] = pd.to_datetime(sa["trade_date"])
                    t0 = (
                        pd.to_datetime(top["trade_date"].iloc[0])
                        if "trade_date" in top.columns
                        else sa["trade_date"].max()
                    )
                    sa = sa[sa["trade_date"] == t0]
                if "ret_60d" in sa.columns:
                    top = top.merge(sa[["ts_code", "ret_60d"]], on="ts_code", how="left")
            top["ret_60d"] = pd.to_numeric(top.get("ret_60d"), errors="coerce")
            if not prices.empty and "ret_10d" not in top.columns:
                t0 = pd.to_datetime(top["trade_date"].iloc[0]) if "trade_date" in top.columns else None
                if t0 is not None:
                    mom = prices[prices["trade_date"] == t0][["ts_code", "ret_10d"]]
                    top = top.merge(mom, on="ts_code", how="left")
            top["ret_10d"] = pd.to_numeric(top.get("ret_10d"), errors="coerce")
            if top["ret_60d"].notna().any():
                top_ret60 = float(top["ret_60d"].mean())
            if top["ret_10d"].notna().any():
                top_ret10 = float(top["ret_10d"].mean())

    label = "neutral"
    reasons: list[str] = []

    if pool_ret5 is not None and pool_ret5 > 0.02 and pool_ret10 is not None and pool_ret10 > pool_ret5:
        label = "launch"
        reasons.append("池内 5/10 日动量偏强，偏启动/加速段")
    elif pool_ret5 is not None and pool_ret5 < -0.01 and (pool_ret60 or 0) < 0.05:
        label = "chop"
        reasons.append("池内短期收益弱、中期动量不高，偏震荡")
    elif top_ret60 is not None and top_ret60 > 0.5 and pool_ret5 is not None and pool_ret5 > 0:
        label = "trend"
        reasons.append("Top10 高 ret_60 且池内短期为正，偏趋势延续")
    else:
        reasons.append("未触发 launch/trend/chop 强信号，标为 neutral")

    if top_ret10 is not None and top_ret60 is not None and top_ret10 > top_ret60 * 0.15:
        reasons.append("Top10 的 10 日动量相对 60 日更强 → 短线龙头风格")

    return {
        "label": label,
        "reasons": reasons,
        "pool_ret_5d": pool_ret5,
        "pool_ret_10d": pool_ret10,
        "pool_ret_60d": pool_ret60,
        "pool_vol_20d_median": pool_vol,
        "top10_mean_ret_60d": top_ret60,
        "top10_mean_ret_10d": top_ret10,
        "trade_date": str(latest["trade_date"].iloc[0].date()) if "trade_date" in latest.columns and len(latest) else None,
    }


def _memory_contradiction(memory: dict, recent_stats: dict) -> dict:
    adj = memory.get("adjustments") or {}
    stance = adj.get("stance", "neutral")
    w_hr3 = (memory.get("weekly_window") or {}).get("hit_rate_3d")
    recent_hr3 = recent_stats.get("hit_rate_3d_avg")

    contradictions: list[str] = []
    if stance == "aggressive" and recent_hr3 is not None and recent_hr3 < 0.45:
        contradictions.append(
            f"记忆姿态=aggressive，但近 {RECENT_DAYS} 日 3 日胜率仅 {_pct(recent_hr3)}"
        )
    if stance == "defensive" and recent_hr3 is not None and recent_hr3 >= 0.6:
        contradictions.append(
            f"记忆姿态=defensive，但近 {RECENT_DAYS} 日 3 日胜率 {_pct(recent_hr3)} 偏强"
        )
    if w_hr3 is not None and recent_hr3 is not None and abs(w_hr3 - recent_hr3) >= 0.25:
        contradictions.append(
            f"reco_memory 窗口胜率 {_pct(w_hr3)} vs 近 {RECENT_DAYS} 日 {_pct(recent_hr3)} 背离"
        )

    return {
        "stance": stance,
        "stance_label": adj.get("stance_label"),
        "factor_trust": adj.get("factor_trust") or [],
        "factor_distrust": adj.get("factor_distrust") or [],
        "contradictions": contradictions,
    }


def _current_weights() -> dict:
    data = _load_json(SCORE_WEIGHTS_JSON)
    return {
        "weights": data.get("weights") or {},
        "cta": data.get("cta") or {},
        "stance": data.get("stance"),
        "updated_at": data.get("updated_at"),
    }


def _factor_feedback(memory: dict) -> list[dict]:
    rows = memory.get("weekly_factors") or []
    return [
        {
            "factor": row.get("factor_name"),
            "direction": row.get("direction_tag_recent"),
            "confidence": row.get("confidence_tag"),
            "spread_ret_3d": row.get("spread_ret_3d"),
            "spread_zscore": row.get("factor_bucket_spread_zscore"),
        }
        for row in rows
    ]


def build_brief(window: int = DEFAULT_WINDOW) -> dict:
    log = load_reco_logs()
    if not log.empty and ("ret_3d" not in log.columns or pd.to_numeric(log["ret_3d"], errors="coerce").isna().all()):
        log = attach_forward_returns(log, _load_prices())

    daily_stats = _daily_reco_stats(log)
    window_stats = _summarize_reco_window(daily_stats, window)
    recent_stats = _summarize_reco_window(daily_stats, RECENT_DAYS)

    paper = _load_paper_daily()
    paper_summary = _paper_ab_summary(paper, window)

    signal_all = pd.read_csv(SIGNAL_ALL) if SIGNAL_ALL.exists() else pd.DataFrame()
    prices = _load_prices()
    regime = _detect_regime(signal_all, prices)

    memory = load_memory()
    contradiction = _memory_contradiction(memory, recent_stats)

    latest_paper_day = None
    if not paper.empty:
        last = paper.sort_values("reco_date").iloc[-1]
        latest_paper_day = {
            "reco_date": pd.Timestamp(last["reco_date"]).strftime("%Y-%m-%d"),
            "baseline_overlap_3d": float(last["overlap_oracle3_baseline"])
            if pd.notna(last.get("overlap_oracle3_baseline"))
            else None,
            "baseline_pick_avg_3d": float(last["pick_avg_3d_baseline"])
            if pd.notna(last.get("pick_avg_3d_baseline"))
            else None,
            "baseline_pick_avg_5d": float(last["pick_avg_5d_baseline"])
            if pd.notna(last.get("pick_avg_5d_baseline"))
            else None,
            "baseline_pick_hit_5d": float(last["pick_hit_5d_baseline"])
            if pd.notna(last.get("pick_hit_5d_baseline"))
            else None,
            "experiment_v3_macd_pick_avg_5d": float(last["pick_avg_5d_experiment_v3_macd"])
            if pd.notna(last.get("pick_avg_5d_experiment_v3_macd"))
            else None,
            "oracle_avg_3d": float(last["oracle_avg_3d"]) if pd.notna(last.get("oracle_avg_3d")) else None,
            "pool_avg_3d": float(last["pool_avg_3d"]) if pd.notna(last.get("pool_avg_3d")) else None,
        }

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "project_root": str(ROOT),
        "window_days": window,
        "regime": regime,
        "reco_performance": {
            "log_rows": len(log),
            "window": window_stats,
            "recent_2d": recent_stats,
        },
        "paper_ab": paper_summary,
        "latest_paper_day": latest_paper_day,
        "memory_contradiction": contradiction,
        "factor_feedback": _factor_feedback(memory),
        "current_weights": _current_weights(),
        "active_production_arm": load_active_arm_record(),
        "allowed_mutation": {
            "experiment_arms": ALLOWED_ARMS,
            "weight_keys": ["trend", "pullback", "vol", "ram"],
            "cta_keys": ["enabled", "blend_weight", "sharpe_min", "require_backtest"],
            "max_weight_delta_per_day": 0.10,
            "forbidden_paths": ["scoring.py", "scoring_config.py"],
        },
        "outputs_for_hermes": {
            "daily_review": str(OUTPUT_DIR / "hermes_daily_review.md"),
            "proposal_dir": str(OUTPUT_DIR / "hermes_proposals"),
            "system_prompt": str(ROOT / "prompts" / "hermes_optimizer_system.md"),
        },
    }


def format_markdown(brief: dict) -> str:
    regime = brief.get("regime") or {}
    w = brief.get("reco_performance", {}).get("window") or {}
    r2 = brief.get("reco_performance", {}).get("recent_2d") or {}
    paper = brief.get("paper_ab") or {}
    mem = brief.get("memory_contradiction") or {}
    weights = brief.get("current_weights") or {}
    latest = brief.get("latest_paper_day") or {}

    lines = [
        "# Hermes 每日评估简报",
        "",
        f"> 生成：{brief.get('generated_at')} | 窗口 {brief.get('window_days')} 个推荐日",
        "",
        "## 1. 市场 Regime",
        "",
        f"- **标签**：`{regime.get('label', 'unknown')}`",
        f"- **截面日**：{regime.get('trade_date', '—')}",
        f"- 池均 5 日：{_pct(regime.get('pool_ret_5d'))} | 10 日：{_pct(regime.get('pool_ret_10d'))} | 60 日：{_pct(regime.get('pool_ret_60d'))}",
        f"- Top10 均 ret_60：{_pct(regime.get('top10_mean_ret_60d'))} | ret_10：{_pct(regime.get('top10_mean_ret_10d'))}",
    ]
    for reason in regime.get("reasons") or []:
        lines.append(f"- {reason}")

    lines.extend(
        [
            "",
            "## 2. 推荐实战（Top10 事后）",
            "",
            f"### 近 {w.get('window_days', '—')} 日",
            f"- 区间：{w.get('window_start', '—')} ~ {w.get('window_end', '—')}（{w.get('n_days', 0)} 天）",
            f"- 均 3 日胜率：{_pct(w.get('hit_rate_3d_avg'))} | 均 3 日收益：{_pct(w.get('mean_ret_3d_avg'))}",
            "",
            f"### 近 {RECENT_DAYS} 日（短期）",
            f"- 均 3 日胜率：{_pct(r2.get('hit_rate_3d_avg'))} | 均 3 日收益：{_pct(r2.get('mean_ret_3d_avg'))}",
            "",
            "### 逐日",
            "",
            "| 推荐日 | 条数 | 3日胜率 | 均3日收益 |",
            "|--------|------|---------|-----------|",
        ]
    )
    for row in (w.get("daily") or [])[-8:]:
        lines.append(
            f"| {row.get('reco_date')} | {row.get('n')} | "
            f"{_pct(row.get('hit_rate_3d'), 1)} | {_pct(row.get('mean_ret_3d'))} |"
        )

    lines.extend(
        [
            "",
            "## 3. Paper AB（主轨 5 日 + 3 日对照）",
            "",
            f"- 窗口：{paper.get('window_start', '—')} ~ {paper.get('window_end', '—')}",
            f"- **主轨 5 日** baseline：pick_5d {_pct(paper.get('baseline_pick_avg_5d'))} | hit_5d {_pct(paper.get('baseline_pick_hit_5d'), 1)}",
            "",
            "| arm | 均 pick 5d | vs baseline | hit 5d | 均 pick 3d（对照） |",
            "|-----|------------|-------------|--------|-------------------|",
        ]
    )
    for arm in paper.get("primary_5d") or []:
        lines.append(
            f"| {arm.get('label')} | {_pct(arm.get('pick_avg_5d_avg'))} | "
            f"{_pct(arm.get('pick_avg_5d_vs_baseline')) if arm.get('pick_avg_5d_vs_baseline') is not None else '—'} | "
            f"{_pct(arm.get('pick_hit_5d_avg'), 1) if arm.get('pick_hit_5d_avg') is not None else '—'} | "
            f"{_pct(arm.get('pick_avg_3d_avg'))} |"
        )

    best_p5 = paper.get("best_pick_avg_5d_arm") or {}
    best_ov = paper.get("best_overlap_arm") or {}
    lines.extend(
        [
            "",
            f"- **5 日收益最佳**：{best_p5.get('label', '—')}（{_pct(best_p5.get('pick_avg_5d_avg'))}）",
            f"- **3 日对照 / 重合最佳**：{best_ov.get('label', '—')}（重合 {_num(best_ov.get('overlap_oracle3_avg'))}/10）",
            "",
            "### 全轨 3 日（次要）",
            "",
            f"- baseline 均重合：{_num(paper.get('baseline_overlap_avg'))}/10 | 均 pick 3d：{_pct(paper.get('baseline_pick_avg_3d'))}",
            "",
            "| arm | 均重合/10 | vs baseline | 均 pick 3d | vs baseline |",
            "|-----|-----------|-------------|------------|-------------|",
        ]
    )
    for arm in paper.get("arms") or []:
        lines.append(
            f"| {arm.get('label')} | {_num(arm.get('overlap_oracle3_avg'))} | "
            f"{arm.get('overlap_vs_baseline', 0):+.2f} | {_pct(arm.get('pick_avg_3d_avg'))} | "
            f"{_pct(arm.get('pick_avg_3d_vs_baseline')) if arm.get('pick_avg_3d_vs_baseline') is not None else '—'} |"
        )

    if latest:
        lines.extend(
            [
                "",
                f"### 最新推荐日 {latest.get('reco_date')}",
                f"- **5 日主轨** baseline pick：{_pct(latest.get('baseline_pick_avg_5d'))} | v3+macd：{_pct(latest.get('experiment_v3_macd_pick_avg_5d'))}",
                f"- 3 日对照 baseline 重合：{_num(latest.get('baseline_overlap_3d'))}/10 | pick 3d：{_pct(latest.get('baseline_pick_avg_3d'))}",
                f"- oracle 均 3d：{_pct(latest.get('oracle_avg_3d'))} | 池均 3d：{_pct(latest.get('pool_avg_3d'))}",
            ]
        )

    lines.extend(
        [
            "",
            "## 4. 记忆系统矛盾点",
            "",
            f"- 姿态：**{mem.get('stance_label') or mem.get('stance') or '—'}**",
            f"- 信任因子：{', '.join(mem.get('factor_trust') or []) or '—'}",
            f"- 失效因子：{', '.join(mem.get('factor_distrust') or []) or '—'}",
        ]
    )
    for c in mem.get("contradictions") or []:
        lines.append(f"- ⚠ {c}")
    if not mem.get("contradictions"):
        lines.append("- （无明显矛盾）")

    arm = brief.get("active_production_arm") or {}
    lines.extend(
        [
            "",
            "## 5. 当前生产旋钮",
            "",
            f"- 生产实验轨：**{arm.get('arm', 'baseline')}**"
            + (f" (`{arm.get('experiment_mode')}`)" if arm.get("experiment_mode") else ""),
            f"- score_v2 权重：{json.dumps(weights.get('weights') or {}, ensure_ascii=False)}",
            f"- CTA：{json.dumps(weights.get('cta') or {}, ensure_ascii=False)}",
            f"- 更新时间：{weights.get('updated_at', '—')}",
            "",
            "## 6. Hermes 任务提示",
            "",
            "请结合以上数据写 `output/hermes_daily_review.md`；若需调参，按",
            "`prompts/hermes_optimizer_system.md` 的 JSON schema 写提案到",
            "`output/hermes_proposals/YYYY-MM-DD.json`（Phase 2 由 hermes_apply_proposal 闸门写入）。",
        ]
    )
    return "\n".join(lines) + "\n"


def write_brief(brief: dict, md: str) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    BRIEF_JSON.write_text(json.dumps(brief, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    BRIEF_MD.write_text(md, encoding="utf-8")
    print(f"已写入: {BRIEF_JSON}")
    print(f"已写入: {BRIEF_MD}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Hermes 每日评估简报")
    parser.add_argument("--window", type=int, default=DEFAULT_WINDOW, help="统计窗口（推荐日数）")
    parser.add_argument(
        "--hermes",
        action="store_true",
        help="Hermes --script 模式：写文件并将 Markdown 打印到 stdout",
    )
    args = parser.parse_args()

    brief = build_brief(window=args.window)
    md = format_markdown(brief)
    write_brief(brief, md)

    if args.hermes:
        print("\n=== HERMES_EVAL_BRIEF_START ===\n")
        print(md)
        print("=== HERMES_EVAL_BRIEF_END ===\n")
        print(f"SYSTEM_PROMPT_PATH={ROOT / 'prompts' / 'hermes_optimizer_system.md'}")


if __name__ == "__main__":
    main()
