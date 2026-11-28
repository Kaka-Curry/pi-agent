# -*- coding: utf-8 -*-
"""旗内事先写死的「特点」切片：趋势强度、柱相对交叉、量、乖离。

audit-only。样本内定榜，对照窗只汇报。不写回 score_v3。

用法：
  .venv/bin/python flag_needle_conditions.py
  .venv/bin/python flag_needle_conditions.py --date 20260908
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from flag_needle_lens import (
    ENRICHED,
    RECIPE_BY_FLAG,
    _dir_col,
    _iso,
    _load_enriched,
    _yyyymmdd,
    latest_trade_date,
)
from flag_needle_tracker import (
    MIN_N_IS,
    TRACK_FLAGS,
    _as_bool,
    _mean,
    _mean_zh,
    date_split,
    eval_combo,
    fill_fwd_5d,
    load_ledger,
    pick_winners,
    purge_is_overlap,
)

ROOT = Path(__file__).resolve().parent
OUT_JSON = ROOT / "output" / "flag_needle_conditions.json"
OUT_MD = ROOT / "output" / "flag_needle_conditions.md"

NEAR_MA20 = 0.05
EXT_MA20 = 0.08

ConditionFn = Callable[[pd.DataFrame], pd.Series]


def _cond_adx_chop(df: pd.DataFrame) -> pd.Series:
    return _dir_col(df, "ADX") == 0


def _cond_adx_up(df: pd.DataFrame) -> pd.Series:
    return _dir_col(df, "ADX") == 1


def _cond_adx_dn(df: pd.DataFrame) -> pd.Series:
    return _dir_col(df, "ADX") == -1


def _cond_macd_buy(df: pd.DataFrame) -> pd.Series:
    return _dir_col(df, "MACD") == 1


def _cond_hist_buy(df: pd.DataFrame) -> pd.Series:
    return _dir_col(df, "MACD_Trend") == 1


def _cond_hist_not_sell(df: pd.DataFrame) -> pd.Series:
    return _dir_col(df, "MACD_Trend") != -1


def _cond_hist_buy_macd_not_buy(df: pd.DataFrame) -> pd.Series:
    return (_dir_col(df, "MACD_Trend") == 1) & (_dir_col(df, "MACD") != 1)


def _cond_obv_not_sell(df: pd.DataFrame) -> pd.Series:
    return _dir_col(df, "OBV") != -1


def _cond_mom_not_sell(df: pd.DataFrame) -> pd.Series:
    return _dir_col(df, "Momentum") != -1


def _cond_rsi_not_sell(df: pd.DataFrame) -> pd.Series:
    return _dir_col(df, "RSI") != -1


def _cond_macd_obv_ex(df: pd.DataFrame) -> pd.Series:
    return (_dir_col(df, "MACD") != -1) & (_dir_col(df, "OBV") != -1)


def _num_col(df: pd.DataFrame, name: str) -> pd.Series:
    if name not in df.columns:
        return pd.Series(np.nan, index=df.index, dtype=float)
    return pd.to_numeric(df[name], errors="coerce")


def _cond_near_ma20(df: pd.DataFrame) -> pd.Series:
    return _num_col(df, "bias_ma20").abs() <= NEAR_MA20


def _cond_below_ma20(df: pd.DataFrame) -> pd.Series:
    return _num_col(df, "bias_ma20") < 0


def _cond_above_ma20(df: pd.DataFrame) -> pd.Series:
    return _num_col(df, "bias_ma20") >= 0


def _cond_extended(df: pd.DataFrame) -> pd.Series:
    return _num_col(df, "bias_ma20") > EXT_MA20


def _cond_ret20_down(df: pd.DataFrame) -> pd.Series:
    return _num_col(df, "ret_20d") <= -0.15


CONDITIONS: list[tuple[str, str, ConditionFn]] = [
    ("adx_chop", "ADX盘整", _cond_adx_chop),
    ("adx_up", "ADX多头趋势", _cond_adx_up),
    ("adx_dn", "ADX空头趋势", _cond_adx_dn),
    ("hist_buy", "柱买", _cond_hist_buy),
    ("hist_not_sell", "柱非卖", _cond_hist_not_sell),
    ("hist_buy_macd_not_buy", "柱买但DIF未金叉", _cond_hist_buy_macd_not_buy),
    ("macd_buy", "MACD金叉/买", _cond_macd_buy),
    ("obv_not_sell", "OBV非卖", _cond_obv_not_sell),
    ("mom_not_sell", "Momentum非卖", _cond_mom_not_sell),
    ("rsi_not_sell", "RSI非卖", _cond_rsi_not_sell),
    ("macd_obv_ex", "排除MACD+OBV卖", _cond_macd_obv_ex),
    ("near_ma20", "贴近MA20(|bias|≤5%)", _cond_near_ma20),
    ("below_ma20", "收盘<MA20", _cond_below_ma20),
    ("above_ma20", "收盘≥MA20", _cond_above_ma20),
    ("extended", "乖离>8%", _cond_extended),
    ("ret20_down", "20日跌幅≥15%", _cond_ret20_down),
]
COND_BY_ID = {cid: (zh, fn) for cid, zh, fn in CONDITIONS}


def condition_mask(df: pd.DataFrame, cond_id: str) -> pd.Series:
    if cond_id not in COND_BY_ID:
        raise KeyError(cond_id)
    _, fn = COND_BY_ID[cond_id]
    m = fn(df)
    return m.fillna(False).astype(bool)


def attach_location(ledger: pd.DataFrame, prices: pd.DataFrame) -> pd.DataFrame:
    out = ledger.copy()
    out["ts_code"] = out["ts_code"].astype(str).str.upper()
    out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.strftime("%Y-%m-%d")
    px = prices.copy()
    px["ts_code"] = px["ts_code"].astype(str).str.upper()
    px["trade_date"] = pd.to_datetime(px["trade_date"]).dt.strftime("%Y-%m-%d")
    keep = ["ts_code", "trade_date"]
    for c in ("bias_ma20", "ret_20d"):
        if c in px.columns:
            keep.append(c)
    loc = px[keep].drop_duplicates(["ts_code", "trade_date"], keep="last")
    merged = out.merge(loc, on=["ts_code", "trade_date"], how="left", suffixes=("", "_px"))
    return merged


def search_flag_conditions(
    df: pd.DataFrame,
    flag: str,
    *,
    is_dates: set[str],
    oos_dates: set[str],
) -> list[dict[str, Any]]:
    if flag not in df.columns:
        return []
    work = df.loc[_as_bool(df[flag])].copy()
    if work.empty or "fwd_5d" not in work.columns:
        return []
    fwd = pd.to_numeric(work["fwd_5d"], errors="coerce")
    work = work.loc[np.isfinite(fwd.to_numpy())]
    if work.empty:
        return []
    dcol = work["trade_date"].astype(str).str[:10]
    is_m = dcol.isin(is_dates)
    oos_m = dcol.isin(oos_dates)
    is_fwd = pd.to_numeric(work.loc[is_m, "fwd_5d"], errors="coerce")
    oos_fwd = pd.to_numeric(work.loc[oos_m, "fwd_5d"], errors="coerce")
    base_is = _mean(is_fwd)
    base_oos = _mean(oos_fwd)
    rows: list[dict[str, Any]] = []
    for cid, zh, _fn in CONDITIONS:
        mask = condition_mask(work, cid)
        is_s = eval_combo(is_fwd, mask.loc[is_m], base_is) if is_m.any() else {"n": 0, "mean_5d": None, "gap": None}
        oos_s = eval_combo(oos_fwd, mask.loc[oos_m], base_oos) if oos_m.any() else {"n": 0, "mean_5d": None, "gap": None}
        if is_s["n"] < MIN_N_IS:
            continue
        rows.append(
            {
                "flag": flag,
                "label": RECIPE_BY_FLAG[flag]["label"],
                "cond_id": cid,
                "cond_zh": zh,
                "combo": cid,
                "combo_zh": zh,
                "n_is": is_s["n"],
                "mean_is": is_s["mean_5d"],
                "gap_is": is_s["gap"],
                "n_oos": oos_s["n"],
                "mean_oos": oos_s["mean_5d"],
                "gap_oos": oos_s["gap"],
                "n_flag_is": int(is_m.sum()),
                "n_flag_oos": int(oos_m.sum()),
                "base_is": base_is,
                "base_oos": base_oos,
            }
        )
    rows.sort(
        key=lambda r: (
            r["gap_is"] is None,
            -(r["gap_is"] if r["gap_is"] is not None else -999),
            -(r["n_is"] or 0),
        )
    )
    return rows


def render_markdown(payload: dict[str, Any]) -> str:
    asof = payload.get("asof") or ""
    n_led = payload.get("n_ledger", 0)
    n_exp = payload.get("n_expired", 0)
    lines = [
        "## 旗×条件切片（audit-only）",
        "",
        f"> 数据日 **{asof}** ｜ 账本 {n_led} 行 ｜ 5d 已到期 {n_exp} ｜ "
        "事先写死的特点 ｜ 样本内定榜 / 对照只读 ｜ **不写回 score_v3**",
        "",
        "特点=趋势强度（ADX）/ 柱相对金叉（别等 0 轴）/ 量 / 乖离。gap = 条件下 5d − 旗单独 5d。",
        "",
        "### 各旗样本内领先条件（对照窗只读）",
        "",
        "| 旗 | 条件 | 对照n | 对照5d | vs旗 | 样本内差 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    winners = payload.get("winners") or {}
    any_row = False
    for flag in TRACK_FLAGS:
        label = RECIPE_BY_FLAG[flag]["label"]
        rows = winners.get(flag) or []
        if not rows:
            lines.append(f"| {label} | — | — | — | — | 样本不足 |")
            continue
        for rec in rows:
            any_row = True
            lines.append(
                f"| {label} | {rec.get('cond_zh')} | {rec.get('n_oos', 0)} | "
                f"{_mean_zh(rec.get('mean_oos'))} | {_mean_zh(rec.get('gap_oos'))} | "
                f"{_mean_zh(rec.get('gap_is'))} |"
            )
    if not any_row:
        lines += ["", "> 样本内还不够，先记账。"]
    err = payload.get("error")
    if err:
        lines += ["", f"> 警告：{err}"]
    lines += ["", "不改 monday_e_plan，不写 score_v3。", ""]
    return "\n".join(lines)


def run(*, asof: str | None = None) -> dict[str, Any]:
    d = latest_trade_date(asof)
    warnings: list[str] = []
    ledger = load_ledger()
    if ledger.empty:
        warnings.append("账本空，先跑 flag_needle_tracker.py")
        payload = {
            "asof": _iso(d),
            "error": "; ".join(warnings),
            "winners": {},
            "ranked": {},
            "n_ledger": 0,
            "n_expired": 0,
            "writes_main_chain": False,
        }
        OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
        OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        OUT_MD.write_text(render_markdown(payload), encoding="utf-8")
        return payload

    prices = _load_enriched() if ENRICHED.is_file() else pd.DataFrame()
    if prices.empty:
        warnings.append("enriched 缺失，无乖离切片")
    else:
        ledger = fill_fwd_5d(ledger, prices)
        ledger = attach_location(ledger, prices)

    fwd_num = pd.to_numeric(ledger["fwd_5d"], errors="coerce")
    expired = ledger.loc[np.isfinite(fwd_num.to_numpy())]
    dates = expired["trade_date"].astype(str).tolist() if not expired.empty else []
    calendar = (
        prices["trade_date"].astype(str).str[:10].tolist()
        if not prices.empty and "trade_date" in prices.columns
        else dates
    )
    is_dates, oos_dates = date_split(dates)
    is_dates = purge_is_overlap(is_dates, oos_dates, calendar)
    ranked: dict[str, list[dict[str, Any]]] = {}
    winners: dict[str, list[dict[str, Any]]] = {}
    for flag in TRACK_FLAGS:
        rows = search_flag_conditions(expired, flag, is_dates=is_dates, oos_dates=oos_dates)
        ranked[flag] = rows
        winners[flag] = pick_winners(rows)

    payload = {
        "asof": _iso(d),
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "writes_main_chain": False,
        "audit_only": True,
        "n_ledger": int(len(ledger)),
        "n_expired": int(len(expired)),
        "n_is_dates": len(is_dates),
        "n_oos_dates": len(oos_dates),
        "winners": winners,
        "ranked": ranked,
        "error": "; ".join(warnings) if warnings else None,
        "select_on": "gap_is",
        "report_on": "gap_oos",
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    OUT_MD.write_text(render_markdown(payload), encoding="utf-8")
    return payload


def format_recap_section(as_of: str | None = None) -> str:
    try:
        return render_markdown(run(asof=_yyyymmdd(as_of) if as_of else None))
    except Exception as exc:
        return (
            "## 旗×条件切片（audit-only）\n\n"
            f"> 生成失败：{exc}。可手动运行 `python flag_needle_conditions.py`。\n"
        )


def main() -> None:
    p = argparse.ArgumentParser(description="旗×条件切片（不改 score_v3）")
    p.add_argument("--date", default=None)
    p.add_argument("--section", action="store_true")
    args = p.parse_args()
    if args.section:
        print(format_recap_section(args.date))
        return
    payload = run(asof=args.date)
    print(render_markdown(payload))
    print(f"wrote {OUT_MD}")


if __name__ == "__main__":
    main()
