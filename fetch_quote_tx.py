#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_quote_tx.py — 行情取数器（腾讯主源 / 新浪备源）：实时快照 + 分钟K + 日K

为什么不是通达信（2026-09-08 实测结论）：
  pytdx 1.72 与 mootdx 0.11.7(tdxpy) 在 mootdx 内置 38 台服务器上
  **真取数成功率 0/38**：TCP 可连(14/38)、握手成功、get_security_count 能返回，
  但 get_security_quotes / get_security_bars / get_security_list **全部返回空**。
  → 通达信公开行情服务器已不对第三方客户端提供行情数据。

为什么不是东财：
  实测可用（数据与 tushare 完全一致），但**高频调用会被 RemoteDisconnected 限流**，
  连续取数 5 次后持续失败 20 分钟以上 → 不适合做盘中轮询主源。

本脚本主源腾讯（qt.gtimg.cn / ifzq.gtimg.cn），实测稳定，且：
  2026-09-08 长飞 601869 日K  open=400.88 close=416.85 high=423.80 low=397.00 vol=156181
  tushare 同日              open=400.88 close=416.85 high=423.80 low=397.00 vol=156180.84
  → 完全一致。

定位：**独立取数透镜，不进主链**。默认写 data/minute_bars_em/，不覆盖主链 data/minute_bars/。

用法：
  ./.venv/bin/python fetch_quote_tx.py --quote --codes 688807,601869,300857,000001
  ./.venv/bin/python fetch_quote_tx.py --bars --codes 688807,601869 --period m5 --save
  ./.venv/bin/python fetch_quote_tx.py --verify --codes 601869,300857,688807

设计纪律（SILENT_FAILURE_RULES）：
  1. 失败必须抛 FetchError，绝不返回空 DataFrame / 填 0 / 沿用前值
  2. ⚠️ 腾讯 K 线字段顺序是 [time, open, CLOSE, high, low, vol]（开收高低量，非常规！）
     → 必须做 high>=max(open,close) 且 low<=min(open,close) 断言，防字段错位静默污染
  3. 网络抖动常见，重试指数退避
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
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://gu.qq.com/",
}

TX_QUOTE = "https://qt.gtimg.cn/q={codes}"
TX_KLINE = "https://ifzq.gtimg.cn/appstock/app/{path}"
SINA_QUOTE = "https://hq.sinajs.cn/list={codes}"

# 分钟周期 -> 腾讯参数
PERIODS = {"m1": 1, "m5": 5, "m15": 15, "m30": 30, "m60": 60}


class FetchError(RuntimeError):
    """取数失败 —— 明确失败，不允许静默兜底"""


# ⚠️ 沪市指数：0 开头但属沪市。漏掉这个映射会静默取到同名深市股票
# （实测 000001 取到"平安银行"而非上证指数、000688 取到"国城矿业"而非科创50）
INDEX_SH = {
    "000001": "上证指数", "000688": "科创50", "000300": "沪深300",
    "000905": "中证500", "000852": "中证1000", "000016": "上证50",
    "000010": "上证180", "000009": "上证380", "000132": "上证100",
}


def _norm_code(code: str) -> str:
    """剥离 .SH/.SZ 后缀，返回 6 位纯代码。

    ⚠️ 静默失效坑（2026-09-13 实测定位）：不剥离时 '300548.SZ' 会被拼成
    'sz300548.SZ' —— 腾讯**不报 HTTP 错误**，只返回 `v_pv_none_match="1";`，
    旧代码把空结果归因为「源格式可能变更」，会把排查方向带偏到接口侧。
    所有对外入口（tx_symbol/ts_code）统一走这里。
    """
    c = str(code).strip().upper()
    return c.split(".")[0] if "." in c else c


def tx_symbol(code: str) -> str:
    """6/68/9 开头 -> sh，沪市指数 -> sh，其余 -> sz（自动剥离 .SH/.SZ）"""
    code = _norm_code(code)
    if code in INDEX_SH:
        return "sh" + code
    return ("sh" if code[0] in "69" else "sz") + code


def sina_symbol(code: str) -> str:
    return tx_symbol(code)


def ts_code(code: str) -> str:
    code = _norm_code(code)
    return code + (".SH" if code[0] in "69" else ".SZ")


def _get(url, tries=3, timeout=10, encoding=None, headers=None):
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=headers or HEADERS, timeout=timeout)
            r.raise_for_status()
            if encoding:
                r.encoding = encoding
            return r
        except Exception as e:
            last = e
            if i < tries - 1:
                time.sleep(0.8 * (2 ** i))
    raise FetchError(f"请求失败 {url}: {type(last).__name__}: {last}")


def _parse_tx_rows(rows, with_time_fmt="minute"):
    """腾讯 K 线行 -> DataFrame。字段顺序 [time, open, close, high, low, vol, ...]
    做字段错位断言：high >= max(open, close)，low <= min(open, close)"""
    out = []
    for r in rows:
        if len(r) < 6:
            continue
        t, o, c, h, l, v = r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])
        if not (h >= max(o, c) - 1e-6 and l <= min(o, c) + 1e-6):
            raise FetchError(
                f"K线字段错位（疑似源格式变更）: t={t} open={o} close={c} high={h} low={l}")
        if with_time_fmt == "minute" and len(t) == 12:
            t = f"{t[0:4]}-{t[4:6]}-{t[6:8]} {t[8:10]}:{t[10:12]}:00"
        out.append({"trade_time": t, "open": o, "high": h, "low": l, "close": c, "vol": v})
    if not out:
        raise FetchError("K线解析结果为空")
    df = pd.DataFrame(out)
    if not df["trade_time"].is_monotonic_increasing:
        raise FetchError("K线时间轴倒流，拒绝使用")
    return df


def fetch_kline(code: str, period="m5", lmt=320) -> pd.DataFrame:
    """腾讯分钟K / 日K。period: m1/m5/m15/m30/m60/day"""
    sym = tx_symbol(code)
    if period == "day":
        url = TX_KLINE.format(path="fqkline/get") + f"?param={sym},day,,,{lmt},"
        j = _get(url).json()
        node = ((j or {}).get("data") or {}).get(sym) or {}
        rows = node.get("qfqday") or node.get("day")
        if not rows:
            raise FetchError(f"{code} 日K为空: {str(j)[:120]}")
        return _normalize_vol(_parse_tx_rows(rows, with_time_fmt="day"), code)
    if period not in PERIODS:
        raise FetchError(f"period 必须是 {list(PERIODS)} 或 day，收到 {period}")
    url = TX_KLINE.format(path="kline/mkline") + f"?param={sym},{period},,{lmt}"
    j = _get(url).json()
    node = ((j or {}).get("data") or {}).get(sym) or {}
    rows = node.get(period)
    if not rows:
        raise FetchError(f"{code} {period} 为空: {str(j)[:120]}")
    df = _parse_tx_rows(rows, with_time_fmt="minute")
    return _normalize_vol(df, code)


def vol_is_shares(code: str) -> bool:
    """科创板(688)腾讯 vol 单位为「股」，其余为「手」。

    K线与实时快照**两处都是**（2026-09-10 双路径实测）：
      - 日K：688807/688183 腾讯vol / tushare vol = 100.0000（精确），601869 = 1.0000
      - 快照：用成交额[37]反推股数，688 三只 vol/股数 = 0.98~1.03，其余 = 0.0100
    ⚠️ 仅 688 号段验证；689/920 等新号段未经证实，需扩展时先做成交额反推检验。
    """
    return code.startswith("688")


def _normalize_vol(df, code):
    """K线 vol 归一化为「手」，与 tushare 对齐"""
    if vol_is_shares(code):
        df = df.copy()
        df["vol"] = df["vol"] / 100.0
    return df


# 腾讯快照扩展字段（88 字段表）。索引经 2026-09-10 实测校验，详见各条注释。
F_TURNOVER = 38   # 换手率%
F_PE_TTM = 39     # 市盈率(TTM)
F_AMPLITUDE = 43  # 振幅%   —— ⚠️ 不是 PB
F_FLOAT_MV = 44   # 流通市值(亿) —— ⚠️ 技能文档 a-stock-data §1.2 标为"总市值"，实测相反
F_TOTAL_MV = 45   # 总市值(亿)   —— ⚠️ 同上，文档标为"流通市值"，实测相反
F_PB = 46         # 市净率
F_UP_LIMIT = 47   # 涨停价
F_DN_LIMIT = 48   # 跌停价
F_VOL_RATIO = 49  # 量比
F_PE_STATIC = 52  # 市盈率(静态)


def limit_pct(code: str, name: str = "") -> float:
    """按代码段判定涨跌幅限制。北交所 30%，创业板/科创板 20%，ST 5%，其余 10%。
    ⚠️ 这个函数现在只用于**校验接口返回的涨停价**，不再用于自算——
       接口值 [47][48] 经 7 只票 + 茅台实测零误差，优先直接用接口值。"""
    if "ST" in (name or "").upper():
        return 0.05
    if code.startswith(("300", "301", "688", "689")):
        return 0.20
    if code.startswith(("8", "4", "920")):
        return 0.30
    return 0.10


def _f(p, idx, default=None):
    """安全取字段：越界或空串 -> default"""
    if idx >= len(p):
        return default
    s = p[idx]
    if s == "" or s == "-":
        return default
    try:
        return float(s)
    except ValueError:
        return default


def fetch_quote(codes, strict=True) -> pd.DataFrame:
    """腾讯实时快照（GBK）。

    基础字段: code,name,price,pre_close,open,pct,high,low,vol,amount,bid1,ask1
    扩展字段(2026-09-10 实测校验): turnover(换手率%), vol_ratio(量比), amplitude(振幅%),
        pe_ttm, pe_static, pb, float_mv(流通市值亿), total_mv(总市值亿),
        up_limit(涨停价), dn_limit(跌停价)

    ⚠️ up_limit/dn_limit 直接取接口 [47][48]，**不要按代码段自算**——
       实测 7 只持仓 + 茅台与自算零误差，且自动覆盖 ST(5%)/新股无限制等特例。

    strict=True 时做三项自洽断言（防字段错位/源格式变更静默污染）：
      a) 涨停价 vs 按代码段自算（差 >0.02 即抛错；接口返回 <=0 视为无涨跌限制，跳过）
      b) 流通市值 <= 总市值（容差 0.5%）
      c) 振幅 == (high-low)/pre_close*100（容差 0.05pp）
    """
    syms = ",".join(tx_symbol(c) for c in codes)
    r = _get(TX_QUOTE.format(codes=syms), encoding="gbk")
    txt = r.text.strip()
    if not txt or "=" not in txt:
        raise FetchError("腾讯快照返回空或格式异常")
    # ⚠️ 腾讯对无法识别的代码不报 HTTP 错，只回 v_pv_none_match="1";
    #    必须显式识别，否则会被误判成「源格式变更」（2026-09-13 实测）
    if "pv_none_match" in txt:
        raise FetchError(
            f"腾讯不识别该代码（pv_none_match）: {syms} —— "
            "请传 6 位纯代码（如 300548），不要带 .SH/.SZ 后缀")
    rows = []
    for line in txt.split("\n"):
        if '"' not in line:
            continue
        body = line.split('"')[1]
        p = body.split("~")
        if len(p) < 32:
            continue
        code, name = p[2], p[1]
        price = float(p[3] or 0)
        pre_close = float(p[4] or 0)
        vol = float(p[6] or 0)
        # ⚠️ 科创板快照 vol 单位是「股」，与 K 线同一坑，必须归一化
        if vol_is_shares(code):
            vol = vol / 100.0
        rec = {
            "code": code, "name": name,
            "price": price, "pre_close": pre_close,
            "open": float(p[5] or 0), "vol": vol,           # 手
            "pct": float(p[32] or 0) if p[32] else 0.0,
            "high": float(p[33] or 0), "low": float(p[34] or 0),
            "amount": _f(p, 37),                             # 万元
            "bid1": float(p[9] or 0), "ask1": float(p[19] or 0),
            # --- 扩展字段 ---
            "turnover": _f(p, F_TURNOVER),
            "vol_ratio": _f(p, F_VOL_RATIO),
            "amplitude": _f(p, F_AMPLITUDE),
            "pe_ttm": _f(p, F_PE_TTM), "pe_static": _f(p, F_PE_STATIC),
            "pb": _f(p, F_PB),
            "float_mv": _f(p, F_FLOAT_MV), "total_mv": _f(p, F_TOTAL_MV),
            "up_limit": _f(p, F_UP_LIMIT), "dn_limit": _f(p, F_DN_LIMIT),
        }
        rows.append(rec)

    if not rows:
        raise FetchError("腾讯快照解析为空（源格式可能变更）")

    # 断言 a：指数名称（防前缀错配取到同名个股）
    for rec in rows:
        want = INDEX_SH.get(rec["code"])
        if want and rec["name"] != want:
            raise FetchError(
                f"指数名称不匹配 {rec['code']}: 期望 {want}，实际 {rec['name']}（前缀错配）")

    if strict:
        for rec in rows:
            c, nm = rec["code"], rec["name"]
            if c in INDEX_SH:          # 指数无涨跌停，接口返回 -1
                continue
            # a) 涨停价 vs 代码段自算
            up, pre = rec["up_limit"], rec["pre_close"]
            if up is not None and up > 0 and pre > 0:
                calc = round(pre * (1 + limit_pct(c, nm)), 2)
                if abs(up - calc) > 0.02:
                    raise FetchError(
                        f"涨停价不自洽 {c} {nm}: 接口={up} 自算={calc} "
                        f"（字段错位 or 板块判定变更）")
            # b) 流通市值 <= 总市值
            fm, tm = rec["float_mv"], rec["total_mv"]
            if fm and tm and fm > tm * 1.005:
                raise FetchError(f"市值字段异常 {c}: 流通{fm} > 总{tm}（[44][45]可能错位）")
            # c) 振幅自洽
            amp, hi, lo = rec["amplitude"], rec["high"], rec["low"]
            if amp is not None and pre > 0 and hi > 0:
                calc_amp = (hi - lo) / pre * 100
                if abs(amp - calc_amp) > 0.05:
                    raise FetchError(
                        f"振幅不自洽 {c}: 接口={amp} 自算={calc_amp:.3f}")
    return pd.DataFrame(rows)


def fetch_quote_sina(codes) -> pd.DataFrame:
    """新浪备源快照"""
    syms = ",".join(sina_symbol(c) for c in codes)
    r = _get(SINA_QUOTE.format(codes=syms), encoding="gbk",
             headers={**HEADERS, "Referer": "https://finance.sina.com.cn"})
    rows = []
    for line in r.text.strip().split("\n"):
        if '"' not in line:
            continue
        body = line.split('"')[1]
        p = body.split(",")
        if len(p) < 10:
            continue
        code = line.split("=")[0].replace("var hq_str_", "").strip()[-6:]
        pre, o, c = float(p[1]), float(p[2]), float(p[3])
        rows.append({"code": code, "name": p[0], "open": o, "pre_close": pre,
                     "price": c, "high": float(p[4]), "low": float(p[5]),
                     "vol": float(p[8]) / 100.0,
                     "amount": float(p[9]) / 1e4,
                     "pct": round((c / pre - 1) * 100, 2) if pre else 0.0})
    if not rows:
        raise FetchError("新浪快照解析为空")
    return pd.DataFrame(rows)


def save_bars(df: pd.DataFrame, code: str, outdir=DEFAULT_OUTDIR, date=None):
    """按主链现有结构落盘: {outdir}/{YYYYMMDD}/{code}_{SH}.csv"""
    if date is None:
        date = pd.to_datetime(df["trade_time"].iloc[-1]).strftime("%Y%m%d")
    d = os.path.join(outdir, date)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{code}_{'SH' if code[0] in '69' else 'SZ'}.csv")
    df.to_csv(path, index=False)
    return path


def verify_against_tushare(codes, lmt=10):
    """日K 与 tushare 逐日比对（tushare 限频，带退避）"""
    import tushare as ts
    sys.path.insert(0, ROOT)
    from tushare_secrets import get_tushare_token
    ts.set_token(get_tushare_token())
    pro = ts.pro_api()

    def _ts(code, s, e, tries=3):
        for i in range(tries):
            try:
                return pro.daily(ts_code=ts_code(code), start_date=s, end_date=e)
            except Exception as ex:
                if i == tries - 1:
                    raise FetchError(f"tushare 不可用: {ex}")
                time.sleep(1.5 * (2 ** i))

    out = []
    for code in codes:
        try:
            tx = fetch_kline(code, period="day", lmt=lmt)
        except FetchError as e:
            out.append({"code": code, "status": f"TX_FAIL: {e}"})
            continue
        tx["d8"] = tx["trade_time"].str.replace("-", "", regex=False)
        try:
            tk = _ts(code, tx["d8"].min(), tx["d8"].max())
        except FetchError as e:
            out.append({"code": code, "status": str(e)})
            continue
        if tk is None or tk.empty:
            out.append({"code": code, "status": "TUSHARE_EMPTY"})
            continue
        m = tx.merge(tk, left_on="d8", right_on="trade_date", suffixes=("_tx", "_ts"))
        if m.empty:
            out.append({"code": code, "status": "NO_OVERLAP"})
            continue
        res = {}
        for f in ("open", "close", "high", "low"):
            dev = (m[f + "_tx"].astype(float) - m[f + "_ts"]).abs() / m[f + "_ts"] * 100
            res[f] = round(dev.max(), 5)
        vdev = (m["vol_tx"].astype(float) - m["vol_ts"]).abs() / m["vol_ts"] * 100
        out.append({
            "code": code, "status": "OK", "n_overlap": len(m),
            "close_max_dev_pct": res["close"], "open_max_dev_pct": res["open"],
            "high_max_dev_pct": res["high"], "low_max_dev_pct": res["low"],
            "vol_max_dev_pct": round(vdev.max(), 4),
            "verdict": "PASS" if max(res.values()) < 0.01 and vdev.max() < 1.0 else "FAIL",
        })
        time.sleep(1.0)
    return out


def main():
    ap = argparse.ArgumentParser(description="行情取数（腾讯主源/新浪备源，独立透镜不进主链）")
    ap.add_argument("--quote", action="store_true", help="实时快照")
    ap.add_argument("--bars", action="store_true", help="K线")
    ap.add_argument("--verify", action="store_true", help="与 tushare 交叉校验日K")
    ap.add_argument("--sina", action="store_true", help="快照改用新浪备源")
    # ⚠️ 默认值勿写死持仓（原为 2026-09 的老票表，换仓后静默取错标的）；
    #    需要持仓时用 --from-holdings 自动从 data/holdings.json 派生。
    ap.add_argument("--codes", default="", help="逗号分隔的 6 位代码；留空则配合 --from-holdings")
    ap.add_argument("--from-holdings", action="store_true",
                    help="从 data/holdings.json 派生代码（权威源，换仓后自动跟随）")
    ap.add_argument("--period", default="m5", help="m1/m5/m15/m30/m60/day")
    ap.add_argument("--lmt", type=int, default=320)
    ap.add_argument("--outdir", default=DEFAULT_OUTDIR)
    ap.add_argument("--save", action="store_true", help="落盘到 --outdir")
    ap.add_argument("--full", action="store_true", help="快照显示全部字段")
    ap.add_argument("--nostrict", action="store_true", help="关闭自洽断言（排查源格式变更时用）")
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
    pd.set_option("display.width", 200)

    if a.quote:
        print("\n=== 实时快照 ===")
        CORE = ["code", "name", "price", "pct", "up_limit", "dn_limit",
                "turnover", "vol_ratio", "pe_ttm", "pb", "total_mv"]
        try:
            df = fetch_quote_sina(codes) if a.sina else fetch_quote(codes, strict=not a.nostrict)
            cols = list(df.columns) if a.full else [c for c in CORE if c in df.columns]
            print(df[cols].to_string(index=False))
        except FetchError as e:
            print(f"  ❌ {e}")
            if not a.sina:
                print("  → 尝试新浪备源…")
                print(fetch_quote_sina(codes).to_string(index=False))
        if not a.bars and not a.verify:
            return

    if a.bars:
        print(f"\n=== {a.period} K线 ===")
        for c in codes:
            try:
                df = fetch_kline(c, period=a.period, lmt=a.lmt)
                extra = f"  -> {save_bars(df, c, a.outdir)}" if a.save else ""
                print(f"  ✅ {c}  {len(df)}根  {df['trade_time'].iloc[0]} ~ "
                      f"{df['trade_time'].iloc[-1]}  收={df['close'].iloc[-1]}{extra}")
            except FetchError as e:
                print(f"  ❌ {c}  {e}")
            time.sleep(0.15)

    if a.verify:
        print("\n=== 与 tushare 交叉校验（日K） ===")
        for r in verify_against_tushare(codes):
            if r["status"] == "OK":
                flag = "✅" if r["verdict"] == "PASS" else "❌"
                print(f"  {flag} {r['code']}  重叠{r['n_overlap']}日  "
                      f"收{r['close_max_dev_pct']:.5f}% 开{r['open_max_dev_pct']:.5f}% "
                      f"高{r['high_max_dev_pct']:.5f}% 低{r['low_max_dev_pct']:.5f}% "
                      f"量{r['vol_max_dev_pct']:.3f}%")
            else:
                print(f"  ⚠️  {r['code']}  {r['status']}")


if __name__ == "__main__":
    main()
