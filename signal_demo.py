# -*- coding: utf-8 -*-
"""
主链路信号（SCORE_PIPELINE_VERSION=v4.0，2026-11-08 全部统一到 score v4）：
v3.7 数学/overlays 继续产出 score_v3 / rank_today_v3，仅作 legacy 对照。
score_v4 是 PRIMARY_SCORE_COL，rank_today_v4 是 PRIMARY_RANK_COL；
score_v3_legacy 保留为 score_v3 的同值别名，供旧脚本读取。
POLARIS_PRIMARY_V4=0 时主分回退为 v3.7 legacy 值。
v3.8 仅 paper，不覆盖主分。
选股经 live_primary_picks（tech Top + soft risk-off；fund_v3 仅审计附着）。
v2 列仍保留供对照；v1 归档见 archive/v1/signal_v1_baseline.py。
"""

import os

import pandas as pd

from feedback.production_experiment_arm import experiment_mode_for_arm, load_active_arm
from scoring import (
    CORE_FACTORS,
    get_cta_blend_config,
    V2_REQUIRED_FACTORS,
    assert_v2_input_factors,
    apply_live_primary_overlays,
    get_latest_snapshot,
    pct_rank,
    score_cross_section,
    set_market_stance,
    validate_score_v2,
    validate_score_v3,
)
from fund_v3_daily import attach_fund_v3_snapshot
from live_primary_picks import (
    CARRY_BONUS_ENABLED,
    CARRY_BONUS_VALUE,
    apply_carry_hysteresis,
    load_prev_picks,
    select_live_execution_topn,
)
from rebound_priority_boost import save_rebound_priority_report
from scoring_config import (
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
    V3_RANK_COL,
    V3_SCORE_COL,
    SCORE_PIPELINE_VERSION,
)
from universe import CANDIDATE_TS_CODES, attach_stock_names
from volume_factors import attach_volume_rhythm_snapshot

INPUT_PATH = "./data/input_data_with_factors.csv"
OUTPUT_DIR = "./output"
OUTPUT_ALL_PATH = os.path.join(OUTPUT_DIR, "signal_demo_all.csv")
OUTPUT_TOP10_PATH = os.path.join(OUTPUT_DIR, "signal_demo_top10.csv")
OUTPUT_TOP10_BASELINE_PATH = os.path.join(OUTPUT_DIR, "signal_demo_top10_baseline.csv")
OUTPUT_INELIGIBLE_PATH = os.path.join(OUTPUT_DIR, "signal_demo_ineligible.csv")
TOP_N = 10

# elastic_score：卫星仓候选旁路分（不改 score_v2）。截面分位数 0~1 后线性加权：
#   ret_rank        = rank(ret_60d)           权重 0.40  中期动量越强越高
#   vol20_rank      = rank(vol_20d)          权重 0.30  短期波动越大越高（弹性）
#   bias20_comfort  = 1 - rank(|bias_ma20|)  权重 0.20  越贴近 MA20 越高
#   trend_rank      = rank(score_trend_60)   权重 0.10  趋势分项越高越高
# 缺任一输入因子则为 NaN。权重可在本函数内调整。
ELASTIC_W_RET = 0.40
ELASTIC_W_VOL20 = 0.30
ELASTIC_W_BIAS_COMFORT = 0.20
ELASTIC_W_TREND = 0.10


def calc_elastic_score(df: pd.DataFrame) -> pd.Series:
    """按最新截面计算 elastic_score，与 score_v2 独立。"""
    required = ["ret_60d", "vol_20d", "bias_ma20", "score_trend_60"]
    out = pd.Series(float("nan"), index=df.index, dtype=float)
    mask = df[required].notna().all(axis=1)
    if not mask.any():
        return out

    sub = df.loc[mask]
    ret_rank = pct_rank(sub["ret_60d"])
    vol20_rank = pct_rank(sub["vol_20d"])
    bias20_comfort = 1.0 - pct_rank(sub["bias_ma20"].abs())
    trend_rank = pct_rank(sub["score_trend_60"])
    out.loc[mask] = (
        ELASTIC_W_RET * ret_rank
        + ELASTIC_W_VOL20 * vol20_rank
        + ELASTIC_W_BIAS_COMFORT * bias20_comfort
        + ELASTIC_W_TREND * trend_rank
    )
    return out


def main():
    print("signal_demo.py (v4.0 production pipeline; v3.7 legacy fallback) ...")

    if not os.path.exists(INPUT_PATH):
        print(f"错误：输入文件 {INPUT_PATH} 不存在。")
        return

    base_df = pd.read_csv(INPUT_PATH)
    base_df["trade_date"] = pd.to_datetime(base_df["trade_date"])
    base_df = base_df[base_df["ts_code"].isin(CANDIDATE_TS_CODES)]
    assert_v2_input_factors(base_df)
    print(f"数据读取完成，共 {len(base_df)} 行（股票池 {len(CANDIDATE_TS_CODES)} 只）。")

    latest_trade_date, df_latest = get_latest_snapshot(base_df)
    df_latest = attach_volume_rhythm_snapshot(base_df, df_latest)
    print(f"最新交易日: {latest_trade_date.date()} | 标的数: {len(df_latest)}")

    # ── 市场姿态自动检测（影响 V2 权重和防守逻辑）──
    stance = set_market_stance(df_latest)
    if stance != "neutral":
        print(f"⚡ 市场姿态: {stance}（自动检测，V2 权重已切换）")
    else:
        print(f"市场姿态: {stance}（默认权重）")

    prod_arm = load_active_arm()
    prod_mode = experiment_mode_for_arm(prod_arm)
    if prod_arm != "baseline":
        print(f"生产实验轨: {prod_arm} (mode={prod_mode})")

    df_scored = attach_stock_names(
        score_cross_section(df_latest, experiment_mode=prod_mode)
    )
    try:
        df_scored = attach_fund_v3_snapshot(df_scored, latest_trade_date)
        n_v3 = int(df_scored["fundamental_score_v3"].notna().sum())
        print(f"fund_v3 已附着: {n_v3} / {len(df_scored)}")
    except Exception as exc:
        print(f"warning: fund_v3 附着失败，短线将回退纯技术 Top{TOP_N}: {exc}")

    # ── v3.7 legacy math/overlays：MACD + 阶段 + 反弹 + 板块5% + 上涨前/洗盘 + 配额 ──
    try:
        from v3_stage import apply_v32_live_overlays

        df_scored = apply_v32_live_overlays(df_scored, base_df, latest_trade_date)

        # ── 换手滞回：给昨日已推荐的票在 score_v3 上加绝对值 ──
        # 必须在写 signal_demo_all.csv 之前执行，否则 all.csv 的 score_v3 与
        # Top10 不一致，反馈回路学到的分数就不是真实决策用的分数。
        # 生产默认开（CARRY_BONUS_ENABLED=True，δ=0.03，v3.4 成本优化）。
        if CARRY_BONUS_ENABLED:
            _prev_codes, _prev_dt = load_prev_picks(latest_trade_date)
            if _prev_codes:
                df_scored = apply_carry_hysteresis(
                    df_scored, _prev_codes, CARRY_BONUS_VALUE)
                print(f"   [滞回] 启用：基准推荐日 {_prev_dt}，"
                      f"昨日 {len(_prev_codes)} 只")
            else:
                print("   [滞回] 未能取到昨日推荐 → 本次不启用（原因见上方告警）")
        else:
            print("   [滞回] 已关闭（CARRY_BONUS_ENABLED=False）")

        n_macd = int(df_scored["score_macd_trend"].notna().sum()) if "score_macd_trend" in df_scored.columns else 0
        n_rb = int((df_scored.get("rebound_priority_boost", 0) > 0).sum()) if "rebound_priority_boost" in df_scored.columns else 0
        n_cont = int(df_scored["v3_stage_cont"].sum()) if "v3_stage_cont" in df_scored.columns else 0
        n_skip = bool(df_scored["v3_rebound_skipped"].iloc[0]) if "v3_rebound_skipped" in df_scored.columns and len(df_scored) else False
        print(
            f"v3.7 legacy overlays ({SCORE_PIPELINE_VERSION}): "
            f"MACD n={n_macd} | rebound n={n_rb} | CONT n={n_cont} | "
            f"rebound_skipped={n_skip} | legacy={V3_SCORE_COL}"
        )
        if n_rb:
            # 从列反查 boost 字典写报告（与旧行为一致）
            rb_boosts = {
                str(r.ts_code): {
                    "boost": float(r.rebound_priority_boost),
                    "tier": str(r.rebound_priority_tier or ""),
                    "lu_count": int(r.rebound_lu_count or 0),
                    "streak": int(r.rebound_lu_streak or 0),
                }
                for r in df_scored[df_scored["rebound_priority_boost"] > 0].itertuples(index=False)
            }
            save_rebound_priority_report(
                rb_boosts, asof=str(pd.Timestamp(latest_trade_date).date())
            )
            top_rb = (
                df_scored[df_scored["rebound_priority_boost"] > 0][
                    ["ts_code", "name", "rebound_priority_tier", "rebound_priority_boost",
                     "rebound_lu_count", "rebound_lu_streak", V3_SCORE_COL, V3_RANK_COL]
                ]
                .sort_values("rebound_priority_boost", ascending=False)
                .head(12)
            )
            print(f"反弹优先加权: {n_rb} 只 | 报告 output/rebound_priority_boost.json")
            print(top_rb.to_string(index=False))
    except Exception as exc:
        print(f"warning: score_v3.3 overlays 失败（PRIMARY 保留数学分）: {exc}")

    df_scored["elastic_score"] = calc_elastic_score(df_scored)
    n_eligible_v2 = int(df_scored["score_eligible_new"].sum())
    print(f"可评分: {n_eligible_v2} / {len(df_scored)}")

    validate_score_v2(df_scored, label="signal_demo (v2 ref)")
    validate_score_v3(df_scored, label="signal_demo")
    cfg = get_cta_blend_config()
    if cfg["enabled"]:
        n_rank = int(df_scored["score_eligible_rank"].sum()) if "score_eligible_rank" in df_scored.columns else n_eligible_v2
        mode = cfg.get("gate_mode", "enforce")
        if mode == "enforce":
            print(f"CTA 进榜池 (score_eligible_rank): {n_rank} / {len(df_scored)} | "
                  f"blend={cfg['blend_weight']:.0%} sharpe_min={cfg['sharpe_min']}")
        else:
            # 闸门已降级（2026-09-13，依据 EVIDENCE_BASE §3.12）：
            # score_eligible_rank 反映"实际生效的准入"= 全部可评分标的；
            # CTA 自己的判定另存 cta_shadow_pass，仅观察、不影响选票。
            n_shadow = (
                int(df_scored["cta_shadow_pass"].fillna(False).astype(bool).sum())
                if "cta_shadow_pass" in df_scored.columns else -1
            )
            print(
                f"CTA 闸门已降级 [{mode}] —— 不参与准入。进榜池 {n_rank} / {len(df_scored)} "
                f"（= 全部可评分）| shadow 若启用会通过 {n_shadow} 只 "
                f"(sharpe_min={cfg['sharpe_min']}, blend={cfg['blend_weight']:.0%})"
            )

    if n_eligible_v2 == 0:
        print("错误：无可评分标的，请先运行 script_0_download_daily.py。")
        return

    blocked = df_scored[~df_scored.get("short_trade_eligible", True).astype(bool)]
    if not blocked.empty and "trade_block_reason" in blocked.columns:
        show = blocked[["ts_code", "name", "ret_1d", "trade_block_reason", V3_SCORE_COL, V3_RANK_COL]]
        show = show.sort_values(V3_RANK_COL)
        print(f"\n短线不可交易（已排除 Top 池）: {len(blocked)} 只")
        print(show.head(15).to_string(index=False))

    # paper 旁路 + v4 主分：v3.8 仍仅 PAPER_ONLY；v4 附着后 score_v4 就是 PRIMARY。
    # score_v3/rank_today_v3 保留为 v3.7 legacy；POLARIS_PRIMARY_V4=0 时主分回退 legacy。
    try:
        from scoring_v38 import attach_contrarian_score

        if "score_v3_8_contrarian" not in df_scored.columns:
            df_scored = attach_contrarian_score(df_scored)
        n_v38 = int(df_scored["score_v3_8_contrarian"].notna().sum())
        print(f"paper score_v3_8_contrarian: {n_v38} / {len(df_scored)}")
    except Exception as exc:
        print(f"warning: paper v3.8 contrarian 附着失败（不影响主分）: {exc}")
        if "score_v3_8_contrarian" not in df_scored.columns:
            df_scored["score_v3_8_contrarian"] = float("nan")
    try:
        from scoring_v4 import attach_live_v4_score, promote_v4_to_primary

        df_scored = attach_live_v4_score(df_scored, base_df, latest_trade_date)
        n_v4 = int(df_scored["score_v4"].notna().sum()) if "score_v4" in df_scored.columns else 0
        print(f"live score_v4 attached: {n_v4} / {len(df_scored)}")
        # 默认切主；闸门失败或 POLARIS_PRIMARY_V4=0 → 主分回退 v3.7 legacy
        df_scored, _promoted_v4 = promote_v4_to_primary(df_scored)
    except Exception as exc:
        print(f"warning: v4 attach/promote 失败（主分回退 v3.7 legacy）: {exc}")
        if "score_v4" not in df_scored.columns:
            df_scored["score_v4"] = float("nan")

    output_cols_all = [
        "trade_date", "ts_code", "name", "close", "ret_1d", "ret_5d", "ret_10d", "short_trade_eligible", "trade_block_reason",
        *CORE_FACTORS,
        "factors_valid_count", "score_eligible", "score_volatility", "score_trend_vol",
        "score_trend_vol_risk", "rank_today", "bias_ma20",
 "factors_valid_count_new", "score_eligible_new", "score_pullback_20", "score_pullback_bonus",
 "score_v2_core", "score_trend_60", "vol_factor", "score_ram_60", "score_v2_factor", "cta_sharpe", "cta_best_strategy", "score_cta_norm", "score_v2", "rank_today_v2", "score_v3_launch", "score_v3_reversal", "score_v3_rhythm", "vol_day_ratio", "volume_rhythm_score", "score_v3_1d", "score_v3", "rank_today_v3", "score_eligible_rank",
        "score_v3_8_contrarian", "score_v4", "rank_today_v4",
        "score_v4_valuation_ok", "score_v4_valuation_reason",
        "score_v3_legacy",
        "score_pipeline_version", "score_v3_math", "score_v3_1",
        "score_macd_trend", "score_v3_macd", "score_v3_raw_no_macd",
        "score_v3_pre_rebound", "rebound_priority_boost", "rebound_priority_tier",
        "rebound_lu_count", "rebound_lu_streak",
        "v3_stage_tag", "v3_stage_cont", "v3_stage_ma60_cross", "score_v3_stage",
        "v3_dd120", "v3_rebound_skipped",
        "v3_lead_setup", "v3_washout_setup", "v3_lead_chase", "v3_accel_setup", "v3_prewave_setup", "v3_lead_adj",
        "fundamental_score_v3", "fund_v3", "fundamental_score_v3_base", "bottleneck_bonus",
        "elastic_score", "theme_tags",
    ]
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    df_scored[[c for c in output_cols_all if c in df_scored.columns]].to_csv(OUTPUT_ALL_PATH, index=False)
    print(f"全量评分: {OUTPUT_ALL_PATH}")

    ineligible = df_scored[~df_scored["score_eligible_new"]][
        ["trade_date", "ts_code", "name", "close", "factors_valid_count_new", *V2_REQUIRED_FACTORS]
    ]
    ineligible.to_csv(OUTPUT_INELIGIBLE_PATH, index=False)
    print(f"不可评分清单: {OUTPUT_INELIGIBLE_PATH}")

    pick_res = select_live_execution_topn(df_scored, base_df, latest_trade_date, default_top_n=TOP_N)
    df_top_baseline = pick_res.tech_baseline
    df_top_n = pick_res.top
    risk = pick_res.risk
    # ★ 把「全池名次」与「发出序」并排给出，掐掉同名不同义。
    #   `rank_today_v4` 在 top10 里是**发出序**（对已过滤子池重排后 1..10），
    #   在 `signal_demo_all.csv` 里是**全池名次**（1..N）。
    #   `rank_pool_v4` = 全池名次；`rank_pool_v3` 保留为兼容别名。
    from live_primary_picks import attach_pool_rank

    df_top_baseline = attach_pool_rank(df_top_baseline, df_scored)
    df_top_n = attach_pool_rank(df_top_n, df_scored)
    output_cols_top = [
        "trade_date", "ts_code", "name", "close", "ret_5d", "ret_10d", "factors_valid_count_new",
        "score_v2_core", "score_pullback_20", "score_trend_60", "vol_factor", "score_ram_60",
        "score_v2_factor", "cta_sharpe", "cta_best_strategy", PRIMARY_SCORE_COL, PRIMARY_RANK_COL,
        "v3_stage_tag", "v3_stage_cont", "score_v3_stage", "v3_rebound_skipped",
        "fund_v3", "fundamental_score_v3", "fund_v3_pctile",
        "position_cap", "position_weight", "position_weight_norm", "selection_mode",
        "soft_risk_off_severity", "theme_tags",
    ]
    # `rank_pool_v4`（及兼容别名 `rank_pool_v3`）紧跟在主排名列后面
    if "rank_pool_v4" in df_top_n.columns or "rank_pool_v4" in df_top_baseline.columns:
        _i = output_cols_top.index(PRIMARY_RANK_COL) + 1
        output_cols_top = [*output_cols_top[:_i], "rank_pool_v4", "rank_pool_primary", "rank_pool_v3", *output_cols_top[_i:]]
    # 滞回加成留痕列：仅在启用时存在，用于追溯「这只票是靠加分进榜的」
    if "carry_bonus" in df_scored.columns:
        output_cols_top = [*output_cols_top, "carry_bonus"]
        output_cols_all = [*output_cols_all, "carry_bonus"]
    if not df_top_baseline.empty:
        df_top_baseline[[c for c in output_cols_top if c in df_top_baseline.columns]].to_csv(
            OUTPUT_TOP10_BASELINE_PATH, index=False
        )
        print(f"纯技术 Top {len(df_top_baseline)}（baseline）: {OUTPUT_TOP10_BASELINE_PATH}")
    else:
        pd.DataFrame(columns=output_cols_top).to_csv(OUTPUT_TOP10_BASELINE_PATH, index=False)
        print(f"纯技术 Top 空（soft risk-off skip）: {OUTPUT_TOP10_BASELINE_PATH}")

    df_top_n[[c for c in output_cols_top if c in df_top_n.columns]].to_csv(OUTPUT_TOP10_PATH, index=False)
    mode = pick_res.selection_mode
    if risk.active:
        print(
            f"soft risk-off: {risk.severity} | crisis={risk.crisis_level} | "
            f"top_n={risk.top_n} | skip_new={risk.skip_new_entries} | "
            f"reasons={';'.join(risk.reasons) or '—'}"
        )
    print(f"短线执行 Top {len(df_top_n)} ({mode}): {OUTPUT_TOP10_PATH}")

    print(f"\n--- Top {len(df_top_n)} 执行列表 ---")
    if df_top_n.empty:
        print("(空：soft risk-off 停新开)")
    else:
        print(df_top_n[[c for c in output_cols_top if c in df_top_n.columns]].to_string(index=False))
    pool = df_scored[df_scored["score_eligible_new"]]
    print("\n--- 启动/反转主分 / v2 因子分布 ---")
    desc_cols = [c for c in ("score_v2_core", "score_trend_60", "score_pullback_20", "vol_factor", "score_ram_60", "score_v2") if c in pool.columns]
    print(pool[desc_cols].describe())
    print("\n提示: v2/v3 回测对照 -> python compare_backtest_v2_v3.py")
    print("      v1 归档 -> python archive/v1/signal_v1_baseline.py")


if __name__ == "__main__":
    main()
