# -*- coding: utf-8 -*-
"""
TradingAgents 风格侧车透镜（audit-only，不参与 score_v3 / Top10）。

默认 Ollama 多角色辩论；--mode full 尝试 ~/TradingAgents LangGraph。

调用方：run_v2_signal_daily.command [3g]；桌面中心。
用户指令：Phase 1 + TradingAgents 侧车。

输出：output/trading_agents_lens.json|.md
读：signal_demo_top10.csv (ts_code, score_v3, trade_date=YYYY-MM-DD)。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ollama_client import generate, is_up  # noqa: E402

HOME = Path.home()
TA_ROOT = Path(os.environ.get("TRADINGAGENTS_ROOT", str(HOME / "TradingAgents")))
OUTPUT = ROOT / "output"
TOP10_CSV = OUTPUT / "signal_demo_top10.csv"
OUT_JSON = OUTPUT / "trading_agents_lens.json"
OUT_MD = OUTPUT / "trading_agents_lens.md"

ROLES = [
    ("technical", "技术分析师", "只谈趋势/波动/量价与 score_v3 分项，不下买卖指令。"),
    ("bull", "多头研究员", "列出支持继续观察/持有的论据，承认风险。"),
    ("bear", "空头研究员", "列出反对追高或需减仓的论据。"),
    ("risk", "风控官", "从拥挤度、惯性、回撤角度给风险等级 low/mid/high。"),
    ("manager", "组合经理", "综合四方，给出 watch/discuss/action 之一，并一句纪律。"),
]


def _load_top(n: int) -> pd.DataFrame:
    if not TOP10_CSV.is_file():
        return pd.DataFrame()
    return pd.read_csv(TOP10_CSV, encoding="utf-8-sig").head(n)


def _row_brief(r: pd.Series) -> str:
    keys = [
        "ts_code",
        "name",
        "trade_date",
        "close",
        "score_v3",
        "rank_today_v3",
        "score_v2_core",
        "score_trend_60",
        "vol_factor",
        "theme_tags",
    ]
    d = {k: r.get(k) for k in keys if k in r.index}
    return json.dumps(d, ensure_ascii=False)


def _debate_local(row: pd.Series) -> dict[str, Any]:
    """Single-shot multi-role debate via /api/generate (faster than 5× chat)."""
    code = str(row.get("ts_code", ""))
    name = str(row.get("name", ""))
    brief = _row_brief(row)
    role_lines = "\n".join(f"- {k}（{title}）：{instr}" for k, title, instr in ROLES)
    prompt = f"""对以下 A 股截面做 TradingAgents 风格五方简评（非投资建议）。
标的：{code} {name}
截面 JSON：{brief}

请严格输出 JSON（不要 markdown），格式：
{{"technical":"...","bull":"...","bear":"...","risk":"...","manager":"...","decision":"watch|discuss|action"}}
各方 ≤80 字。decision 只能是 watch/discuss/action 之一。
角色说明：
{role_lines}
"""
    transcript: dict[str, str] = {}
    decision = "discuss"
    try:
        raw = generate(prompt, temperature=0.2, timeout=180)
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            obj = json.loads(raw[start : end + 1])
            for k, _, _ in ROLES:
                if k in obj:
                    transcript[k] = str(obj[k])
            d = str(obj.get("decision", "discuss")).lower().strip()
            if d in ("watch", "discuss", "action"):
                decision = d
        else:
            transcript["manager"] = raw[:400]
    except Exception as exc:
        transcript["manager"] = f"[error] {exc}"
    return {
        "ts_code": code,
        "name": name,
        "mode": "ollama_debate",
        "decision": decision,
        "transcript": transcript,
    }


def _try_full_graph(code: str, trade_date: str) -> dict[str, Any] | None:
    if not TA_ROOT.is_dir():
        return None
    sys.path.insert(0, str(TA_ROOT))
    try:
        from tradingagents.default_config import DEFAULT_CONFIG
        from tradingagents.graph.trading_graph import TradingAgentsGraph
    except Exception as exc:
        return {"status": "import_error", "message": str(exc)}
    cfg = DEFAULT_CONFIG.copy()
    cfg["llm_provider"] = "ollama"
    cfg["deep_think_llm"] = os.environ.get("OLLAMA_MODEL", "qwen3:14b")
    cfg["quick_think_llm"] = os.environ.get("OLLAMA_MODEL", "qwen3:14b")
    cfg["backend_url"] = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
    if not str(cfg["backend_url"]).startswith("http"):
        cfg["backend_url"] = f"http://{cfg['backend_url']}"
    cfg["max_debate_rounds"] = 1
    cfg["output_language"] = "Chinese"
    try:
        symbol = code.split(".")[0]
        ta = TradingAgentsGraph(debug=False, config=cfg)
        date_arg = trade_date.replace("-", "")[:8] if trade_date else datetime.now().strftime("%Y%m%d")
        _, decision = ta.propagate(symbol, date_arg)
        return {"status": "ok", "decision": str(decision)[:2000]}
    except Exception as exc:
        return {"status": "runtime_error", "message": str(exc)[:500]}


def _render_md(payload: dict[str, Any]) -> str:
    lines = [
        "# TradingAgents 侧车透镜（audit-only）",
        "",
        f"- 生成时间：{payload['generated_at']}",
        f"- 模式：{payload.get('mode')}",
        f"- Ollama：{'UP' if payload.get('ollama_up') else 'DOWN'}",
        "",
    ]
    for r in payload.get("rows") or []:
        lines.append(f"## {r.get('ts_code')} {r.get('name', '')} → `{r.get('decision')}`")
        tr = r.get("transcript") or {}
        for k, title, _ in ROLES:
            if k in tr:
                lines.append(f"- **{title}**：{tr[k]}")
        if r.get("full_graph"):
            lines.append(f"- **full graph**：{r['full_graph']}")
        lines.append("")
    lines.extend(
        [
            "## 纪律",
            "- 侧车辩论不改 score_v3；与主分冲突时以主分为准。",
            "- full 模式依赖 TradingAgents 数据源，A 股常失败，默认以 Ollama 辩论为准。",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-symbols", type=int, default=3)
    ap.add_argument("--mode", choices=("local", "full"), default="local")
    args = ap.parse_args()

    OUTPUT.mkdir(parents=True, exist_ok=True)
    top = _load_top(args.max_symbols)
    ollama_up = is_up()
    rows: list[dict[str, Any]] = []

    if top.empty:
        payload = {
            "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "mode": args.mode,
            "ollama_up": ollama_up,
            "rows": [],
            "audit_only": True,
            "primary_score": "score_v3",
        }
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        OUT_MD.write_text("# TradingAgents 透镜\n\n无 Top10。\n", encoding="utf-8")
        print("no top10")
        return 0

    if not ollama_up and args.mode == "local":
        print("Ollama down; skip local debate", file=sys.stderr)
        payload = {
            "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "mode": args.mode,
            "ollama_up": False,
            "rows": [],
            "audit_only": True,
            "primary_score": "score_v3",
            "message": "ollama_down",
        }
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        OUT_MD.write_text(_render_md(payload), encoding="utf-8")
        return 0

    for _, r in top.iterrows():
        if args.mode == "local":
            item = _debate_local(r)
        else:
            item = {
                "ts_code": str(r.get("ts_code")),
                "name": str(r.get("name", "")),
                "mode": "full",
                "decision": "discuss",
                "transcript": {},
            }
            fg = _try_full_graph(str(r.get("ts_code")), str(r.get("trade_date", "")))
            item["full_graph"] = fg
            if fg and fg.get("status") == "ok":
                item["decision"] = (
                    "action" if "buy" in str(fg.get("decision", "")).lower() else "discuss"
                )
            elif ollama_up:
                item = _debate_local(r)
                item["full_graph"] = fg
        rows.append(item)
        print(f"  {item['ts_code']} → {item.get('decision')}")

    payload = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "mode": args.mode,
        "ollama_up": ollama_up,
        "tradingagents_root": str(TA_ROOT),
        "audit_only": True,
        "primary_score": "score_v3",
        "n_rows": len(rows),
        "rows": rows,
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(_render_md(payload), encoding="utf-8")
    print(f"wrote {OUT_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
