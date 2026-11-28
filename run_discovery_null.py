#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_discovery_null.py — 表达式搜索的零假设对照（置换原子面板）
==============================================================
回答：真实运行给出的「通过 N 条 / 最佳 score S」是不是搜索多重比较的产物？

零模型构造（关键，改前务必看懂）：
  把【原子面板】的所有股票标签做一次随机置换（所有原子共用同一个置换），
  而【收益矩阵 / fwd / amount / ind 全部保持原样】。
  ⇒ 每个原子的时间序列结构、边际分布、换手特征完全不变；
    被破坏的只有「某只股票的因子值 ↔ 该股票的未来收益」这条链接。
  ⇒ 这正是「因子对本宇宙的截面收益毫无预测力」的世界。

  为什么用「全局列置换」而不是「每日独立打乱」：
    全局置换保留每只股票自己的时间序列（因而保留因子的自相关与换手率），
    收益侧的成本结构与真实运行一致。每日独立打乱会把换手率推到 ~1.0，
    成本翻倍，零模型就不再可比。

  为什么 seed 固定为与真实运行相同：
    表达式的生成序列因此【逐位相同】，唯一变量是数据。
    （GA 的选择路径当然会不同，因为分数不同——那正是我们要看的东西。）

audit-only：只写 output/factor_discovery/ 下的 nulldiscovery_* 产物。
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

from pkg.discovery.objective import DEFAULT_CFG  # noqa: E402
from pkg.discovery.objective import describe as describe_objective  # noqa: E402
from pkg.discovery.search import SEARCH_DEFAULTS, run_search  # noqa: E402
from pkg.factor import atoms as A  # noqa: E402
from pkg.factor import panel as P  # noqa: E402

OUT_DIR = ROOT / "output" / "factor_discovery"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="表达式搜索的零假设对照（置换原子面板，audit-only）")
    ap.add_argument("--reps", type=int, default=4, help="置换次数（每次一个新置换）")
    ap.add_argument("--perm-seed-base", type=int, default=900,
                    help="置换种子起点；第 i 次用 base+i")
    ap.add_argument("--neutralize-set", type=str, default="none",
                    choices=["core", "full", "none"])
    ap.add_argument("--population", type=int, default=SEARCH_DEFAULTS["population"])
    ap.add_argument("--generations", type=int, default=SEARCH_DEFAULTS["generations"])
    ap.add_argument("--keep-top", type=int, default=SEARCH_DEFAULTS["keep_top"])
    ap.add_argument("--min-amount-yuan", type=float, default=5e7)
    # ⚠️ 不能包 float()：DEFAULT_CFG["max_head_dev"] 自 2026-09-27 起默认 None
    #    （H6 改连续惩罚），float(None) 会在运行期抛 TypeError。
    ap.add_argument("--max-head-dev", type=float,
                    default=DEFAULT_CFG["max_head_dev"],
                    help="H6【旧硬约束】，默认 None=关闭（现行形态是连续惩罚）")
    ap.add_argument("--p-head-dev", type=float,
                    default=DEFAULT_CFG["p_head_dev"],
                    help="H6'【现行】头部暴露连续惩罚系数，默认 1.0；传 0=关闭")
    ap.add_argument("--head-dev-ref", type=float,
                    default=DEFAULT_CFG["head_dev_ref"],
                    help="H6' 起罚点，默认 0.0")
    ap.add_argument("--min-cs-dispersion", type=float,
                    default=float(DEFAULT_CFG["min_cs_dispersion"]))
    # ⚠️ 默认必须与生产一致（0.0）。零模型下这条约束的意义是
    #    「零模型候选自己赚不赚钱」——若与真实运行的 H8 口径不同，
    #    它就会变成第三个变量，对照立刻失控。
    ap.add_argument("--min-raw-net-ann", type=float,
                    default=DEFAULT_CFG["min_raw_net_ann"],
                    help="H8（生产默认 0.0）。⚠️ 必须与配对的真实运行口径一致，"
                         "否则对照多出一个变量")
    ap.add_argument("--seed", type=int, default=SEARCH_DEFAULTS["seed"],
                    help="表达式生成种子。**必须与真实运行相同**，"
                         "这样表达式序列逐位一致，唯一变量是数据")
    # ---- 候选表口径（2026-09-28 新增）----------------------------------------
    # ⚠️ 为什么必须显式暴露这三项：`SEARCH_DEFAULTS` 在 2026-09-28 加了
    #    `candidate_pool=all_generations` 与 `elitism=True`。若不显式传参，
    #    本脚本会**静默**采用新默认 ⇒ 置换分布的量纲（池子更大）与
    #    2026-09-27 那批 20 reps 产物不可比，而与真实格的对照会多出第二个变量
    #    （池口径），得出的 p 值看着合理却测错了东西。
    #    默认值刻意取**旧口径**（last_gen / 无精英保留），
    #    因为目标是给已有产物配 p 值；要跑新口径请显式传参并同时换真实格。
    ap.add_argument("--candidate-pool", type=str, default="last_gen",
                    choices=["all_generations", "last_gen"],
                    help="候选池口径。默认 last_gen（与 2026-09-27 的 20 reps "
                         "产物可比）；生产默认是 all_generations，"
                         "**换口径必须同时换真实格**")
    ap.add_argument("--no-elitism", action="store_true",
                    help="关闭精英保留。默认（不传）=**关闭**，"
                         "与 2026-09-27 的 20 reps 产物可比；"
                         "生产默认是开启。与 --candidate-pool 同理")
    ap.add_argument("--score-floor", type=float, default=None,
                    help="候选表分数下界。默认 None（不筛，只标注）。"
                         "2026-09-27 的 20 reps 产物用的是 0.0 ⇒ "
                         "要与那批对照请显式传 0.0")
    ap.add_argument("--tag", type=str, default="",
                    help="文件名标签，便于与对应的真实运行配对")
    # ⚠️ 2026-09-27 晚新增：把「与真实运行的横向对照」做进报告。
    #    没有它的时候，读者必须手工去 discovery_*.json 里翻数值，
    #    而**翻错口径**（raw vs 中性化）会得出完全相反的结论 —— 实测踩到过。
    ap.add_argument("--real-source", type=str, action="append", default=None,
                    help="真实运行的 discovery_*.json（可给多次）。"
                         "给了就在报告里自动出对照表 + 经验 p 值。"
                         "⚠️ 必须与本次置换**同配置同种子**，否则对照多出变量")
    return ap.parse_args(argv)


def permute_values(df: pd.DataFrame, perm: np.ndarray) -> pd.DataFrame:
    """按 perm 重排【值】而保留列标签 ⇒ 打断「股票 ↔ 因子值」链接。"""
    v = df.to_numpy()
    out = np.empty_like(v)
    out[:, :] = v[:, perm]
    return pd.DataFrame(out, index=df.index, columns=df.columns)


def _rank_p(null_vals: list, real: float) -> tuple[int, int, float]:
    """经验 p 值（秩检验）：p = (#{null ≥ real} + 1) / (N + 1)。

    ⚠️ 为什么用秩而不是正态近似：N=20 太小，且零分布明显偏态
    （实测 max_net_ann 从 0.146 到 0.373，不是钟形）⇒ t/z 检验不适用。
    秩检验**不要求任何分布假设**，代价是分辨率被 N 限制在 1/(N+1)。
    """
    a = [x for x in null_vals if x is not None]
    ge = int(sum(1 for x in a if x >= real))
    return ge, len(a), (ge + 1) / (len(a) + 1)


def build_comparison(payload: dict, real_sources) -> dict | None:
    """把「置换分布」与若干真实运行并排，算出**不含惩罚项**的量上的经验 p。

    口径说明（这是本函数存在的全部理由）：
      - `score` **含** `−p·max(0, head_dev − ref)`，置换世界里 style 原子也被
        置换 ⇒ 惩罚≈无作用 ⇒ score 被系统性抬高 ⇒ **不可跨世界比较**。
        但它仍被列出，专门用来展示「两个口径会给出相反结论」。
      - `max_net_ann` / `median_net_ann` 取 `components.net_ann`，**不含惩罚**
        ⇒ 是判读应该依据的口径。
    """
    if not real_sources:
        return None
    rows = payload["reps"]

    def ncol(key):
        return [r.get(key) for r in rows]

    out = {"sources": [], "note": "null 的 net 列取 components.net_ann（中性化后）"}
    for src in real_sources:
        p = Path(src)
        if not p.exists():
            print(f"  ⚠️ --real-source 不存在，跳过：{p}")
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        cs = d.get("candidates") or []
        if not cs:
            print(f"  ⚠️ --real-source 无 candidates，跳过：{p}")
            continue
        # ---- 口径一致性守卫（2026-09-28 新增）-------------------------------
        # 「候选池」会直接改变 `max_net_ann` / `median_net_ann` 的量纲
        # （池子越大，取到的 max/中位越高）。若两侧口径不同，
        # 对照会**多出一个变量**，p 值看着合理却测错了东西。
        # 旧格式 JSON 没有这些字段 ⇒ 只能提示"无法校验"，不能装作没事。
        cur = payload.get("search_cfg", {})
        real_top = d.get("search_cfg") or {}
        # 真实格里这三个量的位置：新格式顶层有 candidate_pool_mode / elitism /
        # score_floor，search_cfg 里也有；旧格式两边都没有 ⇒ 置哨兵值。
        real_cal = {
            "candidate_pool": (d.get("candidate_pool_mode")
                               or real_top.get("candidate_pool")),
            "elitism": (d.get("elitism") if "elitism" in d
                        else real_top.get("elitism")),
            "score_floor": (d["score_floor"] if "score_floor" in d
                            else real_top.get("score_floor", "旧格式")),
        }
        mism = []
        for k, rv in real_cal.items():
            cv = cur.get(k, "旧口径")
            if rv is None or rv == "旧格式":
                mism.append(f"{k}: 真实格无该字段（旧格式）⇒ **无法校验**，"
                            f"本脚本按 {cv!r} 运行")
            elif rv != cv:
                mism.append(f"{k}: 真实={rv!r} vs 置换={cv!r}")
        if mism:
            print(f"  ⚠️ 口径一致性：{p.name}")
            for m in mism:
                print(f"     - {m}")
            print("     ⇒ 池口径不同会让 max/中位不可比，判读前必须先统一")
        neu = [c["components"]["net_ann"] for c in cs
               if isinstance(c.get("components"), dict)
               and c["components"].get("net_ann") is not None]
        raw = [c["raw"]["net_ann"] for c in cs
               if isinstance(c.get("raw"), dict)
               and c["raw"].get("net_ann") is not None]
        specs = [
            ("最佳 score（含惩罚 ⚠️不可比）", "best_score",
             max((c.get("score") or 0.0) for c in cs)),
            ("中性化净年化 max ★", "max_net_ann",
             (max(neu) if neu else None)),
            ("中性化净年化 中位 ★", "median_net_ann",
             (float(np.median(neu)) if neu else None)),
            # ⭐ 最干净的一行：不经中性化、不含惩罚。中性化档带同向偏置
            #    （见 row 里那段说明）⇒ 判读应以这一行为准。
            ("【最干净】原始净年化 中位 ★★", "median_raw_net_ann",
             (float(np.median(raw)) if raw else None)),
            ("【最干净】原始净年化 max ★★", "max_raw_net_ann",
             (max(raw) if raw else None)),
            ("候选条数（无区分力）", "n_candidates", float(len(cs))),
        ]
        crows = []
        for label, key, real in specs:
            if real is None:
                continue
            ge, n, pv = _rank_p(ncol(key), float(real))
            a = sorted(x for x in ncol(key) if x is not None)
            crows.append({"label": label, "key": key, "real": float(real),
                          "null_min": float(a[0]), "null_med": float(np.median(a)),
                          "null_max": float(a[-1]), "n_ge": ge, "n": n, "p": pv})
            print(f"    {label:26s} 真实 {float(real):9.4f} | 置换 "
                  f"[{a[0]:.4f}, {a[-1]:.4f}] | ≥真实 {ge}/{n} | 秩 p={pv:.4f}")
        out["sources"].append({
            "source": p.name, "n_candidates": len(cs),
            "real_raw_med": (float(np.median(raw)) if raw else None),
            "rows": crows, "n": len(rows),
        })
    return out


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
                         if args.max_head_dev and args.max_head_dev > 0
                         else None),
        "p_head_dev": (args.p_head_dev
                       if args.p_head_dev and args.p_head_dev > 0 else 0.0),
        "head_dev_ref": float(args.head_dev_ref or 0.0),
        "min_cs_dispersion": (args.min_cs_dispersion
                              if args.min_cs_dispersion > 0 else None),
        "min_raw_net_ann": args.min_raw_net_ann,
        # 候选表口径（见 parse_args 里那段"必须显式暴露"的说明）
        "candidate_pool": args.candidate_pool,
        "elitism": not args.no_elitism,
        "score_floor": args.score_floor,
    }

    print("=" * 66)
    print("表达式搜索 · 零假设对照（原子面板列置换）")
    print("=" * 66)
    print(f"  置换次数 {args.reps}；中性化 `{args.neutralize_set}`；"
          f"表达式 seed={args.seed}（与真实运行相同）")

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
    print(f"  交易日 {len(ret)} | 股票 {n_col} | 月末期 {len(fwd)} | "
          f"原子 {len(atoms)}")

    print(f"[2/3] 目标函数：" + describe_objective(cfg).replace("\n", "\n  "))

    rows = []
    for i in range(args.reps):
        ps = args.perm_seed_base + i
        prng = np.random.default_rng(ps)
        perm = prng.permutation(n_col)
        # ⚠️ 所有原子共用【同一个】置换：否则 ratio(total_mv, amount) 之类的
        # 复合表达式会变成「A股票的市值 / B股票的成交额」，语义被破坏 ——
        # 那样测的就不是「因子无预测力」，而是「表达式语义被搅乱」，两者不同。
        atoms_p = {k: permute_values(v, perm) for k, v in atoms.items()}
        t1 = time.time()
        res = run_search(atoms_p, fwd, dates, ind=ind, amount=amount,
                         cfg=cfg, verbose=False)
        cands = res.get("candidates") or []
        nets = [(c.get("components") or {}).get("net_ann") for c in cands]
        nets = [x for x in nets if x is not None]
        # ⚠️ 2026-09-28 新增：**原始档**（不经中性化，= H8 检查的那个量）。
        #    为什么必须一起记：2026-09-27 的双口径拆解（`run_null_rawcheck.py`）
        #    发现「中性化档」在置换世界**不是无操作**（Δ中位 +0.079~+0.118），
        #    且带**同向偏置**（真实 Δ +0.1242 vs 置换 +0.0828，高约 50%）
        #    ⇒ 中性化档的 0/20 要打折。**最干净的证据是不经中性化的原始档中位**：
        #      真实 0.1396 vs 置换 [0.0292, 0.0747]（1.87×）。
        #    把它做成本脚本的一等输出，以后一轮 20 reps 就同时得到两个口径，
        #    不必再单独跑一个脚本、也不必手工翻 JSON（翻错口径会得出相反结论）。
        raws = [(c.get("raw") or {}).get("net_ann") for c in cands]
        raws = [x for x in raws if x is not None]
        row = {
            "rep": i + 1, "perm_seed": ps,
            "n_evaluated": res.get("n_evaluated"),
            "n_passed": res.get("n_passed"),
            "n_candidates": len(cands),
            "best_score": (max(c["score"] for c in cands) if cands else None),
            "max_net_ann": (max(nets) if nets else None),
            "median_net_ann": (float(np.median(nets)) if nets else None),
            # 原始档（未经中性化）——中性化关闭时为恒等式（与上面两列相同）
            "max_raw_net_ann": (max(raws) if raws else None),
            "median_raw_net_ann": (float(np.median(raws)) if raws else None),
            "n_h6_rejected": res.get("n_h6_rejected"),
            "n_h7_rejected": res.get("n_h7_rejected"),
            "n_h8_rejected": res.get("n_h8_rejected"),
            "top_exprs": [c["expr"] for c in cands[:5]],
            "elapsed_s": round(time.time() - t1, 1),
        }
        rows.append(row)
        bs = f"{row['best_score']:.4f}" if row["best_score"] is not None else "—"
        mn = f"{row['max_net_ann']:.3f}" if row["max_net_ann"] is not None else "—"
        print(f"  rep{row['rep']}（perm seed {ps}）：评估 {row['n_evaluated']}，"
              f"通过 {row['n_passed']}，候选 {row['n_candidates']}，"
              f"最佳 score {bs}，最大净年化 {mn}"
              f"｜H6 拒 {row['n_h6_rejected']} / H7 拒 {row['n_h7_rejected']}"
              f"〔{row['elapsed_s']}s〕")

    print("[3/3] 落盘 ...")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    tag = f"_{args.tag}" if args.tag else ""
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "kind": "null_permutation",
        "audit_only": True,
        "neutralize_set": args.neutralize_set,
        "expr_seed": args.seed,
        "n_reps": args.reps,
        "data_window": {"start": str(ret.index[0]), "end": str(ret.index[-1]),
                        "n_trading_days": int(len(ret)), "n_stocks": int(n_col),
                        "n_month_periods": int(len(fwd))},
        "objective": describe_objective(cfg),
        # 用 get 回退到默认：cfg 只覆盖了几个键，
        # 直接 cfg[k] 会在遇到 elite / redundancy_thresh 等未覆盖键时 KeyError
        # （冒烟跑已实测踩到）。
        "search_cfg": {k: cfg.get(k, SEARCH_DEFAULTS[k]) for k in SEARCH_DEFAULTS},
        "objective_cfg": {k: cfg.get(k, DEFAULT_CFG[k]) for k in DEFAULT_CFG},
        "reps": rows,
        "total_elapsed_s": round(time.time() - t0, 1),
    }
    payload["comparison"] = build_comparison(payload, args.real_source)
    jp = OUT_DIR / f"nulldiscovery_{stamp}{tag}.json"
    jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2,
                             default=str), encoding="utf-8")
    mp = OUT_DIR / f"nulldiscovery_{stamp}{tag}.md"
    mp.write_text(render_md(payload), encoding="utf-8")
    print(f"  JSON -> {jp.relative_to(ROOT)}")
    print(f"  MD   -> {mp.relative_to(ROOT)}")
    print(f"总耗时 {time.time() - t0:.1f}s")
    return 0


def render_md(p: dict) -> str:
    L: list[str] = []
    L.append(f"# 表达式搜索 · 零假设对照 `{p['generated_at']}`\n")
    L.append("> **audit-only**：不进 score_v3 主分链。\n")
    L.append("## 这份报告在回答什么\n")
    L.append("搜索器评估了数百条表达式后保留了最好的十几条。"
             "问题是：**这十几条是真的，还是「从数百次抽样里挑最大」的产物？**\n")
    L.append("零模型：把**原子面板的股票标签随机置换**（所有原子共用同一置换），"
             "收益矩阵 / 流动性过滤 / 行业归属**全部保持原样**。"
             "于是每个原子的时间序列结构、边际分布、换手特征都不变，"
             "被破坏的只有「某只股票的因子值 ↔ 该股票的未来收益」这条链接。\n")
    L.append(f"- 中性化：`{p['neutralize_set']}`　表达式生成种子：`{p['expr_seed']}`"
             f"（**与真实运行相同**，故表达式序列逐位一致，唯一变量是数据）")
    dw = p["data_window"]
    L.append(f"- 数据窗口：{dw['start']} → {dw['end']}"
             f"（{dw['n_trading_days']} 交易日 / {dw['n_stocks']} 只 / "
             f"{dw['n_month_periods']} 个月末评估期）")
    L.append(f"- 置换 {p['n_reps']} 次\n")
    L.append("> ⚠️ **两列净年化的口径**：下面「最大/中位净年化」取的是候选的 "
             "`components.net_ann`，即**中性化之后**的净年化，"
             "**不是** `raw.net_ann`（H8 检查的那个原始档）。两者可以差一倍以上"
             "（真实生产格实测 0.3748 vs 0.2184）⇒ **与真实运行对照时"
             "必须用同一口径**，混用会得出相反结论。\n")
    L.append("## 各次置换的结果\n")
    L.append("| 置换 | 评估 | 通过硬约束 | 输出候选 | 最佳 score | "
             "最大净年化（中性化档） | 中位净年化（中性化档） | "
             "H6 拒 | H7 拒 | H8 拒 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in p["reps"]:
        def f(x, d=3):
            return "—" if x is None else (f"{float(x):.{d}f}")
        L.append(f"| {r['rep']} | {r['n_evaluated']} | {r['n_passed']} | "
                 f"{r['n_candidates']} | {f(r['best_score'],4)} | "
                 f"{f(r['max_net_ann'])} | {f(r.get('median_net_ann'))} | "
                 f"{r['n_h6_rejected']} | "
                 f"{r['n_h7_rejected']} | {r['n_h8_rejected']} |")
    L.append("")
    cmp_block = p.get("comparison")
    if cmp_block:
        L.append("## ⭐ 与真实运行的横向对照（本报告唯一合法用法）\n")
        for c in cmp_block.get("sources", []):
            L.append(f"### 对照源 `{c['source']}`（候选 {c['n_candidates']} 条）\n")
            L.append("| 量 | 真实 | 置换 min | 置换中位 | 置换 max | "
                     "置换中 ≥ 真实 | **经验 p** |")
            L.append("|---|---|---|---|---|---|---|")
            for row in c["rows"]:
                pstr = (f"**< {row['p']:.4f}**" if row["n_ge"] == 0
                        else f"{row['p']:.4f}")
                L.append(f"| {row['label']} | {row['real']:.4f} | "
                         f"{row['null_min']:.4f} | {row['null_med']:.4f} | "
                         f"{row['null_max']:.4f} | {row['n_ge']}/{row['n']} | "
                         f"{pstr} |")
            L.append("")
            L.append(f"> 经验 p = (置换中 ≥ 真实的条数 + 1) / (置换次数 + 1)，"
                     f"即真实值在「置换 ∪ {{真实}}」里的**秩**。"
                     f"{c['n']} 次置换下能分辨的最小 p = "
                     f"**{1/(c['n']+1):.4f}**（真实值排第一时取得）。\n")
    L.append("")
    L.append("## 各次置换留下的候选表达式（前 5 条）\n")
    for r in p["reps"]:
        L.append(f"- 置换 {r['rep']}：")
        for e in r["top_exprs"]:
            L.append(f"  - `{e}`")
    L.append("")
    L.append("## 读法（必读，否则会误用这张表）\n")
    L.append("1. **唯一的合法用法是横向对比**：把这里的数字与"
             "「同配置的真实运行」并排看。判断标准是"
             "**真实值是否显著超出这 N 次置换的分布**。"
             "单看置换值本身没有意义。"
             "（给了 `--real-source` 时本报告会自动出对照节。）")
    L.append("2. ⚠️⚠️ **`最佳 score` 在惩罚项开启后【不可】跨世界比较**。"
             "`score` 里含 `−p·max(0, head_dev − ref)`；置换面板下 style 原子"
             "也被置换 ⇒ 候选对真实风格的暴露关系被破坏 ⇒ **惩罚项≈无作用**，"
             "分数被**系统性抬高**。实测（生产配置 20 reps）："
             "真实最佳 score 0.43035 在置换分布里只排到中游（3/20 个置换更高，p≈0.19），"
             "而**同一批运行**的「中性化净年化中位」是 **0/20**（p<0.048）⇒ "
             "**两个口径给出相反结论**。⇒ 跨世界判读请用**不含惩罚项**的 "
             "`max_net_ann` / `median_net_ann`（= `components.net_ann`），"
             "或另跑一组 `--p-head-dev 0` 把惩罚隔离掉。")
    L.append(f"3. **置换 {p['n_reps']} 次 ⇒ 能分辨的最小 p = "
             f"{1 / (p['n_reps'] + 1):.4f}**（真实值排第一时取得）。"
             f"{'本次置换数足够做秩检验。' if p['n_reps'] >= 10 else '置换数偏少 ⇒ 只能给量级判断。'}"
             "真实值落在置换区间内 ⇒ 结论是「**与无预测力的世界无法区分**」；"
             "明显超出 ⇒ 才叫有信号，且仍须独立窗口/独立股票池复验。")
    L.append("4. 置换保留了个股的**边际分布与自相关**，"
             "故零模型的换手率与真实运行同量级、成本可比。"
             "但它**不保留**因子值之间的跨股票结构（例如行业聚集），"
             "故对「靠行业轮动赚钱」的候选，这个零模型会低估其运气成分。"
             "⚠️ 它还**不保留**「中性化子空间」的一致性：真实世界里中性化是往"
             "**真实风格**上投影，置换世界里是往**随机子空间**上投影 ⇒ "
             "若中性化这一步本身在两个世界作用不同，"
             "则 `components.net_ann` 的比较仍带偏差。"
             "自查法：另跑 `run_null_rawcheck.py` 同时记录 `raw.net_ann`，"
             "看「中性化 − 原始」这个差值在置换下是否≈0。")
    L.append("5. 表达式生成种子固定 ⇒ 生成序列与真实运行逐位相同。"
             "但 GA 的**选择路径**必然分叉（分数不同 ⇒ 精英不同 ⇒ 下一代替换不同），"
             "故两者是「同起点、不同轨迹」，不是严格的配对实验。")
    L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
