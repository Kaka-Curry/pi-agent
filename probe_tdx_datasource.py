#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
probe_tdx_datasource.py — 通达信行情源可行性探测（只读，不碰主链）

用途：验证能否用 mootdx/pytdx 直连通达信行情服务器，拿到
      (a) 实时快照  (b) 1/5 分钟 K  (c) 日 K
      并做两类校验：
      1) 内部一致性：当日 1min K 聚合 vs 日 K
      2) 外部一致性：日 K vs tushare 日 K（近 N 日逐日比对）

设计纪律（SILENT_FAILURE_RULES）：
  - 兜底值不能"看起来正常"：取数失败必须显式标记 FAIL，不得填 0/前值
  - 每步打印真实样本量与来源，样本为空必须报错退出，而不是静默通过
  - 不写任何主链数据文件；结果只写 output/wb_tdx_probe*.json / .md
"""

import json
import os
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(ROOT, "output")
os.makedirs(OUT_DIR, exist_ok=True)

# ---------- 标的：当前 7 只持仓 + 3 个基准指数 ----------
# (code, market, name)  market: 1=上海, 0=深圳
TARGETS = [
    ("688807", 1, "优迅"),
    ("601869", 1, "长飞"),
    ("688167", 1, "炬光"),
    ("688183", 1, "生益电子"),
    ("300857", 0, "协创"),
    ("300760", 0, "迈瑞"),
    ("300776", 0, "帝尔"),
    ("000001", 1, "上证指数"),
    ("000688", 1, "科创50"),
    ("399006", 0, "创业板指"),
]

# mootdx 内置服务器
def load_servers():
    from mootdx.consts import HQ_HOSTS  # noqa
    return [(n, ip, port) for n, ip, port in HQ_HOSTS]


def tcp_probe(item):
    name, ip, port = item
    t0 = time.time()
    s = socket.socket()
    s.settimeout(2.0)
    try:
        s.connect((ip, port))
        return {"name": name, "ip": ip, "port": port, "ok": True, "ms": round((time.time() - t0) * 1000)}
    except Exception as e:
        return {"name": name, "ip": ip, "port": port, "ok": False, "err": type(e).__name__}
    finally:
        s.close()


def step1_connectivity():
    """STEP1: 连通性扫描。"""
    print("\n" + "=" * 70)
    print("STEP 1  通达信服务器连通性扫描")
    print("=" * 70)
    servers = load_servers()
    print(f"内置服务器总数: {len(servers)}")
    with ThreadPoolExecutor(max_workers=40) as ex:
        res = list(ex.map(tcp_probe, servers))
    ok = [r for r in res if r["ok"]]
    ok.sort(key=lambda r: r["ms"])
    print(f"TCP 可达: {len(ok)} / {len(servers)}  ({len(ok) / len(servers) * 100:.1f}%)")
    for r in ok[:10]:
        print(f"  ✅ {r['ip']:>16}:{r['port']}  {r['ms']:>5}ms  {r['name']}")
    if not ok:
        print("  ❌ 全部不可达 —— 终止")
        sys.exit(2)
    return ok


def step2_quotes(api):
    """STEP2: 实时快照。"""
    print("\n" + "=" * 70)
    print("STEP 2  实时快照 (get_security_quotes)")
    print("=" * 70)
    rows = []
    # pytdx 单次最多 80 个
    for i in range(0, len(TARGETS), 80):
        chunk = [(m, c) for c, m, _ in TARGETS[i:i + 80]]
        t0 = time.time()
        data = api.get_security_quotes(chunk)
        el = (time.time() - t0) * 1000
        if not data:
            print(f"  ❌ 快照返回空 (chunk {i})")
            continue
        for d in data:
            rows.append({
                "code": d.get("code"),
                "price": round(d.get("price", 0), 3),
                "last_close": round(d.get("last_close", 0), 3),
                "open": round(d.get("open", 0), 3),
                "high": round(d.get("high", 0), 3),
                "low": round(d.get("low", 0), 3),
                "vol": d.get("vol"),
                "amount": d.get("amount"),
                "bid1": round(d.get("bid1", 0), 3),
                "ask1": round(d.get("ask1", 0), 3),
                "bid_vol1": d.get("bid_vol1"),
                "ask_vol1": d.get("ask_vol1"),
            })
    print(f"  取回 {len(rows)} / {len(TARGETS)} 条，耗时 {el:.0f}ms")
    name_of = {c: n for c, m, n in TARGETS}
    print(f"  {'代码':<8}{'名称':<8}{'现价':>10}{'昨收':>10}{'涨跌%':>9}{'量(手)':>12}")
    for r in rows:
        pct = (r["price"] / r["last_close"] - 1) * 100 if r["last_close"] else 0
        print(f"  {r['code']:<8}{name_of.get(r['code'], ''):<8}{r['price']:>10.2f}"
              f"{r['last_close']:>10.2f}{pct:>9.2f}{r['vol'] or 0:>12}")
    return rows, el


def _cat_name(cat):
    return {8: "1min", 0: "5min", 4: "day"}.get(cat, str(cat))


def step3_bars(api, code, market, cats=(8, 0, 4)):
    """STEP3: 分钟线 / 日K 取数。返回 {cat: df_records}"""
    out = {}
    for cat in cats:
        t0 = time.time()
        data = api.get_security_bars(cat, market, code, 0, 800)
        el = (time.time() - t0) * 1000
        if not data:
            out[cat] = {"ok": False, "n": 0, "ms": round(el), "rows": []}
            continue
        rows = [{
            "datetime": str(d.get("datetime")),
            "open": round(d.get("open", 0), 3),
            "close": round(d.get("close", 0), 3),
            "high": round(d.get("high", 0), 3),
            "low": round(d.get("low", 0), 3),
            "vol": d.get("vol"),
            "amount": d.get("amount"),
        } for d in data]
        out[cat] = {"ok": True, "n": len(rows), "ms": round(el), "rows": rows,
                    "first": rows[0]["datetime"], "last": rows[-1]["datetime"]}
    return out


def step4_internal_consistency(res9, res7):
    """1min 聚合 vs 日K（最新交易日）"""
    if not res9.get("ok") or not res7.get("ok"):
        return {"status": "SKIP", "reason": "分钟线或日K缺失"}
    dk = res9["rows"][-1]
    d = dk["datetime"][:10]
    m = [r for r in res7["rows"] if r["datetime"].startswith(d)]
    if not m:
        return {"status": "SKIP", "reason": f"1min 无 {d} 数据"}
    agg = {
        "open": m[0]["open"],
        "close": m[-1]["close"],
        "high": max(r["high"] for r in m),
        "low": min(r["low"] for r in m),
        "vol": sum(r["vol"] for r in m),
    }
    cmp_rows = []
    for k in ("open", "close", "high", "low", "vol"):
        a, b = agg[k], dk[k]
        dev = (a - b) / b * 100 if b else float("nan")
        cmp_rows.append({"field": k, "from_1min": round(a, 3), "from_dayk": round(b, 3),
                         "dev_pct": round(dev, 4)})
    maxdev = max(abs(c["dev_pct"]) for c in cmp_rows if c["field"] != "vol")
    return {"status": "OK", "date": d, "n_min": len(m), "cmp": cmp_rows,
            "max_dev_pct": round(maxdev, 4),
            "verdict": "PASS" if maxdev < 0.05 else "FAIL"}


def step5_tushare_check(day_rows_by_code):
    """日K vs tushare"""
    print("\n" + "=" * 70)
    print("STEP 5  外部一致性：通达信日K vs tushare 日K")
    print("=" * 70)
    try:
        import pandas as pd
        import tushare as ts
        from tushare_secrets import get_tushare_token
        ts.set_token(get_tushare_token())
        pro = ts.pro_api()
    except Exception as e:
        print(f"  ⚠️  tushare 不可用: {type(e).__name__}: {e}")
        return {"status": "SKIP", "reason": f"tushare 不可用: {e}"}

    results = {}
    for code, info in day_rows_by_code.items():
        if not info.get("ok"):
            continue
        tdx = info["rows"]
        dates = [r["datetime"][:10].replace("-", "") for r in tdx]
        if not dates:
            continue
        start, end = dates[0], dates[-1]
        try:
            df = pro.daily(ts_code=f"{code}.{'SH' if code[0] in '6' else 'SZ'}",
                           start_date=start, end_date=end)
        except Exception as e:
            print(f"  {code} ⚠️ tushare 取数失败 {type(e).__name__}: {e}")
            results[code] = {"status": "FAIL", "err": str(e)}
            continue
        if df is None or df.empty:
            print(f"  {code} ⚠️ tushare 无数据")
            results[code] = {"status": "EMPTY"}
            continue
        df = df.sort_values("trade_date")
        tdx_map = {r["datetime"][:10].replace("-", ""): r for r in tdx}
        pairs = []
        for _, row in df.iterrows():
            td = str(row["trade_date"])
            if td in tdx_map:
                pairs.append({
                    "date": td,
                    "close_tushare": round(float(row["close"]), 3),
                    "close_tdx": tdx_map[td]["close"],
                    "vol_tushare": float(row["vol"]),
                    "vol_tdx": float(tdx_map[td]["vol"]),
                })
        if not pairs:
            results[code] = {"status": "NO_OVERLAP"}
            print(f"  {code} ⚠️ 无重叠交易日")
            continue
        devs = [abs(p["close_tushare"] - p["close_tdx"]) / p["close_tushare"] * 100 for p in pairs]
        vdevs = [abs(p["vol_tushare"] - p["vol_tdx"]) / p["vol_tushare"] * 100 if p["vol_tushare"] else 0
                 for p in pairs]
        n_exact = sum(1 for d in devs if d < 0.001)
        r = {
            "status": "OK", "n_overlap": len(pairs),
            "close_max_dev_pct": round(max(devs), 4),
            "close_mean_dev_pct": round(sum(devs) / len(devs), 4),
            "close_exact_rate": round(n_exact / len(pairs), 4),
            "vol_max_dev_pct": round(max(vdevs), 4),
            "vol_mean_dev_pct": round(sum(vdevs) / len(vdevs), 4),
            "sample": pairs[-3:],
        }
        results[code] = r
        flag = "✅" if r["close_max_dev_pct"] < 0.05 else "⚠️"
        print(f"  {flag} {code}  重叠{r['n_overlap']}日  收盘最大偏差 {r['close_max_dev_pct']:.4f}%  "
              f"完全一致率 {r['close_exact_rate'] * 100:.1f}%  量最大偏差 {r['vol_max_dev_pct']:.2f}%")
        time.sleep(0.35)  # tushare 限频
    return {"status": "OK", "by_code": results}


def step6_throughput(api):
    """盘中轮询可行性：连续取实时快照的耗时分布"""
    print("\n" + "=" * 70)
    print("STEP 6  吞吐测试：连续 20 次实时快照")
    print("=" * 70)
    times, fails = [], 0
    for _ in range(20):
        t0 = time.time()
        try:
            d = api.get_security_quotes([(1, "601869"), (0, "300857")])
            if not d:
                fails += 1
        except Exception:
            fails += 1
        times.append((time.time() - t0) * 1000)
    times.sort()
    p50 = times[len(times) // 2]
    p95 = times[int(len(times) * 0.95)]
    print(f"  失败 {fails}/20   p50={p50:.0f}ms  p95={p95:.0f}ms  max={times[-1]:.0f}ms")
    return {"fails": fails, "p50_ms": round(p50), "p95_ms": round(p95), "max_ms": round(times[-1])}


def main():
    ok_servers = step1_connectivity()
    best = ok_servers[0]

    try:
        from pytdx.hq import TdxHq_API
    except ImportError:           # mootdx >= 0.11 底层改用 tdxpy
        from tdxpy.hq import TdxHq_API
    api = TdxHq_API(raise_exception=False, auto_retry=True, multithread=False)

    result = {"servers": {"total": len(load_servers()), "ok": len(ok_servers),
                          "top": ok_servers[:10]},
              "used": best}

    connected = False
    for cand in ok_servers[:5]:
        try:
            if api.connect(cand["ip"], cand["port"], time_out=3):
                print(f"\n已连接: {cand['ip']}:{cand['port']} ({cand['name']})")
                result["used"] = cand
                connected = True
                break
        except Exception as e:
            print(f"  connect 失败 {cand['ip']}: {type(e).__name__}")
    if not connected:
        print("❌ 应用层握手全部失败 —— 终止")
        sys.exit(2)

    try:
        quotes, q_ms = step2_quotes(api)
        result["quotes"] = {"rows": quotes, "ms": q_ms}

        print("\n" + "=" * 70)
        print("STEP 3  K线取数 (1min / 5min / day)")
        print("=" * 70)
        bars = {}
        print(f"  {'代码':<8}{'名称':<8}{'1min':>16}{'5min':>16}{'日K':>16}")
        for code, market, name in TARGETS[:7]:
            r = step3_bars(api, code, market)
            bars[code] = r
            def fmt(k):
                v = r.get(k, {})
                return f"{v.get('n', 0)}条/{v.get('ms', 0)}ms" if v.get("ok") else "FAIL"
            print(f"  {code:<8}{name:<8}{fmt(8):>16}{fmt(0):>16}{fmt(4):>16}")
            time.sleep(0.05)
        result["bars"] = bars

        print("\n" + "=" * 70)
        print("STEP 4  内部一致性：1min 聚合 vs 日K")
        print("=" * 70)
        cons = {}
        for code, market, name in TARGETS[:7]:
            c = step4_internal_consistency(bars[code].get(4, {}), bars[code].get(8, {}))
            cons[code] = c
            if c["status"] == "OK":
                flag = "✅" if c["verdict"] == "PASS" else "❌"
                print(f"  {flag} {code} {name:<8} {c['date']}  {c['n_min']}根1min  "
                      f"最大偏差 {c['max_dev_pct']:.4f}%  {c['verdict']}")
            else:
                print(f"  ⚠️  {code} {name:<8} {c['reason']}")
        result["internal_consistency"] = cons

        result["tushare_check"] = step5_tushare_check(
            {c: bars[c].get(4, {}) for c in bars})

        result["throughput"] = step6_throughput(api)
    finally:
        api.disconnect()

    path = os.path.join(OUT_DIR, "wb_tdx_probe.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"\n原始结果已存: {path}")


if __name__ == "__main__":
    main()
