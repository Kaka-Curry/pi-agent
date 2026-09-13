#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
涨停板 T-1 技术指标外接透镜（audit-only，不改 score_v3 / 下单）。

目的：
  收集涨停当日（T）事件，回看其前一交易日（T-1）的技术指标分布，
  相对本系统因子池基线计算 lift，沉淀「涨停前夜」共性。
  默认会为池外涨停股单独拉日线并计算因子，扩大样本（不全靠选股池）。

用法：
  python3 feedback/limitup_t1_lens.py
  python3 feedback/limitup_t1_lens.py --start 2026-06-22 --end 2026-07-29
  python3 feedback/limitup_t1_lens.py --refresh-events
  python3 feedback/limitup_t1_lens.py --pool-only          # 仅因子池交集
  python3 feedback/limitup_t1_lens.py --refresh-ohlcv      # 强制重拉日线缓存

输出：
  output/limitup_t1_lens.json
  output/limitup_t1_lens.md
  output/guardian/limitup_t1_events.csv
  output/guardian/limitup_t1_ohlcv_cache.csv
  output/guardian/limitup_t1_features_panel.csv

Called by: CLI / 收盘后复盘；可被 pipeline 收尾 best-effort 调用。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from script_0a_calculate_factors import calculate_factors  # noqa: E402

DATA = ROOT / "data"
OUT = ROOT / "output"
GUARD = OUT / "guardian"
FACTORS = DATA / "input_data_with_factors.csv"
EVENTS_CACHE = GUARD / "limitup_t1_events.csv"
LEGACY_EVENTS = GUARD / "_tmp_limit_up_events.csv"
OHLCV_CACHE = GUARD / "limitup_t1_ohlcv_cache.csv"
FEATURES_OUT = GUARD / "limitup_t1_features_panel.csv"
OUT_JSON = OUT / "limitup_t1_lens.json"
OUT_MD = OUT / "limitup_t1_lens.md"

LOOKBACK_CAL_DAYS = 120  # 覆盖 MA60 所需交易日

T1_COLS = [
    "ret_1d",
    "ret_5d",
    "ret_10d",
    "ret_20d",
    "bias_ma5",
    "bias_ma20",
    "bias_ma60",
    "vol_ratio_5_20",
    "vol_day_ratio",
    "volume_rhythm_score",
    "close_loc",
    "upper_shadow_ratio",
    "net_mf_amount",
]

RULES: list[dict[str, Any]] = [
    {"id": "r1_up", "label": "T-1收阳(ret_1d>0)", "col": "ret_1d", "op": ">", "thr": 0.0},
    {"id": "r1_strong", "label": "T-1大涨≥5%", "col": "ret_1d", "op": ">=", "thr": 0.05},
    {"id": "r5_up", "label": "T-1五日累计>0", "col": "ret_5d", "op": ">", "thr": 0.0},
    {"id": "r5_hot", "label": "T-1五日累计≥10%", "col": "ret_5d", "op": ">=", "thr": 0.10},
    {"id": "bias20_low", "label": "T-1乖离MA20≤-5%(低位)", "col": "bias_ma20", "op": "<=", "thr": -0.05},
    {"id": "bias20_mid", "label": "T-1乖离MA20在[-5%,+8%]", "col": "bias_ma20", "op": "between", "thr": (-0.05, 0.08)},
    {"id": "bias20_high", "label": "T-1乖离MA20≥+12%(高位)", "col": "bias_ma20", "op": ">=", "thr": 0.12},
    {"id": "a20", "label": "T-1收盘>MA20", "col": "_above_ma20", "op": "==", "thr": 1},
    {"id": "a60", "label": "T-1收盘>MA60", "col": "_above_ma60", "op": "==", "thr": 1},
    {"id": "vol_warm", "label": "T-1量比5/20≥1.2", "col": "vol_ratio_5_20", "op": ">=", "thr": 1.2},
    {"id": "vol_hot", "label": "T-1量比5/20≥2.0", "col": "vol_ratio_5_20", "op": ">=", "thr": 2.0},
    {"id": "close_strong", "label": "T-1收盘位≥70%", "col": "close_loc", "op": ">=", "thr": 0.70},
    {"id": "close_mid", "label": "T-1收盘位∈[40%,70%)", "col": "close_loc", "op": "between", "thr": (0.40, 0.70)},
    {"id": "mf_in", "label": "T-1主力净流入>0", "col": "net_mf_amount", "op": ">", "thr": 0.0},
]


def _token() -> str:
    p = ROOT / "tushare_token.txt"
    return os.environ.get("TUSHARE_TOKEN") or (p.read_text().strip() if p.exists() else "")


def _yyyymmdd(s: str) -> str:
    return pd.Timestamp(s).strftime("%Y%m%d")


def load_or_fetch_events(start: str, end: str, refresh: bool) -> pd.DataFrame:
    GUARD.mkdir(parents=True, exist_ok=True)
    frames: list[pd.DataFrame] = []
    if EVENTS_CACHE.exists():
        frames.append(pd.read_csv(EVENTS_CACHE, dtype={"ts_code": str, "trade_date": str}))
    elif LEGACY_EVENTS.exists():
        frames.append(pd.read_csv(LEGACY_EVENTS, dtype={"ts_code": str, "trade_date": str}))

    need_fetch = refresh or not frames
    if frames:
        cur = pd.concat(frames, ignore_index=True)
        cur["td"] = pd.to_datetime(cur["trade_date"].astype(str).str.replace("-", "").str[:8], format="%Y%m%d")
        if cur["td"].max() < pd.Timestamp(end):
            need_fetch = True
    else:
        cur = pd.DataFrame()

    if need_fetch:
        tok = _token()
        if not tok:
            if cur.empty:
                raise RuntimeError("无涨停事件缓存且无 TUSHARE_TOKEN，无法拉取")
            print("warn: no token, use cache only")
        else:
            import tushare as ts

            pro = ts.pro_api(tok)
            cal = pro.trade_cal(
                exchange="SSE",
                start_date=_yyyymmdd(start),
                end_date=_yyyymmdd(end),
                is_open="1",
            )
            dates = cal["cal_date"].tolist()
            have = set()
            if not cur.empty:
                have = set(cur["td"].dt.strftime("%Y%m%d"))
            parts = []
            for i, d in enumerate(dates):
                if d in have and not refresh:
                    continue
                try:
                    df = pro.limit_list_d(trade_date=d, limit_type="U")
                except Exception:
                    try:
                        df = pro.limit_list_d(trade_date=d)
                        if df is not None and not df.empty and "limit" in df.columns:
                            df = df[df["limit"].astype(str).str.upper() == "U"]
                    except Exception as e:
                        print(f"  fail {d}: {e}")
                        time.sleep(0.5)
                        continue
                if df is None or df.empty:
                    time.sleep(0.3)
                    continue
                df = df.copy()
                df["trade_date"] = d
                parts.append(df)
                if i % 20 == 0:
                    print(f"  events {d} +{len(df)}")
                time.sleep(0.35)
            if parts:
                fresh = pd.concat(parts, ignore_index=True)
                fresh["ts_code"] = fresh["ts_code"].astype(str)
                fresh["trade_date"] = fresh["trade_date"].astype(str)
                cur = pd.concat([cur.drop(columns=["td"], errors="ignore"), fresh], ignore_index=True)
                cur = cur.drop_duplicates(["trade_date", "ts_code"], keep="last")
                cur.to_csv(EVENTS_CACHE, index=False)
                print(f"wrote {EVENTS_CACHE.name} n={len(cur)}")
            elif cur.empty:
                raise RuntimeError("未能拉取任何涨停事件")

    ev = cur.drop(columns=["td"], errors="ignore").copy()
    ev["trade_date"] = pd.to_datetime(
        ev["trade_date"].astype(str).str.replace("-", "").str[:8], format="%Y%m%d"
    )
    if "limit" in ev.columns and ev["limit"].notna().any():
        ev = ev[ev["limit"].astype(str).str.upper() == "U"]
    ev = ev[(ev["trade_date"] >= pd.Timestamp(start)) & (ev["trade_date"] <= pd.Timestamp(end))]
    return ev.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)


def _open_dates(pro, start: str, end: str) -> list[str]:
    cal = pro.trade_cal(
        exchange="SSE",
        start_date=_yyyymmdd(start),
        end_date=_yyyymmdd(end),
        is_open="1",
    )
    return cal["cal_date"].tolist()


def fetch_ohlcv_for_codes(
    codes: set[str],
    start: str,
    end: str,
    refresh: bool = False,
) -> pd.DataFrame:
    """按交易日拉全市场日线，再筛涨停相关代码；缓存到 OHLCV_CACHE。"""
    GUARD.mkdir(parents=True, exist_ok=True)
    lookback_start = (pd.Timestamp(start) - timedelta(days=LOOKBACK_CAL_DAYS)).strftime("%Y-%m-%d")
    cached = pd.DataFrame()
    if OHLCV_CACHE.exists() and not refresh:
        cached = pd.read_csv(OHLCV_CACHE, dtype={"ts_code": str, "trade_date": str})
        print(f"ohlcv cache rows={len(cached)}")

    tok = _token()
    if not tok:
        if cached.empty:
            raise RuntimeError("无 OHLCV 缓存且无 token")
        print("warn: no token, use ohlcv cache only")
        out = cached[cached["ts_code"].isin(codes)].copy()
        out["trade_date"] = pd.to_datetime(
            out["trade_date"].astype(str).str.replace("-", "").str[:8], format="%Y%m%d"
        )
        return out

    import tushare as ts

    pro = ts.pro_api(tok)
    dates = _open_dates(pro, lookback_start, end)
    have_dates: set[str] = set()
    if not cached.empty:
        have_dates = set(
            pd.to_datetime(
                cached["trade_date"].astype(str).str.replace("-", "").str[:8], format="%Y%m%d"
            ).dt.strftime("%Y%m%d")
        )

    parts: list[pd.DataFrame] = []
    for i, d in enumerate(dates):
        if d in have_dates and not refresh:
            continue
        try:
            df = pro.daily(trade_date=d)
        except Exception as e:
            print(f"  daily fail {d}: {e}")
            time.sleep(0.5)
            continue
        if df is None or df.empty:
            time.sleep(0.25)
            continue
        df = df[["ts_code", "trade_date", "open", "high", "low", "close", "vol", "amount"]].copy()
        df["ts_code"] = df["ts_code"].astype(str)
        df["trade_date"] = df["trade_date"].astype(str)
        df = df[df["ts_code"].isin(codes)]
        if not df.empty:
            parts.append(df)
        if i % 15 == 0:
            print(f"  ohlcv {d} kept={len(df)}")
        time.sleep(0.28)

    if parts:
        fresh = pd.concat(parts, ignore_index=True)
        if not cached.empty and not refresh:
            cached = pd.concat([cached, fresh], ignore_index=True)
        else:
            cached = fresh
        cached = cached.drop_duplicates(["ts_code", "trade_date"], keep="last")
        cached.to_csv(OHLCV_CACHE, index=False)
        print(f"wrote {OHLCV_CACHE.name} n={len(cached)}")

    if cached.empty:
        raise RuntimeError("未能获取涨停股日线")

    out = cached[cached["ts_code"].isin(codes)].copy()
    out["trade_date"] = pd.to_datetime(
        out["trade_date"].astype(str).str.replace("-", "").str[:8], format="%Y%m%d"
    )
    return out.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)


def fetch_moneyflow_for_dates(dates: list[pd.Timestamp], codes: set[str]) -> pd.DataFrame:
    tok = _token()
    if not tok or not dates:
        return pd.DataFrame(columns=["ts_code", "trade_date", "net_mf_amount"])
    import tushare as ts

    pro = ts.pro_api(tok)
    parts = []
    for i, td in enumerate(sorted(set(dates))):
        d = pd.Timestamp(td).strftime("%Y%m%d")
        try:
            mf = pro.moneyflow(trade_date=d)
        except Exception as e:
            print(f"  mf fail {d}: {e}")
            time.sleep(0.4)
            continue
        if mf is None or mf.empty or "net_mf_amount" not in mf.columns:
            time.sleep(0.25)
            continue
        mf = mf[["ts_code", "trade_date", "net_mf_amount"]].copy()
        mf["ts_code"] = mf["ts_code"].astype(str)
        mf = mf[mf["ts_code"].isin(codes)]
        parts.append(mf)
        if i % 10 == 0:
            print(f"  mf {d} +{len(mf)}")
        time.sleep(0.28)
    if not parts:
        return pd.DataFrame(columns=["ts_code", "trade_date", "net_mf_amount"])
    out = pd.concat(parts, ignore_index=True)
    out["trade_date"] = pd.to_datetime(
        out["trade_date"].astype(str).str.replace("-", "").str[:8], format="%Y%m%d"
    )
    return out


def compute_factors_panel(ohlcv: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for _, g in ohlcv.groupby("ts_code", sort=False):
        parts.append(calculate_factors(g.copy()))
    fac = pd.concat(parts, ignore_index=True)
    fac["trade_date"] = pd.to_datetime(fac["trade_date"])
    return fac


def _apply_rule(s: pd.Series, op: str, thr: Any) -> pd.Series:
    x = pd.to_numeric(s, errors="coerce")
    if op == ">":
        return x > thr
    if op == ">=":
        return x >= thr
    if op == "<":
        return x < thr
    if op == "<=":
        return x <= thr
    if op == "==":
        return x == thr
    if op == "between":
        lo, hi = thr
        return (x >= lo) & (x < hi)
    raise ValueError(op)


def _prep_fac(fac: pd.DataFrame) -> pd.DataFrame:
    fac = fac.copy()
    fac["trade_date"] = pd.to_datetime(fac["trade_date"])
    if "ma20" in fac.columns:
        fac["_above_ma20"] = (fac["close"] > fac["ma20"]).astype(float)
    if "ma60" in fac.columns:
        fac["_above_ma60"] = (fac["close"] > fac["ma60"]).astype(float)
    return fac


def _slim_cols(fac: pd.DataFrame) -> pd.DataFrame:
    use_cols = ["ts_code", "trade_date", "close", "open", "high", "low", "vol", "amount"]
    use_cols += [c for c in T1_COLS + ["ma20", "ma60", "_above_ma20", "_above_ma60"] if c in fac.columns]
    return fac[list(dict.fromkeys(use_cols))]


def build_t1_panel(
    events: pd.DataFrame,
    sample_fac: pd.DataFrame,
    baseline_fac: pd.DataFrame,
    prev_map: dict | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """样本用 sample_fac 拼 T-1；基线用 baseline_fac（通常为选股池）。"""
    sample_fac = _prep_fac(sample_fac)
    baseline_fac = _prep_fac(baseline_fac)

    if prev_map is None:
        cal = sorted(set(sample_fac["trade_date"].unique()) | set(baseline_fac["trade_date"].unique()))
        prev_map = {cal[i]: cal[i - 1] for i in range(1, len(cal))}

    ev = events.copy()
    ev["t1"] = ev["trade_date"].map(prev_map)
    ev = ev.dropna(subset=["t1"])

    slim_s = _slim_cols(sample_fac)
    slim_b = _slim_cols(baseline_fac)

    merged = ev.merge(
        slim_s,
        left_on=["ts_code", "t1"],
        right_on=["ts_code", "trade_date"],
        how="inner",
        suffixes=("_lu", "_t1"),
    )
    if "trade_date_lu" in merged.columns:
        merged = merged.rename(columns={"trade_date_lu": "limit_date", "trade_date_t1": "t1_date"})
    else:
        merged = merged.rename(columns={"trade_date": "t1_date"})
        if "trade_date_x" in merged.columns:
            merged = merged.rename(columns={"trade_date_x": "limit_date"})

    t1_days = sorted(merged["t1"].dropna().unique()) if "t1" in merged.columns else sorted(ev["t1"].unique())
    baseline = slim_b[slim_b["trade_date"].isin(t1_days)].copy()
    return merged, baseline


def summarize_rules(sample: pd.DataFrame, baseline: pd.DataFrame) -> list[dict[str, Any]]:
    rows = []
    n_s = len(sample)
    n_b = len(baseline)
    for rule in RULES:
        col = rule["col"]
        if col not in sample.columns or col not in baseline.columns:
            continue
        hit_s = _apply_rule(sample[col], rule["op"], rule["thr"])
        hit_b = _apply_rule(baseline[col], rule["op"], rule["thr"])
        ps = float(hit_s.mean()) if n_s else 0.0
        pb = float(hit_b.mean()) if n_b else 0.0
        lift = (ps / pb) if pb > 1e-9 else None
        rows.append(
            {
                "id": rule["id"],
                "label": rule["label"],
                "n_sample": int(hit_s.sum()),
                "pct_sample": round(ps * 100, 2),
                "pct_baseline": round(pb * 100, 2),
                "lift": None if lift is None else round(lift, 3),
                "n_sample_total": n_s,
            }
        )
    rows.sort(key=lambda r: (-(r["lift"] or 0), -r["pct_sample"]))
    return rows


def dist_stats(sample: pd.DataFrame, baseline: pd.DataFrame) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for col in T1_COLS:
        if col not in sample.columns:
            continue
        s = pd.to_numeric(sample[col], errors="coerce").dropna()
        b = pd.to_numeric(baseline[col], errors="coerce").dropna()
        if s.empty:
            continue
        out[col] = {
            "sample_median": round(float(s.median()), 4),
            "sample_mean": round(float(s.mean()), 4),
            "sample_p25": round(float(s.quantile(0.25)), 4),
            "sample_p75": round(float(s.quantile(0.75)), 4),
            "base_median": round(float(b.median()), 4) if len(b) else None,
            "base_mean": round(float(b.mean()), 4) if len(b) else None,
        }
    return out


def board_of(code: str) -> str:
    if code.endswith(".BJ") or code.startswith("8") or code.startswith("4"):
        return "北交"
    if code.startswith("688"):
        return "科创"
    if code.startswith("300") or code.startswith("301"):
        return "创业"
    return "主板"


def _takeaways(
    commons: list[dict],
    weak: list[dict],
    notable: list[dict],
    dists: dict,
    sample: pd.DataFrame,
    mode: str,
) -> list[str]:
    lines = []
    lines.append(f"样本模式：{mode}，T-1 可匹配 {len(sample)} 条。")
    if commons:
        top = "；".join(f"{c['label']}({c['pct_sample']}%/{c['lift']}x)" for c in commons[:5])
        lines.append(f"高 lift 共性（样本≥55%且优于因子池基线）：{top}")
    else:
        lines.append("未发现「命中≥55% 且显著优于因子池」的单一 T-1 硬条件。")
    if notable:
        top = "；".join(f"{c['label']}({c['pct_sample']}%/{c['lift']}x)" for c in notable[:5])
        lines.append(f"显著偏置（lift≥1.15 且 n≥200，可作弱共性）：{top}")
    if weak:
        lines.append(
            "高频但无 lift："
            + "；".join(w["label"] for w in weak[:3])
            + " → 池内本来就常见，不能当选股钥匙。"
        )
    r1 = dists.get("ret_1d") or {}
    if r1:
        lines.append(
            f"T-1 涨跌中位数 {r1.get('sample_median')} vs 池基线 {r1.get('base_median')}；"
            "多数涨停并非「昨日强势蓄势」单一模式。"
        )
    lines.append("结论仅作外接观察，禁止直接改 score_v3 / 自动下单。")
    return lines


def _to_md(p: dict[str, Any]) -> str:
    lines = [
        "# 涨停板 T-1 技术指标外接透镜",
        "",
        f"> 生成：{p['generated_at']} ｜ 窗口 {p['window']['start']} → {p['window']['end']}",
        f"> 样本模式：`{p.get('sample_mode')}` ｜ **audit-only**：不修改 score_v3 / 持仓计划。",
        "",
        "## 覆盖",
        "",
        f"- 涨停事件：{p['n_limit_events']}",
        f"- T-1 可匹配样本：{p['n_t1_matched']}（匹配率 {p['match_rate']:.1%}）",
        f"- 其中来自因子池：{p['n_from_pool']}；池外自算因子：{p['n_from_expanded']}",
        f"- 基线（因子池同行日期）：{p['n_baseline_rows']}",
        "",
        "## 结论要点",
        "",
    ]
    for t in p.get("takeaways") or []:
        lines.append(f"- {t}")
    lines += ["", "## 高 lift 共性（≥55% 命中）", ""]
    if p.get("commons_high_lift"):
        lines += ["| 规则 | 样本命中% | 池基线% | lift |", "|------|----------:|--------:|-----:|"]
        for r in p["commons_high_lift"]:
            lines.append(
                f"| {r['label']} | {r['pct_sample']} | {r['pct_baseline']} | {r['lift']} |"
            )
    else:
        lines.append("_无_")
    lines += ["", "## 显著偏置（lift≥1.15 且 n≥200）", ""]
    if p.get("notable_lifts"):
        lines += ["| 规则 | 样本命中% | 池基线% | lift | n |", "|------|----------:|--------:|-----:|--:|"]
        for r in p["notable_lifts"]:
            lines.append(
                f"| {r['label']} | {r['pct_sample']} | {r['pct_baseline']} | {r['lift']} | {r['n_sample']} |"
            )
    else:
        lines.append("_无_")
    lines += ["", "## 全部规则（按 lift 排序）", ""]
    lines += ["| 规则 | 样本% | 池基线% | lift | n |", "|------|------:|--------:|-----:|--:|"]
    for r in p.get("rules") or []:
        lines.append(
            f"| {r['label']} | {r['pct_sample']} | {r['pct_baseline']} | {r.get('lift')} | {r['n_sample']} |"
        )
    lines += ["", "## T-1 分布（中位数）", ""]
    lines += ["| 指标 | 涨停样本 | 因子池基线 |", "|------|--------:|----------:|"]
    for col, st in (p.get("t1_distributions") or {}).items():
        lines.append(f"| {col} | {st.get('sample_median')} | {st.get('base_median')} |")
    if p.get("industry_top"):
        lines += ["", "## 行业（样本）", ""]
        for x in p["industry_top"][:10]:
            lines.append(f"- {x['industry']}: {x['n']}（{x['pct']}%）")
    lines += [
        "",
        "## 文件",
        "",
        f"- `{p['files']['json']}`",
        f"- `{p['files']['features']}`",
        f"- `{p['files']['events']}`",
        f"- `{p['files'].get('ohlcv', 'output/guardian/limitup_t1_ohlcv_cache.csv')}`",
        "",
    ]
    return "\n".join(lines) + "\n"


def run(
    start: str,
    end: str,
    refresh_events: bool = False,
    pool_only: bool = False,
    refresh_ohlcv: bool = False,
    with_mf: bool = True,
) -> dict[str, Any]:
    OUT.mkdir(parents=True, exist_ok=True)
    GUARD.mkdir(parents=True, exist_ok=True)

    events = load_or_fetch_events(start, end, refresh_events)
    print(
        f"events {len(events)} days={events['trade_date'].nunique()} "
        f"{events['trade_date'].min().date()}→{events['trade_date'].max().date()}"
    )

    pool_fac = pd.read_csv(FACTORS, parse_dates=["trade_date"], dtype={"ts_code": str}, low_memory=False)
    pool_codes = set(pool_fac["ts_code"].astype(str).unique())
    event_codes = set(events["ts_code"].astype(str).unique())

    mode = "pool_only"
    if pool_only:
        sample_fac = pool_fac
    else:
        mode = "expanded_ohlcv"
        need_codes = event_codes
        print(f"expand: unique limitup codes={len(need_codes)} (pool={len(need_codes & pool_codes)})")
        ohlcv = fetch_ohlcv_for_codes(need_codes, start, end, refresh=refresh_ohlcv)
        print(f"ohlcv rows={len(ohlcv)} codes={ohlcv['ts_code'].nunique()}")
        expanded = compute_factors_panel(ohlcv)
        overlap_cols = [
            c for c in pool_fac.columns if c in expanded.columns and c not in ("ts_code", "trade_date")
        ]
        pool_ov = pool_fac[pool_fac["ts_code"].isin(need_codes)][["ts_code", "trade_date"] + overlap_cols]
        sample_fac = expanded.merge(
            pool_ov,
            on=["ts_code", "trade_date"],
            how="left",
            suffixes=("", "_pool"),
        )
        for c in overlap_cols:
            pc = f"{c}_pool"
            if pc in sample_fac.columns:
                sample_fac[c] = sample_fac[pc].combine_first(sample_fac[c])
                sample_fac = sample_fac.drop(columns=[pc])

        if with_mf and "net_mf_amount" in T1_COLS:
            cal = sorted(sample_fac["trade_date"].unique())
            prev_map_tmp = {cal[i]: cal[i - 1] for i in range(1, len(cal))}
            t1s = events["trade_date"].map(prev_map_tmp).dropna().unique().tolist()
            missing_mf = True
            if "net_mf_amount" in sample_fac.columns:
                chk = sample_fac[
                    sample_fac["trade_date"].isin(t1s) & sample_fac["ts_code"].isin(event_codes)
                ]
                missing_mf = float(chk["net_mf_amount"].isna().mean()) > 0.3 if len(chk) else True
            if missing_mf:
                print(f"fetch moneyflow for {len(t1s)} t1-days…")
                mf = fetch_moneyflow_for_dates(t1s, event_codes)
                if not mf.empty:
                    if "net_mf_amount" in sample_fac.columns:
                        sample_fac = sample_fac.drop(columns=["net_mf_amount"])
                    sample_fac = sample_fac.merge(mf, on=["ts_code", "trade_date"], how="left")

    sample, baseline = build_t1_panel(events, sample_fac, pool_fac)
    print(f"T-1 matched={len(sample)} / events={len(events)} baseline={len(baseline)} mode={mode}")

    if sample.empty:
        raise RuntimeError("涨停事件与因子无 T-1 交集；请 --refresh-ohlcv 或扩大窗口")

    if "limit_date" not in sample.columns:
        sample["limit_date"] = sample.get("trade_date_lu", sample.get("trade_date"))
    if "t1_date" not in sample.columns:
        sample["t1_date"] = sample.get("t1", sample.get("trade_date_t1"))

    sample["board"] = sample["ts_code"].map(board_of)
    sample["from_pool"] = sample["ts_code"].isin(pool_codes)
    n_from_pool = int(sample["from_pool"].sum())
    n_from_exp = int((~sample["from_pool"]).sum())

    rules = summarize_rules(sample, baseline)
    dists = dist_stats(sample, baseline)
    commons = [r for r in rules if r["pct_sample"] >= 55 and (r["lift"] or 0) >= 1.05]
    weak = [r for r in rules if r["pct_sample"] >= 55 and (r["lift"] or 0) < 1.02]
    notable = [
        r
        for r in rules
        if (r["lift"] or 0) >= 1.15 and r["n_sample"] >= 200 and r not in commons
    ]

    board_pct = (sample["board"].value_counts(normalize=True) * 100).round(1).to_dict()
    ind = None
    if "industry" in sample.columns:
        ind = (
            sample["industry"]
            .fillna("未知")
            .value_counts()
            .head(12)
            .rename_axis("industry")
            .reset_index(name="n")
        )
        ind["pct"] = (ind["n"] / len(sample) * 100).round(1)
        ind = ind.to_dict("records")

    keep = [
        c
        for c in [
            "limit_date",
            "t1_date",
            "ts_code",
            "name",
            "industry",
            "board",
            "from_pool",
            "pct_chg",
            "close",
            *T1_COLS,
            "_above_ma20",
            "_above_ma60",
        ]
        if c in sample.columns
    ]
    sample[keep].to_csv(FEATURES_OUT, index=False)

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "window": {"start": start, "end": end},
        "sample_mode": mode,
        "audit_only": True,
        "primary_score_untouched": True,
        "n_limit_events": int(len(events)),
        "n_t1_matched": int(len(sample)),
        "match_rate": round(len(sample) / max(len(events), 1), 4),
        "n_from_pool": n_from_pool,
        "n_from_expanded": n_from_exp,
        "n_pool_t1_overlap": n_from_pool,
        "overlap_rate": round(n_from_pool / max(len(events), 1), 4),
        "n_baseline_rows": int(len(baseline)),
        "board_pct": board_pct,
        "industry_top": ind,
        "t1_distributions": dists,
        "rules": rules,
        "commons_high_lift": commons,
        "commons_but_no_lift": weak,
        "notable_lifts": notable,
        "takeaways": _takeaways(commons, weak, notable, dists, sample, mode),
        "files": {
            "events": str(EVENTS_CACHE.relative_to(ROOT)),
            "ohlcv": str(OHLCV_CACHE.relative_to(ROOT)),
            "features": str(FEATURES_OUT.relative_to(ROOT)),
            "json": str(OUT_JSON.relative_to(ROOT)),
            "md": str(OUT_MD.relative_to(ROOT)),
        },
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(_to_md(payload), encoding="utf-8")
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")
    return payload


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="涨停 T-1 技术共性外接透镜")
    ap.add_argument("--start", default="2026-06-22")
    ap.add_argument("--end", default=None, help="默认=因子最新日")
    ap.add_argument("--refresh-events", action="store_true")
    ap.add_argument("--refresh-ohlcv", action="store_true")
    ap.add_argument("--pool-only", action="store_true", help="仅用因子池交集（旧行为）")
    ap.add_argument("--no-mf", action="store_true", help="不拉 moneyflow")
    args = ap.parse_args(argv)
    end = args.end
    if not end:
        fac = pd.read_csv(FACTORS, usecols=["trade_date"], parse_dates=["trade_date"])
        end = str(fac["trade_date"].max().date())
    run(
        args.start,
        end,
        refresh_events=args.refresh_events,
        pool_only=args.pool_only,
        refresh_ohlcv=args.refresh_ohlcv,
        with_mf=not args.no_mf,
    )


if __name__ == "__main__":
    main()
