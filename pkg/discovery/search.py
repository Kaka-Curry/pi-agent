#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/discovery/search.py — 表达式进化搜索
=======================================
流程：种子+随机初始化 → 评估(硬约束+打分) → 精英保留 → 交叉/变异 → 迭代
      → 最终按「相关性去冗余」筛出彼此正交的候选集合

工程约束（踩过的坑，勿改）：
  1. 编译缓存必须限容。一个日频宽表 DataFrame 约 5733×1147 float32 ≈ 26MB，
     若把数百个候选的编译结果都留下，内存会迅速上 GB 甚至 OOM。
     故用 ExprCache（LRU + 上限），默认 20。
  2. 原子表常驻（数量少、复用率最高），不进缓存。
  3. 单项表达式编译失败不抛异常，直接跳过（搜索空间里有大量非法组合）。
  4. 去冗余用因子值相关性，不是表达式字符串——结构不同但数值等价的表达式
     必须被识别为重复，否则「Top10」会全是同一个因子的变体。

audit-only：本模块不写任何生产文件，产物由 CLI 落到 output/factor_discovery/。
"""
from __future__ import annotations

from collections import OrderedDict

import numpy as np
import pandas as pd

from ..factor import evaluate as E
from ..factor import style as S
from ..discovery.expression import (
    MAX_NODES, WINDOWS, compile_expr, crossover, mutate, random_expr,
    seed_expressions, to_key, to_str, validate,
)
from .objective import DEFAULT_CFG, score_candidate

SEARCH_DEFAULTS: dict = {
    "population": 60,          # 每代评估的表达式数
    "generations": 4,
    "elite": 10,               # 每代直接保留的精英数
    "max_nodes": MAX_NODES,
    "cache_size": 20,          # 编译缓存上限（见模块顶部约束 1）
    "redundancy_thresh": 0.85,  # 与已入选的最大秩相关超过此值即判重复
    "keep_top": 15,            # 最终输出的正交候选数
    "seed": 42,
    # ---- 候选表口径（2026-09-28 Kaka 定案：全代取优）-----------------------
    # "all_generations"（默认，生产）：候选池 = 跨代累积的【全部】通过者，
    #     按 score 降序去冗余。历史代的高分不再因为"没被留到下一代"而缺席。
    # "last_gen"（对照用）：恢复旧口径，候选池 = 最后一代的通过者。
    #
    # ⚠️ 为什么改（不是洁癖，是实证）：`_2055` 实测漏掉了全代第 2 名
    #    `ts_sum(cs_demean(ts_max(ts_sum(log_amount,120),120)),120)`（0.35077）
    #    ——它是 gen3 的最佳，却因为没进 gen4 而不在候选表里。
    #    叠加 2026-09-27 零假设 20 reps 的结论——真实数据的优势在【整表/中位】
    #    而不在【最佳一条】（`原始档 max` 真实值落在置换区间内部，2/3 ≥ 真实；
    #    分离只出现在中位数上）——「表里少几条」的代价比原先估计的更大：
    #    **表本身就是价值的载体，只取 Top1 吃不到这份优势。**
    "candidate_pool": "all_generations",
    # 候选表分数下界。None = **不筛，只标注**（默认，2026-09-28 定案）。
    # 传 0.0 恢复旧行为（score <= 0 不进表）。
    #
    # ⚠️ 为什么默认 None（与 09-27 晚的决定相反，这里记录推翻过程）：
    #    09-27 晚新增 `score > 0` 门槛，理由是被删的 6 条"两个维度同时更差"。
    #    但当天就把这条张力写进了报告（§7.11）：H6 改连续惩罚的**全部理由**
    #    是「不再淘汰任何人，只改排序」，而这条门槛在分数层面重新引入了拒绝，
    #    等价于一条 `dev ≈ 0.36~0.38` 的**隐性暴露上限**——
    #    形式与刚被否决的"阈值型暴露上限"不同，后果部分重叠。
    #    既然被删的 6 条在原始终端收益上就已落后一半，**排序本身已把它们压到末尾**
    #    ⇒ 硬删的边际信息为 0，而它带来的口径张力是实打实的。
    #    ⇒ 改为「进表 + 打 `score_positive` 标记」：信息不丢，性质一致。
    "score_floor": None,
    # 精英保留：把本代精英【原样】复制进下一代（经典 GA elitism）。
    # ⚠️ 09-27 版只把 elites 当父本（用于 crossover/mutate），自身不进 nxt ——
    #    这正是 §7.9 那个"历史代高分缺席"的根因。
    # 开启后的可验证性质：gen_log 的 best_score **单调不减**
    # （精英被原样带下去 ⇒ 下一代最佳 ≥ 本代最佳）。
    "elitism": True,
    # ---- 风格中性化（core / full / none，见 style.NEUTRALIZE_SETS）
    # 默认 core。作用范围必须是【整个搜索过程】，不是只在最终报告里标注：
    # 只标注不中性化，搜索器照样会把市值/股本族刷到榜首（已实证）。
    "neutralize_set": "core",
}


class ExprCache:
    """有界编译缓存（LRU）。DataFrame 很占内存，必须限容。"""

    def __init__(self, maxsize: int = 20):
        self.maxsize = max(1, int(maxsize))
        self._d: OrderedDict = OrderedDict()

    def get(self, key):
        v = self._d.get(key)
        if v is not None:
            self._d.move_to_end(key)
        return v

    def __setitem__(self, key, value):
        self._d[key] = value
        self._d.move_to_end(key)
        while len(self._d) > self.maxsize:
            self._d.popitem(last=False)

    def __len__(self):
        return len(self._d)


def _head_top_n(exposure: dict | None, n: int = 3) -> list[dict]:
    """
    头部暴露里偏离 0.5 最大的前 n 个风格（分档列用）。

    为什么单独做一列而不是只给 max_style：生产格 8 条候选的头部暴露是
    ILLIQ 0.683 / SIZE 0.680 / MOM20 0.323 —— 只看第一名会看不出
    "这笔钱同时压在两个风格上"。数量级信息必须能一眼看到。
    """
    if not exposure:
        return []
    items = sorted(exposure.items(), key=lambda kv: -abs(float(kv[1]) - 0.5))[:n]
    return [{"style": k, "pct": round(float(v), 3),
             "dev": round(abs(float(v) - 0.5), 3)} for k, v in items]


def _signal_carrier(raw_ic, resid_ic) -> str:
    """
    汇总标签：这条候选的【截面信号】落在哪一侧。

    raw  ：原始因子的 rankIC > 0 ⇒ 信号由原始因子承载（H8 想表达的读法）
    resid：原始 rankIC <= 0 而中性化后 > 0 ⇒ **信号只在残差里**
           （这正是 §7.12 的核心事实：7/8 条候选属此类）
    none ：两侧都 <= 0 ⇒ 没有截面信号，收益来自 TopK 尾部/风格溢价
           （不是"无效"，但**不是**"原始因子有 alpha"）

    ⚠️ 判据用 rankIC 而不是净年化，因为两者不同源：净年化是 TopK 尾部口径，
       rankIC 是全截面（尾部的 0.2% 在秩相关里几乎不可见），
       一个候选可以"净年化很高而 rankIC ≈ 0"——那恰恰是风格溢价的特征。
    """
    if raw_ic is None and resid_ic is None:
        return "unknown"
    if raw_ic is not None and float(raw_ic) > 0:
        return "raw"
    if resid_ic is not None and float(resid_ic) > 0:
        return "resid"
    return "none"


def _count_rejects(evaluated: dict) -> dict:
    """
    按【唯一表达式】统计各约束的拒绝条数。

    注意与 run_search 内的 reject_counter 的区别：后者逐代累加同一表达式，
    用于看「拒绝消息在搜索过程中被打印了多少次」，不适合回答
    「这道约束拦掉了多少条候选」。报告里的 reject_reasons 用本函数。
    """
    out: dict[str, int] = {}
    for r in evaluated.values():
        for why in (r.get("rejects") or []):
            tag = str(why).split()[0] if why else "其他"
            out[tag] = out.get(tag, 0) + 1
    return out


# ================================================================ 评估单条
def _snapshot(ev: dict) -> dict:
    """从评估结果抽关键绩效（用于「中性化前 vs 后」对照）。"""
    lon = ev.get("long_only_net") or {}
    ic = ev.get("ic") or {}
    return {
        "net_ann": lon.get("net_ann_ret"),
        "calmar": lon.get("net_Calmar"),
        "win_rate": lon.get("win_rate_monthly"),
        "turnover": lon.get("mean_turnover"),
        "ICIR": ic.get("ICIR"),
        "rankIC_mean": ic.get("rankIC_mean"),
    }


def _eval_expr(expr, atoms, fwd, dates, ind, amount, cfg, cache,
               neutralizer=None, head_mon=None) -> dict:
    fac = compile_expr(expr, atoms, ind, cache)
    if fac is None:
        return {"passed": False, "score": None,
                "rejects": ["编译失败/无有效值"], "components": {},
                "diagnostics": {}}

    facm_raw = E.monthly_slice(fac, dates)
    # H7 的输入必须在【中性化之前】算，且必须在 evaluate 之外算。
    # 理由（实测，见 evaluate.cross_section_dispersion 的 ⚠️）：
    # 中性化在 rank 空间做，而 rank 会抹掉量级信息——1±1e-12 的浮点噪声
    # 经 rank 后是一组完整的 0..1 排列，与真因子无法区分。
    # 实测常量矩阵中性化后的区分度从 1e-13 变成 0.537。
    # ⇒ 若沿用「H6 那样在中性化后算」，H7 会恰好放过它该拦的那一类。
    cs_disp = E.cross_section_dispersion(facm_raw)

    facm = facm_raw
    nz = None
    if neutralizer is not None:
        facm, nz = neutralizer.residualize(facm_raw)

    ev = E.evaluate_monthly(facm, fwd, cfg, amount)
    # H6 必须在【被打分的那个因子】上算 —— 即中性化【之后】的 facm。
    # 若在中性化前算，风格代理会被中性化洗掉后放行，H6 就失去意义。
    if head_mon is not None:
        ev["head_exposure"] = head_mon.expose(facm, k=int(cfg["top_k"]))
    # H7 覆盖回原始截面的值（与 H6 方向相反，见上面的说明）
    ev["cs_dispersion"] = cs_disp
    # H8（可选，默认关闭）：需要【中性化前】的 TopK 净年化。
    # 只有开了 H8 才算：它是一次额外的 TopK 扫描，不开就是纯浪费。
    if cfg.get("min_raw_net_ann") is not None:
        if neutralizer is None:
            # 中性化关闭时原始截面 == 被打分截面，直接复用已算好的结果。
            # 这不是节省，是【恒等式】——而且必须写在代码里让人看见，
            # 否则会误以为 none 路径的 H8 也做了独立计算，
            # 进而误以为「none 路径的 H8 结果」是一条独立证据。
            ev["raw_long_only_net"] = ev.get("long_only_net")
        else:
            ev["raw_long_only_net"] = {"net_ann_ret": E.topk_net_ann(
                facm_raw, fwd, k=int(cfg["top_k"]),
                cost_one_way_bps=float(cfg["cost_one_way_bps"]),
                amount=amount, min_amount=cfg.get("min_amount"))}
    r = score_candidate(ev, expr, cfg)
    r["n_periods"] = (ev.get("ic") or {}).get("n_periods")
    r["breakeven_cost_one_way_bps"] = ev.get("breakeven_cost_one_way_bps")
    r["neutralize_diag"] = nz
    r["head_exposure"] = ev.get("head_exposure")
    return r


# ================================================================ 初始种群
def _init_population(rng, atom_names, pop_size, max_nodes) -> list:
    pop: list = []
    seen: set[str] = set()

    def push(e):
        ok, _ = validate(e, atom_names, max_nodes)
        if not ok:
            return
        k = to_key(e)
        if k in seen:
            return
        seen.add(k)
        pop.append(e)

    for e in seed_expressions(atom_names):
        push(e)
    guard = 0
    while len(pop) < pop_size and guard < pop_size * 60:
        guard += 1
        d = int(rng.integers(1, 4))
        push(random_expr(rng, atom_names, depth=d, max_nodes=max_nodes))
    return pop


# ================================================================ 主搜索
def run_search(atoms: dict[str, pd.DataFrame], fwd: pd.DataFrame,
               dates: list[str], ind: pd.DataFrame | None = None,
               amount: pd.DataFrame | None = None,
               cfg: dict | None = None, verbose: bool = True) -> dict:
    cfg = {**DEFAULT_CFG, **SEARCH_DEFAULTS, **(cfg or {})}
    rng = np.random.default_rng(int(cfg["seed"]))
    atom_names = sorted(atoms)
    max_nodes = int(cfg["max_nodes"])

    cache = ExprCache(int(cfg["cache_size"]))
    evaluated: dict[str, dict] = {}
    # key → 表达式树。报告里要同时给 to_str 与 to_key 两种序列化，
    # 而 evaluated 的结果 dict 里只有绩效、没有树，故在此单独留一份。
    expr_trees: dict[str, tuple] = {}
    reject_counter: dict[str, int] = {}
    gen_log: list[dict] = []

    # 风格基准必须【在搜索开始前】建好并参与每个候选的评估，否则搜索器看不见
    # 自己正在重新发现市值/股本（第一轮实证：只做最终标注，榜首仍被占满）。
    all_benches = S.build_benchmarks(atoms, ind, dates)
    nz_set = str(cfg.get("neutralize_set") or "none")
    if nz_set != "none" and nz_set not in S.NEUTRALIZE_SETS:
        raise ValueError(
            f"未知 neutralize_set={nz_set!r}；可选 {sorted(S.NEUTRALIZE_SETS)}")
    nz_benches = S.select_benchmarks(all_benches, S.NEUTRALIZE_SETS.get(nz_set))
    if nz_set != "none" and not nz_benches:
        raise ValueError("中性化基准集为空——风格基准构造失败，"
                         "不能静默退化为「未中性化」运行")
    neutralizer = S.StyleNeutralizer(nz_benches) if nz_benches else None
    # H6 用的头部暴露监视器。基准取【全部】all_benches（不是 nz_benches）：
    # 中性化只针对「纯风险暴露」族，但 H6 要检查的是「TopK 有没有偏向任何已知风格」，
    # 包括未参与中性化的 MOM20 / VOL20。两者范围不同是刻意的。
    head_mon = S.HeadExposureMonitor(all_benches)
    if verbose:
        tag = (f"{nz_set}: {sorted(nz_benches)}" if nz_benches else "关闭")
        print(f"[discovery] 风格中性化 = {tag}；"
              f"H6 头部暴露阈值 = {cfg.get('max_head_dev')}；"
              f"H7 区分度下限 = {cfg.get('min_cs_dispersion')}；"
              f"H8 中性化前净年化下限 = {cfg.get('min_raw_net_ann')}"
              f"（基准 {len(all_benches)} 个）")

    population = _init_population(rng, atom_names, int(cfg["population"]),
                                  max_nodes)
    if verbose:
        print(f"[discovery] 初始种群 {len(population)} 条"
              f"（原子 {len(atom_names)} 个）")

    scored: list[tuple[float, tuple, dict]] = []
    # 跨代累积的通过者（候选池 = 它的一个子集，见 candidate_pool 口径）。
    # key = to_key ⇒ 同一表达式跨代重复只留一条；score 对给定表达式是确定的，
    # 故 setdefault（保留首次出现）与"取最大"等价，但 setdefault 更省。
    passed_all: dict[str, tuple[float, tuple, dict]] = {}

    for gen in range(int(cfg["generations"])):
        scored = []
        for expr in population:
            key = to_key(expr)
            if key not in evaluated:
                evaluated[key] = _eval_expr(expr, atoms, fwd, dates, ind,
                                            amount, cfg, cache, neutralizer,
                                            head_mon)
                expr_trees[key] = expr
            r = evaluated[key]
            if r.get("passed"):
                scored.append((float(r["score"]), expr, r))
            else:
                for why in r.get("rejects", []):
                    tag = why.split()[0] if why else "其他"
                    reject_counter[tag] = reject_counter.get(tag, 0) + 1
        scored.sort(key=lambda x: -x[0])
        for sc_, ex_, r_ in scored:
            passed_all.setdefault(to_key(ex_), (sc_, ex_, r_))

        # 精英先算出来：既要进 gen_log（可验证"精英确实被带下去了"），
        # 又要用于繁殖（elitism 开启时原样复制进下一代）。
        elites = [e for _, e, _ in scored[:int(cfg["elite"])]]
        if not elites:
            elites = population[:max(2, int(cfg["elite"]))]

        best = scored[0][0] if scored else None
        # `n_elite` 只在**真的发生了繁殖**时才有意义（最后一代不繁殖 ⇒ None）。
        # ⚠️ 若在最后一代也报一个数字，读者会以为"有 10 条精英被带到下一代"，
        #    而最后一代根本没有下一代 —— 这类"报了个形式上正确但语义为空的值"
        #    正是本仓反复出现的缺陷形态，故显式置 None。
        is_last_gen = gen == int(cfg["generations"]) - 1
        gen_log.append({"gen": gen + 1, "evaluated": len(population),
                        "passed": len(scored), "best_score": best,
                        "n_elite": (None if is_last_gen else len(elites)),
                        "n_pool_all_gen": len(passed_all)})
        if verbose:
            bs = f"{best:.4f}" if best is not None else "无"
            print(f"[discovery] 第 {gen + 1}/{cfg['generations']} 代："
                  f"评估 {len(population)}，通过 {len(scored)}，最佳 score={bs}"
                  f"（全代累积通过 {len(passed_all)}）")

        if is_last_gen:
            break

        # ---- 繁殖下一代
        nxt: list = []
        seen_keys: set[str] = set()
        if cfg.get("elitism"):
            # 精英保留：**原样**复制进下一代（不是只当父本）。
            # 没有这一步，gen N 的高分因子会因为"运气不好没被交叉/变异选中"
            # 而在 gen N+1 消失 —— §7.9 的 0.35077 就是这样缺席的。
            for e in elites:
                k = to_key(e)
                if k in seen_keys:
                    continue
                seen_keys.add(k)
                nxt.append(e)
        guard = 0
        while len(nxt) < int(cfg["population"]) and guard < int(cfg["population"]) * 40:
            guard += 1
            roll = rng.random()
            if roll < 0.45 and len(elites) >= 2:
                a = elites[int(rng.integers(len(elites)))]
                b = elites[int(rng.integers(len(elites)))]
                child = crossover(a, b, rng, max_nodes)
            elif roll < 0.8 and elites:
                a = elites[int(rng.integers(len(elites)))]
                child = mutate(a, rng, atom_names, max_nodes)
            else:
                child = random_expr(rng, atom_names,
                                    depth=int(rng.integers(1, 4)),
                                    max_nodes=max_nodes)
            ok, _ = validate(child, atom_names, max_nodes)
            if not ok:
                continue
            k = to_key(child)
            if k in seen_keys:
                continue
            seen_keys.add(k)
            nxt.append(child)
        population = nxt

    # ---- 最终：相关性去冗余 + 风格暴露标注（中性化前/后各一次）
    # 去冗余必须在【中性化后】的因子值上做：两个候选中性化前可能都是市值代理
    # （互相相关 0.6~0.7 躲过阈值），中性化后若残差相同，它们就是同一个信息源。
    #
    # ⚠️ 候选池的口径（2026-09-28 定案，改这一处会改变候选表内容）：
    #    旧口径 = `scored`（**最后一代**的通过者）。后果：历史代的高分因子
    #    只要没被留到下一代，就整条缺席——`_2055` 实测漏掉全代第 2 名
    #    `ts_sum(cs_demean(ts_max(ts_sum(log_amount,120),120)),120)` = 0.35077。
    #    现口径 = `passed_all`（**跨代累积**的全部通过者）⇒ 候选池 ⊇ 旧口径。
    #    这与 2026-09-27 零假设 20 reps 的结论同向：真实数据的优势在
    #    **整表/中位**而不是**最佳一条**（`原始档 max` 真实值落在置换区间内部，
    #    `原始档 中位` 才是 1.87× 的分离）⇒ 表本身就是价值的载体。
    pool_mode = str(cfg.get("candidate_pool") or "all_generations")
    if pool_mode == "last_gen":
        pool: list = list(scored)
    else:
        pool = sorted(passed_all.values(), key=lambda x: -x[0])
    # 分数下界：None ⇒ 不筛，只打 `score_positive` 标记（默认）。
    floor = cfg.get("score_floor")
    floor = None if floor is None else float(floor)

    selected_facs: dict[str, pd.DataFrame] = {}
    keep: list[dict] = []
    n_nonpos_skipped = 0
    n_redundancy_skipped = 0
    n_compile_failed = 0
    n_keep_top_truncated = 0
    for sc, expr, r in pool:
        # ⚠️ 分数下界（`score_floor`）：**默认 None = 不筛，只标注**。
        # 2026-09-27 晚曾把它设成 0.0（负分不进表），当晚就把这条张力写进了
        # 报告 §7.11 并交回裁决；2026-09-28 Kaka 授权按建议执行 ⇒ 改为默认不筛。
        #
        # 改回"只标注"的理由（实测，不是偏好）：
        #   `_2055` 被拿掉的 6 条在**两个维度上同时更差**——原始净年化中位
        #   +7.0% vs 留下组 +14.0%（一半），dev 中位 0.361 vs 0.267；
        #   而 `scored`/`pool` 已按 score 降序 ⇒ 它们**本来就排在末尾**。
        #   ⇒ 硬删的边际信息为 0，但它等价于一条 `dev ≈ 0.36~0.38` 的
        #     **隐性暴露上限**，与"H6 惩罚项只排序、不拒绝"的初衷直接冲突。
        #   ⇒ 结论：由排序表达"综合价值低"，由标记（`score_positive=False`）
        #     表达"这条扣完惩罚是负的"，两者都保留，且都不隐藏信息。
        if floor is not None and float(sc) <= floor:
            n_nonpos_skipped += 1
            continue
        fac = compile_expr(expr, atoms, ind, cache)
        if fac is None:
            n_compile_failed += 1
            continue
        facm_raw = E.monthly_slice(fac, dates)
        facm = facm_raw
        if neutralizer is not None:
            facm, _ = neutralizer.residualize(facm_raw)

        red = E.redundancy_vs(facm, selected_facs)
        if red["max_corr"] and red["max_corr"] > float(cfg["redundancy_thresh"]):
            n_redundancy_skipped += 1
            continue

        name = to_str(expr)
        rec = {
            "rank": len(keep) + 1,
            "expr": name,
            "score": round(float(sc), 5),
            # 分数符号标记（2026-09-28 起：**只标注、不删除**，见 score_floor）。
            # 下游按 rank 取前 N 条时可用它做二次判断；报告里也直接显示。
            "score_positive": bool(float(sc) > 0),
            "components": r.get("components", {}),
            "diagnostics": r.get("diagnostics", {}),
            "redundancy": red,
            "style_exposure": S.style_exposure(facm, all_benches),
            # 头部暴露必须单独测：全截面秩相关看不见 TopK 那 0.2%
            # 用 r 里已算好的（H6 打分时算过），避免同一候选算两遍
            "head_exposure": r.get("head_exposure")
            or head_mon.expose(facm, k=int(cfg["top_k"])),
            "neutralize_diag": r.get("neutralize_diag"),
            "breakeven_cost_one_way_bps": r.get("breakeven_cost_one_way_bps"),
            "n_periods": r.get("n_periods"),
        }
        # 头部暴露分档（按 |分位−0.5| 取前 3）——让读者一眼看到
        # "这笔钱压在什么风格上"，不必翻回归表。
        rec["head_top3"] = _head_top_n((rec["head_exposure"] or {}).get("exposure"))
        # ---- 口径标注三件套（2026-09-28 Kaka 授权的 §7.12 方案 D）----------
        # 背景：H8 只要求【原始】净年化 > 0，实测被满足了，但 8 条候选里
        # 7 条的**原始 rankIC ≤ 0**（中位 −0.0141）⇒ 信号其实落在中性化后的
        # **残差**里。而"残差算不算合法 alpha"是建模口径决策（B/C 方案会把
        # 候选打到 1 条），按铁律不由数据裁决 ⇒ 本轮的处置是**让读者看得见**：
        #   表里强制同时给出「原始 IC / 残差 IC / 风格解释比例」，
        #   再给一个 `signal_carrier` 汇总标签，避免"原始净年化 +14%"被
        #   误读成"原始因子有 +14% 的 alpha"。
        diag = r.get("diagnostics") or {}
        rec["resid_rankIC"] = diag.get("rankIC_mean(diagnostic)")
        rec["resid_ICIR"] = diag.get("ICIR(diagnostic)")
        if neutralizer is not None:
            # 对照：同一表达式在【未中性化】口径下的绩效与风格暴露。
            # 差额 = 该候选的收益里有多少其实来自风格暴露。
            ev_raw = E.evaluate_monthly(facm_raw, fwd, cfg, amount)
            rw = _snapshot(ev_raw)
            rec["raw"] = rw
            rec["style_exposure_before"] = S.style_exposure(facm_raw, all_benches)
            rec["head_exposure_before"] = head_mon.expose(
                facm_raw, k=int(cfg["top_k"]))
            rec["head_top3_before"] = _head_top_n(
                (rec["head_exposure_before"] or {}).get("exposure"))
            rec["raw_rankIC"] = rw.get("rankIC_mean")
            rec["raw_ICIR"] = rw.get("ICIR")
            ann_n, ann_r = rec["components"].get("net_ann"), rw.get("net_ann")
            if ann_n is not None and ann_r:
                rec["style_explained_share"] = round(
                    1.0 - float(ann_n) / float(ann_r), 4)
        rec["signal_carrier"] = _signal_carrier(
            rec.get("raw_rankIC"), rec.get("resid_rankIC"))
        selected_facs[name] = facm
        keep.append(rec)
        if len(keep) >= int(cfg["keep_top"]):
            # `keep_top` 截断：剩下的还没扫。必须单独计数，否则
            # `n_passed_last_gen` 与 `candidates` 之间对不上账。
            n_keep_top_truncated = 1
            break

    # ⚠️ 口径必须成对出现，否则报告会自相矛盾（2026-09-27 实测的缺陷）：
    # `evaluated` 是【跨代累积】的（key = to_key，同一个表达式只评估一次），
    # 而 `scored` 每代被重置，只装【最后一代】的通过者。
    # 原来写成 n_evaluated=len(evaluated) / n_passed=len(scored)，
    # 两个相邻的键、两套口径 ⇒ 「评估 324、通过 48，通过率 15%」这种读法全错
    # （真实累积通过 166 / 324）。历史报告里所有「评估 X / 过硬约束 Y」的
    # 比率都受此影响，不能拿来算通过率。
    # 现在：n_passed 与 n_evaluated 同为累积唯一口径；
    #       最后一代的规模单独命名为 *_last_gen（候选池来自它）。
    n_passed_cum = sum(1 for r in evaluated.values() if r.get("passed"))
    return {
        "n_atoms": len(atom_names),
        "n_evaluated": len(evaluated),
        "n_passed": n_passed_cum,
        "n_evaluated_last_gen": len(population),
        "n_passed_last_gen": len(scored),
        # ---- 候选池口径（2026-09-28 新增，改口径后必须能被看见）--------------
        # `n_candidate_pool` 才是候选表**实际抽取**的那个池子；
        # 另外两个是它的两种可能取值，一起导出，读者才不用猜用的是哪个。
        #   all_generations（默认）：n_candidate_pool == n_pool_all_gen
        #   last_gen（旧口径）      ：n_candidate_pool == n_pool_last_gen
        "candidate_pool_mode": pool_mode,
        "n_candidate_pool": len(pool),
        "n_pool_all_gen": len(passed_all),
        "n_pool_last_gen": len(scored),
        # 分数下界（None = 不筛，只标注）。必须回显，否则
        # `n_nonpos_skipped == 0` 到底"没筛"还是"没人被筛到"分不清。
        "score_floor": floor,
        # 精英保留开关 + 各代实际带下去的精英数（见 gen_log[].n_elite）
        "elitism": bool(cfg.get("elitism")),
        # ---- 候选表的完整漏斗（2026-09-28 改口径后重写）-----------------------
        # ⚠️ 恒等式的左边从 `n_passed_last_gen` 换成了 `n_candidate_pool`：
        #    候选池改"全代取优"后，用"最后一代通过数"对账必然对不上
        #    （池子比它大），这正是 09-27 那版注释所警告的"口径混用"。
        #    现在四个出口与 `candidates` **逐个对应**，恒等式：
        #   n_candidate_pool
        #     = n_nonpos_skipped + n_compile_failed
        #       + n_redundancy_skipped + len(candidates) + [keep_top 截断的余量]
        # 由 tests 的 `test_candidate_funnel_adds_up` 钉住。
        # ⚠️ `n_nonpos_skipped` 数的是「池子中被扫到且 <= floor 的条数」，
        #    **不是**「原本会出现在候选表里的 <= floor 条数」——两者不等，
        #    因为下界跑在**去冗余之前**。默认 floor=None ⇒ 该数恒为 0。
        "n_nonpos_skipped": n_nonpos_skipped,
        "n_compile_failed": n_compile_failed,
        "n_redundancy_skipped": n_redundancy_skipped,
        "n_keep_top_truncated": n_keep_top_truncated,
        # 去冗余阈值随 config 一起回显，方便把 `n_redundancy_skipped` 放回语境
        "redundancy_thresh": cfg.get("redundancy_thresh"),
        "neutralize": {
            "set": nz_set,
            "benchmarks": sorted(nz_benches),
            "all_benchmarks": {k: S.BENCHMARK_DOC[k] for k in all_benches
                               if k in S.BENCHMARK_DOC},
        },
        "n_style_proxy": sum(
            1 for c in keep
            if (c.get("style_exposure") or {}).get("verdict") == "style_proxy"),
        "n_style_proxy_before": sum(
            1 for c in keep
            if (c.get("style_exposure_before") or {}).get("verdict")
            == "style_proxy"),
        # 头部暴露才是与 TopK 组合直接相关的判据（见 style.head_exposure）
        "n_head_tilt": sum(
            1 for c in keep
            if (c.get("head_exposure") or {}).get("verdict") == "head_tilt"),
        "n_head_tilt_before": sum(
            1 for c in keep
            if (c.get("head_exposure_before") or {}).get("verdict")
            == "head_tilt"),
        # H6 生效情况：被 H6 淘汰过多少次（同一表达式跨代重复只计一次）
        "n_h6_rejected": sum(
            1 for r in evaluated.values()
            if any(str(x).startswith("H6") for x in (r.get("rejects") or []))),
        "max_head_dev": cfg.get("max_head_dev"),
        # H6' 连续惩罚（现行生产形态）。必须一起导出让报告能说明
        # 「这一轮的头部暴露是怎么处理的」——只导 max_head_dev 会让人
        # 看到 None 就以为「H6 关闭了」，而实际上惩罚项在生效。
        "p_head_dev": cfg.get("p_head_dev"),
        "head_dev_ref": cfg.get("head_dev_ref"),
        "head_benchmarks": sorted(all_benches),
        # H7 生效情况：被 H7（横截面区分度）淘汰过多少次。
        # 这类候选的绩效完全由浮点尾数决定，必须能被报告直接看见。
        "n_h7_rejected": sum(
            1 for r in evaluated.values()
            if any(str(x).startswith("H7") for x in (r.get("rejects") or []))),
        "min_cs_dispersion": cfg.get("min_cs_dispersion"),
        # H8 生效情况：中性化前净年化 <= 阈值而被淘汰的条数。
        "n_h8_rejected": sum(
            1 for r in evaluated.values()
            if any(str(x).startswith("H8") for x in (r.get("rejects") or []))),
        "min_raw_net_ann": cfg.get("min_raw_net_ann"),
        # ⚠️ 拒绝分布必须用【唯一口径】重算，不能用 reject_counter：
        # reject_counter 在【每一代】都对当前种群重新累加一次，
        # 同一个表达式被精英保留 N 代就被计 N 次 ⇒ 它统计的是
        # 「跨代重复的拒绝次数」，不是「有多少条候选被这道约束拒掉」。
        # 实测 _2000：reject_counter 给 H5 167 / H3 132，
        # 唯一口径是 H5 139 / H3 105。两个数都「看着合理」，但只有后者
        # 能回答「这道约束拦掉了搜索空间的百分之几」。
        "reject_reasons": dict(sorted(
            _count_rejects(evaluated).items(), key=lambda x: -x[1])),
        # 保留旧口径但改名，避免有人把两者混为一谈
        "reject_reasons_per_gen_tally": dict(sorted(
            reject_counter.items(), key=lambda x: -x[1])),
        "generations": gen_log,
        "candidates": keep,
        # 全评估种群导出（关键能力，勿删）：
        # 只存「通过者」会让任何阈值分析变成失控对照——上一轮把
        # 「H6=0.25 的 5 条」与「H6 关的 15 条」直接比，就是因为拿不到
        # 被拒者的 head_dev，只好用两个不同 RNG 流的运行去比。
        # 有了这份 dump，阈值就能在【同一批已评估候选】上离线重放。
        # 字段刻意只留标量，不含因子值（体积可控，~350 行）。
        #
        # ⚠️ 表达式必须给出【两种序列化】，且名字要能区分（2026-09-27 补）：
        #   expr     = to_str(tree)，与 candidates[].expr 同格式，可被 parse_expr 反解；
        #   expr_key = to_key(tree)，本 dump 的去重键，**不可**直接喂给 parse_expr。
        # 原来只放了一个叫 "expr" 的字段、装的却是 to_key 的输出，
        # 而同一份报告里 candidates[].expr 装的又是 to_str ——
        # 同一个字段名两种格式。后果：用 parse_expr(评价diag里的 expr) 做
        # 「按表达式重放」时会得到 ("atom", "atom:ret_1d") 这种假原子，
        # compile_expr 查不到这个原子名就返回 None ⇒ 表现为「所有候选都编译失败」，
        # 不报错、不中断。属于本模块反复出现的静默失效家族。
        "evaluated_diag": [
            {
                "expr": to_str(expr_trees[k]),
                "expr_key": k,
                "passed": bool(r.get("passed")),
                "score": r.get("score"),
                "score_if_passed": r.get("score_if_passed"),
                "head_style": (r.get("diagnostics") or {}).get("head_style"),
                "head_dev": (r.get("diagnostics") or {}).get("head_dev"),
                "cs_dispersion": (r.get("diagnostics") or {}).get("cs_dispersion"),
                "net_ann": (r.get("components") or {}).get("net_ann"),
                "raw_net_ann": (r.get("diagnostics") or {}).get("raw_net_ann"),
                "constraint_pass": r.get("constraint_pass") or {},
                "rejects": r.get("rejects") or [],
            }
            for k, r in evaluated.items()
        ],
        "search_cfg": {k: cfg[k] for k in SEARCH_DEFAULTS},
        "objective_cfg": {k: cfg[k] for k in DEFAULT_CFG},
    }
