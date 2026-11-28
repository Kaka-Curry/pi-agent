# -*- coding: utf-8 -*-
"""v2 主链路复盘。v1/v2 对照来自 compare_backtest_v1_v2.py 输出。"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import json

import pandas as pd
import tushare as ts

from scoring import MIN_TRADING_DAYS
from scoring_config import PRIMARY_ELIGIBLE_COL, PRIMARY_RANK_COL, PRIMARY_SCORE_COL
from intraday_divergence import format_divergence_recap_section
from strategy_c_guidance import (
    format_strategy_c_checks,
    format_strategy_c_recap_section,
)
from universe import attach_stock_names, format_code_name_list

ROOT = Path(__file__).resolve().parent
TEMPLATE_PATH = ROOT / "templates" / "daily_recap_TEMPLATE.md"
OUTPUT_RECAP_DIR = ROOT / "output" / "recap"
TOP_N = 10
MARKET_INDEX_CODE = "000300.SH"
TIMING_MA_WINDOW = 250

TABLE_COL_LABELS = {
    "ts_code": "代码",
    "name": "名称",
    "theme_tags": "主题",
    "close": "收盘",
    "score_v2": "score_v2",
    "rank_today_v2": "排名",
    "rank_change": "排名变化",
    "score_pullback_20": "回踩分",
    "vol_factor": "波动因子",
    "factors_valid_count_new": "有效因子数",
    "score_eligible_new": "可评分",
    "score_trend_60": "趋势60",
    "score_ram_60": "RAM60",
    "rank_today": "排名(v1)",
    "score_eligible": "可评分(v1)",
}


def _run_script(name: str) -> None:
    script = ROOT / name
    print(f"\n>>> 运行 {name}")
    subprocess.run([sys.executable, str(script)], cwd=ROOT, check=True)




def _format_backtest_compare_summary(metrics_path: Path, overlap_path: Path) -> str:
    """从 compare_backtest_v1_v2.py 产物生成复盘用 Markdown 摘要。"""
    if not metrics_path.exists() or not overlap_path.exists():
        return (
            "（未找到 backtest_compare_*.csv，请先运行 compare_backtest_v1_v2.py）\n"
            "信号层 v1 归档：archive/v1/signal_v1_baseline.py"
        )
    m = pd.read_csv(metrics_path)
    o = pd.read_csv(overlap_path)
    lines = [
        "> 来源：`compare_backtest_v1_v2.py`（Top5 / 5日调仓，同框回测）",
        "",
        "| 版本 | 总收益 | 年化 | 最大回撤 | Sharpe | 平均换手 |",
        "|------|--------|------|----------|--------|----------|",
    ]
    for _, row in m.iterrows():
        lines.append(
            f"| {row['version']} | {_pct(row['total_return'])} | {_pct(row['annual_return'])} | "
            f"{_pct(row['max_drawdown'])} | {row['sharpe']:.2f} | {_pct(row['avg_turnover'])} |"
        )
    lines += [
        "",
        f"- 调仓日平均重合：**{o['overlap_count'].mean():.2f}** 只 / Top5",
        f"- 平均 Jaccard：**{o['jaccard_similarity'].mean():.2%}**",
        f"- 明细：`output/backtest_compare_overlap.csv`",
    ]
    return "\n".join(lines)


def _pct(x: float) -> str:
    return f"{x:.2%}"


def _load_timing(pro, end_date: str) -> dict:
    start = (pd.Timestamp(end_date) - pd.Timedelta(days=400)).strftime("%Y%m%d")
    df = pro.index_daily(ts_code=MARKET_INDEX_CODE, start_date=start, end_date=end_date)
    df["trade_date"] = pd.to_datetime(df["trade_date"], format="%Y%m%d")
    df = df.sort_values("trade_date")
    df[f"ma{TIMING_MA_WINDOW}"] = df["close"].rolling(TIMING_MA_WINDOW).mean()
    row = df.iloc[-1]
    close_p = float(row["close"])
    ma_p = float(row[f"ma{TIMING_MA_WINDOW}"])
    bullish = close_p > ma_p
    return {
        "hs300_close": f"{close_p:.2f}",
        "hs300_ma250": f"{ma_p:.2f}",
        "timing_verdict": "看多" if bullish else "看空",
        "position_advice": "满仓做多（Top10 等权）" if bullish else "空仓观望",
        "timing_note": "" if bullish else "> 大盘在年线下方，系统信号为**空仓**，个股 Top10 仅供参考。",
        "bullish": bullish,
        "as_of_date": pd.to_datetime(row["trade_date"]).strftime("%Y-%m-%d"),
    }


def _metrics_from_nav(nav_path: Path, label: str) -> dict:
    nav = pd.read_csv(nav_path)
    nav["trade_date"] = nav["trade_date"].astype(str)
    days = len(nav)
    s_ret = nav["strategy_nav"].iloc[-1] - 1
    b_ret = nav.get("benchmark_nav", nav.get("strategy_nav")).iloc[-1] - 1
    s_ann = (1 + s_ret) ** (252 / days) - 1 if days else 0
    b_ann = (1 + b_ret) ** (252 / days) - 1 if days else 0
    s_dd = (1 - nav["strategy_nav"] / nav["strategy_nav"].cummax()).max()
    b_dd = (
        (1 - nav["benchmark_nav"] / nav["benchmark_nav"].cummax()).max()
        if "benchmark_nav" in nav.columns
        else 0
    )
    tail = nav.tail(5)["strategy_nav"].round(4).tolist()
    return {
        f"{label}_ret_strategy": _pct(s_ret),
        f"{label}_ret_benchmark": _pct(b_ret),
        f"{label}_annual_strategy": _pct(s_ann),
        f"{label}_annual_benchmark": _pct(b_ann),
        f"{label}_mdd_strategy": _pct(s_dd),
        f"{label}_mdd_benchmark": _pct(b_dd),
        f"{label}_excess": _pct(s_ret - b_ret),
        f"{label}_range": f"{nav['trade_date'].min()} - {nav['trade_date'].max()}",
        f"{label}_nav_strategy": f"{nav['strategy_nav'].iloc[-1]:.4f}",
        f"{label}_nav_benchmark": f"{nav['benchmark_nav'].iloc[-1]:.4f}" if "benchmark_nav" in nav.columns else "—",
        f"{label}_nav_tail": ", ".join(str(x) for x in tail),
    }


def _dataframe_table_md(
    df: pd.DataFrame,
    preferred_cols: list[str],
    *,
    sort_by: list[str] | None = None,
    sort_ascending: list[bool] | None = None,
) -> str:
    view = attach_stock_names(df)
    cols = [c for c in preferred_cols if c in view.columns]
    view = view[cols].copy()
    if sort_by:
        keys = [c for c in sort_by if c in view.columns]
        asc = (sort_ascending or [True] * len(keys))[: len(keys)]
        view = view.sort_values(by=keys, ascending=asc, na_position="last")
    if "close" in view.columns:
        view["close"] = view["close"].map(lambda x: f"{x:.2f}")
    for c in ["score_volatility", "score_trend_vol", "score_trend_vol_risk", "score_v2", "score_trend_60", "score_pullback_20", "vol_factor", "score_ram_60"]:
        if c in view.columns:
            view[c] = view[c].map(lambda x: f"{x:.3f}" if pd.notna(x) else "—")
    if PRIMARY_RANK_COL in view.columns:
        view[PRIMARY_RANK_COL] = view[PRIMARY_RANK_COL].map(
            lambda x: "—" if pd.isna(x) else str(int(x)) if float(x) == int(x) else str(x)
        )
    if "rank_today" in view.columns:
        view["rank_today"] = view["rank_today"].map(
            lambda x: "—" if pd.isna(x) else str(int(x)) if float(x) == int(x) else str(x)
        )
    if "score_eligible" in view.columns:
        view["score_eligible"] = view["score_eligible"].map(lambda x: "是" if x else "否")
    if "score_eligible_new" in view.columns:
        view["score_eligible_new"] = view["score_eligible_new"].map(lambda x: "是" if x else "否")
    if "theme_tags" in view.columns:
        view["theme_tags"] = view["theme_tags"].map(
            lambda x: "—" if pd.isna(x) or not str(x).strip() else str(x)
        )
    header = "| " + " | ".join(TABLE_COL_LABELS.get(c, c) for c in cols) + " |"
    sep = "| " + " | ".join(["---"] * len(cols)) + " |"
    rows = ["| " + " | ".join(str(v) for v in row) + " |" for row in view.values]
    return "\n".join([header, sep, *rows])


def _top_table_md(top: pd.DataFrame) -> str:
    return _dataframe_table_md(
        top,
        [
            "ts_code",
            "name",
            "theme_tags",
            "close",
            PRIMARY_SCORE_COL,
            PRIMARY_RANK_COL,
            "rank_change",
            "score_pullback_20",
            "vol_factor",
            "factors_valid_count_new",
        ],
    )


def _all_scores_table_md(all_scores: pd.DataFrame) -> str:
    return _dataframe_table_md(
        all_scores,
        [
            "ts_code",
            "name",
            "close",
            "factors_valid_count_new",
            "score_eligible_new",
            "score_trend_60",
            "score_pullback_20",
            "vol_factor",
            "score_ram_60",
            PRIMARY_SCORE_COL,
            PRIMARY_RANK_COL,
        ],
        sort_by=["score_eligible_new", PRIMARY_RANK_COL],
        sort_ascending=[False, True],
    )


def _sorted_all_scores(all_scores: pd.DataFrame) -> pd.DataFrame:
    df = attach_stock_names(all_scores.copy())
    if PRIMARY_ELIGIBLE_COL in df.columns and PRIMARY_RANK_COL in df.columns:
        return df.sort_values(
            by=[PRIMARY_ELIGIBLE_COL, PRIMARY_RANK_COL],
            ascending=[False, True],
            na_position="last",
        )
    return df


def main() -> None:
    token = os.environ.get("TUSHARE_TOKEN")
    if not token and (ROOT / "tushare_token.txt").exists():
        token = (ROOT / "tushare_token.txt").read_text(encoding="utf-8").strip()
    pro = ts.pro_api(token) if token else None

    _run_script("script_0_download_daily.py")
    _run_script("script_0a_calculate_factors.py")
    _run_script("backtest_demo.py")
    _run_script("compare_backtest_v1_v2.py")
    _run_script("backtest_market_timing.py")
    _run_script("signal_demo.py")
    _run_script("feedback/factor_feedback_engine.py")
    _run_script("run_real_world_signal.py")
    _run_script("daily_ipo_watch_logger.py")

    all_scores = pd.read_csv(ROOT / "output" / "signal_demo_all.csv")
    topn_compare_summary = _format_backtest_compare_summary(
        ROOT / "output" / "backtest_compare_metrics.csv",
        ROOT / "output" / "backtest_compare_overlap.csv",
    )
    top = pd.read_csv(ROOT / "output" / "signal_demo_top10.csv")
    ineligible_path = ROOT / "output" / "signal_demo_ineligible.csv"
    ineligible = pd.read_csv(ineligible_path) if ineligible_path.exists() else pd.DataFrame()

    eligible_count = int(all_scores[PRIMARY_ELIGIBLE_COL].sum()) if PRIMARY_ELIGIBLE_COL in all_scores.columns else len(top)
    universe_count = len(all_scores)
    as_of = str(all_scores["trade_date"].iloc[0])

    file_date = datetime.now().strftime("%Y%m%d")
    OUTPUT_RECAP_DIR.mkdir(parents=True, exist_ok=True)
    scores_csv_name = f"scores_all_{file_date}.csv"
    scores_csv_path = OUTPUT_RECAP_DIR / scores_csv_name
    _sorted_all_scores(all_scores).to_csv(scores_csv_path, index=False, encoding="utf-8-sig")
    print(f"全量打分 CSV 已写入: {scores_csv_path}")

    ipo_watch_section = "（次新股观察脚本未运行）"
    try:
        from daily_ipo_watch_logger import load_summary_latest, format_recap_section

        ipo_watch_section = format_recap_section(load_summary_latest())
    except Exception as e:
        ipo_watch_section = f"（次新股观察加载失败: {e}）"

    factor_feedback_section = "（因子反馈脚本未运行）"
    try:
        from feedback.factor_feedback_engine import format_recap_section as format_factor_feedback

        factor_feedback_section = format_factor_feedback()
    except Exception as e:
        factor_feedback_section = f"（因子反馈加载失败: {e}）"

    pool_sync_path = ROOT / "output" / "pool_sync.json"
    if pool_sync_path.exists():
        pool_info = json.loads(pool_sync_path.read_text(encoding="utf-8"))
        from universe_sync import format_pool_sync_summary
        pool_sync_summary = format_pool_sync_summary(pool_info)
    else:
        pool_sync_summary = "（未找到 pool_sync.json，请先运行 script_0_download_daily.py）"

    ctx: dict[str, str] = {
        "report_date": datetime.now().strftime("%Y-%m-%d"),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "as_of_date": as_of,
        "eligible_count": str(eligible_count),
        "universe_count": str(universe_count),
        "top_n": str(TOP_N),
        "top10_table": _top_table_md(top),
        "all_scores_table": _all_scores_table_md(all_scores),
        "scores_csv_filename": scores_csv_name,
        "topn_compare_summary": topn_compare_summary,
        "hold_list": format_code_name_list(top["ts_code"].tolist()),
        "next_session_hint": "下一 A 股交易日（请自行对照交易所日历）",
        "backfill_status": "已按股票执行全量/增量回补（见 output/pool_sync.json）",
        "pool_sync_summary": pool_sync_summary,
        "ineligible_count": str(len(ineligible)),
        "min_trading_days": str(MIN_TRADING_DAYS),
        "check_1": "开盘前确认沪深300仍位于年线之上（若跌破则改为空仓）",
        "check_2": f"按 Top{TOP_N} 等权调仓；单票目标权重约 {100/TOP_N:.1f}%",
        "check_3": "复核不可评分清单，避免误买入历史不足标的",
        "strategy_c_section": "> 运行 signal_demo 后生成 C 策略段。\n",
        "divergence_section": "",
        "risk_notes": "无" if eligible_count >= TOP_N else f"可评分池仅 {eligible_count} 只，Top{TOP_N} 可能不足",
        "ipo_watch_section": ipo_watch_section,
        "factor_feedback_section": factor_feedback_section,
        "ineligible_summary": (
            attach_stock_names(ineligible)[["ts_code", "name", "factors_valid_count_new"]]
            .head(15)
            .to_string(index=False)
            if not ineligible.empty
            else "（无）"
        ),
        "bt_demo_top_n": "5",
        "bt_demo_freq": "5",
        "bt_timing_top_n": "10",
        "bt_timing_freq": "10",
    }

    ctx.update(_metrics_from_nav(ROOT / "output" / "backtest_demo_nav.csv", "bt_demo"))
    timing_nav = pd.read_csv(ROOT / "output" / "backtest_market_timing_nav.csv")
    days = len(timing_nav)
    tr = timing_nav["strategy_nav"].iloc[-1] - 1
    ctx.update(
        {
            "bt_timing_ret": _pct(tr),
            "bt_timing_annual": _pct((1 + tr) ** (252 / days) - 1),
            "bt_timing_mdd": _pct(
                (1 - timing_nav["strategy_nav"] / timing_nav["strategy_nav"].cummax()).max()
            ),
            "bt_timing_nav_tail": ", ".join(
                str(x) for x in timing_nav.tail(5)["strategy_nav"].round(4).tolist()
            ),
        }
    )

    timing_bullish: bool | None = None
    if pro is not None:
        end = datetime.now().strftime("%Y%m%d")
        timing_ctx = _load_timing(pro, end)
        ctx.update(timing_ctx)
        timing_bullish = timing_ctx.get("bullish")

    ctx["strategy_c_section"] = format_strategy_c_recap_section(
        all_scores, timing_bullish=timing_bullish
    )
    c1, c2, c3 = format_strategy_c_checks(all_scores, timing_bullish=timing_bullish)
    ctx["check_1"] = c1
    ctx["check_2"] = c2
    ctx["check_3"] = c3

    div_md, div_csv = format_divergence_recap_section(as_of)
    ctx["divergence_section"] = div_md
    if div_csv:
        print(f"日内分化 CSV 已写入: {div_csv}")

    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    for key, val in ctx.items():
        template = template.replace("{{" + key + "}}", str(val))

    recap_name = f"daily_recap_{file_date}.md"
    out_path = OUTPUT_RECAP_DIR / recap_name
    ctx["recap_filename"] = recap_name
    for key, val in ctx.items():
        template = template.replace("{{" + key + "}}", str(val))

    out_path.write_text(template, encoding="utf-8")
    print(f"\n复盘报告已写入: {out_path}")


if __name__ == "__main__":
    main()
