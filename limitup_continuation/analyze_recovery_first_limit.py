"""
回暖先板研究（板后雷达外挂，audit-only）。

定义：过去一年全 A 中，排除并购/重组式连板后，在大盘回暖日反复率先涨停的股票。
本地用 all_a/byday 识别涨停与回暖日；可选补拉 Tushare limit_list_d（封板时间）与 moneyflow。

用法:
  python -m limitup_continuation.analyze_recovery_first_limit
  python -m limitup_continuation.analyze_recovery_first_limit --fetch-events
  python -m limitup_continuation.analyze_recovery_first_limit --fetch-mf
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import OUT, STOCK_BASIC_CSV
from .smart_money import apply_smart_money_tags

ROOT = Path(__file__).resolve().parents[1]
BYDAY = ROOT / "data" / "all_a" / "byday"
INDEX_CSV = ROOT / "data" / "index_000300_daily_full.csv"
MF_DIR = ROOT / "data" / "raw_mf"
EVENTS_1Y = OUT / "limit_events_1y.csv"
SUMMARY_JSON = OUT / "recovery_first_limit_summary.json"
STOCKS_CSV = OUT / "recovery_first_limit_stocks.csv"
EVENTS_OUT = OUT / "recovery_first_limit_events.csv"
REPORT_MD = OUT / "recovery_first_limit_report.md"

ASOF = "20260814"
LOOKBACK_START = "20250501"
WINDOW_START = "20250815"


def _token() -> str:
    try:
        from tushare_secrets import get_tushare_token

        return get_tushare_token()
    except Exception:
        p = ROOT / "tushare_token.txt"
        import os

        return os.environ.get("TUSHARE_TOKEN") or (p.read_text().strip() if p.exists() else "")


def _limit_thr(code: str) -> float:
    p = str(code).split(".")[0]
    if p.startswith(("688", "689", "300", "301")):
        return 0.195
    return 0.095


def _is_st(name: str) -> bool:
    return "ST" in str(name or "").upper()


def load_basic() -> pd.DataFrame:
    if STOCK_BASIC_CSV.exists():
        b = pd.read_csv(STOCK_BASIC_CSV, dtype={"ts_code": str, "name": str})
        keep = [c for c in ("ts_code", "name", "industry", "market", "list_date") if c in b.columns]
        return b[keep]
    return pd.DataFrame(columns=["ts_code", "name", "industry", "market", "list_date"])


def load_byday_window() -> pd.DataFrame:
    files = sorted(BYDAY.glob("*.parquet"))
    files = [f for f in files if LOOKBACK_START <= f.stem <= ASOF]
    if not files:
        raise FileNotFoundError(f"no byday parquet in {LOOKBACK_START}-{ASOF}")
    cols = [
        "ts_code",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "pre_close",
        "pct_chg",
        "vol",
        "amount",
        "turnover_rate",
        "circ_mv",
        "total_mv",
    ]
    parts = []
    for i, f in enumerate(files):
        parts.append(pd.read_parquet(f, columns=cols))
        if (i + 1) % 80 == 0:
            print(f"  byday {f.stem} {i + 1}/{len(files)}", flush=True)
    out = pd.concat(parts, ignore_index=True)
    out["ts_code"] = out["ts_code"].astype(str)
    out["trade_date"] = pd.to_datetime(out["trade_date"].astype(str), format="%Y%m%d")
    print(f"byday rows={len(out)} dates={out.trade_date.nunique()} codes={out.ts_code.nunique()}", flush=True)
    return out


def load_csi300() -> pd.DataFrame:
    ix = pd.read_csv(INDEX_CSV)
    ix["trade_date"] = pd.to_datetime(ix["trade_date"].astype(str).str.replace("-", "").str[:8], format="%Y%m%d")
    ix = ix.sort_values("trade_date")
    ix["close"] = pd.to_numeric(ix["close"], errors="coerce")
    ix["ret"] = ix["close"].pct_change()
    return ix[["trade_date", "close", "ret"]].dropna(subset=["close"])


def tag_recovery_days(ix: pd.DataFrame, cal: list[pd.Timestamp]) -> pd.DataFrame:
    d = ix[ix["trade_date"].isin(cal)].copy().sort_values("trade_date")
    d["ret_1"] = d["ret"].shift(1)
    d["ret_2"] = d["ret"].shift(2)
    d["ret_5"] = d["close"].pct_change(5)
    d["ret_5_lag"] = d["ret_5"].shift(1)
    d["bounce"] = (d["ret_1"] < -0.003) & (d["ret"] > 0.002)
    d["after_2down"] = (d["ret_1"] < 0) & (d["ret_2"] < 0) & (d["ret"] > 0.002)
    d["after_5dd"] = (d["ret_5_lag"] < -0.02) & (d["ret"] > 0.003)
    d["is_recovery"] = d["bounce"] | d["after_2down"] | d["after_5dd"]
    d["recovery_kind"] = np.where(
        d["after_2down"] | d["after_5dd"],
        "strong",
        np.where(d["bounce"], "bounce", ""),
    )
    return d


def detect_limits(px: pd.DataFrame, basic: pd.DataFrame) -> pd.DataFrame:
    left = px.copy()
    left["ts_code"] = left["ts_code"].astype(str)
    right = basic.copy()
    if not right.empty:
        right["ts_code"] = right["ts_code"].astype(str)
    df = left.merge(right, on="ts_code", how="left")
    df["name"] = df["name"].fillna("").astype(str)
    prefix = df["ts_code"].str.split(".").str[0]
    drop = (
        df["ts_code"].str.endswith(".BJ")
        | prefix.str[:1].isin(["8", "4"])
        | df["name"].str.contains("ST", case=False, na=False)
    )
    df = df.loc[~drop].copy()
    if "list_date" in df.columns:
        ld = pd.to_datetime(df["list_date"].astype(str), format="%Y%m%d", errors="coerce")
        age_ok = ld.isna() | ((df["trade_date"] - ld).dt.days >= 60)
        df = df.loc[age_ok].copy()
    df = df.reset_index(drop=True)
    print(f"  detect_limits after filter n={len(df)}", flush=True)
    prefix = df["ts_code"].astype(str).str.split(".").str[0]
    wide = prefix.str[:3].isin(["688", "689", "300", "301"]).to_numpy()
    thr = np.where(wide, 0.195, 0.095)
    pre = pd.to_numeric(df["pre_close"], errors="coerce").to_numpy()
    close = pd.to_numeric(df["close"], errors="coerce").to_numpy()
    high = pd.to_numeric(df["high"], errors="coerce").to_numpy()
    opn = pd.to_numeric(df["open"], errors="coerce").to_numpy()
    low = pd.to_numeric(df["low"], errors="coerce").to_numpy()
    pct = pd.to_numeric(df["pct_chg"], errors="coerce").to_numpy() / 100.0
    lim_px = pre * (1.0 + thr)
    sealed = (close >= lim_px * 0.997) | (pct >= thr * 0.99)
    touched = high >= lim_px * 0.997
    keep = np.isfinite(lim_px) & sealed & touched
    print(f"  detect_limits sealed={int(np.nansum(sealed))} keep={int(keep.sum())}", flush=True)
    df = df.loc[keep].copy()
    thr_k = thr[keep]
    lim_k = lim_px[keep]
    df["limit_thr"] = thr_k
    df["is_yizi"] = (opn[keep] >= lim_k * 0.997) & (low[keep] >= lim_k * 0.995)
    df["open_near_limit"] = opn[keep] >= lim_k * 0.99
    return df


def mark_streaks(events: pd.DataFrame, cal: list[pd.Timestamp]) -> pd.DataFrame:
    cal_i = {pd.Timestamp(d): i for i, d in enumerate(cal)}
    ev = events.sort_values(["ts_code", "trade_date"]).copy()
    ev["_di"] = ev["trade_date"].map(cal_i)
    ev = ev.dropna(subset=["_di"])
    ev["_di"] = ev["_di"].astype(int)
    if ev.empty:
        ev["is_chain"] = pd.Series(dtype=bool)
        ev["is_isolated"] = pd.Series(dtype=bool)
        ev["run_len"] = pd.Series(dtype=float)
        ev["streak"] = pd.Series(dtype=float)
        ev["run_id"] = pd.Series(dtype=float)
        return ev
    parts = []
    for _, g in ev.groupby("ts_code", sort=False):
        g = g.sort_values("_di").copy()
        gap = g["_di"].diff()
        g["new_run"] = gap.isna() | (gap > 1)
        g["run_id"] = g["new_run"].cumsum()
        g["streak"] = g.groupby("run_id").cumcount() + 1
        g["run_len"] = g.groupby("run_id")["streak"].transform("max")
        parts.append(g)
    out = pd.concat(parts, ignore_index=True)
    out["is_chain"] = out["run_len"] >= 3
    out["is_isolated"] = out["run_len"] <= 2
    return out.drop(columns=["_di", "new_run"], errors="ignore")


def add_px_features(px: pd.DataFrame) -> pd.DataFrame:
    df = px.sort_values(["ts_code", "trade_date"]).copy()
    g = df.groupby("ts_code", sort=False)
    c = pd.to_numeric(df["close"], errors="coerce")
    v = pd.to_numeric(df["vol"], errors="coerce")
    h = pd.to_numeric(df["high"], errors="coerce")
    lo = pd.to_numeric(df["low"], errors="coerce")
    df["ret_1d"] = g["close"].pct_change(1)
    df["ret_5d"] = g["close"].pct_change(5)
    df["ret_20d"] = g["close"].pct_change(20)
    df["ma5"] = g["close"].transform(lambda s: s.rolling(5, min_periods=3).mean())
    df["ma20"] = g["close"].transform(lambda s: s.rolling(20, min_periods=10).mean())
    df["ma60"] = g["close"].transform(lambda s: s.rolling(60, min_periods=20).mean())
    df["bias_ma5"] = c / df["ma5"] - 1
    df["bias_ma20"] = c / df["ma20"] - 1
    df["bias_ma60"] = c / df["ma60"] - 1
    df["ma_bull"] = ((df["ma5"] > df["ma20"]) & (df["ma20"] > df["ma60"])).astype(float)
    df["vol_ma20"] = g["vol"].transform(lambda s: s.rolling(20, min_periods=10).mean())
    df["vol_ma5"] = g["vol"].transform(lambda s: s.rolling(5, min_periods=3).mean())
    df["vol_spike"] = v / (df["vol_ma20"] + 1e-8)
    df["vol_ratio_5_20"] = df["vol_ma5"] / (df["vol_ma20"] + 1e-8)
    hl = (h - lo).replace(0, np.nan)
    df["bar_loc"] = (c - lo) / (hl + 1e-8)
    df["above_ma20"] = (c > df["ma20"]).astype(float)
    df["above_ma60"] = (c > df["ma60"]).astype(float)
    return df


def load_mf_for(codes: list[str]) -> tuple[pd.DataFrame, list[str]]:
    parts = []
    missing = []
    for c in codes:
        p = MF_DIR / f"{c}_mf.parquet"
        if p.exists():
            parts.append(pd.read_parquet(p))
        else:
            missing.append(c)
    if not parts:
        return pd.DataFrame(columns=["ts_code", "trade_date", "net_mf_amount"]), missing
    mf = pd.concat(parts, ignore_index=True)
    mf["ts_code"] = mf["ts_code"].astype(str)
    mf["trade_date"] = pd.to_datetime(mf["trade_date"])
    return mf, missing


def fetch_events_1y(start: str, end: str, sleep: float = 0.38) -> pd.DataFrame:
    tok = _token()
    if not tok:
        raise RuntimeError("无 TUSHARE_TOKEN")
    import tushare as ts

    pro = ts.pro_api(tok)
    cal = pro.trade_cal(exchange="SSE", start_date=start, end_date=end, is_open="1")
    dates = cal["cal_date"].astype(str).tolist()
    have: set[str] = set()
    cached = pd.DataFrame()
    if EVENTS_1Y.exists():
        cached = pd.read_csv(EVENTS_1Y, dtype={"ts_code": str, "trade_date": str})
        have = set(cached["trade_date"].astype(str).str.replace("-", "").str[:8])
        print(f"events_1y cache dates={len(have)} rows={len(cached)}", flush=True)
    parts = []
    for i, d in enumerate(dates):
        if d in have:
            continue
        try:
            df = pro.limit_list_d(trade_date=d, limit_type="U")
        except Exception:
            try:
                df = pro.limit_list_d(trade_date=d)
                if df is not None and not df.empty and "limit" in df.columns:
                    df = df[df["limit"].astype(str).str.upper() == "U"]
            except Exception as e:
                print(f"  fail {d}: {e}", flush=True)
                time.sleep(0.6)
                continue
        if df is None or df.empty:
            time.sleep(sleep)
            continue
        df = df.copy()
        df["trade_date"] = d
        parts.append(df)
        if (i + 1) % 15 == 0 or i == len(dates) - 1:
            print(f"  events {d} +{len(df)} ({i + 1}/{len(dates)})", flush=True)
        time.sleep(sleep)
    if parts:
        fresh = pd.concat(parts, ignore_index=True)
        fresh["ts_code"] = fresh["ts_code"].astype(str)
        fresh["trade_date"] = fresh["trade_date"].astype(str).str.replace("-", "").str[:8]
        cached = pd.concat([cached, fresh], ignore_index=True) if not cached.empty else fresh
        cached = cached.drop_duplicates(["trade_date", "ts_code"], keep="last")
        cached.to_csv(EVENTS_1Y, index=False)
        print(f"wrote {EVENTS_1Y.name} n={len(cached)}", flush=True)
    return cached


def fetch_mf_codes(codes: list[str], start: str, end: str, sleep: float = 0.35) -> int:
    tok = _token()
    if not tok:
        return 0
    import tushare as ts

    pro = ts.pro_api(tok)
    MF_DIR.mkdir(parents=True, exist_ok=True)
    ok = 0
    for i, code in enumerate(codes):
        p = MF_DIR / f"{code}_mf.parquet"
        if p.exists():
            continue
        try:
            mf = pro.moneyflow(
                ts_code=code,
                start_date=start,
                end_date=end,
                fields="ts_code,trade_date,net_mf_amount,buy_lg_amount,sell_lg_amount",
            )
        except Exception as e:
            print(f"  mf fail {code}: {e}", flush=True)
            time.sleep(0.8)
            continue
        if mf is None or mf.empty:
            time.sleep(sleep)
            continue
        mf["trade_date"] = pd.to_datetime(mf["trade_date"])
        mf.to_parquet(p, index=False)
        ok += 1
        if (i + 1) % 10 == 0:
            print(f"  mf {i + 1}/{len(codes)} ok={ok}", flush=True)
        time.sleep(sleep)
    return ok


def _hhmmss_to_min(x) -> float:
    if pd.isna(x):
        return np.nan
    s = str(int(float(x))).zfill(6)
    h, m, sec = int(s[:2]), int(s[2:4]), int(s[4:6])
    return (h - 9) * 60 + (m - 30) + sec / 60.0


def _pct(s, q: float = 0.5) -> float:
    s = pd.to_numeric(s, errors="coerce").dropna()
    return float(s.quantile(q)) if len(s) else float("nan")


def _share(mask) -> float:
    m = pd.Series(mask).dropna()
    return float(m.mean()) if len(m) else float("nan")


def analyze(fetch_events: bool, fetch_mf: bool) -> dict[str, Any]:
    OUT.mkdir(parents=True, exist_ok=True)
    basic = load_basic()
    print("loading byday...", flush=True)
    px = load_byday_window()
    cal_all = sorted(px["trade_date"].unique())
    win_cal = [d for d in cal_all if pd.Timestamp(WINDOW_START) <= pd.Timestamp(d) <= pd.Timestamp(ASOF)]
    print(f"window trading days={len(win_cal)} {win_cal[0].date()}→{win_cal[-1].date()}", flush=True)

    ix = load_csi300()
    rec = tag_recovery_days(ix, win_cal)
    rec_set = set(pd.to_datetime(rec.loc[rec["is_recovery"], "trade_date"]))
    strong_set = set(pd.to_datetime(rec.loc[rec["recovery_kind"] == "strong", "trade_date"]))
    print(f"recovery days={len(rec_set)} strong={len(strong_set)}", flush=True)

    print("detect limits...", flush=True)
    ev = detect_limits(px, basic)
    ev = ev[ev["trade_date"].isin(win_cal)]
    ev = mark_streaks(ev, win_cal)
    ev["on_recovery"] = ev["trade_date"].isin(rec_set)
    ev["on_strong"] = ev["trade_date"].isin(strong_set)
    print(f"limit events={len(ev)} isolated={int(ev.is_isolated.sum())} chain={int(ev.is_chain.sum())}", flush=True)

    rows = []
    for code, g in ev.groupby("ts_code"):
        n = len(g)
        n_iso = int(g["is_isolated"].sum())
        n_chain = int(g["is_chain"].sum())
        n_rec = int((g["is_isolated"] & g["on_recovery"]).sum())
        n_strong = int((g["is_isolated"] & g["on_strong"]).sum())
        n_yizi = int(g["is_yizi"].sum())
        max_run = int(g["run_len"].max())
        merger_like = (max_run >= 5) and (n_iso / max(n, 1) < 0.45)
        if merger_like or n_iso < 6:
            continue
        rows.append(
            {
                "ts_code": code,
                "name": str(g["name"].iloc[0] or ""),
                "industry": str(g["industry"].iloc[0] or ""),
                "market": str(g["market"].iloc[0] or "") if "market" in g.columns else "",
                "n_limit": n,
                "n_isolated": n_iso,
                "n_chain": n_chain,
                "n_rec_iso": n_rec,
                "n_strong_iso": n_strong,
                "n_yizi": n_yizi,
                "max_run": max_run,
                "iso_share": round(n_iso / max(n, 1), 3),
                "rec_hit": round(n_rec / max(len(rec_set), 1), 4),
                "yizi_share": round(n_yizi / max(n, 1), 3),
                "circ_mv_med": float(pd.to_numeric(g["circ_mv"], errors="coerce").median()),
            }
        )
    stock = pd.DataFrame(rows)
    if stock.empty:
        raise RuntimeError("无满足条件的回暖先板候选")
    stock["score"] = (
        stock["n_rec_iso"] * 3.0
        + stock["n_strong_iso"] * 2.0
        + stock["n_isolated"] * 0.35
        - stock["max_run"].clip(upper=6) * 0.4
        - stock["yizi_share"] * 2.0
    )
    stock = stock.sort_values(["score", "n_rec_iso", "n_isolated"], ascending=False).reset_index(drop=True)
    top = stock.head(40).copy()
    print(f"candidates={len(stock)} top40 {top.score.iloc[0]:.1f}→{top.score.iloc[-1]:.1f}", flush=True)

    if fetch_events:
        print("fetch limit_list_d 1y...", flush=True)
        fetch_events_1y(WINDOW_START, ASOF)

    ev_ext = pd.DataFrame()
    if EVENTS_1Y.exists():
        ev_ext = pd.read_csv(EVENTS_1Y, dtype={"ts_code": str, "trade_date": str})
        ev_ext["trade_date"] = pd.to_datetime(
            ev_ext["trade_date"].astype(str).str.replace("-", "").str[:8], format="%Y%m%d"
        )
        print(f"events_1y rows={len(ev_ext)} dates={ev_ext.trade_date.nunique()}", flush=True)

    top_codes = top["ts_code"].tolist()
    if fetch_mf:
        print("fetch moneyflow for top...", flush=True)
        print(f"mf fetched {fetch_mf_codes(top_codes, '20250501', ASOF)}", flush=True)

    print("features...", flush=True)
    feat = add_px_features(px)
    feat_g = {c: g.sort_values("trade_date") for c, g in feat.groupby("ts_code", sort=False)}

    iso_rec = ev[(ev["is_isolated"]) & (ev["on_recovery"])].copy()
    iso_all = ev[ev["is_isolated"]].copy()
    top_rec = iso_rec[iso_rec["ts_code"].isin(top_codes)].copy()

    def attach_t1(events: pd.DataFrame) -> pd.DataFrame:
        recs = []
        for r in events.itertuples(index=False):
            code = str(r.ts_code)
            d = pd.Timestamp(r.trade_date)
            g = feat_g.get(code)
            if g is None:
                continue
            hist = g[g["trade_date"] <= d]
            if hist.empty:
                continue
            f = hist.iloc[-1]
            t1 = hist.iloc[-2] if len(hist) >= 2 else None
            recs.append(
                {
                    "ts_code": code,
                    "trade_date": d,
                    "name": getattr(r, "name", ""),
                    "industry": getattr(r, "industry", ""),
                    "is_yizi": int(getattr(r, "is_yizi", 0)),
                    "open_near_limit": int(getattr(r, "open_near_limit", 0)),
                    "on_recovery": int(getattr(r, "on_recovery", 0)),
                    "on_strong": int(getattr(r, "on_strong", 0)),
                    "run_len": int(getattr(r, "run_len", 1)),
                    "turnover_rate": float(getattr(r, "turnover_rate", np.nan) or np.nan),
                    "amount": float(getattr(r, "amount", np.nan) or np.nan),
                    "circ_mv": float(getattr(r, "circ_mv", np.nan) or np.nan),
                    "T_bias20": float(f.get("bias_ma20") or np.nan),
                    "T_bias5": float(f.get("bias_ma5") or np.nan),
                    "T_vol_spike": float(f.get("vol_spike") or np.nan),
                    "T_vol_r": float(f.get("vol_ratio_5_20") or np.nan),
                    "T_ma_bull": float(f.get("ma_bull") or np.nan),
                    "T_above20": float(f.get("above_ma20") or np.nan),
                    "T_above60": float(f.get("above_ma60") or np.nan),
                    "T_ret5": float(f.get("ret_5d") or np.nan),
                    "T_ret20": float(f.get("ret_20d") or np.nan),
                    "T1_ret": float(t1["ret_1d"]) if t1 is not None else np.nan,
                    "T1_bias20": float(t1["bias_ma20"]) if t1 is not None else np.nan,
                    "T1_bias5": float(t1["bias_ma5"]) if t1 is not None else np.nan,
                    "T1_vol_spike": float(t1["vol_spike"]) if t1 is not None else np.nan,
                    "T1_vol_r": float(t1["vol_ratio_5_20"]) if t1 is not None else np.nan,
                    "T1_close_loc": float(t1["bar_loc"]) if t1 is not None else np.nan,
                    "T1_above20": float(t1["above_ma20"]) if t1 is not None else np.nan,
                    "T1_turn": float(t1["turnover_rate"]) if t1 is not None else np.nan,
                    "T1_ret5": float(t1["ret_5d"]) if t1 is not None else np.nan,
                }
            )
        return pd.DataFrame(recs)

    print("attach T/T-1...", flush=True)
    top_panel = attach_t1(top_rec)
    base_n = min(4000, len(iso_all))
    base_panel = attach_t1(iso_all.sample(n=base_n, random_state=7) if len(iso_all) > base_n else iso_all)

    mf, missing = load_mf_for(top_codes)
    print(f"mf loaded codes={mf.ts_code.nunique() if len(mf) else 0} missing={len(missing)}", flush=True)
    if len(mf):
        mf = mf.sort_values(["ts_code", "trade_date"])
        mf["mf_5d"] = mf.groupby("ts_code")["net_mf_amount"].transform(lambda s: s.rolling(5, min_periods=3).sum())
        top_panel = top_panel.merge(
            mf[["ts_code", "trade_date", "net_mf_amount", "mf_5d"]],
            on=["ts_code", "trade_date"],
            how="left",
        )
        mf_g = {c: g.sort_values("trade_date") for c, g in mf.groupby("ts_code")}
        t1_mf, t1_mf5 = [], []
        for r in top_panel.itertuples(index=False):
            g = mf_g.get(r.ts_code)
            if g is None:
                t1_mf.append(np.nan)
                t1_mf5.append(np.nan)
                continue
            prev = g[g["trade_date"] < pd.Timestamp(r.trade_date)]
            if prev.empty:
                t1_mf.append(np.nan)
                t1_mf5.append(np.nan)
            else:
                last = prev.iloc[-1]
                t1_mf.append(float(last["net_mf_amount"]))
                t1_mf5.append(float(last["mf_5d"]) if pd.notna(last["mf_5d"]) else np.nan)
        top_panel["T1_mf"] = t1_mf
        top_panel["T1_mf5"] = t1_mf5

    if not ev_ext.empty:
        m = ev_ext[
            [c for c in ("ts_code", "trade_date", "first_time", "last_time", "open_times", "fd_amount", "limit_times") if c in ev_ext.columns]
        ].copy()
        if "first_time" in m.columns:
            m["first_seal_min"] = m["first_time"].map(_hhmmss_to_min)
            ev_ext["first_seal_min"] = ev_ext["first_time"].map(_hhmmss_to_min)
        top_panel = top_panel.merge(m, on=["ts_code", "trade_date"], how="left")
        if "first_seal_min" in ev_ext.columns:
            day_q = ev_ext.groupby("trade_date")["first_seal_min"].quantile(0.20)
            top_panel["day_q20"] = top_panel["trade_date"].map(day_q)
            top_panel["is_first_wave"] = top_panel["first_seal_min"] <= top_panel["day_q20"]
            early = (
                top_panel.dropna(subset=["first_seal_min"])
                .groupby("ts_code")
                .agg(
                    early_med=("first_seal_min", "median"),
                    early_share30=("first_seal_min", lambda s: float((s <= 30).mean())),
                    first_wave_share=("is_first_wave", "mean"),
                    open_times_med=("open_times", "median") if "open_times" in top_panel.columns else "first_seal_min",
                )
            )
            top = top.merge(early, on="ts_code", how="left")

    if "first_seal_min" in top_panel.columns:
        tag_in = top_panel.rename(
            columns={"T_bias20": "bias_ma20", "T_vol_spike": "vol_spike", "turnover_rate": "turnover_ratio"}
        )
        tag_in["open_times"] = tag_in["open_times"] if "open_times" in tag_in.columns else 0
        tag_in["limit_times"] = tag_in["limit_times"] if "limit_times" in tag_in.columns else 1
        tag_in["seal_ratio"] = np.nan
        if "fd_amount" in tag_in.columns:
            tag_in["seal_ratio"] = pd.to_numeric(tag_in["fd_amount"], errors="coerce") / (
                pd.to_numeric(tag_in["amount"], errors="coerce") + 1e-8
            )
        tag_in["close_loc"] = 1.0
        tag_in["break_platform"] = 0
        tag_in["early_seal"] = (pd.to_numeric(tag_in["first_seal_min"], errors="coerce") <= 30).astype(float)
        tag_in["is_tech"] = 0
        tag_in["ind_limit_n"] = np.nan
        tag_in["mkt_board_height"] = np.nan
        tag_in["above_ma20"] = tag_in.get("T_above20", 1)
        try:
            tagged = apply_smart_money_tags(tag_in)
            top_panel["smart_money_tags"] = tagged["smart_money_tags"]
        except Exception as e:
            print(f"tag skip: {e}", flush=True)

    def pack_dist(panel: pd.DataFrame, prefix: str) -> dict[str, Any]:
        out = {
            f"{prefix}_n": int(len(panel)),
            f"{prefix}_T1_ret_med": _pct(panel.get("T1_ret")),
            f"{prefix}_T1_bias20_med": _pct(panel.get("T1_bias20")),
            f"{prefix}_T1_vol_spike_med": _pct(panel.get("T1_vol_spike")),
            f"{prefix}_T1_close_loc_med": _pct(panel.get("T1_close_loc")),
            f"{prefix}_T1_above20": _share(pd.to_numeric(panel.get("T1_above20"), errors="coerce") >= 1),
            f"{prefix}_T1_turn_med": _pct(panel.get("T1_turn")),
            f"{prefix}_T_bias20_med": _pct(panel.get("T_bias20")),
            f"{prefix}_T_vol_spike_med": _pct(panel.get("T_vol_spike")),
            f"{prefix}_T_ma_bull": _share(pd.to_numeric(panel.get("T_ma_bull"), errors="coerce") >= 1),
            f"{prefix}_T_above20": _share(pd.to_numeric(panel.get("T_above20"), errors="coerce") >= 1),
            f"{prefix}_T_above60": _share(pd.to_numeric(panel.get("T_above60"), errors="coerce") >= 1),
            f"{prefix}_T_ret5_med": _pct(panel.get("T_ret5")),
            f"{prefix}_T_turn_med": _pct(panel.get("turnover_rate")),
            f"{prefix}_yizi": _share(pd.to_numeric(panel.get("is_yizi"), errors="coerce") >= 1),
            f"{prefix}_open_near": _share(pd.to_numeric(panel.get("open_near_limit"), errors="coerce") >= 1),
        }
        if "T1_mf" in panel.columns:
            t1mf = pd.to_numeric(panel["T1_mf"], errors="coerce")
            out[f"{prefix}_T1_mf_n"] = int(t1mf.notna().sum())
            out[f"{prefix}_T1_mf_pos"] = _share(t1mf.dropna() > 0)
            out[f"{prefix}_T1_mf_med"] = _pct(t1mf)
            out[f"{prefix}_T1_mf5_med"] = _pct(panel.get("T1_mf5"))
        if "net_mf_amount" in panel.columns:
            tmf = pd.to_numeric(panel["net_mf_amount"], errors="coerce")
            out[f"{prefix}_T_mf_n"] = int(tmf.notna().sum())
            out[f"{prefix}_T_mf_pos"] = _share(tmf.dropna() > 0)
            out[f"{prefix}_T_mf_med"] = _pct(tmf)
        if "first_seal_min" in panel.columns:
            out[f"{prefix}_first_min_med"] = _pct(panel["first_seal_min"])
            out[f"{prefix}_early30"] = _share(pd.to_numeric(panel["first_seal_min"], errors="coerce") <= 30)
        if "is_first_wave" in panel.columns:
            out[f"{prefix}_first_wave"] = _share(pd.to_numeric(panel["is_first_wave"], errors="coerce") >= 1)
        return out

    common = pack_dist(top_panel, "top")
    base = pack_dist(base_panel, "base")

    ind = top.groupby("industry").size().sort_values(ascending=False).head(12)
    mv = pd.to_numeric(top["circ_mv_med"], errors="coerce") / 1e4
    mv_bins = pd.cut(mv, bins=[0, 50, 100, 200, 500, 1e9], labels=["<50亿", "50-100", "100-200", "200-500", ">500亿"])
    mv_dist = mv_bins.value_counts().sort_index()

    rec_ts = top_rec.groupby("trade_date").size().reindex(sorted(rec_set), fill_value=0).reset_index()
    rec_ts.columns = ["trade_date", "n_top_limit"]
    rec_ix = rec.set_index("trade_date")
    rec_ts["csi_ret"] = rec_ts["trade_date"].map(rec_ix["ret"]) * 100

    tag_counts: dict[str, int] = {}
    if "smart_money_tags" in top_panel.columns:
        for s in top_panel["smart_money_tags"].dropna():
            for t in str(s).split("|"):
                if t:
                    tag_counts[t] = tag_counts.get(t, 0) + 1

    play = {
        "缩量回踩后放量板": float(
            ((top_panel["T1_vol_spike"] < 0.9) & (top_panel["T_vol_spike"] > 1.6) & (top_panel["T1_bias20"].between(-0.08, 0.08))).mean()
        )
        if len(top_panel)
        else None,
        "均线多头上的回暖板": float(((top_panel["T_ma_bull"] >= 1) & (top_panel["T1_bias20"] > -0.05)).mean())
        if len(top_panel)
        else None,
        "低位超跌反抽板": float((top_panel["T1_bias20"] <= -0.08).mean()) if len(top_panel) else None,
        "高位接力板": float((top_panel["T1_bias20"] >= 0.12).mean()) if len(top_panel) else None,
        "开盘近板/秒板": float(top_panel["open_near_limit"].mean()) if len(top_panel) else None,
        "T-1收阴后次日板": float((top_panel["T1_ret"] < 0).mean()) if len(top_panel) else None,
        "T-1主力净流入": float((top_panel["T1_mf"] > 0).mean())
        if "T1_mf" in top_panel.columns and top_panel["T1_mf"].notna().any()
        else None,
        "T日主力净流入": float((top_panel["net_mf_amount"] > 0).mean())
        if "net_mf_amount" in top_panel.columns and top_panel["net_mf_amount"].notna().any()
        else None,
    }

    summary = {
        "asof": ASOF,
        "window": [str(win_cal[0].date()), str(win_cal[-1].date())],
        "n_tdays": len(win_cal),
        "n_recovery": int(len(rec_set)),
        "n_strong": int(len(strong_set)),
        "n_limit_events": int(len(ev)),
        "n_isolated": int(ev["is_isolated"].sum()),
        "n_chain_dropped_events": int(ev["is_chain"].sum()),
        "n_candidates": int(len(stock)),
        "n_top": int(len(top)),
        "n_top_rec_events": int(len(top_panel)),
        "events_1y_ready": bool(not ev_ext.empty),
        "mf_codes": int(mf.ts_code.nunique()) if len(mf) else 0,
        "mf_missing": missing,
        "common": {**common, **base},
        "playbook": play,
        "tag_counts": tag_counts,
        "industry_top": [{"label": str(k), "value": int(v)} for k, v in ind.items()],
        "mv_dist": [{"label": str(k), "value": int(v)} for k, v in mv_dist.items()],
        "recovery_ts": [
            {
                "date": str(pd.Timestamp(r.trade_date).date()),
                "n": int(r.n_top_limit),
                "csi": round(float(r.csi_ret), 2) if pd.notna(r.csi_ret) else None,
            }
            for r in rec_ts.itertuples(index=False)
        ],
        "top_stocks": top.head(25).replace({np.nan: None}).to_dict(orient="records"),
        "updated": datetime.now().isoformat(timespec="seconds"),
    }

    def _jsonable(x):
        if isinstance(x, dict):
            return {k: _jsonable(v) for k, v in x.items()}
        if isinstance(x, list):
            return [_jsonable(v) for v in x]
        if isinstance(x, (np.floating, float)):
            return None if (pd.isna(x) or np.isinf(x)) else float(x)
        if isinstance(x, (np.integer,)):
            return int(x)
        if isinstance(x, (pd.Timestamp, datetime)):
            return str(x)
        return x

    SUMMARY_JSON.write_text(json.dumps(_jsonable(summary), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    top.to_csv(STOCKS_CSV, index=False)
    top_panel.to_csv(EVENTS_OUT, index=False)

    lines = [
        "# 回暖先板（过去一年 · 板后雷达研究）",
        "",
        f"- 窗口 {summary['window'][0]} → {summary['window'][1]}，交易日 {summary['n_tdays']}",
        f"- 回暖日 {summary['n_recovery']}（其中强化 {summary['n_strong']}）",
        f"- 涨停事件 {summary['n_limit_events']}，孤立/短板 {summary['n_isolated']}，连板(≥3)事件 {summary['n_chain_dropped_events']}",
        f"- 候选 {summary['n_candidates']}，Top 画像事件 {summary['n_top_rec_events']}",
        "",
        "## Top 回暖先板",
        "",
        "| 代码 | 名称 | 行业 | 孤立板 | 回暖孤立 | 强化回暖 | 最长连板 |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for r in top.head(20).itertuples(index=False):
        lines.append(
            f"| {r.ts_code} | {r.name} | {r.industry} | {r.n_isolated} | {r.n_rec_iso} | {r.n_strong_iso} | {r.max_run} |"
        )
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {SUMMARY_JSON.name} {STOCKS_CSV.name} {EVENTS_OUT.name}", flush=True)
    return summary


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch-events", action="store_true")
    ap.add_argument("--fetch-mf", action="store_true")
    args = ap.parse_args(argv)
    analyze(fetch_events=args.fetch_events, fetch_mf=args.fetch_mf)


if __name__ == "__main__":
    main()
