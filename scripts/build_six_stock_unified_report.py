#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the six-stock unified report: weekly tape + seven-tier + D-level.

The D-level is read from the live TickFlow financial API meta, so the report
cannot drift from the unified SOP. Local files provide the seven-tier profile,
financial score, forensic flags and weekly tape.
"""
from __future__ import annotations

import csv
import json
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
SELECTOR = Path("/Users/kaka/stock-selector/output")
API = "http://127.0.0.1:3019/api/financials/analyze"

CODES = [
    ("300058.SZ", "蓝色光标"),
    ("301171.SZ", "易点天下"),
    ("300071.SZ", "福石控股"),
    ("300418.SZ", "昆仑万维"),
    ("300724.SZ", "捷佳伟创"),
    ("300751.SZ", "迈为股份"),
]


def _load(path: Path, key: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rows = data.get(key) or data.get("items") or []
    return {str(r.get("code") or r.get("ts_code") or "").upper(): r for r in rows}


def _meta(code: str) -> dict:
    body = json.dumps({"symbol": code, "focus": ""}).encode()
    req = urllib.request.Request(API, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            line = resp.readline().decode("utf-8", errors="ignore").strip()
        return json.loads(line) if line else {}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def _pct(v, digits=1):
    try:
        return f"{float(v)*100:+.{digits}f}%"
    except (TypeError, ValueError):
        return "—"


def main() -> int:
    outdir = OUT / "research"
    outdir.mkdir(parents=True, exist_ok=True)
    company = _load(OUT / "company_diligence_latest.json", "items")
    fin_score = _load(SELECTOR / "fin_score_v1.json", "rows")
    forensic = _load(SELECTOR / "fin_forensic_latest.json", "rows")
    weekly = {}
    try:
        with (outdir / "six_stocks_week_20261106.csv").open("r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                weekly[str(row.get("code") or "").upper()] = row
    except OSError:
        weekly = {}

    rows = []
    for code, name in CODES:
        c = company.get(code, {})
        s = fin_score.get(code.split(".")[0], {})
        f = forensic.get(code.split(".")[0], {})
        w = weekly.get(code, {})
        m = _meta(code)
        rows.append({
            "code": code,
            "name": name,
            "weekly_return": w.get("wk_ret"),
            "weekly_excess": None,
            "company_tier": c.get("tier") or m.get("company_tier"),
            "company_label": c.get("tier_label") or m.get("company_tier_label"),
            "company_score": c.get("total_score") or m.get("company_total_score"),
            "scores": c.get("scores") or m.get("company_scores") or {},
            "fin_score": s.get("score") if s.get("score") is not None else m.get("fin_score"),
            "fin_coverage": s.get("coverage") or s.get("total_coverage"),
            "fin_state": s.get("level") or m.get("fin_state"),
            "forensic_level": m.get("forensic_level"),
            "valuation": m.get("valuation_rating"),
            "tier_ceiling": m.get("tier_ceiling"),
            "tier_reasons": m.get("tier_reasons") or [],
            "data_gaps": m.get("data_gaps") or [],
            "risk_signals": (f.get("flags") or [])[:5],
        })

    payload = {
        "schema": "POLARIS_SIX_STOCK_UNIFIED/v1",
        "generated_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "as_of": "2026-11-06",
        "rows": rows,
    }
    (outdir / "six_stock_unified_20261108.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    lines = [
        "# 六只统一画像 · 2026-11-08",
        "",
        "> 口径：七档公司画像（S/A/B/C/D/E/X）+ 财务筛查 + 疑点分 + 估值 + D0–D5 决策上限。",
        "> 七档回答“公司质量/池资格”；D 层级回答“当前研究/执行状态”。",
        "",
        "| 代码 | 名称 | 上周 | 七档 | 总分 | 六维：业务/成长/管理层/盈利/负债/估值 | 财务筛查 | 疑点 | 估值 | D 上限 |",
        "|---|---|---:|---|---:|---|---|---|---|---:|---|",
    ]
    for r in rows:
        sc = r["scores"]
        dims = "/".join(str(int(sc.get(k) or 0)) for k in (
            "business_quality", "growth_industry", "management_alignment",
            "earnings_quality", "balance_sheet", "valuation",
        ))
        lines.append(
            f"| {r['code']} | {r['name']} | {_pct(r['weekly_return'])} | "
            f"**{r['company_tier']} {r['company_label']}** | {r['company_score']} | {dims} | "
            f"{r['fin_score']} / {r['fin_coverage']}% / {r['fin_state']} | "
            f"{r['forensic_level']} | {r['valuation']} | **{r['tier_ceiling']}** |"
        )
    lines += ["", "## 逐票结论", ""]
    for r in rows:
        lines.append(f"### {r['name']} {r['code']}")
        lines.append(f"- 七档：**{r['company_tier']} {r['company_label']}**，总分 {r['company_score']}。")
        lines.append(f"- 财务筛查：{r['fin_score']} / 覆盖 {r['fin_coverage']}% / {r['fin_state']}；疑点 {r['forensic_level']}；估值 {r['valuation']}。")
        if r["tier_reasons"]:
            lines.append("- 结论上限：" + "；".join(str(x) for x in r["tier_reasons"]))
        if r["risk_signals"]:
            lines.append("- 主要信号：" + "；".join(str(x.get("title") if isinstance(x, dict) else x) for x in r["risk_signals"][:3]))
        if r["data_gaps"]:
            lines.append("- DATA_GAP：" + "；".join(str(x) for x in r["data_gaps"]))
        lines.append("")
    lines += [
        "## 统一读法",
        "",
        "- `X/E` 公司画像 → D 最高 D1；`D` → 最高 D2；`S/A/B/C` 不额外压级。",
        "- 市场闸门、疑点分、财务覆盖、估值仍各自可以压级；最终取最低。",
        "- D1 是研究层面的“暂不纳入”，不是卖出/做空指令。",
        "",
        "> ⚠️ 本内容由 AI 基于公开行情、财务与北极星研究数据生成，仅客观陈述研究状态，不构成任何投资建议或买卖指令。",
    ]
    (outdir / "six_stock_unified_20261108.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {outdir / 'six_stock_unified_20261108.md'}")
    for r in rows:
        print(r["code"], r["company_tier"], r["fin_state"], r["forensic_level"], r["valuation"], r["tier_ceiling"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
