# -*- coding: utf-8 -*-
"""
推荐表现记录 + 因子周度反馈 + 个股因子方向画像。

研究/复盘层：不修改 score_v2 主链路，不自动改写统一评分。
运行：python feedback/factor_feedback_engine.py
"""

from __future__ import annotations

import argparse

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from generate_position_action_plan import assign_pos_stage, build_score_group_map

OUTPUT_DIR = ROOT / "output"
RECO_LOG_CSV = OUTPUT_DIR / "reco_performance_log.csv"
WEEKLY_CSV = OUTPUT_DIR / "factor_weekly_feedback.csv"
PROFILE_CSV = OUTPUT_DIR / "stock_factor_profile.csv"

INPUT_TOP10 = OUTPUT_DIR / "signal_demo_top10.csv"
INPUT_ALL = OUTPUT_DIR / "signal_demo_all.csv"
INPUT_PRICES = ROOT / "data" / "input_data_with_factors.csv"

WEEKLY_WINDOW_DAYS = 5
WEEKLY_WINDOW_DAYS_ALT = 10
STOCK_MIN_SAMPLE = 8
WEEKLY_MIN_SAMPLE = 5

HIGH_BUCKET_Q = 0.7
LOW_BUCKET_Q = 0.3

HIT_1D_THRESHOLD = 0.02
HIT_3D_THRESHOLD = 0.03
HIT_5D_THRESHOLD = 0.05
HIT_3D_MAX_UP_ALT = 0.05

PROFILE_CORR_POS = 0.1
PROFILE_CORR_NEG = -0.1

# 周度 spread 相对长期分布（按「每个推荐日横截面」积累 spread 序列）
SPREAD_Z_MIN_HISTORY = 3
SPREAD_Z_STD_FLOOR = 1e-6

FACTOR_NAMES = [
    "ret_60d",
    "bias_ma20",
    "vol_20d",
    "vol_60d",
    "vol_ratio_5_20",
    "score_pullback_20",
    "score_trend_60",
]

RECO_LOG_COLUMNS = [
    "reco_date",
    "ts_code",
    "name",
    "score_v2",
    "score_group",
    "pos_stage",
    "rank_today_v2",
    "ret_60d",
    "bias_ma20",
    "vol_20d",
    "vol_60d",
    "vol_ratio_5_20",
    "score_pullback_20",
    "score_trend_60",
    "factor_snapshot_json",
    "ret_1d",
    "ret_3d",
    "ret_5d",
    "max_up_5d",
    "max_down_5d",
    "hit_1d",
    "hit_3d",
    "hit_5d",
    # ↓ 2026-09-05 新增：可执行口径 + 池内超额基准。
    #   旧字段 ret_3d / hit_3d 有两个已确认缺陷，**保留仅为兼容展示，禁止用于决策**：
    #   ① 买入基准是 **T 日收盘**，但推荐 T 日盘后才出 → **不可执行（含前视）**。
    #   ② hit_3d 是「3 日收益 > 3% 或 5 日内最高涨 > 5%」的**达标率**，不是胜率；
    #      却被 reco_memory 当成胜率去比 0.45 / 0.58 阈值 → 口径错配，必然判 defensive。
    #   新字段口径 = T+1 开盘买 → 持有 n 个交易日收盘卖，与 §3.5 回测**完全一致**。
    "exec_ret_3d",      # 可执行口径绝对收益
    "bench_ret_3d",     # 同窗口「池内其余」均值（严格排除自身）
    "excess_3d",        # = exec_ret_3d − bench_ret_3d ← **决策只认这个**
    "win_3d",           # 真胜率分子：exec_ret_3d > 0
    "win_excess_3d",    # 超额胜率分子：excess_3d > 0 ← 最有意义
]


def load_reco_logs() -> pd.DataFrame:
    if not RECO_LOG_CSV.exists():
        return pd.DataFrame(columns=RECO_LOG_COLUMNS)
    df = pd.read_csv(RECO_LOG_CSV)
    for col in RECO_LOG_COLUMNS:
        if col not in df.columns:
            df[col] = np.nan
    return df


def _load_prices() -> pd.DataFrame:
    if not INPUT_PRICES.exists():
        return pd.DataFrame()
    df = pd.read_csv(INPUT_PRICES)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df.sort_values(["ts_code", "trade_date"])


def _load_latest_top10() -> pd.DataFrame:
    if not INPUT_TOP10.exists():
        raise FileNotFoundError(f"未找到 {INPUT_TOP10}，请先运行 signal_demo.py")
    df = pd.read_csv(INPUT_TOP10)
    if df.empty:
        # DEFCON 风控日（skip_new_entries）无推荐是设计内行为，返回空表让调用方跳过
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    return df


def _load_all_for_date(reco_date: pd.Timestamp) -> pd.DataFrame | None:
    if not INPUT_ALL.exists():
        return None
    df = pd.read_csv(INPUT_ALL)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    day = df[df["trade_date"] == reco_date]
    return day if not day.empty else None


def _load_factors_for_date(reco_date: pd.Timestamp) -> pd.DataFrame | None:
    """补充 vol_ratio_5_20 等技术面字段（signal_demo_all 可能不含）。"""
    if not INPUT_PRICES.exists():
        return None
    df = pd.read_csv(INPUT_PRICES)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    day = df[df["trade_date"] == reco_date]
    if day.empty:
        return None
    cols = ["ts_code", "vol_ratio_5_20", "vol_20d", "vol_60d", "bias_ma20", "ret_60d"]
    keep = [c for c in cols if c in day.columns]
    return day[keep].drop_duplicates(subset=["ts_code"])


def _factor_snapshot(row: pd.Series) -> str:
    payload = {}
    for f in FACTOR_NAMES + ["score_v2", "vol_factor", "score_ram_60"]:
        if f in row.index:
            v = row[f]
            if pd.notna(v):
                try:
                    payload[f] = round(float(v), 6)
                except (TypeError, ValueError):
                    payload[f] = None
    return json.dumps(payload, ensure_ascii=False)


def append_daily_reco_log(existing: pd.DataFrame | None = None) -> pd.DataFrame:
    log = existing.copy() if existing is not None else load_reco_logs()
    top = _load_latest_top10()
    if top.empty:
        # DEFCON 风控日（skip_new_entries）无推荐是设计内行为，跳过追加
        print(f"signal_demo_top10 为空（风控日跳过推荐日志）")
        return log
    reco_date = top["trade_date"].iloc[0]
    reco_str = reco_date.strftime("%Y-%m-%d")

    if not log.empty and "reco_date" in log.columns:
        logged = set(log["reco_date"].astype(str).str[:10])
        if reco_str in logged:
            print(f"推荐日 {reco_str} 已在 reco_performance_log，跳过追加")
            return log

    all_day = _load_all_for_date(reco_date)
    fac_day = _load_factors_for_date(reco_date)
    sg_map = build_score_group_map(all_day)

    new_rows = []
    for _, r in top.iterrows():
        code = str(r["ts_code"])
        merged = r.to_dict()
        if all_day is not None:
            match = all_day[all_day["ts_code"] == code]
            if not match.empty:
                for c in match.columns:
                    merged[c] = match.iloc[0][c]
        if fac_day is not None:
            match_f = fac_day[fac_day["ts_code"] == code]
            if not match_f.empty:
                for c in match_f.columns:
                    if c != "ts_code":
                        merged[c] = match_f.iloc[0][c]

        h = {
            "ts_code": code,
            "name": merged.get("name", ""),
            "score_v2": merged.get("score_v2"),
            "ret_60d": merged.get("ret_60d"),
            "bias_ma20": merged.get("bias_ma20"),
            "score_pullback_20": merged.get("score_pullback_20"),
        }
        pos_stage = assign_pos_stage(h)

        row = {
            "reco_date": reco_str,
            "ts_code": code,
            "name": merged.get("name", ""),
            "score_v2": merged.get("score_v2"),
            "score_group": sg_map.get(code, ""),
            "pos_stage": pos_stage,
            "rank_today_v2": merged.get("rank_today_v2"),
            "ret_60d": merged.get("ret_60d"),
            "bias_ma20": merged.get("bias_ma20"),
            "vol_20d": merged.get("vol_20d"),
            "vol_60d": merged.get("vol_60d"),
            "vol_ratio_5_20": merged.get("vol_ratio_5_20"),
            "score_pullback_20": merged.get("score_pullback_20"),
            "score_trend_60": merged.get("score_trend_60"),
            "factor_snapshot_json": _factor_snapshot(pd.Series(merged)),
        }
        new_rows.append(row)

    if new_rows:
        log = pd.concat([log, pd.DataFrame(new_rows)], ignore_index=True)
        print(f"追加推荐记录 {len(new_rows)} 条（reco_date={reco_str}）")
    return log


def _pool_forward_stats(px: pd.DataFrame, n: int = 3) -> dict:
    """池内基准：每只票 T+1 开盘买 → 持有 n 个交易日收盘卖 的收益，
    按 reco_date 聚合为 (sum, count)，供「池内其余」严格口径使用：

        bench_excluding_self = (sum − own) / (count − 1)

    铁律 17：pivot 后**行=股票、列=日期**，沿时间轴移动**必须显式 axis=1**，
    否则算的是「相邻两只股票价格之比」→ 数字离谱但格式正常。
    """
    wo = px.pivot_table(index="ts_code", columns="trade_date", values="open", aggfunc="last")
    wc = px.pivot_table(index="ts_code", columns="trade_date", values="close", aggfunc="last")
    wo, wc = wo.sort_index(axis=1), wc.sort_index(axis=1)
    buy = wo.shift(-1, axis=1)              # T+1 开盘
    sell = wc.shift(-(1 + n), axis=1)       # 持有 n 个交易日后的收盘
    r = (sell / buy - 1.0).replace([np.inf, -np.inf], np.nan)
    # 取值范围断言：单期个股收益中位数应在 ±10% 内，否则就是轴向错了
    med = float(np.nanmedian(r.values))
    if not (-0.10 <= med <= 0.10):
        raise RuntimeError(f"池内前向收益中位数异常 {med:.4f}（期望 ±10% 内）→ 疑似轴向错误")
    out = {}
    for dt in r.columns:
        col = r[dt].dropna()
        out[dt] = (float(col.sum()), int(len(col)))
    return out


def attach_forward_returns(log: pd.DataFrame, prices: pd.DataFrame | None = None) -> pd.DataFrame:
    if log.empty:
        return log

    px = prices if prices is not None else _load_prices()
    if px.empty:
        print("warning: 无行情文件，跳过 forward returns 回填")
        return log

    out = log.copy()
    out["reco_date"] = pd.to_datetime(out["reco_date"])

    # 池内基准（T+1 开盘 → 持有 3 日收盘），按 reco_date 缓存 (sum, count)
    pool_stats = _pool_forward_stats(px, n=3)

    ret_1d, ret_3d, ret_5d = [], [], []
    max_up, max_down = [], []
    hit_1d, hit_3d, hit_5d = [], [], []
    exec_ret_3d, bench_ret_3d, excess_3d = [], [], []
    win_3d, win_excess_3d = [], []

    def _append_blanks():
        """一次性补齐全部输出列表，避免新增字段时漏 append 导致长度失配。"""
        for arr in (ret_1d, ret_3d, ret_5d, max_up, max_down,
                    hit_1d, hit_3d, hit_5d,
                    exec_ret_3d, bench_ret_3d, excess_3d,
                    win_3d, win_excess_3d):
            arr.append(np.nan)

    for _, row in out.iterrows():
        code = str(row["ts_code"])
        rd = row["reco_date"]
        hist = px[px["ts_code"] == code].sort_values("trade_date")
        if hist.empty:
            _append_blanks()
            continue

        base_rows = hist[hist["trade_date"] == rd]
        if base_rows.empty:
            _append_blanks()
            continue

        base_close = float(base_rows.iloc[-1]["close"])
        future = hist[hist["trade_date"] > rd].reset_index(drop=True)

        def _ret_n(n: int):
            if len(future) < n:
                return np.nan
            return float(future.iloc[n - 1]["close"] / base_close - 1)

        r1, r3, r5 = _ret_n(1), _ret_n(3), _ret_n(5)
        ret_1d.append(r1)
        ret_3d.append(r3)
        ret_5d.append(r5)

        win = future.head(5)
        if len(win) and base_close > 0:
            max_up.append(float(win["high"].max() / base_close - 1))
            max_down.append(float(win["low"].min() / base_close - 1))
        else:
            max_up.append(np.nan)
            max_down.append(np.nan)

        h1 = int(r1 > HIT_1D_THRESHOLD) if pd.notna(r1) else np.nan
        mu = max_up[-1]
        h3 = np.nan
        if pd.notna(r3) or pd.notna(mu):
            h3 = int(
                (pd.notna(r3) and r3 > HIT_3D_THRESHOLD)
                or (pd.notna(mu) and mu > HIT_3D_MAX_UP_ALT)
            )
        h5 = int(r5 > HIT_5D_THRESHOLD) if pd.notna(r5) else np.nan

        hit_1d.append(h1)
        hit_3d.append(h3)
        hit_5d.append(h5)

        # ---- 可执行口径 + 池内超额（新增，供 reco_memory 决策使用）----
        # 买入基准 = T+1 **开盘**（T 日盘后才出推荐，T 日收盘买不到）；
        # 持有 3 个交易日 → 卖在 future.iloc[3]（future.iloc[0] 是 T+1）。
        if len(future) > 3 and float(future.iloc[0]["open"]) > 0:
            buy_px = float(future.iloc[0]["open"])
            er3 = float(future.iloc[3]["close"] / buy_px - 1)
            exec_ret_3d.append(er3)
            win_3d.append(int(er3 > 0))
            st = pool_stats.get(rd)
            if st and st[1] > 1:
                # 严格口径：池内**其余**（排除自身）
                bench = (st[0] - er3) / (st[1] - 1)
                bench_ret_3d.append(float(bench))
                excess_3d.append(float(er3 - bench))
                win_excess_3d.append(int(er3 - bench > 0))
            else:
                bench_ret_3d.append(np.nan)
                excess_3d.append(np.nan)
                win_excess_3d.append(np.nan)
        else:
            exec_ret_3d.append(np.nan)
            bench_ret_3d.append(np.nan)
            excess_3d.append(np.nan)
            win_3d.append(np.nan)
            win_excess_3d.append(np.nan)

    out["ret_1d"] = ret_1d
    out["ret_3d"] = ret_3d
    out["ret_5d"] = ret_5d
    out["max_up_5d"] = max_up
    out["max_down_5d"] = max_down
    out["hit_1d"] = hit_1d
    out["hit_3d"] = hit_3d
    out["hit_5d"] = hit_5d
    out["exec_ret_3d"] = exec_ret_3d
    out["bench_ret_3d"] = bench_ret_3d
    out["excess_3d"] = excess_3d
    out["win_3d"] = win_3d
    out["win_excess_3d"] = win_excess_3d
    # 长度失配会静默错位（把 A 票的收益记到 B 票头上），必须显式拦
    n_rows = len(out)
    for name, arr in (("ret_3d", ret_3d), ("exec_ret_3d", exec_ret_3d),
                      ("excess_3d", excess_3d), ("win_excess_3d", win_excess_3d)):
        if len(arr) != n_rows:
            raise RuntimeError(f"字段 {name} 长度 {len(arr)} ≠ 行数 {n_rows}")
    out["reco_date"] = out["reco_date"].dt.strftime("%Y-%m-%d")
    return out


def _safe_corr(x: pd.Series, y: pd.Series) -> float:
    mask = x.notna() & y.notna()
    if mask.sum() < 3:
        return np.nan
    if x[mask].std() == 0 or y[mask].std() == 0:
        return np.nan
    return float(x[mask].corr(y[mask]))


def _bucket_spread(df: pd.DataFrame, factor: str, ret_col: str = "ret_3d") -> tuple[float, float, float]:
    sub = df[[factor, ret_col]].dropna()
    if len(sub) < WEEKLY_MIN_SAMPLE:
        return np.nan, np.nan, np.nan
    hi = sub[factor].quantile(HIGH_BUCKET_Q)
    lo = sub[factor].quantile(LOW_BUCKET_Q)
    high_avg = sub.loc[sub[factor] >= hi, ret_col].mean()
    low_avg = sub.loc[sub[factor] <= lo, ret_col].mean()
    if pd.isna(high_avg) or pd.isna(low_avg):
        spread = np.nan
    else:
        spread = float(high_avg - low_avg)
    return (
        float(high_avg) if pd.notna(high_avg) else np.nan,
        float(low_avg) if pd.notna(low_avg) else np.nan,
        spread,
    )


def _confidence_tag(sample_count: int, corr_3d: float) -> str:
    if sample_count < WEEKLY_MIN_SAMPLE:
        return "low"
    if sample_count >= 20 and pd.notna(corr_3d) and abs(corr_3d) >= 0.2:
        return "high"
    if sample_count >= 10:
        return "mid"
    return "low"


def _direction_tag_stock(corr_3d: float, spread: float, n: int) -> str:
    if n < STOCK_MIN_SAMPLE:
        return "insufficient_sample"
    if pd.isna(corr_3d) and pd.isna(spread):
        return "insufficient_sample"
    if pd.notna(corr_3d) and corr_3d > PROFILE_CORR_POS and pd.notna(spread) and spread > 0:
        return "positive"
    if pd.notna(corr_3d) and corr_3d < PROFILE_CORR_NEG and pd.notna(spread) and spread < 0:
        return "negative"
    return "mixed"


def _direction_tag_weekly(corr_3d: float, spread: float, n: int) -> str:
    if n < WEEKLY_MIN_SAMPLE:
        return "insufficient_sample"
    pos = (pd.notna(corr_3d) and corr_3d > PROFILE_CORR_POS) and (pd.notna(spread) and spread > 0)
    neg = (pd.notna(corr_3d) and corr_3d < PROFILE_CORR_NEG) and (pd.notna(spread) and spread < 0)
    if pos and not neg:
        return "positive"
    if neg and not pos:
        return "negative"
    if pd.notna(corr_3d) and abs(corr_3d) > 0.15:
        return "positive" if corr_3d > 0 else "negative"
    return "mixed"


def _mean_ret_3d_all(df: pd.DataFrame) -> float:
    if df.empty or "ret_3d" not in df.columns:
        return np.nan
    s = pd.to_numeric(df["ret_3d"], errors="coerce").dropna()
    if s.empty:
        return np.nan
    return float(s.mean())


def _reco_dates_in_window(log: pd.DataFrame, window_days: int) -> set[pd.Timestamp]:
    sample = _window_sample(log, window_days)
    if sample.empty:
        return set()
    return set(pd.to_datetime(sample["reco_date"]).dropna().unique())


def _historical_spread_series(
    log: pd.DataFrame,
    factor: str,
    exclude_dates: set[pd.Timestamp],
) -> list[float]:
    """
    长期 spread 分布：每个历史推荐日（不在近期窗口内）算一次高低分位差。
    样本不足的日子跳过。
    """
    if log.empty or factor not in log.columns or "reco_date" not in log.columns:
        return []

    df = log.copy()
    df["reco_date"] = pd.to_datetime(df["reco_date"])
    if "ret_3d" in df.columns:
        df["ret_3d"] = pd.to_numeric(df["ret_3d"], errors="coerce")
    df[factor] = pd.to_numeric(df[factor], errors="coerce")

    spreads: list[float] = []
    for rd in sorted(df["reco_date"].dropna().unique()):
        if rd in exclude_dates:
            continue
        day = df[df["reco_date"] == rd]
        _, _, spread = _bucket_spread(day, factor)
        if pd.notna(spread):
            spreads.append(float(spread))
    return spreads


def _spread_zscore(recent_spread: float, hist_spreads: list[float]) -> tuple[float, float, float, int]:
    """返回 (zscore, hist_mean, hist_std, hist_count)。"""
    n = len(hist_spreads)
    if pd.isna(recent_spread) or n < SPREAD_Z_MIN_HISTORY:
        return np.nan, np.nan, np.nan, n

    arr = np.asarray(hist_spreads, dtype=float)
    mu = float(arr.mean())
    std = float(arr.std(ddof=1)) if n > 1 else 0.0
    if std < SPREAD_Z_STD_FLOOR:
        return np.nan, mu, std, n
    z = float((recent_spread - mu) / std)
    return z, mu, std, n


def _window_sample(log: pd.DataFrame, window_days: int) -> pd.DataFrame:
    if log.empty or "reco_date" not in log.columns:
        return log.iloc[0:0]
    df = log.copy()
    df["reco_date"] = pd.to_datetime(df["reco_date"])
    dates = sorted(df["reco_date"].dropna().unique())
    if not len(dates):
        return df.iloc[0:0]
    use = dates[-window_days:] if len(dates) >= window_days else dates
    return df[df["reco_date"].isin(use)]


def build_weekly_factor_feedback(log: pd.DataFrame, window_days: int | None = None) -> pd.DataFrame:
    window_days = window_days or WEEKLY_WINDOW_DAYS
    sample = _window_sample(log, window_days)
    if sample.empty:
        return pd.DataFrame()

    window_start = sample["reco_date"].min().strftime("%Y-%m-%d")
    window_end = sample["reco_date"].max().strftime("%Y-%m-%d")
    mean_ret_3d_all = _mean_ret_3d_all(sample)
    exclude_dates = _reco_dates_in_window(log, window_days)
    rows = []

    for factor in FACTOR_NAMES:
        if factor not in sample.columns:
            continue
        sub = sample.copy()
        for c in ("ret_1d", "ret_3d", "ret_5d"):
            if c in sub.columns:
                sub[c] = pd.to_numeric(sub[c], errors="coerce")
        sub[factor] = pd.to_numeric(sub[factor], errors="coerce")
        n = int(sub[[factor, "ret_3d"]].dropna().shape[0])

        corr_1d = _safe_corr(sub[factor], sub["ret_1d"]) if "ret_1d" in sub.columns else np.nan
        corr_3d = _safe_corr(sub[factor], sub["ret_3d"]) if "ret_3d" in sub.columns else np.nan
        corr_5d = _safe_corr(sub[factor], sub["ret_5d"]) if "ret_5d" in sub.columns else np.nan
        hi, lo, spread = _bucket_spread(sub, factor)
        hist_spreads = _historical_spread_series(log, factor, exclude_dates)
        spread_z, lt_mean, lt_std, lt_n = _spread_zscore(spread, hist_spreads)

        rows.append(
            {
                "factor_name": factor,
                "sample_count": n,
                "corr_1d": round(corr_1d, 4) if pd.notna(corr_1d) else np.nan,
                "corr_3d": round(corr_3d, 4) if pd.notna(corr_3d) else np.nan,
                "corr_5d": round(corr_5d, 4) if pd.notna(corr_5d) else np.nan,
                "high_bucket_avg_ret_3d": round(hi, 6) if pd.notna(hi) else np.nan,
                "low_bucket_avg_ret_3d": round(lo, 6) if pd.notna(lo) else np.nan,
                "spread_ret_3d": round(spread, 6) if pd.notna(spread) else np.nan,
                "mean_ret_3d_all": round(mean_ret_3d_all, 6) if pd.notna(mean_ret_3d_all) else np.nan,
                "factor_bucket_spread_zscore": round(spread_z, 4) if pd.notna(spread_z) else np.nan,
                "long_term_spread_mean": round(lt_mean, 6) if pd.notna(lt_mean) else np.nan,
                "long_term_spread_std": round(lt_std, 6) if pd.notna(lt_std) else np.nan,
                "spread_hist_count": lt_n,
                "direction_tag_recent": _direction_tag_weekly(corr_3d, spread, n),
                "confidence_tag": _confidence_tag(n, corr_3d),
                "window_start": window_start,
                "window_end": window_end,
                "window_days": window_days,
            }
        )

    return pd.DataFrame(rows)


def build_stock_factor_profiles(log: pd.DataFrame) -> pd.DataFrame:
    if log.empty:
        return pd.DataFrame()

    df = log.copy()
    for c in FACTOR_NAMES + ["ret_1d", "ret_3d", "ret_5d"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")

    rows = []
    for code, g_stock in df.groupby("ts_code"):
        name = g_stock["name"].iloc[0] if "name" in g_stock.columns and len(g_stock) else ""
        for factor in FACTOR_NAMES:
            if factor not in g_stock.columns:
                continue
            sub = g_stock[[factor, "ret_1d", "ret_3d", "ret_5d"]].dropna(subset=[factor])
            n = len(sub)
            corr_1d = _safe_corr(sub[factor], sub["ret_1d"])
            corr_3d = _safe_corr(sub[factor], sub["ret_3d"])
            corr_5d = _safe_corr(sub[factor], sub["ret_5d"])
            hi, lo, spread = _bucket_spread(sub, factor)

            rows.append(
                {
                    "ts_code": code,
                    "name": name,
                    "factor_name": factor,
                    "sample_count": n,
                    "corr_1d": round(corr_1d, 4) if pd.notna(corr_1d) else np.nan,
                    "corr_3d": round(corr_3d, 4) if pd.notna(corr_3d) else np.nan,
                    "corr_5d": round(corr_5d, 4) if pd.notna(corr_5d) else np.nan,
                    "high_bucket_avg_ret_3d": round(hi, 6) if pd.notna(hi) else np.nan,
                    "low_bucket_avg_ret_3d": round(lo, 6) if pd.notna(lo) else np.nan,
                    "spread_ret_3d": round(spread, 6) if pd.notna(spread) else np.nan,
                    "direction_tag": _direction_tag_stock(corr_3d, spread, n),
                    "confidence_tag": _confidence_tag(n, corr_3d),
                }
            )

    return pd.DataFrame(rows)


DIRECTION_CN = {
    "positive": "近期偏正",
    "negative": "近期偏负",
    "mixed": "方向混杂",
    "insufficient_sample": "样本不足",
}
CONFIDENCE_CN = {"high": "高", "mid": "中", "low": "低"}


def load_weekly_feedback() -> pd.DataFrame:
    if not WEEKLY_CSV.exists():
        return pd.DataFrame()
    return pd.read_csv(WEEKLY_CSV)


def format_recap_section(weekly: pd.DataFrame | None = None, log: pd.DataFrame | None = None) -> str:
    """生成 daily_recap 模板中的因子反馈段落（Markdown）。"""
    weekly = weekly if weekly is not None else load_weekly_feedback()
    log = log if log is not None else load_reco_logs()

    lines = [
        "> 研究/复盘层：仅记录与统计，**不修改** `score_v2` / Top N 主评分。",
        "",
    ]

    if log.empty:
        lines.append("（尚无推荐表现日志，请先完成 signal_demo 与 factor_feedback_engine）")
        return "\n".join(lines)

    n_log = len(log)
    n_dates = log["reco_date"].nunique() if "reco_date" in log.columns else 0
    n_fwd = 0
    if "ret_3d" in log.columns:
        n_fwd = int(pd.to_numeric(log["ret_3d"], errors="coerce").notna().sum())
    lines.append(
        f"- 推荐日志 `reco_performance_log.csv`：累计 **{n_log}** 条推荐记录，"
        f"覆盖 **{n_dates}** 个推荐日；已回填 3 日远期收益 **{n_fwd}** 条。"
    )
    if PROFILE_CSV.exists():
        try:
            prof_n = len(pd.read_csv(PROFILE_CSV))
            lines.append(
                f"- 个股画像 `stock_factor_profile.csv`：**{prof_n}** 行（股票×因子，"
                f"单票样本≥{STOCK_MIN_SAMPLE} 才下结论）。"
            )
        except Exception:
            pass
    lines.append("")

    if weekly.empty:
        lines.append("（周度因子反馈表尚未生成，请确认已运行 `feedback/factor_feedback_engine.py`）")
        return "\n".join(lines)

    w0 = weekly.iloc[0]
    w_start = w0.get("window_start", "—")
    w_end = w0.get("window_end", "—")
    w_days = w0.get("window_days", WEEKLY_WINDOW_DAYS)
    lines.append(f"**统计窗口**：{w_start} ~ {w_end}（最近 {w_days} 个推荐日）")
    m_all = weekly["mean_ret_3d_all"].iloc[0] if "mean_ret_3d_all" in weekly.columns else np.nan
    if pd.notna(m_all):
        lines.append(f"**窗口内推荐池均 3 日收益**：{m_all * 100:.2f}%（`mean_ret_3d_all`）")
    lines.append("")
    lines.append(
        "| 因子 | 近期方向 | 置信度 | corr_3d | 高低组差(3d) | spread_z | 有效样本 |"
    )
    lines.append("|------|----------|--------|---------|--------------|----------|----------|")

    for _, row in weekly.iterrows():
        tag = str(row.get("direction_tag_recent", ""))
        conf = str(row.get("confidence_tag", ""))
        corr = row.get("corr_3d")
        spread = row.get("spread_ret_3d")
        z = row.get("factor_bucket_spread_zscore")
        corr_s = f"{corr:.3f}" if pd.notna(corr) else "—"
        spread_s = f"{spread * 100:.2f}%" if pd.notna(spread) else "—"
        if pd.notna(z):
            z_s = f"{z:+.2f}"
        elif int(row.get("spread_hist_count", 0) or 0) < SPREAD_Z_MIN_HISTORY:
            z_s = "历史不足"
        else:
            z_s = "—"
        lines.append(
            f"| {row.get('factor_name', '')} | {DIRECTION_CN.get(tag, tag)} | "
            f"{CONFIDENCE_CN.get(conf, conf)} | {corr_s} | {spread_s} | {z_s} | "
            f"{int(row.get('sample_count', 0) or 0)} |"
        )

    lines.extend(
        [
            "",
            "判读说明：`近期偏正` ≈ 因子高分位组 3 日收益高于低分位且相关为正；"
            "`spread_z` = 近期窗口高低组差相对**过去各推荐日**横截面 spread 序列的 z 分位"
            f"（至少 {SPREAD_Z_MIN_HISTORY} 个历史推荐日才计算）。"
            "z 明显为正：短期因子区分度强于长期常态；明显为负：短期失灵或反向。",
            "",
            f"完整表：`output/factor_weekly_feedback.csv`",
        ]
    )
    return "\n".join(lines)


def save_outputs(log: pd.DataFrame, weekly: pd.DataFrame, profiles: pd.DataFrame) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for col in RECO_LOG_COLUMNS:
        if col not in log.columns:
            log[col] = np.nan
    log[RECO_LOG_COLUMNS].to_csv(RECO_LOG_CSV, index=False, encoding="utf-8-sig")
    print(f"已写入: {RECO_LOG_CSV} ({len(log)} 行)")
    weekly.to_csv(WEEKLY_CSV, index=False, encoding="utf-8-sig")
    print(f"已写入: {WEEKLY_CSV} ({len(weekly)} 行)")
    profiles.to_csv(PROFILE_CSV, index=False, encoding="utf-8-sig")
    print(f"已写入: {PROFILE_CSV} ({len(profiles)} 行)")


def main() -> None:
    parser = argparse.ArgumentParser(description="推荐表现日志与周度因子反馈")
    parser.add_argument(
        "--refresh-only",
        action="store_true",
        help="仅回填 forward returns 与周度反馈，不追加当日 Top10",
    )
    parser.add_argument(
        "--append-only",
        action="store_true",
        help="仅追加当日 Top10 到 reco_performance_log（需已运行 signal_demo）",
    )
    args = parser.parse_args()
    print("factor_feedback_engine.py（反馈层）")
    log = load_reco_logs()
    if args.append_only:
        log = append_daily_reco_log(log)
        prices = _load_prices()
        log = attach_forward_returns(log, prices)
        weekly = build_weekly_factor_feedback(log, WEEKLY_WINDOW_DAYS)
        profiles = build_stock_factor_profiles(log)
        save_outputs(log, weekly, profiles)
        return
    if not args.refresh_only:
        log = append_daily_reco_log(log)
    prices = _load_prices()
    log = attach_forward_returns(log, prices)
    weekly = build_weekly_factor_feedback(log, WEEKLY_WINDOW_DAYS)
    profiles = build_stock_factor_profiles(log)
    save_outputs(log, weekly, profiles)

    if not weekly.empty:
        print("\n--- 周度因子反馈（最近窗口）---")
        print(
            weekly[
                ["factor_name", "direction_tag_recent", "confidence_tag", "corr_3d", "spread_ret_3d"]
            ].to_string(index=False)
        )


if __name__ == "__main__":
    main()
