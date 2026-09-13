# -*- coding: utf-8 -*-
"""A 引擎诚实回测：周五 paper baseline Top → 下周一收买 → 再下周一收卖。

口径对齐 2026-08-29 画布：等权、印花税 0.10% + 双边佣金各 0.025%。
不写回 score_v3。用已落盘的 paper_ab_picks，不重算权重。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PICKS = ROOT / "output" / "paper_ab_picks.csv"
PX = ROOT / "data" / "input_data_with_factors.csv"
IDX_CANDIDATES = (
    ROOT / "data" / "index_000300_daily_full.csv",
    ROOT / "data" / "index_000300_daily.csv",
)
OUT_CSV = ROOT / "output" / "monday_top_weekly_backtest.csv"
OUT_MD = ROOT / "output" / "monday_top_weekly_backtest.md"

ARM = "baseline"
BUY_COST = 0.00025
SELL_COST = 0.00100 + 0.00025
ROUND_TRIP = BUY_COST + SELL_COST


def _ymd(s: object) -> str:
    return str(s).replace("-", "").replace(" ", "")[:8]


def _load_px() -> pd.DataFrame:
    px = pd.read_csv(PX, usecols=["ts_code", "trade_date", "close"])
    px["ts_code"] = px["ts_code"].astype(str)
    px["trade_date"] = px["trade_date"].map(_ymd)
    px["close"] = pd.to_numeric(px["close"], errors="coerce")
    return px.dropna(subset=["close"])


def _load_idx() -> pd.Series:
    for p in IDX_CANDIDATES:
        if not p.is_file():
            continue
        raw = pd.read_csv(p)
        date_col = "trade_date" if "trade_date" in raw.columns else raw.columns[0]
        close_col = "close" if "close" in raw.columns else "close"
        if close_col not in raw.columns:
            continue
        s = pd.Series(
            pd.to_numeric(raw[close_col], errors="coerce").values,
            index=raw[date_col].map(_ymd),
        ).dropna()
        return s[~s.index.duplicated(keep="last")].sort_index()
    return pd.Series(dtype=float)


def _next_week_open(cal: list[str], session: str) -> str | None:
    """本周之后的下一周首个交易日（节后可能是周二）。"""
    start = (pd.Timestamp(session) + pd.Timedelta(days=1)).normalize()
    while int(start.weekday()) != 0:
        start += pd.Timedelta(days=1)
    key = start.strftime("%Y%m%d")
    for d in cal:
        if d >= key:
            return d
    return None


def run() -> pd.DataFrame:
    picks = pd.read_csv(PICKS)
    base = picks[picks["arm"].astype(str) == ARM].copy()
    base["reco_date"] = base["reco_date"].map(_ymd)
    fridays = sorted({d for d in base["reco_date"] if int(pd.Timestamp(d).weekday()) == 4})

    px = _load_px()
    cal = sorted(px["trade_date"].unique())
    idx = _load_idx()
    close_map = px.set_index(["ts_code", "trade_date"])["close"]

    rows = []
    for fri in fridays:
        buy = _next_week_open(cal, fri)
        if not buy:
            continue
        sell = _next_week_open(cal, buy)
        if not sell:
            continue
        day = base[base["reco_date"] == fri]
        if "score_eligible_rank" in day.columns:
            day = day[day["score_eligible_rank"].astype(str).str.lower().isin(("true", "1"))]
        codes = [str(c) for c in day.sort_values("rank")["ts_code"].tolist()]
        rets = []
        for code in codes:
            try:
                a = float(close_map.loc[(code, buy)])
                b = float(close_map.loc[(code, sell)])
            except KeyError:
                continue
            if a <= 0 or b <= 0:
                continue
            rets.append(b / a - 1.0)
        if not rets:
            continue
        raw = float(pd.Series(rets).mean())
        net = (1.0 + raw) * (1.0 - ROUND_TRIP) - 1.0
        idx_ret = None
        if buy in idx.index and sell in idx.index and float(idx.loc[buy]) > 0:
            idx_ret = float(idx.loc[sell]) / float(idx.loc[buy]) - 1.0
        rows.append({
            "friday": fri,
            "buy": buy,
            "sell": sell,
            "n": int(len(rets)),
            "raw": raw,
            "net": net,
            "hit": float((pd.Series(rets) > 0).mean()),
            "idx": idx_ret,
        })
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    eq = (1.0 + out["net"]).cumprod()
    out["equity"] = eq
    peak = eq.cummax()
    out["dd"] = eq / peak - 1.0
    OUT_CSV.write_text(out.to_csv(index=False), encoding="utf-8")
    n = len(out)
    net_total = float(eq.iloc[-1] - 1.0)
    idx_eq = None
    if out["idx"].notna().any():
        idx_eq = float((1.0 + out["idx"].fillna(0.0)).cumprod().iloc[-1] - 1.0)
    lines = [
        "# 周一 Top 周持回测（A 引擎）",
        "",
        "> 周五 paper `baseline` eligible Top → 下周一收买 → 再下周一收卖。"
        f" 成本往返 {ROUND_TRIP:.3%}。不写回 score_v3。",
        "",
        f"- 完整周 **{n}** · 净累计 **{net_total:+.1%}** · 周胜率 "
        f"**{(out['net'] > 0).mean():.1%}** · 最大回撤 **{float(out['dd'].min()):+.1%}**",
    ]
    if idx_eq is not None:
        lines.append(f"- 同期沪深300 **{idx_eq:+.1%}**")
    lines += [
        "",
        "| 周五 | 买入 | 卖出 | 只数 | 净收益 | 沪深300 |",
        "|---|---|---|---:|---:|---:|",
    ]
    for _, r in out.iterrows():
        ix = "—" if pd.isna(r["idx"]) else f"{float(r['idx']):+.2%}"
        lines.append(
            f"| {r['friday']} | {r['buy']} | {r['sell']} | {int(r['n'])} | "
            f"{float(r['net']):+.2%} | {ix} |"
        )
    lines.append("")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    return out


if __name__ == "__main__":
    df = run()
    if df.empty:
        raise SystemExit("no complete weeks")
    print(f"weeks={len(df)} net={float(df['equity'].iloc[-1] - 1):+.1%} "
          f"dd={float(df['dd'].min()):+.1%}")
