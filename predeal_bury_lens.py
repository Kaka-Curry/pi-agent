# -*- coding: utf-8 -*-
"""股权事件前「埋弧」指纹透镜（audit-only，不写回 score_v3）。

侦测的是公开量价+资金结构，不是内幕账户。能抓到的是资金已经在埋的
后半段（中石 8/10–12 那种缩量横盘），抓不到知情人下第一单。

用法：
  .venv/bin/python predeal_bury_lens.py
  .venv/bin/python predeal_bury_lens.py --date 20260821
  .venv/bin/python predeal_bury_lens.py --selftest
  .venv/bin/python predeal_bury_lens.py --refresh --date 20260821

产出：
  output/predeal_bury_lens.json
  output/predeal_bury_lens.md
  output/guardian/predeal_bury_cache.csv
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from tushare_secrets import get_tushare_token
from universe import SEMICONDUCTOR_MATERIAL_WATCHLIST, STOCK_NAME_MAP

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
GUARD = OUT / "guardian"
CACHE = GUARD / "predeal_bury_cache.csv"
OUT_JSON = OUT / "predeal_bury_lens.json"
OUT_MD = OUT / "predeal_bury_lens.md"

# 产业甲方可能入股的小市值上游（热管理 / EMI / 材料 / 光器件）。
# 不进 CANDIDATE_STOCKS，避免污染 score_v3。
EXTRA_UPSTREAM: list[tuple[str, str]] = [
    ("300684.SZ", "中石科技"),
    ("300057.SZ", "飞荣达"),
    ("603133.SH", "碳元科技"),
    ("688093.SH", "世华科技"),
    ("002937.SZ", "兴瑞科技"),
    ("300570.SZ", "太辰光"),
    ("688205.SH", "德科立"),
    ("301205.SZ", "联特科技"),
    ("300548.SZ", "长芯博创"),
    ("688195.SH", "腾景科技"),
    ("688313.SH", "仕佳光子"),
    ("300620.SZ", "光库科技"),
    ("002281.SZ", "光迅科技"),
    ("300394.SZ", "天孚通信"),
    ("688025.SH", "杰普特"),
    ("601869.SH", "长飞光纤"),
    ("002436.SZ", "兴森科技"),
    ("300666.SZ", "江丰电子"),
    ("688146.SH", "中船特气"),
]

LOOKBACK_CAL = 140
CIRC_MV_MAX_YI = 400.0
DD_MIN = 0.25
CONSEC_STEALTH = 5
CONSEC_STRONG = 8
RET3_ABS_MAX = 0.06
TURN_RATIO_MAX = 0.80
LG3_MIN_WAN = 3000.0
FROM_LOW_MAX = 0.35
ISOLATED_RET = 0.05
PEER_RET_MAX = 0.015
CACHE_STALE_H = 20


def _yyyymmdd(s: str | None) -> str:
    if not s:
        return datetime.now().strftime("%Y%m%d")
    return str(s).replace("-", "").replace("/", "")[:8]


def _iso(d: str) -> str:
    d = _yyyymmdd(d)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def watchlist() -> dict[str, str]:
    """只扫可能被产业甲方入股的小市值上游，不扫整份 score_v3 池。"""
    names: dict[str, str] = {}
    for code, name, _grp in SEMICONDUCTOR_MATERIAL_WATCHLIST:
        names[code] = name
    for code, name in EXTRA_UPSTREAM:
        names[code] = name
    for code in list(names):
        names[code] = STOCK_NAME_MAP.get(code, names[code])
    return names


def _pro():
    tok = get_tushare_token()
    if not tok:
        raise RuntimeError("缺少 TUSHARE_TOKEN / tushare_token.txt")
    import tushare as ts

    return ts.pro_api(tok)


def _read_cache() -> pd.DataFrame:
    if not CACHE.is_file():
        return pd.DataFrame()
    df = pd.read_csv(CACHE)
    if df.empty:
        return df
    df["trade_date"] = df["trade_date"].astype(str)
    df["ts_code"] = df["ts_code"].astype(str)
    return df


def _cache_covers(codes: list[str], asof: str) -> bool:
    if not CACHE.is_file():
        return False
    age_h = (time.time() - CACHE.stat().st_mtime) / 3600
    if age_h > CACHE_STALE_H:
        return False
    df = _read_cache()
    if df.empty or "trade_date" not in df.columns:
        return False
    have = set(df["ts_code"].unique())
    if not set(codes).issubset(have):
        return False
    return str(df["trade_date"].max()) >= asof


def _need_fetch_codes(
    codes: list[str], cached: pd.DataFrame, asof: str, refresh: bool
) -> list[str]:
    """Codes that must be pulled. Stale max(trade_date) refreshes ALL codes.

    Old path only fetched missing tickers; when every name was cached but the
    last bar was 8/21, need=[] and the 9/4 scan scored 8/21 bars.
    """
    if refresh or cached.empty:
        return list(codes)
    have = set(cached["ts_code"].astype(str))
    cache_max = str(cached["trade_date"].max())
    if cache_max < asof:
        return list(codes)
    return [c for c in codes if c not in have]


def fetch_panel(codes: list[str], asof: str, refresh: bool) -> pd.DataFrame:
    cached = _read_cache()
    if not refresh and _cache_covers(codes, asof):
        return cached.loc[
            cached["ts_code"].isin(codes) & (cached["trade_date"] <= asof)
        ].copy()
    need = _need_fetch_codes(codes, cached, asof, refresh)
    if not need and not cached.empty:
        return cached.loc[
            cached["ts_code"].isin(codes) & (cached["trade_date"] <= asof)
        ].copy()

    pro = _pro()
    start = (datetime.strptime(asof, "%Y%m%d") - timedelta(days=LOOKBACK_CAL)).strftime("%Y%m%d")
    parts: list[pd.DataFrame] = []
    for i, code in enumerate(need):
        try:
            daily = pro.daily(ts_code=code, start_date=start, end_date=asof)
            mf = pro.moneyflow(ts_code=code, start_date=start, end_date=asof)
            basic = pro.daily_basic(
                ts_code=code,
                start_date=start,
                end_date=asof,
                fields="ts_code,trade_date,turnover_rate,circ_mv",
            )
        except Exception as exc:
            print(f"  skip {code}: {exc}")
            time.sleep(0.2)
            continue
        if daily is None or daily.empty:
            time.sleep(0.12)
            continue
        d = daily.copy()
        if mf is not None and not mf.empty:
            d = d.merge(
                mf[
                    [
                        "ts_code",
                        "trade_date",
                        "net_mf_amount",
                        "buy_lg_amount",
                        "sell_lg_amount",
                        "buy_elg_amount",
                        "sell_elg_amount",
                    ]
                ],
                on=["ts_code", "trade_date"],
                how="left",
            )
        else:
            for c in (
                "net_mf_amount",
                "buy_lg_amount",
                "sell_lg_amount",
                "buy_elg_amount",
                "sell_elg_amount",
            ):
                d[c] = pd.NA
        if basic is not None and not basic.empty:
            d = d.merge(basic, on=["ts_code", "trade_date"], how="left")
        else:
            d["turnover_rate"] = pd.NA
            d["circ_mv"] = pd.NA
        parts.append(d)
        if i % 8 == 7:
            time.sleep(0.35)
        else:
            time.sleep(0.12)

    if not parts and cached.empty:
        raise RuntimeError("未拉到任何行情/资金流")
    fetched = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    keep = [
        "ts_code",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "pre_close",
        "pct_chg",
        "amount",
        "turnover_rate",
        "circ_mv",
        "net_mf",
        "lg_net",
    ]
    if not fetched.empty:
        fetched["trade_date"] = fetched["trade_date"].astype(str)
        fetched["ts_code"] = fetched["ts_code"].astype(str)
        for c in (
            "open",
            "high",
            "low",
            "close",
            "pre_close",
            "pct_chg",
            "vol",
            "amount",
            "net_mf_amount",
            "buy_lg_amount",
            "sell_lg_amount",
            "buy_elg_amount",
            "sell_elg_amount",
            "turnover_rate",
            "circ_mv",
        ):
            if c in fetched.columns:
                fetched[c] = pd.to_numeric(fetched[c], errors="coerce")
        fetched["lg_net"] = (
            fetched.get("buy_lg_amount", 0).fillna(0)
            - fetched.get("sell_lg_amount", 0).fillna(0)
            + fetched.get("buy_elg_amount", 0).fillna(0)
            - fetched.get("sell_elg_amount", 0).fillna(0)
        )
        fetched = fetched.rename(columns={"net_mf_amount": "net_mf"})
        fetched = fetched[keep]
    if not cached.empty:
        old = cached.copy()
        if refresh:
            old = old.loc[~old["ts_code"].isin(need)]
        if not fetched.empty:
            old = old.loc[~old["ts_code"].isin(fetched["ts_code"])]
        out = pd.concat([old[keep], fetched], ignore_index=True) if not fetched.empty else old[keep]
    else:
        out = fetched
    GUARD.mkdir(parents=True, exist_ok=True)
    out.to_csv(CACHE, index=False)
    return out.loc[out["ts_code"].isin(codes) & (out["trade_date"] <= asof)].copy()


def _consec_pos(s: pd.Series) -> int:
    n = 0
    for v in reversed(list(s)):
        if pd.isna(v) or v <= 0:
            break
        n += 1
    return n


def score_one(g: pd.DataFrame, peer_ret: float, name: str) -> dict[str, Any] | None:
    g = g.sort_values("trade_date")
    if len(g) < 40:
        return None
    last = g.iloc[-1]
    if pd.isna(last["close"]) or pd.isna(last["pct_chg"]):
        return None
    circ_yi = float(last["circ_mv"]) / 1e4 if pd.notna(last.get("circ_mv")) else None
    if circ_yi is not None and circ_yi > CIRC_MV_MAX_YI:
        return None

    win60 = g.tail(60)
    hi = float(win60["high"].max())
    close = float(last["close"])
    pre = float(last["pre_close"]) if pd.notna(last.get("pre_close")) else close
    dd = (hi - close) / hi if hi > 0 else 0.0
    dd_pre = (hi - pre) / hi if hi > 0 else 0.0
    low20 = float(g.tail(20)["low"].min())
    from_low = (close / low20 - 1.0) if low20 > 0 else 0.0
    excursion = (float(last["high"]) / pre - 1.0) if pre > 0 else 0.0

    last3 = g.tail(3)
    last20 = g.tail(20)
    ret3 = float(last3.iloc[-1]["close"] / last3.iloc[0]["pre_close"] - 1.0)
    turn3 = float(last3["turnover_rate"].mean()) if last3["turnover_rate"].notna().any() else None
    turn20 = float(last20["turnover_rate"].mean()) if last20["turnover_rate"].notna().any() else None
    turn_ratio = (turn3 / turn20) if turn3 and turn20 and turn20 > 0 else None
    lg3 = float(last3["lg_net"].sum())
    mf3 = float(last3["net_mf"].sum()) if last3["net_mf"].notna().any() else 0.0
    consec = _consec_pos(g["lg_net"].iloc[:-1]) if len(g) > 1 else 0
    consec_incl = _consec_pos(g["lg_net"])

    quiet = (
        abs(ret3) <= RET3_ABS_MAX
        and turn_ratio is not None
        and turn_ratio <= TURN_RATIO_MAX
        and lg3 >= LG3_MIN_WAN
    )
    diverge = lg3 > 0 and mf3 < 0
    isolated = float(last["pct_chg"]) >= ISOLATED_RET * 100 and (
        peer_ret <= PEER_RET_MAX * 100 or excursion >= 0.10
    )

    flags = {
        "deep_dd": dd >= DD_MIN,
        "deep_dd_pre": dd_pre >= DD_MIN,
        "consec5": consec_incl >= CONSEC_STEALTH,
        "consec8": consec_incl >= CONSEC_STRONG,
        "quiet3": quiet,
        "diverge3": diverge,
        "isolated": isolated,
        "not_extended": from_low <= FROM_LOW_MAX,
    }
    score = 0
    if flags["deep_dd"]:
        score += 2
    if flags["consec8"]:
        score += 2
    elif flags["consec5"]:
        score += 1
    if flags["quiet3"]:
        score += 2
    if flags["diverge3"]:
        score += 2
    if flags["isolated"]:
        score += 2
    if flags["not_extended"]:
        score += 1

    tier = None
    if flags["isolated"] and flags["consec5"] and flags["deep_dd_pre"]:
        tier = "SPIKE"
    elif (
        flags["deep_dd"]
        and flags["consec5"]
        and flags["quiet3"]
        and flags["diverge3"]
        and flags["not_extended"]
    ):
        tier = "STEALTH"
    elif score >= 6 and flags["deep_dd"] and flags["consec5"]:
        tier = "WATCH"

    if tier is None:
        return None

    why = []
    if flags["deep_dd"]:
        why.append(f"距60日高点回撤 {dd:.0%}")
    if flags["consec8"]:
        why.append(f"大单连流入 {consec_incl} 日")
    elif flags["consec5"]:
        why.append(f"大单连流入 {consec_incl} 日")
    if flags["quiet3"]:
        why.append(f"近3日涨跌 {ret3:+.1%}、换手比 {turn_ratio:.2f}、大单+{lg3:.0f}万")
    if flags["diverge3"]:
        why.append(f"近3日全口径 {mf3:.0f}万 / 大单 {lg3:.0f}万（小单出）")
    if flags["isolated"]:
        why.append(f"当日 {float(last['pct_chg']):+.1f}% vs 观察池中位 {peer_ret:+.1f}%")

    return {
        "ts_code": str(last["ts_code"]),
        "name": name,
        "tier": tier,
        "score": score,
        "trade_date": str(last["trade_date"]),
        "close": round(close, 2),
        "pct": round(float(last["pct_chg"]), 2),
        "dd": round(dd, 3),
        "from_low20": round(from_low, 3),
        "circ_yi": None if circ_yi is None else round(circ_yi, 1),
        "consec_lg": consec_incl,
        "consec_lg_ex_today": consec,
        "ret3": round(ret3, 4),
        "turn_ratio": None if turn_ratio is None else round(turn_ratio, 3),
        "lg3_wan": round(lg3, 1),
        "mf3_wan": round(mf3, 1),
        "peer_ret": round(peer_ret, 2),
        "why": "；".join(why),
        "action": (
            "禁止追。已经是公告日抢跑，不是埋伏窗。"
            if tier == "SPIKE"
            else (
                "指纹成立，可以埋伏。不是成交确认，也不是明天必有公告。"
                if tier == "STEALTH"
                else "列入跟踪，缺静默或背离，先不当埋伏。"
            )
        ),
    }


def scan(panel: pd.DataFrame, names: dict[str, str], asof: str) -> list[dict[str, Any]]:
    day = panel.loc[panel["trade_date"] == asof]
    peer_ret = float(day["pct_chg"].median()) if not day.empty else 0.0
    hits: list[dict[str, Any]] = []
    for code, g in panel.groupby("ts_code"):
        row = score_one(g, peer_ret, names.get(str(code), str(code)))
        if row:
            hits.append(row)
    order = {"SPIKE": 0, "STEALTH": 1, "WATCH": 2}
    hits.sort(key=lambda r: (order.get(r["tier"], 9), -r["score"]))
    return hits


def render(payload: dict[str, Any], *, compact: bool = False) -> str:
    hits = payload.get("hits") or []
    stealth = [h for h in hits if h["tier"] == "STEALTH"]
    spike = [h for h in hits if h["tier"] == "SPIKE"]
    watch = [h for h in hits if h["tier"] == "WATCH"]
    title = f"埋弧侦测 · {payload.get('asof_iso')}"
    lines = [f"## {title}" if compact else f"# {title}", ""]
    if not compact:
        lines += [
            "> audit-only，不写回 score_v3。侦测的是公开指纹，不是内幕账户。",
            f"> 观察池 {payload.get('n_pool')} 只 · 数据日 {payload.get('asof_iso')}",
            "",
        ]
    if stealth:
        lines += [
            "### STEALTH（可以埋伏）",
            "",
            "| 代码 | 名称 | 收盘 | 回撤 | 大单连入 | 3日全口径/大单 | 为何 |",
            "|---|---|---:|---:|---:|---:|---|",
        ]
        for h in stealth:
            lines.append(
                f"| {h['ts_code']} | {h['name']} | {h['close']} | {h['dd']:.0%} | "
                f"{h['consec_lg']} | {h['mf3_wan']:.0f}/{h['lg3_wan']:.0f} | {h['why']} |"
            )
        lines += ["", f"> {stealth[0]['action']}", ""]
    else:
        lines += ["### STEALTH", "", "当日没有同时满足四条指纹的标的。", ""]

    if spike:
        lines += ["### SPIKE（禁止追）", ""]
        for h in spike:
            lines.append(f"- **{h['name']} {h['ts_code']}** {h['pct']:+.1f}% · {h['why']}")
        lines.append("")

    if watch:
        lines += ["### WATCH", ""]
        for h in watch:
            lines.append(f"- {h['name']} {h['ts_code']} 分 {h['score']} · {h['why']}")
        lines.append("")

    lines += [
        "> 命中 ≠ 明天有公告。席位和尾盘窗不挡这条信号。",
        "",
    ]
    return "\n".join(lines)


def run(asof: str | None = None, refresh: bool = False, codes: list[str] | None = None) -> dict[str, Any]:
    asof = _yyyymmdd(asof)
    names = watchlist()
    pool = list(codes) if codes else sorted(names)
    panel = fetch_panel(pool, asof, refresh=refresh)
    have_asof = (
        not panel.empty
        and asof in set(panel["trade_date"].astype(str))
    )
    if not have_asof:
        actual = str(panel["trade_date"].max()) if not panel.empty else "空"
        raise RuntimeError(
            f"埋弧面板没有 {asof}（缓存最新 {actual}），拒绝用旧K线冒充当日"
        )
    hits = scan(panel, names, asof)
    payload = {
        "asof": asof,
        "asof_iso": _iso(asof),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "n_pool": len(pool),
        "n_hits": len(hits),
        "n_stealth": sum(1 for h in hits if h["tier"] == "STEALTH"),
        "n_spike": sum(1 for h in hits if h["tier"] == "SPIKE"),
        "cache": str(CACHE.relative_to(ROOT)),
        "hits": hits,
        "disclaimer": "公开指纹推断，非内幕认定；不写回 score_v3。",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_MD.write_text(render(payload), encoding="utf-8")
    return payload


def format_recap_section(as_of: str | None = None) -> str:
    """每日复盘调用：当场扫描，不把席位/尾盘窗当门槛。"""
    try:
        return render(run(asof=as_of), compact=True)
    except Exception as exc:
        return (
            "## 埋弧侦测\n\n"
            f"> 扫描失败：{exc}。可手动运行 `python predeal_bury_lens.py`。\n"
        )


def selftest() -> int:
    """中石 8/12 必须打出 STEALTH；8/13 必须打出 SPIKE。"""
    names = {"300684.SZ": "中石科技"}
    panel = fetch_panel(["300684.SZ"], "20260813", refresh=False)
    if panel.empty or "300684.SZ" not in set(panel["ts_code"].astype(str)):
        panel = fetch_panel(["300684.SZ"], "20260813", refresh=True)
    p12 = panel.loc[panel["trade_date"] <= "20260812"]
    hits12 = scan(p12, names, "20260812")
    hits13 = scan(panel.loc[panel["trade_date"] <= "20260813"], names, "20260813")
    t12 = next((h["tier"] for h in hits12 if h["ts_code"] == "300684.SZ"), None)
    t13 = next((h["tier"] for h in hits13 if h["ts_code"] == "300684.SZ"), None)
    print("selftest 20260812", t12, hits12)
    print("selftest 20260813", t13, hits13)
    ok = t12 == "STEALTH" and t13 == "SPIKE"
    if not ok:
        print("SELFTEST FAIL: expected STEALTH on 0812 and SPIKE on 0813")
        return 1
    print("SELFTEST PASS")
    return 0


def main() -> None:
    p = argparse.ArgumentParser(description="股权事件前埋弧指纹（不改 score_v3）")
    p.add_argument("--date", default=None, help="YYYYMMDD")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--codes", default=None, help="逗号分隔 ts_code，默认观察池")
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--section", action="store_true")
    args = p.parse_args()
    if args.selftest:
        raise SystemExit(selftest())
    if args.section:
        print(format_recap_section(args.date))
        return
    codes = [c.strip().upper() for c in args.codes.split(",")] if args.codes else None
    payload = run(asof=args.date, refresh=args.refresh, codes=codes)
    print(render(payload))
    print(
        f"wrote {OUT_MD}  stealth={payload['n_stealth']}  "
        f"spike={payload['n_spike']}  hits={payload['n_hits']}"
    )


if __name__ == "__main__":
    main()
