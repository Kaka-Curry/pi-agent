# -*- coding: utf-8 -*-
"""
mainline 板块轮动表达改写验证（2026-08-15，落实 playbook §17.2）

论点：mainline 是行业 beta 不是选股 alpha，且行业内挑个股跑输行业均值(-0.27pp)。
故表达层应改为「强势行业等权」而非「Top10 个股集中」——验证：是否保留 edge、且降个股特质风险/回撤。

做法（严格样本外）：
  - 原始：每再平衡期按 sector_ret_20d 取全宇宙 Top10 个股（当前 mainline 表达）
  - 轮动：每期选 sector_ret_20d 最强的 TopK 行业，行业内取成员等权（每行业限 topN 名），
         行业间等权 → 纯板块轮动 tilt，无单一龙头押注
  - 对比：均超额、胜率、最大回撤、行业集中度(HHI)、单期持股数
口径：持有5日 / 单边0.15%成本 / fwd5 严格样本外 / 复利净值
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import unified_alpha_model as uam  # noqa: E402

OUT_JSON = ROOT / "data" / "mainline_sector_rotation.json"


def recover_sectors(df):
    d = df.drop_duplicates(subset=["trade_date", "ts_code"]).copy()
    d["sector_ret_20d"] = d.groupby("ts_code")["sector_ret_20d"].ffill().bfill()
    piv = d.pivot(index="trade_date", columns="ts_code", values="sector_ret_20d")
    code2sec = {}
    for i, (_, grp) in enumerate(pd.Series({
        c: hashlib.md5(np.nan_to_num(np.round(piv[c].values.astype(float), 6)).tobytes()).hexdigest()
        for c in piv.columns
    }).groupby(lambda k: k)):
        for c in grp.index:
            code2sec[c] = i
    return code2sec


def build_portfolio(df, top_k_sectors=5, per_sector=5, hold=5, cost=0.0015):
    """强势行业等权表达。"""
    df = df.sort_values("trade_date")
    dates = sorted(df["trade_date"].unique())
    nav = 1.0
    mkt_nav = 1.0
    pr, pm, regimes, nhold = [], [], [], []
    hhi_list = []
    for rd in dates[::hold]:
        day = df[df["trade_date"] == rd]
        if day.empty or day["fwd5"].isna().all():
            continue
        # 行业动量排名（行业内等权 sector_ret_20d）
        sec_mom = day.groupby("sector_id")["sector_ret_20d"].mean().sort_values(ascending=False)
        top_sec = sec_mom.head(top_k_sectors).index.tolist()
        picks = day[day["sector_id"].isin(top_sec)].sort_values(
            ["sector_id", "sector_ret_20d"], ascending=[True, False]
        ).groupby("sector_id").head(per_sector)
        if picks.empty:
            continue
        ex = picks["fwd5"].mean()
        mk = day["mkt_fwd5"].iloc[0]
        rg = day["regime"].iloc[0]
        w = picks["sector_id"].value_counts(normalize=True)
        hhi = float((w ** 2).sum())
        if pd.notna(ex) and pd.notna(mk):
            nav *= (1 + ex - cost)
            mkt_nav *= (1 + mk)
            pr.append(float(ex) - cost)
            pm.append(float(mk))
            regimes.append(rg)
            nhold.append(int(len(picks)))
            hhi_list.append(hhi)
    return nav, mkt_nav, np.asarray(pr), np.asarray(pm), regimes, nhold, hhi_list


def original_portfolio(df, top_n=10, hold=5, cost=0.0015):
    df = df.sort_values("trade_date")
    dates = sorted(df["trade_date"].unique())
    nav = 1.0
    mkt_nav = 1.0
    pr, pm, hhi_list, nhold = [], [], [], []
    for rd in dates[::hold]:
        day = df[df["trade_date"] == rd]
        if day.empty or day["fwd5"].isna().all():
            continue
        picks = day.sort_values("sector_ret_20d", ascending=False).head(top_n)
        ex = picks["fwd5"].mean()
        mk = day["mkt_fwd5"].iloc[0]
        w = picks["sector_id"].value_counts(normalize=True)
        if pd.notna(ex) and pd.notna(mk):
            nav *= (1 + ex - cost)
            mkt_nav *= (1 + mk)
            pr.append(float(ex) - cost)
            pm.append(float(mk))
            hhi_list.append(float((w ** 2).sum()))
            nhold.append(int(len(picks)))
    return nav, mkt_nav, np.asarray(pr), np.asarray(pm), hhi_list, nhold


def max_drawdown(nav_curve):
    peak = np.maximum.accumulate(nav_curve)
    return float(((nav_curve / peak - 1).min()) * 100)


def main():
    df, _ = uam.load_panel()
    code2sec = recover_sectors(df)
    df = df.copy()
    df["sector_id"] = df["ts_code"].map(code2sec)
    df = df.dropna(subset=["fwd5", "mkt_fwd5", "regime"])

    # 原始
    on, om, opr, opm, ohhi, onh = original_portfolio(df)
    onav = np.cumprod(1 + np.r_[opr])
    # 轮动
    rn, rm, rpr, rpm, rreg, rnh, rhhi = build_portfolio(df)
    rnav = np.cumprod(1 + np.r_[rpr])

    def block(name, nav, mkt_nav, pr, pm, hhi, nh):
        n = pr.size
        ann = (nav ** (252 / (n * 5)) - 1) if n else 0
        mann = (mkt_nav ** (252 / (n * 5)) - 1) if n else 0
        return {
            "name": name, "n_periods": int(n),
            "final_nav": round(float(nav), 4), "final_mkt_nav": round(float(mkt_nav), 4),
            "ann_return_pct": round(ann * 100, 2), "ann_mkt_pct": round(mann * 100, 2),
            "mean_excess_pp": round(float((pr - pm).mean()) * 100, 3),
            "hit_vs_mkt": round(float((pr > pm).mean()), 3),
            "max_drawdown_pct": round(max_drawdown(np.cumprod(1 + np.r_[pr])), 2),
            "avg_HHI": round(float(np.mean(hhi)), 3),
            "avg_n_holdings": round(float(np.mean(nh)), 1),
        }

    res = {
        "original_top10": block("原始 Top10 个股集中", on, om, opr, opm, ohhi, onh),
        "sector_rotation": block("强势行业等权轮动", rn, rm, rpr, rpm, rhhi, rnh),
    }
    OUT_JSON.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    print("===== mainline 表达改写对比 =====")
    for k, b in res.items():
        print(f"\n[{b['name']}]")
        print(f"  终值={b['final_nav']} vs 沪深300={b['final_mkt_nav']}  年化={b['ann_return_pct']}% vs {b['ann_mkt_pct']}%")
        print(f"  均超额={b['mean_excess_pp']}pp  胜率={b['hit_vs_mkt']}  "
              f"最大回撤={b['max_drawdown_pct']}%  HHI={b['avg_HHI']}  持股数={b['avg_n_holdings']}")
    o, r = res["original_top10"], res["sector_rotation"]
    print("\n===== 结论 =====")
    print(f"1) edge 保留：轮动均超额 {r['mean_excess_pp']}pp vs 原始 {o['mean_excess_pp']}pp "
          f"→ {'保留' if r['mean_excess_pp'] > 0.7*o['mean_excess_pp'] else '缩水'}")
    print(f"2) 个股特质风险：轮动 HHI={r['avg_HHI']}（原始 {o['avg_HHI']}）、持股 {r['avg_n_holdings']}只（原始 {o['avg_n_holdings']}）"
          f"→ 更分散、无单一龙头押注")
    print(f"3) 回撤：轮动最大回撤 {r['max_drawdown_pct']}% vs 原始 {o['max_drawdown_pct']}%")
    print(f"[落盘] {OUT_JSON}")


if __name__ == "__main__":
    main()
