# -*- coding: utf-8 -*-
"""Junjun 宏观 regime 层（audit-first overlay）。

基于指数/截面聚合代理推断宏观风险开关与交易 regime。
输出列在同一 trade_date 内对所有股票相同，**不参与** score_v3 个股打分。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

JUNJUN_OUTPUT_COLS = (
    "macro_regime_flag",
    "trading_regime",
    "reversal_multiplier_macro",
    "portfolio_risk_budget_cap",
    "macro_reason_tags",
)

REVERSAL_OVERLAY_COLS = (
    "reversal_multiplier_original",
    "reversal_multiplier_macro",
    "effective_reversal_multiplier",
)

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "index_csv": "data/index_000300_daily.csv",
    "smooth_window": 5,
    "min_confirm_days": 2,
    "weight_index_trend": 0.35,
    "weight_breadth": 0.25,
    "weight_vol": 0.20,
    "weight_drawdown": 0.20,
    "risk_on_threshold": 0.62,
    "risk_off_threshold": 0.38,
    "trend_threshold": 0.58,
    "mean_reversion_threshold": 0.42,
    "cap_risk_on": 0.90,
    "cap_neutral": 0.70,
    "cap_risk_off": 0.50,
    "reversal_trend_risk_on": 0.20,
    "reversal_neutral": 0.50,
    "reversal_mean_reversion_risk_off": 0.90,
    "drawdown_lookback": 20,
    "vol_lookback": 10,
}


def junjun_config_from_scoring_config() -> dict[str, Any]:
    """从 scoring_config 读取 Junjun 宏观层开关与阈值。"""
    try:
        from scoring_config import (
            JUNJUN_MACRO_REGIME_ENABLED,
            JUNJUN_NEUTRAL_CAP,
            JUNJUN_RISK_OFF_CAP,
            JUNJUN_RISK_ON_CAP,
        )
    except ImportError as exc:
        # 2026-09-03 修正：原为静默 return DEFAULT_CONFIG.copy()。
        # 导入失败意味着整份调过的配置都没生效，而本层仍会用默认值跑出看似正常的输出。
        print(
            f"[junjun] ⚠️ scoring_config 导入失败（{exc}）→ 回退默认配置，"
            f"你在 scoring_config 里调过的参数**全部未生效**"
        )
        return DEFAULT_CONFIG.copy()

    cfg = DEFAULT_CONFIG.copy()
    cfg["enabled"] = bool(JUNJUN_MACRO_REGIME_ENABLED)
    cfg["cap_risk_on"] = float(JUNJUN_RISK_ON_CAP)
    cfg["cap_neutral"] = float(JUNJUN_NEUTRAL_CAP)
    cfg["cap_risk_off"] = float(JUNJUN_RISK_OFF_CAP)
    return cfg


def _load_index_daily(path: Path) -> pd.DataFrame | None:
    if not path.is_file():
        return None
    idx = pd.read_csv(path)
    if idx.empty or "trade_date" not in idx.columns:
        return None
    idx["trade_date"] = pd.to_datetime(idx["trade_date"])
    if "pct_chg" in idx.columns:
        idx["index_ret_1d"] = pd.to_numeric(idx["pct_chg"], errors="coerce") / 100.0
    elif "close" in idx.columns:
        idx["index_ret_1d"] = pd.to_numeric(idx["close"], errors="coerce").pct_change()
    else:
        return None
    idx = idx.sort_values("trade_date")
    return idx[["trade_date", "index_ret_1d"]].dropna(subset=["trade_date"])


def _rolling_zscore(s: pd.Series, window: int) -> pd.Series:
    w = max(3, int(window))
    mu = s.rolling(w, min_periods=max(2, w // 2)).mean()
    sd = s.rolling(w, min_periods=max(2, w // 2)).std()
    return (s - mu) / sd.replace(0, np.nan)


def _build_market_features(
    panel: pd.DataFrame,
    market_df: pd.DataFrame | None,
    cfg: dict[str, Any],
) -> pd.DataFrame:
    """按 trade_date 聚合市场特征（指数 + 截面代理）。"""
    work = panel.copy()
    work["trade_date"] = pd.to_datetime(work["trade_date"])
    rows: list[dict[str, Any]] = []

    for d in sorted(work["trade_date"].unique()):
        g = work[work["trade_date"] == d]
        row: dict[str, Any] = {"trade_date": d}

        if "ret_1d" in g.columns:
            r1 = pd.to_numeric(g["ret_1d"], errors="coerce")
            row["ew_ret_1d"] = float(r1.mean()) if r1.notna().any() else np.nan
            row["breadth_up"] = float((r1 > 0).mean()) if r1.notna().sum() >= 5 else np.nan
        elif "close" in g.columns and "ts_code" in work.columns:
            prev = work[work["trade_date"] < d].sort_values(["ts_code", "trade_date"])
            if not prev.empty:
                last = prev.groupby("ts_code", sort=False).last()
                cur = g.set_index("ts_code")["close"] if "close" in g.columns else pd.Series(dtype=float)
                common = last.index.intersection(cur.index)
                if len(common) >= 5:
                    ret = pd.to_numeric(cur.loc[common], errors="coerce") / pd.to_numeric(
                        last.loc[common, "close"], errors="coerce"
                    ) - 1.0
                    row["ew_ret_1d"] = float(ret.mean())
                    row["breadth_up"] = float((ret > 0).mean())

        for col, key in (("ret_5d", "ew_ret_5d"), ("ret_20d", "ew_ret_20d")):
            if col in g.columns:
                s = pd.to_numeric(g[col], errors="coerce")
                row[key] = float(s.median()) if s.notna().sum() >= 5 else np.nan

        if "sector_ret_5d" in g.columns:
            s = pd.to_numeric(g["sector_ret_5d"], errors="coerce")
            row["sector_ret_5d_med"] = float(s.median()) if s.notna().sum() >= 3 else np.nan
        if "sector_ret_20d" in g.columns:
            s = pd.to_numeric(g["sector_ret_20d"], errors="coerce")
            row["sector_ret_20d_med"] = float(s.median()) if s.notna().sum() >= 3 else np.nan

        if "rzye" in g.columns:
            s = pd.to_numeric(g["rzye"], errors="coerce")
            row["rzye_med"] = float(s.median()) if s.notna().sum() >= 3 else np.nan
        if "hk_ratio_chg" in g.columns:
            s = pd.to_numeric(g["hk_ratio_chg"], errors="coerce")
            row["hk_ratio_chg_med"] = float(s.median()) if s.notna().sum() >= 3 else np.nan

        rows.append(row)

    feat = pd.DataFrame(rows).sort_values("trade_date")

    if market_df is not None and not market_df.empty:
        mkt = market_df.copy()
        mkt["trade_date"] = pd.to_datetime(mkt["trade_date"])
        feat = feat.merge(mkt, on="trade_date", how="left")
    else:
        root = Path(__file__).resolve().parent
        idx_path = root / str(cfg.get("index_csv", DEFAULT_CONFIG["index_csv"]))
        idx = _load_index_daily(idx_path)
        if idx is not None:
            feat = feat.merge(idx, on="trade_date", how="left")

    if "index_ret_1d" not in feat.columns:
        feat["index_ret_1d"] = feat.get("ew_ret_1d", np.nan)

    feat["index_ret_1d"] = feat["index_ret_1d"].fillna(feat.get("ew_ret_1d", np.nan))
    win = int(cfg.get("smooth_window", 5))
    dd_lb = int(cfg.get("drawdown_lookback", 20))
    vol_lb = int(cfg.get("vol_lookback", 10))

    if "index_ret_1d" in feat.columns:
        ir = feat["index_ret_1d"].astype(float)
        feat["index_ret_5d"] = ir.rolling(5, min_periods=3).sum()
        feat["index_ret_20d"] = ir.rolling(20, min_periods=8).sum()
        feat["index_vol_10d"] = ir.rolling(vol_lb, min_periods=max(3, vol_lb // 2)).std()
        cum = (1 + ir.fillna(0)).cumprod()
        roll_max = cum.rolling(dd_lb, min_periods=max(3, dd_lb // 2)).max()
        feat["index_drawdown"] = (cum / roll_max - 1.0).clip(-1.0, 0.0)

    if "ew_ret_1d" in feat.columns:
        er = feat["ew_ret_1d"].astype(float)
        feat["ew_vol_10d"] = er.rolling(vol_lb, min_periods=max(3, vol_lb // 2)).std()
        cum_e = (1 + er.fillna(0)).cumprod()
        roll_max_e = cum_e.rolling(dd_lb, min_periods=max(3, dd_lb // 2)).max()
        feat["ew_drawdown"] = (cum_e / roll_max_e - 1.0).clip(-1.0, 0.0)

    parts: list[tuple[float, pd.Series]] = []
    if "index_ret_20d" in feat.columns:
        z = _rolling_zscore(feat["index_ret_20d"].fillna(0), win)
        parts.append((float(cfg["weight_index_trend"]), (z / 2.5).clip(-1, 1).add(1).div(2)))
    if "breadth_up" in feat.columns:
        parts.append((float(cfg["weight_breadth"]), feat["breadth_up"].clip(0, 1)))
    if "index_vol_10d" in feat.columns:
        vz = _rolling_zscore(feat["index_vol_10d"].fillna(feat["index_vol_10d"].median()), win)
        parts.append((float(cfg["weight_vol"]), (1 - (vz / 2.5).clip(-1, 1)).add(1).div(2)))
    if "index_drawdown" in feat.columns:
        dd = feat["index_drawdown"].fillna(0).abs()
        parts.append((float(cfg["weight_drawdown"]), (1 - dd * 5).clip(0, 1)))

    if parts:
        total_w = sum(w for w, _ in parts)
        score = pd.Series(0.0, index=feat.index)
        for w, s in parts:
            score = score + s.fillna(0.5) * (w / total_w)
        feat["macro_risk_score"] = score.clip(0, 1)
    else:
        feat["macro_risk_score"] = 0.5

    trend_parts: list[pd.Series] = []
    if "index_ret_5d" in feat.columns:
        trend_parts.append((feat["index_ret_5d"].fillna(0) > 0).astype(float))
    if "ew_ret_5d" in feat.columns:
        trend_parts.append((feat["ew_ret_5d"].fillna(0) > 0).astype(float))
    if "index_ret_20d" in feat.columns:
        z20 = feat["index_ret_20d"].fillna(0)
        trend_parts.append((z20 > z20.median()).astype(float) if z20.notna().sum() >= 3 else pd.Series(0.5, index=feat.index))
    if trend_parts:
        feat["trend_score"] = pd.concat(trend_parts, axis=1).mean(axis=1).clip(0, 1)
    else:
        feat["trend_score"] = 0.5

    smooth_w = int(cfg.get("smooth_window", 5))
    feat["macro_risk_score_smooth"] = feat["macro_risk_score"].rolling(smooth_w, min_periods=1).mean()
    feat["trend_score_smooth"] = feat["trend_score"].rolling(smooth_w, min_periods=1).mean()

    min_confirm = int(cfg.get("min_confirm_days", 2))
    feat = _apply_regime_hysteresis(feat, cfg, min_confirm)
    return feat


def _apply_regime_hysteresis(
    feat: pd.DataFrame,
    cfg: dict[str, Any],
    min_confirm: int,
) -> pd.DataFrame:
    """连续 min_confirm 日确认后才切换 regime。"""
    out = feat.copy()
    risk_on_th = float(cfg.get("risk_on_threshold", 0.62))
    risk_off_th = float(cfg.get("risk_off_threshold", 0.38))
    trend_th = float(cfg.get("trend_threshold", 0.58))
    mr_th = float(cfg.get("mean_reversion_threshold", 0.42))

    raw_macro: list[str] = []
    raw_trade: list[str] = []
    for _, row in out.iterrows():
        rs = float(row.get("macro_risk_score_smooth", 0.5))
        if rs >= risk_on_th:
            raw_macro.append("risk_on")
        elif rs <= risk_off_th:
            raw_macro.append("risk_off")
        else:
            raw_macro.append("neutral")

        ts = float(row.get("trend_score_smooth", 0.5))
        if ts >= trend_th:
            raw_trade.append("trend")
        elif ts <= mr_th:
            raw_trade.append("mean_reversion_friendly")
        else:
            raw_trade.append("neutral")

    out["macro_regime_flag"] = _confirm_series(raw_macro, min_confirm, default="neutral")
    out["trading_regime"] = _confirm_series(raw_trade, min_confirm, default="neutral")
    return out


def _confirm_series(values: list[str], min_confirm: int, *, default: str) -> list[str]:
    if not values:
        return []
    confirmed = [default] * len(values)
    current = values[0]
    streak = 1
    confirmed[0] = current
    for i in range(1, len(values)):
        if values[i] == current:
            streak += 1
        else:
            current = values[i]
            streak = 1
        if streak >= min_confirm:
            confirmed[i] = current
        else:
            confirmed[i] = confirmed[i - 1]
    return confirmed


def _infer_macro_regime_flag(row: pd.Series, cfg: dict[str, Any]) -> str:
    return str(row.get("macro_regime_flag", "neutral"))


def _infer_trading_regime(row: pd.Series, cfg: dict[str, Any]) -> str:
    return str(row.get("trading_regime", "neutral"))


def _map_portfolio_cap(macro_flag: str, cfg: dict[str, Any]) -> float:
    mapping = {
        "risk_on": float(cfg.get("cap_risk_on", 0.90)),
        "neutral": float(cfg.get("cap_neutral", 0.70)),
        "risk_off": float(cfg.get("cap_risk_off", 0.50)),
    }
    return mapping.get(macro_flag, float(cfg.get("cap_neutral", 0.70)))


def _map_reversal_multiplier(macro_flag: str, trading_regime: str, cfg: dict[str, Any]) -> float:
    """宏观 × 交易 regime → reversal 宏观乘子（0~1）。"""
    if trading_regime == "trend" and macro_flag == "risk_on":
        return float(cfg.get("reversal_trend_risk_on", 0.20))
    if trading_regime == "mean_reversion_friendly" and macro_flag == "risk_off":
        return float(cfg.get("reversal_mean_reversion_risk_off", 0.90))
    if trading_regime == "mean_reversion_friendly":
        return 0.80
    if macro_flag == "risk_off":
        return 0.85
    if trading_regime == "trend":
        return 0.30
    return float(cfg.get("reversal_neutral", 0.50))


def _infer_macro_tags(row: pd.Series, cfg: dict[str, Any]) -> str:
    tags: list[str] = []
    macro = str(row.get("macro_regime_flag", "neutral"))
    trade = str(row.get("trading_regime", "neutral"))
    tags.append(f"macro={macro}")
    tags.append(f"trade={trade}")

    rs = row.get("macro_risk_score_smooth")
    if pd.notna(rs):
        tags.append(f"risk_score={float(rs):.2f}")
    ts = row.get("trend_score_smooth")
    if pd.notna(ts):
        tags.append(f"trend_score={float(ts):.2f}")

    ir20 = row.get("index_ret_20d")
    if pd.notna(ir20):
        tags.append(f"idx20d={float(ir20):+.2%}")
    br = row.get("breadth_up")
    if pd.notna(br):
        tags.append(f"breadth={float(br):.0%}")
    dd = row.get("index_drawdown")
    if pd.notna(dd) and float(dd) < -0.03:
        tags.append("drawdown_warn")

    return ";".join(tags)


def _assign_regime_columns(feat: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    out = feat.copy()
    caps: list[float] = []
    revs: list[float] = []
    tags: list[str] = []
    for _, row in out.iterrows():
        macro = _infer_macro_regime_flag(row, cfg)
        trade = _infer_trading_regime(row, cfg)
        caps.append(_map_portfolio_cap(macro, cfg))
        revs.append(_map_reversal_multiplier(macro, trade, cfg))
        tags.append(_infer_macro_tags(row, cfg))
    out["portfolio_risk_budget_cap"] = caps
    out["reversal_multiplier_macro"] = revs
    out["macro_reason_tags"] = tags
    return out


def build_junjun_macro_regime(
    panel: pd.DataFrame,
    market_df: pd.DataFrame | None = None,
    config: dict | None = None,
) -> pd.DataFrame:
    """
    输入：多日截面股票面板（trade_date + 行情/因子列）。
    输出：追加宏观 regime 审计列；同一 trade_date 内各股取值相同。
    不修改 score_v3 / score_v3_raw。
    """
    cfg = DEFAULT_CONFIG.copy()
    if config:
        cfg.update(config)
    if panel.empty or not cfg.get("enabled", True):
        return panel

    out = panel.copy()
    for col in JUNJUN_OUTPUT_COLS:
        if col == "macro_reason_tags":
            out[col] = ""
        elif col in ("macro_regime_flag", "trading_regime"):
            out[col] = "neutral"
        else:
            out[col] = np.nan

    feat = _build_market_features(panel, market_df, cfg)
    feat = _assign_regime_columns(feat, cfg)

    merge_cols = [
        "trade_date",
        "macro_regime_flag",
        "trading_regime",
        "reversal_multiplier_macro",
        "portfolio_risk_budget_cap",
        "macro_reason_tags",
    ]
    feat_sub = feat[merge_cols].drop_duplicates("trade_date")
    out["trade_date"] = pd.to_datetime(out["trade_date"])
    out = out.drop(columns=[c for c in JUNJUN_OUTPUT_COLS if c in out.columns], errors="ignore")
    out = out.merge(feat_sub, on="trade_date", how="left")

    for col in ("macro_regime_flag", "trading_regime"):
        out[col] = out[col].fillna("neutral")
    out["macro_reason_tags"] = out["macro_reason_tags"].fillna("")
    return out


def apply_reversal_macro_overlay(panel: pd.DataFrame) -> pd.DataFrame:
    """
    在 junjun 宏观列附着后，计算 reversal 乘子 overlay 审计列。
    不重新计算 score_v3；仅暴露 original × macro 的有效乘子。
    """
    try:
        from scoring_config import USE_JUNJUN_MACRO_FOR_REVERSAL
    except ImportError:
        USE_JUNJUN_MACRO_FOR_REVERSAL = False

    out = panel.copy()
    if "score_v3_regime_rev" in out.columns:
        original = pd.to_numeric(out["score_v3_regime_rev"], errors="coerce")
    else:
        original = pd.Series(np.nan, index=out.index, dtype=float)

    if "reversal_multiplier_macro" in out.columns:
        macro = pd.to_numeric(out["reversal_multiplier_macro"], errors="coerce")
    else:
        macro = pd.Series(1.0, index=out.index, dtype=float)

    out["reversal_multiplier_original"] = original
    out["reversal_multiplier_macro"] = macro

    if USE_JUNJUN_MACRO_FOR_REVERSAL and macro.notna().any():
        effective = original * macro
        missing_macro = macro.isna()
        effective = effective.where(~missing_macro, original)
    else:
        effective = original

    out["effective_reversal_multiplier"] = effective
    return out
