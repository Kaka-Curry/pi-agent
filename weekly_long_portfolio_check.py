# -*- coding: utf-8 -*-
"""长期组合每周例行检查：权重漂移 / 回撤风险 / 轻量事件 → 最多1–2次调仓建议。

用法:
  python weekly_long_portfolio_check.py
  python weekly_long_portfolio_check.py --capital 400000 --asof 20260717

不预测涨跌；只在目标仓与约束内做分析比较。
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent
TARGETS_PATH = ROOT / "data" / "long_portfolio_targets.json"
NAV_STATE_PATH = ROOT / "data" / "long_portfolio_nav_state.json"
REBALANCE_LOG_PATH = ROOT / "data" / "long_portfolio_rebalance_log.jsonl"
OUT_DIR = ROOT / "output" / "weekly_long_check"
PRICE_PATH = ROOT / "data" / "input_data_with_factors.csv"
FUND_PATH = ROOT / "output" / "pool_fundamentals_latest.csv"


@dataclass
class NameCheck:
    ts_code: str
    name: str
    sector: str
    role: str
    target_pct: float
    current_pct: float
    delta_w_pp: float
    shares: int
    cost_price: float | None
    last_price: float | None
    market_value: float
    pnl_pct: float | None
    cost_is_placeholder: bool
    drift_flag: bool
    drawdown_flag: bool
    over_single_cap: bool
    reduce_priority: float = 0.0
    add_priority: float = 0.0
    notes: list[str] = field(default_factory=list)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _norm_date(s: str) -> str:
    return str(s).replace("-", "")[:8]


def _latest_prices(asof: str | None) -> tuple[str, dict[str, float]]:
    df = pd.read_csv(PRICE_PATH, usecols=["trade_date", "ts_code", "close"])
    df["trade_date"] = df["trade_date"].map(_norm_date)
    sub = df[df["trade_date"] <= _norm_date(asof)] if asof else df
    if sub.empty:
        raise SystemExit("无可用行情")
    d = str(sub["trade_date"].max())
    day = sub[sub["trade_date"] == d]
    return d, {str(r.ts_code): float(r.close) for r in day.itertuples()}


def _load_holdings() -> list[dict]:
    from holdings_loader import load_holdings

    return load_holdings(prune_sold=False)


def _fund_snapshot() -> dict[str, dict]:
    if not FUND_PATH.exists():
        return {}
    df = pd.read_csv(FUND_PATH)
    out: dict[str, dict] = {}
    for r in df.itertuples():
        out[str(r.ts_code)] = {
            "roe": getattr(r, "roe", None),
            "netprofit_yoy": getattr(r, "netprofit_yoy", None),
            "revenue_yoy": getattr(r, "revenue_yoy", None),
            "ocf_to_profit": getattr(r, "ocf_to_profit", None),
        }
    return out


def _update_nav_peak(nav: float, asof: str) -> dict[str, Any]:
    if NAV_STATE_PATH.exists():
        state = _load_json(NAV_STATE_PATH)
    else:
        state = {"peak_nav": nav, "peak_date": asof, "history": []}
    peak = float(state.get("peak_nav") or nav)
    if nav >= peak:
        state["peak_nav"] = nav
        state["peak_date"] = asof
        peak = nav
    hist = list(state.get("history") or [])
    hist.append({"date": asof, "nav": round(nav, 2)})
    state["history"] = hist[-120:]
    state["last_nav"] = round(nav, 2)
    state["last_date"] = asof
    NAV_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    NAV_STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return state


def run_check(
    *,
    capital: float | None = None,
    asof: str | None = None,
    name_drift_pp: float | None = None,
) -> dict[str, Any]:
    cfg = _load_json(TARGETS_PATH)
    rules = dict(cfg["rules"])
    if name_drift_pp is not None:
        rules["name_drift_threshold_pp"] = float(name_drift_pp)

    trade_date, px = _latest_prices(asof)
    holdings = {h["ts_code"]: h for h in _load_holdings()}
    funds = _fund_snapshot()

    rows_mv: list[tuple[dict, float, float | None, bool]] = []
    invested = 0.0
    for meta in cfg["names"]:
        code = meta["ts_code"]
        h = holdings.get(code) or {}
        shares = int(h.get("shares") or 0)
        cost_f = float(h["cost_price"]) if h.get("cost_price") is not None else None
        price = px.get(code)
        if price is None:
            lp = h.get("last_price")
            price = float(lp) if lp is not None else (float(cost_f) if cost_f is not None else None)

        placeholder = False
        if shares > 0 and cost_f is not None and price is not None:
            placeholder = abs(cost_f - float(price)) < 1e-6

        mv = float(shares) * float(price) if (shares > 0 and price) else 0.0
        invested += mv
        rows_mv.append((meta, mv, price, placeholder))

    cash_target = float(cfg.get("cash_target_pct") or 10) / 100.0
    if capital and capital > 0:
        total = float(capital)
    else:
        hint = float(cfg.get("total_capital_hint") or 0)
        if hint > invested:
            total = hint
        else:
            total = invested / max(1e-9, 1.0 - cash_target) if invested else hint

    cash_mv = max(0.0, total - invested)
    cash_pct = 100.0 * cash_mv / total if total else 0.0

    name_checks: list[NameCheck] = []
    sector_mv = {"科技": 0.0, "医药": 0.0, "防守": 0.0}

    for meta, mv, price, placeholder in rows_mv:
        code = meta["ts_code"]
        h = holdings.get(code) or {}
        shares = int(h.get("shares") or 0)
        cost_f = float(h["cost_price"]) if h.get("cost_price") is not None else None
        cur_pct = 100.0 * mv / total if total else 0.0
        tgt = float(meta["target_pct"])
        delta = cur_pct - tgt
        pnl = None
        if cost_f and price and not placeholder and cost_f > 0:
            pnl = (float(price) - cost_f) / cost_f * 100.0

        strict = bool(meta.get("strict_drawdown"))
        dd_th = float(
            rules["single_drawdown_warn_pct"]
            if strict
            else rules["normal_drawdown_warn_pct"]
        )

        notes: list[str] = []
        drift_flag = abs(delta) >= float(rules["name_drift_threshold_pp"])
        drawdown_flag = bool(pnl is not None and pnl <= dd_th)
        over_cap = cur_pct > float(rules["single_name_cap_pct"]) + 1e-9

        if drift_flag:
            notes.append(f"权重偏离 {delta:+.1f}pp（阈值±{rules['name_drift_threshold_pp']}pp）")
        if over_cap:
            notes.append(f"超过单票上限 {rules['single_name_cap_pct']}%")
        if drawdown_flag:
            notes.append(f"相对成本回撤 {pnl:.1f}% ≤ {dd_th:.0f}%")
        elif placeholder and shares > 0:
            notes.append("成本疑似占位（cost≈price），回撤不可用")
        elif shares <= 0:
            notes.append("尚未建仓/零持仓")

        fd = funds.get(code) or {}
        if fd.get("netprofit_yoy") is not None and float(fd["netprofit_yoy"]) < -30:
            notes.append(f"财务警报：净利同比 {float(fd['netprofit_yoy']):.1f}%")

        reduce_pri = 0.0
        add_pri = 0.0
        if delta > 0:
            reduce_pri += delta
        if over_cap:
            reduce_pri += 10
        if drawdown_flag:
            reduce_pri += abs(pnl or 0) / 5
        if delta < 0 and not drawdown_flag:
            add_pri += abs(delta)
        if shares <= 0:
            add_pri += tgt * 0.5

        sector = meta["sector"]
        sector_mv[sector] = sector_mv.get(sector, 0.0) + mv

        name_checks.append(
            NameCheck(
                ts_code=code,
                name=meta["name"],
                sector=sector,
                role=meta.get("role") or "",
                target_pct=tgt,
                current_pct=round(cur_pct, 2),
                delta_w_pp=round(delta, 2),
                shares=shares,
                cost_price=cost_f,
                last_price=float(price) if price is not None else None,
                market_value=round(mv, 2),
                pnl_pct=round(pnl, 2) if pnl is not None else None,
                cost_is_placeholder=placeholder,
                drift_flag=drift_flag,
                drawdown_flag=drawdown_flag,
                over_single_cap=over_cap,
                reduce_priority=round(reduce_pri, 2),
                add_priority=round(add_pri, 2),
                notes=notes,
            )
        )

    sector_targets = cfg["sector_targets"]
    sector_report = []
    for sec, band in sector_targets.items():
        if sec == "现金":
            cur = cash_pct
        else:
            cur = 100.0 * sector_mv.get(sec, 0.0) / total if total else 0.0
        tgt = float(band["target_pct"])
        lo, hi = float(band["min_pct"]), float(band["max_pct"])
        in_band = lo - 1e-9 <= cur <= hi + 1e-9
        drift = cur - tgt
        trigger = abs(drift) >= float(rules["sector_drift_threshold_pp"]) or not in_band
        sector_report.append(
            {
                "sector": sec,
                "current_pct": round(cur, 2),
                "target_pct": tgt,
                "band": [lo, hi],
                "delta_pp": round(drift, 2),
                "in_band": in_band,
                "rebalance_think": trigger,
            }
        )

    nav_state = _update_nav_peak(total, trade_date)
    peak = float(nav_state["peak_nav"])
    port_dd = (total - peak) / peak * 100.0 if peak else 0.0
    port_dd_flag = port_dd <= float(rules["portfolio_drawdown_limit_pct"])

    reduce_cands = sorted(
        [
            n
            for n in name_checks
            if n.reduce_priority > 0 and (n.drift_flag or n.over_single_cap or n.drawdown_flag)
        ],
        key=lambda x: x.reduce_priority,
        reverse=True,
    )
    add_cands = sorted(
        [
            n
            for n in name_checks
            if n.add_priority > 0
            and (n.delta_w_pp < -float(rules["name_drift_threshold_pp"]) or n.shares <= 0)
        ],
        key=lambda x: x.add_priority,
        reverse=True,
    )

    soft_block = False
    soft_why = ""
    try:
        from long_portfolio_recap import soft_risk_new_entry_blocked

        soft_block, soft_why = soft_risk_new_entry_blocked()
    except Exception:
        soft_block, soft_why = False, ""

    actions: list[dict[str, Any]] = []
    max_actions = int(rules["max_rebalance_actions_per_week"])
    max_turn = float(rules["max_turnover_pct_of_nav"]) / 100.0 * total
    max_frac = float(rules["max_single_adjust_vs_target_pct"]) / 100.0

    if soft_block:
        actions.append(
            {
                "type": "soft_risk_hold",
                "reason": f"软风控禁止新开（{soft_why}）",
                "suggestion": "本周不加仓、不建仓；仅允许减仓。以 Guardian + 本周检卖出侧为准。",
                "estimated_turnover": None,
            }
        )
        add_cands = []

    if port_dd_flag:
        actions.append(
            {
                "type": "portfolio_de_risk",
                "reason": f"组合回撤 {port_dd:.1f}% 触及/超过 {rules['portfolio_drawdown_limit_pct']}%",
                "suggestion": "本周优先整体降风险（减科技双核/高弹性），不加仓；可占用1次调仓额度做减仓。",
                "estimated_turnover": None,
            }
        )

    used_codes: set[str] = set()
    turnover_budget = max_turn
    for i in range(max_actions):
        red = next((x for x in reduce_cands if x.ts_code not in used_codes), None)
        add = next((x for x in add_cands if x.ts_code not in used_codes), None)
        if (port_dd_flag or soft_block) and red:
            add = None
        if not red and not add:
            break

        parts = []
        est = 0.0
        if red:
            max_cut_pct = red.target_pct * max_frac
            want_cut_pp = min(max(red.delta_w_pp, 0), max_cut_pct)
            cut_mv = min(want_cut_pp / 100.0 * total, turnover_budget, red.market_value)
            if cut_mv > 0 and red.last_price:
                lots = int(cut_mv // (red.last_price * 100)) * 100
                if lots < 100 and red.shares >= 100:
                    lots = 100
                lots = min(lots, red.shares)
                if lots > 0:
                    mv_leg = lots * red.last_price
                    parts.append(
                        {
                            "side": "SELL",
                            "ts_code": red.ts_code,
                            "name": red.name,
                            "shares": lots,
                            "approx_mv": round(mv_leg, 2),
                            "from_pct": red.current_pct,
                            "toward_pct": red.target_pct,
                        }
                    )
                    est += mv_leg
                    used_codes.add(red.ts_code)
                    turnover_budget -= mv_leg

        if add and not port_dd_flag and turnover_budget > 0:
            max_add_pct = add.target_pct * max_frac
            want_add_pp = min(max(-add.delta_w_pp, 0), max_add_pct)
            if add.shares <= 0:
                want_add_pp = min(
                    add.target_pct * max_frac,
                    want_add_pp if want_add_pp > 0 else add.target_pct * max_frac,
                )
            add_mv = min(want_add_pp / 100.0 * total, turnover_budget, cash_mv + est)
            if add_mv > 0 and add.last_price:
                lots = int(add_mv // (add.last_price * 100)) * 100
                if lots >= 100:
                    mv_leg = lots * add.last_price
                    parts.append(
                        {
                            "side": "BUY",
                            "ts_code": add.ts_code,
                            "name": add.name,
                            "shares": lots,
                            "approx_mv": round(mv_leg, 2),
                            "from_pct": add.current_pct,
                            "toward_pct": add.target_pct,
                        }
                    )
                    est += mv_leg
                    used_codes.add(add.ts_code)
                    turnover_budget -= mv_leg

        if not parts:
            break
        actions.append(
            {
                "type": "rebalance_pair",
                "action_index": i + 1,
                "legs": parts,
                "estimated_turnover": round(est, 2),
                "reason": "权重/风险优先配对（减超配或风险票，补低配或未建仓）",
            }
        )

    if not actions:
        actions.append(
            {
                "type": "hold",
                "reason": "本周无触及漂移/回撤/板块阈值的可执行动作，或数据不足以支持调仓",
                "suggestion": "保持持有；继续记录净值峰值与事件备忘",
            }
        )

    result = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "trade_date": trade_date,
        "total_capital": round(total, 2),
        "invested": round(invested, 2),
        "cash_mv": round(cash_mv, 2),
        "cash_pct": round(cash_pct, 2),
        "portfolio_drawdown_pct": round(port_dd, 2),
        "nav_peak": peak,
        "nav_peak_date": nav_state.get("peak_date"),
        "portfolio_dd_breach": port_dd_flag,
        "rules": rules,
        "names": [asdict(n) for n in name_checks],
        "sectors": sector_report,
        "reduce_candidates": [asdict(n) for n in reduce_cands],
        "add_candidates": [asdict(n) for n in add_cands],
        "proposed_actions": actions,
        "soft_risk_block_new": soft_block,
        "soft_risk_reason": soft_why,
        "checklist": {
            "weight_drift": "看 names[].delta_w_pp 与 sectors[].rebalance_think",
            "risk_drawdown": "看 names[].pnl_pct / portfolio_drawdown_pct",
            "fund_events": "看 notes 财务警报；重大事件需人工补一句",
            "max_actions": rules["max_rebalance_actions_per_week"],
        },
        "data_gaps": [],
    }

    if any(n.cost_is_placeholder for n in name_checks if n.shares > 0):
        result["data_gaps"].append("部分持仓成本疑似占位，单票回撤不可用——请更新真实成本")
    missing_px = [n.name for n in name_checks if n.shares > 0 and n.last_price is None]
    if missing_px:
        result["data_gaps"].append(f"缺行情: {', '.join(missing_px)}")
    not_in_holdings = [n.name for n in name_checks if n.shares <= 0]
    if not_in_holdings:
        result["data_gaps"].append(f"目标池尚未建仓: {', '.join(not_in_holdings)}")

    return result


def render_markdown(result: dict[str, Any]) -> str:
    lines = [
        f"# 长期组合每周例行检查 · {result['trade_date']}",
        "",
        f"生成时间：{result['generated_at']}",
        "",
        "## 本周看什么（三维度）",
        "",
        "1. **权重漂移**：个股 |Δw|≥阈值；板块是否偏离目标带",
        "2. **风险回撤**：单票相对成本；组合相对净值峰值（目标≤25%）",
        "3. **基本面/事件**：财务警报 + 人工补重大事件（本脚本不编造舆情）",
        "",
        "约束：每周最多 **1–2** 次调仓；单次周转 ≤"
        f"{result['rules']['max_turnover_pct_of_nav']}% NAV；"
        f"单票调幅 ≤ 目标仓位的 {result['rules']['max_single_adjust_vs_target_pct']}%；单票上限 "
        f"{result['rules']['single_name_cap_pct']}%。",
        "",
        "## 组合概览",
        "",
        f"- 总资产（口径）：**{result['total_capital']:.0f}**",
        f"- 已投 / 现金：{result['invested']:.0f} / {result['cash_mv']:.0f}（现金 {result['cash_pct']:.1f}%）",
        f"- 净值峰值：{result['nav_peak']:.0f}（{result['nav_peak_date']}）",
        f"- 组合回撤：**{result['portfolio_drawdown_pct']:.2f}%**"
        + (" ⚠️触及25%约束" if result["portfolio_dd_breach"] else ""),
        "",
    ]
    if result.get("data_gaps"):
        lines += ["### 数据缺口", ""] + [f"- {g}" for g in result["data_gaps"]] + [""]

    lines += ["## 1) 个股权重与回撤", ""]
    lines.append("| 标的 | 板块 | 目标% | 当前% | Δw(pp) | 股数 | 成本回撤% | 标记 |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---|")
    for n in result["names"]:
        flags = []
        if n["drift_flag"]:
            flags.append("漂移")
        if n["over_single_cap"]:
            flags.append("超单票")
        if n["drawdown_flag"]:
            flags.append("回撤")
        if n["cost_is_placeholder"]:
            flags.append("成本占位")
        pnl = "N/A" if n["pnl_pct"] is None else f"{n['pnl_pct']:.1f}"
        lines.append(
            f"| {n['name']} | {n['sector']} | {n['target_pct']:.0f} | {n['current_pct']:.1f} | "
            f"{n['delta_w_pp']:+.1f} | {n['shares']} | {pnl} | {','.join(flags) or '—'} |"
        )

    lines += ["", "## 2) 板块偏离", ""]
    lines.append("| 板块 | 当前% | 目标% | 带 | Δ | 触发再平衡思考 |")
    lines.append("|---|---:|---:|---|---:|---|")
    for s in result["sectors"]:
        band = f"{s['band'][0]:.0f}-{s['band'][1]:.0f}"
        lines.append(
            f"| {s['sector']} | {s['current_pct']:.1f} | {s['target_pct']:.0f} | {band} | "
            f"{s['delta_pp']:+.1f} | {'是' if s['rebalance_think'] else '否'} |"
        )

    lines += ["", "## 3) 减仓 / 加仓候选（优先级）", ""]
    lines.append("**减仓候选**")
    if result["reduce_candidates"]:
        for n in result["reduce_candidates"]:
            lines.append(
                f"- `{n['reduce_priority']:.1f}` {n['name']}：{'; '.join(n['notes']) or '超配/风险'}"
            )
    else:
        lines.append("- （无）")
    lines.append("")
    lines.append("**加仓候选**")
    if result["add_candidates"]:
        for n in result["add_candidates"]:
            lines.append(
                f"- `{n['add_priority']:.1f}` {n['name']}：{'; '.join(n['notes']) or '低配'}"
            )
    else:
        lines.append("- （无）")

    lines += ["", "## 4) 本周建议动作（≤2 次）", ""]
    for a in result["proposed_actions"]:
        lines.append(f"### {a.get('type')}")
        if a.get("reason"):
            lines.append(f"- 原因：{a['reason']}")
        if a.get("suggestion"):
            lines.append(f"- 建议：{a['suggestion']}")
        if a.get("legs"):
            for leg in a["legs"]:
                lines.append(
                    f"- **{leg['side']}** {leg['name']} {leg['shares']}股 ≈{leg['approx_mv']:.0f}元 "
                    f"（{leg['from_pct']:.1f}% → 朝 {leg['toward_pct']:.0f}%）"
                )
        if a.get("estimated_turnover") is not None:
            lines.append(f"- 估计周转：{a['estimated_turnover']:.0f}元")
        lines.append("")

    lines += [
        "## 5) 调仓后请记录（步骤4）",
        "",
        "- 原因与预期（减谁/加谁/为何）",
        "- 后续 2–4 周：波动/回撤是否下降，中线确定性是否提高",
        f"- 日志：`{REBALANCE_LOG_PATH.relative_to(ROOT)}`（`--log-action '说明'`）",
        "",
    ]
    return "\n".join(lines)


def append_rebalance_log(payload: dict[str, Any]) -> None:
    REBALANCE_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with REBALANCE_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description="长期组合每周例行检查")
    ap.add_argument("--capital", type=float, default=None, help="总资金")
    ap.add_argument("--asof", type=str, default=None, help="YYYYMMDD")
    ap.add_argument("--drift-pp", type=float, default=None, help="覆盖个股漂移阈值（百分点）")
    ap.add_argument("--log-action", type=str, default=None, help="写入调仓日志")
    args = ap.parse_args()
    if not TARGETS_PATH.exists():
        print(
            "long_portfolio_targets.json 已归档到 data/_archive/zombie_20260814/："
            "那是 7/18 长期目标仓，已被 EXECUTION_E 周一弹性仓取代。本检查不再跑。"
        )
        return

    result = run_check(capital=args.capital, asof=args.asof, name_drift_pp=args.drift_pp)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = result["trade_date"]
    json_path = OUT_DIR / f"weekly_check_{stamp}.json"
    md_path = OUT_DIR / f"weekly_check_{stamp}.md"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    md = render_markdown(result)
    md_path.write_text(md, encoding="utf-8")
    (OUT_DIR / "weekly_check_latest.json").write_text(json_path.read_text(encoding="utf-8"), encoding="utf-8")
    (OUT_DIR / "weekly_check_latest.md").write_text(md, encoding="utf-8")

    if args.log_action:
        append_rebalance_log(
            {
                "logged_at": datetime.now().isoformat(timespec="seconds"),
                "trade_date": stamp,
                "note": args.log_action,
                "proposed_actions": result.get("proposed_actions"),
            }
        )

    print(md)
    print(f"\n[written] {md_path}")
    print(f"[written] {json_path}")


if __name__ == "__main__":
    main()
