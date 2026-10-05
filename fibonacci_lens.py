# -*- coding: utf-8 -*-
"""斐波那契回调/扩展透镜（audit-only，不写回 score_v3）。

复用 indicators.fibonacci_utils：只在能确认 60 日上升 swing 时标 38.2/50/61.8
回调带和 1.272/1.618 扩展目标。不是买单，也不进扫描过滤。

用法：
  .venv/bin/python fibonacci_lens.py
  .venv/bin/python fibonacci_lens.py --date 20260831
  .venv/bin/python fibonacci_lens.py --section
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from indicators.fibonacci_utils import (
    SWING_LOOKBACK_DEFAULT,
    SWING_MIN_RISE_PCT,
    compute_fib_extensions,
    enrich_row_with_fib,
)
from universe import STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"
OHLC_PATH = ROOT / "data" / "input_data.csv"
ALL_PATH = ROOT / "output" / "signal_demo_all.csv"
TOP10_PATH = ROOT / "output" / "signal_demo_top10.csv"
OUT_JSON = ROOT / "output" / "fibonacci_lens.json"
OUT_MD = ROOT / "output" / "fibonacci_lens.md"

ZONE_CN = {
    "near_618": "贴近 61.8% 回调带",
    "near_5": "贴近 50% 回调带",
    "near_382": "贴近 38.2% 回调带",
    "near_236": "贴近 23.6% 浅回调",
    "above_236": "浅回调 / 贴近前高",
    "below_618": "深于 61.8%，这段升浪支撑可能失效",
}

ELIGIBLE_TOP_N = 10


def _yyyymmdd(s: str | None) -> str:
    if not s:
        return datetime.now().strftime("%Y%m%d")
    return str(s).replace("-", "").replace("/", "")[:8]


def _iso(d: str) -> str:
    d = _yyyymmdd(d)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def latest_trade_date(prefer: str | None = None) -> str:
    if prefer:
        return _yyyymmdd(prefer)
    for path in (ALL_PATH, TOP10_PATH):
        if path.is_file():
            df = pd.read_csv(path, usecols=["trade_date"])
            if not df.empty:
                return _yyyymmdd(str(df["trade_date"].iloc[0]))
    return datetime.now().strftime("%Y%m%d")


def load_holdings() -> list[dict[str, Any]]:
    if not HOLDINGS_PATH.is_file():
        return []
    raw = json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for book in ("aggressive", "stable"):
        for h in (raw.get(book) or {}).get("holdings") or []:
            code = str(h.get("ts_code") or "").strip().upper()
            if not code:
                continue
            rows.append(
                {
                    "ts_code": code,
                    "name": str(h.get("name") or STOCK_NAME_MAP.get(code) or code),
                    "account": book,
                    "role": str(h.get("role") or ""),
                }
            )
    return rows


def _eligible_top(asof: str, n: int = ELIGIBLE_TOP_N) -> list[dict[str, Any]]:
    if not ALL_PATH.is_file():
        return []
    df = pd.read_csv(ALL_PATH)
    if df.empty:
        return []
    df["_d"] = df["trade_date"].astype(str).map(_yyyymmdd)
    day = df.loc[df["_d"] == asof].copy()
    if day.empty:
        return []
    elig = day["score_eligible_rank"].astype(str).str.lower() == "true"
    day = day.loc[elig].sort_values("rank_today_v3").head(n)
    out = []
    for _, r in day.iterrows():
        code = str(r["ts_code"]).strip().upper()
        out.append(
            {
                "ts_code": code,
                "name": str(r.get("name") or STOCK_NAME_MAP.get(code) or code),
                "elig_rank": int(r["rank_today_v3"]) if pd.notna(r.get("rank_today_v3")) else None,
            }
        )
    return out


def _load_ohlc(codes: set[str], asof: str) -> dict[str, pd.DataFrame]:
    if not OHLC_PATH.is_file() or not codes:
        return {}
    df = pd.read_csv(
        OHLC_PATH,
        usecols=["trade_date", "ts_code", "high", "low", "close"],
    )
    df["ts_code"] = df["ts_code"].astype(str).str.upper()
    df["_d"] = df["trade_date"].astype(str).map(_yyyymmdd)
    df = df.loc[df["ts_code"].isin(codes) & (df["_d"] <= asof)]
    df = df.sort_values(["ts_code", "_d"])
    return {code: g.reset_index(drop=True) for code, g in df.groupby("ts_code", sort=False)}


def _finite(v: Any) -> float | None:
    if v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):  # AUDIT-OK: _finite 数值清洗助手：非有限值返回 None，下游显式判空
        return None
    if not math.isfinite(x):
        return None
    return x


# 2026-09-05：异常不再静默吞掉。原实现里「数据不足 / 无信号」与「代码异常」
# 都走 _blank_row，在表格里长得一模一样 —— 整批异常时报告结构照常、行数照旧、
# 只是内容全空，没人发现（铁律 ①）。现在异常单独收集，run() 结束时汇总告警。
_ERRORS: list[dict[str, Any]] = []


def _record_error(meta: dict[str, Any], exc: BaseException) -> str:
    """记录一只标的的计算异常，返回异常详情字符串。"""
    detail = f"{type(exc).__name__}: {exc}"
    _ERRORS.append({
        "ts_code": meta.get("ts_code"),
        "name": meta.get("name"),
        "error": detail,
    })
    return detail


def _blank_row(meta: dict[str, Any], *, close: float | None, note: str,
               error: str | None = None) -> dict[str, Any]:
    """无有效计算结果的行。`ok=False` 让下游能区分「算出来了」与「没算出来」。"""
    return {
        **meta,
        "ok": False,
        "close": close,
        "swing_low": None,
        "swing_high": None,
        "fib_retrace_pct": None,
        "fib_zone": "",
        "note": note,
        "error": error,
        "fib_382": None,
        "fib_50": None,
        "fib_618": None,
        "ext_1272": None,
        "ext_1618": None,
    }


def _zone_note(rp: float, zone: str, close: float, ext: dict[float, float]) -> str:
    if rp < 0:
        t127 = _finite(ext.get(1.272))
        t161 = _finite(ext.get(1.618))
        bits = ["收盘高于摆动高点（扩展观察）"]
        if t127 is not None:
            if t127 != 0:
                bits.append(f"1.272≈{t127:.2f}（差 {(close / t127 - 1) * 100:+.1f}%）")
            else:
                bits.append("1.272≈0.00")
        if t161 is not None:
            bits.append(f"1.618≈{t161:.2f}")
        return "；".join(bits)
    return ZONE_CN.get(zone, zone or "无标签")


def _score_one(grp: pd.DataFrame, meta: dict[str, Any]) -> dict[str, Any]:
    try:
        return _compute_row(grp, meta)
    except Exception as exc:          # 异常留痕 + 汇总告警，不再静默吞掉
        px = None
        try:
            px = _finite(grp["close"].to_numpy(dtype=float)[-1])
        except Exception:
            px = None
        detail = _record_error(meta, exc)
        return _blank_row(meta, close=px,
                          note=f"计算失败（{type(exc).__name__}）", error=detail)


def _compute_row(grp: pd.DataFrame, meta: dict[str, Any]) -> dict[str, Any]:
    close = grp["close"].to_numpy(dtype=float)
    high = grp["high"].to_numpy(dtype=float)
    low = grp["low"].to_numpy(dtype=float)
    i = len(grp) - 1
    px = _finite(close[i])
    if px is None:
        return _blank_row(meta, close=None, note="收盘无效")
    raw: dict[str, Any] = {"close": px}
    enrich_row_with_fib(
        raw,
        price=px,
        low=low,
        high=high,
        i=i,
        include_extensions=True,
        lookback=SWING_LOOKBACK_DEFAULT,
        min_rise_pct=SWING_MIN_RISE_PCT,
    )
    rp = _finite(raw.get("fib_retrace_pct"))
    sl = _finite(raw.get("swing_low"))
    sh = _finite(raw.get("swing_high"))
    if rp is None or sl is None or sh is None:
        return _blank_row(
            meta,
            close=px,
            note="60 日内无清晰上升 swing（升幅不足或顺序不对）",
        )
    ext = compute_fib_extensions(sl, sh)
    zone = str(raw.get("fib_zone_label") or "")
    e127 = _finite(ext.get(1.272))
    e161 = _finite(ext.get(1.618))
    return {
        **meta,
        "ok": True,
        "close": round(px, 2),
        "swing_low": round(sl, 2),
        "swing_high": round(sh, 2),
        "fib_retrace_pct": round(rp, 4),
        "fib_zone": zone,
        "note": _zone_note(rp, zone, px, ext),
        "fib_382": None if _finite(raw.get("fib_retrace_0_382")) is None else round(float(raw["fib_retrace_0_382"]), 2),
        "fib_50": None if _finite(raw.get("fib_retrace_0_5")) is None else round(float(raw["fib_retrace_0_5"]), 2),
        "fib_618": None if _finite(raw.get("fib_retrace_0_618")) is None else round(float(raw["fib_retrace_0_618"]), 2),
        "ext_1272": None if e127 is None else round(e127, 2),
        "ext_1618": None if e161 is None else round(e161, 2),
    }


def run(asof: str | None = None) -> dict[str, Any]:
    d = latest_trade_date(asof)
    holdings = load_holdings()
    tops = _eligible_top(d)
    codes = {r["ts_code"] for r in holdings} | {r["ts_code"] for r in tops}
    ohlc = _load_ohlc(codes, d)

    def enrich(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for meta in items:
            grp = ohlc.get(meta["ts_code"])
            if grp is None or grp.empty:
                out.append(_blank_row(meta, close=None, note="无日线"))
                continue
            out.append(_score_one(grp, meta))
        return out

    _ERRORS.clear()
    hold_rows = enrich(holdings)
    top_rows = enrich(tops)
    total = len(hold_rows) + len(top_rows)
    n_ok = sum(1 for r in [*hold_rows, *top_rows] if r.get("ok"))
    payload = {
        "asof": _iso(d),
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "writes_main_chain": False,
        "audit_only": True,
        "lookback": SWING_LOOKBACK_DEFAULT,
        "min_rise_pct": SWING_MIN_RISE_PCT,
        "n_total": total,
        "n_ok": n_ok,
        "n_error": len(_ERRORS),
        "errors": list(_ERRORS),
        "holdings": hold_rows,
        "eligible_top": top_rows,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    OUT_MD.write_text(render_markdown(payload), encoding="utf-8")
    if _ERRORS:
        print(f"[fibonacci_lens] ⚠️ {len(_ERRORS)} 只标的**计算异常**（非数据不足），"
              f"有效结果仅 {n_ok}/{total}｜已写入 JSON.errors 与 MD 顶部：")
        for e in _ERRORS[:5]:
            print(f"    {e['ts_code']} {e.get('name') or ''} → {e['error']}")
        if len(_ERRORS) > 5:
            print(f"    …另 {len(_ERRORS) - 5} 只")
    return payload


def _fmt_pct(rp: float | None) -> str:
    x = _finite(rp)
    if x is None:
        return "—"
    return f"{x * 100:.1f}%"


def _table(rows: list[dict[str, Any]], extra_cols: bool) -> list[str]:
    if extra_cols:
        lines = [
            "| 户 | 代码 | 名称 | 收盘 | 回调深度 | 区 | 38.2 / 50 / 61.8 | 说明 |",
            "|----|------|------|-----:|---------:|----|------------------|------|",
        ]
        if not rows:
            lines.append("| — | — | — | — | — | — | — | 无 |")
            return lines
        for r in rows:
            fibs = " / ".join(
                "—" if _finite(r.get(k)) is None else f"{float(r[k]):.2f}"
                for k in ("fib_382", "fib_50", "fib_618")
            )
            acc = r.get("account") or ""
            lines.append(
                f"| {acc} | {r.get('ts_code')} | {r.get('name')} | "
                f"{'—' if _finite(r.get('close')) is None else r.get('close')} | "
                f"{_fmt_pct(r.get('fib_retrace_pct'))} | {r.get('fib_zone') or '—'} | "
                f"{fibs} | {r.get('note') or '—'} |"
            )
        return lines
    lines = [
        "| 代码 | 名称 | 收盘 | 回调深度 | 区 | 说明 |",
        "|------|------|-----:|---------:|----|------|",
    ]
    if not rows:
        lines.append("| — | — | — | — | — | 无 |")
        return lines
    for r in rows:
        lines.append(
            f"| {r.get('ts_code')} | {r.get('name')} | "
            f"{'—' if _finite(r.get('close')) is None else r.get('close')} | "
            f"{_fmt_pct(r.get('fib_retrace_pct'))} | {r.get('fib_zone') or '—'} | "
            f"{r.get('note') or '—'} |"
        )
    return lines


def render_markdown(payload: dict[str, Any]) -> str:
    lines = [
        "## 斐波那契透镜（audit-only）",
        "",
        f"> 数据日 **{payload.get('asof')}** ｜ swing 回看 {payload.get('lookback')} 日 ｜ "
        f"最小升幅 {float(payload.get('min_rise_pct') or 0):.0%} ｜ **不写回 score_v3**",
        "",
        "只在已确认上升摆动后标 38.2% / 50% / 61.8% 回调带，以及 1.272 / 1.618 扩展目标。"
        "贴近回调带 ≠ 买入；深于 61.8% 只说明这段升浪的经典支撑可能失效。",
        "",
    ]
    # 异常必须在报告顶部可见 —— 否则整批失败时结构照常、行数照旧，无人发现
    errs = payload.get("errors") or []
    if errs:
        lines += [
            f"> ⚠️ **{len(errs)} 只标的计算异常**（非数据不足）："
            f"有效结果 {payload.get('n_ok')}/{payload.get('n_total')}。"
            f"下面表格里这些行 fib 全空，note 标「计算失败」。",
            "",
        ]
        for e in errs[:8]:
            lines.append(f"> - `{e.get('ts_code')}` {e.get('name') or ''} → {e.get('error')}")
        if len(errs) > 8:
            lines.append(f"> - …另 {len(errs) - 8} 只（完整列表见 JSON 的 `errors` 字段）")
        lines.append("")
    lines += [
        "### 持仓",
        "",
    ]
    lines += _table(payload.get("holdings") or [], extra_cols=True)
    lines += ["", "### 当日 eligible Top10", ""]
    lines += _table(payload.get("eligible_top") or [], extra_cols=False)
    lines += [
        "",
        "> 扩展目标见 JSON `ext_1272` / `ext_1618`。本透镜不改扫描过滤、不改买卖闸。",
        "",
    ]
    return "\n".join(lines)


def format_recap_section(as_of: str | None = None) -> str:
    want = _yyyymmdd(as_of) if as_of else None
    try:
        return render_markdown(run(asof=want))
    except Exception as exc:
        return (
            "## 斐波那契透镜（audit-only）\n\n"
            f"> 生成失败：{exc}。可手动运行 `python fibonacci_lens.py`。\n"
        )


def main() -> None:
    p = argparse.ArgumentParser(description="斐波那契透镜（不改 score_v3）")
    p.add_argument("--date", default=None, help="YYYYMMDD")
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
