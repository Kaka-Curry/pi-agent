#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 westock data_kline 的指数日线原始结果落盘为 data/index_lens/*.csv

用法：python3 tools_fetch_index_lens.py <tool_result_json_path>
仅做解析 + 落盘，不做任何计算。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
OUTDIR = ROOT / "data" / "index_lens"

NAMES = {
    "sz399006": "创业板指",
    "sh000852": "中证1000",
    "sh932000": "中证2000",
    "sh000300": "沪深300",
    "sh000922": "中证红利",
    "sz399001": "深证成指",
    "sh000001": "上证指数",
    "sh000688": "科创50",
    "sz399303": "国证2000",
}


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python3 tools_fetch_index_lens.py <json_path>")
        return 2
    raw = Path(sys.argv[1]).read_text()
    payload = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    d = payload.get("data", payload)
    OUTDIR.mkdir(parents=True, exist_ok=True)
    rows = 0
    for item in d.get("data", []):
        sym = item.get("symbol")
        nodes = (item.get("data") or {}).get("nodes") or []
        if not nodes:
            print(f"[skip] {sym} empty")
            continue
        df = pd.DataFrame(nodes)
        df = df.rename(columns={"last": "close"})
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        df = df[["date", "open", "high", "low", "close", "volume", "amount"]].copy()
        df = df.sort_values("date").reset_index(drop=True)
        for c in ("open", "high", "low", "close", "volume", "amount"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        out = OUTDIR / f"{sym}.csv"
        df.to_csv(out, index=False)
        name = NAMES.get(sym, sym)
        print(f"[ok] {sym} {name}: {len(df)} rows, {df['date'].iloc[0]} ~ {df['date'].iloc[-1]} -> {out.name}")
        rows += 1
    errs = d.get("errors") or []
    if errs:
        print("[errors]", errs)
    print(f"total {rows} files in {OUTDIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
