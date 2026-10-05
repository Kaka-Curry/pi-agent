#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_pool_caliber_ab.py — 候选表口径变更的 **A/B 对照验证**（audit-only）
======================================================================
2026-09-28 Kaka 授权执行三项口径变更（见 output/factor_discovery/README.md）：
  ① 候选池：末代即答案 → **全代取优**（`candidate_pool=all_generations`）
  ② 真正补上**精英保留**（`elitism=True`）
  ③ 分数下界 0.0 → **只标注不删除**（`score_floor=None`）

三项一起改，光看"新的候选表长什么样"无法回答「是哪一项造成的」。
故本脚本把变量**逐个隔离**，并额外锚定一条可复现性证据：

  A1  last_gen       + elitism=off + floor=0.0    ← **必须与 `_2111` 逐位一致**
  A2  last_gen       + elitism=off + floor=None   ← A2 vs A1 隔离「只标注不删」
  B   all_generations+ elitism=off + floor=None   ← B  vs A2 隔离「全代取优」
  C   all_generations+ elitism=on  + floor=None   ← C  vs B  隔离「精英保留」
                                                     （C = 新生产默认）

⭐ A1 是**最重要的那一臂**：它跑的是"新代码 + 旧口径开关"。若它不能逐位复现
   `_2111`（同配置同种子），说明本轮改动**有副作用**，后面 A2/B/C 的差异
   就不再能归因到口径上。这是"改口径先证明没改坏别的东西"的锚。

⚠️ 口径纪律（本仓反复踩过，故写进代码）：
  - 每一臂都显式传齐三个开关，**不依赖默认值** —— 默认值会随决策变动
    （09-27 一晚就变过两次），靠默认值的"对照"在下次改默认时会
    **静默变成同一格**（实测踩过：四格塌成一格）。
  - 比较臂间差异时只比**候选表达式集合**与**可加总的标量**，
    不比 `score` 的绝对值（含惩罚项，见 §5.5「躯干+惩罚」分解）。

用法：
    ./.venv/bin/python run_pool_caliber_ab.py            # 四臂全跑（约 15 分钟）
    ./.venv/bin/python run_pool_caliber_ab.py --arms A1,A2   # 只跑指定臂

audit-only：只写 output/factor_discovery/poolcaliber_*.{json,md}。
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

from pkg.discovery.objective import DEFAULT_CFG, describe as describe_objective  # noqa: E402
from pkg.discovery.search import SEARCH_DEFAULTS, run_search  # noqa: E402
from pkg.factor import atoms as A  # noqa: E402
from pkg.factor import panel as P  # noqa: E402

OUT_DIR = ROOT / "output" / "factor_discovery"

# 生产配置（与 `_2111` / 20 reps 零假设完全同参，唯一变量就是三个口径开关）
BASE_CFG = {
    "population": 80,
    "generations": 5,
    "keep_top": 15,
    "top_k": 10,
    "cost_one_way_bps": 15.0,
    "min_amount": 5e7,
    "neutralize_set": "core",
    "seed": 42,
    "max_head_dev": None,
    "p_head_dev": 1.0,
    "head_dev_ref": 0.0,
    "min_cs_dispersion": 1e-6,
    "min_raw_net_ann": 0.0,
}

# 四臂：每个开关都写成显式字面量，故意**不引用** SEARCH_DEFAULTS
ARMS: dict[str, dict] = {
    "A1": {"candidate_pool": "last_gen", "elitism": False, "score_floor": 0.0},
    "A2": {"candidate_pool": "last_gen", "elitism": False, "score_floor": None},
    "B": {"candidate_pool": "all_generations", "elitism": False, "score_floor": None},
    "C": {"candidate_pool": "all_generations", "elitism": True, "score_floor": None},
}
ARM_DOC = {
    "A1": "旧口径全开（last_gen + 无精英 + floor 0.0）—— 应与 `_2111` 逐位一致",
    "A2": "A1 只改「分数下界 → 只标注」",
    "B": "A2 只改「候选池 → 全代取优」",
    "C": "B 只改「精英保留 → 开」（**新生产默认**）",
}
ANCHOR = "discovery_20260927_2111.json"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="候选表口径 A/B 对照（audit-only）")
    ap.add_argument("--arms", type=str, default="A1,A2,B,C",
                    help="要跑的臂，逗号分隔")
    ap.add_argument("--tag", type=str, default="poolcaliber")
    ap.add_argument("--anchor", type=str, default=ANCHOR,
                    help="A1 要比对的锚报告（同配置同种子的旧运行）")
    return ap.parse_args(argv)


def _summ(res: dict, cfg: dict) -> dict:
    """从一次 run_search 抽可比较的标量 + 候选集合。

    ⚠️ 只抽**可加总/可集合比较**的量。`score` 含惩罚项，
       跨运行比较绝对值没有意义（惩罚项在不同头部分布下不同），
       故只报 max/中位用于"是否更高"的弱判断，并在报告里标注。
    """
    cands = res.get("candidates") or []
    raw = [(c.get("raw") or {}).get("net_ann") for c in cands]
    raw = [x for x in raw if x is not None]
    neu = [(c.get("components") or {}).get("net_ann") for c in cands]
    neu = [x for x in neu if x is not None]
    scores = [c["score"] for c in cands]
    return {
        "candidate_pool": cfg["candidate_pool"],
        "elitism": cfg["elitism"],
        "score_floor": cfg["score_floor"],
        "n_evaluated": res.get("n_evaluated"),
        "n_passed": res.get("n_passed"),
        "n_pool_all_gen": res.get("n_pool_all_gen"),
        "n_pool_last_gen": res.get("n_pool_last_gen"),
        "n_candidate_pool": res.get("n_candidate_pool"),
        "n_candidates": len(cands),
        "n_nonpos_skipped": res.get("n_nonpos_skipped"),
        "n_redundancy_skipped": res.get("n_redundancy_skipped"),
        "n_keep_top_truncated": res.get("n_keep_top_truncated"),
        "best_score": (max(scores) if scores else None),
        "median_score": (float(np.median(scores)) if scores else None),
        "n_score_nonpos": sum(1 for c in cands if c.get("score_positive") is False),
        "max_raw_net_ann": (max(raw) if raw else None),
        "median_raw_net_ann": (float(np.median(raw)) if raw else None),
        "max_net_ann": (max(neu) if neu else None),
        "median_net_ann": (float(np.median(neu)) if neu else None),
        "n_signal_raw": sum(1 for c in cands if c.get("signal_carrier") == "raw"),
        "n_signal_resid": sum(1 for c in cands
                              if c.get("signal_carrier") == "resid"),
        "gen_best": [g.get("best_score") for g in res.get("generations", [])],
        "gen_elite": [g.get("n_elite") for g in res.get("generations", [])],
        "gen_pool_all": [g.get("n_pool_all_gen") for g in res.get("generations", [])],
        "exprs": [c["expr"] for c in cands],
        # 逐条留档（便于事后复核任意一条的完整字段）
        "candidates": cands,
        "reject_reasons": res.get("reject_reasons"),
    }


def _cmp_anchor(arm: dict, anchor_path: Path) -> dict | None:
    if not anchor_path.exists():
        return None
    d = json.loads(anchor_path.read_text(encoding="utf-8"))
    a = [c["expr"] for c in d.get("candidates") or []]
    b = arm["exprs"]
    same = a == b
    return {
        "anchor": anchor_path.name,
        "anchor_n": len(a), "arm_n": len(b),
        "identical_order": same,
        "same_set": set(a) == set(b),
        "new_in_arm": sorted(set(b) - set(a)),
        "missing_in_arm": sorted(set(a) - set(b)),
        "anchor_best": max((c.get("score") or 0.0)
                           for c in d.get("candidates") or []) or None,
    }


def _diff(prev: dict, cur: dict) -> dict:
    """两臂的集合差 + 标量差（用来把一个开关的后果说清楚）。"""
    a, b = set(prev["exprs"]), set(cur["exprs"])
    return {
        "changed_switch": {k: (prev[k], cur[k])
                           for k in ("candidate_pool", "elitism", "score_floor")
                           if prev[k] != cur[k]},
        "n_candidates": (prev["n_candidates"], cur["n_candidates"]),
        "n_candidate_pool": (prev["n_candidate_pool"], cur["n_candidate_pool"]),
        "best_score": (prev["best_score"], cur["best_score"]),
        "median_raw_net_ann": (prev["median_raw_net_ann"],
                               cur["median_raw_net_ann"]),
        "overlap": len(a & b),
        "only_in_prev": sorted(a - b),
        "only_in_cur": sorted(b - a),
    }


def main(argv=None) -> int:
    args = parse_args(argv)
    want = [x.strip() for x in args.arms.split(",") if x.strip()]
    unknown = [x for x in want if x not in ARMS]
    if unknown:
        raise SystemExit(f"未知臂：{unknown}；可选 {sorted(ARMS)}")
    t0 = time.time()

    print("=" * 74)
    print("候选表口径 A/B 对照（audit-only，不改任何生产文件）")
    print("=" * 74)
    for k in want:
        print(f"  {k}: {ARM_DOC[k]}")
        print(f"      {ARMS[k]}")

    print("\n[1/3] 载入数据 ...")
    ret = P.load_returns()
    dates = P.month_end_dates(ret)
    fwd = P.forward_returns(ret, dates)
    atoms, ind = A.load_atom_panel(start=ret.index[0], end=ret.index[-1])
    atoms = P.align_to(atoms, ret)
    if ind is not None:
        ind = ind.reindex(index=ret.index, columns=ret.columns)
    amount = atoms.get("amount")
    print(f"  交易日 {len(ret)}（{ret.index[0]} -> {ret.index[-1]}）| "
          f"股票 {ret.shape[1]} | 月末期 {len(fwd)} | 原子 {len(atoms)}")

    print("\n[2/3] 逐臂搜索 ...")
    out: dict[str, dict] = {}
    for k in want:
        cfg = {**DEFAULT_CFG, **SEARCH_DEFAULTS, **BASE_CFG, **ARMS[k]}
        t1 = time.time()
        res = run_search(atoms, fwd, dates, ind=ind, amount=amount,
                         cfg=cfg, verbose=False)
        s = _summ(res, cfg)
        s["elapsed_s"] = round(time.time() - t1, 1)
        out[k] = s
        print(f"  【{k}】候选池 {s['n_candidate_pool']}（全代 {s['n_pool_all_gen']} / "
              f"末代 {s['n_pool_last_gen']}）⇒ 候选 {s['n_candidates']} 条；"
              f"最佳 score {s['best_score']}；原始档中位 "
              f"{s['median_raw_net_ann']}；负分 {s['n_score_nonpos']} 条"
              f"〔{s['elapsed_s']}s〕")
        if s["candidate_pool"] == "last_gen":
            # 末代口径下 n_candidate_pool 必须等于 n_pool_last_gen，否则口径没接上
            assert s["n_candidate_pool"] == s["n_pool_last_gen"], \
                f"{k}: last_gen 模式下池 != 末代通过数（{s['n_candidate_pool']} vs {s['n_pool_last_gen']}）"
        else:
            assert s["n_candidate_pool"] == s["n_pool_all_gen"], \
                f"{k}: all_generations 模式下池 != 全代通过数"

    print("\n[3/3] 对照与落盘 ...")
    anchor = OUT_DIR / args.anchor
    comparisons = {}
    chain = [(a, b) for a, b in zip(want, want[1:])]
    for a, b in chain:
        comparisons[f"{a}→{b}"] = _diff(out[a], out[b])
    if "A1" in out:
        comparisons["A1_vs_anchor"] = _cmp_anchor(out["A1"], anchor)

    # 单调性（精英保留的可观测后果）
    mono = {}
    for k, s in out.items():
        bs = [x for x in s["gen_best"] if x is not None]
        mono[k] = {
            "gen_best": s["gen_best"],
            "monotone": all(y >= x - 1e-9 for x, y in zip(bs, bs[1:])),
            "elitism": s["elitism"],
        }

    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "kind": "pool_caliber_ab", "audit_only": True,
        "tag": args.tag,
        "base_cfg": BASE_CFG,
        "objective": describe_objective({**DEFAULT_CFG, **SEARCH_DEFAULTS,
                                         **BASE_CFG, **ARMS[want[0]]}),
        "arms": {k: ARMS[k] for k in want},
        "arm_doc": {k: ARM_DOC[k] for k in want},
        "results": out,
        "comparisons": comparisons,
        "monotonicity": mono,
        "total_elapsed_s": round(time.time() - t0, 1),
    }
    jp = OUT_DIR / f"poolcaliber_{stamp}_{args.tag}.json"
    jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str),
                  encoding="utf-8")
    mp = OUT_DIR / f"poolcaliber_{stamp}_{args.tag}.md"
    mp.write_text(render_md(payload), encoding="utf-8")
    print(f"  JSON -> {jp.relative_to(ROOT)}")
    print(f"  MD   -> {mp.relative_to(ROOT)}")
    print(f"总耗时 {payload['total_elapsed_s']}s")
    return 0


def render_md(p: dict) -> str:
    L: list[str] = []
    L.append(f"# 候选表口径 A/B 对照 `{p['generated_at']}`\n")
    L.append("> **audit-only**：本产物不进 score_v3 主分链。\n")
    L.append("## 四臂设计（变量逐个隔离）\n")
    L.append("| 臂 | 候选池 | 精英保留 | 分数下界 | 说明 |")
    L.append("|---|---|---|---|---|")
    for k in p["arms"]:
        a = p["arms"][k]
        fl = "None（只标注）" if a["score_floor"] is None else f"{a['score_floor']:g}"
        L.append(f"| **{k}** | `{a['candidate_pool']}` | "
                 f"{'开' if a['elitism'] else '关'} | {fl} | {p['arm_doc'][k]} |")
    L.append("")
    L.append("## 各臂结果\n")
    L.append("| 臂 | 候选池 | 全代通过 | 末代通过 | 候选 | 最佳score | "
             "原始档中位 | 中性化档中位 | 负分条数 | 耗时s |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for k, s in p["results"].items():
        L.append(
            f"| {k} | {s['n_candidate_pool']} | {s['n_pool_all_gen']} | "
            f"{s['n_pool_last_gen']} | {s['n_candidates']} | {s['best_score']} | "
            f"{_p(s['median_raw_net_ann'])} | {_p(s['median_net_ann'])} | "
            f"{s['n_score_nonpos']} | {s['elapsed_s']} |")
    L.append("")
    L.append("⚠️ `最佳score` 含头部暴露惩罚项，**跨臂比较只有弱意义**"
             "（惩罚项吃掉的量随头部分布不同）。要判读请用"
             "**候选集合的重叠**与**原始档中位**两个量。\n")

    L.append("## 逐变量差异（相邻两臂只差一个开关）\n")
    for label, d in p["comparisons"].items():
        if label == "A1_vs_anchor":
            continue
        sw = "、".join(f"`{k}` {a} → {b}" for k, (a, b) in
                       d["changed_switch"].items()) or "（无开关变化）"
        L.append(f"### {label}\n")
        L.append(f"- **变化的开关**：{sw}")
        L.append(f"- 候选池 {d['n_candidate_pool'][0]} → {d['n_candidate_pool'][1]}；"
                 f"候选 {d['n_candidates'][0]} → {d['n_candidates'][1]}；"
                 f"原始档中位 {_p(d['median_raw_net_ann'][0])} → "
                 f"{_p(d['median_raw_net_ann'][1])}")
        L.append(f"- 候选集合重叠 **{d['overlap']}** 条；"
                 f"新增 {len(d['only_in_cur'])} 条；消失 {len(d['only_in_prev'])} 条")
        if d["only_in_cur"]:
            L.append(f"- 新增：`{'`、`'.join(d['only_in_cur'][:6])}`"
                     + ("…" if len(d["only_in_cur"]) > 6 else ""))
        if d["only_in_prev"]:
            L.append(f"- 消失：`{'`、`'.join(d['only_in_prev'][:6])}`"
                     + ("…" if len(d["only_in_prev"]) > 6 else ""))
        L.append("")

    L.append("## 可复现性锚：A1 vs 锚报告\n")
    a = p["comparisons"].get("A1_vs_anchor")
    if not a:
        L.append(f"锚报告 `{p.get('anchor', '')}` 不存在 ⇒ 未做逐位比对。"
                 f"**这是本轮证据链的缺口**：没有它就无法区分"
                 f"「A2/B/C 的差异来自口径」与「来自本轮代码改动」。")
    else:
        L.append(f"- 锚 = `{a['anchor']}`；候选 {a['anchor_n']} 条 vs A1 {a['arm_n']} 条")
        L.append(f"- **表达式序列逐位一致：{'✅ 是' if a['identical_order'] else '❌ 否'}**"
                 f"（集合一致：{'是' if a['same_set'] else '否'}）")
        if not a["same_set"]:
            L.append(f"- A1 独有：`{'`、`'.join(a['new_in_arm'][:5])}`")
            L.append(f"- 锚独有：`{'`、`'.join(a['missing_in_arm'][:5])}`")
        L.append("- 意义：A1 跑的是「新代码 + 旧口径开关」。逐位一致 ⇒ "
                 "本轮改动**在旧口径下无副作用**，后续差异才能归因到口径；"
                 "不一致 ⇒ 代码改动本身改变了搜索轨迹，**必须先查清**。")
    L.append("")

    L.append("## 精英保留：各代最佳是否单调不减\n")
    L.append("| 臂 | 精英保留 | 各代最佳 | 单调 |")
    L.append("|---|---|---|---|")
    for k, m in p["monotonicity"].items():
        L.append(f"| {k} | {'开' if m['elitism'] else '关'} | `{m['gen_best']}` | "
                 f"{'✅ 是' if m['monotone'] else '—（未开启时不保证）'} |")
    L.append("")
    L.append("- 判据：精英被**原样**复制进下一代 ⇒ 各代最佳必然单调不减。"
             "这是「精英没丢」的唯一可观测后果，也是 §7.9「历史代高分缺席」"
             "的根因是否被修好的直接证据。")
    L.append("")
    L.append("## 复算入口\n")
    L.append("```bash")
    L.append("./.venv/bin/python run_pool_caliber_ab.py --arms A1,A2,B,C")
    L.append("```")
    L.append("")
    return "\n".join(L)


def _p(x) -> str:
    if x is None:
        return "—"
    try:
        return f"{float(x) * 100:.1f}%"
    except (TypeError, ValueError):
        return str(x)


if __name__ == "__main__":
    raise SystemExit(main())
