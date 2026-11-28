# -*- coding: utf-8 -*-
"""
Chokepoint 卡点核心 · 低位买点观察表（每日刷新）
=================================================
只读 / audit-only：不训练、不改主链分数、不写回 score_v3。
复用 chokepoint_model.py 的因子口径，对 Serenity 159 只卡点核心
在当前截面重算「低位买点」信号，供每日复盘观察。

低位买点 buy_low_signal := 52周回撤 < -25% 且 收盘 < 250日年线 且 PE历史分位 < 0.5

输入: data/all_a/panel_long.parquet, data/all_a/moneyflow.parquet,
      output/serenity_v13.json, data/stock_basic_L.csv
输出: output/recap/chokepoint_lowbuy_watch_latest.md / .csv
      output/recap/chokepoint_lowbuy_watch_YYYYMMDD.md
用法: python chokepoint_watch_daily.py [--as-of YYYYMMDD]
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
PANEL = ROOT / "data/all_a/panel_long.parquet"
MF = ROOT / "data/all_a/moneyflow.parquet"
SER = ROOT / "output/serenity_v13.json"
BASIC = ROOT / "data/stock_basic_L.csv"
OUTD = ROOT / "output"
RECAP = OUTD / "recap"

LOW_DD, LOW_MA, LOW_PE = -0.25, 0.0, 0.5
LOOKBACK_DAYS = 520  # 约 2 年交易日，足够 252 滚动 + 250 均线


def _load_names() -> dict[str, str]:
    """中文名映射：serenity_v13.json 优先，stock_basic_L.csv 兜底。"""
    nm: dict[str, str] = {}
    if SER.exists():
        js = json.loads(SER.read_text(encoding="utf-8"))
        for s in js.get("stocks", []):
            c = s.get("code") or s.get("ts_code")
            if c and s.get("name"):
                nm[str(c)] = s["name"]
    try:
        sb = pd.read_csv(BASIC)
        cols = sb.columns.tolist()
        code_col = cols[0]
        name_col = "name" if "name" in cols else cols[1]
        for c, n in zip(sb[code_col].astype(str), sb[name_col].astype(str)):
            nm.setdefault(c, n)
    except Exception as e:
        print("[WARN] stock_basic 读取失败:", e)
    return nm


def build(as_of: str | None = None) -> tuple[pd.DataFrame, pd.Timestamp]:
    df = pd.read_parquet(PANEL)
    df["date"] = pd.to_datetime(df["date"].astype(str), format="%Y%m%d")
    df = df.sort_values(["ts_code", "date"]).reset_index(drop=True)
    df = df[df["market"].isin(["主板", "创业板", "科创板"])].copy()

    # ST / 退市 过滤（与模型一致）
    try:
        sb = pd.read_csv(BASIC)
        name_col = "name" if "name" in sb.columns else sb.columns[1]
        bad_names = sb[name_col].astype(str).str.contains("ST|退|\\*", regex=True, na=False)
        bad = set(sb.loc[bad_names, sb.columns[0]].astype(str))
        df = df[~df["ts_code"].astype(str).isin(bad)]
    except Exception as e:
        print("[WARN] ST 过滤跳过:", e)

    # 仅保留近 LOOKBACK_DAYS 个交易日，加速
    dts = np.sort(df["date"].unique())
    if len(dts) > LOOKBACK_DAYS:
        df = df[df["date"] >= dts[-LOOKBACK_DAYS]]

    def pivot(col):
        return df.pivot(index="date", columns="ts_code", values=col).sort_index()

    close = pivot("close")
    pe = pivot("pe")
    circ = pivot("circ_mv")

    rmax252 = close.rolling(252).max()
    ma250 = close.rolling(250).mean()
    drawdown252 = close / rmax252 - 1.0
    ma250_dist = close / ma250 - 1.0
    pe_pct_hist = pe.rolling(252).rank(pct=True)
    ret20 = close.pct_change(20)
    ret60 = close.pct_change(60)

    # 资金流强度（20日净流 / 流通市值；moneyflow 仅 2025-11 起）
    flow = None
    if MF.exists():
        mf = pd.read_parquet(MF)
        mf["trade_date"] = pd.to_datetime(mf["trade_date"].astype(str), format="%Y%m%d")
        mfp = (mf[["trade_date", "ts_code", "net_mf_amount"]]
               .pivot(index="trade_date", columns="ts_code", values="net_mf_amount")
               .sort_index().reindex(close.index))
        flow = (mfp.rolling(20).sum() / circ).replace([np.inf, -np.inf], np.nan)

    latest = pd.Timestamp(as_of) if as_of else close.index[-1]

    def at(x, d):
        return x.loc[d] if d in x.index else pd.Series(dtype=float)

    snap = pd.DataFrame({
        "close": at(close, latest),
        "drawdown252": at(drawdown252, latest),
        "ma250_dist": at(ma250_dist, latest),
        "pe_pct_hist": at(pe_pct_hist, latest),
        "ret20": at(ret20, latest),
        "ret60": at(ret60, latest),
        "flow_intensity": at(flow, latest) if flow is not None else np.nan,
    }).reset_index().rename(columns={"index": "ts_code"})

    snap["buy_low_signal"] = (
        (snap["drawdown252"] < LOW_DD) & (snap["ma250_dist"] < LOW_MA) & (snap["pe_pct_hist"] < LOW_PE)
    ).astype(int)

    # 只保留 Serenity 卡点核心
    js = json.loads(SER.read_text(encoding="utf-8"))
    smap = {s["code"]: s for s in js.get("stocks", []) if s.get("code")}
    snap["cp_SerS"] = snap["ts_code"].map(lambda c: smap.get(c, {}).get("SerS", np.nan))
    snap["cp_role"] = snap["ts_code"].map(lambda c: smap.get(c, {}).get("role", ""))
    core = snap[snap["ts_code"].isin(smap.keys())].copy()
    core = core.dropna(subset=["drawdown252", "ma250_dist", "pe_pct_hist"])

    nm = _load_names()
    core["name"] = core["ts_code"].map(lambda c: nm.get(c, ""))
    return core, latest


def write_report(core: pd.DataFrame, latest: pd.Timestamp) -> pd.DataFrame:
    RECAP.mkdir(parents=True, exist_ok=True)
    low = core[core["buy_low_signal"] == 1].copy()
    low = low.sort_values(["cp_SerS", "drawdown252"], ascending=[False, True]).reset_index(drop=True)

    rep = low[["ts_code", "name", "cp_SerS", "cp_role", "drawdown252", "ma250_dist",
               "pe_pct_hist", "flow_intensity", "ret20", "ret60"]]
    rep_cn = rep.rename(columns={
        "ts_code": "代码", "name": "名称", "cp_SerS": "卡点分SerS", "cp_role": "卡点角色",
        "drawdown252": "52周回撤", "ma250_dist": "距年线", "pe_pct_hist": "PE历史分位",
        "flow_intensity": "资金流强度", "ret20": "20日涨幅", "ret60": "60日涨幅",
    })
    stem = latest.strftime("%Y%m%d")

    lines = [
        f"# Chokepoint 卡点核心 · 低位买点观察表（{len(low)} 只）\n",
        f"> 数据源：通达信 · 截面日 {latest.strftime('%Y-%m-%d')}（收盘因子状态）\n",
        "> 规则：52周回撤 < -25% 且 收盘 < 250日年线 且 PE历史分位 < 0.5\n",
        "> 用途：Serenity Chokepoint Theory「找卡点 → 低点买入 → 长期持有」观察池\n",
        "> 性质：audit-only，不写回主链分数；不构成投资建议\n",
        f"| # | 代码 | 名称 | 卡点分 | 角色 | 52周回撤 | 距年线 | PE分位 | 资金流强度 | 20日 | 60日 |",
        "|---|------|------|-------:|:--:|-------:|------:|------:|------:|------:|------:|",
    ]
    for i, r in enumerate(rep.itertuples(), 1):
        fi = f"{r.flow_intensity*100:+.1f}%" if pd.notna(r.flow_intensity) else "n/a"
        lines.append(
            f"| {i} | {r.ts_code} | {r.name} | {r.cp_SerS:.0f} | {r.cp_role} | "
            f"{r.drawdown252*100:+.1f}% | {r.ma250_dist*100:+.1f}% | {r.pe_pct_hist:.2f} | "
            f"{fi} | {r.ret20*100:+.1f}% | {r.ret60*100:+.1f}% |"
        )
    lines.append(f"\n_卡点核心总数 {len(core)} 只，其中满足低位买点 {len(low)} 只。_\n")
    md = "\n".join(lines)

    (RECAP / f"chokepoint_lowbuy_watch_{stem}.md").write_text(md, encoding="utf-8")
    (RECAP / "chokepoint_lowbuy_watch_latest.md").write_text(md, encoding="utf-8")
    rep_cn.to_csv(RECAP / "chokepoint_lowbuy_watch_latest.csv", index=False, encoding="utf-8-sig")
    rep_cn.to_csv(RECAP / f"chokepoint_lowbuy_watch_{stem}.csv", index=False, encoding="utf-8-sig")
    return rep_cn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default=None, help="YYYYMMDD，默认最新截面")
    args = ap.parse_args()
    core, latest = build(args.as_of)
    rep = write_report(core, latest)
    print(f"[OK] {latest.strftime('%Y-%m-%d')} 卡点核心 {len(core)} 只，低位买点 {len(rep)} 只")
    print(rep[["代码", "名称", "卡点分SerS"]].to_string(index=False))


if __name__ == "__main__":
    main()
