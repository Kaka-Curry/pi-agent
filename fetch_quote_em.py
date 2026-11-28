#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_quote_em.py — 东财行情取数器（分钟线 / 实时快照 / 日K）

背景（2026-09-08 实测）：
  通达信直连方案（pytdx 1.72 / mootdx 0.11.7 + tdxpy）在 38 台内置服务器上
  **真取数成功率 0/38** —— TCP 可连、握手成功、但行情命令全部返回空。
  故改用东方财富公开行情接口，已通过 tushare 交叉校验（见 output/wb_datasource_probe_20260908.md）。

定位：**独立取数透镜，不进主链**。默认写 data/minute_bars_em/，不覆盖主链 data/minute_bars/。

用法：
  # 实时快照（7 只持仓 + 指数）
  ./.venv/bin/python fetch_quote_em.py --quote --codes 688807,601869,300857,000001

  # 拉 1 分钟线并落盘
  ./.venv/bin/python fetch_quote_em.py --bars --codes 688807,601869 --period 1 --lmt 240

  # 与 tushare 交叉校验日K
  ./.venv/bin/python fetch_quote_em.py --verify --codes 601869,300857

设计纪律（SILENT_FAILURE_RULES）：
  1. 取数失败必须抛错，绝不返回空 DataFrame / 填 0 / 沿用前值 —— 空结果 = 失败
  2. 每层都做断言：HTTP 非空、klines 非空、日期不倒流
  3. 两个源都会偶发 RemoteDisconnected，必须重试（指数退避）
"""

import argparse
import os
import sys
import time

import pandas as pd
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUTDIR = os.path.join(ROOT, "data", "minute_bars_em")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}
KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
QUOTE_URL = "https://push2.eastmoney.com/api/qt/ulist.np/get"
UT = "fa5fd1943c7b386f172d6893dbfba10b"

# period -> klt
PERIODS = {"1": 1, "5": 5, "15": 15, "30": 30, "60": 60, "day": 101, "week": 102, "month": 103}


class FetchError(RuntimeError):
    """取数失败 —— 明确失败，不允许静默兜底"""


def to_secid(code: str) -> str:
    """6/68/9 开头沪市(1.)，其余深市/北交(0.)"""
    code = code.strip()
    return ("1." if code[0] in "69" else "0.") + code


def to_tscode(code: str) -> str:
    code = code.strip()
    return code + (".SH" if code[0] in "69" else ".SZ")


def _get_json(url, params, tries=3, timeout=10):
    """带指数退避的请求；失败抛 FetchError（不返回空）"""
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last = e
            if i < tries - 1:
                time.sleep(0.6 * (2 ** i))
    raise FetchError(f"请求失败 {url}: {type(last).__name__}: {last}")


def fetch_kline(code: str, period="1", lmt=240, fqt=0) -> pd.DataFrame:
    """返回 DataFrame: trade_time, open, high, low, close, vol, amount"""
    if period not in PERIODS:
        raise FetchError(f"period 必须是 {list(PERIODS)} 之一，收到 {period}")
    p = {
        "secid": to_secid(code), "ut": UT,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57",
        "klt": PERIODS[period], "fqt": fqt, "end": "20500101", "lmt": lmt,
    }
    j = _get_json(KLINE_URL, p)
    data = (j or {}).get("data")
    if not data:
        raise FetchError(f"{code} 日/分钟K返回空 data（可能被限流或代码有误）: {str(j)[:120]}")
    klines = data.get("klines") or []
    if not klines:
        raise FetchError(f"{code} klines 为空")
    rows = [x.split(",") for x in klines]
    df = pd.DataFrame(rows, columns=["trade_time", "open", "high", "low", "close",
                                     "vol", "amount", "amp"][:len(rows[0])])
    for c in ("open", "high", "low", "close", "vol", "amount"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="raise")
    # 顺序断言：时间不得倒流
    if not df["trade_time"].is_monotonic_increasing:
        raise FetchError(f"{code} 时间轴倒流，拒绝使用")
    return df


def fetch_quote(codes) -> pd.DataFrame:
    """实时快照；返回 code, name, price, pct, vol, amount"""
    secids = ",".join(to_secid(c) for c in codes)
    p = {
        "secids": secids, "ut": UT, "fltt": "2",
        "fields": "f12,f14,f2,f3,f4,f5,f6,f15,f16,f17,f18",
    }
    j = _get_json(QUOTE_URL, p)
    data = (j or {}).get("data")
    if not data:
        raise FetchError(f"快照返回空 data: {str(j)[:120]}")
    diff = data.get("diff") or []
    if not diff:
        raise FetchError("快照 diff 为空")
    if isinstance(diff, dict):
        diff = list(diff.values())
    df = pd.DataFrame(diff)
    ren = {"f12": "code", "f14": "name", "f2": "price", "f3": "pct",
           "f5": "vol", "f6": "amount", "f15": "high", "f16": "low",
           "f17": "open", "f18": "pre_close"}
    df = df.rename(columns={k: v for k, v in ren.items() if k in df.columns})
    keep = [c for c in ["code", "name", "price", "pct", "open", "high",
                        "low", "pre_close", "vol", "amount"] if c in df.columns]
    return df[keep]


def save_bars(df: pd.DataFrame, code: str, outdir=DEFAULT_OUTDIR, date=None):
    """按主链现有结构落盘: {outdir}/{YYYYMMDD}/{code}_{SH}.csv"""
    if date is None:
        date = pd.to_datetime(df["trade_time"].iloc[-1]).strftime("%Y%m%d")
    d = os.path.join(outdir, date)
    os.makedirs(d, exist_ok=True)
    suffix = "SH" if code[0] in "69" else "SZ"
    path = os.path.join(d, f"{code}_{suffix}.csv")
    df.to_csv(path, index=False)
    return path


def verify_against_tushare(codes, lmt=12):
    """日K 与 tushare 逐日比对（tushare 会限频，故带退避）"""
    import tushare as ts
    sys.path.insert(0, ROOT)
    from tushare_secrets import get_tushare_token
    ts.set_token(get_tushare_token())
    pro = ts.pro_api()

    def _ts(code, s, e, tries=3):
        for i in range(tries):
            try:
                return pro.daily(ts_code=to_tscode(code), start_date=s, end_date=e)
            except Exception as ex:
                if i == tries - 1:
                    raise FetchError(f"tushare 不可用: {ex}")
                time.sleep(1.5 * (2 ** i))

    out = []
    for code in codes:
        em = fetch_kline(code, period="day", lmt=lmt)
        em["d8"] = em["trade_time"].str.replace("-", "", regex=False)
        tk = _ts(code, em["d8"].min(), em["d8"].max())
        if tk is None or tk.empty:
            out.append({"code": code, "status": "TUSHARE_EMPTY"})
            continue
        m = em.merge(tk, left_on="d8", right_on="trade_date")
        if m.empty:
            out.append({"code": code, "status": "NO_OVERLAP"})
            continue
        cdev = (m["close"].astype(float) - m["close_y"]).abs() / m["close_y"] * 100
        vdev = (m["vol"].astype(float) - m["vol_y"]).abs() / m["vol_y"] * 100
        out.append({
            "code": code, "status": "OK", "n_overlap": len(m),
            "close_max_dev_pct": round(cdev.max(), 5),
            "close_exact_rate": round(float((cdev < 0.001).mean()), 4),
            "vol_max_dev_pct": round(vdev.max(), 4),
            "verdict": "PASS" if cdev.max() < 0.01 else "FAIL",
        })
        time.sleep(1.0)
    return out


def main():
    ap = argparse.ArgumentParser(description="东财行情取数（独立透镜，不进主链）")
    ap.add_argument("--quote", action="store_true", help="实时快照")
    ap.add_argument("--bars", action="store_true", help="K线")
    ap.add_argument("--verify", action="store_true", help="与 tushare 交叉校验日K")
    # ⚠️ 默认值勿写死持仓（原为 2026-09 的老票表，换仓后静默取错标的）；
    #    需要持仓时用 --from-holdings 自动从 data/holdings.json 派生。
    ap.add_argument("--codes", default="", help="逗号分隔的 6 位代码；留空则配合 --from-holdings")
    ap.add_argument("--from-holdings", action="store_true",
                    help="从 data/holdings.json 派生代码（权威源，换仓后自动跟随）")
    ap.add_argument("--period", default="1", help="1/5/15/30/60/day")
    ap.add_argument("--lmt", type=int, default=240)
    ap.add_argument("--outdir", default=DEFAULT_OUTDIR)
    ap.add_argument("--save", action="store_true", help="落盘到 --outdir")
    a = ap.parse_args()
    codes = [c.strip() for c in a.codes.split(",") if c.strip()]

    if a.from_holdings:
        # 持仓从权威源派生（不 import holdings_config，避免读文件副作用）。
        # 守卫：缺源/空表/重复代码一律显式失败 —— 不许静默退化成空池跑完。
        import json as _json, pathlib as _pl
        _p = _pl.Path(__file__).resolve().parent / "data" / "holdings.json"
        if not _p.exists():
            sys.exit(f"❌ --from-holdings 但权威源不存在：{_p}")
        _rows = _json.loads(_p.read_text(encoding="utf-8"))
        if not isinstance(_rows, list) or not _rows:
            sys.exit(f"❌ {_p} 为空或非 list，拒绝静默跑空")
        _derived = [r["ts_code"][:6] for r in _rows]
        if len(set(_derived)) != len(_derived):
            sys.exit(f"❌ holdings.json 存在重复代码：{sorted({c for c in _derived if _derived.count(c) > 1})}")
        codes = _derived + codes
        print(f"[--from-holdings] 从 {_p.name} 派生 {len(_derived)} 只：{','.join(_derived)}")
    if not codes:
        sys.exit("❌ 未指定代码：请给 --codes 或 --from-holdings")
    # 去重保序（必须拆两行：同一语句里赋值 + 列表推导闭包引用会 UnboundLocalError）
    _seen = set()
    codes = [c for c in codes if not (c in _seen or _seen.add(c))]

    if a.quote:
        df = fetch_quote(codes)
        pd.set_option("display.width", 160)
        print("\n=== 实时快照 ===")
        print(df.to_string(index=False))
        if not a.bars and not a.verify:
            return

    if a.bars:
        print(f"\n=== {a.period} 分钟/日K ===")
        for c in codes:
            try:
                df = fetch_kline(c, period=a.period, lmt=a.lmt)
                extra = ""
                if a.save:
                    p = save_bars(df, c, a.outdir)
                    extra = f"  -> {p}"
                print(f"  ✅ {c}  {len(df)}根  {df['trade_time'].iloc[0]} ~ "
                      f"{df['trade_time'].iloc[-1]}  收={df['close'].iloc[-1]}{extra}")
            except FetchError as e:
                print(f"  ❌ {c}  {e}")
            time.sleep(0.2)

    if a.verify:
        print("\n=== 与 tushare 交叉校验（日K） ===")
        for r in verify_against_tushare(codes):
            if r["status"] == "OK":
                flag = "✅" if r["verdict"] == "PASS" else "❌"
                print(f"  {flag} {r['code']}  重叠{r['n_overlap']}日  "
                      f"收盘最大偏差 {r['close_max_dev_pct']:.5f}%  "
                      f"完全一致率 {r['close_exact_rate'] * 100:.0f}%  "
                      f"量最大偏差 {r['vol_max_dev_pct']:.3f}%")
            else:
                print(f"  ⚠️  {r['code']}  {r['status']}")


if __name__ == "__main__":
    main()
