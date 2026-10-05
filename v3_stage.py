# -*- coding: utf-8 -*-
"""v3.2 阶段分 + CONT 配额 + v3.3/v3.4 板块动量 5%（v3.4 数学不变）。

CONT：10 日已涨、价仍低于 MA60、距 120 日高仍深 → 填坑中继（腾景型）。
刚站上 MA60（0～+10%）另加一档。配额保证 CONT 能进 live Top10。
调用：scoring.apply_live_primary_overlays、top_n_eligible、signal_demo、live_primary_picks。
"""
from __future__ import annotations

import pandas as pd

from scoring_config import (
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
    V3_CONT_QUOTA_ENABLED,
    V3_CONT_QUOTA_N,
    V3_LEAD_QUOTA_ENABLED,
    V3_LEAD_QUOTA_N,
    SOFT_RISK_OFF_TOP_N_DEFCON3,
    V3_REBOUND_SKIP_RET5_MEDIAN,
    V3_REBOUND_SKIP_WHEN_BULL,
    V3_SECTOR_MOMENTUM_COL,
    V3_SECTOR_MOMENTUM_LIVE_ENABLED,
    V3_SECTOR_MOMENTUM_W,
    V3_OVERLAY_MUTATES_SCORE,
    V3_STAGE_CONT_BONUS,
    V3_STAGE_CONT_DD120,
    V3_STAGE_CONT_RET10,
    V3_STAGE_ENABLED,
    V3_STAGE_MA60_CROSS_BONUS,
)
import logging


def compute_dd120(
    prices: pd.DataFrame,
    asof: pd.Timestamp | str,
    *,
    window: int = 120,
) -> pd.Series:
    """ts_code → 收盘相对近 window 日收盘高点的回撤（负数）。"""
    if prices is None or prices.empty or "ts_code" not in prices.columns:
        return pd.Series(dtype=float)
    hist = prices.copy()
    hist["trade_date"] = pd.to_datetime(hist["trade_date"])
    cut = pd.Timestamp(asof)
    hist = hist.loc[hist["trade_date"] <= cut, ["ts_code", "trade_date", "close"]]
    if hist.empty:
        return pd.Series(dtype=float)
    hist["ts_code"] = hist["ts_code"].astype(str).str.strip().str.upper()
    hist = hist.sort_values(["ts_code", "trade_date"])
    tail = hist.groupby("ts_code", sort=False).tail(int(window))
    peak = tail.groupby("ts_code")["close"].max()
    last = hist.groupby("ts_code").tail(1).set_index("ts_code")["close"]
    aligned = last.reindex(peak.index)
    out = aligned / peak - 1.0
    return pd.to_numeric(out, errors="coerce")


def tag_stage_flags(day_df: pd.DataFrame, dd120: pd.Series) -> pd.DataFrame:
    """给当日截面打 CONT / MA60_CROSS 标签。"""
    out = day_df.copy()
    codes = out["ts_code"].astype(str).str.strip().str.upper()
    close = pd.to_numeric(out.get("close"), errors="coerce")
    ma60 = pd.to_numeric(out.get("ma60"), errors="coerce")
    r10 = pd.to_numeric(out.get("ret_10d"), errors="coerce")
    dd = codes.map(dd120) if isinstance(dd120, pd.Series) else pd.Series(pd.NA, index=out.index)

    running = r10 >= float(V3_STAGE_CONT_RET10)
    below_ma60 = close.notna() & ma60.notna() & (close < ma60)
    deep = pd.to_numeric(dd, errors="coerce") <= float(V3_STAGE_CONT_DD120)
    cont = running & below_ma60 & deep

    cross = (
        running
        & close.notna()
        & ma60.notna()
        & (close >= ma60)
        & (close < ma60 * 1.10)
    )
    tag = pd.Series("", index=out.index, dtype=object)
    tag.loc[cont.fillna(False)] = "CONT"
    tag.loc[cross.fillna(False) & ~cont.fillna(False)] = "MA60_CROSS"
    out["v3_stage_cont"] = cont.fillna(False).astype(int)
    out["v3_stage_ma60_cross"] = cross.fillna(False).astype(int)
    out["v3_dd120"] = pd.to_numeric(dd, errors="coerce")
    out["v3_stage_tag"] = tag
    return out


def apply_stage_bonus(df: pd.DataFrame, *, score_col: str = PRIMARY_SCORE_COL) -> pd.DataFrame:
    """CONT 加分只给配额席（默认 3 只），避免中继日 50+ 只 CONT 把趋势席挤掉。"""
    out = df.copy()
    bonus = pd.Series(0.0, index=out.index, dtype=float)
    cont = out.get("v3_stage_cont", pd.Series(0, index=out.index)).astype(int).eq(1)
    cross = out.get("v3_stage_ma60_cross", pd.Series(0, index=out.index)).astype(int).eq(1)
    cap = int(V3_CONT_QUOTA_N) if V3_CONT_QUOTA_ENABLED else 0
    if cap > 0 and score_col in out.columns and cont.any():
        sc = pd.to_numeric(out.loc[cont, score_col], errors="coerce")
        top_cont = sc.sort_values(ascending=False).head(cap).index
        bonus.loc[top_cont] = float(V3_STAGE_CONT_BONUS)
    elif cont.any():
        bonus.loc[cont] = float(V3_STAGE_CONT_BONUS)
    bonus.loc[cross & ~cont] = float(V3_STAGE_MA60_CROSS_BONUS)
    out["score_v3_stage"] = bonus
    if score_col not in out.columns:
        return out
    base = pd.to_numeric(out[score_col], errors="coerce")
    out[score_col] = (base + bonus).clip(lower=0.0, upper=1.0)
    return out


def apply_cont_quota_ranks(
    df: pd.DataFrame,
    *,
    score_col: str = PRIMARY_SCORE_COL,
    rank_col: str = PRIMARY_RANK_COL,
    eligible_col: str = PRIMARY_ELIGIBLE_COL,
    n_cont: int | None = None,
) -> pd.DataFrame:
    """按分数排序；形态/洗盘/CONT 席**不进第 1**，但会挤进「受保护窗」内。

    ⚠️ 2026-09-15 校准（原文案「只补进发出末席」**不准确**，实测不符）：
      保送席被插进的不是整条发出的末席，而是一个**受保护窗**
      `emit_floor = max(SOFT_RISK_OFF_TOP_N_DEFCON3, lead_n + cap, 1)`（当前 = max(7, 2+3, 1) = **7**）。
      做法：`window = 分数序[:emit_floor]` → 把 `reserved` 里不在窗内的席**从窗尾挤掉一个、补进一个**
      ⇒ 保送席最终落在 `window` 的**尾部**，也就是 `head(n)`（n=10）发出的 **第 6~7 席**，不是第 8~10 席。
      实测 2026-09-15：摩尔线程-U（score_v3 **0.4253**，池内 57 名）落 #6、广钢气体（0.5091）落 #7，
      把中国巨石（**0.6854**）从第 5 挤到 **#8** ⇒ 发出 Top10 与 `score_v3` 降序**不单调**（这是设计使然，不是 bug）。

    ⇒ 读 Top10 时**不要假设按 score_v3 单调**；唯一的排序权威是 `rank_today_v3`。
    ⇒ 若要让保送席真落到发出末席（第 8~10 席），须把 `emit_floor` 改为下发条数 n（行为变更，
      会改动未来所有发出顺序 ⇒ 须单独裁决 + 冻结基线，见铁律 91）。
    """
    out = df.copy()
    if not V3_OVERLAY_MUTATES_SCORE:
        if score_col in out.columns:
            out[rank_col] = pd.to_numeric(out[score_col], errors="coerce").rank(
                ascending=False, method="first"
            )
        return out
    cap = int(V3_CONT_QUOTA_N if n_cont is None else n_cont)
    lead_n = int(V3_LEAD_QUOTA_N) if V3_LEAD_QUOTA_ENABLED else 0
    use_cont = bool(V3_CONT_QUOTA_ENABLED) and cap > 0
    if (not use_cont and lead_n <= 0) or score_col not in out.columns:
        if score_col in out.columns:
            out[rank_col] = pd.to_numeric(out[score_col], errors="coerce").rank(
                ascending=False, method="first"
            )
        return out

    if eligible_col in out.columns:
        elig = out[eligible_col].astype(bool)
    else:
        elig = pd.Series(True, index=out.index)
    work = out.loc[elig].copy()
    work["_sc"] = pd.to_numeric(work[score_col], errors="coerce")
    work = work.loc[work["_sc"].notna()]
    if work.empty:
        return out

    reserved: list = []
    lead_setup = (
        work["v3_lead_setup"].astype(bool)
        if "v3_lead_setup" in work.columns
        else pd.Series(False, index=work.index)
    )
    washout = (
        work["v3_washout_setup"].astype(bool)
        if "v3_washout_setup" in work.columns
        else pd.Series(False, index=work.index)
    )
    if lead_n > 0:
        wash_depth = (
            pd.to_numeric(work["ret_20d"], errors="coerce")
            if "ret_20d" in work.columns
            else pd.Series(pd.NA, index=work.index, dtype="Float64")
        )
        if "ret_5d" in work.columns:
            wash_depth = wash_depth.combine(
                pd.to_numeric(work["ret_5d"], errors="coerce"),
                lambda a, b: a if pd.isna(b) else (b if pd.isna(a) else min(a, b)),
            )
        work["_wash_depth"] = wash_depth
        n_wash = 1 if bool(lead_setup.any()) and bool(washout.any()) else lead_n
        if bool(washout.any()):
            reserved.extend(
                list(
                    work.loc[washout]
                    .sort_values(["_wash_depth", "_sc"], ascending=[True, False])
                    .head(min(n_wash, lead_n))
                    .index
                )
            )
        remain = lead_n - len(reserved)
        if remain > 0 and bool(lead_setup.any()):
            reserved.extend(
                list(
                    work.loc[lead_setup]
                    .drop(index=reserved, errors="ignore")
                    .sort_values("_sc", ascending=False)
                    .head(remain)
                    .index
                )
            )
        work = work.drop(columns=["_wash_depth"], errors="ignore")
    cont_flag = work.get("v3_stage_cont", pd.Series(0, index=work.index)).astype(int).eq(1)
    if use_cont:
        reserved.extend(
            list(
                work.loc[cont_flag]
                .drop(index=reserved, errors="ignore")
                .sort_values("_sc", ascending=False)
                .head(cap)
                .index
            )
        )
    chase_flag = (
        work["v3_lead_chase"].astype(bool)
        if "v3_lead_chase" in work.columns
        else pd.Series(False, index=work.index)
    )
    work["_chase"] = chase_flag.reindex(work.index).fillna(False).astype(int)
    score_order = list(work.sort_values(["_chase", "_sc"], ascending=[True, False]).index)
    emit_floor = max(int(SOFT_RISK_OFF_TOP_N_DEFCON3), int(lead_n) + int(cap if use_cont else 0), 1)
    window = list(score_order[:emit_floor])
    in_window = set(window)
    need_seat = [i for i in reserved if i not in in_window]
    if need_seat:
        evict = [i for i in reversed(window) if i not in reserved]
        for r, e in zip(need_seat, evict):
            window.remove(e)
            window.append(r)
    rest = [i for i in score_order if i not in window]
    ordered = window + rest
    ranks = pd.Series(range(1, len(ordered) + 1), index=ordered, dtype=float)
    out[rank_col] = pd.NA
    out.loc[ranks.index, rank_col] = ranks
    return out


def should_skip_rebound_boost(day_df: pd.DataFrame, asof: pd.Timestamp | str) -> bool:
    """主升日关掉 rebound overlay。优先 L1=BULL，否则看池中位 5 日收益。"""
    if not V3_REBOUND_SKIP_WHEN_BULL:
        return False
    try:
        from l1_market_timing import assess_market_timing

        snap = assess_market_timing(as_of=asof, skip_defcon=True)
        if getattr(snap, "state", None) == "BULL":
            return True
    except Exception as exc:
        logging.warning("[SILENT-FAIL] L1 状态读取失败，BULL 判据跳过、改看池中位 ret_5d（主升日可能因此没关掉 rebound overlay）: %s", exc)
        pass
    if "ret_5d" in day_df.columns:
        med = pd.to_numeric(day_df["ret_5d"], errors="coerce").median()
        if pd.notna(med) and float(med) >= float(V3_REBOUND_SKIP_RET5_MEDIAN):
            return True
    return False


def apply_v32_stage_overlay(
    df: pd.DataFrame,
    prices: pd.DataFrame,
    asof: pd.Timestamp | str,
    *,
    score_col: str = PRIMARY_SCORE_COL,
) -> pd.DataFrame:
    if not V3_STAGE_ENABLED:
        return df
    dd = compute_dd120(prices, asof)
    out = tag_stage_flags(df, dd)
    if not V3_OVERLAY_MUTATES_SCORE:
        out["score_v3_stage"] = 0.0
        return out
    out = apply_stage_bonus(out, score_col=score_col)
    return out


def attach_sector_momentum_blend(df: pd.DataFrame) -> pd.DataFrame:
    """v3.3/v3.4：PRIMARY ← (1-w)×分 + w×sector_ret_20d 截面百分位秩。

    调用：apply_v32_live_overlays、live_primary_picks.select_live_execution_topn。
    缺列/缺值：该行 PRIMARY 不变。已有 score_v3_pre_sector 则跳过（防双计）。
    """
    out = df.copy()
    if "score_v3_pre_sector" in out.columns:
        return out
    out["score_v3_pre_sector"] = pd.to_numeric(out[PRIMARY_SCORE_COL], errors="coerce")
    if not V3_SECTOR_MOMENTUM_LIVE_ENABLED:
        return out
    col = V3_SECTOR_MOMENTUM_COL
    w = float(V3_SECTOR_MOMENTUM_W)
    if w <= 0 or col not in out.columns:
        return out
    if PRIMARY_ELIGIBLE_COL in out.columns:
        elig = out[PRIMARY_ELIGIBLE_COL].fillna(False).astype(bool)
    else:
        elig = pd.Series(True, index=out.index)
    sec = pd.to_numeric(out[col], errors="coerce")
    mask = elig & out["score_v3_pre_sector"].notna() & sec.notna()
    if not bool(mask.any()):
        return out
    sec_rank = sec.loc[mask].rank(pct=True, method="average")
    blended = (1.0 - w) * out.loc[mask, "score_v3_pre_sector"] + w * sec_rank
    out.loc[mask, PRIMARY_SCORE_COL] = blended.clip(0.0, 1.0)
    out[PRIMARY_RANK_COL] = out[PRIMARY_SCORE_COL].rank(
        ascending=False, method="average"
    )
    return out


def apply_v32_live_overlays(
    df,
    prices,
    as_of,
    *,
    macd_scores=None,
    apply_macd=None,
    apply_rebound=None,
):
    """生产 v3.6：MACD → 阶段 → 反弹 → 板块 5% → 上涨前/洗盘/涨停后 → 配额。"""
    from rebound_priority_boost import attach_rebound_priority_boost
    from scoring import apply_live_primary_overlays as _v31_overlays
    from scoring_config import V3_REBOUND_PRIORITY_ENABLED

    mutate = bool(V3_OVERLAY_MUTATES_SCORE)
    out = _v31_overlays(
        df,
        prices,
        as_of,
        macd_scores=macd_scores,
        apply_macd=False if not mutate else apply_macd,
        apply_rebound=False,
    )
    v31 = pd.to_numeric(out.get("score_v3_1", out.get(PRIMARY_SCORE_COL)), errors="coerce")
    out = apply_v32_stage_overlay(out, prices, as_of)
    want_rebound = (
        mutate and (V3_REBOUND_PRIORITY_ENABLED if apply_rebound is None else bool(apply_rebound))
    )
    skip = should_skip_rebound_boost(out, as_of) if want_rebound else True
    out["v3_rebound_skipped"] = bool(skip)
    if want_rebound and not skip:
        out = attach_rebound_priority_boost(
            out, panel=prices, asof=pd.Timestamp(as_of), apply_to_primary=True
        )
    elif "rebound_priority_boost" not in out.columns:
        out["rebound_priority_boost"] = 0.0
        out["rebound_priority_tier"] = ""
    if mutate:
        out = attach_sector_momentum_blend(out)
    else:
        out["score_v3_pre_sector"] = pd.to_numeric(out[PRIMARY_SCORE_COL], errors="coerce")
    from v3_lead_overlay import apply_lead_overlay

    out = apply_lead_overlay(
        out, prices, as_of, rerank=False, apply_to_score=mutate
    )
    out = apply_cont_quota_ranks(out)
    out["score_v3_1"] = v31
    return out
