#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""持仓聚焦复盘：持仓分析 + C策略 Top10 候选 + 净值跟踪。

供 daily_core 注入精简复盘；不写回 score_v3。

用法:
  python holdings_daily_focus.py
  python holdings_daily_focus.py --asof 20260724
"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from holdings_guardian import evaluate_guardian, format_action_digest, load_targets
from strategy_c_guidance import build_strategy_c_snapshot
from universe import STOCK_NAME_MAP, format_code_name_list
from candidate_score_table import merge_scoreboard_cols, scoreboard_table
import logging

ROOT = Path(__file__).resolve().parent
PRICE_PATH = ROOT / "data" / "input_data_with_factors.csv"
NAV_LOG = ROOT / "data" / "council_nav_log.csv"
OUT_DIR = ROOT / "output" / "guardian"


def _norm(s: str) -> str:
    return "".join(ch for ch in str(s) if ch.isdigit())[:8]


def _load_day_panel(codes: list[str], asof: str | None) -> tuple[pd.Timestamp, pd.DataFrame]:
    cols = [
        "trade_date", "ts_code", "close", "ret_1d", "ret_5d", "ret_20d",
        "bias_ma20", "ma20",
    ]
    raw = pd.read_csv(PRICE_PATH, low_memory=False)
    use = [c for c in cols if c in raw.columns]
    df = raw[use].copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df[df["ts_code"].isin(codes)]
    if asof:
        nd = _norm(asof)
        ts = pd.Timestamp(f"{nd[:4]}-{nd[4:6]}-{nd[6:8]}")
        df = df[df["trade_date"] <= ts]
    asof_ts = pd.Timestamp(df["trade_date"].max())
    day = df[df["trade_date"] == asof_ts].set_index("ts_code")
    return asof_ts, day


def _week_ret(px: pd.DataFrame, code: str, asof_ts: pd.Timestamp) -> float | None:
    sub = px[px["ts_code"] == code].sort_values("trade_date")
    if sub.empty:
        return None
    sub = sub[sub["trade_date"] <= asof_ts]
    if len(sub) < 2:
        return None
    dates = sub["trade_date"].tolist()
    t0 = dates[-6] if len(dates) >= 6 else dates[0]
    c0 = float(sub.loc[sub["trade_date"] == t0, "close"].iloc[0])
    c1 = float(sub.loc[sub["trade_date"] == asof_ts, "close"].iloc[0])
    if c0 <= 0:
        return None
    return c1 / c0 - 1.0


def format_holdings_focus_table(asof: str | None = None) -> str:
    targets = load_targets()
    names = targets["names"]
    active = {c: m for c, m in names.items() if float(m.get("weight", 0)) > 1e-9}
    codes = list(active.keys())
    asof_ts, day = _load_day_panel(codes, asof)
    px = pd.read_csv(
        PRICE_PATH, usecols=["trade_date", "ts_code", "close"], low_memory=False
    )
    px["trade_date"] = pd.to_datetime(px["trade_date"])

    snap = evaluate_guardian(asof_ts.strftime("%Y%m%d"))
    level_of = {a.ts_code: a for a in snap.names}

    lines = [
        f"## 持仓跟踪 · {asof_ts.strftime('%Y-%m-%d')}",
        "",
        f"> 目标 `data/guardian_targets.json` · 现金目标 "
        f"**{float(targets.get('cash_target', 0.12))*100:.0f}%** · "
        f"Guardian **{snap.traffic}** / DEFCON `{snap.crisis_level}`",
        "",
        "| 代码 | 名称 | 角色 | 目标 | 建议 | 灯 | 日收益 | 周收益 | bias20 | 要点 |",
        "|------|------|------|-----:|-----:|:--:|-------:|-------:|-------:|------|",
    ]
    for code, meta in sorted(active.items(), key=lambda x: -float(x[1]["weight"])):
        w = float(meta["weight"])
        role = str(meta.get("role", ""))
        name = str(meta.get("name") or STOCK_NAME_MAP.get(code, code))
        alert = level_of.get(code)
        sug = alert.suggested_w if alert else w
        lvl = alert.level if alert else "—"
        r1 = bias = None
        if code in day.index:
            if pd.notna(day.loc[code].get("ret_1d")):
                r1 = float(day.loc[code, "ret_1d"])
            if pd.notna(day.loc[code].get("bias_ma20")):
                bias = float(day.loc[code, "bias_ma20"])
        wr = _week_ret(px, code, asof_ts)
        tip = ""
        if alert and alert.reasons:
            tip = "; ".join(alert.reasons)[:28]
        elif alert:
            tip = (alert.action or "")[:28]
        lines.append(
            f"| {code} | {name} | {role} | {w*100:.1f}% | {sug*100:.1f}% | {lvl} | "
            f"{'—' if r1 is None else f'{r1*100:+.1f}%'} | "
            f"{'—' if wr is None else f'{wr*100:+.1f}%'} | "
            f"{'—' if bias is None else f'{bias*100:.1f}%'} | {tip or '—'} |"
        )
    lines.append("")
    return "\n".join(lines)


def format_c_top10(
    all_scores: pd.DataFrame,
    *,
    timing_bullish: bool | None = None,
    crisis_active: bool = False,
    crisis_level: str = "OK",
    crisis_exposure_cap: float | None = None,
    top_n: int = 10,
) -> str:
    snap = build_strategy_c_snapshot(
        all_scores,
        timing_bullish=timing_bullish,
        crisis_active=crisis_active,
        crisis_level=crisis_level,
        crisis_exposure_cap=crisis_exposure_cap,
    )
    pool = snap["c_pool"].head(top_n).copy()
    emit_note = ""
    try:
        from monday_e_plan import load_production_emit

        emit = load_production_emit()
        if not emit.empty:
            pool = emit.head(top_n).copy()
            emit_note = "名单=生产发出 signal_demo_top10，不是 eligible 全表重排。"
    except Exception:
        emit_note = ""
    reb = snap["rebalance"]
    if snap.get("crisis_active"):
        timing_s = f"危机 {snap.get('crisis_level')}"
    elif snap["timing_bullish"] is True:
        timing_s = "看多"
    elif snap["timing_bullish"] is False:
        timing_s = "看空"
    else:
        timing_s = "未确认"

    lines = [
        f"## C 策略候选 Top{top_n}",
        "",
        (
            f"> 换股/加仓**候选参考**，不是持仓清单；**持仓以 dual_account / Guardian 为准**。"
            f"择时 **{timing_s}** · **{snap['action']}** · "
            + (
                "今日调仓日"
                if reb["is_rebalance_day"]
                else f"距下次调仓约 {reb['days_to_next_rebalance']} 日"
            )
            +             f" · eligible {snap['n_eligible']} 只"
        ),
        "",
    ]
    if emit_note:
        lines += [f"> {emit_note} 执行只认 `output/monday_e_plan.json`。", ""]
    try:
        from long_portfolio_recap import soft_risk_new_entry_blocked

        blocked, why = soft_risk_new_entry_blocked(all_scores)
        if blocked:
            lines.append(
                f"> **软风控禁止新开**（{why}）。下方列表仅存档；"
                f"仓位看 **Guardian + 实盘持仓**，勿据此加仓。\n"
            )
            lines.append("")
    except Exception as exc:
        logging.warning("[SILENT-FAIL] 软风控提示段生成失败: %s", exc)
        pass
    if pool.empty:
        lines.append("> 暂无 eligible 候选（或 soft risk-off 置空 TopN）。\n")
        return "\n".join(lines)

    pool = merge_scoreboard_cols(pool, all_scores)
    lines += [
        scoreboard_table(pool, n=len(pool)),
        "",
        "> 表内 final 是 overlay（0.65×v3_rank+0.35×ml_rank），不是生产排序。买卖认 monday_e_plan。",
    ]
    held = {
        c
        for c, m in load_targets()["names"].items()
        if float(m.get("weight", 0)) > 1e-9
    }
    overlap = [c for c in pool["ts_code"].tolist() if c in held]
    lines += [
        "",
        f"**与持仓重叠**：{format_code_name_list(overlap) if overlap else '无'}",
        "",
    ]
    return "\n".join(lines)


def append_nav_log(asof: str | None = None) -> dict[str, Any]:
    targets = load_targets()
    names = {
        c: float(m["weight"])
        for c, m in targets["names"].items()
        if float(m.get("weight", 0)) > 1e-9
    }
    cash = float(targets.get("cash_target", 0.12))
    wsum = sum(names.values())
    if wsum + cash > 1 + 1e-6 and wsum > 0:
        scale = (1 - cash) / wsum
        names = {c: w * scale for c, w in names.items()}

    asof_ts, day = _load_day_panel(list(names), asof)
    asof_s = asof_ts.strftime("%Y-%m-%d")

    day_ret = 0.0
    for c, w in names.items():
        if c in day.index and pd.notna(day.loc[c].get("ret_1d")):
            day_ret += w * float(day.loc[c, "ret_1d"])

    if NAV_LOG.exists():
        log = pd.read_csv(NAV_LOG)
    else:
        log = pd.DataFrame(
            columns=["trade_date", "nav", "day_ret", "invested", "cash", "note"]
        )

    log["trade_date"] = log["trade_date"].astype(str)
    log = log[log["trade_date"] != asof_s]

    if log.empty:
        row = {
            "trade_date": asof_s,
            "nav": 1.0,
            "day_ret": 0.0,
            "invested": round(sum(names.values()), 4),
            "cash": cash,
            "note": "建仓基准日（净值=1）",
        }
    else:
        prev_nav = float(log["nav"].iloc[-1])
        row = {
            "trade_date": asof_s,
            "nav": round(prev_nav * (1.0 + day_ret), 6),
            "day_ret": round(day_ret, 6),
            "invested": round(sum(names.values()), 4),
            "cash": cash,
            "note": "纸面·目标权重",
        }

    log = pd.concat([log, pd.DataFrame([row])], ignore_index=True)
    NAV_LOG.parent.mkdir(parents=True, exist_ok=True)
    log.to_csv(NAV_LOG, index=False)
    return row


def format_nav_section() -> str:
    if not NAV_LOG.exists():
        return (
            "## 净值跟踪\n\n"
            "> 尚无记录。复盘后写入 `data/council_nav_log.csv`。\n"
        )
    log = pd.read_csv(NAV_LOG).sort_values("trade_date")
    if log.empty:
        return "## 净值跟踪\n\n> 空日志。\n"
    first, last = float(log["nav"].iloc[0]), float(log["nav"].iloc[-1])
    total = last / first - 1.0 if first else 0.0
    peak = log["nav"].cummax()
    dd = float((log["nav"] / peak - 1.0).min())
    lines = [
        "## 净值跟踪（目标仓 · 纸面，周一实盘后可改持仓权重）",
        "",
        f"- 区间：**{log['trade_date'].iloc[0]} → {log['trade_date'].iloc[-1]}**"
        f"（{len(log)} 日）",
        f"- 累计：**{total*100:+.2f}%** · 净值 **{last:.4f}** · "
        f"最大回撤 **{dd*100:.2f}%**",
        f"- 日志：`data/council_nav_log.csv`",
        "",
        "| 日期 | 净值 | 日收益 | 投入 |",
        "|------|-----:|-------:|-----:|",
    ]
    for _, r in log.tail(10).iterrows():
        lines.append(
            f"| {r['trade_date']} | {float(r['nav']):.4f} | "
            f"{float(r['day_ret'])*100:+.2f}% | {float(r['invested'])*100:.0f}% |"
        )
    lines.append("")
    return "\n".join(lines)


def _guardian_detail_table(snap) -> str:
    lines = [
        "",
        "| 代码 | 名称 | 目标 | 建议 | 灯 | 动作 |",
        "|------|------|-----:|-----:|:--:|------|",
    ]
    for a in sorted(snap.names, key=lambda x: -x.target_w):
        lines.append(
            f"| {a.ts_code} | {a.name} | {a.target_w*100:.1f}% | "
            f"{a.suggested_w*100:.1f}% | {a.level} | {a.action} |"
        )
    lines.append("")
    return "\n".join(lines)



def format_holdings_us_mapping_section(asof: str | None = None) -> str:
    """持仓日报首页：持仓股 ↔ 美股主锚（中文名）+ RS/相关性。audit-only。"""
    try:
        from us_peer_stats import peer_snapshot, us_name_zh
    except Exception as exc:
        return (
            "## 持仓美股映射（audit-only）\n\n"
            f"> 模块不可用：{type(exc).__name__}: {exc}\n"
        )

    targets = load_targets()
    names = targets.get("names") or {}
    active = [
        (c, m) for c, m in names.items() if float(m.get("weight", 0) or 0) > 1e-9
    ]
    if not active:
        hp = ROOT / "data" / "holdings.json"
        if hp.is_file():
            import json as _json

            rows = _json.loads(hp.read_text(encoding="utf-8"))
            active = [
                (
                    str(r.get("ts_code")),
                    {
                        "name": r.get("name"),
                        "role": r.get("role"),
                        "weight": (r.get("position_pct") or 0) / 100.0,
                    },
                )
                for r in rows
                if r.get("ts_code")
            ]
    if not active:
        return "## 持仓美股映射（audit-only）\n\n> 暂无持仓\n"

    def pct(x):
        return "—" if x is None else f"{float(x) * 100:+.1f}%"

    def corr(x):
        return "—" if x is None else f"{float(x):+.2f}"

    lines = [
        "## 持仓美股映射（首页 · audit-only）",
        "",
        "> A股持仓 → 美股主锚（代码 + 中文名）· RS20 · corr20/60；不写回 score_v3",
        "",
        "| A股 | 名称 | 角色 | 美股锚 | 美股中文名 | 关系 | RS20 | corr20 | corr60 |",
        "|------|------|------|--------|------------|------|-----:|-------:|-------:|",
    ]
    for code, meta in sorted(active, key=lambda x: -float(x[1].get("weight", 0) or 0)):
        a_name = meta.get("name") or STOCK_NAME_MAP.get(code, code)
        role = meta.get("role") or "—"
        try:
            snap = peer_snapshot(code, ensure_cache=False)
        except Exception:
            lines.append(f"| {code} | {a_name} | {role} | — | — | — | — | — | — |")
            continue
        us = snap.get("top_us") or "—"
        us_zh = snap.get("top_us_name_zh") or us_name_zh(us, snap.get("top_us_name"))
        rel = snap.get("top_relation") or "—"
        lines.append(
            f"| {code} | {a_name} | {role} | {us} | {us_zh} | {rel} | "
            f"{pct(snap.get('rs_20d'))} | {corr(snap.get('corr_20d'))} | {corr(snap.get('corr_60d'))} |"
        )
    lines += [
        "",
        "> 口径：RS20 = A 20日收益 − 美股锚 20日收益；corr 为共同交易日日收益相关。"
        "详情见看板「单股深挖 → 美股映射」。",
        "",
    ]
    return "\n".join(lines)


def build_focus_recap(
    all_scores: pd.DataFrame | None = None,
    *,
    asof: str | None = None,
    timing_bullish: bool | None = None,
    crisis_active: bool = False,
    crisis_level: str = "OK",
    crisis_exposure_cap: float | None = None,
) -> str:
    if all_scores is None:
        all_scores = pd.read_csv(ROOT / "output" / "signal_demo_all.csv")

    snap = evaluate_guardian(asof)
    append_nav_log(asof or snap.asof)

    body = "\n".join(
        [
            format_action_digest(snap),
            format_holdings_focus_table(asof or snap.asof),
            format_holdings_us_mapping_section(asof or snap.asof),
            format_c_top10(
                all_scores,
                timing_bullish=timing_bullish,
                crisis_active=crisis_active,
                crisis_level=crisis_level,
                crisis_exposure_cap=crisis_exposure_cap,
                top_n=10,
            ),
            format_nav_section(),
            "<details><summary>Guardian 建议权重明细</summary>",
            _guardian_detail_table(snap),
            "</details>",
            "",
        ]
    )
    full = "\n".join(
        [
            f"# 持仓日报 · {datetime.now().strftime('%Y-%m-%d')}",
            "",
            f"> 数据日 **{snap.asof}** · {datetime.now().strftime('%H:%M')} · "
            "**只看本文件**：持仓行动 / 持仓表 / 美股映射 / C Top10(参考) / 净值",
            "",
            body,
        ]
    )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "holdings_daily_focus_latest.md").write_text(full, encoding="utf-8")
    return body


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", default=None)
    args = ap.parse_args()
    body = build_focus_recap(asof=args.asof)
    print((OUT_DIR / "holdings_daily_focus_latest.md").read_text(encoding="utf-8"))
    print("wrote", OUT_DIR / "holdings_daily_focus_latest.md")


if __name__ == "__main__":
    main()
