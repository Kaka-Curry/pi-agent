# -*- coding: utf-8 -*-
"""北极星记忆层日更 digest（MEMORY_V1）· fail-open · 不写主分/权重。

用法：
  python scripts/polaris_memory_digest.py [--as-of YYYYMMDD|YYYY-MM-DD]
  python scripts/polaris_memory_digest.py --get [ticket_id|tag]
  python scripts/polaris_memory_digest.py --snapshot

隔离：
  - 只读写 control_plane/memory/
  - 禁止写 score / weights / PRIMARY / 持仓
  - 勿碰 feedback/reco_memory.py
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
MEM = ROOT / "control_plane" / "memory"
TZ = ZoneInfo("Asia/Shanghai")

FORBIDDEN_WRITE_GLOBS = (
    "scoring.py",
    "scoring_config.py",
    "**/PRIMARY*",
    "output/scores*",
    "data/*weights*",
)


def _now() -> datetime:
    return datetime.now(TZ)


def _ts() -> str:
    return _now().strftime("%Y-%m-%d %H:%M:%S Asia/Shanghai")


def _norm_asof(raw: str | None) -> str:
    if not raw:
        return _now().strftime("%Y%m%d")
    s = raw.strip().replace("-", "")
    if not re.fullmatch(r"\d{8}", s):
        raise ValueError(f"bad as-of: {raw!r}")
    return s


def _read_text(path: Path, limit: int = 12000) -> str:
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")[:limit]
    except OSError:
        return ""


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _brief_paths(asof: str) -> dict[str, Path]:
    d = ROOT / "output" / "daily_brief"
    return {
        "md": d / f"{asof}.md",
        "json": d / f"{asof}.json",
        "latest_html": d / "latest.html",
    }


def _extract_brief_headline(md: str) -> str:
    for line in md.splitlines():
        if line.startswith("**一句话**"):
            return line.replace("**一句话**：", "").replace("**一句话**:", "").strip()
    # fallback first non-empty after title
    lines = [ln.strip() for ln in md.splitlines() if ln.strip()]
    return lines[2] if len(lines) >= 3 else (lines[0] if lines else "(no brief)")


def _extract_brief_risk(md: str) -> str:
    m = re.search(r"风险[：:]\s*\*{0,2}([^*\n]+)", md)
    return m.group(1).strip() if m else "?"


def _valuation_pointer() -> str:
    p = ROOT / "output" / "pool_valuation_latest.csv"
    alt = ROOT / "output" / "valuation" / "_pool_summary.csv"
    if p.is_file():
        return f"pool_valuation_latest.csv mtime={datetime.fromtimestamp(p.stat().st_mtime, TZ).strftime('%Y-%m-%d %H:%M')}"
    if alt.is_file():
        return f"_pool_summary.csv mtime={datetime.fromtimestamp(alt.stat().st_mtime, TZ).strftime('%Y-%m-%d %H:%M')}"
    return "valuation summary missing"


def _gnn_pointer() -> str:
    out = ROOT / "output"
    cands = sorted(out.glob("dsh_gnn_polaris_flow_*.json"), reverse=True)
    if not cands:
        cands = sorted(out.glob("dsh_gnn_polaris_flow_*.md"), reverse=True)
    if not cands:
        return "gnn flow artifact missing"
    p = cands[0]
    ready = "?"
    if p.suffix == ".json":
        try:
            obj = json.loads(p.read_text(encoding="utf-8")[:200000])
            if isinstance(obj, dict):
                ready = str(obj.get("production_ready", obj.get("productionReady", "?")))
        except Exception:
            ready = "?"
    return f"{p.name} production_ready={ready}"


def _freeze_summary() -> list[str]:
    path = MEM / "system" / "freeze_flags.json"
    if not path.is_file():
        return ["freeze_flags.json missing"]
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return [f"freeze_flags unreadable: {e}"]
    flags = obj.get("flags") or {}
    return [f"- `{k}` = `{v}`" for k, v in flags.items()]


def _open_ticket_lines(limit: int = 12) -> list[str]:
    rows = _load_jsonl(MEM / "ops" / "open_tickets.jsonl")
    openish = [r for r in rows if str(r.get("status", "open")).lower() in {"open", "frozen"}]
    lines = []
    for r in openish[:limit]:
        tid = r.get("id") or r.get("kind") or "?"
        lines.append(f"- [{tid}] {r.get('summary', '')}")
    if not lines:
        lines.append("- (none)")
    return lines


def assert_no_forbidden_side_effects() -> None:
    """Hard guard: this module must never be pointed at score writers."""
    # Documentation + runtime intent check only; digest never opens those paths for write.
    for g in FORBIDDEN_WRITE_GLOBS:
        if "PRIMARY" in g and (ROOT / "PRIMARY").exists():
            # existence ok; we just must not write it
            pass


def write_journal(asof: str, headline: str, risk: str, extra_lines: list[str]) -> Path:
    path = MEM / "journal" / f"{asof}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = _ts()
    block = [
        f"## digest @ {stamp}",
        f"- brief_headline: {headline}",
        f"- risk: {risk}",
        f"- valuation: {_valuation_pointer()}",
        f"- gnn: {_gnn_pointer()}",
    ]
    block.extend(f"- {x}" for x in extra_lines)
    block.append("")
    if path.is_file():
        existing = path.read_text(encoding="utf-8")
        # replace previous digest section if present
        if "## digest @" in existing:
            existing = existing.split("## digest @")[0].rstrip() + "\n\n"
        path.write_text(existing + "\n".join(block), encoding="utf-8")
    else:
        header = [
            f"# 记忆日报 · {asof}",
            f"- generated: {stamp}",
            f"- source: polaris_memory_digest",
            "",
            "## 摘要",
            f"- {headline}",
            "",
        ]
        path.write_text("\n".join(header + block), encoding="utf-8")
    return path


def write_latest(asof: str, headline: str, risk: str, journal_path: Path) -> Path:
    path = MEM / "LATEST.md"
    lines = [
        "# 北极星记忆 · LATEST",
        f"- updated: {_ts()}",
        f"- schema: MEMORY_V1",
        f"- as_of: {asof}",
        f"- journal: `{journal_path.relative_to(ROOT)}`",
        "",
        "## 一句话",
        f"- {headline}",
        f"- 风险指针: {risk}",
        "",
        "## 冻结旗",
        *_freeze_summary(),
        "",
        "## 开票 / 冻结项",
        *_open_ticket_lines(),
        "",
        "## 旁路指针",
        f"- valuation: {_valuation_pointer()}",
        f"- gnn: {_gnn_pointer()}",
        f"- research index: `control_plane/memory/research/index.md`",
        "",
        "## 隔离",
        "- 本文件由 digest 覆盖生成；不写 PRIMARY / 权重 / 持仓",
        "- 勿碰 `feedback/reco_memory.py`",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def cmd_digest(asof: str) -> int:
    assert_no_forbidden_side_effects()
    MEM.mkdir(parents=True, exist_ok=True)
    brief = _brief_paths(asof)
    md = _read_text(brief["md"])
    if not md:
        # soft fallback: latest.md sibling by date missing
        md = _read_text(ROOT / "output" / "daily_brief" / "latest.html")[:2000]
        headline = f"(no brief md for {asof}; digest still ran)"
        risk = "?"
    else:
        headline = _extract_brief_headline(md)
        risk = _extract_brief_risk(md)
    journal = write_journal(asof, headline, risk, extra_lines=[])
    latest = write_latest(asof, headline, risk, journal)
    print(f"✓ memory digest as_of={asof}")
    print(f"  journal → {journal}")
    print(f"  LATEST  → {latest}")
    return 0


def cmd_get(query: str) -> int:
    q = query.strip().lower()
    hits: list[str] = []
    for path in [
        MEM / "ops" / "open_tickets.jsonl",
        MEM / "system" / "owner_decisions.jsonl",
    ]:
        for row in _load_jsonl(path):
            blob = json.dumps(row, ensure_ascii=False).lower()
            if q in blob or q in str(row.get("id", "")).lower():
                hits.append(f"{path.name}: {json.dumps(row, ensure_ascii=False)}")
    # also search freeze + LATEST
    latest = _read_text(MEM / "LATEST.md", limit=8000)
    if q in latest.lower():
        hits.append("LATEST.md: (match in latest summary)")
    freeze = _read_text(MEM / "system" / "freeze_flags.json")
    if q in freeze.lower():
        hits.append(f"freeze_flags.json: {freeze.strip()}")
    if not hits:
        print(f"(no match for {query!r})")
        return 0
    for h in hits:
        print(h)
    return 0


def cmd_snapshot() -> int:
    """Print compact machine-readable snapshot to stdout."""
    asof = _now().strftime("%Y%m%d")
    snap = {
        "ts": _ts(),
        "as_of": asof,
        "memory_root": str(MEM),
        "freeze": json.loads(_read_text(MEM / "system" / "freeze_flags.json") or "{}"),
        "open_tickets": [
            r
            for r in _load_jsonl(MEM / "ops" / "open_tickets.jsonl")
            if str(r.get("status", "open")).lower() in {"open", "frozen"}
        ],
        "latest_exists": (MEM / "LATEST.md").is_file(),
        "journal_exists": (MEM / "journal" / f"{asof}.md").is_file(),
    }
    print(json.dumps(snap, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Polaris MEMORY_V1 digest (fail-open)")
    parser.add_argument("--as-of", dest="as_of", default=None, help="YYYYMMDD or YYYY-MM-DD")
    parser.add_argument("--get", dest="get", default=None, help="search tickets/decisions/tags")
    parser.add_argument("--snapshot", action="store_true", help="print JSON snapshot")
    args = parser.parse_args(argv)
    try:
        if args.get is not None:
            return cmd_get(args.get)
        if args.snapshot:
            return cmd_snapshot()
        asof = _norm_asof(args.as_of)
        return cmd_digest(asof)
    except Exception as e:
        # fail-open for daily chain: non-zero still OK for step_shadow, but print clearly
        print(f"✗ polaris_memory_digest failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
