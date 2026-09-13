# -*- coding: utf-8 -*-
"""福总 attention / crowding 层（audit-only）。

抽象机构关注度、资金流拥挤度与高低切 rotation 承接信号。
本模块不参与 score_v3 生产打分，仅供审计与实验。
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

FUZONG_OUTPUT_COLS = (
    "attention_score",
    "crowding_score",
    "crowding_flag",
    "institution_flow_proxy",
    "rotation_score",
    "high_low_rotation_flag",
    "fuzong_reason_tags",
)

DEFAULT_FUZONG_CONFIG: dict[str, Any] = {
    "enabled": True,
    "amount_window": 20,
    "attention_min_proxies": 1,
    "weight_amount_pct": 0.25,
    "weight_vol_surge": 0.20,
    "weight_amount_vs_mean": 0.15,
    "weight_main_flow": 0.20,
    "weight_margin_flow": 0.10,
    "weight_rhythm": 0.10,
    "crowding_threshold": 0.80,
    "crowding_min_attention": 0.55,
    "rotation_threshold": 0.65,
    "weight_crowding_attention": 0.40,
    "weight_crowding_position": 0.30,
    "weight_crowding_overext": 0.30,
    "use_institution_flow_proxy": True,
    "high_position_ret_col": "ret_60d",
    "overext_ret_col": "ret_20d",
}


def fuzong_config_from_scoring_config() -> dict[str, Any]:
    try:
        from scoring_config import (
            FUZONG_ATTENTION_LAYER_ENABLED,
            FUZONG_CROWDING_THRESHOLD,
            FUZONG_ROTATION_THRESHOLD,
            FUZONG_USE_INSTITUTION_FLOW_PROXY,
        )
    except ImportError as exc:
        # 2026-09-03 修正：原为静默 return DEFAULT_..._CONFIG.copy()。
        # scoring_config 导入失败（语法错/依赖坏）意味着**整份调过的配置都没生效**，
        # 而各层仍会用默认值跑出看似正常的输出 —— 必须喊出来。
        print(
            f"[fuzong] ⚠️ scoring_config 导入失败（{exc}）→ 回退默认配置，"
            f"你在 scoring_config 里调过的参数**全部未生效**"
        )
        return DEFAULT_FUZONG_CONFIG.copy()

    cfg = DEFAULT_FUZONG_CONFIG.copy()
    cfg["enabled"] = bool(FUZONG_ATTENTION_LAYER_ENABLED)
    cfg["crowding_threshold"] = float(FUZONG_CROWDING_THRESHOLD)
    cfg["rotation_threshold"] = float(FUZONG_ROTATION_THRESHOLD)
    cfg["use_institution_flow_proxy"] = bool(FUZONG_USE_INSTITUTION_FLOW_PROXY)
    return cfg


def _safe_rank_pct(series: pd.Series, *, invert: bool = False) -> pd.Series:
    s = pd.to_numeric(series, errors="coerce")
    if s.notna().sum() < 2:
        return pd.Series(np.nan, index=series.index, dtype=float)
    r = s.rank(pct=True, method="average")
    if invert:
        r = 1.0 - r
    return r


def _weighted_proxy(parts: list[tuple[float, pd.Series]]) -> pd.Series:
    """若干 proxy 加权平均；缺失 proxy 自动降权。"""
    if not parts:
        return pd.Series(dtype=float)
    idx = parts[0][1].index
    total = pd.Series(0.0, index=idx, dtype=float)
    weight_sum = pd.Series(0.0, index=idx, dtype=float)
    for w, s in parts:
        valid = s.notna()
        total = total + s.fillna(0.0) * w
        weight_sum = weight_sum + valid.astype(float) * w
    out = total / weight_sum.replace(0.0, np.nan)
    return out.clip(0.0, 1.0)


def _prepare_panel_features(panel: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    out = panel.copy()
    if "trade_date" in out.columns:
        out["trade_date"] = pd.to_datetime(out["trade_date"])
    if "ts_code" in out.columns:
        out["ts_code"] = out["ts_code"].astype(str)

    if "amount" in out.columns and "ts_code" in out.columns:
        win = int(cfg.get("amount_window", 20))
        g = out.sort_values(["ts_code", "trade_date"]).groupby("ts_code", sort=False)["amount"]
        ma = g.transform(lambda s: pd.to_numeric(s, errors="coerce").rolling(win, min_periods=max(3, win // 2)).mean())
        amt = pd.to_numeric(out["amount"], errors="coerce")
        out["_amount_vs_mean"] = (amt / ma.replace(0, np.nan)).clip(0.0, 10.0)

    if "buy_lg_amount" in out.columns and "sell_lg_amount" in out.columns:
        buy = pd.to_numeric(out["buy_lg_amount"], errors="coerce").fillna(0.0)
        sell = pd.to_numeric(out["sell_lg_amount"], errors="coerce").fillna(0.0)
        out["_main_net_flow"] = buy - sell

    if "rzmre" in out.columns and "ts_code" in out.columns:
        out = out.sort_values(["ts_code", "trade_date"])
        out["_margin_chg"] = out.groupby("ts_code", sort=False)["rzmre"].diff()

    return out


def _build_attention_score(group: pd.DataFrame, cfg: dict[str, Any]) -> pd.Series:
    parts: list[tuple[float, pd.Series]] = []
    if "amount" in group.columns:
        parts.append((float(cfg["weight_amount_pct"]), _safe_rank_pct(group["amount"])))
    if "vol_ratio_5_20" in group.columns:
        parts.append((float(cfg["weight_vol_surge"]), _safe_rank_pct(group["vol_ratio_5_20"])))
    if "_amount_vs_mean" in group.columns:
        parts.append((float(cfg["weight_amount_vs_mean"]), _safe_rank_pct(group["_amount_vs_mean"])))
    if "vol_day_ratio" in group.columns:
        parts.append((0.10, _safe_rank_pct(group["vol_day_ratio"])))
    if "_main_net_flow" in group.columns:
        parts.append((float(cfg["weight_main_flow"]), _safe_rank_pct(group["_main_net_flow"])))
    if "_margin_chg" in group.columns:
        parts.append((float(cfg["weight_margin_flow"]), _safe_rank_pct(group["_margin_chg"])))
    if "volume_rhythm_score" in group.columns:
        parts.append((float(cfg["weight_rhythm"]), _safe_rank_pct(group["volume_rhythm_score"])))
    return _weighted_proxy(parts)


def _build_institution_flow_proxy(
    group: pd.DataFrame,
    attention: pd.Series,
    cfg: dict[str, Any],
) -> pd.Series:
    if not cfg.get("use_institution_flow_proxy", True):
        return attention * 0.5

    parts: list[tuple[float, pd.Series]] = [(0.35, attention)]
    if "amount" in group.columns:
        parts.append((0.25, _safe_rank_pct(group["amount"])))
    if "_main_net_flow" in group.columns:
        parts.append((0.25, _safe_rank_pct(group["_main_net_flow"])))
    if "vol_ratio_5_20" in group.columns:
        calm = _safe_rank_pct(group["vol_ratio_5_20"], invert=True)
        parts.append((0.15, calm))
    return _weighted_proxy(parts)


def _build_high_position(group: pd.DataFrame, cfg: dict[str, Any]) -> pd.Series:
    col = str(cfg.get("high_position_ret_col", "ret_60d"))
    if col in group.columns:
        return _safe_rank_pct(group[col])
    if "bias_ma60" in group.columns:
        return _safe_rank_pct(group["bias_ma60"])
    if "close" in group.columns and "ts_code" in group.columns:
        pos_parts = []
        for _, g in group.groupby("ts_code", sort=False):
            c = pd.to_numeric(g["close"], errors="coerce")
            roll_max = c.rolling(120, min_periods=20).max()
            pos_parts.append(c / roll_max.replace(0, np.nan))
        pos = pd.concat(pos_parts).sort_index()
        return _safe_rank_pct(pos.reindex(group.index))
    return pd.Series(0.5, index=group.index, dtype=float)


def _build_overextension(group: pd.DataFrame, cfg: dict[str, Any]) -> pd.Series:
    parts: list[tuple[float, pd.Series]] = []
    ret_col = str(cfg.get("overext_ret_col", "ret_20d"))
    if ret_col in group.columns:
        parts.append((0.40, _safe_rank_pct(group[ret_col])))
    if "vol_ratio_5_20" in group.columns:
        parts.append((0.30, _safe_rank_pct(group["vol_ratio_5_20"])))
    if "bias_ma20" in group.columns:
        parts.append((0.30, _safe_rank_pct(group["bias_ma20"])))
    if not parts:
        return pd.Series(0.5, index=group.index, dtype=float)
    return _weighted_proxy(parts)


def _build_crowding_score(
    group: pd.DataFrame,
    attention: pd.Series,
    cfg: dict[str, Any],
) -> pd.Series:
    high_pos = _build_high_position(group, cfg)
    overext = _build_overextension(group, cfg)
    w_a = float(cfg["weight_crowding_attention"])
    w_p = float(cfg["weight_crowding_position"])
    w_o = float(cfg["weight_crowding_overext"])
    score = attention * w_a + high_pos * w_p + overext * w_o
    return score.clip(0.0, 1.0)


def _build_rotation_score(
    group: pd.DataFrame,
    attention: pd.Series,
    crowding: pd.Series,
    cfg: dict[str, Any],
) -> pd.Series:
    low_pos = _build_high_position(group, cfg)
    low_pos = 1.0 - low_pos

    sector_strength = pd.Series(0.5, index=group.index, dtype=float)
    if "sector_ret_5d" in group.columns:
        sector_strength = _safe_rank_pct(group["sector_ret_5d"]).fillna(0.5)
    elif "sector_ret_20d" in group.columns:
        sector_strength = _safe_rank_pct(group["sector_ret_20d"]).fillna(0.5)

    att_mid = 1.0 - (attention - 0.55).abs() / 0.45
    att_mid = att_mid.clip(0.0, 1.0)
    low_crowd = 1.0 - crowding

    score = 0.30 * att_mid + 0.25 * low_crowd + 0.25 * low_pos + 0.20 * sector_strength
    return score.clip(0.0, 1.0)


def _infer_fuzong_tags(
    *,
    attention: float,
    crowding: float,
    crowding_flag: bool,
    institution: float,
    rotation: float,
    rotation_flag: bool,
    high_pos: float,
    overext: float,
) -> str:
    tags: list[str] = []
    if attention >= 0.75:
        tags.append("hot_attention")
    elif attention <= 0.35:
        tags.append("quiet_but_accumulating")
    if crowding_flag or crowding >= 0.80:
        tags.append("crowding_risk")
    if high_pos >= 0.75:
        tags.append("high_position")
    if overext >= 0.75:
        tags.append("overextended")
    if institution >= 0.65 and attention >= 0.50:
        tags.append("likely_institutional_flow")
    if rotation_flag or rotation >= 0.65:
        tags.append("rotation_candidate")
    return ";".join(dict.fromkeys(tags))


def _score_cross_section(group: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    out = group.copy()
    attention = _build_attention_score(out, cfg)
    institution = _build_institution_flow_proxy(out, attention, cfg)
    crowding = _build_crowding_score(out, attention, cfg)
    high_pos = _build_high_position(out, cfg)
    overext = _build_overextension(out, cfg)
    rotation = _build_rotation_score(out, attention, crowding, cfg)

    crowd_thr = float(cfg.get("crowding_threshold", 0.80))
    crowd_min_att = float(cfg.get("crowding_min_attention", 0.55))
    rot_thr = float(cfg.get("rotation_threshold", 0.65))

    crowd_flag = (crowding >= crowd_thr) & (attention >= crowd_min_att)
    rot_flag = rotation >= rot_thr

    tags = []
    for i in out.index:
        tags.append(
            _infer_fuzong_tags(
                attention=float(attention.loc[i]) if pd.notna(attention.loc[i]) else 0.0,
                crowding=float(crowding.loc[i]) if pd.notna(crowding.loc[i]) else 0.0,
                crowding_flag=bool(crowd_flag.loc[i]) if pd.notna(crowd_flag.loc[i]) else False,
                institution=float(institution.loc[i]) if pd.notna(institution.loc[i]) else 0.0,
                rotation=float(rotation.loc[i]) if pd.notna(rotation.loc[i]) else 0.0,
                rotation_flag=bool(rot_flag.loc[i]) if pd.notna(rot_flag.loc[i]) else False,
                high_pos=float(high_pos.loc[i]) if pd.notna(high_pos.loc[i]) else 0.0,
                overext=float(overext.loc[i]) if pd.notna(overext.loc[i]) else 0.0,
            )
        )

    out["attention_score"] = attention.round(4)
    out["crowding_score"] = crowding.round(4)
    out["crowding_flag"] = crowd_flag.astype(bool)
    out["institution_flow_proxy"] = institution.round(4)
    out["rotation_score"] = rotation.round(4)
    out["high_low_rotation_flag"] = rot_flag.astype(bool)
    out["fuzong_reason_tags"] = tags
    return out


def build_fuzong_attention_layer(
    df: pd.DataFrame,
    config: dict | None = None,
) -> pd.DataFrame:
    """
    输入：单日或多日截面股票 DataFrame（复用 amount / 量比 / 资金流等现有字段）。
    输出：追加福总 attention/crowding/rotation 审计列，不修改原有列。
    """
    cfg = DEFAULT_FUZONG_CONFIG.copy()
    if config:
        cfg.update(config)
    if df.empty or not cfg.get("enabled", True):
        return df

    work = _prepare_panel_features(df, cfg)
    out = df.copy()
    for col in FUZONG_OUTPUT_COLS:
        if col in ("crowding_flag", "high_low_rotation_flag"):
            out[col] = False
        elif col == "fuzong_reason_tags":
            out[col] = ""
        else:
            out[col] = np.nan

    for _, group in work.groupby("trade_date", sort=False):
        scored = _score_cross_section(group, cfg)
        for col in FUZONG_OUTPUT_COLS:
            out.loc[scored.index, col] = scored[col].values

    out["crowding_flag"] = out["crowding_flag"].astype(bool)
    out["high_low_rotation_flag"] = out["high_low_rotation_flag"].astype(bool)
    return out
