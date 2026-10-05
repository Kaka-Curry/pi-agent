#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/factor/style.py — 内置风格基准（识别「伪因子」）
==================================================
为什么需要这个模块（实测教训，2026-09-27）：
  首轮搜索把 `ratio(total_mv,low)` 选为最佳因子（净年化 16.8%、score 0.639），
  但事后核对发现它与 `total_mv/close`（=总股本）的截面秩相关 **= 1.000**，
  净年化也逐位相同。即：搜索器「发现」的其实是总股本这个已知暴露，
  只是把分母 close 换成了 low。`ts_max(total_mv,120)` 同理，与市值相关 0.986。

  根因：原去冗余只比较「候选彼此」，不比较「候选 vs 已知风格」。
  于是一整族市值/股本变体互相之间相关性只有 0.6~0.7，全部躲过 0.85 阈值，
  把榜单占满，看起来像 15 个独立发现，实际只有 1~2 个信息源。

  本模块提供一组不依赖外部风险模型的风格基准（直接由面板字段构造），
  供搜索器对每个候选输出「最大风格暴露」，报告里显式标注，不再伪装成新因子。

⚠️ 这些基准本身不是「坏因子」——大市值/大股本在本窗口确实赚钱。
   问题只在于：把它当成「新发现的 alpha」是错的。二者必须分清。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import evaluate as E
from ..discovery.expression import compile_expr

# 基准表达式 + 中文释义（用 search 的表达式语言定义，复用同一编译器）
BENCHMARK_EXPRS: dict[str, tuple] = {
    "SIZE": ("cs_rank", ("neg", ("atom", "total_mv"))),
    "SHARES": ("cs_rank", ("ratio", ("atom", "total_mv"), ("atom", "close"))),
    "LOWPRICE": ("cs_rank", ("neg", ("atom", "close"))),
    "VOL20": ("cs_rank", ("neg", ("ts_std", ("atom", "ret_1d"), 20))),
    "MOM20": ("cs_rank", ("pct_change", ("atom", "close"), 20)),
    "TURN20": ("cs_rank", ("ts_mean", ("atom", "turnover_rate"), 20)),
    "ILLIQ": ("cs_rank", ("atom", "illiq")),
}

BENCHMARK_DOC: dict[str, str] = {
    "SIZE": "小市值（-total_mv）",
    "SHARES": "总股本（total_mv/close）",
    "LOWPRICE": "低价（-close）",
    "VOL20": "低波动（-20日收益波动）",
    "MOM20": "20日动量",
    "TURN20": "20日平均换手",
    "ILLIQ": "非流动性（-log成交额）",
}

# 暴露度判读阈值（截面平均秩相关绝对值）
STYLE_PROXY_THRESH = 0.80   # >= 该值：基本就是该风格的代理，不是新信息
STYLE_TILT_THRESH = 0.60    # >= 该值：明显带该风格倾向

# ---------------------------------------------------------------- 中性化基准集
# 为什么不全部中性化：MOM20 / VOL20 在 A 股有独立的 alpha 证据，把它们一并
# 残差化等于【禁止搜索动量与波动方向】，那是过度约束，不是去伪。
# core 只含「纯风险暴露」族 —— 它们不构成独立 alpha 主张，
# 且第一轮实证（2026-09-27）证明它们主导了榜单（前 4 名全部命中）。
NEUTRALIZE_SETS: dict[str, list[str]] = {
    "core": ["SIZE", "SHARES", "LOWPRICE", "ILLIQ", "TURN20"],
    "full": list(BENCHMARK_EXPRS),
    "none": [],
}

# 残差化后仍与某风格达到此秩相关，说明线性残差化没洗干净（秩≠线性）
STYLE_RESID_TOL = 0.50

# 头部暴露判读阈值：TopK 股票在风格基准上的平均分位偏离 0.5 的幅度。
# 推导：若 TopK 是随机选的，单只分位 ~U(0,1)，K=10 的均值 sd ≈ 0.091
#       （sqrt(1/12/10)）；故 |偏离| > 0.25 远超 2σ，是真暴露。
# 实测参考：中性化后的真实头部偏离达 0.24~0.44，中性样本 < 0.10。
HEAD_TILT_THRESH = 0.25


def build_benchmarks(atoms: dict[str, pd.DataFrame],
                     ind: pd.DataFrame | None,
                     dates: list[str]) -> dict[str, pd.DataFrame]:
    """构造风格基准的月末截面。字段缺失的基准自动跳过。"""
    out: dict[str, pd.DataFrame] = {}
    for name, expr in BENCHMARK_EXPRS.items():
        fac = compile_expr(expr, atoms, ind)
        if fac is None:
            continue
        out[name] = E.monthly_slice(fac, dates)
    return out


def style_exposure(fac_monthly: pd.DataFrame,
                   benchmarks: dict[str, pd.DataFrame]) -> dict:
    """
    候选与各风格基准的最大暴露。
    返回 {max_style, max_style_corr, verdict, detail}
    verdict: style_proxy(≈该风格代理) / style_tilt(明显带倾向) / independent
    """
    scores = {}
    for name, b in benchmarks.items():
        c = E.max_correlation(fac_monthly, b)
        if c is not None:
            scores[name] = c
    if not scores:
        return {"max_style": None, "max_style_corr": None,
                "verdict": "unknown", "detail": {}}
    worst = max(scores, key=lambda k: scores[k])
    corr = float(scores[worst])
    if corr >= STYLE_PROXY_THRESH:
        verdict = "style_proxy"
    elif corr >= STYLE_TILT_THRESH:
        verdict = "style_tilt"
    else:
        verdict = "independent"
    return {
        "max_style": worst,
        "max_style_corr": round(corr, 3),
        "verdict": verdict,
        "detail": {k: round(v, 3) for k, v in
                   sorted(scores.items(), key=lambda x: -x[1])},
    }


# ================================================================ 风格中性化
class StyleNeutralizer:
    """
    预处理的风格中性化器：构造一次、复用数百次（搜索器每个候选都要跑）。

    为什么要预处理：基准的 rank、列定位、有效期判定全都【与候选无关】，
    逐候选重复计算在 400 候选 × 56 期规模下会吃掉过半总耗时
    （实测每候选 1.4s vs 未中性化 0.36s，其中约 1.0s 是可省的重复计算）。

    用法：
        nz = StyleNeutralizer(benchmarks)       # 一次
        resid, diag = nz.residualize(fac_monthly)   # 每个候选一次
    """

    def __init__(self, benchmarks: dict[str, pd.DataFrame],
                 min_stocks: int | None = None, min_benches: int = 3):
        from .panel import MIN_STOCKS as _MIN
        self.min_stocks = int(min_stocks or _MIN)
        self.min_benches = int(min_benches)
        self.names = sorted(benchmarks)
        if not self.names:
            raise ValueError("风格基准为空，不能构造中性化器")

        # 统一列（并集，保持首次出现顺序）
        cols: list[str] = []
        seen: set[str] = set()
        for k in self.names:
            for c in benchmarks[k].columns:
                if c not in seen:
                    seen.add(c)
                    cols.append(c)
        self.cols = cols
        self.cidx = {c: i for i, c in enumerate(cols)}

        dates = sorted(set().union(*[set(b.index) for b in benchmarks.values()]))
        self.dates = dates
        self.didx = {d: i for i, d in enumerate(dates)}

        # ---- 基准在【构造时一次性 rank 化】。之后每期只是取行。
        self.arrs: dict[str, np.ndarray] = {}
        for k in self.names:
            b = benchmarks[k].reindex(index=dates, columns=cols)
            self.arrs[k] = b.rank(axis=1, pct=True).to_numpy(dtype=float)

        # ---- 逐期判定哪些基准可用（有效值够多）。也与候选无关。
        self.valid: dict[int, list[int]] = {}
        for yi in range(len(dates)):
            good = [j for j, k in enumerate(self.names)
                    if int(np.isfinite(self.arrs[k][yi]).sum()) >= self.min_stocks]
            if len(good) >= self.min_benches:
                self.valid[yi] = good

        self._pos: np.ndarray | None = None   # 候选列 -> 基准列的位置映射（缓存）
        self._pos_key: tuple | None = None

    def _positions(self, columns) -> np.ndarray:
        """
        候选的 columns 到基准 cols 的位置映射。搜索器里所有候选的 columns
        都是同一组（atoms 已 align_to 收益矩阵），故缓存一次即可；
        列集变化（换数据窗口）时自动重算。
        不在基准里的列映射为 -1，调用方须置为 NaN（不得当索引用）。
        """
        key = (len(columns),
               columns[0] if len(columns) else None,
               columns[-1] if len(columns) else None)
        if self._pos is None or self._pos_key != key:
            self._pos = np.fromiter(
                (self.cidx.get(c, -1) for c in columns),
                dtype=np.int64, count=len(columns))
            self._pos_key = key
        return self._pos

    def residualize(self, fac_monthly: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
        """
        逐期把因子对风格基准做截面回归，取【残差】。返回 (残差, 诊断)。

        为什么在 rank 空间做：因子量纲差异极大（total_mv 数千亿 vs ret_1d 0.01），
          raw 回归会被大尺度基准主导；且本层评估口径（RankIC/TopK/十分位）本就看
          序关系，rank 变换不损失信息，却消除极端值杠杆。

        为什么用 lstsq（SVD）而不是显式求逆：7 个基准彼此高度相关
          （SIZE 与 SHARES、SIZE 与 ILLIQ），设计矩阵接近秩亏。lstsq 在秩亏时
          给最小范数解，而【残差 = 向 span(B) 正交补的投影】不依赖 β 的唯一性。

        为什么 β 用全截面估计（不受 min_amount 影响）：β 描述的是市场级风格暴露，
          样本越大越稳。评估（TopK/IC）仍在流动性过滤后的子集上做，口径不变。

        ⚠️ 局限：rank 空间的线性残差化消除的是 rank 空间的线性相关，
           【不等于对原始基准正交】。实测原始空间残余相关约 0.02~0.05，
           这是该方法的固有性质（见 tests 的两条正交性断言）。
        """
        pos = self._positions(fac_monthly.columns)
        rows: dict[str, pd.Series] = {}
        r2s: list[float] = []
        corr_orig: list[float] = []
        ben_used: list[int] = []
        n_skip = 0

        for d in fac_monthly.index:
            yi = self.didx.get(d)
            if yi is None:
                n_skip += 1
                continue
            good = self.valid.get(yi)
            if not good:
                n_skip += 1
                continue

            vals = fac_monthly.loc[d].to_numpy(dtype=float)
            if int(np.isfinite(vals).sum()) < self.min_stocks:
                n_skip += 1
                continue

            k = len(good)
            n_all = len(vals)
            X = np.empty((n_all, k), dtype=float)
            for t, j in enumerate(good):
                X[:, t] = self.arrs[self.names[j]][yi][np.maximum(pos, 0)]
            miss = pos < 0          # 不在风格基准里的股票：判为无效，不得当索引
            if miss.any():
                X[miss, :] = np.nan

            m = np.isfinite(vals) & np.isfinite(X).all(axis=1)
            if int(m.sum()) < self.min_stocks:
                n_skip += 1
                continue

            yv = vals[m]
            Xv = X[m]
            yr = pd.Series(yv).rank(pct=True).to_numpy(dtype=float)
            Xc = Xv - Xv.mean(axis=0, keepdims=True)
            yc = yr - yr.mean()
            try:
                beta, *_ = np.linalg.lstsq(Xc, yc, rcond=None)
            except np.linalg.LinAlgError:
                n_skip += 1
                continue

            resid = yc - Xc @ beta
            ss_tot = float(np.dot(yc, yc))
            if ss_tot > 1e-12:
                r2s.append(1.0 - float(np.dot(resid, resid)) / ss_tot)

            sd = float(resid.std())
            if sd > 1e-12:
                resid = resid / sd

            idx = fac_monthly.columns[m]
            s = pd.Series(resid, index=idx, dtype=float)
            rows[d] = s

            # 残差与原因子的截面秩相关：衡量「中性化损失了多少信息」。
            # 接近 1 ⇒ 该因子本来就基本独立于风格；接近 0 ⇒ 几乎全是风格。
            c = pd.Series(yr, index=idx).rank().corr(s.rank())
            if not pd.isna(c):
                corr_orig.append(abs(float(c)))
            ben_used.append(k)

        resid_df = (pd.DataFrame(rows).T.reindex(index=fac_monthly.index,
                                                 columns=fac_monthly.columns)
                    if rows else pd.DataFrame(index=fac_monthly.index,
                                              columns=fac_monthly.columns,
                                              dtype=float))

        mr = float(np.mean(corr_orig)) if corr_orig else None
        diag = {
            "periods_total": int(len(fac_monthly)),
            "periods_used": int(len(rows)),
            "periods_skipped": int(n_skip),
            "mean_r2": round(float(np.mean(r2s)), 4) if r2s else None,
            "mean_corr_with_raw": round(mr, 4) if mr is not None else None,
            # 近似「残差保留了原因子多少截面方差」（秩相关平方）
            "info_retained": round(mr * mr, 4) if mr is not None else None,
            "mean_benches_used": round(float(np.mean(ben_used)), 2) if ben_used else 0,
            "bench_names": list(self.names),
        }
        return resid_df, diag


def residualize_monthly(
    fac_monthly: pd.DataFrame,
    benchmarks: dict[str, pd.DataFrame],
    min_stocks: int | None = None,
    min_benches: int = 3,
) -> tuple[pd.DataFrame, dict]:
    """一次性调用的便捷入口。搜索器请用 StyleNeutralizer 复用预处理结果。"""
    return StyleNeutralizer(benchmarks, min_stocks, min_benches
                            ).residualize(fac_monthly)


def select_benchmarks(benchmarks: dict[str, pd.DataFrame],
                      names: list[str] | None) -> dict[str, pd.DataFrame]:
    """按名字筛出参与中性化的基准（None/空 = 不过滤）。"""
    if not names:
        return {}
    return {k: v for k, v in benchmarks.items() if k in set(names)}


# ================================================================ 头部暴露
def head_exposure(fac_monthly: pd.DataFrame,
                  benchmarks: dict[str, pd.DataFrame],
                  k: int = 10, min_stocks: int | None = None) -> dict:
    """
    TopK 头部股票在各风格基准上的【平均分位】（0.5 = 无暴露）。

    ⚠️ 为什么必须与 max_correlation 分开测（这是实测踩出来的坑）：
       max_correlation 是【全截面】平均秩相关。2026-09-27 实测：
       因子 #1 中性化后全截面 SIZE 暴露仅 0.083，被判 independent ——
       但它的 Top10 的 SIZE 平均分位是 0.742（明显偏小市值），
       TURN20 分位 0.793。即【全截面正交 ≠ 头部无暴露】。
       而 TopK 组合恰恰只看头部 0.2%。
       根因：OLS 残差的正交性是全截面性质，对尾部区域没有约束；
             当原因子高度集中于风格（R²>0.9）时，残差实质是「风格符号翻转」，
             全截面相关可以很低，头部却暴露得很厉害。

    返回 {k, periods, exposure:{...}, max_style, max_dev, verdict}
    verdict: head_tilt(|偏离|>=HEAD_TILT_THRESH) / head_neutral / unknown
    """
    from .panel import MIN_STOCKS as _MIN
    min_stocks = int(min_stocks or _MIN)

    acc: dict[str, list[float]] = {c: [] for c in benchmarks}
    n_used = 0
    for d in fac_monthly.index:
        f = fac_monthly.loc[d].dropna()
        if len(f) < min_stocks:
            continue
        top = list(f.nlargest(k).index)
        if not top:
            continue
        n_used += 1
        for name, b in benchmarks.items():
            if d not in b.index:
                continue
            bs = b.loc[d].dropna()
            if len(bs) < min_stocks:
                continue
            q = bs.rank(pct=True)
            sel = [s for s in top if s in q.index]
            if sel:
                acc[name].append(float(q[sel].mean()))

    exp = {name: round(float(np.mean(v)), 3)
           for name, v in acc.items() if v}
    if not exp:
        return {"k": k, "periods": n_used, "exposure": {}, "max_style": None,
                "max_dev": None, "verdict": "unknown"}
    worst = max(exp, key=lambda name: abs(exp[name] - 0.5))
    dev = abs(exp[worst] - 0.5)
    return {
        "k": int(k),
        "periods": int(n_used),
        "exposure": exp,
        "max_style": worst,
        "max_dev": round(float(dev), 3),
        "verdict": ("head_tilt" if dev >= HEAD_TILT_THRESH
                    else "head_neutral"),
    }


class HeadExposureMonitor:
    """
    头部暴露的【搜索内】快速计算器。语义与 head_exposure() 完全一致，
    差别只在把与候选无关的重活挪到构造时做一次。

    为什么必须有它（实测）：
      head_exposure() 每期对每个基准做一次 rank(pct)，7 基准 × 56 期 ≈ 392 次
      对 5700 只排序，单候选约 0.9s。搜索要评估 300+ 条表达式，
      把 H6 直接接进去就是 5 分钟纯开销。
      而基准的 rank 与候选无关 —— 一次性预处理，候选侧只剩 nlargest(k) 查表。

    同理 rank 后的矩阵常驻内存：7 × 56 × 5755 × 8B ≈ 18MB，可接受。

    用法：
        mon = HeadExposureMonitor(all_benchmarks)   # 一次
        hd = mon.expose(fac_monthly, k=10)          # 每个候选一次
    """

    def __init__(self, benchmarks: dict[str, pd.DataFrame],
                 min_stocks: int | None = None):
        from .panel import MIN_STOCKS as _MIN
        self.min_stocks = int(min_stocks or _MIN)
        self.names = sorted(benchmarks)
        if not self.names:
            raise ValueError("风格基准为空，不能构造头部暴露监视器")

        cols: list[str] = []
        seen: set[str] = set()
        for k in self.names:
            for c in benchmarks[k].columns:
                if c not in seen:
                    seen.add(c)
                    cols.append(c)
        self.cols = cols
        self.cidx = {c: i for i, c in enumerate(cols)}

        dates = sorted(set().union(*[set(b.index) for b in benchmarks.values()]))
        self.dates = dates
        self.didx = {d: i for i, d in enumerate(dates)}

        self.rank: dict[str, np.ndarray] = {}
        for k in self.names:
            b = benchmarks[k].reindex(index=dates, columns=cols)
            self.rank[k] = b.rank(axis=1, pct=True).to_numpy(dtype=float)

        self._pos: np.ndarray | None = None
        self._pos_key: tuple | None = None

    def _positions(self, columns) -> np.ndarray:
        key = (len(columns),
               columns[0] if len(columns) else None,
               columns[-1] if len(columns) else None)
        if self._pos is None or self._pos_key != key:
            self._pos = np.fromiter(
                (self.cidx.get(c, -1) for c in columns),
                dtype=np.int64, count=len(columns))
            self._pos_key = key
        return self._pos

    def expose(self, fac_monthly: pd.DataFrame, k: int = 10) -> dict:
        pos = self._positions(fac_monthly.columns)
        k = int(k)
        acc: dict[str, list[float]] = {n: [] for n in self.names}
        n_used = 0

        for d in fac_monthly.index:
            yi = self.didx.get(d)
            if yi is None:
                continue
            vals = fac_monthly.loc[d].to_numpy(dtype=float)
            ok = np.isfinite(vals) & (pos >= 0)
            n_ok = int(ok.sum())
            if n_ok < self.min_stocks:
                continue
            idx = np.flatnonzero(ok)
            if n_ok <= k:
                top = idx
            else:
                sub = vals[idx]
                cand = idx[np.argpartition(-sub, k - 1)[:k]]
                # 复刻 pandas nlargest 的并列处理：值降序、并列按原列序
                top = cand[np.lexsort((cand, -vals[cand]))]
            n_used += 1
            p = pos[top]
            p = p[p >= 0]
            if len(p) == 0:
                continue
            for n in self.names:
                r = self.rank[n][yi][p]
                r = r[np.isfinite(r)]
                if len(r):
                    acc[n].append(float(r.mean()))

        exp = {n: round(float(np.mean(v)), 3) for n, v in acc.items() if v}
        if not exp:
            return {"k": k, "periods": n_used, "exposure": {}, "max_style": None,
                    "max_dev": None, "verdict": "unknown"}
        worst = max(exp, key=lambda n: abs(exp[n] - 0.5))
        dev = abs(exp[worst] - 0.5)
        return {
            "k": k,
            "periods": int(n_used),
            "exposure": exp,
            "max_style": worst,
            "max_dev": round(float(dev), 3),
            "verdict": ("head_tilt" if dev >= HEAD_TILT_THRESH
                        else "head_neutral"),
        }
