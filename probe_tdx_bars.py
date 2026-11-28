# -*- coding: utf-8 -*-
"""最小探针：mootdx get_security_bars 是否可取得 1min/日K，以及能翻到多深。

只读、不写任何主链数据。结论打印到 stdout。
用法:  python probe_tdx_bars.py [--code 600519] [--market 1]
"""
from __future__ import annotations

import argparse
import sys
import time

try:
    from tdxpy.hq import TdxHq_API  # mootdx >= 0.11 底层
except ImportError:
    try:
        from pytdx.hq import TdxHq_API
    except ImportError:
        raise SystemExit("无 pytdx/tdxpy，先 pip install mootdx")

try:
    from mootdx.consts import HQ_HOSTS
    SERVERS = [(n, ip, port) for n, ip, port in HQ_HOSTS]
except Exception:
    SERVERS = []

CAT = {8: "1min", 0: "5min", 4: "day"}


def try_one(api, ip, port, market, code, cat):
    if not api.connect(ip, port, time_out=3):
        return None
    try:
        data = api.get_security_bars(cat, market, code, 0, 800)
        return data
    finally:
        api.disconnect()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default="600519")
    ap.add_argument("--market", type=int, default=1)  # 1=SH 0=SZ
    ap.add_argument("--max-servers", type=int, default=8)
    args = ap.parse_args()

    if not SERVERS:
        print("无服务器列表 (HQ_HOSTS 为空)")
        return

    print(f"服务器 {len(SERVERS)} 个，试前 {args.max_servers} 个；标的 {args.code} market={args.market}")
    for name, ip, port in SERVERS[: args.max_servers]:
        api = TdxHq_API(raise_exception=False, auto_retry=False, multithread=False)
        t0 = time.time()
        try:
            data = try_one(api, ip, port, args.market, args.code, 8)  # 先试 1min
        except Exception as e:
            print(f"  {ip}:{port} {name:<12} 异常 {type(e).__name__}: {e}")
            continue
        ms = (time.time() - t0) * 1000
        if data and len(data) > 0:
            first = data[0].get("datetime")
            last = data[-1].get("datetime")
            print(f"  ✅ {ip}:{port} {name:<12} 1min 取到 {len(data)} 条 [{first} ~ {last}] ({ms:.0f}ms)")
            # 翻页测深度
            for off in (800, 1600, 2400, 3200, 4000, 4800):
                try:
                    if not api.connect(ip, port, time_out=3):
                        break
                    d2 = api.get_security_bars(8, args.market, args.code, off, 800)
                    api.disconnect()
                except Exception:
                    break
                if not d2 or len(d2) == 0:
                    print(f"      翻页 offset={off} 为空 → 最早边界在 {off} 根之前")
                    break
                print(f"      offset={off}: {len(d2)} 条 [{d2[0].get('datetime')} ~ {d2[-1].get('datetime')}]")
                time.sleep(0.05)
            api.disconnect()
            return  # 找到一个能用的服务器即止
        else:
            print(f"  ❌ {ip}:{port} {name:<12} 1min 空 ({ms:.0f}ms)")
    print("结论：前", args.max_servers, "个服务器 1min 均无数据")


if __name__ == "__main__":
    main()
