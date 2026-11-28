# -*- coding: utf-8 -*-
"""
防守硬闸门（P0）：Guardian / 择时 / market_gate → 可拒单约束。

Caller: pipeline_dual_account_v13.run（新建仓过滤 + 超限减仓单）
Reads: data/index_000300_daily_full.csv；holdings_guardian.evaluate_guardian
Writes: 无独立文件；结果并入 dual pipeline JSON

硬约束：
  - Guardian RED 或 择时看空 或 gate∈{防御,全局阻断} → 禁止新建
  - Guardian RED/YELLOW 或 看空 → 禁止弹性摊平
  - Guardian RED → 权益硬顶 ≤ RED_EQUITY_HARD_CAP（默认 40%）
不改 score_v3。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent
CSI300_PATH = ROOT / "data" / "index_000300_daily_full.csv"

RED_EQUITY_HARD_CAP = 0.40
TIMING_MA_WINDOW = 250


@dataclass
class HardGateSnapshot:
    asof: str
    block_new_buys: bool
    block_add_elastic: bool
    equity_cap: float
    guardian_traffic: str
    timing_verdict: str
    gate_mode: str
    reasons: list[str] = field(default_factory=list)
    guardian_invested_suggested: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _timing_verdict(asof: str | None) -> str:
    if not CSI300_PATH.exists():
        return "—"
    try:
        df = pd.read_csv(CSI300_PATH)
        df["trade_date"] = pd.to_datetime(
            df["trade_date"].astype(str).str.replace("-", "").str[:8],
            format="%Y%m%d",
            errors="coerce",
        )
        df = df.dropna(subset=["trade_date", "close"]).sort_values("trade_date")
        if asof:
            ts = pd.Timestamp(str(asof)[:10])
            df = df[df["trade_date"] <= ts]
        if len(df) < TIMING_MA_WINDOW:
            return "—"
        close = float(df["close"].iloc[-1])
        ma = float(df["close"].tail(TIMING_MA_WINDOW).mean())
        return "看多" if close > ma else "看空"
    except Exception:
        return "—"


def evaluate_hard_gates(
    asof: str | None = None,
    *,
    gate_mode: str | None = None,
    gate_exposure_cap: float | None = None,
) -> HardGateSnapshot:
    from holdings_guardian import evaluate_guardian

    asof_s = str(asof or pd.Timestamp.now().date())[:10]
    reasons: list[str] = []
    traffic = "—"
    suggested = None
    try:
        guardian_snap = evaluate_guardian(asof_s)
        traffic = guardian_snap.traffic
        suggested = float(guardian_snap.invested_suggested)
    except Exception as e:
        reasons.append(f"guardian_unavailable:{e}")

    timing = _timing_verdict(asof_s)
    gmode = gate_mode or "正常"

    block_new = False
    block_add = False
    equity_cap = 1.0

    if traffic == "RED":
        block_new = True
        block_add = True
        equity_cap = min(
            RED_EQUITY_HARD_CAP,
            suggested if suggested is not None else RED_EQUITY_HARD_CAP,
        )
        reasons.append(f"Guardian RED → 禁新建/禁摊平/权益≤{equity_cap:.0%}")
    elif traffic == "YELLOW":
        block_add = True
        reasons.append("Guardian YELLOW → 禁弹性摊平")

    if timing == "看空":
        block_new = True
        block_add = True
        reasons.append("择时看空 → 禁新建/禁摊平")

    if gmode in ("防御", "全局阻断"):
        block_new = True
        block_add = True
        if gate_exposure_cap is not None:
            equity_cap = min(equity_cap, float(gate_exposure_cap))
        reasons.append(f"market_gate={gmode} → 禁新建")

    if not reasons:
        reasons.append("硬闸门未触发（仍受手数/席位约束）")

    return HardGateSnapshot(
        asof=asof_s,
        block_new_buys=block_new,
        block_add_elastic=block_add,
        equity_cap=float(equity_cap),
        guardian_traffic=traffic,
        timing_verdict=timing,
        gate_mode=gmode,
        reasons=reasons,
        guardian_invested_suggested=suggested,
    )


def filter_new_buys(
    new_buys: list[dict],
    hard: HardGateSnapshot,
) -> tuple[list[dict], list[str]]:
    if not hard.block_new_buys or not new_buys:
        return new_buys, []
    blocked = [str(x.get("name") or x.get("code")) for x in new_buys]
    return [], blocked


def build_equity_cap_trims(
    book: list[dict],
    *,
    capital: float,
    hard: HardGateSnapshot,
    guardian_names: list[Any] | None = None,
) -> list[dict]:
    if capital <= 0 or hard.equity_cap >= 0.999:
        return []
    invested = sum(float(b.get("value") or 0) for b in book)
    if invested / capital <= hard.equity_cap + 1e-6:
        return []

    target_value = capital * hard.equity_cap
    need_cut = invested - target_value
    if need_cut <= 0:
        return []

    gmap: dict[str, float] = {}
    if guardian_names:
        for a in guardian_names:
            code = getattr(a, "ts_code", None) or (
                a.get("ts_code") if isinstance(a, dict) else None
            )
            sw = getattr(a, "suggested_w", None)
            if sw is None and isinstance(a, dict):
                sw = a.get("suggested_w")
            if code is not None and sw is not None:
                gmap[str(code)] = float(sw)

    scored = []
    for b in book:
        code = str(b.get("code"))
        val = float(b.get("value") or 0)
        w = val / capital if capital else 0
        sug = gmap.get(code)
        excess = w - sug if sug is not None else w
        role = str(b.get("role") or "")
        elastic_first = 0 if "弹性" in role else 1
        scored.append((elastic_first, -excess, -w, b, sug))
    scored.sort()

    trims: list[dict] = []
    left = need_cut
    for _, _, _, b, sug in scored:
        if left <= 0:
            break
        code = str(b["code"])
        px = float(b.get("price") or 0)
        shares = int(b.get("shares") or 0)
        val = float(b.get("value") or 0)
        if px <= 0 or shares <= 0 or val <= 0:
            continue
        if sug is not None:
            keep_val = max(0.0, sug * capital)
        else:
            keep_val = val * (0.5 if "弹性" in str(b.get("role")) else 0.7)
        cut_val = min(left, max(0.0, val - keep_val))
        lot = 200 if code.startswith("688") else 100
        cut_shares = int(cut_val / px / lot) * lot
        if cut_shares <= 0:
            if left >= px * lot:
                cut_shares = lot
            else:
                continue
        cut_shares = min(cut_shares, shares)
        keep_shares = shares - cut_shares
        trims.append(
            {
                "code": code,
                "name": b.get("name"),
                "action": "卖出至剩余" if keep_shares > 0 else "卖出",
                "shares_keep": keep_shares if keep_shares > 0 else 0,
                "shares": None if keep_shares > 0 else "全部",
                "price": px,
                "color": "sell",
                "reason": (
                    f"硬闸门权益顶≤{hard.equity_cap:.0%}|"
                    f"Guardian={hard.guardian_traffic}"
                ),
                "hard_gate": True,
            }
        )
        left -= cut_shares * px
    return trims
