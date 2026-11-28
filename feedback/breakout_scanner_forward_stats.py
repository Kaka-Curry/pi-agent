# -*- coding: utf-8 -*-
"""
起爆扫描信号 — 前瞻收益统计（验证「起爆 + rev」是否有 edge）。

用法（在 adaptive_factor_search 目录）:
  python feedback/breakout_scanner_forward_stats.py
  python feedback/breakout_scanner_forward_stats.py --with-tags
  python feedback/breakout_scanner_forward_stats.py --source csv --horizons 5,10,20

输出:
  output/backtest/breakout_scanner_forward_detail.csv
  output/backtest/breakout_scanner_forward_summary.csv
  output/backtest/breakout_scanner_forward_report.md
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scanner_breakout_setup import compute_indicators, load_data
from universe import CANDIDATE_TS_CODES, STOCK_NAME_MAP

INPUT_PATH = ROOT / "data" / "input_data.csv"
OUTPUT_DIR = ROOT / "output" / "backtest"
DETAIL_CSV = OUTPUT_DIR / "breakout_scanner_forward_detail.csv"
SUMMARY_CSV = OUTPUT_DIR / "breakout_scanner_forward_summary.csv"
REPORT_MD = OUTPUT_DIR / "breakout_scanner_forward_report.md"
REPORT_TAGGED_MD = OUTPUT_DIR / "breakout_scanner_forward_report_tagged.md"
SUMMARY_TAGGED_CSV = OUTPUT_DIR / "breakout_scanner_forward_summary_tagged.csv"
WEEKLY_STATE_PATH = OUTPUT_DIR / "breakout_forward_weekly.state"
WEEKLY_TAGGED_SINCE_DAYS = 120
RECAP_KEY_GROUPS = (
    "ALL",
    "type:底部首次放量站上MA20",
    "rev:True",
    "rev:False",
    "type:底部首次放量站上MA20|rev:True",
)

DEFAULT_HORIZONS = (1, 3, 5, 10, 20)
TAG_COLS = [
    "rev_potential_score",
    "rev_potential_flag",
    "distribution_score",
    "distribution_flag",
    "crowding_flag",
    "serenity_tier",
    "serenity_core_eligible",
    "factor_slow",
    "score_trend_60",
]



def _row_pct(v: float) -> str:
    return "—" if pd.isna(v) else f"{v * 100:+.2f}%"


def _row_hit(v: float) -> str:
    return "—" if pd.isna(v) else f"{v * 100:.1f}%"


def _pick_summary_rows(summary: pd.DataFrame, groups: tuple[str, ...]) -> pd.DataFrame:
    if summary.empty or "group" not in summary.columns:
        return pd.DataFrame()
    order = {g: i for i, g in enumerate(groups)}
    sub = summary[summary["group"].isin(groups)].copy()
    sub["_ord"] = sub["group"].map(order)
    return sub.sort_values("_ord").drop(columns=["_ord"])


def format_recap_section(*, horizons: tuple[int, ...] = (5, 10, 20)) -> str:
    """Compact markdown for daily_recap (reads cached backtest outputs)."""
    full_report = REPORT_MD if REPORT_MD.is_file() else None
    tagged_summary = SUMMARY_TAGGED_CSV if SUMMARY_TAGGED_CSV.is_file() else None
    if not full_report and not tagged_summary:
        return "## 起爆信号 Forward 验证\n\n> 尚未生成，周五自动更新或运行 `feedback/breakout_scanner_forward_stats.py`。\n"

    updated = "—"
    if WEEKLY_STATE_PATH.is_file():
        updated = WEEKLY_STATE_PATH.read_text(encoding="utf-8").strip() or updated

    lines = [
        "## 起爆信号 Forward 验证",
        "",
        f"> 上次更新：**{updated}** | 全历史见 `output/backtest/breakout_scanner_forward_report.md`",
        "",
    ]

    if REPORT_MD.is_file():
        full_sum = pd.read_csv(SUMMARY_CSV) if SUMMARY_CSV.is_file() else pd.DataFrame()
        sub = _pick_summary_rows(full_sum, ("ALL", "type:底部首次放量站上MA20"))
        if not sub.empty:
            lines.append("### 全历史 replay（节选）")
            lines.append("")
            hdr = "| 分组 | n | " + " | ".join(f"{h}日" for h in horizons) + " | " + " | ".join(f"{h}日胜率" for h in horizons) + " |"
            sep = "| --- | ---: | " + " | ".join("---:" for _ in horizons) + " | " + " | ".join("---:" for _ in horizons) + " |"
            lines.extend([hdr, sep])
            for _, r in sub.iterrows():
                means = " | ".join(_row_pct(r.get(f"mean_{h}d")) for h in horizons)
                hits = " | ".join(_row_hit(r.get(f"hit_{h}d")) for h in horizons)
                lines.append(f"| {r['group']} | {int(r['signals'])} | {means} | {hits} |")
            lines.append("")

    if SUMMARY_TAGGED_CSV.is_file():
        tagged = pd.read_csv(SUMMARY_TAGGED_CSV)
        sub = _pick_summary_rows(
            tagged,
            ("ALL", "rev:True", "rev:False", "type:底部首次放量站上MA20|rev:True"),
        )
        if not sub.empty:
            since_note = ""
            if REPORT_TAGGED_MD.is_file():
                head = REPORT_TAGGED_MD.read_text(encoding="utf-8").splitlines()
                for ln in head:
                    if ln.startswith("- 日期范围:"):
                        since_note = ln.replace("- 日期范围:", "近窗").strip()
                        break
            lines.append(f"### 近窗 + rev 标签（{since_note or 'tagged'}）")
            lines.append("")
            hdr = "| 分组 | n | " + " | ".join(f"{h}日" for h in horizons) + " | " + " | ".join(f"{h}日胜率" for h in horizons) + " |"
            sep = "| --- | ---: | " + " | ".join("---:" for _ in horizons) + " | " + " | ".join("---:" for _ in horizons) + " |"
            lines.extend([hdr, sep])
            for _, r in sub.iterrows():
                means = " | ".join(_row_pct(r.get(f"mean_{h}d")) for h in horizons)
                hits = " | ".join(_row_hit(r.get(f"hit_{h}d")) for h in horizons)
                g = str(r["group"]).replace("type:", "").replace("|rev:", " + rev:")
                lines.append(f"| {g} | {int(r['signals'])} | {means} | {hits} |")
            lines.append("")

    lines.append(
        "- **rev:True** 10/20 日收益与胜率持续优于 rev:False → 可考虑扩 universe 全网两阶段漏斗。"
    )
    return "\n".join(lines) + "\n"


def should_run_weekly(*, force: bool = False) -> bool:
    import os

    if force or os.environ.get("FORCE_BREAKOUT_FORWARD", "0") == "1":
        return True
    if datetime.now().weekday() != 4:
        return False
    today = datetime.now().strftime("%Y-%m-%d")
    if WEEKLY_STATE_PATH.is_file() and WEEKLY_STATE_PATH.read_text(encoding="utf-8").strip() == today:
        return False
    return True


def run_weekly_if_due(*, force: bool = False) -> bool:
    """Friday (or force): refresh full + tagged forward stats. Returns True if ran."""
    if not should_run_weekly(force=force):
        return False
    import subprocess
    import sys

    since = (datetime.now() - timedelta(days=WEEKLY_TAGGED_SINCE_DAYS)).strftime("%Y-%m-%d")
    cmds = [
        [sys.executable, str(ROOT / "feedback/breakout_scanner_forward_stats.py")],
        [
            sys.executable,
            str(ROOT / "feedback/breakout_scanner_forward_stats.py"),
            "--with-tags",
            "--since",
            since,
            "--horizons",
            "5,10,20",
        ],
    ]
    for cmd in cmds:
        print(f"\n>>> 运行 {' '.join(cmd[1:])}")
        subprocess.run(cmd, cwd=ROOT, check=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    WEEKLY_STATE_PATH.write_text(datetime.now().strftime("%Y-%m-%d"), encoding="utf-8")
    print(f"起爆 forward 周更完成: {WEEKLY_STATE_PATH}")
    return True

def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="起爆扫描信号 forward 统计")
    p.add_argument(
        "--source",
        choices=("replay", "csv", "both"),
        default="replay",
        help="信号来源：历史 replay / 已保存 CSV / 合并",
    )
    p.add_argument(
        "--csv-dir",
        type=str,
        default=str(ROOT / "output"),
        help="scanner_breakout_*.csv 所在目录",
    )
    p.add_argument(
        "--horizons",
        type=str,
        default=",".join(str(h) for h in DEFAULT_HORIZONS),
        help="前瞻交易日，逗号分隔，如 1,5,10,20",
    )
    p.add_argument(
        "--exclude-last-days",
        type=int,
        default=20,
        help="最近 N 个交易日无完整 forward 数据，从汇总中剔除",
    )
    p.add_argument(
        "--with-tags",
        action="store_true",
        help="按信号日合并 rev/dist/Serenity 标签（较慢，需因子表）",
    )
    p.add_argument("--since", type=str, default=None, help="仅统计该日及之后信号 YYYY-MM-DD")
    p.add_argument("--until", type=str, default=None, help="仅统计该日及之前信号 YYYY-MM-DD")
    p.add_argument("--weekly", action="store_true", help="周更模式：全历史 + 近120日带标签")
    p.add_argument("--force", action="store_true", help="忽略周五/当日已跑限制")
    return p.parse_args(argv)


def _filter_dates(signals: pd.DataFrame, since: str | None, until: str | None) -> pd.DataFrame:
    out = signals.copy()
    if since:
        out = out[out["trade_date"] >= pd.Timestamp(since)]
    if until:
        out = out[out["trade_date"] <= pd.Timestamp(until)]
    return out


def _forward_returns(prices: pd.DataFrame, horizons: tuple[int, ...]) -> pd.DataFrame:
    out = prices.sort_values(["ts_code", "trade_date"]).copy()
    for h in horizons:
        out[f"fwd_ret_{h}d"] = out.groupby("ts_code", group_keys=False)["close"].transform(
            lambda s, hh=h: s.shift(-hh) / s - 1.0
        )
    return out[["ts_code", "trade_date"] + [f"fwd_ret_{h}d" for h in horizons]]


def _pool_forward(prices: pd.DataFrame, horizons: tuple[int, ...]) -> pd.DataFrame:
    sub = prices[prices["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    sub = sub.sort_values(["ts_code", "trade_date"])
    sub["ret_1d"] = sub.groupby("ts_code")["close"].pct_change()
    daily = sub.groupby("trade_date")["ret_1d"].mean().reset_index()
    daily = daily.sort_values("trade_date").reset_index(drop=True)
    for h in horizons:
        daily[f"pool_fwd_ret_{h}d"] = daily["ret_1d"].rolling(h).apply(
            lambda x: (1.0 + x).prod() - 1.0, raw=True
        )
    return daily[["trade_date"] + [f"pool_fwd_ret_{h}d" for h in horizons]]


def _load_signals_replay() -> pd.DataFrame:
    df = load_data()
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    sig = compute_indicators(df)
    if sig.empty:
        return sig
    sig["trade_date"] = pd.to_datetime(sig["trade_date"])
    sig = sig.drop_duplicates(subset=["ts_code", "trade_date", "signal_type"], keep="last")
    sig["signal_source"] = "replay"
    return sig


def _load_signals_csv(csv_dir: Path) -> pd.DataFrame:
    paths = sorted(csv_dir.glob("scanner_breakout_*.csv"))
    if not paths:
        return pd.DataFrame()
    parts = []
    for path in paths:
        if "_archive" in path.parts:
            continue
        try:
            chunk = pd.read_csv(path)
        except Exception:
            continue
        if chunk.empty or "ts_code" not in chunk.columns:
            continue
        chunk["trade_date"] = pd.to_datetime(chunk["trade_date"])
        chunk["signal_source"] = f"csv:{path.name}"
        parts.append(chunk)
    if not parts:
        return pd.DataFrame()
    out = pd.concat(parts, ignore_index=True)
    return out.drop_duplicates(subset=["ts_code", "trade_date", "signal_type"], keep="last")


def _merge_signals(replay: pd.DataFrame, csv_sig: pd.DataFrame) -> pd.DataFrame:
    if replay.empty and csv_sig.empty:
        return pd.DataFrame()
    if replay.empty:
        return csv_sig.copy()
    if csv_sig.empty:
        return replay.copy()
    key = ["ts_code", "trade_date", "signal_type"]
    csv_cols = [c for c in csv_sig.columns if c not in replay.columns or c in key]
    merged = replay.merge(csv_sig[csv_cols], on=key, how="outer", suffixes=("", "_csv"))
    for col in TAG_COLS:
        csv_col = f"{col}_csv"
        if col in merged.columns and csv_col in merged.columns:
            merged[col] = merged[col].combine_first(merged[csv_col])
            merged = merged.drop(columns=[csv_col])
        elif csv_col in merged.columns:
            merged[col] = merged[col]
            merged = merged.drop(columns=[csv_col])
    return merged.drop_duplicates(subset=key, keep="first")


def _attach_tags(signals: pd.DataFrame) -> pd.DataFrame:
    if signals.empty:
        return signals
    from scanner_action_hints import load_score_overlay

    dates = sorted(signals["trade_date"].dropna().unique())
    overlays = []
    for i, td in enumerate(dates, 1):
        ov = load_score_overlay(pd.Timestamp(td))
        if not ov.empty:
            overlays.append(ov)
        if i % 20 == 0:
            print(f"   标签进度 {i}/{len(dates)}")
    if not overlays:
        return signals
    tags = pd.concat(overlays, ignore_index=True).drop_duplicates(["ts_code", "trade_date"])
    merge_cols = ["ts_code", "trade_date"] + [c for c in TAG_COLS if c in tags.columns]
    out = signals.merge(tags[merge_cols], on=["ts_code", "trade_date"], how="left", suffixes=("", "_tag"))
    for col in TAG_COLS:
        tag_col = f"{col}_tag"
        if tag_col in out.columns:
            if col in out.columns:
                out[col] = out[col].combine_first(out[tag_col])
            else:
                out[col] = out[tag_col]
            out = out.drop(columns=[tag_col])
    return out


def _summarize_group(s: pd.Series) -> dict:
    x = pd.to_numeric(s, errors="coerce").dropna()
    if x.empty:
        return {"n": 0, "mean": np.nan, "median": np.nan, "hit_rate": np.nan}
    return {
        "n": int(len(x)),
        "mean": float(x.mean()),
        "median": float(x.median()),
        "hit_rate": float((x > 0).mean()),
    }


def _pct(v: float) -> str:
    return "—" if pd.isna(v) else f"{v * 100:+.2f}%"


def _build_summary(detail: pd.DataFrame, horizons: tuple[int, ...]) -> pd.DataFrame:
    rows = []

    def add_row(group_name: str, sub: pd.DataFrame) -> None:
        if sub.empty:
            return
        base = {"group": group_name, "signals": len(sub)}
        for h in horizons:
            col = f"fwd_ret_{h}d"
            if col not in sub.columns:
                continue
            stats = _summarize_group(sub[col])
            base[f"n_{h}d"] = stats["n"]
            base[f"mean_{h}d"] = stats["mean"]
            base[f"hit_{h}d"] = stats["hit_rate"]
        rows.append(base)

    add_row("ALL", detail)
    for stype, sub in detail.groupby("signal_type", sort=False):
        add_row(f"type:{stype}", sub)
    if "rev_potential_flag" in detail.columns:
        for flag_val, sub in detail.groupby("rev_potential_flag", dropna=False):
            label = "rev:True" if bool(flag_val) else "rev:False"
            add_row(label, sub)
        for (stype, flag_val), sub in detail.groupby(["signal_type", "rev_potential_flag"], dropna=False):
            add_row(f"type:{stype}|rev:{bool(flag_val)}", sub)
    return pd.DataFrame(rows)


def _format_report(
    detail: pd.DataFrame,
    summary: pd.DataFrame,
    horizons: tuple[int, ...],
    *,
    source: str,
    with_tags: bool,
) -> str:
    lines = [
        "# 起爆扫描 Forward 统计",
        "",
        f"- 信号来源: **{source}**",
        f"- 标签合并: **{'是' if with_tags else '否'}**",
        f"- 有效信号数: **{len(detail)}**",
        f"- 日期范围: {detail['trade_date'].min().date() if not detail.empty else '—'}"
        f" ~ {detail['trade_date'].max().date() if not detail.empty else '—'}",
        "",
        "## 汇总",
        "",
    ]
    if summary.empty:
        lines.append("_无样本_")
        return "\n".join(lines) + "\n"

    header = "| 分组 | 信号数 | " + " | ".join(f"{h}日均" for h in horizons) + " | " + " | ".join(
        f"{h}日胜率" for h in horizons
    ) + " |"
    sep = "| --- | ---: | " + " | ".join("---:" for _ in horizons) + " | " + " | ".join(
        "---:" for _ in horizons
    ) + " |"
    lines.extend([header, sep])
    for _, r in summary.iterrows():
        means = " | ".join(_pct(r.get(f"mean_{h}d")) for h in horizons)
        hits = " | ".join(
            "—" if pd.isna(r.get(f"hit_{h}d")) else f"{r.get(f'hit_{h}d') * 100:.1f}%"
            for h in horizons
        )
        lines.append(f"| {r['group']} | {int(r['signals'])} | {means} | {hits} |")

    lines.extend([
        "",
        "## 解读",
        "",
        "- **rev:True vs rev:False**：5/10 日均收益与胜率差异大 → 标签有验证价值。",
        "- 样本少时结论仅为方向性；可 `--source both` 合并已保存 scanner CSV。",
        "",
    ])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    if args.weekly:
        run_weekly_if_due(force=args.force)
        return
    horizons = tuple(int(x.strip()) for x in args.horizons.split(",") if x.strip())
    max_h = max(horizons) if horizons else 20

    print("📈 起爆信号 forward 统计")
    replay = pd.DataFrame()
    csv_sig = pd.DataFrame()
    if args.source in ("replay", "both"):
        print("   replay 历史形态…")
        replay = _load_signals_replay()
        print(f"   replay 信号: {len(replay)}")
    if args.source in ("csv", "both"):
        csv_sig = _load_signals_csv(Path(args.csv_dir))
        print(f"   CSV 信号: {len(csv_sig)}")

    if args.source == "replay":
        signals = replay
    elif args.source == "csv":
        signals = csv_sig
    else:
        signals = _merge_signals(replay, csv_sig)
    print(f"   合并后信号: {len(signals)}")

    signals = _filter_dates(signals, args.since, args.until)
    print(f"   日期过滤后: {len(signals)}")

    if signals.empty:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        REPORT_MD.write_text("# 起爆扫描 Forward 统计\n\n_无信号_\n", encoding="utf-8")
        print(f"报告: {REPORT_MD}")
        return

    if args.with_tags and "rev_potential_flag" not in signals.columns:
        print("   合并评分标签…")
        signals = _attach_tags(signals)

    prices = pd.read_csv(INPUT_PATH)
    prices["trade_date"] = pd.to_datetime(prices["trade_date"])
    prices = prices.sort_values(["ts_code", "trade_date"])

    last_dates = sorted(prices["trade_date"].unique())
    cut_idx = max(0, len(last_dates) - max(args.exclude_last_days, max_h))
    cutoff = last_dates[cut_idx]
    signals = signals[signals["trade_date"] <= cutoff].copy()
    print(f"   剔除近 {args.exclude_last_days} 日后可统计: {len(signals)}")

    fwd = _forward_returns(prices, horizons)
    pool_fwd = _pool_forward(prices, horizons)
    detail = signals.merge(fwd, on=["ts_code", "trade_date"], how="left")
    detail = detail.merge(pool_fwd, on="trade_date", how="left")
    detail["name"] = detail["ts_code"].map(STOCK_NAME_MAP)

    summary = _build_summary(detail, horizons)
    report = _format_report(detail, summary, horizons, source=args.source, with_tags=args.with_tags)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    suffix = "_tagged" if args.with_tags else ""
    detail_path = OUTPUT_DIR / f"breakout_scanner_forward_detail{suffix}.csv"
    summary_path = OUTPUT_DIR / f"breakout_scanner_forward_summary{suffix}.csv"
    report_path = OUTPUT_DIR / f"breakout_scanner_forward_report{suffix}.md"
    detail.to_csv(detail_path, index=False, encoding="utf-8-sig")
    summary.to_csv(summary_path, index=False, encoding="utf-8-sig")
    report_path.write_text(report, encoding="utf-8")
    if not suffix:
        detail.to_csv(DETAIL_CSV, index=False, encoding="utf-8-sig")
        summary.to_csv(SUMMARY_CSV, index=False, encoding="utf-8-sig")
        REPORT_MD.write_text(report, encoding="utf-8")
    print(f"明细: {detail_path}")
    print(f"汇总: {summary_path}")
    print(f"报告: {report_path}")


if __name__ == "__main__":
    main()
