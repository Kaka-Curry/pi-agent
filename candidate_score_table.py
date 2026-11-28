# -*- coding: utf-8 -*-
"""候选复盘表：v4 / ml / final 基本列。audit-only，不写回主分 score_v4。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from scoring_config import (
    ML_MODEL_ALPHA,
    ML_MODEL_GAMMA,
    OVERBOUGHT_5D_DANGER_THRESHOLD,
    OVERBOUGHT_5D_WARNING_THRESHOLD,
    PRIMARY_SCORE_COL,
)
from phase_label import phase_zh

ROOT = Path(__file__).resolve().parent
SCOREBOARD_EXTRA_COLS = [
    "ts_code",
    "name",
    "close",
    "ret_1d",
    "ret_5d",
    "score_eligible_rank",
    PRIMARY_SCORE_COL,
    "ml_rank",
    "final_score",
    "final_rank",
    "v3_lead_chase",
    "v3_accel_setup",
    "v3_prewave_setup",
    "v3_lead_setup",
]


def merge_scoreboard_cols(left: pd.DataFrame, right: pd.DataFrame) -> pd.DataFrame:
    """把 close/1d/elig/旗/v3/ml/final 接到发出表上。"""
    if left.empty or right.empty or "ts_code" not in left.columns:
        return left
    cols = [c for c in SCOREBOARD_EXTRA_COLS if c in right.columns]
    extra = right[cols].drop_duplicates("ts_code")
    return left.merge(extra, on="ts_code", how="left", suffixes=("", "_all"))


def _weight_scan_section() -> str:
    """细网格结论。缺文件则跳过。不改 ML_MODEL_ALPHA/GAMMA。"""
    p = ROOT / "output" / "ml_weight_scan_fine.csv"
    if not p.is_file():
        return ""
    try:
        fine = pd.read_csv(p)
    except (OSError, ValueError):
        return ""
    all_w = fine[fine["window"] == "all"] if "window" in fine.columns else fine
    if all_w.empty or "w" not in all_w.columns:
        return ""
    cur = all_w[all_w["w"].round(2) == 0.35]
    best = all_w.sort_values("excess_bp", ascending=False).head(1)
    cur_bp = _f(cur["excess_bp"].iloc[0], 1) if not cur.empty else "—"
    best_w = _f(best["w"].iloc[0], 2) if not best.empty else "—"
    best_bp = _f(best["excess_bp"].iloc[0], 1) if not best.empty else "—"
    d40 = all_w[all_w["w"].round(2) == 0.40]
    t40 = "—"
    dlt = "—"
    if not d40.empty:
        t40 = _f(d40["delta_t"].iloc[0], 2)
        dlt = _f(d40["delta_vs_035_bp"].iloc[0], 1)
    return "\n".join(
        [
            "## 融合权重",
            "",
            f"`final = {ML_MODEL_ALPHA}×v3_rank + {ML_MODEL_GAMMA}×ml_rank`（百分位，不是 raw v3）。"
            f"walk-forward 40d：γ=0.35 超额 {cur_bp} bp/期；点估计最优 γ={best_w}（{best_bp} bp）。"
            f"γ=0.40 vs 0.35：Δ {dlt} bp，t={t40}。"
            "闸门要 |t|≥1.96 才改权，维持 0.65/0.35。Final 是 overlay，不是买单。",
            "",
        ]
    )


def _f(v: Any, nd: int = 3) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "—"
    if pd.isna(x):
        return "—"
    return f"{x:.{nd}f}"


def _pct(v: Any) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "—"
    if pd.isna(x):
        return "—"
    return f"{x:+.2%}"


def _bool(v: Any) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in {"1", "true", "yes", "t"}
    if pd.isna(v):
        return False
    return bool(v)


def setup_flag(row: pd.Series) -> str:
    bits = []
    if _bool(row.get("v3_lead_chase")):
        bits.append("追")
    if _bool(row.get("v3_accel_setup")):
        bits.append("放量")
    if _bool(row.get("v3_prewave_setup")):
        bits.append("浪前")
    if _bool(row.get("v3_lead_setup")):
        bits.append("缩量")
    return ",".join(bits) or "—"


def overbought_tag(ret_5d: Any) -> str:
    try:
        x = float(ret_5d)
    except (TypeError, ValueError):
        return ""
    if pd.isna(x):
        return ""
    if x > OVERBOUGHT_5D_DANGER_THRESHOLD:
        return "超涨"
    if x > OVERBOUGHT_5D_WARNING_THRESHOLD:
        return "警戒"
    return ""


def scoreboard_table(df: pd.DataFrame, n: int = 10) -> str:
    """|# 代码 名称 收 1d elig 旗 v3 ml final 5d 标记|"""
    lines = [
        "| # | 代码 | 名称 | 阶段 | 收 | 1d | elig | 旗 | v3 | ml | final | 5d | 标记 |",
        "|--:|------|------|------|---:|---:|:----:|----|---:|---:|------:|---:|------|",
    ]
    for i, (_, r) in enumerate(df.head(n).iterrows(), 1):
        elig = "是" if _bool(r.get("score_eligible_rank")) else "否"
        close = _f(r.get("close"), 2)
        code = str(r.get("ts_code", ""))
        lines.append(
            f"| {i} | {code} | {r.get('name','')} | {phase_zh(code)} | {close} | "
            f"{_pct(r.get('ret_1d'))} | {elig} | {setup_flag(r)} | "
            f"{_f(r.get(PRIMARY_SCORE_COL))} | {_f(r.get('ml_rank'))} | "
            f"{_f(r.get('final_score'))} | {_pct(r.get('ret_5d'))} | "
            f"{overbought_tag(r.get('ret_5d')) or '—'} |"
        )
    return "\n".join(lines)


def write_candidate_scoreboard_md(
    df: pd.DataFrame,
    asof: str | datetime,
    path: Path | None = None,
) -> Path:
    """三张 raw Top10 + 生产发出对照。不写回主分 score_v4。"""
    d = pd.Timestamp(asof)
    out = path or (ROOT / "output" / "recap" / f"candidate_ml_{d.strftime('%Y%m%d')}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    src = df.copy()
    if "trade_date" in src.columns:
        src["_d"] = pd.to_datetime(src["trade_date"], errors="coerce")
        src = src[src["_d"] == d]
    v3_top = src.nlargest(10, PRIMARY_SCORE_COL) if PRIMARY_SCORE_COL in src.columns else src.head(0)
    ml_top = src.nlargest(10, "ml_rank") if "ml_rank" in src.columns else src.head(0)
    final_top = src.nlargest(10, "final_rank") if "final_rank" in src.columns else src.head(0)
    emit_path = ROOT / "output" / "signal_demo_top10.csv"
    emit_tbl = ""
    if emit_path.is_file():
        emit = pd.read_csv(emit_path)
        emit["trade_date"] = pd.to_datetime(emit["trade_date"].astype(str), errors="coerce")
        emit = emit[emit["trade_date"] == d]
        if not emit.empty and "ts_code" in src.columns:
            emit = merge_scoreboard_cols(emit, src)
            emit_tbl = scoreboard_table(emit, n=len(emit))
    ov_v3_ml = "—"
    ov_f_v3 = "—"
    ov_f_ml = "—"
    if not v3_top.empty and not ml_top.empty:
        ov_v3_ml = str(len(set(v3_top["ts_code"]) & set(ml_top["ts_code"])))
        ov_f_v3 = str(len(set(final_top["ts_code"]) & set(v3_top["ts_code"])))
        ov_f_ml = str(len(set(final_top["ts_code"]) & set(ml_top["ts_code"])))
    body = "\n".join(
        [
            f"# 候选分数复盘 · {d.date()}",
            "",
            f"> audit-only。`final = {ML_MODEL_ALPHA}×v3_rank + {ML_MODEL_GAMMA}×ml_rank`。"
            "这是 overlay，**不是**生产发出，不写回主分 score_v4。买卖仍认 `monday_e_plan` / 生产 `signal_demo_top10`。",
            "",
            f"重叠：v3∩ml={ov_v3_ml}/10 · final∩v3={ov_f_v3}/10 · final∩ml={ov_f_ml}/10。",
            "",
            "## 生产发出（eligible Top，执行候选池）",
            "",
            emit_tbl or "> 当日 signal_demo_top10 缺失。",
            "",
            "## score_v4 raw Top10（全池，含 ineligible）",
            "",
            scoreboard_table(v3_top),
            "",
            "## ML Top10",
            "",
            scoreboard_table(ml_top),
            "",
            f"## Final Top10（α={ML_MODEL_ALPHA} / γ={ML_MODEL_GAMMA}）",
            "",
            scoreboard_table(final_top),
            "",
            "elig=否 不当生产 Top 买。放量=浪中。追=硬否决。刚清禁买回另算。",
            "",
            _weight_scan_section(),
        ]
    )
    out.write_text(body, encoding="utf-8")
    return out
