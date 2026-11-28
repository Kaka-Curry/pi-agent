# -*- coding: utf-8 -*-
"""软风控新开闸：供持仓日报 / 调仓计划复用。不写回 score_v3。

长期持仓池（主决策）专节已下线。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
TOP10 = ROOT / "output" / "signal_demo_top10.csv"
PRICE_PATH = ROOT / "data" / "input_data_with_factors.csv"
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"
L1_JSON = ROOT / "output" / "l1_market_timing.json"
OVERTRADE_WINDOW_DAYS = 7
OVERTRADE_FILL_DATES = 2


def fill_dates_in_window(
    path: Path | None = None, days: int = OVERTRADE_WINDOW_DAYS
) -> list[str]:
    """近 N 个自然日内有成交日的去重列表（按 filled_at）。"""
    p = path or HOLDINGS_PATH
    if not p.exists():
        return []
    raw = json.loads(p.read_text(encoding="utf-8"))
    cutoff = datetime.now() - timedelta(days=days)
    seen: list[str] = []
    _bad_dates: list[str] = []
    for account in ("aggressive", "stable"):
        for h in (raw.get(account) or {}).get("holdings") or []:
            stamp = str(h.get("filled_at") or "")
            if not stamp:
                # 成交日期缺失 ≠ 没有成交 —— 会让下面的「7日内开仓日数」**少算**，
                # 过度交易 veto 因此静默不触发（2026-09-03 修正）
                _bad_dates.append(f"{account}:{h.get('ts_code', '?')} 缺 filled_at")
                continue
            try:
                dt = datetime.strptime(stamp[:10], "%Y-%m-%d")
            except ValueError:
                _bad_dates.append(
                    f"{account}:{h.get('ts_code', '?')} filled_at={stamp[:19]!r} 无法解析")
                continue
            if dt >= cutoff:
                day = dt.strftime("%Y-%m-%d")
                if day not in seen:
                    seen.append(day)
    if _bad_dates:
        print(f"[long_portfolio_recap] ⚠️ {len(_bad_dates)} 条持仓成交日期缺失/无法解析"
              f"→ 未计入开仓日统计，**过度交易 veto 可能少算而漏触发**："
              f"{'; '.join(_bad_dates[:3])}{' …' if len(_bad_dates) > 3 else ''}")
    return seen


def pre_crash_from_l1(path: Path | None = None) -> tuple[bool, str]:
    """从 L1 快照读取「崩盘前预警」。返回 (是否预警, 原因)。

    2026-09-03 修正：原实现两种异常都 `return False, ""`，
    与「L1 判定无预警」返回完全一样的值 → **预警闸门静默解除**：
    数据损坏时系统照常放行新开仓，报告里什么也看不出来。

    现按两种情形区分处理（数据无信息时用风控兜底，不拿信念下注）：
      · 文件缺失   → L1 尚未运行，无信息：告警但**不** veto（避免误伤正常开仓）
      · 文件损坏   → 明确的数据故障，无法确认无预警：告警 **并** 按保守口径 veto
    """
    p = path or L1_JSON
    if not p.exists():
        print(f"[long_portfolio_recap] ⚠️ L1 快照不存在：{p} → 崩盘预警无数据（未 veto）")
        return False, ""
    try:
        snap = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        why = (
            f"⚠️ L1 快照解析失败（{type(exc).__name__}: {exc}）→ "
            f"无法确认无崩盘预警，按保守口径 veto 新开仓；请修复 {p}"
        )
        print(f"[long_portfolio_recap] {why}")
        return True, why
    if snap.get("pre_crash_watch"):
        return True, str(snap.get("pre_crash_reason") or "PRE_CRASH_WATCH")
    return False, ""


def _top10_is_empty() -> tuple[bool, str]:
    """Top10 是否为空（空 = 无信号 → 禁止新开）。

    读取失败时返回 (False, "") 但**必须**告警：读不到 ≠ 有信号。
    2026-09-03 修正：原实现 `except Exception: pass` 静默。
    """
    try:
        if TOP10.exists() and pd.read_csv(TOP10).empty:
            return True, "signal_demo_top10.csv 为空"
        return False, ""
    except Exception as exc:
        print(f"[long_portfolio_recap] ⚠️ Top10 空文件检查失败"
              f"（{type(exc).__name__}: {exc}）→ 无法确认是否有信号，"
              f"该回退闸门未生效（不等于『有信号』）")
        return False, ""


def soft_risk_new_entry_blocked(all_scores: pd.DataFrame | None = None) -> tuple[bool, str]:
    """返回 (是否禁止新开, 说明)。含 soft risk-off、PRE_CRASH_WATCH、7 日内≥2 个开仓日。"""
    try:
        from soft_risk_off import evaluate_soft_risk_off

        hdr = pd.read_csv(PRICE_PATH, nrows=0).columns.tolist()
        use = [c for c in ("trade_date", "ts_code", "close", "high", "low", "pct_chg", "ret_1d") if c in hdr]
        px = pd.read_csv(PRICE_PATH, usecols=use, low_memory=False)
        as_of = pd.to_datetime(px["trade_date"]).max()
        decision = evaluate_soft_risk_off(
            px,
            as_of,
            df_scored=all_scores,
        )
        if decision.skip_new_entries or decision.top_n <= 0:
            reason = "; ".join(decision.reasons[:4]) if decision.reasons else decision.severity
            return True, f"`{decision.severity}` TopN={decision.top_n} · {reason}"
    except Exception as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原实现静默吞掉异常后继续往下走，
        # 等于 soft risk-off 闸门**静默失效**（不禁止 ≠ 无风险），
        # 而报告里这一栏照样写「新开仓：允许」。现在显式告警。
        print(
            f"[long_portfolio_recap] ⚠️ soft risk-off 评估失败"
            f"（{type(exc).__name__}: {exc}）→ 该闸门**未生效**；"
            f"下方仅回退到 Top10 空文件检查，不等于『无风险』"
        )
        blocked, why = _top10_is_empty()
        if blocked:
            return True, f"{why}（且 soft risk-off 评估失败：{type(exc).__name__}）"
    blocked, why = _top10_is_empty()
    if blocked:
        return True, why
    on, why = pre_crash_from_l1()
    if on:
        return True, why
    fills = fill_dates_in_window()
    if len(fills) >= OVERTRADE_FILL_DATES:
        return True, (
            f"veto_weekly_overtrade：{OVERTRADE_WINDOW_DAYS}日内"
            f"{len(fills)}个开仓日（{', '.join(fills)}），禁止新开"
        )
    return False, ""
