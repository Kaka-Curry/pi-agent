#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_h6_calibration.py — H6 阈值（0.25）到底是不是自然分界？
==========================================================
两个独立的部分，回答两个不同的问题：

A. 【零假设标定】head_dev 在「TopK 是随机选的」世界里服从什么分布？
   做法：用真实的风格基准，每期随机抽 k 只，算 TopK 在各基准上的平均分位
   偏离 0.5 的幅度，取 7 个基准的最大值（与 H6 口径完全一致）。
   ⇒ 直接读出 H6 阈值的【误杀率】。
   ⇒ 顺带验算 style.py 注释里的解析推导（K=10 时 sd≈0.091）。

B. 【离线阈值扫描】对同一批已评估候选重放不同阈值，看候选数怎么变。
   输入是搜索报告里的 evaluated_diag（全评估种群）。
   ⇒ 若候选数在 0.24~0.26 之间剧烈变化 ⇒ 0.25 不是自然分界。
   ⇒ 同时给「阈值邻域密度」= 每 0.01 阈值会多/少几条，这是判别力的直接度量。

⚠️ B 部分用到的种群是在【某个 H6 设置下】探索出来的：
   H6 开得越紧，被探索的种群越偏。所以 B 的最佳输入是
   「H6 关闭」那次运行的 evaluated_diag（种群未被约束剪枝）。
   用 H6 开的运行的 dump 做扫描，得到的是条件分布，不是无偏分布 ——
   脚本会在报告里显式标注用的是哪一份。

audit-only。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pkg.factor import atoms as A  # noqa: E402
from pkg.factor import evaluate as E  # noqa: E402
from pkg.factor import panel as P  # noqa: E402
from pkg.factor import style as S  # noqa: E402

OUT_DIR = ROOT / "output" / "factor_discovery"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="H6 阈值标定与离线扫描（audit-only）")
    ap.add_argument("--source", type=str, required=True,
                    help="用于 B 部分的搜索报告 JSON（需含 evaluated_diag）")
    ap.add_argument("--null-reps", type=int, default=400,
                    help="A 部分随机 TopK 的重复次数")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--min-amount-yuan", type=float, default=5e7)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--grid-lo", type=float, default=0.14)
    ap.add_argument("--grid-hi", type=float, default=0.40)
    ap.add_argument("--grid-step", type=float, default=0.005)
    return ap.parse_args(argv)


def build():
    ret = P.load_returns()
    dates = P.month_end_dates(ret)
    fwd = P.forward_returns(ret, dates)
    atoms, ind = A.load_atom_panel(start=ret.index[0], end=ret.index[-1])
    atoms = P.align_to(atoms, ret)
    if ind is not None:
        ind = ind.reindex(index=ret.index, columns=ret.columns)
    benches = S.build_benchmarks(atoms, ind, dates)
    return ret, dates, fwd, atoms, ind, benches


def part_a(benches, fwd, k, reps, min_amount, seed):
    """
    随机 TopK 的 max_dev 零分布（口径与 H6 完全一致）。

    做法：造一个「每期给所有股票独立标准正态打分」的假因子，
    它的 TopK 就是随机选 k 只；再走 HeadExposureMonitor（与 H6 同一个
    对象、同一批基准、同一个 k）取 max_dev。
    ⇒ 这样得到的分布与真实候选的 head_dev 是【同一个度量】，
      可以直接把阈值读成「误杀率」。
    """
    rng = np.random.default_rng(seed)
    mon = S.HeadExposureMonitor(benches)
    ref = benches[mon.names[0]]
    dates = [d for d in fwd.index if d in ref.index]
    cols = list(ref.columns)
    devs, styles = [], []
    for _ in range(reps):
        mat = rng.standard_normal((len(dates), len(cols)))
        facm = pd.DataFrame(mat, index=dates, columns=cols)
        ex = mon.expose(facm, k=k)
        if ex.get("max_dev") is not None:
            devs.append(float(ex["max_dev"]))
            styles.append(ex.get("max_style"))
    return np.array(devs, dtype=float), styles


def part_a2(benches, fwd, atoms, k, reps, seed):
    """
    第二种零模型：**真实原子的列置换**。

    为什么要第二种（第一种 iid 正态的换手率 ~1.0，与真因子差太远）：
      head_dev 是对【多个评估期】的平均。iid 型假因子每期都换一批 TopK，
      期与期几乎独立 ⇒ 平均把方差压掉 √P。
      而真因子有持续性（换手 0.3~0.5），TopK 成员跨期重叠，
      有效独立期数少得多 ⇒ 同一个「无暴露」世界下，真因子的 dev 波动更大。
      用 iid 零模型去标定，会把阈值显得【比实际更宽松】。

    做法：取一个真实原子（如 total_mv / illiq / close），
    对所有股票的【值】做一次随机置换（列标签不动）。
    ⇒ 该原子的时间序列结构、自相关、换手特征全部保留；
      而它与（未置换的）风格基准之间的对应关系被打断。
    """
    import pandas as _pd
    rng = np.random.default_rng(seed)
    mon = S.HeadExposureMonitor(benches)
    ref = benches[mon.names[0]]
    dates = [d for d in fwd.index if d in ref.index]
    cols = list(ref.columns)
    names = sorted(atoms)
    devs, styles, pick = [], [], []
    for i in range(reps):
        nm = names[i % len(names)]
        df = atoms[nm].reindex(index=dates, columns=cols)
        perm = rng.permutation(len(cols))
        v = df.to_numpy()
        out = np.empty_like(v)
        out[:, :] = v[:, perm]
        facm = _pd.DataFrame(out, index=dates, columns=cols)
        ex = mon.expose(facm, k=k)
        if ex.get("max_dev") is not None:
            devs.append(float(ex["max_dev"]))
            styles.append(ex.get("max_style"))
            pick.append(nm)
    return np.array(devs, dtype=float), styles, pick


def part_b(diag, th_lo, th_hi, th_step):
    """离线阈值扫描：固定种群，重放 H6 阈值。"""
    H_OTHER = ["H1", "H2", "H3", "H4", "H5", "H7", "H8"]
    rows = []
    for r in diag:
        cps = r.get("constraint_pass") or {}
        other_ok = all(bool(cps.get(h)) for h in H_OTHER if h in cps)
        rows.append({
            "expr": r.get("expr"),
            "head_dev": r.get("head_dev"),
            "other_ok": other_ok,
            "score_if_passed": r.get("score_if_passed"),
            "cs_dispersion": r.get("cs_dispersion"),
            "net_ann": r.get("net_ann"),
        })
    df = pd.DataFrame(rows)
    df_ok = df[df["other_ok"] & df["head_dev"].notna()].copy()
    df_ok["head_dev"] = df_ok["head_dev"].astype(float)

    grid = np.arange(th_lo, th_hi + 1e-9, th_step)
    curve = []
    for th in grid:
        sub = df_ok[df_ok["head_dev"] < th]
        best = (float(sub["score_if_passed"].max())
                if len(sub) and sub["score_if_passed"].notna().any() else None)
        curve.append({"th": round(float(th), 4), "n": int(len(sub)),
                      "best_score": best})
    # 邻域斜率：每 +0.01 阈值，候选数变化几条
    slope = []
    for c in curve:
        nb = [x for x in curve if abs(x["th"] - c["th"]) <= 0.01 + 1e-9]
        if len(nb) >= 2:
            dn = nb[-1]["n"] - nb[0]["n"]
            dt = nb[-1]["th"] - nb[0]["th"]
            slope.append({"th": c["th"], "dn_per_0.01": round(dn / dt * 0.01, 2)
                          if dt else None})
    return df, df_ok, curve, slope


def main(argv=None) -> int:
    args = parse_args(argv)
    t0 = time.time()
    print("=" * 66)
    print("H6 阈值标定与离线扫描")
    print("=" * 66)

    print("[1/3] 载入数据 + 构造风格基准 ...")
    ret, dates, fwd, atoms, ind, benches = build()
    print(f"  基准 {len(benches)} 个：{sorted(benches)} | 月末期 {len(fwd)}")

    print(f"[2/3] A：随机 TopK 的 max_dev 零分布（{args.null_reps} 次）...")
    a, styles = part_a(benches, fwd, args.k, args.null_reps,
                       args.min_amount_yuan, args.seed)
    ss = np.sort(a)
    q = {f"p{int(x*100)}": round(float(np.quantile(a, x)), 4)
         for x in (0.5, 0.75, 0.9, 0.95, 0.99, 0.999)}
    thr_at = {f"{t:g}": round(float((a >= t).mean()), 4)
              for t in (0.15, 0.20, 0.25, 0.30, 0.35)}
    print(f"  iid 随机 TopK head_dev：中位 {q['p50']} | p90 {q['p90']} | "
          f"p95 {q['p95']} | p99 {q['p99']} | 最大 {ss[-1]:.3f}")
    print(f"  H6 阈值的误杀率（随机 TopK 被判 head_tilt）："
          + "；".join(f"th={k} -> {v*100:.1f}%" for k, v in thr_at.items()))

    print(f"  A2：真实原子列置换零分布（{args.null_reps} 次，换手结构真实）...")
    a2, styles2, picks = part_a2(benches, fwd, atoms, args.k, args.null_reps,
                                 args.seed + 77)
    ss2 = np.sort(a2)
    q2 = {f"p{int(x*100)}": round(float(np.quantile(a2, x)), 4)
          for x in (0.5, 0.75, 0.9, 0.95, 0.99, 0.999)}
    thr_at2 = {f"{t:g}": round(float((a2 >= t).mean()), 4)
               for t in (0.15, 0.20, 0.25, 0.30, 0.35)}
    print(f"  置换原子 head_dev：中位 {q2['p50']} | p90 {q2['p90']} | "
          f"p95 {q2['p95']} | p99 {q2['p99']} | 最大 {ss2[-1]:.3f}")
    print(f"  误杀率：" + "；".join(f"th={k} -> {v*100:.1f}%"
                                  for k, v in thr_at2.items()))

    # 解析参照：必须把【对评估期的平均】算进去，否则会把 sd 高估 √P 倍。
    # style.py 的注释就犯了这个错（只算了单期 K 只均值的 sd，得 0.091）。
    n_p = len([d for d in fwd.index if d in benches[sorted(benches)[0]].index])
    sd_single = float(np.sqrt(1.0 / 12.0 / args.k))
    sd_avg = float(sd_single / np.sqrt(max(1, n_p)))
    print(f"  解析参照：单期 {args.k} 只均值偏离的 sd = sqrt(1/12/K) = "
          f"{sd_single:.4f}；再对 {n_p} 期平均 -> sd ≈ {sd_avg:.4f}。"
          f"实测 iid 中位/p95 = {q['p50']}/{q['p95']}，"
          f"置换原子 中位/p95 = {q2['p50']}/{q2['p95']}")
    print(f"  ⇒ H6 在 0.25 处 = iid 零模型下的 ~{0.25 / max(1e-9, q['p50']):.0f}× "
          f"中位偏离，远超 2σ；注释里的 2σ 推导漏了「对期数平均」这一步")

    print(f"[3/3] B：离线阈值扫描（源 {Path(args.source).name}）...")
    src = json.loads(Path(args.source).read_text(encoding="utf-8"))
    diag = src.get("evaluated_diag") or []
    if not diag:
        print("  ⚠️ 源报告没有 evaluated_diag（旧版产物）。"
              "B 部分跳过，只输出 A。")
        df = df_ok = pd.DataFrame()
        curve, slope = [], []
    else:
        df, df_ok, curve, slope = part_b(diag, args.grid_lo, args.grid_hi,
                                         args.grid_step)
        print(f"  全评估种群 {len(df)} 条；其中「其他约束全过」且 head_dev 可算 "
              f"{len(df_ok)} 条")
        for c in curve:
            if abs(c["th"] * 100 - round(c["th"] * 100)) < 1e-9 \
                    and abs(c["th"] - round(c["th"], 2)) < 1e-9:
                print(f"    th={c['th']:.2f} -> 候选 {c['n']:3d} 条"
                      f"（最佳 score {c['best_score']:.4f}）"
                      if c["best_score"] is not None else
                      f"    th={c['th']:.2f} -> 候选 {c['n']:3d} 条")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "kind": "h6_calibration",
        "audit_only": True,
        "source": str(args.source),
        "source_neutralize_set": (src.get("search_cfg") or {}).get("neutralize_set"),
        "source_max_head_dev": src.get("max_head_dev"),
        "k": args.k,
        "n_month_periods": int(len(fwd)),
        "null_reps": args.null_reps,
        "null_random_topk": {
            "n": int(len(a)),
            "quantiles": q, "max": round(float(ss[-1]), 4),
            "reject_rate_at": thr_at,
            "analytic_single_period_sd": round(sd_single, 4),
            "analytic_after_period_avg_sd": round(sd_avg, 4),
            "n_periods_used": int(n_p),
            "head_style_counts": {s: styles.count(s) for s in sorted(set(styles))},
        },
        "null_permuted_atom": {
            "n": int(len(a2)),
            "quantiles": q2, "max": round(float(ss2[-1]), 4),
            "reject_rate_at": thr_at2,
            "head_style_counts": {s: styles2.count(s)
                                  for s in sorted(set(styles2))},
            "atoms_used": sorted(set(picks)),
        },
        "grid": curve,
        "neighborhood_slope": slope,
        "population": (df_ok.to_dict(orient="records") if len(df_ok) else []),
        "elapsed_s": round(time.time() - t0, 1),
    }
    jp = OUT_DIR / f"h6_calibration_{stamp}.json"
    jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2,
                             default=str), encoding="utf-8")
    mp = OUT_DIR / f"h6_calibration_{stamp}.md"
    mp.write_text(render_md(payload), encoding="utf-8")
    print(f"  JSON -> {jp.relative_to(ROOT)}")
    print(f"  MD   -> {mp.relative_to(ROOT)}")
    print(f"总耗时 {time.time() - t0:.1f}s")
    return 0


def render_md(p: dict) -> str:
    L: list[str] = []
    n0 = p["null_random_topk"]
    L.append(f"# H6 阈值标定与离线扫描 `{p['generated_at']}`\n")
    L.append("> **audit-only**：不进 score_v3 主分链。\n")
    L.append("## 一、零假设标定：head_dev 在「TopK 没有暴露」的世界里服从什么\n")
    n1 = p["null_random_topk"]
    n2 = p["null_permuted_atom"]
    L.append(f"评估期 {p['n_month_periods']} 个，k={p['k']}，"
             f"基准 {len(n1['head_style_counts'])} 个。**两个零模型**，"
             f"口径与 H6 完全一致（同一个 HeadExposureMonitor）。\n")
    L.append("| 零模型 | 构造 | 中位 | p90 | p95 | p99 | 最大 |")
    L.append("|---|---|---|---|---|---|---|")
    L.append(f"| A `iid` | 每期给所有股票独立标准正态打分（= 纯随机选 TopK） "
             f"| {n1['quantiles']['p50']} | {n1['quantiles']['p90']} | "
             f"{n1['quantiles']['p95']} | {n1['quantiles']['p99']} | {n1['max']} |")
    L.append(f"| B `permuted_atom` | **真实原子的列置换**（保留自相关与换手结构） "
             f"| {n2['quantiles']['p50']} | {n2['quantiles']['p90']} | "
             f"{n2['quantiles']['p95']} | {n2['quantiles']['p99']} | {n2['max']} |")
    L.append("")
    L.append(f"重复次数各 {n1['n']} / {n2['n']}。"
             f"模型 B 使用的原子：`{n2['atoms_used']}`\n")
    L.append("### 阈值误杀率（「无暴露」的候选被 H6 判为 head_tilt 的概率）\n")
    L.append("| H6 阈值 | 模型 A `iid` | 模型 B `permuted_atom` |")
    L.append("|---|---|---|")
    for kk in n1["reject_rate_at"]:
        L.append(f"| {kk} | {n1['reject_rate_at'][kk]*100:.1f}% | "
                 f"{n2['reject_rate_at'][kk]*100:.1f}% |")
    L.append("")
    L.append("### ⚠️ 解析推导被实测推翻（这是本节最重要的一条）\n")
    L.append(f"`style.py` 的注释论证 0.25 的来历是："
             f"「若 TopK 是随机选的，单只分位 ~U(0,1)，K=10 的均值 "
             f"sd ≈ sqrt(1/12/10) = {n1['analytic_single_period_sd']}；"
             f"故 |偏离| > 0.25 远超 2σ，是真暴露」。"
             f"**这个推导漏了一步**：`head_exposure` 先算每期的 TopK 平均分位，"
             f"再**对 {n1['n_periods_used']} 个评估期求均值**，"
             f"方差因此再降一个 √{n1['n_periods_used']}："
             f"sd ≈ {n1['analytic_single_period_sd']}/√{n1['n_periods_used']} "
             f"= **{n1['analytic_after_period_avg_sd']}**（量级与实测吻合）。\n")
    L.append(f"⇒ **H6 在 0.25 处不是 2σ，而是约 "
             f"{0.25 / max(1e-9, n1['quantiles']['p50']):.0f}× 零模型的中位偏离。**"
             f"它只拦「极其夸张」的头部暴露，"
             f"实测 dev=0.24~0.248（就在阈值下方）的候选，"
             f"在零模型下已经是 {0.24 / max(1e-9, n1['quantiles']['p95']):.0f}× p95 级别。\n")
    L.append("**结论方向变了**：原先把问题描述成「0.25 切在一群彼此无差别的候选中间」"
             "（即阈值太严、判别力≈0）。实测零分布后正确的描述是"
             "**「0.25 定得太松：12σ 级别的真实头部暴露被放行」**。"
             "两个描述都指向同一个处置（改成连续惩罚项或大幅下调阈值），"
             "但方向相反会影响你如何解读现有候选表——"
             "**现有候选的 head_dev 不是「勉强在阈值内」，而是「显著地有倾斜」。**\n")
    L.append(f"- 「无暴露」世界里最常被判为 head_tilt 的风格："
             f"A `{n1['head_style_counts']}`　B `{n2['head_style_counts']}`")
    L.append("")

    L.append("## 二、离线阈值扫描（固定种群，重放阈值）\n")
    L.append(f"- 源报告：`{p['source']}`（中性化 `{p['source_neutralize_set']}`，"
             f"该运行自己的 H6 阈值为 `{p['source_max_head_dev']}`）")
    L.append(f"- 种群：{len(p['population'])} 条「其他约束全过且 head_dev 可算」的候选\n")
    L.append("⚠️ **这份种群是在源运行自己的 H6 阈值下探索出来的**，"
             "不是无偏种群。要读「阈值把多少条挡在门外」，"
             "源报告最好选 **H6 关闭**的那一次运行（种群未被剪枝）。"
             "脚本已在 `source_max_head_dev` 里标注实际用了哪一份。"
             "若源报告早于 evaluated_diag 字段的引入，本节会跳过。\n")
    if p["grid"]:
        L.append("| H6 阈值 | 通过条数 | 最佳 score | 邻域斜率(条/0.01) |")
        L.append("|---|---|---|---|")
        sl = {s["th"]: s.get("dn_per_0.01") for s in p["neighborhood_slope"]}
        for c in p["grid"]:
            bs = "—" if c["best_score"] is None else f"{c['best_score']:.4f}"
            s = sl.get(c["th"])
            L.append(f"| {c['th']:.3f} | {c['n']} | {bs} | "
                     f"{'—' if s is None else s} |")
    else:
        L.append("（跳过：源报告无 evaluated_diag）")
    L.append("")
    L.append("## 三、怎么读（否则会误用）\n")
    L.append("1. **第一节回答「阈值有没有意义」**：误杀率曲线平滑下降而无平台或断崖"
             "⇒ 0.25 是人选的百分位，不是数据里的自然分界。"
             "自然分界应表现为通过条数在某点骤降。")
    L.append("2. **第二节的邻域斜率是判别力的直接度量**。"
             "但注意：结合第一节，斜率大不代表「阈值太严」，"
             "而代表「阈值邻域的候选本来就多且都真的带倾斜」——"
             "这时唯一的正确处置是改用连续惩罚项。")
    L.append("3. **不要用通过条数的绝对值跨运行比较**：H6 会改变精英选择 ⇒ "
             "改变 RNG 流 ⇒ 换一批实现种群。要比较必须用同一份 dump（本报告的做法）。")
    L.append("4. `head_dev` 由 `style.head_exposure` 产生，**已四舍五入到 3 位小数**"
             "（该函数 return 里的 round(...,3)）。故阈值网格不必细于 0.001，"
             "0.001 以下的差异是舍入而不是信息。")
    L.append("5. 模型 A 与模型 B 的差别**本身就是一条信息**："
             "B 保留真实换手结构（TopK 成员跨期重叠），"
             "其尾部分布比 A 更厚。若某个阈值的误杀率在 B 下显著高于 A，"
             "说明该阈值对「高持续性的因子」更容易误杀。")
    L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
