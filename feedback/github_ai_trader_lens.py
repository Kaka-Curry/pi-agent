# -*- coding: utf-8 -*-
"""
GitHub AI Trader 参考 · 本地 Agent 透镜（audit-only，不参与 score_v3 / Top10）。

参考开源项目（非本地 ai_trader）：
  - HKUDS/AI-Trader — Agent 原生信号分类（watch / discuss / action）
  - jason8745/llm-agent-trader — 风险/技术复合判断
  - YoungCan-Wang/WyckoffTradingAgent — 量价筛选思路（breakout / pullback 扫描）

运行：
  python feedback/github_ai_trader_lens.py

输出：
  output/github_ai_trader_lens.json
  output/github_ai_trader_lens.md
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUTPUT = ROOT / "output"
OUT_JSON = OUTPUT / "github_ai_trader_lens.json"
OUT_MD = OUTPUT / "github_ai_trader_lens.md"

TOP10_CSV = OUTPUT / "signal_demo_top10.csv"
ALL_CSV = OUTPUT / "signal_demo_all.csv"
DUAL_CSV = OUTPUT / "v3_dual_ranking_daily.csv"
HOLDINGS_JSON = ROOT / "data" / "holdings.json"

GITHUB_REPOS = [
    ("HKUDS/AI-Trader", "Agent 原生交易平台 · 集体信号与 copy trade"),
    ("jason8745/llm-agent-trader", "LLM 回测 · 风险/技术分析模块"),
    ("YoungCan-Wang/WyckoffTradingAgent", "Wyckoff 量价筛选 Agent"),
]


def _fetch_github_repo(full_name: str) -> dict[str, Any]:
    url = f"https://api.github.com/repos/{full_name}"
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode())
        return {
            "full_name": full_name,
            "stars": data.get("stargazers_count"),
            "updated_at": data.get("updated_at"),
            "html_url": data.get("html_url"),
            "description": (data.get("description") or "")[:160],
            "status": "ok",
        }
    except Exception as exc:
        return {"full_name": full_name, "status": "error", "message": str(exc)}


def _load_csv(path: Path) -> pd.DataFrame:
    if not path.is_file():
        return pd.DataFrame()
    try:
        return pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        return pd.read_csv(path)


def _load_holdings() -> list[dict]:
    if not HOLDINGS_JSON.is_file():
        return []
    try:
        rows = json.loads(HOLDINGS_JSON.read_text(encoding="utf-8"))
        return [h for h in rows if int(h.get("shares") or 0) > 0]
    except (json.JSONDecodeError, OSError):
        return []


def _load_dual() -> pd.DataFrame:
    return _load_csv(DUAL_CSV)


def _dual_intersection_codes(dual: pd.DataFrame) -> set[str]:
    if dual.empty or "section" not in dual.columns:
        return set()
    sub = dual[dual["section"] == "intersection"]
    return {str(c).upper() for c in sub["ts_code"].dropna()}


def _classify_lens(row: pd.Series, *, held: bool, in_consensus: bool) -> tuple[str, list[str]]:
    reasons: list[str] = []
    score = float(row.get("score_v3") or row.get("score_v2_core") or 0)
    trend = float(row.get("score_trend_60") or 0)
    vol = float(row.get("vol_factor") or 1.0)
    crowding = row.get("crowding_flag")
    crowding_hit = bool(crowding) if not isinstance(crowding, str) else crowding.lower() in ("1", "true", "yes", "high")
    cs = float(row.get("crowding_score") or 0)
    inertia = row.get("inertia_risk_flag")
    inertia_hit = bool(inertia) if not isinstance(inertia, str) else inertia.lower() in ("1", "true", "yes")
    breakout = row.get("breakout_candidate_flag")
    breakout_hit = bool(breakout) if not isinstance(breakout, str) else breakout.lower() in ("1", "true", "yes")

    if in_consensus and score >= 0.55:
        reasons.append("主副榜强共识")
        return "action", reasons
    if held and score < 0.45 and trend < 0.4:
        reasons.append("持仓弱趋势+低分")
        return "discuss", reasons
    if breakout_hit and score >= 0.5:
        reasons.append("突破候选+分数达标")
        return "action", reasons
    if crowding_hit or cs >= 0.78 or inertia_hit:
        reasons.append("拥挤或惯性风险")
        return "discuss", reasons
    if trend < 0.35 and vol > 0.45:
        reasons.append("弱趋势+高波动")
        return "discuss", reasons
    if score >= 0.6 and not held:
        reasons.append("Top 分位候选")
        return "discuss", reasons
    return "watch", reasons or ["常规跟踪"]


def _portfolio_risk_flags(holdings: list[dict]) -> list[str]:
    flags: list[str] = []
    if not holdings:
        return flags
    pcts = [float(h.get("position_pct") or 0) for h in holdings]
    total = sum(pcts)
    if total > 0:
        top = max(pcts)
        if top >= 25:
            flags.append(f"单票仓位偏重（最高 {top:.1f}%）")
        if len(holdings) <= 3:
            flags.append("持仓数量过少，集中度偏高")
    roles = [str(h.get("role") or "") for h in holdings]
    if roles.count("unknown") >= len(roles) // 2:
        flags.append("多数持仓未标注角色（核心/观察）")
    return flags


def _enrich_row(row: pd.Series, all_df: pd.DataFrame, dual: pd.DataFrame) -> pd.Series:
    code = str(row.get("ts_code", "")).upper()
    if not all_df.empty and code in all_df["ts_code"].astype(str).str.upper().values:
        extra = all_df[all_df["ts_code"].astype(str).str.upper() == code].iloc[0]
        for col in ("score_trend_60", "vol_factor", "vol_20d", "macro_regime_flag", "trading_regime"):
            if col in extra.index and (col not in row.index or pd.isna(row.get(col))):
                row[col] = extra[col]
    if not dual.empty and code in dual["ts_code"].astype(str).str.upper().values:
        dextra = dual[dual["ts_code"].astype(str).str.upper() == code].iloc[0]
        for col in (
            "section",
            "suggested_action_hint",
            "crowding_flag",
            "inertia_risk_flag",
            "breakout_candidate_flag",
            "crowding_score",
        ):
            if col in dextra.index:
                row[col] = dextra[col]
    return row


def build_lens() -> dict[str, Any]:
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    top10 = _load_csv(TOP10_CSV)
    all_df = _load_csv(ALL_CSV)
    dual = _load_dual()
    holdings = _load_holdings()
    held_codes = {str(h["ts_code"]).upper() for h in holdings}
    consensus = _dual_intersection_codes(dual)
    trade_date = str(top10["trade_date"].iloc[0]) if not top10.empty and "trade_date" in top10.columns else ""

    github_refs = [_fetch_github_repo(name) for name, _ in GITHUB_REPOS]

    lens_rows: list[dict[str, Any]] = []
    if not top10.empty:
        for _, raw in top10.iterrows():
            row = _enrich_row(raw.copy(), all_df, dual)
            code = str(row.get("ts_code", "")).upper()
            cat, reasons = _classify_lens(
                row,
                held=code in held_codes,
                in_consensus=code in consensus,
            )
            lens_rows.append(
                {
                    "ts_code": code,
                    "name": row.get("name", ""),
                    "source": "top10",
                    "category": cat,
                    "score_v3": row.get("score_v3"),
                    "rank_today_v3": row.get("rank_today_v3"),
                    "held": code in held_codes,
                    "in_dual_consensus": code in consensus,
                    "reasons": reasons,
                }
            )

    for h in holdings:
        code = str(h["ts_code"]).upper()
        if any(r["ts_code"] == code for r in lens_rows):
            for r in lens_rows:
                if r["ts_code"] == code:
                    r["source"] = "top10+holding"
            continue
        sub = all_df[all_df["ts_code"].astype(str).str.upper() == code]
        if sub.empty:
            lens_rows.append(
                {
                    "ts_code": code,
                    "name": h.get("name", ""),
                    "source": "holding",
                    "category": "discuss",
                    "score_v3": None,
                    "held": True,
                    "in_dual_consensus": code in consensus,
                    "reasons": ["持仓无最新打分"],
                }
            )
            continue
        row = _enrich_row(sub.iloc[0].copy(), all_df, dual)
        cat, reasons = _classify_lens(row, held=True, in_consensus=code in consensus)
        lens_rows.append(
            {
                "ts_code": code,
                "name": h.get("name", row.get("name", "")),
                "source": "holding",
                "category": cat,
                "score_v3": row.get("score_v3"),
                "held": True,
                "in_dual_consensus": code in consensus,
                "reasons": reasons,
            }
        )

    risk_flags = _portfolio_risk_flags(holdings)
    by_cat = {
        "action": [r for r in lens_rows if r["category"] == "action"],
        "discuss": [r for r in lens_rows if r["category"] == "discuss"],
        "watch": [r for r in lens_rows if r["category"] == "watch"],
    }

    macro: dict[str, str] = {}
    src = dual if not dual.empty else all_df
    if not src.empty:
        for col in ("macro_regime_flag", "trading_regime", "portfolio_risk_budget_cap"):
            if col in src.columns:
                vals = src[col].dropna().astype(str)
                if not vals.empty:
                    macro[col] = vals.iloc[0]

    return {
        "generated_at": generated,
        "trade_date": trade_date,
        "status": "ok" if lens_rows else "empty",
        "github_refs": github_refs,
        "github_sources": [
            {"repo": name, "note": note, "url": f"https://github.com/{name}"}
            for name, note in GITHUB_REPOS
        ],
        "macro": macro,
        "portfolio_risk_flags": risk_flags,
        "counts": {k: len(v) for k, v in by_cat.items()},
        "lens_rows": lens_rows,
        "by_category": by_cat,
        "disclaimer": "audit-only：仅作信息跟踪与开源思路参考，不构成投资建议，不改变 score_v3 / Top10。",
    }


def write_markdown(payload: dict[str, Any]) -> str:
    lines = [
        "# GitHub AI Trader 参考 · 本地 Agent 透镜",
        "",
        f"生成时间：{payload.get('generated_at', '—')}",
        f"交易日：{payload.get('trade_date') or '—'}",
        "",
        "## 参考开源项目",
    ]
    for ref in payload.get("github_refs") or []:
        if ref.get("status") == "ok":
            lines.append(
                f"- [{ref['full_name']}]({ref['html_url']}) ⭐{ref.get('stars')} · {ref.get('description', '')}"
            )
        else:
            lines.append(f"- {ref.get('full_name')}（元数据拉取失败）")
    lines.extend(["", "## 组合风险提示"])
    flags = payload.get("portfolio_risk_flags") or []
    lines.extend([f"- {f}" for f in flags] if flags else ["- 无额外风险提示"])
    lines.extend(["", "## 信号透镜"])
    for cat, title in (("action", "Action · 可执行关注"), ("discuss", "Discuss · 需讨论"), ("watch", "Watch · 观察")):
        rows = (payload.get("by_category") or {}).get(cat) or []
        lines.append(f"\n### {title}（{len(rows)}）")
        for r in rows[:12]:
            tag = "持仓" if r.get("held") else "候选"
            lines.append(
                f"- {r.get('ts_code')} {r.get('name')} [{tag}] — {', '.join(r.get('reasons') or [])}"
            )
    lines.extend(["", payload.get("disclaimer", ""), ""])
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="GitHub AI Trader 本地透镜")
    parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    payload = build_lens()
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(write_markdown(payload), encoding="utf-8")
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")
    print(
        f"action={payload['counts'].get('action', 0)} "
        f"discuss={payload['counts'].get('discuss', 0)} "
        f"watch={payload['counts'].get('watch', 0)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
