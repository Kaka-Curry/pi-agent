# -*- coding: utf-8 -*-
"""V3 慢变量 factor_slow：财务质量/成长/杠杆/现金流，不含短期价量。"""

from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
import pandas as pd

from scoring_config import (
    V3_FACTOR_SLOW_COL,
    V3_FACTOR_SLOW_ENABLED,
    V3_FACTOR_SLOW_MIN_COMPONENTS,
    V3_FACTOR_SLOW_PROPOSED_MIN_QUANTILE,
    V3_FACTOR_SLOW_PROPOSED_SCORE_CAP,
    V3_FACTOR_SLOW_RAW_OLD_COL,
    V3_FACTOR_SLOW_RAW_PROPOSED_COL,
    V3_FACTOR_SLOW_RAW_SLOW_COL,
    V3_FACTOR_SLOW_V2_COL,
    V3_SCORE_RAW_COL,
)
from universe import CANDIDATE_TS_CODES
from v3_factor_filter import apply_v3_factor_filter
from v3_risk_controls import apply_v3_risk_pipeline

ROOT = Path(__file__).resolve().parent
VALUATION_CACHE = ROOT / "output" / "valuation_daily_panel.csv"
FACTOR_SLOW_CACHE = ROOT / "output" / "factor_slow_daily_panel.csv"
_FACTOR_SLOW_MEMORY: pd.DataFrame | None = None

FACTOR_SLOW_AUDIT_MERGE_COLS = (
    V3_FACTOR_SLOW_COL,
    V3_FACTOR_SLOW_V2_COL,
    V3_FACTOR_SLOW_RAW_OLD_COL,
    V3_FACTOR_SLOW_RAW_SLOW_COL,
    "score_v3_slow",
    V3_FACTOR_SLOW_RAW_PROPOSED_COL,
    "score_v3_slow_proposed",
)
API_SLEEP_SEC = 0.35

_SLOW_WEIGHTS: dict[str, float] = {
    "quality": 0.30,
    "growth": 0.20,
    "safety": 0.25,
    "cashflow": 0.15,
    "stability": 0.10,
}

_SLOW_V2_WEIGHTS: dict[str, float] = {
    "quality": 0.25,
    "growth": 0.15,
    "safety": 0.20,
    "cashflow": 0.15,
    "stability": 0.10,
    "valuation": 0.15,
}

_RANK_SPECS: tuple[tuple[str, str, bool], ...] = (
    ("roe", "quality", False),
    ("grossprofit_margin", "quality", False),
    ("netprofit_margin", "quality", False),
    ("revenue_yoy", "growth", False),
    ("netprofit_yoy", "growth", False),
    ("debt_to_assets", "safety", True),
    ("ocf_to_profit", "cashflow", False),
    ("ocf_match_ratio_3y", "stability", False),
)

_V2_EXTRA_SPECS: tuple[tuple[str, str, bool], ...] = (
    ("pe_cheapness", "valuation", False),
    ("ps_cheapness", "valuation", False),
    ("growth_val_score", "valuation", False),
)


def _rank_pct(series: pd.Series, *, invert: bool = False) -> pd.Series:
    s = pd.to_numeric(series, errors="coerce")
    r = s.rank(pct=True, method="average")
    if invert:
        r = 1.0 - r
    return r


def _compose_factor(
    pit: pd.DataFrame,
    *,
    weights: dict[str, float],
    rank_specs: tuple[tuple[str, str, bool], ...],
) -> pd.Series:
    if pit.empty:
        return pd.Series(dtype=float)

    out = pit.copy()
    group = out.groupby("trade_date", sort=False)
    bucket_scores: dict[str, pd.Series] = {k: pd.Series(0.0, index=out.index) for k in weights}
    bucket_counts: dict[str, pd.Series] = {k: pd.Series(0, index=out.index, dtype=int) for k in weights}

    for col, bucket, invert in rank_specs:
        if col not in out.columns:
            continue
        pct = group[col].transform(lambda s: _rank_pct(s, invert=invert))
        valid = pct.notna()
        bucket_scores[bucket] = bucket_scores[bucket] + pct.fillna(0.0)
        bucket_counts[bucket] = bucket_counts[bucket] + valid.astype(int)

    comp = pd.Series(np.nan, index=out.index, dtype=float)
    n_valid = pd.Series(0, index=out.index, dtype=int)
    weighted = pd.Series(0.0, index=out.index, dtype=float)
    for bucket, w in weights.items():
        cnt = bucket_counts[bucket]
        ok = cnt > 0
        if not ok.any():
            continue
        avg = bucket_scores[bucket] / cnt.replace(0, np.nan)
        weighted = weighted + avg.fillna(0.0) * w
        n_valid = n_valid + ok.astype(int)

    has = n_valid >= int(V3_FACTOR_SLOW_MIN_COMPONENTS)
    comp.loc[has] = weighted.loc[has].clip(0.0, 1.0)
    return comp


def compute_factor_slow_from_pit(pit: pd.DataFrame) -> pd.Series:
    """对 PIT 财务截面计算 factor_slow ∈ [0,1]，越高越好。"""
    return _compose_factor(pit, weights=_SLOW_WEIGHTS, rank_specs=_RANK_SPECS)


def _enrich_pit_valuation_inputs(pit: pd.DataFrame, val: pd.DataFrame) -> pd.DataFrame:
    out = pit.copy()
    if val.empty:
        return out
    v = val.copy()
    v["trade_date"] = pd.to_datetime(v["trade_date"])
    v["ts_code"] = v["ts_code"].astype(str)
    merge = v[["trade_date", "ts_code", "pe_ttm", "ps_ttm"]].drop_duplicates(["trade_date", "ts_code"])
    out = out.merge(merge, on=["trade_date", "ts_code"], how="left")
    pe = pd.to_numeric(out["pe_ttm"], errors="coerce").clip(lower=0.5, upper=500.0)
    ps = pd.to_numeric(out["ps_ttm"], errors="coerce").clip(lower=0.1, upper=100.0)
    np_yoy = pd.to_numeric(out.get("netprofit_yoy"), errors="coerce")
    out["pe_cheapness"] = 1.0 / pe
    out["ps_cheapness"] = 1.0 / ps
    out["growth_val_score"] = np_yoy / pe
    return out


def compute_factor_slow_v2_from_pit(pit: pd.DataFrame, val: pd.DataFrame) -> pd.Series:
    """factor_slow_v2：v1 财务 + 截面估值（PE/PS/成长-估值比）。"""
    enriched = _enrich_pit_valuation_inputs(pit, val)
    specs = _RANK_SPECS + _V2_EXTRA_SPECS
    return _compose_factor(enriched, weights=_SLOW_V2_WEIGHTS, rank_specs=specs)


def _init_pro():
    from analyze_fund_v3_fusion_winrate import init_pro

    return init_pro()


def ensure_valuation_daily_panel(
    trade_dates: list[pd.Timestamp],
    *,
    force: bool = False,
) -> pd.DataFrame:
    """加载或拉取 pe_ttm/ps_ttm 日频截面（候选池）。"""
    cols = ["trade_date", "ts_code", "pe_ttm", "ps_ttm"]
    if VALUATION_CACHE.exists() and not force:
        df = pd.read_csv(VALUATION_CACHE, encoding="utf-8-sig")
        if not df.empty and "pe_ttm" in df.columns:
            df["trade_date"] = pd.to_datetime(df["trade_date"])
            df["ts_code"] = df["ts_code"].astype(str)
            want = {pd.Timestamp(d).normalize() for d in trade_dates}
            sub = df[df["trade_date"].isin(want)]
            if len(sub["trade_date"].unique()) >= max(1, int(len(want) * 0.8)):
                return sub[cols]

    token = os.environ.get("TUSHARE_TOKEN")
    token_path = ROOT / "tushare_token.txt"
    if not token and token_path.exists():
        token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        # 2026-09-03 修正：原为静默返回空壳 DF（列名齐全）。
        # 空壳 DF 会被下游当成"有表但当日无数据"，而不是"根本没去取"。
        print(
            "[v3_factor_slow] ⚠️ 未配置 TUSHARE_TOKEN（环境变量或 tushare_token.txt）"
            "→ 估值面板为空，估值类因子不可用"
        )
        return pd.DataFrame(columns=cols)

    try:
        pro = _init_pro()
    except Exception as exc:
        print(f"[v3_factor_slow] ⚠️ tushare 初始化失败（{type(exc).__name__}: {exc}）→ 估值面板为空")
        return pd.DataFrame(columns=cols)

    pool = set(CANDIDATE_TS_CODES)
    rows: list[pd.DataFrame] = []
    for dt in sorted({pd.Timestamp(d) for d in trade_dates}):
        td = dt.strftime("%Y%m%d")
        try:
            raw = pro.daily_basic(
                trade_date=td,
                fields="ts_code,trade_date,pe_ttm,ps_ttm",
            )
        except Exception:
            raw = pd.DataFrame()
        time.sleep(API_SLEEP_SEC)
        if raw is None or raw.empty:
            continue
        raw = raw.copy()
        raw["ts_code"] = raw["ts_code"].astype(str)
        raw = raw[raw["ts_code"].isin(pool)]
        raw["trade_date"] = pd.to_datetime(raw["trade_date"].astype(str), format="%Y%m%d", errors="coerce")
        for c in ("pe_ttm", "ps_ttm"):
            raw[c] = pd.to_numeric(raw[c], errors="coerce")
        rows.append(raw[cols])

    if not rows:
        return pd.DataFrame(columns=cols)

    out = pd.concat(rows, ignore_index=True).drop_duplicates(["trade_date", "ts_code"])
    VALUATION_CACHE.parent.mkdir(parents=True, exist_ok=True)
    if VALUATION_CACHE.exists() and not force:
        old = pd.read_csv(VALUATION_CACHE, encoding="utf-8-sig")
        old["trade_date"] = pd.to_datetime(old["trade_date"])
        out = pd.concat([old, out], ignore_index=True).drop_duplicates(["trade_date", "ts_code"], keep="last")
    out.to_csv(VALUATION_CACHE, index=False, encoding="utf-8-sig")
    return out



def _load_factor_slow_memory() -> pd.DataFrame:
    global _FACTOR_SLOW_MEMORY
    cols = ["trade_date", "ts_code", V3_FACTOR_SLOW_COL, V3_FACTOR_SLOW_V2_COL]
    if _FACTOR_SLOW_MEMORY is not None:
        return _FACTOR_SLOW_MEMORY
    if not FACTOR_SLOW_CACHE.exists():
        _FACTOR_SLOW_MEMORY = pd.DataFrame(columns=cols)
        return _FACTOR_SLOW_MEMORY
    df = pd.read_csv(FACTOR_SLOW_CACHE, encoding="utf-8-sig")
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)
    _FACTOR_SLOW_MEMORY = df
    return df


def ensure_factor_slow_daily_panel(
    trade_dates: list[pd.Timestamp],
    *,
    force: bool = False,
) -> pd.DataFrame:
    """批量构建/加载 factor_slow 日频截面，避免逐日重复 PIT。"""
    cols = ["trade_date", "ts_code", V3_FACTOR_SLOW_COL, V3_FACTOR_SLOW_V2_COL]
    want = sorted({pd.Timestamp(d).normalize() for d in trade_dates})
    if not want:
        return pd.DataFrame(columns=cols)

    mem = _load_factor_slow_memory()
    if not force and not mem.empty:
        have = set(mem["trade_date"].dropna().unique())
        missing = [d for d in want if d not in have]
    else:
        missing = want

    if missing:
        from analyze_fund_v3_fusion_winrate import build_pit_fundamental_panel, enrich_fundamental_features
        from fund_v3_daily import ensure_fundamental_history

        hist = enrich_fundamental_features(ensure_fundamental_history())
        pit = build_pit_fundamental_panel(hist, missing)
        if pit.empty:
            new = pd.DataFrame(columns=cols)
        else:
            pit["trade_date"] = pd.to_datetime(pit["trade_date"])
            pit["ts_code"] = pit["ts_code"].astype(str)
            pit[V3_FACTOR_SLOW_COL] = compute_factor_slow_from_pit(pit)
            val = ensure_valuation_daily_panel(missing)
            pit[V3_FACTOR_SLOW_V2_COL] = compute_factor_slow_v2_from_pit(pit, val)
            new = pit[cols].drop_duplicates(["trade_date", "ts_code"], keep="last")

        FACTOR_SLOW_CACHE.parent.mkdir(parents=True, exist_ok=True)
        if FACTOR_SLOW_CACHE.exists() and not force:
            old = _load_factor_slow_memory()
            merged = pd.concat([old, new], ignore_index=True).drop_duplicates(
                ["trade_date", "ts_code"], keep="last"
            )
        else:
            merged = new
        merged.to_csv(FACTOR_SLOW_CACHE, index=False, encoding="utf-8-sig")
        global _FACTOR_SLOW_MEMORY
        _FACTOR_SLOW_MEMORY = merged

    mem = _load_factor_slow_memory()
    return mem[mem["trade_date"].isin(want)].copy()


def prewarm_factor_slow_cache(trade_dates: list[pd.Timestamp]) -> None:
    """paper refresh 前一次性预热，后续 attach 仅 merge。"""
    ensure_factor_slow_daily_panel(trade_dates)

def attach_factor_slow_panel(panel: pd.DataFrame, *, hist: pd.DataFrame | None = None) -> pd.DataFrame:
    """按 trade_date 时点附着 factor_slow / factor_slow_v2（优先日频缓存）。"""
    del hist  # 保留签名兼容；统一走 ensure_factor_slow_daily_panel
    if not V3_FACTOR_SLOW_ENABLED or panel.empty:
        return panel

    has_v1 = V3_FACTOR_SLOW_COL in panel.columns and panel[V3_FACTOR_SLOW_COL].notna().any()
    has_v2 = V3_FACTOR_SLOW_V2_COL in panel.columns and panel[V3_FACTOR_SLOW_V2_COL].notna().any()
    if has_v1 and has_v2:
        return panel

    out = panel.copy()
    out["trade_date"] = pd.to_datetime(out["trade_date"])
    dates = sorted(out["trade_date"].dropna().unique())
    cache = ensure_factor_slow_daily_panel([pd.Timestamp(d) for d in dates])
    merge_cols = ["trade_date", "ts_code", V3_FACTOR_SLOW_COL, V3_FACTOR_SLOW_V2_COL]
    if cache.empty:
        out[V3_FACTOR_SLOW_COL] = np.nan
        out[V3_FACTOR_SLOW_V2_COL] = np.nan
        return out
    merge = cache[merge_cols].drop_duplicates(["trade_date", "ts_code"])
    out = out.drop(columns=[c for c in (V3_FACTOR_SLOW_COL, V3_FACTOR_SLOW_V2_COL) if c in out.columns], errors="ignore")
    out = out.merge(merge, on=["trade_date", "ts_code"], how="left")
    return out


def _apply_filter_by_date(
    panel: pd.DataFrame,
    factor_col: str,
    *,
    min_quantile: float | None = None,
    score_cap: float | None = None,
    with_risk: bool = True,
) -> tuple[pd.Series, pd.Series]:
    parts_raw: list[pd.Series] = []
    parts_risk: list[pd.Series] = []
    panel_cols = [c for c in ("ts_code", "trade_date", "close", "ret_1d") if c in panel.columns]

    for _, g in panel.groupby("trade_date", sort=False):
        sub = g.copy()
        base = pd.to_numeric(sub["score_v3_base"], errors="coerce")
        factor = pd.to_numeric(sub.get(factor_col), errors="coerce")
        raw = apply_v3_factor_filter(
            sub,
            base,
            factor,
            min_quantile=min_quantile,
            score_cap=score_cap,
            enabled=True,
        )
        parts_raw.append(raw)
        if with_risk and panel_cols:
            p = panel.loc[sub.index, panel_cols]
            parts_risk.append(apply_v3_risk_pipeline(p, sub, raw))
        else:
            parts_risk.append(raw)

    return pd.concat(parts_raw).sort_index(), pd.concat(parts_risk).sort_index()


def apply_factor_slow_audit_columns(panel: pd.DataFrame) -> pd.DataFrame:
    """追加 audit 列，不改生产 score_v3。"""
    if not V3_FACTOR_SLOW_ENABLED or panel.empty:
        return panel

    out = attach_factor_slow_panel(panel)
    if V3_SCORE_RAW_COL not in out.columns or "score_v3_base" not in out.columns:
        return out

    out[V3_FACTOR_SLOW_RAW_OLD_COL] = pd.to_numeric(out[V3_SCORE_RAW_COL], errors="coerce")

    raw_slow, risk_slow = _apply_filter_by_date(out, V3_FACTOR_SLOW_COL)
    out[V3_FACTOR_SLOW_RAW_SLOW_COL] = raw_slow
    out["score_v3_slow"] = risk_slow

    raw_prop, risk_prop = _apply_filter_by_date(
        out,
        V3_FACTOR_SLOW_COL,
        min_quantile=V3_FACTOR_SLOW_PROPOSED_MIN_QUANTILE,
        score_cap=V3_FACTOR_SLOW_PROPOSED_SCORE_CAP,
    )
    out[V3_FACTOR_SLOW_RAW_PROPOSED_COL] = raw_prop
    out["score_v3_slow_proposed"] = risk_prop
    return out
