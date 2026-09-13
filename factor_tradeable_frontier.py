#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
factor_tradeable_frontier.py — §167 可落地前沿：纯多头 × 分层成本 × 容量交叉
==============================================================================
为什么 §166 还不足以做决策（§21 数据铁律）：
  §166 用「多空价差 + 统一成本」评估因子，但这两条都不是本账户的真实约束：
    1. A股融券成本高、券源少、且本账户是纯多头 —— 多空价差不可实现。
       真正能落地的只有「D10 多头组合 vs 等权基准的超额」。
    2. 成本不是常数。微盘股单边滑点可达 50bp+，30亿成交额的大票 15bp 就够。
       §166 在所有门槛上套同一个 bp，会同时高估小盘、低估大票。
    3. §166 C 段只在 5000万门槛上测成本，而 rev_5d 的价差是随门槛上升而
       增强的（+19.3% → +50.5%）。最该测成本的高门槛区间恰恰没测。

本步做三件事：
  D. 门槛 × 成本 全矩阵（纯多头超额），补齐 §166 的交叉盲区。
  E. 分层真实成本：每个门槛配它自己的合理单边成本，得出「可落地净超额」。
  F. 落地判定：给出每个因子的采纳/拒绝结论 + 建议交易域（成交额门槛）。

口径：
  - 组合：因子值最高的 D10（10%），月末调仓，T+1 起算，等权。
  - 基准：同一可交易宇宙的等权收益（剔除宇宙 beta，只留选股 alpha）。
  - 成本：真实换手率(成分重叠法) x 2(卖出+买入) x 单边bp（单腿，非多空两腿）。

输出：
  data/all_a/factor_frontier.json
  output/recap/factor_frontier_{date}.md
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
OUT_JSON = ROOT / "data" / "all_a" / "factor_frontier.json"
OUT_MD_DIR = ROOT / "output" / "recap"

N_DECILES = 10
MIN_STOCKS = 200

# 日成交额门槛（千元，tushare amount 单位）
FLOORS = [0, 20_000, 50_000, 100_000, 300_000]
FLOOR_LABEL = {0: "无门槛", 20_000: "≥2亿", 50_000: "≥5亿",
               100_000: "≥10亿", 300_000: "≥30亿"}
# 分层真实单边成本(bp)：流动性越好，滑点越低。含佣金+印花税+滑点。
REALISTIC_COST_BPS = {0: 50.0, 20_000: 40.0, 50_000: 30.0,
                      100_000: 20.0, 300_000: 15.0}
# 交叉矩阵用的成本档
COST_GRID = [0, 15, 30, 50, 80]

FACTORS = ["illiq", "size_small", "size_large", "rev_5d", "rev_20d",
           "mom_20d", "mom_60d", "mom_120d", "bp_1_over_pb", "lowvol_20d"]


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
    vol = ret.rolling(20, min_periods=10).std()
    return {
        "illiq": (-np.log(amt)).reindex(dates),
        "size_small": (-np.log(mv)).reindex(dates),
        # size_large / mom_*: 检验 §160「全A动量反转」是否只在小微盘成立，
        # 以及大票域是否存在龙头效应（直接决定主线大票能否用动量）
        "size_large": (np.log(mv)).reindex(dates),
        "rev_5d": (-cum(5)).reindex(dates),
        "rev_20d": (-cum(20)).reindex(dates),
        "mom_20d": cum(20).reindex(dates),
        "mom_60d": cum(60).reindex(dates),
        "mom_120d": cum(120).reindex(dates),
        "bp_1_over_pb": (1.0 / pb.where(pb > 0)).reindex(dates),
        "lowvol_20d": (-vol).reindex(dates),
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


def long_only_excess(fac: pd.DataFrame, fwd: pd.DataFrame, amount: pd.DataFrame,
                     floor: float, cost_bps: float) -> dict:
    """
    纯多头 D10 组合 vs 同宇宙等权基准的净超额。
    成本只扣在多头这一腿（换手 x 买卖两次 x 单边bp）。
    """
    prev: set[str] = set()
    port_net, bench, excess, turns, sizes = [], [], [], [], []

    for d in fac.index:
        if d not in fwd.index or d not in amount.index:
            continue
        f, y, a = fac.loc[d], fwd.loc[d], amount.loc[d]
        m = f.notna() & y.notna() & a.notna() & (a >= floor)
        if m.sum() < MIN_STOCKS:
            continue
        f2, y2 = f[m], y[m]
        q = pd.qcut(f2.rank(method="first"), N_DECILES, labels=False, duplicates="drop")
        if q.nunique() != N_DECILES:
            continue
        top = set(f2.index[q == N_DECILES - 1])
        gross = float(y2[list(top)].mean())
        bm = float(y2.mean())

        turn = 1.0 if not prev else 1.0 - len(top & prev) / max(1, len(top))
        cost = turn * 2.0 * (cost_bps / 1e4)   # 单腿：卖旧 + 买新
        net = gross - cost

        port_net.append(net)
        bench.append(bm)
        excess.append(net - bm)
        turns.append(turn)
        sizes.append(int(m.sum()))
        prev = top

    if len(excess) < 12:
        return {"insufficient": True, "n_periods": len(excess)}

    ex = pd.Series(excess)
    p = perf_stats(pd.Series(port_net), 12)
    b = perf_stats(pd.Series(bench), 12)
    e = perf_stats(ex, 12)
    return {
        "n_periods": len(excess),
        "avg_universe_size": int(np.mean(sizes)),
        "avg_monthly_turnover": round(float(np.mean(turns)), 3),
        "port_net_ann": p.get("ann_ret"),
        "bench_ann": b.get("ann_ret"),
        "excess_ann": e.get("ann_ret"),
        "excess_t": round(float(ex.mean() / (ex.std() / np.sqrt(len(ex)))), 2)
        if ex.std() > 0 else None,
        "excess_winrate": round(float((ex > 0).mean()), 3),
        "port_MDD": p.get("MDD"),
        "excess_mean_monthly": round(float(ex.mean()), 4),
    }


def verdict(rows_by_floor: dict) -> dict:
    """
    基于分层真实成本下的净超额给出落地判定。三类结论：
      ADOPT      — 正超额显著，可作选股 alpha 进 PM 引擎。
      CONSTRAINT — 负超额显著。虽不能做空获利（A股约束），但"该档显著跑输"
                   本身是可用纪律：禁止在该特征上加仓 / 视为减仓信号。
      REJECT     — 两侧都不显著，无信息，不得进任何环节。
    """
    ok, bad = [], []
    for fl, r in rows_by_floor.items():
        if r.get("insufficient"):
            continue
        ex, t = r.get("excess_ann"), r.get("excess_t")
        if ex is None or t is None:
            continue
        if ex > 0.03 and t >= 2.0:
            ok.append((int(fl), ex, t, r["avg_universe_size"]))
        elif ex < -0.03 and t <= -2.0:
            bad.append((int(fl), ex, t, r["avg_universe_size"]))
    if not ok and bad:
        bad.sort(key=lambda x: x[1])       # 最负者为最强约束
        w = bad[0]
        return {
            "decision": "CONSTRAINT",
            "worst_floor": FLOOR_LABEL[w[0]],
            "worst_excess_ann": round(w[1], 4),
            "worst_t": w[2],
            "universe_at_worst": w[3],
            "constraint_floors": [FLOOR_LABEL[b[0]] for b in bad],
            "reason": ("该因子高档位显著跑输 → 作为『回避/减仓』约束使用，"
                       "不可作为加仓理由（A股纯多头无法靠做空获利）"),
        }
    if not ok:
        return {"decision": "REJECT",
                "reason": "分层真实成本下，任一交易域的净超额都不满足 >3%/年 且 t>=2"}
    ok.sort(key=lambda x: -x[1])
    best = ok[0]
    # 是否在机构可交易域（>=5亿）也成立
    robust = [o for o in ok if o[0] >= 50_000]
    return {
        "decision": "ADOPT" if robust else "ADOPT_SMALLCAP_ONLY",
        "best_floor": FLOOR_LABEL[best[0]],
        "best_excess_ann": round(best[1], 4),
        "best_t": best[2],
        "universe_at_best": best[3],
        "valid_floors": [FLOOR_LABEL[o[0]] for o in ok],
        "reason": ("在 ≥5亿成交额的可交易域仍有显著净超额"
                   if robust else "只在低流动性域有效，容量受限"),
    }


def main():
    print("=== §167 可落地前沿：纯多头 × 分层成本 × 容量 ===")
    ret, dates, piv = load()
    F = build_factors(ret, piv, dates)
    fwd = forward_returns(ret, dates)
    amount = piv["amount"]
    print(f"宇宙 {ret.shape[1]}只 / {ret.shape[0]}日 / {len(dates)}月末")

    result = {}

    print("\n[D] 门槛 × 成本 交叉矩阵（纯多头净超额年化）")
    for name in FACTORS:
        grid = {}
        print(f"\n  ── {name} ──")
        header = "    门槛\\成本 " + "".join(f"{c:>9d}bp" for c in COST_GRID)
        print(header)
        for fl in FLOORS:
            cells, row = [], {}
            for c in COST_GRID:
                r = long_only_excess(F[name], fwd, amount, fl, float(c))
                row[str(c)] = r
                cells.append("      n/a" if r.get("insufficient")
                             else f"{r['excess_ann']:+9.3f}")
            grid[str(fl)] = row
            print(f"    {FLOOR_LABEL[fl]:>8s} " + "".join(cells))
        result[name] = {"grid": grid}

    print("\n[E] 分层真实成本下的可落地净超额")
    print(f"    成本假设: " + ", ".join(
        f"{FLOOR_LABEL[f]}={REALISTIC_COST_BPS[f]:.0f}bp" for f in FLOORS))
    print(f"    {'因子':14s} " + "".join(f"{FLOOR_LABEL[f]:>12s}" for f in FLOORS))
    for name in FACTORS:
        realistic = {}
        cells = []
        for fl in FLOORS:
            r = long_only_excess(F[name], fwd, amount, fl,
                                 REALISTIC_COST_BPS[fl])
            realistic[str(fl)] = r
            if r.get("insufficient"):
                cells.append(f"{'n/a':>12s}")
            else:
                cells.append(f"{r['excess_ann']:+8.3f}(t{r['excess_t']:+.1f})"
                             .rjust(12))
        result[name]["realistic"] = realistic
        result[name]["verdict"] = verdict(realistic)
        print(f"    {name:14s} " + "".join(cells))

    print("\n[F] 落地判定（采纳: 净超额>3% 且 t>=2 | 约束: 净超额<-3% 且 t<=-2）")
    for name in FACTORS:
        v = result[name]["verdict"]
        if v["decision"] == "REJECT":
            print(f"  ✗ {name:14s} REJECT — {v['reason']}")
        elif v["decision"] == "CONSTRAINT":
            print(f"  ⚠ {name:14s} CONSTRAINT — 最差域 {v['worst_floor']} "
                  f"净超额 {v['worst_excess_ann']:+.1%} (t={v['worst_t']}, "
                  f"{v['universe_at_worst']}只) | 约束域 {v['constraint_floors']}")
            print(f"      用法: {v['reason']}")
        else:
            print(f"  ✓ {name:14s} {v['decision']} — 最优域 {v['best_floor']} "
                  f"净超额 {v['best_excess_ann']:+.1%} (t={v['best_t']}, "
                  f"{v['universe_at_best']}只) | 有效域 {v['valid_floors']}")
            print(f"      理由: {v['reason']}")

    today = date.today().isoformat()
    payload = {
        "generated_at": today,
        "universe": {"n_stocks": int(ret.shape[1]), "n_days": int(ret.shape[0]),
                     "n_months": len(dates)},
        "method": {
            "portfolio": "top decile (D10) long-only, monthly rebalance, T+1, equal weight",
            "benchmark": "equal-weight of same tradeable universe",
            "cost_model": "turnover x 2(sell+buy) x oneway_bps, single leg",
            "realistic_cost_bps_by_floor": {FLOOR_LABEL[k]: v
                                            for k, v in REALISTIC_COST_BPS.items()},
            "adopt_gate": "excess_ann > 3% and excess_t >= 2",
        },
        "provenance": ("§166 的多空价差与统一成本不可落地（A股纯多头 + 成本随流动性分层），"
                       "本步改为纯多头超额 + 分层成本，补齐门槛×成本交叉盲区"),
        "factors": result,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\n→ {OUT_JSON}")

    # markdown
    OUT_MD_DIR.mkdir(parents=True, exist_ok=True)
    md = [f"# §167 可落地前沿（纯多头 × 分层成本） — {today}", "",
          f"- 宇宙：真·全A {ret.shape[1]}只 / {ret.shape[0]}交易日 / {len(dates)}月末",
          "- 组合：因子 D10 纯多头，月末调仓，T+1 起算，等权",
          "- 基准：同一可交易宇宙等权（剔宇宙 beta，只留选股 alpha）",
          "- 成本：真实换手 x 2(卖买) x 单边bp（单腿）",
          "- 分层成本假设：" + "，".join(
              f"{FLOOR_LABEL[f]}={REALISTIC_COST_BPS[f]:.0f}bp" for f in FLOORS),
          "", "## E. 分层真实成本下的净超额年化（t值）", "",
          "| 因子 | " + " | ".join(FLOOR_LABEL[f] for f in FLOORS) + " | 判定 |",
          "|---|" + "---|" * (len(FLOORS) + 1)]
    for name in FACTORS:
        cells = []
        for fl in FLOORS:
            r = result[name]["realistic"][str(fl)]
            cells.append("n/a" if r.get("insufficient")
                         else f"{r['excess_ann']:+.1%} (t{r['excess_t']:+.1f})")
        v = result[name]["verdict"]
        tag = {"REJECT": "✗ 拒绝", "ADOPT": "✓ 采纳",
               "ADOPT_SMALLCAP_ONLY": "△ 仅小盘域",
               "CONSTRAINT": "⚠ 反向约束"}[v["decision"]]
        md.append(f"| {name} | " + " | ".join(cells) + f" | {tag} |")
    md += ["", "## F. 落地结论", ""]
    for name in FACTORS:
        v = result[name]["verdict"]
        if v["decision"] == "REJECT":
            md.append(f"- **{name}**：拒绝。{v['reason']}")
        elif v["decision"] == "CONSTRAINT":
            md.append(f"- **{name}**：⚠ **反向约束**。最差域 **{v['worst_floor']}** "
                      f"净超额 **{v['worst_excess_ann']:+.1%}/年**（t={v['worst_t']}，"
                      f"宇宙 {v['universe_at_worst']}只）；约束域 {v['constraint_floors']}。"
                      f"{v['reason']}")
        else:
            md.append(f"- **{name}**：{v['decision']}，最优交易域 **{v['best_floor']}**，"
                      f"净超额 **{v['best_excess_ann']:+.1%}/年**（t={v['best_t']}，"
                      f"宇宙 {v['universe_at_best']}只）；有效域 {v['valid_floors']}。"
                      f"{v['reason']}")
    md += ["", "> 判定门槛：分层真实成本下净超额 >3%/年 且 t>=2。",
           "> 未过门槛的因子不得进入 PM 引擎，避免把纸面异象当 alpha。"]
    p = OUT_MD_DIR / f"factor_frontier_{today}.md"
    p.write_text("\n".join(md))
    print(f"→ {p}")


if __name__ == "__main__":
    main()
