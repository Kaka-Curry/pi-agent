# -*- coding: utf-8 -*-
"""
次新股观察记录与回测脚本（非实盘信号引擎）。

运行：python daily_ipo_watch_logger.py
输出：output/ipo_watch_daily_log.csv, ipo_watch_summary_latest.csv, ipo_watch_backtest_stats.csv
"""

from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
LOG_CSV = OUTPUT_DIR / "ipo_watch_daily_log.csv"
SUMMARY_CSV = OUTPUT_DIR / "ipo_watch_summary_latest.csv"
STATS_CSV = OUTPUT_DIR / "ipo_watch_backtest_stats.csv"

API_SLEEP_SEC = 0.35
HISTORY_START = "20240101"

WATCHLIST = [
    {"ts_code": "301666.SZ", "name": "大普微-UW", "market": "SZ"},
    {"ts_code": "688820.SH", "name": "盛合晶微", "market": "SH"},
    {"ts_code": "920186.BJ", "name": "中科仪", "market": "BJ"},
]

UP_DAY_THRESHOLD = 0.02
DOWN_DAY_THRESHOLD = -0.02
VOLUME_SPIKE_THRESHOLD = 1.5
TURNOVER_SPIKE_THRESHOLD = 1.5
LONG_UPPER_SHADOW_THRESHOLD = 0.04
LONG_LOWER_SHADOW_THRESHOLD = 0.04
SMALL_BODY_THRESHOLD = 0.015
HIGH_CHURN_TURNOVER_5D = 25.0
BREAKOUT_PCT_THRESHOLD = 0.06
STALL_PCT_MAX = 0.03
BREAKDOWN_PCT_THRESHOLD = -0.04
BOX_RANGE_PCT_MAX = 0.12
BOX_CLOSE_POS_LOW = 0.45
BOX_CLOSE_POS_HIGH = 0.85

# 对外展示用简短中文（CSV/复盘/持仓建议）；规则内部仍用英文 key 计算
STAGE_CN = {
    "launch_phase": "上市初期",
    "high_churn_phase": "高换手",
    "box_phase": "高位震荡",
    "trend_phase": "趋势延续",
    "cooling_phase": "降温",
}
PATTERN_CN = {
    "explosive_breakout": "放量突破",
    "high_volume_stall": "放量滞涨",
    "long_upper_distribution": "长上影",
    "long_lower_support": "长下影",
    "tight_range_after_surge": "大涨后整理",
    "breakdown_risk": "破位",
    "neutral_noise": "无明显",
}
BIAS_CN = {"bullish": "偏多", "neutral": "震荡", "bearish": "偏空"}
RESULT_CN = {"up": "涨", "down": "跌", "flat": "震"}

LOG_COLUMNS = [
    "trade_date", "ts_code", "name", "open", "high", "low", "close", "pre_close",
    "pct_chg", "amp_pct", "vol", "amount", "turnover_rate", "turnover_rate_f", "volume_ratio",
    "ma5", "ma10", "ma20", "ma5_slope", "ma10_slope", "bias_ma5", "bias_ma10", "bias_ma20",
    "ret_2d", "ret_3d", "ret_5d", "ret_from_listed_day", "close_pos_5d", "close_pos_10d",
    "vol_ma5", "amount_ma5", "turnover_ma5", "turnover_ma10",
    "vol_ratio_vs_ma5", "amount_ratio_vs_ma5", "turnover_ratio_vs_ma5",
    "is_volume_spike", "is_turnover_spike", "body_pct", "upper_shadow_pct", "lower_shadow_pct",
    "is_long_upper_shadow", "is_long_lower_shadow", "is_small_body",
    "is_limit_like_up", "is_limit_like_down", "days_since_listing", "is_new_ipo_20d", "is_new_ipo_60d",
    "stage_tag", "pattern_tag", "next_day_bias", "next_day_note", "confidence",
    "next_open", "next_high", "next_low", "next_close", "next_pct_chg", "next_amp_pct",
    "next_day_result_tag", "prediction_hit", "next_3d_max_up", "next_3d_max_down",
]


def init_pro():
    token = os.environ.get("TUSHARE_TOKEN")
    token_path = ROOT / "tushare_token.txt"
    if not token and token_path.exists():
        token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        raise RuntimeError("未找到 Tushare token，请设置 TUSHARE_TOKEN 或创建 tushare_token.txt")
    return ts.pro_api(token)


def load_watchlist() -> list[dict]:
    return [dict(x) for x in WATCHLIST]


def _api_call(pro, func_name: str, **kwargs) -> pd.DataFrame:
    func = getattr(pro, func_name)
    try:
        df = func(**kwargs)
        time.sleep(API_SLEEP_SEC)
        return df if df is not None else pd.DataFrame()
    except Exception as e:
        print(f"  warning: {func_name}({kwargs.get('ts_code', '')}) 失败: {e}")
        time.sleep(API_SLEEP_SEC)
        return pd.DataFrame()


def fetch_list_date(pro, ts_code: str) -> str | None:
    df = _api_call(pro, "stock_basic", ts_code=ts_code, fields="ts_code,list_date")
    if df.empty or "list_date" not in df.columns:
        return None
    val = df.iloc[0]["list_date"]
    return None if pd.isna(val) else str(val)[:8]


def get_daily_price(pro, ts_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    df = _api_call(pro, "daily", ts_code=ts_code, start_date=start_date, end_date=end_date)
    if df.empty:
        return df
    df = df.sort_values("trade_date").reset_index(drop=True)
    df["trade_date"] = pd.to_datetime(df["trade_date"], format="%Y%m%d")
    for col in ("open", "high", "low", "close", "pre_close", "pct_chg", "vol", "amount"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def get_daily_basic(pro, ts_code: str, start_date: str, end_date: str) -> pd.DataFrame:
    df = _api_call(
        pro,
        "daily_basic",
        ts_code=ts_code,
        start_date=start_date,
        end_date=end_date,
        fields="ts_code,trade_date,turnover_rate,turnover_rate_f,volume_ratio",
    )
    if df.empty:
        return df
    df = df.sort_values("trade_date").reset_index(drop=True)
    df["trade_date"] = pd.to_datetime(df["trade_date"], format="%Y%m%d")
    for col in ("turnover_rate", "turnover_rate_f", "volume_ratio"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def merge_price_basic(df_price: pd.DataFrame, df_basic: pd.DataFrame) -> pd.DataFrame:
    if df_price.empty:
        return df_price
    out = df_price.copy()
    if df_basic is not None and not df_basic.empty:
        out = out.merge(df_basic, on=["ts_code", "trade_date"], how="left")
    else:
        for col in ("turnover_rate", "turnover_rate_f", "volume_ratio"):
            out[col] = np.nan
    return out


def fetch_stock_history(pro, item: dict, end_date: str | None = None) -> pd.DataFrame:
    ts_code = item["ts_code"]
    end = end_date or datetime.now().strftime("%Y%m%d")
    list_date = fetch_list_date(pro, ts_code)
    start = list_date if list_date else HISTORY_START
    price = get_daily_price(pro, ts_code, start, end)
    if price.empty:
        print(f"  warning: {ts_code} 无日线")
        return price
    basic = get_daily_basic(pro, ts_code, start, end)
    df = merge_price_basic(price, basic)
    df["name"] = item.get("name", "")
    return df


def _close_position_in_window(closes: pd.Series) -> float:
    if closes is None or len(closes) < 2:
        return np.nan
    lo, hi = closes.min(), closes.max()
    if pd.isna(lo) or pd.isna(hi) or hi <= lo:
        return np.nan
    return float((closes.iloc[-1] - lo) / (hi - lo))


def calc_indicators(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.sort_values("trade_date").reset_index(drop=True).copy()
    pc = out["pre_close"].replace(0, np.nan)
    out["amp_pct"] = (out["high"] - out["low"]) / pc
    if out["pct_chg"].abs().max(skipna=True) > 1:
        out["pct_chg"] = out["pct_chg"] / 100.0
    for w in (5, 10, 20):
        out[f"ma{w}"] = out["close"].rolling(w, min_periods=1).mean()
    out["ma5_slope"] = out["ma5"].pct_change(3)
    out["ma10_slope"] = out["ma10"].pct_change(3)
    out["bias_ma5"] = out["close"] / out["ma5"] - 1
    out["bias_ma10"] = out["close"] / out["ma10"] - 1
    out["bias_ma20"] = out["close"] / out["ma20"] - 1
    out["ret_2d"] = out["close"].pct_change(2)
    out["ret_3d"] = out["close"].pct_change(3)
    out["ret_5d"] = out["close"].pct_change(5)
    fc = out["close"].iloc[0]
    out["ret_from_listed_day"] = out["close"] / fc - 1 if fc else np.nan
    out["close_pos_5d"] = out["close"].rolling(5, min_periods=2).apply(_close_position_in_window, raw=False)
    out["close_pos_10d"] = out["close"].rolling(10, min_periods=3).apply(_close_position_in_window, raw=False)
    out["vol_ma5"] = out["vol"].rolling(5, min_periods=1).mean()
    out["amount_ma5"] = out["amount"].rolling(5, min_periods=1).mean()
    out["turnover_ma5"] = out["turnover_rate"].rolling(5, min_periods=1).mean()
    out["turnover_ma10"] = out["turnover_rate"].rolling(10, min_periods=1).mean()
    out["vol_ratio_vs_ma5"] = out["vol"] / out["vol_ma5"].replace(0, np.nan)
    out["amount_ratio_vs_ma5"] = out["amount"] / out["amount_ma5"].replace(0, np.nan)
    out["turnover_ratio_vs_ma5"] = out["turnover_rate"] / out["turnover_ma5"].replace(0, np.nan)
    out["is_volume_spike"] = out["vol_ratio_vs_ma5"] > VOLUME_SPIKE_THRESHOLD
    out["is_turnover_spike"] = out["turnover_ratio_vs_ma5"] > TURNOVER_SPIKE_THRESHOLD
    body = (out["close"] - out["open"]).abs()
    out["body_pct"] = body / pc
    out["upper_shadow_pct"] = (out["high"] - out[["open", "close"]].max(axis=1)) / pc
    out["lower_shadow_pct"] = (out[["open", "close"]].min(axis=1) - out["low"]) / pc
    out["is_long_upper_shadow"] = out["upper_shadow_pct"] > LONG_UPPER_SHADOW_THRESHOLD
    out["is_long_lower_shadow"] = out["lower_shadow_pct"] > LONG_LOWER_SHADOW_THRESHOLD
    out["is_small_body"] = out["body_pct"] < SMALL_BODY_THRESHOLD
    near_high = (out["high"] - out["close"]) / pc < 0.005
    out["is_limit_like_up"] = (out["pct_chg"] >= BREAKOUT_PCT_THRESHOLD) & near_high
    out["is_limit_like_down"] = (out["pct_chg"] <= BREAKDOWN_PCT_THRESHOLD) & (
        (out["close"] - out["low"]) / pc < 0.01
    )
    out["days_since_listing"] = np.arange(1, len(out) + 1)
    out["is_new_ipo_20d"] = out["days_since_listing"] <= 20
    out["is_new_ipo_60d"] = out["days_since_listing"] <= 60
    return out


def assign_pattern_tag(row: pd.Series) -> str:
    pct, vol_r, turn_r = row.get("pct_chg"), row.get("vol_ratio_vs_ma5"), row.get("turnover_ratio_vs_ma5")
    upper, lower = row.get("upper_shadow_pct"), row.get("lower_shadow_pct")
    close_pos, bias5, bias10 = row.get("close_pos_5d"), row.get("bias_ma5"), row.get("bias_ma10")
    if pd.notna(pct) and pct <= BREAKDOWN_PCT_THRESHOLD:
        if (pd.notna(vol_r) and vol_r > 1.2) or (pd.notna(bias5) and bias5 < -0.03):
            return "breakdown_risk"
    if pd.notna(upper) and upper >= LONG_UPPER_SHADOW_THRESHOLD:
        if (pd.notna(turn_r) and turn_r > 1.2) or row.get("is_turnover_spike"):
            return "long_upper_distribution"
    if pd.notna(pct) and pct >= BREAKOUT_PCT_THRESHOLD and pd.notna(vol_r) and vol_r >= VOLUME_SPIKE_THRESHOLD:
        if row.get("is_limit_like_up"):
            return "explosive_breakout"
    if pd.notna(vol_r) and vol_r >= VOLUME_SPIKE_THRESHOLD and pd.notna(pct) and abs(pct) <= STALL_PCT_MAX:
        return "high_volume_stall"
    if pd.notna(lower) and lower >= LONG_LOWER_SHADOW_THRESHOLD and pd.notna(pct) and pct > -0.02:
        return "long_lower_support"
    if row.get("is_small_body") and pd.notna(vol_r) and vol_r < 1.0 and pd.notna(close_pos) and close_pos > 0.5:
        if pd.notna(bias10) and bias10 > -0.05:
            return "tight_range_after_surge"
    return "neutral_noise"


def assign_stage_tag(row: pd.Series) -> str:
    """优先级：launch > cooling > high_churn > trend > box。"""
    dsl = row.get("days_since_listing")
    if pd.notna(dsl) and dsl <= 5:
        return "launch_phase"
    close, ma5, ma10 = row.get("close"), row.get("ma5"), row.get("ma10")
    vol_r, turn5, amp = row.get("vol_ratio_vs_ma5"), row.get("turnover_ma5"), row.get("amp_pct")
    ret5, close_pos = row.get("ret_5d"), row.get("close_pos_5d")
    pat = row.get("pattern_tag")
    if pd.notna(ma5) and pd.notna(close) and close < ma5:
        return "cooling_phase"
    if pd.notna(ma10) and pd.notna(close) and close < ma10 and pd.notna(vol_r) and vol_r < 0.9:
        return "cooling_phase"
    if pat == "high_volume_stall" and pd.notna(row.get("pct_chg")) and row.get("pct_chg") < STALL_PCT_MAX:
        return "cooling_phase"
    if pd.notna(turn5) and turn5 >= HIGH_CHURN_TURNOVER_5D and pd.notna(amp) and amp > 0.08:
        return "high_churn_phase"
    if pd.notna(ma5) and pd.notna(ma10) and ma5 > ma10 and pd.notna(close) and close > ma5 and pd.notna(ret5) and ret5 > 0:
        return "trend_phase"
    if (
        pd.notna(close_pos)
        and BOX_CLOSE_POS_LOW <= close_pos <= BOX_CLOSE_POS_HIGH
        and pd.notna(amp)
        and amp <= BOX_RANGE_PCT_MAX
    ):
        return "box_phase"
    return "high_churn_phase" if pd.notna(turn5) and turn5 >= 15 else "box_phase"


def predict_next_day_bias(row: pd.Series) -> tuple[str, str, str]:
    pattern = row.get("pattern_tag", "neutral_noise")
    stage = row.get("stage_tag", "")
    close_pos = row.get("close_pos_5d")
    catalog = {
        "explosive_breakout": ("bullish", "放量大涨，短线偏强。", "中"),
        "long_lower_support": ("bullish", "长下影有承接，明日偏修复。", "中"),
        "tight_range_after_surge": ("neutral", "缩量整理，换手为主。", "中"),
        "high_volume_stall": ("neutral", "巨量滞涨，明日偏震荡。", "低"),
        "long_upper_distribution": ("bearish", "长上影放量，明日偏弱。", "中"),
        "breakdown_risk": ("bearish", "破位走弱，明日偏调整。", "高"),
        "neutral_noise": ("neutral", "形态不明，轻仓观察。", "低"),
    }
    bias, note, conf = catalog.get(pattern, catalog["neutral_noise"])
    if pattern == "explosive_breakout" and pd.notna(close_pos) and close_pos > 0.92:
        bias, note, conf = "neutral", "近高位，明日震荡消化。", "中"
    if stage == "cooling_phase" and bias == "bullish":
        bias, note, conf = "neutral", "降温阶段，勿过度乐观。", "中"
    if stage == "launch_phase":
        note = f"上市第{int(row.get('days_since_listing', 0))}日：" + note
    return bias, note, conf


def apply_display_labels(df: pd.DataFrame) -> pd.DataFrame:
    """将阶段/形态/预判/次日结果转为简短中文，便于复盘与持仓建议阅读。"""
    out = df.copy()
    if "stage_tag" in out.columns:
        out["stage_tag"] = out["stage_tag"].map(STAGE_CN).fillna(out["stage_tag"])
    if "pattern_tag" in out.columns:
        out["pattern_tag"] = out["pattern_tag"].map(PATTERN_CN).fillna(out["pattern_tag"])
    if "next_day_bias" in out.columns:
        out["next_day_bias"] = out["next_day_bias"].map(BIAS_CN).fillna(out["next_day_bias"])
    if "next_day_result_tag" in out.columns:
        out["next_day_result_tag"] = (
            out["next_day_result_tag"].astype(str).map(RESULT_CN).fillna(out["next_day_result_tag"])
        )
    return out


def _next_day_result_tag(pct) -> str:
    if pct is None or pd.isna(pct):
        return ""
    if pct > UP_DAY_THRESHOLD:
        return "up"
    if pct < DOWN_DAY_THRESHOLD:
        return "down"
    return "flat"


def _prediction_hit(bias: str, result: str):
    if not bias or not result:
        return np.nan
    if bias == "bullish":
        return result == "up"
    if bias == "bearish":
        return result == "down"
    if bias == "neutral":
        return result == "flat"
    return np.nan


def attach_forward_returns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    n = len(out)
    cols = {k: [] for k in (
        "next_open", "next_high", "next_low", "next_close", "next_pct_chg", "next_amp_pct",
        "next_day_result_tag", "prediction_hit", "next_3d_max_up", "next_3d_max_down",
    )}
    for i in range(n):
        if i + 1 >= n:
            for k in cols:
                cols[k].append(np.nan if k != "next_day_result_tag" else "")
            continue
        nrow = out.iloc[i + 1]
        cur = out.iloc[i]["close"]
        pc = nrow.get("pre_close") or cur
        cols["next_open"].append(nrow["open"])
        cols["next_high"].append(nrow["high"])
        cols["next_low"].append(nrow["low"])
        cols["next_close"].append(nrow["close"])
        pct = nrow["close"] / cur - 1 if cur else np.nan
        cols["next_pct_chg"].append(pct)
        cols["next_amp_pct"].append((nrow["high"] - nrow["low"]) / pc if pc else np.nan)
        window = out.iloc[i + 1 : min(i + 4, n)]
        if len(window) and cur:
            cols["next_3d_max_up"].append(window["high"].max() / cur - 1)
            cols["next_3d_max_down"].append(window["low"].min() / cur - 1)
        else:
            cols["next_3d_max_up"].append(np.nan)
            cols["next_3d_max_down"].append(np.nan)
        rt = _next_day_result_tag(pct)
        cols["next_day_result_tag"].append(rt)
        cols["prediction_hit"].append(_prediction_hit(out.iloc[i].get("next_day_bias"), rt))
    for k, v in cols.items():
        out[k] = v
    return out


def _process_one_stock(pro, item: dict) -> pd.DataFrame:
    raw = fetch_stock_history(pro, item)
    if raw.empty:
        return raw
    df = calc_indicators(raw)
    df["pattern_tag"] = [assign_pattern_tag(df.iloc[i]) for i in range(len(df))]
    df["stage_tag"] = [assign_stage_tag(df.iloc[i].copy()) for i in range(len(df))]
    preds = [predict_next_day_bias(df.iloc[i]) for i in range(len(df))]
    df["next_day_bias"] = [p[0] for p in preds]
    df["next_day_note"] = [p[1] for p in preds]
    df["confidence"] = [p[2] for p in preds]
    df = attach_forward_returns(df)
    df = apply_display_labels(df)
    df["trade_date"] = df["trade_date"].dt.strftime("%Y-%m-%d")
    return df


def build_daily_log(watchlist: list[dict], pro) -> pd.DataFrame:
    frames = []
    for item in watchlist:
        print(f"处理 {item['ts_code']} {item.get('name', '')} …")
        part = _process_one_stock(pro, item)
        if not part.empty:
            frames.append(part)
    if not frames:
        return pd.DataFrame(columns=LOG_COLUMNS)
    log = pd.concat(frames, ignore_index=True)
    for col in LOG_COLUMNS:
        if col not in log.columns:
            log[col] = np.nan
    log = log[LOG_COLUMNS].drop_duplicates(subset=["ts_code", "trade_date"], keep="last")
    return log.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)


def build_latest_summary(df_log: pd.DataFrame) -> pd.DataFrame:
    if df_log.empty:
        return pd.DataFrame()
    latest = df_log["trade_date"].max()
    cols = [
        "trade_date", "ts_code", "name", "close", "pct_chg", "turnover_rate",
        "stage_tag", "pattern_tag", "next_day_bias", "next_day_note", "confidence",
        "next_day_result_tag", "prediction_hit", "next_pct_chg",
    ]
    keep = [c for c in cols if c in df_log.columns]
    return df_log[df_log["trade_date"] == latest][keep].sort_values("ts_code")


def _agg_stats(group: pd.DataFrame, dim_cols: list[str]) -> dict:
    g = group[group["next_day_result_tag"].astype(str).str.len() > 0]
    n = len(g)
    base = {c: group[c].iloc[0] if len(group) else "" for c in dim_cols}
    if n == 0:
        return {**base, "sample_size": 0}
    hit = g["prediction_hit"].dropna()
    return {
        **base,
        "sample_size": n,
        "up_rate": round((g["next_day_result_tag"] == "up").mean(), 4),
        "down_rate": round((g["next_day_result_tag"] == "down").mean(), 4),
        "flat_rate": round((g["next_day_result_tag"] == "flat").mean(), 4),
        "hit_rate": round(hit.mean(), 4) if len(hit) else np.nan,
        "avg_next_pct": round(g["next_pct_chg"].mean(), 6),
        "avg_next_3d_max_up": round(g["next_3d_max_up"].mean(), 6),
        "avg_next_3d_max_down": round(g["next_3d_max_down"].mean(), 6),
    }


def build_backtest_stats(df_log: pd.DataFrame) -> pd.DataFrame:
    if df_log.empty:
        return pd.DataFrame()
    valid = df_log[df_log["next_day_result_tag"].astype(str).str.len() > 0]
    rows = []
    for ts_code, grp in valid.groupby("ts_code"):
        rows.append({**_agg_stats(grp, ["ts_code"]), "group_type": "ts_code"})
    for tag, grp in valid.groupby("pattern_tag"):
        rows.append({**_agg_stats(grp, ["pattern_tag"]), "group_type": "pattern_tag"})
    for tag, grp in valid.groupby("stage_tag"):
        rows.append({**_agg_stats(grp, ["stage_tag"]), "group_type": "stage_tag"})
    for (pat, bias), grp in valid.groupby(["pattern_tag", "next_day_bias"]):
        rows.append({
            **_agg_stats(grp, ["pattern_tag", "next_day_bias"]),
            "group_type": "pattern_tag+next_day_bias",
        })
    return pd.DataFrame(rows)


def save_outputs(df_log, df_summary, df_stats) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    df_log.to_csv(LOG_CSV, index=False, encoding="utf-8-sig")
    print(f"已写入: {LOG_CSV} ({len(df_log)} 行)")
    df_summary.to_csv(SUMMARY_CSV, index=False, encoding="utf-8-sig")
    print(f"已写入: {SUMMARY_CSV}")
    df_stats.to_csv(STATS_CSV, index=False, encoding="utf-8-sig")
    print(f"已写入: {STATS_CSV}")


def format_recap_section(summary: pd.DataFrame) -> str:
    if summary is None or summary.empty:
        return "（未生成次新股观察摘要，请先运行 daily_ipo_watch_logger.py）\n"
    lines = [
        "> 观察记录脚本，非实盘信号；规则预判 + 次日回填验证。",
        "",
        "| 代码 | 名称 | 收盘 | 涨跌% | 换手% | 阶段 | 形态 | 明日预判 | 置信 | 说明 |",
        "|------|------|------|-------|-------|------|------|----------|------|------|",
    ]
    for _, r in summary.iterrows():
        pct = r.get("pct_chg")
        pct_s = f"{pct * 100:.2f}%" if pd.notna(pct) else "—"
        tr_s = f"{r['turnover_rate']:.2f}" if pd.notna(r.get("turnover_rate")) else "—"
        note = str(r.get("next_day_note", ""))[:40]
        lines.append(
            f"| {r['ts_code']} | {r.get('name', '')} | {r.get('close', '—')} | {pct_s} | {tr_s} | "
            f"{r.get('stage_tag', '')} | {r.get('pattern_tag', '')} | {r.get('next_day_bias', '')} | "
            f"{r.get('confidence', '')} | {note} |"
        )
    lines.append("")
    lines.append("明细：`output/ipo_watch_daily_log.csv` · 统计：`output/ipo_watch_backtest_stats.csv`")
    return "\n".join(lines)


def _summary_in_watchlist_order(summary: pd.DataFrame) -> pd.DataFrame:
    codes = [w["ts_code"] for w in WATCHLIST]
    sub = summary[summary["ts_code"].isin(codes)].copy()
    order_map = {c: i for i, c in enumerate(codes)}
    sub["_ord"] = sub["ts_code"].map(order_map)
    return sub.sort_values("_ord").drop(columns="_ord")


def format_position_section(summary: pd.DataFrame, held_codes: set[str] | None = None) -> str:
    """持仓建议全文：展示 WATCHLIST 全部标的（含盛合晶微、中科仪）。"""
    if summary is None or summary.empty:
        return ""
    held_codes = held_codes or set()
    sub = _summary_in_watchlist_order(summary)
    parts = [
        "## 次新股观察（规则预判，非交易信号）",
        "",
        "> 来源：`daily_ipo_watch_logger.py` · 跟踪池三只均展示 · 非买卖指令。",
        "",
    ]
    for _, r in sub.iterrows():
        pct = r.get("pct_chg")
        pct_s = f"{pct * 100:+.2f}%" if pd.notna(pct) else "—"
        held = "（已持仓）" if r["ts_code"] in held_codes else ""
        parts.append(
            f"- **{r['ts_code']} {r.get('name', '')}**{held}："
            f"{r.get('stage_tag', '—')} · {r.get('pattern_tag', '—')} · 明日**{r.get('next_day_bias', '—')}**"
            f"（{r.get('confidence', '—')}）· {r.get('close', '—')} ({pct_s})"
        )
        parts.append(f"  - {r.get('next_day_note', '')}")
    parts.append("")
    return "\n".join(parts)


def load_summary_latest() -> pd.DataFrame:
    if not SUMMARY_CSV.exists():
        return pd.DataFrame()
    return pd.read_csv(SUMMARY_CSV)


def main() -> None:
    print("daily_ipo_watch_logger.py（观察记录 · 非实盘信号）")
    pro = init_pro()
    df_log = build_daily_log(load_watchlist(), pro)
    save_outputs(df_log, build_latest_summary(df_log), build_backtest_stats(df_log))
    print("\n--- 最新摘要 ---")
    s = load_summary_latest()
    if not s.empty:
        print(s.to_string(index=False))


if __name__ == "__main__":
    main()
