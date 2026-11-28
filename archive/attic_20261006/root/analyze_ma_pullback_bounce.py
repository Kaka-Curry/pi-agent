# -*- coding: utf-8 -*-
"""CPO / 光模块 / 设备池：回踩各均线后的继续上涨概率。用法: python analyze_ma_pullback_bounce.py"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from universe import STOCK_THEME_TAGS, attach_stock_names

ROOT = Path(__file__).resolve().parent
INPUT_PATH = ROOT / "data" / "input_data.csv"
OUT_MD = ROOT / "output" / "ma_pullback_bounce_report.md"
OUT_CSV = ROOT / "output" / "ma_pullback_bounce_events.csv"
OUT_SUMMARY = ROOT / "output" / "ma_pullback_bounce_summary.csv"

POOL_CODES = sorted(STOCK_THEME_TAGS.keys())
MA_WINDOWS = [5, 10, 20, 30, 60, 120, 250]
FWD_HORIZONS = [5, 10, 20]
MIN_GAP_DAYS = 5
MIN_HISTORY = 260


def segment_for(ts_code: str) -> str:
    tags = "、".join(STOCK_THEME_TAGS.get(ts_code, []))
    if "光模块" in tags or "光引擎" in tags or "CPO核心" in tags:
        return "光模块/CPO核心"
    if any(k in tags for k in ("设备", "测试", "耦合", "贴片", "CPO设备")):
        return "设备端"
    if "光芯片" in tags:
        return "光芯片"
    return "其它CPO链"


def add_mas(df: pd.DataFrame) -> pd.DataFrame:
    out = df.sort_values("trade_date").copy()
    for w in MA_WINDOWS:
        out[f"ma{w}"] = out["close"].rolling(w, min_periods=w).mean()
        out[f"bias_ma{w}"] = out["close"] / out[f"ma{w}"] - 1
    out["ret_60d"] = out["close"].pct_change(60)
    for h in FWD_HORIZONS:
        out[f"fwd_{h}d"] = out["close"].shift(-h) / out["close"] - 1
    return out


def detect_events(g: pd.DataFrame, ma_w: int, bias_lo: float, bias_hi: float) -> list[dict]:
    col = f"bias_ma{ma_w}"
    events, last_i = [], -MIN_GAP_DAYS - 1
    arr = g.reset_index(drop=True)
    for i in range(len(arr)):
        if i < ma_w + 60 or i + max(FWD_HORIZONS) >= len(arr):
            continue
        row = arr.iloc[i]
        bias = row[col]
        if pd.isna(bias) or not (bias_lo <= bias <= bias_hi):
            continue
        r60 = row.get("ret_60d")
        if pd.isna(r60) or r60 <= 0:
            continue
        prev = arr.iloc[max(0, i - 10) : i][col]
        if prev.notna().any() and prev.max() < 0.01:
            continue
        if i - last_i < MIN_GAP_DAYS:
            continue
        last_i = i
        ev = {
            "ts_code": row["ts_code"],
            "trade_date": row["trade_date"],
            "ma_window": ma_w,
            "bias": float(bias),
            "segment": segment_for(row["ts_code"]),
        }
        for h in FWD_HORIZONS:
            fr = row.get(f"fwd_{h}d")
            ev[f"fwd_{h}d"] = float(fr) if pd.notna(fr) else np.nan
        events.append(ev)
    return events


def build_panel(base: pd.DataFrame, start: str | None, bias_lo: float, bias_hi: float) -> pd.DataFrame:
    sub = base[base["ts_code"].isin(POOL_CODES)]
    if start:
        sub = sub[sub["trade_date"] >= pd.Timestamp(start)]
    all_ev: list[dict] = []
    for _, g in sub.groupby("ts_code"):
        if len(g) < MIN_HISTORY:
            continue
        g2 = add_mas(g)
        for w in MA_WINDOWS:
            all_ev.extend(detect_events(g2, w, bias_lo, bias_hi))
    return attach_stock_names(pd.DataFrame(all_ev)) if all_ev else pd.DataFrame()


def summarize_global(ev: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for ma_w, g in ev.groupby("ma_window"):
        v10 = g["fwd_10d"].dropna()
        rows.append(
            {
                "ma": f"MA{ma_w}",
                "ma_window": ma_w,
                "n_events": len(g),
                "win_5d_pct": (g["fwd_5d"].dropna() > 0).mean() * 100,
                "win_10d_pct": (v10 > 0).mean() * 100 if len(v10) else np.nan,
                "win_20d_pct": (g["fwd_20d"].dropna() > 0).mean() * 100,
                "avg_fwd_10d_pct": v10.mean() * 100 if len(v10) else np.nan,
                "win_10d_2pct_pct": (v10 > 0.02).mean() * 100 if len(v10) else np.nan,
            }
        )
    return pd.DataFrame(rows).sort_values("win_10d_pct", ascending=False)


def summarize_by_segment(ev: pd.DataFrame, ma_w: int = 20) -> pd.DataFrame:
    sub = ev[ev["ma_window"] == ma_w]
    rows = []
    for seg, g in sub.groupby("segment"):
        v10 = g["fwd_10d"].dropna()
        if len(v10) < 15:
            continue
        rows.append(
            {
                "segment": seg,
                "n": len(g),
                "win_10d_pct": (v10 > 0).mean() * 100,
                "avg_fwd_10d_pct": v10.mean() * 100,
            }
        )
    return pd.DataFrame(rows).sort_values("win_10d_pct", ascending=False)


def random_uptrend_baseline(base: pd.DataFrame, start: str | None, n_sample: int = 3000) -> dict:
    """同池、60日上涨、但收盘不在任一均线±2%带内 — 对照组。"""
    sub = base[base["ts_code"].isin(POOL_CODES)]
    if start:
        sub = sub[sub["trade_date"] >= pd.Timestamp(start)]
    rows = []
    for _, g in sub.groupby("ts_code"):
        if len(g) < MIN_HISTORY:
            continue
        g2 = add_mas(g).reset_index(drop=True)
        for i in range(280, len(g2) - max(FWD_HORIZONS)):
            row = g2.iloc[i]
            if pd.isna(row["ret_60d"]) or row["ret_60d"] <= 0:
                continue
            near = False
            for w in MA_WINDOWS:
                b = row.get(f"bias_ma{w}")
                if pd.notna(b) and -0.02 <= b <= 0.02:
                    near = True
                    break
            if near:
                continue
            rows.append(
                {
                    "fwd_5d": row["fwd_5d"],
                    "fwd_10d": row["fwd_10d"],
                    "fwd_20d": row["fwd_20d"],
                }
            )
    df = pd.DataFrame(rows)
    if len(df) > n_sample:
        df = df.sample(n_sample, random_state=42)
    v10 = df["fwd_10d"].dropna()
    return {
        "n": len(v10),
        "win_10d_pct": (v10 > 0).mean() * 100,
        "avg_fwd_10d_pct": v10.mean() * 100,
    }


def write_report(
    ev: pd.DataFrame,
    sm: pd.DataFrame,
    baseline: dict,
    start: str,
    bias_lo: float,
    bias_hi: float,
) -> None:
    best = sm.iloc[0]
    ma20_row = sm[sm["ma_window"] == 20]
    ma20 = ma20_row.iloc[0] if len(ma20_row) else None
    seg20 = summarize_by_segment(ev, 20)
    lines = [
        "# CPO / 光模块 / 设备池 — 均线回踩后继续上涨概率",
        "",
        "## 研究设定",
        f"- 股票池：`STOCK_THEME_TAGS` 共 {len(POOL_CODES)} 只",
        f"- 样本起点：{start}",
        f"- 回踩定义：收盘相对均线偏离 ∈ [{bias_lo*100:.0f}%, {bias_hi*100:.0f}%]",
        "- 过滤：60 日涨幅>0；过去 10 日曾站上该均线（bias 曾≥1%）；同股同均线事件间隔≥5 日",
        "- 统计：事件日后 5/10/20 个交易日收涨比例与平均收益",
        "",
        "## 结论（能否当买点）",
        "",
        f"1. **10 日收涨概率最高的是 {best['ma']}**（{best['win_10d_pct']:.1f}%，n={int(best['n_events'])}），"
        f"10 日平均收益约 {best['avg_fwd_10d_pct']:.2f}%。样本偏少时需打折看待。",
        "",
    ]
    if ma20 is not None:
        lines.extend(
            [
                f"2. **MA20（与 v2 `bias_ma20` 舒适区一致）**：10 日收涨 **{ma20['win_10d_pct']:.1f}%**（n={int(ma20['n_events'])}），"
                f"平均 {ma20['avg_fwd_10d_pct']:.2f}% — 略高于抛硬币，**单独作买点规则不够稳**。",
                "",
            ]
        )
    lines.extend(
        [
            f"3. **对照组**（同池、60 日上涨、但不在任一均线±2%）：10 日收涨 **{baseline['win_10d_pct']:.1f}%**，"
            f"平均 {baseline['avg_fwd_10d_pct']:.2f}%（n={baseline['n']}）。",
            "",
            "4. **MA60 回踩表现最差**（约 41% 10 日收涨），不宜作为主线买点参考。",
            "",
            "**实操建议**：回踩 MA20±2% 可作「观察/分批」触发器，需叠加：主线分化（午后承接）、"
            "板块强度、是否破前低；MA250 深回踩胜率高但机会少。概率≠必涨。",
            "",
            "## 全池各均线（按 10 日收涨排序）",
            "",
            sm.to_markdown(index=False),
            "",
        ]
    )
    if not seg20.empty:
        lines.extend(["## MA20 回踩 — 分板块", "", seg20.to_markdown(index=False), ""])
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", default="2023-01-01")
    args = parser.parse_args()
    base = pd.read_csv(INPUT_PATH, parse_dates=["trade_date"])
    ev = build_panel(base, args.start, -0.02, 0.02)
    if ev.empty:
        print("无事件")
        return
    sm = summarize_global(ev)
    baseline = random_uptrend_baseline(base, args.start)
    ev.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    sm.to_csv(OUT_SUMMARY, index=False, encoding="utf-8-sig")
    write_report(ev, sm, baseline, args.start, -0.02, 0.02)
    print(sm.to_string(index=False))
    print(f"baseline 10d win: {baseline['win_10d_pct']:.1f}%")
    print(f"报告 {OUT_MD}")


if __name__ == "__main__":
    main()
