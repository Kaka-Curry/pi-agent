# -*- coding: utf-8 -*-
"""阶段标签查找：认最新 a_stock_ml_lens.json。audit-only，不写回 score_v3。"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
import logging

ROOT = Path(__file__).resolve().parent
LENS_JSON = ROOT / "output" / "a_stock_ml_lens.json"


@lru_cache(maxsize=1)
def _rows() -> dict[str, dict]:
    if not LENS_JSON.is_file():
        # 2026-09-15 修（铁律 104）：原实现是**静默 return {}** ⇒ 所有票的「阶段」
        # 一律退化成 default「未标注」—— 而「未标注」**本身是一个合法标签**
        # （`_rows()` 缺失/空只需一次意外，整份报告的「阶段」列就全空，却零报错）。
        # 本项目 `refresh_audit_lenses.sh:31` 早就写过这条警示，但**没有任何运行期闸门**。
        logging.warning(
            "[SILENT-FAIL] 找不到 %s ⇒ 所有票的「阶段」一律退化为「%s」，不会报错；"
            "先跑 refresh_audit_lenses.sh 再消费阶段列", LENS_JSON.name, "未标注",
        )
        return {}
    try:
        payload = json.loads(LENS_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logging.warning("[SILENT-FAIL] phase 透镜 JSON 解析失败，按空标注继续: %s", exc)
        return {}
    if not str(payload.get("signal_date") or "").strip():
        logging.warning(
            "[SILENT-FAIL] %s 缺 signal_date ⇒ 「阶段」的新鲜度无从判定（消费方须自查）",
            LENS_JSON.name,
        )
    out: dict[str, dict] = {}
    for r in payload.get("rows") or []:
        code = str(r.get("ts_code") or "").strip().upper()
        if code:
            out[code] = r
    return out


def lens_signal_date() -> str:
    """透镜的数据日（`YYYYMMDD`）；取不到返回空串。

    2026-09-15 新增：本模块读的是**文件名不带日期**的「最新一份」透镜
    （`output/a_stock_ml_lens.json`），而该文件实测**一天内被两个入口写过**
    （07:00 周更刷新器 + 20:08 独立调用）⇒ 同一逻辑在不同时刻结果不同。
    消费方（如把「阶段」写进产物的脚本）应当调用本函数、把来源日**落进产物**，
    否则事后无法回答「这份阶段列是哪天的透镜给的」。
    """
    try:
        payload = json.loads(LENS_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logging.warning("[SILENT-FAIL] lens_signal_date() 读取 %s 失败，返回空串: %s",
                        LENS_JSON.name, exc)
        return ""
    return str(payload.get("signal_date") or "").strip()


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
