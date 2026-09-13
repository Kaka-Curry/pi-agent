# -*- coding: utf-8 -*-
"""
Paper 对照：
  baseline      = live 执行路径（score_v3.1 + tech Top + soft risk-off ≡ signal_demo）
  baseline_tech = 同日同闸技术 Top（与 baseline 应接近重合；fund 过滤关闭后作身份校验）
  + 实验轨消融

TV 实验轨（paper only，验证通过后再并入 v3）：
  experiment_macd_trend — 纯 MACD_Trend 排序（TV 技术验证中最有效 ~57%）
  experiment_v3_macd    — 0.75×score_v3 + 0.25×pct_rank(MACD_Trend)

主指标：Top10 5～10 日 pick_avg_5d / hit_5d / pick_avg_10d；次日与 3 日保留对照。

运行：
  python feedback/paper_ab_engine.py --all          # 追加当日 + 回填收益 + 报告
  python feedback/paper_ab_engine.py --append-day   # 需已跑 signal_demo + signal_demo_experiment
  python feedback/paper_ab_engine.py --refresh-returns
  python feedback/paper_ab_engine.py --report
  python feedback/paper_ab_engine.py --backfill 14  # 历史补录（有行情即可）
  # ML 臂全量回填已停用（前视偏差）。日链：python feedback/backfill_ml_rank_arms.py --last-n 1
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring import (
    EXPERIMENT_MODE_BREAKOUT,
    EXPERIMENT_MODE_LAUNCH_BOOST,
    EXPERIMENT_MODE_MIX_RET20_30,
    EXPERIMENT_MODE_RET20_BLEND,
    EXPERIMENT_MODE_RET20_COND_DECAY,
    get_latest_snapshot,
    score_cross_section,
    apply_live_primary_overlays,
    attach_macd_trend_blend,
    set_market_stance,
    top_n_eligible,
)
from scoring_config import PRIMARY_ELIGIBLE_COL, PRIMARY_RANK_COL, PRIMARY_SCORE_COL, V3_SCORE_COL, V3_TV_MACD_W_MACD, V3_TV_MACD_W_V3
from universe import CANDIDATE_TS_CODES, attach_stock_names
from feedback.v3_risk_audit import audit_report_lines, write_audit_report
from live_primary_picks import prepare_scored_snapshot, select_live_execution_topn
from fund_v3_daily import attach_fund_v3_snapshot

OUTPUT_DIR = ROOT / "output"
PICKS_CSV = OUTPUT_DIR / "paper_ab_picks.csv"
DAILY_CSV = OUTPUT_DIR / "paper_ab_daily.csv"
MISS_CSV = OUTPUT_DIR / "paper_ab_miss_detail.csv"
REPORT_MD = OUTPUT_DIR / "paper_ab_weekly_report.md"

INPUT_FACTORS = ROOT / "data" / "input_data_with_factors.csv"
TOP_N = 10
ARM_SCORE_KWARGS: dict[str, dict] = {
    "baseline": {},
    "baseline_tech": {},  # pick-only：与 baseline 同分，选股走 tech（见 process_day）
    "experiment": {"experiment_mode": EXPERIMENT_MODE_RET20_BLEND},
    "experiment_v2": {"experiment_mode": EXPERIMENT_MODE_RET20_COND_DECAY},
    "experiment_v3": {"experiment_mode": EXPERIMENT_MODE_LAUNCH_BOOST},
    "experiment_breakout": {"experiment_mode": EXPERIMENT_MODE_BREAKOUT},
    "experiment_mix_ret20_30": {"experiment_mode": EXPERIMENT_MODE_MIX_RET20_30},
    "experiment_macd_trend": {},
    "experiment_v3_macd": {},
    "experiment_v3_1d": {},
    "experiment_v3_raw": {},
    "experiment_v3_price_action": {},
    "experiment_v3_old_filter": {},
    "experiment_v3_slow_filter": {},
    "experiment_v3_slow_filter_proposed": {},
    "experiment_v3_old_weights": {},
    # 自有 ML 排序（需先 train_ml_rank_model；缺模型则该日空仓）
    "experiment_ml_rank": {},  # always：eligible TopN，不过主线闸
    "experiment_ml_rank_gated": {},  # 对照：主线对齐才发名单
    "experiment_v3_ml": {},
    "experiment_ch3": {},
}
ARM_PICK_SCORE_COL: dict[str, str] = {
    "baseline": PRIMARY_SCORE_COL,
    "baseline_tech": PRIMARY_SCORE_COL,
    "experiment_macd_trend": "score_macd_trend",
    "experiment_v3_macd": "score_v3_macd",
    "experiment_v3_1d": "score_v3_1d",
    "experiment_v3_raw": "score_v3_raw",
    "experiment_v3_price_action": "score_v3_price_action",
    "experiment_v3_old_filter": "score_v3_raw_old_filter",
    "experiment_v3_slow_filter": "score_v3_slow",
    "experiment_v3_slow_filter_proposed": "score_v3_slow_proposed",
    "experiment_v3_old_weights": "score_v3_old_weights",
    "experiment_ml_rank": "score_ml",
    "experiment_ml_rank_gated": "score_ml",
    "experiment_v3_ml": "score_v3_ml",
    "experiment_ch3": "score_ch3",
}
for _arm in ARM_SCORE_KWARGS:
    ARM_PICK_SCORE_COL.setdefault(_arm, "score_v2")
ARMS = tuple(ARM_SCORE_KWARGS.keys())
# 仅 paper 对照，禁止 Hermes / Phase3 写入生产 active_experiment_arm
PAPER_ONLY_ARMS = (
    "experiment_ml_rank",
    "experiment_ml_rank_gated",
    "experiment_v3_ml",
    "experiment_ch3",
)
ML_RANK_ARMS = ("experiment_ml_rank", "experiment_ml_rank_gated", "experiment_v3_ml")
ML_GATED_ARM = "experiment_ml_rank_gated"
# 单一最新模型扫历史日 = 前视偏差。reco_date ≤ train_end 的 ML 臂数字作废。
DEFAULT_ML_TRAIN_END = "2026-08-31"
ML_VOID_JSON = OUTPUT_DIR / "paper_ab_ml_arms_void.json"
ML_VOID_MD = OUTPUT_DIR / "paper_ab_ml_arms_void.md"
ML_VOID_COL = "ml_arms_lookahead_void"
# baseline_tech 是测量臂（非实验权重），日报里仍与其它臂并列对比
MEASUREMENT_ARMS = ("baseline_tech",)
EXPERIMENT_ARMS = tuple(a for a in ARMS if a != "baseline")
ARCHIVE_ROOT = OUTPUT_DIR / "_archive" / "root"

def ml_model_train_end() -> str:
    """现网 ML 排序模型的 train_end。读不到则用 DEFAULT_ML_TRAIN_END。"""
    meta = OUTPUT_DIR / "models" / "ml_rank_meta.json"
    if meta.is_file():
        try:
            obj = json.loads(meta.read_text(encoding="utf-8"))
            te = str(obj.get("train_end") or "").strip()
            if len(te) >= 8:
                return te[:10]
        except Exception:
            pass
    return DEFAULT_ML_TRAIN_END


def ml_row_is_void(reco_date, train_end: str | None = None) -> bool:
    """reco_date 落在模型训练截止日（含）之前 → 该日 ML 臂数字含前视偏差。"""
    te = pd.Timestamp(train_end or ml_model_train_end())
    d = pd.to_datetime(reco_date, format="mixed", errors="coerce")
    if pd.isna(d):
        return True
    return pd.Timestamp(d) <= te


def format_ml_metric(arm: str, text: str) -> str:
    """ML 臂全样本数字含前视偏差，报表层只显示作废，不带泄漏数值。"""
    if arm in ML_RANK_ARMS:
        return "作废"
    return text


def stamp_ml_lookahead_void(daily: pd.DataFrame, train_end: str | None = None) -> pd.DataFrame:
    """给 daily 表打 ml_arms_lookahead_void 列（1=作废）。不改收益数字。"""
    out = daily.copy()
    te = train_end or ml_model_train_end()
    dates = pd.to_datetime(out["reco_date"], format="mixed", errors="coerce")
    out[ML_VOID_COL] = (dates <= pd.Timestamp(te)).astype(int)
    return out


def write_ml_void_notice(n_void: int | None = None, n_rows: int | None = None) -> None:
    """落盘作废说明，晋升/复盘只认这份，不认 ML 臂历史均值。"""
    te = ml_model_train_end()
    payload = {
        "as_of": str(pd.Timestamp.now().date()),
        "void": True,
        "reason": "single_model_full_history_backfill",
        "arms": list(ML_RANK_ARMS),
        "model_train_end": te,
        "n_void_rows": n_void,
        "n_rows": n_rows,
        "promotion": "forbidden_until_walk_forward_retrain",
        "true_level": "output/models/ml_rank_meta.json oos_ic_mean (threshold 0.04)",
    }
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    ML_VOID_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Paper AB ML 臂数字作废（前视偏差）",
        "",
        f"- 判定日：{payload['as_of']}",
        f"- 模型 train_end：{te}",
        f"- 作废臂：{', '.join(ML_RANK_ARMS)}",
        f"- 作废行：reco_date ≤ train_end（{n_void} / {n_rows}）" if n_rows is not None else f"- 作废行：reco_date ≤ {te}",
        "",
        "原因：`backfill_ml_rank_arms.py` 曾用**单个最新模型**循环回填全部历史日。",
        "train_end 之前的 pick 不是 walk-forward，3 日超额胜率 ~90% 是标签泄漏特征，不是 alpha。",
        "",
        "真实水平只认 `output/models/ml_rank_meta.json` 的 OOS IC / hit（现网低于 0.04 晋升门槛）。",
        "",
        "全量回填已停用。日链只允许 `--last-n 1` 且日期 > train_end。",
        "覆盖 train_end 之前须 `--allow-lookahead-backfill`，写入的数字仍打作废标记。",
        "",
    ]
    ML_VOID_MD.write_text("\n".join(lines), encoding="utf-8")


def _build_daily_columns() -> list[str]:
    cols = [
        "reco_date",
        "baseline_only",
        "pick_avg_1d_baseline",
        "pick_hit_1d_baseline",
        "pick_avg_5d_baseline",
        "pick_hit_5d_baseline",
        "pick_avg_10d_baseline",
        "pick_hit_10d_baseline",
        "overlap_oracle3_baseline",
        "pick_avg_3d_baseline",
        "n_miss_baseline",
        "top_miss_reason_baseline",
        "oracle_avg_3d",
        "pool_avg_3d",
        "notes",
    ]
    for arm in EXPERIMENT_ARMS:
        cols.extend(
            [
                f"top10_overlap_baseline_{arm}",
                f"{arm}_only",
                f"pick_avg_1d_{arm}",
                f"pick_hit_1d_{arm}",
                f"pick_avg_5d_{arm}",
                f"pick_hit_5d_{arm}",
                f"pick_avg_10d_{arm}",
                f"pick_hit_10d_{arm}",
                f"overlap_oracle3_{arm}",
                f"pick_avg_3d_{arm}",
                f"n_miss_{arm}",
                f"top_miss_reason_{arm}",
            ]
        )
    return cols


DAILY_COLUMNS = _build_daily_columns()

PROFILE_WINDOW_START = "2026-05-15"
PROFILE_WINDOW_END = "2026-05-29"
LONG_WINDOW_VALID_DAYS = 45
PROFILE_METRICS = (
    ("ret_60d", "ret_60d"),
    ("ret_20d", "ret_20d"),
    ("ret_10d", "ret_10d"),
    ("ret_5d", "ret_5d"),
    ("vol_ratio_5_20", "vol_ratio_5_20"),
    ("score_trend_60", "score_trend_60"),
    ("rank_today_v2", "rank_today_v2"),
    ("score_v2", "score_v2"),
    ("cta_sharpe", "cta_sharpe"),
)

ARM_LABELS: dict[str, str] = {
    "baseline": "live_tech_soft",
    "baseline_tech": "tech_soft_twin",
    "experiment": "v1",
    "experiment_v2": "v2",
    "experiment_v3": "v3_launch",
    "experiment_breakout": "breakout",
    "experiment_mix_ret20_30": "mix30",
    "experiment_macd_trend": "macd_trend",
    "experiment_v3_macd": "v3+macd",
    "experiment_v3_1d": "v3_1d",
    "experiment_v3_raw": "v3_raw",
    "experiment_v3_price_action": "v3_pa",
    "experiment_v3_old_filter": "v3_old_f",
    "experiment_v3_slow_filter": "v3_slow",
    "experiment_v3_slow_filter_proposed": "v3_slow_p",
    "experiment_v3_old_weights": "v3_old_w",
    "experiment_ml_rank": "ml_rank",
    "experiment_ml_rank_gated": "ml_rank_gated",
    "experiment_v3_ml": "v3+ml",
    "experiment_ch3": "ch3_ep",
}


def _overlap_col(arm: str) -> str:
    return "overlap_oracle3_baseline" if arm == "baseline" else f"overlap_oracle3_{arm}"


def _pick_avg_col(arm: str) -> str:
    return "pick_avg_3d_baseline" if arm == "baseline" else f"pick_avg_3d_{arm}"


def _pick_avg_1d_col(arm: str) -> str:
    return "pick_avg_1d_baseline" if arm == "baseline" else f"pick_avg_1d_{arm}"


def _pick_hit_1d_col(arm: str) -> str:
    return "pick_hit_1d_baseline" if arm == "baseline" else f"pick_hit_1d_{arm}"

def _pick_avg_5d_col(arm: str) -> str:
    return "pick_avg_5d_baseline" if arm == "baseline" else f"pick_avg_5d_{arm}"


def _pick_hit_5d_col(arm: str) -> str:
    return "pick_hit_5d_baseline" if arm == "baseline" else f"pick_hit_5d_{arm}"


def _pick_avg_10d_col(arm: str) -> str:
    return "pick_avg_10d_baseline" if arm == "baseline" else f"pick_avg_10d_{arm}"


def _pick_hit_10d_col(arm: str) -> str:
    return "pick_hit_10d_baseline" if arm == "baseline" else f"pick_hit_10d_{arm}"


PICK_COLUMNS = [
    "reco_date",
    "arm",
    "rank",
    "ts_code",
    "name",
    "score_v2",
    "score_v2_factor",
    "rank_today_v2",
    "score_v3",
    "score_v3_base",
    "rank_today_v3",
    "score_eligible_rank",
    "ret_20d",
    "ret_60d",
    "score_pullback_20",
    "score_trend_60",
    "vol_factor",
    "cta_sharpe",
    "ret_1d",
    "ret_3d",
    "ret_5d",
    "is_oracle_top10_3d",
    "is_oracle_top10_5d",
]

MISS_COLUMNS = [
    "reco_date",
    "arm",
    "kind",
    "ts_code",
    "name",
    "fwd_ret_3d",
    "rank_score",
    "score_v2",
    "ret_60d",
    "ret_20d",
    "score_pullback_20",
    "score_trend_60",
    "score_eligible_rank",
    "cta_sharpe",
    "reason_tags",
]


def _load_prices() -> pd.DataFrame:
    if not INPUT_FACTORS.exists():
        return pd.DataFrame()
    df = pd.read_csv(INPUT_FACTORS)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    # 行情偶有重复 (ts_code, trade_date)，会导致 risk reindex / 前瞻收益 Series 化失败
    df = df.drop_duplicates(["ts_code", "trade_date"], keep="last")
    return df.sort_values(["ts_code", "trade_date"])


def _ema(s: pd.Series, span: int) -> pd.Series:
    return s.ewm(span=span, adjust=False, min_periods=span).mean()


def _macd_hist(close: pd.Series) -> pd.Series:
    ema_fast = _ema(close, 12)
    ema_slow = _ema(close, 26)
    macd = ema_fast - ema_slow
    sig = _ema(macd, 9)
    return macd - sig


def _macd_trend_point(hist_val: float, hist_prev: float) -> float:
    """TV MACD 柱趋势：柱扩且>0→1.0；柱缩且<0→0.0；其余 0.5。"""
    if hist_val > hist_prev and hist_val > 0:
        return 1.0
    if hist_val < hist_prev and hist_val < 0:
        return 0.0
    return 0.5


def _macd_trend_scores_for_day(prices: pd.DataFrame, reco_date: pd.Timestamp) -> dict[str, float]:
    """T 日收盘 MACD_Trend 分数（仅候选池）。"""
    hist = prices[prices["trade_date"] <= reco_date]
    out: dict[str, float] = {}
    for code, grp in hist.groupby("ts_code"):
        if code not in CANDIDATE_TS_CODES:
            continue
        g = grp.sort_values("trade_date")
        if len(g) < 35:
            continue
        h = _macd_hist(g["close"].astype(float))
        if len(h) < 2 or pd.isna(h.iloc[-1]) or pd.isna(h.iloc[-2]):
            continue
        out[str(code)] = _macd_trend_point(float(h.iloc[-1]), float(h.iloc[-2]))
    return out


def _attach_tv_macd_columns(df: pd.DataFrame, macd_map: dict[str, float]) -> pd.DataFrame:
    out = df.copy()
    out["score_macd_trend"] = out["ts_code"].astype(str).map(macd_map)
    elig = out[_eligible_mask(out)].dropna(subset=["score_macd_trend"])
    if elig.empty or PRIMARY_SCORE_COL not in out.columns:
        out["score_v3_macd"] = np.nan
        return out
    macd_rank = elig["score_macd_trend"].rank(pct=True, method="average")
    out["score_v3_macd"] = np.nan
    idx = elig.index
    out.loc[idx, "score_v3_macd"] = (
        V3_TV_MACD_W_V3 * pd.to_numeric(out.loc[idx, PRIMARY_SCORE_COL], errors="coerce")
        + V3_TV_MACD_W_MACD * macd_rank
    )
    return out


def _eligible_mask(day: pd.DataFrame) -> pd.Series:
    if "score_eligible_rank" in day.columns:
        return day["score_eligible_rank"].astype(bool)
    return day["score_eligible_new"].astype(bool)


def _pick_top10(day: pd.DataFrame, *, score_col: str = "score_v2", n: int = TOP_N) -> pd.DataFrame:
    """实验臂：短线可交易池 + 分数 TopN（与 top_n_eligible 一致）。"""
    if score_col not in day.columns:
        return pd.DataFrame()
    top = top_n_eligible(day, n, score_col=score_col)
    if top.empty or len(top) < min(3, n):
        return pd.DataFrame()
    top = top.copy()
    top["rank"] = np.arange(1, len(top) + 1)
    return top.reset_index(drop=True)


def pick_ml_rank_top(arm: str, day: pd.DataFrame, n: int) -> pd.DataFrame:
    """ML paper 臂选股：always 走 eligible TopN；gated 另过主线闸（弱则空仓）。"""
    if n <= 0 or day is None or day.empty:
        return pd.DataFrame()
    if arm == ML_GATED_ARM:
        from feedback.ml_rank_model import mainline_emit

        ok, _, _, _ = mainline_emit(day, top_n=n)
        if not ok:
            return day.iloc[0:0].copy()
    return _pick_top10(day, score_col=ARM_PICK_SCORE_COL[arm], n=n)


_FUND_HIST_CACHE: pd.DataFrame | None = None


def _fund_hist() -> pd.DataFrame:
    global _FUND_HIST_CACHE
    if _FUND_HIST_CACHE is None:
        from fund_v3_daily import ensure_fundamental_history

        _FUND_HIST_CACHE = ensure_fundamental_history()
    return _FUND_HIST_CACHE


SLOW_FILTER_ARMS = (
    "experiment_v3_old_filter",
    "experiment_v3_slow_filter",
    "experiment_v3_slow_filter_proposed",
)


def _merge_factor_slow_audit_cols(day_scored: pd.DataFrame, slow_bundle: pd.DataFrame) -> pd.DataFrame:
    from v3_factor_slow import FACTOR_SLOW_AUDIT_MERGE_COLS

    merge_cols = [c for c in FACTOR_SLOW_AUDIT_MERGE_COLS if c in slow_bundle.columns]
    if not merge_cols:
        return day_scored
    out = day_scored.drop(columns=[c for c in merge_cols if c in day_scored.columns], errors="ignore")
    bundle = slow_bundle[["ts_code", *merge_cols]].drop_duplicates("ts_code")
    return out.merge(bundle, on="ts_code", how="left")


def _attach_ml_scores(
    day_scored: pd.DataFrame, prices: pd.DataFrame, reco_date: pd.Timestamp
) -> pd.DataFrame:
    """附着 score_ml / score_v3_ml；模型缺失时写 NaN（该臂当日空仓）。"""
    try:
        from feedback.ml_rank_model import attach_score_ml

        return attach_score_ml(day_scored, prices, reco_date)
    except Exception as exc:
        print(f"paper_ab ml_rank attach skip: {exc}")
        out = day_scored.copy()
        if "score_ml" not in out.columns:
            out["score_ml"] = np.nan
        if "score_v3_ml" not in out.columns:
            out["score_v3_ml"] = np.nan
        return out


def _attach_ch3_scores(day_scored: pd.DataFrame, reco_date: pd.Timestamp) -> pd.DataFrame:
    """附着 score_ch3（非壳 E/P 排序）；失败时写 NaN。"""
    try:
        from ch3_data import attach_ch3_scores

        return attach_ch3_scores(day_scored, reco_date)
    except Exception as exc:
        print(f"paper_ab ch3 attach skip: {exc}")
        out = day_scored.copy()
        if "score_ch3" not in out.columns:
            out["score_ch3"] = np.nan
        return out


def _score_day(df_day: pd.DataFrame, prices: pd.DataFrame, reco_date: pd.Timestamp) -> dict[str, pd.DataFrame]:
    # 与 live 对齐：节奏列 + 市场姿态（影响 V2→v3 权重）
    df_day = prepare_scored_snapshot(prices, reco_date, df_day)
    scored: dict[str, pd.DataFrame] = {}
    macd_map = _macd_trend_scores_for_day(prices, reco_date)
    slow_bundle: pd.DataFrame | None = None
    try:
        for arm, kw in ARM_SCORE_KWARGS.items():
            if arm == "baseline_tech":
                continue  # 与 baseline 同分，process_day 只换选股
            if arm in PAPER_ONLY_ARMS:
                continue  # 与 baseline 同底座，稍后挂 ML 列
            day_scored = attach_stock_names(score_cross_section(df_day, **kw))
            if slow_bundle is None:
                from scoring_config import V3_FACTOR_SLOW_ENABLED
                from v3_factor_slow import apply_factor_slow_audit_columns

                if V3_FACTOR_SLOW_ENABLED and "score_v3_base" in day_scored.columns:
                    day_scored = apply_factor_slow_audit_columns(day_scored)
                    slow_bundle = day_scored
            elif slow_bundle is not None:
                day_scored = _merge_factor_slow_audit_cols(day_scored, slow_bundle)
            # 消融臂：只挂 MACD 列，不提升 PRIMARY（experiment_v3_macd / macd_trend）
            day_scored = attach_macd_trend_blend(day_scored, macd_map)
            scored[arm] = day_scored
        # baseline = live v3.1（与 signal_demo 同一管线）
        scored["baseline"] = apply_live_primary_overlays(
            scored["baseline"], prices, reco_date, macd_scores=macd_map
        )
        try:
            scored["baseline"] = attach_fund_v3_snapshot(
                scored["baseline"], reco_date, hist=_fund_hist()
            )
        except Exception:
            pass
        scored["baseline_tech"] = scored["baseline"]
        # ML paper 臂：挂在 live baseline 截面上（不改 PRIMARY）
        ml_base = _attach_ml_scores(scored["baseline"], prices, reco_date)
        scored["experiment_ml_rank"] = ml_base
        scored["experiment_ml_rank_gated"] = ml_base
        scored["experiment_v3_ml"] = ml_base
        scored["experiment_ch3"] = _attach_ch3_scores(scored["baseline"], reco_date)
        return scored
    finally:
        set_market_stance(None)


def _forward_returns(
    prices: pd.DataFrame, reco_date: pd.Timestamp, codes: list[str]
) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {c: {} for c in codes}
    all_dates = sorted(prices["trade_date"].unique())
    if reco_date not in all_dates:
        return out
    i0 = all_dates.index(reco_date)

    def _ret(h: int) -> dict[str, float]:
        if i0 + h >= len(all_dates):
            return {}
        t1 = all_dates[i0 + h]
        p0 = (
            prices[prices["trade_date"] == reco_date]
            .drop_duplicates("ts_code", keep="last")
            .set_index("ts_code")["close"]
        )
        p1 = (
            prices[prices["trade_date"] == t1]
            .drop_duplicates("ts_code", keep="last")
            .set_index("ts_code")["close"]
        )
        res = {}
        for c in codes:
            if c in p0.index and c in p1.index:
                v0, v1 = float(p0[c]), float(p1[c])
                if v0 > 0:
                    res[c] = v1 / v0 - 1.0
        return res

    r1 = _ret(1)
    r3 = _ret(3)
    r5 = _ret(5)
    r10 = _ret(10)
    for c in codes:
        out[c]["ret_1d"] = r1.get(c, np.nan)
        out[c]["ret_3d"] = r3.get(c, np.nan)
        out[c]["ret_5d"] = r5.get(c, np.nan)
        out[c]["ret_10d"] = r10.get(c, np.nan)
    return out


def _oracle_codes(elig: pd.DataFrame, fwd3: dict[str, float], n: int = TOP_N) -> set[str]:
    sub = elig.copy()
    sub["fwd3"] = sub["ts_code"].map(fwd3)
    sub = sub.dropna(subset=["fwd3"])
    if len(sub) < n:
        return set()
    return set(sub.nlargest(n, "fwd3")["ts_code"].astype(str))


def _tag_miss(row: pd.Series, pool: pd.DataFrame) -> list[str]:
    """漏选：事后涨幅 Top10 但未进本 arm Top10。"""
    tags: list[str] = []
    elig = bool(row.get("score_eligible_rank", row.get("score_eligible_new", False)))
    if not elig:
        tags.append("not_rank_eligible")
    r60 = pd.to_numeric(row.get("ret_60d"), errors="coerce")
    r20 = pd.to_numeric(row.get("ret_20d"), errors="coerce")
    pool_r60 = pd.to_numeric(pool["ret_60d"], errors="coerce")
    pool_r20 = pd.to_numeric(pool["ret_20d"], errors="coerce") if "ret_20d" in pool.columns else pd.Series(dtype=float)
    if pd.notna(r60) and r60 < pool_r60.median():
        tags.append("low_ret_60d")
    if pd.notna(r20) and pool_r20.notna().any() and r20 >= pool_r20.quantile(0.75):
        tags.append("strong_ret_20d")
    sp = pd.to_numeric(row.get("score_pullback_20"), errors="coerce")
    if pd.notna(sp) and sp <= 0.05:
        tags.append("weak_pullback")
    st = pd.to_numeric(row.get("score_trend_60"), errors="coerce")
    if pd.notna(st) and st < pool["score_trend_60"].median():
        tags.append("weak_trend_60")
    rk = pd.to_numeric(row.get("rank_today_v2"), errors="coerce")
    if pd.notna(rk) and rk > 20:
        tags.append("rank_outside_top20")
    elif pd.notna(rk) and rk > 10:
        tags.append("rank_11_20")
    cta = row.get("cta_sharpe")
    if pd.notna(cta) and float(cta) < 0.7:
        tags.append("cta_sharpe_low")
    if not tags:
        tags.append("mixed_other")
    return tags


def _tag_false_positive(row: pd.Series, pool: pd.DataFrame, fwd3: float) -> list[str]:
    tags: list[str] = []
    if fwd3 < pool["fwd3"].median():
        tags.append("below_pool_median_fwd3")
    r60 = pd.to_numeric(row.get("ret_60d"), errors="coerce")
    if pd.notna(r60) and r60 >= pool["ret_60d"].quantile(0.75):
        tags.append("high_ret_60_inertia")
    sp = pd.to_numeric(row.get("score_pullback_20"), errors="coerce")
    if pd.notna(sp) and sp >= 0.85:
        tags.append("high_pullback_score")
    if not tags:
        tags.append("mixed_other")
    return tags


def _pick_rows(
    reco_date: pd.Timestamp,
    arm: str,
    top: pd.DataFrame,
    fwd: dict[str, dict[str, float]],
    oracle3: set[str],
    oracle5: set[str],
) -> list[dict]:
    rows = []
    for _, r in top.iterrows():
        code = str(r["ts_code"])
        f = fwd.get(code, {})
        rows.append(
            {
                "reco_date": reco_date.strftime("%Y-%m-%d"),
                "arm": arm,
                "rank": int(r["rank"]),
                "ts_code": code,
                "name": r.get("name", ""),
                "score_v2": r.get("score_v2"),
                "score_v2_factor": r.get("score_v2_factor"),
                "rank_today_v2": r.get("rank_today_v2"),
                "score_v3": r.get("score_v3"),
                "score_v3_base": r.get("score_v3_base"),
                "rank_today_v3": r.get("rank_today_v3"),
                "score_eligible_rank": r.get("score_eligible_rank"),
                "ret_20d": r.get("ret_20d"),
                "ret_60d": r.get("ret_60d"),
                "score_pullback_20": r.get("score_pullback_20"),
                "score_trend_60": r.get("score_trend_60"),
                "vol_factor": r.get("vol_factor"),
                "cta_sharpe": r.get("cta_sharpe"),
                "ret_1d": f.get("ret_1d", np.nan),
                "ret_3d": f.get("ret_3d", np.nan),
                "ret_5d": f.get("ret_5d", np.nan),
                "is_oracle_top10_3d": code in oracle3,
                "is_oracle_top10_5d": code in oracle5,
            }
        )
    return rows


def process_day(
    prices: pd.DataFrame,
    reco_date: pd.Timestamp,
    *,
    existing_picks: pd.DataFrame | None = None,
) -> tuple[list[dict], dict, list[dict]]:
    day = prices[prices["trade_date"] == reco_date]
    day = day[day["ts_code"].isin(CANDIDATE_TS_CODES)]
    if len(day) < 50:
        return [], {}, []

    scored = _score_day(day, prices, reco_date)
    live_pick = select_live_execution_topn(
        scored["baseline"], prices, reco_date, default_top_n=TOP_N
    )
    tops: dict[str, pd.DataFrame] = {}
    base_top = live_pick.top.copy()
    if not base_top.empty:
        base_top["rank"] = np.arange(1, len(base_top) + 1)
    tops["baseline"] = base_top
    # 测量臂：同日 soft 闸门下的纯技术 Top（拆清 fund_v3 拖累）
    tech_top = live_pick.tech_baseline.copy()
    if not tech_top.empty:
        tech_top["rank"] = np.arange(1, len(tech_top) + 1)
        if "selection_mode" not in tech_top.columns:
            tech_top["selection_mode"] = "tech_baseline"
    tops["baseline_tech"] = tech_top
    skipped = live_pick.selection_mode == "soft_risk_off_skip"
    exp_n = int(live_pick.risk.top_n) if not skipped else 0
    # 实验臂与 baseline 同日同闸：skip 日空仓；soft 日缩 TopN
    for arm in ARMS:
        if arm in ("baseline", "baseline_tech"):
            continue
        if skipped or exp_n <= 0:
            tops[arm] = scored[arm].iloc[0:0].copy()
        elif arm in ML_RANK_ARMS:
            tops[arm] = pick_ml_rank_top(arm, scored[arm], exp_n)
        else:
            tops[arm] = _pick_top10(
                scored[arm], score_col=ARM_PICK_SCORE_COL[arm], n=exp_n
            )

    if tops["baseline"].empty and not skipped and tops["baseline_tech"].empty:
        return [], {}, []

    elig = scored["baseline"][_eligible_mask(scored["baseline"])].copy()
    code_sets = {arm: set(tops[arm]["ts_code"].astype(str)) for arm in ARMS if not tops[arm].empty}
    if skipped:
        code_sets["baseline"] = set()

    union_codes = set(elig["ts_code"].astype(str))
    for s in code_sets.values():
        union_codes |= s
    all_codes = list(union_codes)
    fwd_map = _forward_returns(prices, reco_date, all_codes) if all_codes else {}
    fwd3 = {c: fwd_map[c]["ret_3d"] for c in all_codes if c in fwd_map and pd.notna(fwd_map[c].get("ret_3d"))}
    fwd5 = {c: fwd_map[c]["ret_5d"] for c in all_codes if c in fwd_map and pd.notna(fwd_map[c].get("ret_5d"))}
    oracle3 = _oracle_codes(elig, fwd3)
    oracle5 = _oracle_codes(elig, fwd5)

    picks: list[dict] = []
    for arm in ARMS:
        if tops[arm].empty:
            continue
        picks.extend(
            _pick_rows(reco_date, arm, tops[arm], fwd_map, oracle3, oracle5)
        )

    b_codes = code_sets["baseline"]
    miss_rows: list[dict] = []

    for arm in ARMS:
        picked = code_sets.get(arm, set())
        top_df = tops.get(arm, pd.DataFrame())
        if not picked or top_df.empty:
            continue
        for code in oracle3 - picked:
            row = elig[elig["ts_code"] == code]
            if row.empty:
                continue
            rs = row.iloc[0]
            tags = _tag_miss(rs, elig)
            rank_score = (
                rs.get(PRIMARY_RANK_COL)
                if ARM_PICK_SCORE_COL.get(arm) == PRIMARY_SCORE_COL
                else rs.get("rank_today_v2")
            )
            miss_rows.append(
                {
                    "reco_date": reco_date.strftime("%Y-%m-%d"),
                    "arm": arm,
                    "kind": "miss_oracle",
                    "ts_code": code,
                    "name": rs.get("name", ""),
                    "fwd_ret_3d": fwd3.get(code, np.nan),
                    "rank_score": rank_score,
                    "score_v2": rs.get("score_v2"),
                    "ret_60d": rs.get("ret_60d"),
                    "ret_20d": rs.get("ret_20d"),
                    "score_pullback_20": rs.get("score_pullback_20"),
                    "score_trend_60": rs.get("score_trend_60"),
                    "score_eligible_rank": rs.get("score_eligible_rank"),
                    "cta_sharpe": rs.get("cta_sharpe"),
                    "reason_tags": ",".join(tags),
                }
            )
        elig_fwd = elig.copy()
        elig_fwd["fwd3"] = elig_fwd["ts_code"].map(fwd3)
        for _, pr in top_df.iterrows():
            code = str(pr["ts_code"])
            if code in oracle3:
                continue
            f3 = fwd3.get(code, np.nan)
            if pd.isna(f3):
                continue
            tags = _tag_false_positive(pr, elig_fwd.dropna(subset=["fwd3"]), f3)
            rank_score = (
                pr.get(PRIMARY_RANK_COL)
                if ARM_PICK_SCORE_COL.get(arm) == PRIMARY_SCORE_COL
                else pr.get("rank_today_v2")
            )
            miss_rows.append(
                {
                    "reco_date": reco_date.strftime("%Y-%m-%d"),
                    "arm": arm,
                    "kind": "false_positive",
                    "ts_code": code,
                    "name": pr.get("name", ""),
                    "fwd_ret_3d": f3,
                    "rank_score": rank_score,
                    "score_v2": pr.get("score_v2"),
                    "ret_60d": pr.get("ret_60d"),
                    "ret_20d": pr.get("ret_20d"),
                    "score_pullback_20": pr.get("score_pullback_20"),
                    "score_trend_60": pr.get("score_trend_60"),
                    "score_eligible_rank": pr.get("score_eligible_rank"),
                    "cta_sharpe": pr.get("cta_sharpe"),
                    "reason_tags": ",".join(tags),
                }
            )

    def _avg(codes: set[str], key: str) -> float:
        vals = [fwd_map[c][key] for c in codes if c in fwd_map and pd.notna(fwd_map[c].get(key))]
        return float(np.mean(vals)) if vals else np.nan

    def _hit(codes: set[str], key: str) -> float:
        vals = [fwd_map[c][key] for c in codes if c in fwd_map and pd.notna(fwd_map[c].get(key))]
        return float(np.mean([v > 0 for v in vals])) if vals else np.nan

    def _top_miss_reason(arm: str) -> str:
        miss_a = [
            r
            for r in miss_rows
            if r["arm"] == arm and r["kind"] == "miss_oracle"
        ]
        cnt = Counter(t for r in miss_a for t in r["reason_tags"].split(",") if t)
        return cnt.most_common(1)[0][0] if cnt else ""

    all_exp_codes: set[str] = set()
    for arm in EXPERIMENT_ARMS:
        all_exp_codes |= code_sets.get(arm, set())

    daily: dict = {
        "reco_date": reco_date.strftime("%Y-%m-%d"),
        "baseline_only": ",".join(sorted(b_codes - all_exp_codes)),
        "pick_avg_1d_baseline": _avg(b_codes, "ret_1d"),
        "pick_hit_1d_baseline": _hit(b_codes, "ret_1d"),
        "pick_avg_5d_baseline": _avg(b_codes, "ret_5d"),
        "pick_hit_5d_baseline": _hit(b_codes, "ret_5d"),
        "pick_avg_10d_baseline": _avg(b_codes, "ret_10d"),
        "pick_hit_10d_baseline": _hit(b_codes, "ret_10d"),
        "overlap_oracle3_baseline": len(b_codes & oracle3),
        "pick_avg_3d_baseline": _avg(b_codes, "ret_3d"),
        "n_miss_baseline": len(oracle3 - b_codes),
        "top_miss_reason_baseline": _top_miss_reason("baseline"),
        "oracle_avg_3d": float(np.mean(list(fwd3[c] for c in oracle3))) if oracle3 else np.nan,
        "pool_avg_3d": float(np.mean(list(fwd3.values()))) if fwd3 else np.nan,
        "notes": (
            f"soft_risk_off={live_pick.risk.severity}"
            + (
                ";" + ";".join(live_pick.risk.reasons[:4])
                if live_pick.risk.reasons
                else ""
            )
            + (f";mode={live_pick.selection_mode}" if live_pick.selection_mode else "")
            + (
                f";exec_tech_jaccard={len(b_codes & code_sets.get('baseline_tech', set())) / max(len(b_codes | code_sets.get('baseline_tech', set())), 1):.2f}"
            )
        ),
    }
    for arm in EXPERIMENT_ARMS:
        codes = code_sets.get(arm, set())
        daily[f"top10_overlap_baseline_{arm}"] = len(b_codes & codes)
        daily[f"{arm}_only"] = ",".join(sorted(codes - b_codes))
        daily[f"pick_avg_1d_{arm}"] = _avg(codes, "ret_1d")
        daily[f"pick_hit_1d_{arm}"] = _hit(codes, "ret_1d")
        daily[f"pick_avg_5d_{arm}"] = _avg(codes, "ret_5d")
        daily[f"pick_hit_5d_{arm}"] = _hit(codes, "ret_5d")
        daily[f"pick_avg_10d_{arm}"] = _avg(codes, "ret_10d")
        daily[f"pick_hit_10d_{arm}"] = _hit(codes, "ret_10d")
        daily[f"overlap_oracle3_{arm}"] = len(codes & oracle3)
        daily[f"pick_avg_3d_{arm}"] = _avg(codes, "ret_3d")
        daily[f"n_miss_{arm}"] = len(oracle3 - codes)
        daily[f"top_miss_reason_{arm}"] = _top_miss_reason(arm)
    return picks, daily, miss_rows


def _load_csv(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame(columns=columns)
    try:
        df = pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=columns)
    for c in columns:
        if c not in df.columns:
            df[c] = np.nan
    return df


def append_day(reco_date: pd.Timestamp | None = None) -> None:
    prices = _load_prices()
    if prices.empty:
        raise FileNotFoundError(f"缺少 {INPUT_FACTORS}")

    if reco_date is None:
        sub = prices[prices["ts_code"].isin(CANDIDATE_TS_CODES)]
        reco_date, _ = get_latest_snapshot(sub)

    picks_df = _load_csv(PICKS_CSV, PICK_COLUMNS)
    daily_df = _load_csv(DAILY_CSV, DAILY_COLUMNS)
    miss_df = _load_csv(MISS_CSV, MISS_COLUMNS)
    key = reco_date.strftime("%Y-%m-%d")
    if not daily_df.empty and key in daily_df["reco_date"].astype(str).values:
        print(f"paper_ab 已存在 reco_date={key}，跳过")
        return

    picks, daily, miss = process_day(prices, reco_date)
    if not daily:
        print(f"paper_ab 无法处理 {key}（数据不足）")
        return

    if picks:
        picks_df = pd.concat([picks_df, pd.DataFrame(picks)], ignore_index=True)
    daily_df = pd.concat([daily_df, pd.DataFrame([daily])], ignore_index=True)
    if miss:
        miss_df = pd.concat([miss_df, pd.DataFrame(miss)], ignore_index=True)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    picks_df.to_csv(PICKS_CSV, index=False, encoding="utf-8-sig")
    daily_df.to_csv(DAILY_CSV, index=False, encoding="utf-8-sig")
    miss_df.to_csv(MISS_CSV, index=False, encoding="utf-8-sig")
    n_arms = len([a for a in ARMS if a in {p["arm"] for p in picks}])
    print(f"paper_ab 写入 {key}: picks≈{len(picks)//max(n_arms,1)}×{n_arms} arms, miss={len(miss)}")


def refresh_returns(*, full_rescore: bool = False) -> None:
    """按最新行情重算所有已记录日的 ret_1d/3d/5d 与 oracle 标记。

    full_rescore 保留 CLI 兼容；当前实现均通过 process_day 重算各 arm。
    """
    _ = full_rescore
    prices = _load_prices()
    picks_df = _load_csv(PICKS_CSV, PICK_COLUMNS)
    if picks_df.empty or prices.empty:
        print("paper_ab picks 为空，跳过 refresh")
        return

    picks_df["reco_date"] = pd.to_datetime(picks_df["reco_date"], format="mixed")
    out_parts = []
    daily_rows = []
    miss_parts = []

    # 读旧 daily：保留 picks 缺失的日子（如 soft_risk_off 跳过日、picks 为空日），
    # 避免 refresh 重建时把这些行的 daily 记录整行丢掉（2026-08-15 曾因此从 296 行掉到 284 行）。
    old_daily = _load_csv(DAILY_CSV, DAILY_COLUMNS)
    old_by_date: dict[str, Any] = {}
    if not old_daily.empty:
        for _, r in old_daily.iterrows():
            old_by_date[str(r["reco_date"])[:10]] = r

    covered: set[str] = set()
    for reco_date, grp in picks_df.groupby("reco_date"):
        key = str(pd.Timestamp(reco_date))[:10]
        covered.add(key)
        picks, daily, miss = process_day(prices, pd.Timestamp(reco_date))
        if not daily:
            if key in old_by_date:
                daily_rows.append(old_by_date[key])
            continue
        if picks:
            out_parts.append(pd.DataFrame(picks))
        daily_rows.append(daily)
        if miss:
            miss_parts.append(pd.DataFrame(miss))

    # 补回旧 daily 中 picks 缺失的日子，防止刷新后丢行
    for key, row in old_by_date.items():
        if key not in covered:
            daily_rows.append(row)

    if daily_rows:
        daily_df = pd.DataFrame(daily_rows)
        if not daily_df.empty and "reco_date" in daily_df.columns:
            daily_df["reco_date"] = pd.to_datetime(daily_df["reco_date"], format="mixed")
            daily_df = daily_df.sort_values("reco_date")  # 保证 iloc[-1] = 最近一日
        if out_parts:
            pd.concat(out_parts, ignore_index=True).to_csv(PICKS_CSV, index=False, encoding="utf-8-sig")
        daily_df.to_csv(DAILY_CSV, index=False, encoding="utf-8-sig")
        if miss_parts:
            pd.concat(miss_parts, ignore_index=True).to_csv(MISS_CSV, index=False, encoding="utf-8-sig")
    print(f"paper_ab 已刷新 {len(daily_rows)} 个交易日")



def backfill_slow_filter_arms(*, progress_every: int = 20) -> None:
    """仅补录缺失的 slow filter 实验臂（不重跑其它 arm）。"""
    prices = _load_prices()
    picks_df = _load_csv(PICKS_CSV, PICK_COLUMNS)
    daily_df = _load_csv(DAILY_CSV, DAILY_COLUMNS)
    miss_df = _load_csv(MISS_CSV, MISS_COLUMNS)
    if picks_df.empty or prices.empty:
        print("paper_ab picks 为空，跳过 slow backfill")
        return

    picks_df["reco_date"] = pd.to_datetime(picks_df["reco_date"], format="mixed")
    dates = sorted(picks_df["reco_date"].unique())
    from v3_factor_slow import prewarm_factor_slow_cache

    print(f"预热 factor_slow 缓存 ({len(dates)} 日)...", flush=True)
    prewarm_factor_slow_cache([pd.Timestamp(d) for d in dates])
    print("预热完成，开始补录 slow filter 臂", flush=True)

    updated = 0
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for i, reco_date in enumerate(dates, 1):
        have = set(
            picks_df.loc[picks_df["reco_date"] == reco_date, "arm"].astype(str).unique()
        )
        if all(a in have for a in SLOW_FILTER_ARMS):
            continue
        picks, daily, miss = process_day(prices, pd.Timestamp(reco_date))
        if not picks:
            continue
        key = pd.Timestamp(reco_date).strftime("%Y-%m-%d")
        picks_df = picks_df[~((picks_df["reco_date"] == reco_date) & (picks_df["arm"].isin(SLOW_FILTER_ARMS)))]
        slow_picks = [p for p in picks if p["arm"] in SLOW_FILTER_ARMS]
        picks_df = pd.concat([picks_df, pd.DataFrame(slow_picks)], ignore_index=True)
        if not daily_df.empty and key in daily_df["reco_date"].astype(str).values:
            idx = daily_df[daily_df["reco_date"].astype(str) == key].index[0]
            slow_daily_keys = []
            for arm in SLOW_FILTER_ARMS:
                slow_daily_keys.extend(
                    [
                        f"top10_overlap_baseline_{arm}",
                        f"pick_avg_1d_{arm}",
                        f"pick_hit_1d_{arm}",
                        f"pick_avg_5d_{arm}",
                        f"pick_hit_5d_{arm}",
                        f"pick_avg_10d_{arm}",
                        f"pick_hit_10d_{arm}",
                        f"overlap_oracle3_{arm}",
                        f"pick_avg_3d_{arm}",
                        f"n_miss_{arm}",
                    ]
                )
            for k in slow_daily_keys:
                if k in daily and k in daily_df.columns:
                    v = daily[k]
                    if pd.isna(v):
                        daily_df.at[idx, k] = np.nan
                    else:
                        daily_df.at[idx, k] = v
        else:
            daily_df = pd.concat([daily_df, pd.DataFrame([daily])], ignore_index=True)
        miss_df = miss_df[~((miss_df["reco_date"].astype(str) == key) & (miss_df["arm"].isin(SLOW_FILTER_ARMS)))]
        slow_miss = [m for m in miss if m["arm"] in SLOW_FILTER_ARMS]
        if slow_miss:
            miss_df = pd.concat([miss_df, pd.DataFrame(slow_miss)], ignore_index=True)
        updated += 1
        if updated == 1 or i % progress_every == 0 or i == len(dates):
            picks_df.to_csv(PICKS_CSV, index=False, encoding="utf-8-sig")
            daily_df.to_csv(DAILY_CSV, index=False, encoding="utf-8-sig")
            miss_df.to_csv(MISS_CSV, index=False, encoding="utf-8-sig")
            print(f"  slow backfill 进度 {i}/{len(dates)}，已更新 {updated} 日", flush=True)

    print(f"paper_ab slow filter 补录完成：更新 {updated} 日", flush=True)

def backfill_days(n: int) -> None:
    prices = _load_prices()
    dates = sorted(prices["trade_date"].unique())[-n:]
    daily_df = _load_csv(DAILY_CSV, DAILY_COLUMNS)
    logged = set(daily_df["reco_date"].astype(str)) if not daily_df.empty else set()
    for d in dates:
        key = pd.Timestamp(d).strftime("%Y-%m-%d")
        if key in logged:
            continue
        try:
            append_day(pd.Timestamp(d))
        except Exception as exc:
            print(f"backfill {key} 失败: {exc}")


def _fmt_metric(val: float, col: str) -> str:
    if pd.isna(val):
        return "—"
    if col.startswith("ret_"):
        return f"{val * 100:.1f}%"
    if col == "rank_today_v2":
        return f"{val:.1f}"
    return f"{val:.3f}"


def _window_profile_lines(prices: pd.DataFrame, daily: pd.DataFrame) -> list[str]:
    """5/15～5/29 窗口：重合率汇总 + oracle/各轨 Top10/池 因子画像。"""
    lines: list[str] = [
        "",
        f"## 固定窗口 {PROFILE_WINDOW_START}～{PROFILE_WINDOW_END}",
        "",
        "仅含已有完整 **3 日前瞻收益** 的交易日（与未来 3 日涨幅 Top10 可比）。",
        "",
    ]
    if prices.empty or daily.empty:
        lines.append("_数据不足，跳过窗口统计。_")
        return lines

    d = daily.copy()
    d["reco_date"] = pd.to_datetime(d["reco_date"])
    w0 = pd.Timestamp(PROFILE_WINDOW_START)
    w1 = pd.Timestamp(PROFILE_WINDOW_END)
    sub = d[(d["reco_date"] >= w0) & (d["reco_date"] <= w1)]
    sub = sub.dropna(subset=["pick_avg_3d_baseline"])
    if sub.empty:
        lines.append("_窗口内尚无完整 3 日收益日。_")
        return lines

    n_days = len(sub)
    lines.append(f"有效交易日：**{n_days}** 天")
    lines.append("")
    lines.append("### 与未来 3 日涨幅 Top10 平均重合")
    lines.append("")
    lines.append("| arm | 平均重合/10 | vs baseline |")
    lines.append("|-----|-------------|-------------|")
    b_ov = float(sub["overlap_oracle3_baseline"].mean())
    for arm in ARMS:
        col = _overlap_col(arm)
        if col not in sub.columns:
            continue
        ov = float(sub[col].mean())
        delta = ov - b_ov if arm != "baseline" else 0.0
        delta_s = f"{delta:+.2f}" if arm != "baseline" else "—"
        lines.append(f"| {ARM_LABELS.get(arm, arm)} | {ov:.2f} | {delta_s} |")

    v3_col = _overlap_col("experiment_v3")
    for arm in ("experiment_breakout", "experiment_mix_ret20_30"):
        col = _overlap_col(arm)
        if col not in sub.columns or v3_col not in sub.columns:
            continue
        diff = float(sub[col].mean()) - float(sub[v3_col].mean())
        lines.append(
            f"- **{ARM_LABELS[arm]} − v3**：{diff:+.2f}/10（窗口均值）"
        )

    buckets: dict[str, list[pd.DataFrame]] = {
        "oracle_3d": [],
        "pool": [],
    }
    for arm in ARMS:
        buckets[f"pick_{arm}"] = []

    for reco_date in sorted(sub["reco_date"].unique()):
        day = prices[prices["trade_date"] == reco_date]
        day = day[day["ts_code"].isin(CANDIDATE_TS_CODES)]
        if len(day) < 50:
            continue
        scored = _score_day(day, prices, pd.Timestamp(reco_date))
        elig = scored["baseline"][_eligible_mask(scored["baseline"])].copy()
        if elig.empty:
            continue
        all_codes = list(elig["ts_code"].astype(str))
        fwd_map = _forward_returns(prices, pd.Timestamp(reco_date), all_codes)
        fwd3 = {
            c: fwd_map[c]["ret_3d"]
            for c in all_codes
            if c in fwd_map and pd.notna(fwd_map[c].get("ret_3d"))
        }
        oracle3 = _oracle_codes(elig, fwd3)
        if oracle3:
            buckets["oracle_3d"].append(elig[elig["ts_code"].astype(str).isin(oracle3)])
        buckets["pool"].append(elig)
        for arm in ARMS:
            top = _pick_top10(scored[arm], score_col=ARM_PICK_SCORE_COL[arm])
            if not top.empty:
                buckets[f"pick_{arm}"].append(top)

    lines.extend(["", "### 因子画像（窗口内日均）", ""])
    header = "| 因子 | oracle_3d | " + " | ".join(ARMS) + " | pool |"
    sep = "|------|-----------|" + "|".join(["--------"] * len(ARMS)) + "|------|"
    lines.append(header)
    lines.append(sep)

    for label, col in PROFILE_METRICS:
        if col not in prices.columns and col not in ("rank_today_v2", "score_v2", "score_trend_60"):
            continue
        o_val = np.nan
        if buckets["oracle_3d"]:
            odf = pd.concat(buckets["oracle_3d"], ignore_index=True)
            if col in odf.columns:
                o_val = _mean_metric(odf, col)
        p_val = np.nan
        if buckets["pool"]:
            pdf = pd.concat(buckets["pool"], ignore_index=True)
            if col in pdf.columns:
                p_val = _mean_metric(pdf, col)
        arm_vals = []
        for arm in ARMS:
            key = f"pick_{arm}"
            if not buckets[key]:
                arm_vals.append("—")
                continue
            adf = pd.concat(buckets[key], ignore_index=True)
            if col not in adf.columns:
                arm_vals.append("—")
            else:
                arm_vals.append(_fmt_metric(_mean_metric(adf, col), col))
        row = (
            f"| {label} | {_fmt_metric(o_val, col)} | "
            + " | ".join(arm_vals)
            + f" | {_fmt_metric(p_val, col)} |"
        )
        lines.append(row)

    lines.append("")
    lines.append(
        "_说明：oracle_3d 为事后 3 日涨幅 Top10；各 arm 列为该轨当日 Top10 因子均值；"
        "pool 为当日可评分子集。无 ret_10d 时 breakout/v3 短期腿用 ret_5d。_"
    )
    return lines


def _long_window_profile_lines(prices: pd.DataFrame, daily: pd.DataFrame) -> list[str]:
    """近 N 个有 3 日收益的有效日，对齐 score_improvement_test 45 日窗口。"""
    lines: list[str] = [
        "",
        f"## 扩展窗口（近 {LONG_WINDOW_VALID_DAYS} 个有效日）",
        "",
        "与 `analyze_score_improvements.py` §4 同口径：仅统计已有完整 3 日前瞻的交易日。",
        "",
    ]
    if prices.empty or daily.empty:
        lines.append("_数据不足，跳过。_")
        return lines

    d = daily.copy()
    d["reco_date"] = pd.to_datetime(d["reco_date"])
    sub = (
        d.dropna(subset=["pick_avg_3d_baseline"])
        .sort_values("reco_date")
        .tail(LONG_WINDOW_VALID_DAYS)
    )
    if sub.empty:
        lines.append("_尚无完整 3 日收益日。_")
        return lines

    n_days = len(sub)
    lines.append(f"有效交易日：**{n_days}** 天（{sub['reco_date'].min().date()} ~ {sub['reco_date'].max().date()}）")
    lines.append("")
    lines.append("### 与未来 3 日涨幅 Top10 平均重合")
    lines.append("")
    lines.append("| arm | 平均重合/10 | vs baseline |")
    lines.append("|-----|-------------|-------------|")
    b_ov = float(sub["overlap_oracle3_baseline"].mean())
    for arm in ARMS:
        col = _overlap_col(arm)
        if col not in sub.columns:
            continue
        ov = float(sub[col].mean())
        delta = ov - b_ov if arm != "baseline" else 0.0
        delta_s = f"{delta:+.2f}" if arm != "baseline" else "—"
        lines.append(f"| {ARM_LABELS.get(arm, arm)} | {ov:.2f} | {delta_s} |")

    v3_col = _overlap_col("experiment_v3")
    bo_col = _overlap_col("experiment_breakout")
    if bo_col in sub.columns and v3_col in sub.columns:
        diff = float(sub[bo_col].mean()) - float(sub[v3_col].mean())
        lines.append(f"- **breakout − v3**（{n_days}日）：{diff:+.2f}/10")
    lines.append("")
    return lines


PRIMARY_5D_ARMS = ("baseline", "experiment_v3_macd", "experiment_v3_old_weights")


def _primary_5d_report_lines(d: pd.DataFrame) -> list[str]:
    """主轨（5日）：baseline vs v3+macd（+ 旧权重对照），含滚动 10/30 日。"""
    lines = [
        "## 主轨（5日）",
        "",
        "生产 **baseline（v3.1 live）** vs 消融 **v3+macd（无反弹）**；**v3_old_w** 为旧权重对照。",
        "",
    ]
    if d.empty or "pick_avg_5d_baseline" not in d.columns:
        lines.append("_尚无 5 日前瞻数据_")
        return lines

    def _arm_row(sub: pd.DataFrame, label: str) -> str:
        parts = [label]
        for arm in PRIMARY_5D_ARMS:
            p5 = _pick_avg_5d_col(arm)
            h5 = _pick_hit_5d_col(arm)
            if p5 not in sub.columns or sub[p5].notna().sum() == 0:
                parts.append("—")
                continue
            avg = float(sub[p5].mean()) * 100
            hit = float(sub[h5].mean()) * 100 if h5 in sub.columns and sub[h5].notna().any() else float("nan")
            parts.append(f"{avg:+.2f}% / hit {hit:.0f}%" if not np.isnan(hit) else f"{avg:+.2f}%")
        return "| " + " | ".join(parts) + " |"

    header = "| 窗口 | baseline pick_5d / hit | v3+macd | v3_old_w |"
    sep = "|------|------------------------|---------|----------|"
    lines.extend([header, sep])

    sub_all = d.dropna(subset=["pick_avg_5d_baseline"])
    if not sub_all.empty:
        lines.append(_arm_row(sub_all, f"全样本({len(sub_all)}d)"))
    for w in (30, 10):
        sub = d.sort_values("reco_date").tail(w).dropna(subset=["pick_avg_5d_baseline"])
        if len(sub) >= 3:
            lines.append(_arm_row(sub, f"近{w}日({len(sub)}d)"))

    b_sub = sub_all if not sub_all.empty else d
    if not b_sub.empty:
        b5 = float(b_sub["pick_avg_5d_baseline"].mean()) * 100
        m5c = _pick_avg_5d_col("experiment_v3_macd")
        if m5c in b_sub.columns and b_sub[m5c].notna().any():
            m5 = float(b_sub[m5c].mean()) * 100
            lines.extend([
                "",
                f"- baseline 均 pick_5d：**{b5:+.2f}%** | v3+macd：**{m5:+.2f}%**（Δ {m5 - b5:+.2f}%）",
            ])
    lines.append("")
    return lines


def _mean_metric(df: pd.DataFrame, col: str) -> float:
    s = pd.to_numeric(df[col], errors="coerce")
    return float(s.mean()) if s.notna().any() else np.nan


def write_report() -> Path:
    daily = _load_csv(DAILY_CSV, DAILY_COLUMNS)
    miss = _load_csv(MISS_CSV, MISS_COLUMNS)
    picks = _load_csv(PICKS_CSV, PICK_COLUMNS)

    if not daily.empty and "reco_date" in daily.columns:
        daily = stamp_ml_lookahead_void(daily)
        try:
            n_void = int(daily[ML_VOID_COL].sum()) if ML_VOID_COL in daily.columns else None
            write_ml_void_notice(n_void=n_void, n_rows=len(daily))
            daily.to_csv(DAILY_CSV, index=False, encoding="utf-8-sig")
        except Exception as exc:
            print(f"⚠️ ML 臂作废标记写入失败: {exc}")
    else:
        write_ml_void_notice(n_void=0, n_rows=0)

    te = ml_model_train_end()
    lines = [
        "# Paper 对照周报（生产 5～10 日启动/反转分 + 实验轨 + TV MACD）",
        "",
        f"> **作废**：`experiment_ml_rank` / `_gated` / `experiment_v3_ml` 在 reco_date ≤ 模型 train_end（{te}）的数字含前视偏差，**不得用于晋升**。详见 `output/paper_ab_ml_arms_void.md`。真实水平见 `output/models/ml_rank_meta.json`。",
        "",
        f"生产 baseline 按 live `{PRIMARY_SCORE_COL}`（score_v3.1：数学+MACD+反弹）排序；`experiment_v3_macd` 为仅 MACD 混合消融；`experiment_v3_1d` 为旧次日口径对照。",
        "实验轨：v1 · v2 · v3_launch · breakout · mix30 · **macd_trend** · **v3+macd** · **v3_old_w** · **v3_1d**。",
        "",
        "主指标：**5 日/10 日 pick_avg 与 hit**；次日 hit_1d 与 3 日 oracle 保留对照。",
        "",
        "目标：找出 **漏选真龙头** 与 **误选高分惯性** 的原因，并给出可改项。",
        "",
    ]

    if daily.empty:
        lines.append("_尚无记录。由 `daily_core.py` 在 RUN_RESEARCH=1 时自动跑，或手动 `python feedback/paper_ab_engine.py --all`。_")
        REPORT_MD.write_text("\n".join(lines), encoding="utf-8")
        return REPORT_MD

    d = daily.copy()
    num_cols = ["oracle_avg_3d", "pool_avg_3d"]
    for arm in ARMS:
        oc = _overlap_col(arm)
        pc = _pick_avg_col(arm)
        p1 = _pick_avg_1d_col(arm)
        h1 = _pick_hit_1d_col(arm)
        for c in (oc, pc, p1, h1):
            if c in d.columns:
                num_cols.append(c)
    for c in num_cols:
        if c in d.columns:
            d[c] = pd.to_numeric(d[c], errors="coerce")
    n = len(d)
    ready = d["pick_avg_3d_baseline"].notna().sum()
    ready_1d = d["pick_avg_1d_baseline"].notna().sum()

    lines.extend(
        [
            f"**记录交易日**：{n} 天（其中 {ready_1d} 天已有 1 日前瞻，{ready} 天已有 3 日前瞻）",
            f"**区间**：{d['reco_date'].min()} ~ {d['reco_date'].max()}",
            "",
        ]
    )
    lines.extend(_primary_5d_report_lines(d))
    lines.extend(
        [
            "## 0. 次日表现（Top10 hit_1d / pick_avg_1d）",
            "",
            "| 指标 | "
            + " | ".join(ARM_LABELS.get(a, a) for a in ARMS)
            + " |",
            "|------|"
            + "|".join(["------"] * len(ARMS))
            + "|",
        ]
    )
    if ready_1d > 0:
        sub1 = d.dropna(subset=["pick_avg_1d_baseline"])
        hit_cells = []
        r1_cells = []
        for arm in ARMS:
            h1c, p1c = _pick_hit_1d_col(arm), _pick_avg_1d_col(arm)
            hit_cells.append(
                format_ml_metric(
                    arm,
                    f"{sub1[h1c].mean() * 100:.1f}%"
                    if h1c in sub1.columns and sub1[h1c].notna().any()
                    else "—",
                )
            )
            r1_cells.append(
                format_ml_metric(
                    arm,
                    f"{sub1[p1c].mean() * 100:+.2f}%"
                    if p1c in sub1.columns and sub1[p1c].notna().any()
                    else "—",
                )
            )
        lines.append("| Top10 次日上涨比例 hit_1d | " + " | ".join(hit_cells) + " |")
        lines.append("| Top10 事后1日均收益 | " + " | ".join(r1_cells) + " |")
    else:
        lines.append("_尚无 1 日前瞻数据_")
    ready_5d = d["pick_avg_5d_baseline"].notna().sum()
    ready_10d = d["pick_avg_10d_baseline"].notna().sum()
    lines.extend(
        [
            "",
            "## 0b. 5～10 日表现（Top10 pick_avg / hit）",
            "",
            "| 指标 | "
            + " | ".join(ARM_LABELS.get(a, a) for a in ARMS)
            + " |",
            "|------|"
            + "|".join(["------"] * len(ARMS))
            + "|",
        ]
    )
    if ready_5d > 0:
        sub5 = d.dropna(subset=["pick_avg_5d_baseline"])
        hit5 = []
        avg5 = []
        for arm in ARMS:
            h5c, p5c = _pick_hit_5d_col(arm), _pick_avg_5d_col(arm)
            hit5.append(
                format_ml_metric(
                    arm,
                    f"{sub5[h5c].mean() * 100:.1f}%"
                    if h5c in sub5.columns and sub5[h5c].notna().any()
                    else "—",
                )
            )
            avg5.append(
                format_ml_metric(
                    arm,
                    f"{sub5[p5c].mean() * 100:+.2f}%"
                    if p5c in sub5.columns and sub5[p5c].notna().any()
                    else "—",
                )
            )
        lines.append("| Top10 5日上涨比例 hit_5d | " + " | ".join(hit5) + " |")
        lines.append("| Top10 事后5日均收益 | " + " | ".join(avg5) + " |")
    else:
        lines.append("_尚无 5 日前瞻数据_")
    if ready_10d > 0:
        sub10 = d.dropna(subset=["pick_avg_10d_baseline"])
        hit10 = []
        avg10 = []
        for arm in ARMS:
            h10c, p10c = _pick_hit_10d_col(arm), _pick_avg_10d_col(arm)
            hit10.append(
                format_ml_metric(
                    arm,
                    f"{sub10[h10c].mean() * 100:.1f}%"
                    if h10c in sub10.columns and sub10[h10c].notna().any()
                    else "—",
                )
            )
            avg10.append(
                format_ml_metric(
                    arm,
                    f"{sub10[p10c].mean() * 100:+.2f}%"
                    if p10c in sub10.columns and sub10[p10c].notna().any()
                    else "—",
                )
            )
        lines.append("| Top10 10日上涨比例 hit_10d | " + " | ".join(hit10) + " |")
        lines.append("| Top10 事后10日均收益 | " + " | ".join(avg10) + " |")
    else:
        lines.append("_尚无 10 日前瞻数据_")

    lines.extend(["", "## 1. 全轨表现（有 3 日收益的天）", ""])
    if ready > 0:
        sub = d.dropna(subset=["pick_avg_3d_baseline"])
        lines.extend(
            [
                "| 指标 | "
                + " | ".join(ARM_LABELS.get(a, a) for a in ARMS)
                + " |",
                "|------|"
                + "|".join(["------"] * len(ARMS))
                + "|",
            ]
        )
        ov_cells = []
        p3_cells = []
        for arm in ARMS:
            oc, pc = _overlap_col(arm), _pick_avg_col(arm)
            ov_cells.append(
                format_ml_metric(arm, f"{sub[oc].mean():.2f}" if oc in sub.columns else "—")
            )
            p3_cells.append(
                format_ml_metric(
                    arm,
                    f"{sub[pc].mean() * 100:+.2f}%" if pc in sub.columns else "—",
                )
            )
        o_p3 = sub["oracle_avg_3d"].mean() * 100
        lines.append("| 与未来3日涨幅Top10重合 | " + " | ".join(ov_cells) + " |")
        lines.append("| Top10 事后3日均收益 | " + " | ".join(p3_cells) + " |")
        oracle_cells = [f"{o_p3:+.2f}%"] + ["—"] * (len(ARMS) - 1)
        lines.append("| 涨幅Top10均3日（上限） | " + " | ".join(oracle_cells) + " |")
    else:
        lines.append("| — | 待行情满3日 | " + " | ".join(["—"] * (len(ARMS) - 1)) + " |")

    lines.extend(["", "## 2. 漏选归因（事后涨幅Top10但未进Top10）", ""])
    if miss.empty:
        lines.append("_暂无 miss 明细。_")
    else:
        m = miss[miss["kind"] == "miss_oracle"].copy()
        for arm in ARMS:
            ma = m[m["arm"] == arm]
            if ma.empty:
                continue
            lines.append(f"### {arm}")
            tags: Counter[str] = Counter()
            for raw in ma["reason_tags"].dropna().astype(str):
                for t in raw.split(","):
                    if t:
                        tags[t] += 1
            for tag, cnt in tags.most_common(8):
                lines.append(f"- `{tag}`: {cnt} 次")
            lines.append("")

    lines.extend(["## 3. 误选归因（进Top10但不在涨幅Top10）", ""])
    if not miss.empty:
        fp = miss[miss["kind"] == "false_positive"]
        for arm in ARMS:
            fa = fp[fp["arm"] == arm]
            if fa.empty:
                continue
            lines.append(f"### {arm}")
            tags = Counter()
            for raw in fa["reason_tags"].dropna().astype(str):
                for t in raw.split(","):
                    if t:
                        tags[t] += 1
            for tag, cnt in tags.most_common(6):
                lines.append(f"- `{tag}`: {cnt} 次")
            lines.append("")

    lines.extend(["## 4. 改进动作（按归因自动建议）", ""])
    actions: list[str] = []
    if not miss.empty:
        m_all = miss[miss["kind"] == "miss_oracle"]
        tags_all: Counter[str] = Counter()
        for raw in m_all["reason_tags"].dropna().astype(str):
            for t in raw.split(","):
                tags_all[t] += 1
        if tags_all.get("low_ret_60d", 0) + tags_all.get("weak_trend_60", 0) >= 3:
            actions.append(
                "中期动量/趋势权重过高：继续 paper 实验 ret20_blend，并评估 **降低 ret_60d 权重** 或 **低60日+高10日** 条件加分。"
            )
        if tags_all.get("strong_ret_20d", 0) >= 3:
            actions.append(
                "短期动量强但总分低：v2 已 **仅在 ret_60d<中位数** 时做 40% ret20 融合；paper 观察 experiment_v2 是否提升重合。"
            )
        if tags_all.get("not_rank_eligible", 0) >= 2:
            actions.append(
                "CTA/进榜过滤误杀：检查 `score_eligible_rank` 与 `CTA_SHARPE_MIN`；对无回测标的 missing_norm 是否合理。"
            )
        if tags_all.get("weak_pullback", 0) >= 3:
            actions.append(
                "回踩分为 0 的爆发股漏选：对 `score_pullback_20` 极低但 ret_10d/ret_20d 顶尖标的加 **突破豁免** 或连续回踩分。"
            )
        fp_all = miss[miss["kind"] == "false_positive"]
        ftags: Counter[str] = Counter()
        for raw in fp_all["reason_tags"].dropna().astype(str):
            for t in raw.split(","):
                ftags[t] += 1
        if ftags.get("high_ret_60_inertia", 0) >= 3:
            actions.append(
                "误选「涨多了」的惯性股：v2 扣 0.08、v3 扣 0.12；观察 experiment_v3 false_positive 是否下降。"
            )
        actions.append(
            "v3_launch（launch_boost）：微调惯性/启动；score_v3 为候选主分列；breakout / mix30 为替换式排序，见固定窗口对比。"
        )
    if ready > 0:
        sub = d.dropna(subset=["pick_avg_3d_baseline"])
        b_ov = float(sub["overlap_oracle3_baseline"].mean())
        b_p3 = float(sub["pick_avg_3d_baseline"].mean()) * 100
        best_ov = b_ov
        best_arm = "baseline"
        for arm in EXPERIMENT_ARMS:
            if arm in PAPER_ONLY_ARMS:
                continue
            col, pcol = _overlap_col(arm), _pick_avg_col(arm)
            if col not in sub.columns:
                continue
            ov = float(sub[col].mean())
            p3 = float(sub[pcol].mean()) * 100 if pcol in sub.columns else b_p3
            if ov > best_ov + 0.03 and p3 > b_p3:
                best_ov, best_arm = ov, arm
        if best_arm != "baseline":
            actions.append(
                f"{ARM_LABELS.get(best_arm, best_arm)} 在重合与事后收益上领先基线："
                "满 2 周后可优先考虑并进 core 或双榜。"
            )
        v3c = _overlap_col("experiment_v3")
        for arm in ("experiment_breakout", "experiment_mix_ret20_30"):
            col = _overlap_col(arm)
            if col not in sub.columns or v3c not in sub.columns:
                continue
            diff = float(sub[col].mean()) - float(sub[v3c].mean())
            label = ARM_LABELS[arm]
            if diff >= 0.15:
                actions.append(
                    f"固定窗口 {label} 明显优于 v3（+{diff:.2f}/10）：优先 paper 观察 {label}，讨论进 core/双榜。"
                )
            elif diff <= -0.05:
                actions.append(
                    f"固定窗口 {label} 未优于 v3：暂不以 {label} 替换 v3。"
                )

    if not actions:
        actions.append("样本仍少：继续每日 `--all`，满 5 个有 3 日收益日再决策。")

    for i, a in enumerate(actions, 1):
        lines.append(f"{i}. {a}")

    prices = _load_prices()
    lines.extend(_window_profile_lines(prices, d))
    lines.extend(_long_window_profile_lines(prices, d))

    lines.extend(
        [
            "",
            "## 5. 最近一日",
            "",
        ]
    )
    last = d.iloc[-1]
    lines.append(f"- 日期：{last['reco_date']}")
    for arm in EXPERIMENT_ARMS:
        col = f"top10_overlap_baseline_{arm}"
        lines.append(
            f"- baseline↔{ARM_LABELS.get(arm, arm)} 重合：{last.get(col, '—')}/10"
        )
    lines.append(f"- 仅 baseline：{last.get('baseline_only') or '—'}")
    for arm in EXPERIMENT_ARMS:
        col = f"{arm}_only"
        val = last.get(col)
        if val is not None and str(val) not in ("", "nan"):
            lines.append(f"- 仅 {ARM_LABELS.get(arm, arm)}：{val}")

    lines.extend(audit_report_lines(recent_days=120))

    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告: {REPORT_MD}")
    return REPORT_MD


def main() -> None:
    parser = argparse.ArgumentParser(description="Paper AB：生产 vs ret20 实验")
    parser.add_argument("--append-day", action="store_true", help="追加最新交易日")
    parser.add_argument("--refresh-returns", action="store_true", help="补 slow filter 臂 + 收益（默认不重跑全部 arm）")
    parser.add_argument("--refresh-full", action="store_true", help="重跑全部 arm（慢，~10min+）")
    parser.add_argument("--backfill-slow-arms", action="store_true", help="仅补 experiment_v3_*_filter 三臂")
    parser.add_argument("--report", action="store_true", help="写 output/paper_ab_weekly_report.md")
    parser.add_argument("--backfill", type=int, metavar="N", help="补录最近 N 个交易日（建议 ≤60；N 超过文件已有范围会向更早历史延伸，勿用大值）")
    parser.add_argument("--risk-audit", action="store_true", help="V3 风控 vs raw 审计")
    parser.add_argument("--all", action="store_true", help="append + refresh + report + risk audit")
    args = parser.parse_args()

    if args.all:
        args.append_day = True
        args.refresh_returns = True
        args.report = True
        args.risk_audit = True

    if args.backfill:
        backfill_days(args.backfill)
    if args.append_day:
        append_day()
    if args.backfill_slow_arms:
        backfill_slow_filter_arms()
    if args.refresh_returns:
        refresh_returns(full_rescore=args.refresh_full)
    if args.report:
        write_report()
    if args.risk_audit:
        write_audit_report(recent_days=120)

    if not any(
        [args.append_day, args.refresh_returns, args.refresh_full, args.backfill_slow_arms, args.report, args.backfill, args.all]
    ):
        parser.print_help()


if __name__ == "__main__":
    main()
