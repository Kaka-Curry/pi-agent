# -*- coding: utf-8 -*-
"""扩面数据：OBV/盘口代理、分钟动量、板块指数、资金流/融资/北向（合并用）。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from universe import CANDIDATE_TS_CODES, cpo_compute_lane, theme_tags_for

ROOT = Path(__file__).resolve().parent
ENRICHMENT_PATH = ROOT / "data" / "enrichment_daily.csv"
MINUTE_DIR = ROOT / "data" / "minute_bars"

SECTOR_INDEX_CODES = {
    "electronic": "801080.SI",
    "compute": "801750.SI",
    "communication": "801770.SI",
}


def sector_bucket_for_code(ts_code: str) -> str:
    tags = "、".join(theme_tags_for(ts_code))
    if cpo_compute_lane(ts_code) or "算力" in tags or "AI芯片" in tags:
        return "compute"
    if any(k in tags for k in ("光模块", "CPO", "光通信", "光纤", "光芯片")):
        return "communication"
    return "electronic"


def calculate_obv_and_microstructure(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values("trade_date").reset_index(drop=True)
    close = df["close"]
    vol = pd.to_numeric(df["vol"], errors="coerce").fillna(0)
    prev_close = close.shift(1)
    direction = np.sign(close - prev_close).fillna(0)
    obv_delta = direction * vol
    df["obv"] = obv_delta.cumsum()
    df["obv_ma20"] = df["obv"].rolling(20).mean()
    df["obv_slope_5d"] = df["obv"].pct_change(5)
    hl = (df["high"] - df["low"]).astype(float)
    df["close_loc"] = (df["close"] - df["low"]) / (hl + 1e-8)
    top_body = df[["open", "close"]].max(axis=1)
    df["upper_shadow_ratio"] = (df["high"] - top_body) / (hl + 1e-8)
    return df


def load_enrichment_daily(path: Path | None = None) -> pd.DataFrame | None:
    p = path or ENRICHMENT_PATH
    if not p.exists():
        return None
    return pd.read_csv(p, parse_dates=["trade_date"])


def merge_enrichment_into_factors(
    factors_df: pd.DataFrame,
    enrichment: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """把 enrichment 列并进因子表。已有空列用扩面值填上，不再因列名已存在而跳过。

    调用：script_0a_calculate_factors.main。用户：需要补跑，同时解决老是数据不是最更新的问题。
    """
    enr = enrichment if enrichment is not None else load_enrichment_daily()
    if enr is None or enr.empty:
        return factors_df
    keys = ["ts_code", "trade_date"]
    extra = [c for c in enr.columns if c not in keys]
    if not extra:
        return factors_df
    right = enr[keys + extra].drop_duplicates(keys).copy()
    right["ts_code"] = right["ts_code"].astype(str)
    right = right.rename(columns={c: f"_enr_{c}" for c in extra})
    out = factors_df.copy()
    out["ts_code"] = out["ts_code"].astype(str)
    out = out.merge(right, on=keys, how="left")
    for c in extra:
        src = f"_enr_{c}"
        if src not in out.columns:
            continue
        if c in factors_df.columns:
            base = pd.to_numeric(out[c], errors="coerce")
            add = pd.to_numeric(out[src], errors="coerce")
            if add.notna().any() or base.notna().any():
                out[c] = base.combine_first(add)
            else:
                out[c] = out[c].where(out[c].notna(), out[src])
        else:
            out[c] = out[src]
        out = out.drop(columns=[src])
    return out


def build_minute_momentum_table(
    codes: list[str] | None = None,
    *,
    minute_root: Path | None = None,
) -> pd.DataFrame:
    root = minute_root or MINUTE_DIR
    if not root.exists():
        return pd.DataFrame(columns=["trade_date", "ts_code"])
    codes_set = set(codes or CANDIDATE_TS_CODES)
    rows: list[dict] = []
    for day_dir in sorted(root.iterdir()):
        if not day_dir.is_dir() or not day_dir.name.isdigit():
            continue
        trade_date = pd.Timestamp(day_dir.name)
        for csv_path in day_dir.glob("*.csv"):
            stem = csv_path.stem.replace("_", ".")
            if stem not in codes_set:
                continue
            ts_code = stem
            m = pd.read_csv(csv_path)
            if m.empty or "trade_time" not in m.columns:
                continue
            m["trade_time"] = pd.to_datetime(m["trade_time"])
            m = m.sort_values("trade_time")
            day = m["trade_time"].dt.date.iloc[0]

            def _last_before(h: int, mi: int) -> float | None:
                sub = m[m["trade_time"] <= pd.Timestamp(year=day.year, month=day.month, day=day.day, hour=h, minute=mi)]
                return float(sub.iloc[-1]["close"]) if not sub.empty else None

            def _first_after(h: int, mi: int) -> float | None:
                sub = m[m["trade_time"] >= pd.Timestamp(year=day.year, month=day.month, day=day.day, hour=h, minute=mi)]
                return float(sub.iloc[0]["close"]) if not sub.empty else None

            open_p = float(m.iloc[0]["open"]) if "open" in m.columns else float(m.iloc[0]["close"])
            close_p = float(m.iloc[-1]["close"])
            am_end = _last_before(11, 30)
            pm_start = _first_after(13, 0)
            if am_end is None or pm_start is None or open_p <= 0:
                continue
            am_ret = am_end / open_p - 1
            pm_ret = close_p / pm_start - 1
            t0930 = pd.Timestamp(year=day.year, month=day.month, day=day.day, hour=9, minute=30)
            t1000 = pd.Timestamp(year=day.year, month=day.month, day=day.day, hour=10, minute=0)
            sub_open = m[(m["trade_time"] >= t0930) & (m["trade_time"] <= t1000)]
            mom_1m_open30 = np.nan
            if len(sub_open) >= 2:
                c0, c1 = float(sub_open.iloc[0]["close"]), float(sub_open.iloc[-1]["close"])
                if c0 > 0:
                    mom_1m_open30 = c1 / c0 - 1
            rows.append({
                "trade_date": trade_date,
                "ts_code": ts_code,
                "minute_am_ret": am_ret,
                "minute_pm_ret": pm_ret,
                "minute_pm_vs_am": pm_ret - am_ret,
                "minute_mom_open30": mom_1m_open30,
            })
    return pd.DataFrame(rows) if rows else pd.DataFrame(columns=["trade_date", "ts_code"])


def merge_minute_into_factors(factors_df: pd.DataFrame) -> pd.DataFrame:
    minute = build_minute_momentum_table()
    if minute.empty:
        return factors_df
    keys = ["ts_code", "trade_date"]
    extra = [c for c in minute.columns if c not in keys]
    return factors_df.merge(minute[keys + extra], on=keys, how="left")
