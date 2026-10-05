#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/factor/evaluate.py — 评估层
==============================
接线既有能力，不重复实现：
  data_hygiene.perf_stats     绩效统计（几何年化 / MDD / Calmar / 波动）
  factor_lab.py                RankIC + 十分位 + 单调性 + 分年 IC 口径
  factor_capacity_test.py      成本后收益 + 盈亏平衡成本思路

本模块相对既有脚本的【增量】：
  1. Long-only TopK 口径。既有脚本算 D10-D1 多空价差；Kaka 只做多，
     多空价差不可交易。可交易口径是「选因子值最大的 K 只等权持有」。
  2. 分年同号率 oos_same_sign_ratio：样本外稳定性硬约束输入。
  3. 盈亏平衡成本的【解析解】（成本对收益线性，不必二分探测）。
  4. 单次遍历同时产出 IC / 十分位 / TopK 明细，省算力（搜索器要跑数百遍）。

成本口径（务必看清）：
  参数一律为【单边】成本 bp。净收益 = 毛收益 − 换手率 × 2 × 单边成本。
  A 股小资金现实：佣金~2.5bp + 印花税(卖出)5bp + 滑点~5bp
  ⇒ 单边约 12~15bp，往返约 25~30bp。默认 15bp 单边（往返 30bp），
  与 ml_tail_buy_1430.py 注释的「盈亏平衡点≈0.27%」同一量级，口径自洽。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .panel import MIN_STOCKS, N_DECILES

DEFAULT_COST_ONE_WAY_BPS = 15.0


# ================================================================ 基础
def monthly_slice(fac_daily: pd.DataFrame, dates: list[str]) -> pd.DataFrame:
    """从日频因子抽出月末截面：index=月末日，columns=股票。"""
    return fac_daily.reindex(dates)


def _prep(fac: pd.DataFrame, fwd: pd.DataFrame, d: str,
          amount=None, min_amount=None) -> tuple[pd.Series, pd.Series] | None:
    """取某期对齐后的 (因子, 前瞻收益)；不足 MIN_STOCKS 返回 None。"""
    if d not in fwd.index:
        return None
    f = fac.loc[d]
    y = fwd.loc[d]
    m = f.notna() & y.notna()
    if amount is not None and min_amount is not None and d in amount.index:
        a = amount.loc[d]
        m &= a.notna() & (a >= min_amount)
    if m.sum() < MIN_STOCKS:
        return None
    return f[m], y[m]


def _perf(series: pd.Series) -> dict:
    from data_hygiene import perf_stats
    return perf_stats(series, 12)


def same_sign_ratio(by_year: dict[str, float], overall: float) -> float | None:
    """
    分年 IC 与全样本同号的比例。1.0=每年方向一致；0.5=一半年份反向。
    比单个 t 值更能暴露「靠某一年撑起来」的因子。
    """
    if not by_year or overall == 0:
        return None
    sign = 1.0 if overall > 0 else -1.0
    same = sum(1 for v in by_year.values() if (1.0 if v > 0 else -1.0) == sign)
    return round(same / len(by_year), 3)


# ================================================================ 单次遍历
def scan_monthly(fac: pd.DataFrame, fwd: pd.DataFrame, k: int = 10,
                 n_deciles: int = N_DECILES,
                 amount=None, min_amount=None) -> dict:
    """
    一次遍历所有评估截面，同时产出：
      ics        每期 RankIC（index=信号日）
      decile     十分位平均前瞻收益 + 单调性
      gross/turn TopK 毛收益与换手明细（供不同成本档复用）
      avg_universe 平均可用股票数
    """
    ics, keys = [], []
    dec_acc = np.zeros(n_deciles)
    dec_cnt = 0
    gross, turns, uni, tkeys = [], [], [], []
    prev: set[str] = set()

    for d in fac.index:
        pr = _prep(fac, fwd, d, amount, min_amount)
        if pr is None:
            continue
        f2, y2 = pr
        keys.append(d)

        # --- RankIC
        ics.append(float(f2.rank().corr(y2.rank())))

        # --- 十分位
        q = pd.qcut(f2.rank(method="first"), n_deciles,
                    labels=False, duplicates="drop")
        if q.nunique() == n_deciles:
            dec_acc += y2.groupby(q).mean().reindex(
                range(n_deciles)).to_numpy(dtype=float)
            dec_cnt += 1

        # --- TopK（因子值越大越优先）
        if f2.notna().sum() >= k:
            top = list(f2.nlargest(k).index)
            cur = set(top)
            turn = 1.0 if not prev else 1.0 - len(cur & prev) / len(cur)
            gross.append(float(y2[top].mean()))
            turns.append(float(turn))
            uni.append(int(f2.notna().sum()))
            tkeys.append(d)
            prev = cur

    ics_s = pd.Series(ics, index=keys, dtype=float).dropna()
    out: dict = {
        "ic": ics_s,
        "gross": pd.Series(gross, index=tkeys, dtype=float),
        "turnover": pd.Series(turns, index=tkeys, dtype=float),
        "avg_universe": int(np.mean(uni)) if uni else 0,
    }
    if dec_cnt > 0:
        dm = dec_acc / dec_cnt
        out["decile_mean_fwd_ret"] = [round(float(x), 5) for x in dm]
        out["decile_periods"] = dec_cnt
        out["monotonicity"] = round(float(
            pd.Series(dm).rank().corr(pd.Series(range(n_deciles)).rank())), 3)
    return out


def scan_topk_only(fac_monthly: pd.DataFrame, fwd: pd.DataFrame, k: int = 10,
                   amount=None, min_amount=None) -> dict:
    """
    只算 TopK 的毛收益 / 换手 / 可用股票数，【跳过 RankIC 与十分位】。

    为什么单独开一个入口（2026-09-27）：
      H8（中性化【前】净年化 > 0）需要对每个候选额外评估一次「原始截面」，
      而完整 evaluate_monthly 里每期最贵的两步恰恰是 H8 不需要的：
        · f2.rank().corr(y2.rank())   每期两次全排序
        · pd.qcut(f2.rank(method="first"), 10)  又一次全排序 + 分箱
      只用 TopK 时，每期退化成一次 nlargest(k)（k=10），
      实测把 H8 的额外开销从「一次完整评估」降到约 1/3。
      ⚠️ 不要用它去做 IC 口径的判断——它不产出 IC，产出 None 是刻意的，
      不给出会被误当成有效值的默认 0。
    """
    gross, turns, uni, tkeys = [], [], [], []
    prev: set[str] = set()
    for d in fac_monthly.index:
        pr = _prep(fac_monthly, fwd, d, amount, min_amount)
        if pr is None:
            continue
        f2, y2 = pr
        if f2.notna().sum() < k:
            continue
        top = list(f2.nlargest(k).index)
        cur = set(top)
        turn = 1.0 if not prev else 1.0 - len(cur & prev) / len(cur)
        gross.append(float(y2[top].mean()))
        turns.append(float(turn))
        uni.append(int(f2.notna().sum()))
        tkeys.append(d)
        prev = cur
    return {
        "ic": None,
        "gross": pd.Series(gross, index=tkeys, dtype=float),
        "turnover": pd.Series(turns, index=tkeys, dtype=float),
        "avg_universe": int(np.mean(uni)) if uni else 0,
    }


def topk_net_ann(fac_monthly: pd.DataFrame, fwd: pd.DataFrame, k: int = 10,
                 cost_one_way_bps: float = DEFAULT_COST_ONE_WAY_BPS,
                 amount=None, min_amount=None) -> float | None:
    """TopK 等权组合的净年化（几何年化）。H8 的判据来源。"""
    sc = scan_topk_only(fac_monthly, fwd, k=k, amount=amount,
                        min_amount=min_amount)
    lo = long_only_from_scan(sc, cost_one_way_bps, k)
    if lo.get("insufficient"):
        return None
    v = lo.get("net_ann_ret")
    return None if v is None else float(v)


def ic_summary(ics: pd.Series) -> dict:
    """IC 汇总，与 factor_lab.py 同口径，便于横向对照。"""
    if len(ics) == 0:
        return {"n_periods": 0, "insufficient": True}
    a = ics.to_numpy(dtype=float)
    sd = float(a.std())
    by_year = {str(y): round(float(g.mean()), 4)
               for y, g in ics.groupby(ics.index.str[:4])}
    out = {
        "n_periods": int(len(a)),
        "rankIC_mean": round(float(a.mean()), 4),
        "rankIC_std": round(sd, 4),
        "ICIR": round(float(a.mean() / sd), 3) if sd > 0 else None,
        "t_stat": round(float(a.mean() / (sd / np.sqrt(len(a)))), 2)
        if sd > 0 else None,
        "win_rate": round(float((a > 0).mean()), 3),
        "by_year": by_year,
    }
    out["oos_same_sign_ratio"] = same_sign_ratio(by_year, float(a.mean()))
    return out


# ================================================================ TopK 口径
def long_only_from_scan(scanned: dict, cost_one_way_bps: float = 0.0,
                        k: int = 10) -> dict:
    """由 scan_monthly 的毛收益/换手明细，套用成本档得到净收益绩效。"""
    g = scanned.get("gross")
    t = scanned.get("turnover")
    if g is None or len(g) < 12:
        return {"insufficient": True, "n_periods": 0 if g is None else len(g)}
    cost = t * 2.0 * (cost_one_way_bps / 1e4)
    net = g - cost
    stats = _perf(net)
    return {
        "n_periods": int(len(net)),
        "avg_universe": int(scanned.get("avg_universe") or 0),
        "k": int(k),
        "cost_one_way_bps": float(cost_one_way_bps),
        "mean_gross_monthly": round(float(g.mean()), 5),
        "mean_net_monthly": round(float(net.mean()), 5),
        "mean_turnover": round(float(t.mean()), 4),
        "net_t_stat": round(float(net.mean() / (net.std() / np.sqrt(len(net)))), 2)
        if net.std() > 0 else None,
        "win_rate_monthly": round(float((net > 0).mean()), 3),
        **{f"net_{k2}": v for k2, v in stats.items()},
        "by_year_net": {str(y): round(float(gr.mean()), 4)
                        for y, gr in net.groupby(net.index.str[:4])},
    }


def long_only_topk(fac: pd.DataFrame, fwd: pd.DataFrame, k: int = 10,
                   cost_one_way_bps: float = 0.0,
                   amount=None, min_amount=None) -> dict:
    """便捷入口：内部跑一次 scan。批量评估请直接复用 scan_monthly。"""
    sc = scan_monthly(fac, fwd, k=k, amount=amount, min_amount=min_amount)
    return long_only_from_scan(sc, cost_one_way_bps, k)


def breakeven_from_scan(scanned: dict) -> float | None:
    """
    使净月均收益归零的【单边】成本(bp)。
    解析解：net = gross − turn×2×c，令 mean(net)=0
      ⇒ c* = mean(gross) / (2 × mean(turn))
    """
    g = scanned.get("gross")
    t = scanned.get("turnover")
    if g is None or len(g) < 12:
        return None
    gm, tm = float(g.mean()), float(t.mean())
    if gm <= 0:
        return 0.0
    if tm <= 0:
        return 9999.0
    return round(gm / (2.0 * tm) * 1e4, 2)


def breakeven_cost_one_way_bps(fac, fwd, k: int = 10,
                               amount=None, min_amount=None) -> float | None:
    return breakeven_from_scan(
        scan_monthly(fac, fwd, k=k, amount=amount, min_amount=min_amount))


# ================================================================ 冗余
def max_correlation(fac_a: pd.DataFrame, fac_b: pd.DataFrame,
                    min_stocks: int = MIN_STOCKS) -> float | None:
    """两因子在评估截面上的平均秩相关（取绝对值）。"""
    cs = []
    for d in fac_a.index.intersection(fac_b.index):
        x, y = fac_a.loc[d], fac_b.loc[d]
        m = x.notna() & y.notna()
        if m.sum() < min_stocks:
            continue
        c = x[m].rank().corr(y[m].rank())
        if not pd.isna(c):
            cs.append(abs(float(c)))
    return round(float(np.mean(cs)), 3) if cs else None


def redundancy_vs(new_fac: pd.DataFrame, selected: dict[str, pd.DataFrame]) -> dict:
    """新因子与已入选集合的最大相关（用于去冗余）。"""
    if not selected:
        return {"max_corr": 0.0, "worst_against": None}
    scores = {n: max_correlation(new_fac, f) for n, f in selected.items()}
    scores = {n: v for n, v in scores.items() if v is not None}
    if not scores:
        return {"max_corr": 0.0, "worst_against": None}
    worst = max(scores, key=lambda x: scores[x])
    return {"max_corr": scores[worst], "worst_against": worst}


# ================================================================ 横截面区分度
def cross_section_dispersion(fac_monthly: pd.DataFrame,
                             min_stocks: int = MIN_STOCKS) -> float | None:
    """
    横截面区分度 = median_d(std_cs) / (1 + median_d(mean_cs(|x|)))

    为什么必须有这个量（2026-09-27 实测，非推测）：
      表达式空间里存在【数学上恒等于常数】的表达式，最典型的是自相关
          ts_corr(x, x, w) ≡ 1
      双精度下它不是精确的 1，而是 1 ± 1e-12 的浮点噪声。
      而 TopK 用 nlargest(k) 取前 k 名 —— 它会忠实地挑出
      「浮点尾数最大的 10 只」。于是一个信息量为零的表达式拿到了
      一份看起来很正常的回测：实测 ts_corr(illiq,illiq,120)
        · 通过全部 6 条硬约束（含 H6）
        · 在 11 条候选中排第 3，净年化 24.5%，Calmar 0.685
        · 与 illiq 秩相关的横截面中位数仅 0.002（= 噪声，不是 illiq 代理）
        · 把值强制写成精确 1.0 后，Top10 完全换掉
      ⇒ 即 TopK 的选择完全由 double 的第 12 位小数决定。

    量纲无关：分母带 (1 + |mean|)，否则大尺度因子（circ_mv ~1e9、
    amount ~1e8）会被误判。实测分离度——退化的 3 条 ratio <= 4.6e-11，
    最近的正常候选 9.2e-3，间隔 8 个数量级；阈值 1e-6 零误杀。

    ⚠️ 必须在【风格中性化之前】的原始截面上调用（与 H6 相反，务必看清）：
      中性化在 rank 空间做（见 style.StyleNeutralizer 的说明）。而 rank 是
      单调变换、会【抹掉量级信息】——1 ± 1e-12 的浮点噪声经过 rank 之后
      是一组完整的 0..1 均匀排列，与一个真因子无法区分。
      实测：常量矩阵中性化后 cs_dispersion 从 1e-13 变成 0.537。
      ⇒ 若在中性化之后算 H7，恰好会放过最该拦的那一类。
      这与 H6 的方向相反是【必然】的，不是不一致：
        H6 的命题是「被打分的 TopK 不带风格暴露」→ 必须在中性化【后】；
        H7 的命题是「这个表达式本身没有截面信息」→ 必须在任何变换【前】。
    """
    if fac_monthly is None or fac_monthly.empty:
        return None
    stds, ams = [], []
    for d in fac_monthly.index:
        s = fac_monthly.loc[d].dropna()
        if len(s) < min_stocks:
            continue
        stds.append(float(s.std()))
        ams.append(float(s.abs().mean()))
    if not stds:
        return None
    sd = float(np.median(stds))
    am = float(np.median(ams))
    if not np.isfinite(sd) or not np.isfinite(am):
        return None
    return sd / (1.0 + am)


# ================================================================ 总入口
def evaluate_monthly(fac_monthly: pd.DataFrame, fwd: pd.DataFrame,
                     cfg: dict | None = None, amount=None) -> dict:
    """
    对【已抽好的月度截面】做完整评估。
    拆出这一层的唯一原因：风格中性化必须插在「抽截面」与「评估」之间
    （见 pkg/factor/style.residualize_monthly），若在日频上中性化，
    残差会引入跨期不一致的尺度。
    """
    cfg = dict(cfg or {})
    k = int(cfg.get("top_k", 10))
    cw = float(cfg.get("cost_one_way_bps", DEFAULT_COST_ONE_WAY_BPS))
    min_amt = cfg.get("min_amount", None)

    sc = scan_monthly(fac_monthly, fwd, k=k, amount=amount, min_amount=min_amt)
    if len(sc["ic"]) < 12:
        return {"insufficient": True, "n_periods": int(len(sc["ic"]))}

    out = {"ic": ic_summary(sc["ic"])}
    if "decile_mean_fwd_ret" in sc:
        out["decile_mean_fwd_ret"] = sc["decile_mean_fwd_ret"]
        out["decile_periods"] = sc["decile_periods"]
        out["monotonicity"] = sc["monotonicity"]
    out["long_only_gross"] = long_only_from_scan(sc, 0.0, k)
    out["long_only_net"] = long_only_from_scan(sc, cw, k)
    out["breakeven_cost_one_way_bps"] = breakeven_from_scan(sc)
    # 注意：cs_dispersion（H7）【不在这里算】。调用方必须显式传入
    # 「中性化之前的原始截面」，见 cross_section_dispersion 的 ⚠️ 说明。
    # 故意让它在调用方显式出现，而不是在这里默默算一个可能算错对象的量。
    return out


def evaluate_factor(fac_daily: pd.DataFrame, fwd: pd.DataFrame,
                    dates: list[str], cfg: dict | None = None,
                    amount=None) -> dict:
    """单因子完整评估。fac_daily 为日频宽表，内部抽月末截面。"""
    facm = monthly_slice(fac_daily, dates)
    out = evaluate_monthly(facm, fwd, cfg, amount)
    # 这条路径没有中性化：原始截面 == 被打分截面，故直接在此算 H7 的输入。
    if not out.get("insufficient"):
        out["cs_dispersion"] = cross_section_dispersion(facm)
    return out
