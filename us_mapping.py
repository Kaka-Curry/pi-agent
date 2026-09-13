# -*- coding: utf-8 -*-
"""
A股 ↔ 美股静态映射解析器（Identity / Comps / Theme）。

权威表：data/us_ashare_mapping.json
事件驱动映射仍在 data/event_mapping.json（event_overlay.py），本模块不替代它。

audit-only 约定：不写回 score_v3 / scoring.py。

用法：
  from us_mapping import resolve_a, resolve_us, list_themes
  resolve_a("300308.SZ")
  python us_mapping.py 300308.SZ
  python us_mapping.py --us NVDA
"""

from __future__ import annotations

import argparse
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
MAPPING_PATH = ROOT / "data" / "us_ashare_mapping.json"
EVENT_MAPPING_PATH = ROOT / "data" / "event_mapping.json"


def _norm_a(code: str) -> str:
    s = str(code or "").strip().upper()
    if not s or s == "NAN":
        return ""
    if "." in s:
        return s
    if s.isdigit() and len(s) == 6:
        if s.startswith(("5", "6", "9")):
            return f"{s}.SH"
        return f"{s}.SZ"
    return s


def _norm_us(ticker: str) -> str:
    return str(ticker or "").strip().upper()


@lru_cache(maxsize=4)
def load_mapping(path: str | None = None) -> dict[str, Any]:
    p = Path(path) if path else MAPPING_PATH
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def reload_mapping() -> dict[str, Any]:
    load_mapping.cache_clear()
    return load_mapping()


def list_themes(mapping: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    m = mapping or load_mapping()
    return list(m.get("themes") or [])


def resolve_a(
    ts_code: str,
    *,
    layers: tuple[str, ...] = ("identity", "comps", "themes"),
    min_confidence: float = 0.0,
    mapping: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """输入 A 股代码，返回静态映射切片。"""
    code = _norm_a(ts_code)
    m = mapping or load_mapping()
    out: dict[str, Any] = {
        "a_code": code,
        "identity": [],
        "comps": [],
        "themes": [],
        "meta": {
            "mapping_version": (m.get("_meta") or {}).get("version"),
            "event_mapping": str(EVENT_MAPPING_PATH.relative_to(ROOT)),
        },
    }
    if not code:
        return out

    if "identity" in layers:
        for row in m.get("identity") or []:
            if _norm_a(row.get("a_code", "")) == code and float(row.get("confidence", 0) or 0) >= min_confidence:
                out["identity"].append(row)

    if "comps" in layers:
        comps = [
            row
            for row in (m.get("comps") or [])
            if _norm_a(row.get("a_code", "")) == code
            and float(row.get("confidence", 0) or 0) >= min_confidence
        ]
        comps.sort(key=lambda r: (-float(r.get("weight", 0) or 0), -float(r.get("confidence", 0) or 0)))
        out["comps"] = comps

    if "themes" in layers:
        for th in m.get("themes") or []:
            codes = {_norm_a(c) for c in (th.get("a_codes") or [])}
            if code in codes:
                out["themes"].append(th)

    return out


def resolve_us(
    ticker: str,
    *,
    layers: tuple[str, ...] = ("identity", "comps", "themes"),
    min_confidence: float = 0.0,
    mapping: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """输入美股 ticker，反向查 A 股。"""
    t = _norm_us(ticker)
    m = mapping or load_mapping()
    out: dict[str, Any] = {
        "us_ticker": t,
        "identity": [],
        "comps": [],
        "themes": [],
        "meta": {
            "mapping_version": (m.get("_meta") or {}).get("version"),
            "event_mapping": str(EVENT_MAPPING_PATH.relative_to(ROOT)),
        },
    }
    if not t:
        return out

    if "identity" in layers:
        for row in m.get("identity") or []:
            if _norm_us(row.get("us_ticker", "")) == t and float(row.get("confidence", 0) or 0) >= min_confidence:
                out["identity"].append(row)

    if "comps" in layers:
        comps = [
            row
            for row in (m.get("comps") or [])
            if _norm_us(row.get("us_ticker", "")) == t
            and float(row.get("confidence", 0) or 0) >= min_confidence
        ]
        comps.sort(key=lambda r: (-float(r.get("weight", 0) or 0), -float(r.get("confidence", 0) or 0)))
        out["comps"] = comps

    if "themes" in layers:
        for th in m.get("themes") or []:
            anchors = {_norm_us(x) for x in (th.get("us_anchors") or [])}
            if t in anchors:
                out["themes"].append(th)

    return out


def summarize_a(ts_code: str, **kwargs: Any) -> dict[str, Any]:
    """给 lens / 计划脚本用的扁平行摘要。"""
    r = resolve_a(ts_code, **kwargs)
    top = (r.get("comps") or [None])[0]
    theme_ids = [t.get("theme_id") for t in (r.get("themes") or [])]
    return {
        "a_code": r["a_code"],
        "top_us": (top or {}).get("us_ticker"),
        "top_us_name": (top or {}).get("us_name"),
        "top_relation": (top or {}).get("relation"),
        "top_weight": (top or {}).get("weight"),
        "top_confidence": (top or {}).get("confidence"),
        "n_comps": len(r.get("comps") or []),
        "n_identity": len(r.get("identity") or []),
        "theme_ids": theme_ids,
        "us_tickers": sorted({c.get("us_ticker") for c in (r.get("comps") or []) if c.get("us_ticker")}),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="A/美股静态映射解析器")
    ap.add_argument("code", nargs="?", help="A股代码，如 300308.SZ")
    ap.add_argument("--us", dest="us_ticker", help="美股 ticker，如 NVDA")
    ap.add_argument("--min-confidence", type=float, default=0.0)
    args = ap.parse_args()
    if args.us_ticker:
        print(json.dumps(resolve_us(args.us_ticker, min_confidence=args.min_confidence), ensure_ascii=False, indent=2))
        return
    if not args.code:
        ap.error("需要 A股 code 或 --us TICKER")
    print(json.dumps(resolve_a(args.code, min_confidence=args.min_confidence), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
