# -*- coding: utf-8 -*-
"""主榜 (score_v3) vs 副榜 (breakout / mix30) 日度差异面板 — audit-only，不改变生产排序。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring import (
    MIX_RET20_FACTOR_W,
    MIX_RET20_MOMENTUM_W,
    assert_v2_input_factors,
    breakout_component_score,
    pct_rank,
    resolve_rank_eligible_col,
    score_panel_by_date,
    top_n_eligible,
)
from scoring_config import PRIMARY_SCORE_COL
from universe import CANDIDATE_TS_CODES, attach_stock_names
from v3_action_guide import (
    apply_macro_portfolio_cap,
    macro_context_from_panel_row,
    portfolio_target_exposure,
)

INPUT_FACTORS = ROOT / "data" / "input_data_with_factors.csv"
OUT_MD = ROOT / "output" / "v3_dual_ranking_daily.md"
OUT_CSV = ROOT / "output" / "v3_dual_ranking_daily.csv"

BASELINE_SCORE_COL = PRIMARY_SCORE_COL  # score_v3
BREAKOUT_SCORE_COL = "score_breakout"  # breakout_component_score (EXPERIMENT_MODE_BREAKOUT)
MIX30_SCORE_COL = "score_mix30"  # 0.70×factor + 0.30×ret20_rank (EXPERIMENT_MODE_MIX_RET20_30)

TAG_COLUMNS = [
    "serenity_bottleneck_score",
    "serenity_tier",
    "serenity_core_eligible",
    "serenity_reason_tags",
    "attention_score",
    "crowding_score",
    "crowding_flag",
    "institution_flow_proxy",
    "rotation_score",
    "high_low_rotation_flag",
    "fuzong_reason_tags",
    "macro_regime_flag",
    "trading_regime",
    "reversal_multiplier_macro",
    "effective_reversal_multiplier",
    "portfolio_risk_budget_cap",
    "macro_reason_tags",
    "rev_potential_score",
    "rev_potential_flag",
    "distribution_score",
    "distribution_flag",
]


def _mix30_component_score(elig: pd.DataFrame) -> pd.Series:
    """mix30 合成分（与 EXPERIMENT_MODE_MIX_RET20_30 一致）。"""
    wf = max(0.0, min(1.0, float(MIX_RET20_FACTOR_W)))
    wm = max(0.0, min(1.0, float(MIX_RET20_MOMENTUM_W)))
    s = wf + wm
    if s > 0:
        wf, wm = wf / s, wm / s
    factor = pd.to_numeric(elig.get("score_v2_factor"), errors="coerce")
    r20 = pct_rank(pd.to_numeric(elig.get("ret_20d"), errors="coerce"))
    has = factor.notna() & r20.notna()
    score = pd.Series(np.nan, index=elig.index, dtype=float)
    score.loc[has] = (wf * factor.loc[has] + wm * r20.loc[has]).clip(0.0, 1.0)
    return score


def _attach_alt_scores(day: pd.DataFrame) -> pd.DataFrame:
    """在当日面板上附加副榜分数列（不修改 score_v3）。"""
    out = day.copy()
    elig_col = resolve_rank_eligible_col(out)
    elig_mask = out[elig_col].astype(bool) if elig_col in out.columns else pd.Series(True, index=out.index)
    elig = out.loc[elig_mask]
    out[BREAKOUT_SCORE_COL] = np.nan
    out[MIX30_SCORE_COL] = np.nan
    if elig.empty:
        return out
    if "score_v2_factor" not in elig.columns:
        return out
    bo = breakout_component_score(elig)
    out.loc[elig.index, BREAKOUT_SCORE_COL] = bo
    if "ret_20d" in elig.columns:
        mx = _mix30_component_score(elig)
        out.loc[elig.index, MIX30_SCORE_COL] = mx
    return out


def _full_ranks(day: pd.DataFrame, score_col: str, rank_col: str) -> pd.DataFrame:
    """对 eligible 池全排序并写入 rank 列。"""
    out = day.copy()
    elig_col = resolve_rank_eligible_col(out)
    pool = out[out[elig_col].astype(bool)].copy() if elig_col in out.columns else out.copy()
    pool = pool[pool[score_col].notna()].sort_values(score_col, ascending=False)
    ranks = pd.Series(np.arange(1, len(pool) + 1), index=pool.index, dtype=int)
    out[rank_col] = np.nan
    out.loc[ranks.index, rank_col] = ranks
    return out


def _top_codes(day: pd.DataFrame, score_col: str, top_n: int) -> list[str]:
    if score_col not in day.columns or day[score_col].notna().sum() == 0:
        return []
    try:
        top = top_n_eligible(day, top_n, score_col=score_col)
    except Exception:
        pool = day[day[score_col].notna()].sort_values(score_col, ascending=False).head(top_n)
        top = pool
    return top["ts_code"].astype(str).tolist()


def _safe_float(v, default: float = float("nan")) -> float:
    try:
        x = float(v)
        return x if not np.isnan(x) else default
    except (TypeError, ValueError):
        return default


def _fmt_serenity(row: pd.Series) -> str:
    tier = str(row.get("serenity_tier") or "")
    sc = _safe_float(row.get("serenity_bottleneck_score"))
    if not tier:
        return "—"
    if np.isnan(sc):
        return tier
    return f"{tier}({sc:.0f})"


def _fmt_crowd(row: pd.Series) -> str:
    sc = _safe_float(row.get("crowding_score"))
    if np.isnan(sc):
        return "—"
    flag = bool(row.get("crowding_flag")) if "crowding_flag" in row.index else False
    return f"{sc:.2f}{'⚠' if flag else ''}"


def _fmt_rotation(row: pd.Series) -> str:
    sc = _safe_float(row.get("rotation_score"))
    flag = bool(row.get("high_low_rotation_flag")) if "high_low_rotation_flag" in row.index else False
    yesno = "yes" if flag else "no"
    if np.isnan(sc):
        return yesno
    return f"{yesno}({sc:.2f})"


def _breakout_candidate_flag(row: pd.Series, macro_flag: str, trading_regime: str) -> bool:
    tier = str(row.get("serenity_tier") or "")
    core_ok = bool(row.get("serenity_core_eligible")) or tier in ("core", "satellite")
    crowd_ok = not bool(row.get("crowding_flag"))
    attn = _safe_float(row.get("attention_score"))
    rot = bool(row.get("high_low_rotation_flag"))
    attn_ok = (not np.isnan(attn) and attn >= 0.55) or rot
    macro_boost = macro_flag == "risk_on" and trading_regime == "trend"
    score = sum([core_ok, crowd_ok, attn_ok]) + (1 if macro_boost else 0)
    return score >= 3


def _inertia_risk_flag(row: pd.Series, baseline_rank: int, top_n: int) -> bool:
    crowd_high = bool(row.get("crowding_flag")) or (
        not np.isnan(_safe_float(row.get("crowding_score")))
        and _safe_float(row.get("crowding_score")) >= 0.75
    )
    tier = str(row.get("serenity_tier") or "")
    serenity_weak = tier not in ("core", "satellite")
    ret60 = _safe_float(row.get("ret_60d"))
    trend60 = _safe_float(row.get("score_trend_60"))
    inertia_high = (not np.isnan(ret60) and ret60 > 0.15) or (
        not np.isnan(trend60) and trend60 >= 0.70
    )
    bo = _safe_float(row.get(BREAKOUT_SCORE_COL))
    v3 = _safe_float(row.get(BASELINE_SCORE_COL))
    bo_weak = (not np.isnan(bo) and not np.isnan(v3) and bo < v3 - 0.08) or (
        not np.isnan(bo) and bo < 0.45
    )
    rank_early = baseline_rank <= max(3, top_n // 3)
    hits = sum([crowd_high, serenity_weak, inertia_high, bo_weak, rank_early])
    return hits >= 3


def _suggested_action_hint(
    section: str,
    row: pd.Series,
    *,
    breakout_candidate: bool,
    inertia_risk: bool,
) -> str:

    tags: list[str] = []
    if bool(row.get("rev_potential_flag")) and not bool(row.get("crowding_flag")):
        tags.append("反转候选，基本面/结构支撑 + 有启动迹象")
    if bool(row.get("distribution_flag")):
        tags.append("高位放量减仓嫌疑，谨慎追高")

    def _merge(base: str) -> str:
        if not tags:
            return base
        if not base:
            return "；".join(tags)
        return f"{base}；{'；'.join(tags)}"

    if section == "intersection":
        if bool(row.get("serenity_core_eligible")) and not bool(row.get("crowding_flag")):
            return _merge("共识强，可优先关注")
        if bool(row.get("crowding_flag")):
            return _merge("共识强，但注意拥挤")
        return _merge("双榜共识，结构/拥挤度一般")
    if section == "breakout_only":
        if breakout_candidate:
            return _merge("副榜强候选，可能是漏选启动")
        tier = str(row.get("serenity_tier") or "")
        if tier in ("watch", "trade_only") or bool(row.get("crowding_flag")):
            return _merge("副榜有信号，但资产质量/拥挤度需谨慎")
        return _merge("副榜独有，待 baseline 确认")
    if section == "baseline_only":
        if inertia_risk:
            return _merge("主榜高分但疑似惯性/拥挤")
        return _merge("主榜信号为主，副榜未确认")
    return ""


def _row_dict(
    row: pd.Series,
    *,
    section: str,
    baseline_rank: float | int | None,
    breakout_rank: float | int | None,
    mix30_rank: float | int | None,
    macro_flag: str,
    trading_regime: str,
    top_n: int,
) -> dict[str, Any]:
    b_cand = section == "breakout_only" and _breakout_candidate_flag(row, macro_flag, trading_regime)
    b_rank_int = int(baseline_rank) if baseline_rank is not None and not pd.isna(baseline_rank) else None
    inert = (
        section == "baseline_only"
        and b_rank_int is not None
        and _inertia_risk_flag(row, b_rank_int, top_n)
    )
    d: dict[str, Any] = {
        "section": section,
        "ts_code": str(row.get("ts_code", "")),
        "name": str(row.get("name", "")),
        "baseline_rank": baseline_rank,
        "breakout_rank": breakout_rank,
        "mix30_rank": mix30_rank,
        "score_v3": _safe_float(row.get(BASELINE_SCORE_COL)),
        "breakout_score": _safe_float(row.get(BREAKOUT_SCORE_COL)),
        "mix30_score": _safe_float(row.get(MIX30_SCORE_COL)),
        "serenity_display": _fmt_serenity(row),
        "crowd_display": _fmt_crowd(row),
        "rotation_display": _fmt_rotation(row),
        "breakout_candidate_flag": b_cand,
        "inertia_risk_flag": inert,
        "suggested_action_hint": _suggested_action_hint(
            section, row, breakout_candidate=b_cand, inertia_risk=inert
        ),
    }
    for col in TAG_COLUMNS:
        if col in row.index:
            d[col] = row[col]
    return d


def _portfolio_context(day: pd.DataFrame, baseline_top: pd.DataFrame) -> dict[str, Any]:
    ctx = macro_context_from_panel_row(day.iloc[0].to_dict() if not day.empty else None)
    mean_sc = float("nan")
    if not baseline_top.empty and BASELINE_SCORE_COL in baseline_top.columns:
        mean_sc = float(pd.to_numeric(baseline_top[BASELINE_SCORE_COL], errors="coerce").mean())
    raw_target = float("nan")
    capped = float("nan")
    if not np.isnan(mean_sc):
        raw_target, _ = portfolio_target_exposure(mean_sc)
        capped, _ = apply_macro_portfolio_cap(raw_target, ctx.get("portfolio_risk_budget_cap"))
    return {
        **ctx,
        "baseline_top_mean_score_v3": mean_sc,
        "raw_target_position": raw_target,
        "macro_capped_target_position": capped,
    }


def _markdown_table(rows: list[dict], *, include_mix: bool) -> list[str]:
    if not rows:
        return ["", "_（无）_", ""]
    hdr = "| code | name | b_rank | bo_rank |"
    sep = "|---|---|---:|---:|"
    if include_mix:
        hdr += " m_rank |"
        sep += "---:|"
    hdr += " score_v3 | breakout_score | serenity | crowd | rotation | rev | dist | hint |"
    sep += " ---:| ---:| --- | --- | --- | ---:| ---:| --- |"
    lines = [hdr, sep]
    for r in rows:
        b_r = r.get("baseline_rank")
        bo_r = r.get("breakout_rank")
        b_s = "—" if b_r is None or (isinstance(b_r, float) and np.isnan(b_r)) else str(int(b_r))
        bo_s = "—" if bo_r is None or (isinstance(bo_r, float) and np.isnan(bo_r)) else str(int(bo_r))
        v3 = r.get("score_v3")
        bo_sc = r.get("breakout_score")
        v3_s = f"{v3:.3f}" if v3 is not None and not np.isnan(v3) else "—"
        bo_sc_s = f"{bo_sc:.3f}" if bo_sc is not None and not np.isnan(bo_sc) else "—"
        line = (
            f"| {r.get('ts_code', '')} | {r.get('name', '')} | {b_s} | {bo_s} |"
        )
        if include_mix:
            m_r = r.get("mix30_rank")
            m_s = "—" if m_r is None or (isinstance(m_r, float) and np.isnan(m_r)) else str(int(m_r))
            line += f" {m_s} |"
        rev_s = "Y" if r.get("rev_potential_flag") else "—"
        dist_s = "Y" if r.get("distribution_flag") else "—"
        line += (
            f" {v3_s} | {bo_sc_s} | {r.get('serenity_display', '—')} | "
            f"{r.get('crowd_display', '—')} | {r.get('rotation_display', '—')} | "
            f"{rev_s} | {dist_s} | {r.get('suggested_action_hint', '')} |"
        )
        lines.append(line)
    return lines


def build_dual_ranking_daily_report(
    panel: pd.DataFrame,
    trade_date: str | None = None,
    top_n: int = 10,
    include_mix30: bool = False,
    config: dict | None = None,
) -> dict[str, Any]:
    """生成 baseline vs breakout 日度差异报告（不改变生产 score_v3）。"""
    _ = config
    if panel.empty:
        raise ValueError("panel 为空")
    work = panel.copy()
    work["trade_date"] = pd.to_datetime(work["trade_date"])
    dates = sorted(work["trade_date"].unique())
    if trade_date:
        td = pd.to_datetime(trade_date)
        if td not in dates:
            raise ValueError(f"trade_date {trade_date} 不在 panel 中")
    else:
        td = dates[-1]
    day = attach_stock_names(work[work["trade_date"] == td].copy())
    day = _attach_alt_scores(day)
    day = _full_ranks(day, BASELINE_SCORE_COL, "baseline_rank")
    day = _full_ranks(day, BREAKOUT_SCORE_COL, "breakout_rank")
    if include_mix30 and MIX30_SCORE_COL in day.columns and day[MIX30_SCORE_COL].notna().any():
        day = _full_ranks(day, MIX30_SCORE_COL, "mix30_rank")
    else:
        include_mix30 = False

    baseline_codes = set(_top_codes(day, BASELINE_SCORE_COL, top_n))
    breakout_codes = set(_top_codes(day, BREAKOUT_SCORE_COL, top_n))
    inter = baseline_codes & breakout_codes
    baseline_only = baseline_codes - breakout_codes
    breakout_only = breakout_codes - baseline_codes

    macro_flag = str(day["macro_regime_flag"].iloc[0]) if "macro_regime_flag" in day.columns else ""
    trading_regime = str(day["trading_regime"].iloc[0]) if "trading_regime" in day.columns else ""
    port_ctx = _portfolio_context(day, day[day["ts_code"].astype(str).isin(baseline_codes)])

    rank_shifts: list[float] = []
    rows_all: list[dict] = []

    def _collect(section: str, codes: set[str]) -> list[dict]:
        out_rows: list[dict] = []
        for code in sorted(codes):
            sub = day[day["ts_code"].astype(str) == code]
            if sub.empty:
                continue
            row = sub.iloc[0]
            br = row.get("baseline_rank")
            bor = row.get("breakout_rank")
            mr = row.get("mix30_rank") if include_mix30 else None
            if section == "intersection" and br is not None and bor is not None:
                if not pd.isna(br) and not pd.isna(bor):
                    rank_shifts.append(abs(float(br) - float(bor)))
            out_rows.append(
                _row_dict(
                    row,
                    section=section,
                    baseline_rank=br,
                    breakout_rank=bor,
                    mix30_rank=mr,
                    macro_flag=macro_flag,
                    trading_regime=trading_regime,
                    top_n=top_n,
                )
            )
        return out_rows

    inter_rows = _collect("intersection", inter)
    bo_only_rows = _collect("breakout_only", breakout_only)
    bl_only_rows = _collect("baseline_only", baseline_only)
    rows_all.extend(inter_rows)
    rows_all.extend(bo_only_rows)
    rows_all.extend(bl_only_rows)

    avg_shift = float(np.mean(rank_shifts)) if rank_shifts else float("nan")
    td_str = pd.Timestamp(td).strftime("%Y-%m-%d")

    summary = {
        "trade_date": td_str,
        "top_n": top_n,
        "baseline_score_col": BASELINE_SCORE_COL,
        "breakout_score_col": BREAKOUT_SCORE_COL,
        "mix30_score_col": MIX30_SCORE_COL if include_mix30 else None,
        "baseline_top_codes": sorted(baseline_codes),
        "breakout_top_codes": sorted(breakout_codes),
        "overlap_count": len(inter),
        "baseline_only_count": len(baseline_only),
        "breakout_only_count": len(breakout_only),
        "average_rank_shift": avg_shift,
        "macro_regime_flag": macro_flag,
        "trading_regime": trading_regime,
        "raw_target_position": port_ctx.get("raw_target_position"),
        "macro_capped_target_position": port_ctx.get("macro_capped_target_position"),
        "portfolio_risk_budget_cap": port_ctx.get("portfolio_risk_budget_cap"),
    }

    lines = [
        f"# V3 Dual Ranking Daily · {td_str}",
        "",
        "> **Audit-only**：本报告不修改生产 Top10 / 仓位逻辑，仅供日度人工决策对照。",
        "",
        "## 排序说明",
        "",
        f"- **baseline** uses `{BASELINE_SCORE_COL}`（生产主分，risk_adjusted）",
        f"- **breakout** uses `{BREAKOUT_SCORE_COL}`（`breakout_component_score`，同 EXPERIMENT_MODE_BREAKOUT）",
    ]
    if include_mix30:
        lines.append(
            f"- **mix30** uses `{MIX30_SCORE_COL}`（0.70×score_v2_factor + 0.30×ret_20d 分位，同 mix_ret20_30）"
        )
    lines.extend(
        [
            f"- **top_n** = {top_n}",
            f"- **macro_regime_flag** = {macro_flag or '—'} | **trading_regime** = {trading_regime or '—'}",
        ]
    )
    raw = port_ctx.get("raw_target_position")
    capped = port_ctx.get("macro_capped_target_position")
    cap_budget = port_ctx.get("portfolio_risk_budget_cap")
    if raw is not None and not (isinstance(raw, float) and np.isnan(raw)):
        lines.append(
            f"- 组合 raw 目标仓 **{raw:.0%}** | macro cap **{_safe_float(cap_budget, 1.0):.0%}**"
            f" | macro_capped_target_position **{capped:.0%}**"
        )

    lines.extend(
        [
            "",
            "## Summary",
            "",
            f"- overlap_count: **{len(inter)}**",
            f"- baseline_only_count: **{len(baseline_only)}**",
            f"- breakout_only_count: **{len(breakout_only)}**",
            f"- average_rank_shift (交集): **{avg_shift:.2f}**" if not np.isnan(avg_shift) else "- average_rank_shift: —",
            f"- baseline Top{top_n}: {', '.join(sorted(baseline_codes)) or '—'}",
            f"- breakout Top{top_n}: {', '.join(sorted(breakout_codes)) or '—'}",
            "",
            "## Intersection（强共识）",
            "",
        ]
    )
    lines.extend(_markdown_table(inter_rows, include_mix=include_mix30))

    lines.extend(
        [
            "",
            "## Breakout-only（副榜独有）",
            "",
            "该区域用于识别 baseline 可能漏掉的启动型候选。",
            "",
        ]
    )
    lines.extend(_markdown_table(bo_only_rows, include_mix=include_mix30))

    lines.extend(
        [
            "",
            "## Baseline-only（主榜独有）",
            "",
            "该区域用于识别 baseline 高分但副榜未确认的标的。",
            "",
        ]
    )
    lines.extend(_markdown_table(bl_only_rows, include_mix=include_mix30))

    if include_mix30:
        mix_codes = set(_top_codes(day, MIX30_SCORE_COL, top_n))
        mix_only = mix_codes - baseline_codes
        lines.extend(
            [
                "",
                f"## Mix30-only（相对 baseline Top{top_n} 补充）",
                "",
                f"- mix30 Top{top_n} 与 baseline 交集: **{len(mix_codes & baseline_codes)}**",
                f"- mix30-only vs baseline: **{len(mix_only)}**",
                "",
            ]
        )

    markdown = "\n".join(lines)
    csv_df = pd.DataFrame(rows_all) if rows_all else pd.DataFrame()
    return {
        "summary": summary,
        "markdown": markdown,
        "csv": csv_df,
        "intersection": pd.DataFrame(inter_rows),
        "breakout_only": pd.DataFrame(bo_only_rows),
        "baseline_only": pd.DataFrame(bl_only_rows),
    }


def build_and_write_dual_ranking(
    *,
    trade_date: str | None = None,
    top_n: int = 10,
    include_mix30: bool = False,
    panel: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """生成并写入 output/v3_dual_ranking_daily.{md,csv}。"""
    work = panel if panel is not None else _load_panel_for_date(trade_date)
    result = build_dual_ranking_daily_report(
        work,
        trade_date=trade_date,
        top_n=top_n,
        include_mix30=include_mix30,
    )
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(result["markdown"], encoding="utf-8")
    result["csv"].to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    return result


def format_dual_ranking_recap_section(
    *,
    trade_date: str | None = None,
    top_n: int = 10,
    include_mix30: bool = False,
) -> str:
    """供 daily_core 复盘：写入完整报告并返回精简段落。"""
    try:
        result = build_and_write_dual_ranking(
            trade_date=trade_date,
            top_n=top_n,
            include_mix30=include_mix30,
        )
    except Exception as exc:
        return f"## 主榜 vs 副榜差异（Dual Ranking）\n\n> 生成失败: {exc}\n"

    s = result["summary"]
    lines = [
        "## 主榜 vs 副榜差异（Dual Ranking · audit-only）",
        "",
        "> 不改变生产 Top10；完整报告见 `output/v3_dual_ranking_daily.md`",
        "",
        f"- baseline：`{BASELINE_SCORE_COL}` | breakout：`{BREAKOUT_SCORE_COL}` | top_n={top_n}",
        f"- overlap **{s['overlap_count']}** | baseline-only **{s['baseline_only_count']}** | breakout-only **{s['breakout_only_count']}**",
        f"- macro **{s.get('macro_regime_flag') or '—'}** / **{s.get('trading_regime') or '—'}**",
    ]
    raw = s.get("raw_target_position")
    capped = s.get("macro_capped_target_position")
    if raw is not None and not (isinstance(raw, float) and np.isnan(raw)):
        lines.append(
            f"- 组合 raw **{raw:.0%}** → macro_capped **{capped:.0%}**"
        )
    avg = s.get("average_rank_shift")
    if avg is not None and not (isinstance(avg, float) and np.isnan(avg)):
        lines.append(f"- 交集平均 rank shift：**{avg:.2f}**")

    inter = result.get("intersection")
    bo_only = result.get("breakout_only")
    bl_only = result.get("baseline_only")
    if isinstance(inter, pd.DataFrame) and not inter.empty:
        lines.extend(["", "### 强共识（节选）", ""])
        lines.extend(_markdown_table(inter.to_dict("records"), include_mix=include_mix30))
    if isinstance(bo_only, pd.DataFrame) and not bo_only.empty:
        lines.extend(["", "### Breakout-only（节选）", "", "该区域用于识别 baseline 可能漏掉的启动型候选。", ""])
        lines.extend(_markdown_table(bo_only.to_dict("records"), include_mix=include_mix30))
    if isinstance(bl_only, pd.DataFrame) and not bl_only.empty:
        lines.extend(["", "### Baseline-only（节选）", "", "该区域用于识别 baseline 高分但副榜未确认的标的。", ""])
        lines.extend(_markdown_table(bl_only.to_dict("records"), include_mix=include_mix30))
    lines.append("")
    return "\n".join(lines)


def _load_panel_for_date(trade_date: str | None) -> pd.DataFrame:
    if not INPUT_FACTORS.is_file():
        raise FileNotFoundError(f"缺少 {INPUT_FACTORS}")
    df = pd.read_csv(INPUT_FACTORS)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    assert_v2_input_factors(df)
    dates = sorted(df["trade_date"].unique())
    if not dates:
        raise ValueError("因子面板无交易日")
    if trade_date:
        td = pd.to_datetime(trade_date)
        if td not in dates:
            raise ValueError(f"trade_date {trade_date} 不在输入面板")
        cut = [td]
    else:
        cut = [dates[-1]]
    return score_panel_by_date(df[df["trade_date"].isin(cut)])


def main() -> None:
    parser = argparse.ArgumentParser(description="V3 主榜 vs 副榜日度差异面板（audit-only）")
    parser.add_argument("--date", dest="trade_date", default=None, help="交易日 YYYY-MM-DD，默认最近")
    parser.add_argument("--top-n", type=int, default=10, help="Top N，默认 10")
    parser.add_argument("--include-mix30", action="store_true", help="附带 mix30 副榜列")
    args = parser.parse_args()

    result = build_and_write_dual_ranking(
        trade_date=args.trade_date,
        top_n=args.top_n,
        include_mix30=args.include_mix30,
    )
    s = result["summary"]
    print(
        f"✓ dual ranking daily | date={s['trade_date']} top_n={s['top_n']} "
        f"overlap={s['overlap_count']} baseline_only={s['baseline_only_count']} "
        f"breakout_only={s['breakout_only_count']}"
    )
    print(f"  → {OUT_MD}")
    print(f"  → {OUT_CSV}")


if __name__ == "__main__":
    main()
