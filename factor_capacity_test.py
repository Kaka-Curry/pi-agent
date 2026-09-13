#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
factor_capacity_test.py — §166 因子容量/成本压力测试（决定 §165 结论能否真用）
==============================================================================
为什么必须做这一步（§21 数据铁律）：
  §165 在真·全A 找到最强因子是 illiq(非流动性, t=+5.29, 多空年化+29.7%, 单调性1.0)
  与 size_small(多空+23.7%, 单调0.988)。但这两者本质都是"买最小、最不流动的股票"，
  是 A股最经典也最容易自欺的异象：
    - 容量陷阱：真实资金进不去，回测收益是纸面的。
    - 成本陷阱：小微盘买卖价差+冲击成本极高，月频换仓足以吃光价差。
    - 同质陷阱：illiq 与 size_small 可能是同一个因子的两种写法（高度相关）。
  不做这三项检验就采纳，等于把不可交易的幻觉当成 alpha。

三项检验：
  A. 因子相关性：illiq / size_small / rev_5d / bp 两两 Spearman 截面相关，
     判断是否只是同一因子的马甲。
  B. 可交易宇宙压力测试：逐步抬高日成交额门槛（0 / 2000万 / 5000万 / 1亿 / 3亿元），
     看多空价差是否随"可交易性"提升而衰减、何时消失。
  C. 交易成本压力测试：在可交易宇宙上加双边成本（0 / 15 / 30 / 50 / 80 bp 单边），
     月频换仓，看年化价差还剩多少、盈亏平衡成本是多少。

输出：
  data/all_a/factor_capacity.json
  output/recap/factor_capacity_{date}.md
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from data_hygiene import clean_ret_matrix, perf_stats

ROOT = Path(__file__).resolve().parent
RET = ROOT / "data" / "all_a" / "ret_matrix.parquet"
PANEL = ROOT / "data" / "all_a" / "panel_long.parquet"
OUT_JSON = ROOT / "data" / "all_a" / "factor_capacity.json"
OUT_MD_DIR = ROOT / "output" / "recap"

N_DECILES = 10
MIN_STOCKS = 200
# 日成交额门槛（单位：千元，tushare amount 字段单位为千元）
AMOUNT_FLOORS_KYUAN = [0, 20_000, 50_000, 100_000, 300_000]
COST_BPS_ONEWAY = [0, 15, 30, 50, 80]


def month_end_dates(ret: pd.DataFrame) -> list[str]:
    s = pd.Series(ret.index, index=ret.index)
    return [v.iloc[-1] for _, v in s.groupby(s.str[:6])]


def load():
    ret = clean_ret_matrix(pd.read_parquet(RET).sort_index())
    dates = month_end_dates(ret)
    cols = ["ts_code", "date", "pb", "total_mv", "amount"]
    df = pd.read_parquet(PANEL, columns=cols)
    df = df[df["date"].isin(set(dates))]
    piv = {c: df.pivot_table(index="date", columns="ts_code", values=c).sort_index()
           for c in ["pb", "total_mv", "amount"]}
    return ret, dates, piv


def build_factors(ret, piv, dates):
    logret = np.log1p(ret)

    def cum(n):
        return np.expm1(logret.rolling(n, min_periods=max(5, n // 2)).sum())

    amt = piv["amount"].where(piv["amount"] > 0)
    mv = piv["total_mv"].where(piv["total_mv"] > 0)
    pb = piv["pb"].replace([np.inf, -np.inf], np.nan)
    return {
        "illiq": (-np.log(amt)).reindex(dates),
        "size_small": (-np.log(mv)).reindex(dates),
        "rev_5d": (-cum(5)).reindex(dates),
        "bp_1_over_pb": (1.0 / pb.where(pb > 0)).reindex(dates),
    }


def forward_returns(ret, dates):
    idx = list(ret.index)
    pos = {d: i for i, d in enumerate(idx)}
    rows, keys = [], []
    for i, d in enumerate(dates[:-1]):
        p = pos.get(d)
        if p is None or p + 1 >= len(idx):
            continue
        seg = ret.loc[idx[p + 1]:dates[i + 1]]
        if seg.empty:
            continue
        rows.append(np.expm1(np.log1p(seg).sum(min_count=1)))
        keys.append(d)
    return pd.DataFrame(rows, index=keys)


# ---------------------------------------------------------------- A 相关性
def factor_correlations(F: dict[str, pd.DataFrame]) -> dict:
    names = list(F)
    out = {}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            cs = []
            for d in F[a].index:
                if d not in F[b].index:
                    continue
                x, y = F[a].loc[d], F[b].loc[d]
                m = x.notna() & y.notna()
                if m.sum() < MIN_STOCKS:
                    continue
                c = x[m].rank().corr(y[m].rank())
                if not pd.isna(c):
                    cs.append(c)
            if cs:
                out[f"{a}__vs__{b}"] = round(float(np.mean(cs)), 3)
    return out


# ------------------------------------------------- B/C 门槛 + 成本压力测试
def decile_ls_with_cost(fac: pd.DataFrame, fwd: pd.DataFrame,
                        amount: pd.DataFrame, floor_kyuan: float,
                        cost_bps_oneway: float) -> dict:
    """
    在"日成交额 >= floor"的可交易宇宙内做十分位多空，并扣双边换手成本。
    成本口径：多空各腿月频全额换仓的上界近似 = 2腿 x 2次(卖旧买新) x 单边成本,
    再按实际持仓重叠度打折（用相邻期成分重叠率估计真实换手）。
    """
    prev_top: set[str] = set()
    prev_bot: set[str] = set()
    ls_net, ls_gross, turnovers, n_stocks = [], [], [], []

    for d in fac.index:
        if d not in fwd.index or d not in amount.index:
            continue
        f, y, a = fac.loc[d], fwd.loc[d], amount.loc[d]
        m = f.notna() & y.notna() & a.notna() & (a >= floor_kyuan)
        if m.sum() < MIN_STOCKS:
            continue
        f2, y2 = f[m], y[m]
        q = pd.qcut(f2.rank(method="first"), N_DECILES, labels=False, duplicates="drop")
        if q.nunique() != N_DECILES:
            continue
        top = set(f2.index[q == N_DECILES - 1])
        bot = set(f2.index[q == 0])
        gross = y2[list(top)].mean() - y2[list(bot)].mean()

        # 真实换手率：本期成分中非上期持有的比例（两腿平均）
        if prev_top or prev_bot:
            t_turn = 1.0 - len(top & prev_top) / max(1, len(top))
            b_turn = 1.0 - len(bot & prev_bot) / max(1, len(bot))
            turn = (t_turn + b_turn) / 2.0
        else:
            turn = 1.0
        # 双边成本：换手比例 x 2(卖出+买入) x 单边成本 x 2腿
        cost = turn * 2.0 * (cost_bps_oneway / 1e4) * 2.0
        ls_gross.append(gross)
        ls_net.append(gross - cost)
        turnovers.append(turn)
        n_stocks.append(int(m.sum()))
        prev_top, prev_bot = top, bot

    if len(ls_net) < 12:
        return {"insufficient": True, "n_periods": len(ls_net)}
    g = perf_stats(pd.Series(ls_gross), 12)
    n = perf_stats(pd.Series(ls_net), 12)
    s = pd.Series(ls_net)
    return {
        "n_periods": len(ls_net),
        "avg_universe_size": int(np.mean(n_stocks)),
        "avg_monthly_turnover": round(float(np.mean(turnovers)), 3),
        "gross_ann_ret": g.get("ann_ret"),
        "net_ann_ret": n.get("ann_ret"),
        "net_MDD": n.get("MDD"),
        "net_t_stat": round(float(s.mean() / (s.std() / np.sqrt(len(s)))), 2)
        if s.std() > 0 else None,
        "net_mean_monthly": round(float(s.mean()), 4),
    }


def breakeven_cost_bps(fac, fwd, amount, floor) -> float | None:
    """求让净多空月均收益归零的单边成本(bp)。"""
    base = decile_ls_with_cost(fac, fwd, amount, floor, 0.0)
    if base.get("insufficient"):
        return None
    probe = decile_ls_with_cost(fac, fwd, amount, floor, 100.0)
    if probe.get("insufficient"):
        return None
    m0, m1 = base["net_mean_monthly"], probe["net_mean_monthly"]
    if m0 <= 0:
        return 0.0
    if m1 > 0:
        return 999.0  # 100bp 都打不穿
    return round(100.0 * m0 / (m0 - m1), 1)


def main():
    print("=== §166 因子容量/成本压力测试 ===")
    ret, dates, piv = load()
    F = build_factors(ret, piv, dates)
    fwd = forward_returns(ret, dates)
    amount = piv["amount"]

    print("\n[A] 因子截面相关性（Spearman 均值）")
    corr = factor_correlations(F)
    for k, v in sorted(corr.items(), key=lambda kv: -abs(kv[1])):
        flag = "  ← 高度同质！" if abs(v) > 0.7 else ""
        print(f"  {k:38s} {v:+.3f}{flag}")

    print("\n[B] 可交易宇宙压力测试（零成本，看容量衰减）")
    by_floor = {}
    for name in ["illiq", "size_small", "rev_5d", "bp_1_over_pb"]:
        by_floor[name] = {}
        line = [f"  {name:14s}"]
        for fl in AMOUNT_FLOORS_KYUAN:
            r = decile_ls_with_cost(F[name], fwd, amount, fl, 0.0)
            by_floor[name][str(fl)] = r
            if r.get("insufficient"):
                line.append("  n/a  ")
            else:
                line.append(f"{r['gross_ann_ret']:+.3f}({r['avg_universe_size']})")
        print(" ".join(line))
    print("        门槛(千元):    " + "   ".join(str(f) for f in AMOUNT_FLOORS_KYUAN))

    print("\n[C] 交易成本压力测试（门槛=5000万元/日，机构可交易近似）")
    by_cost = {}
    FLOOR = 50_000
    for name in ["illiq", "size_small", "rev_5d", "bp_1_over_pb"]:
        by_cost[name] = {}
        line = [f"  {name:14s}"]
        for c in COST_BPS_ONEWAY:
            r = decile_ls_with_cost(F[name], fwd, amount, FLOOR, float(c))
            by_cost[name][str(c)] = r
            line.append("  n/a  " if r.get("insufficient")
                        else f"{r['net_ann_ret']:+.3f}")
        be = breakeven_cost_bps(F[name], fwd, amount, FLOOR)
        by_cost[name]["breakeven_bps_oneway"] = be
        turn = by_cost[name]["0"].get("avg_monthly_turnover")
        print(f"{' '.join(line)}  | 盈亏平衡={be}bp 月换手={turn}")
    print("        单边成本(bp):  " + "     ".join(str(c) for c in COST_BPS_ONEWAY))

    payload = {
        "as_of": date.today().isoformat(),
        "purpose": "检验 §165 最强因子(illiq/size_small)是否只是不可交易的小微盘幻觉",
        "universe": f"真·全A {ret.shape[1]}只 / {ret.shape[0]}交易日 / {len(dates)}月末",
        "amount_unit": "千元 (tushare amount)",
        "A_factor_correlations": corr,
        "B_by_amount_floor": by_floor,
        "C_by_cost_at_floor_50m": by_cost,
        "cost_model": "换手率 x 2(买卖) x 单边bp x 2腿(多+空)",
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    json.dump(payload, open(OUT_JSON, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"\n→ 已写 {OUT_JSON}")

    OUT_MD_DIR.mkdir(parents=True, exist_ok=True)
    md = OUT_MD_DIR / f"factor_capacity_{date.today().isoformat()}.md"
    L = [f"# §166 因子容量/成本压力测试 — {date.today().isoformat()}", "",
         f"- 宇宙：{payload['universe']}", f"- 目的：{payload['purpose']}", "",
         "## A. 因子相关性（判断是否同质马甲）", "",
         "| 因子对 | Spearman均值 | 判定 |", "|---|---|---|"]
    for k, v in sorted(corr.items(), key=lambda kv: -abs(kv[1])):
        L.append(f"| {k} | {v:+.3f} | {'高度同质' if abs(v) > 0.7 else ('中度相关' if abs(v) > 0.4 else '基本独立')} |")
    L += ["", "## B. 成交额门槛 → 多空年化（零成本）", "",
          "| 因子 | " + " | ".join(f"≥{f/10000:.0f}亿" if f >= 10000 else "无门槛"
                                    for f in AMOUNT_FLOORS_KYUAN) + " |",
          "|---" * (len(AMOUNT_FLOORS_KYUAN) + 1) + "|"]
    for name in by_floor:
        cells = []
        for fl in AMOUNT_FLOORS_KYUAN:
            r = by_floor[name][str(fl)]
            cells.append("n/a" if r.get("insufficient")
                         else f"{r['gross_ann_ret']:+.1%}({r['avg_universe_size']}只)")
        L.append(f"| {name} | " + " | ".join(cells) + " |")
    L += ["", "## C. 交易成本 → 净多空年化（门槛5000万/日）", "",
          "| 因子 | " + " | ".join(f"{c}bp" for c in COST_BPS_ONEWAY) + " | 盈亏平衡 | 月换手 |",
          "|---" * (len(COST_BPS_ONEWAY) + 3) + "|"]
    for name in by_cost:
        cells = []
        for c in COST_BPS_ONEWAY:
            r = by_cost[name][str(c)]
            cells.append("n/a" if r.get("insufficient") else f"{r['net_ann_ret']:+.1%}")
        L.append(f"| {name} | " + " | ".join(cells) +
                 f" | {by_cost[name]['breakeven_bps_oneway']}bp "
                 f"| {by_cost[name]['0'].get('avg_monthly_turnover')} |")
    L += ["", "> 成本模型：换手率 x 2(买卖) x 单边bp x 2腿。",
          "> 若因子在高成交额门槛下价差消失，说明它只是小微盘/流动性幻觉，不可用于真实组合。"]
    md.write_text("\n".join(L), encoding="utf-8")
    print(f"→ 已写 {md}")


if __name__ == "__main__":
    main()
