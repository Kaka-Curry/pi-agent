#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_factor_discovery.py — 因子发现层 CLI（薄入口）
=================================================
真正的实现在 pkg/factor/ 与 pkg/discovery/，本文件只做参数解析、编排与落盘
（对齐 PROJECT_LAYOUT.md：「新代码优先进 pkg/，根目录只留薄 CLI 入口」）。

用法：
    ./.venv/bin/python run_factor_discovery.py --years 5 --population 60 --generations 4
    ./.venv/bin/python run_factor_discovery.py --smoke        # 快速冒烟（约 1 分钟）

产出（audit-only，绝不写回 score_v3）：
    output/factor_discovery/discovery_<YYYYMMDD_HHMM>.json
    output/factor_discovery/discovery_<YYYYMMDD_HHMM>.md
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pkg.discovery.objective import DEFAULT_CFG  # noqa: E402
from pkg.discovery.objective import describe as describe_objective  # noqa: E402
from pkg.discovery.search import SEARCH_DEFAULTS, run_search  # noqa: E402
from pkg.factor import atoms as A  # noqa: E402
from pkg.factor import panel as P  # noqa: E402
from pkg.factor.style import HEAD_TILT_THRESH as S_TILT  # noqa: E402

OUT_DIR = ROOT / "output" / "factor_discovery"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="因子发现层：表达式搜索（audit-only，不写回主分链）")
    ap.add_argument("--years", type=int, default=0,
                    help="只用收益矩阵最近 N 年（0=全部，默认 0）")
    ap.add_argument("--population", type=int, default=SEARCH_DEFAULTS["population"])
    ap.add_argument("--generations", type=int, default=SEARCH_DEFAULTS["generations"])
    ap.add_argument("--top-k", type=int, default=10,
                    help="TopK 多头组合的持仓只数（默认 10）")
    ap.add_argument("--cost-one-way-bps", type=float, default=15.0,
                    help="单边交易成本 bp（默认 15 = 往返 30bp）")
    ap.add_argument("--min-amount-yuan", type=float, default=0.0,
                    help="流动性下限（元/日）。0=不过滤。注意 panel_long 已归一为元")
    ap.add_argument("--neutralize-set", type=str,
                    default=SEARCH_DEFAULTS["neutralize_set"],
                    choices=["core", "full", "none"],
                    help="风格中性化基准集：core=SIZE/SHARES/LOWPRICE/ILLIQ/TURN20"
                         "（纯风险暴露，默认）；full=再加 MOM20/VOL20；none=关闭")
    ap.add_argument("--max-nodes", type=int, default=SEARCH_DEFAULTS["max_nodes"])
    ap.add_argument("--keep-top", type=int, default=SEARCH_DEFAULTS["keep_top"])
    ap.add_argument("--redundancy-thresh", type=float,
                    default=SEARCH_DEFAULTS["redundancy_thresh"])
    # ⚠️ 注意 default 两侧都【不能】包 float()：DEFAULT_CFG["max_head_dev"]
    #    自 2026-09-27 起默认是 None（H6 改为连续惩罚），float(None) 会在
    #    运行期抛 TypeError —— 而 py_compile 检查不出来（见 skill 记录）。
    ap.add_argument("--max-head-dev", type=float,
                    default=DEFAULT_CFG["max_head_dev"],
                    help="H6【旧硬约束】：TopK 头部在风格基准上的平均分位偏离 0.5 "
                         "的幅度上限。默认 None=关闭 —— 现行生产形态是连续惩罚"
                         "（见 --p-head-dev），本参数保留供极致兜底。"
                         "传 0 或负数=关闭；开启时若评估结果无头部暴露则 "
                         "fail-closed（直接淘汰）")
    ap.add_argument("--p-head-dev", type=float,
                    default=DEFAULT_CFG["p_head_dev"],
                    help="H6'【现行】头部风格暴露的连续惩罚系数："
                         "score -= p·max(0, head_dev − ref)。默认 1.0。"
                         "传 0 = 关闭惩罚项。> 0 时若评估结果无头部暴露则 "
                         "fail-closed（直接淘汰）——惩罚项缺字段时若「不罚」"
                         "会退化成 fail-open，比硬约束更危险")
    ap.add_argument("--head-dev-ref", type=float,
                    default=DEFAULT_CFG["head_dev_ref"],
                    help="H6' 起罚点：head_dev <= 该值不罚（默认 0.0）。"
                         "语义上也可设为零模型分位（真实原子列置换零模型的 "
                         "p95=0.131 / max=0.184），但实测 p<=2 时三种取值结果"
                         "完全相同（候选 dev 全在 0.23+），故取最简的 0.0")
    ap.add_argument("--min-cs-dispersion", type=float,
                    default=float(DEFAULT_CFG["min_cs_dispersion"]),
                    help="H7：横截面区分度下限 = median(std_cs)/(1+median(mean_cs|x|))"
                         "（默认 1e-6）。低于此值判为「因子近似常数＝无信息」。"
                         "传 0 或负数=关闭 H7；开启时算不出该量则 fail-closed（直接淘汰）")
    # ⚠️ 必须用 DEFAULT_CFG 而不是字面量 0.0：口径若回退，这里要跟着回退，
    #    两处写死会漂移。H8 自 2026-09-27 晚起进生产，默认 0.0。
    ap.add_argument("--min-raw-net-ann", type=float,
                    default=DEFAULT_CFG["min_raw_net_ann"],
                    help="H8：中性化【前】净年化下限。默认 0.0 = 生产配置"
                         "（Kaka 2026-09-27 决定）—— 要求原始净年化必须 > 0，"
                         "即候选必须【自己】赚钱，不许靠减去负相关的风格投影"
                         "把负收益翻正。传 None 不可用，传一个很大负数可近似关闭；"
                         "⚠️ 注意 default=0.0 而非 None —— 0 是 H8 的合法且唯一"
                         "有意义的取值，判读处必须写 `is not None`")
    ap.add_argument("--seed", type=int, default=SEARCH_DEFAULTS["seed"])
    ap.add_argument("--candidate-pool", type=str,
                    default=SEARCH_DEFAULTS["candidate_pool"],
                    choices=["all_generations", "last_gen"],
                    help="候选池口径（2026-09-28 Kaka 定案）。"
                         "all_generations=默认/生产：跨代累积的【全部】通过者，"
                         "按 score 降序去冗余（历史代高分不再因「没被留到下一代」"
                         "而缺席，实证 `_2055` 曾漏掉全代第 2 名 0.35077）；"
                         "last_gen=旧口径（候选池=最后一代通过者），仅对照用")
    ap.add_argument("--score-floor", type=float,
                    default=SEARCH_DEFAULTS["score_floor"],
                    help="候选表分数下界。默认 None=【不筛，只标注】"
                         "（`score_positive` 字段；Kaka 2026-09-28 定案）。"
                         "传 0.0 恢复 09-27 晚的旧行为（score<=0 不进表）。"
                         "⚠️ 旧行为与「H6 惩罚项只排序、不拒绝」有张力："
                         "它等价于一条 dev≈0.36~0.38 的隐性暴露上限，"
                         "而被它删掉的条目【本来就排在末尾】（池已按 score 降序）"
                         "⇒ 硬删的边际信息为 0。")
    ap.add_argument("--no-elitism", action="store_true",
                    help="关闭精英保留（精英原样进下一代）。默认开启："
                         "关闭后本代高分因子会因「运气不好没被交叉/变异选中」"
                         "而消失，这正是旧口径下「历史代高分缺席」的根因")
    ap.add_argument("--smoke", action="store_true",
                    help="快速冒烟：小种群 + 短窗口，验证链路可用")
    ap.add_argument("--json-only", action="store_true", help="只写 JSON 不写 MD")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    t0 = time.time()

    if args.smoke:
        # 注意：不裁年份。裁到 3 年则月频评估期仅约 30 期，会被目标函数
        # H1（期数 >= min_periods=36）全部拒掉，就验证不到打分环节了。
        args.population = min(args.population, 16)
        args.generations = min(args.generations, 1)
        args.keep_top = min(args.keep_top, 5)
        print("[smoke] 冒烟模式：小种群 + 1 代（数据窗口保持全量，"
              "确保样本期数够过硬约束 H1）")

    cfg = {
        "population": args.population,
        "generations": args.generations,
        "max_nodes": args.max_nodes,
        "keep_top": args.keep_top,
        "redundancy_thresh": args.redundancy_thresh,
        "seed": args.seed,
        "top_k": args.top_k,
        "cost_one_way_bps": args.cost_one_way_bps,
        "min_amount": (args.min_amount_yuan or None),
        "neutralize_set": args.neutralize_set,
        # H6【旧硬约束】：<=0 视为关闭（None 会让 objective 的 falsy 判断生效）。
        # 默认已是 None —— 现行生产形态是连续惩罚（下一行的 p_head_dev）。
        "max_head_dev": (args.max_head_dev
                         if args.max_head_dev and args.max_head_dev > 0
                         else None),
        # H6'【现行】连续惩罚系数：<=0 视为关闭。
        # ⚠️ 这里 0 也是"关闭"，但它与 H8 的 0（"打开且最严"）相反 ——
        #    写对照脚本时把两者搞混是踩过的坑（见 DEFAULT_CFG 的说明）。
        "p_head_dev": (args.p_head_dev
                       if args.p_head_dev and args.p_head_dev > 0 else 0.0),
        "head_dev_ref": float(args.head_dev_ref or 0.0),
        # H7：同上
        "min_cs_dispersion": (args.min_cs_dispersion
                              if args.min_cs_dispersion
                              and args.min_cs_dispersion > 0 else None),
        # H8：默认 0.0（生产）。这里【不能】做「<=0 视为关闭」的转换——
        # 0 是 H8 的合法且唯一有意义的取值（语义：原始净年化必须 > 0）。
        "min_raw_net_ann": args.min_raw_net_ann,
        # ---- 候选表口径（2026-09-28 Kaka 定案）------------------------------
        # candidate_pool：全代取优（默认）vs 末代即答案（对照）。
        "candidate_pool": args.candidate_pool,
        # score_floor：None = 不筛只标注（默认）；0.0 = 旧行为。
        # ⚠️ 这里【不能】把 None 转成 0.0——两者语义完全相反
        #    （同 DEFAULT_CFG 里那组"同一个 0 含义相反"的坑，第四处）。
        "score_floor": args.score_floor,
        "elitism": not args.no_elitism,
    }

    print("=" * 66)
    print("因子发现层（audit-only）")
    print("=" * 66)

    # ---------------- 数据
    print("[1/4] 载入收益矩阵 ...")
    ret = P.load_returns()
    if args.years and args.years > 0:
        keep_days = int(252 * args.years)
        ret = ret.iloc[-keep_days:]
        print(f"  窗口裁剪：最近 {args.years} 年 -> {len(ret)} 个交易日")
    dates = P.month_end_dates(ret)
    fwd = P.forward_returns(ret, dates)
    print(f"  交易日 {len(ret)}（{ret.index[0]} -> {ret.index[-1]}）| "
          f"股票 {ret.shape[1]} | 月末评估期 {len(fwd)}")

    print("[2/4] 载入原子面板 ...")
    atoms, ind = A.load_atom_panel(start=ret.index[0], end=ret.index[-1])
    atoms = P.align_to(atoms, ret)
    if ind is not None:
        ind = ind.reindex(index=ret.index, columns=ret.columns)
    amount = atoms.get("amount")

    # ---------------- 搜索
    print("[3/4] 表达式搜索 ...")
    print("  目标函数：" + describe_objective(cfg).replace("\n", "\n  "))
    t1 = time.time()
    result = run_search(atoms, fwd, dates, ind=ind, amount=amount,
                        cfg=cfg, verbose=True)
    elapsed = time.time() - t1
    print(f"  搜索完成，耗时 {elapsed:.1f}s；评估 {result['n_evaluated']} 条，"
          f"通过硬约束 {result['n_passed']} 条，输出候选 {len(result['candidates'])} 条")
    print(f"  候选池口径 {result['candidate_pool_mode']}："
          f"全代累积 {result['n_pool_all_gen']} / 末代 {result['n_pool_last_gen']} "
          f"⇒ 池 {result['n_candidate_pool']} 条；"
          f"分数下界 {result['score_floor']}（None=只标注不筛）；"
          f"精英保留 {'开' if result['elitism'] else '关'}")

    # ---------------- 落盘
    print("[4/4] 落盘 ...")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "mode": "smoke" if args.smoke else "full",
        "data_window": {
            "start": str(ret.index[0]), "end": str(ret.index[-1]),
            "n_trading_days": int(len(ret)), "n_stocks": int(ret.shape[1]),
            "n_month_periods": int(len(fwd)),
        },
        "objective": describe_objective(cfg),
        "audit_only": True,
        **result,
    }
    json_path = OUT_DIR / f"discovery_{stamp}.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2,
                                    default=str), encoding="utf-8")
    print(f"  JSON -> {json_path.relative_to(ROOT)}")

    if not args.json_only:
        md_path = OUT_DIR / f"discovery_{stamp}.md"
        md_path.write_text(render_md(payload), encoding="utf-8")
        print(f"  MD   -> {md_path.relative_to(ROOT)}")

    print(f"总耗时 {time.time() - t0:.1f}s")
    return 0


def render_md(p: dict) -> str:
    dw = p["data_window"]
    lines: list[str] = []
    lines.append(f"# 因子发现层诊断报告 `{p['generated_at']}`\n")
    lines.append("> **audit-only**：本报告产物不进 score_v3 主分链，不参与任何下单。")
    lines.append("> 任何候选要进生产，须单独决策 + 人工确认。\n")
    lines.append(f"- 模式：`{p['mode']}`　搜索配置：`{p['search_cfg']}`")
    lines.append(f"- 数据窗口：{dw['start']} → {dw['end']}"
                 f"（{dw['n_trading_days']} 交易日 / {dw['n_stocks']} 只 / "
                 f"{dw['n_month_periods']} 个月末评估期）")
    lines.append(f"- 评估表达式 {p['n_evaluated']} 条，通过硬约束 {p['n_passed']} 条，"
                 f"去冗余后候选 {len(p['candidates'])} 条")
    # ---- 候选池口径（2026-09-28 新增；改口径必须能被读者看见）--------------
    pool_mode = p.get("candidate_pool_mode", "all_generations")
    n_pool = p.get("n_candidate_pool")
    lines.append(
        f"- **候选池口径：`{pool_mode}`**（跨代累积通过 "
        f"**{p.get('n_pool_all_gen')}** 条 / 末代通过 "
        f"**{p.get('n_pool_last_gen')}** 条 ⇒ 本表从 **{n_pool}** 条中抽取）")
    if pool_mode == "all_generations":
        lines.append("  ⇒ 抽取自**跨代累积的全部通过者**，不是只看最后一代。"
                     "理由（实证 + 零假设双重）：`_2055` 曾漏掉全代第 2 名 "
                     "`ts_sum(cs_demean(ts_max(ts_sum(log_amount,120),120)),120)`"
                     "（0.35077）；而生产配置的零假设 20 reps 显示，真实数据的优势"
                     "在**整表/中位**（`原始档 中位` 1.87×）而不在**最佳一条**"
                     "（`原始档 max` 真实值落在置换区间内部）"
                     "⇒ **表本身就是价值载体，少几条的代价被低估了**。")
        lines.append(f"  ⇒ 配套的**精英保留**：{'开启' if p.get('elitism') else '关闭'}"
                     f"（精英原样进下一代）。开启时各代最佳 score 必然单调不减——"
                     f"见下表「各代进展」列，若出现下降即为缺陷。")
    else:
        lines.append("  ⚠️ 这是**对照口径**（旧行为：末代即答案），"
                     "历史代的高分候选不会出现在本表里。生产用默认的 "
                     "`all_generations`。")
    sfloor = p.get("score_floor")
    if sfloor is None:
        lines.append("- **候选表分数下界：未设（不筛，只标注）** —— "
                     "`score <= 0` 的候选**仍在表内**，带 `score_positive=false` "
                     "标记并排在末尾。")
        lines.append("  ⇒ 理由：H6 改连续惩罚的**全部理由**是「只排序、不拒绝」，"
                     "而分数下界会在分数层面重新引入拒绝，等价于一条 "
                     "`dev≈0.36~0.38` 的**隐性暴露上限**；"
                     "而被它删掉的条目本来就排在末尾（池已按 score 降序）"
                     "⇒ 硬删的边际信息为 0，张力却是实打实的。")
    else:
        lines.append(f"- ⚠️ **候选表分数下界 = {sfloor:g}**（旧行为）—— "
                     f"分数 <= {sfloor:g} 的候选**不进表**，本轮过滤掉 "
                     f"**{p.get('n_nonpos_skipped', 0)}** 条。")
    nz = p.get("neutralize") or {}
    nz_set = nz.get("set", "none")
    if nz_set != "none":
        lines.append(f"- **风格中性化：已启用 `{nz_set}`** —— "
                     f"基准 `{nz['benchmarks']}`")
        lines.append("  ⇒ 评估与 TopK 选择全部在「对风格基准的截面残差」上做，"
                     "候选无法再靠市值/股本/流动性暴露得分。")
        n_proxy_b = p.get("n_style_proxy_before")
        if n_proxy_b:
            lines.append(f"  ⇒ 同一批候选在**未中性化**口径下有 "
                         f"**{n_proxy_b} 条**判定为风格代理，中性化后为 "
                         f"**{p.get('n_style_proxy', 0)} 条**。")
    else:
        lines.append("- ⚠️ **风格中性化：已关闭**（`--neutralize-set none`）。"
                     "候选可能只是市值/股本/流动性暴露的代理，见下表判定列。")
    if nz.get("all_benchmarks"):
        lines.append(f"- 全部风格基准：`{nz['all_benchmarks']}`")
    mhd = p.get("max_head_dev")
    phd = p.get("p_head_dev") or 0.0
    href = p.get("head_dev_ref") or 0.0
    if mhd:
        lines.append(
            f"- **H6 头部暴露【旧硬约束】：已启用**（阈值 {mhd}）—— "
            f"TopK 在任一风格基准上的平均分位偏离 0.5 达到 {mhd} 即淘汰。"
            f"本轮共淘汰 **{p.get('n_h6_rejected', 0)}** 条表达式。")
        lines.append("  ⇒ 故下方候选表的「判定(头部)」列**不可能**出现 head_tilt："
                     "那类候选已在硬约束阶段被拒（两者阈值相同）。")
    elif phd:
        lines.append(
            f"- ⭐ **H6 头部暴露：已改为【连续惩罚项】**"
            f"（score −= {phd:g}·max(0, dev − {href:g})）—— "
            f"不再一刀切淘汰，而是按暴露程度扣分。")
        lines.append("  ⇒ 变更理由（Kaka 2026-09-27 决策）：原硬约束在阈值附近"
                     "一刀切（dev=0.249 与 0.251 命运相反，而两者统计上无区别），"
                     "且**同等头部暴露水平下保留的收益明显偏低**。离线重排实测："
                     "硬约束 dev<0.25 → dev 中位 0.234 / 净年化中位 +13.2%；"
                     "惩罚 p=2.0 → dev 中位 0.240 / 净年化中位 **+21.9%**（+8.7pp）；"
                     "硬约束 dev<0.30 → dev 中位 0.262 / +17.2%；"
                     "惩罚 p=1.0 → dev 中位 0.271 / **+24.4%**（+7.2pp）。")
        lines.append(f"  ⇒ 系数 {phd:g} 的标定依据（两个独立判据同时给出）："
                     "① 量纲锚——惩罚项不得主导排序，主体分项 ≈0.63、典型 dev≈0.30 ⇒ "
                     "p ≤ 0.5×0.63/0.30 ≈ 1.02（H8 开/关两世界分别 1.02 / 1.12 一致）；"
                     "② 后果锚——扫 p=0→8，p≈1.0~1.5 处两世界都出现"
                     "「dev 中位降 0.02~0.04 而净年化中位完全不降」的免费区间，"
                     "p≥3 后惩罚项开始主导排序、收益被牺牲。")
        lines.append("  ⚠️ **惩罚项解决不了候选族构成**：实测 p=1.0 下候选仍是"
                     "15/15 含市值/流动性原子，dev 中位仅从 0.311 降到 0.271"
                     "（仍高于零模型 max 0.184 达 47%）。限制在搜索空间层面。")
    else:
        lines.append("- ⚠️ **H6 头部暴露：硬约束与惩罚项均【已关闭】**"
                     "（`--max-head-dev 0 --p-head-dev 0`）。"
                     "候选的 TopK 可能集中在单一风格上，见「判定(头部)」列。")
        lines.append("  ⚠️ 这是对照实验配置，不是生产配置：生产用默认的连续惩罚项。")
    mcd = p.get("min_cs_dispersion")
    if mcd:
        lines.append(
            f"- **H7 横截面区分度约束：已启用**（下限 {mcd:g}）—— "
            f"区分度 = median(std_cs)/(1+median(mean_cs|x|))，"
            f"低于下限即判「因子近似常数＝无信息」并淘汰。"
            f"本轮共淘汰 **{p.get('n_h7_rejected', 0)}** 条表达式。")
        lines.append("  ⇒ 这道约束专拦 `ts_corr(x,x,w) ≡ 1` 这类"
                     "**数学上恒等于常数**的表达式：它们在双精度下是 "
                     "1±1e-12 的浮点噪声，nlargest(10) 会忠实挑出"
                     "「尾数最大的 10 只」，从而伪造出一份看似正常的回测。")
    else:
        lines.append("- ⚠️ **H7 横截面区分度约束：已关闭**"
                     "（`--min-cs-dispersion 0`）。常数表达式会进入候选表。")
    mrn = p.get("min_raw_net_ann")
    if mrn is not None:
        lines.append(
            f"- **H8 中性化前净年化约束：已启用**（下限 {mrn:g}）—— "
            f"要求候选的**原始**（未中性化）TopK 净年化必须 > {mrn:g}，"
            f"即候选必须自己赚钱，不许靠减去负相关的风格投影把负收益翻正。"
            f"本轮共淘汰 **{p.get('n_h8_rejected', 0)}** 条表达式。")
        if nz_set == "none":
            lines.append("  ⚠️ **本运行中性化已关闭** ⇒「原始截面」与「被打分截面」"
                         "是同一次评估，H8 与 H5 完全等价、不产生任何额外约束。"
                         "这不是巧合是恒等式，故下面的 H8 淘汰数必为 0。")
    else:
        lines.append("- ⚠️ **H8 中性化前净年化约束：未启用**"
                     "（`--min-raw-net-ann` 传了一个很负的值）。")
        lines.append("  ⚠️ 这是对照实验配置。**生产默认是 0**（Kaka 2026-09-27 决定，"
                     "口径已定：残差多头组合不算合法 alpha）。"
                     "关闭时报告不会计算原始净年化 ⇒「净年化(前)」列会全空，"
                     "这不是「算不出」，是「没算」。")
    lines.append("")
    lines.append("## 目标函数\n")
    lines.append("```\n" + p["objective"] + "\n```\n")

    lines.append("## 候选因子（已按 score 降序 + 相关性去冗余）\n")
    lines.append("> 绩效列均为**中性化后**口径（即扣掉风格暴露后剩下的部分）。\n")
    lines.append("> **判定列以「头部暴露」为准**：TopK 组合只看头部 0.2%，"
                 "而全截面秩相关对头部不敏感——实测两者可以矛盾"
                 "（全截面 0.083 判 independent，头部 SIZE 分位却达 0.742）。\n")
    lines.append("> ⚠️ **score 带 `⚠️` 前缀 = `score_positive=false`**"
                 "（扣完换手/头部暴露/复杂度惩罚后为负）。这类条目**仍在本表内**"
                 "（默认不设分数下界），但应视为「综合无价值」——"
                 "池已按 score 降序，它们本来就在末尾。\n")
    nskip = int(p.get("n_nonpos_skipped") or 0)
    nred = int(p.get("n_redundancy_skipped") or 0)
    nfail = int(p.get("n_compile_failed") or 0)
    ncut = int(p.get("n_keep_top_truncated") or 0)
    npool = int(p.get("n_candidate_pool") or 0)
    nout = len(p["candidates"])
    floor_s = p.get("score_floor")
    floor_txt = ("未设（不筛）" if floor_s is None else f"{floor_s:g}")
    lines.append(
        f"> **候选表漏斗（从候选池到候选表，逐级对账）：**\n"
        f"> 候选池（口径 `{pool_mode}`）**{npool}** 条"
        f" → 分数下界[{floor_txt}] 过滤 **{nskip}** 条"
        + (f" → 编译失败 {nfail} 条" if nfail else "")
        + f" → 相关性去冗余（阈值 {p.get('redundancy_thresh')}）"
        f" 去掉 **{nred}** 条"
        + (f" → `keep_top` 截断 {ncut}" if ncut else "")
        + f" ⇒ **候选表 {nout} 条**。\n")
    lines.append(
        f"> ⚠️ 口径提醒：`n_nonpos_skipped` 数的是「池子里**被扫到**且 <= 下界的"
        "条数」，**不等于**「原本能进候选表却被下界拿掉的」条数——"
        "下界跑在**去冗余之前**。默认 `score_floor=None` ⇒ 该数恒为 0。\n")
    if not p["candidates"]:
        lines.append("无候选通过硬约束。见下方拒绝原因分布。\n")
    else:
        lines.append("| # | 表达式 | score | 净年化 | Calmar | 月胜率 | 换手/月 |"
                     " 盈亏平衡(单边bp) | 最差年份净 | 与已选最大相关 |"
                     " 全截面暴露 | 头部暴露 | 判定(头部) | 区分度(H7) | ICIR(诊断) |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for c in p["candidates"]:
            co = c.get("components") or {}
            dg = c.get("diagnostics") or {}
            red = c.get("redundancy") or {}
            sty = c.get("style_exposure") or {}
            hd = c.get("head_exposure") or {}
            mc = red.get("max_corr")
            sc_ = sty.get("max_style")
            scv = sty.get("max_style_corr")
            hd_s = hd.get("max_style")
            hd_v = hd.get("exposure", {}).get(hd_s) if hd_s else None
            hd_dev = hd.get("max_dev")
            hd_cell = (f"{hd_s} {_num(hd_v)}(±{_num(hd_dev)})"
                       if hd_s else "—")
            # ⚠️ 负分前缀：默认候选表**不筛**分数，读者必须能一眼分辨
            pos = c.get("score_positive")
            sc_txt = (f"⚠️ {c['score']}" if pos is False else f"{c['score']}")
            lines.append(
                f"| {c['rank']} | `{c['expr']}` | {sc_txt} "
                f"| {_pct(co.get('net_ann'))} | {_num(co.get('calmar'))} "
                f"| {_num(co.get('win_rate'))} | {_num(co.get('turnover'))} "
                f"| {_num(c.get('breakeven_cost_one_way_bps'))} "
                f"| {_pct(dg.get('worst_year_net'))} "
                f"| {_num(mc)}{(' vs ' + str(red.get('worst_against'))) if mc else ''} "
                f"| {f'{sc_} {scv}' if sc_ else '—'} "
                f"| {hd_cell} "
                f"| {hd.get('verdict', '—')} "
                f"| {_sci(dg.get('cs_dispersion'))} "
                f"| {_num(dg.get('ICIR(diagnostic)'))} |")
        lines.append("")
        n_neg = sum(1 for c in p["candidates"] if c.get("score_positive") is False)
        if n_neg:
            lines.append(f"> ⚠️ **{n_neg}/{len(p['candidates'])} 条候选的 score <= 0**"
                         f"（表中带 ⚠️ 前缀）。它们通过了全部硬约束，"
                         f"只是扣完惩罚后综合分为负 ⇒ **不进生产**，"
                         f"仅作为「被惩罚压下去的那一类」的样本保留。")
            lines.append("")
        n_ht = p.get("n_head_tilt", 0)
        if n_ht:
            lines.append(f"> ⚠️ **{n_ht}/{len(p['candidates'])} 条候选的 TopK 头部"
                         f"仍有明显风格暴露**（偏离 0.5 达 "
                         f"{S_TILT}）。中性化在【全截面】消除了暴露，"
                         f"但【头部】没有——这是 OLS 残差的固有性质。"
                         f"此类候选的净年化实质是「风格符号翻转」的产物。")
            lines.append("")

    if nz_set != "none" and any(c.get("raw") for c in p["candidates"]):
        lines.append("## 口径标注（方案 D）：原始 vs 残差 + 信号载体\n")
        lines.append("> **这一节是强制的，不是可选装饰**：H8 只要求"
                     "**原始净年化 > 0**，而实测生产格 8 条里 **7 条的原始 rankIC ≤ 0**"
                     "（中位 −0.0141）⇒ 信号其实落在**中性化后的残差**里。"
                     "「残差算不算合法 alpha」是建模口径决策"
                     "（加 H9 / H9′ 都会把候选打到 1 条），"
                     "按铁律不由数据裁决 ⇒ 处置是**让读者看得见**。\n")
        lines.append("> **`信号载体` 列读法（判据是 rankIC 而不是净年化，两者不同源）：**\n"
                     "> - `raw`：原始因子 rankIC > 0 ⇒ 信号由原始因子承载（H8 的强读法）\n"
                     "> - `resid`：原始 rankIC ≤ 0 而中性化后 > 0 ⇒ **信号只在残差里**\n"
                     "> - `none`：两侧都 ≤ 0 ⇒ 无截面信号，收益来自 TopK 尾部/风格溢价"
                     "（不是「无效」，但**不是**「原始因子有 alpha」）\n"
                     "> ⚠️ 一个候选可以「净年化很高而 rankIC ≈ 0」——那正是"
                     "风格溢价的特征（全截面秩相关看不见 TopK 那 0.2%）。\n")
        lines.append("| # | 表达式 | 净年化(前)=H8判据 | 净年化(后) | 风格解释掉 | "
                     "原始IC | 残差IC | 信号载体 | 头部暴露(前) | 头部暴露(后) | "
                     "保留信息 | 中性化R² |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for c in p["candidates"]:
            rw = c.get("raw") or {}
            hb = c.get("head_exposure_before") or {}
            ha = c.get("head_exposure") or {}
            nd = c.get("neutralize_diag") or {}
            shr = c.get("style_explained_share")

            def _hd(x):
                n = x.get("max_style")
                if not n:
                    return "—"
                return (f"{n} {_num(x.get('exposure', {}).get(n))}"
                        f"(±{_num(x.get('max_dev'))})")

            lines.append(
                f"| {c['rank']} | `{c['expr']}` "
                f"| {_pct(rw.get('net_ann'))} "
                f"| {_pct((c.get('components') or {}).get('net_ann'))} "
                f"| {_pct(shr) if shr is not None else '—'} "
                # ⚠️ IC 必须用 4 位小数：rankIC 的量级是 0.001~0.04，
                #    3 位会把 +0.0006 与 −0.0006 都显示成 ±0.001 ——
                #    而**符号正是这一列的全部信息**（判 signal_carrier 用）。
                f"| {_num4(c.get('raw_rankIC'))} "
                f"| {_num4(c.get('resid_rankIC'))} "
                f"| {c.get('signal_carrier', '—')} "
                f"| {_hd(hb)} | {_hd(ha)} "
                f"| {_num(nd.get('info_retained'))} "
                f"| {_num(nd.get('mean_r2'))} |")
        lines.append("")
        n_resid = sum(1 for c in p["candidates"]
                      if c.get("signal_carrier") == "resid")
        n_raw = sum(1 for c in p["candidates"]
                    if c.get("signal_carrier") == "raw")
        lines.append(f"- 本表 **{n_raw}** 条标 `raw`、**{n_resid}** 条标 `resid`"
                     f"（共 {len(p['candidates'])} 条）。"
                     "`resid` 占比高 = 钱主要来自中性化那一步的减法，"
                     "而不是原始因子本身。")
        lines.append("- 「风格解释掉」= 1 − 中性化后净年化 / 中性化前净年化。"
                     "**若为负数，说明中性化后绩效反而更高** —— 这不是"
                     "「扣掉风格后还剩多少」，而是「减去了一个与未来收益负相关"
                     "的成分」：实测 corr(原因子秩, 未来收益) ≈ 0 甚至为负，"
                     "而 corr(风格投影, 未来收益) 为负，两者相减即凭空得正。")
        lines.append("- 「保留信息」≈ 残差与原因子的截面秩相关平方。"
                     "接近 1 ⇒ 本来基本独立于风格；接近 0 ⇒ 几乎全是风格。")
        lines.append(f"- 「头部暴露」= TopK 股票在风格基准上的平均分位"
                     f"（**0.5 = 中性**，括注 ± 为偏离 0.5 的幅度），"
                     f"偏离 >= {S_TILT} 判 head_tilt。"
                     f"**这是与 TopK 组合直接相关的判据**：全截面秩相关"
                     f"看不见 TopK 那 0.2%。")
        lines.append("- 「头部 top3 分档」随候选逐条写入 JSON 的 `head_top3` / "
                     "`head_top3_before`（按 |分位−0.5| 降序，最多 3 个）："
                     "生产格 8 条实测为 ILLIQ 0.683 / SIZE 0.680 / MOM20 0.323，"
                     "**只看 max_style 会看不出「这笔钱同时压在两个风格上」**。")
        lines.append("")

    lines.append("## 被拒原因分布（硬约束）\n")
    if p["reject_reasons"]:
        lines.append("| 约束 | 触发次数 |")
        lines.append("|---|---|")
        for k, v in p["reject_reasons"].items():
            lines.append(f"| {k} | {v} |")
    else:
        lines.append("无。")
    lines.append("")

    lines.append("## 各代进展\n")
    if p.get("elitism"):
        lines.append("> **精英保留已开启** ⇒ 「最佳 score」列**必须单调不减**"
                     "（精英被原样带进下一代，同一表达式分数逐位相同）。"
                     "若出现下降，即为缺陷。\n")
    lines.append("| 代 | 评估 | 通过 | 精英带下 | 全代累积通过 | 最佳 score |")
    lines.append("|---|---|---|---|---|---|")
    for g in p["generations"]:
        bs = _num(g["best_score"]) if g["best_score"] is not None else "—"
        ne = g.get("n_elite")
        ne_s = "—（末代不繁殖）" if ne is None else str(ne)
        lines.append(f"| {g['gen']} | {g['evaluated']} | {g['passed']} "
                     f"| {ne_s} | {g.get('n_pool_all_gen', '—')} "
                     f"| {bs} |")
    lines.append("")
    # 单调性在报告里直接判一次：这是"精英没丢"的唯一可观测后果，
    # 让读者不必自己扫一列数字（缺陷最容易被漏掉的地方就是这种"要自己比"的地方）。
    _bs = [g["best_score"] for g in p["generations"]
           if g.get("best_score") is not None]
    if p.get("elitism") and len(_bs) >= 2:
        _bad = [(a, b) for a, b in zip(_bs, _bs[1:]) if b < a - 1e-9]
        lines.append(f"- 单调性自检：**{'通过' if not _bad else '失败 ' + str(_bad)}**"
                     f"（各代最佳 {[round(x, 5) for x in _bs]}）")
        lines.append("")

    lines.append("## 已知局限（务必连同结论一起读）\n")
    lines.append("1. 样本窗口偏短（见数据窗口）。月频评估期数不足时，"
                 "任何「稳定」结论都不成立，勿外推。")
    lines.append("2. `panel_long` 的 pe/pb/total_mv 是否为财报 PIT 口径**未验证**；"
                 "若按公告日回填，估值类候选存在前视风险。")
    lines.append("3. **收益矩阵未做复权**：`data_hygiene.clean_ret_matrix` 只处理"
                 "IPO 初期与极值，不处理除权。除权日的价格跳空会污染所有因子评估，"
                 "对均值类因子影响尤其大。")
    min_amt = (p.get("objective_cfg") or {}).get("min_amount")
    if min_amt:
        lines.append(f"4. 已做流动性过滤：日均成交额 >= {min_amt:,.0f} 元。")
    else:
        lines.append("4. ⚠️ **未做流动性过滤**（`--min-amount-yuan 0`）。"
                     "Top10 组合可能包含无法建仓的低流动性标的，"
                     "净年化数字会系统性偏高。实盘前必须补此项。")
    lines.append("5. 目标函数（收益口径，非 ICIR）本身**未经回测验证**其优于 ICIR 口径，"
                 "属设计假设。本轮观测到「ICIR 与净收益系统性背离」，"
                 "是弱支持证据，不是证明。")
    lines.append("6. 搜索存在多重比较问题：从数百条表达式中挑最佳，"
                 "本身就会挑到运气。候选须过独立窗口/独立股票池复验。")
    lines.append("7. 去冗余只比较候选彼此 + 内置风格基准；若候选与"
                 "`score_v3` 既有因子高度相关，本报告不会发现。")
    if nz_set != "none":
        lines.append(f"8. 中性化基准集为 `{nz_set}` = `{nz.get('benchmarks')}`，"
                     "是**手工选定**的，不构成完备风险模型（无行业/Beta/估值"
                     "中性化）。且线性残差化只消除【线性】相关，不等于秩正交——"
                     "残差与风格的秩相关实测不会精确为 0，故须看「残差风格暴露」列"
                     "确认是否真的洗掉。")
        lines.append("9. 若候选在中性化后消失（净年化为负被 H5 拒），"
                     "说明其收益主要来自风格暴露——这是**结论**，不是失败。")
        _n = 10
    else:
        _n = 8
    # ⚠️ 下面两条的编号依赖上一段是否输出（nz 开=从 10 起，nz 关=从 8 起）。
    #    用计数器而不是写死数字：写死过一次，`none` 路径下出现 7 → 11 的跳号。
    lines.append(f"{_n}. ⚠️ **「净年化」这一列是中性化后口径，不是原始因子的收益**。"
                 "判断信号在哪一侧必须看「口径标注（方案 D）」那一节的 "
                 "`信号载体` 列；`resid` 占多数时，这些候选作为"
                 "**可解释的 alpha 主张**不成立（可交易性另说）。"
                 "H8 只拦「原始净年化为负」，**拦不住**"
                 "「原始净年化略正但截面信号为零」这一档。")
    _n += 1
    sfloor = p.get("score_floor")
    if sfloor is None:
        lines.append(f"{_n}. ⚠️ **候选表默认不设分数下界**（`score_floor=None`）⇒ "
                     "表内可能出现 `score <= 0` 的条目（带 ⚠️ 前缀）。"
                     "下游取用时必须自己按 `score_positive` 过滤——"
                     "这是把「综合无价值」交给排序与标记表达，"
                     "而不是由报告替下游删行。")
    else:
        lines.append(f"{_n}. ⚠️ **本表设了分数下界 {sfloor:g}**"
                     "（`--score-floor`，非默认）⇒ 表内不会出现 "
                     "`score <= {sfloor:g}` 的条目，这部分信息**只**在 JSON 的 "
                     "`evaluated_diag` 与 `n_nonpos_skipped` 里。")
    _n += 1
    lines.append(f"{_n}. ⚠️ **候选池口径 `{pool_mode}` 会改变候选表内容**："
                 "`all_generations` 抽取自跨代累积的全部通过者，"
                 "`last_gen` 只看最后一代。跨口径比较候选表时，"
                 "差异既可能来自池子大小、也可能来自去冗余顺序，"
                 "不能当成「同一批候选的不同排序」。")
    lines.append("")
    return "\n".join(lines)


def _num(x) -> str:
    if x is None:
        return "—"
    try:
        return f"{float(x):.3f}"
    except (TypeError, ValueError):
        return str(x)


def _num4(x) -> str:
    """4 位小数：给 rankIC / ICIR 这类量级在 1e−3 附近、且**符号载信息**的列。

    ⚠️ 为什么不能沿用 `_num`（3 位）：生产格候选 #1 的原始 rankIC = **+0.0006**，
       `signal_carrier` 判它 `raw`；3 位小数显示成 `0.001`，
       而 −0.0006 也显示成 `-0.001` —— 读者无法分辨符号，
       会以为标注列自相矛盾（"为什么 −0.001 还算 raw"）。
    """
    if x is None:
        return "—"
    try:
        return f"{float(x):.4f}"
    except (TypeError, ValueError):
        return str(x)


def _pct(x) -> str:
    if x is None:
        return "—"
    try:
        return f"{float(x) * 100:.1f}%"
    except (TypeError, ValueError):
        return str(x)


def _sci(x) -> str:
    """科学计数法：区分度跨 8 个数量级，定点格式看不出量级。"""
    if x is None:
        return "—"
    try:
        return f"{float(x):.2e}"
    except (TypeError, ValueError):
        return str(x)


if __name__ == "__main__":
    raise SystemExit(main())
