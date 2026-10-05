# -*- coding: utf-8 -*-
"""14:30 新开 r7 确认闸（audit-only，不写回 score_v3）。

Yang (2022) Last Hour Momentum：r7（14:00–14:30）预测 r8（14:30–15:00）。
P0：只拦新开。高波且 r7<0 → 当日不新开。宏观新闻日降级为备注。
卖出仍走逻辑破坏 / 5 日到期 / −10%，不受本闸约束。

用法：
  .venv/bin/python r7_new_open_gate.py
  .venv/bin/python r7_new_open_gate.py --date 20260821
  .venv/bin/python r7_new_open_gate.py --news-day
  .venv/bin/python r7_new_open_gate.py --codes 688677.SH,688807.SH
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from tushare_secrets import get_tushare_token, tushare_config_hint
from universe import STOCK_NAME_MAP
import logging

# akshare 分钟线模块是否已在本次进程告警过（避免每只票刷一次屏）
_AKSHARE_IMPORT_WARNED = False

ROOT = Path(__file__).resolve().parent
HOLDINGS_PATH = ROOT / "data" / "dual_account_holdings.json"
TOP10_PATH = ROOT / "output" / "signal_demo_top10.csv"
FACTORS_PATH = ROOT / "data" / "input_data_with_factors.csv"
NEWS_DAYS_PATH = ROOT / "data" / "macro_news_days.json"
MINUTE_DIR = ROOT / "data" / "minute_bars"
OUT_JSON = ROOT / "output" / "r7_new_open_gate.json"
OUT_MD = ROOT / "output" / "r7_new_open_gate.md"

LOOKBACK = 20


def _yyyymmdd(s: str | None) -> str:
    if not s:
        return datetime.now().strftime("%Y%m%d")
    return str(s).replace("-", "")[:8]


def _iso(d: str) -> str:
    d = _yyyymmdd(d)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def latest_trade_date(prefer: str | None = None) -> str:
    if prefer:
        return _yyyymmdd(prefer)
    if TOP10_PATH.is_file():
        top = pd.read_csv(TOP10_PATH)
        if "trade_date" in top.columns and not top.empty:
            return _yyyymmdd(str(top["trade_date"].iloc[0]))
    if FACTORS_PATH.is_file():
        last = pd.read_csv(FACTORS_PATH, usecols=["trade_date"])
        return _yyyymmdd(str(last["trade_date"].max()))
    return datetime.now().strftime("%Y%m%d")


def load_holdings(account: str) -> dict[str, dict[str, Any]]:
    raw = json.loads(HOLDINGS_PATH.read_text(encoding="utf-8"))
    books = []
    if account in ("aggressive", "both"):
        books.append(("aggressive", raw.get("aggressive") or {}))
    if account in ("stable", "both"):
        books.append(("stable", raw.get("stable") or {}))
    out: dict[str, dict[str, Any]] = {}
    for book, payload in books:
        for row in payload.get("holdings") or []:
            code = str(row.get("ts_code") or "").strip()
            if not code:
                continue
            out[code] = {
                "ts_code": code,
                "name": str(row.get("name") or STOCK_NAME_MAP.get(code) or code),
                "shares": int(row.get("shares") or 0),
                "account": book,
            }
    return out


def load_top10() -> pd.DataFrame:
    if not TOP10_PATH.is_file():
        return pd.DataFrame()
    df = pd.read_csv(TOP10_PATH)
    if df.empty:
        return df
    df["ts_code"] = df["ts_code"].astype(str)
    return df


def load_news_days() -> set[str]:
    if not NEWS_DAYS_PATH.is_file():
        return set()
    raw = json.loads(NEWS_DAYS_PATH.read_text(encoding="utf-8"))
    days = raw if isinstance(raw, list) else raw.get("days") or []
    return {_yyyymmdd(str(x)) for x in days}


def candidate_codes(
    top: pd.DataFrame,
    extra: list[str],
    holdings: dict[str, dict[str, Any]],
) -> list[str]:
    codes: list[str] = []
    if not top.empty:
        codes.extend(top["ts_code"].astype(str).tolist())
    codes.extend(extra)
    seen: set[str] = set()
    ordered: list[str] = []
    for c in codes:
        c = c.strip().upper()
        if not c or c in seen:
            continue
        seen.add(c)
        ordered.append(c)
    for c in holdings:
        if c not in seen:
            seen.add(c)
            ordered.append(c)
    return ordered


def _name_of(code: str, top: pd.DataFrame, holdings: dict[str, dict[str, Any]]) -> str:
    if code in holdings:
        return str(holdings[code]["name"])
    if not top.empty and "name" in top.columns:
        hit = top.loc[top["ts_code"] == code, "name"]
        if not hit.empty:
            return str(hit.iloc[0])
    return STOCK_NAME_MAP.get(code) or code


def load_panel_slice(codes: list[str], asof: str) -> pd.DataFrame:
    if not FACTORS_PATH.is_file() or not codes:
        return pd.DataFrame()
    usecols = ["trade_date", "ts_code", "open", "high", "low", "close", "amount", "ret_1d"]
    df = pd.read_csv(FACTORS_PATH, usecols=usecols)
    df["ts_code"] = df["ts_code"].astype(str)
    df["trade_date"] = df["trade_date"].astype(str).str.replace("-", "", regex=False)
    df = df[df["ts_code"].isin(codes) & (df["trade_date"] <= asof)]
    return df.sort_values(["ts_code", "trade_date"])


def high_vol_flags(panel: pd.DataFrame, asof: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if panel.empty:
        return out
    for code, g in panel.groupby("ts_code", sort=False):
        g = g.sort_values("trade_date")
        today = g[g["trade_date"] == asof]
        hist = g[g["trade_date"] < asof].tail(LOOKBACK)
        if today.empty or hist.empty:
            out[str(code)] = {"high_vol": False, "reason": "样本不足"}
            continue
        row = today.iloc[-1]
        abs_ret = abs(float(row["ret_1d"])) if pd.notna(row.get("ret_1d")) else None
        rng = None
        if pd.notna(row.get("ret_1d")) and float(row["ret_1d"]) != -1:
            pre = float(row["close"]) / (1 + float(row["ret_1d"]))
            if pd.notna(row.get("high")) and pd.notna(row.get("low")) and pre:
                rng = (float(row["high"]) - float(row["low"])) / pre
        amt = float(row["amount"]) if pd.notna(row.get("amount")) else None
        med_ret = float(hist["ret_1d"].abs().median())
        med_amt = float(hist["amount"].median())
        vol_hit = (abs_ret is not None and abs_ret >= med_ret) or (
            rng is not None and rng >= med_ret
        )
        amt_hit = amt is not None and amt >= med_amt
        out[str(code)] = {
            "high_vol": bool(vol_hit or amt_hit),
            "abs_ret": abs_ret,
            "range_pct": rng,
            "amount": amt,
            "med_abs_ret_20d": med_ret,
            "med_amount_20d": med_amt,
            "reason": (
                "波动或成交处在近20日上半区"
                if (vol_hit or amt_hit)
                else "波动与成交低于近20日中位"
            ),
        }
    return out


def r7_from_minutes(df: pd.DataFrame) -> dict[str, Any]:
    if df is None or df.empty:
        return {"r7": None, "px_1400": None, "px_1430": None, "source": "empty"}
    work = df.copy()
    tcol = "trade_time" if "trade_time" in work.columns else "time"
    work["_t"] = pd.to_datetime(work[tcol], errors="coerce")
    work = work.dropna(subset=["_t"]).sort_values("_t")
    if work.empty:
        return {"r7": None, "px_1400": None, "px_1430": None, "source": "no_time"}

    def _at(h: int, m: int, prefer: str) -> float | None:
        day = work["_t"].dt.normalize().iloc[0]
        start = day + pd.Timedelta(hours=h, minutes=m)
        end = start + pd.Timedelta(minutes=2)
        sl = work[(work["_t"] >= start) & (work["_t"] <= end)]
        if sl.empty:
            return None
        px = sl.iloc[0]["close"] if prefer == "first" else sl.iloc[-1]["close"]
        return float(px) if pd.notna(px) else None

    p0 = _at(14, 0, "first")
    p1 = _at(14, 30, "last")
    if p0 is None or p1 is None or p0 <= 0:
        return {"r7": None, "px_1400": p0, "px_1430": p1, "source": "incomplete"}
    return {"r7": p1 / p0 - 1.0, "px_1400": p0, "px_1430": p1, "source": "stk_mins"}


def _minute_cache_path(code: str, asof: str) -> Path:
    return MINUTE_DIR / asof / f"{code.replace('.', '_')}.csv"


def load_local_minutes(code: str, asof: str) -> pd.DataFrame | None:
    candidates = [
        _minute_cache_path(code, asof),
        MINUTE_DIR / asof / f"{code}.csv",
    ]
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        return None
    df = pd.read_csv(path)
    return df if not df.empty else None


def save_local_minutes(code: str, asof: str, df: pd.DataFrame) -> None:
    path = _minute_cache_path(code, asof)
    path.parent.mkdir(parents=True, exist_ok=True)
    keep = [c for c in ["trade_time", "open", "high", "low", "close", "vol"] if c in df.columns]
    if not keep:
        return
    df[keep].to_csv(path, index=False)


def fetch_akshare_minutes(code: str, asof: str) -> pd.DataFrame | None:
    try:
        from script_fetch_focus_minute import fetch_akshare_sina
    except Exception as exc:
        # 2026-09-03 修正（第 6 波静默失效治理）：原 `except: return None` 静默。
        # 导入失败 = 该数据源**长期不可用**，而下游只表现为"分钟数据缺失"，
        # 看不出是接口挂了还是今天没数据。改为显式告警（每只票只喊一次）。
        global _AKSHARE_IMPORT_WARNED
        if not _AKSHARE_IMPORT_WARNED:
            _AKSHARE_IMPORT_WARNED = True
            print(f"[r7] ⚠️ akshare 分钟线模块不可用（{type(exc).__name__}: {exc}）"
                  f"→ 该数据源本次全部跳过，回退 tushare/本地缓存")
        return None
    try:
        return fetch_akshare_sina(code, asof)
    except Exception as exc:
        print(f"  [warn] akshare {code}: {exc}")
        return None


def fetch_tushare_minutes(pro: Any, code: str, asof: str) -> pd.DataFrame | None:
    if pro is None:
        return None
    start = f"{asof} 09:00:00"
    end = f"{asof} 19:00:00"
    try:
        df = pro.stk_mins(ts_code=code, freq="1min", start_date=start, end_date=end)
    except Exception as exc:
        print(f"  [warn] stk_mins {code}: {exc}")
        return None
    if df is None or df.empty:
        return None
    if "trade_time" not in df.columns and "time" in df.columns:
        df = df.rename(columns={"time": "trade_time"})
    return df


def fetch_minutes(pro: Any, code: str, asof: str) -> tuple[pd.DataFrame | None, str]:
    local = load_local_minutes(code, asof)
    if local is not None:
        return local, "cache"
    df = fetch_akshare_minutes(code, asof)
    if df is not None and not df.empty:
        save_local_minutes(code, asof, df)
        return df, "akshare"
    df = fetch_tushare_minutes(pro, code, asof)
    if df is not None and not df.empty:
        save_local_minutes(code, asof, df)
        return df, "stk_mins"
    return None, "missing"


def verdict_row(
    *,
    role: str,
    r7: float | None,
    high_vol: bool,
    news_day: bool,
) -> tuple[str, str]:
    if role == "holding":
        if r7 is None:
            return "HOLD", "已持有；r7 无数据。卖出不受本闸约束"
        sign = "负" if r7 < 0 else "正"
        return "HOLD", f"已持有；r7 {sign}。加仓仍过资金闸；卖出不受本闸约束"
    if r7 is None:
        return "NO_DATA", "缺 14:00/14:30 分钟价，当日不作新开依据"
    if news_day:
        if r7 < 0 and high_vol:
            return "NOTE", "宏观新闻日：本应 BLOCK，降级为备注，不硬拦"
        return "NOTE", "宏观新闻日：尾盘确认弱化，仅备注"
    if r7 < 0 and high_vol:
        return "BLOCK", "高波且 r7<0 → 当日不新开"
    if r7 < 0:
        return "WATCH", "r7<0 但波动/成交未到上半区，不作硬拦"
    return "PASS", "r7≥0，尾盘确认未否决"


def run(
    asof: str | None = None,
    account: str = "aggressive",
    extra_codes: list[str] | None = None,
    news_day: bool = False,
    sleep_s: float = 61.0,
) -> dict[str, Any]:
    asof = latest_trade_date(asof)
    held_any = load_holdings("both")
    holdings = load_holdings(account)
    top = load_top10()
    extra = list(extra_codes or [])
    try:
        from monday_e_plan import build_plan

        extra.extend(build_plan().get("planned_new_opens") or [])
    except Exception as exc:
        logging.warning("[SILENT-FAIL] monday_e_plan.build_plan 失败，planned_new_opens 丢失: %s", exc)
        pass
    codes = candidate_codes(top, extra, holdings)
    news = bool(news_day or asof in load_news_days())

    panel = load_panel_slice(codes, asof)
    vol_map = high_vol_flags(panel, asof)

    token = get_tushare_token()
    pro = None
    if token:
        import tushare as ts

        ts.set_token(token)
        pro = ts.pro_api(token)
    else:
        print(tushare_config_hint())

    rows: list[dict[str, Any]] = []
    last_tushare_at = 0.0
    for code in codes:
        in_top = (not top.empty) and code in set(top["ts_code"].astype(str))
        role = "holding" if code in held_any else (
            "new_open" if in_top or code in extra else "other"
        )
        need_mins = role == "new_open"
        mins = None
        src = "skipped"
        if need_mins:
            if (
                load_local_minutes(code, asof) is None
                and last_tushare_at > 0
                and (time.time() - last_tushare_at) < sleep_s
            ):
                time.sleep(max(0.0, sleep_s - (time.time() - last_tushare_at)))
            mins, src = fetch_minutes(pro, code, asof)
            if src == "stk_mins":
                last_tushare_at = time.time()
        r7info = r7_from_minutes(mins) if mins is not None else {
            "r7": None,
            "px_1400": None,
            "px_1430": None,
            "source": src,
        }
        if mins is not None:
            r7info["source"] = src
        vol = vol_map.get(code) or {"high_vol": False, "reason": "无日线对照"}
        action, note = verdict_row(
            role=role,
            r7=r7info["r7"],
            high_vol=bool(vol.get("high_vol")),
            news_day=news,
        )
        rows.append({
            "ts_code": code,
            "name": _name_of(code, top, held_any),
            "role": role,
            "account": (held_any.get(code) or {}).get("account") or "",
            "r7": r7info["r7"],
            "px_1400": r7info["px_1400"],
            "px_1430": r7info["px_1430"],
            "r7_source": r7info["source"],
            "high_vol": bool(vol.get("high_vol")),
            "vol_reason": vol.get("reason"),
            "action": action,
            "note": note,
        })

    blocked = [r for r in rows if r["action"] == "BLOCK"]
    payload = {
        "asof": asof,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "account": account,
        "news_day": news,
        "news_source": "flag_or_file" if news else "none",
        "writes_main_chain": False,
        "audit_only": True,
        "sell_rule": "卖出不受 r7 约束：逻辑破坏 / 5日到期 / −10%~−12%",
        "n_candidates": len(rows),
        "n_block": len(blocked),
        "blocked_codes": [r["ts_code"] for r in blocked],
        "rows": rows,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md = render_markdown(payload)
    OUT_MD.write_text(md, encoding="utf-8")
    return payload


def _pct(x: Any) -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return "—"
    return f"{float(x):+.2%}"


def render_markdown(payload: dict[str, Any]) -> str:
    news = "是（闸降级）" if payload.get("news_day") else "否"
    lines = [
        "## 尾盘 r7 新开闸（audit-only）",
        "",
        f"> 数据日 **{_iso(str(payload['asof']))}** ｜ 账户 `{payload.get('account')}` ｜ "
        f"宏观新闻日：{news} ｜ **不写回 score_v3**",
        "",
        f"{payload.get('sell_rule')}",
        "",
    ]
    blocked = payload.get("blocked_codes") or []
    if blocked:
        names = ", ".join(blocked)
        lines.append(f"**今日新开：BLOCK {len(blocked)} 只** — {names}")
    else:
        lines.append("**今日新开：无 BLOCK。**")
    lines += [
        "",
        "| 代码 | 名称 | 角色 | r7 | 高波 | 动作 | 说明 |",
        "|---|---|---|---:|:---:|---|---|",
    ]
    for r in payload.get("rows") or []:
        role = {"new_open": "新开", "holding": "已持有", "other": "其他"}.get(r["role"], r["role"])
        hv = "是" if r.get("high_vol") else "否"
        lines.append(
            f"| {r['ts_code']} | {r['name']} | {role} | {_pct(r.get('r7'))} | {hv} | "
            f"**{r['action']}** | {r.get('note')} |"
        )
    lines += [
        "",
        "> 规则：新开 + 高波 + r7<0 → BLOCK。已持有只标注。宏观新闻日全部降为 NOTE。",
        f"> 产出 `{OUT_MD.relative_to(ROOT)}` / `{OUT_JSON.relative_to(ROOT)}`。",
        "",
    ]
    return "\n".join(lines)


def format_recap_section(as_of: str | None = None) -> str:
    """复盘占位：有当日产出则读入，否则现算（收盘后分钟线已齐）。"""
    want = _yyyymmdd(as_of) if as_of else None
    if OUT_JSON.is_file():
        prev = json.loads(OUT_JSON.read_text(encoding="utf-8"))
        if not want or _yyyymmdd(str(prev.get("asof"))) == want:
            return render_markdown(prev)
    try:
        payload = run(asof=want)
        return render_markdown(payload)
    except Exception as exc:
        return (
            "## 尾盘 r7 新开闸（audit-only）\n\n"
            f"> 生成失败：{exc}。可手动运行 `python r7_new_open_gate.py`。\n"
        )


def main() -> None:
    p = argparse.ArgumentParser(description="14:30 新开 r7 确认闸（不改 score_v3）")
    p.add_argument("--date", default=None, help="YYYYMMDD，默认取 top10 / 面板最新交易日")
    p.add_argument("--account", default="aggressive", choices=["aggressive", "stable", "both"])
    p.add_argument("--codes", default="", help="额外代码，逗号分隔")
    p.add_argument("--news-day", action="store_true", help="宏观新闻日，闸降级为备注")
    p.add_argument("--section", action="store_true", help="只打印复盘段")
    p.add_argument("--sleep", type=float, default=61.0, help="stk_mins 间隔秒（积分档 1次/分钟）")
    args = p.parse_args()
    extra = [c.strip() for c in args.codes.split(",") if c.strip()]
    if args.section:
        print(format_recap_section(args.date))
        return
    payload = run(
        asof=args.date,
        account=args.account,
        extra_codes=extra,
        news_day=args.news_day,
        sleep_s=args.sleep,
    )
    print(render_markdown(payload))
    print(f"wrote {OUT_MD}  block={payload['n_block']}")


if __name__ == "__main__":
    main()
