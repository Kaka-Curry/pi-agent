#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""wb_fetch_kl.py —— 为持仓趋势哨兵准备日 K 线文件（前复权）。

背景
----
`wb_trend_watch.py` 原本依赖 westock MCP 的 tool-results 缓存
（`mcp-westock-mcp-data_kline-*.txt`）拿 K 线。该缓存只在手动调用 MCP 时生成，
持仓一变就会「❌ K 线缺少：[...]」。本脚本用腾讯行情接口补上这一环，
产出与 westock 同格式的文件，再用 `--kl` 喂给哨兵。

输出：output/kl/wb_kl_YYYYMMDD.json
格式：{"data": [{"symbol": "sh688362", "data": {"nodes": [{date, open, last, high, low, volume}...]}}]}
      nodes 为**倒序**（新→旧），与哨兵 load_nodes 的约定一致。

用法：
  ./.venv/bin/python wb_fetch_kl.py              # 按 wb_trend_watch.POS 拉全部持仓
  ./.venv/bin/python wb_fetch_kl.py --n 120      # 指定条数（默认 90）
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "output" / "kl"

sys.path.insert(0, str(ROOT))
from wb_trend_watch import POS  # noqa: E402  持仓唯一源，避免两处维护


def fetch(code: str, n: int) -> list[dict]:
    url = (f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
           f"?param={code},day,,,{n},qfq")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    d = json.loads(urllib.request.urlopen(req, timeout=20).read().decode())
    node = d["data"][code]
    rows = node.get("qfqday") or node.get("day") or []
    out = []
    for r in rows:
        # 腾讯顺序：date, open, close, high, low, volume
        try:
            out.append({"date": r[0], "open": float(r[1]), "last": float(r[2]),
                        "high": float(r[3]), "low": float(r[4]),
                        "volume": float(r[5]) if len(r) > 5 else 0.0})
        except (ValueError, IndexError):
            continue
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=90)
    a = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    payload, bad = [], []
    for code in POS:
        try:
            nodes = fetch(code, a.n)
        except Exception as exc:
            bad.append((code, f"{type(exc).__name__}: {exc}"))
            continue
        if len(nodes) < 30:
            bad.append((code, f"仅 {len(nodes)} 条"))
            continue
        nodes_desc = list(reversed(nodes))          # 新→旧
        payload.append({"symbol": code, "data": {"nodes": nodes_desc}})
        print(f"  ✓ {code} {POS[code][0]:<6} {len(nodes_desc)} 条，最新 {nodes_desc[0]['date']} "
              f"收 {nodes_desc[0]['last']}")

    if bad:
        print(f"  ⚠️ {len(bad)} 只未取到：{bad}")
    if not payload:
        sys.exit("[FATAL] 一只都没取到，不写文件（避免哨兵拿到空表静默跑出「无警报」）")

    out = OUT_DIR / f"wb_kl_{date.today().strftime('%Y%m%d')}.json"
    out.write_text(json.dumps({"data": payload}, ensure_ascii=False), encoding="utf-8")
    print(f"→ {out}（{len(payload)} 只）")
    print(f"  下一步：./.venv/bin/python wb_trend_watch.py --kl {out}")


if __name__ == "__main__":
    main()
