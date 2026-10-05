#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
个股北向持股 (hk_hold) 为季末快照：日频接口在非季末日只返回港股。
本脚本：
  1) 拉取最近几个季末 A 股 hk_hold 快照写入 data/hk_hold_ashare_snapshots.csv
  2) 对 enrichment_daily / input_data_with_factors 按票前向填充 hk_ratio
  3) 用填充后的序列重算 hk_ratio_chg（季末跳变日非 0，其余日多为 0）

用法：
  python3 script_ffill_hk_ratio.py
  python3 script_ffill_hk_ratio.py --no-fetch   # 仅用本地快照/已有稀疏点做 ffill

Called by: agent / shell when refreshing northbound stock holdings.
Reads/writes:
  - data/enrichment_daily.csv  cols: trade_date(YYYY-MM-DD), ts_code, hk_ratio, hk_ratio_chg, …
  - data/input_data_with_factors.csv  same date/code keys + hk_ratio fields
  - data/hk_hold_ashare_snapshots.csv  trade_date(YYYYMMDD/parsed), ts_code, hk_ratio, vol, exchange
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import pandas as pd
import tushare as ts

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
ENRICH = DATA / "enrichment_daily.csv"
FACTORS = DATA / "input_data_with_factors.csv"
SNAP = DATA / "hk_hold_ashare_snapshots.csv"

# 已知有 A 股北向明细的季末日（Tushare hk_hold）
QUARTER_ENDS = [
    "20240329",
    "20240628",
    "20240930",
    "20241231",
    "20250331",
    "20250630",
    "20250930",
    "20251231",
    "20260331",
    "20260630",
    "20260930",
]


def _token() -> str:
    t = os.environ.get("TUSHARE_TOKEN", "").strip()
    if t:
        return t
    p = ROOT / "tushare_token.txt"
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    raise SystemExit("需要 TUSHARE_TOKEN 或 tushare_token.txt")


def fetch_snapshots(pro) -> pd.DataFrame:
    frames = []
    for d in QUARTER_ENDS:
        try:
            df = pro.hk_hold(trade_date=d)
        except Exception as e:
            print(f"  hk_hold {d} FAIL {e}")
            time.sleep(0.2)
            continue
        if df is None or df.empty:
            print(f"  hk_hold {d}: empty")
            time.sleep(0.15)
            continue
        a = df[df["ts_code"].astype(str).str.endswith((".SH", ".SZ"))].copy()
        print(f"  hk_hold {d}: total={len(df)} A={len(a)}")
        if len(a):
            a = a.rename(columns={"ratio": "hk_ratio"})
            frames.append(a[["trade_date", "ts_code", "hk_ratio", "vol", "exchange"]])
        time.sleep(0.2)
    if not frames:
        return pd.DataFrame()
    out = (
        pd.concat(frames, ignore_index=True)
        .drop_duplicates(["trade_date", "ts_code"])
        .sort_values(["ts_code", "trade_date"])
    )
    SNAP.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(SNAP, index=False)
    print(f"wrote {SNAP.name} n={len(out)} dates={sorted(out.trade_date.unique())}")
    return out


def _ffill_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    out = df.copy()
    out["trade_date"] = pd.to_datetime(out["trade_date"])
    if "hk_ratio" not in out.columns:
        out["hk_ratio"] = pd.NA
    before = int(pd.to_numeric(out["hk_ratio"], errors="coerce").notna().sum())

    sub = out[["trade_date", "ts_code", "hk_ratio"]].copy()
    sub["hk_ratio"] = pd.to_numeric(sub["hk_ratio"], errors="coerce")
    sub = sub.sort_values(["ts_code", "trade_date"])
    sub["hk_ratio"] = sub.groupby("ts_code", sort=False)["hk_ratio"].ffill()
    sub["hk_ratio_chg"] = sub.groupby("ts_code", sort=False)["hk_ratio"].diff()

    out = out.drop(columns=[c for c in ("hk_ratio", "hk_ratio_chg") if c in out.columns], errors="ignore")
    out = out.merge(
        sub[["trade_date", "ts_code", "hk_ratio", "hk_ratio_chg"]],
        on=["trade_date", "ts_code"],
        how="left",
    )
    after = int(pd.to_numeric(out["hk_ratio"], errors="coerce").notna().sum())
    last = out["trade_date"].max()
    last_n = int(
        pd.to_numeric(out.loc[out["trade_date"] == last, "hk_ratio"], errors="coerce").notna().sum()
    )
    return out, {"before": before, "after": after, "last_date": str(last.date()), "last_n": last_n}


def merge_snapshots_into_enrichment(snap: pd.DataFrame) -> None:
    if snap is None or snap.empty:
        if SNAP.exists():
            snap = pd.read_csv(SNAP, dtype={"ts_code": str})
        else:
            print("no snapshots; ffill from existing sparse points only")
            snap = pd.DataFrame()

    en = pd.read_csv(ENRICH, dtype={"ts_code": str})
    en["trade_date"] = pd.to_datetime(en["trade_date"])
    if not snap.empty:
        s = snap.copy()
        s["trade_date"] = pd.to_datetime(s["trade_date"].astype(str))
        s["hk_ratio"] = pd.to_numeric(s["hk_ratio"], errors="coerce")
        key = ["trade_date", "ts_code"]
        en = en.set_index(key)
        s = s.set_index(key)[["hk_ratio"]]
        en["hk_ratio"] = pd.to_numeric(en.get("hk_ratio"), errors="coerce")
        en.update(s)
        en = en.reset_index()

    en2, st = _ffill_frame(en)
    en2["trade_date"] = en2["trade_date"].dt.strftime("%Y-%m-%d")
    en2.to_csv(ENRICH, index=False)
    print(f"enrichment hk_ratio: {st['before']}→{st['after']}; {st['last_date']} nonnull={st['last_n']}")


def merge_into_factors() -> None:
    fac = pd.read_csv(FACTORS, dtype={"ts_code": str}, low_memory=False)
    fac["trade_date"] = pd.to_datetime(fac["trade_date"])
    en = pd.read_csv(
        ENRICH,
        dtype={"ts_code": str},
        usecols=["trade_date", "ts_code", "hk_ratio", "hk_ratio_chg"],
    )
    en["trade_date"] = pd.to_datetime(en["trade_date"])
    fac = fac.drop(columns=[c for c in ("hk_ratio", "hk_ratio_chg") if c in fac.columns], errors="ignore")
    fac = fac.merge(en, on=["trade_date", "ts_code"], how="left")
    last = fac["trade_date"].max()
    n = int(pd.to_numeric(fac.loc[fac["trade_date"] == last, "hk_ratio"], errors="coerce").notna().sum())
    fac["trade_date"] = fac["trade_date"].dt.strftime("%Y-%m-%d")
    fac.to_csv(FACTORS, index=False)
    print(f"factors merged hk_ratio; {last.date()} nonnull={n}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-fetch", action="store_true")
    args = ap.parse_args()
    snap = pd.DataFrame()
    if not args.no_fetch:
        print("fetch A-share hk_hold quarter snapshots…")
        snap = fetch_snapshots(ts.pro_api(_token()))
    merge_snapshots_into_enrichment(snap)
    merge_into_factors()
    print("done")


if __name__ == "__main__":
    main()
