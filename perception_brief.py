# -*- coding: utf-8 -*-
"""A股感知简报：八族事件 × 持仓。audit-only，不写 score_v3。

给小7开口前读，不是新打分透镜。事件源是 data/perception_events.json
（会话回填）；本脚本只拼已知事实：持仓、阶段、美股锚、Hermes、mapping 新鲜度。
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional
import logging

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"
EVENTS_PATH = DATA / "perception_events.json"
OUT_MD = OUTPUT / "ashare_perception.md"
HOLDINGS_PATH = DATA / "dual_account_holdings.json"
US_PEER_JSON = OUTPUT / "us_peer_lens.json"
PHASE_MD = OUTPUT / "a_stock_ml_lens.md"
HERMES_MD = OUTPUT / "hermes_eval_brief.md"
EVENT_MAPPING = DATA / "event_mapping.json"

FAMILIES: list[tuple[str, str]] = [
    ("us_rates", "美利率/美元/人民币"),
    ("risk_appetite", "海外风险偏好"),
    ("cn_policy", "中国政策与流动性"),
    ("industry", "产业催化"),
    ("us_map", "跨境映射"),
    ("flow", "资金行为"),
    ("name_event", "个股事件"),
    ("geo", "地缘/出口管制"),
]
FAMILY_IDS = {fid for fid, _ in FAMILIES}
STALE_DAYS = 3


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logging.warning("[SILENT-FAIL] 事件 JSON 解析失败，按空事件集继续: %s", exc)
        return {}


def load_events(path: Optional[Path] = None) -> dict[str, Any]:
    raw = _read_json(path or EVENTS_PATH)
    if not raw:
        return {
            "asof": "",
            "trade_date": "",
            "headline": "",
            "notes": [],
            "families": [],
            "emits": [],
        }
    fams = []
    seen: set[str] = set()
    for row in raw.get("families") or []:
        fid = str(row.get("id") or "").strip()
        if fid not in FAMILY_IDS or fid in seen:
            continue
        seen.add(fid)
        fams.append(row)
    raw["families"] = fams
    raw["emits"] = list(raw.get("emits") or [])
    return raw


def last_mapping_date(path: Optional[Path] = None) -> str:
    data = _read_json(path or EVENT_MAPPING)
    dates = [str(e.get("date") or "") for e in data.get("events") or []]
    dates = [d for d in dates if re.match(r"\d{4}-\d{2}-\d{2}$", d)]
    return max(dates) if dates else ""


def load_holdings(path: Optional[Path] = None) -> list[dict[str, Any]]:
    dual = _read_json(path or HOLDINGS_PATH)
    rows: list[dict[str, Any]] = []
    for book in ("aggressive", "stable"):
        for h in (dual.get(book) or {}).get("holdings") or []:
            code = str(h.get("ts_code") or "").strip()
            if not code:
                continue
            rows.append({
                "ts_code": code,
                "name": h.get("name") or code,
                "book": book,
                "role": h.get("role") or "",
                "shares": h.get("shares"),
            })
    return rows


def load_phases(path: Optional[Path] = None) -> dict[str, str]:
    p = path or PHASE_MD
    if not p.exists():
        return {}
    out: dict[str, str] = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        parts = [x.strip() for x in line.split("|")]
        if len(parts) < 4:
            continue
        code = parts[1]
        if code.endswith((".SZ", ".SH")):
            out[code] = parts[3] or "未标注"
    return out


def load_us_peer(path: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    data = _read_json(path or US_PEER_JSON)
    out: dict[str, dict[str, Any]] = {}
    for row in data.get("holdings") or []:
        code = str(row.get("a_code") or "").strip()
        if code:
            out[code] = row
    return out


def load_hermes_regime(path: Optional[Path] = None) -> str:
    p = path or HERMES_MD
    if not p.exists():
        return "unknown"
    for line in p.read_text(encoding="utf-8").splitlines():
        if "标签" in line and "`" in line:
            bits = line.split("`")
            if len(bits) >= 2:
                return bits[1]
    return "unknown"


def _parse_day(s: str) -> Optional[date]:
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except Exception:  # AUDIT-OK: _parse_day 日期解析助手：非法日期返回 None，由 staleness 判定处理
        return None


def events_are_stale(events: dict[str, Any], today: Optional[date] = None) -> bool:
    d = _parse_day(str(events.get("asof") or ""))
    if d is None:
        return True
    now = today or date.today()
    return (now - d).days > STALE_DAYS


def assemble(
    events: Optional[dict[str, Any]] = None,
    *,
    holdings: Optional[list[dict[str, Any]]] = None,
    phases: Optional[dict[str, str]] = None,
    us_peer: Optional[dict[str, dict[str, Any]]] = None,
    hermes: Optional[str] = None,
    mapping_date: Optional[str] = None,
    today: Optional[date] = None,
) -> dict[str, Any]:
    ev = events if events is not None else load_events()
    holds = holdings if holdings is not None else load_holdings()
    ph = phases if phases is not None else load_phases()
    peer = us_peer if us_peer is not None else load_us_peer()
    by_id = {str(f.get("id")): f for f in ev.get("families") or []}
    families = []
    for fid, title in FAMILIES:
        row = dict(by_id.get(fid) or {})
        row["id"] = fid
        row.setdefault("title", title)
        row.setdefault("stance", "MISSING")
        row.setdefault("headline", "本周未回填")
        row.setdefault("why_a", "")
        row.setdefault("names", [])
        families.append(row)
    names_out = []
    for h in holds:
        code = h["ts_code"]
        pr = peer.get(code) or {}
        names_out.append({
            "ts_code": code,
            "name": h.get("name") or code,
            "book": h.get("book"),
            "role": h.get("role"),
            "phase": ph.get(code) or "未标注",
            "us_anchor": pr.get("top_us") or "",
            "rs_20d": pr.get("rs_20d"),
            "a_ret_20d": pr.get("a_ret_20d"),
            "us_ret_20d": pr.get("us_ret_20d"),
        })
    return {
        "asof": ev.get("asof") or "",
        "trade_date": ev.get("trade_date") or "",
        "headline": ev.get("headline") or "",
        "notes": list(ev.get("notes") or []),
        "stale": events_are_stale(ev, today=today),
        "hermes": hermes if hermes is not None else load_hermes_regime(),
        "mapping_date": mapping_date if mapping_date is not None else last_mapping_date(),
        "families": families,
        "holdings": names_out,
        "emits": list(ev.get("emits") or []),
        "writes_score_v3": False,
    }


def _pct(v: Any) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v) * 100:+.1f}%"
    except (TypeError, ValueError):
        return "—"


def render_md(payload: dict[str, Any]) -> str:
    stale = "过期，须先补事件" if payload.get("stale") else "新鲜"
    lines = [
        "# A股感知简报（开口先读）",
        "",
        f"- 简报日：**{payload.get('asof') or '—'}** · 数据日：{payload.get('trade_date') or '—'} · {stale}",
        f"- Hermes：`{payload.get('hermes') or 'unknown'}` · event_mapping 最后一条：{payload.get('mapping_date') or '—'}",
        "- **audit-only。不写 score_v3。不是买单。**",
        "",
    ]
    if payload.get("headline"):
        lines += [f"> {payload['headline']}", ""]
    for n in payload.get("notes") or []:
        lines.append(f"- {n}")
    if payload.get("notes"):
        lines.append("")
    lines += ["## 八族", ""]
    lines.append("| 族 | 立场 | 本周要点 | 为何动 A |")
    lines.append("|---|---|---|---|")
    for f in payload.get("families") or []:
        lines.append(
            f"| {f.get('title')} | {f.get('stance')} | {f.get('headline')} | {f.get('why_a')} |"
        )
    lines += ["", "## 持仓对上事件", ""]
    lines.append("| 名称 | 代码 | 阶段 | 美股锚 | A/美 20日 | RS20 |")
    lines.append("|---|---|---|---|---|---|")
    for h in payload.get("holdings") or []:
        a20 = _pct(h.get("a_ret_20d"))
        u20 = _pct(h.get("us_ret_20d"))
        lines.append(
            f"| {h.get('name')} | {h.get('ts_code')} | {h.get('phase')} | "
            f"{h.get('us_anchor') or '—'} | {a20}/{u20} | {_pct(h.get('rs_20d'))} |"
        )
    emits = payload.get("emits") or []
    if emits:
        lines += ["", "## 已写入账本的感知裁决", ""]
        for e in emits:
            lines.append(
                f"- **{e.get('name')} {e.get('ts_code')}** `{e.get('verdict')}`：{e.get('call')}"
            )
    lines += [
        "",
        "## 纪律",
        "",
        "- 复盘先读本文件，再谈新开。八族有 MISSING / 过期则先补事件再开口。",
        "- 主题活 ≠ 买单。A 强于美股锚 ≠ 加仓。",
        "- 回填 event_mapping 须 kaka 审核；本脚本不改 overlay、不写权重。",
        "",
    ]
    return "\n".join(lines)


def write_brief(
    payload: Optional[dict[str, Any]] = None,
    out_path: Optional[Path] = None,
) -> Path:
    body = render_md(payload if payload is not None else assemble())
    dest = out_path or OUT_MD
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(body, encoding="utf-8")
    return dest


def format_recap_section(payload: Optional[dict[str, Any]] = None) -> str:
    p = payload if payload is not None else assemble()
    stale = "过期" if p.get("stale") else "新鲜"
    lines = [
        "## A股感知（开口先读）",
        "",
        "> 八族事件 × 持仓。audit-only，**不写 score_v3**。不是买单。",
        "",
        f"- {p.get('asof') or '—'} · {stale} · Hermes `{p.get('hermes') or 'unknown'}` · mapping {p.get('mapping_date') or '—'}",
    ]
    if p.get("headline"):
        lines.append(f"- {p['headline']}")
    lines.append("")
    for f in p.get("families") or []:
        lines.append(f"- **{f.get('title')}** `{f.get('stance')}`：{f.get('headline')}")
    lines += ["", "全文：`output/ashare_perception.md`", ""]
    return "\n".join(lines)


def emit_from_events(
    events: Optional[dict[str, Any]] = None,
    ledger_path: Optional[Path] = None,
) -> list[str]:
    ev = events if events is not None else load_events()
    from analyst_ledger import emit_call

    ids: list[str] = []
    asof = str(ev.get("asof") or "")
    for row in ev.get("emits") or []:
        ids.append(
            emit_call(
                ts_code=str(row["ts_code"]),
                verdict=str(row["verdict"]),
                call=str(row["call"]),
                asof=asof or None,
                name=row.get("name"),
                book=str(row.get("book") or "watch"),
                conviction=int(row.get("conviction") or 3),
                horizon_days=int(row.get("horizon_days") or 5),
                source="perception",
                evidence={
                    "family": row.get("family"),
                    "perception_asof": asof,
                },
                note="感知简报，不是买单",
                ledger_path=ledger_path,
            )
        )
    return ids


def main() -> None:
    ap = argparse.ArgumentParser(description="A股感知简报（audit-only）")
    ap.add_argument("--emit", action="store_true", help="把 events.emits 写入分析师账本")
    args = ap.parse_args()
    payload = assemble()
    path = write_brief(payload)
    print(json.dumps({
        "wrote": str(path),
        "asof": payload.get("asof"),
        "stale": payload.get("stale"),
        "families": len(payload.get("families") or []),
        "emitted": emit_from_events() if args.emit else [],
        "writes_score_v3": False,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
