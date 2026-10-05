# -*- coding: utf-8 -*-
"""上涨前 / 洗盘旗：5 日是否 +8%、是否涨停。不写回 score_v3。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scoring_config import (
    V3_ACCEL_DD_MAX,
    V3_ACCEL_RET1_MIN,
    V3_ACCEL_RET20_MIN,
    V3_ACCEL_VOLR_MIN,
    V3_LEAD_BIAS_MAX,
    V3_LEAD_BIAS_MIN,
    V3_LEAD_DD_MAX,
    V3_LEAD_DD_MIN,
    V3_LEAD_RET1_MAX,
    V3_LEAD_RET1_MIN,
    V3_LEAD_RET20_MIN,
    V3_LEAD_VOLR_MAX,
    V3_WASHOUT_RET1_MIN,
    V3_WASHOUT_RET20_MAX,
    V3_WASHOUT_RET5_MAX,
    V3_PREWAVE_BIAS_MAX,
    V3_PREWAVE_BIAS_MIN,
    V3_PREWAVE_DD10_MAX,
    V3_PREWAVE_DD10_MIN,
    V3_PREWAVE_DD60_MIN,
    V3_PREWAVE_RET1_MAX,
    V3_PREWAVE_RET1_MIN,
    V3_PREWAVE_RET20_MAX,
    V3_PREWAVE_RET20_MIN,
    V3_PREWAVE_VOLR_MAX,
    V3_PREWAVE_LG3_MIN,
    V3_PREWAVE_HARD_CONSEC,
)
from universe import CANDIDATE_TS_CODES
from v3_lead_overlay import _lg_streak, is_limit_up_ret

PANEL = ROOT / "data" / "input_data_with_factors.csv"
OUT = ROOT / "output" / "lead_setup_hit_report.md"


def main() -> None:
    df = pd.read_csv(PANEL, usecols=[
        "trade_date", "ts_code", "close", "high", "vol", "ret_1d", "ret_5d", "ret_20d", "bias_ma20",
        "buy_lg_amount", "sell_lg_amount",
    ])
    df["ts_code"] = df["ts_code"].astype(str)
    df = df[df["ts_code"].isin(CANDIDATE_TS_CODES)].copy()
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values(["ts_code", "trade_date"])
    g = df.groupby("ts_code", sort=False)
    df["high10"] = g["close"].transform(lambda s: s.rolling(10, min_periods=5).max())
    df["high60"] = g["high"].transform(lambda s: s.rolling(60, min_periods=30).max())
    vol20 = g["vol"].transform(lambda s: s.rolling(20, min_periods=10).mean())
    df["volr"] = pd.to_numeric(df["vol"], errors="coerce") / (vol20 + 1e-8)
    df["yest_ret"] = g["ret_1d"].shift(1)
    df["fwd_1d"] = g["close"].shift(-1) / df["close"] - 1.0
    df["fwd_5d"] = g["close"].shift(-5) / df["close"] - 1.0
    df["fwd_20d"] = g["close"].shift(-20) / df["close"] - 1.0
    lg = pd.to_numeric(df["buy_lg_amount"], errors="coerce") - pd.to_numeric(
        df["sell_lg_amount"], errors="coerce"
    )
    df["lg3"] = lg.groupby(df["ts_code"]).transform(lambda s: s.rolling(3, min_periods=3).sum())
    df["lg_consec"] = lg.groupby(df["ts_code"]).transform(_lg_streak)
    nxt = g["ret_1d"].shift(-1)
    df["lu_1d"] = [
        is_limit_up_ret(c, r) for c, r in zip(df["ts_code"], nxt)
    ]
    lu5 = False
    for i in range(1, 6):
        fut = g["ret_1d"].shift(-i)
        lu5 = lu5 | np.array([
            is_limit_up_ret(c, r) for c, r in zip(df["ts_code"], fut)
        ])
    df["lu_5d"] = lu5

    r1 = pd.to_numeric(df["ret_1d"], errors="coerce")
    bias = pd.to_numeric(df["bias_ma20"], errors="coerce")
    r20 = pd.to_numeric(df["ret_20d"], errors="coerce")
    r5 = pd.to_numeric(df["ret_5d"], errors="coerce")
    close = pd.to_numeric(df["close"], errors="coerce")
    dd = 1.0 - close / pd.to_numeric(df["high10"], errors="coerce")
    volr = pd.to_numeric(df["volr"], errors="coerce")
    today_lu = np.array([is_limit_up_ret(c, r) for c, r in zip(df["ts_code"], r1)])
    yest_lu = np.array([is_limit_up_ret(c, r) for c, r in zip(df["ts_code"], df["yest_ret"])])
    lead = (
        (~today_lu)
        & r1.between(V3_LEAD_RET1_MIN, V3_LEAD_RET1_MAX)
        & dd.between(V3_LEAD_DD_MIN, V3_LEAD_DD_MAX)
        & bias.between(V3_LEAD_BIAS_MIN, V3_LEAD_BIAS_MAX)
        & (r20 > V3_LEAD_RET20_MIN)
        & (volr < V3_LEAD_VOLR_MAX)
    )
    chase = yest_lu & (r1 >= 0) & (~today_lu)
    accel = (
        (~today_lu)
        & (~chase)
        & (r20 > V3_ACCEL_RET20_MIN)
        & (volr >= V3_ACCEL_VOLR_MIN)
        & (dd <= V3_ACCEL_DD_MAX)
        & (r1 > V3_ACCEL_RET1_MIN)
    )
    washed = (r20 <= V3_WASHOUT_RET20_MAX) | (r5 <= V3_WASHOUT_RET5_MAX)
    washout = (~today_lu) & (~chase) & washed & r1.between(V3_WASHOUT_RET1_MIN, 0.02)
    high60 = pd.to_numeric(df["high60"], errors="coerce")
    dd60 = 1.0 - close / high60
    not_mid = (~chase) & (~lead.fillna(False)) & (~accel.fillna(False))
    lg3 = pd.to_numeric(df["lg3"], errors="coerce")
    quiet = (
        (~today_lu)
        & not_mid
        & r1.between(V3_PREWAVE_RET1_MIN, V3_PREWAVE_RET1_MAX)
        & r20.between(V3_PREWAVE_RET20_MIN, V3_PREWAVE_RET20_MAX, inclusive="left")
        & (dd60 >= V3_PREWAVE_DD60_MIN)
        & (volr < V3_PREWAVE_VOLR_MAX)
        & dd.between(V3_PREWAVE_DD10_MIN, V3_PREWAVE_DD10_MAX)
        & bias.between(V3_PREWAVE_BIAS_MIN, V3_PREWAVE_BIAS_MAX)
    )
    prewave = (
        (~today_lu)
        & not_mid
        & r20.between(V3_PREWAVE_RET20_MIN, V3_PREWAVE_RET20_MAX, inclusive="left")
        & (dd60 >= V3_PREWAVE_DD60_MIN)
        & (lg3 > V3_PREWAVE_LG3_MIN)
    )
    hard = prewave & (pd.to_numeric(df["lg_consec"], errors="coerce") >= V3_PREWAVE_HARD_CONSEC)
    window = (
        (~today_lu)
        & not_mid
        & r20.between(V3_PREWAVE_RET20_MIN, V3_PREWAVE_RET20_MAX, inclusive="left")
        & (dd60 >= V3_PREWAVE_DD60_MIN)
    )

    labeled = df["fwd_5d"].notna()
    start = df.loc[labeled, "trade_date"].min()
    end = df.loc[labeled, "trade_date"].max()

    groups = {
        "池全部": labeled,
        "缩量回踩旗": labeled & lead.fillna(False),
        "升势放量旗": labeled & accel.fillna(False),
        "主升浪前v1缩量": labeled & quiet.fillna(False),
        "主升浪前v2大单": labeled & prewave.fillna(False),
        "主升浪前第三门": labeled & hard.fillna(False),
        "洗盘旗": labeled & washout.fillna(False),
        "上涨前或洗盘": labeled & (lead.fillna(False) | washout.fillna(False)),
        "涨停次日追": labeled & chase,
        "当日涨停": labeled & today_lu,
    }

    rows = []
    base = None
    for name, mask in groups.items():
        sub = df.loc[mask]
        n = int(len(sub))
        if n == 0:
            continue
        rec = {
            "set": name,
            "n": n,
            "fwd1": float(sub["fwd_1d"].mean()),
            "fwd5": float(sub["fwd_5d"].mean()),
            "hit8": float((sub["fwd_5d"] >= 0.08).mean()),
            "fwd20": float(sub["fwd_20d"].mean()) if sub["fwd_20d"].notna().any() else float("nan"),
            "hit15": float((sub.loc[sub["fwd_20d"].notna(), "fwd_20d"] >= 0.15).mean()) if sub["fwd_20d"].notna().any() else float("nan"),
            "lu1": float(sub["lu_1d"].mean()),
            "lu5": float(sub["lu_5d"].mean()),
        }
        rows.append(rec)
        if name == "池全部":
            base = rec

    lines = [
        "# 缩量回踩 / 升势放量 / 主升浪前旗命中（5 日 +8% / 20 日 +15%）",
        "",
        f"- 样本 {start.date()} → {end.date()} · 池 {len(CANDIDATE_TS_CODES)} 只",
        "- 旗标用 T 日收盘；收益从 T+1 起。不写回 score_v3。浪前 = 尚未走主升。",
        "",
        "| 集合 | n | 1日均 | 5日均 | 5日≥+8% | 20日均 | 20日≥+15% | 次日涨停 | 5日内涨停 | 相对池 5日≥+8% |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        lift = r["hit8"] / base["hit8"] if base and base["hit8"] else float("nan")
        fwd20 = "—" if r["fwd20"] != r["fwd20"] else f"{r['fwd20']:+.2%}"
        hit15 = "—" if r["hit15"] != r["hit15"] else f"{r['hit15']:.1%}"
        lines.append(
            f"| {r['set']} | {r['n']} | {r['fwd1']:+.2%} | {r['fwd5']:+.2%} | "
            f"{r['hit8']:.1%} | {fwd20} | {hit15} | {r['lu1']:.1%} | {r['lu5']:.1%} | {lift:.2f}× |"
        )
    lines += [
        "",
        "## 浪前年分（20 日≥+15%，对照=尚未主升窗，不是全池）",
        "",
        "| 年 | 窗 | v2 | 第三门 |",
        "|---|---:|---:|---:|",
    ]
    years = df["trade_date"].dt.year
    have20 = df["fwd_20d"].notna()
    for year in (2022, 2023, 2024, 2025, 2026):
        y = years == year
        cells = []
        for mask in (window, prewave, hard):
            sub = df.loc[y & have20 & mask.fillna(False), "fwd_20d"]
            cells.append("—" if len(sub) == 0 else f"{float((sub >= 0.15).mean()):.1%}")
        lines.append(f"| {year} | {cells[0]} | {cells[1]} | {cells[2]} |")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
