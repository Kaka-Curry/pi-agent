# -*- coding: utf-8 -*-
"""大钱逻辑回测：形态进、最多 3 只、破 MA20 或成本 −10% 出。不写回 score_v3。

进：周五缩量回踩或升势放量 → 下周一收买。
出：收盘 < MA20 或相对成本 ≤ −10%。
等权、往返成本 0.15%。不是事后锁定炬光/优迅/长飞三个名字。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring_config import (
    V3_ACCEL_DD_MAX,
    V3_ACCEL_RET1_MIN,
    V3_ACCEL_RET20_MIN,
    V3_ACCEL_VOLR_MIN,
    V3_LEAD_BIAS_MAX,
    V3_LEAD_BIAS_MIN,
    V3_LEAD_DD_MAX,
    V3_LEAD_DD_MIN,
    V3_LEAD_RET1_MAX,
    V3_LEAD_RET1_MIN,
    V3_LEAD_RET20_MIN,
    V3_LEAD_VOLR_MAX,
)
from universe import CANDIDATE_TS_CODES
from v3_lead_overlay import is_limit_up_ret

PANEL = ROOT / "data" / "input_data_with_factors.csv"
PICKS = ROOT / "output" / "paper_ab_picks.csv"
IDX_CANDIDATES = (
    ROOT / "data" / "index_000300_daily_full.csv",
    ROOT / "data" / "index_000300_daily.csv",
)
OUT_MD = ROOT / "output" / "max_return_logic_backtest.md"
OUT_CSV = ROOT / "output" / "max_return_logic_backtest.csv"

MAX_N = 3
STOP = -0.10
BUY_COST = 0.00025
SELL_COST = 0.00125
THESE3 = ("688167.SH", "688807.SH", "601869.SH")


def _ymd(s: object) -> str:
    return str(s).replace("-", "").replace(" ", "")[:8]


def _load_idx() -> pd.Series:
    for p in IDX_CANDIDATES:
        if not p.is_file():
            continue
        raw = pd.read_csv(p)
        date_col = "trade_date" if "trade_date" in raw.columns else raw.columns[0]
        s = pd.Series(
            pd.to_numeric(raw["close"], errors="coerce").values,
            index=raw[date_col].map(_ymd),
        ).dropna()
        return s[~s.index.duplicated(keep="last")].sort_index()
    return pd.Series(dtype=float)


def _tag(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby("ts_code", sort=False)
    out = df.copy()
    out["high10"] = g["close"].transform(lambda s: s.rolling(10, min_periods=5).max())
    vol20 = g["vol"].transform(lambda s: s.rolling(20, min_periods=10).mean())
    out["volr"] = pd.to_numeric(out["vol"], errors="coerce") / (vol20 + 1e-8)
    out["yest_ret"] = g["ret_1d"].shift(1)
    r1 = pd.to_numeric(out["ret_1d"], errors="coerce")
    bias = pd.to_numeric(out["bias_ma20"], errors="coerce")
    r20 = pd.to_numeric(out["ret_20d"], errors="coerce")
    close = pd.to_numeric(out["close"], errors="coerce")
    dd = 1.0 - close / pd.to_numeric(out["high10"], errors="coerce")
    volr = pd.to_numeric(out["volr"], errors="coerce")
    today_lu = np.array([is_limit_up_ret(c, r) for c, r in zip(out["ts_code"], r1)])
    yest_lu = np.array([is_limit_up_ret(c, r) for c, r in zip(out["ts_code"], out["yest_ret"])])
    chase = yest_lu & (r1 >= 0) & (~today_lu)
    out["lead"] = (
        (~today_lu)
        & r1.between(V3_LEAD_RET1_MIN, V3_LEAD_RET1_MAX)
        & dd.between(V3_LEAD_DD_MIN, V3_LEAD_DD_MAX)
        & bias.between(V3_LEAD_BIAS_MIN, V3_LEAD_BIAS_MAX)
        & (r20 > V3_LEAD_RET20_MIN)
        & (volr < V3_LEAD_VOLR_MAX)
    )
    out["accel"] = (
        (~today_lu)
        & (~chase)
        & (r20 > V3_ACCEL_RET20_MIN)
        & (volr >= V3_ACCEL_VOLR_MIN)
        & (dd <= V3_ACCEL_DD_MAX)
        & (r1 > V3_ACCEL_RET1_MIN)
    )
    out["setup"] = out["lead"].fillna(False) | out["accel"].fillna(False)
    out["below_ma20"] = bias < 0
    return out


def _week_opens(cal: list[str]) -> list[str]:
    out: list[str] = []
    last_week = None
    for d in cal:
        key = pd.Timestamp(d).strftime("%G-%V")
        if key != last_week:
            out.append(d)
            last_week = key
    return out


def _prev_session(cal: list[str], day: str) -> str | None:
    if day not in cal:
        return None
    i = cal.index(day)
    return cal[i - 1] if i else None


def simulate(
    px: pd.DataFrame,
    *,
    start: str,
    emit: dict[str, set[str]] | None,
    only: frozenset[str] | None,
) -> tuple[pd.DataFrame, list[dict]]:
    cal = [d for d in sorted(px["trade_date"].unique()) if d >= start]
    opens = [d for d in _week_opens(cal) if d >= start]
    close = px.set_index(["ts_code", "trade_date"])["close"]
    setup = px.set_index(["ts_code", "trade_date"])["setup"]
    below = px.set_index(["ts_code", "trade_date"])["below_ma20"]
    r20 = px.set_index(["ts_code", "trade_date"])["ret_20d"]

    book: dict[str, float] = {}
    book_entry: dict[str, str] = {}
    trades: list[dict] = []
    rows = []
    equity = 1.0
    last_mark: str | None = None

    def price(code: str, day: str) -> float | None:
        try:
            v = float(close.loc[(code, day)])
        except KeyError:
            return None
        return v if v > 0 else None

    for buy_day in opens:
        sig = _prev_session(cal, buy_day)
        if not sig:
            continue
        if last_mark and book:
            week = []
            for code in book:
                p0 = price(code, last_mark)
                p1 = price(code, buy_day)
                if p0 and p1:
                    week.append(p1 / p0 - 1.0)
            if week:
                equity *= 1.0 + float(np.mean(week))

        dead = []
        for code, cost in list(book.items()):
            why = None
            exit_px = None
            for day in (sig, buy_day):
                p = price(code, day)
                if p is None:
                    continue
                try:
                    ma_hit = bool(below.loc[(code, day)])
                except KeyError:
                    ma_hit = False
                if ma_hit:
                    exit_px, why = p, "ma20"
                if p / cost - 1.0 <= STOP:
                    exit_px, why = p, "stop"
            if exit_px is not None:
                trades.append({
                    "code": code,
                    "buy": book_entry[code],
                    "sell": buy_day,
                    "ret": exit_px / cost - 1.0,
                    "why": why,
                })
                equity *= (1.0 - SELL_COST / max(len(book), 1))
                dead.append(code)
        for code in dead:
            book.pop(code, None)
            book_entry.pop(code, None)

        slots = MAX_N - len(book)
        if slots > 0:
            try:
                flags = setup.xs(sig, level="trade_date")
            except KeyError:
                flags = pd.Series(dtype=bool)
            cands = [str(c) for c, ok in flags.items() if bool(ok)]
            if only:
                cands = [c for c in cands if c in only]
            if emit is not None:
                allow = emit.get(sig, set())
                cands = [c for c in cands if c in allow]
            cands = [c for c in cands if c not in book and price(c, buy_day)]

            def _key(c: str) -> tuple:
                in_em = 0 if emit and c in emit.get(sig, set()) else 1
                try:
                    rr = float(r20.loc[(c, sig)])
                except (KeyError, TypeError, ValueError):
                    rr = -9.0
                return (in_em, -rr)

            cands.sort(key=_key)
            bought = 0
            for code in cands[:slots]:
                p = price(code, buy_day)
                if not p:
                    continue
                book[code] = p
                book_entry[code] = buy_day
                bought += 1
            if bought:
                equity *= (1.0 - BUY_COST)

        last_mark = buy_day
        rows.append({"date": buy_day, "equity": equity, "n": len(book)})

    out = pd.DataFrame(rows)
    if not out.empty:
        peak = out["equity"].cummax()
        out["dd"] = out["equity"] / peak - 1.0
    return out, trades


def _stats(eq: pd.DataFrame, idx: pd.Series, trades: list[dict]) -> dict:
    if eq.empty:
        return {"n_weeks": 0, "net": None}
    net = float(eq["equity"].iloc[-1] - 1.0)
    dd = float(eq["dd"].min()) if "dd" in eq.columns else None
    idx_ret = None
    a, b = str(eq["date"].iloc[0]), str(eq["date"].iloc[-1])
    if a in idx.index and b in idx.index and float(idx.loc[a]) > 0:
        idx_ret = float(idx.loc[b]) / float(idx.loc[a]) - 1.0
    rets = [t["ret"] for t in trades]
    return {
        "n_weeks": int(len(eq)),
        "net": net,
        "dd": dd,
        "idx": idx_ret,
        "n_trades": len(trades),
        "trade_hit": float(np.mean([r > 0 for r in rets])) if rets else None,
    }


def main() -> None:
    px = pd.read_csv(
        PANEL,
        usecols=["trade_date", "ts_code", "close", "vol", "ret_1d", "ret_20d", "bias_ma20"],
    )
    px["ts_code"] = px["ts_code"].astype(str)
    px = px[px["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    px["trade_date"] = px["trade_date"].map(_ymd)
    px = px.sort_values(["ts_code", "trade_date"])
    px = _tag(px)

    emit: dict[str, set[str]] = {}
    if PICKS.is_file():
        picks = pd.read_csv(PICKS, usecols=["reco_date", "arm", "ts_code"])
        picks = picks[picks["arm"].astype(str) == "baseline"]
        picks["reco_date"] = picks["reco_date"].map(_ymd)
        for d, g in picks.groupby("reco_date"):
            emit[str(d)] = set(g["ts_code"].astype(str))

    idx = _load_idx()
    jobs = [
        ("形态最多3只·2022起", "20220104", None, None),
        ("发出∩形态最多3只·2025-06起", "20250530", emit, None),
        ("只做这三只·形态进同样出", "20220104", None, frozenset(THESE3)),
    ]
    lines = [
        "# 大钱逻辑回测",
        "",
        "> 周五缩量回踩或升势放量 → 下周一等权买，最多 3 只。"
        "收盘 < MA20 或成本 −10% 出。往返 0.15%。不写回 score_v3。",
        "",
        "| 口径 | 周数 | 净累计 | 最大回撤 | 沪深300 | 笔数 | 笔胜率 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    summary_rows = []
    for name, start, em, only in jobs:
        eq, trades = simulate(px, start=start, emit=em, only=only)
        st = _stats(eq, idx, trades)
        summary_rows.append({"name": name, **st})
        if st["net"] is None:
            lines.append(f"| {name} | 0 | — | — | — | 0 | — |")
            continue
        ix = "—" if st["idx"] is None else f"{st['idx']:+.1%}"
        hit = "—" if st["trade_hit"] is None else f"{st['trade_hit']:.1%}"
        lines.append(
            f"| {name} | {st['n_weeks']} | {st['net']:+.1%} | {st['dd']:+.1%} | "
            f"{ix} | {st['n_trades']} | {hit} |"
        )

    start_bh, end_bh = "20250603", str(px["trade_date"].max())
    bh = []
    names = []
    for code in THESE3:
        sub = px[(px["ts_code"] == code) & (px["trade_date"] >= start_bh)]
        if len(sub) < 2:
            continue
        bh.append(float(sub.iloc[-1]["close"]) / float(sub.iloc[0]["close"]) - 1.0)
        names.append(code)
    if len(bh) == 3:
        lines += [
            "",
            f"- 这三只 **{start_bh}→{end_bh} 死拿等权**（无卖因）："
            f"**{float(np.mean(bh)):+.1%}**"
            f"（炬光 {bh[0]:+.1%} / 优迅 {bh[1]:+.1%} / 长飞 {bh[2]:+.1%}）",
        ]
    lines += [
        "",
        "> 第一行才是「大钱逻辑」。发出∩形态更接近优迅/长飞的进法。"
        "只做这三只 / 死拿是事后选名字，不是逻辑。",
        "",
    ]
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    pd.DataFrame(summary_rows).to_csv(OUT_CSV, index=False)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
