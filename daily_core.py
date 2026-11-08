# -*- coding: utf-8 -*-
"""
每日核心链路。PRIMARY = score_v4。不要再平行发明第四条日链。

A 打分  ``run_pipeline``
    行情 → 因子 → signal_demo → paper_ab append+fill → 周五→周一缝 → ML 透镜 → factor_feedback
B 复盘  ``build_and_write_recap``
    新鲜度 → 分析师账本 refresh（emit 回填 + settle + 打分板置顶）→ 感知简报 → 晚透镜 → recap
C 决策壳（本文件之外）
    快链 ``run_daily_decision.sh`` = A+B + 持仓计划 / Guardian / 闸门 / 自检
      跳过慢审计（T-1 采集、板后雷达、Hermes、外部透镜）
      **不跳过**延续透镜、卖出反事实（本地读文件，跳过会静默过期）
    人手 ``python daily_core.py`` 也必须跑 refresh_prices --sync-guardian + daily_sanity_check
      （2026-09-10：自检曾只挂在 sh，C8 停更 6 天）
    全链 ``run_v2_signal_daily.command`` = A + CTA + B + 慢透镜 + Hermes
    一句话 ``run_daily_all.py`` = A+B + 计划 + 双账户 + Hermes 简报
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import tushare as ts

from scoring import MIN_TRADING_DAYS

# 代理绕过（必需）：Tushare Pro 走明文 HTTP（http://api.tushare.pro），
# 本机系统代理（Clash 类 127.0.0.1:7899）转发明文 HTTP 时会污染响应体
# （正文开头混入上游状态行/响应头）→ requests 报
#   "Expecting value: line 1 column 1 (char 0)"。
# 模块级导入即以设置 NO_PROXY/no_proxy，并经环境变量传给**所有后续子进程**
# （trend_fund_pipeline / fetch_pool_fundamentals / daily_recap / *_lens 等直接 import tushare 的脚本）。
from tushare_secrets import ensure_tushare_no_proxy, get_tushare_token

ensure_tushare_no_proxy()
from risk_event_score import (
    format_risk_event_recap_section,
    get_risk_event_scores_for_recap,
)
from scoring_config import (
    PRIMARY_ELIGIBLE_COL,
    PRIMARY_RANK_COL,
    PRIMARY_SCORE_COL,
    RISK_EVENT_ENABLED,
    RISK_EVENT_EXCLUDE_THRESHOLD,
)
from sync_cta_strategies import format_cta_recap_section
from feedback.reco_memory import format_recap_section as format_memory_section
from holdings_trade_levels import format_holdings_recap_markdown
from feedback.v3_action_paper_log import format_v3_action_recap_section
from feedback.v3_dual_ranking_daily import format_dual_ranking_recap_section
from intraday_divergence import format_divergence_recap_section
from scanner_breakout_setup import main as scanner_breakout_main
from scanner_pullback_setup import main as scanner_pullback_main
from feedback.breakout_scanner_forward_stats import (
    format_recap_section as format_breakout_forward_section,
    run_weekly_if_due as run_breakout_forward_weekly,
)
from storage_watchlist import format_recap_storage_sections
from strategy_c_guidance import (
    format_strategy_c_checks,
    format_strategy_c_recap_section,
)
from market_crisis_alert import (
    apply_crisis_to_timing,
    detect_market_crisis,
    format_crisis_recap_section,
    save_crisis_outputs,
    suggest_holding_crisis_action,
)
from holdings_guardian import format_recap_section as format_guardian_recap_section
from holdings_daily_focus import build_focus_recap
from universe import attach_stock_names, format_code_name_list
from fundamental_floor import (
    ensure_fundamentals_fresh,
    ensure_valuation_fresh,
    load_fundamentals,
    format_fundamental_floor_section,
    format_valuation_section,
)
import logging

ROOT = Path(__file__).resolve().parent
TEMPLATE_PATH = ROOT / "templates" / "daily_recap_practical.md"
OUTPUT_RECAP_DIR = ROOT / "output" / "recap"
TOP_N = 10
MARKET_INDEX_CODE = "000300.SH"
TIMING_MA_WINDOW = 250
INDEX_CACHE_CANDIDATES = (
    ROOT / "data" / "index_000300_daily_full.csv",
    ROOT / "data" / "index_000300_daily.csv",
)

TABLE_COL_LABELS = {
    "ts_code": "代码",
    "name": "名称",
    "theme_tags": "主题",
    "close": "收盘",
    "score_v4": "v4主分",
    "rank_today_v4": "v4排名",
    "score_v3": "v3.7 legacy",
    "score_v3_launch": "v3.7启动分",
    "score_v3_reversal": "v3.7反转分",
    "score_v3_1d": "v3.7次日分",
    "rank_today_v3": "v3.7排名",
    "score_v2": "score_v2",
    "rank_today_v2": "v2排名",
    "rank_change": "排名变化",
    "score_pullback_20": "回踩分",
    "vol_factor": "波动因子",
    "factors_valid_count_new": "有效因子数",
    "score_eligible_new": "可评分",
    "score_trend_60": "趋势60",
    "score_ram_60": "RAM60",
}


def _run_script(rel_path: str, *extra_args: str) -> None:
    script = ROOT / rel_path
    cmd = [sys.executable, str(script), *extra_args]
    print(f"\n>>> 运行 {' '.join(cmd[1:])}")
    subprocess.run(cmd, cwd=ROOT, check=True)


def _refresh_ledger_prices() -> None:
    """刷 holdings/quotes 收盘价并重建 guardian_targets。缺价时退出码 1，不中断主链。"""
    script = ROOT / "refresh_prices.py"
    print(f"\n>>> 运行 {script.name} --sync-guardian")
    r = subprocess.run([sys.executable, str(script), "--sync-guardian"], cwd=ROOT)
    if r.returncode not in (0, 1):
        print(f"⚠️ refresh_prices 异常退出 {r.returncode}")


def _ensure_holdings_synced() -> None:
    """双账本守卫（2026-09-29）：holdings.json ← 权威源 dual。

    改仓只回写 dual 时 holdings 会静默漂移 → C10 FAIL → 主链被 set -e 截断
    （2026-09-29 当晚连续踩到 3 次）。打分与写复盘前都调用一次。
    关掉自动同步：HOLDINGS_AUTOSYNC=0
    """
    if os.environ.get("HOLDINGS_AUTOSYNC", "1") == "0":
        return
    try:
        from holdings_reconciler import apply_reconciliation

        rec = apply_reconciliation()
        if rec.status == "REPAIRED":
            print(
                f"✓ 三边持仓已自动收敛（变更边 {', '.join(rec.changed_sources)}；"
                f"写入 {', '.join(rec.writes)}）"
            )
    except Exception as exc:
        print(
            f"⚠️ 三边持仓对账失败（{type(exc).__name__}: {exc}）→ 继续，"
            f"C17 会报；可手动 python3 holdings_reconciler.py --check"
        )
    try:
        from sync_holdings_from_dual import ensure_holdings_in_sync

        ensure_holdings_in_sync(quiet=True)
    except Exception as exc:
        print(
            f"⚠️ 双账本守卫失败（{type(exc).__name__}: {exc}）→ 继续，"
            f"daily_sanity_check C10 会报；可手动 "
            f"python3 sync_holdings_from_dual.py --apply"
        )


def _run_daily_sanity() -> None:
    """C1–C17 挂在 daily_core 尾部：人手入口不是 run_daily_decision.sh。失败非 0 退出。"""
    script = ROOT / "daily_sanity_check.py"
    print(f"\n>>> 运行 {script.name}")
    r = subprocess.run([sys.executable, str(script)], cwd=ROOT)
    if r.returncode != 0:
        raise SystemExit(r.returncode)


def _timing_from_close_series(df: pd.DataFrame, *, source: str) -> dict:
    """df 需含 trade_date / close，已按日排序且截到 end。"""
    if df is None or df.empty or "close" not in df.columns:
        return {
            "hs300_close": "—",
            "hs300_ma250": "—",
            "timing_verdict": "—",
            "position_advice": "—（择时数据未获取）",
            "timing_note": "> 沪深300 指数不可用（Tushare 与本地缓存均失败）。",
        }
    work = df.sort_values("trade_date").copy()
    work[f"ma{TIMING_MA_WINDOW}"] = work["close"].rolling(TIMING_MA_WINDOW).mean()
    row = work.iloc[-1]
    close_p = float(row["close"])
    ma_p = row[f"ma{TIMING_MA_WINDOW}"]
    if pd.isna(ma_p):
        return {
            "hs300_close": f"{close_p:.2f}",
            "hs300_ma250": "—",
            "timing_verdict": "—",
            "position_advice": "—（年线样本不足）",
            "timing_note": f"> 指数来源 {source}，但不足 {TIMING_MA_WINDOW} 日，无法算年线。",
        }
    ma_p = float(ma_p)
    bullish = close_p > ma_p
    bias = (close_p / ma_p - 1.0) * 100.0
    asof = pd.Timestamp(row["trade_date"]).strftime("%Y-%m-%d")
    note = (
        f"> 沪深300 **{close_p:.0f}** vs 年线 **{ma_p:.0f}**（{bias:+.1f}%）· {asof} · {source}"
        if bullish
        else (
            f"> 大盘在年线下方（{close_p:.0f} < {ma_p:.0f}，{bias:+.1f}%），"
            f"系统信号为**空仓**，个股 Top10 仅供参考。· {asof} · {source}"
        )
    )
    return {
        "hs300_close": f"{close_p:.2f}",
        "hs300_ma250": f"{ma_p:.2f}",
        "timing_verdict": "看多" if bullish else "看空",
        "position_advice": "满仓做多（Top10 等权）" if bullish else "空仓观望",
        "timing_note": note,
    }


def _load_index_local(end_date: str) -> pd.DataFrame | None:
    end_ts = pd.Timestamp(end_date)
    for path in INDEX_CACHE_CANDIDATES:
        if not path.exists():
            continue
        raw = pd.read_csv(path)
        if raw.empty or "close" not in raw.columns or "trade_date" not in raw.columns:
            continue
        raw["trade_date"] = pd.to_datetime(raw["trade_date"].astype(str), errors="coerce")
        raw = raw.dropna(subset=["trade_date", "close"]).sort_values("trade_date")
        raw = raw[raw["trade_date"] <= end_ts]
        if len(raw) >= TIMING_MA_WINDOW:
            return raw[["trade_date", "close"]]
    return None


def _cache_index_daily(df: pd.DataFrame) -> None:
    """把 Tushare 拉到的指数合并进本地 full 缓存，供断网回退。"""
    path = INDEX_CACHE_CANDIDATES[0]
    try:
        out = df.copy()
        out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.strftime("%Y%m%d")
        if path.exists():
            old = pd.read_csv(path)
            old["trade_date"] = old["trade_date"].astype(str).str.replace("-", "", regex=False)
            merged = (
                pd.concat([old, out], ignore_index=True)
                .drop_duplicates(subset=["trade_date"], keep="last")
                .sort_values("trade_date")
            )
        else:
            merged = out.sort_values("trade_date")
        path.parent.mkdir(parents=True, exist_ok=True)
        merged.to_csv(path, index=False)
    except Exception as exc:
        print(f"⚠️ 指数缓存写入失败: {exc}")


def _load_timing(pro, end_date: str) -> dict:
    """优先 Tushare，失败或样本不足时合并本地 index 缓存。"""
    start = (pd.Timestamp(end_date) - pd.Timedelta(days=450)).strftime("%Y%m%d")
    end_ts = pd.Timestamp(str(end_date)[:8])
    frames: list[pd.DataFrame] = []
    source = "本地缓存"

    local = _load_index_local(end_date)
    if local is not None and not local.empty:
        frames.append(local)

    if pro is not None:
        try:
            remote = pro.index_daily(
                ts_code=MARKET_INDEX_CODE, start_date=start, end_date=end_date
            )
            if remote is not None and not remote.empty and "trade_date" in remote.columns:
                remote = remote.copy()
                remote["trade_date"] = pd.to_datetime(remote["trade_date"], format="%Y%m%d")
                remote = remote.sort_values("trade_date")[["trade_date", "close"]]
                frames.append(remote)
                source = "Tushare"
                _cache_index_daily(remote)
        except Exception as exc:
            print(f"⚠️ Tushare 指数拉取失败，改用本地: {exc}")

    if not frames:
        return _timing_from_close_series(None, source="无")

    df = (
        pd.concat(frames, ignore_index=True)
        .dropna(subset=["trade_date", "close"])
        .drop_duplicates(subset=["trade_date"], keep="last")
        .sort_values("trade_date")
    )
    df = df[df["trade_date"] <= end_ts]
    if source == "Tushare" and local is not None and len(local) > 0:
        # 远程只拉近端时，年线仍依赖本地历史
        if len(frames) > 1:
            source = "Tushare+本地"
    return _timing_from_close_series(df, source=source)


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
    for c in [
        "score_trend_60",
        "score_pullback_20",
        "vol_factor",
        "score_ram_60",
        PRIMARY_SCORE_COL,
    ]:
        if c in view.columns:
            view[c] = view[c].map(lambda x: f"{x:.3f}" if pd.notna(x) else "—")
    if PRIMARY_RANK_COL in view.columns:
        view[PRIMARY_RANK_COL] = view[PRIMARY_RANK_COL].map(
            lambda x: "—" if pd.isna(x) else str(int(x)) if float(x) == int(x) else str(x)
        )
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


def _latest_input_trade_date() -> str | None:
    """行情文件最新交易日（YYYY-MM-DD）。

    2026-09-03 修正（第 6 波静默失效治理）：原实现 3 条返回 None 的路径全静默
    （文件不存在 / 空 / 读取异常），而调用方 `_ensure_signal_fresh` 写的是
    `if mkt_date and sig_date < mkt_date:` —— None 会**静默跳过** signal 新鲜度
    检查，signal_demo 一直不重跑，截面陈旧但流水线照常报成功。
    现在文件缺失/空/读不了都要喊出来。
    """
    input_csv = ROOT / "data" / "input_data.csv"
    if not input_csv.exists():
        print(f"[daily_core] ⚠️ 行情文件不存在：{input_csv} → "
              f"无法判断 signal 是否落后于行情，本轮**跳过** signal 新鲜度检查")
        return None
    try:
        s = pd.read_csv(input_csv, usecols=["trade_date"])["trade_date"]
        if s.empty:
            print(f"[daily_core] ⚠️ 行情文件无 trade_date 数据：{input_csv} → "
                  f"本轮**跳过** signal 新鲜度检查")
            return None
        return str(pd.to_datetime(s.max()).date())
    except Exception as exc:
        print(f"[daily_core] ⚠️ 行情文件读取失败（{type(exc).__name__}: {exc}）→ "
              f"{input_csv}；本轮**跳过** signal 新鲜度检查，"
              f"signal 截面可能陈旧，请确认 output/signal_demo_all.csv 的日期")
        return None


def _ensure_signal_fresh() -> None:
    """signal 截面落后于行情时自动重跑 signal_demo（避免复盘数据日滞后）。"""
    signal_path = ROOT / "output" / "signal_demo_all.csv"
    if not signal_path.exists():
        _run_script("signal_demo.py")
        return
    sig = pd.read_csv(signal_path, usecols=["trade_date"])
    if sig.empty:
        _run_script("signal_demo.py")
        return
    sig_date = str(pd.to_datetime(sig["trade_date"].iloc[0]).date())
    mkt_date = _latest_input_trade_date()
    if mkt_date and sig_date < mkt_date:
        print(f"⚠️ signal 数据日 {sig_date} 落后于行情 {mkt_date}，重跑 signal_demo …")
        _run_script("signal_demo.py")
        _run_script("trend_fund_pipeline.py")


def run_pipeline(*, skip_download: bool = False, with_enrichment: bool = False) -> None:
    print("[链·A 打分] 行情 → 因子 → score_v4 → paper_ab fill")
    # 双账本守卫：打分前先对齐两份派生副本（HOLDINGS_AUTOSYNC=0 可关）
    _ensure_holdings_synced()
    if not skip_download:
        _run_script("script_0_download_daily.py")
    skip_enr = os.environ.get("SKIP_ENRICHMENT", "0") == "1"
    if not skip_enr:
        try:
            if with_enrichment:
                _run_script("script_0b_fetch_enrichment.py", "--full")
            else:
                _run_script("script_0b_fetch_enrichment.py")
        except Exception as exc:
            print(f"⚠️ 扩面拉取失败（继续用已有 enrichment）: {exc}")
    if os.environ.get("SKIP_MARKET_INFRA", "0") != "1":
        try:
            _run_script("script_fetch_market_infra.py", "--since-last")
        except Exception as exc:
            print(f"⚠️ 市场基础设施增量失败: {exc}")
    _run_script("script_0a_calculate_factors.py")
    try:
        from data_freshness import enrichment_stale, infra_stale, print_freshness_report

        report = print_freshness_report()
        if not skip_enr and enrichment_stale(report):
            print("⚠️ 扩面仍落后，再拉一次增量后重算因子")
            _run_script("script_0b_fetch_enrichment.py")
            _run_script("script_0a_calculate_factors.py")
            report = print_freshness_report()
        if os.environ.get("SKIP_MARKET_INFRA", "0") != "1" and infra_stale(report):
            print("⚠️ 指数/北向仍落后，再拉一次增量")
            _run_script("script_fetch_market_infra.py", "--since-last", "--skip-amount", "--skip-limit")
            print_freshness_report()
    except Exception as exc:
        print(f"⚠️ 新鲜度检查跳过: {exc}")

    # 技术指标更新（MACD_Trend/AO/Aroon）
    if os.environ.get("SKIP_TECH_INDICATORS", "0") != "1":
        _run_script("add_technical_indicators.py")

    # 事件叠加分更新
    if os.environ.get("SKIP_EVENT_OVERLAY", "0") != "1":
        _run_script("event_overlay.py")

    # ml_rank 每周一重训（旁路）。SHAP v2 冻结，仅 ML_SHAP_RETRAIN=1 才覆盖。
    if os.environ.get("ML_RETRAIN", "0") == "1" or datetime.now().weekday() == 0:
        try:
            _run_script("feedback/train_ml_rank_model.py")
        except Exception as exc:
            print(f"⚠️ ml_rank 重训失败: {exc}")
    if os.environ.get("ML_SHAP_RETRAIN", "0") == "1":
        try:
            from ml_model_retrain import retrain_model
            retrain_model()
        except Exception as exc:
            print(f"⚠️ SHAP 模型重训失败: {exc}")

    _run_script("feedback/factor_feedback_engine.py", "--refresh-only")
    if os.environ.get("SKIP_RECO_MEMORY", "0") != "1":
        _run_script("feedback/reco_memory.py")
    else:
        print("⏭️  SKIP_RECO_MEMORY=1，跳过 reco_memory（score_v2_weights.json 不更新）")
    try:
        from fund_v3_daily import ensure_fundamental_history

        ensure_fundamental_history()
    except Exception as exc:
        print(f"⚠️ 财务面板刷新失败: {exc}")
    _run_script("signal_demo.py")
    if os.environ.get("V4_SCORE_LEDGER", "1") != "0":
        try:
            _run_script("v4_pool_score_ledger.py")
        except Exception as exc:
            print(f"⚠️ v4 score ledger 追加失败（不影响主链）: {exc}")
    _run_script("trend_fund_pipeline.py")
    if os.environ.get("SKIP_SECTOR_MOMENTUM", "0") != "1":
        try:
            _run_script("refresh_sector_momentum.py")
        except Exception as exc:
            print(f"⚠️ refresh_sector_momentum 失败（不影响主链）: {exc}")

    # L1 大盘择时（在ML跑分之前执行，仓位乘数会传递给ML报告）
    l1_snapshot = None
    try:
        from scoring_config import L1_MARKET_TIMING_ENABLED
        if L1_MARKET_TIMING_ENABLED:
            from l1_market_timing import assess_market_timing, save_snapshot, update_margin_data
            # 增量更新两融数据（替代北向资金）
            try:
                update_margin_data()
            except Exception as exc:
                print(f"⚠️ 两融数据更新失败: {exc}")
            l1_snapshot = assess_market_timing()
            save_snapshot(l1_snapshot)
            print(f"[L1] 大盘择时: {l1_snapshot.state} ({l1_snapshot.composite_score:.1f}) → 仓位乘数 {l1_snapshot.position_factor:.0%}")
    except Exception as exc:
        print(f"⚠️ L1大盘择时失败: {exc}")

    # L2 板块轮动（在ML跑分之前执行，板块因子会传递给ML报告）
    l2_snapshot = None
    try:
        from l2_sector_rotation import assess_sector_rotation, save_snapshot as l2_save
        l2_snapshot = assess_sector_rotation()
        l2_save(l2_snapshot)
        hot = ", ".join(l2_snapshot.hot_sectors) if l2_snapshot.hot_sectors else "无"
        cold = ", ".join(l2_snapshot.cold_sectors) if l2_snapshot.cold_sectors else "无"
        print(f"[L2] 板块轮动: HOT={hot} | COLD={cold}")
    except Exception as exc:
        print(f"⚠️ L2板块轮动失败: {exc}")

    # 审计透镜（2026-10-15 纳入日链 · Kaka 批）：a_stock_ml 供 phase_label 的阶段标签、
    #   kronos 供 K 线预测透镜。必须晚于 signal_demo（读 output/signal_demo_top10.csv）、
    #   早于 ml_daily_score（其 phase 列经 phase_label 读 output/a_stock_ml_lens.json）；
    #   且 a_stock_ml 必须先于 kronos（kronos 也经 phase_label 读同一文件）。
    #   此前靠手工 refresh_audit_lenses.sh 周更，2026-10-10 后停更、阶段标签滞后。
    #   audit-only：失败只告警，绝不阻断主链；紧急停用 SKIP_AUDIT_LENSES=1。
    if os.environ.get("SKIP_AUDIT_LENSES", "0") != "1":
        for _lens in ("feedback/a_stock_ml_lens.py", "feedback/kronos_forecast_lens.py"):
            try:
                _run_script(_lens)
            except Exception as exc:
                print(f"⚠️ 审计透镜 {_lens} 失败（不影响主链）: {exc}")

    # ML模型每日跑分（附着 ml_pred/ml_rank/final_score 到 signal_demo）
    try:
        from ml_daily_score import run_ml_daily_score
        run_ml_daily_score(l1_snapshot=l1_snapshot, l2_snapshot=l2_snapshot)
    except Exception as exc:
        print(f"⚠️ ML每日跑分失败: {exc}")
    if os.environ.get("RUN_RESEARCH", "0") == "1":
        _run_script("signal_midterm_fund_v3.py")
        _run_script("research/signal_demo_experiment.py")
        _run_script("research/signal_demo_experiment_v2.py")
        _run_script("research/signal_demo_experiment_v3.py")
        _run_script("research/signal_demo_experiment_breakout.py")
        _run_script("research/signal_demo_dual_top5.py")
        _run_script("research/signal_demo_cpo_dual_lane.py")
        _run_script("research/signal_demo_cpo_product.py")
        _run_script("run_real_world_signal.py")
    # v4 动态评分为生产主分（PRODUCTION_PRIMARY）；季度到期时重估生产权重，失败保留旧权重。
    # 默认开启，可用 V4_REFIT_AUTO=0 关闭。非到期日只读一个 valid_until，几乎零开销。
    if os.environ.get("V4_REFIT_AUTO", "1") != "0":
        try:
            _run_script("v4_quarterly_refit.py")
        except Exception as exc:
            print(f"⚠️ v4 quarterly refit 失败（旧 paper 权重保留）: {exc}")
    # Paper AB 研究轨：每日追加最新交易日，再用收盘价回填已到期的 1d/3d/5d/10d。
    # 全量重打分（--refresh-full）仍不放日链。
    if os.environ.get("SKIP_PAPER_AB", "0") != "1":
        try:
            _run_script("feedback/paper_ab_engine.py", "--append-day")
        except Exception as exc:
            print(f"⚠️ paper_ab_engine --append-day 失败（不影响主链）: {exc}")
        try:
            _run_script("feedback/paper_ab_fill_labels.py")
        except Exception as exc:
            print(f"⚠️ paper_ab_fill_labels 失败（不影响主链）: {exc}")
        # 回填 ML 臂：always 满员 + gated 对照；不覆盖生产 Top。
        try:
            _run_script("feedback/backfill_ml_rank_arms.py", "--last-n", "1", "--force")
        except Exception as exc:
            print(f"⚠️ backfill_ml_rank_arms 失败（不影响主链）: {exc}")
        try:
            _run_script("paper_friday_monday_gap.py")
        except Exception as exc:
            print(f"⚠️ paper_friday_monday_gap 失败（不影响主链）: {exc}")
    if os.environ.get("SKIP_ML_RANK_LENS", "0") != "1":
        try:
            _run_script("feedback/ml_rank_lens.py")
        except Exception as exc:
            print(f"⚠️ ml_rank_lens 失败（不影响主链）: {exc}")
    if os.environ.get("SKIP_TRIAD_BOARD", "0") != "1":
        try:
            _run_script("triad_dispatch.py", "--board-only")
        except Exception as exc:
            print(f"⚠️ triad_dispatch 失败（不影响主链）: {exc}")
    _run_script("feedback/factor_feedback_engine.py", "--append-only")
    # limitup_continuation_lens 必须在板后雷达写出当日 journal 之后跑，见 _refresh_late_lenses。


def _archive_daily_outputs() -> None:
    """管线运行后，将关键输出文件按日期归档到 output/_archive/dated/。
    保留固定名文件不变（兼容下游读取），同时保留日期版本用于历史回溯。
    可通过 SKIP_ARCHIVE=1 跳过。
    """
    if os.environ.get("SKIP_ARCHIVE", "0") == "1":
        print("⏭️  SKIP_ARCHIVE=1，跳过输出日期归档")
        return

    import shutil

    # 从 signal_demo_all.csv 获取行情基准日
    all_scores_path = ROOT / "output" / "signal_demo_all.csv"
    if not all_scores_path.exists():
        print("⚠️ 归档跳过：signal_demo_all.csv 不存在")
        return

    try:
        df = pd.read_csv(all_scores_path, usecols=["trade_date"])
        trade_date = str(pd.to_datetime(df["trade_date"].iloc[0]).date()).replace("-", "")
    except Exception as exc:
        print(f"⚠️ 归档跳过：无法读取 trade_date ({exc})")
        return

    archive_dir = ROOT / "output" / "_archive" / "dated"
    archive_dir.mkdir(parents=True, exist_ok=True)

    # 需归档的关键输出文件
    archive_files = [
        ("output/signal_demo_top10.csv", f"signal_demo_top10_{trade_date}.csv"),
        ("output/signal_demo_all.csv", f"signal_demo_all_{trade_date}.csv"),
        ("output/score_v2_weights.json", f"score_v2_weights_{trade_date}.json"),
        ("output/reco_memory.json", f"reco_memory_{trade_date}.json"),
    ]

    copied = 0
    for rel_src, arch_name in archive_files:
        src = ROOT / rel_src
        if src.exists():
            dst = archive_dir / arch_name
            shutil.copy2(src, dst)
            copied += 1

    # 权重快照额外落一份到 data/weights_daily/（永不清删）。
    # 2026-09-05：_archive/dated 受 ARCHIVE_KEEP_DAYS=30 清理，而「回测按历史
    # 日期加载对应当日权重」需要长期存档 —— 被清理会让历史权重再次丢失。
    wsrc = ROOT / "output" / "score_v2_weights.json"
    if wsrc.exists():
        wdir = ROOT / "data" / "weights_daily"
        wdir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(wsrc, wdir / f"score_v2_weights_{trade_date}.json")

    # 清理超过保留天期的旧归档
    keep_days = int(os.environ.get("ARCHIVE_KEEP_DAYS", "30"))
    cutoff = datetime.now().timestamp() - keep_days * 86400
    cleaned = 0
    for f in archive_dir.glob("*"):
        # 权重快照是回测可复现性的关键（score_v2 前视修复依赖它），永不清删
        if f.name.startswith("score_v2_weights_"):
            continue
        if f.stat().st_mtime < cutoff:
            f.unlink()
            cleaned += 1

    print(f"📦 输出归档：{copied} 个文件 → {archive_dir}（日期 {trade_date}）"
          + (f"，清理 {cleaned} 个过期文件（>{keep_days}天）" if cleaned else ""))


def _journal_predict_yyyymmdd() -> str:
    journal = ROOT / "limitup_continuation" / "output" / "journal"
    files = sorted(journal.glob("predictions_*.csv"))
    if not files:
        return ""
    return files[-1].stem.replace("predictions_", "")


def _t1_events_yyyymmdd() -> str:
    p = ROOT / "output" / "guardian" / "limitup_t1_events.csv"
    if not p.exists():
        return ""
    try:
        s = pd.read_csv(p, usecols=["trade_date"])["trade_date"].astype(str)
        return max(x.replace("-", "")[:8] for x in s if x[:4].isdigit())
    except Exception as exc:
        logging.warning("[SILENT-FAIL] 读取 T+1 事件日期失败: %s", exc)
        return ""


def _refresh_late_lenses(as_of: str) -> None:
    """晚透镜只在这里跑：T-1（落后才拉）→ 板后（落后才跑）→ 延续 → 卖出反事实。"""
    asof_digits = "".join(ch for ch in (as_of or "") if ch.isdigit())[:8]
    t1_day = _t1_events_yyyymmdd()
    journal_day = _journal_predict_yyyymmdd()
    print(
        f"[链·B 晚透镜] asof={asof_digits or '—'} "
        f"t1={t1_day or '无'} journal={journal_day or '无'}"
    )
    if os.environ.get("SKIP_LIMITUP_T1_LENS", "0") != "1":
        if asof_digits and t1_day < asof_digits:
            try:
                _run_script("feedback/limitup_t1_lens.py", "--refresh-events")
            except Exception as exc:
                print(f"⚠️ limitup_t1_lens 失败（不影响主链）: {exc}")
    if os.environ.get("SKIP_BANHOU_RADAR", "0") != "1":
        journal_day = _journal_predict_yyyymmdd()
        if asof_digits and journal_day < asof_digits:
            try:
                from limitup_continuation.banhou_radar_daily import run as banhou_run

                print(f"📡 板后雷达 journal={journal_day or '无'} < {asof_digits}，补跑")
                banhou_run()
            except Exception as exc:
                print(f"⚠️ banhou_radar 失败（不影响主链）: {exc}")
    if os.environ.get("SKIP_LIMITUP_CONTINUATION_LENS", "0") != "1":
        try:
            _run_script("feedback/limitup_continuation_lens.py")
        except Exception as exc:
            print(f"⚠️ limitup_continuation_lens 失败（不影响主链）: {exc}")
    if os.environ.get("SKIP_SELL_CF_LENS", "0") != "1":
        try:
            _run_script("sell_counterfactual_lens.py")
        except Exception as exc:
            print(f"⚠️ sell_counterfactual_lens 失败（不影响主链）: {exc}")
    if os.environ.get("SKIP_SOLD_PULLBACK", "0") != "1":
        try:
            _run_script("sold_pullback_calendar.py")
        except Exception as exc:
            print(f"⚠️ sold_pullback_calendar 失败（不影响主链）: {exc}")


def build_and_write_recap() -> Path:
    _ensure_signal_fresh()
    try:
        from data_freshness import print_freshness_report

        print_freshness_report()
    except Exception as exc:
        print(f"⚠️ 新鲜度检查跳过: {exc}")
    all_scores = pd.read_csv(ROOT / "output" / "signal_demo_all.csv")
    top = pd.read_csv(ROOT / "output" / "signal_demo_top10.csv")
    ineligible_path = ROOT / "output" / "signal_demo_ineligible.csv"
    ineligible = pd.read_csv(ineligible_path) if ineligible_path.exists() else pd.DataFrame()

    eligible_count = (
        int(all_scores[PRIMARY_ELIGIBLE_COL].sum())
        if PRIMARY_ELIGIBLE_COL in all_scores.columns
        else len(top)
    )
    universe_count = len(all_scores)
    as_of = str(all_scores["trade_date"].iloc[0])
    _refresh_late_lenses(as_of)
    # 报告文件名跟行情基准日，避免周末/盘后用「今天」找不到行情
    _asof_digits = "".join(ch for ch in as_of if ch.isdigit())[:8]
    file_date = _asof_digits if len(_asof_digits) == 8 else datetime.now().strftime("%Y%m%d")
    OUTPUT_RECAP_DIR.mkdir(parents=True, exist_ok=True)
    scores_csv_name = f"scores_all_{file_date}.csv"
    scores_csv_path = OUTPUT_RECAP_DIR / scores_csv_name
    _sorted_all_scores(all_scores).to_csv(scores_csv_path, index=False, encoding="utf-8-sig")
    print(f"全量打分 CSV 已写入: {scores_csv_path}")

    pool_sync_path = ROOT / "output" / "pool_sync.json"
    if pool_sync_path.exists():
        pool_info = json.loads(pool_sync_path.read_text(encoding="utf-8"))
        from universe_sync import format_pool_sync_summary

        pool_sync_summary = format_pool_sync_summary(pool_info)
    else:
        pool_sync_summary = "（未找到 pool_sync.json，请先运行 script_0_download_daily.py）"

    token = get_tushare_token()
    pro = ts.pro_api(token) if token else None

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
        "hold_list": format_code_name_list(top["ts_code"].tolist()),
        "pool_sync_summary": pool_sync_summary,
        "ineligible_count": str(len(ineligible)),
        "min_trading_days": str(MIN_TRADING_DAYS),
        "check_1": "开盘前确认沪深300仍位于年线之上（若跌破则改为空仓）",
        "check_2": f"按 Top{TOP_N} 等权调仓；单票目标权重约 {100/TOP_N:.1f}%",
        "check_3": "复核不可评分清单，避免误买入历史不足标的",
        "strategy_c_section": "> 运行 signal_demo 后生成 C 策略段。\n",
        "divergence_section": "",
        "risk_event_section": "",
        "storage_watchlist_section": "",
        "long_hold_core10_section": "",
        "risk_notes": (
            "无"
            if eligible_count >= TOP_N
            else f"可评分池仅 {eligible_count} 只，Top{TOP_N} 可能不足"
        ),
        "cta_section": format_cta_recap_section(),
        "memory_section": format_memory_section(),
        "holdings_section": format_holdings_recap_markdown(),
        "v3_action_section": "",
        "dual_ranking_section": "",
        "breakout_forward_section": "",
        "hs300_close": "—",
        "hs300_ma250": "—",
        "timing_verdict": "—",
        "position_advice": "—",
        "timing_note": "",
        "crisis_section": "",
        "guardian_section": "",
        "focus_section": "",
        "analyst_ledger_section": "",
        "ashare_perception_section": "",
        "banhou_radar_section": "",
        "crisis_level": "OK",
        "fundamental_floor_section": "",
        "valuation_section": "",
        "mainline_section": "",
        "overheat_quality_section": "",
        "experience_lens_section": "",
        "ch3_lens_section": "",
        "fibonacci_lens_section": "",
        "tv_hot_lens_section": "",
        "flag_needle_lens_section": "",
        "r7_gate_section": "",
        "early_thrust_section": "",
        "thrust_setup_section": "",
        "prewave_setup_section": "",
        "predeal_bury_section": "",
        "sold_pullback_section": "",
        "regime_scoreboard_section": "",
    }

    timing_bullish: bool | None = None
    try:
        end = (as_of or datetime.now().strftime("%Y%m%d")).replace("-", "")[:8]
        timing_ctx = _load_timing(pro, end)
        ctx.update(timing_ctx)
        verdict = timing_ctx.get("timing_verdict")
        if verdict == "看多":
            timing_bullish = True
        elif verdict == "看空":
            timing_bullish = False
        else:
            timing_bullish = None
    except Exception as exc:
        ctx["timing_note"] = f"> 择时加载失败: {exc}"

    # L1 大盘择时覆盖：用5指标合成评分替换简单MA250择时
    l1_snap = None
    try:
        from scoring_config import L1_MARKET_TIMING_ENABLED
        if L1_MARKET_TIMING_ENABLED:
            from l1_market_timing import assess_market_timing as _l1_assess
            l1_snap = _l1_assess(as_of=as_of)
            l1_state = l1_snap.state
            l1_score = l1_snap.composite_score
            l1_pos = l1_snap.position_factor
            l1_color = {"BULL": "🟢", "NEUTRAL": "🟡", "BEAR": "🟠", "CRASH": "🔴"}.get(l1_state, "⚪")
            l1_note = (
                f"> **L1大盘择时** {l1_color} **{l1_state}**（评分 {l1_score:.1f}/100）"
                f" → 建议仓位 **{l1_pos:.0%}**\n"
                f"> 趋势={l1_snap.trend_score:.0f} 量能={l1_snap.volume_score:.0f} "
                f"宽度={l1_snap.breadth_score:.0f} 杠杆={l1_snap.leverage_score:.0f} 外资={l1_snap.foreign_score:.0f}\n"
                f"> {l1_snap.position_advice}"
            )
            if getattr(l1_snap, "pre_crash_watch", False):
                l1_note += (
                    f"\n> **PRE_CRASH_WATCH** {l1_snap.pre_crash_reason}"
                    f"（L1连降 {getattr(l1_snap, 'l1_drop', 0):.1f} 分；"
                    f"audit-only，不改主分 score_v4；禁止新开）"
                )
            # 覆盖简单MA250择时
            ctx["timing_note"] = l1_note
            ctx["timing_verdict"] = f"{l1_state}({l1_score:.0f})"
            ctx["position_advice"] = f"仓位乘数 {l1_pos:.0%} — {l1_snap.action_hint}"
            if l1_state in ("BULL", "NEUTRAL"):
                timing_bullish = True if l1_state == "BULL" else None
            else:
                timing_bullish = False
            # BEAR/CRASH时追加风险提示
            if l1_state in ("BEAR", "CRASH"):
                l1_warn = f"L1 {l1_state}（仓位≤{l1_pos:.0%}）"
                base = ctx.get("risk_notes") or "无"
                ctx["risk_notes"] = l1_warn if base == "无" else f"{base}；{l1_warn}"
    except Exception as exc:
        print(f"⚠️ L1大盘择时(Recap)失败: {exc}")

    # 广度危机：覆盖年线满仓（force_refresh=True 建立当日 DEFCON 缓存）
    from defcon_cache import get_defcon
    crisis = get_defcon(as_of=as_of, force_refresh=True)
    timing_overlay = apply_crisis_to_timing(
        {
            "timing_verdict": ctx.get("timing_verdict", "—"),
            "position_advice": ctx.get("position_advice", "—"),
            "timing_note": ctx.get("timing_note", ""),
        },
        crisis,
    )
    ctx["position_advice"] = timing_overlay.get("position_advice", ctx.get("position_advice"))
    # 仅危机激活时追加覆盖说明，避免把原 timing_note 拼两遍
    if crisis.active and timing_overlay.get("timing_note"):
        note = ctx.get("timing_note") or ""
        crisis_note = timing_overlay["timing_note"]
        ctx["timing_note"] = (note + "\n\n" + crisis_note).strip() if note else crisis_note
    ctx["crisis_level"] = crisis.level
    ctx["crisis_section"] = format_crisis_recap_section(crisis)
    try:
        # 只写 JSON，避免覆盖持仓计划里带处置表的 playbook
        from market_crisis_alert import CRISIS_JSON
        import json as _json
        CRISIS_JSON.parent.mkdir(parents=True, exist_ok=True)
        CRISIS_JSON.write_text(
            _json.dumps(crisis.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"⚠️ 危机预警写入失败: {exc}")
    if crisis.active:
        extra = f"{crisis.level}广度危机（仓位上限{crisis.exposure_cap:.0%}）"
        base = ctx.get("risk_notes") or "无"
        ctx["risk_notes"] = extra if base == "无" else f"{base}；{extra}"

    try:
        tech_key = str(as_of).replace("-", "")[:8]
        tech_file = ROOT / "output" / "technicals" / f"technicals_{tech_key}.csv"
        if not tech_file.exists():
            try:
                from technicals_recap import compute_technicals_for_all
                compute_technicals_for_all(as_of=as_of)
            except Exception as exc:
                print(f"⚠️ Guardian 前技术面未就绪: {exc}")
        _refresh_ledger_prices()
        ctx["guardian_section"] = format_guardian_recap_section(as_of)
        if "灯号：RED" in (ctx["guardian_section"] or ""):
            base = ctx.get("risk_notes") or "无"
            extra = "Guardian RED（持仓危机叠加）"
            ctx["risk_notes"] = extra if base == "无" else f"{base}；{extra}"
        elif "灯号：YELLOW" in (ctx["guardian_section"] or ""):
            base = ctx.get("risk_notes") or "无"
            extra = "Guardian YELLOW"
            ctx["risk_notes"] = extra if base == "无" else f"{base}；{extra}"
    except Exception as exc:
        ctx["guardian_section"] = f"## Holdings Guardian\n\n> 生成失败: {exc}\n"
        print(f"⚠️ Holdings Guardian 失败: {exc}")

    try:
        ctx["focus_section"] = build_focus_recap(
            all_scores,
            asof=as_of,
            timing_bullish=timing_bullish,
            crisis_active=crisis.active,
            crisis_level=crisis.level,
            crisis_exposure_cap=crisis.exposure_cap,
        )
    except Exception as exc:
        ctx["focus_section"] = f"> 持仓聚焦复盘失败: {exc}\n"

    # 板后雷达（外挂审计，不进主链）
    try:
        from limitup_continuation.banhou_radar_daily import format_recap_section as format_banhou

        ctx["banhou_radar_section"] = format_banhou(as_of)
        print("📡 板后雷达复盘段已集成")
    except Exception as exc:
        print(f"⚠️ 板后雷达跳过: {exc}")
        latest_br = ROOT / "limitup_continuation" / "output" / "banhou_radar_latest.md"
        if latest_br.exists():
            ctx["banhou_radar_section"] = latest_br.read_text(encoding="utf-8")
        else:
            ctx["banhou_radar_section"] = (
                "## 板后雷达（外挂审计）\n\n> 本日未生成；可手动 "
                "`python -m limitup_continuation.banhou_radar_daily`\n"
            )
        print(f"⚠️ holdings_daily_focus 失败: {exc}")

    try:
        ctx["v3_action_section"] = format_v3_action_recap_section()
    except Exception as exc:
        ctx["v3_action_section"] = f"## V3 持股指引\n\n> 生成失败: {exc}\n"

    try:
        ctx["dual_ranking_section"] = format_dual_ranking_recap_section()
    except Exception as exc:
        ctx["dual_ranking_section"] = f"## 主榜 vs 副榜差异（Dual Ranking）\n\n> 生成失败: {exc}\n"


    ctx["strategy_c_section"] = format_strategy_c_recap_section(
        all_scores,
        timing_bullish=timing_bullish,
        crisis_active=crisis.active,
        crisis_level=crisis.level,
        crisis_exposure_cap=crisis.exposure_cap,
    )
    c1, c2, c3 = format_strategy_c_checks(
        all_scores,
        timing_bullish=timing_bullish,
        crisis_active=crisis.active,
        crisis_level=crisis.level,
        crisis_exposure_cap=crisis.exposure_cap,
    )
    ctx["check_1"] = c1
    ctx["check_2"] = c2
    ctx["check_3"] = c3

    div_md, div_csv = format_divergence_recap_section(as_of)
    ctx["divergence_section"] = div_md
    if div_csv:
        print(f"日内分化 CSV 已写入: {div_csv}")

    # ── 基本面地板 + PE/PB估值层 ──
    try:
        ensure_fundamentals_fresh()
        fund_df = load_fundamentals()
        if not fund_df.empty:
            ctx["fundamental_floor_section"] = format_fundamental_floor_section(fund_df)
            # 估值层（自动对齐行情日；落后即重抓 —— 2026-09-29）
            val_df = ensure_valuation_fresh()
            if not val_df.empty:
                ctx["valuation_section"] = format_valuation_section(val_df, fund_df)
            print("[基本面地板] 复盘段已集成")
    except Exception as exc:
        print(f"[基本面地板] 集成失败: {exc}")
        ctx["fundamental_floor_section"] = (
            f"## 基本面地板\n\n> 数据暂未获取（{exc}）\n"
        )
        ctx["valuation_section"] = "## PE/PB估值层\n\n> 估值数据暂不可用。\n"

    # ── 主线引擎（4个改进方案: 主线共振/突破计划/组合分层/回调介入池）──
    try:
        from mainline_engine import mainline, breakout, tier, pullback
        ctx["mainline_section"] = "\n".join([
            "## 主线引擎（2026-08-13新增）\n",
            "### ① 主线共振识别",
            "```",
            mainline(),
            "```",
            "### ② 突破建仓计划",
            "```",
            breakout(),
            "```",
            "### ③ 组合分层",
            "```",
            tier(),
            "```",
            "### ④ 回调介入池",
            "```",
            pullback(),
            "```",
        ])
        print("[主线引擎] 复盘段已集成")
    except Exception as exc:
        print(f"[主线引擎] 集成失败: {exc}")
        ctx["mainline_section"] = "## 主线引擎\n\n> 生成失败（可手动运行 mainline_engine.py all）\n"

    # ── 超涨质量评分（OQS: 替换纯涨幅阈值, 五维结构判断主升/赶顶）──
    try:
        import overheat_quality as oq
        df_snap = pd.read_csv(oq.INPUT_PATH)
        _d = df_snap["trade_date"].max()
        _snap = df_snap[df_snap["trade_date"] == _d].copy()
        _res = oq.assess(_snap)
        ctx["overheat_quality_section"] = "## 超涨质量评估（OQS 五维）\n\n```\n" + \
            oq.format_report(_res, _d) + "\n```\n"
        print("[超涨质量] 复盘段已集成")
    except Exception as exc:
        print(f"[超涨质量] 集成失败: {exc}")
        ctx["overheat_quality_section"] = "## 超涨质量评估\n\n> 生成失败（可手动运行 overheat_quality.py）\n"

    # ── 分析师账本（真闭环：计划回填 emit → settle → 打分板置顶）──
    try:
        from analyst_ledger import format_recap_section as format_analyst_ledger
        from analyst_ledger import refresh_loop

        stats = refresh_loop()
        ctx["analyst_ledger_section"] = format_analyst_ledger(as_of)
        print(
            f"[分析师账本] settle={stats.get('settled_now')} "
            f"seed={stats.get('seeded')} 打分板已写"
        )
    except Exception as exc:
        print(f"[分析师账本] 集成失败: {exc}")
        ctx["analyst_ledger_section"] = (
            "## 分析师账本（复盘先看）\n\n"
            "> 生成失败（可手动运行 python analyst_ledger.py refresh）\n"
        )

    # ── A股感知简报（八族事件，audit-only，不写主分 score_v4）──
    try:
        from perception_brief import format_recap_section as format_perception
        from perception_brief import write_brief

        write_brief()
        ctx["ashare_perception_section"] = format_perception()
        print("[A股感知] 复盘段已集成")
    except Exception as exc:
        print(f"[A股感知] 集成失败: {exc}")
        ctx["ashare_perception_section"] = (
            "## A股感知（开口先读）\n\n"
            "> 生成失败（可手动运行 python perception_brief.py）\n"
        )

    # ── 经验透镜（散户亏/赚蒸馏，audit-only）──
    try:
        from experience_distill import format_recap_section as format_experience

        ctx["experience_lens_section"] = format_experience(as_of)
        print("[经验透镜] 复盘段已集成")
    except Exception as exc:
        print(f"[经验透镜] 集成失败: {exc}")
        ctx["experience_lens_section"] = (
            "## 经验透镜（audit-only）\n\n> 生成失败（可手动运行 python -m experience_distill）\n"
        )

    # ── CH-3 透镜（壳 / E/P / 换手，audit-only）──
    try:
        from ch3_lens import format_recap_section as format_ch3_lens

        ctx["ch3_lens_section"] = format_ch3_lens(as_of)
        print("[CH-3透镜] 复盘段已集成")
    except Exception as exc:
        print(f"[CH-3透镜] 集成失败: {exc}")
        ctx["ch3_lens_section"] = (
            "## CH-3 透镜（audit-only）\n\n> 生成失败（可手动运行 python ch3_lens.py）\n"
        )

    # ── 斐波那契回调/扩展（audit-only，不写回主分 score_v4）──
    try:
        from fibonacci_lens import format_recap_section as format_fibonacci

        ctx["fibonacci_lens_section"] = format_fibonacci(as_of)
        print("[斐波那契透镜] 复盘段已集成")
    except Exception as exc:
        print(f"[斐波那契透镜] 集成失败: {exc}")
        ctx["fibonacci_lens_section"] = (
            "## 斐波那契透镜（audit-only）\n\n"
            "> 生成失败（可手动运行 python fibonacci_lens.py）\n"
        )

    # ── TV 热门透镜一期+二期（audit-only，不写回主分 score_v4）──
    try:
        from tv_hot_lens import format_recap_section as format_tv_hot

        ctx["tv_hot_lens_section"] = format_tv_hot(as_of)
        print("[TV热门透镜] 复盘段已集成")
    except Exception as exc:
        print(f"[TV热门透镜] 集成失败: {exc}")
        ctx["tv_hot_lens_section"] = (
            "## TV 热门透镜（一期+二期 · audit-only）\n\n"
            "> 生成失败（可手动运行 python tv_hot_lens.py）\n"
        )

    # ── 尾盘 r7 新开闸（Last Hour Momentum，audit-only）──
    try:
        from r7_new_open_gate import format_recap_section as format_r7_gate

        ctx["r7_gate_section"] = format_r7_gate(as_of)
        print("[r7新开闸] 复盘段已集成")
        try:
            from monday_e_plan import format_recap_section as format_monday_e
            from monday_e_plan import write_plan
            from monday_e_session import evaluate as eval_monday_session

            write_plan(as_of)
            eval_monday_session(as_of, live_r7=False)
            ctx["r7_gate_section"] = (
                (ctx.get("r7_gate_section") or "")
                + "\n"
                + format_monday_e(as_of)
                + "\n"
                + (ROOT / "output" / "monday_e_session.md").read_text(encoding="utf-8")
            )
            print("[周一E] 计划与现场闸草稿已写入")
        except Exception as exc:
            print(f"[周一E] 集成失败: {exc}")
    except Exception as exc:
        print(f"[r7新开闸] 集成失败: {exc}")
        ctx["r7_gate_section"] = (
            "## 尾盘 r7 新开闸（audit-only）\n\n"
            "> 生成失败（可手动运行 python r7_new_open_gate.py）\n"
        )

    # ── 刚启动换仓透镜（audit-only，不写回主分 score_v4）──
    try:
        from early_thrust_swap_lens import format_recap_section as format_early_thrust

        ctx["early_thrust_section"] = format_early_thrust(as_of)
        print("[刚启动换仓] 复盘段已集成")
    except Exception as exc:
        print(f"[刚启动换仓] 集成失败: {exc}")
        ctx["early_thrust_section"] = (
            "## 刚启动换仓透镜（audit-only）\n\n"
            "> 生成失败（可手动运行 python early_thrust_swap_lens.py）\n"
        )

    try:
        from feedback.accel_setup_buys import format_recap_section as format_accel_setup

        ctx["thrust_setup_section"] = format_accel_setup(as_of)
        print("[升势放量] 复盘段已集成")
    except Exception as exc:
        print(f"[升势放量] 集成失败: {exc}")
        ctx["thrust_setup_section"] = (
            "## 升势放量（audit-only）\n\n"
            "> 生成失败（可手动运行 python feedback/accel_setup_buys.py）\n"
        )

    try:
        from feedback.prewave_setup_buys import format_recap_section as format_prewave_setup

        ctx["prewave_setup_section"] = format_prewave_setup(as_of)
        print("[主升浪前] 复盘段已集成")
    except Exception as exc:
        print(f"[主升浪前] 集成失败: {exc}")
        ctx["prewave_setup_section"] = (
            "## 主升浪前（audit-only）\n\n"
            "> 生成失败（可手动运行 python feedback/prewave_setup_buys.py）\n"
        )

    try:
        from predeal_bury_lens import format_recap_section as format_predeal_bury

        ctx["predeal_bury_section"] = format_predeal_bury(as_of)
        print("[埋弧侦测] 复盘段已扫描并写入")
    except Exception as exc:
        print(f"[埋弧侦测] 集成失败: {exc}")
        ctx["predeal_bury_section"] = (
            "## 埋弧侦测\n\n"
            "> 扫描失败（可手动运行 python predeal_bury_lens.py）\n"
        )

    try:
        from sold_pullback_calendar import format_recap_section as format_sold_pullback

        ctx["sold_pullback_section"] = format_sold_pullback(as_of)
        print("[清仓回踩日历] 复盘段已扫描并写入")
    except Exception as exc:
        print(f"[清仓回踩日历] 集成失败: {exc}")
        ctx["sold_pullback_section"] = (
            "## 清仓回踩日历\n\n"
            "> 扫描失败（可手动运行 python sold_pullback_calendar.py）\n"
        )

    # ── 指标有效性仪表盘（regime-aware 动态反馈环，audit-only）──
    try:
        from indicator_scoreboard import format_recap_section as format_scoreboard

        _tv = str(ctx.get("timing_verdict") or "")
        _cur_state = _tv.split("(")[0].strip() if _tv else ""
        if _cur_state not in ("BULL", "NEUTRAL", "BEAR", "CRASH"):
            _cur_state = "NEUTRAL"
        ctx["regime_scoreboard_section"] = format_scoreboard(as_of, _cur_state)
        print(f"[指标有效性仪表盘] 复盘段已集成（环境={_cur_state}）")
    except Exception as exc:
        print(f"[指标有效性仪表盘] 集成失败: {exc}")
        ctx["regime_scoreboard_section"] = (
            "## 指标有效性仪表盘（regime-aware）\n\n> 生成失败"
            "（可手动运行 python indicator_scoreboard.py section --regime NEUTRAL）\n"
        )

    if RISK_EVENT_ENABLED:
        name_map = dict(zip(all_scores["ts_code"], all_scores.get("name", "")))
        try:
            risk_df = get_risk_event_scores_for_recap(as_of)
            ctx["risk_event_section"] = format_risk_event_recap_section(
                as_of, name_map=name_map, scores=risk_df
            )
            n_excl = int((risk_df["risk_tier"] == "exclude").sum())
            if n_excl:
                base = ctx["risk_notes"]
                extra = f"中期公告风控剔除 {n_excl} 只（score≥{RISK_EVENT_EXCLUDE_THRESHOLD}）"
                ctx["risk_notes"] = extra if base == "无" else f"{base}；{extra}"
        except Exception as exc:
            ctx["risk_event_section"] = (
                f"## 中期公告风控（fund_v3）\n\n> 风险事件分加载失败: {exc}\n"
            )

    storage_md, _long_hold_unused = format_recap_storage_sections(
        all_scores, scores_path=scores_csv_path, data_date=as_of[:10] if as_of else ""
    )
    ctx["storage_watchlist_section"] = storage_md
    ctx["long_hold_core10_section"] = ""

    # ── 起爆 forward 周更（周五 / FORCE_BREAKOUT_FORWARD=1）──

    try:
        scanner_breakout_main([])
        scanner_breakout_md_name = f"scanner_breakout_{file_date}.md"
        scanner_breakout_output = ROOT / "output" / scanner_breakout_md_name
        if scanner_breakout_output.exists():
            ctx["scanner_breakout_section"] = scanner_breakout_output.read_text(
                encoding="utf-8"
            )
        else:
            ctx["scanner_breakout_section"] = (
                "## 起爆点扫描\n\n> 起爆点扫描文件未生成，请检查 scanner_breakout_setup.py。\n"
            )
    except Exception as exc:
        print(f"⚠️ 起爆点扫描失败: {exc}")
        ctx["scanner_breakout_section"] = (
            f"## 起爆点扫描\n\n> 扫描失败: {exc}\n"
        )

    try:
        scanner_pullback_main([])
        scanner_pullback_md_name = f"scanner_pullback_{file_date}.md"
        scanner_pullback_output = ROOT / "output" / scanner_pullback_md_name
        if scanner_pullback_output.exists():
            ctx["scanner_pullback_section"] = scanner_pullback_output.read_text(
                encoding="utf-8"
            )
        else:
            ctx["scanner_pullback_section"] = (
                "## 回调买入机会扫描\n\n> 回调扫描文件未生成，请检查 scanner_pullback_setup.py。\n"
            )
    except Exception as exc:
        print(f"⚠️ 回调扫描失败: {exc}")
        ctx["scanner_pullback_section"] = (
            f"## 回调买入机会扫描\n\n> 扫描失败: {exc}\n"
        )

    try:
        from scanner_dump_rally import main as scanner_dump_rally_main

        # 与行情基准日对齐（勿用日历 today，周末/晚间会错位）
        scanner_dump_rally_main(["--date", file_date])
        dump_md = ROOT / "output" / f"scanner_dump_rally_{file_date}.md"
        if dump_md.exists():
            ctx["scanner_dump_rally_section"] = dump_md.read_text(encoding="utf-8")
        else:
            ctx["scanner_dump_rally_section"] = (
                "## 砸后拉扫描\n\n> 文件未生成，请检查 scanner_dump_rally.py。\n"
            )
    except (Exception, SystemExit) as exc:
        print(f"⚠️ 砸后拉扫描失败: {exc}")
        ctx["scanner_dump_rally_section"] = (
            f"## 砸后拉扫描\n\n> 扫描失败: {exc}\n"
        )

    # ── 短线风险提示 ──
    try:
        sys.path.insert(0, str(ROOT / "web"))
        from short_term_risk import get_all_risk_assessment
        risk_df = get_all_risk_assessment()
        if risk_df.empty:
            raise ValueError("风险评估为空")
        high = risk_df[risk_df["risk_level"] == "🔴高危"]
        watch = risk_df[risk_df["risk_level"] == "🟡关注"]

        lines = ["## 短线风险提示\n"]
        if not high.empty:
            lines.append("### 🔴 高危信号\n")
            lines.append("| 名称 | 代码 | 日内涨幅 | MA20偏离 | 60日涨幅 | 风险描述 |")
            lines.append("|------|------|:--------:|:--------:|:--------:|----------|")
            for _, r in high.iterrows():
                lines.append(
                    f"| {r['name']} | {r['ts_code']} | "
                    f"{r['ret_1d_pct']:+.1f}% | {r['bias_ma20_pct']:+.1f}% | "
                    f"{r['ret_60d_pct']:+.1f}% | {r['risk_desc']} |"
                )
            lines.append("")
        if not watch.empty:
            lines.append("### 🟡 关注信号\n")
            lines.append("| 名称 | 代码 | 风险描述 |")
            lines.append("|------|------|----------|")
            for _, r in watch.head(15).iterrows():
                lines.append(f"| {r['name']} | {r['ts_code']} | {r['risk_desc']} |")
            if len(watch) > 15:
                lines.append(f"| … 还有 {len(watch) - 15} 只 🟡 关注标的 | | |")
            lines.append("")

        ctx["short_term_risk_section"] = "\n".join(lines)
        print(f"📊 短线风险提示：{len(high)}只🔴高危，{len(watch)}只🟡关注")
    except Exception as exc:
        print(f"⚠️ 短线风险提示失败: {exc}")
        ctx["short_term_risk_section"] = (
            "## 短线风险提示\n\n> 风险评估暂不可用。\n"
        )

    # ── 技术指标复盘 ──
    try:
        from technicals_recap import (
            compute_technicals_for_all,
            validate_technicals,
            build_technicals_recap_section,
        )

        # 获取最新交易日
        df_scores = pd.read_csv(ROOT / "output" / "signal_demo_all.csv")
        latest_date = str(df_scores["trade_date"].iloc[0])[:10]

        # 1. 计算当日全池技术指标
        tech_date_key = latest_date.replace("-", "")
        log_file = ROOT / "output" / "technicals" / f"technicals_{tech_date_key}.csv"
        if not log_file.exists():
            compute_technicals_for_all(as_of=latest_date)

        # 2. 尝试做前日 → 当日有效性验证
        all_dates = sorted(
            f.stem.replace("technicals_", "")
            for f in (ROOT / "output" / "technicals").glob("technicals_????????.csv")
            if len(f.stem.replace("technicals_", "")) == 8
        )
        if len(all_dates) >= 2:
            prev_d = all_dates[-2]
            curr_d = all_dates[-1]
            val_file = ROOT / "output" / "technicals" / f"technicals_validation_{curr_d}.csv"
            if not val_file.exists():
                validate_technicals(prev_d, curr_d)

        # 3. 生成复盘板块
        ctx["technicals_recap_section"] = build_technicals_recap_section(
            tech_date=tech_date_key,
        )
        print("📈 技术指标复盘已集成")
    except Exception as exc:
        import traceback
        print(f"⚠️ 技术指标复盘失败: {exc}")
        traceback.print_exc()
        ctx["technicals_recap_section"] = (
            "## 技术指标复盘\n\n> 技术指标复盘模块暂不可用。\n"
        )

    # ── 旗 × 针对照（须在 technicals 快照之后；audit-only，不写回主分 score_v4）──
    try:
        from flag_needle_lens import format_recap_section as format_flag_needle

        ctx["flag_needle_lens_section"] = format_flag_needle(as_of)
        try:
            from flag_needle_tracker import format_recap_section as format_flag_combo

            ctx["flag_needle_lens_section"] = (
                (ctx.get("flag_needle_lens_section") or "")
                + "\n"
                + format_flag_combo(as_of)
            )
            print("[旗×针账本] 组合榜已集成")
            try:
                from flag_needle_conditions import format_recap_section as format_flag_cond

                ctx["flag_needle_lens_section"] = (
                    (ctx.get("flag_needle_lens_section") or "")
                    + "\n"
                    + format_flag_cond(as_of)
                )
                print("[旗×条件] 切片已集成")
                try:
                    from flag_needle_train import format_recap_section as format_flag_train

                    ctx["flag_needle_lens_section"] = (
                        (ctx.get("flag_needle_lens_section") or "")
                        + "\n"
                        + format_flag_train(as_of)
                    )
                    print("[旗×针训练] 联合配方已集成")
                except Exception as exc:
                    print(f"[旗×针训练] 集成失败: {exc}")
                    ctx["flag_needle_lens_section"] = (
                        (ctx.get("flag_needle_lens_section") or "")
                        + "\n"
                        + "## 旗×针×条件联合训练（audit-only）\n\n"
                        + f"> 生成失败：{exc}。可手动运行 `python flag_needle_train.py`。\n"
                    )
            except Exception as exc:
                print(f"[旗×条件] 集成失败: {exc}")
        except Exception as exc:
            print(f"[旗×针账本] 集成失败: {exc}")
        print("[旗×针] 复盘段已集成")
    except Exception as exc:
        print(f"[旗×针] 集成失败: {exc}")
        ctx["flag_needle_lens_section"] = (
            "## 旗 × 针对照（audit-only）\n\n"
            "> 生成失败（可手动运行 python flag_needle_lens.py）\n"
        )

    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    for key, val in ctx.items():
        template = template.replace("{{" + key + "}}", str(val))

    # —— 交易单位合规闸：任何不合规的「减半/减仓/清仓」强制改写为合规动作 ——
    try:
        from lot_guard import validate_recap_lots, last_corrections
        template = validate_recap_lots(template)
        for name, bad, good in last_corrections():
            print(f"⚠️ [lot_guard] 已修正 {name} 不合规减仓建议：{bad} → {good}")
    except Exception as exc:
        import traceback

        print(f"⚠️ [lot_guard] 校验失败: {exc}")
        traceback.print_exc()

    recap_name = f"daily_recap_{file_date}.md"
    out_path = OUTPUT_RECAP_DIR / recap_name
    out_path.write_text(template, encoding="utf-8")
    latest = OUTPUT_RECAP_DIR / "daily_recap_latest.md"
    latest.write_text(template, encoding="utf-8")
    print(f"\n复盘报告已写入: {out_path}")
    print(f"唯一必读副本: {latest}")

    try:
        from output_cleanup import archive_output_clutter

        keep_days = int(os.environ.get("KEEP_RECAP_DAYS", "1"))
        result = archive_output_clutter(keep_recap_days=keep_days)
        n = len(result["root"]) + len(result["recap"])
        if n:
            print(f"已归档 {n} 个非每日必需文件 -> output/_archive/")
    except Exception as exc:
        print(f"⚠️ output 归档跳过: {exc}")

    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="实用版每日核心链路")
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="跳过 script_0_download_daily（已有行情时）",
    )
    parser.add_argument(
        "--with-enrichment",
        action="store_true",
        help="强制 script_0b --full（默认已增量补扩面；SKIP_ENRICHMENT=1 可关）",
    )
    parser.add_argument(
        "--skip-recap",
        action="store_true",
        help="只跑行情/因子/打分，不写复盘（供 VeighNa 步骤后再 --recap-only）",
    )
    parser.add_argument(
        "--recap-only",
        action="store_true",
        help="仅根据已有 output 生成复盘 Markdown（含 VeighNa CTA 段）",
    )
    args = parser.parse_args()

    if args.recap_only:
        _ensure_holdings_synced()
        _refresh_ledger_prices()
        build_and_write_recap()
        _run_daily_sanity()
        return

    if not args.skip_recap:
        run_pipeline(
            skip_download=args.skip_download,
            with_enrichment=args.with_enrichment,
        )
        _archive_daily_outputs()
        _run_script("backup_unique_data.py")
        build_and_write_recap()
        _run_daily_sanity()
        return

    run_pipeline(
        skip_download=args.skip_download,
        with_enrichment=args.with_enrichment,
    )
    _archive_daily_outputs()
    _run_script("backup_unique_data.py")


if __name__ == "__main__":
    main()
