# -*- coding: utf-8 -*-
"""威科夫三指标实验：相对量、箱体宽度、弹簧。

audit-only。配方事先写死。不写 score_v3。不进 monday_e_plan / B。
60 日是箱体回看，不是评价窗。评价用全历史 + 样本内/对照，近 60 个交易日只汇报。

用法：
  .venv/bin/python test_wyckoff_spring.py
  .venv/bin/python wyckoff_spring.py
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from flag_needle_tracker import date_split, purge_is_overlap
from universe import CANDIDATE_TS_CODES, STOCK_NAME_MAP
from v3_lead_overlay import compute_stage_flag_frame, limit_threshold

ROOT = Path(__file__).resolve().parent
PANEL = ROOT / "data" / "input_data_with_factors.csv"
OUT_MD = ROOT / "output" / "wyckoff_spring_backtest.md"
OUT_JSON = ROOT / "output" / "wyckoff_spring_backtest.json"

BOX_LOOKBACK = 60
BOX_WIDTH_MIN = 0.12
BOX_WIDTH_MAX = 0.40
SPRING_PEN_MIN = 0.005
SPRING_PEN_MAX = 0.08
SPRING_VOLR_MAX = 1.0
RECOVER_N = 3
LAST_SLICE_DAYS = 60
MIN_N_IS = 40
MIN_N_OOS = 20
MIN_OOS_RET = 0.01
FWD_HORIZONS = (5, 10)
IS_FRAC = 0.70
OOS_SHARE_TOL = 0.05  # 对照窗占日历比例容忍度（70/30 切分自检）

USECOLS = [
    "trade_date",
    "ts_code",
    "open",
    "high",
    "low",
    "close",
    "vol",
    "amount",
    "ret_1d",
    "ret_5d",
    "ret_20d",
    "bias_ma20",
    "buy_lg_amount",
    "sell_lg_amount",
]


def is_limit_down_ret(ts_code: str, ret: float | None) -> bool:
    if ret is None or pd.isna(ret):
        return False
    return float(ret) <= -limit_threshold(ts_code)


def _to_day(ts) -> pd.Timestamp:
    return pd.Timestamp(ts).normalize()


def detect_name(df: pd.DataFrame) -> list[dict[str, Any]]:
    """单票弹簧。箱体用当日之前 60 日高低；入场=确认日下一根收盘。"""
    if df is None or df.empty:
        return []
    out = df.copy()
    out["trade_date"] = pd.to_datetime(out["trade_date"]).dt.normalize()
    out = out.sort_values("trade_date").drop_duplicates("trade_date")
    n = len(out)
    if n < BOX_LOOKBACK + 2:
        return []
    high = pd.to_numeric(out["high"], errors="coerce").to_numpy(dtype=float)
    low = pd.to_numeric(out["low"], errors="coerce").to_numpy(dtype=float)
    close = pd.to_numeric(out["close"], errors="coerce").to_numpy(dtype=float)
    vol = pd.to_numeric(out["vol"], errors="coerce").to_numpy(dtype=float)
    dates = [_to_day(x) for x in out["trade_date"]]
    code = str(out["ts_code"].iloc[0])
    hits: list[dict[str, Any]] = []
    cooldown_until = -1
    for i in range(BOX_LOOKBACK, n):
        if i <= cooldown_until:
            continue
        prev = slice(i - BOX_LOOKBACK, i)
        rh = float(np.nanmax(high[prev]))
        rl = float(np.nanmin(low[prev]))
        mid = (rh + rl) / 2.0
        if not np.isfinite(rh) or not np.isfinite(rl) or mid <= 0:
            continue
        width = (rh - rl) / mid
        if width < BOX_WIDTH_MIN or width > BOX_WIDTH_MAX:
            continue
        prev_close = close[i - 1]
        if not np.isfinite(prev_close) or prev_close < rl or prev_close > rh:
            continue
        lo = low[i]
        cl = close[i]
        if not np.isfinite(lo) or not np.isfinite(cl) or lo >= rl:
            continue
        pen = (rl - lo) / rl
        if not (SPRING_PEN_MIN < pen <= SPRING_PEN_MAX):
            continue
        vol20 = float(np.nanmean(vol[i - 20 : i])) if i >= 20 else float(np.nanmean(vol[:i]))
        volr = float(vol[i] / (vol20 + 1e-8)) if np.isfinite(vol[i]) else np.nan
        if not np.isfinite(volr) or volr >= SPRING_VOLR_MAX:
            continue
        ret = cl / prev_close - 1.0 if prev_close else np.nan
        if is_limit_down_ret(code, ret):
            continue
        confirm_j = None
        for k in range(0, RECOVER_N):
            j = i + k
            if j >= n:
                break
            cj = close[j]
            if np.isfinite(cj) and cj >= rl:
                if k > 0 and is_limit_down_ret(
                    code, cj / close[j - 1] - 1.0 if close[j - 1] else np.nan
                ):
                    break
                confirm_j = j
                break
        if confirm_j is None:
            continue
        entry_j = confirm_j + 1
        if entry_j >= n:
            continue
        vol_sum = float(np.nansum(vol[prev]))
        vol_mult = vol_sum / ((vol20 + 1e-8) * BOX_LOOKBACK)
        hits.append(
            {
                "ts_code": code,
                "break_date": dates[i].date().isoformat(),
                "confirm_date": dates[confirm_j].date().isoformat(),
                "entry_date": dates[entry_j].date().isoformat(),
                "box_width": float(width),
                "box_vol_multiple": float(vol_mult),
                "volr_break": float(volr),
                "pen": float(pen),
                "recover_days": int(confirm_j - i + 1),
                "range_high": rh,
                "range_low": rl,
            }
        )
        cooldown_until = entry_j
    return hits


def _fwd_from(close: np.ndarray, entry_i: int, horizon: int) -> float | None:
    j = entry_i + horizon
    if entry_i < 0 or j >= len(close):
        return None
    a = close[entry_i]
    b = close[j]
    if not np.isfinite(a) or not np.isfinite(b) or a <= 0:
        return None
    return float(b / a - 1.0)


def _mean(xs: list[float | None]) -> float | None:
    vals = [float(x) for x in xs if x is not None and np.isfinite(x)]
    if not vals:
        return None
    return float(np.mean(vals))


def _pct(x: float | None) -> str:
    if x is None or not np.isfinite(x):
        return "na"
    return f"{x * 100:.2f}%"


def attach_forwards(
    hits: list[dict[str, Any]], panel: pd.DataFrame
) -> list[dict[str, Any]]:
    by_code: dict[str, pd.DataFrame] = {}
    for code, g in panel.groupby("ts_code", sort=False):
        by_code[str(code)] = g.sort_values("trade_date").reset_index(drop=True)
    dated = panel.copy()
    dated["trade_date"] = pd.to_datetime(dated["trade_date"]).dt.normalize()
    cal_s = [
        pd.Timestamp(d).date().isoformat() for d in sorted(dated["trade_date"].unique())
    ]
    day_eq: dict[str, dict[str, float | None]] = {}
    closes_by_day = {
        pd.Timestamp(d).date().isoformat(): g.set_index("ts_code")["close"]
        for d, g in dated.groupby("trade_date")
    }
    for i, day in enumerate(cal_s):
        rec: dict[str, float | None] = {}
        for h in FWD_HORIZONS:
            j = i + h
            if j >= len(cal_s):
                rec[f"eq_{h}d"] = None
                continue
            a = closes_by_day[day]
            b = closes_by_day[cal_s[j]]
            both = a.index.astype(str).intersection(b.index.astype(str))
            if len(both) == 0:
                rec[f"eq_{h}d"] = None
                continue
            aa = pd.to_numeric(a.reindex(both), errors="coerce")
            bb = pd.to_numeric(b.reindex(both), errors="coerce")
            r = bb / aa - 1.0
            rec[f"eq_{h}d"] = float(r.replace([np.inf, -np.inf], np.nan).mean())
        day_eq[day] = rec

    out = []
    for hit in hits:
        code = str(hit["ts_code"])
        g = by_code.get(code)
        if g is None:
            continue
        days = [pd.Timestamp(x).date().isoformat() for x in g["trade_date"]]
        try:
            entry_i = days.index(str(hit["entry_date"]))
        except ValueError:
            continue
        close = pd.to_numeric(g["close"], errors="coerce").to_numpy(dtype=float)
        row = dict(hit)
        for h in FWD_HORIZONS:
            row[f"fwd_{h}d"] = _fwd_from(close, entry_i, h)
        eq = day_eq.get(str(hit["entry_date"])) or {}
        for h in FWD_HORIZONS:
            row[f"eq_{h}d"] = eq.get(f"eq_{h}d")
            fv = row[f"fwd_{h}d"]
            ev = row[f"eq_{h}d"]
            row[f"ex_{h}d"] = (
                float(fv - ev) if fv is not None and ev is not None else None
            )
        out.append(row)
    return out


def _prep_flag_panel(panel: pd.DataFrame) -> pd.DataFrame:
    out = panel.copy()
    out["ts_code"] = out["ts_code"].astype(str)
    out["trade_date"] = pd.to_datetime(out["trade_date"])
    g = out.groupby("ts_code", sort=False)
    out["high10"] = g["close"].transform(lambda s: s.rolling(10, min_periods=5).max())
    out["high60"] = g["high"].transform(lambda s: s.rolling(60, min_periods=30).max())
    vol20 = g["vol"].transform(lambda s: s.rolling(20, min_periods=10).mean())
    out["volr"] = pd.to_numeric(out["vol"], errors="coerce") / (vol20 + 1e-8)
    if "ret_1d" not in out.columns:
        out["ret_1d"] = g["close"].pct_change(1)
    out["yest_ret"] = g["ret_1d"].shift(1)
    if "ret_20d" not in out.columns:
        out["ret_20d"] = g["close"].pct_change(20)
    lg = pd.to_numeric(out.get("buy_lg_amount"), errors="coerce") - pd.to_numeric(
        out.get("sell_lg_amount"), errors="coerce"
    )
    out["lg3"] = lg.groupby(out["ts_code"]).transform(
        lambda s: s.rolling(3, min_periods=3).sum()
    )
    streak = []
    n = 0
    prev = None
    for code, val in zip(out["ts_code"], lg):
        if code != prev:
            n = 0
            prev = code
        n = n + 1 if pd.notna(val) and val > 0 else 0
        streak.append(n)
    out["lg_consec"] = streak
    flags = compute_stage_flag_frame(out)
    for col in (
        "v3_prewave_setup",
        "v3_prewave_hard",
        "v3_lead_setup",
        "v3_accel_setup",
        "v3_lead_chase",
    ):
        out[col] = flags[col].astype(bool).to_numpy()
    return out


def attach_flag_overlap(
    hits: list[dict[str, Any]], flagged: pd.DataFrame
) -> list[dict[str, Any]]:
    snap = flagged.copy()
    snap["trade_date"] = pd.to_datetime(snap["trade_date"]).dt.normalize()
    snap["ts_code"] = snap["ts_code"].astype(str)
    snap["day"] = snap["trade_date"].dt.date.astype(str)
    idx = snap.set_index(["ts_code", "day"])
    out = []
    for hit in hits:
        key = (str(hit["ts_code"]), str(hit["confirm_date"]))
        row = dict(hit)
        if key in idx.index:
            rec = idx.loc[key]
            if isinstance(rec, pd.DataFrame):
                rec = rec.iloc[0]
            for col in (
                "v3_prewave_setup",
                "v3_prewave_hard",
                "v3_lead_setup",
                "v3_accel_setup",
                "v3_lead_chase",
            ):
                row[col] = bool(rec[col])
        else:
            for col in (
                "v3_prewave_setup",
                "v3_prewave_hard",
                "v3_lead_setup",
                "v3_accel_setup",
                "v3_lead_chase",
            ):
                row[col] = False
        out.append(row)
    return out


def _window_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)

    def col(name: str) -> list[float | None]:
        return [r.get(name) for r in rows]

    fwd5 = [x for x in col("fwd_5d") if x is not None]
    return {
        "n": n,
        "n_fwd5": len(fwd5),
        "fwd_5d": _mean(col("fwd_5d")),
        "fwd_10d": _mean(col("fwd_10d")),
        "ex_5d": _mean(col("ex_5d")),
        "ex_10d": _mean(col("ex_10d")),
        "volr_break": _mean(col("volr_break")),
        "box_width": _mean(col("box_width")),
        "n_prewave": int(sum(1 for r in rows if r.get("v3_prewave_setup"))),
        "n_lead": int(sum(1 for r in rows if r.get("v3_lead_setup"))),
        "n_accel": int(sum(1 for r in rows if r.get("v3_accel_setup"))),
        "n_chase": int(sum(1 for r in rows if r.get("v3_lead_chase"))),
    }


def b_gate(is_s: dict[str, Any], oos: dict[str, Any], inc: dict[str, Any]) -> dict[str, Any]:
    """对照窗两端都要过。近 60 日切片不进这扇门。"""
    reasons = []
    n_oos = int(oos.get("n_fwd5") or 0)
    if n_oos < MIN_N_OOS:
        reasons.append(f"对照 n={n_oos} < {MIN_N_OOS}")
    n_is = int(is_s.get("n_fwd5") or 0)
    if n_is < MIN_N_IS:
        reasons.append(f"样本内 n={n_is} < {MIN_N_IS}")
    oos_5 = oos.get("fwd_5d")
    is_5 = is_s.get("fwd_5d")
    if oos_5 is None or oos_5 < MIN_OOS_RET:
        reasons.append(f"对照 5d={_pct(oos_5)} < {MIN_OOS_RET:.0%}")
    if oos.get("ex_5d") is None or (oos.get("ex_5d") or 0) <= 0:
        reasons.append(f"对照超额 5d={_pct(oos.get('ex_5d'))} ≤ 0")
    if is_5 is None or is_5 <= 0:
        reasons.append(f"样本内 5d={_pct(is_5)} ≤ 0")
    inc_5 = inc.get("fwd_5d")
    if inc.get("n_fwd5", 0) >= 10 and (inc_5 is None or inc_5 <= 0):
        reasons.append(f"非 prewave 增量 5d={_pct(inc_5)} ≤ 0")
    passed = not reasons
    return {"pass": passed, "reasons": reasons, "live_b": False}


def split_self_check(
    cal: list[str],
    is_dates: set[str],
    oos_dates: set[str],
    hits: list[dict[str, Any]],
    is_s: dict[str, Any],
    oos_s: dict[str, Any],
    is_frac: float = IS_FRAC,
    tol: float = OOS_SHARE_TOL,
) -> dict[str, Any]:
    """切分自检：样本内/对照必须真的分开，否则整份统计作废。

    为什么存在
    ----------
    一次实跑里 is 与 oos 两行逐位相同（n 都是 1258、fwd_5d 都是 0.0042458），
    即 70/30 切分事实上没生效，却仍被当成「对照窗不过闸」的证据。
    此后所有窗口统计先过这道自检；不过就作废，不许拿来下结论。

    检查项：日历非空 / 两窗非空 / 两窗日期不相交 / 对照占比≈1-IS_FRAC /
    每个事件都落在某一窗内 / 两窗事件数之和=总数 / 两窗事件数不相同 /
    对照事件数不多于样本内。
    """
    problems: list[str] = []
    n_cal = len(cal)
    n_is, n_oos = len(is_dates), len(oos_dates)
    n_is_ev = int(is_s.get("n") or 0)
    n_oos_ev = int(oos_s.get("n") or 0)

    if n_cal == 0:
        problems.append("日历为空")
    if n_is == 0 or n_oos == 0:
        problems.append(f"有窗为空 is={n_is} oos={n_oos}")

    overlap = is_dates & oos_dates
    if overlap:
        problems.append(f"两窗日期相交 {len(overlap)} 天")

    share = (n_oos / n_cal) if n_cal else 0.0
    if n_cal and abs(share - (1.0 - is_frac)) > tol:
        problems.append(
            f"对照占比 {share:.1%} 偏离 {1.0 - is_frac:.0%} 超过 {tol:.0%}"
        )

    uncovered = 0
    purged_ev = 0
    purged_days = set(cal) - is_dates - oos_dates
    for h in hits:
        d = str(h.get("entry_date"))[:10]
        if d in oos_dates:
            continue
        if d in is_dates:
            continue
        if d in purged_days:
            purged_ev += 1  # purge 带内的日期被两窗同时剔除，属正常损耗
            continue
        uncovered += 1
    if uncovered:
        problems.append(f"{uncovered} 个事件不在日历内")

    if hits and n_is_ev + n_oos_ev + purged_ev != len(hits):
        problems.append(
            f"窗内+purge+日历外事件数 {n_is_ev + n_oos_ev + purged_ev} ≠ 事件总数 {len(hits)}"
        )
    if hits and n_is_ev == n_oos_ev:
        problems.append(f"两窗事件数相同（切分未生效签名）n={n_is_ev}")
    if hits and n_oos_ev > n_is_ev:
        problems.append(f"对照事件数 {n_oos_ev} 多于样本内 {n_is_ev}（比例反了）")

    return {
        "ok": not problems,
        "problems": problems,
        "checks": {
            "calendar_n": n_cal,
            "is_days": n_is,
            "oos_days": n_oos,
            "purged_days": len(purged_days),
            "oos_share": round(share, 4),
            "expected_oos_share": round(1.0 - is_frac, 4),
            "is_events": n_is_ev,
            "oos_events": n_oos_ev,
            "purged_events": purged_ev,
            "events_total": len(hits),
            "uncovered_events": uncovered,
            "overlap_days": len(overlap),
        },
        "fail_closed": True,
    }


def load_panel() -> pd.DataFrame:
    df = pd.read_csv(PANEL, usecols=lambda c: c in USECOLS)
    df["ts_code"] = df["ts_code"].astype(str)
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values(["ts_code", "trade_date"])
    return df


def run() -> dict[str, Any]:
    panel = load_panel()
    hits: list[dict[str, Any]] = []
    for _, g in panel.groupby("ts_code", sort=False):
        hits.extend(detect_name(g))
    hits = attach_forwards(hits, panel)
    flagged = _prep_flag_panel(panel)
    hits = attach_flag_overlap(hits, flagged)

    cal = sorted({str(d)[:10] for d in panel["trade_date"].astype(str)})
    is_dates, oos_dates = date_split(cal, IS_FRAC)
    is_dates = purge_is_overlap(is_dates, oos_dates, cal)
    last60 = set(cal[-LAST_SLICE_DAYS:])

    def pick(dates: set[str]) -> list[dict[str, Any]]:
        return [h for h in hits if str(h.get("entry_date"))[:10] in dates]

    all_s = _window_stats(hits)
    is_s = _window_stats(pick(is_dates))
    oos_s = _window_stats(pick(oos_dates))
    slice_s = _window_stats(pick(last60))
    inc_rows = [
        h
        for h in pick(oos_dates)
        if not h.get("v3_prewave_setup") and not h.get("v3_prewave_hard")
    ]
    inc_s = _window_stats(inc_rows)
    chk = split_self_check(cal, is_dates, oos_dates, hits, is_s, oos_s)
    gate = b_gate(is_s, oos_s, inc_s)
    if not chk["ok"]:
        gate["pass"] = False
        gate["reasons"] = ["切分自检未过：" + "；".join(chk["problems"])] + list(
            gate["reasons"]
        )

    latest = cal[-1] if cal else None
    names = []
    for h in sorted(hits, key=lambda r: r.get("entry_date") or "", reverse=True)[:15]:
        names.append(
            {
                "name": STOCK_NAME_MAP.get(h["ts_code"], h["ts_code"]),
                "ts_code": h["ts_code"],
                "entry_date": h["entry_date"],
                "fwd_5d": h.get("fwd_5d"),
                "ex_5d": h.get("ex_5d"),
                "prewave": bool(h.get("v3_prewave_setup")),
                "lead": bool(h.get("v3_lead_setup")),
                "accel": bool(h.get("v3_accel_setup")),
            }
        )
    report = {
        "asof": latest,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "spec": {
            "box_lookback": BOX_LOOKBACK,
            "box_width": [BOX_WIDTH_MIN, BOX_WIDTH_MAX],
            "pen": [SPRING_PEN_MIN, SPRING_PEN_MAX],
            "volr_max": SPRING_VOLR_MAX,
            "recover_n": RECOVER_N,
            "entry": "confirm_next_close",
            "writes_score_v3": False,
            "fills_b": False,
        },
        "universe_n": int(panel["ts_code"].nunique()),
        "calendar_n": len(cal),
        "split": {
            "is_frac": IS_FRAC,
            "is_range": [min(is_dates), max(is_dates)] if is_dates else None,
            "oos_range": [min(oos_dates), max(oos_dates)] if oos_dates else None,
            "is_days": len(is_dates),
            "oos_days": len(oos_dates),
        },
        "split_check": chk,
        "all": all_s,
        "is": is_s,
        "oos": oos_s,
        "last_60_sessions": slice_s,
        "oos_not_prewave": inc_s,
        "b_gate": gate,
        "recent": names,
    }
    return report


def _split_line(report: dict[str, Any]) -> str:
    """切分自检的单行摘要（写进 md，便于人工一眼复核）。"""
    chk = report.get("split_check") or {}
    sp = report.get("split") or {}
    c = chk.get("checks") or {}
    is_rng = sp.get("is_range") or ["?", "?"]
    oos_rng = sp.get("oos_range") or ["?", "?"]
    head = "过" if chk.get("ok") else "未过（本次两窗统计作废，不许下结论）"
    txt = (
        f"{head}。样本内 {c.get('is_days', 0)} 日（{is_rng[0]}→{is_rng[1]}）"
        f" · 对照 {c.get('oos_days', 0)} 日（{oos_rng[0]}→{oos_rng[1]}）"
        f" · 事件 {c.get('is_events', 0)}/{c.get('oos_events', 0)}"
        f" · 相交 {c.get('overlap_days', 0)} 日"
        f" · purge 内事件 {c.get('purged_events', 0)}"
        f" · 日历外事件 {c.get('uncovered_events', 0)}"
    )
    probs = chk.get("problems") or []
    if probs:
        txt += "。" + "；".join(probs)
    return txt


def _stat_line(label: str, s: dict[str, Any]) -> str:
    return (
        f"| {label} | {s.get('n', 0)} | {s.get('n_fwd5', 0)} | "
        f"{_pct(s.get('fwd_5d'))} | {_pct(s.get('ex_5d'))} | "
        f"{_pct(s.get('fwd_10d'))} | {_pct(s.get('ex_10d'))} | "
        f"{s.get('n_prewave', 0)} | {s.get('n_lead', 0)} | {s.get('n_accel', 0)} |"
    )


def format_md(report: dict[str, Any]) -> str:
    gate = report["b_gate"]
    verdict = "过闸（仍不自动进 B，只是允许人工再议）" if gate["pass"] else "不过闸，不进 B"
    reasons = gate.get("reasons") or []
    reason_txt = "；".join(reasons) if reasons else "对照 5d、超额、样本数、增量均过"
    lines = [
        f"# 威科夫弹簧实验 · {report.get('asof')}",
        "",
        "> audit-only。不写 score_v3。不进 monday_e_plan / B。",
        "> 60 日是箱体回看，不是评价窗。近 60 个交易日切片只汇报。",
        "",
        f"**B 门：{verdict}。** {reason_txt}",
        "",
        "## 冻结配方",
        "",
        f"- 相对量：突破日 vol / 前 20 日均量 < {SPRING_VOLR_MAX}（复用 volr，不另造指标）",
        f"- 箱体：前 {BOX_LOOKBACK} 日高低宽度 {BOX_WIDTH_MIN:.0%}–{BOX_WIDTH_MAX:.0%}，昨收在箱内",
        f"- Spring：假破下沿 {SPRING_PEN_MIN:.1%}–{SPRING_PEN_MAX:.0%}，{RECOVER_N} 日内收盘回到箱内，跌停排除",
        "- 入场：确认日下一根收盘（T+1，不是弹簧当天）",
        "",
        "## 窗口",
        "",
        "| 窗 | n | 已到期5d | 5d | 超额5d | 10d | 超额10d | ∩prewave | ∩lead | ∩accel |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        _stat_line("全历史", report["all"]),
        _stat_line("样本内 70%", report["is"]),
        _stat_line("对照 30%", report["oos"]),
        _stat_line("近60交易日（只汇报）", report["last_60_sessions"]),
        _stat_line("对照且非浪前", report["oos_not_prewave"]),
        "",
        f"池 {report.get('universe_n')} 只 · 日历 {report.get('calendar_n')} 日。",
        "",
        ("**切分自检**：" + _split_line(report)),
        "",
        "## 最近 15 次（按入场日）",
        "",
        "| 名称 | 代码 | 入场 | 5d | 超额5d | 浪前 | 缩量回踩 | 升势 |",
        "|---|---|---|---:|---:|---|---|---|",
    ]
    for r in report.get("recent") or []:
        lines.append(
            f"| {r['name']} | {r['ts_code']} | {r['entry_date']} | "
            f"{_pct(r.get('fwd_5d'))} | {_pct(r.get('ex_5d'))} | "
            f"{'Y' if r.get('prewave') else ''} | "
            f"{'Y' if r.get('lead') else ''} | "
            f"{'Y' if r.get('accel') else ''} |"
        )
    lines += ["", f"生成 {report.get('generated_at')}", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Wyckoff spring honest backtest")
    parser.add_argument("--json-only", action="store_true")
    args = parser.parse_args()
    report = run()
    OUT_JSON.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    md = format_md(report)
    if not args.json_only:
        OUT_MD.write_text(md, encoding="utf-8")
        print(md)
    print("wrote", OUT_JSON)
    if not args.json_only:
        print("wrote", OUT_MD)
    chk = report.get("split_check") or {}
    if not chk.get("ok", True):
        print(
            "SPLIT SELF-CHECK FAILED（两窗统计作废）: "
            + "；".join(chk.get("problems") or []),
            file=sys.stderr,
        )
        sys.exit(2)


if __name__ == "__main__":
    main()
