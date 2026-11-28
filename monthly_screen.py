# -*- coding: utf-8 -*-
"""月度筛选（2026-10-05 kaka 确认）。

调用方：monday_e_plan.build_plan(selection_mode="monthly_screen")
        monday_e_plan.write_plan
没有别的文件做这三道排除。monday_e_plan 原来只搬运分数榜和人工 overrides。

读：
  data/input_data_with_factors.csv
    trade_date, ts_code, close, ma20, ret_60d, bias_ma20, vol_20d, vol_60d
  data/dual_account_holdings.json
    aggressive|stable → holdings[] → ts_code, name, shares, cost_price, last_price
不直接写文件。结果放进 monday_e_plan 的计划字典。

三道都是排除，分数不参与排序：
  1. 数据齐：上面四列都有数（与 score_eligible_new 同一口径）
  2. 拿得住：连续两个交易日收盘 < MA20 才卖；只破一天只观察。持仓成本 −10% 也卖。
  3. 不追高：高分剔除的分位没有测过，HIGH_SCORE_SLICE_QUANTILE 必须保持 None。

不写 score_v3。不把通过者收成「最好的几只」。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from scoring_common import V2_REQUIRED_FACTORS

ROOT = Path(__file__).resolve().parent
PANEL_PATH = ROOT / "data" / "input_data_with_factors.csv"
HOLD_PATH = ROOT / "data" / "dual_account_holdings.json"

# 设计窗没有测过切哪一档。禁止在这里填 0.2 / 0.8 之类的数。
HIGH_SCORE_SLICE_QUANTILE = None
COST_STOP = -0.10


def data_complete(row: pd.Series) -> bool:
    return bool(row[list(V2_REQUIRED_FACTORS)].notna().all())


def ma20_state(close_prev: float, ma_prev: float, close: float, ma: float) -> str:
    """above / watch_one / below_two / missing。一天收在均线下不是卖因。"""
    vals = (close_prev, ma_prev, close, ma)
    if any(v is None or v != v for v in vals):
        return "missing"
    prev_below = float(close_prev) < float(ma_prev)
    last_below = float(close) < float(ma)
    if prev_below and last_below:
        return "below_two"
    if last_below:
        return "watch_one"
    return "above"


def cost_pnl(cost: float | None, last: float | None) -> float | None:
    if cost is None or last is None:
        return None
    if cost != cost or last != last or cost <= 0 or last <= 0:
        return None
    return float(last) / float(cost) - 1.0


def universe_passes(eligible: bool, ma_state: str) -> bool:
    return bool(eligible) and ma_state == "above"


def holding_action(*, ma_state: str, pnl: float | None) -> tuple[str, list[str]]:
    """已持有：sell 或 hold。数据不够不卖。"""
    reasons: list[str] = []
    sell = False
    if ma_state == "below_two":
        sell = True
        reasons.append("连续两个交易日收盘<MA20")
    elif ma_state == "watch_one":
        reasons.append("收盘<MA20一日，只观察")
    elif ma_state == "missing":
        reasons.append("MA20数据不足，不因此卖")
    if pnl is not None and pnl <= COST_STOP:
        sell = True
        reasons.append("成本-10%")
    if sell:
        return "sell", reasons
    if not reasons:
        reasons.append("通过筛选，继续持有")
    return "hold", reasons


def _f(v: Any) -> float | None:
    if v is None or v != v:
        return None
    return float(v)


def load_last_two_days(path: Path | None = None) -> tuple[pd.Timestamp, pd.DataFrame, pd.DataFrame]:
    p = path or PANEL_PATH
    cols = ["trade_date", "ts_code", "close", "ma20", *V2_REQUIRED_FACTORS]
    df = pd.read_csv(p, usecols=cols)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df["ts_code"] = df["ts_code"].astype(str)
    dates = sorted(df["trade_date"].unique())
    if len(dates) < 2:
        raise RuntimeError(f"{p} 不足两个交易日，月度筛选停")
    last, prev = dates[-1], dates[-2]
    return last, df[df["trade_date"] == prev].copy(), df[df["trade_date"] == last].copy()


def _index(day: pd.DataFrame) -> dict[str, Any]:
    return {str(r.ts_code): r for r in day.itertuples(index=False)}


def screen_universe(prev: pd.DataFrame, last: pd.DataFrame) -> dict[str, dict[str, Any]]:
    prev_map = _index(prev)
    out: dict[str, dict[str, Any]] = {}
    for rec in last.itertuples(index=False):
        code = str(rec.ts_code)
        old = prev_map.get(code)
        eligible = data_complete(pd.Series({c: getattr(rec, c) for c in V2_REQUIRED_FACTORS}))
        if old is None:
            state = "missing"
        else:
            state = ma20_state(old.close, old.ma20, rec.close, rec.ma20)
        out[code] = {
            "eligible": eligible,
            "ma_state": state,
            "passes": universe_passes(eligible, state),
            "close": _f(rec.close),
            "ma20": _f(rec.ma20),
        }
    return out


def iter_books(doc: dict[str, Any]):
    for book in ("aggressive", "stable"):
        block = doc.get(book) or {}
        for row in block.get("holdings") or []:
            yield book, row


def screen_holdings(
    doc: dict[str, Any],
    universe: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for book, row in iter_books(doc):
        code = str(row.get("ts_code") or "")
        if not code:
            continue
        info = universe.get(code) or {
            "ma_state": "missing",
            "eligible": False,
            "close": None,
            "ma20": None,
            "passes": False,
        }
        last = info.get("close")
        if last is None:
            last = _f(row.get("last_price"))
        pnl = cost_pnl(_f(row.get("cost_price")), last)
        action, reasons = holding_action(ma_state=str(info.get("ma_state") or "missing"), pnl=pnl)
        rows.append({
            "book": book,
            "ts_code": code,
            "name": str(row.get("name") or ""),
            "shares": row.get("shares"),
            "action": action,
            "reasons": reasons,
            "pnl_pct": None if pnl is None else round(pnl * 100, 2),
            "close": last,
            "ma20": info.get("ma20"),
            "eligible": bool(info.get("eligible")),
        })
    return rows


def build_screen(
    *,
    panel_path: Path | None = None,
    holdings_path: Path | None = None,
) -> dict[str, Any]:
    if HIGH_SCORE_SLICE_QUANTILE is not None:
        raise RuntimeError("高分剔除分位未测，禁止写入")
    signal, prev, last = load_last_two_days(panel_path)
    universe = screen_universe(prev, last)
    hold_path = holdings_path or HOLD_PATH
    doc = json.loads(hold_path.read_text(encoding="utf-8")) if hold_path.is_file() else {}
    holdings = screen_holdings(doc, universe)
    n_pass = sum(1 for v in universe.values() if v["passes"])
    return {
        "signal_date": signal.strftime("%Y%m%d"),
        "prev_date": pd.Timestamp(prev["trade_date"].iloc[0]).strftime("%Y%m%d") if len(prev) else None,
        "high_score_slice_quantile": HIGH_SCORE_SLICE_QUANTILE,
        "score_used_as_rank": False,
        "cadence": "monthly",
        "pass_count": int(n_pass),
        "universe_count": len(universe),
        "equal_weight_book": "通过者等权是口径；实盘现金买不下全集，本月不把全集写成买单",
        "holdings": holdings,
        "sells": [r for r in holdings if r["action"] == "sell"],
        "watches": [r for r in holdings if any("只观察" in x for x in r["reasons"])],
    }


def apply_to_plan(plan: dict[str, Any], screen: dict[str, Any]) -> dict[str, Any]:
    """停掉自动新开。卖出只留下筛选命中的持仓。"""
    planned: dict[str, Any] = {}
    suppressed_opens: list[str] = []
    suppressed_sells: list[dict[str, Any]] = []
    for book, block in (plan.get("planned") or {}).items():
        block = dict(block or {})
        suppressed_opens.extend(
            str(r.get("ts_code")) for r in (block.get("open") or []) if r.get("ts_code")
        )
        suppressed_sells.extend({"book": book, **r} for r in (block.get("sell") or []))
        block["open"] = []
        block["sell"] = []
        planned[book] = block
    for row in screen.get("sells") or []:
        book = str(row["book"])
        planned.setdefault(book, {"open": [], "sell": []})
        planned[book].setdefault("sell", [])
        planned[book]["sell"].append({
            "ts_code": row["ts_code"],
            "name": row.get("name") or "",
            "shares": row.get("shares"),
            "reason": "；".join(row.get("reasons") or []),
            "source": "monthly_screen",
        })
    plan["planned"] = planned
    plan["planned_new_opens"] = []
    plan["suppressed_automatic_opens"] = suppressed_opens
    plan["suppressed_stale_sells"] = suppressed_sells
    plan["selection_mode"] = "monthly_screen"
    plan["monthly_screen"] = screen
    plan["asof"] = screen.get("signal_date") or plan.get("asof")
    _ph = plan.get("phase_lens_signal_date")
    plan["phase_is_stale"] = bool(_ph) and _ph != plan["asof"]
    plan["exec_date"] = ""
    plan["exec_when"] = "下一交易日 14:30-14:50"
    plan["source"] = "monthly_screen_20261005"
    plan["score_used_as_rank"] = False
    plan["note"] = (
        "2026-10-05 起选股是月度筛选：数据齐、连续两日收盘<MA20 或成本−10% 才卖、"
        "分数不排序。高分剔除分位未设定，本计划不砍高分。"
        "自动新开（分数榜、B 填、浪前）已从 planned.open 拿掉。"
        "通过筛选的集合等权是口径，不在这一次把全集买进。"
        "逻辑坏和灾难仍由人工写进卖出，脚本不替你判。"
    )
    return plan
