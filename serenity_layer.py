# -*- coding: utf-8 -*-
"""Serenity 结构评分层（audit-only）。

Serenity 思维来源：供应链瓶颈 / 财务质量 / 估值位置 / 护城河与规模。
本模块只输出长期核心池结构标签，不参与 score_v3 或具体交易信号。
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from universe import theme_tags_for
import logging

SERENITY_OUTPUT_COLS = (
    "serenity_bottleneck_score",
    "serenity_tier",
    "serenity_core_eligible",
    "serenity_reason_tags",
)

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "weight_supply": 30.0,
    "weight_financial": 25.0,
    "weight_valuation": 20.0,
    "weight_moat": 25.0,
    "core_score_threshold": 70.0,
    "satellite_score_threshold": 50.0,
    "watch_score_threshold": 35.0,
    "financial_min_for_core": 12.0,
    "ocf_positive_threshold": 0.5,
    "debt_high_threshold": 65.0,
    "price_high_pct": 0.80,
}

_UPSTREAM_KEYWORDS = (
    "半导体设备",
    "L1",
    "衬底",
    "材料",
    "EDA",
    "芯片IP",
    "测试设备",
    "光芯片",
    "隔离器",
    "耦合设备",
    "靶材",
    "电子化学品",
    "CMP",
    "刻蚀",
    "薄膜",
    "清洗",
    "涂胶",
    "真空设备",
    "半导体材料",
    "封装材料",
    "焊接材料",
)

_DOWNSTREAM_KEYWORDS = (
    "光模块",
    "模组",
    "数据中心",
    "AI服务器",
    "消费电子",
    "医药",
    "非主线观察",
    "航空",
    "煤炭",
    "消费",
)

_HIGH_BARRIER_KEYWORDS = (
    "半导体设备",
    "测试设备",
    "EDA",
    "芯片IP",
    "L1",
    "衬底",
    "刻蚀",
    "薄膜",
    "CMP",
    "封装材料",
    "HBM",
)


def serenity_config_from_scoring_config() -> dict[str, Any]:
    """从 scoring_config 读取 Serenity 阈值与开关。"""
    try:
        from scoring_config import (
            SERENITY_CORE_SCORE_THRESHOLD,
            SERENITY_LAYER_ENABLED,
            SERENITY_SATELLITE_SCORE_THRESHOLD,
            SERENITY_WATCH_SCORE_THRESHOLD,
        )
    except ImportError as exc:
        # 2026-09-03 修正：原为静默 return DEFAULT_CONFIG.copy()。
        # 导入失败意味着整份调过的配置都没生效，而本层仍会用默认值跑出看似正常的输出。
        print(
            f"[serenity] ⚠️ scoring_config 导入失败（{exc}）→ 回退默认配置，"
            f"你在 scoring_config 里调过的参数**全部未生效**"
        )
        return DEFAULT_CONFIG.copy()

    cfg = DEFAULT_CONFIG.copy()
    cfg["enabled"] = bool(SERENITY_LAYER_ENABLED)
    cfg["core_score_threshold"] = float(SERENITY_CORE_SCORE_THRESHOLD)
    cfg["satellite_score_threshold"] = float(SERENITY_SATELLITE_SCORE_THRESHOLD)
    cfg["watch_score_threshold"] = float(SERENITY_WATCH_SCORE_THRESHOLD)
    return cfg


def _rank_pct(series: pd.Series, *, invert: bool = False) -> pd.Series:
    s = pd.to_numeric(series, errors="coerce")
    r = s.rank(pct=True, method="average")
    if invert:
        r = 1.0 - r
    return r


def _tags_text(ts_code: str) -> str:
    tags = theme_tags_for(str(ts_code))
    return ";".join(tags) if tags else ""


def _match_any(text: str, keywords: tuple[str, ...]) -> bool:
    return any(k in text for k in keywords)


def _supply_chain_base(text: str) -> tuple[float, str]:
    """返回 0~1 供应链位置分与 supply 标签。"""
    if not text:
        return 0.45, "unknown_chain"
    if _match_any(text, _UPSTREAM_KEYWORDS):
        return 0.85, "upstream"
    if _match_any(text, _DOWNSTREAM_KEYWORDS):
        return 0.25, "downstream"
    return 0.55, "midstream"


def _enrich_serenity_inputs(panel: pd.DataFrame) -> pd.DataFrame:
    """合并 PIT 财务、估值与主题标签。"""
    out = panel.copy()
    out["trade_date"] = pd.to_datetime(out["trade_date"])
    out["ts_code"] = out["ts_code"].astype(str)
    out["_theme_text"] = out["ts_code"].map(_tags_text)

    dates = sorted(out["trade_date"].dropna().unique())
    if not dates:
        return out

    try:
        from analyze_fund_v3_fusion_winrate import build_pit_fundamental_panel, enrich_fundamental_features
        from fund_v3_daily import ensure_fundamental_history
        from v3_factor_slow import ensure_valuation_daily_panel

        hist = enrich_fundamental_features(ensure_fundamental_history())
        pit = build_pit_fundamental_panel(hist, [pd.Timestamp(d) for d in dates])
        if not pit.empty:
            pit["trade_date"] = pd.to_datetime(pit["trade_date"])
            pit["ts_code"] = pit["ts_code"].astype(str)
            fund_cols = [
                c
                for c in (
                    "roe",
                    "grossprofit_margin",
                    "netprofit_margin",
                    "debt_to_assets",
                    "revenue_yoy",
                    "or_yoy",
                    "netprofit_yoy",
                    "ocf_to_profit",
                )
                if c in pit.columns
            ]
            merge_cols = ["trade_date", "ts_code"] + fund_cols
            pit_sub = pit[merge_cols].drop_duplicates(["trade_date", "ts_code"], keep="last")
            out = out.drop(columns=[c for c in fund_cols if c in out.columns], errors="ignore")
            out = out.merge(pit_sub, on=["trade_date", "ts_code"], how="left")

        val = ensure_valuation_daily_panel([pd.Timestamp(d) for d in dates])
        if not val.empty:
            val = val.copy()
            val["trade_date"] = pd.to_datetime(val["trade_date"])
            val["ts_code"] = val["ts_code"].astype(str)
            out = out.drop(columns=[c for c in ("pe_ttm", "ps_ttm") if c in out.columns], errors="ignore")
            out = out.merge(
                val[["trade_date", "ts_code", "pe_ttm", "ps_ttm"]].drop_duplicates(["trade_date", "ts_code"]),
                on=["trade_date", "ts_code"],
                how="left",
            )
    except Exception as exc:
        logging.warning("[SILENT-FAIL] serenity pe_ttm/ps_ttm 合并失败: %s", exc)
        pass

    if "revenue_yoy" not in out.columns and "or_yoy" in out.columns:
        out["revenue_yoy"] = out["or_yoy"]
    return out


def _score_supply(row: pd.Series, cfg: dict[str, Any]) -> tuple[float, list[str]]:
    text = str(row.get("_theme_text") or "")
    base, chain_tag = _supply_chain_base(text)
    tags = [chain_tag]
    bonus = 0.0
    if _match_any(text, _UPSTREAM_KEYWORDS):
        bonus += 0.12
    if _match_any(text, _HIGH_BARRIER_KEYWORDS):
        bonus += 0.08
        tags.append("bottleneck_theme")
    score = min(1.0, base + bonus) * float(cfg["weight_supply"])
    return score, tags


def _score_financial(row: pd.Series, group: pd.DataFrame, cfg: dict[str, Any]) -> tuple[float, list[str]]:
    tags: list[str] = []
    parts: list[float] = []
    weights: list[float] = []

    specs = (
        ("roe", False, 0.20),
        ("grossprofit_margin", False, 0.20),
        ("netprofit_margin", False, 0.15),
        ("revenue_yoy", False, 0.15),
        ("netprofit_yoy", False, 0.10),
        ("debt_to_assets", True, 0.10),
        ("ocf_to_profit", False, 0.10),
    )
    for col, invert, w in specs:
        if col not in group.columns:
            continue
        pct = _rank_pct(group[col], invert=invert)
        val = pct.loc[row.name] if row.name in pct.index else np.nan
        if pd.notna(val):
            parts.append(float(val) * w)
            weights.append(w)

    if not weights:
        return float(cfg["weight_financial"]) * 0.5, tags

    fin_ratio = sum(parts) / sum(weights)
    score = fin_ratio * float(cfg["weight_financial"])

    gm = pd.to_numeric(row.get("grossprofit_margin"), errors="coerce")
    gm_med = pd.to_numeric(group.get("grossprofit_margin"), errors="coerce").median()
    if pd.notna(gm) and pd.notna(gm_med):
        tags.append("high_margin" if gm >= gm_med else "low_margin")

    ocf = pd.to_numeric(row.get("ocf_to_profit"), errors="coerce")
    if pd.notna(ocf):
        if ocf >= float(cfg["ocf_positive_threshold"]):
            tags.append("positive_ocf")
        elif ocf < 0:
            tags.append("negative_ocf")

    debt = pd.to_numeric(row.get("debt_to_assets"), errors="coerce")
    if pd.notna(debt):
        tags.append("low_leverage" if debt <= float(cfg["debt_high_threshold"]) else "high_leverage")

    np_yoy = pd.to_numeric(row.get("netprofit_yoy"), errors="coerce")
    if pd.notna(np_yoy) and np_yoy < 0:
        tags.append("loss_making")

    return score, tags


def _score_valuation(row: pd.Series, group: pd.DataFrame, cfg: dict[str, Any]) -> tuple[float, list[str]]:
    tags: list[str] = []
    parts: list[float] = []
    weights: list[float] = []

    pe = pd.to_numeric(row.get("pe_ttm"), errors="coerce")
    ps = pd.to_numeric(row.get("ps_ttm"), errors="coerce")
    np_yoy = pd.to_numeric(row.get("netprofit_yoy"), errors="coerce")

    if "pe_ttm" in group.columns:
        pe_pct = _rank_pct(1.0 / pd.to_numeric(group["pe_ttm"], errors="coerce").clip(lower=0.5, upper=500))
        parts.append(float(pe_pct.loc[row.name]) * 0.35)
        weights.append(0.35)
    if "ps_ttm" in group.columns:
        ps_pct = _rank_pct(1.0 / pd.to_numeric(group["ps_ttm"], errors="coerce").clip(lower=0.1, upper=100))
        parts.append(float(ps_pct.loc[row.name]) * 0.35)
        weights.append(0.35)

    if pd.notna(pe) and pd.notna(np_yoy) and pe > 0:
        gvs = np_yoy / pe
        if "netprofit_yoy" in group.columns and group["netprofit_yoy"].notna().sum() >= 3:
            g_pct = _rank_pct(
                pd.to_numeric(group["netprofit_yoy"], errors="coerce")
                / pd.to_numeric(group["pe_ttm"], errors="coerce").clip(lower=0.5)
            )
            parts.append(float(g_pct.loc[row.name]) * 0.30)
            weights.append(0.30)

    if not weights:
        base = 0.55
    else:
        base = sum(parts) / sum(weights)

    ret60 = pd.to_numeric(row.get("ret_60d"), errors="coerce")
    if "ret_60d" in group.columns and pd.notna(ret60):
        hot_thr = pd.to_numeric(group["ret_60d"], errors="coerce").quantile(float(cfg["price_high_pct"]))
        growth_med = pd.to_numeric(group.get("netprofit_yoy"), errors="coerce").median()
        if pd.notna(hot_thr) and ret60 >= hot_thr and (pd.isna(np_yoy) or np_yoy < growth_med):
            base -= 0.15
            tags.append("high_valuation")

    score = max(0.0, min(1.0, base)) * float(cfg["weight_valuation"])
    return score, tags


def _score_moat(row: pd.Series, group: pd.DataFrame, cfg: dict[str, Any]) -> tuple[float, list[str]]:
    tags: list[str] = []
    text = str(row.get("_theme_text") or "")

    size_col = "amount" if "amount" in group.columns else None
    if size_col:
        size_pct = _rank_pct(group[size_col])
        size_val = float(size_pct.loc[row.name]) if row.name in size_pct.index else 0.5
    else:
        size_val = 0.5

    base = 0.45 + 0.45 * size_val
    if size_val >= 0.75:
        tags.append("leader_size")
    if _match_any(text, _HIGH_BARRIER_KEYWORDS):
        base += 0.10
        if "bottleneck_theme" not in tags:
            tags.append("high_barrier")

    score = min(1.0, base) * float(cfg["weight_moat"])
    return score, tags


def _assign_tier(
    total: float,
    financial_score: float,
    cfg: dict[str, Any],
) -> tuple[str, bool]:
    core_thr = float(cfg["core_score_threshold"])
    sat_thr = float(cfg["satellite_score_threshold"])
    watch_thr = float(cfg["watch_score_threshold"])
    fin_min = float(cfg["financial_min_for_core"])

    if total >= core_thr and financial_score >= fin_min:
        tier = "core"
    elif total >= sat_thr:
        tier = "satellite"
    elif total >= watch_thr:
        tier = "watch"
    else:
        tier = "trade_only"

    eligible = tier in ("core", "satellite")
    return tier, eligible


def _compose_reason_tags(all_tags: list[str]) -> str:
    seen: list[str] = []
    for t in all_tags:
        if t and t not in seen:
            seen.append(t)
    return ";".join(seen)


def _score_cross_section(group: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    out = group.copy()
    scores: list[float] = []
    tiers: list[str] = []
    elig: list[bool] = []
    reasons: list[str] = []

    for idx, row in out.iterrows():
        s_supply, t_supply = _score_supply(row, cfg)
        s_fin, t_fin = _score_financial(row, out, cfg)
        s_val, t_val = _score_valuation(row, out, cfg)
        s_moat, t_moat = _score_moat(row, out, cfg)
        total = s_supply + s_fin + s_val + s_moat
        tier, eligible = _assign_tier(total, s_fin, cfg)
        tags = _compose_reason_tags(t_supply + t_fin + t_val + t_moat)

        scores.append(round(total, 2))
        tiers.append(tier)
        elig.append(eligible)
        reasons.append(tags)

    out["serenity_bottleneck_score"] = scores
    out["serenity_tier"] = tiers
    out["serenity_core_eligible"] = elig
    out["serenity_reason_tags"] = reasons
    return out


def build_serenity_layer(df: pd.DataFrame, config: dict | None = None) -> pd.DataFrame:
    """
    输入：按单日截面的股票因子/行情 DataFrame（至少包含 ts_code、trade_date）。
    输出：在原 df 基础上追加 Serenity 结构层字段，不修改原有列。
    """
    cfg = DEFAULT_CONFIG.copy()
    if config:
        cfg.update(config)

    if df.empty or not cfg.get("enabled", True):
        return df

    work = _enrich_serenity_inputs(df)
    out = df.copy()
    for col in SERENITY_OUTPUT_COLS:
        if col == "serenity_core_eligible":
            out[col] = False
        elif col == "serenity_tier":
            out[col] = "trade_only"
        elif col == "serenity_reason_tags":
            out[col] = ""
        else:
            out[col] = np.nan

    for _, group in work.groupby("trade_date", sort=False):
        scored = _score_cross_section(group, cfg)
        for col in SERENITY_OUTPUT_COLS:
            out.loc[scored.index, col] = scored[col].values

    out["serenity_core_eligible"] = out["serenity_core_eligible"].astype(bool)
    return out
