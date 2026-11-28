# -*- coding: utf-8 -*-
"""持仓止盈止损价位与可执行操作建议（基于 MA20 / 成本 / 位置阶段）。"""

from __future__ import annotations

from scoring_config import V2_PULLBACK_HALF_WIDTH
import logging

STOP_MA20_TIGHT = 0.02  # MA20 下方约 2%
STOP_MA20_WIDE = 0.05  # MA20 下方约 5%
STOP_COST_PCT = 0.08  # 成本 -8%
CLOSE_TRAIL_HIGH = 0.05  # 高位：现价回撤约 5%
CLOSE_TRAIL_MID = 0.03  # 趋势中段：现价回撤约 3%
TP_MA20_1 = 0.08
TP_MA20_2 = 0.12
TP_CLOSE_1 = 0.03
TP_CLOSE_2 = 0.06
TP_COST_1 = 0.12
TP_COST_2 = 0.20


def _f(v) -> float | None:
    if v is None or (isinstance(v, float) and v != v):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):  # AUDIT-OK: _f 类型转换助手：返回 None，展示为 -
        return None


def _fmt_num(v: float | None, n: int = 2) -> str:
    if v is None:
        return "—"
    return f"{v:.{n}f}"


def _fmt_pct(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v * 100:+.2f}%"


def _valid_stops(candidates: list[tuple[float, str]], close: float) -> list[tuple[float, str]]:
    cap = close * 0.995
    return [(p, r) for p, r in candidates if p < cap]


def _pick_stop(candidates: list[tuple[float, str]], close: float) -> tuple[float | None, str | None]:
    valid = _valid_stops(candidates, close)
    if not valid:
        return None, None
    return max(valid, key=lambda x: x[0])


def _valid_tps(
    candidates: list[tuple[float, str]], close: float, stop: float | None
) -> list[tuple[float, str]]:
    floor = close * 1.002
    if stop is not None:
        floor = max(floor, stop * 1.005)
    return [(p, r) for p, r in candidates if p > floor]


def _pick_tps(
    candidates: list[tuple[float, str]], close: float, stop: float | None
) -> tuple[tuple[float, str], tuple[float, str]]:
    valid = sorted(_valid_tps(candidates, close, stop), key=lambda x: x[0])
    if not valid:
        return (
            (round(close * (1 + TP_CLOSE_1), 3), f"现价上方约 {TP_CLOSE_1:.0%}"),
            (round(close * (1 + TP_CLOSE_2), 3), f"现价上方约 {TP_CLOSE_2:.0%}"),
        )
    tp1 = valid[0]
    tp2 = valid[1] if len(valid) > 1 else (
        round(close * (1 + TP_CLOSE_2), 3),
        f"现价上方约 {TP_CLOSE_2:.0%}",
    )
    return (round(tp1[0], 3), tp1[1]), (round(tp2[0], 3), tp2[1])


def compute_trade_levels(h: dict) -> dict:
    """按 pos_stage 计算止损/止盈；止盈须高于现价且高于止损。"""
    close = _f(h.get("close")) or _f(h.get("last_price"))
    cost = _f(h.get("cost_price"))
    bias = _f(h.get("bias_ma20"))
    pos_stage = h.get("pos_stage") or "mid_trend_zone"
    pnl = _f(h.get("pnl_pct"))

    out: dict = {
        "ma20": None,
        "stop_loss": None,
        "take_profit_1": None,
        "take_profit_2": None,
        "stop_rule": "",
        "tp_rule": "",
        "take_profit_1_rule": "",
        "take_profit_2_rule": "",
        "trailing_note": "",
        "price_action": "",
        "urgency": "normal",
    }

    if close is None:
        out["price_action"] = "缺少现价，无法计算价位"
        out["urgency"] = "unknown"
        return out

    ma20 = close / (1.0 + bias) if bias is not None else None
    out["ma20"] = ma20

    stop_candidates: list[tuple[float, str]] = []
    tp_candidates: list[tuple[float, str]] = []

    if cost is not None:
        stop_candidates.append((cost * (1 - STOP_COST_PCT), "成本硬止损 -8%"))
    if ma20 is not None:
        stop_candidates.append((ma20 * (1 - STOP_MA20_TIGHT), "MA20 下方约 2%"))
        stop_candidates.append((ma20 * (1 - STOP_MA20_WIDE), "MA20 下方约 5%"))
        tp_candidates.append((ma20 * (1 + TP_MA20_1), "MA20 上方约 +8%"))
        tp_candidates.append((ma20 * (1 + TP_MA20_2), "MA20 上方约 +12%"))

    if pos_stage == "high_zone":
        stop_candidates.append((close * (1 - CLOSE_TRAIL_HIGH), f"现价回撤约 {CLOSE_TRAIL_HIGH:.0%} 保护"))
        tp_candidates.append((close * (1 + TP_CLOSE_1), f"现价上方约 {TP_CLOSE_1:.0%}"))
        tp_candidates.append((close * (1 + TP_CLOSE_2), f"现价上方约 {TP_CLOSE_2:.0%}"))
        if cost and pnl is not None and pnl > 0.10:
            tp_candidates.append((cost * (1 + TP_COST_1), "成本 +12%"))
        out["trailing_note"] = (
            f"若自现价 {close:.2f} 回撤约 3%（≈{close * 0.97:.2f} 元）可考虑减仓，属保护而非上方止盈"
        )
    elif pos_stage == "pullback_zone":
        if ma20 is not None:
            zone_high = ma20 * (1 + float(V2_PULLBACK_HALF_WIDTH))
            if zone_high > close:
                tp_candidates.append((zone_high, "反弹至舒适区上沿"))
        if cost:
            tp_candidates.append((cost * (1 + TP_COST_2), "成本 +20%"))
    else:
        stop_candidates.append((close * (1 - CLOSE_TRAIL_MID), f"现价回撤约 {CLOSE_TRAIL_MID:.0%} 保护"))
        if ma20 is not None and close > ma20:
            tp_candidates.append(
                (max(close * (1 + TP_CLOSE_1), ma20 * (1 + TP_MA20_1)), "趋势延续目标")
            )
        else:
            tp_candidates.append((close * (1 + TP_CLOSE_1), f"现价上方约 {TP_CLOSE_1:.0%}"))
        if cost:
            tp_candidates.append((cost * (1 + TP_COST_1), "成本 +12%"))

    stop_price, stop_rule = _pick_stop(stop_candidates, close)
    if stop_price is not None:
        out["stop_loss"] = round(stop_price, 3)
        out["stop_rule"] = stop_rule or ""

    (tp1_p, tp1_r), (tp2_p, tp2_r) = _pick_tps(tp_candidates, close, out["stop_loss"])
    out["take_profit_1"] = tp1_p
    out["take_profit_1_rule"] = tp1_r
    out["take_profit_2"] = tp2_p
    out["take_profit_2_rule"] = tp2_r
    out["tp_rule"] = tp1_r + (f"；第二目标 {tp2_r}" if tp2_r else "")

    if out["stop_loss"] is not None and close <= out["stop_loss"]:
        out["price_action"] = "现价已触及/跌破止损参考，优先减仓或清仓"
        out["urgency"] = "high"
    elif pos_stage == "high_zone":
        out["price_action"] = "高位乖离：止损以现价回撤与成本保护为主；止盈看上方分批目标，不宜追涨加仓"
        if bias is not None and bias > 0.10:
            out["urgency"] = "elevated"
    elif pos_stage == "pullback_zone":
        out["price_action"] = "回踩区：守结构止损；反弹至 MA20 上方目标再分批减仓"
    else:
        out["price_action"] = "趋势中段：持有为主，跌破止损位再减仓"

    return out


def format_levels_lines(h: dict) -> list[str]:
    lv = h.get("trade_levels") or compute_trade_levels(h)
    lines = []
    ma20 = lv.get("ma20")
    if ma20 is not None:
        lines.append(
            f"- 结构参考 MA20：≈ {_fmt_num(ma20, 2)} 元（各股乖离不同，价位按阶段单独计算）"
        )
    sl = lv.get("stop_loss")
    if sl is not None:
        lines.append(f"- **止损参考价**：{_fmt_num(sl, 2)} 元（{lv.get('stop_rule', '')}）")
    t1, t2 = lv.get("take_profit_1"), lv.get("take_profit_2")
    if t1 is not None:
        r1 = lv.get("take_profit_1_rule") or ""
        lines.append(f"- **止盈参考 1**：{_fmt_num(t1, 2)} 元" + (f"（{r1}）" if r1 else ""))
    if t2 is not None:
        r2 = lv.get("take_profit_2_rule") or ""
        lines.append(f"- **止盈参考 2**：{_fmt_num(t2, 2)} 元" + (f"（{r2}）" if r2 else ""))
    if lv.get("trailing_note"):
        lines.append(f"- **回撤减仓提示**：{lv['trailing_note']}")
    lines.append(f"- **价位操作建议**：{lv.get('price_action', '—')}")
    if lv.get("urgency") == "high":
        lines.append("- ⚠ 紧迫度：高（优先处理止损/减仓）")
    # —— 交易单位合规闸（单一事实源 lot_guard）：每仓强制展示可减仓动作，杜绝「减半」误写 ——
    try:
        from lot_guard import compliant_action_line
        tc = h.get("ts_code") or h.get("code")
        sh = h.get("shares")
        if tc and sh is not None:
            lines.append(f"- {compliant_action_line(tc, int(sh))}")
    except Exception as exc:
        logging.warning("[SILENT-FAIL] 合规手数提示生成失败: %s", exc)
        pass
    return lines


POS_STAGE_CN = {
    "high_zone": "高位区",
    "pullback_zone": "回踩区",
    "mid_trend_zone": "趋势中段",
    "low_zone": "低位区",
}


def format_holdings_recap_markdown() -> str:
    from generate_position_action_plan import (
        SCORE_GROUP_CN,
        attach_score_and_position,
        build_score_group_map,
        enrich_holding,
        load_quadrant_lookup,
        load_signal_all,
    )
    from holdings_loader import compute_total_capital, load_holdings
    from universe import STOCK_NAME_MAP

    all_df = load_signal_all()
    quadrant_lookup = load_quadrant_lookup()
    sg_map = build_score_group_map(all_df)
    rows = []
    for h in load_holdings():
        item = dict(h)
        if not item.get("name"):
            item["name"] = STOCK_NAME_MAP.get(item["ts_code"], "")
        item = enrich_holding(item, all_df, quadrant_lookup)
        item = attach_score_and_position(item, sg_map)
        if item.get("last_price") is None:
            item["last_price"] = item.get("close")
        cost, last = _f(item.get("cost_price")), _f(item.get("last_price"))
        if cost and last and cost > 0:
            item["pnl_pct"] = (last - cost) / cost
        item["trade_levels"] = compute_trade_levels(item)
        rows.append(item)

    lines = [
        f"> 持仓 **{len(rows)}** 只 | 成本市值合计约 **{compute_total_capital(rows):,}** 元",
        "",
        "| 代码 | 名称 | 现价 | 成本 | 盈亏 | 位置 | 止损 | 止盈1 | 操作建议 |",
        "|------|------|------|------|------|------|------|-------|----------|",
    ]
    for h in rows:
        lv = h.get("trade_levels") or {}
        close, cost, pnl = _f(h.get("last_price")), _f(h.get("cost_price")), _f(h.get("pnl_pct"))
        pos = POS_STAGE_CN.get(h.get("pos_stage", ""), h.get("pos_stage", "—"))
        action = (lv.get("price_action") or "—")[:24]
        lines.append(
            f"| {h['ts_code']} | {h.get('name','')} | "
            f"{_fmt_num(close, 2)} | {_fmt_num(cost, 2)} | {_fmt_pct(pnl)} | {pos} | "
            f"{_fmt_num(lv.get('stop_loss'), 2)} | {_fmt_num(lv.get('take_profit_1'), 2)} | {action} |"
        )
    lines.extend(["", "### 持仓逐只（价位与纪律）", ""])
    for h in rows:
        sg = SCORE_GROUP_CN.get(h.get("score_group", ""), h.get("score_group", "—"))
        lines.append(
            f"#### {h['ts_code']} {h.get('name','')} "
            f"（{sg} / {POS_STAGE_CN.get(h.get('pos_stage',''), '—')}）"
        )
        for ln in format_levels_lines(h):
            lines.append(ln)
        lines.append("")
    return "\n".join(lines)
