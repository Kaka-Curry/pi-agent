# -*- coding: utf-8 -*-
"""旗×针组合账本：每日追加、5d 到期结算、旗内搜排除/买入组合。

audit-only，不写回 score_v3。组合只在单面旗内搜（单针排除卖、单针要求买、两针都排除卖），
样本内 70% 日期打分、后 30% 作对照，避免把同一窗既当发现又当证据。

用法：
  .venv/bin/python flag_needle_tracker.py
  .venv/bin/python flag_needle_tracker.py --date 20260907
"""
from __future__ import annotations

import argparse
import itertools
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from flag_needle_lens import (
    ALL_NEEDLES,
    ENRICHED,
    ENRICHED_USE,
    FLAG_COLS,
    RECIPE_BY_FLAG,
    _concat_technicals,
    _dir_col,
    _iso,
    _load_all,
    _load_enriched,
    _load_tech,
    _tech_snapshot_dates,
    _yyyymmdd,
    attach_confirms,
    build_history_frame,
    join_latest,
    latest_trade_date,
    tag_lead_flags,
)

ROOT = Path(__file__).resolve().parent
LEDGER = ROOT / "output" / "flag_needle_ledger.csv"
OUT_JSON = ROOT / "output" / "flag_needle_combo_scoreboard.json"
OUT_MD = ROOT / "output" / "flag_needle_combo_scoreboard.md"

TRACK_FLAGS = (
    "v3_lead_setup",
    "v3_prewave_setup",
    "v3_prewave_hard",
    "v3_washout_setup",
)
IS_FRAC = 0.70
MIN_N_IS = 40
MIN_N_OOS = 20
TOP_K = 3


def keep_mask(df: pd.DataFrame, needles: tuple[str, ...], kind: str) -> pd.Series:
    m = pd.Series(True, index=df.index)
    for col in needles:
        d = _dir_col(df, col)
        if kind == "ex":
            m &= d != -1
        elif kind == "buy":
            m &= d == 1
        else:
            raise ValueError(kind)
    return m


def combo_id(kind: str, needles: tuple[str, ...]) -> str:
    return f"{kind}:{'+'.join(needles)}"


def combo_zh(kind: str, needles: tuple[str, ...]) -> str:
    names = "+".join(needles)
    if kind == "ex":
        return f"排除{names}卖"
    return f"要求{names}买"


def _as_bool(s: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(s):
        return s.fillna(False)
    if pd.api.types.is_numeric_dtype(s):
        return s.fillna(0).ne(0)
    return s.astype(str).str.lower().isin(("true", "1", "yes"))


def _mean(xs: pd.Series) -> float | None:
    v = pd.to_numeric(xs, errors="coerce")
    v = v[np.isfinite(v)]
    if v.empty:
        return None
    return float(v.mean())


def date_split(dates: list[str], is_frac: float = IS_FRAC) -> tuple[set[str], set[str]]:
    uniq = sorted({str(d)[:10] for d in dates})
    if len(uniq) < 8:
        return set(uniq), set()
    cut = max(1, int(round(len(uniq) * is_frac)))
    cut = min(cut, len(uniq) - 1)
    return set(uniq[:cut]), set(uniq[cut:])


def plus5_date(calendar: list[str], day: str) -> str | None:
    cal = sorted({str(d)[:10] for d in calendar})
    pos = {d: i for i, d in enumerate(cal)}
    i = pos.get(str(day)[:10])
    if i is None or i + 5 >= len(cal):
        return None
    return cal[i + 5]


def purge_is_overlap(is_dates: set[str], oos_dates: set[str], calendar: list[str]) -> set[str]:
    """Drop IS dates whose +5 session lands in the confirmation window."""
    if not oos_dates:
        return set(is_dates)
    kept: set[str] = set()
    for d in is_dates:
        nxt = plus5_date(calendar, d)
        if nxt is None or nxt not in oos_dates:
            kept.add(d)
    return kept


def eval_combo(
    fwd: pd.Series,
    mask: pd.Series,
    base_mean: float | None,
) -> dict[str, Any]:
    m = mask.reindex(fwd.index).fillna(False).astype(bool)
    n = int(m.sum())
    mean = _mean(fwd.loc[m])
    gap = None if mean is None or base_mean is None else float(mean - base_mean)
    return {"n": n, "mean_5d": mean, "gap": gap}


def candidate_combos(needles: tuple[str, ...] = ALL_NEEDLES) -> list[tuple[str, tuple[str, ...]]]:
    out: list[tuple[str, tuple[str, ...]]] = []
    for n in needles:
        out.append(("ex", (n,)))
        out.append(("buy", (n,)))
    for a, b in itertools.combinations(needles, 2):
        out.append(("ex", (a, b)))
    return out


def search_flag(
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
    finite = np.isfinite(fwd.to_numpy())
    work = work.loc[finite]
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
    for kind, needles in candidate_combos():
        mask = keep_mask(work, needles, kind)
        is_s = eval_combo(is_fwd, mask.loc[is_m], base_is) if is_m.any() else {"n": 0, "mean_5d": None, "gap": None}
        oos_s = eval_combo(oos_fwd, mask.loc[oos_m], base_oos) if oos_m.any() else {"n": 0, "mean_5d": None, "gap": None}
        if is_s["n"] < MIN_N_IS:
            continue
        rows.append(
            {
                "flag": flag,
                "label": RECIPE_BY_FLAG[flag]["label"],
                "combo": combo_id(kind, needles),
                "combo_zh": combo_zh(kind, needles),
                "kind": kind,
                "needles": list(needles),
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


def pick_winners(rows: list[dict[str, Any]], k: int = TOP_K) -> list[dict[str, Any]]:
    usable = [r for r in rows if r.get("n_is", 0) >= MIN_N_IS and r.get("gap_is") is not None]
    usable.sort(key=lambda r: (-(r["gap_is"] or 0), -(r.get("n_is") or 0)))
    return usable[:k]


def ledger_columns() -> list[str]:
    return ["trade_date", "ts_code", "name", "close", *FLAG_COLS, *ALL_NEEDLES, "fwd_5d"]


def normalize_ledger(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["ts_code"] = out["ts_code"].astype(str).str.upper()
    out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.strftime("%Y-%m-%d")
    for c in ledger_columns():
        if c not in out.columns:
            out[c] = pd.NA
    return out[ledger_columns()]


def append_rows(ledger: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    a = normalize_ledger(ledger) if not ledger.empty else normalize_ledger(pd.DataFrame(columns=ledger_columns()))
    b = normalize_ledger(new)
    both = pd.concat([a, b], ignore_index=True)
    both = both.drop_duplicates(["trade_date", "ts_code"], keep="last")
    return both.sort_values(["trade_date", "ts_code"]).reset_index(drop=True)


def fill_fwd_5d(ledger: pd.DataFrame, prices: pd.DataFrame) -> pd.DataFrame:
    out = normalize_ledger(ledger)
    px = prices.copy()
    px["ts_code"] = px["ts_code"].astype(str).str.upper()
    px["trade_date"] = pd.to_datetime(px["trade_date"])
    px = px.sort_values(["ts_code", "trade_date"])
    g = px.groupby("ts_code", sort=False)
    px["fwd_5d"] = g["close"].shift(-5) / px["close"] - 1.0
    look = px[["ts_code", "trade_date", "fwd_5d"]].copy()
    look["trade_date"] = look["trade_date"].dt.strftime("%Y-%m-%d")
    merged = out.drop(columns=["fwd_5d"]).merge(look, on=["ts_code", "trade_date"], how="left")
    return merged[ledger_columns()]


def rows_from_join(joined: pd.DataFrame) -> pd.DataFrame:
    work = joined.copy()
    work["ts_code"] = work["ts_code"].astype(str).str.upper()
    if "trade_date" in work.columns:
        work["trade_date"] = pd.to_datetime(work["trade_date"]).dt.strftime("%Y-%m-%d")
    if "close" not in work.columns:
        work["close"] = pd.NA
    if "fwd_5d" not in work.columns:
        work["fwd_5d"] = pd.NA
    return normalize_ledger(work)


def load_ledger() -> pd.DataFrame:
    if not LEDGER.is_file():
        return pd.DataFrame(columns=ledger_columns())
    return normalize_ledger(pd.read_csv(LEDGER))


def save_ledger(df: pd.DataFrame) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    normalize_ledger(df).to_csv(LEDGER, index=False)


def _pct(x: float | None) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    return f"{x * 100:.1f}%"


def _mean_zh(x: float | None) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "—"
    return f"{x * 100:+.2f}%"


def render_markdown(payload: dict[str, Any]) -> str:
    asof = payload.get("asof") or ""
    n_led = payload.get("n_ledger", 0)
    n_exp = payload.get("n_expired", 0)
    lines = [
        "## 旗×针组合账本（audit-only）",
        "",
        f"> 数据日 **{asof}** ｜ 账本 {n_led} 行 ｜ 5d 已到期 {n_exp} ｜ "
        f"样本内选组合 / 对照后 {100-int(IS_FRAC*100)}% 只汇报 ｜ **不写回 score_v3**",
        "",
        "只在单面旗内搜：排除某针卖、要求某针买、两针都排除卖。"
        "样本内 gap 定榜；对照窗 gap 只汇报，不改名单。",
        "",
        "### 样本内领先组合（对照窗只读）",
        "",
        "| 旗 | 组合 | 对照n | 对照5d | vs旗 | 样本内5d差 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    winners = payload.get("winners") or {}
    any_row = False
    for flag in TRACK_FLAGS:
        label = RECIPE_BY_FLAG[flag]["label"]
        rows = winners.get(flag) or []
        if not rows:
            lines.append(f"| {label} | — | — | — | — | 对照样本不足 |")
            continue
        for rec in rows:
            any_row = True
            lines.append(
                f"| {label} | {rec.get('combo_zh')} | {rec.get('n_oos', 0)} | "
                f"{_mean_zh(rec.get('mean_oos'))} | {_mean_zh(rec.get('gap_oos'))} | "
                f"{_mean_zh(rec.get('gap_is'))} |"
            )
    if not any_row:
        lines += ["", "> 样本内还不够，先记账。"]
    err = payload.get("error")
    if err:
        lines += ["", f"> 警告：{err}"]
    lines += [
        "",
        f"账本 `{LEDGER.name}`。每日追加当日旗×针，到期后续算。不改 monday_e_plan，不写 score_v3。",
        "",
    ]
    return "\n".join(lines)


def run(*, asof: str | None = None) -> dict[str, Any]:
    d = latest_trade_date(asof)
    ledger = load_ledger()
    prices = _load_enriched() if ENRICHED.is_file() else pd.DataFrame()
    warnings: list[str] = []

    if ledger.empty and ENRICHED.is_file():
        tech_all = _concat_technicals(_tech_snapshot_dates())
        hist = build_history_frame(prices, tech_all)
        ledger = append_rows(ledger, rows_from_join(hist))

    all_df = _load_all(d)
    tech = _load_tech(d)
    if all_df.empty or tech.empty:
        warnings.append("当日信号或技术快照缺失，未追加")
    else:
        if "v3_prewave_hard" not in all_df.columns and ENRICHED.is_file():
            px = pd.read_csv(
                ENRICHED,
                usecols=lambda c: c in set(ENRICHED_USE) and c != "score_v3_reversal",
            )
            tagged = tag_lead_flags(all_df, px, pd.Timestamp(_iso(d)))
            all_df = all_df.copy()
            all_df["v3_prewave_hard"] = tagged["v3_prewave_hard"].to_numpy()
        today = attach_confirms(join_latest(all_df, tech))
        if "close" not in today.columns and "close" in tech.columns:
            today = today.merge(tech[["ts_code", "close"]], on="ts_code", how="left")
        ledger = append_rows(ledger, rows_from_join(today))

    if prices.empty:
        warnings.append("enriched 缺失，未结算 fwd_5d")
    else:
        ledger = fill_fwd_5d(ledger, prices)

    save_ledger(ledger)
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
        rows = search_flag(expired, flag, is_dates=is_dates, oos_dates=oos_dates)
        ranked[flag] = rows[:12]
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
    except Exception as ext:
        return (
            "## 旗×针组合账本（audit-only）\n\n"
            f"> 生成失败：{ext}。可手动运行 `python flag_needle_tracker.py`。\n"
        )


def main() -> None:
    p = argparse.ArgumentParser(description="旗×针组合账本（不改 score_v3）")
    p.add_argument("--date", default=None)
    p.add_argument("--section", action="store_true")
    args = p.parse_args()
    if args.section:
        print(format_recap_section(args.date))
        return
    payload = run(asof=args.date)
    print(render_markdown(payload))
    print(f"wrote {OUT_MD} · ledger {LEDGER}")


if __name__ == "__main__":
    main()
