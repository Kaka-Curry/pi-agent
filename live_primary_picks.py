# -*- coding: utf-8 -*-
"""
Live PRIMARY 选股共用路径：signal_demo 与 paper_ab baseline 必须走同一入口。

流程：soft risk-off →（可选）拦高 ret_60 惯性 → tech TopN。
fund_v3 短线过滤默认关闭（FUND_V3_SHORT_FILTER_ENABLED=False，审计附着另见 signal_demo）。

调用方：
  - signal_demo.py（执行 Top 段）
  - feedback/paper_ab_engine.py（baseline pick / _score_day 准备）
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import pandas as pd

from fund_v3_daily import ShortTermFundV3Config, select_short_term_topn
from scoring import top_n_eligible
from scoring_config import (
    FUND_V3_SHORT_FILTER_ENABLED,
    FUND_V3_SHORT_TOP_N,
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
    V3_RANK_COL,
)
from soft_risk_off import (
    SoftRiskOffDecision,
    apply_high_ret60_inertia_block,
    evaluate_soft_risk_off,
)


@dataclass
class LivePickResult:
    top: pd.DataFrame
    tech_baseline: pd.DataFrame
    risk: SoftRiskOffDecision
    selection_mode: str


# ── 换手滞回（carry hysteresis）────────────────────────────────────────
# 依据：500 天**真实选股管线**重放（backfill_recommendations.py --carry-bonus，
# 加成后进 select_live_execution_topn，不复制选股逻辑）：
#   δ=0.03 → 换手 62.8%→56.0%，毛超额不变，净收益全部来自省下的成本，
#            T+10 留一法过闸 +8.4bp/期；
#   δ=0.06 → 毛超额开始下降 → 0.03 是安全区顶部，不要再往上调。
# 开启条件已满足（2026-09-05 verify_carry_hysteresis.py --start 2026-08-01）：
#   T0a 最近 5 日回测链 == live 链（5/5 逐日 Top10 完全相同）
#   T1  换手 72.4% → 58.4%
#   T2  毛超额 173.3 → 216.2 bp/期，净效应 +48.5 bp/期
# 2026-10-04：滞回 +0.03 不再改生产分。回滚把常量改回 True。
CARRY_BONUS_ENABLED = False
CARRY_BONUS_VALUE = 0.03
CARRY_MAX_STALE_DAYS = 5      # 昨日推荐距今超过 N 个自然日 → 视为断更，不加成
RECO_LOG_PATH = os.path.join("output", "reco_performance_log.csv")


def load_prev_picks(as_of, log_path: str = RECO_LOG_PATH) -> tuple[set, str | None]:
    """取**严格早于** as_of 的最近一次推荐的股票集合。

    返回 (codes, prev_date_str)。找不到就返回 (空集, None) 并**打印告警**——
    沉默的空集会让滞回静默失效，且与「昨日真的没推荐」无法区分（铁律 1）。

    严格早于是硬性要求：若用 <= as_of，同一天重跑两次就会拿当天自己的
    产出当昨日持仓，滞回自我强化（越跑越不换手）。
    """
    try:
        d = pd.read_csv(log_path, dtype={"reco_date": str})
    except FileNotFoundError:
        print(f"⚠️ [滞回] 找不到推荐日志 {log_path} → 本次不加成（滞回静默失效）")
        return set(), None
    except Exception as e:
        print(f"⚠️ [滞回] 读取 {log_path} 失败 {type(e).__name__}: {e} → 本次不加成")
        return set(), None

    if d.empty or "reco_date" not in d.columns or "ts_code" not in d.columns:
        print(f"⚠️ [滞回] {log_path} 为空或缺列 → 本次不加成")
        return set(), None

    d = d.dropna(subset=["reco_date"])
    if d.empty:
        print(f"⚠️ [滞回] {log_path} 无有效 reco_date → 本次不加成")
        return set(), None

    dts = pd.to_datetime(d["reco_date"], errors="coerce")
    d = d.assign(_dt=dts).dropna(subset=["_dt"])
    asof_ts = pd.Timestamp(as_of).normalize()
    past = d[d["_dt"].dt.normalize() < asof_ts]
    if past.empty:
        print(f"⚠️ [滞回] 无早于 {asof_ts.date()} 的推荐记录 → 本次不加成（首日属正常）")
        return set(), None

    prev_dt = past["_dt"].max().normalize()
    gap = (asof_ts - prev_dt).days
    if gap > CARRY_MAX_STALE_DAYS:
        print(f"⚠️ [滞回] 最近推荐日 {prev_dt.date()} 距 {asof_ts.date()} 已 {gap} 天 "
              f"> {CARRY_MAX_STALE_DAYS} → 判定断更，本次不加成")
        return set(), None

    codes = set(past[past["_dt"].dt.normalize() == prev_dt]["ts_code"].dropna())
    if not codes:
        print(f"⚠️ [滞回] {prev_dt.date()} 推荐的 ts_code 全为空 → 本次不加成")
        return set(), None
    return codes, prev_dt.strftime("%Y-%m-%d")


def apply_carry_hysteresis(df_scored: pd.DataFrame, prev_codes: set,
                           bonus: float = CARRY_BONUS_VALUE) -> pd.DataFrame:
    """给昨日已推荐的票在主分 score_v4 上加绝对值，压低换手。

    只改 PRIMARY_SCORE_COL（score_v4）—— 选股链的其余部分（inertia block、
    基本面底部过滤、连续额度排序）全部走真实实现。
    """
    if not bonus or not prev_codes:
        return df_scored
    if PRIMARY_SCORE_COL not in df_scored.columns:
        print(f"⚠️ [滞回] df_scored 无 {PRIMARY_SCORE_COL} 列 → 跳过加成")
        return df_scored
    m = df_scored["ts_code"].isin(prev_codes)
    if "v3_lead_chase" in df_scored.columns:
        m = m & ~df_scored["v3_lead_chase"].fillna(False).astype(bool)
    n_hit = int(m.sum())
    if n_hit == 0:
        # 昨日推荐的票今天全不在池内 —— 可能是池子变了，也可能日期口径错了
        print(f"⚠️ [滞回] 昨日 {len(prev_codes)} 只推荐票无一命中今日池 → "
              f"加成未生效，请核对日期口径")
        return df_scored
    out = df_scored.copy()
    out["carry_bonus"] = 0.0
    out.loc[m, "carry_bonus"] = float(bonus)
    out.loc[m, PRIMARY_SCORE_COL] = out.loc[m, PRIMARY_SCORE_COL] + float(bonus)
    print(f"   [滞回] 昨日 {len(prev_codes)} 只中命中 {n_hit} 只，"
          f"{PRIMARY_SCORE_COL} +{bonus}（已在 carry_bonus 列留痕）")
    return out


def _pool_for_picks(df_scored: pd.DataFrame, risk: SoftRiskOffDecision) -> pd.DataFrame:
    pool = df_scored
    if risk.block_high_ret60_inertia:
        pool = apply_high_ret60_inertia_block(pool)
    return pool


def select_live_execution_topn(
    df_scored: pd.DataFrame,
    prices: pd.DataFrame,
    as_of: pd.Timestamp | str,
    *,
    default_top_n: int = FUND_V3_SHORT_TOP_N,
    use_fund_v3: bool | None = None,
    soft_risk_off: bool | None = None,
) -> LivePickResult:
    """
    与 signal_demo 执行 Top 一致：soft risk-off + 技术 Top / fund_v3 过滤。

    use_fund_v3=None 时跟随 FUND_V3_SHORT_FILTER_ENABLED 与数据可用性；
    soft 日 prefer_tech=True 时强制走技术 Top。
    """
    risk = evaluate_soft_risk_off(
        prices,
        as_of,
        df_scored=df_scored,
        default_top_n=default_top_n,
        enabled=soft_risk_off,
    )
    if "v3_stage_tag" not in df_scored.columns:
        from v3_stage import apply_cont_quota_ranks, apply_v32_stage_overlay, attach_sector_momentum_blend

        from scoring_config import V3_OVERLAY_MUTATES_SCORE

        df_scored = apply_v32_stage_overlay(df_scored, prices, as_of)
        if V3_OVERLAY_MUTATES_SCORE:
            df_scored = attach_sector_momentum_blend(df_scored)
        df_scored = apply_cont_quota_ranks(df_scored)
    if risk.skip_new_entries or risk.top_n <= 0:
        empty = df_scored.iloc[0:0].copy()
        empty["selection_mode"] = "soft_risk_off_skip"
        empty["soft_risk_off_severity"] = risk.severity
        return LivePickResult(
            top=empty,
            tech_baseline=empty,
            risk=risk,
            selection_mode="soft_risk_off_skip",
        )

    pool = _pool_for_picks(df_scored, risk)
    n = int(risk.top_n)
    from scoring import resolve_rank_eligible_col
    from trade_filters import apply_short_trade_pool
    from v3_stage import apply_cont_quota_ranks

    elig_col = resolve_rank_eligible_col(pool)
    ranked = apply_short_trade_pool(pool, elig_col)
    ranked = apply_cont_quota_ranks(
        ranked, score_col=PRIMARY_SCORE_COL, rank_col=PRIMARY_RANK_COL
    )
    rank_col = PRIMARY_RANK_COL
    if rank_col in ranked.columns and ranked[rank_col].notna().any():
        tech = ranked.sort_values(rank_col, ascending=True).head(n).copy()
    else:
        tech = top_n_eligible(pool, n, score_col=PRIMARY_SCORE_COL)
    tech = tech.copy()
    tech["selection_mode"] = "tech_baseline"
    tech["soft_risk_off_severity"] = risk.severity

    if risk.prefer_tech:
        tech["selection_mode"] = "tech_soft_risk_off"
        return LivePickResult(
            top=tech,
            tech_baseline=tech,
            risk=risk,
            selection_mode="tech_soft_risk_off",
        )

    fund_on = FUND_V3_SHORT_FILTER_ENABLED if use_fund_v3 is None else bool(use_fund_v3)
    has_fund = (
        fund_on
        and "fundamental_score_v3" in pool.columns
        and pool["fundamental_score_v3"].notna().sum() >= max(n, 3)
    )
    if not has_fund:
        return LivePickResult(
            top=tech,
            tech_baseline=tech,
            risk=risk,
            selection_mode="tech_baseline",
        )

    cfg = ShortTermFundV3Config(
        top_n=n,
        filter_bottom_pct=float(risk.fund_filter_bottom_pct),
    )
    top = select_short_term_topn(pool, cfg=cfg)
    if len(top) < n:
        top = tech.copy()
        top["selection_mode"] = "tech_baseline_fallback"
    else:
        top = top.copy()
        top["selection_mode"] = "tech_v3_filter"
    top["soft_risk_off_severity"] = risk.severity
    mode = str(top["selection_mode"].iloc[0]) if len(top) else "tech_v3_filter"
    return LivePickResult(top=top, tech_baseline=tech, risk=risk, selection_mode=mode)


def attach_pool_rank(df_top: pd.DataFrame, df_scored: pd.DataFrame) -> pd.DataFrame:
    """给发出榜补 `rank_pool_v4` / `rank_pool_primary` / legacy `rank_pool_v3`。

    背景（2026-09-15 实测）：**同一个列名 `rank_today_v3` 在两个产物里语义不同** ——
      · `signal_demo_all.csv` → **全池 1..N**（193 只里的名次）
      · `signal_demo_top10.csv` → **过闸重排后的发出序 1..10**
        （`select_live_execution_topn` 里对**已过滤的子池**又跑了一次
         `apply_cont_quota_ranks`，名次被重新编号）
    实测 9/15 的 10 只里**只有 4 只两值相同**：广钢气体 7 vs **57**、中国巨石 8 vs **13**。
    ⇒ 任何跨这两张表的 join / 比对都会**静默出错**（不报错、数值看着也合理）。

    修法：主排名列已统一为 `rank_today_v4`；发出榜保留重排后的发出序，
    并额外给出 `rank_pool_v4`（v4 全池名次）、`rank_pool_primary`（同 v4）和
    `rank_pool_v3`（v3.7 legacy 全池名次）。
    """
    if df_top is None or len(df_top) == 0 or "ts_code" not in getattr(df_top, "columns", []):
        return df_top
    if df_scored is None or "ts_code" not in getattr(df_scored, "columns", []):
        return df_top
    if PRIMARY_RANK_COL not in df_scored.columns:
        return df_top
    dedup = df_scored.drop_duplicates("ts_code").set_index("ts_code")
    out = df_top.copy()
    out["rank_pool_v4"] = out["ts_code"].map(dedup[PRIMARY_RANK_COL])
    out["rank_pool_primary"] = out["rank_pool_v4"]
    if V3_RANK_COL in dedup.columns:
        out["rank_pool_v3"] = out["ts_code"].map(dedup[V3_RANK_COL])
    else:
        out["rank_pool_v3"] = out["rank_pool_v4"]  # legacy fallback only
    return out


def prepare_scored_snapshot(
    prices: pd.DataFrame,
    as_of: pd.Timestamp,
    df_day: pd.DataFrame,
) -> pd.DataFrame:
    """paper/live 共用：节奏列 + 市场姿态（影响 V2 权重 → v3）。"""
    from scoring import set_market_stance
    from volume_factors import attach_volume_rhythm_snapshot

    del as_of  # snap 已含 trade_date；保留参数便于调用方对称
    snap = attach_volume_rhythm_snapshot(prices, df_day.copy())
    set_market_stance(snap)
    return snap
