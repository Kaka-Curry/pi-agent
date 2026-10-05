# -*- coding: utf-8 -*-
"""tail_ret 明日持仓预测：用最新交易日的尾盘 30 分钟信号预测下一交易日。

逻辑（已验证：tail_ret IC -0.057, ICIR -0.33, 13个月12负）：
  尾盘拉升(高 tail_ret) → 次日跑输（看跌，考虑减仓/规避）
  尾盘弱(低 tail_ret)   → 次日跑赢（看涨，持有/关注）

用法：python tail_ret_hold_predict.py [--date 20260911]
输出：持仓尾盘检查 + 池内明日看涨候选。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "minute_db" / "pool_min30.sqlite"
HOLDINGS = ROOT / "data" / "dual_account_holdings.json"


def load_tail_ret(date: str) -> pd.DataFrame:
    con = sqlite3.connect(str(DB))
    m = pd.read_sql_query(
        f"SELECT ts_code, trade_time, open, close, vol FROM bars_min WHERE trade_date='{date}'",
        con)
    con.close()
    m["trade_time"] = pd.to_datetime(m["trade_time"])
    rows = []
    for code, g in m.sort_values("trade_time").groupby("ts_code"):
        g = g.sort_values("trade_time")
        last = g.iloc[-1]
        rows.append({
            "ts_code": code,
            "tail_ret": last["close"] / last["open"] - 1 if last["open"] else np.nan,
            "tail_vol_share": last["vol"] / g["vol"].sum() if g["vol"].sum() else np.nan,
        })
    return pd.DataFrame(rows)


def load_held_codes() -> list[str]:
    d = json.loads(HOLDINGS.read_text(encoding="utf-8"))
    codes = []
    for sleeve in ("aggressive", "stable"):
        for h in d.get(sleeve, {}).get("holdings", []):
            if int(h.get("shares") or 0) > 0:
                codes.append(h["ts_code"])
    return sorted(set(codes))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    ap.add_argument("--top", type=int, default=10)
    args = ap.parse_args()

    if not args.date:
        con = sqlite3.connect(str(DB))
        args.date = con.execute("SELECT MAX(trade_date) FROM bars_min").fetchone()[0]
        con.close()
    df = load_tail_ret(args.date).dropna(subset=["tail_ret"])
    # 横截面百分位（1=尾盘拉升最强）
    df["pct"] = df["tail_ret"].rank(pct=True)
    nxt = pd.Timestamp(args.date) + pd.Timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += pd.Timedelta(days=1)

    held = load_held_codes()
    held_df = df[df["ts_code"].isin(held)].sort_values("tail_ret", ascending=False)

    print("=" * 66)
    print(f"tail_ret 明日持仓预测（信号日 {args.date} → 下一交易日 {nxt.date()}）")
    print(f"规则：尾盘拉升(高tail_ret)=次日看跌；尾盘弱(低tail_ret)=次日看涨")
    print("=" * 66)

    print(f"\n【持仓尾盘检查】{len(held_df)} 只")
    print(f"{'代码':<12}{'tail_ret':>10}{'百分位':>8}  信号")
    for _, r in held_df.iterrows():
        if r["pct"] >= 0.8:
            sig = "⚠️ 尾盘拉升→明日看跌(考虑减仓)"
        elif r["pct"] <= 0.2:
            sig = "✅ 尾盘弱→明日看涨(持有)"
        else:
            sig = "➖ 中性"
        print(f"{r['ts_code']:<12}{r['tail_ret']:>+10.3%}{r['pct']:>8.1%}  {sig}")

    print(f"\n【池内明日看涨候选】尾盘最弱 Top{args.top}（低 tail_ret）")
    bulls = df.nsmallest(args.top, "tail_ret")
    print(f"{'代码':<12}{'tail_ret':>10}{'百分位':>8}")
    for _, r in bulls.iterrows():
        print(f"{r['ts_code']:<12}{r['tail_ret']:>+10.3%}{r['pct']:>8.1%}")

    print(f"\n【池内明日看跌规避】尾盘拉升 Top{args.top}（高 tail_ret）")
    bears = df.nlargest(args.top, "tail_ret")
    print(f"{'代码':<12}{'tail_ret':>10}{'百分位':>8}")
    for _, r in bears.iterrows():
        print(f"{r['ts_code']:<12}{r['tail_ret']:>+10.3%}{r['pct']:>8.1%}")

    print("\n> 本输出为 tail_ret 单因子信号，不构成投资建议。真正的持仓决策应结合 score_v3/ML/大盘择时。")


if __name__ == "__main__":
    main()
