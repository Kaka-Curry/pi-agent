#!/usr/bin/env python3
"""
板后雷达 · 每日扫描（外挂，不进主链）。

Called by: CLI; daily_core.format via format_recap_section; pipeline best-effort.
Writes: banhou_radar_latest.md, journal/predictions_*.csv, audit_rules.json
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from limitup_continuation.alert_premarket import run_alert
from limitup_continuation.config import FACTORS_CSV, OUT, ResearchConfig
from limitup_continuation.data_loader import filter_universe, load_limit_events, load_ohlcv
from limitup_continuation.evolve_rules import (
    apply_audit_filters,
    can_propose_selection_engine,
    evolve_from_settlements,
    format_evolve_section,
)
from limitup_continuation.factor_engine import compute_event_factors, is_tech_theme
from limitup_continuation.journal import append_predictions, settle_previous, write_weaknesses
from limitup_continuation.market_daily import load_prelimit_cross_section, write_coverage
from limitup_continuation.smart_money import TAG_META, apply_smart_money_tags


def _score_prelimit_day(day: pd.DataFrame, asof: pd.Timestamp, top: int, source: str = "") -> pd.DataFrame:
    if day is None or day.empty:
        return pd.DataFrame()
    c = day["close"].astype(float)
    ma20 = day["ma20"].astype(float) if "ma20" in day.columns else c
    ma60 = day["ma60"].astype(float) if "ma60" in day.columns else c
    bias20 = day["bias_ma20"].astype(float) if "bias_ma20" in day.columns else pd.Series(0.0, index=day.index)
    vr = day["vol_ratio_5_20"].astype(float) if "vol_ratio_5_20" in day.columns else pd.Series(1.0, index=day.index)
    cl = day["close_loc"].astype(float) if "close_loc" in day.columns else pd.Series(0.5, index=day.index)
    ret5 = day["ret_5d"].astype(float) if "ret_5d" in day.columns else pd.Series(0.0, index=day.index)

    score = (
        25 * ((c > ma20).astype(float))
        + 15 * ((c > ma60).astype(float))
        + 25 * ((vr - 0.9) / 1.5).clip(0, 1)
        + 15 * ((cl - 0.4) / 0.5).clip(0, 1)
        + 10 * ((0.12 - bias20.abs()) / 0.12).clip(0, 1)
        + 10 * ((ret5 + 0.05) / 0.15).clip(0, 1)
    )
    day = day.copy()
    day["prelimit_score"] = score.round(2)
    if "name" not in day.columns:
        from universe import STOCK_NAME_MAP

        day["name"] = day["ts_code"].map(STOCK_NAME_MAP).fillna(day["ts_code"])
    if "industry" not in day.columns:
        day["industry"] = ""
    from universe import theme_tags_for

    empty = day["industry"].fillna("").astype(str).str.strip().eq("")
    if empty.any():
        day.loc[empty, "industry"] = day.loc[empty, "ts_code"].map(
            lambda x: ",".join(theme_tags_for(x)[:2]) if theme_tags_for(x) else ""
        )
    day["industry"] = day["industry"].fillna("")
    # 全A扫描不用名称 hint（「光」会把晨光生物/东阳光误标成科技）
    name_for_tech = day["name"] if source != "market_daily" else pd.Series("", index=day.index)
    day["is_tech"] = [
        int(is_tech_theme(str(i), str(n))) for i, n in zip(day["industry"], name_for_tech)
    ]
    ranked = day.sort_values(["is_tech", "prelimit_score"], ascending=[False, False]).head(max(top * 4, 40))
    tags, notes, risks = [], [], []
    for idx, r in ranked.iterrows():
        t = []
        vr_i = float(r.get("vol_ratio_5_20") or 1)
        bias_i = float(r.get("bias_ma20") or 0)
        cl_i = float(r.get("close_loc") or 0.5)
        if float(r.get("prelimit_score") or 0) >= 55 and float(r.get("is_tech") or 0) == 1:
            t.append("theme_resonance")
        if vr_i >= 2.5:
            t.append("wash_auction")
        if bias_i >= 0.18:
            t.append("distribution_bait")
        if cl_i < 0.45 and float(r.get("close") or 0) > float(r.get("ma20") or 0):
            t.append("fake_breakout")
        if not t:
            t.append("theme_resonance" if float(r.get("is_tech") or 0) else "healthy_thrust")
        priority = [
            "distribution_bait",
            "wash_auction",
            "fake_breakout",
            "theme_resonance",
            "healthy_thrust",
            "late_seal_trap",
        ]
        t = sorted(set(t), key=lambda x: priority.index(x) if x in priority else 99)
        primary = t[0]
        tags.append("|".join(t))
        notes.append(f"{TAG_META.get(primary, (primary, ''))[0]}：{TAG_META.get(primary, ('', ''))[1]}")
        risks.append(
            int(any(x in t for x in ("distribution_bait", "wash_auction", "fake_breakout", "climax_dump")))
        )
    ranked = ranked.copy()
    ranked["smart_money_tags"] = tags
    ranked["smart_money_note"] = notes
    ranked["harvest_risk"] = risks
    ranked = ranked.sort_values(["is_tech", "prelimit_score"], ascending=[False, False]).head(top)
    keep = [
        x
        for x in [
            "ts_code",
            "name",
            "industry",
            "is_tech",
            "prelimit_score",
            "vol_ratio_5_20",
            "bias_ma20",
            "close_loc",
            "smart_money_tags",
            "smart_money_note",
            "harvest_risk",
        ]
        if x in ranked.columns
    ]
    out = ranked[keep].copy()
    out.insert(0, "event_date", pd.Timestamp(asof).strftime("%Y-%m-%d"))
    return out


def _prelimit_from_factor_pool(asof: pd.Timestamp) -> tuple[pd.DataFrame, dict]:
    meta = {"source": "factor_pool", "asof": str(pd.Timestamp(asof).date()), "n_universe": 0, "ok": False}
    if not FACTORS_CSV.exists():
        meta["note"] = "无因子池文件"
        return pd.DataFrame(), meta
    from universe import STOCK_NAME_MAP, theme_tags_for

    fac = pd.read_csv(FACTORS_CSV, parse_dates=["trade_date"], dtype={"ts_code": str}, low_memory=False)
    day = fac[fac["trade_date"] == asof].copy()
    if day.empty:
        day = fac[fac["trade_date"] == fac["trade_date"].max()].copy()
        asof = pd.Timestamp(day["trade_date"].iloc[0])
        meta["asof_used"] = str(asof.date())
    if "ret_1d" in day.columns:
        day = day[day["ret_1d"].fillna(0) < 0.095]
    day["name"] = day["ts_code"].map(STOCK_NAME_MAP).fillna(day["ts_code"])
    day["industry"] = day["ts_code"].map(lambda x: ",".join(theme_tags_for(x)[:2]) if theme_tags_for(x) else "")
    meta["n_universe"] = int(len(day))
    meta["ok"] = meta["n_universe"] > 0
    meta["asof"] = str(pd.Timestamp(asof).date())
    meta["note"] = "全A日线不可用，回退因子池"
    return day, meta


def _prelimit_scan(asof: pd.Timestamp, top: int = 15) -> tuple[pd.DataFrame, dict]:
    """优先全 A 日线截面；失败回退因子池。"""
    day = pd.DataFrame()
    meta: dict = {"source": "empty", "n_universe": 0, "ok": False, "asof": str(pd.Timestamp(asof).date())}
    try:
        day, meta = load_prelimit_cross_section(asof, fetch=True)
    except Exception as e:
        meta = {"source": "empty", "ok": False, "note": f"全A日线失败: {e}", "asof": str(pd.Timestamp(asof).date())}
        day = pd.DataFrame()
    if day is None or day.empty:
        day, meta = _prelimit_from_factor_pool(asof)
    scored = _score_prelimit_day(day, asof, top, source=str(meta.get("source") or ""))
    meta["n_scored"] = int(len(scored))
    meta["n_universe"] = int(meta.get("n_universe") or len(day))
    write_coverage(meta)
    return scored, meta


def build_recap_section(
    asof: pd.Timestamp,
    cont: pd.DataFrame,
    pre: pd.DataFrame,
    settle: pd.DataFrame,
    rules: dict | None = None,
    coverage: dict | None = None,
) -> str:
    cov = coverage or {}
    src = cov.get("source") or "factor_pool"
    n_uni = cov.get("n_universe")
    cov_line = (
        f"全A日线 n={n_uni}"
        if src == "market_daily"
        else f"因子池 n={n_uni}（全A日线未就绪则回退）"
    )
    ok_gate, gate_msg = can_propose_selection_engine(None, rules)
    lines = [
        "## 板后雷达（外挂审计 · 不进主链）",
        "",
        f"> 系统名：**板后雷达**（Banhou Radar）｜ 数据日 {asof.date()} ｜ "
        f"{datetime.now().strftime('%H:%M')} ｜ audit-only",
        "",
        "### 今日记录任务",
        "- 昨涨停延续候选（观察，非下单令）",
        f"- 明日涨停嗅探（覆盖：{cov_line}）",
        "- 主力行为学标签 + 次日结算 → `journal/weaknesses.md`",
        "- 命中反馈 → `audit_rules.json` 按 kind 收紧展示（不改主链）",
        "",
    ]
    if settle is not None and len(settle):
        rate = float(settle["hit_limit_next"].mean())
        lines += ["### 昨日预测结算", f"- 样本 {len(settle)}，次日涨停命中率 **{rate:.1%}**", ""]

    lines += ["### 昨涨停延续 Top（科技优先 · 经审计过滤）", ""]
    if cont is None or cont.empty:
        lines.append("_无过线标的（或已被审计规则过滤/暂停）_")
    else:
        lines += [
            "| # | 代码 | 名称 | 分 | 主力标签 | 收割风险 |",
            "|--:|------|------|---:|----------|:--------:|",
        ]
        for i, r in enumerate(cont.head(8).itertuples(index=False), 1):
            d = r._asdict() if hasattr(r, "_asdict") else dict(zip(cont.columns, r))
            tag = str(d.get("smart_money_tags") or "").split("|")[0]
            cn = TAG_META.get(tag, (tag, ""))[0]
            lines.append(
                f"| {i} | {d.get('ts_code')} | {d.get('name')} | {d.get('score_total')} | "
                f"{cn} | {d.get('harvest_risk')} |"
            )
        notes = cont["smart_money_note"].dropna().unique().tolist() if "smart_money_note" in cont.columns else []
        if notes:
            lines += ["", "### 主力行为学（今日课）", ""]
            for n in notes[:3]:
                lines.append(f"- {n}")

    lines += ["", "### 明日涨停嗅探 Top（经审计过滤）", ""]
    if pre is None or pre.empty:
        lines.append("_无（嗅探可能已暂停展示；原始预测仍写入 journal）_")
    else:
        lines += [
            "| # | 代码 | 名称 | 嗅探分 | 科技 | 主力标签 |",
            "|--:|------|------|-------:|:----:|----------|",
        ]
        for i, r in enumerate(pre.head(8).itertuples(index=False), 1):
            d = r._asdict() if hasattr(r, "_asdict") else dict(zip(pre.columns, r))
            tag = str(d.get("smart_money_tags") or "").split("|")[0]
            cn = TAG_META.get(tag, (tag, ""))[0]
            lines.append(
                f"| {i} | {d.get('ts_code')} | {d.get('name')} | {d.get('prelimit_score')} | "
                f"{d.get('is_tech')} | {cn} |"
            )

    lines += ["", format_evolve_section(rules), ""]
    gate_state = "开" if ok_gate else "关"
    lines += [
        "### 不足与改善",
        f"- 嗅探覆盖：`{src}` n={n_uni}。"
        + (" 全A日线已接入。" if src == "market_daily" else " 扩大需 `python -m limitup_continuation.market_daily`。"),
        "- journal 命中 → evolve 按 kind 自动收紧展示；**不进主链**。",
        f"- 晋升门 {gate_state}：`{gate_msg}`。须 `eligible_for_human_review` 后才允许人工提案；"
        "`python -m limitup_continuation.propose_selection` 硬闸，系统不写 SELECTION_ENGINE。",
        "",
    ]
    return "\n".join(lines)


def run(asof: str | None = None, score_pass: float | None = None) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    events = filter_universe(
        load_limit_events(ResearchConfig(start="2026-01-01", end=asof or "2099-12-31")),
        ResearchConfig(start="2026-01-01", end=asof or "2099-12-31"),
    )
    asof_ts = pd.Timestamp(asof) if asof else events["trade_date"].max()

    settle = settle_previous(asof_ts)
    write_weaknesses()
    rules = evolve_from_settlements()
    thr = float(score_pass if score_pass is not None else rules["filters"]["score_pass_continuation"])
    cfg = ResearchConfig(start="2026-01-01", end=asof or "2099-12-31", score_pass=thr)

    cont_raw = run_alert(str(asof_ts.date()), top=10, tech_only=True, score_pass=thr)
    cont = cont_raw
    if not cont.empty:
        day_ev = events[events["trade_date"] == asof_ts]
        ohlcv = load_ohlcv(cfg)
        fac = compute_event_factors(day_ev, ohlcv, cfg, show_progress=False)
        if not fac.empty:
            fac = apply_smart_money_tags(fac)
            cont = cont.drop(
                columns=[c for c in ("smart_money_tags", "smart_money_note", "harvest_risk") if c in cont.columns],
                errors="ignore",
            )
            cont = cont.merge(
                fac[["ts_code", "smart_money_tags", "smart_money_note", "harvest_risk"]],
                on="ts_code",
                how="left",
            )
        # 先全量记账，再按审计规则过滤展示
        append_predictions(
            asof_ts,
            cont[
                [
                    c
                    for c in ["ts_code", "name", "industry", "score_total", "smart_money_tags", "harvest_risk", "is_tech"]
                    if c in cont.columns
                ]
            ],
            kind="continuation",
        )
        cont = apply_audit_filters(cont, "continuation", rules)

    pre_raw, coverage = _prelimit_scan(asof_ts, top=15)
    pre = pre_raw
    if not pre.empty:
        pre = pre.copy()
        pre["universe_source"] = coverage.get("source")
        append_predictions(
            asof_ts,
            pre[
                [
                    c
                    for c in [
                        "ts_code",
                        "name",
                        "industry",
                        "prelimit_score",
                        "smart_money_tags",
                        "harvest_risk",
                        "is_tech",
                        "universe_source",
                    ]
                    if c in pre.columns
                ]
            ],
            kind="prelimit",
        )
        pre = apply_audit_filters(pre, "prelimit", rules)

    section = build_recap_section(asof_ts, cont, pre, settle, rules=rules, coverage=coverage)
    latest = OUT / "banhou_radar_latest.md"
    dated = OUT / f"banhou_radar_{asof_ts.strftime('%Y%m%d')}.md"
    latest.write_text(section + "\n", encoding="utf-8")
    dated.write_text(section + "\n", encoding="utf-8")
    print(section)
    print(f"wrote {latest}")
    print(f"wrote {OUT / 'audit_rules.json'}")
    ok_g, msg_g = can_propose_selection_engine(None, rules)
    print(f"BANHOU coverage={coverage.get('source')} n={coverage.get('n_universe')} scored={coverage.get('n_scored')}")
    print(f"BANHOU gate={'OPEN' if ok_g else 'BLOCKED'} {msg_g}")
    return {
        "asof": asof_ts,
        "continuation": cont,
        "prelimit": pre,
        "settle": settle,
        "rules": rules,
        "section": section,
        "coverage": coverage,
    }


def format_recap_section(as_of=None) -> str:
    latest = OUT / "banhou_radar_latest.md"
    try:
        asof_s = None if as_of is None else str(pd.Timestamp(as_of).date())
        run(asof_s)
    except Exception as e:
        if latest.exists():
            return latest.read_text(encoding="utf-8")
        return f"## 板后雷达（外挂审计）\n\n> 生成失败: {e}\n"
    return latest.read_text(encoding="utf-8") if latest.exists() else ""


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="板后雷达每日扫描")
    ap.add_argument("--asof", default=None)
    ap.add_argument(
        "--score-pass",
        type=float,
        default=None,
        help="覆盖 audit_rules 中的延续阈值；默认读自进化规则",
    )
    args = ap.parse_args(argv)
    run(args.asof, args.score_pass)


if __name__ == "__main__":
    main()
