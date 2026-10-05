#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_h6_penalty_calibration.py — H6 连续惩罚项系数的【离线标定】工具
====================================================================
把 H6 从「硬约束」改成「连续惩罚项」时，`p_head_dev` 该取多少？
本工具用**已评估种群**（`evaluated_diag`）做离线重排来回答，不重跑搜索。

⚠️ 为什么必须离线：重跑搜索会因 `elite` 选择变化而换一批种群
（惩罚项改变排序 ⇒ 改变下一代 ⇒ 换种群），那就不是"只改形态"的对照了。
离线重排用的是**同一批已评估候选**，是干净对照。
代价：它不含 redundancy 去冗余，也不含 GA 轨迹变化 ⇒ 只能做标定参考，
**最终仍须实跑验证**（见交付物 §7.4）。

用法
----
    ./.venv/bin/python run_h6_penalty_calibration.py
    ./.venv/bin/python run_h6_penalty_calibration.py \
        --source output/factor_discovery/discovery_20260927_2021.json \
        --source output/factor_discovery/discovery_20260927_2025.json

输出：`output/factor_discovery/h6pen_calibration_<时间戳>.json`
（stdout 同时打印可直接粘进报告的 Markdown 表）

三个锚（对应交付物 §7.2 的三条论证）
------------------------------------
  锚① 回归锚：OLS `net_ann ~ head_dev` 的斜率 = "暴露每单位值多少年化"。
        实测**不可用**——两个世界符号相反（−0.052 / +0.227）且 R² 只有
        0.003 / 0.022。原因是种群被截断在全高暴露区（真实 dev p10 = 0.228
        已超零模型 max 0.184），区间内关系不可识别。**但仍打印出来**，
        因为它是一个必须被记录下来的负面结果。
  锚② 量纲锚：惩罚项不得主导排序。主体分项实测 ≈0.6，
        典型 dev ≈0.27~0.31 ⇒ `p <= 0.5*0.6/0.3 ≈ 1.0`。**这是选 1.0 的主依据。**
  锚③ 后果锚：扫 p=0→8，找「dev 中位下降而净年化中位不降」的免费区间。
        `p>=3` 后惩罚项主导排序、收益被牺牲 ⇒ 上界。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pkg.discovery.expression import parse_expr  # noqa: E402

OUT_DIR = "output/factor_discovery"
DEFAULT_SOURCES = ["output/factor_discovery/discovery_20260927_2021.json",
                   "output/factor_discovery/discovery_20260927_2025.json"]
# 市值/流动性族原子（含风格基准定义里用到的那些的近亲）
SIZE_LIQ = {"total_mv", "circ_mv", "amount", "turnover_rate", "illiq",
            "log_amount", "log_turnover", "close", "shares"}
GRID = (0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0)


def atoms_of(expr_str: str) -> set:
    """解析表达式串，取出全部原子名。解析失败返回空集（不抛，便于容错）。"""
    def rec(t):
        if not isinstance(t, tuple):
            return set()
        if t[0] == "atom":
            return {t[1]}
        s = set()
        for x in t[1:]:
            if isinstance(x, tuple):
                s |= rec(x)
        return s
    try:
        return rec(parse_expr(expr_str))
    except Exception:
        return set()


def load_population(fn: str) -> tuple[dict, list]:
    """返回 (完整报告, 通过且字段完整的种群)。"""
    d = json.load(open(fn, encoding="utf-8"))
    pop = [r for r in d["evaluated_diag"]
           if r.get("passed") and r.get("score_if_passed") is not None
           and r.get("head_dev") is not None]
    return d, pop


def ols(x, y):
    """y = a + b·x 的最小二乘；返回 (b, R², n)。"""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    m = np.isfinite(x) & np.isfinite(y)
    x, y = x[m], y[m]
    if len(x) < 3:
        return None, None, len(x)
    b, a = np.polyfit(x, y, 1)
    yh = a + b * x
    ss = ((y - y.mean()) ** 2).sum()
    r2 = 1 - ((y - yh) ** 2).sum() / ss if ss > 0 else 0.0
    return float(b), float(r2), len(x)


def rank_by(rows: list, p: float, ref: float = 0.0) -> list:
    """
    按惩罚后分数降序。

    ⚠️ 输入必须来自 `p_head_dev` **未生效**（或已扣除）的 `score_if_passed`，
       否则会**双重惩罚**。本工具用在旧报告上（那时 p=0），符合前提。
       若拿新报告（p=1.0 已生效）重排不同 p，须先把 1.0 的惩罚加回去。
    """
    out = [(r["score_if_passed"] - p * max(0.0, float(r["head_dev"]) - ref), r)
           for r in rows]
    out.sort(key=lambda x: -x[0])
    return out


def stats(top: list) -> dict:
    dev = np.array([float(r["head_dev"]) for _, r in top])
    na = np.array([r["net_ann"] for _, r in top], float)
    raw = np.array([r["raw_net_ann"] for _, r in top
                    if r["raw_net_ann"] is not None], float)
    return {"n": len(top),
            "dev_med": float(np.median(dev)), "dev_mean": float(dev.mean()),
            "dev_max": float(dev.max()),
            "net_med": float(np.median(na)),
            "raw_med": float(np.median(raw)) if len(raw) else None,
            "sizeliq": sum(1 for _, r in top if atoms_of(r["expr"]) & SIZE_LIQ)}


def analyse(tag: str, fn: str, top_n: int = 15) -> dict:
    d, pop = load_population(fn)
    base = rank_by(pop, 0.0)
    base_expr = {r["expr"] for _, r in base[:top_n]}
    cs = d.get("candidates") or []

    body = None
    if cs:
        body = (float(np.median([c["components"]["net_ann"] for c in cs]))
                + 0.5 * float(np.median([c["components"]["win_rate"] for c in cs]))
                + 0.15 * float(np.median([c["components"]["calmar"] for c in cs])))
    dev_typ = float(np.median([r["head_dev"] for r in pop]))

    print("=" * 104)
    print(f"══ {tag} ══  {fn}")
    print(f"  评估 {d['n_evaluated']} / 累积过 {d['n_passed']} / "
          f"报告候选 {len(cs)} / 可用于重排的种群 {len(pop)}")
    dev = np.array([r["head_dev"] for r in pop], float)
    na = np.array([r["net_ann"] for r in pop], float)
    print(f"  种群 head_dev: 中位 {np.median(dev):.3f} "
          f"p10 {np.percentile(dev, 10):.3f} p90 {np.percentile(dev, 90):.3f} "
          f"范围 [{dev.min():.3f}, {dev.max():.3f}]")
    print(f"  种群 net_ann : 中位 {np.median(na) * 100:+.1f}%")

    b_na, r2_na, n = ols(dev, na)
    print(f"\n  锚① 回归锚（⚠️ 实测不可用，仅作记录）")
    print(f"       OLS net_ann ~ head_dev : 斜率 {b_na:+.4f}  R²={r2_na:.3f}  n={n}")
    raws = np.array([r["raw_net_ann"] for r in pop
                     if r["raw_net_ann"] is not None], float)
    if len(raws):
        b_raw, r2_raw, _ = ols([r["head_dev"] for r in pop
                                if r["raw_net_ann"] is not None], raws)
        print(f"       OLS raw_net ~ head_dev : 斜率 {b_raw:+.4f}  R²={r2_raw:.3f}"
              f"   (raw<0 占 {100 * (raws < 0).mean():.0f}%)")
    else:
        print("       原始净年化全为空 ⇒ 该运行未开 H8（H8 关时不计算 raw，"
              "是「没算」不是「算不出」）")

    if body is not None:
        print(f"\n  锚② 量纲锚（主依据）")
        print(f"       主体分项 = w_ann·{np.median([c['components']['net_ann'] for c in cs]):.2f}"
              f" + w_win·{np.median([c['components']['win_rate'] for c in cs]):.2f}"
              f" + w_calmar·{np.median([c['components']['calmar'] for c in cs]):.2f}"
              f" = {body:.2f}")
        print(f"       典型 dev = {dev_typ:.3f} ⇒ 惩罚不得超过主体一半 ⇒ "
              f"p <= 0.5×{body:.2f}/{dev_typ:.3f} = {0.5 * body / dev_typ:.2f}")

    print(f"\n  锚③ 后果扫描（top-{top_n}）")
    print(f"  {'p':>5} | {'dev中位':>7} {'dev均值':>7} {'dev max':>7} | "
          f"{'净年化中位':>9} {'原始中位':>9} | {'市值流族':>8} | {'换血':>6}")
    print("  " + "-" * 82)
    rows_out = []
    for p in GRID:
        top = rank_by(pop, p)[:top_n]
        st = stats(top)
        st["p"] = p
        st["churn"] = top_n - len({r["expr"] for _, r in top} & base_expr)
        rows_out.append(st)
        rm = f"{st['raw_med'] * 100:+.1f}%" if st["raw_med"] is not None else "n/a"
        print(f"  {p:>5.1f} | {st['dev_med']:>7.3f} {st['dev_mean']:>7.3f} "
              f"{st['dev_max']:>7.3f} | {st['net_med'] * 100:>+8.1f}% {rm:>9} | "
              f"{st['sizeliq']:>5}/{top_n:<2} | {st['churn']:>3}/{top_n}")

    # 参照：旧硬约束在【同等 dev 水平】下能拿到多少收益（支持"惩罚优于硬约束"）
    print(f"\n  ── 同等 dev 下的收益对比（这是支持「硬约束→惩罚项」的定量证据）──")
    print(f"  {'方案':>24} | {'dev中位':>7} {'dev max':>7} | {'净年化中位':>9} | n")
    print("  " + "-" * 74)
    for th in (0.22, 0.25, 0.30):
        hard = sorted([r for r in pop if float(r["head_dev"]) < th],
                      key=lambda r: -r["score_if_passed"])[:top_n]
        if hard:
            hd = np.array([float(r["head_dev"]) for r in hard])
            hn = np.array([r["net_ann"] for r in hard])
            print(f"  {'硬约束 dev<' + str(th):>24} | {np.median(hd):>7.3f} "
                  f"{hd.max():>7.3f} | {np.median(hn) * 100:>+8.1f}% | {len(hard)}")
    for st in rows_out:
        if st["p"] in (1.0, 2.0, 4.0):
            print(f"  {'惩罚 p=' + str(st['p']):>24} | {st['dev_med']:>7.3f} "
                  f"{st['dev_max']:>7.3f} | {st['net_med'] * 100:>+8.1f}% | "
                  f"换血 {st['churn']}/{top_n}")
    print()

    return {"tag": tag, "source": fn, "n_evaluated": d["n_evaluated"],
            "n_passed_cumulative": d["n_passed"], "n_population": len(pop),
            "head_dev_median": float(np.median(dev)),
            "regression_anchor_net_ann": {"slope": b_na, "r2": r2_na, "n": n},
            "dimensional_anchor": (0.5 * body / dev_typ) if body else None,
            "body_score": body, "typical_head_dev": dev_typ,
            "grid": rows_out}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="H6 连续惩罚项系数 p_head_dev 的离线标定（audit-only）")
    ap.add_argument("--source", action="append", default=None,
                    help="报告 JSON（可多次传）。默认用 2026-09-27 的两格："
                         "_2021(H8关) 与 _2025(H8开)")
    ap.add_argument("--top-n", type=int, default=15)
    args = ap.parse_args(argv)

    srcs = args.source or DEFAULT_SOURCES
    missing = [f for f in srcs if not os.path.exists(f)]
    if missing:
        print("缺少输入报告：\n  " + "\n  ".join(missing))
        print("\n提示：本工具吃的是 run_factor_discovery.py 产出的 JSON，"
              "必须带 evaluated_diag（含 head_dev / score_if_passed）。")
        return 2

    print("H6 连续惩罚项标定（离线重排；不重跑搜索）")
    print("⚠️ 前提：输入的 score_if_passed 必须【不含】惩罚项（即跑在 p_head_dev=0 时），")
    print("   否则会双重惩罚。旧报告满足该前提。")
    print()
    res = [analyse(os.path.basename(f).replace(".json", ""), f, args.top_n)
           for f in srcs]

    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M")
    path = os.path.join(OUT_DIR, f"h6pen_calibration_{stamp}.json")
    json.dump({"generated": stamp, "grid": list(GRID), "results": res},
              open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"已写出 {path}")
    print("\n读法：p=1.0 的依据是「量纲锚给出的上界」+「后果扫描的免费区间」"
          "两个独立判据的交集，\n      不是「哪个 p 的数字好看」。"
          "回归锚不可用是实测结论（R²<0.03 且两世界符号相反）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
