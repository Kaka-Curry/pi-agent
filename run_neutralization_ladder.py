#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_neutralization_ladder.py — 把同一批候选放到「中性化阶梯」上重评
====================================================================
回答：某条候选（或某条路径）的钱，究竟来自哪一层风格？

阶梯（逐级加严，且中间插了一档专门切 core 的盲区）：
  none      不中性化                      —— 原始口径（H8 的判据量）
  momentum  只扣 MOM20 + VOL20            —— ★ core 故意不扣的那两个
  core      扣 SIZE/SHARES/LOWPRICE/ILLIQ/TURN20（默认）
  full      扣全部 7 个

★ 为什么必须有 `momentum` 这一档：
  core = full − {MOM20, VOL20}。也就是说 core 路径**故意**保留了动量与波动
  暴露，理由是它们更接近「真实收益来源」而不是「风险暴露」。
  这个选择是否正确，数据先不做判断；但必须能拆开看：
  若某批候选在 core 下漂亮、在 momentum 下归零，那它的钱就是
  MOM20/VOL20 暴露 —— 与「扣掉风格后剩下的真信息」是两回事。

口径一致性（重要，避免报告里出现两套数）：
  本脚本的 `none` 列 == 搜索报告里的「净年化(前)」== H8 的判据量；
  `core` 列 == 搜索报告里的「净年化(后)」。（同数据、同成本、同 top_k）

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

from pkg.discovery.expression import compile_expr, parse_expr, to_str  # noqa: E402
from pkg.factor import atoms as A  # noqa: E402
from pkg.factor import evaluate as E  # noqa: E402
from pkg.factor import panel as P  # noqa: E402
from pkg.factor import style as S  # noqa: E402

OUT_DIR = ROOT / "output" / "factor_discovery"

LADDER = {
    "none": [],
    "momentum": ["MOM20", "VOL20"],
    "core": S.NEUTRALIZE_SETS["core"],
    "full": S.NEUTRALIZE_SETS["full"],
}


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="中性化阶梯重评（audit-only）")
    ap.add_argument("--source", type=str, action="append", required=True,
                    help="搜索报告 JSON，可重复传")
    ap.add_argument("--top", type=int, default=15,
                    help="每份报告取前 N 条候补（按 rank）")
    ap.add_argument("--min-amount-yuan", type=float, default=5e7)
    ap.add_argument("--top-k", type=int, default=10)
    ap.add_argument("--cost-one-way-bps", type=float, default=15.0)
    ap.add_argument("--tag", type=str, default="ladder")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    t0 = time.time()
    cfg = {"top_k": args.top_k, "cost_one_way_bps": args.cost_one_way_bps,
           "min_amount": (args.min_amount_yuan or None)}

    print("=" * 66)
    print("中性化阶梯重评")
    print("=" * 66)
    print("[1/3] 载入数据 + 构造全部风格基准 ...")
    ret = P.load_returns()
    dates = P.month_end_dates(ret)
    fwd = P.forward_returns(ret, dates)
    atoms, ind = A.load_atom_panel(start=ret.index[0], end=ret.index[-1])
    atoms = P.align_to(atoms, ret)
    if ind is not None:
        ind = ind.reindex(index=ret.index, columns=ret.columns)
    amount = atoms.get("amount")
    all_benches = S.build_benchmarks(atoms, ind, dates)
    print(f"  基准 {len(all_benches)} 个：{sorted(all_benches)}")

    neutralizers = {}
    for name, members in LADDER.items():
        sel = S.select_benchmarks(all_benches, members) if members else {}
        # ⚠️ min_benches 必须随基准数收缩，不能一律用默认的 3：
        # `momentum` 档只有 MOM20/VOL20 两个基准，若沿用 min_benches=3，
        # 则**每一期**都因「有效基准不足 3 个」被判无效 ⇒ residualize 返回
        # 全 NaN ⇒ 该档绩效全为 None，而报告会把它显示成「该档归零」，
        # 于是得出「钱全来自动量暴露」这个**完全错误**的结论。
        # （同型 bug 在上一轮的单测里已踩过一次。）
        # 取 min(3, len(sel))：core/full 保持与搜索时一致的 3，momentum 降到 2。
        nz = (S.StyleNeutralizer(sel, min_benches=max(1, min(3, len(sel))))
              if sel else None)
        neutralizers[name] = (nz, sel)
        print(f"    {name:9s} 基准 {sorted(sel)}（min_benches="
              f"{max(1, min(3, len(sel)))}）")
    head_mon = S.HeadExposureMonitor(all_benches)

    print("[2/3] 逐条重评 ...")
    rows = []
    for src_path in args.source:
        src = json.loads(Path(src_path).read_text(encoding="utf-8"))
        cands = (src.get("candidates") or [])[:args.top]
        nz_src = (src.get("search_cfg") or {}).get("neutralize_set")
        print(f"  --- {Path(src_path).name}（{nz_src}，{len(cands)} 条）")
        for c in cands:
            expr = parse_expr(c["expr"])
            fac = compile_expr(expr, atoms, ind, {})
            if fac is None:
                print(f"      [skip 编译失败] {c['expr']}")
                continue
            facm_raw = E.monthly_slice(fac, dates)
            disp = E.cross_section_dispersion(facm_raw)
            rec = {
                "source": Path(src_path).name,
                "source_neutralize": nz_src,
                "rank": c.get("rank"),
                "expr": to_str(expr),
                "cs_dispersion": disp,
                "raw_net_ann": None,
                "stages": {},
            }
            for name, (nz, sel) in neutralizers.items():
                facm = facm_raw
                r2 = None
                if nz is not None:
                    facm, diag = nz.residualize(facm_raw)
                    r2 = (diag or {}).get("mean_r2")
                ev = E.evaluate_monthly(facm, fwd, cfg, amount)
                lon = ev.get("long_only_net") or {}
                hd = head_mon.expose(facm, k=args.top_k)
                ann = lon.get("net_ann_ret")
                rec["stages"][name] = {
                    "net_ann": (None if ann is None else round(float(ann), 4)),
                    "calmar": lon.get("net_Calmar"),
                    "turnover": lon.get("mean_turnover"),
                    "win_rate": lon.get("win_rate_monthly"),
                    "head_style": hd.get("max_style"),
                    "head_dev": hd.get("max_dev"),
                    "verdict_head": hd.get("verdict"),
                    "mean_r2": r2,
                    "exposure": hd.get("exposure"),
                }
                if name == "none":
                    rec["raw_net_ann"] = rec["stages"][name]["net_ann"]
            base = rec["stages"].get("none", {}).get("net_ann")
            for name, st in rec["stages"].items():
                v = st.get("net_ann")
                st["explained_vs_none"] = (round(1.0 - v / base, 4)
                                           if (base and v is not None) else None)
            rows.append(rec)
            s = rec["stages"]
            print(f"      #{rec['rank']:>2} net_ann: "
                  f"none={_p(s['none']['net_ann'])} "
                  f"mom={_p(s['momentum']['net_ann'])} "
                  f"core={_p(s['core']['net_ann'])} "
                  f"full={_p(s['full']['net_ann'])}"
                  f"  |  head_dev none={s['none']['head_dev']} "
                  f"core={s['core']['head_dev']}")
            print(f"           {rec['expr'][:100]}")

    print("[3/3] 落盘 ...")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "kind": "neutralization_ladder",
        "audit_only": True,
        "ladder": {k: (v if v else "（不中性化）") for k, v in LADDER.items()},
        "cfg": cfg,
        "rows": rows,
        "elapsed_s": round(time.time() - t0, 1),
    }
    jp = OUT_DIR / f"ladder_{stamp}_{args.tag}.json"
    jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2,
                             default=str), encoding="utf-8")
    mp = OUT_DIR / f"ladder_{stamp}_{args.tag}.md"
    mp.write_text(render_md(payload), encoding="utf-8")
    print(f"  JSON -> {jp.relative_to(ROOT)}")
    print(f"  MD   -> {mp.relative_to(ROOT)}")
    print(f"总耗时 {time.time() - t0:.1f}s")
    return 0


def _p(x):
    return "—" if x is None else f"{float(x)*100:+.1f}%"


def render_md(p: dict) -> str:
    L: list[str] = []
    L.append(f"# 中性化阶梯重评 `{p['generated_at']}`\n")
    L.append("> **audit-only**：不进 score_v3 主分链。\n")
    L.append("## 阶梯定义\n")
    L.append("| 档 | 扣掉的风格基准 | 说明 |")
    L.append("|---|---|---|")
    L.append(f"| `none` | 不扣 | 原始口径，同时是 H8 的判据量 |")
    L.append(f"| `momentum` | MOM20 + VOL20 | **★ core 故意不扣的那两个** |")
    L.append(f"| `core` | {', '.join(p['ladder']['core'])} | 默认档 |")
    L.append(f"| `full` | {', '.join(p['ladder']['full'])} | 全部 |")
    L.append("")
    L.append("## 逐条结果（净年化）\n")
    L.append("| 源报告 | # | 表达式 | none | momentum | core | full | "
             "解释掉(vs none) | 头部偏离 none→core |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for r in p["rows"]:
        s = r["stages"]
        L.append(
            f"| {r['source_neutralize']} | {r['rank']} | `{r['expr']}` "
            f"| {_p(s['none']['net_ann'])} | {_p(s['momentum']['net_ann'])} "
            f"| {_p(s['core']['net_ann'])} | {_p(s['full']['net_ann'])} "
            f"| {_p(s['core'].get('explained_vs_none'))} "
            f"| {s['none']['head_dev']} → {s['core']['head_dev']} |")
    L.append("")
    L.append("## 读法\n")
    L.append("1. **`none` 与 `core` 两列必须与搜索报告里的「净年化(前)/(后)」"
             "逐位一致**（同数据、同成本、同 top_k）。若不一致，"
             "说明口径已分叉，先修口径再读结论。")
    L.append("2. 判断某条候选的钱来自哪一层，看它**在哪一档归零**：")
    L.append("   - 在 `momentum` 归零 ⇒ 钱 = 动量/低波暴露，"
             "而 core 故意不扣这两个 ⇒ **core 路径会把它当成真信息留下**。")
    L.append("   - 在 `core` 归零 ⇒ 钱 = 市值/股本/低价/流动性/换手暴露。")
    L.append("   - 在 `full` 才归零 ⇒ 钱 = 动量/低波暴露。")
    L.append("   - 四档都显著为正 ⇒ 至少不是这几个已知风格的线性代理"
             "（仍不等于有 alpha：还有行业、Beta、估值未中性化）。")
    L.append("3. 「解释掉」= 1 − 该档净年化 / none 净年化。"
             "**为负说明该档绩效反而更高**，不是「扣掉风格后还剩多少」，"
             "而是「减去了一个与未来收益负相关的成分」。")
    L.append("4. 头部偏离（0.5 = 中性）是 **TopK 视角**的判据；"
             "全截面秩相关看不见 TopK 那 0.2%。两列都给出来便于对照。")
    L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
