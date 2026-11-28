# -*- coding: utf-8 -*-
"""
明日持仓操作建议（旁路层）：读取脚本内持仓 + score_v4 / v3_action_guide，生成 Markdown。
不改评分逻辑，不接交易 API。
减仓/止损仅由可量化技术信号触发，不因数据缺失或仓位占比触发。

运行前建议已有：
  python daily_core.py  # 或 run_v2_signal_daily.command
  output/cta_strategy_best.csv  # VeighNa 回测同步（可选）

运行：
  python generate_position_action_plan.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from functools import lru_cache

from universe import STOCK_NAME_MAP
from scoring_config import V2_PULLBACK_HALF_WIDTH, PRIMARY_SCORE_COL
from sync_cta_strategies import load_cta_lookup
from v3_action_guide import (
    ACTION_LABEL_CN,
    PAPER_NEGATIVE_WATCH_CODES,
    PoolKind,
    V3Action,
    V3_BAND_CN,
    V3_BAND_TO_LEGACY_GROUP,
    classify_pool,
    format_inertia_chase_notes,
    guide_to_position_advice,
    inertia_chase_flags,
    paper_negative_watch_note,
    score_delta_guide,
    score_to_guide,
    summarize_portfolio,
    v3_score_band,
    weak_week_regime_from_paper,
    lot_aware_defensive_action_phrase,
)

# ----- 持仓（见 holdings_config.py）-----
from holdings_config import PLAN_DATE, TOTAL_CAPITAL
from holdings_loader import compute_total_capital, load_holdings
import logging

WEIGHT_CAP_PCT = 25.0


@lru_cache(maxsize=1)
def _weight_pct_by_code() -> dict[str, float]:
    p = Path(__file__).resolve().parent / "data" / "dual_account_holdings.json"
    if not p.exists():
        return {}
    raw = json.loads(p.read_text(encoding="utf-8"))
    out: dict[str, float] = {}
    for account in ("aggressive", "stable"):
        block = raw.get(account) or {}
        capital = float(block.get("capital") or 0)
        for h in block.get("holdings") or []:
            code = str(h.get("ts_code") or "")
            if not code:
                continue
            w = float(h.get("weight_pct") or 0)
            if not w and capital:
                mv = float(h.get("market_value") or 0)
                if not mv:
                    mv = float(h.get("last_price") or 0) * int(h.get("shares") or 0)
                w = 100.0 * mv / capital
            out[code] = w
    return out


from market_crisis_alert import (
    detect_market_crisis,
    format_crisis_ops_playbook,
    save_crisis_outputs,
    suggest_holding_crisis_action,
)
from defcon_cache import get_defcon

INPUT_TOP10 = Path("./output/signal_demo_top10.csv")
INPUT_ALL = Path("./output/signal_demo_all.csv")
INPUT_MATRIX = Path("./output/trend_fund_matrix.csv")
INPUT_FUND = Path("./output/pool_fundamentals_latest.csv")
INPUT_OLLAMA_MD = Path("./output/daily_signal_report_v2_ollama.md")
INPUT_OLLAMA_JSON = Path("./output/daily_signal_report_v2_ollama.json")
OUTPUT_MD = Path("./output/tomorrow_position_action_plan.md")
INPUT_DUAL_RANKING = Path("./output/v3_dual_ranking_daily.csv")
INPUT_PAPER_DAILY = Path("./output/paper_ab_daily.csv")
INPUT_FACTOR_SLOW = Path("./output/factor_slow_daily_panel.csv")

# 与 build_trend_fundamental_matrix.py 一致
QUADRANT_LETTER = {
    "A_core_trend_fund": "A",
    "B_trend_strong_fund_mid": "B",
    "C_trend_strong_fund_weak": "C",
    "D_trend_mid_fund_strong": "D",
    "E_trend_low_fund_strong": "E",
    "F_trend_low_fund_weak": "F",
    "G_other": "G",
}

# 矩阵切点（由 load_quadrant_lookup 填充）。
# ★ 2026-09-15：单票现场推算象限时必须与矩阵用**同一把尺**，否则「矩阵里已有 label 的票」
#   与「矩阵外现场算的票」会按两套阈值分档 —— 而 2026-09-15 起阈值是池内分位，
#   单票根本算不出分位（拿不到全池），只能取回矩阵产出的切点。
_MATRIX_THRESHOLDS = None

# 规则阈值（与 v2 定稿参数口径一致）
BIAS_HIGH = 0.10
VOL_FACTOR_HIGH = 0.75
TREND_WEAK = 0.65
TREND_STRONG = 0.75
PULLBACK_COMFORT_LO = -0.02
PULLBACK_COMFORT_HI = 0.08
HEAVY_POSITION_PCT = 15.0  # 仅用于组合总览展示，不参与减仓/止损判定
CORE_POSITION_PCT = 20.0
A_SHARE_LOT_SIZE = 100  # A 股普通买卖最小单位：1 手 = 100 股（科创板买入 200 股起，卖出可按股数递减）

# 技术形态阈值（减仓/止损唯一依据）
BIAS_EXTREME = 0.15
BIAS_DEEP_BELOW_MA20 = -0.15
TREND_BROKEN = 0.50
TREND_WEAK_CLEAR = 0.45
PULLBACK_BROKEN = 0.20
SCORE_V2_WEAK = 0.35
RET_60D_WEAK = 0.0

# 位置阶段 pos_stage（可调）
HIGH_RET_60D = 0.80
EXTREME_RET_60D = 1.00
HIGH_BIAS_MA20_POS = 0.10
PULLBACK_BIAS_LOW = -0.05
PULLBACK_BIAS_HIGH = 0.05
PULLBACK_RET_60D_MIN = 0.20
PULLBACK_SCORE_MIN = 0.60

POS_STAGE_CN = {
    "pullback_zone": "回踩区",
    "mid_trend_zone": "趋势中段",
    "high_zone": "高位区",
}
SCORE_GROUP_CN = {"high": "高分组", "mid": "中分组", "low": "低分组"}


def _f(val, default=None):
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):  # AUDIT-OK: _f 类型转换助手：解析失败返回调用方显式传入的 default，非伪装正常值
        return default


def _fmt_pct(x, digits=2):
    """输入为小数口径(如 0.0353 表示 +3.53%)。"""
    if x is None:
        return "—"
    return f"{x * 100:.{digits}f}%"


def _norm_holdings_pct(x):
    """data/holdings.json 的 pnl_pct 按全局约定存百分数(如 3.53 表示 +3.53%，
    见 update_holdings_realtime.py / pipeline_v13.py / cards.json)，而本脚本内部
    与 _fmt_pct 均使用小数口径。读取时统一转换，避免：
      - 显示被放大 100 倍(-2.34% 打印成 -234.00%)
      - 阈值判断失真(741 行 pnl > 0.25 本意是浮盈超 25%，读百分数会误触发)
    注意: 不要用 abs(x) > 1.5 之类的阈值启发式，小百分比(如 0.45%)会漏判。"""
    if x is None:
        return None
    return x / 100.0


def _fmt_num(x, digits=4):
    if x is None:
        return "—"
    return f"{x:.{digits}f}"


def _fmt_money(x, digits=0) -> str:
    if x is None:
        return "—"
    sign = "+" if x > 0 else ""
    return f"{sign}{x:,.{digits}f}元"


def lot_aware_action_phrase(
    ts_code: str,
    shares: int,
    held_action: str,
    status: str = "",
) -> str:
    """
    把「减仓/加一点」改写成符合 A 股整手规则的可执行表述。
    权威来源 lot_guard：科创板最低保留 200 股，主板/创业板 100 股。
    """
    from lot_guard import board_label, feasible_sell_actions, min_unit

    lot = min_unit(ts_code)
    shares = max(0, int(shares or 0))
    op = (held_action or "").strip()
    st = (status or "").strip()

    def reduce_intent() -> bool:
        if any(k in op for k in ("减仓", "退出", "止损", "止盈", "走", "卖")):
            return True
        return any(k in st for k in ("止盈减仓", "若走弱", "退出"))

    def add_intent() -> bool:
        return "加仓" in op and "停止" not in op and "禁止" not in op

    if add_intent():
        if shares < lot:
            return f"持仓不足最低单位（{board_label(ts_code)}{shares}股），无法按常规指令加仓"
        if shares == lot:
            return f"当前为最低单位（{board_label(ts_code)}{lot}股）；要加仓须再买入 ≥{lot} 股，不能只「加一点」"
        return f"持有 {shares} 股；若加仓须再买 ≥{lot} 股（{board_label(ts_code)}整手）"

    if reduce_intent():
        if shares <= 0:
            return op or st or "观望"
        acts = " / ".join(feasible_sell_actions(ts_code, shares))
        if shares <= lot:
            return (
                f"仅 {shares} 股（{board_label(ts_code)}最低{lot}股）——不可减半/拆零。"
                f"仅可：{acts}"
            )
        return f"持有 {shares} 股。减仓仅可：{acts}"

    if shares == lot and any(k in (op + st) for k in ("保持", "持有", "不动", "观察")):
        return f"继续持有（仅 1 手 {shares} 股）"
    return op or st or "观望"


def compute_holdings_pnl(holdings: list[dict]) -> dict:
    """按成本与 signal 收盘价汇总浮动盈亏（金额与比例）。"""
    rows: list[dict] = []
    cost_total = 0.0
    market_total = 0.0
    missing_price = 0

    # 2026-09-05 修正：原 `cost = _f(...) or 0.0` 把「成本缺失」当成「成本为 0」。
    # 后果：该票 pnl_amt 显示为**全部市值**（凭空多出一笔盈利）、cost_total 被低估、
    # 进而 pnl_pct_total 失真，且**全无告警**。当前 11 只成本完整所以看不出来，
    # 但 P0 真实 P&L 闭环未完成、成本随时可能缺失 → 这是潜伏的定时炸弹。
    # 现在：成本缺失 → 该票金额记 None、不计入合计、missing_cost 计数并上报。
    missing_cost = 0
    for h in holdings:
        cost = _f(h.get("cost_price"))
        shares = int(h.get("shares") or 0)
        last = _f(h.get("last_price"))
        cost_amt = cost * shares if cost is not None else None
        if cost_amt is not None:
            cost_total += cost_amt
        else:
            missing_cost += 1
        market_amt = last * shares if last is not None else None
        if market_amt is not None:
            market_total += market_amt
        else:
            missing_price += 1
        pnl_amt = (
            (market_amt - cost_amt)
            if (market_amt is not None and cost_amt is not None)
            else None
        )
        pnl_pct = _norm_holdings_pct(_f(h.get("pnl_pct")))
        if pnl_pct is None and cost is not None and cost > 0 and last is not None:
            pnl_pct = (last - cost) / cost
        rows.append(
            {
                "ts_code": h["ts_code"],
                "name": h.get("name") or "",
                "shares": shares,
                "cost_price": cost,
                "last_price": last,
                "cost_amt": cost_amt,
                "market_amt": market_amt,
                "pnl_amt": pnl_amt,
                "pnl_pct": pnl_pct,
            }
        )

    # 缺成本时**不给**总盈亏，而不是给一个被低估成本撑大的假数字
    pnl_amt_total = (
        market_total - cost_total
        if (missing_price == 0 and missing_cost == 0)
        else None
    )
    pnl_pct_total = (pnl_amt_total / cost_total) if cost_total > 0 and pnl_amt_total is not None else None
    # 2026-09-03 修正：原用 compute_total_capital(holdings)（= 持仓成本合计 320,803）
    # 作分母，导致「约占总资金 X%」虚高（98.7% vs 真实 73.6%）——成本合计不是资本，
    # 它不含现金、也不含已平仓释放的资金。分母必须是 holdings_config.TOTAL_CAPITAL。
    cap = float(TOTAL_CAPITAL)
    cost_sum = float(compute_total_capital(holdings))
    capital_note = None
    if cap > 0 and abs(cost_sum - cap) / cap > 0.05:
        capital_note = (
            f"总资金口径：{cap:,.0f} 元（holdings_config.TOTAL_CAPITAL）；"
            f"持仓成本合计仅 {cost_sum:,.0f} 元，两者差 {cap - cost_sum:,.0f} 元"
            f"（= 现金 + 已平仓释放资金），勿混用为分母。"
        )
    market_pct_of_capital = (market_total / cap * 100) if cap > 0 else None

    return {
        "rows": rows,
        "cost_total": cost_total,
        "market_total": market_total if missing_price == 0 else None,
        "pnl_amt_total": pnl_amt_total,
        "pnl_pct_total": pnl_pct_total,
        "market_pct_of_capital": market_pct_of_capital,
        "missing_price": missing_price,
        "missing_cost": missing_cost,
        "capital_basis": cap,
        "cost_sum": cost_sum,
        "capital_note": capital_note,
    }


def format_pnl_overview_lines(pnl: dict, signal_date: str) -> list[str]:
    lines = [
        f"持仓成本合计 {_fmt_money(pnl['cost_total'])}（按你录入的成本价×股数）。",
    ]
    if pnl.get("market_total") is not None:
        lines.append(
            f"按信号日 {signal_date or '—'} 收盘价估算市值 {_fmt_money(pnl['market_total'])}"
            f"（约占总资金 {pnl['market_pct_of_capital']:.1f}%）。"
        )
    if pnl.get("capital_note"):
        lines.append(f"> {pnl['capital_note']}")
        lines.append(
            f"组合浮动盈亏 {_fmt_money(pnl['pnl_amt_total'])}（{_fmt_pct(pnl['pnl_pct_total'])}）。"
        )
        winners = sorted(
            [r for r in pnl["rows"] if r.get("pnl_amt") is not None],
            key=lambda r: r["pnl_amt"],
            reverse=True,
        )
        if winners:
            top = winners[0]
            bottom = winners[-1]
            lines.append(
                f"单票：盈利最多 {top['ts_code']} {_fmt_money(top['pnl_amt'])}（{_fmt_pct(top['pnl_pct'])}）；"
                f"回撤最大 {bottom['ts_code']} {_fmt_money(bottom['pnl_amt'])}（{_fmt_pct(bottom['pnl_pct'])}）。"
            )
    else:
        reasons = []
        if pnl.get("missing_price"):
            reasons.append(f"{pnl['missing_price']} 只暂无收盘价")
        if pnl.get("missing_cost"):
            reasons.append(f"{pnl['missing_cost']} 只缺成本价")
        lines.append(
            f"有 {'、'.join(reasons) or '标的'}数据不全，无法汇总组合盈亏"
            f"（缺成本的标的其「浮动盈亏」单列显示为 —，不按成本 0 计入，避免虚增盈利）。"
        )
    return lines


def format_pnl_table_markdown(pnl: dict) -> str:
    header = "| 代码 | 名称 | 成本价 | 现价 | 股数 | 成本金额 | 市值 | 浮动盈亏 | 收益率 |"
    sep = "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    body: list[str] = []
    for r in pnl["rows"]:
        body.append(
            f"| {r['ts_code']} | {r['name']} | {_fmt_num(r['cost_price'], 3)} | "
            f"{_fmt_num(r['last_price'], 3)} | {r['shares']} | "
            f"{_fmt_money(r['cost_amt'])} | "
            f"{_fmt_money(r['market_amt']) if r['market_amt'] is not None else '—'} | "
            f"{_fmt_money(r['pnl_amt']) if r['pnl_amt'] is not None else '—'} | "
            f"{_fmt_pct(r['pnl_pct'])} |"
        )
    if pnl.get("pnl_amt_total") is not None:
        body.append(
            f"| **合计** | | | | | {_fmt_money(pnl['cost_total'])} | "
            f"{_fmt_money(pnl['market_total'])} | {_fmt_money(pnl['pnl_amt_total'])} | "
            f"{_fmt_pct(pnl['pnl_pct_total'])} |"
        )
    return "\n".join([header, sep, *body])


def pullback_reference(close: float | None, bias_ma20: float | None) -> dict:
    """v2 舒适回踩区：bias_ma20 ∈ [-半宽, +半宽]，对应收盘价在 MA20 的 ±半宽 价格带。"""
    out = {
        "ma20": None,
        "zone_low": None,
        "zone_high": None,
        "hint": "缺少 close 或 bias_ma20，无法估算回踩价位",
    }
    c, b = _f(close), _f(bias_ma20)
    if c is None or b is None or (1 + b) == 0:
        return out
    half = float(V2_PULLBACK_HALF_WIDTH)
    ma20 = c / (1 + b)
    out["ma20"] = ma20
    out["zone_low"] = ma20 * (1 - half)
    out["zone_high"] = ma20 * (1 + half)
    pct = half * 100
    if -half <= b <= half:
        out["hint"] = (
            f"已在 v2 舒适区（MA20±{pct:.0f}%）：约 {out['zone_low']:.2f}~{out['zone_high']:.2f} 元"
            f"（MA20≈{ma20:.2f}，现价 {c:.2f}）"
        )
    elif b > half:
        drop_to_high = (c - out["zone_high"]) / c * 100 if c > 0 else None
        out["hint"] = (
            f"等待回踩至 MA20 附近：参考价带 {out['zone_low']:.2f}~{out['zone_high']:.2f} 元"
            f"（MA20≈{ma20:.2f}，现价 {c:.2f}，bias_ma20={b:+.2%}）"
            + (f"，需回落约 {drop_to_high:.1f}% 才进入舒适区上沿" if drop_to_high and drop_to_high > 0 else "")
        )
    else:
        out["hint"] = (
            f"已低于舒适区下沿：观察回到 {out['zone_low']:.2f}~{out['zone_high']:.2f} 元"
            f"（MA20≈{ma20:.2f}，现价 {c:.2f}，bias_ma20={b:+.2%}）"
        )
    return out


def load_signal_all() -> pd.DataFrame | None:
    if not INPUT_ALL.exists():
        return None
    df = pd.read_csv(INPUT_ALL)
    if df.empty:
        return None
    return df




def load_action_overlay_lookup(signal_date: str = "") -> dict[str, dict]:
    """合并 Serenity/拥挤/宏观与 factor_slow，供低位安全标的判断。

    2026-09-03 修正（第 6 波静默失效治理）：原两处 `except Exception: pass` 静默。
    任一数据源读不了 → `out` 缺对应字段，下游"低位安全标的"判断**静默降级为
    '该维度无数据' 而非报错**，报告照样给出安全结论。现在每个源失败都要喊出来。
    """
    out: dict[str, dict] = {}
    failed_sources: list[str] = []

    if INPUT_DUAL_RANKING.exists():
        try:
            dr = pd.read_csv(INPUT_DUAL_RANKING, encoding="utf-8-sig")
            cols = [
                c
                for c in (
                    "ts_code",
                    "serenity_tier",
                    "serenity_core_eligible",
                    "serenity_bottleneck_score",
                    "crowding_flag",
                    "distribution_flag",
                    "inertia_risk_flag",
                    "macro_regime_flag",
                    "portfolio_risk_budget_cap",
                )
                if c in dr.columns
            ]
            if cols:
                for _, row in dr[cols].drop_duplicates("ts_code", keep="last").iterrows():
                    code = str(row.get("ts_code") or "")
                    if not code:
                        continue
                    out.setdefault(code, {})
                    for c in cols:
                        if c == "ts_code":
                            continue
                        out[code][c] = row.get(c)
        except Exception as exc:
            failed_sources.append(f"dual_ranking（Serenity/拥挤/宏观）"
                                  f"[{type(exc).__name__}: {exc}]")

    if INPUT_FACTOR_SLOW.exists():
        try:
            fs = pd.read_csv(INPUT_FACTOR_SLOW, encoding="utf-8-sig")
            if signal_date and "trade_date" in fs.columns:
                fs["trade_date"] = fs["trade_date"].astype(str).str[:10]
                fs = fs[fs["trade_date"] == signal_date[:10]]
            for _, row in fs.drop_duplicates("ts_code", keep="last").iterrows():
                code = str(row.get("ts_code") or "")
                if not code:
                    continue
                out.setdefault(code, {})
                for c in ("factor_slow", "factor_slow_v2"):
                    if c in row.index and pd.notna(row.get(c)):
                        out[code][c] = float(row[c])
        except Exception as exc:
            failed_sources.append(f"factor_slow（慢因子）[{type(exc).__name__}: {exc}]")

    if failed_sources:
        print(f"[action_plan] ⚠️ overlay 数据源读取失败 {len(failed_sources)} 处 → "
              f"{' | '.join(failed_sources)}\n"
              f"            低位安全标的判断**缺这些维度**，"
              f"结论是『该维度无数据』而非『该维度无风险』")
    elif not out:
        print(f"[action_plan] ⚠️ overlay lookup 为空（dual_ranking / factor_slow "
              f"均不存在或无匹配日期）→ 低位安全判断无数据支撑，非『已确认安全』")
    return out


def attach_action_overlay(h: dict, overlay_lookup: dict[str, dict] | None) -> dict:
    if not overlay_lookup:
        return h
    extra = overlay_lookup.get(h.get("ts_code") or "")
    if not extra:
        return h
    for k, v in extra.items():
        if v is not None and (not isinstance(v, float) or not pd.isna(v)):
            h[k] = v
    return h


def load_quadrant_lookup() -> dict[str, dict]:
    """ts_code -> quadrant / quadrant_label / fundamental_score / turnaround；顺带取回切点。"""
    global _MATRIX_THRESHOLDS
    from build_trend_fundamental_matrix import thresholds_from_frame

    lookup: dict[str, dict] = {}
    if INPUT_MATRIX.exists():
        df = pd.read_csv(INPUT_MATRIX, encoding="utf-8-sig")
        df.columns = [c.lstrip("\ufeff") for c in df.columns]
        for _, row in df.iterrows():
            code = str(row["ts_code"])
            label = str(row.get("quadrant_label", "") or "")
            tr_raw = row.get("turnaround_flag")
            if tr_raw is None or (isinstance(tr_raw, float) and pd.isna(tr_raw)):
                is_turn = False
            else:
                is_turn = str(tr_raw).strip().lower() in ("true", "1", "1.0", "yes")
            lookup[code] = {
                "quadrant_label": label,
                "quadrant": QUADRANT_LETTER.get(label, "?"),
                "fundamental_score": _f(row.get("fundamental_score")),
                "turnaround": is_turn,
            }
        # 切点从矩阵取回（attrs 不带过 CSV，故走 thr_* 列）；取不到会打印 [SILENT-FAIL]
        _MATRIX_THRESHOLDS = thresholds_from_frame(df)
    elif INPUT_FUND.exists():
        print(
            "warning: 无 trend_fund_matrix.csv，将尝试用 pool_fundamentals + 主分现场算象限"
        )
        fund = pd.read_csv(INPUT_FUND, encoding="utf-8-sig")
        fund.columns = [c.lstrip("\ufeff") for c in fund.columns]
        for _, row in fund.iterrows():
            code = str(row["ts_code"])
            lookup[code] = {
                "quadrant_label": "",
                "quadrant": "—",
                "fundamental_score": _f(row.get("fundamental_score")),
                "turnaround": False,
            }
    else:
        print("warning: 无 trend_fund_matrix.csv 且无 pool_fundamentals_latest.csv")
    return lookup


def attach_quadrant(h: dict, lookup: dict) -> dict:
    from build_trend_fundamental_matrix import QUADRANT_LABELS, assign_quadrant, primary_trend_score

    code = h["ts_code"]
    info = lookup.get(code, {})
    label = info.get("quadrant_label") or ""
    fs = info.get("fundamental_score")
    # 与矩阵共用取数与**切点**（主分优先、0 分不回退），避免两处口径漂移
    trend_score, scale = primary_trend_score(h)

    if not label and trend_score is not None and fs is not None:
        label = assign_quadrant(trend_score, fs, scale, _MATRIX_THRESHOLDS)

    letter = QUADRANT_LETTER.get(label, "—") if label else "—"
    h["quadrant"] = letter
    h["quadrant_label"] = label or "—"
    if fs is not None:
        h["fundamental_score"] = fs
    h["_trend_score_ok"] = trend_score is not None
    h["quadrant_desc"] = QUADRANT_LABELS.get(label, "") if label else ""
    # L 标记（强业绩·趋势转机）：矩阵已算好，这里只做透传（无矩阵数据时为 False）
    h["turnaround"] = bool(info.get("turnaround"))
    return h


def format_quadrant_line(h: dict) -> str:
    q = h.get("quadrant", "—")
    desc = h.get("quadrant_desc") or h.get("quadrant_label", "")
    fs = h.get("fundamental_score")
    fs_s = f"{fs:.1f}" if fs is not None else "—"
    if q == "—":
        return f"- 趋势×财务象限：**—**（无矩阵数据，fundamental_score={fs_s}）"
    if q == "G" and fs is not None and not h.get("_trend_score_ok", True):
        return (
            f"- 趋势×财务象限：**G**（新股/因子未满，仅财务维度 fundamental_score={fs_s}；"
            f"趋势分待数据）"
        )
    tail = f"{desc}" if desc else str(h.get("quadrant_label", ""))
    line = f"- 趋势×财务象限：**{q}**（{tail}；fundamental_score={fs_s}）"
    if h.get("turnaround"):
        from build_trend_fundamental_matrix import TURNAROUND_DESC

        line += f"\n  - 🌀 **L 标记**：{TURNAROUND_DESC}"
    return line


def assign_pos_stage(h: dict) -> str:
    """根据 ret_60d、bias_ma20、score_pullback_20 粗分价格位置；缺失字段默认趋势中段。"""
    ret60 = _f(h.get("ret_60d"))
    bias = _f(h.get("bias_ma20"))
    pull = _f(h.get("score_pullback_20"))

    if ret60 is not None:
        if ret60 >= EXTREME_RET_60D:
            return "high_zone"
        if ret60 >= HIGH_RET_60D and bias is not None and bias > HIGH_BIAS_MA20_POS:
            return "high_zone"

    in_bias_band = bias is not None and PULLBACK_BIAS_LOW <= bias <= PULLBACK_BIAS_HIGH
    if in_bias_band and ret60 is not None and ret60 >= PULLBACK_RET_60D_MIN:
        return "pullback_zone"
    if pull is not None and pull >= PULLBACK_SCORE_MIN:
        return "pullback_zone"

    return "mid_trend_zone"


def build_score_group_map(all_df: pd.DataFrame | None) -> dict[str, str]:
    """按主分 score_v4 绝对阈值映射为 legacy high/mid/low。"""
    if all_df is None or all_df.empty or PRIMARY_SCORE_COL not in all_df.columns:
        return {}
    out: dict[str, str] = {}
    for _, row in all_df.iterrows():
        code = str(row.get("ts_code", ""))
        band = v3_score_band(_f(row.get(PRIMARY_SCORE_COL)))
        if band:
            out[code] = V3_BAND_TO_LEGACY_GROUP[band]
    return out


def attach_score_and_position(h: dict, score_group_map: dict[str, str]) -> dict:
    h["pos_stage"] = assign_pos_stage(h)
    sv3 = _f(h.get(PRIMARY_SCORE_COL))
    band = v3_score_band(sv3)
    h["v3_band"] = band or "mid"
    h["score_group"] = (
        V3_BAND_TO_LEGACY_GROUP.get(band, "mid")
        if band
        else score_group_map.get(h["ts_code"], "mid")
    )
    return h


def format_score_pos_line(h: dict) -> str:
    band = h.get("v3_band") or "—"
    band_cn = V3_BAND_CN.get(band, band)
    ps = h.get("pos_stage", "—")
    ps_cn = POS_STAGE_CN.get(ps, ps)
    sv3 = _f(h.get(PRIMARY_SCORE_COL))
    sv3_s = f"{sv3:.3f}" if sv3 is not None else "—"
    pool = classify_pool(h["ts_code"])
    guide = score_to_guide(sv3, pool=pool, ts_code=h["ts_code"]) if sv3 is not None else None
    act = ACTION_LABEL_CN.get(guide.action, "—") if guide else "—"
    return f"- V3：**{act}**（{band_cn}）× **{ps_cn}**（score_v4={sv3_s}）"




def load_ollama_json() -> dict:
    """读取本地 LLM 复核输出。

    2026-09-03 修正：原 `except: return {}` 静默返回空 dict。
    下游 `ollama.get(...)` 拿到空字典后一律走"无内容"分支，
    报告看起来像"LLM 复核未启用"，实为文件损坏。补显式告警。
    """
    if not INPUT_OLLAMA_JSON.exists():
        return {}
    try:
        return json.loads(INPUT_OLLAMA_JSON.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        print(
            f"[plan] ⚠️ LLM 复核输出解析失败（{type(exc).__name__}: {exc}）"
            f"→ {INPUT_OLLAMA_JSON}，复核结论缺失（不等于『无需复核』）"
        )
        return {}


def load_watch_list(ollama: dict) -> list[str]:
    codes = list(ollama.get("watch_list") or [])
    if codes:
        return codes
    if not INPUT_OLLAMA_MD.exists():
        return codes
    text = INPUT_OLLAMA_MD.read_text(encoding="utf-8")
    m = re.search(r"### 高优先关注\s*\n(.*?)(?=\n### |\n## )", text, re.S)
    if not m:
        return codes
    for line in m.group(1).splitlines():
        hit = re.match(r"[-*]\s*(\d{6}\.[A-Z]{2})", line.strip())
        if hit:
            codes.append(hit.group(1))
    return list(dict.fromkeys(codes))



def compute_pool_ret_quantiles(all_df: pd.DataFrame | None) -> dict[str, float | None]:
    if all_df is None or all_df.empty:
        return {"ret60_q75": None, "ret20_q50": None}
    elig = all_df
    if "score_eligible_new" in all_df.columns:
        elig = all_df[all_df["score_eligible_new"].astype(str).str.lower() == "true"]
    if elig.empty:
        elig = all_df
    r60 = (
        pd.to_numeric(elig["ret_60d"], errors="coerce")
        if "ret_60d" in elig.columns
        else pd.Series(dtype=float, index=elig.index)
    )
    r20 = (
        pd.to_numeric(elig["ret_20d"], errors="coerce")
        if "ret_20d" in elig.columns
        else pd.Series(dtype=float, index=elig.index)
    )
    return {
        "ret60_q75": float(r60.quantile(0.75)) if r60.notna().sum() >= 5 else None,
        "ret20_q50": float(r20.quantile(0.50)) if r20.notna().sum() >= 5 else None,
    }


def load_paper_daily_df() -> pd.DataFrame:
    """读取纸面交易日志（供记忆纪律 / 弱势 regime 判定使用）。

    2026-09-03 修正：原 `except Exception: return pd.DataFrame()` 静默返回空表。
    空表会让下游的「记忆系统纪律」与「弱势 regime 过滤」**静默跳过**，
    报告照常输出，看起来像"近期无推荐记录"，实为文件读不了。补显式告警。
    """
    if not INPUT_PAPER_DAILY.exists():
        print(f"[plan] ⚠️ 纸面日志不存在：{INPUT_PAPER_DAILY} → 记忆纪律检查未生效")
        return pd.DataFrame()
    try:
        df = pd.read_csv(INPUT_PAPER_DAILY, encoding="utf-8-sig")
        if "reco_date" in df.columns:
            df["reco_date"] = pd.to_datetime(df["reco_date"])
        return df
    except Exception as exc:
        print(
            f"[plan] ⚠️ 纸面日志读取失败（{type(exc).__name__}: {exc}）→ {INPUT_PAPER_DAILY}\n"
            f"       记忆纪律与弱势 regime 过滤**未生效**，不代表无推荐记录"
        )
        return pd.DataFrame()


def enrich_holding(
    h: dict,
    all_df: pd.DataFrame | None,
    quadrant_lookup: dict[str, dict] | None = None,
) -> dict:
    out = dict(h)
    code = out["ts_code"]
    if not out.get("name"):
        out["name"] = STOCK_NAME_MAP.get(code, "") or ""

    row = None
    if all_df is not None and "ts_code" in all_df.columns:
        sub = all_df[all_df["ts_code"] == code]
        if not sub.empty:
            row = sub.iloc[0]

    if row is not None:
        close = _f(row.get("close"))
        if out.get("last_price") is None and close is not None:
            out["last_price"] = close
        for col in [
            "score_v2",
            PRIMARY_SCORE_COL,
            "ret_60d",
            "ret_20d",
            "bias_ma20",
            "vol_20d",
            "vol_60d",
            "vol_factor",
            "score_pullback_20",
            "score_trend_60",
            "score_eligible_new",
            "rank_today_v2",
            "fundamental_score_v3",
            "fundamental_score",
        ]:
            if col in row.index:
                out[col] = _f(row[col]) if col != "score_eligible_new" else row.get(col)
        out["signal_found"] = True
        out["signal_trade_date"] = str(row.get("trade_date", ""))[:10]
    else:
        out["signal_found"] = False
        out["signal_trade_date"] = ""

    cost = _f(out.get("cost_price"))
    last = _f(out.get("last_price"))
    if out.get("pnl_pct") is None and cost and last and cost > 0:
        # 与 holdings.json 全局约定一致：存百分数
        out["pnl_pct"] = (last - cost) / cost * 100

    pct = _f(out.get("position_pct"))
    if out.get("role") == "unknown" or not out.get("role"):
        if pct is not None and pct >= CORE_POSITION_PCT:
            out["role"] = "核心仓"
        elif pct is not None and pct >= 10:
            out["role"] = "交易仓"
        else:
            out["role"] = "观察仓"

    if quadrant_lookup is not None:
        attach_quadrant(out, quadrant_lookup)

    # A/美股映射（audit-only；失败不阻断计划）
    try:
        from us_peer_stats import peer_snapshot

        snap = peer_snapshot(code, ensure_cache=False)
        out["us_top"] = snap.get("top_us")
        out["us_top_name"] = snap.get("top_us_name")
        out["us_relation"] = snap.get("top_relation")
        out["us_rs_5d"] = snap.get("rs_5d")
        out["us_rs_20d"] = snap.get("rs_20d")
        out["us_corr_20d"] = snap.get("corr_20d")
        out["us_corr_60d"] = snap.get("corr_60d")
        out["us_beta"] = snap.get("beta_us")
        out["us_theme_ids"] = snap.get("theme_ids") or []
        out["us_peer_snap"] = snap
    except Exception as exc:
        out["us_peer_error"] = f"{type(exc).__name__}: {exc}"

    return out


def infer_vol_factor(h: dict) -> float | None:
    vf = _f(h.get("vol_factor"))
    if vf is not None:
        return vf
    v20, v60 = _f(h.get("vol_20d")), _f(h.get("vol_60d"))
    if v20 is not None and v60 is not None:
        return (v20 + v60) / 2
    return v20 if v20 is not None else v60


def technical_exit_signals(h: dict) -> tuple[list[str], str]:
    """纯价格/波动结构信号（不含 v2 因子链）。"""
    signals: list[str] = []
    severity = "none"

    bias = _f(h.get("bias_ma20"))
    vf = infer_vol_factor(h)
    pnl = _norm_holdings_pct(_f(h.get("pnl_pct")))

    def bump(level: str) -> None:
        nonlocal severity
        order = {"none": 0, "moderate": 1, "strong": 2}
        if order.get(level, 0) > order.get(severity, 0):
            severity = level

    if bias is not None and bias >= BIAS_EXTREME:
        signals.append(f"乖离过热：bias_ma20={bias:+.1%}，远离 MA20 上方")
        bump("strong")
    elif bias is not None and bias > BIAS_HIGH:
        signals.append(f"乖离偏高：bias_ma20={bias:+.1%}")
        bump("moderate")

    if bias is not None and bias <= BIAS_DEEP_BELOW_MA20:
        signals.append(f"深度跌破 MA20：bias_ma20={bias:+.1%}，均线支撑结构破坏")
        bump("strong")

    if vf is not None and vf > VOL_FACTOR_HIGH:
        signals.append(f"波动放大：vol_factor={vf:.3f}")
        bump("moderate")
        if vf > 0.85:
            bump("strong")

    if pnl is not None and pnl > 0.25 and bias is not None and bias > BIAS_HIGH:
        signals.append(f"浮盈 {_fmt_pct(pnl)} 叠加乖离偏高，宜保护利润")
        bump("moderate")

    if (
        bias is not None
        and bias > BIAS_HIGH
        and vf is not None
        and vf > VOL_FACTOR_HIGH
    ):
        if not any("组合" in s for s in signals):
            signals.append("乖离偏高且波动放大（组合技术风险）")
        bump("strong")

    return signals, severity


def score_quality(h: dict) -> tuple[int, list[str]]:
    pts = 0
    notes: list[str] = []
    sv3 = _f(h.get(PRIMARY_SCORE_COL))
    bias = _f(h.get("bias_ma20"))
    vf = infer_vol_factor(h)

    if sv3 is not None and sv3 > 0.50:
        pts += 2
        notes.append("score_v4 强区")
    elif sv3 is not None and sv3 > 0.20:
        pts += 1
        notes.append("score_v4 中强区")
    if bias is not None and PULLBACK_COMFORT_LO <= bias <= PULLBACK_COMFORT_HI:
        pts += 1
        notes.append("贴近 MA20 舒适区")
    if vf is not None and vf <= 0.65:
        pts += 1
        notes.append("波动未极端")
    return pts, notes


def _infer_role(h: dict, qual_n: int) -> str:
    sv3 = _f(h.get(PRIMARY_SCORE_COL))
    pool = classify_pool(h["ts_code"])
    if pool == PoolKind.CORE:
        return "核心仓"
    if sv3 is not None and sv3 > 0.50:
        return "交易仓"
    if qual_n >= 2:
        return "交易仓"
    return "观察仓"


def advise_one(
    h: dict,
    ollama: dict,
    watch_list: list[str],
    *,
    pool_stats: dict[str, float | None] | None = None,
) -> dict:
    code = h["ts_code"]
    in_watch = code in watch_list
    pos = _f(h.get("position_pct")) or 0
    bias = _f(h.get("bias_ma20"))
    vf = infer_vol_factor(h)
    pnl = _norm_holdings_pct(_f(h.get("pnl_pct")))
    sv3 = _f(h.get(PRIMARY_SCORE_COL))
    pool = classify_pool(code)

    if not h.get("signal_found") or sv3 is None:
        return {
            "status": "观察为主",
            "role": "观察仓",
            "held_action": "不动",
            "allow_add": "否",
            "reasons": [
                "数据缺失或无 score_v4，无法给出 V4 操作建议。",
                f"仓位占比约 {pos:.1f}%（仅供参考）。",
            ],
            "risks": ["待补齐 score_v4 后再评估。"],
            "watch_points": ["盘中以关键均线与量能为准。"],
            "tech_signals": [],
            "v3_action": "",
        }

    guide = score_to_guide(sv3, pool=pool, ts_code=code)
    prev = _f(h.get("score_v3_prev"))
    delta = score_delta_guide(prev, sv3, pool=pool)
    dist_flag = bool(h.get("distribution_flag"))
    crowd_flag = bool(h.get("crowding_flag"))
    ps = pool_stats or {}
    inertia_flags = inertia_chase_flags(
        h,
        pool_ret60_q75=ps.get("ret60_q75"),
        pool_ret20_q50=ps.get("ret20_q50"),
    )
    if dist_flag and "distribution_flag" not in inertia_flags:
        inertia_flags.append("distribution_flag")
    inertia_notes = format_inertia_chase_notes(inertia_flags)
    paper_watch = paper_negative_watch_note(code)

    status, held_action, allow_add, v3_notes, defensive_lot = guide_to_position_advice(
        guide,
        delta=delta,
        distribution_flag=dist_flag,
        crowding_flag=crowd_flag,
    )

    exit_signals, severity = technical_exit_signals(h)
    qual_n, qual_notes = score_quality(h)
    role = _infer_role(h, qual_n)

    reasons = list(v3_notes)
    reasons.append(f"score_v4={sv3:.3f}；{ACTION_LABEL_CN.get(guide.action, '')}")
    if bias is not None:
        reasons.append(f"bias_ma20={bias:.3f}")
    if vf is not None:
        reasons.append(f"vol_factor={vf:.3f}")
    if pnl is not None:
        reasons.append(f"浮盈浮亏={_fmt_pct(pnl)}")
    reasons.append(f"仓位占比约 {pos:.1f}%")
    if qual_notes:
        reasons.append("；".join(qual_notes[:2]))
    if in_watch:
        reasons.append("列入 Ollama 高优先关注")
    for note in inertia_notes:
        reasons.append(note)
    if paper_watch:
        reasons.append(paper_watch)

    if paper_watch or "high_ret_60_inertia" in inertia_flags or "bias_chase_risk" in inertia_flags:
        allow_add = "否"
        if pool == PoolKind.TRADE and guide.action not in (V3Action.FORBID_BUY,):
            status = "观察为主"
            if held_action in ("可加满", "保持"):
                held_action = "停止加仓"

    if code in PAPER_NEGATIVE_WATCH_CODES:
        if status in ("继续持有", "防守持有"):
            status = "观察为主"
        if held_action in ("可加满", "保持"):
            held_action = "轻微可减" if pool == PoolKind.CORE else "停止加仓"
        allow_add = "否"

    critical = any(
        kw in s for s in exit_signals for kw in ("深度跌破", "过热", "组合技术")
    )
    if critical:
        if guide.pool == PoolKind.TRADE:
            status = "若走弱则退出"
            held_action = "减仓"
            allow_add = "否"
        else:
            status = "防守持有"
            held_action = "轻微可减"
            defensive_lot = True
            allow_add = "否"
    for sig in exit_signals[:2]:
        reasons.append(f"结构信号：{sig}")

    if code in (ollama.get("aggressive_list") or []) and exit_signals:
        allow_add = "否"

    w = _f(h.get("weight_pct")) or _f(h.get("position_pct")) or 0.0
    if w <= 0:
        w = _weight_pct_by_code().get(code, 0.0)
    if w > WEIGHT_CAP_PCT:
        allow_add = f"否（单票{w:.1f}%>{WEIGHT_CAP_PCT:.0f}%，不加）"

    risks = list(exit_signals[:2]) if exit_signals else [guide.note]
    for note in inertia_notes[:2]:
        if note not in risks:
            risks.append(note)
    if paper_watch and paper_watch not in risks:
        risks.append(paper_watch)
    watch_points = []
    if bias is not None:
        watch_points.append(f"观察 bias_ma20 是否回到 ±2% 附近（当前 {bias:.3f}）")
    if delta not in ("维持", "数据不足", "无分"):
        watch_points.append(delta)
    if "bias_chase_risk" in inertia_flags:
        watch_points.append("勿追价：等回踩 MA20 或缩量整理")
    if paper_watch:
        watch_points.append("paper 负贡献观察：优先观察/降级")
    if not watch_points:
        watch_points.append("关注量能与 20 日线支撑")
    watch_points = watch_points[:2]

    if defensive_lot:
        held_action = lot_aware_defensive_action_phrase(
            code, int(h.get("shares") or 0), held_action, status
        )
    else:
        held_action = lot_aware_action_phrase(
            code, int(h.get("shares") or 0), held_action, status
        )

    return {
        "status": status,
        "role": role,
        "held_action": held_action,
        "allow_add": allow_add,
        "reasons": reasons,
        "risks": risks,
        "watch_points": watch_points,
        "tech_signals": exit_signals,
        "v3_action": ACTION_LABEL_CN.get(guide.action, guide.action.value),
    }


def build_candidates(
    holdings: list[dict],
    all_df: pd.DataFrame | None,
    watch_list: list[str],
    ollama: dict,
    quadrant_lookup: dict[str, dict] | None = None,
    score_group_map: dict[str, str] | None = None,
) -> list[dict]:
    held = {h["ts_code"] for h in holdings}
    out: list[dict] = []

    for code in watch_list:
        if code in held or len(out) >= 3:
            continue
        name = STOCK_NAME_MAP.get(code, "")
        row = None
        if all_df is not None:
            sub = all_df[all_df["ts_code"] == code]
            if not sub.empty:
                row = sub.iloc[0]
        if row is None:
            continue
        h = enrich_holding({"ts_code": code, "name": name}, all_df, quadrant_lookup)
        if score_group_map is not None:
            attach_score_and_position(h, score_group_map)
        if (_f(h.get(PRIMARY_SCORE_COL)) or 0) <= 0.20:
            continue
        exit_signals, sev = technical_exit_signals(h)
        risk_n = len(exit_signals)
        qual_n, _ = score_quality(h)
        if risk_n >= 2:
            suggest = "观察不动"
        elif h.get("score_group") == "mid" and h.get("pos_stage") == "pullback_zone":
            suggest = "小仓试错"
        elif qual_n >= 3:
            suggest = "等待回踩"
        else:
            suggest = "可小仓试错"
        level = "优先" if len(out) == 0 else "次优先"
        bias = _f(h.get("bias_ma20"))
        trend = _f(h.get("score_trend_60"))
        pb = pullback_reference(_f(h.get("last_price") or _f(row.get("close"))), bias)
        reason = f"高优先关注；score_v4={_f(h.get(PRIMARY_SCORE_COL)):.3f}，bias_ma20={_f(bias):.3f}"
        out.append(
            {
                "ts_code": code,
                "name": h.get("name") or name,
                "level": level,
                "suggest": suggest,
                "reason": reason,
                "pullback": pb["hint"],
                "quadrant": h.get("quadrant", "—"),
                "quadrant_label": h.get("quadrant_label", "—"),
                "quadrant_desc": h.get("quadrant_desc", ""),
            }
        )

    if all_df is not None and len(out) < 3 and PRIMARY_SCORE_COL in all_df.columns:
        pool = all_df[all_df["score_eligible_new"].astype(str).str.lower() == "true"].copy()
        pool = pool[~pool["ts_code"].isin(held)]
        pool = pool[~pool["ts_code"].isin([c["ts_code"] for c in out])]
        pool = pool.sort_values(PRIMARY_SCORE_COL, ascending=False)
        for _, row in pool.head(3 - len(out)).iterrows():
            code = row["ts_code"]
            if code in watch_list:
                continue
            h = enrich_holding(
                {"ts_code": code, "name": row.get("name", "")},
                all_df,
                quadrant_lookup,
            )
            if score_group_map is not None:
                attach_score_and_position(h, score_group_map)
            if (_f(h.get(PRIMARY_SCORE_COL)) or 0) <= 0.20:
                continue
            bias2 = _f(h.get("bias_ma20"))
            pb2 = pullback_reference(_f(h.get("last_price")), bias2)
            out.append(
                {
                    "ts_code": code,
                    "name": h.get("name", ""),
                    "level": "次优先",
                    "suggest": "等待回踩",
                    "reason": f"score_v4={_f(row.get(PRIMARY_SCORE_COL)):.3f} 较高但未持仓，宜等回踩确认",
                    "pullback": pb2["hint"],
                    "quadrant": h.get("quadrant", "—"),
                    "quadrant_label": h.get("quadrant_label", "—"),
                    "quadrant_desc": h.get("quadrant_desc", ""),
                }
            )
            if len(out) >= 3:
                break

    return out[:3]


def portfolio_overview(
    holdings: list[dict],
    ollama: dict,
    pnl: dict | None = None,
    signal_date: str = "",
    *,
    paper_df: pd.DataFrame | None = None,
) -> dict:
    summary = ollama.get("overall_summary") or ""
    pg = summarize_portfolio(holdings, score_key=PRIMARY_SCORE_COL, weight_key="position_pct")

    if pg is not None:
        if pg.weighted_score < 0.35:
            tone, stance = "偏防守", "局部减仓"
        elif pg.weighted_score >= 0.50:
            tone, stance = "偏进攻", "偏进攻观察"
        else:
            tone, stance = "攻守均衡", "继续持有为主"
        try:
            from execution_prefs import full_position_preference

            full_pref = full_position_preference()
        except Exception:
            full_pref = False
        execution_note = (
            f"执行偏好=满仓（{pg.target_exposure:.0%} 仅为研究侧风险建议，不自动降仓）"
            if full_pref
            else f"目标总仓约 {pg.target_exposure:.0%}"
        )
        regime_label = str(pg.regime).replace("目标总仓", "研究侧风险建议")
        v3_line = (
            f"V3 组合加权 score_v4={pg.weighted_score:.3f}；{regime_label}；"
            f"{execution_note}。"
        )
    else:
        tone, stance = "攻守均衡", "继续持有为主"
        v3_line = "V3 组合评分数据不足，以单票 V3 指引为准。"

    lines = [
        f"组合共 {len(holdings)} 只持仓，合计仓位约 {sum(_f(h.get('position_pct')) or 0 for h in holdings):.1f}%。",
    ]
    if pnl:
        lines.extend(format_pnl_overview_lines(pnl, signal_date))
    lines.extend([v3_line, f"整体风格更偏{tone}；明日操作建议基调：{stance}。"])
    weak = weak_week_regime_from_paper(paper_df if paper_df is not None else load_paper_daily_df())
    if weak:
        lines.append(weak.get("hint", "近周 paper 5日偏弱，宜控仓"))
    crisis = get_defcon(as_of=signal_date or None)
    if crisis.active:
        try:
            from execution_prefs import full_position_preference

            full_pref = full_position_preference()
        except Exception:
            full_pref = False
        if full_pref:
            tone, stance = "危机防守", "风险提示 · 满仓偏好（不强制降仓）"
            lines.insert(
                0,
                f"**{crisis.level} 广度危机**：{crisis.ops_stance}；"
                f"风险参考上限 **≤{crisis.exposure_cap:.0%}**，仅约束新增仓；"
                "满仓是既定偏好，不自动判违规、不自动卖出。",
            )
        else:
            tone, stance = "危机防守", f"降仓至≤{crisis.exposure_cap:.0%} · 只减不加"
            lines.insert(
                0,
                f"**{crisis.level} 广度危机**：{crisis.ops_stance}；"
                f"目标总仓 **≤{crisis.exposure_cap:.0%}**（覆盖年线满仓与 V3 进攻）。",
            )
        lines.append(crisis.position_advice)
        lines.append("心态：先活下来，不预测底、不摊平、不盘中情绪加仓。")
    if summary:
        lines.append(f"（参考 Ollama 总评：{summary}）")
    return {
        "lines": lines,
        "stance": stance,
        "tone": tone,
        "pnl": pnl,
        "portfolio_guide": pg,
        "crisis": crisis,
    }



def format_us_peer_lines(h: dict) -> list[str]:
    """持仓建议里的美股映射/相关性小节。"""
    snap = h.get("us_peer_snap")
    if isinstance(snap, dict) and snap.get("top_us"):
        try:
            from us_peer_stats import format_peer_lines

            return format_peer_lines(snap, prefix="- ")
        except Exception as exc:
            logging.warning("[SILENT-FAIL] us_peer 行格式化失败，回退本地 us_top: %s", exc)
            pass
    if h.get("us_top"):
        def pct(x):
            return "—" if x is None else f"{float(x) * 100:+.2f}%"

        def corr(x):
            return "—" if x is None else f"{float(x):+.2f}"

        themes = ",".join(h.get("us_theme_ids") or []) or "—"
        return [
            f"- 美股主锚：**{h.get('us_top')}**（{h.get('us_top_name') or '—'}，{h.get('us_relation') or '—'}）",
            f"- 相对强弱 RS5/RS20：{pct(h.get('us_rs_5d'))} / {pct(h.get('us_rs_20d'))}",
            f"- 走势相关 corr20/corr60：{corr(h.get('us_corr_20d'))} / {corr(h.get('us_corr_60d'))}（β={corr(h.get('us_beta'))}）",
            f"- 主题：{themes}",
            "- 口径：audit-only，不改主分 score_v4",
        ]
    if h.get("us_peer_error"):
        return [f"- 美股映射：读取失败（{h.get('us_peer_error')}）"]
    return ["- 美股映射：暂无主锚"]


def render_holding_section(h: dict, advice: dict) -> str:
    name = h.get("name") or "—"
    cost = _f(h.get("cost_price"))
    last = _f(h.get("last_price"))
    shares = int(h.get("shares") or 0)
    pnl_pct = _norm_holdings_pct(_f(h.get("pnl_pct")))
    pnl_amt = None
    if cost and last and shares:
        pnl_amt = (last - cost) * shares
    lines = [
        f"### {h['ts_code']} {name}",
    ]
    if cost and shares:
        pnl_line = (
            f"- 持仓盈亏：成本 {_fmt_num(cost, 3)} × {shares} 股"
            f" → 现价 {_fmt_num(last, 3) if last is not None else '—'}"
        )
        if pnl_amt is not None and pnl_pct is not None:
            pnl_line += f"，浮动 {_fmt_money(pnl_amt)}（{_fmt_pct(pnl_pct)}）"
        lines.append(pnl_line)
    cta = h.get("cta_best_strategy")
    cta_sharpe = h.get("cta_sharpe")
    lines.extend(
        [
            format_quadrant_line(h),
            format_score_pos_line(h),
        ]
    )
    lines.append("- 美股映射与走势相关性：")
    for ln in format_us_peer_lines(h):
        lines.append("  " + ln)
    if cta:
        extra = f"- VeighNa 样本内最优 CTA：**{cta}**"
        if cta_sharpe is not None:
            extra += f"（Sharpe {cta_sharpe:.2f}）"
        lines.append(extra)
    lines.extend(
        [
            f"- 当前状态：{advice['status']}",
            f"- 当前角色：{advice['role']}",
            "- 建议动作：",
            f"  - 已持仓操作：{advice['held_action']}",
            f"  - 是否允许明日继续加仓：{advice['allow_add']}",
            "- 主要理由：",
        ]
    )
    for r in advice["reasons"]:
        lines.append(f"  - {r}")
    if not h.get("signal_found"):
        lines.append("  - **数据缺失，无法完整评估**（signal_demo_all.csv 中无该标的）")
    lines.append("- 风险提醒：")
    for r in advice["risks"]:
        lines.append(f"  - {r}")
    from holdings_trade_levels import format_levels_lines

    lines.append("- 止盈止损与价位：")
    for ln in format_levels_lines(h):
        lines.append("  " + ln if ln.startswith("-") else "  - " + ln)
    lines.append("- 明日观察点：")
    for w in advice["watch_points"]:
        lines.append(f"  - {w}")
    return "\n".join(lines)


def build_discipline(holdings: list[dict], advices: list[dict], ollama: dict) -> list[str]:
    tips = [
        "持仓操作建议以 score_v4 + v3_action_guide 为准；score_v2 因子链不再驱动减仓。",
        "核心池弱区（score_v3≤0.20）仅轻微可减，不轻易清零。",
        "交易池禁止区（score_v3≤0.20）按风控逐步退出，禁止新开。",
        "强区（score_v3>0.50）核心池可加满；交易池仍受单票仓位与持有期约束。",
    ]
    tips.extend(list(ollama.get("tomorrow_focus") or [])[:1])
    high_bias = [
        h["ts_code"]
        for h in holdings
        if (_f(h.get("bias_ma20")) or 0) > BIAS_HIGH
    ]
    if high_bias:
        tips.append(
            f"乖离偏大（{', '.join(high_bias)}）不追涨；深度跌破 MA20 再考虑结构减仓。"
        )
    paper_watch_held = [
        h["ts_code"] for h in holdings if h.get("ts_code") in PAPER_NEGATIVE_WATCH_CODES
    ]
    if paper_watch_held:
        tips.append(
            "paper 负贡献观察名单（"
            + ", ".join(paper_watch_held)
            + "）：宜观察/降级，不追价；603629 利通电子为典型反复误选。"
        )
    from feedback.reco_memory import load_memory

    mem = load_memory()
    for extra in (mem.get("adjustments") or {}).get("discipline_extras") or []:
        if extra and extra not in tips:
            tips.append(extra)
    return tips[:7]


def _attach_cta_meta(holdings: list[dict], cta_lookup: dict[str, dict]) -> None:
    for h in holdings:
        row = cta_lookup.get(str(h["ts_code"]).strip().upper())
        if not row:
            continue
        h["cta_best_strategy"] = row.get("best_strategy")
        sh = row.get("sharpe_ratio")
        h["cta_sharpe"] = float(sh) if sh is not None and pd.notna(sh) else None


def generate_markdown(
    holdings: list[dict],
    advices: list[dict],
    overview: dict,
    candidates: list[dict],
    discipline: list[str],
    signal_date: str,
    pnl: dict | None = None,
) -> str:
    parts = [
        "# 明日持仓操作建议",
        f"日期：{PLAN_DATE}",
        "",
        f"> 信号数据交易日：{signal_date or '—'}；总资金参考：{TOTAL_CAPITAL:,} 元。旁路建议，不构成交易指令。",
        "",
        "## 组合总览",
    ]
    for line in overview["lines"]:
        parts.append(f"- {line}")
    parts.append("")
    if pnl and pnl.get("rows"):
        parts.append("## 持仓盈亏明细")
        parts.append("")
        parts.append(format_pnl_table_markdown(pnl))
        parts.append("")
    parts.append("## 持仓逐只建议")
    parts.append("")
    for h, adv in zip(holdings, advices):
        parts.append(render_holding_section(h, adv))
        parts.append("")

    parts.append(
        "> **回踩口径（与 v2 评分一致）**：`bias_ma20 = 收盘价/MA20 - 1`；"
        f"舒适区为 bias 落在 ±{V2_PULLBACK_HALF_WIDTH * 100:.0f}% 内，即收盘价在 MA20 的 ±{V2_PULLBACK_HALF_WIDTH * 100:.0f}% 价格带。"
    )
    parts.append("")
    parts.append("## 未持仓候选（最多 3 只）")
    if not candidates:
        parts.append("- 暂无（高优先关注均已持仓或数据不足）")
    else:
        for c in candidates:
            q = c.get("quadrant", "—")
            qd = c.get("quadrant_desc") or c.get("quadrant_label", "")
            parts.append(
                f"- {c['ts_code']} {c['name']}：象限 **{q}**（{qd}）；"
                f"候选级别 {c['level']}；建议 {c['suggest']}；{c['reason']}"
            )
            if c.get("pullback"):
                parts.append(f"  - 回踩参考：{c['pullback']}")
    parts.append("")
    parts.append("## 明日纪律")
    for t in discipline:
        parts.append(f"- {t}")
    parts.append("")
    return "\n".join(parts)


def append_ipo_watch_section(md: str) -> str:
    try:
        from daily_ipo_watch_logger import load_summary_latest, format_position_section
        held = {h['ts_code'] for h in HOLDINGS}
        extra = format_position_section(load_summary_latest(), held)
        if extra:
            return md.rstrip() + "\n\n" + extra
    except Exception as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原 `except Exception: pass` 静默。
        # 失败 = IPO 观察段**静默从报告里消失**，读者根本不知道这里本该有一节。
        print(f"[action_plan] ⚠️ 新股观察段生成失败（{type(exc).__name__}: {exc}）"
              f"→ 报告中**没有** IPO 观察一节（不是『今日无新股』，是生成失败）")
    return md


def main() -> None:
    print("generate_position_action_plan.py")
    try:
        from trend_fund_pipeline import ensure_trend_fund_matrix

        ensure_trend_fund_matrix(strict=True)
    except Exception as exc:
        print(f"warning: 象限矩阵 ensure 失败，将用已有/现场推算: {exc}")
    all_df = load_signal_all()
    quadrant_lookup = load_quadrant_lookup()
    ollama = load_ollama_json()
    watch_list = load_watch_list(ollama)

    signal_date = ""
    if all_df is not None and "trade_date" in all_df.columns:
        signal_date = pd.to_datetime(all_df["trade_date"], errors="coerce").max().strftime("%Y-%m-%d")

    score_group_map = build_score_group_map(all_df)
    pool_stats = compute_pool_ret_quantiles(all_df)
    paper_df = load_paper_daily_df()
    cta_lookup = load_cta_lookup()
    overlay_lookup = load_action_overlay_lookup(signal_date)
    holdings = [
        attach_action_overlay(
            attach_score_and_position(enrich_holding(h, all_df, quadrant_lookup), score_group_map),
            overlay_lookup,
        )
        for h in load_holdings()
    ]
    _attach_cta_meta(holdings, cta_lookup)
    from holdings_trade_levels import compute_trade_levels

    for h in holdings:
        h["trade_levels"] = compute_trade_levels(h)
    from feedback.reco_memory import load_memory

    mem_adj = (load_memory() or {}).get("adjustments") or {}
    strict_gate = mem_adj.get("new_position_gate") == "strict"
    advices = [advise_one(h, ollama, watch_list, pool_stats=pool_stats) for h in holdings]
    if strict_gate:
        for adv in advices:
            if adv.get("allow_add") in ("是", "仅限小仓试错"):
                adv["allow_add"] = "否（记忆系统：近窗口推荐胜率偏弱）"
    pnl = compute_holdings_pnl(holdings)
    overview = portfolio_overview(holdings, ollama, pnl=pnl, signal_date=signal_date, paper_df=paper_df)
    candidates = build_candidates(
        holdings, all_df, watch_list, ollama, quadrant_lookup, score_group_map
    )
    discipline = build_discipline(holdings, advices, ollama)


    crisis = overview.get("crisis") or detect_market_crisis(as_of=signal_date or None)
    # 补充持仓当日涨跌（signal 未必带 ret_1d）
    ret1_map = {}
    try:
        px = pd.read_csv("./data/input_data.csv", parse_dates=["trade_date"])
        px = px.sort_values(["ts_code", "trade_date"])
        px["ret_1d"] = px.groupby("ts_code")["close"].pct_change()
        asof = pd.to_datetime(signal_date) if signal_date else px["trade_date"].max()
        day = px[px["trade_date"] == asof]
        ret1_map = dict(zip(day["ts_code"], day["ret_1d"]))
    except Exception:
        ret1_map = {}
    holdings_rows = []
    for h in holdings:
        pct = _f(h.get("ret_1d"))
        if pct is None:
            pct = _f(ret1_map.get(h.get("ts_code")))
        pnl_pct = _norm_holdings_pct(_f(h.get("pnl_pct")))
        score = _f(h.get(PRIMARY_SCORE_COL))
        pnl_for_suggest = pnl_pct
        action = suggest_holding_crisis_action(
            pct_1d=pct,
            pnl_pct=pnl_for_suggest,
            score_v4=score,
            name=str(h.get("name") or ""),
        )
        holdings_rows.append(
            {
                "ts_code": h.get("ts_code"),
                "name": h.get("name"),
                "pct_s": f"{pct * 100:+.2f}%" if pct is not None else "—",
                "pnl_s": (
                    f"{pnl_pct * 100:+.2f}%" if pnl_pct is not None else "—"
                ),
                "action": action,
            }
        )
    if crisis.active:
        for adv in advices:
            adv["allow_add"] = "否（广度危机）"
    # P0 硬闸门：Guardian/择时 → 禁摊平；禁新建候选
    # Caller: generate_position_action_plan.main；Reads: defense_hard_gates（无新数据文件）
    hard_note = ""
    try:
        from defense_hard_gates import evaluate_hard_gates

        hard = evaluate_hard_gates(signal_date)
        risk_cap = getattr(hard, "risk_reference_cap", None)
        if getattr(hard, "full_position_preference", False):
            cap_text = (
                f"风险参考≤{risk_cap:.0%} · 强制权益顶=无（满仓偏好）"
                if isinstance(risk_cap, (int, float))
                else "强制权益顶=无（满仓偏好）"
            )
        else:
            cap_text = f"权益顶≤{hard.equity_cap:.0%}"
        hard_note = (
            f"硬闸门已接入：Guardian={hard.guardian_traffic} · 择时={hard.timing_verdict} · "
            f"禁新建={hard.block_new_buys} · 禁摊平={hard.block_add_elastic} · "
            f"{cap_text}"
        )
        if hard.block_add_elastic:
            for adv in advices:
                if adv.get("allow_add") in ("是", "仅限小仓试错") or str(
                    adv.get("allow_add", "")
                ).startswith("是"):
                    adv["allow_add"] = (
                        f"否（硬闸门|{hard.guardian_traffic}/{hard.timing_verdict}）"
                    )
                ha = str(adv.get("held_action") or "")
                if ("加" in ha) and ("停止" not in ha) and ("禁止" not in ha):
                    adv["held_action"] = "停止加仓"
        if hard.block_new_buys and candidates:
            for c in candidates:
                c["suggest"] = f"禁止新建（硬闸门|{hard.guardian_traffic}/{hard.timing_verdict}）"
                c["level"] = "阻断"
    except Exception as e:
        hard_note = f"硬闸门暂不可用|{e}"
    md = generate_markdown(
        holdings, advices, overview, candidates, discipline, signal_date, pnl=pnl
    )
    if hard_note:
        md = f"> SYSTEM：{hard_note}\n\n" + md
    # soft risk-off / 空 Top10：以 Guardian + 本计划持仓动作为准
    soft_banner = ""
    try:
        from long_portfolio_recap import soft_risk_new_entry_blocked

        blocked, why = soft_risk_new_entry_blocked(all_df)
        if blocked:
            soft_banner = (
                f"> **软风控禁止新开**（{why}）。"
                f"仓位以 **Guardian + 本计划持仓动作** 为准；"
                f"勿用空 Top10 / 候选池做加仓依据。\n\n"
            )
            for adv in advices:
                aa = str(adv.get("allow_add") or "")
                if aa in ("是", "仅限小仓试错") or aa.startswith("是"):
                    adv["allow_add"] = "否（软风控禁止新开）"
            for c in candidates or []:
                if "禁止" not in str(c.get("suggest") or ""):
                    c["suggest"] = f"禁止新建（软风控|{why[:40]}）"
                    c["level"] = "阻断"
            md = generate_markdown(
                holdings, advices, overview, candidates, discipline, signal_date, pnl=pnl
            )
            if hard_note:
                md = f"> SYSTEM：{hard_note}\n\n" + md
            md = soft_banner + md
    except Exception as e:
        print(f"warning: soft risk banner 跳过: {e}")
    if crisis.active:
        playbook = format_crisis_ops_playbook(crisis, holdings_rows=holdings_rows)
        md = playbook + "\n---\n\n" + md
        save_crisis_outputs(crisis, holdings_rows=holdings_rows)
    mem = load_memory()
    if mem:
        md = md.rstrip() + "\n\n## 推荐记忆（本周 Top10 胜率回顾）\n\n"
        from feedback.reco_memory import format_recap_section

        md += format_recap_section(mem) + "\n"
    OUTPUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_MD.write_text(md, encoding="utf-8")
    print(f"已写入: {OUTPUT_MD}")
    if hard_note:
        print(f"SYSTEM: {hard_note}")
    if crisis.active:
        cap_label = "风险参考" if getattr(crisis, "full_position_preference", False) else "仓位上限"
        print(f"危机级别: {crisis.level} | {cap_label} ≤{crisis.exposure_cap:.0%}")

    print("\n--- 持仓建议摘要 ---")
    for h, adv in zip(holdings, advices):
        q = h.get("quadrant", "—")
        sg = h.get("score_group", "—")
        ps = h.get("pos_stage", "—")
        print(
            f"{h['ts_code']} {h.get('name','')}: 象限={q} | {sg}/{ps} | "
            f"{adv['status']} / {adv['held_action']} / 加仓={adv['allow_add']}"
        )
    if candidates:
        print("\n--- 未持仓候选 ---")
        for c in candidates:
            print(
                f"{c['ts_code']} {c['name']}: 象限={c.get('quadrant', '—')} | "
                f"{c['suggest']} ({c['level']})"
            )
    else:
        print("\n未持仓候选: 无")


if __name__ == "__main__":
    main()
