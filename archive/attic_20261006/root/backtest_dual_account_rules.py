#!/usr/bin/env python3
"""
Natural-person dual-account rule backtest (SELECTION_ENGINE v1.3 hold_hard; market gate not yet wired).

Called by: `python3 backtest_dual_account_rules.py` (shell / agent).
Reads: data/input_data_with_factors.csv, data/extra_daily_for_dual_bt.csv,
       data/index_000300_daily_full.csv
Writes: output/guardian/dual_account_rules_backtest_*.csv|json
Date format: YYYY-MM-DD ; trade_date as pandas Timestamp.

User instruction: 如果你是一个自然人，你可以操作账户买入和卖出，按照这套规则，
回测过去30天/60天/90天/120天的表现。 先不算印花税。

- Fees: 0 (no stamp tax / no commission).
- Signal at close T, execute at next open (fallback next close).
- Rebalance: first trading day of each ISO week.
- Aggressive default: hold_hard (入场严、持有宽) — only hard-exit clears seats;
  weekly rebuild mode kept as contrast (AGG_HOLD_MODE=rebuild).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

ASOF = pd.Timestamp("2026-07-24")
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "guardian"
OUT.mkdir(parents=True, exist_ok=True)

STABLE_CORE = "300760.SZ"  # 迈瑞
STABLE_SAT = "603195.SH"  # 公牛

NON_AI = {"300274.SZ", "002407.SZ", "300769.SZ", "002384.SZ", "002240.SZ"}

# 原激进窄池（对照）
AI_CANDIDATES_NARROW = [
    "688012.SH",
    "300604.SZ",
    "688099.SH",
    "600584.SH",
    "688019.SH",
    "300054.SZ",
    "002281.SZ",
    "000977.SZ",
    "301205.SZ",
    "300502.SZ",
    "688008.SH",
    "000938.SZ",
    "603986.SH",
    "300666.SZ",
]

# 兼容旧名
AI_CANDIDATES = list(AI_CANDIDATES_NARROW)

EXCLUDE_THEME_KW = (
    "光伏",
    "锂电",
    "锂矿",
    "正极",
    "钠电",
    "医药",
    "减肥",
    "GLP",
    "白酒",
    "银行",
    "保险",
    "地产",
)


def build_full_pool_candidates() -> list[str]:
    """系统关注池全量（约159）剔除非主线主题/名称后的激进候选。"""
    try:
        from universe import CANDIDATE_TS_CODES, format_theme_tags, STOCK_NAME_MAP
    except Exception:
        return list(AI_CANDIDATES_NARROW)
    out = []
    for c in CANDIDATE_TS_CODES:
        if c in NON_AI or c in (STABLE_CORE, STABLE_SAT):
            continue
        tags = format_theme_tags(c) or ""
        name = STOCK_NAME_MAP.get(c) or ""
        blob = tags + name
        if any(k in blob for k in EXCLUDE_THEME_KW):
            continue
        out.append(c)
    return out


AI_CANDIDATES_FULL = build_full_pool_candidates()


def lot_size(code: str) -> int:
    return 200 if code.startswith("688") else 100


def load_panel(universe: str = "full") -> pd.DataFrame:
    cols = ["trade_date", "ts_code", "open", "high", "low", "close", "vol"]
    raw = pd.read_csv(
        ROOT / "data" / "input_data_with_factors.csv",
        usecols=lambda c: c in cols,
        low_memory=False,
    )
    raw["trade_date"] = pd.to_datetime(raw["trade_date"])
    extra_path = ROOT / "data" / "extra_daily_for_dual_bt.csv"
    if extra_path.exists():
        extra = pd.read_csv(extra_path)
        extra["trade_date"] = pd.to_datetime(extra["trade_date"])
        raw = pd.concat([raw[cols], extra[cols]], ignore_index=True)
        raw = raw.drop_duplicates(["ts_code", "trade_date"], keep="last")
    if universe == "narrow":
        need = list({STABLE_CORE, STABLE_SAT, *AI_CANDIDATES_NARROW, *NON_AI})
    else:
        # full = 关注池全量行情（含被主题剔除者，便于对照）+ 额外补丁代码
        need = None
    if need is not None:
        raw = raw[raw["ts_code"].isin(need)].copy()
    return raw.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)


def enrich(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby("ts_code", group_keys=False)
    out = df.copy()
    out["ma20"] = g["close"].transform(lambda s: s.rolling(20).mean())
    out["ma60"] = g["close"].transform(lambda s: s.rolling(60).mean())
    out["low_120"] = g["low"].transform(lambda s: s.rolling(120).min())
    out["high_120"] = g["high"].transform(lambda s: s.rolling(120).max())
    out["low_10_lag2"] = g["low"].transform(lambda s: s.shift(2).rolling(8).min())
    out["vol_ma5"] = g["vol"].transform(lambda s: s.rolling(5).mean())
    out["vol_ma20"] = g["vol"].transform(lambda s: s.rolling(20).mean())
    out["atr"] = g.apply(lambda x: (x["high"] - x["low"]).rolling(14).mean()).reset_index(level=0, drop=True)
    out["r5"] = g["close"].transform(lambda s: s / s.shift(5) - 1)
    out["r10"] = g["close"].transform(lambda s: s / s.shift(10) - 1)
    out["hi20"] = g["high"].transform(lambda s: s.rolling(20).max())
    return out


def features_on(row: pd.Series) -> dict:
    close = float(row["close"])
    ma20 = float(row["ma20"]) if pd.notna(row["ma20"]) else np.nan
    ma60 = float(row["ma60"]) if pd.notna(row["ma60"]) else np.nan
    lo, hi = float(row["low_120"]), float(row["high_120"])
    rng = (close - lo) / (hi - lo) if hi > lo else np.nan
    bias = close / ma20 - 1 if ma20 == ma20 and ma20 > 0 else np.nan
    if (rng == rng and rng <= 0.35) or (bias == bias and bias <= -0.12):
        pos = "低"
    elif (rng == rng and rng >= 0.70) or (bias == bias and bias >= 0.12):
        pos = "高"
    else:
        pos = "中"
    stab = False
    if pd.notna(row.get("low_10_lag2")) and pd.notna(row.get("low")):
        stab = float(row["low"]) >= float(row["low_10_lag2"]) * 0.999
    a20 = bool(close > ma20) if ma20 == ma20 else False
    a60 = bool(close > ma60) if ma60 == ma60 else False
    volr = float(row["vol_ma5"] / row["vol_ma20"]) if pd.notna(row["vol_ma20"]) and row["vol_ma20"] > 0 else 1.0
    r5 = float(row["r5"]) if pd.notna(row["r5"]) else 0.0
    r10 = float(row["r10"]) if pd.notna(row["r10"]) else 0.0
    break20 = bool(close >= float(row["hi20"]) * 0.995) if pd.notna(row["hi20"]) else False
    atr = float(row["atr"]) if pd.notna(row["atr"]) else close * 0.03
    return dict(
        pos=pos,
        stab=stab,
        a20=a20,
        a60=a60,
        ma20_hold=a20,
        volr=volr,
        r5=r5,
        r10=r10,
        break20=break20,
        atr=atr,
        close=close,
    )


def stabilize_confirmed(f: dict) -> bool:
    return bool(f["stab"] and (f["ma20_hold"] or (f["volr"] >= 1.1 and f["r5"] > -0.03)))


@dataclass
class Book:
    cash: float
    shares: Dict[str, int] = field(default_factory=dict)

    def value(self, px: Dict[str, float]) -> float:
        v = self.cash
        for c, s in self.shares.items():
            if s and c in px:
                v += s * px[c]
        return v


def floor_lot(n: int, lot: int) -> int:
    return (n // lot) * lot


def target_shares(capital_slice: float, price: float, code: str) -> int:
    lot = lot_size(code)
    if price <= 0:
        return 0
    return floor_lot(int(capital_slice // price), lot)


class Broker:
    def __init__(self, panel: pd.DataFrame):
        self.panel = panel
        self.by = {c: g.set_index("trade_date").sort_index() for c, g in panel.groupby("ts_code")}
        self.dates = sorted(panel["trade_date"].unique())

    def px_field(self, code: str, dt: pd.Timestamp, field: str) -> Optional[float]:
        df = self.by.get(code)
        if df is None or dt not in df.index:
            return None
        val = df.loc[dt, field]
        if isinstance(val, pd.Series):
            val = val.iloc[-1]
        return float(val) if pd.notna(val) else None

    def row(self, code: str, dt: pd.Timestamp) -> Optional[pd.Series]:
        df = self.by.get(code)
        if df is None or dt not in df.index:
            return None
        r = df.loc[dt]
        return r.iloc[-1] if isinstance(r, pd.DataFrame) else r

    def next_trade_date(self, dt: pd.Timestamp) -> Optional[pd.Timestamp]:
        for d in self.dates:
            if d > dt:
                return d
        return None

    def exec_price(self, code: str, signal_dt: pd.Timestamp) -> Optional[Tuple[pd.Timestamp, float]]:
        nd = self.next_trade_date(signal_dt)
        if nd is None:
            return None
        o = self.px_field(code, nd, "open")
        if o and o > 0:
            return nd, o
        c = self.px_field(code, nd, "close")
        if c and c > 0:
            return nd, c
        return None


def rebalance_to(book: Book, targets: Dict[str, int], signal_dt: pd.Timestamp, broker: Broker) -> List[dict]:
    trades = []
    for code in list(book.shares.keys()):
        cur = book.shares.get(code, 0)
        tgt = targets.get(code, 0)
        if cur > tgt:
            sell_n = cur - tgt
            ep = broker.exec_price(code, signal_dt)
            if not ep:
                continue
            edt, px = ep
            book.cash += sell_n * px
            book.shares[code] = tgt
            if tgt == 0:
                book.shares.pop(code, None)
            trades.append({"date": str(edt.date()), "code": code, "side": "SELL", "shares": sell_n, "px": round(px, 2)})
    for code, tgt in targets.items():
        cur = book.shares.get(code, 0)
        if tgt <= cur:
            continue
        need = tgt - cur
        ep = broker.exec_price(code, signal_dt)
        if not ep:
            continue
        edt, px = ep
        lot = lot_size(code)
        max_afford = floor_lot(int(book.cash // px), lot)
        buy_n = floor_lot(min(need, max_afford), lot)
        if buy_n <= 0:
            continue
        book.cash -= buy_n * px
        book.shares[code] = cur + buy_n
        trades.append({"date": str(edt.date()), "code": code, "side": "BUY", "shares": buy_n, "px": round(px, 2)})
    return trades


def stable_targets(capital: float, signal_dt: pd.Timestamp, broker: Broker) -> Dict[str, int]:
    r_core = broker.row(STABLE_CORE, signal_dt)
    r_sat = broker.row(STABLE_SAT, signal_dt)
    if r_core is None or pd.isna(r_core.get("ma20")):
        return {}
    f_core = features_on(r_core)
    hold_core = not (f_core["r10"] < -0.20 and not f_core["a60"])
    targets: Dict[str, int] = {}
    use_sat = False
    if r_sat is not None and pd.notna(r_sat.get("ma20")):
        f_sat = features_on(r_sat)
        if f_sat["pos"] in ("低", "中") and stabilize_confirmed(f_sat):
            use_sat = True
            targets[STABLE_SAT] = target_shares(capital * 0.20, f_sat["close"], STABLE_SAT)
    if hold_core:
        w = 0.75 if use_sat else 0.90
        targets[STABLE_CORE] = target_shares(capital * w, f_core["close"], STABLE_CORE)
        if targets[STABLE_CORE] == 0:
            targets[STABLE_CORE] = lot_size(STABLE_CORE)
    return {k: v for k, v in targets.items() if v > 0}


CORE_HINT = {
    "688012.SH",
    "688019.SH",
    "300054.SZ",
    "300604.SZ",
    "600584.SH",
    "688099.SH",
    "688008.SH",
    "002371.SZ",
    "688120.SH",
    "002156.SZ",
}


def _theme_boost(code: str) -> float:
    try:
        from universe import format_theme_tags
        tags = format_theme_tags(code) or ""
    except Exception:
        tags = ""
    boost = 0.0
    for k, b in (
        ("CPO", 8),
        ("光模块", 8),
        ("刻蚀", 10),
        ("半导体", 6),
        ("存储", 5),
        ("算力", 5),
        ("光芯片", 7),
        ("封装", 4),
        ("测试", 4),
    ):
        if k in tags:
            boost += b
    return boost


EXPENSIVE_CODES = {"002371.SZ", "688072.SH", "688012.SH", "688808.SH", "688037.SH"}


def is_expensive(code: str) -> bool:
    if code in EXPENSIVE_CODES:
        return True
    try:
        from universe import format_theme_tags, STOCK_NAME_MAP

        blob = (format_theme_tags(code) or "") + (STOCK_NAME_MAP.get(code) or "")
    except Exception:
        blob = ""
    return any(k in blob for k in ("刻蚀", "薄膜", "半导体设备", "拓荆", "中微", "华创"))


def hard_exit(code: str, f: dict) -> bool:
    if code in NON_AI:
        return True
    try:
        from universe import format_theme_tags, STOCK_NAME_MAP

        blob = (format_theme_tags(code) or "") + (STOCK_NAME_MAP.get(code) or "")
    except Exception:
        blob = ""
    if any(k in blob for k in EXCLUDE_THEME_KW):
        return True
    if f["r10"] < -0.20 and not f["a60"]:
        return True
    return False


def pass_new_entry_A(code: str, f: dict, capital: float, narrow_mode: bool) -> Tuple[bool, str, float]:
    """A 新建闸. Returns (ok, role, score)."""
    if code in NON_AI or code == "000938.SZ":
        return False, "", 0.0
    boost = _theme_boost(code)
    role = None
    score = 0.0
    if f["pos"] == "高":
        if f["a20"] and f["a60"] and (f["break20"] or f["r5"] >= 0.08):
            if narrow_mode and code not in ("000977.SZ", "301205.SZ"):
                return False, "", 0.0
            if (not narrow_mode) and boost < 5:
                return False, "", 0.0
            role = "弹性"
            score = 25 + f["r5"] * 40 + boost * 0.5
        else:
            return False, "", 0.0
    elif f["pos"] == "低":
        if not stabilize_confirmed(f):
            return False, "", 0.0
        if (not narrow_mode) and boost < 4 and code not in CORE_HINT:
            return False, "", 0.0
        role = "核心" if (code in CORE_HINT or boost >= 6) else "弹性"
        score = 55 + (10 if f["ma20_hold"] else 0) + (5 if f["a60"] else 0) + boost
    else:
        if not (f["stab"] and (f["a20"] or f["a60"])):
            return False, "", 0.0
        if (not narrow_mode) and boost < 4 and code not in CORE_HINT:
            return False, "", 0.0
        if code in CORE_HINT or boost >= 8:
            role = "核心"
            score = 60 + (8 if f["a20"] else 0) + (5 if f["a60"] else 0) + boost
        else:
            role = "弹性"
            score = 40 + boost

    one_lot_pct = lot_size(code) * f["close"] / capital
    if is_expensive(code):
        if one_lot_pct > 0.15:
            return False, "", 0.0
    elif one_lot_pct > 0.20:
        return False, "", 0.0
    return True, role, score


def aggressive_targets(
    capital: float,
    signal_dt: pd.Timestamp,
    broker: Broker,
    candidates: Optional[List[str]] = None,
    exclude: Optional[set] = None,
    max_names: int = 4,
) -> Dict[str, int]:
    """Weekly rebuild: every name must re-pass A (contrast / legacy)."""
    cand = list(candidates) if candidates is not None else list(AI_CANDIDATES_NARROW)
    exclude = exclude or set()
    narrow_mode = len(cand) <= 20
    scored = []
    for code in cand:
        if code in exclude:
            continue
        r = broker.row(code, signal_dt)
        if r is None or pd.isna(r.get("ma20")):
            continue
        f = features_on(r)
        ok, role, score = pass_new_entry_A(code, f, capital, narrow_mode)
        if not ok:
            continue
        scored.append((score, code, role, f))

    scored.sort(key=lambda x: -x[0])
    picks = []
    n_core = n_el = 0
    for item in scored:
        score, code, role, f = item
        if role == "核心" and n_core >= 3:
            continue
        if role == "弹性" and n_el >= 1:
            continue
        picks.append(item)
        n_core += role == "核心"
        n_el += role == "弹性"
        if len(picks) >= max_names:
            break

    targets: Dict[str, int] = {}
    for score, code, role, f in picks:
        w = 0.16 if role == "核心" else 0.10
        sh = target_shares(capital * w, f["close"], code)
        if sh > 0:
            targets[code] = sh
    return targets


def aggressive_targets_hold_hard(
    capital: float,
    signal_dt: pd.Timestamp,
    broker: Broker,
    book: "Book",
    roles: Dict[str, str],
    candidates: Optional[List[str]] = None,
) -> Tuple[Dict[str, int], Dict[str, str]]:
    """v1.2: keep holdings until hard exit; fill empty seats via A only."""
    cand = list(candidates) if candidates is not None else list(AI_CANDIDATES_NARROW)
    targets: Dict[str, int] = {}
    new_roles = dict(roles)
    for code, sh in list(book.shares.items()):
        if sh <= 0:
            continue
        r = broker.row(code, signal_dt)
        if r is None:
            continue
        f = features_on(r)
        if hard_exit(code, f):
            new_roles.pop(code, None)
            continue
        # keep shares as-is (no weekly resize churn)
        targets[code] = sh
        if code not in new_roles:
            new_roles[code] = "核心" if code in CORE_HINT else "弹性"
    need = max(0, 4 - len(targets))
    if need > 0:
        fill = aggressive_targets(capital, signal_dt, broker, cand, exclude=set(targets), max_names=need)
        for code, sh in fill.items():
            targets[code] = sh
            r = broker.row(code, signal_dt)
            f = features_on(r) if r is not None else {}
            ok, role, _ = pass_new_entry_A(code, f, capital, len(cand) <= 20) if f else (False, "弹性", 0)
            new_roles[code] = role or "弹性"
    return targets, new_roles


def is_rebalance_day(dt: pd.Timestamp, dates: List[pd.Timestamp]) -> bool:
    idx = dates.index(dt)
    if idx == 0:
        return True
    prev = dates[idx - 1]
    return dt.isocalendar().week != prev.isocalendar().week or dt.year != prev.year


def _gate_mode_on(sig: pd.Timestamp) -> str:
    """周频调仓日查询 market_gate；失败则正常。"""
    try:
        import market_gate

        g = market_gate.detect_gate(sig)
        return g.gate_mode
    except Exception:
        return "正常"


def _apply_gate_to_targets(
    targets: Dict[str, int],
    book: Book,
    roles: Dict[str, str],
    gate_mode: str,
    capital: float,
    signal_dt: pd.Timestamp,
    broker: Broker,
) -> Dict[str, int]:
    """
    全局阻断/防御：禁止新建；防御时弹性清/半仓，权益目标≤50%。
    持有宽：未硬退出的核心尽量保留。
    """
    if gate_mode not in ("全局阻断", "防御"):
        return targets

    # 先保留已有持仓（不硬清核心），禁止 targets 中的新建代码
    held = {c: sh for c, sh in book.shares.items() if sh > 0}
    out: Dict[str, int] = {}
    for code, sh in held.items():
        role = roles.get(code, "核心" if code in CORE_HINT else "弹性")
        r = broker.row(code, signal_dt)
        if r is None:
            continue
        f = features_on(r)
        if hard_exit(code, f):
            continue
        if gate_mode == "防御" and role == "弹性":
            # 弹性降至半仓（手数对齐）
            lot = lot_size(code)
            half = floor_lot(sh // 2, lot)
            if half > 0:
                out[code] = half
            continue
        out[code] = sh

    if gate_mode == "防御":
        # 若权益仍 >50%，按市值从弹性/弱核心减
        px = {c: broker.px_field(c, signal_dt, "close") for c in out}
        px = {k: v for k, v in px.items() if v}
        nav = book.cash + sum(out.get(c, 0) * px.get(c, 0) for c in set(out) | set(book.shares))
        # 简化：用当前 targets 市值估
        invested = sum(out[c] * px[c] for c in out if c in px)
        if nav > 0 and invested / nav > 0.50:
            # 按权重从大到小削减弹性
            ordered = sorted(
                out.keys(),
                key=lambda c: (roles.get(c) != "弹性", -(out[c] * px.get(c, 0))),
            )
            for c in ordered:
                if invested / nav <= 0.50:
                    break
                if roles.get(c, "核心") == "弹性" or c not in CORE_HINT:
                    invested -= out[c] * px.get(c, 0)
                    out.pop(c, None)
    return out


def run_account(
    name: str,
    capital0: float,
    start: pd.Timestamp,
    end: pd.Timestamp,
    broker: Broker,
    mode: str,
    agg_candidates: Optional[List[str]] = None,
    agg_hold_mode: str = "hold_hard",
    use_market_gate: bool = True,
) -> dict:
    dates = [d for d in broker.dates if start <= d <= end]
    if len(dates) < 5:
        return {"error": "not enough dates", "name": name}

    cand = list(agg_candidates) if agg_candidates is not None else list(AI_CANDIDATES_NARROW)
    book = Book(cash=capital0, shares={})
    roles: Dict[str, str] = {}
    signal0 = dates[0]
    gate0 = _gate_mode_on(signal0) if use_market_gate and mode != "stable" else "正常"
    if mode == "stable":
        targets = stable_targets(capital0, signal0, broker)
    elif agg_hold_mode == "rebuild":
        targets = aggressive_targets(capital0, signal0, broker, cand)
    else:
        targets = aggressive_targets(capital0, signal0, broker, cand)
        for code in targets:
            roles[code] = "核心" if code in CORE_HINT else "弹性"
    if use_market_gate and mode != "stable" and gate0 in ("全局阻断", "防御"):
        # 首周也禁止在危机中满仓新建：清空新建，保持空仓或仅硬规则
        targets = {}
    trades = rebalance_to(book, targets, signal0, broker)
    gate_events = [{"date": str(signal0.date()), "gate": gate0}]

    nav_rows = []
    for i, dt in enumerate(dates):
        if i > 0 and is_rebalance_day(dt, dates):
            sig = dates[i - 1]
            px_tmp = {
                c: broker.px_field(c, sig, "close")
                for c in set(book.shares) | set(cand) | {STABLE_CORE, STABLE_SAT}
            }
            px_tmp = {k: v for k, v in px_tmp.items() if v}
            cap_now = book.value(px_tmp)
            gmode = _gate_mode_on(sig) if use_market_gate and mode != "stable" else "正常"
            gate_events.append({"date": str(sig.date()), "gate": gmode})
            if mode == "stable":
                targets = stable_targets(cap_now, sig, broker)
            elif agg_hold_mode == "rebuild":
                targets = aggressive_targets(cap_now, sig, broker, cand)
                if gmode in ("全局阻断", "防御"):
                    targets = _apply_gate_to_targets(targets, book, roles, gmode, cap_now, sig, broker)
            else:
                targets, roles = aggressive_targets_hold_hard(cap_now, sig, broker, book, roles, cand)
                if gmode in ("全局阻断", "防御"):
                    # 防御：不补空席；并对弹性降仓
                    if gmode == "防御":
                        targets = _apply_gate_to_targets(targets, book, roles, gmode, cap_now, sig, broker)
                    else:
                        # 全局阻断：仅保留未硬退出存量，清空新建
                        keep: Dict[str, int] = {}
                        for c, sh in book.shares.items():
                            if sh <= 0:
                                continue
                            r = broker.row(c, sig)
                            if r is None:
                                continue
                            if not hard_exit(c, features_on(r)):
                                keep[c] = sh
                        targets = keep
            trades += rebalance_to(book, targets, sig, broker)

        px = {}
        for c in list(book.shares.keys()):
            p = broker.px_field(c, dt, "close")
            if p:
                px[c] = p
        nav = book.value(px)
        nav_rows.append({"date": dt, "nav": nav, "cash": book.cash, "n": sum(1 for s in book.shares.values() if s > 0)})

    nav_df = pd.DataFrame(nav_rows).set_index("date")
    ret = nav_df["nav"].iloc[-1] / capital0 - 1
    dd = (nav_df["nav"] / nav_df["nav"].cummax() - 1).min()
    r = nav_df["nav"].pct_change().dropna()
    vol = float(r.std() * np.sqrt(252)) if len(r) else 0.0
    return {
        "account": name,
        "mode": mode,
        "agg_hold_mode": agg_hold_mode if mode != "stable" else None,
        "use_market_gate": use_market_gate if mode != "stable" else False,
        "gate_events": gate_events if mode != "stable" else [],
        "start": str(dates[0].date()),
        "end": str(dates[-1].date()),
        "trading_days": len(dates),
        "capital0": capital0,
        "nav_end": round(float(nav_df["nav"].iloc[-1]), 2),
        "return_pct": round(ret * 100, 2),
        "max_dd_pct": round(float(dd) * 100, 2),
        "ann_vol_pct": round(vol * 100, 2),
        "n_trades": len(trades),
        "final_shares": {k: v for k, v in book.shares.items() if v},
        "final_cash": round(book.cash, 2),
        "nav": nav_df.reset_index().assign(date=lambda x: x["date"].dt.strftime("%Y-%m-%d")).to_dict("records"),
    }


def hs300_return(start: pd.Timestamp, end: pd.Timestamp) -> dict:
    idx = pd.read_csv(ROOT / "data" / "index_000300_daily_full.csv")
    idx["trade_date"] = pd.to_datetime(idx["trade_date"].astype(str))
    idx = idx[(idx.trade_date >= start) & (idx.trade_date <= end)].sort_values("trade_date")
    if len(idx) < 2:
        return {"return_pct": None}
    r = float(idx.iloc[-1]["close"] / idx.iloc[0]["close"] - 1)
    return {"return_pct": round(r * 100, 2), "n": len(idx)}


def mindray_bh(capital: float, start: pd.Timestamp, end: pd.Timestamp, broker: Broker) -> dict:
    dates = [d for d in broker.dates if start <= d <= end]
    if not dates:
        return {}
    r0 = broker.row(STABLE_CORE, dates[0])
    if r0 is None:
        return {}
    sh = target_shares(capital * 0.95, float(r0["close"]), STABLE_CORE)
    ep = broker.exec_price(STABLE_CORE, dates[0])
    if not ep:
        return {}
    _, px0 = ep
    cash = capital - sh * px0
    p1 = broker.px_field(STABLE_CORE, dates[-1], "close")
    nav = cash + sh * p1
    return {"return_pct": round((nav / capital - 1) * 100, 2), "shares": sh}


def main():
    panel = enrich(load_panel("full"))
    broker = Broker(panel)
    summary = []
    nav_dump = []
    compare_rows = []
    print(f"full pool eligible={len(AI_CANDIDATES_FULL)} narrow={len(AI_CANDIDATES_NARROW)}")

    for w in [30, 60, 90, 120]:
        start = ASOF - pd.Timedelta(days=w)
        dates = [d for d in broker.dates if start <= d <= ASOF]
        if not dates:
            continue
        start_td = dates[0]
        hs = hs300_return(start_td, ASOF)
        bh = mindray_bh(80_000, start_td, ASOF, broker)
        st = run_account("稳健户", 80_000, start_td, ASOF, broker, "stable")
        ag_n = run_account(
            "激进窄池",
            350_000,
            start_td,
            ASOF,
            broker,
            "aggressive",
            AI_CANDIDATES_NARROW,
            agg_hold_mode="hold_hard",
        )
        ag_f = run_account(
            "激进全池",
            350_000,
            start_td,
            ASOF,
            broker,
            "aggressive",
            AI_CANDIDATES_FULL,
            agg_hold_mode="hold_hard",
        )
        ag_f_rb = run_account(
            "激进全池rebuild",
            350_000,
            start_td,
            ASOF,
            broker,
            "aggressive",
            AI_CANDIDATES_FULL,
            agg_hold_mode="rebuild",
        )
        summary.append(
            {
                "window_calendar_days": w,
                "start": st.get("start"),
                "end": st.get("end"),
                "trading_days": st.get("trading_days"),
                "stable_ret_pct": st.get("return_pct"),
                "stable_max_dd_pct": st.get("max_dd_pct"),
                "agg_narrow_ret_pct": ag_n.get("return_pct"),
                "agg_narrow_dd_pct": ag_n.get("max_dd_pct"),
                "agg_narrow_trades": ag_n.get("n_trades"),
                "agg_narrow_final": ag_n.get("final_shares"),
                "agg_full_ret_pct": ag_f.get("return_pct"),
                "agg_full_dd_pct": ag_f.get("max_dd_pct"),
                "agg_full_trades": ag_f.get("n_trades"),
                "agg_full_final": ag_f.get("final_shares"),
                "agg_full_rebuild_ret_pct": ag_f_rb.get("return_pct"),
                "agg_full_rebuild_dd_pct": ag_f_rb.get("max_dd_pct"),
                "agg_full_rebuild_trades": ag_f_rb.get("n_trades"),
                "hs300_ret_pct": hs.get("return_pct"),
                "mindray_bh_ret_pct": bh.get("return_pct"),
            }
        )
        compare_rows.append(summary[-1])
        nav_dump.append(
            {
                "window": w,
                "stable_nav": st.get("nav"),
                "aggressive_narrow_nav": ag_n.get("nav"),
                "aggressive_full_nav": ag_f.get("nav"),
                "aggressive_full_rebuild_nav": ag_f_rb.get("nav"),
            }
        )
        print(
            f"{w}d stable={st.get('return_pct')} narrow(hh)={ag_n.get('return_pct')} "
            f"full(hh)={ag_f.get('return_pct')} full(rb)={ag_f_rb.get('return_pct')} "
            f"hs300={hs.get('return_pct')}"
        )

    sum_df = pd.DataFrame(summary)
    sum_df.to_csv(OUT / "dual_account_rules_backtest_summary.csv", index=False)
    sum_df.to_csv(OUT / "dual_account_universe_compare_20260724.csv", index=False)
    payload = {
        "asof": str(ASOF.date()),
        "fees": "0 (no stamp tax, no commission)",
        "exec": "signal close -> next open",
        "rebalance": "weekly (first session of ISO week)",
        "universe": {
            "narrow_n": len(AI_CANDIDATES_NARROW),
            "full_eligible_n": len(AI_CANDIDATES_FULL),
            "note": "全池=系统关注池159剔除光伏/锂电/医药等主题后约135只；非沪深全A（本地无全市场日线）",
            "full_codes": AI_CANDIDATES_FULL,
        },
        "rule_notes": [
            "稳健：周频；迈瑞为主；公牛仅低/中+企稳确认时约20%",
            "激进默认 hold_hard（SELECTION_ENGINE v1.3）：入场过A，持有仅硬退出清仓，空席才补；§1.1市场闸门待接入",
            "激进全池 rebuild：对照——每周名单重过A（换手高，短窗易磨损）",
            "手数：普通新建≤20%；贵价设备类新建≤15%",
        ],
        "summary": summary,
    }
    (OUT / "dual_account_rules_backtest_20260724.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT / "dual_account_rules_backtest_nav_20260724.json").write_text(
        json.dumps({"windows": nav_dump}, ensure_ascii=False), encoding="utf-8"
    )
    cols = [
        "window_calendar_days",
        "trading_days",
        "agg_narrow_ret_pct",
        "agg_narrow_dd_pct",
        "agg_full_ret_pct",
        "agg_full_dd_pct",
        "hs300_ret_pct",
        "stable_ret_pct",
    ]
    print("\nCOMPARE\n", sum_df[cols].to_string(index=False))


if __name__ == "__main__":
    main()
