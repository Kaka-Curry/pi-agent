#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_null_rawcheck.py — 零假设对照的**口径拆解**（audit-only）
============================================================
回答一个会毁掉上一条结论的问题：
  「真实生产格的中性化净年化高于全部 20 个置换」
  —— 这真的是「真实数据有预测力」，
     还是仅仅因为**中性化这一步在两个世界里作用不同**？

背景：`run_discovery_null.py` 记录的是 `components.net_ann`（**中性化后**）。
  真实格：raw 0.1539 → 中性化后 0.3748（**+0.22，中性化把收益抬高了**）。
  置换世界里 style 原子也被置换 ⇒ 中性化作用在**随机子空间**上，
  可能近似无操作 ⇒ 若如此，则「中性化后更强」只是在测**中性化这个操作**，
  而不是测预测力。

做法：跑 N 个置换，**同时**记录每个候选的双口径
  raw.net_ann（= H8 检查的原始档）与 components.net_ann（中性化档），
  以及 `head_dev`。再与真实格的双口径逐项并列。
  另外记录置换世界里的 style 暴露量级（若置换下 head_dev 也很大，
  说明置换没有打掉"看似风格"的结构，中性化的作用是另一回事）。

audit-only：只写 output/factor_discovery/ 下的 nullrawcheck_* 产物。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pkg.discovery.objective import DEFAULT_CFG  # noqa: E402
from pkg.discovery.search import SEARCH_DEFAULTS, run_search  # noqa: E402
from pkg.factor import atoms as A  # noqa: E402
from pkg.factor import panel as P  # noqa: E402
from run_discovery_null import permute_values  # noqa: E402

OUT_DIR = ROOT / "output" / "factor_discovery"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="零假设双口径拆解（audit-only）")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--perm-seed-base", type=int, default=900)
    ap.add_argument("--neutralize-set", type=str, default="core",
                    choices=["core", "full", "none"])
    ap.add_argument("--population", type=int, default=SEARCH_DEFAULTS["population"])
    ap.add_argument("--generations", type=int, default=SEARCH_DEFAULTS["generations"])
    ap.add_argument("--keep-top", type=int, default=15)
    ap.add_argument("--max-head-dev", type=float, default=0.0)
    ap.add_argument("--p-head-dev", type=float, default=1.0)
    ap.add_argument("--head-dev-ref", type=float, default=0.0)
    ap.add_argument("--min-raw-net-ann", type=float, default=0.0)
    ap.add_argument("--min-cs-dispersion", type=float, default=1e-6)
    ap.add_argument("--seed", type=int, default=SEARCH_DEFAULTS["seed"])
    ap.add_argument("--min-amount-yuan", type=float, default=5e7)
    # ---- 候选表口径（2026-09-28 新增，与 run_discovery_null.py 保持同一套约定）
    # ⚠️ `SEARCH_DEFAULTS` 在 2026-09-28 加了 candidate_pool=all_generations
    #    与 elitism=True。若不显式传参，本脚本会**静默**采用新默认
    #    （池子更大 ⇒ max/中位被抬高），与 2026-09-27 那批 20 reps 不可比，
    #    而置换与真实的对照会多出第二个变量。默认取**旧口径**，
    #    目标是与既有产物配 p 值；要跑新口径请显式传参并同时换真实格。
    ap.add_argument("--candidate-pool", type=str, default="last_gen",
                    choices=["all_generations", "last_gen"])
    ap.add_argument("--no-elitism", action="store_true",
                    help="默认（不传）=关闭精英保留，与 09-27 产物可比")
    ap.add_argument("--score-floor", type=float, default=None,
                    help="候选表分数下界。默认 None（不筛只标注）；"
                         "09-27 那批产物用的是 0.0")
    # ⚠️ 2026-09-28：真实格改为**参数**（原来硬编码 discovery_20260927_2111.json）。
    #    池口径一改，那份真实格就不再是配对的对照物；硬编码会让脚本在
    #    换口径后**静默**拿旧真实格对照，p 值看着合理却测错了东西。
    ap.add_argument("--real-source", type=str, default="",
                    help="真实格的 discovery_*.json。留空 = 自动取 "
                         "output/factor_discovery/ 下 mtime 最新的 discovery_*.json"
                         "（会打印用了哪份，并对池口径做一致性校验）")
    ap.add_argument("--tag", type=str, default="")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    t0 = time.time()
    cfg = {
        "population": args.population,
        "generations": args.generations,
        "keep_top": args.keep_top,
        "top_k": 10,
        "cost_one_way_bps": 15.0,
        "min_amount": (args.min_amount_yuan or None),
        "neutralize_set": args.neutralize_set,
        "seed": args.seed,
        "max_head_dev": (args.max_head_dev
                         if args.max_head_dev and args.max_head_dev > 0 else None),
        "p_head_dev": (args.p_head_dev
                       if args.p_head_dev and args.p_head_dev > 0 else 0.0),
        "head_dev_ref": float(args.head_dev_ref or 0.0),
        "min_cs_dispersion": (args.min_cs_dispersion
                              if args.min_cs_dispersion > 0 else None),
        "min_raw_net_ann": args.min_raw_net_ann,
        # 候选表口径（见 parse_args 的说明）
        "candidate_pool": args.candidate_pool,
        "elitism": not args.no_elitism,
        "score_floor": args.score_floor,
    }
    print("=" * 74)
    print("零假设双口径拆解：raw vs 中性化（audit-only）")
    print("=" * 74)
    print(f"  置换 {args.reps} 次；中性化 `{args.neutralize_set}`；seed={args.seed}")

    print("[1/3] 载入数据 ...")
    ret = P.load_returns()
    dates = P.month_end_dates(ret)
    fwd = P.forward_returns(ret, dates)
    atoms, ind = A.load_atom_panel(start=ret.index[0], end=ret.index[-1])
    atoms = P.align_to(atoms, ret)
    if ind is not None:
        ind = ind.reindex(index=ret.index, columns=ret.columns)
    amount = atoms.get("amount")
    n_col = ret.shape[1]
    print(f"  交易日 {len(ret)} | 股票 {n_col} | 月末期 {len(fwd)} | 原子 {len(atoms)}")

    rows = []
    for i in range(args.reps):
        ps = args.perm_seed_base + i
        prng = np.random.default_rng(ps)
        perm = prng.permutation(n_col)
        atoms_p = {k: permute_values(v, perm) for k, v in atoms.items()}
        t1 = time.time()
        res = run_search(atoms_p, fwd, dates, ind=ind, amount=amount,
                         cfg=cfg, verbose=False)
        cands = res.get("candidates") or []
        recs = []
        for c in cands:
            comp = c.get("components") or {}
            raw = c.get("raw") or {}
            he = c.get("head_exposure") or {}
            recs.append({
                "expr": c.get("expr"),
                "score": c.get("score"),
                "raw_net_ann": raw.get("net_ann"),
                "neu_net_ann": comp.get("net_ann"),
                "delta": (None if (raw.get("net_ann") is None
                                   or comp.get("net_ann") is None)
                          else round(float(comp["net_ann"]) - float(raw["net_ann"]), 4)),
                "head_dev": comp.get("head_dev"),
                "head_style": he.get("max_style"),
                "head_exposure": he.get("exposure"),
                "verdict": he.get("verdict"),
            })
        raws = [x["raw_net_ann"] for x in recs if x["raw_net_ann"] is not None]
        neus = [x["neu_net_ann"] for x in recs if x["neu_net_ann"] is not None]
        devs = [x["head_dev"] for x in recs if x["head_dev"] is not None]
        row = {
            "rep": i + 1, "perm_seed": ps,
            "n_candidates": len(cands),
            "max_raw": (max(raws) if raws else None),
            "med_raw": (float(np.median(raws)) if raws else None),
            "max_neu": (max(neus) if neus else None),
            "med_neu": (float(np.median(neus)) if neus else None),
            "delta_med": (float(np.median([x["delta"] for x in recs
                                           if x["delta"] is not None]))
                          if neus else None),
            "n_delta_pos": sum(1 for x in recs
                               if x["delta"] is not None and x["delta"] > 0),
            "dev_med": (float(np.median(devs)) if devs else None),
            "dev_max": (max(devs) if devs else None),
            "candidates": recs,
            "elapsed_s": round(time.time() - t1, 1),
        }
        rows.append(row)
        print(f"  rep{row['rep']}（perm seed {ps}）：候选 {row['n_candidates']} ｜ "
              f"raw max/med {row['max_raw']}/{row['med_raw']} ｜ "
              f"中性化 max/med {row['max_neu']}/{row['med_neu']} ｜ "
              f"Δ中位 {row['delta_med']}（{row['n_delta_pos']} 条为正）｜ "
              f"dev 中位/最大 {row['dev_med']}/{row['dev_max']}"
              f"〔{row['elapsed_s']}s〕")

    print("[2/3] 与真实格对照 ...")
    real_path = _pick_real_source(args.real_source)
    caliber = None
    if real_path is None:
        print("  ⚠️ 找不到真实格（--real-source 未给，且目录里没有 discovery_*.json）")
        print("     ⇒ 只能输出置换侧的分布，无法出经验 p 值。这是可接受的降级：")
        print("        分布本身仍然是可复算的证据。")
        real = None
    else:
        print(f"  真实格 = {real_path.name}")
        caliber = _check_caliber(real_path, cfg)
        real = json.loads(real_path.read_text(encoding="utf-8"))
    if real is None:
        real_sum = None
    else:
        rc = real["candidates"]
        r_raw = [c["raw"]["net_ann"] for c in rc]
        r_neu = [c["components"]["net_ann"] for c in rc]
        r_dev = [(c.get("components") or {}).get("head_dev") for c in rc]
        r_dev = [x for x in r_dev if x is not None]
        real_sum = {
            "source": real_path.name,
            "n_candidates": len(rc),
            "max_raw": max(r_raw), "med_raw": float(np.median(r_raw)),
            "max_neu": max(r_neu), "med_neu": float(np.median(r_neu)),
            "delta_med": float(np.median([float(a) - float(b)
                                          for a, b in zip(r_neu, r_raw)])),
            "n_delta_pos": int(sum(1 for a, b in zip(r_neu, r_raw) if a > b)),
            "dev_med": (float(np.median(r_dev)) if r_dev else None),
            "dev_max": (max(r_dev) if r_dev else None),
        }
        print(f"  真实格 {real_sum['source']}：候选 {real_sum['n_candidates']} ｜ "
              f"raw max/med {real_sum['max_raw']:.4f}/{real_sum['med_raw']:.4f} ｜ "
              f"中性化 max/med {real_sum['max_neu']:.4f}/{real_sum['med_neu']:.4f} ｜ "
              f"Δ中位 {real_sum['delta_med']:+.4f}（{real_sum['n_delta_pos']}/"
              f"{real_sum['n_candidates']} 条为正）｜ "
              f"dev 中位/最大 {real_sum['dev_med']}/{real_sum['dev_max']}")

    def dist(key):
        v = [r[key] for r in rows if r[key] is not None]
        return (min(v), float(np.median(v)), max(v)) if v else (None, None, None)

    # 秩 p 值：p = (#{置换 ≥ 真实} + 1) / (N + 1)。N 小 ⇒ 分辨率被 N 限制，
    # 20 reps 下最小可表达 p = 1/21 = 0.0476。与 run_discovery_null 同一口径。
    def rank_p(key, rv):
        a = [r[key] for r in rows if r[key] is not None]
        ge = sum(1 for x in a if x >= rv)
        return ge, len(a), (ge + 1) / (len(a) + 1)

    print()
    print("  == 双口径分布（置换 min/中位/max）vs 真实值 ==")
    print(f"  {'量':22s} {'置换 min':>9} {'中位':>9} {'max':>9} | "
          f"{'真实':>9} | {'≥真实':>7} | {'秩p':>7}")
    cmp_rows = []
    specs = [
        ("max_raw", "原始档 max"),
        ("med_raw", "原始档 中位 ★★最干净"),
        ("max_neu", "中性化档 max ★"),
        ("med_neu", "中性化档 中位 ★"),
        ("delta_med", "Δ(中性化−原始) 中位"),
        ("dev_med", "head_dev 中位"),
        ("dev_max", "head_dev max"),
    ]
    for key, label in specs:
        lo, md, hi = dist(key)
        if lo is None:
            continue
        rv = None if real_sum is None else real_sum.get(key)
        if rv is None:
            cmp_rows.append({"key": key, "label": label, "null_min": lo,
                             "null_med": md, "null_max": hi, "real": None,
                             "n_ge": None, "n": None, "p": None})
            print(f"  {label:22s} {lo:9.4f} {md:9.4f} {hi:9.4f} | "
                  f"{'（无真实格）':>9} | {'—':>7} | {'—':>7}")
            continue
        ge, n, pv = rank_p(key, float(rv))
        print(f"  {label:22s} {lo:9.4f} {md:9.4f} {hi:9.4f} | {float(rv):9.4f} "
              f"| {ge:>3d}/{n:<3d} | {pv:7.4f}")
        cmp_rows.append({"key": key, "label": label, "null_min": lo,
                         "null_med": md, "null_max": hi, "real": float(rv),
                         "n_ge": ge, "n": n, "p": pv})

    print()
    print("  == 判读 ==")
    if real_sum is None:
        print("  无真实格 ⇒ 只能给分布，不给显著性判读。")
    else:
        d_real = real_sum["delta_med"]
        d_null = dist("delta_med")[1]
        print(f"  ① 中性化对收益的平均作用：真实 {d_real:+.4f} vs 置换 {d_null:+.4f}")
        if abs(d_null) < 0.02 <= abs(d_real):
            print("     ⇒ **置换下中性化近似无操作，真实下是大额加成**。")
            print("     ⇒ 「中性化档强于置换」这句话**部分只是在测中性化操作本身**，")
            print("        **不能**直接当作预测力证据。此时应改看**原始档**（下方 ②）。")
        else:
            print("     ⇒ 置换下中性化也有作用（非无操作）⇒ 中性化档的比较仍有效，")
            print("       ⚠️ 但要看**偏置方向**：真实 Δ 与置换 Δ 中位若同向且真实更大，")
            print("          则中性化档的优势里混着「中性化在真实世界更有效」这一层，")
            print("          **两条 0/20 都要打折**，判读以**原始档中位**为准（下方 ②）。")
        print("  ② 原始档（H8 检查的那个量，**不经中性化**）：")
        for key, nm in (("max_raw", "max"), ("med_raw", "中位")):
            lo, md, hi = dist(key)
            ge, n, pv = rank_p(key, float(real_sum[key]))
            print(f"     真实 {nm} {real_sum[key]:.4f}；置换 [{lo:.4f}, {hi:.4f}] "
                  f"中位 {md:.4f} ⇒ {ge}/{n} 个置换 ≥ 真实，秩 p = {pv:.4f}")
    print("     ⚠️ 判读要点（2026-09-27 实测）：**分离只出现在「中位」上，")
    print("        不在「max」上** —— 原始档 max 的真实值落在置换区间**内部**。")
    # ⚠️ 这里曾经硬编码「中位是置换最高值的 ~1.9 倍」。该数字来自 **3 reps**，
    #    20 reps 后变成 1.035× —— 硬编码的效应量会随 N 静默过期。
    #    凡「随 N 变化的量」，一律现算，不做字面量。
    _lo, _md, _hi = dist("med_raw")
    if _hi:
        print(f"        本轮实测：中位 {real_sum['med_raw']:.4f} vs 置换 max "
              f"{_hi:.4f} ⇒ **{real_sum['med_raw']/_hi:.3f}×**"
              f"（置换中位 {_md:.4f} ⇒ {real_sum['med_raw']/_md:.2f}×）。")
        print("        ⚠️ 「真实/置换 max」是**极值统计量**，其期望随 N 单调上升")
        print("           ⇒ 小 N 会**系统性夸大**该比值（3 reps 报 1.87×，"
              "20 reps 只有 1.04×）。它不能当稳定的效应量。")
    print("        ⇒ 结论是「真实数据给的是一整批同等好的因子，")
    print("          不是一个更强的因子」；只取 Top1 吃不到这份优势。")

    # ⚠️ 两个必须随读数一起说的限制（2026-09-28 加，源自 20 reps 实测）：
    n_tests = len([c for c in cmp_rows if c.get("p") is not None])
    print()
    print("  == 读数限制（不给这两个数，上面的 p 会被高估）==")
    print(f"  ① 分辨率上限：N={len(rows)} ⇒ 最小可表达 p = 1/{len(rows)+1} = "
          f"{1.0/(len(rows)+1):.4f}。")
    print("     ⇒ 报 p = 最小值的量，实际含义只是「0/N 个置换达到真实」，")
    print("       **不含**「真实远超噪声」这层信息。要看边际（真实/置换 max）")
    print("       才知道是「刚好在最右端」还是「远离整个分布」。")
    print(f"  ② 多重比较未控制：同时检验 {n_tests} 个量 ⇒ Bonferroni 阈值 "
          f"{1.0/(len(rows)+1)*max(n_tests,1):.4f}。")
    print("     ⇒ 当「最干净的那个量」单独预先指定时，其 p 可直接读；")
    print("       若要宣称「这批量整体有信号」，必须用校正后的阈值。")

    print("[3/3] 落盘 ...")
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # ⚠️ 分辨率的自曝（2026-09-28 加）：秩 p 的分辨率被 N 限制，
    #    20 reps 下最小可表达 p = 1/21 = 0.0476。产物必须自带这个上限，
    #    否则读者会把"p=0.0476"读成"很显著"，而不是"**恰好是最小可表达值**"。
    #    同时 7 个量同时检验 ⇒ 家族错误率未控制，必须一并写清楚。
    n_tests = len([c for c in cmp_rows if c.get("p") is not None])
    min_p = 1.0 / (int(args.reps) + 1)
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "kind": "null_permutation_dual_caliber", "audit_only": True,
        "tag": args.tag, "n_reps": args.reps,
        "neutralize_set": args.neutralize_set, "expr_seed": args.seed,
        # 口径必须完整回显（2026-09-28 加入三个池口径键）：
        # 少了它们，"20 reps 的分布"到底属于哪个世界就无从判断。
        "search_cfg": {k: cfg.get(k, SEARCH_DEFAULTS[k])
                       for k in SEARCH_DEFAULTS},
        "objective_cfg": cfg,
        "real": real_sum, "reps": rows,
        "comparison": cmp_rows,
        # 前提记录（检查结论必须随产物走）：
        "caliber": caliber,
        "real_source_arg": (args.real_source or None),
        # 显著性读数的分辨率上限与多重比较（不带这两个数，p 值会被高估）：
        "min_expressible_p": round(min_p, 6),
        "n_tests": n_tests,
        "bonferroni_alpha": round(min_p * max(n_tests, 1), 6),
        "total_elapsed_s": round(time.time() - t0, 1),
    }
    jp = OUT_DIR / f"nullrawcheck_{stamp}_{args.tag or 'run'}.json"
    jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2,
                             default=str), encoding="utf-8")
    print(f"  JSON -> {jp.relative_to(ROOT)}")
    print(f"总耗时 {payload['total_elapsed_s']}s")
    return 0


def _pick_real_source(explicit: str) -> Path | None:
    """
    选真实格。显式路径优先；否则取 output/factor_discovery/ 下 **mtime 最新**的
    `discovery_*.json`（不含 `discovery_..._` 之外的产物）。

    ⚠️ 为什么不硬编码：2026-09-27 的版本把 `discovery_20260927_2111.json`
    写死在代码里。候选池口径一改（09-28），那份真实格就不再是配对的对照物，
    而硬编码会让脚本在换口径后**静默**拿旧真实格对照 ——
    p 值看着合理、实际测的是两个世界的混合。故改为「自动最新 + 显式覆盖 + 校验」。
    """
    if explicit:
        p = Path(explicit)
        return p if p.exists() else None
    cands = [p for p in OUT_DIR.glob("discovery_*.json")]
    if not cands:
        return None
    # ⚠️ 优先**非 smoke** 的运行：smoke 是小种群 1 代（`--smoke`），
    #    候选常为 0 条，拿它当真实格会得到一堆空列 ——
    #    而"自动取最新"最容易踩到的就是"刚跑过一个 smoke"。
    #    读 mode 字段挑 full；若都没有 full 再退回全部。
    def _is_full(p: Path) -> bool:
        try:
            return json.loads(p.read_text(encoding="utf-8")).get("mode") == "full"
        except Exception:  # noqa: BLE001
            return False
    full = [p for p in cands if _is_full(p)]
    return max(full or cands, key=lambda p: p.stat().st_mtime)


def _check_caliber(real_path: Path, cfg: dict) -> dict:
    """
    真实格与本次置换的**池口径**必须一致，否则 max/中位不可比。

    ⚠️ 返回值必须落盘（2026-09-28 修）：首版只 print 不 return，
    于是 JSON 里查不到这次口径校验的结论 —— **检查跑了、事后不可复核**，
    等于把"不可校验"这件事本身也变成了不可校验。产物必须自带它自己的
    前提记录，否则一年后拿到 JSON 的人无法判断这批 p 值属于哪个世界。
    """
    try:
        d = json.loads(real_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠️ 真实格读取失败，跳过口径校验：{e}")
        return {"status": "read_failed", "error": str(e)}
    r_pool = d.get("candidate_pool_mode") or (d.get("search_cfg") or {}).get(
        "candidate_pool")
    r_eli = d.get("elitism") if "elitism" in d else (
        d.get("search_cfg") or {}).get("elitism")
    r_flr = d.get("score_floor", (d.get("search_cfg") or {}).get("score_floor",
                                                                 "旧格式"))
    cur_pool = cfg.get("candidate_pool")
    cur_eli = cfg.get("elitism")
    cur_flr = cfg.get("score_floor")
    bad = []
    stale = []
    if r_pool is None:
        stale.append(f"candidate_pool: 真实格无该字段（旧格式）⇒ 按 {cur_pool!r} 运行")
    elif r_pool != cur_pool:
        bad.append(f"candidate_pool: 真实={r_pool!r} vs 置换={cur_pool!r}")
    if r_eli is None:
        stale.append(f"elitism: 真实格无该字段（旧格式）⇒ 按 {cur_eli!r} 运行")
    elif bool(r_eli) != bool(cur_eli):
        bad.append(f"elitism: 真实={r_eli!r} vs 置换={cur_eli!r}")
    if r_flr == "旧格式":
        stale.append(f"score_floor: 真实格无该字段（旧格式）⇒ 按 {cur_flr!r} 运行")
    elif r_flr != cur_flr:
        bad.append(f"score_floor: 真实={r_flr!r} vs 置换={cur_flr!r}")
    if bad:
        print("  ⚠️ 口径一致性**不一致**（池口径不同会让 max/中位不可比）：")
        for b in bad:
            print(f"     - {b}")
        print("     ⇒ 必须换成同口径的真实格，否则这批 p 值测的是两个世界的混合。")
    if stale:
        print("  ⚠️ 口径**无法校验**（真实格为旧格式，缺字段）：")
        for b in stale:
            print(f"     - {b}")
        print("     ⇒ 旧格式真实格是「无法校验」而非「一定一致」；"
              "换口径时请同时提供同口径的真实格。")
    if not bad and not stale:
        print("  ✅ 口径一致性：候选池 / 精英保留 / 分数下界 三项均与真实格相同")
    return {
        "real_path": str(real_path),
        "real_path_name": real_path.name,
        "status": ("mismatch" if bad else ("unverifiable" if stale else "ok")),
        "bad": bad, "stale": stale,
        "real": {"candidate_pool": r_pool, "elitism": r_eli,
                 "score_floor": (None if r_flr == "旧格式" else r_flr)},
        "perm": {"candidate_pool": cur_pool, "elitism": cur_eli,
                 "score_floor": cur_flr},
    }


if __name__ == "__main__":
    raise SystemExit(main())
