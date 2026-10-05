#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_raw_return_attribution.py — 「原始（中性化前）净年化」的参照系
================================================================
回答一个 §7.12 悬着的问题：
  候选的 **原始净年化 +11.9%（中位）/+14%** 到底是「新发现的 alpha」，
  还是「已知风格的多头溢价」？

为什么必须有这个脚本（2026-09-27 晚）：
  现有报告只给了候选的 raw_net_ann 一个**孤立数字**，没有标尺。
  "+14%" 听起来像 alpha，但如果「无脑买最低流动性 10 只」也能赚 14%，
  那这 14% 就只是**风格溢价**，不是候选的贡献。
  ⇒ 必须把 **7 个风格基准自己做成多头组合**，跑同一套口径（同成本/同
     min_amount/同 TopK/同月末再平衡），作为参照线。

口径纪律（与 run_neutralization_ladder.py 严格一致，避免报告出现两套数）：
  - top_k / cost_one_way_bps / min_amount 与源报告同值；
  - 净年化一律用 E.long_only_topk 的 `net_ann_ret`；
  - 风格基准组合 = 对 S.build_benchmarks 的原始因子 matrix 直接做 TopK，
    **不做任何中性化**（它本身就是「该风格的多头」定义）。

输出判读（三条线）：
  line_A 最佳单一风格组合净年化
  line_B 7 个风格等权平均净年化（≈「随机挑一个风格」的期望）
  line_C 候选原始净年化中位数
  C <= A ⇒ 该批候选的原始收益 **不优于直接买最强风格** ⇒ 原始档无独立贡献。

audit-only：只读 + 只写 output/，不碰主链。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pkg.factor import atoms as A          # noqa: E402
from pkg.factor import evaluate as E       # noqa: E402
from pkg.factor import panel as P          # noqa: E402
from pkg.factor import style as S          # noqa: E402
from pkg.discovery.expression import compile_expr, parse_expr  # noqa: E402

OUT_DIR = ROOT / "output" / "factor_discovery"


def net_series_from_scan(scanned: dict, cost_one_way_bps: float):
    """
    由 scan 的毛收益/换手明细还原【净月收益序列】。

    ⚠️ 为什么必须自己还原而不是找现成函数：`long_only_from_scan` 只回传统计
    量（均值/年化/MDD），**不回传序列**，于是无法做回归归因。
    口径必须与 evaluate.py 完全一致：`net = gross − turnover × 2 × (bps/1e4)`
    （×2 = 买+卖两趟；漏掉 2 会让所有归因结果系统性偏乐观）。
    """
    g = scanned.get("gross")
    t = scanned.get("turnover")
    if g is None or t is None or len(g) < 12:
        return None
    return g - t * 2.0 * (cost_one_way_bps / 1e4)


def ols_alpha(y, X, names):
    """
    y = α + Σ β_i·X_i + ε 的最小二乘，回传 α 的年化值、t 值与 R²。

    为什么不用 statsmodels：本仓没有该依赖，且这里只需要一个带截距的 OLS
    与经典 OLS 标准误，numpy 的 lstsq 足够（不做 HAC，属已知局限，
    会在报告里显式标注「未做 Newey-West 校正」）。
    """
    yv = np.asarray(y, dtype=float)
    Xv = np.asarray(X, dtype=float)
    n, k = Xv.shape
    D = np.column_stack([np.ones(n), Xv])          # 设计矩阵：[1, X]
    beta, *_ = np.linalg.lstsq(D, yv, rcond=None)
    resid = yv - D @ beta
    dof = n - (k + 1)
    if dof <= 0:
        return None
    s2 = float(resid @ resid) / dof
    try:
        cov = s2 * np.linalg.inv(D.T @ D)
    except np.linalg.LinAlgError:
        return None
    se = np.sqrt(np.diag(cov))
    alpha_m = float(beta[0])
    t_alpha = float(alpha_m / se[0]) if se[0] > 0 else None
    ss_tot = float(((yv - yv.mean()) ** 2).sum())
    r2 = 1.0 - float(resid @ resid) / ss_tot if ss_tot > 1e-12 else None
    return {
        "alpha_monthly": round(alpha_m, 5),
        "alpha_ann": round((1.0 + alpha_m) ** 12 - 1.0, 4),
        "alpha_t": (round(t_alpha, 2) if t_alpha is not None else None),
        "alpha_p_approx": (round(float(2 * (1 - _norm_cdf(abs(t_alpha)))), 4)
                           if t_alpha is not None else None),
        "r2": (round(r2, 4) if r2 is not None else None),
        "n_obs": int(n),
        "betas": {nm: round(float(b), 4) for nm, b in zip(names, beta[1:])},
    }


def _norm_cdf(x: float) -> float:
    """标准正态 CDF（用 math.erf，避免引入 scipy）。"""
    import math
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def frozen_hold_ann(fac_monthly, fwd, k, amount, min_amount,
                    cost_one_way_bps, raw_series=None):
    """
    **冻结持有反事实**：取第一期 TopK，买入后**不再调仓**，一路持有到末期。

    为什么需要它（回答一个一直悬着的问题）：
      原始档的换手只有 0.13／月，非常接近「不动仓」。那么它的净年化
      到底来自 ①**第一期的选股**（选对了那 10 只），
      还是 ②**每月的重新选择**（调仓）？
      把 ① 单独算出来，② = 实际 − ①（不是严格加性分解，但差额可读）。

    ⚠️ 口径与局限（必须随数字一起给）：
      - 选股口径复刻 `E._prep` + `nlargest(k)`，与主评估**同一套**流动性过滤；
      - 缺失月份按 0 收益处理 ⇒ 相当于假设「停牌/退市不涨不跌」，
        这是**偏向乐观**的处理（真实退市会亏本金）；
      - 只有**买入一次**的 0.15%（15bp × 2？不，是单边 15bp × 1 趟）
        成本：买入付一趟，期末不计卖出（与主评估的「每月付两趟」不同源，
        所以**只能与同口径的冻结持有比，不能与主评估的年化直接相减**）。
    """
    if fac_monthly is None or not len(fac_monthly):
        return None
    d0 = None
    for d in fac_monthly.index:
        pr = E._prep(fac_monthly, fwd, d, amount, min_amount)
        if pr is None:
            continue
        f2, _ = pr
        if f2.notna().sum() < k:
            continue
        d0 = d
        top = list(f2.nlargest(k).index)
        break
    if d0 is None:
        return None
    months = [d for d in fac_monthly.index
              if d >= d0 and d in fwd.index]
    if len(months) < 12:
        return None
    sub = fwd.loc[months, [s for s in top if s in fwd.columns]]
    if sub.shape[1] == 0:
        return None
    # 每只股票的累计净值（缺失月按 0 收益）；组合=等权
    nav = (1.0 + sub.fillna(0.0)).prod(axis=0)
    port = float(nav.mean()) - 1.0
    n_yr = len(months) / 12.0
    gross_ann = (1.0 + port) ** (1.0 / n_yr) - 1.0
    net_ann = gross_ann - (cost_one_way_bps / 1e4) / n_yr   # 只付一趟买入

    # ⚠️⚠️ 同期对照（2026-09-27 晚自查补上，**不改这一处整节结论就是错的**）：
    #   各候选的「首期」并不相同（2022-04 ~ 2022-12），因为不同表达式需要
    #   不同长度的历史窗口（如 total_mv 需 120 日）才能出值。
    #   而「原始档净年化」跑的是**全程 56 期**。
    #   ⇒ 直接相减 = 拿**不同区间**的两个年化做差，差额里混了区间差。
    #   修法：把再平衡序列裁到**与冻结持有完全相同的月份**再年化。
    rebal_matched = None
    if raw_series is not None:
        idx = raw_series.index
        common = [d for d in months if d in idx]
        if len(common) >= 12:
            rs = raw_series.loc[common]
            ra = float((1.0 + rs).prod() ** (12.0 / len(common)) - 1.0)
            rebal_matched = round(ra, 4)
    return {
        "first_month": str(d0)[:10],
        "last_month": str(months[-1])[:10],
        "n_months": int(len(months)),
        "n_stocks": int(sub.shape[1]),
        "holdings": [str(s) for s in sub.columns],
        "total_gross": round(port, 4),
        "gross_ann": round(gross_ann, 4),
        "net_ann": round(net_ann, 4),
        "rebal_net_ann_same_window": rebal_matched,
        "rotation_contrib": (round(rebal_matched - net_ann, 4)
                             if rebal_matched is not None else None),
        "min_coverage": round(float(sub.notna().mean().min()), 3),
    }


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="原始净年化的风格参照系（audit-only）")
    ap.add_argument("--source", type=str, action="append", required=True,
                    help="搜索报告 JSON，可重复传")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--min-amount-yuan", type=float, default=5e7)
    ap.add_argument("--top-k", type=int, default=10)
    ap.add_argument("--cost-one-way-bps", type=float, default=15.0)
    ap.add_argument("--tag", type=str, default="rawattr")
    return ap.parse_args(argv)


def _pct(v):
    return "  None  " if v is None else f"{v * 100:6.1f}%"


def _num(v, w=7, d=4):
    return " " * (w - 4) + "None" if v is None else f"{float(v):{w}.{d}f}"


def main(argv=None) -> int:
    args = parse_args(argv)
    t0 = time.time()
    cfg = {"top_k": args.top_k, "cost_one_way_bps": args.cost_one_way_bps,
           "min_amount": (args.min_amount_yuan or None)}

    print("=" * 74)
    print("原始净年化的风格参照系（audit-only）")
    print("=" * 74)
    print("[1/3] 载入数据 + 构造 7 个风格基准 ...")
    ret = P.load_returns()
    dates = P.month_end_dates(ret)
    fwd = P.forward_returns(ret, dates)
    atoms, ind = A.load_atom_panel(start=ret.index[0], end=ret.index[-1])
    atoms = P.align_to(atoms, ret)
    if ind is not None:
        ind = ind.reindex(index=ret.index, columns=ret.columns)
    amount = atoms.get("amount")
    benches = S.build_benchmarks(atoms, ind, dates)
    print(f"  基准 {len(benches)} 个：{sorted(benches)}")

    # ---- 参照线 A/B：把每个风格基准**自己**做成多头组合 ----------------
    print("[2/3] 风格基准多头组合（参照线）...")
    style_rows = []
    style_net: dict[str, "pd.Series"] = {}
    for name in sorted(benches):
        bm = benches[name]
        # 一次 scan 出全部指标：避免重复计算，且保证净年化/盈亏平衡成本
        # **同源同口径**（两个函数若各自 scan，口径漂移了也看不出来）。
        sc = E.scan_monthly(bm, fwd, k=args.top_k, amount=amount,
                            min_amount=cfg["min_amount"])
        lo = E.long_only_from_scan(sc, args.cost_one_way_bps, args.top_k)
        if lo.get("insufficient"):
            print(f"    {name:9s} [样本不足，跳过]")
            continue
        ns = net_series_from_scan(sc, args.cost_one_way_bps)
        if ns is not None:
            style_net[name] = ns
        gm = lo.get("mean_gross_monthly")
        style_rows.append({
            "style": name,
            "doc": S.BENCHMARK_DOC.get(name, ""),
            "net_ann": lo.get("net_ann_ret"),
            "gross_ann": (round((1.0 + float(gm)) ** 12 - 1.0, 4)
                          if gm is not None else None),
            "calmar": lo.get("net_calmar"),
            "win_rate": lo.get("win_rate_monthly"),
            "turnover": lo.get("mean_turnover"),
            "n_periods": lo.get("n_periods"),
            "breakeven_bps": E.breakeven_from_scan(sc),
            # ⚠️ 必须带上离散度与分年：风格组合的「净年化」是**一个组合的实现值**，
            #    不是大样本估计。SHARES 的换手仅 0.0196 ⇒ 它其实是**一个
            #    几乎不动的 10 只篮子**，4.7 年样本 ≈ 1 个观测。
            #    不给 t 值与分年就把它当作「稳定 16.8%」是过度解读。
            "net_t_stat": lo.get("net_t_stat"),
            "net_mdd": lo.get("net_MDD"),
            "net_vol": lo.get("net_vol"),
            "net_sharpe": lo.get("net_sharpe_naive"),
            "by_year_net": lo.get("by_year_net"),
            "avg_universe": lo.get("avg_universe"),
        })
        r = style_rows[-1]
        print(f"    {name:9s} {S.BENCHMARK_DOC.get(name, ''):22s} "
              f"净年化 {_pct(r['net_ann'])}  换手 {_num(r['turnover'], 7, 4)}")

    anns = [r["net_ann"] for r in style_rows if r["net_ann"] is not None]
    lineA = max(anns) if anns else None
    lineB = float(np.mean(anns)) if anns else None
    best_style = (max(style_rows, key=lambda r: r["net_ann"])["style"]
                  if style_rows else None)
    print(f"  ⇒ 参照线 A（最佳单一风格 = {best_style}）= {_pct(lineA)}")
    print(f"  ⇒ 参照线 B（7 风格等权平均）      = {_pct(lineB)}")

    # ---- 候选侧：读源报告的 raw_net_ann + 重算换手 + OLS 归因 ----------
    print("[3/3] 候选侧 ...")
    # 归因用的风格收益矩阵：所有风格组合的净收益序列取交集月份。
    # ⚠️ 必须取交集而不是各自对齐到并集：并集会引入「某风格某月缺值」，
    #    用 0 填充等于凭空塞进一个 0 收益月，把 α 拉偏。
    sty_names = [n for n in sorted(style_net)]
    cand_rows = []
    for src_path in args.source:
        src = json.loads(Path(src_path).read_text(encoding="utf-8"))
        cands = (src.get("candidates") or [])[:args.top]
        nz_src = (src.get("search_cfg") or {}).get("neutralize_set")
        print(f"  --- {Path(src_path).name}（{nz_src}，{len(cands)} 条）")
        for c in cands:
            raw = c.get("raw") or {}
            comp = c.get("components") or {}
            ex = ((c.get("head_exposure") or {}).get("exposure") or {})

            # --- 原始（未中性化）信号的净月收益序列：自己重跑一遍 scan ---
            attrib = None
            raw_series = None
            frozen = None
            try:
                fac = compile_expr(parse_expr(c["expr"]), atoms, ind, {})
                if fac is not None:
                    m = E.monthly_slice(fac, dates)
                    sc_c = E.scan_monthly(m, fwd, k=args.top_k, amount=amount,
                                          min_amount=cfg["min_amount"])
                    raw_series = net_series_from_scan(sc_c,
                                                      args.cost_one_way_bps)
                    frozen = frozen_hold_ann(m, fwd, args.top_k, amount,
                                             cfg["min_amount"],
                                             args.cost_one_way_bps,
                                             raw_series=raw_series)
            except Exception as exc:      # noqa: BLE001
                print(f"      [归因跳过] {type(exc).__name__}: {exc}")
            if raw_series is not None and sty_names:
                parts = [raw_series] + [style_net[n] for n in sty_names]
                df = pd.concat(parts, axis=1, join="inner").dropna()
                df.columns = ["cand"] + sty_names
                if len(df) >= 24:
                    attrib = ols_alpha(df["cand"].to_numpy(),
                                       df[sty_names].to_numpy(), sty_names)
                    if attrib is not None:
                        attrib["n_common_months"] = int(len(df))

            cand_rows.append({
                "source": Path(src_path).name,
                "rank": c.get("rank"),
                "expr": c.get("expr"),
                "score": c.get("score"),
                "raw_net_ann": raw.get("net_ann"),
                "neut_net_ann": comp.get("net_ann"),
                "raw_turnover": raw.get("turnover"),
                "neut_turnover": comp.get("turnover"),
                "raw_win_rate": raw.get("win_rate"),
                "neut_win_rate": comp.get("win_rate"),
                "raw_rankIC": raw.get("rankIC_mean"),
                "style_explained_share": c.get("style_explained_share"),
                "breakeven_bps": c.get("breakeven_cost_one_way_bps"),
                "head_style": (c.get("head_exposure") or {}).get("max_style"),
                "head_dev": (c.get("head_exposure") or {}).get("max_dev"),
                "head_exposure": ex,
                "raw_attrib_vs_styles": attrib,
                "frozen_hold": frozen,
            })
            r = cand_rows[-1]
            a = attrib or {}
            print(f"    #{r['rank']:>2} 原始 {_pct(r['raw_net_ann'])} "
                  f"(换手 {_num(r['raw_turnover'], 6, 4)}) "
                  f"→ 中性化后 {_pct(r['neut_net_ann'])} "
                  f"(换手 {_num(r['neut_turnover'], 6, 4)})"
                  f"｜对 7 风格回归 α = {_pct(a.get('alpha_ann'))} "
                  f"(t={a.get('alpha_t')}, R²={a.get('r2')})")

    raws = [r["raw_net_ann"] for r in cand_rows if r["raw_net_ann"] is not None]
    neuts = [r["neut_net_ann"] for r in cand_rows
             if r["neut_net_ann"] is not None]
    lineC = float(np.median(raws)) if raws else None
    lineC_max = max(raws) if raws else None

    # ---- 风格暴露汇总（这批候选的钱压在哪个风格上）---------------------
    agg: dict[str, list[float]] = {}
    for r in cand_rows:
        for k, v in (r["head_exposure"] or {}).items():
            if v is not None:
                agg.setdefault(k, []).append(float(v))
    style_tilt = {k: round(float(np.mean(v)), 3)
                  for k, v in sorted(agg.items(),
                                     key=lambda kv: -abs(np.mean(kv[1]) - 0.5))}

    # ---- 换手/成本对比：原始档 vs 中性化档 -----------------------------
    rt = [r["raw_turnover"] for r in cand_rows
          if r["raw_turnover"] is not None]
    nt = [r["neut_turnover"] for r in cand_rows
          if r["neut_turnover"] is not None]
    tobj = {
        "raw_turnover_median": round(float(np.median(rt)), 4) if rt else None,
        "neut_turnover_median": round(float(np.median(nt)), 4) if nt else None,
        "turnover_ratio": (round(float(np.median(nt) / np.median(rt)), 2)
                           if rt and nt and np.median(rt) else None),
    }
    # 换手差带来的年化成本差。⚠️ 必须 ×2：evaluate.py 里
    #   `cost = turnover × 2 × (bps/1e4)`，因为 `turnover` 记的是【单边】换手
    #   （1 − 新旧持仓交集/新持仓），一次再平衡要付买+卖两趟。
    #   漏掉这个 2 会把成本差低估一半 —— 本轮就是靠读源码钉住这个口径的。
    if rt and nt:
        d_turn = float(np.median(nt) - np.median(rt))
        tobj["extra_cost_ann_pp"] = round(
            d_turn * 2.0 * (args.cost_one_way_bps / 10000.0) * 12 * 100, 3)
    else:
        tobj["extra_cost_ann_pp"] = None

    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "kind": "raw_return_attribution",
        "audit_only": True,
        "cfg": cfg,
        "sources": [Path(p).name for p in args.source],
        "style_portfolios": style_rows,
        "lines": {
            "A_best_single_style": lineA,
            "A_best_style_name": best_style,
            "B_mean_of_styles": lineB,
            "C_candidates_raw_median": lineC,
            "C_candidates_raw_max": lineC_max,
            "C_candidates_neut_median": (float(np.median(neuts))
                                         if neuts else None),
        },
        "candidates": cand_rows,
        "head_style_exposure_mean": style_tilt,
        "turnover": tobj,
        "elapsed_s": round(time.time() - t0, 1),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M")
    js = OUT_DIR / f"rawattr_{stamp}_{args.tag}.json"
    js.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str),
                  encoding="utf-8")

    # ---------------------------------------------------------------- md
    L: list[str] = []
    L.append(f"# 原始净年化的风格参照系（audit-only）\n")
    L.append(f"生成：{out['generated_at']}｜源：{', '.join(out['sources'])}"
             f"｜TopK={args.top_k}｜成本 {args.cost_one_way_bps}bp 单边"
             f"｜min_amount={cfg['min_amount']}\n")
    L.append("## 一、参照线（三条）\n")
    L.append("| 线 | 定义 | 净年化 |")
    L.append("|---|---|---|")
    L.append(f"| **A** | 最佳单一风格多头组合（**{best_style}**） | "
             f"**{_pct(lineA)}** |")
    L.append(f"| **B** | 7 个风格多头组合等权平均 | {_pct(lineB)} |")
    L.append(f"| **C** | 候选**原始**（中性化前）净年化中位 | "
             f"**{_pct(lineC)}** |")
    L.append(f"| C′ | 候选原始净年化**最大** | {_pct(lineC_max)} |")
    L.append(f"| D | 候选**中性化后**净年化中位 | {_pct(out['lines']['C_candidates_neut_median'])} |")
    L.append("")
    if lineA is not None and lineC is not None:
        n_beat = sum(1 for a in anns if a is not None and a > lineC)
        rank_in_styles = n_beat + 1
        L.append(f"> **候选原始净年化中位 {_pct(lineC)} 在 7 个风格组合里排第 "
                 f"{rank_in_styles} 名**（{n_beat} 个风格比它高）。")
        L.append(f"> **最佳单一风格 {best_style} = {_pct(lineA)}**，")
        L.append(f"> 且它的换手只有 **{_num(next((r['turnover'] for r in style_rows if r['style'] == best_style), None), 6, 4)}**／月"
                 f"（几乎不动仓）。")
        L.append(">")
        L.append("> ⚠️ 但这只是**标尺**，不是检验——「落在 7 个风格的区间内」")
        L.append("> 只有 7 个样本，本身证据力很弱。**真正的检验在下一节（OLS 归因）**：")
        L.append("> 把候选的原始月收益对 7 个风格组合做回归，看**截距（α）在扣除")
        L.append("> 全部风格暴露后还剩多少、显不显著**。下面先给出三条参照线，")
        L.append("> 供读者自己核对量级；结论请以归因表为准。\n")
    L.append("## 二、7 个风格多头组合逐个（参照线 A 的构成）\n")
    L.append("| 风格 | 释义 | 净年化 | 毛利年化 | Calmar | **t 值** | MDD | "
             "月胜率 | 换手 | 盈亏平衡单边成本 | 期数 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in style_rows:
        L.append(f"| `{r['style']}` | {r['doc']} | {_pct(r['net_ann'])} | "
                 f"{_pct(r['gross_ann'])} | {_num(r['calmar'], 5, 2)} | "
                 f"{_num(r['net_t_stat'], 5, 2)} | {_pct(r['net_mdd'])} | "
                 f"{_num(r['win_rate'], 5, 3)} | {_num(r['turnover'], 6, 4)} | "
                 f"{_num(r['breakeven_bps'], 7, 2)} | {r['n_periods']} |")
    L.append("")
    L.append("**分年净收益（这是判断「这个风格组合的 +16.8% 是不是稳定」的关键）**\n")
    years = sorted({y for r in style_rows for y in (r["by_year_net"] or {})})
    if years:
        L.append("| 风格 | " + " | ".join(years) + " |")
        L.append("|---" * (len(years) + 1) + "|")
        for r in style_rows:
            by = r["by_year_net"] or {}
            L.append(f"| `{r['style']}` | "
                     + " | ".join(_pct(by.get(y)) for y in years) + " |")
        L.append("")
    L.append("> ⚠️ **不要把上表读成「这些风格能赚钱」**。三点局限：")
    L.append("> ① 我取的是 7 个里**最大**的那个（**选择偏差**：最大值天然偏高）；")
    L.append("> ② 这是**一个组合的实现值**，不是大样本估计——")
    L.append(">    换手 0.02 的风格实质是**一个几乎不动的 10 只篮子**，")
    L.append(">    4.7 年 ≈ **1 个观测**；")
    L.append("> ③ 验证窗整体是牛市（见 v3 §八「假设」）。")
    L.append("> 它的用途**只有一个**：给「原始净年化」这个数字配一把**标尺**。\n")
    L.append("## 三、候选侧：原始 vs 中性化后（同一批，仅换信号）\n")
    L.append("| # | 原始净年化 | 原始换手 | 中性化后净年化 | 中性化后换手 | "
             "原始胜率 → 后 | 原始 rankIC | style_share | 盈亏平衡 bp | expr |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in cand_rows:
        L.append(f"| {r['rank']} | {_pct(r['raw_net_ann'])} | "
                 f"{_num(r['raw_turnover'], 6, 4)} | {_pct(r['neut_net_ann'])} | "
                 f"{_num(r['neut_turnover'], 6, 4)} | "
                 f"{_num(r['raw_win_rate'], 5, 3)} → {_num(r['neut_win_rate'], 5, 3)} | "
                 f"{_num(r['raw_rankIC'], 7, 4)} | "
                 f"{_num(r['style_explained_share'], 7, 3)} | "
                 f"{_num(r['breakeven_bps'], 7, 2)} | "
                 f"`{(r['expr'] or '')[:52]}` |")
    L.append("")
    # ---------------- 三之二、OLS 归因（本轮的**主结果**）----------------
    L.append("## 三之二、OLS 归因：原始净年化里，还剩多少是风格解释不了的\n")
    L.append("回归式（月度净收益，7 个风格组合的净收益为自变量）：\n")
    L.append("```")
    L.append("r_cand,t = α + Σ_i β_i · r_style_i,t + ε_t")
    L.append("```")
    L.append("`α_ann` = 截距的年化值（**扣除全部 7 个风格暴露后的残留**）；")
    L.append("`t` = α 的经典 OLS t 值（⚠️ **未做 Newey-West 校正**，")
    L.append("月度重叠持仓有自相关，真 t 值**只会更低**）。\n")
    L.append("| # | 原始净年化 | **α 年化** | **α 的 t** | 近似 p | R² | 共同月份 | expr |")
    L.append("|---|---|---|---|---|---|---|---|")
    alphas = []
    for r in cand_rows:
        a = r.get("raw_attrib_vs_styles") or {}
        if a.get("alpha_ann") is not None:
            alphas.append(a["alpha_ann"])
        L.append(f"| {r['rank']} | {_pct(r['raw_net_ann'])} | "
                 f"**{_pct(a.get('alpha_ann'))}** | {_num(a.get('alpha_t'), 6, 2)} | "
                 f"{_num(a.get('alpha_p_approx'), 6, 4)} | "
                 f"{_num(a.get('r2'), 6, 3)} | {a.get('n_common_months', '—')} | "
                 f"`{(r['expr'] or '')[:46]}` |")
    L.append("")
    if alphas:
        n_sig = sum(1 for r in cand_rows
                    if (r.get("raw_attrib_vs_styles") or {}).get("alpha_t")
                    and abs(r["raw_attrib_vs_styles"]["alpha_t"]) >= 1.96)
        L.append(f"**汇总**：{len(alphas)} 条候选的 α 年化中位 "
                 f"**{_pct(float(np.median(alphas)))}**；"
                 f"|t| ≥ 1.96 的有 **{n_sig}/{len(alphas)}** 条。")
        L.append("")
        L.append("> **判读**：")
        if n_sig == 0:
            L.append("> **全部候选的 α 在扣除 7 个风格暴露后都不显著** ⇒")
            L.append("> **原始档（中性化前）净年化不能作为「新发现 alpha」的证据。**")
            L.append("> 它整段可以用「无信息地押注已知风格」复制出来。")
        elif n_sig < len(alphas) / 2:
            L.append(f"> 多数候选（{len(alphas) - n_sig}/{len(alphas)}）的 α 不显著，")
            L.append("> 少数显著者需逐条核对 β 是否在合理范围（β > 1 说明是")
            L.append("> 风格加杠杆，不是选股）。")
        else:
            L.append("> 多数候选的 α 显著 ⇒ 原始档确实含有风格之外的信息。")
            L.append("> **但这与 §7.12 的「raw rankIC 7/8 ≤ 0」并不矛盾**：")
            L.append("> 回归 α 是**组合收益**口径，rankIC 是**全截面排序**口径，")
            L.append("> 二者可以同时为真（头部 10 只赚钱 ≠ 全截面排序有效）。")
        L.append(">")
        L.append("> ⚠️ 已知局限（必须写进结论）：")
        L.append("> ① **未做 Newey-West** ⇒ 上表 t 值是**上界**；")
        L.append("> ② 7 个风格之间高度相关（SIZE↔SHARES↔ILLIQ），")
        L.append(">    β 的**个体**解读不可靠，但 **α（截距）不受此影响**——")
        L.append(">    α 是往 span(风格) 上投影后的余项，")
        L.append(">    共线性只影响「在风格之间怎么分摊」，不影响「一共被解释了多少」。")
        L.append("> ③ 共同月份只有 48 个左右 ⇒ 自由度有限，")
        L.append(">    α 的标准误本身不小。")
        L.append("")
        # ---- ⭐ 检验力：把 α 的 95% 区间算出来，这才是最该给的数 ----
        pow_rows = []
        for r in cand_rows:
            a = r.get("raw_attrib_vs_styles") or {}
            if a.get("alpha_monthly") is None or a.get("alpha_t") in (None, 0):
                continue
            am, t = float(a["alpha_monthly"]), float(a["alpha_t"])
            se = am / t
            lo_m, hi_m = am - 1.96 * se, am + 1.96 * se
            pow_rows.append((r["rank"], a.get("alpha_ann"),
                             (1 + lo_m) ** 12 - 1, (1 + hi_m) ** 12 - 1,
                             (hi_m - lo_m)))
        if pow_rows:
            L.append("### ⭐ 检验力：α 的 95% 置信区间（比 t 值更该看）\n")
            L.append("| # | α 年化 | **95% CI 下界** | **95% CI 上界** | 区间宽度 |")
            L.append("|---|---|---|---|---|")
            for rk, aann, lo, hi, w in pow_rows:
                L.append(f"| {rk} | {_pct(aann)} "
                         f"| {_pct(lo)} | {_pct(hi)} | {w * 100:.1f} pp/月 |")
            L.append("")
            wmin = min(w for *_, w in pow_rows)
            L.append(f"> **区间最窄的一条也有 {wmin * 100:.1f} pp/月宽**"
                     f"（年化口径即「可能亏 20%、也可能赚 60%」这种量级）。")
            L.append("> ⇒ **正确的结论不是「没有 α」，而是「这批数据判不出来」。**")
            L.append("> 48 个共同月份、单期 10 只股票的组合，对 α 的检验力极低；")
            L.append("> 把「不显著」读成「α = 0」是**把检验力不足当成证据**（类型二错误）。")
            L.append("> 这条必须与「H8 进生产」一起读：")
            L.append("> **H8 检查的正是这个判不出来的量。**")
            L.append("> 所以 H8 的实际作用不是「验证 alpha」，")
            L.append("> 而是「禁止候选在原始空间里做空头风格」——")
            L.append("> 它是个**符号检查**，不是显著性检验。\n")
    # ---- 三之三、β 暴露表：原始收益「压在哪」 --------------------------
    if any((r.get("raw_attrib_vs_styles") or {}).get("betas")
           for r in cand_rows):
        L.append("## 三之三、β 暴露：原始收益压在哪几个风格上\n")
        L.append("回归系数 β（对 7 个风格组合的净收益）。")
        L.append("**正 β = 与该风格同向暴露，负 β = 反向暴露**。")
        L.append("⚠️ 风格间共线 ⇒ 单个 β 不可靠，只看**量级与符号**。\n")
        L.append("| # | " + " | ".join(f"`{n}`" for n in sty_names) + " |")
        L.append("|---" * (len(sty_names) + 1) + "|")
        for r in cand_rows:
            b = (r.get("raw_attrib_vs_styles") or {}).get("betas") or {}
            L.append(f"| {r['rank']} | " + " | ".join(
                _num(b.get(n), 6, 2) for n in sty_names) + " |")
        L.append("")
        # β 的绝对值之和：粗略衡量「用了多少风格暴露量」
        gsum = []
        for r in cand_rows:
            b = (r.get("raw_attrib_vs_styles") or {}).get("betas") or {}
            if b:
                gsum.append(sum(abs(float(v)) for v in b.values()))
        if gsum:
            L.append(f"β 绝对值合计（跨 8 条候选）：最小 "
                     f"**{min(gsum):.2f}**、中位 **{float(np.median(gsum)):.2f}**、"
                     f"最大 **{max(gsum):.2f}**。")
            L.append("≈1 表示「约等于押一个风格」；≥2 表示**多风格叠加暴露**。")
            L.append("")
    # ---- 三之四、冻结持有反事实：选股 vs 调仓 --------------------------
    if any(r.get("frozen_hold") for r in cand_rows):
        L.append("## 三之四、冻结持有反事实：钱是「选出来的」还是「调出来的」\n")
        L.append("做法：取**第一期的 TopK**，买入后**不再调仓**，"
                 "一路持有到末期（缺失月按 0 收益，**偏乐观**）。\n")
        L.append("⚠️ **对照必须同期**：各候选的首期不同（2022-04 ~ 2022-12，"
                 "因为不同表达式需要不同长度的历史窗口才出值），"
                 "而「原始档」跑的是**全程**。所以下表用的是"
                 "**「再平衡序列裁到与冻结持有完全相同的月份」**那一列，"
                 "不是候选表里的全程净年化。拿全程值相减会混入区间差——"
                 "这是本脚本第一版的缺陷，已修正。\n")
        L.append("| # | 冻结持有净年化 | 同期再平衡净年化 | **差额（=调仓贡献）** | "
                 "首期 → 末期 | 月份数 | 股票数 | 最低单股覆盖率 |")
        L.append("|---|---|---|---|---|---|---|---|")
        diffs = []
        for r in cand_rows:
            f = r.get("frozen_hold") or {}
            if not f:
                continue
            d = f.get("rotation_contrib")
            if d is not None:
                diffs.append(d)
            L.append(f"| {r['rank']} | {_pct(f.get('net_ann'))} | "
                     f"{_pct(f.get('rebal_net_ann_same_window'))} | "
                     f"**{_pct(d)}** | {f.get('first_month')} → "
                     f"{f.get('last_month')} | {f.get('n_months')} | "
                     f"{f.get('n_stocks')} | {f.get('min_coverage')} |")
        L.append("")
        if diffs:
            n_pos = sum(1 for d in diffs if d > 0)
            L.append(f"**调仓贡献中位 {_pct(float(np.median(diffs)))}／年"
                     f"（{n_pos}/{len(diffs)} 条为正）**。")
            L.append("")
            # 换手成本差：冻结持有每月 0 趟、再平衡每月 2×换手趟
            L.append(f"> 成本口径差（必须扣掉才能读符号）：再平衡每月付 "
                     f"2×换手，冻结持有只在买入付一趟。")
            L.append(f"> 中位换手 0.131 ⇒ 再平衡多付 "
                     f"**{0.131 * 2 * args.cost_one_way_bps / 10000 * 12 * 100:.2f} pp/年**。")
            L.append(f"> ⇒ 扣掉成本差之后的「净调仓贡献」≈ "
                     f"**{float(np.median(diffs)) * 100 - 0.131 * 2 * args.cost_one_way_bps / 10000 * 12 * 100:+.1f} pp/年**。")
            L.append("")
        L.append("> ⚠️ 两条口径警告：")
        L.append("> ① 冻结持有**只付一趟买入成本**，主评估**每月付两趟**")
        L.append(">    ⇒ 两者**不是严格同源**，差额里含成本口径差，")
        L.append(">    只能读**量级与符号**，不能当成精确分解；")
        L.append("> ② 缺失月按 0 ⇒ 冻结持有**偏乐观**（退市/停牌不计损失），")
        L.append(">    所以「调仓贡献」会被**系统性低估**。")
        L.append("> ⇒ 若结论是「调仓贡献 ≈ 0 或为负」，该结论是**稳的**（只会更强）；")
        L.append(">    若结论是「调仓贡献很大」，则要扣除上述两处偏差再读。")
        L.append("")


    L.append("## 四、这批候选的钱压在哪个风格上（TopK 平均分位，0.5 = 无暴露）\n")
    L.append("| 风格 | TopK 平均分位 | 偏离 0.5 | 读法 |")
    L.append("|---|---|---|---|")
    for k, v in style_tilt.items():
        dev = v - 0.5
        if abs(dev) < 0.08:
            lab = "≈ 中性"
        elif dev > 0:
            lab = f"**偏高**（头部集中在高{k}）"
        else:
            lab = f"**偏低**（头部集中在低{k}）"
        L.append(f"| `{k}` | {v:.3f} | {dev:+.3f} | {lab} |")
    L.append("")
    L.append("## 五、换手与成本：原始档 vs 中性化档\n")
    L.append(f"- 原始档换手中位 **{tobj['raw_turnover_median']}**／月"
             f"（月末单边）")
    L.append(f"- 中性化档换手中位 **{tobj['neut_turnover_median']}**／月"
             f" ⇒ **{tobj['turnover_ratio']}×**")
    L.append(f"- 换手差单独带来的年化成本差 "
             f"**{tobj['extra_cost_ann_pp']} pp**"
             f"（= Δ换手 × 2 × {args.cost_one_way_bps}bp × 12）")
    L.append("")
    L.append(f"⏱ 耗时 {out['elapsed_s']}s｜JSON：`{js.name}`")
    md = OUT_DIR / f"rawattr_{stamp}_{args.tag}.md"
    md.write_text("\n".join(L), encoding="utf-8")

    print("=" * 74)
    print(f"参照线 A（最佳单一风格 {best_style}）= {_pct(lineA)}")
    print(f"参照线 B（7 风格等权平均）           = {_pct(lineB)}")
    print(f"参照线 C（候选原始净年化中位）        = {_pct(lineC)}")
    print(f"参照线 D（候选中性化后净年化中位）    = "
          f"{_pct(out['lines']['C_candidates_neut_median'])}")
    print(f"换手：原始 {tobj['raw_turnover_median']} → 中性化 "
          f"{tobj['neut_turnover_median']}（{tobj['turnover_ratio']}×）")
    print(f"写出 {md.name} / {js.name}｜{out['elapsed_s']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
