# -*- coding: utf-8 -*-
"""阶段标签查找：认最新 a_stock_ml_lens.json。audit-only，不写回 score_v3。"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LENS_JSON = ROOT / "output" / "a_stock_ml_lens.json"


@lru_cache(maxsize=1)
def _rows() -> dict[str, dict]:
    if not LENS_JSON.is_file():
        return {}
    try:
        payload = json.loads(LENS_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[str, dict] = {}
    for r in payload.get("rows") or []:
        code = str(r.get("ts_code") or "").strip().upper()
        if code:
            out[code] = r
    return out


def phase_zh(ts_code: str, default: str = "未标注") -> str:
    row = _rows().get(str(ts_code).strip().upper()) or {}
    return str(row.get("phase_zh") or row.get("market_phase") or default)


def format_named_phase(ts_code: str, name: str | None = None) -> str:
    """中际旭创 300308.SZ 未分类"""
    code = str(ts_code).strip()
    if name is None:
        try:
            from universe import STOCK_NAME_MAP

            name = STOCK_NAME_MAP.get(code, "")
        except Exception:
            name = ""
    nm = (name or "").strip()
    ph = phase_zh(code)
    if nm:
        return f"{nm} {code} {ph}"
    return f"{code} {ph}"
