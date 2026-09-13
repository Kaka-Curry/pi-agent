# -*- coding: utf-8 -*-
"""
起爆点扫描器 — 收盘后自动扫全池，识别三类起爆形态：

1. 放量突破前高（近60日/120日新高 + 量比 > 1.5）
2. 箱体突破（近30日横盘整理后放量上穿箱体上沿）
3. 底部首次放量站上MA20（近60日低点附近 + 量比放大 + 近5日首次站上MA20）

输出到 output/ 下 CSV + Markdown，可嵌入 daily_recap。

使用方法（位于 adaptive_factor_search 目录下）：
  python scanner_breakout_setup.py                           # 自动取最新日
  python scanner_breakout_setup.py --date 20260605           # 指定日期
  python scanner_breakout_setup.py --output-dir ./output     # 指定输出目录

依赖：scoring.py 的 get_latest_snapshot, universe 的 STOCK_NAME_MAP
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

# ── 起爆点参数 ──
HIGH_LOOKBACK_60 = 60  # 60日新高
HIGH_LOOKBACK_120 = 120  # 120日新高
VOL_RATIO_MIN = 1.5  # 放量倍数门槛
BOX_MIN_DAYS = 25  # 箱体整理最小天数
BOX_MAX_DAYS = 65  # 箱体整理最大天数
BOX_RANGE_MAX_PCT = 0.15  # 箱体最高最低波动 ≤15%
BREAKOUT_VOL_RATIO = 1.3  # 箱体突破量比门槛
BASE_VOL_WINDOW = 20  # 量比计算窗口
MIN_TRADING_DAYS = 20  # 上市最短交易日数
BOTTOM_MA20_CROSS_VOL_RATIO = 1.5  # 当日量 / 20日均量（回测优选，原 1.2）
BOTTOM_LOOKBACK = 60  # 底部识别回看天数
BOTTOM_MAX_DIST_PCT = 0.20  # 收盘价距回看低点 ≤20%（底部区域）
BOTTOM_MA20_MAX_BIAS = 0.08  # 刚站上 MA20，偏离不超过 8%
BOTTOM_VOL_RATIO_5_20_HINT = 1.15  # 5/20 均量比参考线（二次排序，非硬过滤）
BOTTOM_SIGNAL_TYPE = "底部首次放量站上MA20"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="起爆点扫描器")
    p.add_argument("--date", type=str, default=None, help="扫描日期 YYYYMMDD，默认最新")
    p.add_argument("--output-dir", type=str, default=str(OUTPUT_DIR), help="输出目录")
    return p.parse_args(argv)


def load_data() -> pd.DataFrame:
    """加载全量日线数据"""
    df = pd.read_csv(INPUT_PATH)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    return df


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """为每只股票计算各种技术指标"""
    results = []

    for code, grp in df.groupby("ts_code"):
        grp = grp.sort_values("trade_date").reset_index(drop=True)
        if len(grp) < MIN_TRADING_DAYS:
            continue

        close = grp["close"].values
        vol = grp["vol"].values
        high = grp["high"].values
        low = grp["low"].values
        dates = grp["trade_date"].values

        # MA20 / MA60
        ma20 = pd.Series(close).rolling(20, min_periods=20).mean().values
        ma60 = pd.Series(close).rolling(60, min_periods=40).mean().values

        # 前高
        high_60 = pd.Series(high).rolling(HIGH_LOOKBACK_60, min_periods=20).max().values
        high_120 = pd.Series(high).rolling(HIGH_LOOKBACK_120, min_periods=40).max().values

        # 5日/20日均量
        avg_vol_5 = pd.Series(vol).rolling(5, min_periods=3).mean().values
        avg_vol_20 = pd.Series(vol).rolling(BASE_VOL_WINDOW, min_periods=10).mean().values
        vol_ratio_20 = vol / np.where(avg_vol_20 > 0, avg_vol_20, 1)
        vol_ratio_5_20 = avg_vol_5 / np.where(avg_vol_20 > 0, avg_vol_20, 1)

        # 箱体识别：滚动窗口内最高最低振幅
        box_ranges = []
        for i in range(len(grp)):
            start = max(0, i - BOX_MAX_DAYS)
            window_high = np.max(high[start : i + 1])
            window_low = np.min(low[start : i + 1])
            mean_price = (window_high + window_low) / 2
            if mean_price > 0:
                amp = (window_high - window_low) / mean_price
            else:
                amp = 1.0
            box_ranges.append((start, amp, window_high, window_low))

        # 收盘站上 MA20（底部放量）
        above_ma20 = close > ma20


        def _finalize_breakout_row(base_row: dict, idx: int) -> dict:
            enrich_row_with_fib(
                base_row,
                price=base_row["close"],
                low=low,
                high=high,
                i=idx,
                include_extensions=True,
                lookback=HIGH_LOOKBACK_60,
                min_rise_pct=0.10,
            )
            return base_row

        for i in range(len(grp)):
            if i < MIN_TRADING_DAYS or np.isnan(ma20[i]):
                continue

            row = {
                "ts_code": code,
                "trade_date": dates[i],
                "close": close[i],
                "vol": vol[i],
                "ma20": ma20[i],
                "ma60": ma60[i],
                "high_60d": high_60[i],
                "high_120d": high_120[i],
                "vol_ratio_20": vol_ratio_20[i],
            }

            # ── 形态1: 放量突破前高 ──
            if (
                not np.isnan(high_60[i])
                and close[i] >= high_60[i] * 0.99  # 接近前高
                and vol_ratio_20[i] >= VOL_RATIO_MIN  # 放量
                and close[i] > ma20[i]  # 在 MA20 上方
            ):
                row["signal_type"] = "放量突破60日新高"
                row["signal_detail"] = (
                    f"收盘{close[i]:.2f}≈60日高{high_60[i]:.2f}"
                    f" | 量比{vol_ratio_20[i]:.2f}x"
                )
                results.append(_finalize_breakout_row(row.copy(), i))

            if (
                not np.isnan(high_120[i])
                and close[i] >= high_120[i] * 0.99
                and vol_ratio_20[i] >= VOL_RATIO_MIN
                and close[i] > ma20[i]
            ):
                row["signal_type"] = "放量突破120日新高"
                row["signal_detail"] = (
                    f"收盘{close[i]:.2f}≈120日高{high_120[i]:.2f}"
                    f" | 量比{vol_ratio_20[i]:.2f}x"
                )
                results.append(_finalize_breakout_row(row.copy(), i))

            # ── 形态2: 箱体突破 ──
            start_idx, amp, box_high, box_low = box_ranges[i]
            days_in_box = i - start_idx
            if (
                days_in_box >= BOX_MIN_DAYS
                and amp <= BOX_RANGE_MAX_PCT
                and close[i] > box_high * 0.99  # 接近箱体上沿
                and close[i] > ma20[i]
                and vol_ratio_20[i] >= BREAKOUT_VOL_RATIO
            ):
                # 检查前一天是否在箱体内
                prev_close = close[i - 1] if i > 0 else 0
                if prev_close <= box_high * 0.98:  # 前一天还在箱内
                    row["signal_type"] = f"箱体突破（{days_in_box}日整理）"
                    row["signal_detail"] = (
                        f"箱体{box_low:.2f}~{box_high:.2f} | "
                        f"振幅{amp*100:.1f}% | 量比{vol_ratio_20[i]:.2f}x"
                    )
                    results.append(_finalize_breakout_row(row.copy(), i))

            # ── 形态3: 底部区 + 放量 + 首次站上 MA20 ──
            lookback_start = max(0, i - BOTTOM_LOOKBACK)
            window_low = np.min(low[lookback_start : i + 1]) if i > lookback_start else low[i]
            bottom_dist_pct = (
                (close[i] - window_low) / close[i] if close[i] > 0 else 1.0
            )
            ma20_bias_pct = (
                (close[i] - ma20[i]) / ma20[i] if ma20[i] > 0 else 0.0
            )
            if (
                above_ma20[i]
                and not (above_ma20[max(0, i - 5) : i].any())  # 前5日未站上MA20
                and vol_ratio_20[i] >= BOTTOM_MA20_CROSS_VOL_RATIO
                and ma20_bias_pct <= BOTTOM_MA20_MAX_BIAS
                and bottom_dist_pct < BOTTOM_MAX_DIST_PCT
            ):
                row["signal_type"] = BOTTOM_SIGNAL_TYPE
                row["bottom_low_60d"] = float(window_low)
                row["bottom_dist_pct"] = float(bottom_dist_pct)
                row["ma20_bias_pct"] = float(ma20_bias_pct)
                row["vol_ratio_5_20"] = float(vol_ratio_5_20[i])
                vr520 = vol_ratio_5_20[i]
                vr520_s = f" | 5/20均量比{vr520:.2f}x" if not np.isnan(vr520) else ""
                row["signal_detail"] = (
                    f"底部(距{BOTTOM_LOOKBACK}日低+{bottom_dist_pct * 100:.1f}%) | "
                    f"量比{vol_ratio_20[i]:.2f}x{vr520_s} | "
                    f"首站MA20(+{ma20_bias_pct * 100:.1f}%)"
                )
                results.append(_finalize_breakout_row(row.copy(), i))

    return pd.DataFrame(results)


def format_markdown(df_signals: pd.DataFrame, scan_date_str: str) -> str:
    """格式化成复盘 Markdown 板块"""
    if df_signals.empty:
        return (
            f"\n## 起爆点扫描\n\n"
            f"> 扫描基准日：**{scan_date_str}** | 未检出符合条件标的\n"
        )

    lines = [
        f"\n## 起爆点扫描\n",
        f"> 扫描基准日：**{scan_date_str}** | 共 **{len(df_signals)}** 个信号",
        "",
        "> **Fib 扩展说明**：`fib_target_1_0` 为前高参考；`fib_target_1_618` 为将前一段涨幅按 1.618 倍延展的潜在目标/阻力区，仅供参考。",
    ]

    # 按信号类型分组展示
    for stype in [
        "放量突破120日新高",
        "放量突破60日新高",
        "箱体突破",
        BOTTOM_SIGNAL_TYPE,
    ]:
        subset = df_signals[
            df_signals["signal_type"].str.contains(
                stype.replace("(", r"\(").replace(")", r"\)"), regex=False
            )
        ]
        if subset.empty:
            continue
        lines.append(f"\n### {stype}")
        if stype == BOTTOM_SIGNAL_TYPE:
            lines.append(
                f"\n> **三重条件**：① 收盘在近{BOTTOM_LOOKBACK}日低点 **+{BOTTOM_MAX_DIST_PCT * 100:.0f}%** 以内；"
                f"② 当日量 ≥ **{BOTTOM_MA20_CROSS_VOL_RATIO}×** 20日均量；"
                f"③ 近5日**首次**站上 MA20，且偏离 ≤ **{BOTTOM_MA20_MAX_BIAS * 100:.0f}%**"
            )
            lines.append(
                "\n| 代码 | 名称 | 收盘 | 60日低 | 距低 | 量比 | 5/20均量比 | MA20偏离 | 目标1.0 | 目标1.618 | 标签 |"
            )
            lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
            for _, r in subset.iterrows():
                name = STOCK_NAME_MAP.get(r["ts_code"], "")
                dist = r.get("bottom_dist_pct")
                bias = r.get("ma20_bias_pct")
                low60 = r.get("bottom_low_60d", r.get("bottom_low_60d"))
                dist_s = f"+{float(dist) * 100:.1f}%" if pd.notna(dist) else "—"
                bias_s = f"+{float(bias) * 100:.1f}%" if pd.notna(bias) else "—"
                low_s = f"{float(low60):.2f}" if pd.notna(low60) else "—"
                tags = format_tag_badge(r)
                vr520 = r.get("vol_ratio_5_20")
                vr520_s = f"{float(vr520):.2f}x" if pd.notna(vr520) else "—"
                t10 = r.get("fib_target_1_0")
                t1618 = r.get("fib_target_1_618")
                t10_s = f"{float(t10):.2f}" if pd.notna(t10) else "—"
                t1618_s = f"{float(t1618):.2f}" if pd.notna(t1618) else "—"
                lines.append(
                    f"| {r['ts_code']} | {name} | {r['close']:.2f} | {low_s} | "
                    f"{dist_s} | {r['vol_ratio_20']:.2f}x | {vr520_s} | {bias_s} | {t10_s} | {t1618_s} | {tags} |"
                )
            continue
        lines.append(f"\n| 代码 | 名称 | 收盘 | MA20 | 量比 | 目标1.0 | 目标1.618 | 备注 |")
        lines.append(f"| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
        for _, r in subset.iterrows():
            name = STOCK_NAME_MAP.get(r["ts_code"], "")
            t10 = r.get("fib_target_1_0")
            t1618 = r.get("fib_target_1_618")
            t10_s = f"{float(t10):.2f}" if pd.notna(t10) else "—"
            t1618_s = f"{float(t1618):.2f}" if pd.notna(t1618) else "—"
            lines.append(
                f"| {r['ts_code']} | {name} | {r['close']:.2f} | "
                f"{r['ma20']:.2f} | {r['vol_ratio_20']:.2f}x | {t10_s} | {t1618_s} | "
                f"{r.get('signal_detail', '')} |"
            )

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)

    print("🔍 起爆点扫描器 · scanning…")
    df = load_data()

    if args.date:
        target_date = pd.Timestamp(args.date)
    else:
        target_date = df["trade_date"].max()

    print(f"   基准日: {target_date.date()} | 全池 {df['ts_code'].nunique()} 只")

    # 只保留到目标日
    df_hist = df[df["trade_date"] <= target_date].copy()
    print(f"   历史数据: {len(df_hist)} 行")

    results = compute_indicators(df_hist)

    if results.empty:
        print("   未检出起爆点信号")
        # 仍然输出空文件
        scan_date_str = target_date.strftime("%Y-%m-%d")
        md = format_markdown(results, scan_date_str)
        out_dir = Path(args.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        md_path = out_dir / f"scanner_breakout_{target_date.strftime('%Y%m%d')}.md"
        md_path.write_text(md, encoding="utf-8")
        print(f"   空报告写入: {md_path}")
        return

    # 去重：同股票同一信号类型只保留最新的一条
    results = results.sort_values("trade_date").drop_duplicates(
        subset=["ts_code", "signal_type"], keep="last"
    )

    # 只保留最新交易日
    latest_date = results["trade_date"].max()
    results = results[results["trade_date"] == latest_date].copy()
    if results.empty:
        print(f"   最新交易日 {latest_date.date()} 无起爆点信号")
        scan_date_str = latest_date.strftime("%Y-%m-%d")
        md = format_markdown(results, scan_date_str)
        out_dir = Path(args.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        md_path = out_dir / f"scanner_breakout_{latest_date.strftime('%Y%m%d')}.md"
        md_path.write_text(md, encoding="utf-8")
        print(f"   空报告写入: {md_path}")
        return

    # 排序：按量比降序
    results = results.sort_values("vol_ratio_20", ascending=False).reset_index(drop=True)

    results = enrich_scanner_with_tags(results, latest_date)

    # 保存 CSV
    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"scanner_breakout_{target_date.strftime('%Y%m%d')}.csv"
    results.to_csv(csv_path, index=False, encoding="utf-8-sig")

    # 保存 MD
    scan_date_str = target_date.strftime("%Y-%m-%d")
    md = format_markdown(results, scan_date_str)
    md_path = out_dir / f"scanner_breakout_{target_date.strftime('%Y%m%d')}.md"
    md_path.write_text(md, encoding="utf-8")

    print_scan_outputs(
        results,
        csv_path=csv_path,
        md_path=md_path,
        signal_order=[
            "放量突破120日新高",
            "放量突破60日新高",
            "箱体突破",
            BOTTOM_SIGNAL_TYPE,
        ],
        match_contains=True,
    )


if __name__ == "__main__":
    main()
