# -*- coding: utf-8 -*-
"""
A/美股可比映射透镜（audit-only，不写回 score_v3）。

静态映射：data/us_ashare_mapping.json via us_mapping
美股日线：us_prices（东财缓存 data/us_daily_cache.csv）
相对强弱：RS_Nd = A_ret_Nd - US_ret_Nd（交易日窗口）

运行：
  python feedback/us_peer_lens.py
  python feedback/us_peer_lens.py --refresh-us
  python feedback/us_peer_lens.py --min-confidence 0.6

输出：
  output/us_peer_lens.json
  output/us_peer_lens.md
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from us_mapping import load_mapping, resolve_a, summarize_a  # noqa: E402
from us_prices import load_us_cache, tickers_from_mapping, update_cache, us_returns  # noqa: E402

OUTPUT = ROOT / "output"
OUT_JSON = OUTPUT / "us_peer_lens.json"
OUT_MD = OUTPUT / "us_peer_lens.md"
HOLDINGS = ROOT / "data" / "holdings.json"
DUAL_HOLDINGS = ROOT / "data" / "dual_account_holdings.json"
TOP10 = OUTPUT / "signal_demo_top10.csv"
ALL_CSV = OUTPUT / "signal_demo_all.csv"
A_OHLC = ROOT / "data" / "input_data.csv"


def _load_holdings() -> list[dict[str, Any]]:
    for path in (HOLDINGS, DUAL_HOLDINGS):
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(raw, list):
            return raw
        if isinstance(raw, dict):
            for key in ("holdings", "positions", "items"):
                if isinstance(raw.get(key), list):
                    return raw[key]
            rows: list[dict[str, Any]] = []
            for acct, val in raw.items():
                if isinstance(val, list):
                    for h in val:
                        if isinstance(h, dict):
                            hh = dict(h)
                            hh.setdefault("account", acct)
                            rows.append(hh)
            if rows:
                return rows
    return []


def _load_top10_codes() -> list[str]:
    path = TOP10 if TOP10.is_file() else ALL_CSV
    if not path.is_file():
        return []
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        try:
            df = pd.read_csv(path)
        except Exception:
            return []
    col = next((c for c in ("ts_code", "code", "symbol") if c in df.columns), None)
    if not col:
        return []
    return [str(x).strip() for x in df[col].tolist() if str(x).strip()][:10]


def _name_of(row: dict[str, Any], code: str) -> str:
    return str(row.get("name") or row.get("stock_name") or code)


def _a_returns(ts_code: str, windows: tuple[int, ...] = (5, 20), ohlc: pd.DataFrame | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"a_last_date": None, "a_last_close": None}
    for n in windows:
        out[f"a_ret_{n}d"] = None
    if ohlc is None or ohlc.empty:
        return out
    sub = ohlc[ohlc["ts_code"].astype(str) == ts_code].sort_values("trade_date")
    if sub.empty:
        # try bare code
        bare = ts_code.split(".")[0]
        sub = ohlc[ohlc["ts_code"].astype(str).str.startswith(bare)].sort_values("trade_date")
    if sub.empty:
        return out
    out["a_last_date"] = str(sub["trade_date"].iloc[-1])[:10]
    out["a_last_close"] = float(sub["close"].iloc[-1])
    closes = sub["close"].astype(float)
    for n in windows:
        if len(closes) > n and float(closes.iloc[-(n + 1)]) != 0:
            out[f"a_ret_{n}d"] = float(closes.iloc[-1] / closes.iloc[-(n + 1)] - 1.0)
    return out


def _fmt_pct(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x * 100:+.2f}%"


def build_report(min_confidence: float = 0.0, refresh_us: bool = False) -> dict[str, Any]:
    mapping = load_mapping()
    meta = mapping.get("_meta") or {}
    need = tickers_from_mapping()
    cache_path = ROOT / "data" / "us_daily_cache.csv"
    stale = True
    if cache_path.is_file():
        age_h = (datetime.now().timestamp() - cache_path.stat().st_mtime) / 3600.0
        stale = age_h > 18.0
    if refresh_us or (not cache_path.is_file()) or stale:
        print("refreshing US daily cache …")
        update_cache(need, limit=120)
    us_cache = load_us_cache(need)

    ohlc = pd.DataFrame()
    if A_OHLC.is_file():
        ohlc = pd.read_csv(A_OHLC, usecols=["trade_date", "ts_code", "close"])
        ohlc["trade_date"] = ohlc["trade_date"].astype(str)
        ohlc["ts_code"] = ohlc["ts_code"].astype(str)

    holdings = _load_holdings()
    top10 = _load_top10_codes()

    def enrich(code: str, base: dict[str, Any]) -> dict[str, Any]:
        summary = summarize_a(code, min_confidence=min_confidence, mapping=mapping)
        full = resolve_a(code, min_confidence=min_confidence, mapping=mapping)
        a_ret = _a_returns(summary["a_code"], ohlc=ohlc)
        top_us = summary.get("top_us")
        u_ret = us_returns(top_us, cache=us_cache) if top_us else {
            "us_ticker": None,
            "us_last_date": None,
            "us_last_close": None,
            "us_ret_5d": None,
            "us_ret_20d": None,
        }
        rs5 = None
        rs20 = None
        if a_ret.get("a_ret_5d") is not None and u_ret.get("us_ret_5d") is not None:
            rs5 = float(a_ret["a_ret_5d"]) - float(u_ret["us_ret_5d"])
        if a_ret.get("a_ret_20d") is not None and u_ret.get("us_ret_20d") is not None:
            rs20 = float(a_ret["a_ret_20d"]) - float(u_ret["us_ret_20d"])
        row = dict(base)
        row.update(
            {
                "a_code": summary["a_code"],
                "top_us": top_us,
                "top_us_name": summary.get("top_us_name"),
                "top_relation": summary.get("top_relation"),
                "top_weight": summary.get("top_weight"),
                "top_confidence": summary.get("top_confidence"),
                "us_tickers": summary.get("us_tickers"),
                "theme_ids": summary.get("theme_ids"),
                "n_comps": summary.get("n_comps"),
                "n_identity": summary.get("n_identity"),
                "comps": full.get("comps") or [],
                "identity": full.get("identity") or [],
                **a_ret,
                "us_last_date": u_ret.get("us_last_date"),
                "us_last_close": u_ret.get("us_last_close"),
                "us_ret_5d": u_ret.get("us_ret_5d"),
                "us_ret_20d": u_ret.get("us_ret_20d"),
                "rs_5d": rs5,
                "rs_20d": rs20,
                "rs_note": "RS = A收益 - 主美股锚收益；>0 表示 A 相对美股锚更强",
            }
        )
        return row

    holding_rows: list[dict[str, Any]] = []
    for h in holdings:
        code = str(h.get("ts_code") or h.get("code") or "").strip()
        if not code:
            continue
        holding_rows.append(
            enrich(
                code,
                {
                    "section": "holding",
                    "a_name": _name_of(h, code),
                    "account": h.get("account"),
                    "role": h.get("role"),
                },
            )
        )

    holding_codes = {r["a_code"] for r in holding_rows}
    top_rows: list[dict[str, Any]] = []
    for code in top10:
        top_rows.append(
            enrich(
                code,
                {
                    "section": "top10",
                    "a_name": code,
                    "also_holding": code in holding_codes or code.split(".")[0] in {c.split(".")[0] for c in holding_codes},
                },
            )
        )

    theme_exposure: dict[str, dict[str, Any]] = {}
    for th in mapping.get("themes") or []:
        tid = th.get("theme_id")
        theme_exposure[tid] = {
            "theme_id": tid,
            "name": th.get("name"),
            "us_anchors": th.get("us_anchors") or [],
            "holding_hits": [],
        }
    for r in holding_rows:
        for tid in r.get("theme_ids") or []:
            if tid in theme_exposure:
                theme_exposure[tid]["holding_hits"].append(
                    {"a_code": r["a_code"], "a_name": r["a_name"], "account": r.get("account"), "rs_20d": r.get("rs_20d")}
                )

    uncovered = [r for r in holding_rows if r.get("n_comps", 0) == 0 and r.get("n_identity", 0) == 0]
    rs_ranked = sorted(
        [r for r in holding_rows if r.get("rs_20d") is not None],
        key=lambda x: float(x["rs_20d"]),
        reverse=True,
    )

    return {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "audit_only": True,
        "writes_score_v3": False,
        "mapping_version": meta.get("version"),
        "min_confidence": min_confidence,
        "us_cache_rows": int(len(us_cache)),
        "us_cache_tickers": sorted(us_cache["us_ticker"].astype(str).unique().tolist()) if not us_cache.empty else [],
        "counts": {
            "holdings": len(holding_rows),
            "top10": len(top_rows),
            "comps_rows": len(mapping.get("comps") or []),
            "identity_rows": len(mapping.get("identity") or []),
            "themes": len(mapping.get("themes") or []),
            "holdings_uncovered": len(uncovered),
            "holdings_with_rs20": len(rs_ranked),
        },
        "holdings": holding_rows,
        "top10": top_rows,
        "theme_exposure": list(theme_exposure.values()),
        "uncovered_holdings": uncovered,
        "rs20_leaderboard": [
            {
                "a_code": r["a_code"],
                "a_name": r["a_name"],
                "top_us": r.get("top_us"),
                "a_ret_20d": r.get("a_ret_20d"),
                "us_ret_20d": r.get("us_ret_20d"),
                "rs_20d": r.get("rs_20d"),
            }
            for r in rs_ranked
        ],
        "related": meta.get("related") or {},
        "notes": [
            "静态映射种子经 v0.2 审锚；仍建议人工抽查。",
            "美股日线来自东财；RS_Nd = A_Nd收益 - 主美股锚_Nd收益。",
            "事件层继续用 event_mapping.json + event_overlay.py。",
            "audit-only，不写回 score_v3。",
        ],
    }


def render_md(report: dict[str, Any]) -> str:
    lines = [
        "# A/美股映射透镜（audit-only）",
        "",
        f"- 生成时间：{report.get('generated_at')}",
        f"- mapping 版本：`{report.get('mapping_version')}`",
        f"- 持仓 {report['counts']['holdings']} / Top10 {report['counts']['top10']} / 有RS20 {report['counts']['holdings_with_rs20']} / 未覆盖 {report['counts']['holdings_uncovered']}",
        f"- 美股缓存 tickers：{', '.join(report.get('us_cache_tickers') or []) or '—'}",
        f"- **不写回 score_v3**",
        "",
        "## 持仓映射 + 相对强弱",
        "",
        "| 代码 | 名称 | 主美股锚 | A 5d/20d | US 5d/20d | RS 5d/20d | 主题 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in report.get("holdings") or []:
        themes = ",".join(r.get("theme_ids") or []) or "—"
        a = f"{_fmt_pct(r.get('a_ret_5d'))}/{_fmt_pct(r.get('a_ret_20d'))}"
        u = f"{_fmt_pct(r.get('us_ret_5d'))}/{_fmt_pct(r.get('us_ret_20d'))}"
        rs = f"{_fmt_pct(r.get('rs_5d'))}/{_fmt_pct(r.get('rs_20d'))}"
        lines.append(
            f"| {r.get('a_code')} | {r.get('a_name')} | {r.get('top_us') or '—'} | {a} | {u} | {rs} | {themes} |"
        )

    lines += ["", "## RS20 强弱榜（持仓）", ""]
    for r in report.get("rs20_leaderboard") or []:
        lines.append(
            f"- {r.get('a_name')}({r.get('a_code')}) vs {r.get('top_us')}: "
            f"A {_fmt_pct(r.get('a_ret_20d'))} / US {_fmt_pct(r.get('us_ret_20d'))} → **RS {_fmt_pct(r.get('rs_20d'))}**"
        )
    if not report.get("rs20_leaderboard"):
        lines.append("- （无可用 RS，检查美股缓存）")

    lines += ["", "## 主题暴露（持仓命中）", ""]
    for th in report.get("theme_exposure") or []:
        hits = th.get("holding_hits") or []
        if not hits:
            continue
        names = ", ".join(f"{h['a_name']}({h['a_code']})" for h in hits)
        anchors = ",".join(th.get("us_anchors") or [])
        lines.append(f"- **{th.get('name')}** (`{th.get('theme_id')}`) US锚 [{anchors}] ← {names}")

    lines += ["", "## 备注", ""]
    for n in report.get("notes") or []:
        lines.append(f"- {n}")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="A/美股映射透镜（audit-only）")
    ap.add_argument("--min-confidence", type=float, default=0.0)
    ap.add_argument("--refresh-us", action="store_true", help="刷新东财美股日线缓存")
    args = ap.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    report = build_report(min_confidence=args.min_confidence, refresh_us=args.refresh_us)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_MD.write_text(render_md(report), encoding="utf-8")
    print(f"wrote {OUT_JSON}")
    print(f"wrote {OUT_MD}")
    print(
        f"holdings={report['counts']['holdings']} "
        f"rs20={report['counts']['holdings_with_rs20']} "
        f"uncovered={report['counts']['holdings_uncovered']}"
    )


if __name__ == "__main__":
    main()
