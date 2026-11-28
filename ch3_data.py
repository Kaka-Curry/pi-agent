# -*- coding: utf-8 -*-
"""CH-3 截面标注（audit-only）：壳、E/P、异常换手。不写回 score_v3。

Liu–Stambaugh–Yuan (JFE 2019)：
  SHELL = 当日流通市值最小 30%
  E/P   = 1/PE（PE≤0 不进价值排序）
  异常换手 ≈ 近月换手 / 近年代均换手（无历史则用当日换手截面分位）
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
import logging

ROOT = Path(__file__).resolve().parent
ALLA_PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
CACHE_CSV = ROOT / "output" / "ch3_daily_panel.csv"
VALUATION_SNAP = ROOT / "output" / "valuation_daily.csv"
API_SLEEP_SEC = 0.35
SHELL_Q = 0.30
TURN_LOOKBACK_M = 20
TURN_LOOKBACK_Y = 240

try:
    from universe import CANDIDATE_TS_CODES
except Exception as exc:  # pragma: no cover
    logging.warning("[SILENT-FAIL] universe.CANDIDATE_TS_CODES 导入失败，候选池为空: %s", exc)
    CANDIDATE_TS_CODES = []


def _yyyymmdd(s) -> str:
    if s is None:
        return ""
    if isinstance(s, pd.Timestamp):
        return s.strftime("%Y%m%d")
    raw = str(s).replace("-", "").replace("/", "")[:8]
    return raw


def _cs_rank(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").rank(method="average", pct=True)


def _init_pro():
    token = os.environ.get("TUSHARE_TOKEN")
    token_path = ROOT / "tushare_token.txt"
    if not token and token_path.exists():
        token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        return None
    import tushare as ts

    ts.set_token(token)
    return ts.pro_api()


def compute_ch3_flags(day: pd.DataFrame, *, pe_col: str | None = None) -> pd.DataFrame:
    """给单日截面打 SHELL / E/P / 换手旗。需要 circ_mv，以及 pe 或 pe_ttm。"""
    out = day.copy()
    if pe_col is None:
        pe_col = "pe_ttm" if "pe_ttm" in out.columns else "pe"
    circ = pd.to_numeric(out.get("circ_mv"), errors="coerce")
    pe = pd.to_numeric(out.get(pe_col), errors="coerce") if pe_col in out.columns else pd.Series(np.nan, index=out.index)
    valid_mv = circ.notna() & (circ > 0)
    if int(valid_mv.sum()) >= 10:
        cut = float(circ[valid_mv].quantile(SHELL_Q))
        out["ch3_shell"] = valid_mv & (circ <= cut)
        out["ch3_circ_cut"] = cut
    else:
        out["ch3_shell"] = False
        out["ch3_circ_cut"] = np.nan
    ep = np.where((pe > 0) & pe.notna(), 1.0 / pe, np.nan)
    out["ch3_ep"] = ep
    out["ch3_ep_rank"] = _cs_rank(pd.Series(ep, index=out.index).where(~out["ch3_shell"]))
    out["score_ch3"] = out["ch3_ep_rank"].where(~out["ch3_shell"])

    if "turn_abn" in out.columns:
        turn = pd.to_numeric(out["turn_abn"], errors="coerce")
    elif "turnover_rate" in out.columns:
        turn = pd.to_numeric(out["turnover_rate"], errors="coerce")
    else:
        turn = pd.Series(np.nan, index=out.index)
    out["ch3_turn_rank"] = _cs_rank(turn)
    out["ch3_turn_hot"] = out["ch3_turn_rank"] >= 0.80

    if "amihud" not in out.columns:
        amt = pd.to_numeric(out["amount"], errors="coerce") if "amount" in out.columns else None
        ret = pd.to_numeric(out["ret_1d"], errors="coerce") if "ret_1d" in out.columns else None
        if amt is not None and ret is not None:
            out["amihud"] = ret.abs() / amt.replace(0, np.nan)
    if "amihud" in out.columns:
        out["ch3_illiquid"] = _cs_rank(out["amihud"]) >= 0.80
    else:
        out["ch3_illiquid"] = False
    out["ch3_keep"] = (~out["ch3_shell"]) & (~out["ch3_illiquid"])
    return out


def _from_alla(trade_date: str, codes: set[str] | None = None) -> pd.DataFrame:
    if not ALLA_PANEL.is_file():
        return pd.DataFrame()
    want = int(trade_date)
    cols = ["ts_code", "date", "pe", "circ_mv", "turnover_rate", "amount", "ret_1d"]
    try:
        raw = pd.read_parquet(ALLA_PANEL, columns=cols)
    except Exception as exc:
        # 2026-09-03 修正：原为静默 `return pd.DataFrame()`。
        # 面板读不了 → 估值/换手/流通市值全部缺失，下游照常出报告，
        # 看起来像"当日无数据"，实为读取失败。补显式告警。
        print(f"[ch3_data] ⚠️ 全A面板读取失败（{type(exc).__name__}: {exc}）→ {ALLA_PANEL}")
        return pd.DataFrame()
    raw["date"] = raw["date"].astype("int64")
    day = raw[raw["date"] == want].copy()
    if day.empty:
        return pd.DataFrame()
    if codes:
        day = day[day["ts_code"].astype(str).isin(codes)]
    hist = raw[raw["date"] <= want]
    if codes:
        hist = hist[hist["ts_code"].astype(str).isin(set(day["ts_code"].astype(str)))]
    hist = hist.sort_values(["ts_code", "date"])
    g = hist.groupby("ts_code", sort=False)["turnover_rate"]
    turn20 = g.transform(lambda s: s.rolling(TURN_LOOKBACK_M, min_periods=10).mean())
    turn240 = g.transform(lambda s: s.rolling(TURN_LOOKBACK_Y, min_periods=60).mean())
    hist = hist.assign(turn_abn=turn20 / turn240.replace(0, np.nan))
    last_abn = hist[hist["date"] == want][["ts_code", "turn_abn"]]
    day = day.merge(last_abn, on="ts_code", how="left")
    day["trade_date"] = pd.to_datetime(day["date"].astype(str), format="%Y%m%d")
    day["pe_ttm"] = pd.to_numeric(day["pe"], errors="coerce")
    return day


def _from_cache(trade_date: str, codes: set[str] | None = None) -> pd.DataFrame:
    if not CACHE_CSV.is_file():
        return pd.DataFrame()
    df = pd.read_csv(CACHE_CSV)
    if df.empty or "trade_date" not in df.columns:
        return pd.DataFrame()
    df["_d"] = df["trade_date"].astype(str).map(_yyyymmdd)
    day = df[df["_d"] == trade_date].copy()
    if day.empty:
        return pd.DataFrame()
    if codes:
        day = day[day["ts_code"].astype(str).isin(codes)]
    return day


def _from_tushare(trade_date: str, codes: set[str] | None = None) -> pd.DataFrame:
    pro = _init_pro()
    if pro is None:
        return pd.DataFrame()
    try:
        raw = pro.daily_basic(
            trade_date=trade_date,
            fields="ts_code,trade_date,pe,pe_ttm,circ_mv,turnover_rate",
        )
    except Exception as exc:
        # 2026-09-03 修正：原为静默 return pd.DataFrame()。
        # tushare 接口失败与「当日确无数据」返回同一个空表，无法区分。
        print(f"[ch3_data] ⚠️ tushare daily_basic 失败（{type(exc).__name__}: {exc}）→ 估值数据缺失")
        return pd.DataFrame()
    time.sleep(API_SLEEP_SEC)
    if raw is None or raw.empty:
        return pd.DataFrame()
    raw = raw.copy()
    raw["ts_code"] = raw["ts_code"].astype(str)
    if codes:
        raw = raw[raw["ts_code"].isin(codes)]
    raw["trade_date"] = pd.to_datetime(raw["trade_date"].astype(str), format="%Y%m%d", errors="coerce")
    for c in ("pe", "pe_ttm", "circ_mv", "turnover_rate"):
        if c in raw.columns:
            raw[c] = pd.to_numeric(raw[c], errors="coerce")
    return raw


def _from_valuation_snap(codes: set[str] | None = None) -> pd.DataFrame:
    if not VALUATION_SNAP.is_file():
        return pd.DataFrame()
    df = pd.read_csv(VALUATION_SNAP)
    if df.empty:
        return pd.DataFrame()
    if codes:
        df = df[df["ts_code"].astype(str).isin(codes)]
    return df


def _write_cache(day: pd.DataFrame) -> None:
    if day.empty:
        return
    keep = [c for c in (
        "trade_date", "ts_code", "pe", "pe_ttm", "circ_mv", "turnover_rate", "amount", "turn_abn"
    ) if c in day.columns]
    chunk = day[keep].copy()
    chunk["trade_date"] = pd.to_datetime(chunk["trade_date"]).dt.strftime("%Y-%m-%d")
    CACHE_CSV.parent.mkdir(parents=True, exist_ok=True)
    if CACHE_CSV.is_file():
        old = pd.read_csv(CACHE_CSV)
        old["_k"] = old["trade_date"].astype(str).map(_yyyymmdd) + "|" + old["ts_code"].astype(str)
        chunk["_k"] = chunk["trade_date"].astype(str).map(_yyyymmdd) + "|" + chunk["ts_code"].astype(str)
        old = old[~old["_k"].isin(set(chunk["_k"]))]
        out = pd.concat([old.drop(columns=["_k"], errors="ignore"), chunk.drop(columns=["_k"])], ignore_index=True)
    else:
        out = chunk
    out.to_csv(CACHE_CSV, index=False, encoding="utf-8-sig")


def load_ch3_snapshot(trade_date, codes: set[str] | None = None) -> pd.DataFrame:
    """取一日估值/市值/换手。优先缓存与 all_a，再次 Tushare。"""
    d = _yyyymmdd(trade_date)
    pool = set(codes) if codes else set(CANDIDATE_TS_CODES)
    for loader in (_from_cache, _from_alla):
        snap = loader(d, pool or None)
        if not snap.empty and "circ_mv" in snap.columns:
            return snap
    snap = _from_tushare(d, pool or None)
    if not snap.empty:
        _write_cache(snap)
        return snap
    return _from_valuation_snap(pool or None)


def attach_ch3_flags(df: pd.DataFrame, *, trade_date=None, date_col: str = "trade_date") -> pd.DataFrame:
    """给任意日截面挂 CH-3 列。已有 circ_mv/pe 则直接算；否则按日合并快照。"""
    out = df.copy()
    if out.empty:
        return out
    has_mv = "circ_mv" in out.columns and pd.to_numeric(out["circ_mv"], errors="coerce").notna().sum() >= 8
    has_pe = ("pe" in out.columns) or ("pe_ttm" in out.columns)
    # 小样本（持仓/Top20）上算 30% 壳会误标；必须回全池截面
    if has_mv and has_pe and len(out) >= 50:
        return compute_ch3_flags(out)

    if trade_date is None and date_col in out.columns:
        trade_date = out[date_col].iloc[0]
    # 必须用全候选池算壳/E/P，不能只用传入的几只
    snap = load_ch3_snapshot(trade_date, None)
    if snap.empty:
        out["ch3_shell"] = False
        out["ch3_ep"] = np.nan
        out["ch3_ep_rank"] = np.nan
        out["score_ch3"] = np.nan
        out["ch3_turn_hot"] = False
        out["ch3_illiquid"] = False
        out["ch3_keep"] = True
        out["ch3_source"] = "missing"
        return out
    flagged = compute_ch3_flags(snap.drop_duplicates("ts_code", keep="last"))
    keep_cols = ["ts_code"] + [
        c for c in flagged.columns
        if c.startswith("ch3_") or c in ("score_ch3", "amihud", "turn_abn")
    ]
    for c in keep_cols:
        if c != "ts_code" and c in out.columns:
            out = out.drop(columns=[c])
    out = out.merge(flagged[keep_cols], on="ts_code", how="left")
    out["ch3_shell"] = out["ch3_shell"].fillna(False).astype(bool)
    if "ch3_keep" in out.columns:
        out["ch3_keep"] = out["ch3_keep"].fillna(True).astype(bool)
    out["ch3_source"] = "snapshot"
    return out


def attach_ch3_scores(day_scored: pd.DataFrame, reco_date) -> pd.DataFrame:
    """paper_ab 用：在 baseline 截面上挂 score_ch3（壳股 NaN）。"""
    out = attach_ch3_flags(day_scored, trade_date=reco_date)
    if "score_ch3" not in out.columns:
        out["score_ch3"] = np.nan
    return out
