# -*- coding: utf-8 -*-
"""TV 热门透镜（audit-only，不写回 score_v3）。

扫描池：双账户持仓 + 当日 score_eligible_rank Top10。
一期：挤压 / SuperTrend / WaveTrend / VIX Fix / ADX+DI / 布林+RSI / 日+周 MACD。
二期：简易 MSB/CHoCH + 破前实体订单块 + 带量 S/R 突破（只标 WATCH，不单独出买单）。
SETUP_OK 只认一期上涨前形态，出买单仍过 14:30 / r7 / 禁买回 / 稳健禁 688。

用法：
  .venv/bin/python tv_hot_lens.py
  .venv/bin/python tv_hot_lens.py --date 20260904
  .venv/bin/python tv_hot_lens.py --section
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from indicators.tv_hot_utils import score_ohlc
from universe import STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"
OHLC_PATH = ROOT / "data" / "input_data.csv"
ALL_PATH = ROOT / "output" / "signal_demo_all.csv"
TOP10_PATH = ROOT / "output" / "signal_demo_top10.csv"
OUT_JSON = ROOT / "output" / "tv_hot_lens.json"
OUT_MD = ROOT / "output" / "tv_hot_lens.md"

ELIGIBLE_TOP_N = 10
SETUP_NOTE = {
    "SETUP_OK": "形态够格（仍过 14:30 / r7 / 禁买回 / 稳健禁688）",
    "AVOID": "结构偏空，不作新开",
    "WATCH": "有信号但未凑齐上涨前形态",
}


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
        usecols=["trade_date", "ts_code", "open", "high", "low", "close", "vol"],
    )
    df["ts_code"] = df["ts_code"].astype(str).str.upper()
    df["_d"] = df["trade_date"].astype(str).map(_yyyymmdd)
    df = df.loc[df["ts_code"].isin(codes) & (df["_d"] <= asof)]
    df = df.sort_values(["ts_code", "_d"])
    return {code: g.reset_index(drop=True) for code, g in df.groupby("ts_code", sort=False)}


# 2026-09-05：异常不再静默吞掉。原实现里「日线不足 / 无信号」与「代码异常」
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
        "verdict": "WATCH",
        "hits": 0,
        "tags": [],
        "adx": None,
        "rsi": None,
        "momentum": None,
        "st_line": None,
        "macd_hist": None,
        "week_macd": None,
        "msb": "",
        "ob_side": "",
        "ob_low": None,
        "ob_high": None,
        "in_ob": False,
        "sr_break": "",
        "note": note,
        "error": error,
    }


def _score_one(grp: pd.DataFrame, meta: dict[str, Any]) -> dict[str, Any]:
    try:
        scored = score_ohlc(grp)
    except Exception as exc:          # 异常留痕 + 汇总告警，不再静默吞掉
        px = None
        try:
            px = float(grp["close"].iloc[-1])
        except Exception:
            px = None
        detail = _record_error(meta, exc)
        return _blank_row(meta, close=px,
                          note=f"计算失败（{type(exc).__name__}）", error=detail)
    if not scored.get("ok"):
        return _blank_row(meta, close=scored.get("close"), note=str(scored.get("note") or "日线不足"))
    tags = list(scored.get("tags") or [])
    verdict = str(scored.get("verdict") or "WATCH")
    note = SETUP_NOTE.get(verdict, "")
    return {
        **meta,
        "ok": True,
        "close": scored.get("close"),
        "verdict": verdict,
        "hits": int(scored.get("hits") or 0),
        "tags": tags,
        "adx": scored.get("adx"),
        "rsi": scored.get("rsi"),
        "momentum": scored.get("momentum"),
        "st_line": scored.get("st_line"),
        "macd_hist": scored.get("macd_hist"),
        "week_macd": scored.get("week_macd"),
        "msb": scored.get("msb") or "",
        "ob_side": scored.get("ob_side") or "",
        "ob_low": scored.get("ob_low"),
        "ob_high": scored.get("ob_high"),
        "in_ob": bool(scored.get("in_ob")),
        "sr_break": scored.get("sr_break") or "",
        "note": note,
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
        "phase": 2,
        "n_total": total,
        "n_ok": n_ok,
        "n_error": len(_ERRORS),
        "errors": list(_ERRORS),
        "holdings": hold_rows,
        "eligible_top": top_rows,
        "setup_ok": [r for r in hold_rows + top_rows if r.get("verdict") == "SETUP_OK"],
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    OUT_MD.write_text(render_markdown(payload), encoding="utf-8")
    if _ERRORS:
        print(f"[tv_hot_lens] ⚠️ {len(_ERRORS)} 只标的**计算异常**（非数据不足），"
              f"有效结果仅 {n_ok}/{total}｜已写入 JSON.errors 与 MD 顶部：")
        for e in _ERRORS[:5]:
            print(f"    {e['ts_code']} {e.get('name') or ''} → {e['error']}")
        if len(_ERRORS) > 5:
            print(f"    …另 {len(_ERRORS) - 5} 只")
    return payload


def _tags(row: dict[str, Any]) -> str:
    tags = row.get("tags") or []
    return " ".join(tags) if tags else "—"


def _struct(row: dict[str, Any]) -> str:
    parts: list[str] = []
    msb = str(row.get("msb") or "")
    if msb == "BULL":
        parts.append("MSB↑")
    elif msb == "BEAR":
        parts.append("MSB↓")
    if row.get("in_ob"):
        parts.append("IN_OB")
    elif str(row.get("ob_side") or "") == "BULL":
        parts.append("OB↑")
    elif str(row.get("ob_side") or "") == "BEAR":
        parts.append("OB↓")
    sr = str(row.get("sr_break") or "")
    if sr == "UP":
        parts.append("SR↑")
    elif sr == "DN":
        parts.append("SR↓")
    return " ".join(parts) or "—"


def _table(rows: list[dict[str, Any]], extra_cols: bool) -> list[str]:
    if extra_cols:
        lines = [
            "| 户 | 代码 | 名称 | 收盘 | 裁决 | 结构 | ADX | RSI | 标签 | 说明 |",
            "|----|------|------|-----:|------|------|----:|----:|------|------|",
        ]
        if not rows:
            lines.append("| — | — | — | — | — | — | — | — | — | 无 |")
            return lines
        for r in rows:
            acc = r.get("account") or ""
            lines.append(
                f"| {acc} | {r.get('ts_code')} | {r.get('name')} | "
                f"{r.get('close') if r.get('close') is not None else '—'} | "
                f"{r.get('verdict') or '—'} | {_struct(r)} | "
                f"{r.get('adx') if r.get('adx') is not None else '—'} | "
                f"{r.get('rsi') if r.get('rsi') is not None else '—'} | "
                f"{_tags(r)} | {r.get('note') or '—'} |"
            )
        return lines
    lines = [
        "| 代码 | 名称 | 收盘 | 裁决 | 结构 | ADX | RSI | 标签 | 说明 |",
        "|------|------|-----:|------|------|----:|----:|------|------|",
    ]
    if not rows:
        lines.append("| — | — | — | — | — | — | — | — | 无 |")
        return lines
    for r in rows:
        lines.append(
            f"| {r.get('ts_code')} | {r.get('name')} | "
            f"{r.get('close') if r.get('close') is not None else '—'} | "
            f"{r.get('verdict') or '—'} | {_struct(r)} | "
            f"{r.get('adx') if r.get('adx') is not None else '—'} | "
            f"{r.get('rsi') if r.get('rsi') is not None else '—'} | "
            f"{_tags(r)} | {r.get('note') or '—'} |"
        )
    return lines


def render_markdown(payload: dict[str, Any]) -> str:
    setups = payload.get("setup_ok") or []
    names = "、".join(f"{r.get('name')}({r.get('ts_code')})" for r in setups) or "无"
    lines = [
        "## TV 热门透镜（一期+二期 · audit-only）",
        "",
        f"> 数据日 **{payload.get('asof')}** ｜ 持仓 + eligible Top ｜ "
        f"**不写回 score_v3** ｜ 计票不是分数",
        "",
        "一期：挤压动量、SuperTrend、WaveTrend、VIX Fix、ADX+DI、布林+RSI、日/周 MACD。"
        "SETUP_OK 只标一期上涨前形态，出买单仍过 14:30 / 高波 r7 / 禁买回 / 稳健禁 688。",
        "",
        "二期：简易 MSB/CHoCH、破前实体订单块、带量 S/R。结构标签只标 **WATCH**，不单独出买单。",
        "",
    ]
    # 异常必须在报告顶部可见 —— 否则整批失败时结构照常、行数照旧，无人发现
    errs = payload.get("errors") or []
    if errs:
        lines += [
            f"> ⚠️ **{len(errs)} 只标的计算异常**（非数据不足）："
            f"有效结果 {payload.get('n_ok')}/{payload.get('n_total')}。"
            f"下面表格里这些行指标全空，note 标「计算失败」。",
            "",
        ]
        for e in errs[:8]:
            lines.append(f"> - `{e.get('ts_code')}` {e.get('name') or ''} → {e.get('error')}")
        if len(errs) > 8:
            lines.append(f"> - …另 {len(errs) - 8} 只（完整列表见 JSON 的 `errors` 字段）")
        lines.append("")
    lines += [
        f"**SETUP_OK**：{names}",
        "",
        "### 持仓",
        "",
    ]
    lines += _table(payload.get("holdings") or [], extra_cols=True)
    lines += ["", "### 当日 eligible Top10", ""]
    lines += _table(payload.get("eligible_top") or [], extra_cols=False)
    lines += [
        "",
        "> 结构只标 WATCH，不出买单。本透镜不改扫描过滤、不改买卖闸。",
        "",
    ]
    return "\n".join(lines)


def format_recap_section(as_of: str | None = None) -> str:
    want = _yyyymmdd(as_of) if as_of else None
    try:
        return render_markdown(run(asof=want))
    except Exception as exc:
        return (
            "## TV 热门透镜（一期+二期 · audit-only）\n\n"
            f"> 生成失败：{exc}。可手动运行 `python tv_hot_lens.py`。\n"
        )


def main() -> None:
    p = argparse.ArgumentParser(description="TV 热门透镜一期+二期（不改 score_v3）")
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
