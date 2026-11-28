# -*- coding: utf-8 -*-
"""卖出反事实透镜（audit-only，不写回 score_v3）。

换仓日只记账不够：必须盯「卖掉之后 1d/5d 涨了多少、次日是否进生产 Top」。
上周缺口 = 赛微清在涨停前、光库清完次日进 Top3。本透镜把这两类打成可复盘条目。

用法：
  .venv/bin/python sell_counterfactual_lens.py
  .venv/bin/python sell_counterfactual_lens.py --asof 20260828

产出：
  output/sell_counterfactual_lens.json
  output/sell_counterfactual_lens.md
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import logging

ROOT = Path(__file__).resolve().parent
LEDGER = ROOT / "data" / "rotation_ledger.json"
FACTORS = ROOT / "data" / "input_data_with_factors.csv"
TOP10 = ROOT / "output" / "signal_demo_top10.csv"
ARCHIVE = ROOT / "output" / "_archive" / "dated"
OUT_JSON = ROOT / "output" / "sell_counterfactual_lens.json"
OUT_MD = ROOT / "output" / "sell_counterfactual_lens.md"

FWD_WINDOWS = (1, 2, 5)
EARLY_1D = 0.08
OK_1D = -0.01


def _yyyymmdd(s: str | None) -> str:
    if not s:
        return ""
    return str(s).replace("-", "").replace("/", "")[:8]


def _load_factors() -> pd.DataFrame:
    if not FACTORS.exists():
        return pd.DataFrame()
    df = pd.read_csv(FACTORS, dtype={"ts_code": str}, low_memory=False)
    df["trade_date"] = df["trade_date"].map(lambda x: _yyyymmdd(str(x)))
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    return df.dropna(subset=["ts_code", "trade_date", "close"])


def _session_index(dates: list[str], last_held: str) -> int | None:
    if last_held not in dates:
        return None
    return dates.index(last_held)


def _fwd_return(g: pd.DataFrame, last_held: str, n: int) -> float | None:
    dates = sorted(g["trade_date"].unique().tolist())
    i = _session_index(dates, last_held)
    if i is None or i + n >= len(dates):
        return None
    c0 = float(g.loc[g["trade_date"] == last_held, "close"].iloc[-1])
    c1 = float(g.loc[g["trade_date"] == dates[i + n], "close"].iloc[-1])
    if c0 <= 0:
        return None
    return c1 / c0 - 1.0


def _load_top_codes(asof: str, latest: str) -> set[str]:
    """只读该日归档；当日=因子最新日才允许用 live Top10，避免把周五名单套到周三。"""
    codes: set[str] = set()
    paths = [ARCHIVE / f"signal_demo_top10_{asof}.csv"]
    if asof == latest:
        paths.append(TOP10)
    for path in paths:
        if not path.exists():
            continue
        try:
            t = pd.read_csv(path, dtype=str)
        except Exception as exc:
            logging.warning("[SILENT-FAIL] 读取归档文件失败，该文件被跳过（透镜样本可能缺失）: %s", exc)
            continue
        col = "ts_code" if "ts_code" in t.columns else t.columns[0]
        codes.update(str(x) for x in t[col].dropna().tolist())
    return codes


def _verdict(ret_1d: float | None) -> str:
    if ret_1d is None:
        return "PENDING"
    if ret_1d >= EARLY_1D:
        return "SELL_EARLY"
    if ret_1d <= OK_1D:
        return "SELL_OK"
    return "FLAT"


def build(asof: str | None = None) -> dict[str, Any]:
    ledger = json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.exists() else {"events": []}
    events = list(ledger.get("events") or [])
    fac = _load_factors()
    dates = sorted(fac["trade_date"].unique().tolist()) if not fac.empty else []
    latest = dates[-1] if dates else _yyyymmdd(asof) or datetime.now().strftime("%Y%m%d")
    asof = _yyyymmdd(asof) or latest

    rows: list[dict[str, Any]] = []
    for ev in events:
        code = str(ev.get("ts_code") or "")
        last_held = _yyyymmdd(str(ev.get("last_held") or ""))
        g = fac[fac["ts_code"] == code].sort_values("trade_date") if not fac.empty else pd.DataFrame()
        rec: dict[str, Any] = {
            "ts_code": code,
            "name": ev.get("name") or code,
            "account": ev.get("account") or "",
            "last_held": last_held,
            "shares": ev.get("shares"),
            "reason": ev.get("reason") or "",
        }
        for n in FWD_WINDOWS:
            rec[f"ret_{n}d"] = None
            if not g.empty:
                rec[f"ret_{n}d"] = _fwd_return(g, last_held, n)
        next_d = None
        i = _session_index(dates, last_held) if dates else None
        if i is not None and i + 1 < len(dates):
            next_d = dates[i + 1]
        next_top = _load_top_codes(next_d, latest) if next_d else set()
        rec["next_session"] = next_d
        rec["in_next_prod_top"] = bool(code and code in next_top)
        rec["no_buyback"] = rec["in_next_prod_top"]
        rec["verdict"] = _verdict(rec.get("ret_1d"))
        rows.append(rec)

    counts: dict[str, int] = {}
    for r in rows:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    return {
        "asof": asof,
        "factor_latest": latest,
        "n_events": len(rows),
        "counts": counts,
        "rows": rows,
        "note": "audit-only；SELL_EARLY 不是必须买回。次日进生产 Top 只标 no_buyback，不覆盖盈亏判决。",
    }


def _pct(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x * 100:+.1f}%"


def to_markdown(payload: dict[str, Any]) -> str:
    lines = [
        f"# 卖出反事实 · {payload.get('asof')}",
        "",
        f"因子最新日 `{payload.get('factor_latest')}` · 事件 {payload.get('n_events')} 笔。"
        f" 判决计数：{payload.get('counts')}",
        "",
        "| 户 | 标的 | 最后持有 | 次日 | 1d | 2d | 5d | 次日Top | 判决 |",
        "|---|---|---|---|---:|---:|---:|---|---|",
    ]
    for r in payload.get("rows") or []:
        lines.append(
            "| {account} | {name} | {last_held} | {next_session} | {r1} | {r2} | {r5} | {top} | {verdict} |".format(
                account=r.get("account") or "",
                name=r.get("name") or r.get("ts_code"),
                last_held=r.get("last_held") or "",
                next_session=r.get("next_session") or "—",
                r1=_pct(r.get("ret_1d")),
                r2=_pct(r.get("ret_2d")),
                r5=_pct(r.get("ret_5d")),
                top="禁买回" if r.get("no_buyback") else "否",
                verdict=r.get("verdict") or "",
            )
        )
    lines += [
        "",
        "- `SELL_EARLY`：卖掉后次日 ≥+8%。复盘漏损，不是自动买回指令。",
        "- `SELL_OK`：次日 ≤−1%，兑现后回吐。",
        "- 次日进生产 Top → 标 `禁买回`。盈亏判决仍看 1d（长飞可以卖对了且禁买回）。",
        "- `PENDING`：前瞻窗口未到期（周末看周五卖出的 5d 会空，这是标签滞后不是坏了）。",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--asof", default="")
    args = p.parse_args()
    payload = build(args.asof or None)
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(to_markdown(payload), encoding="utf-8")
    print(to_markdown(payload))
    print(f"wrote {OUT_JSON}")


if __name__ == "__main__":
    main()
