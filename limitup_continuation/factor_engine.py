"""
因子计算：事件日 L 收盘可知的全部特征（无未来函数）。

分类：价格 / 量能 / 涨停质量 / 情绪板块 / 风险 / 科技主线共振。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from tqdm import tqdm

from .config import TECH_INDUSTRY_KEYS, TECH_NAME_HINTS, ResearchConfig


def _hhmmss_to_minutes(x) -> float:
    """Tushare first_time 如 93500 / 093500 → 距 09:30 分钟。"""
    if pd.isna(x):
        return np.nan
    s = str(int(float(x))).zfill(6)
    h, m, sec = int(s[:2]), int(s[2:4]), int(s[4:6])
    return (h - 9) * 60 + (m - 30) + sec / 60.0


def classify_limit_type(row: pd.Series) -> str:
    first_m = _hhmmss_to_minutes(row.get("first_time"))
    opens = float(row.get("open_times") or 0)
    turn = float(row.get("turnover_ratio") or 0)
    if pd.notna(first_m) and first_m <= 1 and opens <= 0 and turn < 3:
        return "一字板"
    if pd.notna(first_m) and first_m <= 5 and opens >= 1:
        return "T字板"
    if turn >= 15:
        return "换手板"
    return "普通板"


def is_tech_theme(industry: str, name: str = "") -> bool:
    ind = str(industry or "")
    nm = str(name or "")
    if any(k in ind for k in TECH_INDUSTRY_KEYS):
        return True
    return any(k in nm for k in TECH_NAME_HINTS)


def _prep_ohlcv_features(ohlcv: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for _, g in ohlcv.groupby("ts_code", sort=False):
        g = g.sort_values("trade_date").copy()
        c = g["close"].astype(float)
        v = g["vol"].astype(float)
        amt = g["amount"].astype(float) if "amount" in g.columns else v * c
        g["ret_1d"] = c.pct_change(1)
        g["ret_5d"] = c.pct_change(5)
        g["ret_10d"] = c.pct_change(10)
        g["ret_20d"] = c.pct_change(20)
        g["ma5"] = c.rolling(5).mean()
        g["ma10"] = c.rolling(10).mean()
        g["ma20"] = c.rolling(20).mean()
        g["ma60"] = c.rolling(60).mean()
        g["bias_ma5"] = c / g["ma5"] - 1
        g["bias_ma20"] = c / g["ma20"] - 1
        g["bias_ma60"] = c / g["ma60"] - 1
        g["ma_bull"] = ((g["ma5"] > g["ma10"]) & (g["ma10"] > g["ma20"])).astype(float)
        g["high_20"] = g["high"].astype(float).rolling(20).max().shift(1)
        g["break_platform"] = (c > g["high_20"]).astype(float)
        hl = (g["high"].astype(float) - g["low"].astype(float)).replace(0, np.nan)
        g["close_loc"] = (c - g["low"].astype(float)) / (hl + 1e-8)
        g["vol_ma5"] = v.rolling(5).mean()
        g["vol_ma20"] = v.rolling(20).mean()
        g["vol_ratio_5_20"] = g["vol_ma5"] / (g["vol_ma20"] + 1e-8)
        g["vol_spike"] = v / (g["vol_ma20"] + 1e-8)
        parts.append(g)
    return pd.concat(parts, ignore_index=True)


def compute_event_factors(
    events: pd.DataFrame,
    ohlcv: pd.DataFrame,
    cfg: ResearchConfig,
    show_progress: bool = True,
) -> pd.DataFrame:
    feat = _prep_ohlcv_features(ohlcv)
    feat_idx = feat.set_index(["ts_code", "trade_date"])

    day_cnt = events.groupby("trade_date").size().rename("mkt_limit_n")
    ind_cnt = (
        events.groupby(["trade_date", "industry"]).size().rename("ind_limit_n").reset_index()
        if "industry" in events.columns
        else pd.DataFrame(columns=["trade_date", "industry", "ind_limit_n"])
    )
    if "limit_times" in events.columns:
        height = events.groupby("trade_date")["limit_times"].max().rename("mkt_board_height")
    else:
        height = pd.Series(dtype=float, name="mkt_board_height")

    records = list(events.itertuples(index=False))
    it = tqdm(records, desc="factors") if show_progress else records
    rows = []

    for row in it:
        r = row._asdict() if hasattr(row, "_asdict") else dict(zip(events.columns, row))
        code = str(r["ts_code"])
        d = pd.Timestamp(r["trade_date"])
        key = (code, d)
        if key not in feat_idx.index:
            continue
        f = feat_idx.loc[key]
        if isinstance(f, pd.DataFrame):
            f = f.iloc[-1]

        first_m = _hhmmss_to_minutes(r.get("first_time"))
        last_m = _hhmmss_to_minutes(r.get("last_time"))
        open_times = float(r.get("open_times") or 0)
        fd = float(r.get("fd_amount") or np.nan)
        amount = float(r.get("amount") or np.nan)
        turn = float(r.get("turnover_ratio") or np.nan)
        seal_ratio = fd / amount if amount and amount == amount and amount > 0 else np.nan
        seal_duration = (last_m - first_m) if pd.notna(first_m) and pd.notna(last_m) else np.nan
        limit_times = float(r.get("limit_times") or 1)
        limit_type = classify_limit_type(pd.Series(r))

        industry = str(r.get("industry") or "")
        name = str(r.get("name") or "")
        tech = is_tech_theme(industry, name)

        ind_n = np.nan
        if not ind_cnt.empty:
            hit = ind_cnt[(ind_cnt["trade_date"] == d) & (ind_cnt["industry"] == industry)]
            if len(hit):
                ind_n = float(hit["ind_limit_n"].iloc[0])

        mkt_n = float(day_cnt.loc[d]) if d in day_cnt.index else np.nan
        board_h = float(height.loc[d]) if d in height.index else np.nan
        bias20 = float(f.get("bias_ma20") or np.nan)

        rows.append(
            {
                "event_date": d,
                "ts_code": code,
                "name": name,
                "industry": industry,
                "is_tech": int(tech),
                "limit_type": limit_type,
                "pct_chg": float(r.get("pct_chg") or np.nan),
                "ret_1d": float(f.get("ret_1d") or np.nan),
                "ret_5d": float(f.get("ret_5d") or np.nan),
                "ret_10d": float(f.get("ret_10d") or np.nan),
                "ret_20d": float(f.get("ret_20d") or np.nan),
                "close_loc": float(f.get("close_loc") or np.nan),
                "break_platform": float(f.get("break_platform") or 0),
                "ma_bull": float(f.get("ma_bull") or 0),
                "bias_ma5": float(f.get("bias_ma5") or np.nan),
                "bias_ma20": bias20,
                "bias_ma60": float(f.get("bias_ma60") or np.nan),
                "above_ma20": float(f["close"] > f["ma20"]) if pd.notna(f.get("ma20")) else np.nan,
                "above_ma60": float(f["close"] > f["ma60"]) if pd.notna(f.get("ma60")) else np.nan,
                "amount": amount,
                "turnover_ratio": turn,
                "vol_ratio_5_20": float(f.get("vol_ratio_5_20") or np.nan),
                "vol_spike": float(f.get("vol_spike") or np.nan),
                "first_seal_min": first_m,
                "seal_duration_min": seal_duration,
                "open_times": open_times,
                "fd_amount": fd,
                "seal_ratio": seal_ratio,
                "limit_times": limit_times,
                "early_seal": float(pd.notna(first_m) and first_m <= 30),
                "mkt_limit_n": mkt_n,
                "ind_limit_n": ind_n,
                "mkt_board_height": board_h,
                "ind_share": (ind_n / mkt_n) if mkt_n and mkt_n > 0 else np.nan,
                "risk_high_pos": 1.0 if pd.notna(bias20) and bias20 >= 0.25 else 0.0,
                "risk_high_board": 1.0 if limit_times >= 4 else 0.0,
                "risk_crazy_turn": 1.0 if pd.notna(turn) and turn >= 35 else 0.0,
                "risk_low_liq": 1.0 if pd.notna(amount) and amount < cfg.min_amount else 0.0,
                "close_L": float(f["close"]),
            }
        )

    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out["sentiment_pct"] = out["mkt_limit_n"].rank(pct=True)
    out["regime"] = pd.cut(
        out["sentiment_pct"],
        bins=[-0.01, 0.33, 0.66, 1.01],
        labels=["cold", "neutral", "hot"],
    ).astype(str)
    return out


CORE_FACTORS = [
    "ret_5d",
    "ret_20d",
    "bias_ma20",
    "bias_ma60",
    "close_loc",
    "break_platform",
    "ma_bull",
    "vol_ratio_5_20",
    "vol_spike",
    "turnover_ratio",
    "first_seal_min",
    "open_times",
    "seal_ratio",
    "limit_times",
    "mkt_limit_n",
    "ind_limit_n",
    "ind_share",
    "is_tech",
]
