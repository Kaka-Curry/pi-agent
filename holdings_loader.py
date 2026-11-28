# -*- coding: utf-8 -*-
"""持仓读写：Web 编辑 data/holdings.json；无文件时从 holdings_config 种子初始化。"""

from __future__ import annotations

import json
from pathlib import Path
import logging

ROOT = Path(__file__).resolve().parent
HOLDINGS_JSON = ROOT / "data" / "holdings.json"


def _default_from_config() -> list[dict]:
    from holdings_config import HOLDINGS

    return [dict(h) for h in HOLDINGS]


def is_active_holding(h: dict) -> bool:
    """股数 > 0 且代码非空视为仍持仓；股数 0 视为已卖出。"""
    code = str(h.get("ts_code", "")).strip()
    return bool(code) and int(h.get("shares") or 0) > 0


def filter_active_holdings(rows: list[dict]) -> list[dict]:
    return [h for h in rows if is_active_holding(h)]


def _fill_position_pct(rows: list[dict]) -> list[dict]:
    """用「市值 / 总资本」回填缺失的 position_pct（单位：%）。

    2026-09-03 前 data/holdings.json 根本没有这个字段 → `_normalize_row` 恒填 0.0，
    造成两个静默失效：
      ① 日报逐只显示「仓位占比约 0.0%」（不可信）；
      ② `v3_action_guide.summarize_portfolio` 里 `w <= 0: continue` 跳过全部行，
         `wsum == 0` 直接 return None → **组合级 V3 加权评分长期失效**，
         日报只能退化为「V3 组合评分数据不足，以单票 V3 指引为准」。
    口径与 Guardian 的 weight 一致（市值/资本），合计 = gross（当前约 73.6%），
    不是「合计 100%」的持仓内占比 —— 后者在只有七成仓时会虚高。
    """
    try:
        from holdings_config import TOTAL_CAPITAL

        cap = float(TOTAL_CAPITAL)
    except Exception as exc:
        logging.warning("[SILENT-FAIL] TOTAL_CAPITAL 读取失败，仓位占比不填: %s", exc)
        cap = 0.0
    if cap <= 0:
        return rows
    for r in rows:
        if float(r.get("position_pct") or 0) > 0:
            continue  # 已有显式值，不覆盖
        px = float(r.get("last_price") or 0)
        if px <= 0:
            continue  # 无价格 → 保持 0，由自检 C1 报错，不编造
        r["position_pct"] = round(px * int(r.get("shares") or 0) / cap * 100, 2)
    return rows


def load_holdings(*, prune_sold: bool = True) -> list[dict]:
    if HOLDINGS_JSON.exists():
        raw = json.loads(HOLDINGS_JSON.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            rows = [_normalize_row(h) for h in raw]
            active = filter_active_holdings(rows)
            if prune_sold and len(active) < len(rows):
                _write_holdings_file(active)
            return _fill_position_pct(active)
    rows = filter_active_holdings(_default_from_config())
    _write_holdings_file(rows)
    return _fill_position_pct(rows)


def _write_holdings_file(out: list[dict]) -> None:
    HOLDINGS_JSON.parent.mkdir(parents=True, exist_ok=True)
    HOLDINGS_JSON.write_text(
        json.dumps(out, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def save_holdings(rows: list[dict]) -> tuple[Path, list[dict]]:
    """保存持仓；返回 (json 路径, 本次新加入股票池的列表)。"""
    out = filter_active_holdings([_normalize_row(h) for h in rows])
    _write_holdings_file(out)
    added_pool: list[dict] = []
    try:
        from pool_from_holdings import sync_holdings_to_universe

        added_pool = sync_holdings_to_universe([h["ts_code"] for h in out])
    except Exception as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原 `except: pass` 静默。
        # 同步失败 = 新持仓**不会进入股票池 → 永远不会被打分/进 Top10**，
        # 而 save_holdings 照样返回成功，报告里这只票会一直"查无此分"。
        print(
            f"[holdings_loader] ⚠️ 持仓同步到股票池失败"
            f"（{type(exc).__name__}: {exc}）→ 本次 {len(out)} 只持仓**可能未进入 universe**，"
            f"后续不会出现在评分/Top10 中；请手动确认 pool_from_holdings 可用"
        )
    return HOLDINGS_JSON, added_pool


def save_holdings_result(rows: list[dict]) -> tuple[Path, list[dict]]:
    """兼容旧版仅返回 Path 的调用方式，统一解包为 (path, added_pool)。"""
    result = save_holdings(rows)
    if isinstance(result, tuple) and len(result) == 2:
        path, added = result
        return path, list(added or [])
    return result, []


def compute_total_capital(holdings: list[dict] | None = None) -> int:
    hs = holdings if holdings is not None else load_holdings()
    total = 0.0
    for h in hs:
        cost = float(h.get("cost_price") or 0)
        shares = int(h.get("shares") or 0)
        total += cost * shares
    return int(round(total))


def _normalize_row(h: dict) -> dict:
    code = str(h.get("ts_code", "")).strip().upper()
    if code.isdigit() and len(code) == 6:
        code = f"{code}.SH" if code.startswith("6") else f"{code}.SZ"
    return {
        "ts_code": code,
        "name": str(h.get("name") or ""),
        "cost_price": float(h.get("cost_price") or 0),
        "shares": int(h.get("shares") or 0),
        "position_pct": float(h.get("position_pct") or 0),
        "last_price": h.get("last_price"),
        "pnl_pct": h.get("pnl_pct"),
        "role": h.get("role") or "unknown",
    }
