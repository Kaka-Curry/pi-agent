# -*- coding: utf-8 -*-
"""评分校验 / 输入因子断言 / v1v2 对比。"""
from __future__ import annotations

from scoring_common import *  # noqa: F401,F403
from scoring_common import (  # noqa: F401
    _SCORE_WEIGHTS_JSON,
    _PULLBACK_BANDS,
    _apply_weights_override,
    _coerce_bool_column,
    _experiment_short_momentum_rank,
    _finalize_score_dtypes,
    _warn_weight_fallback,
    _rolling_self_pct_rank,
    resolve_rank_eligible_col
)
from scoring_panel import *  # noqa: F401,F403
from scoring_v2weights import *  # noqa: F401,F403
def validate_score_v2(df: pd.DataFrame, *, label: str = "score_v2") -> None:
    if "score_v2" not in df.columns:
        print(f"[{label}] 无 score_v2 列，跳过校验")
        return

    print(f"\n--- v2 评分校验 ({label}) ---")
    if "trade_date" in df.columns and "score_eligible_new" in df.columns:
        counts = df.groupby("trade_date")["score_eligible_new"].sum()
        print(f"每日可评分数量: min={counts.min():.0f}, max={counts.max():.0f}, mean={counts.mean():.1f}")

    eligible = df[df["score_eligible_new"].astype(bool)]
    s = eligible["score_v2"].dropna()
    if len(s):
        print(f"score_v2 范围: [{s.min():.4f}, {s.max():.4f}]")
    if not scoring_config.V2_PULLBACK_IN_CORE:
        print(
            f"回踩模式: 附加分 weight={get_pullback_bonus_weight():.2f} "
            f"(主得分= trend+vol+ram)"
        )
        if "score_v2_core" in eligible.columns:
            sc = eligible["score_v2_core"].dropna()
            if len(sc):
                print(f"score_v2_core 范围: [{sc.min():.4f}, {sc.max():.4f}]")
    cfg = get_cta_blend_config()
    if cfg["enabled"] and "cta_sharpe" in df.columns:
        el = df[df["score_eligible_new"].astype(bool)] if "score_eligible_new" in df.columns else eligible
        n_cta = int(el["cta_sharpe"].notna().sum()) if len(el) else 0
        print(
            f"CTA 融合: weight={cfg['blend_weight']:.0%} sharpe_min={cfg['sharpe_min']} "
            f"| 有CTA {n_cta}/{len(el)}"
        )
        if "score_eligible_rank" in df.columns:
            print(f"可进Top10排序池: {int(df['score_eligible_rank'].sum())} 只")
        if "score_v2_factor" in eligible.columns:
            print(
                f"score_v2_factor 范围: [{eligible['score_v2_factor'].min():.4f}, {eligible['score_v2_factor'].max():.4f}]"
            )


    if "rank_today_v2" in eligible.columns and "trade_date" in df.columns:
        dt = eligible["trade_date"].iloc[0]
        g = eligible[eligible["trade_date"] == dt]
        ranks = g["rank_today_v2"].dropna().astype(int)
        if len(ranks):
            expected = set(range(1, len(ranks) + 1))
            if set(ranks) != expected:
                print(f"  警告 {dt}: rank_today_v2 非 1..N 连续唯一")

    pb = eligible["score_pullback_20"].dropna()
    if len(pb):
        n_unique = pb.nunique()
        mode = (V2_PULLBACK_SCORING_MODE or "discrete").strip().lower()
        if mode == "discrete":
            allowed = {0.0, 0.6, 1.0}
            bad = {round(float(x), 1) for x in pb.unique()} - allowed
            if bad:
                print(f"  警告 score_pullback_20 非预期档位: {bad}")
        elif n_unique < 5:
            print(f"  警告 score_pullback_20 连续分档过少 unique={n_unique}")

    ram = eligible["score_ram_60"].dropna()
    if len(ram) and (ram < 0).any():
        print(f"  警告 score_ram_60 存在负值 min={ram.min()}")
    print("--- 校验结束 ---\n")


def validate_score_v3(df: pd.DataFrame, *, label: str = "score_v3") -> None:
    if V3_SCORE_COL not in df.columns:
        print(f"[{label}] 无 {V3_SCORE_COL} 列，跳过校验")
        return

    print(f"\n--- v3 评分校验 ({label}) ---")
    eligible = df[df["score_eligible_new"].astype(bool)] if "score_eligible_new" in df.columns else df
    s = eligible[V3_SCORE_COL].dropna()
    if len(s):
        print(f"{V3_SCORE_COL} 范围: [{s.min():.4f}, {s.max():.4f}]")
    if "score_v3_base" in eligible.columns:
        sb = eligible["score_v3_base"].dropna()
        if len(sb):
            print(f"score_v3_base 范围: [{sb.min():.4f}, {sb.max():.4f}]")
    for col in ("score_v3_launch", "score_v3_reversal", "score_v3_rhythm", "score_v3_1d"):
        if col in eligible.columns:
            ssub = eligible[col].dropna()
            if len(ssub):
                print(f"{col} 范围: [{ssub.min():.4f}, {ssub.max():.4f}]")
    if V3_CTA_BLEND_ENABLED:
        cfg = get_cta_blend_config()
        if cfg["enabled"]:
            print(f"v3 CTA 融合: weight={cfg['blend_weight']:.0%} (与 v2 同口径)")
    if V3_RANK_COL in eligible.columns and "trade_date" in df.columns:
        dt = eligible["trade_date"].iloc[0]
        g = eligible[eligible["trade_date"] == dt]
        ranks = g[V3_RANK_COL].dropna().astype(int)
        if len(ranks):
            expected = set(range(1, len(ranks) + 1))
            if set(ranks) != expected:
                print(f"  警告 {dt}: {V3_RANK_COL} 非 1..N 连续唯一")
    print("--- v3 校验结束 ---\n")


def assert_v2_input_factors(df: pd.DataFrame) -> None:
    """确认因子表已包含 v2 所需原始字段。"""
    missing = [c for c in V2_REQUIRED_FACTORS if c not in df.columns]
    if missing:
        raise ValueError(
            "缺少 v2 因子列，请先运行 script_0a_calculate_factors.py: " + ", ".join(missing)
        )


def compare_topn_v1_v2(df_scored: pd.DataFrame, n: int = 10) -> dict:
    """信号层 v1/v2 TopN 重合（归档用，见 archive/v1/signal_v1_baseline.py）。"""
    top_v1 = top_n_eligible(df_scored, n, LEGACY_SCORE_COL, LEGACY_ELIGIBLE_COL)
    top_v2 = top_n_eligible(df_scored, n, PRIMARY_SCORE_COL, PRIMARY_ELIGIBLE_COL)
    codes_v1 = top_v1["ts_code"].tolist()
    codes_v2 = top_v2["ts_code"].tolist()
    s1, s2 = set(codes_v1), set(codes_v2)
    overlap = s1 & s2
    return {
        "n": n,
        "primary_score_col": PRIMARY_SCORE_COL,
        "v1_codes": codes_v1,
        "v2_codes": codes_v2,
        "overlap_codes": sorted(overlap),
        "overlap_count": len(overlap),
        "overlap_ratio": len(overlap) / n if n else 0.0,
        "v1_only": sorted(s1 - s2),
        "v2_only": sorted(s2 - s1),
    }


def format_compare_topn_summary(info: dict) -> str:
    lines = [
        f"主评分列: `{info['primary_score_col']}`",
        f"Top{info['n']} 重合: {info['overlap_count']}/{info['n']} ({info['overlap_ratio']:.0%})",
    ]
    if info.get("v1_only"):
        lines.append("仅 v1: " + ", ".join(info["v1_only"]))
    if info.get("v2_only"):
        lines.append("仅 v2: " + ", ".join(info["v2_only"]))
    return "\n".join(lines)
