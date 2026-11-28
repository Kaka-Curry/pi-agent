# -*- coding: utf-8 -*-
"""
主升浪回调扫描器 — 收盘后自动扫全池，识别三类回调买入机会：

1. 主升浪回调MA20（趋势确认后首次回踩MA20 ±2%，缩量）
2. 主升浪回调MA60（趋势确认后回踩MA60 ±2%，缩量企稳）
3. 强势股首次回调（60日涨幅 >30%，首次回到MA20附近）

输出到 output/ 下 CSV + Markdown，可嵌入 daily_recap。

使用方法：
  python scanner_pullback_setup.py                           # 自动取最新日
  python scanner_pullback_setup.py --date 20260605           # 指定日期
  python scanner_pullback_setup.py --output-dir ./output     # 指定输出目录

依赖：universe.STOCK_NAME_MAP 用于获取中文名称
"""

from __future__ import annotations

import argparse
import os
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

# ── 项目路径 ──
from scanner_action_hints import enrich_scanner_with_tags, format_tag_badge
from scanner_report_utils import print_scan_outputs
from indicators.fibonacci_utils import enrich_row_with_fib
from universe import STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent
INPUT_PATH = ROOT / "data" / "input_data.csv"
OUTPUT_DIR = ROOT / "output"

# ── 回调参数 ──
TREND_LOOKBACK = 60  # 趋势确认回看天数
TREND_MIN_RETURN = 0.30  # 主升浪最小涨幅 30%
TREND_MIN_SHARPE = 0.5  # 趋势最小夏普（收益/波动）
PULLBACK_MA20_BAND = 0.02  # MA20 回踩舒适带 ±2%
PULLBACK_MA60_BAND = 0.02  # MA60 回踩舒适带 ±2%
PULLBACK_VOL_RATIO_MAX = 0.85  # 缩量条件：量比 ≤ 0.85
PULLBACK_VOL_WINDOW = 20  # 量比计算窗口
STRONG_RETURN_MIN = 0.30  # 强势股定义：60日涨幅 >30%
MIN_TRADING_DAYS = 60  # 最少交易天数


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="主升浪回调扫描器")
    p.add_argument("--date", type=str, default=None, help="扫描日期 YYYYMMDD，默认最新")
    p.add_argument("--output-dir", type=str, default=str(OUTPUT_DIR), help="输出目录")
    return p.parse_args(argv)


def load_data() -> pd.DataFrame:
    """加载全量日线数据"""
    df = pd.read_csv(INPUT_PATH)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    return df


def compute_pullback_signals(df: pd.DataFrame) -> pd.DataFrame:
    """为每只股票计算回调信号"""
    results = []

    for code, grp in df.groupby("ts_code"):
        grp = grp.sort_values("trade_date").reset_index(drop=True)
        if len(grp) < MIN_TRADING_DAYS:
            continue

        close = grp["close"].values
        high = grp["high"].values
        low = grp["low"].values
        vol = grp["vol"].values
        dates = grp["trade_date"].values

        # MA20 / MA60
        ma20 = pd.Series(close).rolling(20, min_periods=20).mean().values
        ma60 = pd.Series(close).rolling(60, min_periods=40).mean().values

        # 20日均量
        avg_vol_20 = pd.Series(vol).rolling(PULLBACK_VOL_WINDOW, min_periods=10).mean().values
        vol_ratio_20 = vol / np.where(avg_vol_20 > 0, avg_vol_20, 1)


        def _finalize_pullback_row(base_row: dict, idx: int) -> dict:
            enrich_row_with_fib(
                base_row,
                price=base_row["close"],
                low=low,
                high=high,
                i=idx,
                include_extensions=False,
                lookback=TREND_LOOKBACK,
                min_rise_pct=TREND_MIN_RETURN * 0.5,
            )
            return base_row

        for i in range(len(grp)):
            if i < MIN_TRADING_DAYS or np.isnan(ma20[i]) or np.isnan(ma60[i]):
                continue

            # 乖离率
            bias_ma20 = (close[i] - ma20[i]) / ma20[i]
            bias_ma60 = (close[i] - ma60[i]) / ma60[i]

            # 60日涨幅
            ret_60d = (close[i] - close[max(0, i - TREND_LOOKBACK)]) / close[max(0, i - TREND_LOOKBACK)]

            # 60日波动率（年化）
            window_returns = close[max(0, i - TREND_LOOKBACK) : i + 1] / np.roll(
                close[max(0, i - TREND_LOOKBACK) : i + 1], 1
            ) - 1
            if len(window_returns) > 1:
                vol_60d = np.nanstd(window_returns[1:]) * np.sqrt(252)
                sharpe_60d = (ret_60d / max(vol_60d, 0.01)) if vol_60d > 0 else 0
            else:
                vol_60d = 0
                sharpe_60d = 0

            row = {
                "ts_code": code,
                "trade_date": dates[i],
                "close": close[i],
                "ma20": ma20[i],
                "ma60": ma60[i],
                "bias_ma20": bias_ma20,
                "bias_ma60": bias_ma60,
                "vol_ratio_20": vol_ratio_20[i],
                "ret_60d": ret_60d,
                "sharpe_60d": sharpe_60d,
            }

            # ── 形态1: 主升浪回调MA20 ──
            if (
                ret_60d >= TREND_MIN_RETURN  # 确认主升浪
                and -PULLBACK_MA20_BAND <= bias_ma20 <= PULLBACK_MA20_BAND  # 回踩到MA20
                and vol_ratio_20[i] <= PULLBACK_VOL_RATIO_MAX  # 缩量
                and bias_ma60 > -PULLBACK_MA60_BAND  # 还在MA60上方
            ):
                row["signal_type"] = "主升浪回调MA20"
                row["signal_detail"] = (
                    f"60日涨幅{ret_60d*100:.1f}% | "
                    f"乖离MA20 {bias_ma20*100:+.2f}% | "
                    f"量比{vol_ratio_20[i]:.2f}x | "
                    f"夏普{sharpe_60d:.2f}"
                )
                results.append(_finalize_pullback_row(row.copy(), i))

            # ── 形态2: 主升浪回调MA60 ──
            if (
                ret_60d >= TREND_MIN_RETURN  # 确认主升浪
                and -PULLBACK_MA60_BAND <= bias_ma60 <= PULLBACK_MA60_BAND  # 回踩到MA60
                and vol_ratio_20[i] <= PULLBACK_VOL_RATIO_MAX  # 缩量
                and bias_ma20 <= 0  # 在MA20下方或附近
                and bias_ma60 >= -PULLBACK_MA60_BAND * 2  # 没跌破MA60太远
            ):
                row["signal_type"] = "主升浪回调MA60"
                row["signal_detail"] = (
                    f"60日涨幅{ret_60d*100:.1f}% | "
                    f"乖离MA60 {bias_ma60*100:+.2f}% | "
                    f"量比{vol_ratio_20[i]:.2f}x | "
                    f"夏普{sharpe_60d:.2f}"
                )
                results.append(_finalize_pullback_row(row.copy(), i))

            # ── 形态3: 强势股首次回调MA20 ──
            if (
                ret_60d >= STRONG_RETURN_MIN  # 强势股
                and -PULLBACK_MA20_BAND * 3 <= bias_ma20 <= PULLBACK_MA20_BAND * 2  # 在MA20附近
                and vol_ratio_20[i] <= 0.90  # 量比不高
                and bias_ma20 <= 0.05  # 没有远离MA20
            ):
                # 检查是否是「首次」回到MA20附近（前20日没有在MA20附近）
                lookback_start = max(MIN_TRADING_DAYS, i - 20)
                prev_bias = close[lookback_start:i] / ma20[lookback_start:i] - 1
                if len(prev_bias) > 0 and not (
                    (-PULLBACK_MA20_BAND <= prev_bias).any()
                    & (prev_bias <= PULLBACK_MA20_BAND).any()
                ):
                    row["signal_type"] = "强势股首次回调MA20"
                    row["signal_detail"] = (
                        f"60日涨幅{ret_60d*100:.1f}% | "
                        f"乖离MA20 {bias_ma20*100:+.2f}% | "
                        f"量比{vol_ratio_20[i]:.2f}x | "
                        f"夏普{sharpe_60d:.2f}"
                    )
                    results.append(_finalize_pullback_row(row.copy(), i))

    return pd.DataFrame(results)


def format_markdown(df_signals: pd.DataFrame, scan_date_str: str) -> str:
    """格式化成复盘 Markdown 板块"""
    if df_signals.empty:
        return (
            f"\n## 回调买入机会扫描\n\n"
            f"> 扫描基准日：**{scan_date_str}** | 未检出符合条件标的\n"
        )

    lines = [
        f"\n## 回调买入机会扫描\n",
        f"> 扫描基准日：**{scan_date_str}** | 共 **{len(df_signals)}** 个信号",
        "",
        "> **Fib 辅助说明**：`fib_retrace_pct` 为相对最近一段主升浪的回调深度；"
        "`fib_zone_label` 标记是否接近常见回调区间（38.2/50/61.8）。"
        "仅为结构参考，不构成单独买卖建议。",
    ]

    for stype in [
        "主升浪回调MA20",
        "主升浪回调MA60",
        "强势股首次回调MA20",
    ]:
        subset = df_signals[df_signals["signal_type"] == stype]
        if subset.empty:
            continue
        lines.append(f"\n### {stype}")
        has_hints = "pullback_action_hint" in df_signals.columns
        if has_hints:
            lines.append(
                f"\n| 代码 | 名称 | 收盘 | MA20 | 量比 | 60日涨幅 | fib回调 | fib区间 | 标签 | 动作提示 |"
            )
            lines.append(f"| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |")
        else:
            lines.append(f"\n| 代码 | 名称 | 收盘 | MA20 | MA60 | 量比 | 60日涨幅 | 乖离MA20 | fib回调 | fib区间 | 备注 |")
            lines.append(f"| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |")
        for _, r in subset.iterrows():
            name = STOCK_NAME_MAP.get(r['ts_code'], '')
            ma20_note = f"{r['ma20']:.2f}"
            if has_hints:
                hint = str(r.get("pullback_action_hint") or "—")
                fr = r.get('fib_retrace_pct')
                fr_s = f"{float(fr)*100:.1f}%" if pd.notna(fr) else "—"
                fz = str(r.get('fib_zone_label') or '—')
                lines.append(
                    f"| {r['ts_code']} | {name} | {r['close']:.2f} | {ma20_note} | "
                    f"{r['vol_ratio_20']:.2f}x | {r['ret_60d']*100:.1f}% | {fr_s} | {fz} | "
                    f"{format_tag_badge(r)} | {hint} |"
                )
            else:
                ma60_note = f"{r['ma60']:.2f}" if not np.isnan(r['ma60']) else "—"
                fr = r.get('fib_retrace_pct')
                fr_s = f"{float(fr)*100:.1f}%" if pd.notna(fr) else "—"
                fz = str(r.get('fib_zone_label') or '—')
                lines.append(
                    f"| {r['ts_code']} | {name} | {r['close']:.2f} | {ma20_note} | "
                    f"{ma60_note} | {r['vol_ratio_20']:.2f}x | "
                    f"{r['ret_60d']*100:.1f}% | {r['bias_ma20']*100:+.2f}% | {fr_s} | {fz} | "
                    f"{r.get('signal_detail', '')} |"
                )

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)

    print("🔍 回调买入机会扫描器 · scanning…")
    df = load_data()

    if args.date:
        target_date = pd.Timestamp(args.date)
    else:
        target_date = df["trade_date"].max()

    print(f"   基准日: {target_date.date()} | 全池 {df['ts_code'].nunique()} 只")

    df_hist = df[df["trade_date"] <= target_date].copy()
    print(f"   历史数据: {len(df_hist)} 行")

    results = compute_pullback_signals(df_hist)

    if results.empty:
        print("   未检出回调买入信号")
        scan_date_str = target_date.strftime("%Y-%m-%d")
        md = format_markdown(results, scan_date_str)
        out_dir = Path(args.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        md_path = out_dir / f"scanner_pullback_{target_date.strftime('%Y%m%d')}.md"
        md_path.write_text(md, encoding="utf-8")
        print(f"   空报告写入: {md_path}")
        return

    # 去重：同股票同一信号类型只保留最新的一条
    results = results.sort_values("trade_date").drop_duplicates(
        subset=["ts_code", "signal_type"], keep="last"
    )

    # 只保留最新交易日（避免同一标的连续多日重复提示）
    latest_date = results["trade_date"].max()
    results = results[results["trade_date"] == latest_date].copy()
    if results.empty:
        print(f"   最新交易日 {latest_date.date()} 无回调信号")
        scan_date_str = latest_date.strftime("%Y-%m-%d")
        md = format_markdown(results, scan_date_str)
        out_dir = Path(args.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        md_path = out_dir / f"scanner_pullback_{latest_date.strftime('%Y%m%d')}.md"
        md_path.write_text(md, encoding="utf-8")
        print(f"   空报告写入: {md_path}")
        return

    # 按回调深度排序（最接近均线的优先）
    results["pullback_depth"] = results[["bias_ma20", "bias_ma60"]].abs().min(axis=1)
    results = results.sort_values("pullback_depth").reset_index(drop=True)

    # 合并 scoring 标签 + 分层动作提示（不改变 scan 逻辑）
    results = enrich_scanner_with_tags(results, latest_date)

    # 输出
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"scanner_pullback_{target_date.strftime('%Y%m%d')}.csv"
    results.to_csv(csv_path, index=False, encoding="utf-8-sig")

    scan_date_str = target_date.strftime("%Y-%m-%d")
    md = format_markdown(results, scan_date_str)
    md_path = out_dir / f"scanner_pullback_{target_date.strftime('%Y%m%d')}.md"
    md_path.write_text(md, encoding="utf-8")

    print_scan_outputs(
        results,
        csv_path=csv_path,
        md_path=md_path,
        signal_order=[
            "主升浪回调MA20",
            "主升浪回调MA60",
            "强势股首次回调MA20",
        ],
    )

    print("\n✅ 扫描完成！可以在 daily_recap 中追加这两个扫描板块。")


if __name__ == "__main__":
    main()
