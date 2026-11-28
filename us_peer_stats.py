# -*- coding: utf-8 -*-
"""A股 ↔ 美股锚：收益、RS、走势相关性（只读，不写 score_v3）。

供：
  - feedback/us_peer_lens.py
  - web/stock_detail_ui.py
  - generate_position_action_plan.py
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from us_mapping import resolve_a, summarize_a
from us_prices import load_us_cache, us_returns

ROOT = Path(__file__).resolve().parent

US_NAME_ZH = {
    "NVDA": "英伟达",
    "AVGO": "博通",
    "AMD": "超威半导体",
    "AAOI": "应用光电",
    "COHR": "相干/阔别",
    "LITE": "朗美通",
    "IPGP": "IPG光子",
    "GLW": "康宁",
    "CIEN": "Ciena光网络",
    "SANM": "新美亚",
    "FLEX": "伟创力",
    "JBL": "捷普",
    "SMCI": "超微电脑",
    "DELL": "戴尔科技",
    "MDT": "美敦力",
    "ABT": "雅培",
    "ISRG": "直觉外科",
    "SYK": "史赛克",
    "ENPH": "Enphase能源",
    "FSLR": "第一太阳能",
    "MU": "美光科技",
}


def us_name_zh(ticker: str | None, fallback: str | None = None) -> str:
    t = str(ticker or "").strip().upper()
    if not t:
        return fallback or "—"
    return US_NAME_ZH.get(t) or fallback or t

A_OHLC = ROOT / "data" / "input_data.csv"


@lru_cache(maxsize=1)
def _load_a_ohlc() -> pd.DataFrame:
    if not A_OHLC.is_file():
        return pd.DataFrame(columns=["trade_date", "ts_code", "close"])
    df = pd.read_csv(A_OHLC, usecols=["trade_date", "ts_code", "close"])
    df["trade_date"] = df["trade_date"].astype(str).str.slice(0, 10)
    df["ts_code"] = df["ts_code"].astype(str)
    return df


def clear_caches() -> None:
    _load_a_ohlc.cache_clear()


def _a_close_series(ts_code: str) -> pd.Series:
    df = _load_a_ohlc()
    code = str(ts_code)
    sub = df[df["ts_code"] == code].sort_values("trade_date")
    if sub.empty:
        bare = code.split(".")[0]
        sub = df[df["ts_code"].str.startswith(bare)].sort_values("trade_date")
    if sub.empty:
        return pd.Series(dtype=float)
    s = sub.set_index("trade_date")["close"].astype(float)
    s = s[~s.index.duplicated(keep="last")]
    return s


def _us_close_series(ticker: str, cache: pd.DataFrame | None = None) -> pd.Series:
    df = cache if cache is not None else load_us_cache([ticker])
    if df is None or df.empty:
        return pd.Series(dtype=float)
    sub = df[df["us_ticker"].astype(str).str.upper() == str(ticker).upper()].sort_values("trade_date")
    if sub.empty:
        return pd.Series(dtype=float)
    s = sub.set_index(sub["trade_date"].astype(str).str.slice(0, 10))["close"].astype(float)
    s = s[~s.index.duplicated(keep="last")]
    return s


def _pct(series: pd.Series, n: int) -> float | None:
    if series is None or len(series) <= n:
        return None
    a = float(series.iloc[-1])
    b = float(series.iloc[-(n + 1)])
    if b == 0:
        return None
    return a / b - 1.0


def aligned_returns(
    ts_code: str,
    us_ticker: str,
    *,
    lookback: int = 90,
    cache: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """按共同交易日对齐的日收益。columns: a_ret, us_ret"""
    a = _a_close_series(ts_code)
    u = _us_close_series(us_ticker, cache=cache)
    if a.empty or u.empty:
        return pd.DataFrame(columns=["a_ret", "us_ret"])
    both = pd.concat([a.rename("a_close"), u.rename("us_close")], axis=1, join="inner").dropna()
    if both.empty:
        return pd.DataFrame(columns=["a_ret", "us_ret"])
    if lookback and len(both) > lookback + 1:
        both = both.iloc[-(lookback + 1) :]
    out = pd.DataFrame(
        {
            "a_ret": both["a_close"].pct_change(),
            "us_ret": both["us_close"].pct_change(),
        },
        index=both.index,
    ).dropna()
    return out


def corr_stats(
    ts_code: str,
    us_ticker: str,
    *,
    windows: tuple[int, ...] = (20, 60),
    cache: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """滚动/样本相关性。返回 corr_20d / corr_60d / n_overlap 等。"""
    rets = aligned_returns(ts_code, us_ticker, lookback=max(windows) + 5, cache=cache)
    out: dict[str, Any] = {
        "us_ticker": str(us_ticker).upper() if us_ticker else None,
        "n_overlap": int(len(rets)),
        "corr_note": "按共同日历日对齐的日收益 Pearson 相关；休市日已剔除",
    }
    for n in windows:
        out[f"corr_{n}d"] = None
    if rets.empty or len(rets) < 5:
        return out
    for n in windows:
        if len(rets) >= n:
            window = rets.iloc[-n:]
            c = window["a_ret"].corr(window["us_ret"])
            out[f"corr_{n}d"] = None if pd.isna(c) else float(c)
        else:
            c = rets["a_ret"].corr(rets["us_ret"])
            out[f"corr_{n}d"] = None if pd.isna(c) else float(c)
    # beta of A on US over longest available window
    w = rets.iloc[-max(windows) :] if len(rets) >= max(windows) else rets
    if len(w) >= 5 and float(w["us_ret"].var()) > 0:
        out["beta_us"] = float(np.cov(w["a_ret"], w["us_ret"])[0, 1] / w["us_ret"].var())
    else:
        out["beta_us"] = None
    return out


def peer_snapshot(
    ts_code: str,
    *,
    min_confidence: float = 0.0,
    cache: pd.DataFrame | None = None,
    ensure_cache: bool = False,
) -> dict[str, Any]:
    """个股详情 / action plan 用的扁平行：主锚 + RS + 相关性。"""
    if ensure_cache:
        from us_prices import tickers_from_mapping, update_cache
        from pathlib import Path as _P
        import time

        cp = ROOT / "data" / "us_daily_cache.csv"
        if (not cp.is_file()) or (time.time() - cp.stat().st_mtime) > 18 * 3600:
            update_cache(tickers_from_mapping(), limit=120)

    summary = summarize_a(ts_code, min_confidence=min_confidence)
    full = resolve_a(ts_code, min_confidence=min_confidence)
    top_us = summary.get("top_us")
    # 主锚若无美股缓存，回退到有行情的次优 comps
    if top_us:
        _cache = cache if cache is not None else load_us_cache([top_us])
        if _cache is None or _cache.empty or _cache[_cache["us_ticker"].astype(str).str.upper() == str(top_us).upper()].empty:
            for row in full.get("comps") or []:
                cand = row.get("us_ticker")
                if not cand:
                    continue
                c2 = load_us_cache([cand]) if cache is None else cache
                if c2 is not None and not c2.empty and not c2[c2["us_ticker"].astype(str).str.upper() == str(cand).upper()].empty:
                    top_us = cand
                    summary = dict(summary)
                    summary["top_us"] = cand
                    summary["top_us_name"] = row.get("us_name")
                    summary["top_relation"] = row.get("relation")
                    summary["top_weight"] = row.get("weight")
                    summary["top_confidence"] = row.get("confidence")
                    break
    a = _a_close_series(summary["a_code"])
    a_ret = {
        "a_last_date": str(a.index[-1]) if len(a) else None,
        "a_last_close": float(a.iloc[-1]) if len(a) else None,
        "a_ret_5d": _pct(a, 5),
        "a_ret_20d": _pct(a, 20),
    }
    u = us_returns(top_us, cache=cache) if top_us else {
        "us_ticker": None,
        "us_last_date": None,
        "us_last_close": None,
        "us_ret_5d": None,
        "us_ret_20d": None,
    }
    rs5 = rs20 = None
    if a_ret.get("a_ret_5d") is not None and u.get("us_ret_5d") is not None:
        rs5 = float(a_ret["a_ret_5d"]) - float(u["us_ret_5d"])
    if a_ret.get("a_ret_20d") is not None and u.get("us_ret_20d") is not None:
        rs20 = float(a_ret["a_ret_20d"]) - float(u["us_ret_20d"])
    corr = corr_stats(summary["a_code"], top_us, cache=cache) if top_us else {
        "us_ticker": None,
        "n_overlap": 0,
        "corr_20d": None,
        "corr_60d": None,
        "beta_us": None,
        "corr_note": "无主美股锚",
    }

    # secondary comps corr (top 3)
    comps_brief = []
    for row in (full.get("comps") or [])[:3]:
        ut = row.get("us_ticker")
        cs = corr_stats(summary["a_code"], ut, cache=cache) if ut else {}
        comps_brief.append(
            {
                "us_ticker": ut,
                "us_name": row.get("us_name"),
                "relation": row.get("relation"),
                "weight": row.get("weight"),
                "confidence": row.get("confidence"),
                "corr_20d": cs.get("corr_20d"),
                "corr_60d": cs.get("corr_60d"),
            }
        )

    return {
        "a_code": summary["a_code"],
        "top_us": top_us,
        "top_us_name": summary.get("top_us_name"),
        "top_us_name_zh": us_name_zh(top_us, summary.get("top_us_name")),
        "top_relation": summary.get("top_relation"),
        "top_weight": summary.get("top_weight"),
        "top_confidence": summary.get("top_confidence"),
        "theme_ids": summary.get("theme_ids") or [],
        "us_tickers": summary.get("us_tickers") or [],
        "n_comps": summary.get("n_comps") or 0,
        **a_ret,
        "us_last_date": u.get("us_last_date"),
        "us_last_close": u.get("us_last_close"),
        "us_ret_5d": u.get("us_ret_5d"),
        "us_ret_20d": u.get("us_ret_20d"),
        "rs_5d": rs5,
        "rs_20d": rs20,
        "corr_20d": corr.get("corr_20d"),
        "corr_60d": corr.get("corr_60d"),
        "beta_us": corr.get("beta_us"),
        "n_overlap": corr.get("n_overlap"),
        "comps_brief": comps_brief,
        "audit_only": True,
    }


def format_peer_lines(snap: dict[str, Any], *, prefix: str = "- ") -> list[str]:
    def pct(x):
        return "—" if x is None else f"{float(x) * 100:+.2f}%"

    def corr(x):
        return "—" if x is None else f"{float(x):+.2f}"

    if not snap.get("top_us"):
        return [f"{prefix}美股映射：暂无主锚（见 `data/us_ashare_mapping.json`）"]

    themes = ",".join(snap.get("theme_ids") or []) or "—"
    lines = [
        f"{prefix}美股主锚：**{snap.get('top_us')}**（{snap.get('top_us_name') or '—'}，"
        f"{snap.get('top_relation') or '—'}，w/c={snap.get('top_weight')}/{snap.get('top_confidence')}）",
        f"{prefix}相对强弱 RS5/RS20：{pct(snap.get('rs_5d'))} / {pct(snap.get('rs_20d'))}"
        f"（A {pct(snap.get('a_ret_5d'))}/{pct(snap.get('a_ret_20d'))} − US {pct(snap.get('us_ret_5d'))}/{pct(snap.get('us_ret_20d'))}）",
        f"{prefix}走势相关 corr20/corr60：{corr(snap.get('corr_20d'))} / {corr(snap.get('corr_60d'))}"
        f"（重叠 {snap.get('n_overlap') or 0} 日；β={corr(snap.get('beta_us'))}）",
        f"{prefix}主题：{themes}",
    ]
    briefs = snap.get("comps_brief") or []
    if len(briefs) > 1:
        extras = []
        for b in briefs[1:]:
            extras.append(f"{b.get('us_ticker')}(c20={corr(b.get('corr_20d'))})")
        lines.append(f"{prefix}其他可比：{' · '.join(extras)}")
    lines.append(f"{prefix}口径：audit-only，不改 score_v3")
    return lines


def format_peer_markdown_block(snap: dict[str, Any]) -> str:
    return "\n".join(format_peer_lines(snap, prefix="- "))
