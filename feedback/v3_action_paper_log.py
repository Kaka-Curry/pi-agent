# -*- coding: utf-8 -*-
"""纸面持股指引：持仓 × score_v3 → 系统建议（可与主观操作对照）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring import assert_v2_input_factors, score_panel_by_date
from scoring_config import PRIMARY_SCORE_COL, V3_SCORE_RAW_COL
from universe import CANDIDATE_TS_CODES, attach_stock_names
from v3_action_guide import (
    ACTION_LABEL_CN,
    classify_pool,
    format_action_log_markdown,
    macro_context_from_panel_row,
    score_delta_guide,
    score_to_guide,
    summarize_portfolio,
)

HOLDINGS = ROOT / "data" / "holdings.json"
INPUT_FACTORS = ROOT / "data" / "input_data_with_factors.csv"
OUT_MD = ROOT / "output" / "v3_action_paper_log.md"
OUT_CSV = ROOT / "output" / "v3_action_paper_log.csv"
RECENT_DAYS = 8


def _load_holdings() -> pd.DataFrame:
    if not HOLDINGS.is_file():
        return pd.DataFrame()
    rows = json.loads(HOLDINGS.read_text(encoding="utf-8"))
    return pd.DataFrame(rows)


def _load_scored_panel(*, recent_days: int = RECENT_DAYS) -> pd.DataFrame:
    if not INPUT_FACTORS.is_file():
        raise FileNotFoundError(f"缺少 {INPUT_FACTORS}")
    df = pd.read_csv(INPUT_FACTORS)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    assert_v2_input_factors(df)
    dates = sorted(df["trade_date"].unique())
    if not dates:
        raise ValueError("因子面板无交易日")
    cut = dates[-recent_days:] if len(dates) > recent_days else dates
    return score_panel_by_date(df[df["trade_date"].isin(cut)])


def _prev_scores(
    all_scores: pd.DataFrame,
    ts_codes: list[str],
    trade_date,
    score_col: str,
) -> dict[str, float]:
    dates = sorted(all_scores["trade_date"].unique())
    if trade_date not in dates:
        return {}
    i = dates.index(trade_date)
    if i == 0:
        return {}
    prev_date = dates[i - 1]
    sub = all_scores[
        (all_scores["trade_date"] == prev_date) & (all_scores["ts_code"].isin(ts_codes))
    ]
    return dict(
        zip(
            sub["ts_code"].astype(str),
            pd.to_numeric(sub[score_col], errors="coerce"),
        )
    )


def build_action_rows(
    holdings: pd.DataFrame,
    panel: pd.DataFrame,
    trade_date,
    *,
    score_col: str,
) -> list[dict]:
    codes = holdings["ts_code"].astype(str).tolist()
    day = panel[panel["trade_date"] == trade_date].copy()
    day = attach_stock_names(day)
    prev_map = _prev_scores(panel, codes, trade_date, score_col)
    rows: list[dict] = []
    for _, h in holdings.iterrows():
        code = str(h["ts_code"])
        match = day[day["ts_code"] == code]
        if not match.empty and score_col in match.columns and pd.notna(match[score_col].iloc[0]):
            sc = float(match[score_col].iloc[0])
        else:
            sc = float("nan")
        pool = classify_pool(code)
        guide = score_to_guide(sc, pool=pool) if not np.isnan(sc) else None
        prev = prev_map.get(code)
        delta = score_delta_guide(prev, sc, pool=pool) if not np.isnan(sc) else "无分"
        name = h.get("name") or (
            match["name"].iloc[0] if not match.empty and "name" in match.columns else ""
        )
        serenity_score = (
            float(match["serenity_bottleneck_score"].iloc[0])
            if not match.empty and "serenity_bottleneck_score" in match.columns
            and pd.notna(match["serenity_bottleneck_score"].iloc[0])
            else float("nan")
        )
        serenity_tier = (
            str(match["serenity_tier"].iloc[0])
            if not match.empty and "serenity_tier" in match.columns
            and pd.notna(match["serenity_tier"].iloc[0])
            else ""
        )
        serenity_eligible = (
            bool(match["serenity_core_eligible"].iloc[0])
            if not match.empty and "serenity_core_eligible" in match.columns
            and pd.notna(match["serenity_core_eligible"].iloc[0])
            else False
        )

        fuzong_attn = (
            float(match["attention_score"].iloc[0])
            if not match.empty and "attention_score" in match.columns
            and pd.notna(match["attention_score"].iloc[0])
            else float("nan")
        )
        fuzong_crowd = (
            float(match["crowding_score"].iloc[0])
            if not match.empty and "crowding_score" in match.columns
            and pd.notna(match["crowding_score"].iloc[0])
            else float("nan")
        )
        fuzong_crowd_flag = (
            bool(match["crowding_flag"].iloc[0])
            if not match.empty and "crowding_flag" in match.columns
            and pd.notna(match["crowding_flag"].iloc[0])
            else False
        )
        fuzong_inst = (
            float(match["institution_flow_proxy"].iloc[0])
            if not match.empty and "institution_flow_proxy" in match.columns
            and pd.notna(match["institution_flow_proxy"].iloc[0])
            else float("nan")
        )
        fuzong_rot = (
            float(match["rotation_score"].iloc[0])
            if not match.empty and "rotation_score" in match.columns
            and pd.notna(match["rotation_score"].iloc[0])
            else float("nan")
        )
        fuzong_rot_flag = (
            bool(match["high_low_rotation_flag"].iloc[0])
            if not match.empty and "high_low_rotation_flag" in match.columns
            and pd.notna(match["high_low_rotation_flag"].iloc[0])
            else False
        )
        fuzong_tags = (
            str(match["fuzong_reason_tags"].iloc[0])
            if not match.empty and "fuzong_reason_tags" in match.columns
            and pd.notna(match["fuzong_reason_tags"].iloc[0])
            else ""
        )
        serenity_tags = (
            str(match["serenity_reason_tags"].iloc[0])
            if not match.empty and "serenity_reason_tags" in match.columns
            and pd.notna(match["serenity_reason_tags"].iloc[0])
            else ""
        )
        base_note = guide.note if guide else "无 score"
        serenity_note = ""
        if serenity_tier:
            sc_s = f"{serenity_score:.1f}" if not np.isnan(serenity_score) else "—"
            serenity_note = f"[Serenity] tier={serenity_tier}, score={sc_s}"
        fuzong_note = ""
        if not np.isnan(fuzong_attn) or fuzong_tags or fuzong_crowd_flag:
            a_s = f"{fuzong_attn:.2f}" if not np.isnan(fuzong_attn) else "—"
            c_s = f"{fuzong_crowd:.2f}" if not np.isnan(fuzong_crowd) else "—"
            r_s = f"{fuzong_rot:.2f}" if not np.isnan(fuzong_rot) else "—"
            flag = "⚠" if fuzong_crowd_flag else ""
            fuzong_note = f"Fuzong: attn={a_s} | crowd={c_s}{flag} | rot={r_s}"
        note_parts = [base_note]
        if serenity_note:
            note_parts.append(serenity_note)
        if fuzong_note:
            note_parts.append(fuzong_note)
        macro_flag = (
            str(match["macro_regime_flag"].iloc[0])
            if not match.empty and "macro_regime_flag" in match.columns
            and pd.notna(match["macro_regime_flag"].iloc[0])
            else ""
        )
        trading_regime = (
            str(match["trading_regime"].iloc[0])
            if not match.empty and "trading_regime" in match.columns
            and pd.notna(match["trading_regime"].iloc[0])
            else ""
        )
        macro_cap = (
            float(match["portfolio_risk_budget_cap"].iloc[0])
            if not match.empty and "portfolio_risk_budget_cap" in match.columns
            and pd.notna(match["portfolio_risk_budget_cap"].iloc[0])
            else float("nan")
        )
        rev_macro = (
            float(match["reversal_multiplier_macro"].iloc[0])
            if not match.empty and "reversal_multiplier_macro" in match.columns
            and pd.notna(match["reversal_multiplier_macro"].iloc[0])
            else float("nan")
        )
        eff_rev = (
            float(match["effective_reversal_multiplier"].iloc[0])
            if not match.empty and "effective_reversal_multiplier" in match.columns
            and pd.notna(match["effective_reversal_multiplier"].iloc[0])
            else float("nan")
        )
        macro_tags = (
            str(match["macro_reason_tags"].iloc[0])
            if not match.empty and "macro_reason_tags" in match.columns
            and pd.notna(match["macro_reason_tags"].iloc[0])
            else ""
        )
        macro_note = ""
        if macro_flag or trading_regime:
            rev_s = f"{rev_macro:.2f}" if not np.isnan(rev_macro) else "—"
            cap_s = f"{macro_cap:.2f}" if not np.isnan(macro_cap) else "—"
            macro_note = f"Macro: {macro_flag} / {trading_regime} | rev={rev_s} | cap={cap_s}"
        if macro_note:
            note_parts.append(macro_note)
        rev_flag = (
            bool(match["rev_potential_flag"].iloc[0])
            if not match.empty and "rev_potential_flag" in match.columns
            and pd.notna(match["rev_potential_flag"].iloc[0])
            else False
        )
        crowd_flag = (
            bool(match["crowding_flag"].iloc[0])
            if not match.empty and "crowding_flag" in match.columns
            and pd.notna(match["crowding_flag"].iloc[0])
            else False
        )
        dist_flag = (
            bool(match["distribution_flag"].iloc[0])
            if not match.empty and "distribution_flag" in match.columns
            and pd.notna(match["distribution_flag"].iloc[0])
            else False
        )
        if rev_flag and not crowd_flag:
            note_parts.append("反转候选（标签）")
        if dist_flag:
            note_parts.append("高位派发嫌疑（标签）")
        note = " | ".join(note_parts)

        rows.append(
            {
                "trade_date": pd.Timestamp(trade_date).strftime("%Y-%m-%d"),
                "ts_code": code,
                "name": name,
                "pool": pool.value,
                "position_pct": float(h.get("position_pct") or 0),
                "score_v3": sc,
                "score_prev": prev,
                "action": guide.action.value if guide else "",
                "action_label": ACTION_LABEL_CN.get(guide.action, "") if guide else "",
                "target_position_pct": guide.position_pct if guide else "",
                "delta_guide": delta,
                "note": note,
                "serenity_bottleneck_score": serenity_score,
                "serenity_tier": serenity_tier,
                "serenity_core_eligible": serenity_eligible,
                "serenity_reason_tags": serenity_tags,
                "attention_score": fuzong_attn,
                "crowding_score": fuzong_crowd,
                "crowding_flag": fuzong_crowd_flag,
                "institution_flow_proxy": fuzong_inst,
                "rotation_score": fuzong_rot,
                "high_low_rotation_flag": fuzong_rot_flag,
                "fuzong_reason_tags": fuzong_tags,
                "macro_regime_flag": macro_flag,
                "trading_regime": trading_regime,
                "portfolio_risk_budget_cap": macro_cap,
                "reversal_multiplier_macro": rev_macro,
                "effective_reversal_multiplier": eff_rev,
                "macro_reason_tags": macro_tags,
                "rev_potential_score": (
                    float(match["rev_potential_score"].iloc[0])
                    if not match.empty and "rev_potential_score" in match.columns
                    and pd.notna(match["rev_potential_score"].iloc[0])
                    else float("nan")
                ),
                "rev_potential_flag": (
                    bool(match["rev_potential_flag"].iloc[0])
                    if not match.empty and "rev_potential_flag" in match.columns
                    and pd.notna(match["rev_potential_flag"].iloc[0])
                    else False
                ),
                "distribution_score": (
                    float(match["distribution_score"].iloc[0])
                    if not match.empty and "distribution_score" in match.columns
                    and pd.notna(match["distribution_score"].iloc[0])
                    else float("nan")
                ),
                "distribution_flag": (
                    bool(match["distribution_flag"].iloc[0])
                    if not match.empty and "distribution_flag" in match.columns
                    and pd.notna(match["distribution_flag"].iloc[0])
                    else False
                ),
            }
        )
    return rows




def _format_paper_log_markdown(
    rows: list[dict],
    *,
    trade_date: str,
    score_col_label: str,
    portfolio,
) -> str:
    """在标准持股指引表上追加 Serenity audit 说明。"""
    lines = [
        f"## V3 持股指引 · {trade_date}",
        "",
        f"- 评分列：`{score_col_label}`（生产入口 = risk_adjusted score_v3）",
        "- Serenity 结构层：**audit-only**，只用于辅助理解长期核心池结构，**不参与** score_v3 / 仓位计算",
        "- 福总 attention/crowding 层为机构关注度与拥挤度审计信息，**当前不直接参与**生产仓位计算",
        "- Junjun 宏观层：组合仓位上限 overlay（audit-first），个股 score_v3 不变",
    ]
    if portfolio is not None:
        lines.extend(
            [
                f"- 持仓加权 score：**{portfolio.weighted_score:.3f}**",
                f"- 组合 regime：**{portfolio.regime}**",
            ]
        )
        if portfolio.macro_regime_flag or portfolio.trading_regime:
            lines.append(
                f"- 宏观：**{portfolio.macro_regime_flag}** / **{portfolio.trading_regime}**"
                f" | raw **{portfolio.raw_target_position:.0%}**"
                f" | cap **{portfolio.portfolio_risk_budget_cap:.0%}**"
                f" | 封顶后 **{portfolio.macro_capped_target_position:.0%}**"
            )
        lines.append(
            f"- 目标总仓：**{portfolio.target_exposure:.0%}**（{portfolio.note}）"
        )
    lines.extend(
        [
            "",
            "| 代码 | 名称 | 池 | 仓位% | score | 动作 | 目标仓% | 变化 | 说明 |",
            "|---|---|---|---:|---:|---|---:|---|---|",
        ]
    )
    for r in rows:
        sc = r.get("score_v3")
        sc_s = f"{float(sc):.3f}" if sc is not None and not (isinstance(sc, float) and np.isnan(sc)) else "—"
        act = r.get("action_label") or r.get("action") or "—"
        tgt = r.get("target_position_pct")
        tgt_s = f"{float(tgt):.0%}" if tgt not in (None, "", "—") and pd.notna(tgt) else "—"
        lines.append(
            f"| {r.get('ts_code', '')} | {r.get('name', '')} | {r.get('pool', '')} | "
            f"{float(r.get('position_pct') or 0):.2f} | {sc_s} | {act} | {tgt_s} | "
            f"{r.get('delta_guide', '')} | {r.get('note', '')} |"
        )
    return "\n".join(lines)

def build_log(*, use_raw: bool = False) -> tuple[pd.DataFrame, str]:
    holdings = _load_holdings()
    if holdings.empty:
        raise SystemExit("无 holdings.json")

    panel = _load_scored_panel()
    trade_date = panel["trade_date"].max()

    score_col = V3_SCORE_RAW_COL if use_raw else PRIMARY_SCORE_COL
    rows = build_action_rows(holdings, panel, trade_date, score_col=score_col)
    day_panel = panel[panel["trade_date"] == trade_date]
    macro_row = day_panel.iloc[0].to_dict() if not day_panel.empty else None
    portfolio = summarize_portfolio(rows, macro_context=macro_context_from_panel_row(macro_row))
    md = _format_paper_log_markdown(
        rows,
        trade_date=pd.Timestamp(trade_date).strftime("%Y-%m-%d"),
        score_col_label=score_col,
        portfolio=portfolio,
    )
    return pd.DataFrame(rows), md


def format_v3_action_recap_section(*, use_raw: bool = False) -> str:
    """供 daily_core 复盘：基于最新持仓 + 面板打分。"""
    holdings = _load_holdings()
    if holdings.empty:
        return ""
    try:
        _, md = build_log(use_raw=use_raw)
        return md + "\n"
    except Exception as exc:
        return f"## V3 持股指引\n\n> 生成失败: {exc}\n"


def main() -> None:
    ap = argparse.ArgumentParser(description="生成 V3 持股纸面指引")
    ap.add_argument("--raw", action="store_true", help="使用 score_v3_raw（未过风控）")
    args = ap.parse_args()
    df, md = build_log(use_raw=args.raw)
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text(md, encoding="utf-8")
    df.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    print(f"wrote {OUT_MD}")
    print(f"wrote {OUT_CSV}")
    print("Serenity / Fuzong / Junjun 宏观字段为 audit-only overlay，不改变 score_v3 个股打分")


if __name__ == "__main__":
    main()
